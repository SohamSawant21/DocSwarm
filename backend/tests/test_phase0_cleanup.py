import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import networkx as nx
from fastapi.testclient import TestClient

import main as main_module
from main import app, cleanup_session
from services import ai_service, docs_service
from services.parser_service import chunk_file
from utils.models import CodeChunk
from utils.state import sessions, tasks


class TestPhase0Cleanup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.created_dirs = []
        self.created_sessions = []
        self.created_tasks = []

    def tearDown(self):
        for sid in self.created_sessions:
            sessions.pop(sid, None)
        for tid in self.created_tasks:
            tasks.pop(tid, None)
        for d in self.created_dirs:
            shutil.rmtree(d, ignore_errors=True)

    def test_chunk_file_no_redundant_trailing_chunk(self):
        # 90 lines with chunk_size=50, overlap=10 previously emitted a redundant 81..90 chunk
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
        mock_collection.get.return_value = {"ids": []}

        with patch.object(ai_service, "collection", mock_collection), \
             patch.object(ai_service, "get_embeddings_async", new=AsyncMock(return_value=[[0.1] * 768])):
            idx_zero = ai_service.VectorSearchIndex("sess-zero")
            res_zero = await idx_zero.search_async("find helper", top_k=8)
            self.assertEqual(res_zero, [])
            mock_collection.query.assert_not_called()

            idx_small = ai_service.VectorSearchIndex("sess-small")
            idx_small.chunk_count = 3
            mock_collection.query.return_value = {
                "metadatas": [[
                    {"file_path": "a.py", "start_line": 1, "end_line": 10},
                    {"file_path": "b.py", "start_line": 1, "end_line": 10},
                    {"file_path": "c.py", "start_line": 1, "end_line": 10},
                ]]
            }
            res_small = await idx_small.search_async("find helper", top_k=8)
            self.assertEqual(len(res_small), 3)
            mock_collection.query.assert_called_once()
            self.assertEqual(mock_collection.query.call_args.kwargs["n_results"], 3)

    def test_chat_with_repo_loads_rag_snippets_from_disk(self):
        tmp_dir = tempfile.mkdtemp()
        self.created_dirs.append(tmp_dir)

        src_dir = os.path.join(tmp_dir, "src")
        os.makedirs(src_dir, exist_ok=True)
        target_file = os.path.join(src_dir, "app.py")
        with open(target_file, "w", encoding="utf-8") as f:
            f.write("\n".join(f"line {i}" for i in range(1, 11)))

        outside_file = os.path.abspath(os.path.join(tmp_dir, "..", "outside_rag_test.txt"))
        with open(outside_file, "w", encoding="utf-8") as f:
            f.write("SECRET_OUTSIDE")

        try:
            mock_index = MagicMock()
            mock_index.search_async = AsyncMock(return_value=[
                CodeChunk("src/app.py", "", 3, 5),
                CodeChunk("../outside_rag_test.txt", "", 1, 1),
            ])

            session_id = "sess-rag-test"
            self.created_sessions.append(session_id)
            sessions[session_id] = {
                "extract_dir": tmp_dir,
                "tmpdirname": tmp_dir,
                "files": {"src/app.py": {"size": 600_000, "role": "Other", "imports": []}},
                "graph": nx.DiGraph(),
                "search_index": mock_index,
                "repo_map": "BLUEPRINT",
                "last_accessed": 9999999999.0,
            }

            mock_gemini = AsyncMock(return_value=SimpleNamespace(text="Snippet received"))
            with patch("api.routes.client", object()), \
                 patch("api.routes.call_gemini_async", new=mock_gemini):
                resp = self.client.post(
                    "/api/chat",
                    json={"session_id": session_id, "message": "what happens in app.py?", "context": {}},
                )

            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json(), {"reply": "Snippet received"})
            sent_contents = mock_gemini.call_args.kwargs["contents"][0]
            self.assertIn("line 3\nline 4\nline 5", sent_contents)
            self.assertNotIn("line 1\n", sent_contents)
            self.assertNotIn("SECRET_OUTSIDE", sent_contents)
        finally:
            if os.path.exists(outside_file):
                os.remove(outside_file)

    async def test_generate_project_docs_cache_and_force(self):
        tmp_dir = tempfile.mkdtemp()
        self.created_dirs.append(tmp_dir)

        session_id = "sess-docs-test"
        self.created_sessions.append(session_id)
        sessions[session_id] = {
            "extract_dir": tmp_dir,
            "files": {},
            "repo_map": "MAP",
            "docs": "cached docs",
        }

        mock_gemini = AsyncMock(return_value=SimpleNamespace(text="fresh docs"))
        with patch.object(docs_service, "call_gemini_async", new=mock_gemini):
            cached = await docs_service.generate_project_docs(session_id, force=False)
            self.assertEqual(cached, "cached docs")
            mock_gemini.assert_not_awaited()

            regenerated = await docs_service.generate_project_docs(session_id, force=True)
            self.assertEqual(regenerated, "fresh docs")
            mock_gemini.assert_awaited_once()
            self.assertEqual(sessions[session_id]["docs"], "fresh docs")

    def test_status_returns_404_when_session_evicted(self):
        tmp_dir = tempfile.mkdtemp()
        self.created_dirs.append(tmp_dir)

        # Case 1: Session evicted manually while task record still exists
        sid_manual = "sess-evict-manual"
        tid_manual = "task-evict-manual"
        self.created_sessions.append(sid_manual)
        self.created_tasks.append(tid_manual)

        sessions[sid_manual] = {"tmpdirname": tmp_dir}
        tasks[tid_manual] = {
            "status": "completed",
            "session_id": sid_manual,
            "result": {"session_id": sid_manual},
        }

        res_ok = self.client.get(f"/api/status/{tid_manual}")
        self.assertEqual(res_ok.status_code, 200)

        sessions.pop(sid_manual, None)
        res_expired = self.client.get(f"/api/status/{tid_manual}")
        self.assertEqual(res_expired.status_code, 404)
        self.assertEqual(res_expired.json()["detail"], "Session expired")

        # Case 2: cleanup_session removes matching task entries too
        tmp_dir_2 = tempfile.mkdtemp()
        sid_clean = "sess-evict-clean"
        tid_clean = "task-evict-clean"
        self.created_sessions.append(sid_clean)
        self.created_tasks.append(tid_clean)

        sessions[sid_clean] = {"tmpdirname": tmp_dir_2}
        tasks[tid_clean] = {
            "status": "completed",
            "session_id": sid_clean,
            "result": {"session_id": sid_clean},
        }
        with patch.object(main_module, "delete_session_chunks"):
            cleanup_session(sid_clean)

        self.assertNotIn(sid_clean, sessions)
        self.assertNotIn(tid_clean, tasks)
        res_after_cleanup = self.client.get(f"/api/status/{tid_clean}")
        self.assertEqual(res_after_cleanup.status_code, 404)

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
