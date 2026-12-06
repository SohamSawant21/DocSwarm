import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import sessionmaker

from api.auth_routes import auth_router
from api.routes import router
from db.database import SessionLocal, init_db
from db.models import Project

load_dotenv()


def _get_cors_origins() -> list[str]:
    raw_origins = os.getenv("CORS_ORIGINS") or os.getenv("FRONTEND_URL")
    if not raw_origins:
        return ["http://localhost:3000", "http://127.0.0.1:3000"]
    origins = [origin.strip().rstrip("/") for origin in raw_origins.split(",") if origin.strip()]
    return origins or ["http://localhost:3000", "http://127.0.0.1:3000"]


def recover_orphaned_projects(session_factory: sessionmaker = SessionLocal) -> int:
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        updated = (
            db.query(Project)
            .filter(Project.status == "processing")
            .update(
                {
                    Project.status: "failed",
                    Project.message: "Processing interrupted",
                    Project.error: "Server restarted during processing",
                    Project.last_accessed: now,
                },
                synchronize_session=False,
            )
        )
        db.commit()
        return int(updated or 0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    recover_orphaned_projects()
    yield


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
