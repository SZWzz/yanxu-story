import type { Failure, Unauthorized } from './storyTypes';
import {
  STORY_ENDPOINT as ENDPOINT,
  isTransport,
  send,
  storyQuery as query,
} from './storyClient';

export interface StoryTimelineEvent {
  id: string;
  title: string;
  summary?: string;
  occurrence?: string;
  position_id?: string | null;
}

export interface StoryTimelinePosition {
  id: string;
  label: string;
  ordinal: number | null;
  calendar_label: string;
  chapter_id: string | null;
  events: StoryTimelineEvent[];
  occurred: StoryTimelineEvent[];
  planned: StoryTimelineEvent[];
}

export interface StoryTimeline {
  positions: StoryTimelinePosition[];
  unplaced_events: StoryTimelineEvent[];
  total_positions: number;
  total_events: number;
}

export type StoryTimelineResult =
  | { kind: 'ok'; timeline: StoryTimeline }
  | Unauthorized
  | Failure;

export async function fetchStoryTimeline(projectId: string): Promise<StoryTimelineResult> {
  const result = await send('GET', `${ENDPOINT}/timeline?${query(projectId, {})}`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const body = result.payload as Partial<StoryTimeline> | null;
  if (!body || !Array.isArray(body.positions)) {
    return { kind: 'failed', detail: '时间线响应结构无效' };
  }
  return {
    kind: 'ok',
    timeline: {
      positions: body.positions,
      unplaced_events: body.unplaced_events ?? [],
      total_positions: body.total_positions ?? body.positions.length,
      total_events: body.total_events ?? 0,
    },
  };
}

export interface EntityAppearance {
  chapter_id: string;
  title: string;
  /** 界面要能直接打开这一章，所以后端带 `note_path`（不让前端猜文件名）。 */
  note_path: string;
  via: Array<'relationship' | 'cognition' | 'thread'>;
}

export interface EntityAppearances {
  chapters: EntityAppearance[];
  total: number;
}

export type EntityAppearancesResult =
  | { kind: 'ok'; appearances: EntityAppearances }
  | Unauthorized
  | Failure;

export async function fetchEntityAppearances(
  projectId: string,
  entityId: string,
): Promise<EntityAppearancesResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/appearances?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const body = result.payload as Partial<EntityAppearances> | null;
  if (!body || !Array.isArray(body.chapters)) {
    return { kind: 'failed', detail: '出场响应结构无效' };
  }
  return { kind: 'ok', appearances: { chapters: body.chapters, total: body.total ?? body.chapters.length } };
}

export type ChapterWordTargetResult =
  | { kind: 'ok'; words: number | null }
  | Unauthorized
  | Failure;

export async function fetchChapterWordTarget(
  projectId: string,
  chapterId: string,
): Promise<ChapterWordTargetResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/chapters/${encodeURIComponent(chapterId)}/word-target?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const body = result.payload as { target?: { words?: unknown } | null } | null;
  const words = body?.target?.words;
  return { kind: 'ok', words: typeof words === 'number' ? words : null };
}

export async function saveChapterWordTarget(
  projectId: string,
  chapterId: string,
  words: number | null,
): Promise<ChapterWordTargetResult> {
  const result = await send(
    'PUT',
    `${ENDPOINT}/chapters/${encodeURIComponent(chapterId)}/word-target?${query(projectId, {})}`,
    { words },
  );
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const body = result.payload as { target?: { words?: unknown } | null } | null;
  const stored = body?.target?.words;
  return { kind: 'ok', words: typeof stored === 'number' ? stored : null };
}
