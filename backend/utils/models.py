from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from typing import Dict, Any, Literal, Optional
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


class EdgeRef(BaseModel):
    source: str
    target: str


class NodeMetrics(BaseModel):
    file_path: str
    role: str
    fan_in: int
    fan_out: int
    instability: float
    betweenness_centrality: float
    in_cycle: bool
    is_orphan_candidate: bool
    is_vulnerable: bool
    exposed_to_vulnerability: bool
    risk_level: Literal["low", "medium", "high", "critical"]


class CycleInfo(BaseModel):
    id: str
    nodes: list[str]
    edges: list[EdgeRef]
    length: int


class CyclesReport(BaseModel):
    scc_count: int
    total_cyclic_nodes: int
    cycles_truncated: bool
    cycles: list[CycleInfo]
    cycle_edges: list[EdgeRef]


class BottleneckItem(BaseModel):
    file_path: str
    role: str
    fan_in: int
    fan_out: int
    instability: float
    betweenness_centrality: float
    bottleneck_score: float
    reason: str


class OrphanCandidate(BaseModel):
    file_path: str
    role: str
    fan_out: int
    reason: str


class VulnerabilityChain(BaseModel):
    vulnerable_file: str
    highest_severity: str
    finding_count: int
    exposed_files: list[str]
    exposed_entry_points: list[str]
    sample_chains: list[list[str]]


class VulnerabilityPropagationReport(BaseModel):
    direct_vulnerable_files: int
    transitively_exposed_files: int
    exposed_entry_points: int
    chains: list[VulnerabilityChain]


class HealthBreakdownItem(BaseModel):
    category: str
    max_penalty: int
    penalty: int
    score: int
    max_score: int
    reason: str


class HealthScoreReport(BaseModel):
    score: int
    grade: str
    breakdown: list[HealthBreakdownItem]


class GraphIntelligenceReport(BaseModel):
    total_nodes: int
    total_edges: int
    health: HealthScoreReport
    cycles: CyclesReport
    bottlenecks: list[BottleneckItem]
    orphans: list[OrphanCandidate]
    vulnerability_propagation: VulnerabilityPropagationReport
    node_metrics: dict[str, NodeMetrics]
    computed_at: str


class ImpactedNode(BaseModel):
    file_path: str
    role: str
    hop_distance: int
    path_to_target: list[str]


class BlastRadiusReport(BaseModel):
    target_file: str
    target_role: str
    total_repo_files: int
    direct_dependents_count: int
    transitive_dependents_count: int
    total_impacted_count: int
    impact_percentage: float
    impacted_entry_points: list[str]
    impacted_routes: list[str]
    direct_dependents: list[ImpactedNode]
    transitive_dependents: list[ImpactedNode]
    direct_dependencies: list[str]
    impacted_edges: list[EdgeRef]


class PipelineTelemetry(BaseModel):
    total_files_parsed: int
    total_edges_resolved: int
    static_triage_flagged: int
    static_triage_skipped: int
    audit_cache_hits: int
    audit_llm_files_analyzed: int
    audit_llm_batches: int
    audit_llm_calls_avoided: int
    duration_ms: int
    stage_durations_ms: dict[str, int]
    language_breakdown: dict[str, int] = Field(default_factory=dict)


class ProjectIntelligenceResponse(BaseModel):
    project_id: str
    project_name: str
    intelligence: GraphIntelligenceReport
    telemetry: Optional[PipelineTelemetry] = None
