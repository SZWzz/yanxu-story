import type { AgentWorkflow } from '../services/agent';

export type AuthorWorkflowSource = Record<string, unknown>;
export interface SourceSelection {
  projectId: string | null;
  activeSessionId: string | null;
  /** 当前活动会话的便捷引用。实际预览、发送和清理均按显式作用域读取。 */
  authorWorkflowSource: AuthorWorkflowSource | null;
  authorWorkflowSources: Record<string, AuthorWorkflowSource>;
}

export function workflowSourceFor(state: SourceSelection, projectId: string, sessionId?: string | null) {
  if (!sessionId) return null;
  return state.authorWorkflowSources[JSON.stringify([projectId, sessionId])] ?? null;
}

export function selectWorkflowSource(
  state: SourceSelection, source: AuthorWorkflowSource | null,
  projectId = state.projectId, sessionId = state.activeSessionId,
) {
  if (!projectId || !sessionId) return {};
  const key = JSON.stringify([projectId, sessionId]);
  const next = { ...state.authorWorkflowSources };
  // 每次选择有独立身份。旧的发送回执不得清掉后来重新选择的同一份提纲。
  if (source) next[key] = { ...source };
  else delete next[key];
  return {
    authorWorkflowSources: next,
    ...(state.projectId === projectId && state.activeSessionId === sessionId
      ? { authorWorkflowSource: next[key] ?? null } : {}),
  };
}

export function sourceWorkflow(source: AuthorWorkflowSource | null, fallback: AgentWorkflow): AgentWorkflow {
  if (source?.kind === 'candidate_review') return '';
  if (source?.kind === 'outline_draft' || source?.kind === 'blueprint_draft') return 'continue_chapter';
  return fallback;
}
