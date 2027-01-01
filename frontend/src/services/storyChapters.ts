import type { ChaptersResult, Failure, Refused, StoryChapterRow, Unauthorized, UnknownOutcome } from './storyTypes';
import {
  STORY_ENDPOINT as ENDPOINT,
  isTransport,
  refused,
  rowsOf,
  send,
  storyQuery as query,
  unknownWriteOutcome,
} from './storyClient';

// Several workspaces read this directory at startup. Cache successes for one
// second, separately by project and status. An outstanding read holds only
// its original project's bucket, so it can't repopulate an invalidated cache.
const CHAPTERS_REUSE_MS = 1000;
type Recent = { at: number; value: ChaptersResult };
const chaptersRecent = new Map<string, Map<string, Recent>>();

export async function fetchChapters(projectId: string, status?: string): Promise<ChaptersResult> {
  const bucket = chaptersRecent.get(projectId) ?? new Map<string, Recent>();
  chaptersRecent.set(projectId, bucket);
  const key = status ?? '';
  const recent = bucket.get(key);
  if (recent && Date.now() - recent.at < CHAPTERS_REUSE_MS) return recent.value;

  const result = await send('GET', `${ENDPOINT}/chapters?${query(projectId, { status, order: 'manuscript' })}`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const chapters = rowsOf<StoryChapterRow>(result.payload, 'chapters');
  if (chapters === null) return { kind: 'failed', detail: 'chapters 不是一行列表' };
  const value: ChaptersResult = { kind: 'ok', chapters };
  bucket.set(key, { at: Date.now(), value });
  return value;
}

export function invalidateChapters(projectId?: string): void {
  if (projectId === undefined) chaptersRecent.clear();
  else chaptersRecent.delete(projectId);
}

export type ChapterCreateResult =
  | { kind: 'ok'; chapter: StoryChapterRow }
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export async function createStoryChapter(
  projectId: string,
  args: { title: string; note_path: string; operation_id: string; status?: string; content?: string },
): Promise<ChapterCreateResult> {
  const result = await send('POST', `${ENDPOINT}/chapters?${query(projectId, {})}`, {
    status: 'planned',
    ...args,
    content: args.content ?? '',
  });
  invalidateChapters(projectId);
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const chapter = result.payload as StoryChapterRow | null;
  if (!chapter || typeof chapter.id !== 'string' || typeof chapter.note_path !== 'string') {
    return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  }
  return { kind: 'ok', chapter };
}
