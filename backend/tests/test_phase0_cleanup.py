import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from db.database import Base, get_db
from db.models import Project
from main import app
from services import ai_service, docs_service
from services.parser_service import chunk_file
from utils.models import CodeChunk
import utils.storage as storage_utils


class TestPhase0Cleanup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp_root = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp_root, "test_phase0.db")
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

    def _signup_user(self, email: str = "phase0@example.com") -> tuple[str, dict[str, str]]:
        resp = self.client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": "StrongPassword123!",
                "full_name": "Phase0 Tester",
            },
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}

    def test_chunk_file_no_redundant_trailing_chunk(self):
        content_90 = "\n".join(f"line {i}" for i in range(1, 91))
        chunks_90 = chunk_file("a.py", content_90, chunk_size=50, overlap=10)
        self.assertEqual([(c.start_line, c.end_line) for c in chunks_90], [(1, 50), (41, 90)])

        content_50 = "\n".join(f"line {i}" for i in range(1, 51))
        chunks_50 = chunk_file("b.py", content_50, chunk_size=50, overlap=10)
        self.assertEqual([(c.start_line, c.end_line) for c in chunks_50], [(1, 50)])

        content_55 = "\n".join(f"line {i}" for i in range(1, 56))
        chunks_55 = chunk_file("c.py", content_55, chunk_size=50, overlap=10)
        self.assertEqual([(c.start_line, c.end_line) for c in chunks_55], [(1, 50), (41, 55)])

    async def test_vector_search_handles_zero_and_small_chunk_counts(self):
        mock_collection = MagicMock()

        with patch.object(ai_service, "collection", mock_collection), \
             patch.object(ai_service, "get_embeddings_async", new=AsyncMock(return_value=[[0.1] * 768])):
            mock_collection.get.return_value = {"ids": []}
            idx_zero = ai_service.VectorSearchIndex("sess-zero", "user-1")
            res_zero = await idx_zero.search_async("find helper", top_k=8)
            self.assertEqual(res_zero, [])
            mock_collection.query.assert_not_called()

            mock_collection.get.return_value = {"ids": ["1", "2", "3"]}
            mock_collection.query.return_value = {
                "metadatas": [[
                    {"file_path": "a.py", "start_line": 1, "end_line": 10},
                    {"file_path": "b.py", "start_line": 1, "end_line": 10},
                    {"file_path": "c.py", "start_line": 1, "end_line": 10},
                ]]
            }
            idx_small = ai_service.VectorSearchIndex("sess-small", "user-1")
            res_small = await idx_small.search_async("find helper", top_k=8)
            self.assertEqual(len(res_small), 3)
            mock_collection.query.assert_called_once()
            self.assertEqual(mock_collection.query.call_args.kwargs["n_results"], 3)
            self.assertEqual(
                mock_collection.query.call_args.kwargs["where"],
                {"$and": [{"session_id": "sess-small"}, {"user_id": "user-1"}]},
            )

    def test_chat_with_repo_loads_rag_snippets_from_disk(self):
        user_id, headers = self._signup_user("rag@example.com")
        project_id = "proj-rag-test"
        workspace_dir = storage_utils.get_project_workspace_dir(user_id, project_id)
        extract_dir = os.path.join(workspace_dir, "extracted")
        src_dir = os.path.join(extract_dir, "src")
        os.makedirs(src_dir, exist_ok=True)

        with open(os.path.join(src_dir, "app.py"), "w", encoding="utf-8") as f:
            f.write("\n".join(f"line {i}" for i in range(1, 11)))

        outside_file = os.path.join(self.tmp_root, "outside_rag_test.txt")
        with open(outside_file, "w", encoding="utf-8") as f:
            f.write("SECRET_OUTSIDE")

        with self.TestingSessionLocal() as db:
            db.add(
                Project(
                    id=project_id,
                    task_id="task-rag-test",
                    user_id=user_id,
                    name="rag-repo",
                    source_type="zip",
                    status="completed",
                    extract_path=extract_dir,
                    files_json=json.dumps({"src/app.py": {"size": 600_000, "role": "Other", "imports": []}}),
                    graph_json=json.dumps({"nodes": [], "edges": []}),
                    repo_map="BLUEPRINT",
                )
            )
            db.commit()

        mock_index = MagicMock()
        mock_index.search_async = AsyncMock(return_value=[
            CodeChunk("src/app.py", "", 3, 5),
            CodeChunk("../../../outside_rag_test.txt", "", 1, 1),
        ])

        mock_gemini = AsyncMock(return_value=SimpleNamespace(text="Snippet received"))
        with patch("api.routes.client", object()), \
             patch("api.routes.VectorSearchIndex", return_value=mock_index), \
             patch("api.routes.call_gemini_async", new=mock_gemini):
            resp = self.client.post(
                "/api/chat",
                json={"session_id": project_id, "message": "what happens in app.py?", "context": {}},
                headers=headers,
            )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"reply": "Snippet received"})
        sent_contents = mock_gemini.call_args.kwargs["contents"][0]
        self.assertIn("line 3\nline 4\nline 5", sent_contents)
        self.assertNotIn("line 1\n", sent_contents)
        self.assertNotIn("SECRET_OUTSIDE", sent_contents)

    async def test_generate_project_docs_cache_and_force(self):
        user_id, _headers = self._signup_user("docs@example.com")
        project_id = "proj-docs-test"
        workspace_dir = storage_utils.get_project_workspace_dir(user_id, project_id)
        extract_dir = os.path.join(workspace_dir, "extracted")
        os.makedirs(extract_dir, exist_ok=True)

        with self.TestingSessionLocal() as db:
            project = Project(
                id=project_id,
                task_id="task-docs-test",
                user_id=user_id,
                name="docs-repo",
                source_type="zip",
                status="completed",
                extract_path=extract_dir,
                files_json="{}",
                repo_map="MAP",
                docs_markdown="cached docs",
            )
            db.add(project)
            db.commit()
            db.refresh(project)

            mock_gemini = AsyncMock(return_value=SimpleNamespace(text="fresh docs"))
            with patch.object(docs_service, "call_gemini_async", new=mock_gemini):
                cached = await docs_service.generate_project_docs(project, db, force=False)
                self.assertEqual(cached, "cached docs")
                mock_gemini.assert_not_awaited()

                regenerated = await docs_service.generate_project_docs(project, db, force=True)
                self.assertEqual(regenerated, "fresh docs")
                mock_gemini.assert_awaited_once()
                self.assertEqual(project.docs_markdown, "fresh docs")

    def test_status_returns_404_when_workspace_missing_or_project_deleted(self):
        user_id, headers = self._signup_user("status@example.com")
        project_id = "proj-status-test"
        task_id = "task-status-test"
        workspace_dir = storage_utils.get_project_workspace_dir(user_id, project_id)
        extract_dir = os.path.join(workspace_dir, "extracted")
        os.makedirs(extract_dir, exist_ok=True)

        with self.TestingSessionLocal() as db:
            db.add(
                Project(
                    id=project_id,
                    task_id=task_id,
                    user_id=user_id,
                    name="status-repo",
                    source_type="zip",
                    status="completed",
                    message="Processing complete",
                    extract_path=extract_dir,
                    graph_json=json.dumps({"nodes": [], "edges": []}),
                    files_json=json.dumps({}),
                    file_tree_json=json.dumps([]),
                    audit_results_json=json.dumps({}),
                )
            )
            db.commit()

        res_ok = self.client.get(f"/api/status/{task_id}", headers=headers)
        self.assertEqual(res_ok.status_code, 200)

        # Workspace removed from disk -> 404
        shutil.rmtree(workspace_dir)
        res_missing_ws = self.client.get(f"/api/status/{task_id}", headers=headers)
        self.assertEqual(res_missing_ws.status_code, 404)

        # Project deleted from DB -> 404
        with self.TestingSessionLocal() as db:
            proj = db.get(Project, project_id)
            db.delete(proj)
            db.commit()

        res_deleted = self.client.get(f"/api/status/{task_id}", headers=headers)
        self.assertEqual(res_deleted.status_code, 404)

    async def test_call_gemini_audit_returns_none_without_client(self):
        with patch.object(ai_service, "client", None):
            result = await ai_service.call_gemini_audit_async(["sample code"])
            self.assertIsNone(result)

            batch_result = await ai_service.process_audit_batch([{"path": "a.py", "content": "eval('1')"}])
            self.assertEqual(batch_result, [])

    def test_cors_allows_configured_origin_with_credentials(self):
        resp = self.client.options(
            "/api/status/nonexistent",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(resp.headers.get("access-control-allow-origin"), "http://localhost:3000")
        self.assertEqual(resp.headers.get("access-control-allow-credentials"), "true")


if __name__ == "__main__":
    unittest.main()
