import { authorErrorDetail } from '../lib/authorLabels';
export interface ChapterSummaryProposal {
  chapterId: string;
  revisionId: string | null;
  summaryDraft: string;
  model: string;
  provider: string;
  charCount: number;
  staged: true;
}

export type ChapterSummaryResult<T> =
  | { kind: 'ok'; value: T }
  | { kind: 'failed'; code: string; message: string };

function parseErrorPayload(payload: unknown, fallback: string): { code: string; message: string } {
  if (payload && typeof payload === 'object') {
    const detail = (payload as Record<string, unknown>).detail;
    if (detail && typeof detail === 'object') {
      const d = detail as Record<string, unknown>;
      return {
        code: typeof d.code === 'string' ? d.code : 'request_failed',
        message: typeof d.message === 'string' ? d.message : fallback,
      };
    }
    if (typeof detail === 'string' && detail.trim()) {
      return { code: 'request_failed', message: detail };
    }
  }
  return { code: 'request_failed', message: fallback };
}

export async function proposeChapterSummary(
  projectId: string,
  chapterId: string,
): Promise<ChapterSummaryResult<ChapterSummaryProposal>> {
  const url = `/api/story/chapters/${encodeURIComponent(chapterId)}/summary/propose?project_id=${encodeURIComponent(projectId)}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
      credentials: 'same-origin',
    });
  } catch (err) {
    return { kind: 'failed', code: 'network_error', message: err instanceof Error ? err.message : String(err) };
  }
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const parsed = parseErrorPayload(payload, `起草失败（${authorErrorDetail(`http_${response.status}`)}）`);
    return { kind: 'failed', ...parsed };
  }
  const body = (payload ?? {}) as Record<string, unknown>;
  return {
    kind: 'ok',
    value: {
      chapterId: String(body.chapter_id ?? chapterId),
      revisionId: typeof body.revision_id === 'string' ? body.revision_id : null,
      summaryDraft: String(body.summary_draft ?? ''),
      model: String(body.model ?? ''),
      provider: String(body.provider ?? ''),
      charCount: Number(body.char_count ?? 0),
      staged: true,
    },
  };
}

export interface BatchChapterSummaryItem {
  chapterId: string;
  title: string;
  revisionId: string | null;
  contract?: Record<string, unknown>;
  status: 'proposed' | 'skipped' | 'failed';
  summaryDraft?: string;
  model?: string;
  provider?: string;
  charCount?: number;
  bodyTruncated?: boolean;
  reason?: string;
  code?: string;
  message?: string;
}

export interface BatchChapterSummaryResponse {
  items: BatchChapterSummaryItem[];
  totalProposed: number;
  totalSkipped: number;
  totalFailed: number;
  limit: number;
  staged: true;
}

export async function proposeChapterSummariesBatch(
  projectId: string,
  options?: { onlyMissing?: boolean; limit?: number; chapterIds?: string[] },
  signal?: AbortSignal,
): Promise<ChapterSummaryResult<BatchChapterSummaryResponse>> {
  const url = `/api/story/chapters/summary/propose-batch?project_id=${encodeURIComponent(projectId)}`;
  const body: Record<string, unknown> = {
    only_missing: options?.onlyMissing ?? true,
    limit: options?.limit ?? 6,
  };
  if (options?.chapterIds?.length) body.chapter_ids = options.chapterIds;
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      credentials: 'same-origin',
      signal,
    });
  } catch (err) {
    if ((err as Error)?.name === 'AbortError') {
      return { kind: 'failed', code: 'aborted', message: '已取消批量起草。' };
    }
    return { kind: 'failed', code: 'network_error', message: err instanceof Error ? err.message : String(err) };
  }
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const parsed = parseErrorPayload(payload, `批量起草失败（${authorErrorDetail(`http_${response.status}`)}）`);
    return { kind: 'failed', ...parsed };
  }
  const data = (payload ?? {}) as Record<string, unknown>;
  const rawItems = Array.isArray(data.items) ? data.items : [];
  const items: BatchChapterSummaryItem[] = rawItems
    .filter((row): row is Record<string, unknown> => Boolean(row) && typeof row === 'object')
    .map((row) => ({
      chapterId: String(row.chapter_id ?? ''),
      title: String(row.title ?? row.chapter_id ?? ''),
      revisionId: typeof row.revision_id === 'string' ? row.revision_id : null,
      contract: row.contract && typeof row.contract === 'object' ? (row.contract as Record<string, unknown>) : undefined,
      status: row.status === 'proposed' || row.status === 'failed' ? row.status : 'skipped',
      summaryDraft: typeof row.summary_draft === 'string' ? row.summary_draft : undefined,
      model: typeof row.model === 'string' ? row.model : undefined,
      provider: typeof row.provider === 'string' ? row.provider : undefined,
      charCount: typeof row.char_count === 'number' ? row.char_count : undefined,
      bodyTruncated: row.body_truncated === true,
      reason: typeof row.reason === 'string' ? row.reason : undefined,
      code: typeof row.code === 'string' ? row.code : undefined,
      message: typeof row.message === 'string' ? row.message : undefined,
    }));
  return {
    kind: 'ok',
    value: {
      items,
      totalProposed: Number(data.total_proposed ?? 0),
      totalSkipped: Number(data.total_skipped ?? 0),
      totalFailed: Number(data.total_failed ?? 0),
      limit: Number(data.limit ?? 6),
      staged: true,
    },
  };
}

export async function saveChapterSummary(
  projectId: string,
  chapterId: string,
  contract: Record<string, unknown>,
  summary: string,
  expectedRevisionId?: string | null,
): Promise<ChapterSummaryResult<{ contract: Record<string, unknown>; revisionId: string | null }>> {
  const url = `/api/story/chapters/${encodeURIComponent(chapterId)}?project_id=${encodeURIComponent(projectId)}`;
  const body: Record<string, unknown> = {
    contract: { ...contract, summary },
  };
  if (expectedRevisionId) body.expected_revision_id = expectedRevisionId;
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      credentials: 'same-origin',
    });
  } catch (err) {
    return { kind: 'failed', code: 'network_error', message: err instanceof Error ? err.message : String(err) };
  }
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const parsed = parseErrorPayload(payload, `保存失败（${authorErrorDetail(`http_${response.status}`)}）`);
    return { kind: 'failed', ...parsed };
  }
  const data = (payload ?? {}) as Record<string, unknown>;
  return {
    kind: 'ok',
    value: {
      contract: (data.contract && typeof data.contract === 'object' ? data.contract : { ...contract, summary }) as Record<string, unknown>,
      revisionId: typeof data.current_revision_id === 'string' ? data.current_revision_id : null,
    },
  };
}
