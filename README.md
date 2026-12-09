# DocSwarm

A full-stack code intelligence workspace that maps repository dependency graphs, runs static + LLM security/architecture audits, generates project documentation, and provides persistent context-aware codebase chat.

---

## Features

- **Dual Ingestion:** Upload `.zip` archives (`<= 50 MB`, max `15,000` files / `250 MB` extracted, path-traversal guarded) or import public GitHub repositories (`https://github.com/<owner>/<repo>`, auto-resolving default branch with `main`/`master` fallback and `50 MB` streaming cap).
- **Interactive Dependency Graph (`/dashboard`):** Directed module import graph built with Tree-sitter AST extraction and NetworkX, laid out via Dagre in React Flow, with role filtering, test-file toggling, search highlighting, interactive **Blast Radius**, **Cycles**, and **Security Exposure** overlays, per-node structural metrics (`fan_in`, `fan_out`, `instability`, `risk_level`), `800`-node contextual subgraph capping for large repositories, and `1920x1080` PNG/SVG export.
- **Graph Intelligence & Blast-Radius Engine (`/insights`):** Pure deterministic NetworkX analytics (`intelligence_service.py`) providing reverse-BFS Blast Radius impact simulation, Tarjan SCC circular dependency detection, Robert C. Martin Instability ($I = \frac{\text{fan\_out}}{\text{fan\_in} + \text{fan\_out}}$) & God-file bottleneck ranking, static orphan candidates, vulnerability propagation chains to entry points/routes, a transparent 0–100 Health Score (`A`–`F`), a **Codebase Languages** distribution breakdown (`telemetry.language_breakdown` with client fallback for legacy projects), pipeline efficiency telemetry (triage skipped, SQLite cache hits, LLM calls avoided, per-stage timings), and one-click deep links into `/dashboard` graph overlays.
- **File Explorer & Source Viewer:** Virtualized directory tree (`react-virtuoso`) paired with a read-only Monaco editor (`<= 10 MB` UTF-8 text files, strict `os.path.commonpath` path-containment enforcement) supporting multi-language syntax highlighting across all parsed languages.
- **Two-Stage Security & Architecture Audit (`/audit`):**
  1. Deterministic Tree-sitter AST + regex static triage (`audit_service.py`) scanning for secret patterns, high-risk keywords, and language-specific dangerous calls/sinks across Python, JS/TS/TSX, Java, C/C++, and Go (immune to false positives inside comments and string literals).
  2. Structured JSON review via Gemini (`gemini-2.5-flash`) with versioned (`v2-treesitter`) SHA-256 SQLite result caching (`audit_cache.db`) and severity sorting (`Critical`, `High`, `Medium`, `Low`).
- **AI Documentation Generator (`/docs`):** Generates structured Markdown project documentation (`README.md` preview, session caching, `force` regeneration, and client-side download).
- **Context-Aware AI Chat & Persistent History:** Automatically selects full-repo context (`<= 500,000` chars), architectural blueprint + central files, or per-user/per-project ChromaDB RAG (`text-embedding-004` + AST symbol-boundary semantic chunks retrieved by line range from disk), grounds every prompt with computed graph intelligence (`health`, `cycles`, `bottlenecks`, `vulnerability_propagation`), and persists user and assistant messages per project.
- **Self-Hosted Auth & Persistent Workspaces (`/login`, `/signup`, `/projects`):** Argon2id password hashing (`pwdlib[argon2]`), HS256 JWT access tokens (`PyJWT`), rotating `HttpOnly` refresh cookies with reuse detection, strict `user_id` tenant isolation, and persistent per-user workspaces.
- **Companion CLI Link (`/cli`):** Public informational page linking to the external `DocSwarm_CLI` installer (`DocSwarm_CLI` is hosted separately and not bundled in this repository).

---

## Supported Languages & Analysis Capabilities

| Language | Extensions | AST Import Extraction | Language-Aware Graph Edge Resolution | Semantic Chunking | Phase 1 AST Security Triage (`v2-treesitter`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Python** | `.py` | `import`, `from ... import`, relative dot levels, wildcards (comment/string immune) | Relative directory traversal, dotted modules, package `__init__.py`, Python suffix fallback | Decorated defs, functions, classes (`<= 80` lines) | `eval`, `exec`, `os.system`/`popen`, `pickle`/`marshal`, `subprocess(..., shell=True)`, unsafe `yaml.load` |
| **JavaScript** | `.js`, `.jsx`, `.mjs`, `.cjs` | ES `import`, re-exports, `require("...")`, static `import("...")` | Relative paths, `@/` & `~/` aliases, extension/index probing, JS/TS suffix fallback | Functions, classes, methods, top-level arrow functions | `eval`, `Function`/`new Function`, `document.write`, `child_process` `exec`/`execSync`/`spawn(shell:true)`, `innerHTML`/`outerHTML`, `dangerouslySetInnerHTML` |
| **TypeScript / TSX** | `.ts`, `.tsx` | ES `import`, type imports, re-exports, `require`/`import()` | Relative paths, `@/` & `~/` aliases, extension/index probing, JS/TS suffix fallback | Interfaces, types, enums, abstract/classes, methods, arrow functions | Same AST call & DOM/JSX XSS rules as JavaScript with TypeScript/TSX syntax support |
| **Java** | `.java` | `package` declaration, class/static/wildcard `import` | Package & FQN index resolution, static member fallback, capped package wildcards (ignores JDK/external) | Classes, interfaces, enums, records, constructors, methods | `Runtime.exec`, `ProcessBuilder`, `ObjectInputStream`/`readObject`, `ScriptEngine.eval` |
| **C** | `.c`, `.h` | `#include "local.h"` vs `#include <system.h>` | Relative path & shared-prefix repo header matching; ignores stdlib `<...>` headers | Functions, structs, enums (with bodies) | `system`, `popen`, `gets`, `strcpy`, `strcat`, `sprintf`, `vsprintf` |
| **C++** | `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh`, `.hxx` (plus `.h` auto-promotion) | `#include` extraction with automatic C→C++ `.h` header promotion | Relative path, repo header suffix matching, multi-segment `<proj/hdr.hpp>` resolution | Namespaces, classes, structs, enums, functions, `template` spans | `system`, `popen`, `gets`, `strcpy`, `strcat`, `sprintf`, `vsprintf` (including `std::*` calls) |
| **Go** | `.go` (`go.mod`) | `package` clause, single & grouped `import (...)` with aliases/`.`/`_` | `go.mod` module prefix mapping + non-test `.go` directory resolution (ignores stdlib) | Functions, receiver methods, structs, interfaces, type aliases | `os/exec` `Command`/`CommandContext`, `unsafe.Pointer`, `html/template` `HTML`/`JS`/`HTMLAttr`, `InsecureSkipVerify: true` |

---

## Tech Stack & Architecture

- **Frontend:** Next.js `16.2.4` (App Router), React `19.2.4`, TypeScript `5.9.3`, Tailwind CSS v4, `@xyflow/react` `12.10.2`, `dagre` `0.8.5`, `@monaco-editor/react` `4.7.0`, `zustand` `5.0.15`, `react-virtuoso` `4.18.11`, `react-markdown` `10.1.0`, `html-to-image` `1.11.11`
- **Backend:** FastAPI `0.136.1`, Uvicorn `0.46.0`, Pydantic `2.13.3`, SQLAlchemy `2.1.10`, PyJWT `2.15.1`, `pwdlib[argon2]` `0.4.2`, NetworkX `3.6.1`, `tree-sitter` `0.27.0` (+ prebuilt Python, JS, TS/TSX, Java, C, C++, Go grammars), ChromaDB `0.4.24`, `google-genai` `2.7.0`, `httpx` `0.28.1`
- **Persistence:** SQLite (`docswarm.db`, WAL + foreign keys enabled; PostgreSQL-ready via `DATABASE_URL`), SQLite audit cache (`audit_cache.db`), local ChromaDB (`./chroma_db`), and per-user disk workspaces (`backend/storage/workspaces/<user_id>/<project_id>/`)

```text
+-----------------------------------------------------------------------+
| Next.js 16 Frontend (/login, /signup, /, /projects, /dashboard, ...)  |
|  - In-memory JWT accessToken (Zustand useAuthStore)                   |
|  - apiFetch() with single-flight /api/auth/refresh cookie rotation    |
+-----------------------------------+-----------------------------------+
                                    | HTTPS/HTTP + Bearer + HttpOnly Cookie
                                    v
+-----------------------------------------------------------------------+
| FastAPI Backend (backend/main.py)                                     |
|  - Auth: /api/auth/* (Argon2id + PyJWT + RefreshToken rotation)       |
|  - Workspace/Analysis: BackgroundTasks + ProcessPoolExecutor parser   |
+--------+--------------------------+-------------------------+---------+
         |                          |                         |
         v                          v                         v
+-----------------+      +--------------------+     +-------------------+
| SQLAlchemy DB   |      | ChromaDB & SQLite  |     | Google Gemini API |
| users, projects |      | ./chroma_db (RAG)  |     | gemini-2.5-flash  |
| refresh_tokens  |      | audit_cache.db     |     | text-embedding-004|
| chat_messages   |      | storage/workspaces |     +-------------------+
+-----------------+      +--------------------+
```

---

## API Reference

All routes outside `/api/auth/*` require `Authorization: Bearer <access_token>` and enforce `Project.user_id == current_user.id` (returning `404` for missing or cross-tenant resources).

### Authentication (`/api/auth`)

| Method | Path | Description |
| :--- | :--- | :--- |
| `POST` | `/api/auth/signup` | Create user account (`email`, `password`, `full_name`), return `access_token` and set `HttpOnly` refresh cookie |
| `POST` | `/api/auth/login` | Authenticate credentials, return `access_token` and set `HttpOnly` refresh cookie |
| `POST` | `/api/auth/refresh` | Rotate `HttpOnly` refresh cookie (`docswarm_refresh_token`) with reuse detection and return a new `access_token` |
| `POST` | `/api/auth/logout` | Revoke current refresh token in DB and clear refresh cookie |
| `GET` | `/api/auth/me` | Return authenticated user profile (`UserResponse`) |

### Ingestion & Analysis

| Method | Path | Description |
| :--- | :--- | :--- |
| `POST` | `/api/upload` | Upload a `.zip` repository (`<= 50 MB`), persist `Project` row, and start background extraction/indexing/audit (`{ message, task_id, session_id }`) |
| `POST` | `/api/import-github` | Validate public GitHub URL, stream archive (`<= 50 MB`), and start background analysis (`{ message, task_id, session_id }`) |
| `GET` | `/api/status/{task_id}` | Poll background job status (`processing`, `completed`, `failed`) and hydrated graph/files/tree/audit payload |
| `GET` | `/api/file/{session_id}?filepath=...` | Read UTF-8 source file (`<= 10 MB`) from project workspace with path-traversal protection |
| `POST` | `/api/chat` | Query DocSwarm AI (`{ message, session_id, context }`); persists both user and assistant `ChatMessage` rows |
| `POST` | `/api/generate-docs` | Generate or return cached Markdown documentation (`{ session_id, force? }`) |

### Projects & Chat History

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/api/projects` | List authenticated user's projects ordered by `last_accessed` descending |
| `GET` | `/api/projects/{project_id}` | Hydrate full project graph, files, file tree, audit results, cached docs, intelligence, and telemetry |
| `GET` | `/api/projects/{project_id}/intelligence` | Return deterministic graph intelligence report (`health`, `cycles`, `bottlenecks`, `orphans`, `vulnerability_propagation`, `node_metrics`) and pipeline telemetry (lazily backfilling legacy projects) |
| `GET` | `/api/projects/{project_id}/impact?filepath=...` | Compute reverse-BFS blast radius (`direct_dependents`, `transitive_dependents`, `impacted_entry_points`, `impacted_routes`, `impacted_edges`) for a given file |
| `DELETE` | `/api/projects/{project_id}` | Delete project DB record (cascading messages), disk workspace, and scoped ChromaDB chunks |
| `GET` | `/api/projects/{project_id}/messages` | List persisted chat history for a project in chronological order |
| `DELETE` | `/api/projects/{project_id}/messages` | Clear persisted chat history for a project |

---

## Local Setup & Environment Variables

Copy [.env.example](file:///D:/Hackathon/Mumbai/Project/DocSwarm/.env.example) to `.env` at the repository root and configure `frontend/.env.local`.

### Environment Variables

| Name | Location | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `GEMINI_API_KEY` | Root `.env` | `None` (required for AI features) | Google Gemini API key for chat, docs, embeddings, and Phase 2 audit |
| `DATABASE_URL` | Root `.env` | `sqlite:///<abs>/backend/docswarm.db` | SQLAlchemy database URL (SQLite default; supports PostgreSQL) |
| `JWT_SECRET_KEY` | Root `.env` | Dev fallback (`RuntimeError` if `< 32` chars when `ENV=production`) | HS256 JWT signing secret |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Root `.env` | `15` | Access token lifetime in minutes |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Root `.env` | `7` | Refresh cookie/DB token lifetime in days |
| `COOKIE_SECURE` | Root `.env` | `false` (`true` forced when `ENV=production`) | Sets `Secure` attribute on refresh cookie |
| `CORS_ORIGINS` | Root `.env` | `http://localhost:3000,http://127.0.0.1:3000` | Comma-separated allowed CORS origins (`FRONTEND_URL` fallback) |
| `ENV` | Root `.env` | `development` | Runtime mode (`development` / `production`) |
| `DOCSWARM_STORAGE_DIR` | Root `.env` | `<abs>/backend/storage/workspaces` | Base directory for extracted per-user project workspaces |
| `NEXT_PUBLIC_API_URL` | `frontend/.env.local` | `http://localhost:8000` | Backend base URL used by the Next.js client |

> **Local Cookie Hostname Parity:** Refresh cookies use `SameSite=Lax` scoped to `/api/auth`. For reliable cookie persistence across page reloads in all browsers, match the hostname between your browser URL and `NEXT_PUBLIC_API_URL` (e.g., open `http://localhost:3000` with `NEXT_PUBLIC_API_URL=http://localhost:8000`, or `http://127.0.0.1:3000` with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8000`).

### Run Locally

**1. Backend (FastAPI)**

```powershell
cd backend
python -m venv venv
.\venv\Scripts\pip.exe install -r requirements.txt
.\venv\Scripts\python.exe main.py
```

Starts the API server at `http://0.0.0.0:8000`.

**2. Frontend (Next.js)**

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` (or `http://127.0.0.1:3000` to match `frontend/.env.local`).

---

## Testing & Verification

**Backend**

```powershell
cd backend
.\venv\Scripts\python.exe -m unittest discover -s tests
.\venv\Scripts\python.exe -m tests.test_file_endpoint
```

**Frontend**

```powershell
cd frontend
npm run lint
npm run build
```
