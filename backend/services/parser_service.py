import hashlib
import os
from typing import Any, Dict, List

import networkx as nx

from services.treesitter_service import extract_file_ast_info
from utils.models import CodeChunk

_ENTRY_BASENAMES = frozenset({
    "main.py",
    "index.js",
    "app.tsx",
    "app.ts",
    "server.js",
    "main.go",
    "main.c",
    "main.cpp",
    "main.cc",
    "main.java",
})

_CONFIG_BASENAMES = frozenset({
    "requirements.txt",
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "cmakelists.txt",
    "makefile",
    "dockerfile",
})

_DISPLAY_EXT_MAP: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".c": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".go": "go",
    ".md": "markdown",
    ".txt": "text",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".xml": "xml",
}


def chunk_file(file_path: str, content: str, chunk_size: int = 50, overlap: int = 10) -> List[CodeChunk]:
    lines = content.splitlines()
    chunks = []

    if len(lines) <= chunk_size:
        chunks.append(CodeChunk(file_path, content, 1, len(lines)))
        return chunks

    start = 0
    while start < len(lines):
        end = min(start + chunk_size, len(lines))
        chunk_content = "\n".join(lines[start:end])
        chunks.append(CodeChunk(file_path, chunk_content, start + 1, end))
        if end >= len(lines):
            break
        start += (chunk_size - overlap)

    return chunks


def _slice_span(start_line: int, end_line: int, max_lines: int, overlap: int) -> list[tuple[int, int]]:
    """Slice a 1-indexed inclusive line span into windows of at most max_lines."""
    if end_line - start_line + 1 <= max_lines:
        return [(start_line, end_line)]

    safe_overlap = max(0, min(overlap, max_lines - 1))
    step = max(1, max_lines - safe_overlap)
    spans: list[tuple[int, int]] = []
    cur = start_line
    while cur <= end_line:
        win_end = min(cur + max_lines - 1, end_line)
        spans.append((cur, win_end))
        if win_end >= end_line:
            break
        cur += step
    return spans


def _has_non_whitespace(lines: list[str], start_line: int, end_line: int) -> bool:
    if start_line > end_line:
        return False
    return any(line.strip() for line in lines[start_line - 1:end_line])


def _expand_symbol_span(
    sym_start: int,
    sym_end: int,
    all_symbols: list[tuple[int, int]],
    lines: list[str],
    max_chunk_lines: int,
    overlap: int,
) -> list[tuple[int, int]]:
    """Expand a symbol span into chunks <= max_chunk_lines, splitting oversized containers via children."""
    if sym_end - sym_start + 1 <= max_chunk_lines:
        return [(sym_start, sym_end)]

    strict_children = [
        (cs, ce)
        for cs, ce in all_symbols
        if cs >= sym_start and ce <= sym_end and (cs > sym_start or ce < sym_end)
    ]
    direct_children: list[tuple[int, int]] = []
    last_end = -1
    for cs, ce in strict_children:
        if cs > last_end:
            direct_children.append((cs, ce))
            last_end = ce

    if not direct_children:
        return _slice_span(sym_start, sym_end, max_chunk_lines, overlap)

    spans: list[tuple[int, int]] = []
    cursor = sym_start
    for cs, ce in direct_children:
        if cs > cursor and _has_non_whitespace(lines, cursor, cs - 1):
            spans.extend(_slice_span(cursor, cs - 1, max_chunk_lines, overlap))
        spans.extend(
            _expand_symbol_span(cs, ce, all_symbols, lines, max_chunk_lines, overlap)
        )
        cursor = ce + 1

    if cursor <= sym_end and _has_non_whitespace(lines, cursor, sym_end):
        spans.extend(_slice_span(cursor, sym_end, max_chunk_lines, overlap))

    return spans or _slice_span(sym_start, sym_end, max_chunk_lines, overlap)


def chunk_file_semantic(
    content: str,
    file_path: str,
    symbols: list[dict],
    max_chunk_lines: int = 80,
    min_chunk_lines: int = 15,
    fallback_chunk_size: int = 50,
    fallback_overlap: int = 10,
) -> list[CodeChunk]:
    """Chunk source along AST symbol boundaries while merging tiny adjacent spans."""
    if not content.strip() or not symbols:
        return chunk_file(file_path, content, chunk_size=fallback_chunk_size, overlap=fallback_overlap)

    lines = content.splitlines()
    total_lines = len(lines)
    if total_lines == 0:
        return chunk_file(file_path, content, chunk_size=fallback_chunk_size, overlap=fallback_overlap)

    valid_spans_set: set[tuple[int, int]] = set()
    for sym in symbols:
        try:
            s = max(1, int(sym["start_line"]))
            e = min(total_lines, int(sym["end_line"]))
        except (KeyError, TypeError, ValueError):
            continue
        if s <= e:
            valid_spans_set.add((s, e))

    if not valid_spans_set:
        return chunk_file(file_path, content, chunk_size=fallback_chunk_size, overlap=fallback_overlap)

    ordered_symbols = sorted(valid_spans_set, key=lambda span: (span[0], -span[1]))

    top_level: list[tuple[int, int]] = []
    max_covered_end = 0
    for s, e in ordered_symbols:
        if s > max_covered_end:
            top_level.append((s, e))
            max_covered_end = e

    raw_spans: list[tuple[int, int]] = []
    cursor = 1
    for s, e in top_level:
        if s > cursor and _has_non_whitespace(lines, cursor, s - 1):
            raw_spans.extend(_slice_span(cursor, s - 1, max_chunk_lines, fallback_overlap))
        raw_spans.extend(
            _expand_symbol_span(s, e, ordered_symbols, lines, max_chunk_lines, fallback_overlap)
        )
        cursor = e + 1

    if cursor <= total_lines and _has_non_whitespace(lines, cursor, total_lines):
        raw_spans.extend(_slice_span(cursor, total_lines, max_chunk_lines, fallback_overlap))

    if not raw_spans:
        return chunk_file(file_path, content, chunk_size=fallback_chunk_size, overlap=fallback_overlap)

    merged_spans: list[tuple[int, int]] = []
    for ns, ne in raw_spans:
        if not merged_spans:
            merged_spans.append((ns, ne))
            continue

        cur_s, cur_e = merged_spans[-1]
        cur_len = cur_e - cur_s + 1
        next_len = ne - ns + 1
        combined_len = ne - cur_s + 1

        # Merge only non-overlapping consecutive spans when either is small and combined fits limit.
        if ns > cur_e and combined_len <= max_chunk_lines and (cur_len < min_chunk_lines or next_len < min_chunk_lines):
            merged_spans[-1] = (cur_s, ne)
        else:
            merged_spans.append((ns, ne))

    chunks: list[CodeChunk] = []
    for s, e in merged_spans:
        chunk_text = "\n".join(lines[s - 1:e])
        if chunk_text.strip():
            chunks.append(CodeChunk(file_path, chunk_text, s, e))

    if not chunks:
        return chunk_file(file_path, content, chunk_size=fallback_chunk_size, overlap=fallback_overlap)
    return chunks


def detect_display_language(file_path: str, ast_language: str | None = None) -> str:
    """Return normalized display language name for UI/telemetry."""
    basename = os.path.basename(file_path).lower()
    if basename in _CONFIG_BASENAMES:
        return "config"

    _, ext = os.path.splitext(basename)
    if ext == ".h":
        if ast_language == "cpp":
            return "cpp"
        return ast_language or "c"

    if ext in _DISPLAY_EXT_MAP:
        return _DISPLAY_EXT_MAP[ext]

    if ast_language == "tsx":
        return "typescript"
    if ast_language:
        return ast_language
    return "other"


def classify_role(file_path: str, content: str = "") -> str:
    path_lower = file_path.replace("\\", "/").lower()
    name = os.path.basename(path_lower)

    if name in _ENTRY_BASENAMES or name.endswith("application.java"):
        return "Entry Points"
    if any(k in path_lower for k in ("route", "api", "endpoint", "controller")):
        return "Routing & Controllers"
    if any(k in path_lower for k in ("model", "schema", "db", "database", "entity")):
        return "Data Models & Persistence"
    if any(k in path_lower for k in ("service", "logic", "manager", "util", "helper")):
        return "Services & Utilities"
    if any(k in path_lower for k in ("component", "ui", "view", "page", "screen")):
        return "UI Components"
    if (
        name in _CONFIG_BASENAMES
        or name.endswith((".json", ".yaml", ".yml", ".toml", ".xml", ".env", "config.js", "config.ts"))
    ):
        return "Configuration"
    if name.endswith((".md", ".txt")):
        return "Documentation"
    return "Other"


def _format_display_imports(ast_language: str | None, ast_imports: list[dict[str, Any]]) -> list[str]:
    """Derive backward-compatible compact import strings preserving source order."""
    seen: set[str] = set()
    formatted: list[str] = []

    def _add(val: str) -> None:
        if val and val not in seen:
            seen.add(val)
            formatted.append(val)

    for imp in ast_imports:
        raw = str(imp.get("raw") or "")
        kind = imp.get("kind")
        level = int(imp.get("level") or 0)
        if ast_language == "python" and kind == "from_import" and level > 0:
            prefix = "." * level
            if raw:
                _add(f"{prefix}{raw}")
            else:
                syms = imp.get("symbols") or []
                if syms:
                    for sym in syms:
                        _add(f"{prefix}{sym}")
                else:
                    _add(prefix)
        else:
            _add(raw)

    return formatted


def parse_js_ts(file_content: str) -> list[str]:
    info = extract_file_ast_info("module.tsx", file_content)
    return _format_display_imports(info.get("language"), info.get("imports", []))


def parse_python(file_content: str) -> list[str]:
    info = extract_file_ast_info("module.py", file_content)
    return _format_display_imports(info.get("language"), info.get("imports", []))


def process_file_task(task: tuple[str, str]) -> dict[str, Any]:
    node_id, filepath = task
    try:
        from services.audit_service import scan_file_content

        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()

        file_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        ast_info = extract_file_ast_info(node_id, content)
        ast_language = ast_info.get("language")
        ast_imports = ast_info.get("imports") or []
        symbols = ast_info.get("symbols") or []
        language = detect_display_language(node_id, ast_language)

        if ast_info.get("used_treesitter") and symbols:
            file_chunks = chunk_file_semantic(content, node_id, symbols)
        else:
            file_chunks = chunk_file(node_id, content)

        imports = _format_display_imports(ast_language, ast_imports)
        role = classify_role(node_id, content)
        audit_flags = scan_file_content(node_id, content, language=ast_language)

        return {
            "node_id": node_id,
            "label": os.path.basename(filepath),
            "chunks": file_chunks,
            "imports": imports,
            "role": role,
            "size": len(content),
            "audit_flags": audit_flags,
            "file_hash": file_hash,
            "language": language,
            "ast_language": ast_language,
            "package_name": ast_info.get("package_name"),
            "ast_imports": ast_imports,
            "symbols": symbols,
        }
    except Exception as e:
        print(f"Error processing {filepath}: {e}")
        return {
            "node_id": node_id,
            "label": os.path.basename(filepath),
            "chunks": [],
            "imports": [],
            "role": "Other",
            "size": 0,
            "audit_flags": {},
            "file_hash": None,
            "language": detect_display_language(node_id),
            "ast_language": None,
            "package_name": None,
            "ast_imports": [],
            "symbols": [],
        }


def build_file_tree(file_paths: List[str]) -> List[Dict[str, Any]]:
    tree = {}

    for path in file_paths:
        parts = path.replace("\\", "/").split("/")
        current_level = tree

        for i, part in enumerate(parts):
            is_file = (i == len(parts) - 1)

            if part not in current_level:
                current_level[part] = {
                    "name": part,
                    "type": "file" if is_file else "folder",
                    "path": path if is_file else None,
                    "children": {} if not is_file else None,
                }

            if not is_file:
                current_level = current_level[part]["children"]

    def format_tree(node_dict: Dict[str, Any]) -> List[Dict[str, Any]]:
        result = []
        for _key, node in node_dict.items():
            formatted_node = {
                "name": node["name"],
                "type": node["type"],
            }
            if node["type"] == "file":
                formatted_node["path"] = node["path"]
            if node["type"] == "folder":
                formatted_node["children"] = format_tree(node["children"])
            result.append(formatted_node)

        result.sort(key=lambda x: (0 if x["type"] == "folder" else 1, x["name"].lower()))
        return result

    return format_tree(tree)


def generate_repo_map(files_data: Dict[str, Any], G: nx.DiGraph, extract_dir: str) -> str:
    blueprint = "### REPOSITORY ARCHITECTURE BLUEPRINT\n\n"

    # 1. Project Overview (Search for README)
    overview = "No README found."
    for path, _data in files_data.items():
        if path.lower() == "readme.md":
            try:
                with open(os.path.join(extract_dir, path), "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                overview = content[:500] + ("..." if len(content) > 500 else "")
            except Exception:
                pass
            break
    blueprint += f"#### 1. PROJECT OVERVIEW\n{overview}\n\n"

    # 2. Architectural Roles
    roles = {
        "Entry Points": [],
        "Routing & Controllers": [],
        "Data Models & Persistence": [],
        "Services & Utilities": [],
        "UI Components": [],
        "Configuration": [],
        "Documentation": [],
    }

    for path, data in files_data.items():
        role = data.get("role", "Other")
        if role in roles:
            roles[role].append(path)

    blueprint += "#### 2. ARCHITECTURAL ROLES\n"
    for role, paths in roles.items():
        if paths:
            file_list = ", ".join(paths[:10]) + ("..." if len(paths) > 10 else "")
            blueprint += f"- **{role}**: {file_list}\n"
    blueprint += "\n"

    # 3. Logical Dependency Graph (Top Relationships)
    blueprint += "#### 3. LOGICAL DEPENDENCY GRAPH (TOP RELATIONSHIPS)\n"
    edges = list(G.edges())
    for u, v in edges[:20]:
        blueprint += f"- `{u}` --> depends on --> `{v}`\n"
    if len(edges) > 20:
        blueprint += f"- ... (total {len(edges)} relationships)\n"
    blueprint += "\n"

    # 4. Directory Tree
    blueprint += "#### 4. DIRECTORY TREE\n"
    dirs = set()
    for path in files_data.keys():
        parts = path.split("/")
        if len(parts) > 1:
            dirs.add(f"- {parts[0]}/")
            if len(parts) > 2:
                dirs.add(f"  - {parts[0]}/{parts[1]}/")
    blueprint += "\n".join(sorted(list(dirs))[:30])

    return blueprint
