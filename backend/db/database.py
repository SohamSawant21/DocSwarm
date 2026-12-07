import os
from pathlib import Path
from typing import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

load_dotenv()

_DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "docswarm.db"
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{_DEFAULT_DB_PATH.as_posix()}"

_engine_kwargs: dict = {}
if DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    _engine_kwargs["pool_pre_ping"] = True

engine = create_engine(DATABASE_URL, **_engine_kwargs)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        if ":memory:" not in DATABASE_URL:
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
            except Exception:
                pass
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def ensure_project_intelligence_columns(target_engine=None) -> None:
    """Idempotently add intelligence_json and telemetry_json columns to existing projects tables."""
    eng = target_engine or engine
    inspector = inspect(eng)
    if "projects" not in inspector.get_table_names():
        return

    existing_cols = {col["name"] for col in inspector.get_columns("projects")}
    missing_cols = [
        col for col in ("intelligence_json", "telemetry_json") if col not in existing_cols
    ]
    if not missing_cols:
        return

    with eng.begin() as conn:
        for col in missing_cols:
            conn.execute(text(f"ALTER TABLE projects ADD COLUMN {col} TEXT"))


def init_db() -> None:
    import db.models  # noqa: F401 - register ORM models before create_all
    Base.metadata.create_all(bind=engine)
    ensure_project_intelligence_columns(engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
