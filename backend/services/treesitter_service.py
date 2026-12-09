"""Worker-safe, error-tolerant multi-language Tree-sitter AST extraction service."""

from __future__ import annotations

import os
from typing import Any, Callable

from tree_sitter import Language, Node, Parser, Tree
import tree_sitter_c as ts_c
import tree_sitter_cpp as ts_cpp
import tree_sitter_go as ts_go
import tree_sitter_java as ts_java
import tree_sitter_javascript as ts_javascript
import tree_sitter_python as ts_python
import tree_sitter_typescript as ts_typescript

MAX_AST_BYTES = 2 * 1024 * 1024  # 2 MB guard for huge/minified files

EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".go": "go",
}

_LANGUAGE_LOADERS: dict[str, Callable[[], object]] = {
    "python": ts_python.language,
    "javascript": ts_javascript.language,
    "typescript": ts_typescript.language_typescript,
    "tsx": ts_typescript.language_tsx,
    "java": ts_java.language,
    "c": ts_c.language,
    "cpp": ts_cpp.language,
    "go": ts_go.language,
}

# Lazy per-process caches so Language/Parser objects are never pickled across workers.
_LANGUAGE_CACHE: dict[str, Language] = {}
_PARSER_CACHE: dict[str, Parser] = {}

_CPP_CONSTRUCT_NODES = frozenset({
    "class_specifier",
    "namespace_definition",
    "template_declaration",
})


def detect_language(file_path: str) -> str | None:
    """Return canonical language key for file_path based on case-insensitive extension."""
    if not file_path:
        return None
    _, ext = os.path.splitext(file_path)
    return EXTENSION_TO_LANGUAGE.get(ext.lower())


def get_language(language_key: str) -> Language | None:
    """Lazily load and cache a Tree-sitter Language instance for language_key."""
    if language_key in _LANGUAGE_CACHE:
        return _LANGUAGE_CACHE[language_key]
    loader = _LANGUAGE_LOADERS.get(language_key)
    if loader is None:
        return None
    lang = Language(loader())
    _LANGUAGE_CACHE[language_key] = lang
    return lang


def get_parser(language_key: str) -> Parser | None:
    """Lazily construct and cache a Tree-sitter Parser instance for language_key."""
    if language_key in _PARSER_CACHE:
        return _PARSER_CACHE[language_key]
    lang = get_language(language_key)
    if lang is None:
        return None
    parser = Parser(lang)
    _PARSER_CACHE[language_key] = parser
    return parser


def parse_source(
    language_key: str,
    content: str | bytes,
    max_bytes: int = MAX_AST_BYTES,
) -> tuple[Tree | None, bytes]:
    """Encode source and parse into a Tree-sitter Tree, respecting max_bytes."""
    source_bytes = (
        content.encode("utf-8", errors="replace")
        if isinstance(content, str)
        else content
    )
    if len(source_bytes) > max_bytes:
        return None, source_bytes
    parser = get_parser(language_key)
    if parser is None:
        return None, source_bytes
    return parser.parse(source_bytes), source_bytes


def _node_text(node: Node | None, source_bytes: bytes) -> str:
    if node is None:
        return ""
    return source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _node_span(node: Node) -> tuple[int, int]:
    start_line = node.start_point.row + 1
    end_row = node.end_point.row
    if node.end_point.column == 0 and end_row > node.start_point.row:
        end_line = end_row
    else:
        end_line = end_row + 1
    return start_line, max(start_line, end_line)


def _walk(root: Node):
    """Iterative pre-order AST traversal avoiding Python recursion limits on deep trees."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        children = node.children
        for idx in range(len(children) - 1, -1, -1):
            stack.append(children[idx])


def _count_syntax_errors(root: Node) -> int:
    return sum(1 for n in _walk(root) if n.type == "ERROR" or n.is_missing)


def _has_cpp_constructs(root: Node) -> bool:
    return any(n.type in _CPP_CONSTRUCT_NODES for n in _walk(root))


def _make_import(
    raw: str,
    kind: str,
    *,
    is_relative: bool = False,
    level: int = 0,
    symbols: list[str] | None = None,
    is_wildcard: bool = False,
    line: int = 1,
) -> dict[str, Any]:
    return {
        "raw": raw,
        "kind": kind,
        "is_relative": bool(is_relative),
        "level": int(level),
        "symbols": list(symbols or []),
        "is_wildcard": bool(is_wildcard),
        "line": int(line),
    }


def _make_symbol(name: str, kind: str, start_line: int, end_line: int) -> dict[str, Any]:
    clean_name = name.strip() if name else ""
    return {
        "name": clean_name or "<anonymous>",
        "kind": kind,
        "start_line": int(start_line),
        "end_line": int(end_line),
    }


def _dedupe_imports(imports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, int, bool]] = set()
    deduped: list[dict[str, Any]] = []
    for item in imports:
        key = (item["raw"], item["kind"], item["level"], item["is_wildcard"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _finalize_symbols(symbols: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(symbols, key=lambda s: (s["start_line"], s["end_line"], s["name"]))


def _unquote_js_string(node: Node, source_bytes: bytes) -> str | None:
    """Return literal text for JS/TS string or substitution-free template_string."""
    if node.type == "string":
        text = _node_text(node, source_bytes)
        if len(text) >= 2 and text[0] in ("'", '"') and text[-1] == text[0]:
            return text[1:-1]
        return None
    if node.type == "template_string":
        for child in node.named_children:
            if child.type == "template_substitution":
                return None
        text = _node_text(node, source_bytes)
        if len(text) >= 2 and text[0] == "`" and text[-1] == "`":
            return text[1:-1]
        return None
    return None


def _extract_python(root: Node, source_bytes: bytes) -> tuple[str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    imports: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []
    wrapped_defs: set[int] = set()

    def _module_from_import_item(item: Node) -> str:
        if item.type == "aliased_import":
            target = item.child_by_field_name("name")
            return _node_text(target, source_bytes)
        return _node_text(item, source_bytes)

    def _symbol_from_import_item(item: Node) -> str:
        if item.type == "aliased_import":
            target = item.child_by_field_name("name")
            return _node_text(target, source_bytes)
        return _node_text(item, source_bytes)

    for node in _walk(root):
        ntype = node.type

        if ntype == "import_statement":
            line = node.start_point.row + 1
            for child in node.children_by_field_name("name"):
                mod_name = _module_from_import_item(child)
                if mod_name:
                    imports.append(_make_import(mod_name, "import", line=line))

        elif ntype == "import_from_statement":
            line = node.start_point.row + 1
            mod_node = node.child_by_field_name("module_name")
            level = 0
            raw = ""
            if mod_node is not None:
                if mod_node.type == "relative_import":
                    for sub in mod_node.named_children:
                        if sub.type == "import_prefix":
                            level = _node_text(sub, source_bytes).count(".")
                        elif sub.type == "dotted_name":
                            raw = _node_text(sub, source_bytes)
                else:
                    raw = _node_text(mod_node, source_bytes)

            imported_symbols: list[str] = []
            for sym_node in node.children_by_field_name("name"):
                sym_name = _symbol_from_import_item(sym_node)
                if sym_name:
                    imported_symbols.append(sym_name)

            is_wildcard = any(c.type == "wildcard_import" for c in node.children)
            imports.append(
                _make_import(
                    raw,
                    "from_import",
                    is_relative=(level > 0),
                    level=level,
                    symbols=imported_symbols,
                    is_wildcard=is_wildcard,
                    line=line,
                )
            )

        elif ntype == "decorated_definition":
            defn = node.child_by_field_name("definition")
            if defn is not None and defn.type in ("function_definition", "class_definition"):
                wrapped_defs.add(defn.id)
                kind = "class" if defn.type == "class_definition" else (
                    "method"
                    if node.parent is not None
                    and node.parent.type == "block"
                    and node.parent.parent is not None
                    and node.parent.parent.type == "class_definition"
                    else "function"
                )
                name = _node_text(defn.child_by_field_name("name"), source_bytes)
                start_line, end_line = _node_span(node)
                symbols.append(_make_symbol(name, kind, start_line, end_line))

        elif ntype in ("function_definition", "class_definition") and node.id not in wrapped_defs:
            kind = "class" if ntype == "class_definition" else (
                "method"
                if node.parent is not None
                and node.parent.type == "block"
                and node.parent.parent is not None
                and node.parent.parent.type == "class_definition"
                else "function"
            )
            name = _node_text(node.child_by_field_name("name"), source_bytes)
            start_line, end_line = _node_span(node)
            symbols.append(_make_symbol(name, kind, start_line, end_line))

    return None, imports, symbols


def _extract_js_ts_import_symbols(import_clause: Node | None, source_bytes: bytes) -> list[str]:
    if import_clause is None:
        return []
    syms: list[str] = []
    for child in import_clause.named_children:
        if child.type == "identifier":
            syms.append(_node_text(child, source_bytes))
        elif child.type == "namespace_import":
            for sub in child.named_children:
                if sub.type == "identifier":
                    syms.append(_node_text(sub, source_bytes))
        elif child.type == "named_imports":
            for spec in child.named_children:
                if spec.type == "import_specifier":
                    orig = spec.child_by_field_name("name")
                    if orig is not None:
                        syms.append(_node_text(orig, source_bytes))
    return syms


def _extract_js_ts_reexport_symbols(export_node: Node, source_bytes: bytes) -> tuple[list[str], bool]:
    syms: list[str] = []
    is_wildcard = any(c.type == "*" for c in export_node.children)
    for child in export_node.named_children:
        if child.type == "export_clause":
            for spec in child.named_children:
                if spec.type == "export_specifier":
                    orig = spec.child_by_field_name("name")
                    if orig is not None:
                        syms.append(_node_text(orig, source_bytes))
        elif child.type == "namespace_export":
            for sub in child.named_children:
                if sub.type == "identifier":
                    syms.append(_node_text(sub, source_bytes))
    return syms, is_wildcard


def _extract_js_ts(root: Node, source_bytes: bytes) -> tuple[str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    imports: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []
    exported_decls: set[int] = set()

    def _record_js_symbol(decl: Node, outer: Node | None = None) -> None:
        span_node = outer or decl
        start_line, end_line = _node_span(span_node)
        dtype = decl.type

        if dtype in ("function_declaration", "generator_function_declaration"):
            name = _node_text(decl.child_by_field_name("name"), source_bytes)
            symbols.append(_make_symbol(name, "function", start_line, end_line))
        elif dtype in ("class_declaration", "abstract_class_declaration"):
            name = _node_text(decl.child_by_field_name("name"), source_bytes)
            symbols.append(_make_symbol(name, "class", start_line, end_line))
        elif dtype == "interface_declaration":
            name = _node_text(decl.child_by_field_name("name"), source_bytes)
            symbols.append(_make_symbol(name, "interface", start_line, end_line))
        elif dtype == "type_alias_declaration":
            name = _node_text(decl.child_by_field_name("name"), source_bytes)
            symbols.append(_make_symbol(name, "type", start_line, end_line))
        elif dtype == "enum_declaration":
            name = _node_text(decl.child_by_field_name("name"), source_bytes)
            symbols.append(_make_symbol(name, "enum", start_line, end_line))
        elif dtype in ("lexical_declaration", "variable_declaration"):
            is_top_level = span_node.parent is not None and span_node.parent.type == "program"
            if not is_top_level:
                return
            for child in decl.named_children:
                if child.type != "variable_declarator":
                    continue
                val = child.child_by_field_name("value")
                if val is not None and val.type in ("arrow_function", "function_expression", "generator_function"):
                    name = _node_text(child.child_by_field_name("name"), source_bytes)
                    symbols.append(_make_symbol(name, "function", start_line, end_line))

    for node in _walk(root):
        ntype = node.type

        if ntype == "import_statement":
            source_node = node.child_by_field_name("source")
            if source_node is not None:
                raw = _unquote_js_string(source_node, source_bytes)
                if raw is not None:
                    clause = next((c for c in node.named_children if c.type == "import_clause"), None)
                    syms = _extract_js_ts_import_symbols(clause, source_bytes)
                    imports.append(
                        _make_import(
                            raw,
                            "import",
                            is_relative=raw.startswith("."),
                            symbols=syms,
                            line=node.start_point.row + 1,
                        )
                    )

        elif ntype == "export_statement":
            source_node = node.child_by_field_name("source")
            if source_node is not None:
                raw = _unquote_js_string(source_node, source_bytes)
                if raw is not None:
                    syms, is_wildcard = _extract_js_ts_reexport_symbols(node, source_bytes)
                    imports.append(
                        _make_import(
                            raw,
                            "reexport",
                            is_relative=raw.startswith("."),
                            symbols=syms,
                            is_wildcard=is_wildcard,
                            line=node.start_point.row + 1,
                        )
                    )
                continue

            decl = node.child_by_field_name("declaration")
            if decl is not None:
                exported_decls.add(decl.id)
                _record_js_symbol(decl, outer=node)
                continue

            val = node.child_by_field_name("value")
            if val is not None and val.type in ("function_expression", "arrow_function", "class"):
                start_line, end_line = _node_span(node)
                name = _node_text(val.child_by_field_name("name"), source_bytes)
                kind = "class" if val.type == "class" else "function"
                symbols.append(_make_symbol(name, kind, start_line, end_line))

        elif ntype == "call_expression":
            fn_node = node.child_by_field_name("function")
            args_node = node.child_by_field_name("arguments")
            if fn_node is None or args_node is None:
                continue

            call_kind: str | None = None
            if fn_node.type == "identifier" and _node_text(fn_node, source_bytes) == "require":
                call_kind = "require"
            elif fn_node.type == "import":
                call_kind = "dynamic_import"

            if call_kind and args_node.named_children:
                first_arg = args_node.named_children[0]
                raw = _unquote_js_string(first_arg, source_bytes)
                if raw is not None:
                    imports.append(
                        _make_import(
                            raw,
                            call_kind,
                            is_relative=raw.startswith("."),
                            line=node.start_point.row + 1,
                        )
                    )

        elif ntype == "method_definition":
            name = _node_text(node.child_by_field_name("name"), source_bytes)
            start_line, end_line = _node_span(node)
            symbols.append(_make_symbol(name, "method", start_line, end_line))

        elif ntype in (
            "function_declaration",
            "generator_function_declaration",
            "class_declaration",
            "abstract_class_declaration",
            "interface_declaration",
            "type_alias_declaration",
            "enum_declaration",
            "lexical_declaration",
            "variable_declaration",
        ) and node.id not in exported_decls:
            _record_js_symbol(node)

    return None, imports, symbols


def _extract_java(root: Node, source_bytes: bytes) -> tuple[str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    package_name: str | None = None
    imports: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []

    symbol_node_map = {
        "class_declaration": "class",
        "interface_declaration": "interface",
        "enum_declaration": "enum",
        "record_declaration": "class",
        "method_declaration": "method",
        "constructor_declaration": "method",
    }

    for node in _walk(root):
        ntype = node.type

        if ntype == "package_declaration" and package_name is None:
            for child in node.named_children:
                if child.type in ("scoped_identifier", "identifier"):
                    package_name = _node_text(child, source_bytes)
                    break

        elif ntype == "import_declaration":
            is_wildcard = any(c.type == "asterisk" for c in node.named_children)
            target = next(
                (c for c in node.named_children if c.type in ("scoped_identifier", "identifier")),
                None,
            )
            if target is not None:
                raw = _node_text(target, source_bytes)
                syms = [] if is_wildcard else [raw.rsplit(".", 1)[-1]]
                imports.append(
                    _make_import(
                        raw,
                        "package_import",
                        symbols=syms,
                        is_wildcard=is_wildcard,
                        line=node.start_point.row + 1,
                    )
                )

        elif ntype in symbol_node_map:
            name = _node_text(node.child_by_field_name("name"), source_bytes)
            start_line, end_line = _node_span(node)
            symbols.append(_make_symbol(name, symbol_node_map[ntype], start_line, end_line))

    return package_name, imports, symbols


def _extract_c_declarator_name(declarator: Node | None, source_bytes: bytes) -> str:
    """Unwrap pointer/reference/parenthesized/function declarators to obtain the C/C++ symbol name."""
    curr = declarator
    while curr is not None:
        if curr.type in ("identifier", "field_identifier", "qualified_identifier", "destructor_name", "operator_name"):
            return _node_text(curr, source_bytes)
        if curr.type == "function_declarator":
            curr = curr.child_by_field_name("declarator")
            continue
        inner = curr.child_by_field_name("declarator")
        if inner is not None:
            curr = inner
            continue
        # Fallback for pointer_declarator / reference_declarator without a named field in some grammars
        next_node = next(
            (
                c
                for c in curr.named_children
                if c.type in (
                    "function_declarator",
                    "pointer_declarator",
                    "reference_declarator",
                    "parenthesized_declarator",
                    "identifier",
                    "field_identifier",
                    "qualified_identifier",
                    "destructor_name",
                    "operator_name",
                )
            ),
            None,
        )
        curr = next_node
    return "<anonymous>"


def _extract_c_cpp(root: Node, source_bytes: bytes) -> tuple[str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    imports: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []
    templated_nodes: set[int] = set()

    def _record_type_or_fn(node: Node, outer: Node | None = None) -> None:
        span_node = outer or node
        start_line, end_line = _node_span(span_node)
        ntype = node.type

        if ntype == "function_definition":
            name = _extract_c_declarator_name(node.child_by_field_name("declarator"), source_bytes)
            symbols.append(_make_symbol(name, "function", start_line, end_line))
        elif ntype in ("struct_specifier", "class_specifier", "enum_specifier"):
            if node.child_by_field_name("body") is None:
                return
            kind = ntype.split("_", 1)[0]
            name = _node_text(node.child_by_field_name("name"), source_bytes)
            symbols.append(_make_symbol(name, kind, start_line, end_line))

    for node in _walk(root):
        ntype = node.type

        if ntype == "preproc_include":
            path_node = node.child_by_field_name("path")
            if path_node is None:
                continue
            line = node.start_point.row + 1
            if path_node.type == "string_literal":
                raw = _node_text(path_node, source_bytes).strip()
                if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
                    raw = raw[1:-1]
                imports.append(_make_import(raw, "local_include", is_relative=True, line=line))
            elif path_node.type == "system_lib_string":
                raw = _node_text(path_node, source_bytes).strip()
                if len(raw) >= 2 and raw[0] == "<" and raw[-1] == ">":
                    raw = raw[1:-1]
                imports.append(_make_import(raw, "system_include", is_relative=False, line=line))

        elif ntype == "namespace_definition":
            name = _node_text(node.child_by_field_name("name"), source_bytes)
            start_line, end_line = _node_span(node)
            symbols.append(_make_symbol(name, "namespace", start_line, end_line))

        elif ntype == "template_declaration":
            for child in node.named_children:
                if child.type in ("function_definition", "struct_specifier", "class_specifier"):
                    templated_nodes.add(child.id)
                    _record_type_or_fn(child, outer=node)
                    break

        elif ntype in ("function_definition", "struct_specifier", "class_specifier", "enum_specifier"):
            if node.id not in templated_nodes:
                _record_type_or_fn(node)

    return None, imports, symbols


def _unquote_go_string(node: Node | None, source_bytes: bytes) -> str | None:
    if node is None:
        return None
    text = _node_text(node, source_bytes).strip()
    if len(text) >= 2 and ((text[0] == '"' and text[-1] == '"') or (text[0] == "`" and text[-1] == "`")):
        return text[1:-1]
    return None


def _extract_go(root: Node, source_bytes: bytes) -> tuple[str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    package_name: str | None = None
    imports: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []

    for node in _walk(root):
        ntype = node.type

        if ntype == "package_clause" and package_name is None:
            pkg_node = next((c for c in node.named_children if c.type == "package_identifier"), None)
            if pkg_node is not None:
                package_name = _node_text(pkg_node, source_bytes)

        elif ntype == "import_spec":
            raw = _unquote_go_string(node.child_by_field_name("path"), source_bytes)
            if raw is not None:
                alias_node = node.child_by_field_name("name")
                is_wildcard = alias_node is not None and _node_text(alias_node, source_bytes) == "."
                imports.append(
                    _make_import(
                        raw,
                        "package_import",
                        is_relative=raw.startswith("."),
                        is_wildcard=is_wildcard,
                        line=node.start_point.row + 1,
                    )
                )

        elif ntype == "function_declaration":
            name = _node_text(node.child_by_field_name("name"), source_bytes)
            start_line, end_line = _node_span(node)
            symbols.append(_make_symbol(name, "function", start_line, end_line))

        elif ntype == "method_declaration":
            name = _node_text(node.child_by_field_name("name"), source_bytes)
            start_line, end_line = _node_span(node)
            symbols.append(_make_symbol(name, "method", start_line, end_line))

        elif ntype == "type_declaration":
            specs = [c for c in node.named_children if c.type in ("type_spec", "type_alias")]
            for spec in specs:
                name = _node_text(spec.child_by_field_name("name"), source_bytes)
                type_node = spec.child_by_field_name("type")
                if type_node is not None and type_node.type == "struct_type":
                    kind = "struct"
                elif type_node is not None and type_node.type == "interface_type":
                    kind = "interface"
                else:
                    kind = "type"
                span_node = node if len(specs) == 1 else spec
                start_line, end_line = _node_span(span_node)
                symbols.append(_make_symbol(name, kind, start_line, end_line))

    return package_name, imports, symbols


_LANGUAGE_EXTRACTORS: dict[str, Callable[[Node, bytes], tuple[str | None, list[dict[str, Any]], list[dict[str, Any]]]]] = {
    "python": _extract_python,
    "javascript": _extract_js_ts,
    "typescript": _extract_js_ts,
    "tsx": _extract_js_ts,
    "java": _extract_java,
    "c": _extract_c_cpp,
    "cpp": _extract_c_cpp,
    "go": _extract_go,
}


def extract_file_ast_info(
    file_path: str,
    content: str,
    max_bytes: int = MAX_AST_BYTES,
) -> dict[str, Any]:
    """Extract normalized, serializable AST metadata (imports, symbols, package) for supported files."""
    language = detect_language(file_path)
    empty_result: dict[str, Any] = {
        "language": language,
        "used_treesitter": False,
        "has_syntax_errors": False,
        "package_name": None,
        "imports": [],
        "symbols": [],
    }
    if language is None:
        return empty_result

    tree, source_bytes = parse_source(language, content, max_bytes=max_bytes)
    if tree is None:
        return empty_result

    # .h files default to "c"; fall back to "cpp" if C parse fails and C++ parses cleaner or detects C++ constructs.
    if language == "c" and file_path.lower().endswith(".h") and tree.root_node.has_error:
        cpp_tree, _ = parse_source("cpp", source_bytes, max_bytes=max_bytes)
        if cpp_tree is not None:
            c_errors = _count_syntax_errors(tree.root_node)
            cpp_errors = _count_syntax_errors(cpp_tree.root_node)
            if (not cpp_tree.root_node.has_error) or (cpp_errors < c_errors) or _has_cpp_constructs(cpp_tree.root_node):
                tree = cpp_tree
                language = "cpp"

    extractor = _LANGUAGE_EXTRACTORS[language]
    package_name, raw_imports, raw_symbols = extractor(tree.root_node, source_bytes)

    return {
        "language": language,
        "used_treesitter": True,
        "has_syntax_errors": bool(tree.root_node.has_error),
        "package_name": package_name,
        "imports": _dedupe_imports(raw_imports),
        "symbols": _finalize_symbols(raw_symbols),
    }
