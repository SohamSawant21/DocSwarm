"""Multi-language static security triage using regex secret/keyword checks and Tree-sitter ASTs."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from tree_sitter import Node

from services.treesitter_service import detect_language, parse_source

# Pre-compile regex patterns for secrets and security-related comments/keywords.
SECRET_PATTERNS = [
    re.compile(r'(?i)(api[_-]?key|secret|token|password|passwd|pwd)\s*[:=]\s*[\'""][A-Za-z0-9\-_]{8,}[\'""]'),
    re.compile(r'(?i)bearer\s+[A-Za-z0-9\-\._~+/]+=*'),
]

HIGH_RISK_KEYWORDS = [
    re.compile(r'(?i)\b(TODO|FIXME|HACK|XXX)\b.*?(security|vuln|bypass|auth|leak)'),
    re.compile(r'(?i)(disable[_-]?auth|bypass[_-]?auth|no[_-]?verify)'),
]

DANGEROUS_PY_FUNCS = frozenset({
    "eval",
    "exec",
    "os.system",
    "os.popen",
    "pickle.loads",
    "pickle.load",
    "marshal.loads",
    "subprocess.call",
    "subprocess.Popen",
})

_PY_SHELL_OPTIONAL_FUNCS = frozenset({
    "subprocess.run",
    "subprocess.check_output",
    "subprocess.check_call",
})

_C_UNSAFE_FUNCS = frozenset({
    "system",
    "popen",
    "gets",
    "strcpy",
    "strcat",
    "sprintf",
    "vsprintf",
})


def _node_text(node: Node | None, source_bytes: bytes) -> str:
    if node is None:
        return ""
    return source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _walk(root: Node):
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        children = node.children
        for idx in range(len(children) - 1, -1, -1):
            stack.append(children[idx])


def _py_callable_name(func_node: Node | None, source_bytes: bytes) -> str:
    if func_node is None:
        return ""
    if func_node.type == "identifier":
        return _node_text(func_node, source_bytes)
    if func_node.type == "attribute":
        obj = func_node.child_by_field_name("object")
        attr = func_node.child_by_field_name("attribute")
        attr_text = _node_text(attr, source_bytes)
        if obj is not None and obj.type == "identifier":
            return f"{_node_text(obj, source_bytes)}.{attr_text}"
        return attr_text
    return ""


def _scan_python_tree(root: Node, source_bytes: bytes) -> list[str]:
    findings: list[str] = []

    for node in _walk(root):
        if node.type != "call":
            continue

        func_name = _py_callable_name(node.child_by_field_name("function"), source_bytes)
        if not func_name:
            continue

        line = node.start_point.row + 1
        args_node = node.child_by_field_name("arguments")

        if func_name in DANGEROUS_PY_FUNCS:
            findings.append(f"Dangerous Python call '{func_name}' at line {line}")
        elif func_name in _PY_SHELL_OPTIONAL_FUNCS and args_node is not None:
            has_shell_true = False
            for arg in args_node.named_children:
                if arg.type == "keyword_argument":
                    k = _node_text(arg.child_by_field_name("name"), source_bytes)
                    v = arg.child_by_field_name("value")
                    if k == "shell" and v is not None and v.type == "true":
                        has_shell_true = True
                        break
            if has_shell_true:
                findings.append(f"Dangerous Python call '{func_name}(..., shell=True)' at line {line}")
        elif func_name == "yaml.load":
            uses_safe_loader = False
            if args_node is not None:
                positional_idx = 0
                for arg in args_node.named_children:
                    if arg.type == "keyword_argument":
                        k = _node_text(arg.child_by_field_name("name"), source_bytes)
                        v_text = _node_text(arg.child_by_field_name("value"), source_bytes)
                        if k == "Loader" and v_text.endswith(("SafeLoader", "CSafeLoader")):
                            uses_safe_loader = True
                            break
                    else:
                        if positional_idx == 1 and _node_text(arg, source_bytes).endswith(("SafeLoader", "CSafeLoader")):
                            uses_safe_loader = True
                            break
                        positional_idx += 1
            if not uses_safe_loader:
                findings.append(f"Dangerous Python call 'yaml.load' without SafeLoader at line {line}")

    return findings


def _unquote_js_literal(node: Node | None, source_bytes: bytes) -> str | None:
    if node is None:
        return None
    if node.type == "string":
        text = _node_text(node, source_bytes)
        if len(text) >= 2 and text[0] in ("'", '"') and text[-1] == text[0]:
            return text[1:-1]
    elif node.type == "template_string":
        if any(c.type == "template_substitution" for c in node.named_children):
            return None
        text = _node_text(node, source_bytes)
        if len(text) >= 2 and text[0] == "`" and text[-1] == "`":
            return text[1:-1]
    return None


def _is_require_child_process(node: Node | None, source_bytes: bytes) -> bool:
    if node is None or node.type != "call_expression":
        return False
    fn = node.child_by_field_name("function")
    args = node.child_by_field_name("arguments")
    if fn is None or args is None or fn.type != "identifier" or _node_text(fn, source_bytes) != "require":
        return False
    if not args.named_children:
        return False
    mod = _unquote_js_literal(args.named_children[0], source_bytes)
    return mod in ("child_process", "node:child_process")


def _object_has_shell_true(obj_node: Node, source_bytes: bytes) -> bool:
    if obj_node.type != "object":
        return False
    for child in obj_node.named_children:
        if child.type == "pair":
            key_text = _node_text(child.child_by_field_name("key"), source_bytes)
            val_node = child.child_by_field_name("value")
            if key_text == "shell" and val_node is not None and val_node.type == "true":
                return True
    return False


def _scan_js_ts_tree(root: Node, source_bytes: bytes) -> list[str]:
    findings: list[str] = []
    has_child_process_import = False
    cp_module_aliases: set[str] = {"child_process"}
    cp_exec_aliases: set[str] = set()
    cp_spawn_aliases: set[str] = set()

    # Pass 1: discover AST imports/requires of child_process or node:child_process.
    for node in _walk(root):
        if node.type == "import_statement":
            mod = _unquote_js_literal(node.child_by_field_name("source"), source_bytes)
            if mod in ("child_process", "node:child_process"):
                has_child_process_import = True
                clause = next((c for c in node.named_children if c.type == "import_clause"), None)
                if clause is not None:
                    for sub in clause.named_children:
                        if sub.type == "identifier":
                            cp_module_aliases.add(_node_text(sub, source_bytes))
                        elif sub.type == "namespace_import":
                            ident = next((c for c in sub.named_children if c.type == "identifier"), None)
                            if ident is not None:
                                cp_module_aliases.add(_node_text(ident, source_bytes))
                        elif sub.type == "named_imports":
                            for spec in sub.named_children:
                                if spec.type == "import_specifier":
                                    orig = _node_text(spec.child_by_field_name("name"), source_bytes)
                                    alias = _node_text(spec.child_by_field_name("alias"), source_bytes) or orig
                                    if orig in ("exec", "execSync"):
                                        cp_exec_aliases.add(alias)
                                    elif orig in ("spawn", "spawnSync"):
                                        cp_spawn_aliases.add(alias)

        elif node.type == "variable_declarator":
            val = node.child_by_field_name("value")
            if _is_require_child_process(val, source_bytes):
                has_child_process_import = True
                lhs = node.child_by_field_name("name")
                if lhs is not None and lhs.type == "identifier":
                    cp_module_aliases.add(_node_text(lhs, source_bytes))
                elif lhs is not None and lhs.type == "object_pattern":
                    for pat in lhs.named_children:
                        if pat.type == "shorthand_property_identifier_pattern":
                            ident = _node_text(pat, source_bytes)
                            if ident in ("exec", "execSync"):
                                cp_exec_aliases.add(ident)
                            elif ident in ("spawn", "spawnSync"):
                                cp_spawn_aliases.add(ident)
                        elif pat.type == "pair_pattern":
                            orig = _node_text(pat.child_by_field_name("key"), source_bytes)
                            alias = _node_text(pat.child_by_field_name("value"), source_bytes)
                            if orig in ("exec", "execSync") and alias:
                                cp_exec_aliases.add(alias)
                            elif orig in ("spawn", "spawnSync") and alias:
                                cp_spawn_aliases.add(alias)

    # Pass 2: inspect AST call sites, constructors, DOM sinks, and JSX attributes.
    for node in _walk(root):
        line = node.start_point.row + 1

        if node.type == "call_expression":
            fn = node.child_by_field_name("function")
            args = node.child_by_field_name("arguments")
            if fn is None:
                continue

            if fn.type == "identifier":
                fn_name = _node_text(fn, source_bytes)
                if fn_name in ("eval", "Function"):
                    findings.append(f"Dangerous JS/TS call '{fn_name}' at line {line}")
                elif has_child_process_import and (fn_name in ("exec", "execSync") or fn_name in cp_exec_aliases):
                    findings.append(f"Dangerous JS/TS child_process call '{fn_name}' at line {line}")
                elif has_child_process_import and (fn_name in ("spawn", "spawnSync") or fn_name in cp_spawn_aliases):
                    if args is not None and any(_object_has_shell_true(a, source_bytes) for a in args.named_children):
                        findings.append(f"Dangerous JS/TS call '{fn_name}' with shell=true at line {line}")

            elif fn.type == "member_expression":
                obj = fn.child_by_field_name("object")
                prop = _node_text(fn.child_by_field_name("property"), source_bytes)
                obj_name = _node_text(obj, source_bytes)

                if obj_name == "document" and prop == "write":
                    findings.append(f"Dangerous JS/TS call 'document.write' at line {line}")
                elif (obj_name in cp_module_aliases or _is_require_child_process(obj, source_bytes)) and prop in ("exec", "execSync"):
                    findings.append(f"Dangerous JS/TS child_process call '{prop}' at line {line}")
                elif (obj_name in cp_module_aliases or _is_require_child_process(obj, source_bytes)) and prop in ("spawn", "spawnSync"):
                    if args is not None and any(_object_has_shell_true(a, source_bytes) for a in args.named_children):
                        findings.append(f"Dangerous JS/TS call '{prop}' with shell=true at line {line}")

        elif node.type == "new_expression":
            ctor = node.child_by_field_name("constructor")
            if ctor is not None and ctor.type == "identifier" and _node_text(ctor, source_bytes) == "Function":
                findings.append(f"Dangerous JS/TS constructor 'new Function' at line {line}")

        elif node.type == "jsx_attribute":
            attr_name = next(
                (c for c in node.named_children if c.type in ("property_identifier", "identifier")),
                None,
            )
            if attr_name is not None and _node_text(attr_name, source_bytes) == "dangerouslySetInnerHTML":
                findings.append(f"Dangerous JSX attribute 'dangerouslySetInnerHTML' at line {line}")

        elif node.type == "assignment_expression":
            lhs = node.child_by_field_name("left")
            if lhs is not None and lhs.type == "member_expression":
                prop = _node_text(lhs.child_by_field_name("property"), source_bytes)
                if prop in ("innerHTML", "outerHTML"):
                    findings.append(f"Dangerous JS/TS DOM assignment '{prop}' at line {line}")

    return findings


def _scan_java_tree(root: Node, source_bytes: bytes) -> list[str]:
    findings: list[str] = []
    has_ois_context = False
    has_script_engine_context = False

    # Pass 1: inspect imports & type references for deserialization / script-engine contexts.
    for node in _walk(root):
        if node.type in ("import_declaration", "formal_parameter", "local_variable_declaration", "field_declaration", "object_creation_expression"):
            text = _node_text(node, source_bytes)
            if "ObjectInputStream" in text:
                has_ois_context = True
            if "ScriptEngine" in text:
                has_script_engine_context = True

    # Pass 2: inspect method invocations & dangerous object creations.
    for node in _walk(root):
        line = node.start_point.row + 1

        if node.type == "method_invocation":
            method_name = _node_text(node.child_by_field_name("name"), source_bytes)
            obj_node = node.child_by_field_name("object")
            obj_text = _node_text(obj_node, source_bytes)

            if method_name == "exec" and (
                obj_text == "Runtime"
                or (obj_node is not None and obj_node.type == "method_invocation" and "Runtime" in obj_text and "getRuntime" in obj_text)
            ):
                findings.append(f"Dangerous Java call 'Runtime.exec' at line {line}")
            elif method_name == "readObject" and has_ois_context:
                findings.append(f"Dangerous Java deserialization call 'readObject' at line {line}")
            elif method_name == "eval" and has_script_engine_context:
                findings.append(f"Dangerous Java script call 'ScriptEngine.eval' at line {line}")

        elif node.type == "object_creation_expression":
            type_name = _node_text(node.child_by_field_name("type"), source_bytes).rsplit(".", 1)[-1]
            if type_name in ("ProcessBuilder", "ObjectInputStream"):
                findings.append(f"Dangerous Java instantiation '{type_name}' at line {line}")

    return findings


def _scan_c_cpp_tree(root: Node, source_bytes: bytes) -> list[str]:
    findings: list[str] = []

    for node in _walk(root):
        if node.type != "call_expression":
            continue
        fn = node.child_by_field_name("function")
        if fn is None:
            continue

        call_name: str | None = None
        if fn.type == "identifier":
            ident = _node_text(fn, source_bytes)
            if ident in _C_UNSAFE_FUNCS:
                call_name = ident
        elif fn.type == "qualified_identifier":
            scope = _node_text(fn.child_by_field_name("scope"), source_bytes)
            target = _node_text(fn.child_by_field_name("name"), source_bytes)
            if scope in ("", "std") and target in _C_UNSAFE_FUNCS:
                call_name = f"{scope}::{target}" if scope else target

        if call_name:
            line = node.start_point.row + 1
            findings.append(f"Dangerous C/C++ call '{call_name}' at line {line}")

    return findings


def _scan_go_tree(root: Node, source_bytes: bytes) -> list[str]:
    findings: list[str] = []
    exec_pkg_aliases: set[str] = {"exec"}
    unsafe_pkg_aliases: set[str] = {"unsafe"}
    template_pkg_aliases: set[str] = {"template"}

    for node in _walk(root):
        if node.type != "import_spec":
            continue
        path_text = _node_text(node.child_by_field_name("path"), source_bytes).strip().strip('"`')
        alias_node = node.child_by_field_name("name")
        alias = _node_text(alias_node, source_bytes).strip() if alias_node is not None else ""
        if alias in ("_", "."):
            continue
        if path_text == "os/exec" and alias:
            exec_pkg_aliases.add(alias)
        elif path_text == "unsafe" and alias:
            unsafe_pkg_aliases.add(alias)
        elif path_text == "html/template" and alias:
            template_pkg_aliases.add(alias)

    for node in _walk(root):
        line = node.start_point.row + 1

        if node.type == "call_expression":
            fn = node.child_by_field_name("function")
            if fn is not None and fn.type == "selector_expression":
                pkg = _node_text(fn.child_by_field_name("operand"), source_bytes)
                field = _node_text(fn.child_by_field_name("field"), source_bytes)

                if pkg in exec_pkg_aliases and field in ("Command", "CommandContext"):
                    findings.append(f"Dangerous Go call '{pkg}.{field}' at line {line}")
                elif pkg in unsafe_pkg_aliases and field == "Pointer":
                    findings.append(f"Dangerous Go call '{pkg}.Pointer' at line {line}")
                elif pkg in template_pkg_aliases and field in ("HTML", "JS", "HTMLAttr"):
                    findings.append(f"Dangerous Go call '{pkg}.{field}' at line {line}")

        elif node.type == "keyed_element":
            key_text = _node_text(node.child_by_field_name("key"), source_bytes).strip()
            val_node = node.child_by_field_name("value")
            val_text = _node_text(val_node, source_bytes).strip()
            if key_text == "InsecureSkipVerify" and val_text == "true":
                findings.append(f"Insecure Go TLS configuration 'InsecureSkipVerify: true' at line {line}")

    return findings


_AST_SCANNERS = {
    "python": _scan_python_tree,
    "javascript": _scan_js_ts_tree,
    "typescript": _scan_js_ts_tree,
    "tsx": _scan_js_ts_tree,
    "java": _scan_java_tree,
    "c": _scan_c_cpp_tree,
    "cpp": _scan_c_cpp_tree,
    "go": _scan_go_tree,
}


def scan_dangerous_patterns_ast(
    filepath: str,
    content: str,
    language: str | None = None,
) -> list[str]:
    """Scan source using Tree-sitter AST traversal across supported languages."""
    lang_key = language or detect_language(filepath)
    if not lang_key or lang_key not in _AST_SCANNERS:
        return []

    tree, source_bytes = parse_source(lang_key, content)
    if tree is None:
        return []

    return _AST_SCANNERS[lang_key](tree.root_node, source_bytes)


def scan_python_ast(content: str) -> List[str]:
    """Scan Python code using Tree-sitter AST to find dangerous function calls."""
    return scan_dangerous_patterns_ast("module.py", content, language="python")


def scan_js_ts(content: str) -> List[str]:
    """Scan JS/TS/TSX code using Tree-sitter AST to find dangerous calls and sinks."""
    return scan_dangerous_patterns_ast("module.tsx", content, language="tsx")


def scan_file_content(
    filepath: str,
    content: str,
    language: str | None = None,
) -> Dict[str, Any]:
    """
    Main entry point for Phase 1 Audit Triage.
    Runs static analysis (regex secrets/keywords + Tree-sitter AST sinks) to flag suspicious files.
    """
    flags: Dict[str, Any] = {
        "has_secrets": False,
        "has_dangerous_functions": False,
        "has_high_risk_keywords": False,
        "is_suspicious": False,
        "details": [],
    }

    # 1. Regex Scanners for Secrets
    for pattern in SECRET_PATTERNS:
        if pattern.search(content):
            flags["has_secrets"] = True
            flags["details"].append("Potential secret or credential found")
            flags["is_suspicious"] = True
            break

    # 2. Regex Scanners for High-Risk Keywords (intentionally checks comments too)
    for pattern in HIGH_RISK_KEYWORDS:
        if pattern.search(content):
            flags["has_high_risk_keywords"] = True
            flags["details"].append("High-risk keyword found (e.g., TODO security, auth bypass)")
            flags["is_suspicious"] = True
            break

    # 3. Tree-sitter AST Scanners for Dangerous Functions & Sinks
    ast_flags = scan_dangerous_patterns_ast(filepath, content, language=language)
    if ast_flags:
        flags["has_dangerous_functions"] = True
        flags["details"].extend(ast_flags)
        flags["is_suspicious"] = True

    flags["details"] = sorted(set(flags["details"]))
    return flags
