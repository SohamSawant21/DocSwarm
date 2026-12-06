import os
import re
import shutil
from pathlib import Path
from typing import Optional

_DEFAULT_STORAGE_ROOT = Path(__file__).resolve().parent.parent / "storage" / "workspaces"
STORAGE_ROOT = os.path.abspath(os.getenv("DOCSWARM_STORAGE_DIR") or str(_DEFAULT_STORAGE_ROOT))

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _validate_segment(value: str, label: str) -> str:
    if not value or not _SAFE_ID_RE.match(value):
        raise ValueError(f"Invalid {label}")
    return value


def get_project_workspace_dir(user_id: str, project_id: str) -> str:
    safe_user_id = _validate_segment(user_id, "user_id")
    safe_project_id = _validate_segment(project_id, "project_id")

    root = os.path.abspath(STORAGE_ROOT)
    target = os.path.abspath(os.path.join(root, safe_user_id, safe_project_id))

    if os.path.commonpath([root, target]) != root or target == root:
        raise ValueError("Invalid workspace path")

    os.makedirs(target, exist_ok=True)
    return target


def delete_project_workspace(workspace_dir: Optional[str]) -> None:
    if not workspace_dir:
        return

    root = os.path.abspath(STORAGE_ROOT)
    target = os.path.abspath(workspace_dir)

    if os.path.commonpath([root, target]) != root or target == root:
        return

    if os.path.exists(target):
        shutil.rmtree(target, ignore_errors=True)
