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
    const parsed = parseErrorPayload(payload, `起草失败（HTTP ${response.status}）`);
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
    const parsed = parseErrorPayload(payload, `保存失败（HTTP ${response.status}）`);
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
