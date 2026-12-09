import concurrent.futures
import os
import posixpath
import re
from typing import Any

import networkx as nx

from .parser_service import process_file_task

_SUPPORTED_EXTENSIONS = frozenset({
    ".py",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".java",
    ".c",
    ".h",
    ".cpp",
    ".cc",
    ".cxx",
    ".hpp",
    ".hh",
    ".hxx",
    ".go",
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
})

_SUPPORTED_FILENAMES = frozenset({
    "go.mod",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "cmakelists.txt",
    "makefile",
    "dockerfile",
})

_EXCLUDED_DIRS = frozenset({
    ".git",
    "node_modules",
    "venv",
    ".venv",
    "env",
    ".env",
    "__pycache__",
    ".next",
    "dist",
    "build",
    "out",
    "target",
    "bin",
    "obj",
    "vendor",
    "cmake-build-debug",
    "cmake-build-release",
    "__MACOSX",
    ".idea",
    ".vscode",
    ".gradle",
})

_JS_TS_EXTENSIONS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")
_C_CPP_EXTENSIONS = (".h", ".hpp", ".hh", ".hxx", ".c", ".cpp", ".cc", ".cxx")
_PACKAGE_EDGE_CAP = 25
_GO_MODULE_RE = re.compile(r'^\s*module\s+["\']?([^\s"\']+)["\']?')


def _build_suffix_map(file_ids: list[str], *, strip_init_py: bool = False, strip_index_js: bool = False) -> dict[str, str]:
    suffix_map: dict[str, str] = {}
    for target_id in sorted(file_ids):
        target_no_ext = os.path.splitext(target_id)[0]
        parts = target_no_ext.split("/")
        for i in range(len(parts)):
            suffix = "/".join(parts[i:])
            if suffix not in suffix_map:
                suffix_map[suffix] = target_id

            if strip_index_js and target_no_ext.endswith("/index") and suffix.endswith("/index"):
                dir_suffix = suffix[:-6]
                if dir_suffix and dir_suffix not in suffix_map:
                    suffix_map[dir_suffix] = target_id
            elif strip_init_py and target_no_ext.endswith("/__init__") and suffix.endswith("/__init__"):
                dir_suffix = suffix[:-9]
                if dir_suffix and dir_suffix not in suffix_map:
                    suffix_map[dir_suffix] = target_id
    return suffix_map


def _join_posix(base_dir: str, subpath: str) -> str:
    if not base_dir:
        return subpath
    if not subpath:
        return base_dir
    return f"{base_dir}/{subpath}"


def _resolve_python_edges(
    node_id: str,
    node_dir: str,
    imp: dict[str, Any],
    existing_files: set[str],
    py_suffix_map: dict[str, str],
) -> list[str]:
    raw = str(imp.get("raw") or "")
    level = int(imp.get("level") or 0)
    symbols: list[str] = list(imp.get("symbols") or [])
    targets: list[str] = []

    def _probe_module(mod_base: str) -> str | None:
        if not mod_base:
            return None
        for candidate in (f"{mod_base}.py", f"{mod_base}/__init__.py"):
            if candidate in existing_files:
                return candidate
        return None

    if level > 0:
        dir_parts = [p for p in node_dir.split("/") if p]
        up_count = level - 1
        if up_count > len(dir_parts):
            return []
        base_parts = dir_parts[: len(dir_parts) - up_count]
        base_dir = "/".join(base_parts)

        if raw == "":
            for sym in symbols:
                found = _probe_module(_join_posix(base_dir, sym))
                if found and found not in targets:
                    targets.append(found)
            if not targets:
                pkg_init = _join_posix(base_dir, "__init__.py")
                if pkg_init in existing_files and pkg_init != node_id:
                    targets.append(pkg_init)
            return targets

        raw_path = raw.replace(".", "/")
        target_base = _join_posix(base_dir, raw_path)
        direct = _probe_module(target_base)
        if direct:
            targets.append(direct)
        else:
            for sym in symbols:
                found = _probe_module(_join_posix(target_base, sym))
                if found and found not in targets:
                    targets.append(found)
        return targets

    # Absolute Python import (level == 0)
    raw_path = raw.replace(".", "/")
    direct = _probe_module(raw_path)
    if direct:
        return [direct]

    for sym in symbols:
        found = _probe_module(_join_posix(raw_path, sym))
        if found and found not in targets:
            targets.append(found)
    if targets:
        return targets

    if raw_path in py_suffix_map:
        candidate = py_suffix_map[raw_path]
        if candidate != node_id:
            return [candidate]

    for sym in symbols:
        sub_key = _join_posix(raw_path, sym)
        if sub_key in py_suffix_map:
            candidate = py_suffix_map[sub_key]
            if candidate != node_id and candidate not in targets:
                targets.append(candidate)

    return targets


def _resolve_js_ts_edge(
    node_id: str,
    node_dir: str,
    imp: dict[str, Any],
    existing_files: set[str],
    js_suffix_map: dict[str, str],
) -> str | None:
    raw = str(imp.get("raw") or "").replace("\\", "/")
    if not raw:
        return None

    if raw.startswith("."):
        target_base = posixpath.normpath(posixpath.join(node_dir or ".", raw))
        if target_base in (".", "..") or target_base.startswith("../"):
            target_base = raw
    else:
        target_base = re.sub(r"^[@~]/?", "", raw)

    if target_base in existing_files:
        return target_base

    possible_paths = [
        f"{target_base}.js",
        f"{target_base}.ts",
        f"{target_base}.jsx",
        f"{target_base}.tsx",
        f"{target_base}.mjs",
        f"{target_base}.cjs",
        f"{target_base}/index.js",
        f"{target_base}/index.ts",
        f"{target_base}/index.jsx",
        f"{target_base}/index.tsx",
    ]
    for p in possible_paths:
        if p in existing_files:
            return p

    clean_imp = re.sub(r"^(\./|\.\./)+", "", raw)
    clean_imp = re.sub(r"^[@~]/?", "", clean_imp)
    clean_imp = re.sub(r"\.(js|ts|jsx|tsx|mjs|cjs)$", "", clean_imp)
    candidate = js_suffix_map.get(clean_imp)
    if candidate and candidate != node_id:
        return candidate
    return None


def _build_java_indexes(
    files_data: dict[str, dict[str, Any]],
) -> tuple[dict[str, str], dict[str, list[str]]]:
    java_fqn_map: dict[str, str] = {}
    java_package_map: dict[str, list[str]] = {}

    for nid in sorted(files_data.keys()):
        if not nid.endswith(".java"):
            continue
        meta = files_data[nid]
        pkg = meta.get("package_name")
        stem = os.path.splitext(os.path.basename(nid))[0]
        type_names = [stem]
        for sym in meta.get("symbols") or []:
            if sym.get("kind") in ("class", "interface", "enum"):
                sname = sym.get("name")
                if sname and sname != "<anonymous>" and sname not in type_names:
                    type_names.append(sname)

        if pkg:
            java_package_map.setdefault(pkg, []).append(nid)
            for tname in type_names:
                fqn = f"{pkg}.{tname}"
                if fqn not in java_fqn_map:
                    java_fqn_map[fqn] = nid
        else:
            for tname in type_names:
                if tname not in java_fqn_map:
                    java_fqn_map[tname] = nid

    return java_fqn_map, java_package_map


def _resolve_java_edges(
    node_id: str,
    imp: dict[str, Any],
    java_fqn_map: dict[str, str],
    java_package_map: dict[str, list[str]],
) -> list[str]:
    raw = str(imp.get("raw") or "")
    if not raw:
        return []

    if imp.get("is_wildcard"):
        targets = [t for t in java_package_map.get(raw, []) if t != node_id]
        return targets[:_PACKAGE_EDGE_CAP]

    target = java_fqn_map.get(raw)
    if target is None and "." in raw:
        target = java_fqn_map.get(raw.rsplit(".", 1)[0])
    if target and target != node_id:
        return [target]
    return []


def _build_c_header_suffix_map(existing_files: set[str]) -> dict[str, list[str]]:
    suffix_map: dict[str, list[str]] = {}
    for nid in sorted(existing_files):
        if not nid.lower().endswith(_C_CPP_EXTENSIONS):
            continue
        parts = nid.split("/")
        for i in range(len(parts)):
            suffix = "/".join(parts[i:])
            suffix_map.setdefault(suffix, []).append(nid)
    return suffix_map


def _pick_best_c_match(candidates: list[str], node_id: str, node_dir: str) -> str | None:
    filtered = [c for c in candidates if c != node_id]
    if not filtered:
        return None
    if len(filtered) == 1:
        return filtered[0]

    node_parts = [p for p in node_dir.split("/") if p]

    def _rank(candidate: str) -> tuple[int, int, str]:
        cand_parts = [p for p in os.path.dirname(candidate).split("/") if p]
        shared = 0
        for a, b in zip(node_parts, cand_parts):
            if a == b:
                shared += 1
            else:
                break
        return (-shared, len(candidate), candidate)

    return min(filtered, key=_rank)


def _resolve_c_cpp_edge(
    node_id: str,
    node_dir: str,
    imp: dict[str, Any],
    existing_files: set[str],
    c_header_suffix_map: dict[str, list[str]],
) -> str | None:
    raw = str(imp.get("raw") or "").replace("\\", "/").strip()
    if not raw:
        return None

    kind = imp.get("kind")
    if kind == "local_include":
        rel_candidate = posixpath.normpath(posixpath.join(node_dir or ".", raw))
        if rel_candidate in existing_files and rel_candidate != node_id:
            return rel_candidate
        clean_raw = re.sub(r"^\./", "", raw)
        candidates = c_header_suffix_map.get(clean_raw) or c_header_suffix_map.get(raw) or []
        return _pick_best_c_match(candidates, node_id, node_dir)

    if kind == "system_include":
        if raw in existing_files and raw != node_id:
            return raw
        if "/" in raw and raw in c_header_suffix_map:
            return _pick_best_c_match(c_header_suffix_map[raw], node_id, node_dir)

    return None


def _build_go_indexes(
    extract_dir: str,
    existing_files: set[str],
) -> tuple[list[tuple[str, str]], dict[str, list[str]]]:
    go_modules: list[tuple[str, str]] = []
    for nid in sorted(existing_files):
        if os.path.basename(nid).lower() != "go.mod":
            continue
        mod_path = ""
        try:
            with open(os.path.join(extract_dir, nid), "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    m = _GO_MODULE_RE.match(line)
                    if m:
                        mod_path = m.group(1).strip()
                        break
        except Exception:
            mod_path = ""
        if mod_path:
            mod_dir = os.path.dirname(nid)
            go_modules.append((mod_dir, mod_path))

    go_modules.sort(key=lambda item: (-len(item[1]), item[0]))

    go_dir_files: dict[str, list[str]] = {}
    for nid in sorted(existing_files):
        if not nid.endswith(".go"):
            continue
        if os.path.basename(nid).endswith("_test.go"):
            continue
        dir_key = os.path.dirname(nid)
        go_dir_files.setdefault(dir_key, []).append(nid)

    return go_modules, go_dir_files


def _resolve_go_edges(
    node_id: str,
    node_dir: str,
    imp: dict[str, Any],
    go_modules: list[tuple[str, str]],
    go_dir_files: dict[str, list[str]],
) -> list[str]:
    raw = str(imp.get("raw") or "").replace("\\", "/").strip()
    if not raw:
        return []

    target_dir: str | None = None
    if imp.get("is_relative"):
        rel = posixpath.normpath(posixpath.join(node_dir or ".", raw))
        target_dir = "" if rel == "." else rel
    else:
        for mod_dir, mod_path in go_modules:
            if raw == mod_path:
                target_dir = mod_dir
                break
            if raw.startswith(mod_path + "/"):
                sub = raw[len(mod_path) + 1:]
                target_dir = _join_posix(mod_dir, sub)
                break
        if target_dir is None and not go_modules and raw in go_dir_files:
            target_dir = raw

    if target_dir is None:
        return []

    candidates = [t for t in go_dir_files.get(target_dir, []) if t != node_id]
    return candidates[:_PACKAGE_EDGE_CAP]


def analyze_directory(extract_dir: str):
    G = nx.DiGraph()
    files_data: dict[str, dict[str, Any]] = {}
    all_chunks = []
    file_tasks: list[tuple[str, str]] = []

    for root, dirs, files in os.walk(extract_dir):
        dirs[:] = sorted(d for d in dirs if d not in _EXCLUDED_DIRS)

        for file in sorted(files):
            if file.startswith(".") or file.startswith("._"):
                continue

            lower_file = file.lower()
            _, ext = os.path.splitext(lower_file)
            if ext in _SUPPORTED_EXTENSIONS or lower_file in _SUPPORTED_FILENAMES:
                filepath = os.path.join(root, file)
                rel_path = os.path.relpath(filepath, extract_dir)
                node_id = rel_path.replace("\\", "/")
                file_tasks.append((node_id, filepath))

    if len(file_tasks) <= 8:
        results = [process_file_task(t) for t in file_tasks]
    else:
        max_workers = min(os.cpu_count() or 2, 4)
        with concurrent.futures.ProcessPoolExecutor(max_workers=max_workers) as executor:
            results = list(executor.map(process_file_task, file_tasks))

    for res in results:
        node_id = res["node_id"]
        all_chunks.extend(res["chunks"])
        files_data[node_id] = {
            "label": res["label"],
            "imports": res["imports"],
            "role": res["role"],
            "size": res["size"],
            "audit_flags": res["audit_flags"],
            "file_hash": res["file_hash"],
            "language": res["language"],
            "ast_language": res["ast_language"],
            "package_name": res["package_name"],
            "ast_imports": res["ast_imports"],
            "symbols": res["symbols"],
        }
        G.add_node(node_id, label=res["label"], type="customNode")

    existing_files = set(files_data.keys())

    py_suffix_map = _build_suffix_map(
        [nid for nid in existing_files if nid.endswith(".py")],
        strip_init_py=True,
    )
    js_suffix_map = _build_suffix_map(
        [nid for nid in existing_files if nid.lower().endswith(_JS_TS_EXTENSIONS)],
        strip_index_js=True,
    )
    java_fqn_map, java_package_map = _build_java_indexes(files_data)
    c_header_suffix_map = _build_c_header_suffix_map(existing_files)
    go_modules, go_dir_files = _build_go_indexes(extract_dir, existing_files)

    for node_id, data in files_data.items():
        node_dir = os.path.dirname(node_id)
        ast_lang = data.get("ast_language")
        ast_imports = data.get("ast_imports") or []

        if ast_lang == "python":
            for imp in ast_imports:
                for target in _resolve_python_edges(node_id, node_dir, imp, existing_files, py_suffix_map):
                    G.add_edge(node_id, target)
        elif ast_lang in ("javascript", "typescript", "tsx"):
            for imp in ast_imports:
                target = _resolve_js_ts_edge(node_id, node_dir, imp, existing_files, js_suffix_map)
                if target:
                    G.add_edge(node_id, target)
        elif ast_lang == "java":
            for imp in ast_imports:
                for target in _resolve_java_edges(node_id, imp, java_fqn_map, java_package_map):
                    G.add_edge(node_id, target)
        elif ast_lang in ("c", "cpp"):
            for imp in ast_imports:
                target = _resolve_c_cpp_edge(node_id, node_dir, imp, existing_files, c_header_suffix_map)
                if target:
                    G.add_edge(node_id, target)
        elif ast_lang == "go":
            for imp in ast_imports:
                for target in _resolve_go_edges(node_id, node_dir, imp, go_modules, go_dir_files):
                    G.add_edge(node_id, target)

    # Strip transient AST metadata so persisted files_json stays lean.
    for data in files_data.values():
        data.pop("ast_imports", None)
        data.pop("package_name", None)
        data.pop("ast_language", None)
        data.pop("symbols", None)

    return G, files_data, all_chunks
