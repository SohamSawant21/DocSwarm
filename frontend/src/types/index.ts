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
