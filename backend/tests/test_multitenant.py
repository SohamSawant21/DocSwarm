import io
import os
import shutil
import tempfile
import unittest
import uuid
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import chromadb
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from db.database import Base, get_db
from db.models import ChatMessage, Project
from main import app, recover_orphaned_projects
from services import ai_service
from utils.models import CodeChunk
import utils.storage as storage_utils


def _build_in_memory_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, content in files.items():
            zf.writestr(path, content)
    return buf.getvalue()


class TestMultitenantBackend(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp_root = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp_root, "test_multitenant.db")
        self.storage_root = os.path.join(self.tmp_root, "workspaces")
        os.makedirs(self.storage_root, exist_ok=True)

        self.original_storage_root = storage_utils.STORAGE_ROOT
        storage_utils.STORAGE_ROOT = self.storage_root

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
        storage_utils.STORAGE_ROOT = self.original_storage_root
        self.test_engine.dispose()
        shutil.rmtree(self.tmp_root, ignore_errors=True)

    def _signup_user(self, email: str, full_name: str = "User") -> tuple[str, dict[str, str]]:
        resp = self.client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": "StrongPassword123!",
                "full_name": full_name,
            },
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}

    def test_unauthenticated_requests_return_401(self):
        zip_bytes = _build_in_memory_zip({"main.py": "print('hi')"})

        self.assertEqual(
            self.client.post(
                "/api/upload",
                files={"file": ("demo.zip", zip_bytes, "application/zip")},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/import-github",
                json={"url": "https://github.com/octocat/Hello-World"},
            ).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/status/some-task").status_code, 401)
        self.assertEqual(self.client.get("/api/file/some-session?filepath=main.py").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/chat",
                json={"session_id": "some-session", "message": "hello"},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/generate-docs",
                json={"session_id": "some-session"},
            ).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/projects").status_code, 401)
        self.assertEqual(self.client.get("/api/projects/some-id").status_code, 401)
        self.assertEqual(self.client.delete("/api/projects/some-id").status_code, 401)
        self.assertEqual(self.client.get("/api/projects/some-id/messages").status_code, 401)
        self.assertEqual(self.client.delete("/api/projects/some-id/messages").status_code, 401)

    def test_end_to_end_persistence_cross_tenant_isolation_and_deletion(self):
        user_a_id, headers_a = self._signup_user("usera@example.com", "User A")
        _user_b_id, headers_b = self._signup_user("userb@example.com", "User B")

        zip_bytes = _build_in_memory_zip({
            "main.py": "from utils import greet\n\nprint(greet())\n",
            "utils.py": "def greet():\n    return 'hello docswarm'\n",
        })

        ephemeral = chromadb.EphemeralClient()
        isolated_collection = ephemeral.get_or_create_collection(name=f"test_mt_{uuid.uuid4().hex}")

        mock_gemini = AsyncMock(return_value=SimpleNamespace(text="This repo greets DocSwarm."))
        with patch.object(ai_service, "collection", isolated_collection), \
             patch.object(ai_service, "client", None), \
             patch("api.routes.client", object()), \
             patch("api.routes.call_gemini_async", new=mock_gemini):
            upload_resp = self.client.post(
                "/api/upload",
                files={"file": ("sample-repo.zip", zip_bytes, "application/zip")},
                headers=headers_a,
            )
            self.assertEqual(upload_resp.status_code, 200)
            upload_data = upload_resp.json()
            task_id = upload_data["task_id"]
            project_id = upload_data["session_id"]

            # TestClient executes BackgroundTasks synchronously before returning
            status_resp = self.client.get(f"/api/status/{task_id}", headers=headers_a)
            self.assertEqual(status_resp.status_code, 200)
            status_data = status_resp.json()
            self.assertEqual(status_data["status"], "completed")
            self.assertEqual(status_data["session_id"], project_id)
            self.assertIn("main.py", status_data["result"]["files"])

            # Zip archive should have been deleted post-extraction
            workspace_dir = os.path.join(self.storage_root, user_a_id, project_id)
            self.assertTrue(os.path.isdir(os.path.join(workspace_dir, "extracted")))
            self.assertFalse(os.path.exists(os.path.join(workspace_dir, "repo.zip")))

            # File inspection
            file_resp = self.client.get(f"/api/file/{project_id}?filepath=utils.py", headers=headers_a)
            self.assertEqual(file_resp.status_code, 200)
            self.assertIn("hello docswarm", file_resp.json()["content"])

            # Chat persists both user and assistant messages
            chat_resp = self.client.post(
                "/api/chat",
                json={
                    "session_id": project_id,
                    "message": "What does main.py do?",
                    "context": {"selectedFile": {"path": "main.py", "imports": ["utils"], "content": ""}},
                },
                headers=headers_a,
            )
            self.assertEqual(chat_resp.status_code, 200)
            self.assertEqual(chat_resp.json()["reply"], "This repo greets DocSwarm.")

            # User A project list, detail, and chat history
            list_a = self.client.get("/api/projects", headers=headers_a)
            self.assertEqual(list_a.status_code, 200)
            self.assertEqual(len(list_a.json()), 1)
            self.assertEqual(list_a.json()[0]["name"], "sample-repo")
            self.assertEqual(list_a.json()[0]["file_count"], 2)

            detail_a = self.client.get(f"/api/projects/{project_id}", headers=headers_a)
            self.assertEqual(detail_a.status_code, 200)
            self.assertEqual(detail_a.json()["id"], project_id)
            self.assertIn("main.py", detail_a.json()["files"])

            msgs_a = self.client.get(f"/api/projects/{project_id}/messages", headers=headers_a)
            self.assertEqual(msgs_a.status_code, 200)
            self.assertEqual(len(msgs_a.json()), 2)
            self.assertEqual([m["role"] for m in msgs_a.json()], ["user", "assistant"])
            self.assertEqual(msgs_a.json()[0]["content"], "What does main.py do?")
            self.assertEqual(msgs_a.json()[0]["selected_file"], "main.py")
            self.assertEqual(msgs_a.json()[1]["content"], "This repo greets DocSwarm.")

            # Cross-tenant isolation: User B receives 404 everywhere and [] on /api/projects
            self.assertEqual(self.client.get("/api/projects", headers=headers_b).json(), [])
            self.assertEqual(self.client.get(f"/api/status/{task_id}", headers=headers_b).status_code, 404)
            self.assertEqual(
                self.client.get(f"/api/file/{project_id}?filepath=utils.py", headers=headers_b).status_code,
                404,
            )
            self.assertEqual(
                self.client.post(
                    "/api/chat",
                    json={"session_id": project_id, "message": "steal info"},
                    headers=headers_b,
                ).status_code,
                404,
            )
            self.assertEqual(
                self.client.post(
                    "/api/generate-docs",
                    json={"session_id": project_id},
                    headers=headers_b,
                ).status_code,
                404,
            )
            self.assertEqual(self.client.get(f"/api/projects/{project_id}", headers=headers_b).status_code, 404)
            self.assertEqual(
                self.client.get(f"/api/projects/{project_id}/messages", headers=headers_b).status_code,
                404,
            )
            self.assertEqual(
                self.client.delete(f"/api/projects/{project_id}/messages", headers=headers_b).status_code,
                404,
            )
            self.assertEqual(self.client.delete(f"/api/projects/{project_id}", headers=headers_b).status_code, 404)

            # User A clears chat history then deletes project
            clear_msgs = self.client.delete(f"/api/projects/{project_id}/messages", headers=headers_a)
            self.assertEqual(clear_msgs.status_code, 200)
            self.assertEqual(self.client.get(f"/api/projects/{project_id}/messages", headers=headers_a).json(), [])

            # Re-add a message to confirm cascade deletion when project is deleted
            chat_resp_2 = self.client.post(
                "/api/chat",
                json={"session_id": project_id, "message": "One more question"},
                headers=headers_a,
            )
            self.assertEqual(chat_resp_2.status_code, 200)

            del_resp = self.client.delete(f"/api/projects/{project_id}", headers=headers_a)
            self.assertEqual(del_resp.status_code, 200)
            self.assertFalse(os.path.exists(workspace_dir))
            self.assertEqual(self.client.get(f"/api/projects/{project_id}", headers=headers_a).status_code, 404)

            with self.TestingSessionLocal() as db:
                self.assertIsNone(db.get(Project, project_id))
                remaining_msgs = db.query(ChatMessage).filter(ChatMessage.project_id == project_id).all()
                self.assertEqual(remaining_msgs, [])

    async def test_chromadb_isolation_and_restart_safety(self):
        ephemeral = chromadb.EphemeralClient()
        isolated_collection = ephemeral.get_or_create_collection(name=f"test_chroma_{uuid.uuid4().hex}")

        with patch.object(ai_service, "collection", isolated_collection), \
             patch.object(ai_service, "get_embeddings_async", new=AsyncMock(return_value=[[0.25] * 768])):
            writer_a = ai_service.VectorSearchIndex("shared-proj-id", "user-a")
            await writer_a.add_chunks_async([CodeChunk("secret.py", "API_KEY = 'demo'", 1, 1)])

            # Simulate server restart with brand-new VectorSearchIndex instances
            reader_a = ai_service.VectorSearchIndex("shared-proj-id", "user-a")
            reader_b = ai_service.VectorSearchIndex("shared-proj-id", "user-b")

            res_a = await reader_a.search_async("secret", top_k=5)
            res_b = await reader_b.search_async("secret", top_k=5)

            self.assertEqual(len(res_a), 1)
            self.assertEqual(res_a[0].file_path, "secret.py")
            self.assertEqual(res_b, [])

    def test_orphan_recovery_marks_processing_projects_failed(self):
        user_id, _ = self._signup_user("orphan@example.com", "Orphan User")

        with self.TestingSessionLocal() as db:
            db.add(
                Project(
                    id="orphan-proj-1",
                    task_id="orphan-task-1",
                    user_id=user_id,
                    name="stuck-repo",
                    source_type="zip",
                    status="processing",
                    message="Building search index...",
                )
            )
            db.add(
                Project(
                    id="done-proj-1",
                    task_id="done-task-1",
                    user_id=user_id,
                    name="done-repo",
                    source_type="zip",
                    status="completed",
                    message="Processing complete",
                )
            )
            db.commit()

        recovered = recover_orphaned_projects(self.TestingSessionLocal)
        self.assertEqual(recovered, 1)

        with self.TestingSessionLocal() as db:
            orphan = db.get(Project, "orphan-proj-1")
            done = db.get(Project, "done-proj-1")
            self.assertEqual(orphan.status, "failed")
            self.assertEqual(orphan.message, "Processing interrupted")
            self.assertEqual(orphan.error, "Server restarted during processing")
            self.assertEqual(done.status, "completed")


if __name__ == "__main__":
    unittest.main()
