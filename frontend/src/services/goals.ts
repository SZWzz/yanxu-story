import { authorErrorDetail } from '../lib/authorLabels';
/** Typed client for the one persisted Agent goal per session. */

export type AgentGoalStatus = 'active' | 'paused' | 'blocked' | 'completed' | 'cancelled';

export interface AgentGoal {
  id: string;
  objective: string;
  status: AgentGoalStatus;
  control_version: number;
  rounds_started: number;
  max_rounds: number;
  blocked_reason: string;
  summary: string;
  open_run_id: string | null;
  last_run_id: string | null;
  created_at: number;
  updated_at: number;
}

export interface AgentGoalRound {
  round: number;
  status: string;
  run_id: string;
  started_at: number;
  finished_at: number | null;
}

export interface AgentGoalSnapshot {
  goal: AgentGoal;
  rounds: AgentGoalRound[];
  events: Array<{ sequence: number; kind: string; at: number; control_version: number; origin: string }>;
  evidence?: Array<{ id: string; kind: string; summary: string; command: string; created_at: number }>;
}

export type GoalResult =
  | { kind: 'ok'; goal: AgentGoalSnapshot | null }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

function detailOf(payload: unknown, fallback: string): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === 'string' && message.trim()) return message;
  }
  return fallback;
}

async function call(
  method: string,
  projectId: string,
  sessionId: string,
  path: string,
  body?: Record<string, unknown>,
): Promise<GoalResult> {
  let response: Response;
  try {
    response = await fetch(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}${path}?project_id=${encodeURIComponent(projectId)}`,
      {
        method,
        credentials: 'same-origin',
        headers: body === undefined ? { accept: 'application/json' } : {
          accept: 'application/json',
          'content-type': 'application/json',
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      },
    );
  } catch {
    return { kind: 'failed', detail: '本地服务没有响应。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (response.status === 404) return { kind: 'not-found' };
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload, `目标请求失败（${authorErrorDetail(`http_${response.status}`)}）。`) };
  const bodyValue = (payload ?? {}) as Record<string, unknown>;
  return { kind: 'ok', goal: (bodyValue.goal as AgentGoalSnapshot | null) ?? null };
}

export function fetchAgentGoal(projectId: string, sessionId: string): Promise<GoalResult> {
  return call('GET', projectId, sessionId, '/goal');
}

export function createAgentGoal(projectId: string, sessionId: string, objective: string, maxRounds?: number): Promise<GoalResult> {
  return call('POST', projectId, sessionId, '/goal', {
    objective,
    ...(maxRounds ? { max_rounds: maxRounds } : {}),
  });
}

export function updateAgentGoal(
  projectId: string,
  sessionId: string,
  action: 'edit' | 'pause' | 'resume' | 'complete' | 'blocked' | 'cancel',
  body: { objective?: string; summary?: string; blocked_reason?: string; expected_version?: number; confirm?: boolean } = {},
): Promise<GoalResult> {
  return call('POST', projectId, sessionId, '/goal/action', { action, ...body });
}

export interface GoalDriveResult {
  stop: string;
  detail: string;
  rounds_started: number;
  goal: AgentGoal | null;
}

export async function driveAgentGoal(
  projectId: string,
  sessionId: string,
  maxRounds = 1,
): Promise<{ kind: 'ok'; result: GoalDriveResult } | { kind: 'failed'; detail: string } | { kind: 'unauthorized' }> {
  let response: Response;
  try {
    response = await fetch(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/goal/drive?project_id=${encodeURIComponent(projectId)}`,
      {
        method: 'POST',
        credentials: 'same-origin',
        headers: { accept: 'application/json', 'content-type': 'application/json' },
        body: JSON.stringify({ max_rounds: maxRounds }),
      },
    );
  } catch {
    return { kind: 'failed', detail: '本地服务没有响应。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload, `目标推进失败（${authorErrorDetail(`http_${response.status}`)}）。`) };
  return { kind: 'ok', result: payload as GoalDriveResult };
}

/** Event dispatched after any goal mutation so dock and detail panel stay in step. */
export const GOAL_CHANGED_EVENT = 'yanxu-goal-changed';
