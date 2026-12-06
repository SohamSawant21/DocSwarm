import os
import shutil
import tempfile
import uuid
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from db.database import Base, get_db
from db.models import Project
from main import app
import utils.storage as storage_utils


def test_file_endpoint():
    print("Testing /api/file/{session_id} endpoint...")

    tmp_root = tempfile.mkdtemp()
    db_path = os.path.join(tmp_root, "test_file_endpoint.db")
    storage_root = os.path.join(tmp_root, "workspaces")
    os.makedirs(storage_root, exist_ok=True)

    original_storage_root = storage_utils.STORAGE_ROOT
    storage_utils.STORAGE_ROOT = storage_root

    test_engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(test_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    session_id = str(uuid.uuid4())
    outside_file_path = os.path.join(tmp_root, f"outside_{session_id}.txt")

    try:
        # Sign up authenticated test user
        signup_resp = client.post(
            "/api/auth/signup",
            json={
                "email": "filetest@example.com",
                "password": "StrongPassword123!",
                "full_name": "File Test User",
            },
        )
        assert signup_resp.status_code == 201
        auth_data = signup_resp.json()
        headers = {"Authorization": f"Bearer {auth_data['access_token']}"}
        user_id = auth_data["user"]["id"]

        workspace_dir = storage_utils.get_project_workspace_dir(user_id, session_id)
        extract_dir = os.path.abspath(os.path.join(workspace_dir, "extracted"))
        os.makedirs(extract_dir, exist_ok=True)

        # Create valid text file
        os.makedirs(os.path.join(extract_dir, "src"), exist_ok=True)
        with open(os.path.join(extract_dir, "src", "main.ts"), "w", encoding="utf-8") as f:
            f.write("console.log('Hello World');")

        # Create deeply nested file
        os.makedirs(os.path.join(extract_dir, "a", "b", "c"), exist_ok=True)
        with open(os.path.join(extract_dir, "a", "b", "c", "nested.txt"), "w", encoding="utf-8") as f:
            f.write("nested content")

        # Create binary file
        with open(os.path.join(extract_dir, "image.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

        # Create large text file (11MB)
        with open(os.path.join(extract_dir, "large.txt"), "wb") as f:
            f.write(b"0" * (11 * 1024 * 1024))

        # File outside extract_dir (to test traversal)
        with open(outside_file_path, "w", encoding="utf-8") as f:
            f.write("secret outside content")

        with TestingSessionLocal() as db:
            project = Project(
                id=session_id,
                task_id=str(uuid.uuid4()),
                user_id=user_id,
                name="file-test-repo",
                source_type="zip",
                status="completed",
                extract_path=extract_dir,
            )
            db.add(project)
            db.commit()

        # TC1: Valid session ID and valid file path
        response = client.get(f"/api/file/{session_id}?filepath=src/main.ts", headers=headers)
        assert response.status_code == 200
        assert response.json() == {"content": "console.log('Hello World');"}
        print("[OK] Valid session ID and valid file path")

        # TC2: Invalid session ID
        response = client.get("/api/file/invalid-session-id?filepath=src/main.ts", headers=headers)
        assert response.status_code == 404
        print("[OK] Invalid session ID")

        # TC3: Valid session with nonexistent file
        response = client.get(f"/api/file/{session_id}?filepath=src/missing.ts", headers=headers)
        assert response.status_code == 404
        print("[OK] Valid session with nonexistent file")

        # TC4: Root-level file
        with open(os.path.join(extract_dir, "root.txt"), "w", encoding="utf-8") as f:
            f.write("root file")
        response = client.get(f"/api/file/{session_id}?filepath=root.txt", headers=headers)
        assert response.status_code == 200
        assert response.json() == {"content": "root file"}
        print("[OK] Root-level file")

        # TC5: Deeply nested files
        response = client.get(f"/api/file/{session_id}?filepath=a/b/c/nested.txt", headers=headers)
        assert response.status_code == 200
        assert response.json() == {"content": "nested content"}
        print("[OK] Deeply nested files")

        # TC6: Invalid paths (empty)
        response = client.get(f"/api/file/{session_id}?filepath=", headers=headers)
        assert response.status_code == 400
        print("[OK] Invalid paths (empty)")

        # TC7: Directory paths
        response = client.get(f"/api/file/{session_id}?filepath=src", headers=headers)
        assert response.status_code == 400
        print("[OK] Directory paths")

        # TC8: Directory traversal attempts such as ../../
        traversal_rel = os.path.relpath(outside_file_path, extract_dir).replace("\\", "/")
        response = client.get(f"/api/file/{session_id}?filepath={traversal_rel}", headers=headers)
        assert response.status_code == 403
        print("[OK] Directory traversal attempts")

        # TC9: Absolute paths
        abs_path = os.path.abspath(outside_file_path)
        response = client.get(f"/api/file/{session_id}", params={"filepath": abs_path}, headers=headers)
        assert response.status_code == 403
        print("[OK] Absolute paths")

        # TC10: Binary files
        response = client.get(f"/api/file/{session_id}?filepath=image.png", headers=headers)
        assert response.status_code == 400
        assert "Cannot read binary" in response.json()["detail"]
        print("[OK] Binary files")

        # TC11: Large text files
        response = client.get(f"/api/file/{session_id}?filepath=large.txt", headers=headers)
        assert response.status_code == 400
        assert "too large" in response.json()["detail"]
        print("[OK] Large text files")

        print("All tests passed!")
    finally:
        app.dependency_overrides.clear()
        storage_utils.STORAGE_ROOT = original_storage_root
        test_engine.dispose()
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    test_file_endpoint()
