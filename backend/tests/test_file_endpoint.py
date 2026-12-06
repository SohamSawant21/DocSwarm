from fastapi.testclient import TestClient
from main import app, sessions
import os
import shutil
import tempfile
import uuid

client = TestClient(app)

def test_file_endpoint():
    print("Testing /api/file/{session_id} endpoint...")
    
    # 1. Setup a mock session with a temporary directory
    session_id = str(uuid.uuid4())
    extract_dir = tempfile.mkdtemp()
    
    # Create valid text file
    os.makedirs(os.path.join(extract_dir, "src"), exist_ok=True)
    valid_file_path = os.path.join(extract_dir, "src", "main.ts")
    with open(valid_file_path, "w", encoding="utf-8") as f:
        f.write("console.log('Hello World');")
        
    # Create deeply nested file
    os.makedirs(os.path.join(extract_dir, "a", "b", "c"), exist_ok=True)
    deep_file_path = os.path.join(extract_dir, "a", "b", "c", "nested.txt")
    with open(deep_file_path, "w", encoding="utf-8") as f:
        f.write("nested content")

    # Create binary file
    binary_file_path = os.path.join(extract_dir, "image.png")
    with open(binary_file_path, "wb") as f:
        f.write(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
        
    # Create large text file (simulated by just bypassing the check or letting it hit size limit if we create 10MB)
    # 11MB file to trigger the limit
    large_file_path = os.path.join(extract_dir, "large.txt")
    with open(large_file_path, "wb") as f:
        f.write(b'0' * (11 * 1024 * 1024))
        
    # File outside extract_dir (to test traversal)
    outside_file_path = os.path.abspath(os.path.join(extract_dir, "..", f"outside_{session_id}.txt"))
    with open(outside_file_path, "w", encoding="utf-8") as f:
        f.write("secret outside content")

    sessions[session_id] = {
        "extract_dir": extract_dir
    }

    try:
        # Test Cases
        
        # TC1: Valid session ID and valid file path
        response = client.get(f"/api/file/{session_id}?filepath=src/main.ts")
        assert response.status_code == 200
        assert response.json() == {"content": "console.log('Hello World');"}
        print("[OK] Valid session ID and valid file path")
        
        # TC2: Invalid session ID
        response = client.get("/api/file/invalid-session-id?filepath=src/main.ts")
        assert response.status_code == 404
        print("[OK] Invalid session ID")
        
        # TC3: Valid session with nonexistent file
        response = client.get(f"/api/file/{session_id}?filepath=src/missing.ts")
        assert response.status_code == 404
        print("[OK] Valid session with nonexistent file")
        
        # TC4: Root-level file
        root_file_path = os.path.join(extract_dir, "root.txt")
        with open(root_file_path, "w", encoding="utf-8") as f:
            f.write("root file")
        response = client.get(f"/api/file/{session_id}?filepath=root.txt")
        assert response.status_code == 200
        assert response.json() == {"content": "root file"}
        print("[OK] Root-level file")

        # TC5: Deeply nested files
        response = client.get(f"/api/file/{session_id}?filepath=a/b/c/nested.txt")
        assert response.status_code == 200
        assert response.json() == {"content": "nested content"}
        print("[OK] Deeply nested files")
        
        # TC6: Invalid paths (empty)
        response = client.get(f"/api/file/{session_id}?filepath=")
        assert response.status_code == 400
        print("[OK] Invalid paths (empty)")
        
        # TC7: Directory paths
        response = client.get(f"/api/file/{session_id}?filepath=src")
        assert response.status_code == 400
        print("[OK] Directory paths")

        # TC8: Directory traversal attempts such as ../../
        response = client.get(f"/api/file/{session_id}?filepath=../outside_{session_id}.txt")
        assert response.status_code == 403
        print("[OK] Directory traversal attempts")
        
        # TC9: Absolute paths
        abs_path = os.path.abspath(outside_file_path)
        response = client.get(f"/api/file/{session_id}", params={"filepath": abs_path})
        assert response.status_code == 403
        print("[OK] Absolute paths")
        
        # TC10: Binary files
        response = client.get(f"/api/file/{session_id}?filepath=image.png")
        assert response.status_code == 400
        assert "Cannot read binary" in response.json()["detail"]
        print("[OK] Binary files")
        
        # TC11: Large text files
        response = client.get(f"/api/file/{session_id}?filepath=large.txt")
        assert response.status_code == 400
        assert "too large" in response.json()["detail"]
        print("[OK] Large text files")
        
        print("All tests passed!")
    finally:
        sessions.pop(session_id, None)
        if os.path.exists(extract_dir):
            shutil.rmtree(extract_dir, ignore_errors=True)
        if os.path.exists(outside_file_path):
            os.remove(outside_file_path)
    
if __name__ == '__main__':
    test_file_endpoint()
