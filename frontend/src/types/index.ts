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
