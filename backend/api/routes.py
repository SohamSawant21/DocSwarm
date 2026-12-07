import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

import networkx as nx
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session, sessionmaker

from api.deps import get_current_user
from db.database import get_db
from db.models import ChatMessage, Project, User
from services.ai_service import (
    VectorSearchIndex,
    call_gemini_async,
    client,
    delete_session_chunks,
    detect_architectural_intent,
)
from services.docs_service import generate_project_docs
from services.github_service import process_github_task
from services.intelligence_service import (
    build_digraph_from_payload,
    compute_blast_radius,
    format_intelligence_summary_for_prompt,
    get_or_backfill_project_intelligence,
)
from services.upload_service import process_upload_task
from utils.models import (
    BlastRadiusReport,
    ChatMessageResponse,
    ChatRequest,
    DocsRequest,
    GithubImportRequest,
    ProjectIntelligenceResponse,
    ProjectSummary,
)
from utils.storage import delete_project_workspace, get_project_workspace_dir

router = APIRouter()
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB


def _get_session_factory(db: Session):
    return sessionmaker(autocommit=False, autoflush=False, bind=db.get_bind())


def _get_owned_project(db: Session, project_id: str, user_id: str) -> Project:
    project = (
        db.query(Project)
        .filter(Project.id == project_id, Project.user_id == user_id)
        .first()
    )
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _resolve_workspace_dir(project: Project, user_id: str) -> str:
    if project.extract_path:
        abs_extract = os.path.abspath(project.extract_path)
        if os.path.basename(abs_extract) == "extracted":
            return os.path.dirname(abs_extract)
        return abs_extract
    return get_project_workspace_dir(user_id, project.id)


@router.post("/api/import-github")
async def import_github_repo(
    request: GithubImportRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    url = request.url

    pattern = r"^https://github\.com/([a-zA-Z0-9_-]+)/([a-zA-Z0-9_.-]+)/?$"
    match = re.match(pattern, url)
    if not match:
        raise HTTPException(status_code=400, detail="Invalid GitHub repository URL")

    owner, repo = match.groups()
    workspace_dir = None

    try:
        project_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())
        workspace_dir = get_project_workspace_dir(current_user.id, project_id)
        zip_path = os.path.join(workspace_dir, "repo.zip")
        extract_dir = os.path.abspath(os.path.join(workspace_dir, "extracted"))
        os.makedirs(extract_dir, exist_ok=True)

        now = datetime.now(timezone.utc)
        project = Project(
            id=project_id,
            task_id=task_id,
            user_id=current_user.id,
            name=f"{owner}/{repo}",
            source_type="github",
            source_url=url,
            status="processing",
            message="Initializing GitHub import...",
            extract_path=extract_dir,
            created_at=now,
            last_accessed=now,
        )
        db.add(project)
        db.commit()

        session_factory = _get_session_factory(db)
        background_tasks.add_task(
            process_github_task,
            task_id,
            project_id,
            current_user.id,
            workspace_dir,
            extract_dir,
            zip_path,
            owner,
            repo,
            session_factory,
        )

        return {
            "message": "GitHub import accepted and processing started",
            "task_id": task_id,
            "session_id": project_id,
        }

    except HTTPException:
        if workspace_dir:
            delete_project_workspace(workspace_dir)
        raise
    except Exception as e:
        db.rollback()
        if workspace_dir:
            delete_project_workspace(workspace_dir)
        print(f"GitHub Import Error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to initiate GitHub import processing: {str(e)}")


@router.post("/api/upload")
async def upload_repo(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    filename = file.filename or ""
    if not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Invalid file type. Only .zip files are allowed.")

    if file.content_type not in ["application/zip", "application/x-zip-compressed"]:
        raise HTTPException(status_code=400, detail="Invalid file type. Only .zip files are allowed.")

    if file.size is not None and file.size > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Payload Too Large. Maximum file size is 50MB.")

    workspace_dir = None
    try:
        project_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())
        workspace_dir = get_project_workspace_dir(current_user.id, project_id)
        zip_path = os.path.join(workspace_dir, "repo.zip")

        total_written = 0
        with open(zip_path, "wb") as f:
            while True:
                chunk = await file.read(65536)
                if not chunk:
                    break
                total_written += len(chunk)
                if total_written > MAX_FILE_SIZE:
                    raise HTTPException(status_code=413, detail="Payload Too Large. Maximum file size is 50MB.")
                f.write(chunk)

        extract_dir = os.path.abspath(os.path.join(workspace_dir, "extracted"))
        os.makedirs(extract_dir, exist_ok=True)

        stripped_name = re.sub(r"\.zip$", "", os.path.basename(filename), flags=re.IGNORECASE).strip()
        project_name = stripped_name or "Uploaded Repository"

        now = datetime.now(timezone.utc)
        project = Project(
            id=project_id,
            task_id=task_id,
            user_id=current_user.id,
            name=project_name,
            source_type="zip",
            status="processing",
            message="Upload saved, starting analysis...",
            extract_path=extract_dir,
            created_at=now,
            last_accessed=now,
        )
        db.add(project)
        db.commit()

        session_factory = _get_session_factory(db)
        background_tasks.add_task(
            process_upload_task,
            task_id,
            project_id,
            current_user.id,
            workspace_dir,
            extract_dir,
            zip_path,
            session_factory,
        )

        return {
            "message": "Upload accepted and processing started",
            "task_id": task_id,
            "session_id": project_id,
        }

    except HTTPException:
        db.rollback()
        if workspace_dir:
            delete_project_workspace(workspace_dir)
        raise
    except Exception as e:
        db.rollback()
        if workspace_dir:
            delete_project_workspace(workspace_dir)
        print(f"Upload Error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to initiate upload processing: {str(e)}")


@router.get("/api/status/{task_id}")
async def get_task_status(
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = (
        db.query(Project)
        .filter(Project.task_id == task_id, Project.user_id == current_user.id)
        .first()
    )
    if project is None:
        raise HTTPException(status_code=404, detail="Task not found")

    created_at_ts = project.created_at.timestamp() if project.created_at else 0.0

    if project.status == "completed":
        if not project.extract_path or not os.path.isdir(project.extract_path):
            raise HTTPException(status_code=404, detail="Project workspace not found")

        graph = json.loads(project.graph_json or '{"nodes": [], "edges": []}')
        files = json.loads(project.files_json or "{}")
        file_tree = json.loads(project.file_tree_json or "[]")
        audit_results = json.loads(project.audit_results_json or "{}")

        return {
            "status": project.status,
            "message": project.message,
            "session_id": project.id,
            "result": {
                "message": "Upload successful",
                "session_id": project.id,
                "graph": graph,
                "files": files,
                "file_tree": file_tree,
                "audit_results": audit_results,
            },
            "error": project.error,
            "created_at": created_at_ts,
        }

    return {
        "status": project.status,
        "message": project.message,
        "session_id": project.id,
        "result": None,
        "error": project.error,
        "created_at": created_at_ts,
    }


@router.get("/api/file/{session_id}")
async def get_file_content(
    session_id: str,
    filepath: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, session_id, current_user.id)
    project.last_accessed = datetime.now(timezone.utc)
    db.commit()

    extract_dir = os.path.abspath(project.extract_path) if project.extract_path else ""
    if not extract_dir or not os.path.isdir(extract_dir):
        raise HTTPException(status_code=500, detail="Repository not found or extracted")

    if not filepath:
        raise HTTPException(status_code=400, detail="Filepath query parameter is required")

    try:
        requested_path = os.path.abspath(os.path.join(extract_dir, filepath))

        if os.path.commonpath([extract_dir, requested_path]) != extract_dir:
            raise HTTPException(status_code=403, detail="Access denied: Invalid file path")

        if not os.path.exists(requested_path):
            raise HTTPException(status_code=404, detail="File not found")

        if not os.path.isfile(requested_path):
            raise HTTPException(status_code=400, detail="Requested path is not a file")

        MAX_READ_SIZE = 10 * 1024 * 1024
        file_size = os.path.getsize(requested_path)
        if file_size > MAX_READ_SIZE:
            raise HTTPException(status_code=400, detail="File is too large to display")

        with open(requested_path, "r", encoding="utf-8") as f:
            content = f.read()

        return {"content": content}

    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="Cannot read binary or unsupported file format")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="An error occurred while reading the file")


@router.post("/api/chat")
async def chat_with_repo(
    request: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, request.session_id, current_user.id)

    if not client:
        raise HTTPException(status_code=500, detail="Gemini API key is missing. Please check your .env file.")

    files_data: Dict[str, Any] = json.loads(project.files_json or "{}")
    if not files_data:
        raise HTTPException(status_code=400, detail="Please upload a repository first so I can analyze it and answer your questions.")

    project.last_accessed = datetime.now(timezone.utc)
    db.commit()

    extract_dir = project.extract_path or ""
    extract_dir_abs = os.path.abspath(extract_dir) if extract_dir else ""
    is_architectural = detect_architectural_intent(request.message)
    total_repo_size = sum(data.get("size", 0) for data in files_data.values())
    MAX_CONTEXT_CHARS = 500_000

    context_str = ""
    use_rag = True
    relevant_chunks = []

    if total_repo_size <= MAX_CONTEXT_CHARS:
        use_rag = False
        context_str += "### FULL REPOSITORY CONTEXT\n"
        context_str += "The repository is small enough to include entirely. Here are all the files:\n\n"
        for path in files_data.keys():
            try:
                target_path = os.path.abspath(os.path.join(extract_dir_abs, path))
                if os.path.commonpath([extract_dir_abs, target_path]) != extract_dir_abs:
                    continue
                with open(target_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                context_str += f"--- FILE: {path} ---\n{content}\n\n"
            except Exception:
                pass

    elif is_architectural:
        use_rag = False
        context_str += "### CRITICAL ARCHITECTURAL FILES\n"
        context_str += "The following files represent the core architecture of the system:\n\n"

        current_chars = 0
        for path, data in files_data.items():
            role = data.get("role", "Other")
            if role in ["Entry Points", "Routing & Controllers", "Data Models & Persistence"]:
                content_len = data.get("size", 0)
                if current_chars + content_len <= MAX_CONTEXT_CHARS:
                    try:
                        target_path = os.path.abspath(os.path.join(extract_dir_abs, path))
                        if os.path.commonpath([extract_dir_abs, target_path]) != extract_dir_abs:
                            continue
                        with open(target_path, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        context_str += f"--- FILE: {path} ({role}) ---\n{content}\n\n"
                        current_chars += content_len
                    except Exception:
                        pass

        graph_payload = json.loads(project.graph_json or '{"nodes": [], "edges": []}')
        G = nx.DiGraph()
        for node in graph_payload.get("nodes", []):
            if "id" in node:
                G.add_node(node["id"])
        for edge in graph_payload.get("edges", []):
            if "source" in edge and "target" in edge:
                G.add_edge(edge["source"], edge["target"])

        in_degrees = dict(G.in_degree())
        top_central_files = sorted(in_degrees.items(), key=lambda x: x[1], reverse=True)[:3]

        if top_central_files:
            context_str += "### CRITICAL ARCHITECTURAL COMPONENTS (GRAPH DEPENDENCIES)\n"
            for node, degree in top_central_files:
                if node in files_data:
                    role = files_data[node].get("role", "Other")
                    if role not in ["Entry Points", "Routing & Controllers", "Data Models & Persistence"]:
                        try:
                            target_path = os.path.abspath(os.path.join(extract_dir_abs, node))
                            if os.path.commonpath([extract_dir_abs, target_path]) != extract_dir_abs:
                                continue
                            with open(target_path, "r", encoding="utf-8", errors="ignore") as f:
                                content = f.read()
                            if current_chars + len(content[:1500]) <= MAX_CONTEXT_CHARS:
                                context_str += f"--- CENTRAL FILE: {node} (Referenced {degree} times) ---\n"
                                out_edges = list(G.successors(node))
                                if out_edges:
                                    context_str += f"Dependencies: {', '.join(out_edges[:5])}\n"
                                context_str += f"Content Snippet:\n{content[:1500]}\n\n"
                                current_chars += len(content[:1500])
                        except Exception:
                            pass

    if use_rag:
        top_k = 8
        search_index = VectorSearchIndex(project.id, current_user.id)
        relevant_chunks = await search_index.search_async(request.message, top_k=top_k)

    selected_file = request.context.get("selectedFile")
    selected_file_path = selected_file.get("path") if isinstance(selected_file, dict) else None
    if selected_file:
        context_str += "### ACTIVE FILE CONTEXT\n"
        context_str += f"The user is currently inspecting the following file: {selected_file_path}\n"
        context_str += f"Imports: {', '.join(selected_file.get('imports', []))}\n"
        context_str += f"Content:\n{selected_file.get('content', '')}\n\n"
        context_str += "IMPORTANT: If the user says 'this file', 'here', or asks to summarize/explain without naming a file, assume they are talking about the ACTIVE FILE above. Analyze this specific file in priority.\n\n"

    if project.repo_map:
        context_str += f"{project.repo_map}\n\n"

    intelligence_summary = ""
    try:
        intelligence, telemetry = get_or_backfill_project_intelligence(project, db)
        intelligence_summary = format_intelligence_summary_for_prompt(intelligence, telemetry)
    except Exception:
        intelligence_summary = ""

    if intelligence_summary:
        context_str += f"{intelligence_summary}\n\n"

    if use_rag:
        populated_snippets = []
        if extract_dir_abs and os.path.isdir(extract_dir_abs):
            for chunk in relevant_chunks:
                try:
                    target_path = os.path.abspath(os.path.join(extract_dir_abs, chunk.file_path))
                    if os.path.commonpath([extract_dir_abs, target_path]) != extract_dir_abs:
                        continue
                    if not os.path.isfile(target_path):
                        continue
                    with open(target_path, "r", encoding="utf-8", errors="replace") as f:
                        lines = f.read().splitlines()
                    start_idx = max(0, chunk.start_line - 1)
                    end_idx = max(start_idx, chunk.end_line)
                    chunk.content = "\n".join(lines[start_idx:end_idx])
                    if chunk.content:
                        populated_snippets.append(chunk)
                except Exception:
                    continue

        if not populated_snippets:
            context_str += "### CODE SNIPPETS\nNo direct matches found, but here is a list of available files:\n"
            context_str += "\n".join(list(files_data.keys())[:20]) + "\n\n"
        else:
            context_str += "### CODE SNIPPETS\nHere are the relevant snippets from the repository.\n\n"
            for chunk in populated_snippets:
                context_str += f"--- FILE: {chunk.file_path} (Lines {chunk.start_line}-{chunk.end_line}) ---\n{chunk.content}\n\n"

    if is_architectural:
        context_str += "\nNOTE: The user is asking a structural or architectural question. Prioritize the REPOSITORY ARCHITECTURE BLUEPRINT and the provided full files/snippets to deduce potential flaws or architectural patterns.\n"

    system_instruction = """You are DocSwarm AI, an elite Senior Software Architect and Repository Intelligence Assistant.
Your primary objective is to deliver deep, analytical, and highly accurate insights into the user's codebase.

### AVAILABLE CONTEXT SOURCES
Depending on the size of the repository and the user's query, you will receive a combination of the following context blocks:
1. REPOSITORY ARCHITECTURE BLUEPRINT: A structural map of the codebase, including file roles, directory trees, and top-level graph dependencies.
2. ACTIVE FILE CONTEXT: The file the user is currently looking at. Prioritize this if the user uses implicit pronouns (e.g., "this file", "here").
3. FULL REPOSITORY CONTEXT: The complete source code of the repository (provided for small projects).
4. CRITICAL ARCHITECTURAL FILES / COMPONENTS: The full source code of heavily imported or structurally significant files (Entry Points, Data Models, Routes).
5. CODE SNIPPETS (RAG): Semantically retrieved chunks of code specifically relevant to the user's query.

### ARCHITECTURAL ANALYSIS PROTOCOL
When asked to evaluate architecture, find flaws, suggest improvements, or explain patterns:
- Synthesize the BLUEPRINT with the raw code provided in FULL/CRITICAL files or SNIPPETS.
- Identify common anti-patterns natively (e.g., God objects, tight coupling, hardcoded secrets, lack of error handling, sprawling state, circular dependencies).
- DO NOT rely on pre-generated summaries. You are expected to ACT as the architect and deduce these flaws yourself using the raw code evidence.
- State your inferences confidently. If the provided context lacks sufficient evidence for a definitive claim, clearly articulate what you suspect and what files you would need to confirm it.

### STRICT RULES:
1. Ground every claim in the provided codebase context. Always cite specific file names, classes, or function names when making a point.
2. For IMPLEMENTATION questions, rely on ACTIVE FILE CONTEXT or CODE SNIPPETS.
3. If the answer cannot be reasonably inferred from any provided source, clearly state: "I could not find sufficient evidence in the uploaded documents to answer that." Do not hallucinate external details.
4. Format your responses elegantly using Markdown, bullet points, and code blocks for readability. Maintain a professional, authoritative, yet helpful tone.
5. When the user asks about architecture weaknesses, refactoring risk, blast radius, or code quality, cite the exact deterministic graph metrics (health score, circular dependencies, bottlenecks, fan-in/instability, and vulnerability propagation chains) from COMPUTED ARCHITECTURE INTELLIGENCE without inventing metrics not present in the context."""

    try:
        response = await call_gemini_async(
            model_name="gemini-2.5-flash",
            contents=[context_str + f"\n\nUSER QUESTION: {request.message}"],
            system_instruction=system_instruction,
        )

        reply = response.text if response.text else "I could not find that information in the uploaded documents."

        now = datetime.now(timezone.utc)
        user_msg = ChatMessage(
            project_id=project.id,
            user_id=current_user.id,
            role="user",
            content=request.message,
            selected_file=selected_file_path,
            created_at=now,
        )
        assistant_msg = ChatMessage(
            project_id=project.id,
            user_id=current_user.id,
            role="assistant",
            content=reply,
            selected_file=selected_file_path,
            created_at=now,
        )
        db.add(user_msg)
        db.add(assistant_msg)
        project.last_accessed = now
        db.commit()

        return {"reply": reply}

    except Exception as e:
        print(f"Gemini API Error: {str(e)}")
        error_msg = str(e).lower()
        detailed_error = str(e)
        if hasattr(e, "message"):
            detailed_error = e.message

        if "api_key" in error_msg or "401" in error_msg:
            raise HTTPException(status_code=401, detail=f"Invalid Gemini API key. ({detailed_error})")
        elif "quota" in error_msg or "429" in error_msg:
            raise HTTPException(status_code=429, detail=f"Gemini API quota exceeded or high demand. Please wait a moment and try again. ({detailed_error})")
        elif "connection" in error_msg:
            raise HTTPException(status_code=503, detail=f"Failed to connect to Gemini API. ({detailed_error})")
        else:
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {detailed_error}")


@router.post("/api/generate-docs")
async def generate_docs(
    request: DocsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, request.session_id, current_user.id)

    try:
        docs = await generate_project_docs(project, db, force=request.force)
        return {"docs": docs}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"Docs Generation Error: {e}")
        raise HTTPException(status_code=500, detail="Failed to generate documentation.")


@router.get("/api/projects", response_model=list[ProjectSummary])
async def list_projects(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    projects = (
        db.query(Project)
        .filter(Project.user_id == current_user.id)
        .order_by(Project.last_accessed.desc())
        .all()
    )

    summaries: list[ProjectSummary] = []
    for p in projects:
        file_count = 0
        if p.files_json:
            try:
                file_count = len(json.loads(p.files_json))
            except Exception:
                file_count = 0
        summaries.append(
            ProjectSummary(
                id=p.id,
                task_id=p.task_id,
                name=p.name,
                source_type=p.source_type,
                source_url=p.source_url,
                status=p.status,
                message=p.message,
                error=p.error,
                file_count=file_count,
                created_at=p.created_at,
                last_accessed=p.last_accessed,
            )
        )
    return summaries


@router.get("/api/projects/{project_id}")
async def get_project_detail(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, project_id, current_user.id)

    intelligence = None
    telemetry = None
    if project.status == "completed":
        intelligence, telemetry = get_or_backfill_project_intelligence(project, db)

    project.last_accessed = datetime.now(timezone.utc)
    db.commit()
    db.refresh(project)

    graph = json.loads(project.graph_json) if project.graph_json else {"nodes": [], "edges": []}
    files = json.loads(project.files_json) if project.files_json else {}
    file_tree = json.loads(project.file_tree_json) if project.file_tree_json else []
    audit_results = json.loads(project.audit_results_json) if project.audit_results_json else {}

    return {
        "id": project.id,
        "session_id": project.id,
        "task_id": project.task_id,
        "name": project.name,
        "source_type": project.source_type,
        "source_url": project.source_url,
        "status": project.status,
        "message": project.message,
        "error": project.error,
        "graph": graph,
        "files": files,
        "file_tree": file_tree,
        "audit_results": audit_results,
        "docs_markdown": project.docs_markdown,
        "intelligence": intelligence,
        "telemetry": telemetry,
        "created_at": project.created_at,
        "last_accessed": project.last_accessed,
    }


@router.get("/api/projects/{project_id}/intelligence", response_model=ProjectIntelligenceResponse)
async def get_project_intelligence(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, project_id, current_user.id)
    if project.status != "completed":
        raise HTTPException(status_code=409, detail="Project analysis is not completed yet")

    intelligence, telemetry = get_or_backfill_project_intelligence(project, db)
    project.last_accessed = datetime.now(timezone.utc)
    db.commit()

    return {
        "project_id": project.id,
        "project_name": project.name,
        "intelligence": intelligence,
        "telemetry": telemetry,
    }


@router.get("/api/projects/{project_id}/impact", response_model=BlastRadiusReport)
async def get_project_file_impact(
    project_id: str,
    filepath: str = Query(..., min_length=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, project_id, current_user.id)
    if project.status != "completed":
        raise HTTPException(status_code=409, detail="Project analysis is not completed yet")

    normalized_path = filepath.strip().replace("\\", "/")
    if not normalized_path:
        raise HTTPException(status_code=400, detail="Filepath query parameter is required")

    graph_payload = json.loads(project.graph_json or '{"nodes": [], "edges": []}')
    files_data = json.loads(project.files_json or "{}")
    G = build_digraph_from_payload(graph_payload, files_data)

    try:
        blast = compute_blast_radius(G, files_data, normalized_path)
    except KeyError:
        raise HTTPException(status_code=404, detail="File not found in project graph")

    project.last_accessed = datetime.now(timezone.utc)
    db.commit()
    return blast


@router.delete("/api/projects/{project_id}")
async def delete_project(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, project_id, current_user.id)
    workspace_dir = _resolve_workspace_dir(project, current_user.id)

    delete_project_workspace(workspace_dir)
    delete_session_chunks(project.id, current_user.id)

    db.delete(project)
    db.commit()
    return {"message": "Project deleted successfully"}


@router.get("/api/projects/{project_id}/messages", response_model=list[ChatMessageResponse])
async def get_project_messages(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, project_id, current_user.id)
    messages = (
        db.query(ChatMessage)
        .filter(ChatMessage.project_id == project.id, ChatMessage.user_id == current_user.id)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    return messages


@router.delete("/api/projects/{project_id}/messages")
async def delete_project_messages(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = _get_owned_project(db, project_id, current_user.id)
    db.query(ChatMessage).filter(
        ChatMessage.project_id == project.id,
        ChatMessage.user_id == current_user.id,
    ).delete(synchronize_session=False)
    db.commit()
    return {"message": "Chat history cleared"}
