import asyncio
import json
import os
import shutil
import time
import zipfile
from datetime import datetime, timezone
from typing import Any

from db.models import Project
from services.ai_service import VectorSearchIndex, delete_session_chunks, run_audit_pipeline
from services.graph_service import analyze_directory
from services.intelligence_service import analyze_graph_intelligence, build_pipeline_telemetry
from services.parser_service import build_file_tree, generate_repo_map
from utils.storage import delete_project_workspace

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB


def _update_project(session_factory: Any, project_id: str, **fields: Any) -> None:
    with session_factory() as db:
        project = db.get(Project, project_id)
        if project is None:
            return
        for key, value in fields.items():
            setattr(project, key, value)
        project.last_accessed = datetime.now(timezone.utc)
        db.commit()


def extract_and_analyze_zip(zip_path: str, extract_dir: str):
    MAX_EXTRACTED_SIZE = 250 * 1024 * 1024  # 250MB limit
    MAX_FILES = 15000
    total_extracted_size = 0
    file_count = 0

    with zipfile.ZipFile(zip_path, "r") as zip_ref:
        if not zip_ref.infolist():
            raise ValueError("The uploaded ZIP file is empty.")

        for member in zip_ref.infolist():
            file_count += 1
            if file_count > MAX_FILES:
                raise ValueError(f"The archive contains too many files (exceeds {MAX_FILES}).")

            if member.file_size > MAX_FILE_SIZE:
                raise ValueError(f"File {member.filename} is too large (exceeds 50MB).")

            total_extracted_size += member.file_size
            if total_extracted_size > MAX_EXTRACTED_SIZE:
                raise ValueError("The repository is too large when extracted (exceeds 250MB). Please upload a smaller project.")

            target_path = os.path.abspath(os.path.join(extract_dir, member.filename))
            if not target_path.startswith(extract_dir + os.sep) and target_path != extract_dir:
                raise ValueError("Malicious archive detected: Path traversal attempt")

            if member.is_dir():
                os.makedirs(target_path, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                with zip_ref.open(member, "r") as source, open(target_path, "wb") as target:
                    shutil.copyfileobj(source, target, length=65536)

    G, files_data, all_chunks = analyze_directory(extract_dir)

    if not files_data:
        raise ValueError("The uploaded archive does not contain any supported source code files. It may be empty, contain only unsupported formats, or only folders.")

    repo_map = generate_repo_map(files_data, G, extract_dir)
    file_tree = build_file_tree(list(files_data.keys()))

    return G, files_data, all_chunks, repo_map, file_tree


async def process_upload_task(
    task_id: str,
    project_id: str,
    user_id: str,
    workspace_dir: str,
    extract_dir: str,
    zip_path: str,
    session_factory: Any,
    github_download_ms: int | None = None,
):
    completed = False
    try:
        stage_durations_ms: dict[str, int] = {}
        if github_download_ms is not None:
            stage_durations_ms["github_download"] = int(github_download_ms)

        _update_project(session_factory, project_id, message="Extracting and analyzing files...")

        def _run_extract():
            return extract_and_analyze_zip(zip_path, extract_dir)

        t_extract = time.perf_counter()
        G, files_data, all_chunks, repo_map, file_tree = await asyncio.to_thread(_run_extract)
        stage_durations_ms["extract_and_parse"] = int(round((time.perf_counter() - t_extract) * 1000))

        # Delete the uploaded/downloaded archive immediately after extraction
        if os.path.exists(zip_path):
            try:
                os.remove(zip_path)
            except Exception:
                pass

        _update_project(session_factory, project_id, message="Building search index...")
        t_index = time.perf_counter()
        search_index = VectorSearchIndex(project_id, user_id)
        await search_index.add_chunks_async(all_chunks)
        stage_durations_ms["index_embeddings"] = int(round((time.perf_counter() - t_index) * 1000))

        rf_nodes = []
        for node, data in G.nodes(data=True):
            rf_nodes.append({
                "id": node,
                "position": {"x": 0, "y": 0},
                "data": {"label": data.get("label", node)},
                "type": "customNode",
            })

        rf_edges = []
        for idx, (u, v) in enumerate(G.edges()):
            rf_edges.append({
                "id": f"e{idx}",
                "source": u,
                "target": v,
                "animated": True,
            })

        _update_project(session_factory, project_id, message="Running code audit...")
        audit_telemetry: dict[str, Any] = {}
        t_audit = time.perf_counter()
        audit_results = await run_audit_pipeline(extract_dir, files_data, telemetry_out=audit_telemetry)
        stage_durations_ms["audit"] = int(round((time.perf_counter() - t_audit) * 1000))

        _update_project(session_factory, project_id, message="Computing graph intelligence...")
        t_intel = time.perf_counter()
        intelligence_report = await asyncio.to_thread(analyze_graph_intelligence, G, files_data, audit_results)
        stage_durations_ms["intelligence"] = int(round((time.perf_counter() - t_intel) * 1000))

        duration_ms = sum(stage_durations_ms.values())
        language_breakdown: dict[str, int] = {}
        for meta in files_data.values():
            lang = (meta.get("language") or "other") if isinstance(meta, dict) else "other"
            language_breakdown[lang] = language_breakdown.get(lang, 0) + 1

        telemetry_report = build_pipeline_telemetry(
            total_files_parsed=len(files_data),
            total_edges_resolved=G.number_of_edges(),
            static_triage_flagged=audit_telemetry.get("static_triage_flagged", 0),
            static_triage_skipped=audit_telemetry.get("static_triage_skipped", 0),
            audit_cache_hits=audit_telemetry.get("audit_cache_hits", 0),
            audit_llm_files_analyzed=audit_telemetry.get("audit_llm_files_analyzed", 0),
            audit_llm_batches=audit_telemetry.get("audit_llm_batches", 0),
            duration_ms=duration_ms,
            stage_durations_ms=stage_durations_ms,
            language_breakdown=language_breakdown,
        )

        _update_project(
            session_factory,
            project_id,
            status="completed",
            message="Processing complete",
            error=None,
            extract_path=extract_dir,
            graph_json=json.dumps({"nodes": rf_nodes, "edges": rf_edges}),
            files_json=json.dumps(files_data),
            file_tree_json=json.dumps(file_tree),
            repo_map=repo_map,
            audit_results_json=json.dumps(audit_results),
            intelligence_json=json.dumps(intelligence_report),
            telemetry_json=json.dumps(telemetry_report),
        )
        completed = True
    except ValueError as e:
        _update_project(
            session_factory,
            project_id,
            status="failed",
            message="Processing failed",
            error=str(e),
        )
    except zipfile.BadZipFile:
        _update_project(
            session_factory,
            project_id,
            status="failed",
            message="Processing failed",
            error="Invalid or corrupted ZIP file.",
        )
    except Exception as e:
        print(f"Background Task Error ({task_id}): {str(e)}")
        _update_project(
            session_factory,
            project_id,
            status="failed",
            message="Processing failed",
            error=f"Failed to process upload: {str(e)}",
        )
    finally:
        if not completed:
            delete_session_chunks(project_id, user_id)
            delete_project_workspace(workspace_dir)
