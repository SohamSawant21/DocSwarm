import os
import time
import httpx
from typing import Optional

MAX_GITHUB_DOWNLOAD_SIZE = 50 * 1024 * 1024  # 50 MB

async def _stream_archive(client: httpx.AsyncClient, archive_url: str, dest_path: str) -> int:
    async with client.stream("GET", archive_url, timeout=30.0) as response:
        if response.status_code == 404:
            return 404
        response.raise_for_status()

        downloaded_size = 0
        with open(dest_path, "wb") as f:
            async for chunk in response.aiter_bytes(chunk_size=8192):
                downloaded_size += len(chunk)
                if downloaded_size > MAX_GITHUB_DOWNLOAD_SIZE:
                    raise Exception("Repository exceeds the 50 MB limit.")
                f.write(chunk)
        return response.status_code


async def download_github_repo(owner: str, repo: str, dest_path: str) -> None:
    """
    Downloads a GitHub repository as a ZIP file.
    Enforces a strict 50 MB streaming abort constraint.
    """
    api_url = f"https://api.github.com/repos/{owner}/{repo}"
    default_branch = "main"  # Fallback
    
    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            # 1. Fetch repository metadata to determine the default branch
            try:
                meta_response = await client.get(api_url, timeout=10.0)
                if meta_response.status_code == 404:
                    raise Exception("Repository not found or is private.")
                if meta_response.status_code == 403:
                    raise Exception("GitHub API rate limit exceeded or repository is inaccessible.")
                
                if meta_response.status_code == 200:
                    meta_data = meta_response.json()
                    default_branch = meta_data.get("default_branch") or "main"
                else:
                    # Fallback for unexpected non-success codes
                    default_branch = "main"
            except Exception as e:
                if str(e) in ["Repository not found or is private.", "GitHub API rate limit exceeded or repository is inaccessible."]:
                    raise e
                # Fallback on network timeout or connection failure during metadata fetch
                default_branch = "main"
            
            # 2. Construct archive URL using the determined branch (with single fallback to master if main 404s)
            branches_to_try = ["main", "master"] if default_branch == "main" else [default_branch]
            status_code = 404
            for branch in branches_to_try:
                archive_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{branch}.zip"
                status_code = await _stream_archive(client, archive_url, dest_path)
                if status_code != 404:
                    break

            if status_code == 404:
                raise Exception("Repository not found or is private.")
    except Exception as e:
        # Clean up partial download
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise e

async def process_github_task(
    task_id: str,
    project_id: str,
    user_id: str,
    workspace_dir: str,
    extract_dir: str,
    zip_path: str,
    owner: str,
    repo: str,
    session_factory,
):
    from services.upload_service import _update_project, process_upload_task
    from utils.storage import delete_project_workspace

    try:
        _update_project(session_factory, project_id, message="Downloading repository from GitHub...")
        t_download = time.perf_counter()
        await download_github_repo(owner, repo, zip_path)
        github_download_ms = int(round((time.perf_counter() - t_download) * 1000))

        # Once downloaded, hand over to process_upload_task
        await process_upload_task(
            task_id,
            project_id,
            user_id,
            workspace_dir,
            extract_dir,
            zip_path,
            session_factory,
            github_download_ms=github_download_ms,
        )
    except Exception as e:
        _update_project(
            session_factory,
            project_id,
            status="failed",
            message="Processing failed",
            error=str(e),
        )
        delete_project_workspace(workspace_dir)
