import json
import os
import shutil
import sqlite3
import tempfile
import unittest

from services.audit_service import (
    scan_dangerous_patterns_ast,
    scan_file_content,
    scan_js_ts,
    scan_python_ast,
)
from services.parser_service import process_file_task
from utils import cache


class TestMultiLangAuditTriage(unittest.TestCase):
    def test_python_ast_triage_dangerous_and_safe_calls(self):
        unsafe_py = """import os, pickle, subprocess, yaml

eval("1+1")
exec("x = 2")
os.system("ls")
pickle.loads(b"data")
subprocess.run("ls -la", shell=True)
yaml.load(raw_yaml)
"""
        res = scan_file_content("app.py", unsafe_py)
        self.assertTrue(res["is_suspicious"])
        self.assertTrue(res["has_dangerous_functions"])
        details_joined = "\n".join(res["details"])
        for expected in ("eval", "exec", "os.system", "pickle.loads", "subprocess.run", "yaml.load"):
            self.assertIn(expected, details_joined)

        # Safe equivalents must NOT be flagged as dangerous functions.
        safe_py = """import subprocess, yaml

subprocess.run(["ls", "-la"])
subprocess.check_output(["echo", "ok"])
a = yaml.safe_load(raw_yaml)
b = yaml.load(raw_yaml, Loader=yaml.SafeLoader)
c = yaml.load(raw_yaml, Loader=yaml.CSafeLoader)
"""
        safe_res = scan_file_content("safe.py", safe_py)
        self.assertFalse(safe_res["has_dangerous_functions"])
        self.assertFalse(safe_res["is_suspicious"])
        self.assertEqual(safe_res["details"], [])

        # Backward-compatible helper works identically.
        self.assertGreaterEqual(len(scan_python_ast("eval('x')")), 1)

    def test_js_ts_tsx_ast_triage_and_unrelated_exec_immunity(self):
        unsafe_tsx = """import { execSync } from 'node:child_process';
const cp = require('child_process');

eval("alert(1)");
const fn = new Function("a", "return a");
cp.exec("whoami");
execSync("id");
cp.spawn("sh", [], { shell: true });
document.write("<p>hi</p>");
el.innerHTML = userInput;

export function Card({ html }: { html: string }) {
  return <div dangerouslySetInnerHTML={{ __html: html }} />;
}
"""
        res = scan_file_content("Card.tsx", unsafe_tsx)
        self.assertTrue(res["is_suspicious"])
        self.assertTrue(res["has_dangerous_functions"])
        joined = "\n".join(res["details"])
        for marker in ("eval", "new Function", "exec", "execSync", "spawn", "document.write", "innerHTML", "dangerouslySetInnerHTML"):
            self.assertIn(marker, joined)

        # Regex .exec() without child_process import must NOT trigger.
        safe_js = """const re = /abc/g;
const match = re.exec("abcdef");
"""
        safe_res = scan_file_content("parser.js", safe_js)
        self.assertFalse(safe_res["has_dangerous_functions"])
        self.assertFalse(safe_res["is_suspicious"])

        # Backward-compatible helper works identically.
        self.assertGreaterEqual(len(scan_js_ts("el.outerHTML = x;")), 1)

    def test_java_ast_triage(self):
        unsafe_java = """import java.io.ObjectInputStream;
import javax.script.ScriptEngine;

public class UnsafeRunner {
    public void run(ObjectInputStream ois, ScriptEngine engine) throws Exception {
        Runtime.getRuntime().exec("id");
        new ProcessBuilder("sh");
        new ObjectInputStream(null);
        ois.readObject();
        engine.eval("1 + 1");
    }
}
"""
        res = scan_file_content("UnsafeRunner.java", unsafe_java)
        self.assertTrue(res["is_suspicious"])
        self.assertTrue(res["has_dangerous_functions"])
        joined = "\n".join(res["details"])
        for marker in ("Runtime.exec", "ProcessBuilder", "ObjectInputStream", "readObject", "ScriptEngine.eval"):
            self.assertIn(marker, joined)

    def test_c_cpp_ast_triage_and_cpp_header_promotion(self):
        unsafe_c = """#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void f(char *dst, const char *src) {
    char buf[16];
    gets(buf);
    strcpy(dst, src);
    sprintf(buf, "%s", src);
    popen("ls", "r");
    system("id");
}
"""
        c_res = scan_file_content("unsafe.c", unsafe_c)
        self.assertTrue(c_res["has_dangerous_functions"])
        c_joined = "\n".join(c_res["details"])
        for fn in ("gets", "strcpy", "sprintf", "popen", "system"):
            self.assertIn(fn, c_joined)

        cpp_header = """#pragma once
#include <cstdlib>

class Runner {
public:
    void execCmd() {
        std::system("id");
    }
};
"""
        hdr_res = scan_file_content("runner.h", cpp_header, language="cpp")
        self.assertTrue(hdr_res["has_dangerous_functions"])
        self.assertIn("std::system", "\n".join(hdr_res["details"]))

        # Verify process_file_task promotes .h -> cpp and passes language="cpp" to audit_service.
        tmp_dir = tempfile.mkdtemp()
        try:
            hdr_path = os.path.join(tmp_dir, "runner.h")
            with open(hdr_path, "w", encoding="utf-8") as f:
                f.write(cpp_header)
            task_res = process_file_task(("runner.h", hdr_path))
            self.assertEqual(task_res["language"], "cpp")
            self.assertTrue(task_res["audit_flags"]["has_dangerous_functions"])
            self.assertIn("std::system", "\n".join(task_res["audit_flags"]["details"]))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_go_ast_triage(self):
        unsafe_go = """package main

import (
    osexec "os/exec"
    "unsafe"
    "html/template"
    "crypto/tls"
)

func run(p *int) {
    _ = osexec.Command("sh", "-c", "id")
    _ = unsafe.Pointer(p)
    _ = template.HTML("<b>x</b>")
    _ = &tls.Config{InsecureSkipVerify: true}
}
"""
        res = scan_file_content("main.go", unsafe_go)
        self.assertTrue(res["is_suspicious"])
        self.assertTrue(res["has_dangerous_functions"])
        joined = "\n".join(res["details"])
        for marker in ("osexec.Command", "unsafe.Pointer", "template.HTML", "InsecureSkipVerify"):
            self.assertIn(marker, joined)

    def test_comment_and_string_immunity_all_7_languages(self):
        cases = [
            (
                "clean.py",
                '''"""
eval("x")
os.system("ls")
subprocess.run("id", shell=True)
"""
# pickle.loads(b"123")
msg = "eval('x'); exec('y')"
def safe():
    return msg
''',
            ),
            (
                "clean.js",
                """// eval("x"); new Function("x");
/* const cp = require('child_process'); cp.exec("id"); */
const msg = "el.innerHTML = x; document.write('y')";
""",
            ),
            (
                "clean.tsx",
                """// <div dangerouslySetInnerHTML={{__html: x}} />
const s = "eval('1'); innerHTML = 'x'";
export function Safe() { return <div>{s}</div>; }
""",
            ),
            (
                "Clean.java",
                """// Runtime.getRuntime().exec("id");
/* new ProcessBuilder("sh"); new ObjectInputStream(null); */
public class Clean {
    String s = "Runtime.getRuntime().exec(\\"id\\")";
}
""",
            ),
            (
                "clean.c",
                """// system("id"); strcpy(a, b);
/* gets(buf); sprintf(buf, "%s", x); */
const char *s = "popen(\\"ls\\", \\"r\\")";
""",
            ),
            (
                "clean.cpp",
                """// std::system("id");
const char *s = R"(strcpy(a, b); system("ls");)";
""",
            ),
            (
                "clean.go",
                """package main
// exec.Command("sh")
/* unsafe.Pointer(p); InsecureSkipVerify: true */
const s = `template.HTML("x"); exec.Command("sh")`
""",
            ),
        ]

        for fname, code in cases:
            with self.subTest(fname=fname):
                res = scan_file_content(fname, code)
                self.assertFalse(res["has_dangerous_functions"], f"False positive in {fname}: {res['details']}")
                self.assertFalse(res["is_suspicious"], f"Unexpected suspicious flag in {fname}: {res['details']}")

    def test_secrets_and_high_risk_keywords_preserved(self):
        secret_code = 'API_KEY = "sk_test_1234567890abcdef"\n'
        secret_res = scan_file_content("config.py", secret_code)
        self.assertTrue(secret_res["has_secrets"])
        self.assertTrue(secret_res["is_suspicious"])

        kw_code = "// TODO: bypass auth check before release\n"
        kw_res = scan_file_content("auth.ts", kw_code)
        self.assertTrue(kw_res["has_high_risk_keywords"])
        self.assertFalse(kw_res["has_dangerous_functions"])
        self.assertTrue(kw_res["is_suspicious"])

        # Oversized / unsupported fallback returns [] safely.
        self.assertEqual(scan_dangerous_patterns_ast("README.md", "eval('1')"), [])

    def test_versioned_audit_cache_isolation(self):
        tmp_dir = tempfile.mkdtemp()
        orig_db_path = cache.DB_PATH
        try:
            cache.DB_PATH = os.path.join(tmp_dir, "test_audit_cache.db")
            cache.init_db()

            sample_hash = "abc123deadbeef"
            v2_payload = {"file_path": "a.py", "is_safe": False, "findings": [{"severity": "High"}]}
            cache.set_cached_audit(sample_hash, v2_payload)

            # Verify stored under versioned key v2-treesitter:<hash>.
            conn = sqlite3.connect(cache.DB_PATH)
            rows = conn.execute("SELECT file_hash, audit_json FROM audit_results").fetchall()
            conn.close()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][0], f"{cache.AUDIT_CACHE_VERSION}:{sample_hash}")
            self.assertEqual(cache.get_cached_audit(sample_hash), v2_payload)

            # Legacy unversioned and v1 rows must NOT match v2-treesitter lookups.
            legacy_hash = "legacy999"
            conn = sqlite3.connect(cache.DB_PATH)
            conn.execute(
                "INSERT INTO audit_results (file_hash, audit_json) VALUES (?, ?)",
                (legacy_hash, json.dumps({"file_path": "old.py", "is_safe": True, "findings": []})),
            )
            conn.execute(
                "INSERT INTO audit_results (file_hash, audit_json) VALUES (?, ?)",
                (f"v1:{legacy_hash}", json.dumps({"file_path": "v1.py", "is_safe": True, "findings": []})),
            )
            conn.commit()
            conn.close()

            self.assertIsNone(cache.get_cached_audit(legacy_hash))
            self.assertIsNotNone(cache.get_cached_audit(legacy_hash, version="v1"))

            # Explicit future version isolates cleanly from v2-treesitter.
            v3_payload = {"file_path": "a.py", "is_safe": True, "findings": []}
            cache.set_cached_audit(sample_hash, v3_payload, version="v3-test")
            self.assertEqual(cache.get_cached_audit(sample_hash, version="v3-test"), v3_payload)
            self.assertEqual(cache.get_cached_audit(sample_hash), v2_payload)
        finally:
            cache.DB_PATH = orig_db_path
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
