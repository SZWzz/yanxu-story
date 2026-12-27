import { STORY_ENDPOINT, detailOf, isTransport, refused, send, storyQuery } from './storyClient';
import { invalidateChapters } from './story';
import type { Failure, Refused, StoryChapterRow, Unauthorized } from './storyTypes';

export type PromoteDraftResult =
  | { kind: 'ok'; chapter: StoryChapterRow }
  | Refused
  | Unauthorized
  | Failure;

/**
 * 将现有普通 Markdown 文稿一键升级为故事章节（不复制正文）。
 * 成功后立即让章节列表缓存失效，使紧随其后的刷新能读到新章身份。
 */
export async function promoteDraftToChapter(
  projectId: string,
  notePath: string,
  title?: string,
): Promise<PromoteDraftResult> {
  const result = await send(
    'POST',
    `${STORY_ENDPOINT}/drafts/promote?${storyQuery(projectId, {})}`,
    {
      note_path: notePath,
      ...(title ? { title } : {}),
    },
  );
  if (isTransport(result)) return result;
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: detailOf(result.payload) };
  const payload = result.payload as StoryChapterRow | null;
  if (!payload || typeof payload.id !== 'string') {
    return { kind: 'failed', detail: '升级章节响应缺少 id' };
  }
  invalidateChapters();
  return { kind: 'ok', chapter: payload };
}
