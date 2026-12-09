import { Node, Edge } from '@xyflow/react';

export interface AuditFinding {
  issue_type: string;
  severity: 'Critical' | 'High' | 'Medium' | 'Low';
  location: string;
  description: string;
  evidence: string;
  remediation: string;
}

export interface FileAuditResult {
  file_path: string;
  is_safe: boolean;
  findings: AuditFinding[];
}

export interface AuditFlags {
  has_secrets: boolean;
  has_dangerous_functions: boolean;
  has_high_risk_keywords: boolean;
  is_suspicious: boolean;
  details: string[];
}

export interface FileData {
  label: string;
  imports: string[];
  icon?: string;
  content?: string;
  role?: string;
  size?: number;
  language?: string;
  file_hash?: string | null;
  audit_flags?: AuditFlags;
}

export interface FileMap {
  [filepath: string]: FileData;
}

export interface FileTreeNode {
  name: string;
  type: "file" | "folder";
  path?: string; // Only present if type === "file"
  children?: FileTreeNode[]; // Only present if type === "folder"
}

export interface CustomNodeData extends Record<string, unknown> {
  label: string;
  icon?: string;
  highlight?: boolean;
  faded?: boolean;
  searchMatch?: boolean;
  overlayTone?: 'target' | 'hop1' | 'hop2' | 'cycle' | 'vulnerable' | 'exposed' | null;
  overlayBadge?: string | null;
  dimOpacity?: number;
  statusDot?: 'vulnerable' | 'cycle' | null;
}

export type GraphNode = Node<CustomNodeData>;
export type GraphEdge = Edge;

export interface GraphDataPayload {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface UploadResponse {
  message: string;
  session_id: string;
  graph: GraphDataPayload;
  files: FileMap;
  file_tree: FileTreeNode[];
  audit_results?: Record<string, FileAuditResult>;
}

export interface NodeDetail extends FileData {
  id: string;
}

export interface ChatRequest {
  message: string;
  session_id: string;
  context?: Record<string, unknown>;
}

export interface ChatResponse {
  reply?: string;
  detail?: string;
}

export interface FileContentResponse {
  content: string;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
}

export interface AuthResponse {
  user: User;
  access_token: string;
  token_type: string;
}

export interface ProjectSummary {
  id: string;
  task_id: string;
  name: string;
  source_type: 'zip' | 'github' | string;
  source_url: string | null;
  status: 'processing' | 'completed' | 'failed' | string;
  message: string | null;
  error: string | null;
  file_count: number;
  created_at: string;
  last_accessed: string;
}

export interface HydratedProjectResponse {
  id: string;
  session_id: string;
  task_id: string;
  name: string;
  source_type: string;
  source_url: string | null;
  status: string;
  message: string | null;
  error: string | null;
  graph: GraphDataPayload | null;
  files: FileMap | null;
  file_tree: FileTreeNode[] | null;
  audit_results: Record<string, FileAuditResult> | FileAuditResult[] | null;
  docs_markdown: string | null;
  intelligence?: GraphIntelligenceReport | null;
  telemetry?: PipelineTelemetry | null;
  created_at: string;
  last_accessed: string;
}

export interface ChatMessageItem {
  id: string;
  project_id: string;
  role: 'user' | 'assistant';
  content: string;
  selected_file: string | null;
  created_at: string;
}

export interface EdgeRef {
  source: string;
  target: string;
}

export type NodeRiskLevel = 'low' | 'medium' | 'high' | 'critical';

export interface NodeMetrics {
  file_path: string;
  role: string;
  fan_in: number;
  fan_out: number;
  instability: number;
  betweenness_centrality: number;
  in_cycle: boolean;
  is_orphan_candidate: boolean;
  is_vulnerable: boolean;
  exposed_to_vulnerability: boolean;
  risk_level: NodeRiskLevel;
}

export interface CycleInfo {
  id: string;
  nodes: string[];
  edges: EdgeRef[];
  length: number;
}

export interface CyclesReport {
  scc_count: number;
  total_cyclic_nodes: number;
  cycles_truncated: boolean;
  cycles: CycleInfo[];
  cycle_edges: EdgeRef[];
}

export interface BottleneckItem {
  file_path: string;
  role: string;
  fan_in: number;
  fan_out: number;
  instability: number;
  betweenness_centrality: number;
  bottleneck_score: number;
  reason: string;
}

export interface OrphanCandidate {
  file_path: string;
  role: string;
  fan_out: number;
  reason: string;
}

export interface VulnerabilityChain {
  vulnerable_file: string;
  highest_severity: string;
  finding_count: number;
  exposed_files: string[];
  exposed_entry_points: string[];
  sample_chains: string[][];
}

export interface VulnerabilityPropagationReport {
  direct_vulnerable_files: number;
  transitively_exposed_files: number;
  exposed_entry_points: number;
  chains: VulnerabilityChain[];
}

export interface HealthBreakdownItem {
  category: string;
  max_penalty: number;
  penalty: number;
  score: number;
  max_score: number;
  reason: string;
}

export interface HealthScoreReport {
  score: number;
  grade: string;
  breakdown: HealthBreakdownItem[];
}

export interface GraphIntelligenceReport {
  total_nodes: number;
  total_edges: number;
  health: HealthScoreReport;
  cycles: CyclesReport;
  bottlenecks: BottleneckItem[];
  orphans: OrphanCandidate[];
  vulnerability_propagation: VulnerabilityPropagationReport;
  node_metrics: Record<string, NodeMetrics>;
  computed_at: string;
}

export interface ImpactedNode {
  file_path: string;
  role: string;
  hop_distance: number;
  path_to_target: string[];
}

export interface BlastRadiusReport {
  target_file: string;
  target_role: string;
  total_repo_files: number;
  direct_dependents_count: number;
  transitive_dependents_count: number;
  total_impacted_count: number;
  impact_percentage: number;
  impacted_entry_points: string[];
  impacted_routes: string[];
  direct_dependents: ImpactedNode[];
  transitive_dependents: ImpactedNode[];
  direct_dependencies: string[];
  impacted_edges: EdgeRef[];
}

export interface PipelineTelemetry {
  total_files_parsed: number;
  total_edges_resolved: number;
  static_triage_flagged: number;
  static_triage_skipped: number;
  audit_cache_hits: number;
  audit_llm_files_analyzed: number;
  audit_llm_batches: number;
  audit_llm_calls_avoided: number;
  duration_ms: number;
  stage_durations_ms: Record<string, number>;
  language_breakdown?: Record<string, number>;
}

export interface ProjectIntelligenceResponse {
  project_id: string;
  project_name: string;
  intelligence: GraphIntelligenceReport;
  telemetry: PipelineTelemetry | null;
}

export type GraphOverlayMode = 'standard' | 'blast_radius' | 'cycles' | 'security';
