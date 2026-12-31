import type { AgentChildRunView } from '../../domain/agentStream';
import type { Failure, Unauthorized } from '../httpClient';
import { AGENT_REQUEST_TIMEOUT_MS, codes, isFailure, isUnauthorized, query, send, type AgentSendResult } from './transport';

export interface TeamCollaborationPolicy {
  max_children_per_parent: number;
  max_concurrency: number;
  default_child_budget: number;
  root_request_limit: number;
}

export interface TeamCollaborationBudget {
  root_limit: number;
  root_used: number;
  root_remaining: number;
  child_reserved: number;
  child_used: number;
}

export interface TeamCollaborationCounts {
  total: number;
  active: number;
  planned: number;
  running: number;
  succeeded: number;
  failed: number;
  cancelled: number;
  outcome_unknown: number;
}

export interface TeamCollaborationSnapshot {
  session_id: string;
  enabled: boolean;
  source: 'none' | 'author' | 'agent';
  licensed: boolean;
  policy: TeamCollaborationPolicy;
  active_turn_id: string | null;
  budget: TeamCollaborationBudget;
  counts: TeamCollaborationCounts;
  child_runs: AgentChildRunView[];
}

export type TeamCollaborationResult =
  | { kind: 'ok'; collaboration: TeamCollaborationSnapshot }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

/** 取消这一回合的只读子任务：孩子停、预留还回去，父任务带着「已取消」继续。 */
export async function cancelTurnChildRuns(
  projectId: string,
  sessionId: string,
  turnId: string,
): Promise<{ cancelled: number } | { kind: 'failed'; detail: string }> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/child-runs/cancel?${query(projectId)}`,
    { body: {} },
  );
  if (isFailure(result) || isUnauthorized(result)) return { kind: 'failed', detail: 'unauthorized' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const cancelled = Number((result.body as { cancelled?: unknown } | null)?.cancelled ?? 0);
  return { cancelled: Number.isFinite(cancelled) ? cancelled : 0 };
}

export async function cancelChildRun(
  projectId: string,
  sessionId: string,
  turnId: string,
  childRunId: string,
): Promise<
  | { child: AgentChildRunView | null; changed: boolean }
  | { kind: 'failed'; detail: string }
> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/child-runs/${encodeURIComponent(childRunId)}/cancel?${query(projectId)}`,
    { body: {} },
  );
  if (isFailure(result) || isUnauthorized(result)) return { kind: 'failed', detail: 'unauthorized' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as { child?: AgentChildRunView | null; changed?: unknown } | null;
  return { child: body?.child ?? null, changed: Boolean(body?.changed) };
}

export interface ChildTranscriptStep {
  index: number;
  kind: 'task' | 'thinking' | 'tool_call' | 'tool_result' | 'steering' | 'assistant' | string;
  tool_name?: string;
  call_id?: string;
  is_error?: boolean;
  redacted?: boolean;
  summary: string;
  artifact_ref?: string;
}

export interface ChildTranscriptResponse {
  child_run_id: string;
  child?: AgentChildRunView;
  complete: boolean;
  entry_count: number;
  thinking_count?: number;
  tool_call_count?: number;
  steps: ChildTranscriptStep[];
}

export async function sendChildMessage(
  projectId: string, sessionId: string, turnId: string, childRunId: string,
  message: string, requestId: string,
): Promise<{ child: AgentChildRunView } | { kind: 'failed'; detail: string }> {
  const result = await send(
    'POST',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/child-runs/${encodeURIComponent(childRunId)}/messages?${query(projectId)}`,
    { body: { message, request_id: requestId }, timeoutMs: AGENT_REQUEST_TIMEOUT_MS },
  );
  if (isUnauthorized(result)) return { kind: 'failed', detail: '请登录后再追问。' };
  const unknown = { kind: 'failed' as const, detail: '暂时无法确认是否已发送。可以用原消息重试。' };
  if (isFailure(result)) return unknown;
  if (!result.response.ok) {
    const { detail } = codes(result.body);
    return { kind: 'failed', detail: detail === 'http error' ? '追问未能发送，请检查任务状态。' : detail };
  }
  const child = (result.body as { child?: AgentChildRunView } | null)?.child;
  if (!child?.child_run_id || child.continued_from_child_run_id !== childRunId || !child.status) return unknown;
  return { child };
}

export async function fetchChildTranscript(
  projectId: string,
  sessionId: string,
  turnId: string,
  childRunId: string,
): Promise<ChildTranscriptResponse | { kind: 'failed'; detail: string }> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/child-runs/${encodeURIComponent(childRunId)}/transcript?${query(projectId)}`,
  );
  if (isFailure(result) || isUnauthorized(result)) return { kind: 'failed', detail: 'unauthorized' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as Partial<ChildTranscriptResponse> | null;
  return {
    child_run_id: String(body?.child_run_id ?? childRunId),
    ...(body?.child?.child_run_id === childRunId ? { child: body.child } : {}),
    complete: Boolean(body?.complete),
    entry_count: Number(body?.entry_count ?? 0),
    ...(typeof body?.thinking_count === 'number' ? { thinking_count: body.thinking_count } : {}),
    ...(typeof body?.tool_call_count === 'number' ? { tool_call_count: body.tool_call_count } : {}),
    steps: Array.isArray(body?.steps) ? body.steps : [],
  };
}

export async function readChildResult(
  projectId: string,
  sessionId: string,
  turnId: string,
  childRunId: string,
  offset = 0,
  limit = 200_000,
): Promise<
  | {
      text: string;
      complete: boolean;
      next_offset: number | null;
      sha256: string;
      char_length: number;
    }
  | { kind: 'failed'; detail: string }
> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/child-runs/${encodeURIComponent(childRunId)}/result?${query(projectId, { offset, limit })}`,
  );
  if (isFailure(result) || isUnauthorized(result)) return { kind: 'failed', detail: 'unauthorized' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as {
    text?: unknown;
    complete?: unknown;
    next_offset?: unknown;
    sha256?: unknown;
    char_length?: unknown;
  } | null;
  return {
    text: String(body?.text ?? ''),
    complete: Boolean(body?.complete),
    next_offset: typeof body?.next_offset === 'number' ? body.next_offset : null,
    sha256: String(body?.sha256 ?? ''),
    char_length: Number(body?.char_length ?? 0),
  };
}

function collaborationResult(result: AgentSendResult): TeamCollaborationResult {
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  const body = result.body as Partial<TeamCollaborationSnapshot> | null;
  if (!body || typeof body.enabled !== 'boolean' || !body.policy || !body.budget || !body.counts) {
    return { kind: 'failed', detail: 'malformed team collaboration payload' };
  }
  return { kind: 'ok', collaboration: body as TeamCollaborationSnapshot };
}

export async function fetchTeamCollaboration(
  projectId: string,
  sessionId: string,
): Promise<TeamCollaborationResult> {
  const result = await send(
    'GET',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/team-collaboration?${query(projectId)}`,
  );
  return collaborationResult(result);
}

export async function updateTeamCollaboration(
  projectId: string,
  sessionId: string,
  enabled: boolean,
): Promise<TeamCollaborationResult> {
  const result = await send(
    'PATCH',
    `/api/agent/sessions/${encodeURIComponent(sessionId)}/team-collaboration?${query(projectId)}`,
    { body: { enabled } },
  );
  return collaborationResult(result);
}
