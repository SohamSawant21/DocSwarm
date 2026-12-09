import json
import os
import sqlite3
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "audit_cache.db")
AUDIT_CACHE_VERSION = "v2-treesitter"


def make_cache_key(file_hash: str, version: str = AUDIT_CACHE_VERSION) -> str:
    """Build a versioned cache key so schema/triage upgrades never read stale entries."""
    return f"{version}:{file_hash}"


def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_results (
            file_hash TEXT PRIMARY KEY,
            audit_json TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def get_cached_audit(file_hash: str, version: str = AUDIT_CACHE_VERSION) -> Optional[dict]:
    if not file_hash:
        return None
    cache_key = make_cache_key(file_hash, version)
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT audit_json FROM audit_results WHERE file_hash = ?", (cache_key,))
        row = cursor.fetchone()
        conn.close()
        if row:
            return json.loads(row[0])
    except Exception as e:
        print(f"Cache read error: {e}")
    return None


def set_cached_audit(file_hash: str, audit_data: dict, version: str = AUDIT_CACHE_VERSION) -> None:
    if not file_hash:
        return
    cache_key = make_cache_key(file_hash, version)
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT OR REPLACE INTO audit_results (file_hash, audit_json) VALUES (?, ?)",
            (cache_key, json.dumps(audit_data)),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Cache write error: {e}")


init_db()
