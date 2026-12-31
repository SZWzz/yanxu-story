import type { ReactNode } from 'react';
import type { ChapterBlueprintContent } from '../blueprint/types';
import type { ForkRange } from './services';

export interface PlotNode {
  id: string;
  title: string;
  kind?: string;
  goal?: string;
  obstacle?: string;
  action?: string;
  outcome?: string;
  knowledge_delta?: string;
  location?: string;
  time_anchor?: string;
  emotion?: string;
  subtext?: string;
  notes?: string;
  thread_id?: string;
  source_beat_id?: string;
  actor_ids?: string[];
  locked?: boolean;
  intentional_jump?: boolean;
  modified_by?: 'author' | 'agent';
}

export interface PlotEdge {
  id: string;
  route_id: string;
  from: string;
  to: string;
  kind: 'cause' | 'echo' | 'contrast';
  reason: string;
}

export interface PlotRoute {
  id: string;
  title: string;
  node_ids: string[];
}

export interface PlotContent {
  nodes: PlotNode[];
  edges: PlotEdge[];
  routes: PlotRoute[];
  selected_route_id: string;
}

export interface PlotProposal {
  id: string;
  base_revision: number;
  content: PlotContent;
  reason: string;
  changed_node_ids: string[];
}

export type PlotMode = 'new' | 'continue' | 'rewrite';
export type PlotStatus = 'editing' | 'building' | 'review' | 'confirmed_pending' | 'drafting'
  | 'draft_ready' | 'stale' | 'applied' | 'canceled' | 'outcome_unknown';

export const plotStatusLabels: Record<PlotStatus, string> = {
  building: '正在推演', editing: '编排中', review: '待审阅', confirmed_pending: '已确认 · 等待起草',
  drafting: '正在起草', draft_ready: '候选已生成', applied: '已应用', canceled: '已取消', stale: '需核对来源',
  outcome_unknown: '起草结果待核对',
};

export const auditStatuses = [
  'idle', 'queued', 'running', 'completed', 'failed', 'canceled', 'stale', 'outcome_unknown',
  'unavailable', 'timed_out', 'invalid_output',
] as const;
export const auditFields = [
  'title', 'goal', 'obstacle', 'action', 'outcome', 'knowledge_delta', 'location', 'time_anchor', 'emotion', 'subtext',
] as const;
export interface PlotAuditIssue {
  node_id: string;
  role: 'logic' | 'continuity' | 'pacing';
  severity: 'high' | 'medium' | 'low';
  message: string;
  suggestion: string;
  patch?: Partial<Pick<PlotNode, typeof auditFields[number]>>;
}
export interface PlotAudit {
  id: string;
  graph_id: string;
  revision: number;
  status: typeof auditStatuses[number];
  round: number;
  total: number;
  completed: number;
  timed_out_roles?: PlotAuditIssue['role'][];
  issues: PlotAuditIssue[];
  message: string;
}
export const auditing = (status?: PlotAudit['status']) => status === 'queued' || status === 'running';

const auditProblems: Partial<Record<PlotAudit['status'], string>> = {
  timed_out: '审查超时', canceled: '审查已取消', failed: '审查失败', invalid_output: '审查输出无效',
  unavailable: '审查不可用', outcome_unknown: '审查结果待核对', stale: '审查已过期',
};

export function auditAfterDraft(row: PlotSummary) {
  if (!row.audit_id || !row.audit_status) return false;
  return row.status === 'draft_ready' || (row.status === 'applied'
    && row.audit_status !== 'idle' && row.audit_status !== 'stale');
}

export function plotAuditLabel(row: PlotSummary) {
  if (!row.audit_status || hasUnknownOutcome(row)) return;
  if (row.status !== 'review' && row.status !== 'editing' && !auditAfterDraft(row)) return;
  if (row.status === 'applied' && row.audit_status === 'completed') return '补审完成';
  return auditing(row.audit_status) ? '审查中' : auditProblems[row.audit_status];
}

export interface PlotSummary {
  id: string;
  title: string;
  revision: number;
  status: PlotStatus;
  outcome?: 'outcome_unknown' | null;
  session_id: string;
  origin_turn_id?: string;
  audit_status?: PlotAudit['status'];
  audit_id?: string;
}

export function hasUnknownOutcome(graph: PlotSummary) {
  return graph.status === 'outcome_unknown' || graph.outcome === 'outcome_unknown';
}

export interface PlotGraph extends PlotContent, PlotSummary {
  artifact_id?: string;
  turn_id?: string;
  project_id: string;
  chapter_id: string;
  content_hash: string;
  workflow_id: string;
  mode: PlotMode;
  confirmation_id?: string | null;
  issues: { code: string; message: string; node_id?: string; blocking: boolean }[];
  proposals: PlotProposal[];
  source: {
    alternative_routes?: Record<string, { sandbox_id: string; branch_id: string }>;
    kind: 'adopted' | 'proposal' | 'none';
    blueprint?: ChapterBlueprintContent | null;
    blueprint_draft_id?: string;
    blueprint_revision_id?: string;
    base_revision_id?: string;
  };
}

type BoundaryCheck = 'time' | 'location' | 'repetition';
export interface PlotAutoCheck {
  before: 'document' | 'settlement' | 'plot' | 'blueprint';
  after: 'document' | 'plot' | 'blueprint';
  checked: BoundaryCheck[];
  flagged: BoundaryCheck[];
}

export interface PlotNeighbor {
  chapter_id: string;
  title: string;
  graph_id: string | null;
  revision: number | null;
  scenes: { id: string; title: string; summary: string }[];
  source: 'settlement' | 'document' | 'blueprint' | 'candidate' | 'plot' | 'none';
  summary: string;
  state: 'aligned' | 'review' | 'stale' | 'intentional' | 'unknown';
  auto_check?: PlotAutoCheck | null;
  settlement_stale?: boolean;
  plan_issue_count?: number;
  seam_review?: {
    status: 'unchecked' | 'stale' | 'issues' | 'passed' | 'waived';
    count: number;
    available: boolean;
  };
  chat_review?: { session_id: string; turn_id: string; status: 'current' | 'stale' } | null;
  warnings: string[];
  rows: { label: string; before: string; after: string }[];
  can_plan: boolean;
  blocked_reason: string;
}

export interface PlotContinuity {
  project_id: string;
  chapter_id: string;
  graph_id: string;
  revision: number;
  previous: PlotNeighbor | null;
  next: PlotNeighbor | null;
}

export interface PlotDestination { chapterId: string; graphId: string; nodeId?: string; plan?: boolean; title?: string }

export interface PlotWorkspaceProps {
  projectId: string;
  chapterId: string;
  chapterTitle?: string;
  sessionId: string | null;
  chapterControls?: ReactNode;
  target?: { graphId: string; nodeId?: string; token: number } | null;
  refreshToken?: number;
  onPrompt: (prompt: string, ref: { graph_id: string; revision: number; node_ids: string[] }) => void;
  onPlan?: () => void;
  onTrial?: (text: string) => void;
  onPrefillTeam?: (text: string, graphRef?: ForkRange) => void;
  onNavigate?: (destination: PlotDestination) => void;
  onOpenDocuments?: () => void;
  onConfirmed?: () => void;
}

export interface PlotRevision {
  revision: number;
  created_at: string;
  modified_by: string;
}
