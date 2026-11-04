export interface ChapterStatusRequest {
  status: 'completed' | 'drafting';
  operation_id: string;
  expected_revision_id: string;
  expected_updated_at: string;
  expected_content_hash: string;
}
export interface ChapterStatusReceipt {
  chapter_id: string;
  status: 'completed' | 'drafting';
  current_revision_id: string;
  updated_at: string;
  operation_id: string;
  commit_id: string;
}
type Result = { kind: 'ok'; result: ChapterStatusReceipt } | { kind: 'refused'; message: string } | { kind: 'unknown' };
const endpoint = (projectId: string, chapterId: string) =>
  `/api/story/chapters/${encodeURIComponent(chapterId)}/author-status?project_id=${encodeURIComponent(projectId)}`;
function receipt(value: unknown, chapterId: string, operationId: string): value is ChapterStatusReceipt {
  const row = value as Partial<ChapterStatusReceipt> | null;
  return row?.chapter_id === chapterId && row.operation_id === operationId
    && (row.status === 'completed' || row.status === 'drafting')
    && typeof row.current_revision_id === 'string' && typeof row.updated_at === 'string' && typeof row.commit_id === 'string';
}
export async function changeChapterStatus(projectId: string, chapterId: string, input: ChapterStatusRequest): Promise<Result> {
  try {
    const response = await fetch(endpoint(projectId, chapterId), {
      method: 'POST', credentials: 'same-origin', headers: { 'content-type': 'application/json' }, body: JSON.stringify(input),
    });
    const body = await response.json();
    if (response.ok) return receipt(body, chapterId, input.operation_id) ? { kind: 'ok', result: body } : { kind: 'unknown' };
    if (response.status >= 500) return { kind: 'unknown' };
    return { kind: 'refused', message: typeof body.detail === 'string' ? body.detail : body.detail?.message || '状态未更新，请重新查看章节后确认。' };
  } catch { return { kind: 'unknown' }; }
}
export async function readChapterStatusOperation(projectId: string, chapterId: string, operationId: string): Promise<
  { kind: 'ok'; result: ChapterStatusReceipt } | { kind: 'pending' }
> {
  try {
    const url = endpoint(projectId, chapterId).replace('?', `/${encodeURIComponent(operationId)}?`);
    const response = await fetch(url, { credentials: 'same-origin' });
    const body = await response.json();
    return response.ok && body.status === 'completed' && receipt(body.result, chapterId, operationId)
      ? { kind: 'ok', result: body.result } : { kind: 'pending' };
  } catch { return { kind: 'pending' }; }
}
