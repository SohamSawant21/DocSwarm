import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import sessionmaker

from db.database import Base, get_db
from db.models import ChatMessage, Project, RefreshToken, User
from main import app
from services.auth_service import (
    JWT_ALGORITHM,
    JWT_SECRET_KEY,
    REFRESH_COOKIE_NAME,
    hash_refresh_token,
)


class TestAuthSystem(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp_dir, "test_auth.db")
        self.test_engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(self.test_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        self.TestingSessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=self.test_engine,
        )
        Base.metadata.create_all(bind=self.test_engine)

        def override_get_db():
            db = self.TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.test_engine.dispose()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_signup_success_normalization_and_httponly_cookie(self):
        resp = self.client.post(
            "/api/auth/signup",
            json={
                "email": "User@Example.COM",
                "password": "StrongPassword123!",
                "full_name": "  Jane Doe  ",
            },
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()

        self.assertIn("access_token", data)
        self.assertEqual(data["token_type"], "bearer")
        self.assertEqual(data["user"]["email"], "user@example.com")
        self.assertEqual(data["user"]["full_name"], "Jane Doe")
        self.assertTrue(data["user"]["is_active"])
        self.assertNotIn("password_hash", data["user"])

        set_cookie = resp.headers.get("set-cookie", "")
        self.assertIn(f"{REFRESH_COOKIE_NAME}=", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertIsNotNone(resp.cookies.get(REFRESH_COOKIE_NAME))

    def test_signup_validation_and_duplicate_rejection(self):
        short_pw = self.client.post(
            "/api/auth/signup",
            json={
                "email": "short@example.com",
                "password": "short",
                "full_name": "Short Pw",
            },
        )
        self.assertEqual(short_pw.status_code, 422)

        first = self.client.post(
            "/api/auth/signup",
            json={
                "email": "dup@example.com",
                "password": "StrongPassword123!",
                "full_name": "First User",
            },
        )
        self.assertEqual(first.status_code, 201)

        dup = self.client.post(
            "/api/auth/signup",
            json={
                "email": "DUP@Example.COM",
                "password": "StrongPassword123!",
                "full_name": "Duplicate User",
            },
        )
        self.assertEqual(dup.status_code, 409)

    def test_login_success_and_identical_generic_errors(self):
        self.client.post(
            "/api/auth/signup",
            json={
                "email": "alice@example.com",
                "password": "CorrectPassword123!",
                "full_name": "Alice",
            },
        )

        ok = self.client.post(
            "/api/auth/login",
            json={"email": "ALICE@example.com", "password": "CorrectPassword123!"},
        )
        self.assertEqual(ok.status_code, 200)
        self.assertIn("access_token", ok.json())
        self.assertIsNotNone(ok.cookies.get(REFRESH_COOKIE_NAME))

        wrong_pw = self.client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "WrongPassword!"},
        )
        unknown_email = self.client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword!"},
        )
        self.assertEqual(wrong_pw.status_code, 401)
        self.assertEqual(unknown_email.status_code, 401)
        self.assertEqual(wrong_pw.json()["detail"], unknown_email.json()["detail"])

    def test_auth_me_valid_missing_invalid_and_expired_token(self):
        signup = self.client.post(
            "/api/auth/signup",
            json={
                "email": "me@example.com",
                "password": "StrongPassword123!",
                "full_name": "Me User",
            },
        )
        token = signup.json()["access_token"]
        user_id = signup.json()["user"]["id"]

        ok = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["email"], "me@example.com")
        self.assertNotIn("password_hash", ok.json())

        missing = self.client.get("/api/auth/me")
        self.assertEqual(missing.status_code, 401)

        invalid = self.client.get("/api/auth/me", headers={"Authorization": "Bearer not.a.jwt"})
        self.assertEqual(invalid.status_code, 401)

        expired_payload = {
            "sub": user_id,
            "type": "access",
            "iat": datetime.now(timezone.utc) - timedelta(minutes=30),
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        }
        expired_token = jwt.encode(expired_payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)
        expired = self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
        self.assertEqual(expired.status_code, 401)

    def test_refresh_rotation_and_reuse_protection(self):
        signup = self.client.post(
            "/api/auth/signup",
            json={
                "email": "rotate@example.com",
                "password": "StrongPassword123!",
                "full_name": "Rotate User",
            },
        )
        old_cookie = signup.cookies.get(REFRESH_COOKIE_NAME)
        self.assertIsNotNone(old_cookie)

        # Rotate with valid cookie
        refresh_client = TestClient(app)
        refresh_client.cookies.set(REFRESH_COOKIE_NAME, old_cookie, path="/api/auth")
        refresh_resp = refresh_client.post("/api/auth/refresh")
        self.assertEqual(refresh_resp.status_code, 200)
        new_cookie = refresh_resp.cookies.get(REFRESH_COOKIE_NAME)
        self.assertIsNotNone(new_cookie)
        self.assertNotEqual(new_cookie, old_cookie)
        self.assertIn("access_token", refresh_resp.json())

        # Replay already-rotated old cookie -> 401 + revokes new_cookie too
        replay_client = TestClient(app)
        replay_client.cookies.set(REFRESH_COOKIE_NAME, old_cookie, path="/api/auth")
        replay_resp = replay_client.post("/api/auth/refresh")
        self.assertEqual(replay_resp.status_code, 401)
        self.assertIn("reuse", replay_resp.json()["detail"].lower())

        # Subsequent refresh with new_cookie must now also fail (401)
        post_reuse_client = TestClient(app)
        post_reuse_client.cookies.set(REFRESH_COOKIE_NAME, new_cookie, path="/api/auth")
        post_reuse_resp = post_reuse_client.post("/api/auth/refresh")
        self.assertEqual(post_reuse_resp.status_code, 401)

    def test_logout_clears_cookie_and_revokes_token(self):
        signup = self.client.post(
            "/api/auth/signup",
            json={
                "email": "logout@example.com",
                "password": "StrongPassword123!",
                "full_name": "Logout User",
            },
        )
        refresh_cookie = signup.cookies.get(REFRESH_COOKIE_NAME)
        self.assertIsNotNone(refresh_cookie)

        logout_client = TestClient(app)
        logout_client.cookies.set(REFRESH_COOKIE_NAME, refresh_cookie, path="/api/auth")
        logout_resp = logout_client.post("/api/auth/logout")
        self.assertEqual(logout_resp.status_code, 200)
        self.assertEqual(logout_resp.json(), {"message": "Logged out successfully"})

        # Verify cookie deletion header and DB revocation
        set_cookie = logout_resp.headers.get("set-cookie", "")
        self.assertIn(f"{REFRESH_COOKIE_NAME}=", set_cookie)
        self.assertIn("Max-Age=0", set_cookie)

        with self.TestingSessionLocal() as db:
            token_row = (
                db.query(RefreshToken)
                .filter(RefreshToken.token_hash == hash_refresh_token(refresh_cookie))
                .first()
            )
            self.assertIsNotNone(token_row)
            self.assertIsNotNone(token_row.revoked_at)

        # Replaying logged-out cookie against /api/auth/refresh must fail
        replay_client = TestClient(app)
        replay_client.cookies.set(REFRESH_COOKIE_NAME, refresh_cookie, path="/api/auth")
        replay_resp = replay_client.post("/api/auth/refresh")
        self.assertEqual(replay_resp.status_code, 401)

    def test_schema_integrity_and_cascade_deletes(self):
        table_names = set(inspect(self.test_engine).get_table_names())
        self.assertTrue({"users", "refresh_tokens", "projects", "chat_messages"}.issubset(table_names))

        with self.TestingSessionLocal() as db:
            user = User(
                email="cascade@example.com",
                password_hash="hashed",
                full_name="Cascade User",
            )
            db.add(user)
            db.flush()

            project = Project(
                task_id="task-cascade-1",
                user_id=user.id,
                name="demo-repo",
                source_type="zip",
            )
            db.add(project)
            db.flush()

            msg = ChatMessage(
                project_id=project.id,
                user_id=user.id,
                role="user",
                content="Explain main.py",
            )
            db.add(msg)
            db.commit()

            project_id = project.id
            msg_id = msg.id

            # Deleting parent user must cascade-delete projects and chat_messages
            db.delete(user)
            db.commit()

            self.assertIsNone(db.get(Project, project_id))
            self.assertIsNone(db.get(ChatMessage, msg_id))


if __name__ == "__main__":
    unittest.main()
