import { STORY_ENDPOINT as ENDPOINT, detailOf, isTransport, refused, send, storyQuery as query } from './storyClient';
import type { StoryPositionRow } from './story';

export type StoryPositionWriteResult =
  | { kind: 'ok'; position: StoryPositionRow }
  | { kind: 'unauthorized' }
  | { kind: 'refused'; message: string }
  | { kind: 'failed'; detail: string };

export async function createStoryPosition(
  projectId: string,
  args: {
    label: string;
    chapter_id?: string | null;
    ordinal?: number | null;
    calendar_label?: string;
  },
): Promise<StoryPositionWriteResult> {
  const result = await send('POST', `${ENDPOINT}/positions?${query(projectId, {})}`, args);
  if (isTransport(result)) return result;
  const refusal = refused(result, [400, 409, 422]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: detailOf(result.payload) };
  const position = result.payload as StoryPositionRow | null;
  if (!position?.id) return { kind: 'failed', detail: '位置创建响应不完整' };
  return { kind: 'ok', position };
}

export async function updateStoryPosition(
  projectId: string,
  positionId: string,
  patch: {
    label?: string;
    chapter_id?: string | null;
    ordinal?: number | null;
    calendar_label?: string;
  },
): Promise<StoryPositionWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/positions/${encodeURIComponent(positionId)}?${query(projectId, {})}`,
    patch,
  );
  if (isTransport(result)) return result;
  const refusal = refused(result, [400, 404, 409, 422]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: detailOf(result.payload) };
  const position = result.payload as StoryPositionRow | null;
  if (!position?.id) return { kind: 'failed', detail: '位置更新响应不完整' };
  return { kind: 'ok', position };
}
