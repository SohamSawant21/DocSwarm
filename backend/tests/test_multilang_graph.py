import io
import json
import os
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import uuid
import zipfile

import chromadb
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from db.database import Base, get_db
from main import app
from services import ai_service
from services.graph_service import analyze_directory
from services.intelligence_service import compute_blast_radius, detect_orphan_candidates
from services.parser_service import chunk_file, chunk_file_semantic
from services.treesitter_service import extract_file_ast_info
import utils.storage as storage_utils


def _write_repo_files(root_dir: str, files: dict[str, str]) -> None:
    for rel_path, content in files.items():
        full_path = os.path.join(root_dir, rel_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)


def _build_in_memory_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, content in files.items():
            zf.writestr(path, content)
    return buf.getvalue()


class TestMultiLangGraphAndChunking(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_python_relative_and_absolute_imports_and_comment_immunity(self):
        _write_repo_files(
            self.tmp_dir,
            {
                "pkg/__init__.py": "VERSION = '1.0'\n",
                "pkg/utils.py": "def fn():\n    return 1\n",
                "pkg/sub/__init__.py": "",
                "pkg/sub/helper.py": "def help_fn():\n    return 2\n",
                "pkg/sub/worker.py": (
                    "# from . import fake_comment\n"
                    "from .. import utils\n"
                    "from . import helper\n"
                    "from ..utils import fn\n"
                    'NOTE = "import fake_string"\n'
                ),
            },
        )

        G, files_data, _chunks = analyze_directory(self.tmp_dir)
        edges = set(G.edges())

        self.assertIn(("pkg/sub/worker.py", "pkg/utils.py"), edges)
        self.assertIn(("pkg/sub/worker.py", "pkg/sub/helper.py"), edges)
        self.assertEqual(len([e for e in edges if e[0] == "pkg/sub/worker.py"]), 2)
        self.assertEqual(files_data["pkg/sub/worker.py"]["language"], "python")

        # Transient AST metadata must be stripped before returning files_data.
        for meta in files_data.values():
            self.assertNotIn("ast_imports", meta)
            self.assertNotIn("package_name", meta)
            self.assertNotIn("ast_language", meta)
            self.assertNotIn("symbols", meta)

    def test_typescript_js_imports_and_comment_immunity(self):
        _write_repo_files(
            self.tmp_dir,
            {
                "src/utils/format.ts": "export const fmt = (s: string) => s;\n",
                "src/utils/index.ts": "export * from './format';\n",
                "src/app.tsx": (
                    "/* import { bogus } from './ghost'; */\n"
                    "import { fmt } from '@/utils';\n"
                    'const msg = "import x from \'./also-ghost\'";\n'
                    "export function App() { return <div>{fmt('hi')}</div>; }\n"
                ),
            },
        )

        G, files_data, _chunks = analyze_directory(self.tmp_dir)
        edges = set(G.edges())

        self.assertIn(("src/utils/index.ts", "src/utils/format.ts"), edges)
        self.assertIn(("src/app.tsx", "src/utils/index.ts"), edges)
        self.assertEqual(len(edges), 2)
        self.assertEqual(files_data["src/app.tsx"]["language"], "typescript")

    def test_java_package_static_wildcard_blast_radius_and_orphans(self):
        _write_repo_files(
            self.tmp_dir,
            {
                "src/com/acme/Main.java": (
                    "package com.acme;\n"
                    "import java.util.List;\n"
                    "import com.acme.service.AuthService;\n"
                    "public class Main {\n"
                    "    public static void main(String[] args) { new AuthService(); }\n"
                    "}\n"
                ),
                "src/com/acme/service/AuthService.java": (
                    "package com.acme.service;\n"
                    "import com.acme.model.*;\n"
                    "import static com.acme.model.User.DEFAULT_ROLE;\n"
                    "public class AuthService {\n"
                    "    public String role() { return DEFAULT_ROLE; }\n"
                    "}\n"
                ),
                "src/com/acme/model/User.java": (
                    "package com.acme.model;\n"
                    "public class User {\n"
                    '    public static final String DEFAULT_ROLE = "USER";\n'
                    "}\n"
                ),
                "src/com/acme/service/AuthServiceTest.java": (
                    "package com.acme.service;\n"
                    "public class AuthServiceTest {}\n"
                ),
            },
        )

        G, files_data, _chunks = analyze_directory(self.tmp_dir)
        edges = set(G.edges())

        self.assertIn(("src/com/acme/Main.java", "src/com/acme/service/AuthService.java"), edges)
        self.assertIn(("src/com/acme/service/AuthService.java", "src/com/acme/model/User.java"), edges)
        self.assertEqual(len(edges), 2)

        blast = compute_blast_radius(G, files_data, "src/com/acme/model/User.java")
        self.assertEqual(blast["direct_dependents_count"], 1)
        self.assertEqual(blast["transitive_dependents_count"], 1)
        self.assertEqual(blast["direct_dependents"][0]["file_path"], "src/com/acme/service/AuthService.java")
        self.assertEqual(blast["transitive_dependents"][0]["file_path"], "src/com/acme/Main.java")
        self.assertEqual(blast["transitive_dependents"][0]["hop_distance"], 2)

        orphans = {o["file_path"] for o in detect_orphan_candidates(G, files_data)}
        self.assertNotIn("src/com/acme/Main.java", orphans)
        self.assertNotIn("src/com/acme/service/AuthServiceTest.java", orphans)

    def test_c_cpp_header_resolution_and_blast_radius(self):
        _write_repo_files(
            self.tmp_dir,
            {
                "include/engine/math.h": (
                    "#pragma once\n"
                    "int add(int a, int b);\n"
                ),
                "include/engine/core.hpp": (
                    "#pragma once\n"
                    '#include "math.h"\n'
                    "#include <vector>\n"
                    "class Core { public: int run(); };\n"
                ),
                "src/core.cpp": (
                    '#include "engine/core.hpp"\n'
                    "int Core::run() { return add(1, 2); }\n"
                ),
                "src/main.cpp": (
                    "#include <iostream>\n"
                    '#include "engine/core.hpp"\n'
                    "int main() { Core c; return c.run(); }\n"
                ),
            },
        )

        G, files_data, _chunks = analyze_directory(self.tmp_dir)
        edges = set(G.edges())

        self.assertIn(("include/engine/core.hpp", "include/engine/math.h"), edges)
        self.assertIn(("src/core.cpp", "include/engine/core.hpp"), edges)
        self.assertIn(("src/main.cpp", "include/engine/core.hpp"), edges)
        self.assertEqual(len(edges), 3)
        self.assertEqual(files_data["include/engine/math.h"]["language"], "c")

        blast = compute_blast_radius(G, files_data, "include/engine/math.h")
        impacted = {n["file_path"]: n["hop_distance"] for n in blast["direct_dependents"] + blast["transitive_dependents"]}
        self.assertEqual(impacted["include/engine/core.hpp"], 1)
        self.assertEqual(impacted["src/main.cpp"], 2)
        self.assertEqual(impacted["src/core.cpp"], 2)

    def test_go_mod_package_resolution_blast_radius_and_orphans(self):
        _write_repo_files(
            self.tmp_dir,
            {
                "go.mod": "module github.com/acme/demo\n\ngo 1.22\n",
                "cmd/app/main.go": (
                    "package main\n"
                    'import (\n'
                    '    "fmt"\n'
                    '    "net/http"\n'
                    '    "github.com/acme/demo/internal/auth"\n'
                    ")\n"
                    "func main() { fmt.Println(http.MethodGet); auth.Login() }\n"
                ),
                "internal/auth/auth.go": (
                    "package auth\n"
                    'import "github.com/acme/demo/internal/db"\n'
                    "func Login() { db.Query() }\n"
                ),
                "internal/db/db.go": (
                    "package db\n"
                    "func Query() {}\n"
                ),
                "internal/auth/auth_test.go": (
                    "package auth\n"
                    'import "testing"\n'
                    "func TestLogin(t *testing.T) {}\n"
                ),
            },
        )

        G, files_data, _chunks = analyze_directory(self.tmp_dir)
        edges = set(G.edges())

        self.assertIn(("cmd/app/main.go", "internal/auth/auth.go"), edges)
        self.assertIn(("internal/auth/auth.go", "internal/db/db.go"), edges)
        self.assertEqual(len(edges), 2)

        blast = compute_blast_radius(G, files_data, "internal/db/db.go")
        self.assertEqual(blast["direct_dependents"][0]["file_path"], "internal/auth/auth.go")
        self.assertEqual(blast["transitive_dependents"][0]["file_path"], "cmd/app/main.go")
        self.assertEqual(blast["transitive_dependents"][0]["hop_distance"], 2)

        orphans = {o["file_path"] for o in detect_orphan_candidates(G, files_data)}
        self.assertNotIn("cmd/app/main.go", orphans)
        self.assertNotIn("go.mod", orphans)
        self.assertNotIn("internal/auth/auth_test.go", orphans)

    def test_ast_semantic_chunking_boundaries_merge_and_oversized_split(self):
        # 1. Python decorated function + class + tiny adjacent helpers merged
        py_src = (
            "import os\n"
            "import sys\n\n"
            "def tiny_a():\n"
            "    return 1\n\n"
            "def tiny_b():\n"
            "    return 2\n\n"
            "@route('/items')\n"
            "def list_items():\n"
            "    return [tiny_a(), tiny_b()]\n\n"
            "@dataclass\n"
            "class Repo:\n"
            "    name: str\n"
            "    def get_name(self):\n"
            "        return self.name\n"
        )
        py_info = extract_file_ast_info("app.py", py_src)
        py_chunks = chunk_file_semantic(py_src, "app.py", py_info["symbols"])
        lines = py_src.splitlines()
        self.assertGreaterEqual(len(py_chunks), 1)
        for ch in py_chunks:
            self.assertGreaterEqual(ch.start_line, 1)
            self.assertLessEqual(ch.end_line, len(lines))
            self.assertEqual(ch.content, "\n".join(lines[ch.start_line - 1:ch.end_line]))
        # Tiny helpers should have been merged rather than producing separate 2-line chunks
        self.assertLessEqual(len(py_chunks), 2)

        # 2. Oversized function (> 80 lines) splits cleanly into <= 80-line chunks
        body_lines = "\n".join(f"    x += {i}" for i in range(1, 96))
        big_ts = f"export function giant(): number {{\n    let x = 0;\n{body_lines}\n    return x;\n}}\n"
        ts_info = extract_file_ast_info("giant.ts", big_ts)
        ts_chunks = chunk_file_semantic(big_ts, "giant.ts", ts_info["symbols"], max_chunk_lines=80)
        ts_lines = big_ts.splitlines()
        self.assertGreaterEqual(len(ts_chunks), 2)
        for ch in ts_chunks:
            self.assertLessEqual(ch.end_line - ch.start_line + 1, 80)
            self.assertEqual(ch.content, "\n".join(ts_lines[ch.start_line - 1:ch.end_line]))

        # 3. Java methods keep clean boundaries when class exceeds max_chunk_lines
        methods = "\n".join(
            f"    public int m{i}() {{\n        return {i};\n    }}" for i in range(1, 30)
        )
        java_src = f"public class BigService {{\n{methods}\n}}\n"
        java_info = extract_file_ast_info("BigService.java", java_src)
        java_chunks = chunk_file_semantic(java_src, "BigService.java", java_info["symbols"], max_chunk_lines=40)
        java_lines = java_src.splitlines()
        self.assertGreater(len(java_chunks), 1)
        for ch in java_chunks:
            self.assertLessEqual(ch.end_line - ch.start_line + 1, 40)
            self.assertEqual(ch.content, "\n".join(java_lines[ch.start_line - 1:ch.end_line]))

        # 4. Unsupported markdown file falls back to chunk_file
        md_text = "\n".join(f"Line {i}" for i in range(1, 70))
        md_info = extract_file_ast_info("README.md", md_text)
        self.assertFalse(md_info["used_treesitter"])
        self.assertEqual(
            [(c.start_line, c.end_line) for c in chunk_file_semantic(md_text, "README.md", md_info["symbols"])],
            [(c.start_line, c.end_line) for c in chunk_file("README.md", md_text)],
        )


class TestMultiLangTelemetryAPI(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp_root = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp_root, "test_multilang_api.db")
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

        self.TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.test_engine)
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

    def test_upload_records_language_breakdown_telemetry_and_pool_threshold(self):
        signup_resp = self.client.post(
            "/api/auth/signup",
            json={
                "email": "polyglot@example.com",
                "password": "StrongPassword123!",
                "full_name": "Polyglot User",
            },
        )
        self.assertEqual(signup_resp.status_code, 201)
        headers = {"Authorization": f"Bearer {signup_resp.json()['access_token']}"}

        # Include > 8 files so ProcessPoolExecutor path is also exercised on Windows.
        zip_bytes = _build_in_memory_zip({
            "app.py": "import helper\n",
            "helper.py": "def ok():\n    return 1\n",
            "src/com/acme/Main.java": "package com.acme;\nimport com.acme.User;\npublic class Main {}\n",
            "src/com/acme/User.java": "package com.acme;\npublic class User {}\n",
            "go.mod": "module github.com/acme/poly\n",
            "cmd/main.go": 'package main\nimport "github.com/acme/poly/pkg"\nfunc main() { pkg.Run() }\n',
            "pkg/run.go": "package pkg\nfunc Run() {}\n",
            "include/math.h": "#pragma once\nint add(int a, int b);\n",
            "src/calc.cpp": '#include "math.h"\nint calc() { return add(1, 2); }\n',
        })

        ephemeral = chromadb.EphemeralClient()
        isolated_collection = ephemeral.get_or_create_collection(name=f"test_poly_{uuid.uuid4().hex}")

        with patch.object(ai_service, "collection", isolated_collection), \
             patch.object(ai_service, "client", None), \
             patch.object(ai_service, "get_embeddings_async", new=AsyncMock(side_effect=lambda texts: [[0.1] * 768 for _ in texts])), \
             patch("utils.cache.get_cached_audit", return_value=None), \
             patch("utils.cache.set_cached_audit", new=MagicMock()):
            upload_resp = self.client.post(
                "/api/upload",
                files={"file": ("polyglot.zip", zip_bytes, "application/zip")},
                headers=headers,
            )
            self.assertEqual(upload_resp.status_code, 200)
            project_id = upload_resp.json()["session_id"]
            task_id = upload_resp.json()["task_id"]

            status_resp = self.client.get(f"/api/status/{task_id}", headers=headers)
            self.assertEqual(status_resp.status_code, 200)
            self.assertEqual(status_resp.json()["status"], "completed")

        intel_resp = self.client.get(f"/api/projects/{project_id}/intelligence", headers=headers)
        self.assertEqual(intel_resp.status_code, 200)
        body = intel_resp.json()
        telemetry = body["telemetry"]
        self.assertEqual(telemetry["total_files_parsed"], 9)
        self.assertEqual(telemetry["total_edges_resolved"], 4)
        self.assertEqual(
            telemetry["language_breakdown"],
            {
                "go": 2,
                "java": 2,
                "python": 2,
                "c": 1,
                "config": 1,
                "cpp": 1,
            },
        )


if __name__ == "__main__":
    unittest.main()
