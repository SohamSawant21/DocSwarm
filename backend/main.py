import time
import os
import shutil
import asyncio
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from utils.state import sessions, tasks, SESSION_TTL
from services.ai_service import delete_session_chunks
from db.database import init_db
from api.routes import router
from api.auth_routes import auth_router

load_dotenv()


def _get_cors_origins() -> list[str]:
    raw_origins = os.getenv("CORS_ORIGINS") or os.getenv("FRONTEND_URL")
    if not raw_origins:
        return ["http://localhost:3000", "http://127.0.0.1:3000"]
    origins = [origin.strip().rstrip("/") for origin in raw_origins.split(",") if origin.strip()]
    return origins or ["http://localhost:3000", "http://127.0.0.1:3000"]

def cleanup_session(session_id: str):
    if session_id in sessions:
        session_data = sessions.pop(session_id)
        # Cleanup temp dir
        tmpdirname = session_data.get("tmpdirname")
        if tmpdirname and os.path.exists(tmpdirname):
            try:
                shutil.rmtree(tmpdirname)
            except Exception as e:
                print(f"Failed to delete temp dir {tmpdirname}: {e}")
                
        # Cleanup ChromaDB
        try:
            delete_session_chunks(session_id)
        except Exception as e:
            print(f"Failed to delete chroma docs for {session_id}: {e}")

    # Remove tasks associated with the evicted session to avoid stale task state
    matching_tasks = [tid for tid, tdata in tasks.items() if tdata.get("session_id") == session_id]
    for tid in matching_tasks:
        tasks.pop(tid, None)

async def session_cleanup_task():
    while True:
        try:
            now = time.time()
            expired = [sid for sid, data in sessions.items() if now - data.get("last_accessed", now) > SESSION_TTL]
            for sid in expired:
                print(f"Cleaning up expired session {sid}")
                cleanup_session(sid)
                
            # Also clean up old tasks to prevent memory leak there
            expired_tasks = [tid for tid, tdata in tasks.items() if now - tdata.get("created_at", now) > SESSION_TTL * 2]
            for tid in expired_tasks:
                tasks.pop(tid, None)
                
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"Cleanup task error: {e}")
        await asyncio.sleep(60)  # Run every minute

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    task = asyncio.create_task(session_cleanup_task())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    # On shutdown, clean up ALL sessions to not leave dangling temp dirs
    for sid in list(sessions.keys()):
        cleanup_session(sid)

app = FastAPI(title="DocSwarm GraphOS API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(router)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
