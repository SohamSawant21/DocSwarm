import io
import json
import os
import shutil
import tempfile
import unittest
import uuid
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import chromadb
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker

from db.database import Base, ensure_project_intelligence_columns, get_db
from db.models import Project
from main import app
from services import ai_service, github_service
from services.intelligence_service import (
    analyze_graph_intelligence,
    format_intelligence_summary_for_prompt,
)
import utils.storage as storage_utils


def _build_in_memory_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, content in files.items():
            zf.writestr(path, content)
    return buf.getvalue()


class TestIntelligenceAPI(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp_root = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp_root, "test_intelligence_api.db")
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

    def test_zero_downtime_sqlite_migration_idempotent(self):
        legacy_db_path = os.path.join(self.tmp_root, "legacy_pre_g2.db")
        legacy_engine = create_engine(
            f"sqlite:///{legacy_db_path}",
            connect_args={"check_same_thread": False},
        )
        try:
            with legacy_engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        CREATE TABLE projects (
                            id VARCHAR(36) PRIMARY KEY,
                            task_id VARCHAR(36) NOT NULL,
                            user_id VARCHAR(36) NOT NULL,
                            name VARCHAR(255) NOT NULL,
                            source_type VARCHAR(20) NOT NULL,
                            status VARCHAR(32) NOT NULL
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        """
                        INSERT INTO projects (id, task_id, user_id, name, source_type, status)
                        VALUES ('p1', 't1', 'u1', 'legacy-repo', 'zip', 'completed')
                        """
                    )
                )

            cols_before = {col["name"] for col in inspect(legacy_engine).get_columns("projects")}
            self.assertNotIn("intelligence_json", cols_before)
            self.assertNotIn("telemetry_json", cols_before)

            ensure_project_intelligence_columns(legacy_engine)
            cols_after = {col["name"] for col in inspect(legacy_engine).get_columns("projects")}
            self.assertIn("intelligence_json", cols_after)
            self.assertIn("telemetry_json", cols_after)

            # Second run must be a safe no-op
            ensure_project_intelligence_columns(legacy_engine)

            with legacy_engine.connect() as conn:
                row = conn.execute(
                    text("SELECT id, name, status, intelligence_json, telemetry_json FROM projects WHERE id = 'p1'")
                ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual((row[0], row[1], row[2]), ("p1", "legacy-repo", "completed"))
            self.assertIsNone(row[3])
            self.assertIsNone(row[4])
        finally:
            legacy_engine.dispose()

    def test_zip_ingestion_persists_intelligence_and_telemetry(self):
        _user_id, headers = self._signup_user("ingest@example.com", "Ingest User")

        zip_bytes = _build_in_memory_zip({
            "a.py": "import b\n",
            "b.py": "import c\n",
            "c.py": "def run():\n    return eval('1 + 1')\n",
            "x.py": "import y\n",
            "y.py": "import x\n",
        })

        ephemeral = chromadb.EphemeralClient()
        isolated_collection = ephemeral.get_or_create_collection(name=f"test_g2_{uuid.uuid4().hex}")

        audit_json = json.dumps({
            "results": [
                {
                    "file_path": "c.py",
                    "is_safe": False,
                    "findings": [
                        {
                            "issue_type": "Dangerous Eval",
                            "severity": "Critical",
                            "location": "line 2",
                            "description": "eval execution",
                            "evidence": "eval('1 + 1')",
                            "remediation": "Remove eval",
                        }
                    ],
                }
            ]
        })
        mock_audit = AsyncMock(return_value=SimpleNamespace(text=audit_json))

        with patch.object(ai_service, "collection", isolated_collection), \
             patch.object(ai_service, "client", object()), \
             patch.object(ai_service, "get_embeddings_async", new=AsyncMock(side_effect=lambda texts: [[0.1] * 768 for _ in texts])), \
             patch.object(ai_service, "call_gemini_audit_async", new=mock_audit), \
             patch("utils.cache.get_cached_audit", return_value=None), \
             patch("utils.cache.set_cached_audit", new=MagicMock()):
            upload_resp = self.client.post(
                "/api/upload",
                files={"file": ("g2-demo.zip", zip_bytes, "application/zip")},
                headers=headers,
            )
            self.assertEqual(upload_resp.status_code, 200)
            upload_data = upload_resp.json()
            task_id = upload_data["task_id"]
            project_id = upload_data["session_id"]

            status_resp = self.client.get(f"/api/status/{task_id}", headers=headers)
            self.assertEqual(status_resp.status_code, 200)
            self.assertEqual(status_resp.json()["status"], "completed")

        intel_resp = self.client.get(f"/api/projects/{project_id}/intelligence", headers=headers)
        self.assertEqual(intel_resp.status_code, 200)
        intel_body = intel_resp.json()

        self.assertEqual(intel_body["project_id"], project_id)
        self.assertEqual(intel_body["project_name"], "g2-demo")

        intel = intel_body["intelligence"]
        self.assertEqual(intel["total_nodes"], 5)
        self.assertEqual(intel["total_edges"], 4)
        self.assertIn("health", intel)
        self.assertIn("cycles", intel)
        self.assertEqual(intel["cycles"]["scc_count"], 1)
        self.assertIn("bottlenecks", intel)
        self.assertIn("node_metrics", intel)
        self.assertTrue(intel["node_metrics"]["c.py"]["is_vulnerable"])
        self.assertTrue(intel["node_metrics"]["b.py"]["exposed_to_vulnerability"])
        self.assertTrue(intel["node_metrics"]["a.py"]["exposed_to_vulnerability"])

        telemetry = intel_body["telemetry"]
        self.assertIsNotNone(telemetry)
        self.assertEqual(telemetry["total_files_parsed"], 5)
        self.assertEqual(telemetry["total_edges_resolved"], 4)
        self.assertEqual(telemetry["static_triage_flagged"], 1)
        self.assertEqual(telemetry["static_triage_skipped"], 4)
        self.assertEqual(telemetry["audit_llm_files_analyzed"], 1)
        self.assertEqual(telemetry["audit_llm_batches"], 1)
        self.assertGreaterEqual(telemetry["duration_ms"], 0)
        self.assertEqual(
            set(telemetry["stage_durations_ms"].keys()),
            {"extract_and_parse", "index_embeddings", "audit", "intelligence"},
        )

        detail_resp = self.client.get(f"/api/projects/{project_id}", headers=headers)
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.json()
        self.assertIsNotNone(detail["intelligence"])
        self.assertIsNotNone(detail["telemetry"])
        self.assertEqual(detail["telemetry"]["total_files_parsed"], 5)

    def test_lazy_backfill_for_legacy_project_preserves_null_telemetry(self):
        user_id, headers = self._signup_user("legacy@example.com", "Legacy User")
        project_id = str(uuid.uuid4())

        graph_payload = {
            "nodes": [
                {"id": "a.py", "position": {"x": 0, "y": 0}, "data": {"label": "a.py"}, "type": "customNode"},
                {"id": "b.py", "position": {"x": 0, "y": 0}, "data": {"label": "b.py"}, "type": "customNode"},
                {"id": "c.py", "position": {"x": 0, "y": 0}, "data": {"label": "c.py"}, "type": "customNode"},
            ],
            "edges": [
                {"id": "e0", "source": "a.py", "target": "b.py", "animated": True},
                {"id": "e1", "source": "b.py", "target": "c.py", "animated": True},
            ],
        }
        files_payload = {
            "a.py": {"label": "a.py", "role": "Entry Points", "imports": ["b"]},
            "b.py": {"label": "b.py", "role": "Services & Utilities", "imports": ["c"]},
            "c.py": {"label": "c.py", "role": "Data Models & Persistence", "imports": []},
        }

        with self.TestingSessionLocal() as db:
            db.add(
                Project(
                    id=project_id,
                    task_id=str(uuid.uuid4()),
                    user_id=user_id,
                    name="legacy-proj",
                    source_type="zip",
                    status="completed",
                    graph_json=json.dumps(graph_payload),
                    files_json=json.dumps(files_payload),
                    file_tree_json="[]",
                    audit_results_json="{}",
                    intelligence_json=None,
                    telemetry_json=None,
                )
            )
            db.commit()

        resp = self.client.get(f"/api/projects/{project_id}/intelligence", headers=headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["project_id"], project_id)
        self.assertIsNone(data["telemetry"])
        self.assertEqual(data["intelligence"]["total_nodes"], 3)
        self.assertEqual(data["intelligence"]["total_edges"], 2)
        self.assertEqual(data["intelligence"]["health"]["grade"], "A")

        with self.TestingSessionLocal() as db:
            persisted = db.get(Project, project_id)
            self.assertIsNotNone(persisted.intelligence_json)
            self.assertIsNone(persisted.telemetry_json)

        detail_resp = self.client.get(f"/api/projects/{project_id}", headers=headers)
        self.assertEqual(detail_resp.status_code, 200)
        detail = detail_resp.json()
        self.assertIsNotNone(detail["intelligence"])
        self.assertIsNone(detail["telemetry"])

    def test_impact_endpoint_and_auth_tenant_isolation(self):
        user_a_id, headers_a = self._signup_user("owner@example.com", "Owner A")
        _user_b_id, headers_b = self._signup_user("other@example.com", "Other B")

        completed_id = str(uuid.uuid4())
        processing_id = str(uuid.uuid4())

        graph_payload = {
            "nodes": [
                {"id": "a.py", "data": {"label": "a.py"}},
                {"id": "b.py", "data": {"label": "b.py"}},
                {"id": "c.py", "data": {"label": "c.py"}},
            ],
            "edges": [
                {"id": "e0", "source": "a.py", "target": "b.py"},
                {"id": "e1", "source": "b.py", "target": "c.py"},
            ],
        }
        files_payload = {
            "a.py": {"label": "a.py", "role": "Entry Points", "imports": ["b"]},
            "b.py": {"label": "b.py", "role": "Routing & Controllers", "imports": ["c"]},
            "c.py": {"label": "c.py", "role": "Data Models & Persistence", "imports": []},
        }

        with self.TestingSessionLocal() as db:
            db.add(
                Project(
                    id=completed_id,
                    task_id=str(uuid.uuid4()),
                    user_id=user_a_id,
                    name="completed-proj",
                    source_type="zip",
                    status="completed",
                    graph_json=json.dumps(graph_payload),
                    files_json=json.dumps(files_payload),
                    file_tree_json="[]",
                    audit_results_json="{}",
                )
            )
            db.add(
                Project(
                    id=processing_id,
                    task_id=str(uuid.uuid4()),
                    user_id=user_a_id,
                    name="processing-proj",
                    source_type="zip",
                    status="processing",
                )
            )
            db.commit()

        # Blast radius for c.py
        impact_resp = self.client.get(
            f"/api/projects/{completed_id}/impact?filepath=c.py",
            headers=headers_a,
        )
        self.assertEqual(impact_resp.status_code, 200)
        impact = impact_resp.json()
        self.assertEqual(impact["target_file"], "c.py")
        self.assertEqual(impact["direct_dependents_count"], 1)
        self.assertEqual(impact["transitive_dependents_count"], 1)
        self.assertEqual(impact["direct_dependents"][0]["file_path"], "b.py")
        self.assertEqual(impact["transitive_dependents"][0]["file_path"], "a.py")
        self.assertEqual(impact["impact_percentage"], 66.67)
        self.assertEqual(
            impact["impacted_edges"],
            [
                {"source": "a.py", "target": "b.py"},
                {"source": "b.py", "target": "c.py"},
            ],
        )

        # Unknown file -> 404; whitespace filepath -> 400
        self.assertEqual(
            self.client.get(f"/api/projects/{completed_id}/impact?filepath=missing.py", headers=headers_a).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/projects/{completed_id}/impact?filepath=%20%20%20", headers=headers_a).status_code,
            400,
        )

        # Processing project -> 409
        self.assertEqual(
            self.client.get(f"/api/projects/{processing_id}/intelligence", headers=headers_a).status_code,
            409,
        )
        self.assertEqual(
            self.client.get(f"/api/projects/{processing_id}/impact?filepath=c.py", headers=headers_a).status_code,
            409,
        )

        # Unauthenticated -> 401
        self.assertEqual(
            self.client.get(f"/api/projects/{completed_id}/intelligence").status_code,
            401,
        )
        self.assertEqual(
            self.client.get(f"/api/projects/{completed_id}/impact?filepath=c.py").status_code,
            401,
        )

        # Cross-tenant -> 404
        self.assertEqual(
            self.client.get(f"/api/projects/{completed_id}/intelligence", headers=headers_b).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/projects/{completed_id}/impact?filepath=c.py", headers=headers_b).status_code,
            404,
        )

    async def test_github_service_forwards_download_duration_ms(self):
        mock_process_upload = AsyncMock()
        with patch.object(github_service, "download_github_repo", new=AsyncMock(return_value=None)), \
             patch("services.upload_service._update_project", new=MagicMock()), \
             patch("services.upload_service.process_upload_task", new=mock_process_upload):
            await github_service.process_github_task(
                task_id="t1",
                project_id="p1",
                user_id="u1",
                workspace_dir="ws",
                extract_dir="ext",
                zip_path="repo.zip",
                owner="octocat",
                repo="hello",
                session_factory=MagicMock(),
            )

        mock_process_upload.assert_awaited_once()
        self.assertIn("github_download_ms", mock_process_upload.call_args.kwargs)
        self.assertGreaterEqual(mock_process_upload.call_args.kwargs["github_download_ms"], 0)

    def test_format_intelligence_summary_for_prompt(self):
        self.assertEqual(format_intelligence_summary_for_prompt(None), "")
        self.assertEqual(format_intelligence_summary_for_prompt({}), "")

        import networkx as nx
        G = nx.DiGraph([
            ("app.py", "routes.py"),
            ("routes.py", "hub.py"),
            ("svc1.py", "hub.py"),
            ("svc2.py", "hub.py"),
            ("cyc_a.py", "cyc_b.py"),
            ("cyc_b.py", "cyc_a.py"),
        ])
        files_data = {
            "app.py": {"label": "app.py", "role": "Entry Points", "imports": ["routes"]},
            "routes.py": {"label": "routes.py", "role": "Routing & Controllers", "imports": ["hub"]},
            "svc1.py": {"label": "svc1.py", "role": "Services & Utilities", "imports": ["hub"]},
            "svc2.py": {"label": "svc2.py", "role": "Services & Utilities", "imports": ["hub"]},
            "hub.py": {"label": "hub.py", "role": "Data Models & Persistence", "imports": []},
            "cyc_a.py": {"label": "cyc_a.py", "role": "Services & Utilities", "imports": ["cyc_b"]},
            "cyc_b.py": {"label": "cyc_b.py", "role": "Services & Utilities", "imports": ["cyc_a"]},
        }
        audits = [
            {
                "file_path": "hub.py",
                "is_safe": False,
                "findings": [
                    {
                        "issue_type": "SQL Injection",
                        "severity": "Critical",
                        "location": "line 10",
                        "description": "Unsafe SQL",
                        "evidence": "cursor.execute(sql)",
                        "remediation": "Use params",
                    }
                ],
            }
        ]
        intel = analyze_graph_intelligence(G, files_data, audits)
        summary = format_intelligence_summary_for_prompt(
            intel,
            telemetry={
                "total_files_parsed": 7,
                "total_edges_resolved": 6,
                "static_triage_skipped": 6,
                "audit_cache_hits": 0,
                "audit_llm_calls_avoided": 6,
            },
        )
        self.assertIn("COMPUTED ARCHITECTURE INTELLIGENCE", summary)
        self.assertIn(f"{intel['health']['score']}/100 (Grade {intel['health']['grade']})", summary)
        self.assertIn("cyc_a.py -> cyc_b.py -> cyc_a.py", summary)
        self.assertIn("`hub.py`", summary)
        self.assertIn("fan_in=3", summary)
        self.assertIn("app.py -> routes.py -> hub.py", summary)
        self.assertLessEqual(len(summary), 2500)

        truncated = format_intelligence_summary_for_prompt(intel, max_chars=180)
        self.assertLessEqual(len(truncated), 180)
        self.assertTrue(truncated.endswith("...[TRUNCATED]"))

    def test_chat_grounding_injects_graph_intelligence(self):
        user_id, headers = self._signup_user("chatground@example.com", "Chat Ground")
        project_id = str(uuid.uuid4())
        workspace_dir = storage_utils.get_project_workspace_dir(user_id, project_id)
        extract_dir = os.path.join(workspace_dir, "extracted")
        os.makedirs(extract_dir, exist_ok=True)

        for fname, code in {
            "app.py": "import hub\n",
            "svc.py": "import hub\n",
            "hub.py": "import svc\n",
        }.items():
            with open(os.path.join(extract_dir, fname), "w", encoding="utf-8") as f:
                f.write(code)

        graph_payload = {
            "nodes": [
                {"id": "app.py", "data": {"label": "app.py"}},
                {"id": "svc.py", "data": {"label": "svc.py"}},
                {"id": "hub.py", "data": {"label": "hub.py"}},
            ],
            "edges": [
                {"id": "e0", "source": "app.py", "target": "hub.py"},
                {"id": "e1", "source": "svc.py", "target": "hub.py"},
                {"id": "e2", "source": "hub.py", "target": "svc.py"},
            ],
        }
        files_payload = {
            "app.py": {"label": "app.py", "role": "Entry Points", "imports": ["hub"], "size": 12},
            "svc.py": {"label": "svc.py", "role": "Services & Utilities", "imports": ["hub"], "size": 12},
            "hub.py": {"label": "hub.py", "role": "Data Models & Persistence", "imports": ["svc"], "size": 12},
        }

        with self.TestingSessionLocal() as db:
            db.add(
                Project(
                    id=project_id,
                    task_id=str(uuid.uuid4()),
                    user_id=user_id,
                    name="ground-repo",
                    source_type="zip",
                    status="completed",
                    extract_path=extract_dir,
                    graph_json=json.dumps(graph_payload),
                    files_json=json.dumps(files_payload),
                    file_tree_json="[]",
                    audit_results_json="{}",
                    repo_map="BLUEPRINT",
                )
            )
            db.commit()

        mock_gemini = AsyncMock(return_value=SimpleNamespace(text="Grounded reply"))
        with patch("api.routes.client", object()), \
             patch("api.routes.call_gemini_async", new=mock_gemini):
            resp = self.client.post(
                "/api/chat",
                json={"session_id": project_id, "message": "What are the architectural weaknesses?", "context": {}},
                headers=headers,
            )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"reply": "Grounded reply"})
        sent_prompt = mock_gemini.call_args.kwargs["contents"][0]
        sent_sys = mock_gemini.call_args.kwargs["system_instruction"]
        self.assertIn("COMPUTED ARCHITECTURE INTELLIGENCE", sent_prompt)
        self.assertIn("Health Score:", sent_prompt)
        self.assertIn("hub.py", sent_prompt)
        self.assertIn("svc.py", sent_prompt)
        self.assertIn("COMPUTED ARCHITECTURE INTELLIGENCE", sent_sys)


if __name__ == "__main__":
    unittest.main()
