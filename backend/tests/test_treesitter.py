import json
import pickle
import unittest

from services.treesitter_service import (
    EXTENSION_TO_LANGUAGE,
    MAX_AST_BYTES,
    detect_language,
    extract_file_ast_info,
    get_language,
    get_parser,
    parse_source,
)


class TestTreeSitterService(unittest.TestCase):
    def test_detect_language_case_insensitive_and_unsupported(self):
        self.assertEqual(detect_language("app/MAIN.PY"), "python")
        self.assertEqual(detect_language("src/Index.JSX"), "javascript")
        self.assertEqual(detect_language("src/mod.MJS"), "javascript")
        self.assertEqual(detect_language("src/mod.cjs"), "javascript")
        self.assertEqual(detect_language("src/types.TS"), "typescript")
        self.assertEqual(detect_language("src/App.TSX"), "tsx")
        self.assertEqual(detect_language("Auth.JAVA"), "java")
        self.assertEqual(detect_language("main.C"), "c")
        self.assertEqual(detect_language("header.H"), "c")
        self.assertEqual(detect_language("engine.CPP"), "cpp")
        self.assertEqual(detect_language("engine.hpp"), "cpp")
        self.assertEqual(detect_language("server.GO"), "go")

        self.assertIsNone(detect_language("README.md"))
        self.assertIsNone(detect_language("package.json"))
        self.assertIsNone(detect_language("notes.txt"))
        self.assertIsNone(detect_language(""))
        self.assertIn(".py", EXTENSION_TO_LANGUAGE)

    def test_lazy_parser_cache_and_unsupported_language(self):
        self.assertIsNotNone(get_language("python"))
        self.assertIs(get_language("python"), get_language("python"))
        self.assertIsNotNone(get_parser("python"))
        self.assertIs(get_parser("python"), get_parser("python"))
        self.assertIsNone(get_language("brainfuck"))
        self.assertIsNone(get_parser("brainfuck"))

        tree, raw_bytes = parse_source("brainfuck", "+++")
        self.assertIsNone(tree)
        self.assertEqual(raw_bytes, b"+++")

    def test_python_imports_and_decorated_symbols(self):
        code = """import os, sys as system
import json.decoder
from . import utils
from ..db.models import User, Post as BlogPost
from pkg.constants import *

@route("/login")
def login(req):
    return True

@dataclass
class AuthService:
    @staticmethod
    def verify():
        return True
"""
        info = extract_file_ast_info("api/auth.py", code)
        self.assertEqual(info["language"], "python")
        self.assertTrue(info["used_treesitter"])
        self.assertFalse(info["has_syntax_errors"])
        self.assertIsNone(info["package_name"])

        imports = info["imports"]
        self.assertEqual(
            [(i["raw"], i["kind"], i["is_relative"], i["level"], i["is_wildcard"]) for i in imports],
            [
                ("os", "import", False, 0, False),
                ("sys", "import", False, 0, False),
                ("json.decoder", "import", False, 0, False),
                ("", "from_import", True, 1, False),
                ("db.models", "from_import", True, 2, False),
                ("pkg.constants", "from_import", False, 0, True),
            ],
        )
        self.assertEqual(imports[3]["symbols"], ["utils"])
        self.assertEqual(imports[4]["symbols"], ["User", "Post"])
        self.assertEqual(imports[5]["symbols"], [])

        symbols = {(s["name"], s["kind"]): (s["start_line"], s["end_line"]) for s in info["symbols"]}
        self.assertEqual(symbols[("login", "function")], (7, 9))
        self.assertEqual(symbols[("AuthService", "class")], (11, 15))
        self.assertEqual(symbols[("verify", "method")], (13, 15))

    def test_javascript_typescript_tsx_extraction(self):
        ts_code = """import DefaultSvc, { alpha, beta as b } from './svc';
import * as ns from '../shared/ns';
import './polyfill';
export { helper } from './helpers';
export * from './all';
const fs = require('fs');
const tplMod = require(`./local-tpl`);
const dynamicIgnored = require(modName);
const lazy = import('./lazy');
const lazyDynamicIgnored = import(pathVar);

export interface UserProfile {
  id: string;
}

export type Role = 'admin' | 'user';

export enum Status {
  Active,
}

export abstract class BaseService {
  abstract run(): void;
}

class ImplService extends BaseService {
  execute() {
    return 1;
  }
}

export const arrowHandler = async () => {
  const nested = () => 2;
  return nested();
};
"""
        info = extract_file_ast_info("src/service.ts", ts_code)
        self.assertEqual(info["language"], "typescript")
        self.assertTrue(info["used_treesitter"])
        self.assertFalse(info["has_syntax_errors"])

        imports = info["imports"]
        self.assertEqual(
            [(i["raw"], i["kind"], i["is_relative"], i["is_wildcard"]) for i in imports],
            [
                ("./svc", "import", True, False),
                ("../shared/ns", "import", True, False),
                ("./polyfill", "import", True, False),
                ("./helpers", "reexport", True, False),
                ("./all", "reexport", True, True),
                ("fs", "require", False, False),
                ("./local-tpl", "require", True, False),
                ("./lazy", "dynamic_import", True, False),
            ],
        )
        self.assertEqual(imports[0]["symbols"], ["DefaultSvc", "alpha", "beta"])
        self.assertEqual(imports[1]["symbols"], ["ns"])
        self.assertEqual(imports[3]["symbols"], ["helper"])

        sym_kinds = {s["name"]: s["kind"] for s in info["symbols"]}
        self.assertEqual(sym_kinds["UserProfile"], "interface")
        self.assertEqual(sym_kinds["Role"], "type")
        self.assertEqual(sym_kinds["Status"], "enum")
        self.assertEqual(sym_kinds["BaseService"], "class")
        self.assertEqual(sym_kinds["ImplService"], "class")
        self.assertEqual(sym_kinds["execute"], "method")
        self.assertEqual(sym_kinds["arrowHandler"], "function")
        self.assertNotIn("nested", sym_kinds)

        # JSX/TSX check + JS CommonJS check
        tsx_code = """import React from 'react';
export function DashboardCard(): JSX.Element {
  return <div className="card">Hello</div>;
}
"""
        tsx_info = extract_file_ast_info("components/DashboardCard.tsx", tsx_code)
        self.assertEqual(tsx_info["language"], "tsx")
        self.assertFalse(tsx_info["has_syntax_errors"])
        self.assertEqual(tsx_info["imports"][0]["raw"], "react")
        self.assertEqual([(s["name"], s["kind"]) for s in tsx_info["symbols"]], [("DashboardCard", "function")])

        js_code = """const path = require('path');
export function greet() { return path.join('a', 'b'); }
"""
        js_info = extract_file_ast_info("legacy.mjs", js_code)
        self.assertEqual(js_info["language"], "javascript")
        self.assertEqual(js_info["imports"][0]["kind"], "require")
        self.assertEqual(js_info["imports"][0]["raw"], "path")

    def test_java_extraction(self):
        java_code = """package com.acme.auth;

import com.acme.models.User;
import static com.acme.crypto.Hash.sha256;
import com.acme.utils.*;

public interface Authenticator {
    boolean verify(User u);
}

public record TokenPair(String access, String refresh) {}

public class JwtAuthenticator implements Authenticator {
    public JwtAuthenticator() {}

    @Override
    public boolean verify(User u) {
        return true;
    }
}
"""
        info = extract_file_ast_info("src/main/java/com/acme/auth/JwtAuthenticator.java", java_code)
        self.assertEqual(info["language"], "java")
        self.assertTrue(info["used_treesitter"])
        self.assertFalse(info["has_syntax_errors"])
        self.assertEqual(info["package_name"], "com.acme.auth")

        self.assertEqual(
            [(i["raw"], i["kind"], i["symbols"], i["is_wildcard"]) for i in info["imports"]],
            [
                ("com.acme.models.User", "package_import", ["User"], False),
                ("com.acme.crypto.Hash.sha256", "package_import", ["sha256"], False),
                ("com.acme.utils", "package_import", [], True),
            ],
        )

        sym_kinds = {(s["name"], s["kind"]) for s in info["symbols"]}
        self.assertIn(("Authenticator", "interface"), sym_kinds)
        self.assertIn(("TokenPair", "class"), sym_kinds)
        self.assertIn(("JwtAuthenticator", "class"), sym_kinds)
        self.assertIn(("JwtAuthenticator", "method"), sym_kinds)
        self.assertIn(("verify", "method"), sym_kinds)

    def test_c_cpp_and_header_resilience(self):
        c_header = """#ifndef AUTH_H
#define AUTH_H
#include "types.h"
#include <stdint.h>

struct UserContext {
    int id;
};

enum AuthState {
    OK = 0,
    DENIED = 1
};

int check_token(struct UserContext *ctx);
#endif
"""
        c_info = extract_file_ast_info("include/auth.h", c_header)
        self.assertEqual(c_info["language"], "c")
        self.assertFalse(c_info["has_syntax_errors"])
        self.assertEqual(
            [(i["raw"], i["kind"], i["is_relative"]) for i in c_info["imports"]],
            [
                ("types.h", "local_include", True),
                ("stdint.h", "system_include", False),
            ],
        )
        self.assertEqual(
            [(s["name"], s["kind"]) for s in c_info["symbols"]],
            [("UserContext", "struct"), ("AuthState", "enum")],
        )

        cpp_header = """#pragma once
#include "base.hpp"
#include <vector>

namespace engine {
template <typename T>
class Repository {
public:
    T find(int id) { return T{}; }
};
}
"""
        hdr_info = extract_file_ast_info("include/repository.h", cpp_header)
        self.assertEqual(hdr_info["language"], "cpp")
        self.assertFalse(hdr_info["has_syntax_errors"])
        self.assertEqual(
            [(i["raw"], i["kind"], i["is_relative"]) for i in hdr_info["imports"]],
            [
                ("base.hpp", "local_include", True),
                ("vector", "system_include", False),
            ],
        )
        sym_map = {(s["name"], s["kind"]): s["start_line"] for s in hdr_info["symbols"]}
        self.assertIn(("engine", "namespace"), sym_map)
        self.assertEqual(sym_map[("Repository", "class")], 6)  # includes template<typename T>
        self.assertIn(("find", "function"), sym_map)

    def test_go_extraction(self):
        go_code = """package auth

import "fmt"

import (
    cfg "github.com/acme/app/config"
    . "github.com/acme/app/assert"
    _ "github.com/lib/pq"
    "./localpkg"
)

type User struct {
    ID string
}

type Store interface {
    Get(id string) User
}

type TokenID string

func (u *User) IsValid() bool {
    return u.ID != ""
}

func NewUser(id string) User {
    return User{ID: id}
}
"""
        info = extract_file_ast_info("internal/auth/service.go", go_code)
        self.assertEqual(info["language"], "go")
        self.assertTrue(info["used_treesitter"])
        self.assertFalse(info["has_syntax_errors"])
        self.assertEqual(info["package_name"], "auth")

        self.assertEqual(
            [(i["raw"], i["kind"], i["is_relative"], i["is_wildcard"]) for i in info["imports"]],
            [
                ("fmt", "package_import", False, False),
                ("github.com/acme/app/config", "package_import", False, False),
                ("github.com/acme/app/assert", "package_import", False, True),
                ("github.com/lib/pq", "package_import", False, False),
                ("./localpkg", "package_import", True, False),
            ],
        )

        self.assertEqual(
            [(s["name"], s["kind"]) for s in info["symbols"]],
            [
                ("User", "struct"),
                ("Store", "interface"),
                ("TokenID", "type"),
                ("IsValid", "method"),
                ("NewUser", "function"),
            ],
        )

    def test_comment_and_string_immunity_across_all_languages(self):
        cases = [
            (
                "fake.py",
                '''"""
import fake_docstring_mod
from fake import thing
"""
# import fake_comment_mod
x = "import fake_string_mod"
def real_fn():
    return x
''',
            ),
            (
                "fake.js",
                """// import fake from './comment';
/* const x = require('./block-comment'); */
const s = "require('./string-literal'); import('nope')";
function realFn() { return s; }
""",
            ),
            (
                "fake.ts",
                """// export * from './comment';
const s: string = `import { A } from './tpl'`;
export function realTs(): string { return s; }
""",
            ),
            (
                "Fake.java",
                """package com.acme;
// import com.fake.Commented;
/* import com.fake.Block; */
public class Fake {
    String s = "import com.fake.StringLit;";
}
""",
            ),
            (
                "fake.c",
                """// #include "comment.h"
/* #include <block.h> */
const char *s = "#include \\"string.h\\"";
void real_c(void) {}
""",
            ),
            (
                "fake.cpp",
                """// #include <vector>
const char *s = R"(#include "raw.h")";
void real_cpp() {}
""",
            ),
            (
                "fake.go",
                """package main
// import "fake/comment"
/* import "fake/block" */
const s = `import "fake/rawstring"`
func realGo() {}
""",
            ),
        ]

        for filename, code in cases:
            with self.subTest(filename=filename):
                info = extract_file_ast_info(filename, code)
                self.assertTrue(info["used_treesitter"])
                self.assertEqual(info["imports"], [], f"False-positive imports in {filename}: {info['imports']}")

    def test_syntax_error_tolerance_and_dedup(self):
        malformed_py = """import os
import os
from . import helper

def valid_before_error():
    return 1

def broken_func(x:
"""
        py_info = extract_file_ast_info("broken.py", malformed_py)
        self.assertTrue(py_info["used_treesitter"])
        self.assertTrue(py_info["has_syntax_errors"])
        self.assertEqual([i["raw"] for i in py_info["imports"]], ["os", ""])
        self.assertIn("valid_before_error", [s["name"] for s in py_info["symbols"]])

        malformed_ts = """import { ok } from './ok';
export function intact() { return 42; }
function broken( {
"""
        ts_info = extract_file_ast_info("broken.ts", malformed_ts)
        self.assertTrue(ts_info["used_treesitter"])
        self.assertTrue(ts_info["has_syntax_errors"])
        self.assertEqual([i["raw"] for i in ts_info["imports"]], ["./ok"])
        self.assertIn("intact", [s["name"] for s in ts_info["symbols"]])

    def test_fallbacks_oversized_and_serialization_safety(self):
        unsupported = extract_file_ast_info("README.md", "# DocSwarm\nimport os")
        self.assertEqual(
            unsupported,
            {
                "language": None,
                "used_treesitter": False,
                "has_syntax_errors": False,
                "package_name": None,
                "imports": [],
                "symbols": [],
            },
        )

        oversized = extract_file_ast_info("big.py", "import os\n" * 50, max_bytes=100)
        self.assertEqual(oversized["language"], "python")
        self.assertFalse(oversized["used_treesitter"])
        self.assertEqual(oversized["imports"], [])
        self.assertEqual(oversized["symbols"], [])
        self.assertGreater(MAX_AST_BYTES, 1024 * 1024)

        samples = [
            ("a.py", "import os\ndef f(): pass\n"),
            ("a.js", "import x from './x';\nfunction f() {}\n"),
            ("a.ts", "import type { T } from './t';\ninterface I {}\n"),
            ("a.tsx", "export const App = () => <div />;\n"),
            ("A.java", "package p;\nimport a.B;\nclass A {}\n"),
            ("a.c", '#include "a.h"\nvoid f(void) {}\n'),
            ("a.cpp", "#include <vector>\nclass A {};\n"),
            ("a.go", 'package main\nimport "fmt"\nfunc main() {}\n'),
        ]
        for fname, src in samples:
            with self.subTest(fname=fname):
                result = extract_file_ast_info(fname, src)
                roundtrip = pickle.loads(pickle.dumps(result))
                self.assertEqual(roundtrip, result)
                json.dumps(result)


if __name__ == "__main__":
    unittest.main()
