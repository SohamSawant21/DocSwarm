from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from typing import Dict, Any, Optional
import re

class GithubImportRequest(BaseModel):
    url: str

    @field_validator('url')
    @classmethod
    def validate_github_url(cls, v: str) -> str:
        # Strict validation as per requirements
        pattern = r"^https://github\.com/[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+/?$"
        if not re.match(pattern, v):
            raise ValueError("Invalid GitHub repository URL")
        return v

class CodeChunk:
    def __init__(self, file_path: str, content: str, start_line: int, end_line: int):
        self.file_path = file_path
        self.content = content
        self.start_line = start_line
        self.end_line = end_line

class ChatRequest(BaseModel):
    message: str
    session_id: str
    context: Dict[str, Any] = {}

class DocsRequest(BaseModel):
    session_id: str
    force: bool = False

class AuditFinding(BaseModel):
    issue_type: str
    severity: str
    location: str
    description: str
    evidence: str
    remediation: str

class FileAuditResult(BaseModel):
    file_path: str
    is_safe: bool
    findings: list[AuditFinding]

class BatchAuditResponse(BaseModel):
    results: list[FileAuditResult]


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Full name cannot be blank")
        return stripped


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: str
    is_active: bool
    created_at: datetime


class AuthResponse(BaseModel):
    user: UserResponse
    access_token: str
    token_type: str = "bearer"


class ProjectSummary(BaseModel):
    id: str
    task_id: str
    name: str
    source_type: str
    source_url: Optional[str] = None
    status: str
    message: Optional[str] = None
    error: Optional[str] = None
    file_count: int = 0
    created_at: datetime
    last_accessed: datetime


class ChatMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    role: str
    content: str
    selected_file: Optional[str] = None
    created_at: datetime
