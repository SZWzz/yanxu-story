/**
 * 章成果投影客户端（B08）。
 *
 * 与蓝图其它读取一致：显式 `project_id`、游标失效报 `stale`、失败不画成空列表。这一层不
 * 合并归属，也不替作者判断「哪个成果还能用」—— freshness 是服务端比出来的。
 */

import type { ChapterWorkflowItem, ChapterWorkflowPage, WorkflowLocator } from './types';

const BASE = '/api/story';

export type ChapterWorkflowResult =
  | { kind: 'ok'; page: ChapterWorkflowPage }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'stale' }
  | { kind: 'refused'; message: string }
  | { kind: 'failed'; detail: string };

export async function fetchChapterWorkflow(
  projectId: string,
  chapterId: string,
  options: { limit?: number; cursor?: string | null } = {},
  signal?: AbortSignal,
): Promise<ChapterWorkflowResult> {
  const params = new URLSearchParams({ project_id: projectId });
  if (options.limit !== undefined) params.set('limit', String(options.limit));
  if (options.cursor) params.set('cursor', options.cursor);
  const url = `${BASE}/chapters/${encodeURIComponent(chapterId)}/workflow?${params.toString()}`;

  let response: Response;
  try {
    response = await fetch(url, { credentials: 'same-origin', signal });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 404) return { kind: 'not-found' };
  if (response.status === 409) return { kind: 'stale' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (payload as { detail?: unknown } | null)?.detail;
    const message = typeof detail === 'string'
      ? detail
      : typeof (detail as { message?: unknown } | undefined)?.message === 'string'
        ? String((detail as { message: string }).message)
        : `http ${response.status}`;
    return { kind: 'refused', message };
  }
  const page = payload as ChapterWorkflowPage | null;
  if (!page || !Array.isArray(page.items)) return { kind: 'failed', detail: 'malformed_page' };
  return { kind: 'ok', page };
}

/** 一个 locator 的人类可读身份；用于列表与对比，不用于猜章节。 */
export function locatorLabel(locator: WorkflowLocator): string {
  switch (locator.kind) {
    case 'narrative_run':
      return `运行 ${locator.run_id}`;
    case 'draft_candidate':
      return `候选 ${locator.candidate_id}`;
    case 'agent_artifact':
      return `会话成果 ${locator.artifact_id}`;
  }
}

export function locatorKey(locator: WorkflowLocator): string {
  switch (locator.kind) {
    case 'narrative_run':
      return `run:${locator.run_id}`;
    case 'draft_candidate':
      return `candidate:${locator.candidate_id}`;
    case 'agent_artifact':
      return `artifact:${locator.session_id}:${locator.turn_id}:${locator.artifact_id}`;
  }
}

export function isFailedAttempt(item: ChapterWorkflowItem | null): boolean {
  if (!item) return false;
  return ['failed', 'canceled', 'outcome_unknown'].includes(item.status);
}
