/**
 * Typed client for the story surfaces (T18): entities, relationships, facts, threads.
 *
 * Three rules this module exists to enforce:
 * - every call carries `project_id`, because the backend picks the vault by it;
 * - a write reports where its author-visible markdown went (`document_sync`), so the
 *   panel can point at a real document instead of saying "stored somewhere";
 * - a domain validation failure is an *answer* (4xx + stable detail, `story_http_error`),
 *   never a network fault, and never retried under the same intent.
 */

export * from './storyTypes';
export * from './storyAssets';
export * from './storyReview';
export * from './storyProfilesAndVisibility';
export * from './storyTimelineAndTargets';

import type {
  ChaptersResult,
  CognitionsResult,
  EntitiesResult,
  EntityDeleteResult,
  EntityResult,
  EntityTypeOption,
  EntityTypesResult,
  EntityWriteResult,
  FactsResult,
  Failure,
  NotFound,
  Refused,
  RelationshipEpisodesResult,
  RelationshipResult,
  RelationshipWriteResult,
  RelationshipsResult,
  StoryChapterActivityDay,
  StoryChapterRow,
  StoryCognitionRow,
  StoryCommitSummary,
  StoryContextPreview,
  StoryContextPreviewResult,
  StoryEntityDeleteReceipt,
  StoryEntityOption,
  StoryEntityResourceDeltaWriteResult,
  StoryEntityResourcesResponse,
  StoryEntityResourcesResult,
  StoryEntityRow,
  StoryEntityTimelineProjection,
  StoryEntityTimelineResult,
  StoryEventResult,
  StoryEventRow,
  StoryEventWriteResult,
  StoryEventsResult,
  StoryFactRow,
  StoryGraphEdge,
  StoryGraphNode,
  StoryGraphPage,
  StoryGraphProjection,
  StoryGraphResult,
  StoryGraphWithheld,
  StoryPositionRow,
  StoryPositionsResult,
  StoryRelationTypeOption,
  StoryRelationTypeWriteResult,
  StoryRelationshipEpisodeRow,
  StoryRelationshipRow,
  StoryThreadNodeRow,
  StoryThreadPayoffStatus,
  StoryThreadRow,
  StoryTimeModel,
  StoryTimeModelResult,
  StoryTimeModelWriteResult,
  StoryTimeSettings,
  ThreadNodeWriteResult,
  ThreadNodesResult,
  ThreadPatchResult,
  ThreadPayoffStatusResult,
  ThreadResult,
  ThreadsResult,
  Unauthorized,
  UnknownOutcome,
  WriteResult,
  ChapterActivityResult,
} from './storyTypes';
import {
  STORY_ENDPOINT as ENDPOINT,
  detailOf,
  isObjectRecord,
  isTransport,
  pageRowsOf,
  refused,
  rowResult,
  rowsOf,
  send,
  storyQuery as query,
  syncOf,
  unknownWriteOutcome,
} from './storyClient';

/**
 * The status values the server accepts (`FACT_STATUSES` / `THREAD_STATUSES` in
 * `backend/story_state.py`). `tests/test_story_history_gates.py` compares both lists
 * against the store's own sets: a status the panel offers but the server rejects would
 * only show up as an error the author cannot avoid by any choice they make.
 */
export const FACT_STATUSES = ['active', 'superseded', 'disputed', 'archived'] as const;
export const THREAD_STATUSES = ['open', 'resolved', 'dormant', 'archived'] as const;
export const THREAD_NODE_STAGES = ['plant', 'progress', 'payoff'] as const;

/** The document the server says holds this record — `null` means it has none yet. */
export function storyDocumentPath(row: { metadata?: Record<string, unknown> } | null | undefined): string | null {
  const source = (row?.metadata as Record<string, unknown> | undefined)?.story_rule_source;
  if (typeof source !== 'object' || source === null) return null;
  const path = (source as Record<string, unknown>).document_path;
  return typeof path === 'string' && path.length > 0 ? path : null;
}

export async function fetchEntityTypes(projectId: string): Promise<EntityTypesResult> {
  const result = await send('GET', `${ENDPOINT}/entity-types?${query(projectId, {})}`);
  if (isTransport(result)) return result;
  const types = rowsOf<EntityTypeOption>(result.payload, 'entity_types');
  if (types === null) return { kind: 'failed', detail: 'entity_types 不是一行列表' };
  return { kind: 'ok', types };
}

/**
 * The relation types the server will accept. Only these ids can be written: the store
 * refuses an unregistered one, so the panel offers the canonical list rather than a
 * free-text field the author would have to guess.
 */
export async function fetchRelationTypes(
  projectId: string,
): Promise<{ kind: 'ok'; types: StoryRelationTypeOption[] } | Unauthorized | Failure> {
  const result = await send('GET', `${ENDPOINT}/relation-types?${query(projectId, {})}`);
  if (isTransport(result)) return result;
  const types = rowsOf<StoryRelationTypeOption>(result.payload, 'relation_types');
  if (types === null || types.some((type) =>
    typeof type.id !== 'string' || typeof type.label !== 'string' || (type.direction !== undefined && typeof type.direction !== 'string')
    || (type.aliases !== undefined && (!Array.isArray(type.aliases) || type.aliases.some((value) => typeof value !== 'string')))
    || (type.source_kinds !== undefined && (!Array.isArray(type.source_kinds) || type.source_kinds.some((value) => typeof value !== 'string')))
    || (type.target_kinds !== undefined && (!Array.isArray(type.target_kinds) || type.target_kinds.some((value) => typeof value !== 'string')))
    || (type.active !== undefined && typeof type.active !== 'boolean')
  )) return { kind: 'failed', detail: 'relation_types 含有无效类型项' };
  return { kind: 'ok', types };
}

function relationTypeWriteResult(
  result: { response: Response; payload: unknown } | Failure | Unauthorized,
): StoryRelationTypeWriteResult {
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryRelationTypeOption> | null;
  if (typeof payload?.id !== 'string' || typeof payload.label !== 'string' || typeof payload.revision_id !== 'string') {
    return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  }
  return { kind: 'ok', relationType: payload as StoryRelationTypeOption & { revision_id: string } };
}

export async function createRelationType(
  projectId: string,
  definition: { label: string; direction: 'directed' | 'symmetric' } & {
    aliases?: string[]; source_kinds?: string[]; target_kinds?: string[];
  },
): Promise<StoryRelationTypeWriteResult> {
  const result = await send('POST', `${ENDPOINT}/relation-types?${query(projectId, {})}`, {
    label: definition.label,
    aliases: definition.aliases ?? [],
    direction: definition.direction,
    source_kinds: definition.source_kinds ?? [],
    target_kinds: definition.target_kinds ?? [],
  });
  return relationTypeWriteResult(result);
}

export async function patchRelationType(
  projectId: string,
  relationTypeId: string,
  patch: Partial<Pick<StoryRelationTypeOption, 'label' | 'direction' | 'aliases' | 'source_kinds' | 'target_kinds' | 'active'>> & {
    expectedRevisionId: string;
  },
): Promise<StoryRelationTypeWriteResult> {
  const { expectedRevisionId, ...changes } = patch;
  const result = await send(
    'PATCH',
    `${ENDPOINT}/relation-types/${encodeURIComponent(relationTypeId)}?${query(projectId, {})}`,
    { ...changes, expected_revision_id: expectedRevisionId },
  );
  return relationTypeWriteResult(result);
}

export async function deleteRelationType(
  projectId: string,
  relationTypeId: string,
  expectedRevisionId: string,
): Promise<{ kind: 'ok' } | NotFound | Refused | Unauthorized | Failure | UnknownOutcome> {
  const result = await send(
    'DELETE',
    `${ENDPOINT}/relation-types/${encodeURIComponent(relationTypeId)}?${query(projectId, {})}`,
    { expected_revision_id: expectedRevisionId },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as { deleted?: unknown } | null;
  return payload?.deleted === true ? { kind: 'ok' } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}

export async function fetchEntities(
  projectId: string,
  args: { kind?: string; q?: string; status?: string; limit?: number; offset?: number },
): Promise<EntitiesResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities?${query(projectId, {
      kind: args.kind,
      q: args.q,
      status: args.status,
      limit: args.limit,
      offset: args.offset,
    })}`,
  );
  if (isTransport(result)) return result;
  const entities = rowsOf<StoryEntityRow>(result.payload, 'entities');
  if (entities === null) return { kind: 'failed', detail: 'entities 不是一行列表' };
  const options = rowsOf<StoryEntityOption>(result.payload, 'options') ?? [];
  const payload = result.payload as { has_more?: unknown } | null;
  const hasMore = typeof payload?.has_more === 'boolean' ? payload.has_more : undefined;
  return { kind: 'ok', entities, options, hasMore };
}

/**
 * 章节列表的短时去重（2026-11-23 第三轮审计 P3）。
 *
 * `DocumentDock` / `ChapterTaskPanel` / `ChapterActivityHeatmap` 各读一次，
 * 打的是同一个端点 —— 冷启动 8 个 API 调用里 2 个是 14KB 的章节列表。
 *
 * 只合并**同一份参数**的紧邻重复读（`status` 不同是不同的读法，不能合并），
 * 窗口 1 秒；失败不进窗口，下一次要重新试。
 */
const CHAPTERS_REUSE_MS = 1000;
const chaptersRecent = new Map<string, { at: number; value: ChaptersResult }>();

export async function fetchChapters(projectId: string, status?: string): Promise<ChaptersResult> {
  const key = `${projectId}\u0000${status ?? ''}`;
  const recent = chaptersRecent.get(key);
  if (recent && Date.now() - recent.at < CHAPTERS_REUSE_MS) return recent.value;

  const result = await send('GET', `${ENDPOINT}/chapters?${query(projectId, { status, order: 'manuscript' })}`);
  if (isTransport(result)) return result;
  const chapters = rowsOf<StoryChapterRow>(result.payload, 'chapters');
  if (chapters === null) return { kind: 'failed', detail: 'chapters 不是一行列表' };
  const value: ChaptersResult = { kind: 'ok', chapters };
  chaptersRecent.set(key, { at: Date.now(), value });
  return value;
}

/** 章节被写入之后必须让下一次读真的打到服务端。 */
export function invalidateChapters(): void {
  chaptersRecent.clear();
}

export async function fetchChapterActivity(
  projectId: string,
  days = 371,
  timezoneOffsetMinutes = -new Date().getTimezoneOffset(),
): Promise<ChapterActivityResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/chapters?${query(projectId, {
      activity_days: days,
      timezone_offset_minutes: timezoneOffsetMinutes,
    })}`,
  );
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };

  const activity = (result.payload as { activity?: unknown } | null)?.activity;
  if (!isObjectRecord(activity) || !Array.isArray(activity.days) || !isObjectRecord(activity.total)) {
    return { kind: 'failed', detail: 'chapter activity response is malformed' };
  }
  const validCount = (value: unknown): value is number => Number.isSafeInteger(value) && Number(value) >= 0;
  const daysResult: StoryChapterActivityDay[] = [];
  for (const row of activity.days) {
    if (
      !isObjectRecord(row)
      || typeof row.date !== 'string'
      || !/^\d{4}-\d{2}-\d{2}$/.test(row.date)
      || !validCount(row.revision_count)
      || !validCount(row.chapter_count)
      || !validCount(row.first_activity_chapter_count)
    ) return { kind: 'failed', detail: 'chapter activity day is malformed' };
    daysResult.push({
      date: row.date,
      revision_count: row.revision_count,
      chapter_count: row.chapter_count,
      first_activity_chapter_count: row.first_activity_chapter_count,
    });
  }
  if (!validCount(activity.total.revision_count) || !validCount(activity.total.chapter_count)) {
    return { kind: 'failed', detail: 'chapter activity total is malformed' };
  }
  return {
    kind: 'ok',
    activity: {
      days: daysResult,
      total: {
        revision_count: activity.total.revision_count,
        chapter_count: activity.total.chapter_count,
      },
    },
  };
}

export async function fetchStoryChapter(
  projectId: string,
  chapterId: string,
): Promise<{ kind: 'ok'; chapter: StoryChapterRow & { content: string } } | NotFound | Refused | Unauthorized | Failure> {
  const result = await send(
    'GET',
    `${ENDPOINT}/chapters/${encodeURIComponent(chapterId)}?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const chapter = result.payload as (StoryChapterRow & { content?: unknown; content_available?: unknown }) | null;
  if (
    !chapter
    || typeof chapter.id !== 'string'
    || typeof chapter.current_revision_id !== 'string'
    || typeof chapter.content !== 'string'
    || chapter.content_available === false
  ) return { kind: 'failed', detail: 'chapter content response is malformed or unavailable' };
  return { kind: 'ok', chapter: chapter as StoryChapterRow & { content: string } };
}

export async function fetchEntity(projectId: string, entityId: string): Promise<EntityResult> {
  const result = await send('GET', `${ENDPOINT}/entities/${encodeURIComponent(entityId)}?${query(projectId, {})}`);
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const payload = result.payload as Partial<StoryEntityRow> | null;
  if (typeof payload?.id !== 'string') return { kind: 'failed', detail: 'entity 响应缺少 id' };
  return { kind: 'ok', entity: payload as StoryEntityRow };
}

export async function createEntity(
  projectId: string,
  args: { kind: string; name: string; summary?: string; aliases?: string[]; status?: string },
): Promise<EntityWriteResult> {
  const result = await send('POST', `${ENDPOINT}/entities?${query(projectId, {})}`, {
    kind: args.kind,
    name: args.name,
    summary: args.summary ?? '',
    aliases: args.aliases ?? [],
    ...(args.status === undefined ? {} : { status: args.status }),
  });
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryEntityRow> | null;
  if (typeof payload?.id !== 'string') return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', row: payload as StoryEntityRow, sync: syncOf(payload) };
}

export async function updateEntity(
  projectId: string,
  entityId: string,
  patch: { name?: string; summary?: string; status?: string; aliases?: string[] },
  expectedRevisionId: string,
): Promise<EntityWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}?${query(projectId, {})}`,
    { ...patch, expected_revision_id: expectedRevisionId },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  const payload = result.payload as Partial<StoryEntityRow> | null;
  if (typeof payload?.id !== 'string') return { kind: 'failed', detail: 'entity 响应缺少 id' };
  return { kind: 'ok', row: payload as StoryEntityRow, sync: syncOf(payload) };
}

function entityDeleteReceipt(value: unknown): StoryEntityDeleteReceipt | null {
  if (!isObjectRecord(value) || value.record_type !== 'entity' || typeof value.record_id !== 'string' || value.deleted !== true) {
    return null;
  }
  const documentSync = value.document_sync;
  const cascaded = value.cascaded;
  if (!isObjectRecord(documentSync) || typeof documentSync.changed !== 'boolean'
    || !Number.isInteger(documentSync.removed_blocks) || !Array.isArray(documentSync.results)
    || !isObjectRecord(cascaded)
    || !Number.isInteger(cascaded.relationships)
    || !Number.isInteger(cascaded.facts)
    || !Number.isInteger(cascaded.detached_threads)) return null;
  return value as unknown as StoryEntityDeleteReceipt;
}

/** Delete a story entity after the author confirms and supplies its current revision. */
export async function deleteStoryEntity(
  projectId: string,
  entityId: string,
  expectedRevisionId: string,
  expectedUpdatedAt: string,
): Promise<EntityDeleteResult> {
  const result = await send(
    'DELETE',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}?${query(projectId, {})}`,
    {
      confirm: true,
      expected_revision_id: expectedRevisionId,
      expected_updated_at: expectedUpdatedAt,
    },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 422]);
  if (refusal) {
    const detail = (result.payload as { detail?: unknown } | null)?.detail;
    const code = isObjectRecord(detail) && typeof detail.code === 'string' ? detail.code : undefined;
    return code ? { ...refusal, code } : refusal;
  }
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const receipt = entityDeleteReceipt(result.payload);
  return receipt ? { kind: 'ok', receipt } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}

export async function fetchRelationships(
  projectId: string,
  args: { entityId?: string; relationType?: string; status?: string; limit?: number; offset?: number },
): Promise<RelationshipsResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/relationships?${query(projectId, {
      entity_id: args.entityId,
      relation_type: args.relationType,
      status: args.status,
      limit: args.limit ?? 50,
      offset: args.offset ?? 0,
    })}`,
  );
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryRelationshipRow>(result.payload, 'relationships');
  if (page === null) return { kind: 'failed', detail: 'relationships 响应缺少列表或 has_more' };
  return { kind: 'ok', relationships: page.rows, hasMore: page.hasMore };
}

export async function fetchRelationship(
  projectId: string,
  relationshipId: string,
): Promise<RelationshipResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/relationships/${encodeURIComponent(relationshipId)}?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const relationship = result.payload as Partial<StoryRelationshipRow> | null;
  if (typeof relationship?.id !== 'string' || relationship.project_id !== projectId) {
    return { kind: 'failed', detail: 'relationship 响应缺少 id 或项目范围错误' };
  }
  return { kind: 'ok', relationship: relationship as StoryRelationshipRow };
}

export async function fetchRelationshipEpisodes(
  projectId: string,
  relationshipId: string,
  args: { limit?: number; offset?: number } = {},
): Promise<RelationshipEpisodesResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/relationships/${encodeURIComponent(relationshipId)}/episodes?${query(projectId, {
      limit: args.limit ?? 50,
      offset: args.offset ?? 0,
    })}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const page = pageRowsOf<StoryRelationshipEpisodeRow>(result.payload, 'episodes');
  if (page === null) return { kind: 'failed', detail: 'episodes 响应缺少列表或 has_more' };
  return { kind: 'ok', episodes: page.rows, hasMore: page.hasMore };
}

export async function fetchStoryPositions(
  projectId: string,
  args: { limit?: number; offset?: number } = {},
): Promise<StoryPositionsResult> {
  const result = await send('GET', `${ENDPOINT}/positions?${query(projectId, {
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryPositionRow>(result.payload, 'positions');
  if (page === null) return { kind: 'failed', detail: 'positions 响应缺少列表或 has_more' };
  return { kind: 'ok', positions: page.rows, hasMore: page.hasMore };
}

export async function fetchStoryTimeModel(projectId: string): Promise<StoryTimeModelResult> {
  const result = await send('GET', `${ENDPOINT}/time-model?${query(projectId, {})}`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: detailOf(result.payload) };
  const payload = result.payload as Partial<StoryTimeModel> | null;
  if (
    !payload?.settings || payload.settings.project_id !== projectId ||
    !Array.isArray(payload.positions) || !Array.isArray(payload.position_edges)
  ) {
    return { kind: 'failed', detail: '故事时间设定响应不完整或项目范围错误' };
  }
  return { kind: 'ok', timeModel: payload as StoryTimeModel };
}

export async function saveStoryTimeModel(
  projectId: string,
  args: Pick<StoryTimeSettings, 'calendar_name' | 'era_name' | 'smallest_unit' | 'conventions'> & {
    expected_revision_id: string;
    commit_message?: string;
  },
): Promise<StoryTimeModelWriteResult> {
  const result = await send(
    'PUT',
    `${ENDPOINT}/time-model?${query(projectId, {})}`,
    args,
  );
  if (isTransport(result)) {
    return result.kind === 'unauthorized'
      ? result
      : { kind: 'unknown-outcome', detail: '保存连接中断；先重新读取时间设定确认是否已保存。' };
  }
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) {
    return result.response.status >= 500
      ? { kind: 'unknown-outcome', detail: `HTTP ${result.response.status}；请重新读取后确认保存状态。` }
      : { kind: 'failed', detail: detailOf(result.payload) };
  }
  const payload = result.payload as { settings?: StoryTimeSettings; commit?: { id?: string; message?: string; created_at?: string } } | null;
  if (
    payload?.settings?.project_id !== projectId || !payload.settings.revision_id ||
    !payload.commit?.id
  ) {
    return { kind: 'unknown-outcome', detail: '保存响应不完整；请重新读取确认当前状态。' };
  }
  return {
    kind: 'ok',
    settings: payload.settings,
    commit: {
      id: payload.commit.id,
      message: payload.commit.message ?? '更新故事时间约定',
      created_at: payload.commit.created_at ?? '',
    },
  };
}

export async function fetchEntityTimeline(
  projectId: string,
  entityId: string,
  positionId: string,
): Promise<StoryEntityTimelineResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/timeline?${query(projectId, {
      position_id: positionId,
    })}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryEntityTimelineProjection> | null;
  if (
    payload?.entity?.id !== entityId || payload.entity.project_id !== projectId ||
    payload?.position?.id !== positionId || payload.position.project_id !== projectId ||
    !Array.isArray(payload.relationships) || !Array.isArray(payload.events) ||
    !Array.isArray(payload.untimed_events) || !Array.isArray(payload.untimed_facts) ||
    typeof payload.coverage !== 'object' || payload.coverage === null
  ) {
    return { kind: 'failed', detail: '故事时点响应缺少必要字段或项目范围错误' };
  }
  return { kind: 'ok', timeline: payload as StoryEntityTimelineProjection };
}

/**
 * 图谱有三种读法，参数形状不是同一种东西：
 * - `full`：全项目，无参。后端对全量图不分页，也不接受 depth/limit 的非默认值。
 * - `pov`：按视角人物（`story_graph_for_scope`），`scope.limited` 表示节点在图上但名字不下发。
 * - `focus`：从某条资料看邻域，只有这一种才吃 depth / node_limit / edge_limit。
 * 省略 `mode` 时按历史调用形状推断：有 focusId 就是邻域，否则有 viewerEntityId 就是 POV。
 */
export type StoryGraphArgs = {
  mode?: 'full' | 'pov' | 'focus';
  focusType?: StoryGraphNode['type'];
  focusId?: string;
  relationshipType?: string;
  atPositionId?: string;
  readerPositionId?: string;
  viewerEntityId?: string;
  depth?: number;
  nodeLimit?: number;
  edgeLimit?: number;
};

export async function fetchStoryGraph(
  projectId: string,
  args: StoryGraphArgs,
): Promise<StoryGraphResult> {
  const focus = args.mode === 'focus' || (args.mode === undefined && args.focusId !== undefined);
  const url = focus
    ? `${ENDPOINT}/graph?${query(projectId, {
      focus_type: args.focusType,
      focus_id: args.focusId,
      relationship_type: args.relationshipType,
      at_position_id: args.atPositionId,
      reader_position_id: args.readerPositionId,
      viewer_entity_id: args.viewerEntityId,
      depth: args.depth ?? 1,
      node_limit: args.nodeLimit ?? 100,
      edge_limit: args.edgeLimit ?? 200,
    })}`
    : args.mode === 'pov' || args.viewerEntityId !== undefined
      ? `${ENDPOINT}/graph?${query(projectId, {
        viewer_entity_id: args.viewerEntityId,
        at_position_id: args.atPositionId,
        reader_position_id: args.readerPositionId,
      })}`
      : `${ENDPOINT}/graph?${query(projectId, {})}`;
  const result = await send('GET', url);
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400]);
  if (refusal) return refusal;
  if (result.response.status >= 500) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryGraphProjection> | null;
  if (!Array.isArray(payload?.nodes) || !Array.isArray(payload?.edges)) {
    return { kind: 'failed', detail: 'story graph 响应缺少 nodes 或 edges' };
  }
  const scope = (payload.scope ?? null) as Partial<StoryGraphProjection['scope']> | null;
  const page = (payload.page ?? null) as Partial<StoryGraphPage> | null;
  // 焦点图必须带 page/scope：那是后端已经承诺的形状，缺了要说读不到，不能默认成“不分页”。
  if (focus && (scope === null || page === null)) {
    return { kind: 'failed', detail: 'story graph 焦点响应缺少 scope 或 page' };
  }
  const withheld = Array.isArray(payload.withheld)
    ? (payload.withheld as StoryGraphWithheld[]).filter((row) => typeof row?.record_id === 'string')
    : [];
  // 服务端的边只带 `source` / `target`（实测），端点类型要从节点表推。
  // 之前这里照抄 `edge.source_type` —— 于是"undefined:ent_x"永远不在可见键集合里，
  // **全量图的每一条边都被筛掉了**（画面只剩孤立的点），而用 mock 写的单测看不出这件事。
  const typeById = new Map((payload.nodes as StoryGraphNode[]).map((node) => [node.id, node.type]));
  const edges = (payload.edges as Partial<StoryGraphEdge>[]).map((edge) => ({
    id: String(edge.id ?? ''),
    source: String(edge.source ?? ''),
    target: String(edge.target ?? ''),
    source_type: (edge.source_type ?? typeById.get(String(edge.source))) as StoryGraphEdge['source_type'],
    target_type: (edge.target_type ?? typeById.get(String(edge.target))) as StoryGraphEdge['target_type'],
    family: edge.family ?? 'relationship',
    type: String(edge.type ?? ''),
    label: String(edge.label ?? ''),
    status: String(edge.status ?? 'active'),
    level: typeof edge.level === 'number' ? edge.level : 0,
    ...(edge.phase ? { phase: edge.phase } : {}),
    ...(edge.scope ? { scope: edge.scope } : {}),
  }));
  const viewer = typeof scope?.viewer_entity_id === 'string' && scope.viewer_entity_id !== ''
    ? scope.viewer_entity_id
    : null;
  return {
    kind: 'ok',
    graph: {
      project_id: typeof payload.project_id === 'string' ? payload.project_id : null,
      nodes: payload.nodes as StoryGraphNode[],
      edges,
      scope: {
        purpose: typeof scope?.purpose === 'string' ? scope.purpose : undefined,
        viewer_entity_id: viewer,
        at_position_id: typeof scope?.at_position_id === 'string' ? scope.at_position_id : null,
        reader_position_id: typeof scope?.reader_position_id === 'string' ? scope.reader_position_id : null,
        // POV 响应不带 filtered/limited：filtered 按视角在场推，limited 只能从排除清单推。
        filtered: typeof scope?.filtered === 'boolean' ? scope.filtered : viewer !== null,
        limited: typeof scope?.limited === 'boolean' ? scope.limited : withheld.length > 0,
      },
      page: page === null
        ? null
        : {
          depth: typeof page.depth === 'number' ? page.depth : 1,
          node_limit: typeof page.node_limit === 'number' ? page.node_limit : null,
          edge_limit: typeof page.edge_limit === 'number' ? page.edge_limit : null,
          truncated: page.truncated === true,
          can_continue: page.can_continue === true,
          continuation: typeof page.continuation === 'string' ? page.continuation : null,
        },
      withheld,
    },
  };
}

export async function fetchStoryEvents(
  projectId: string,
  args: { limit?: number; offset?: number } = {},
): Promise<StoryEventsResult> {
  const result = await send('GET', `${ENDPOINT}/events?${query(projectId, {
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryEventRow>(result.payload, 'events');
  if (page === null) return { kind: 'failed', detail: 'events 响应缺少列表或 has_more' };
  return { kind: 'ok', events: page.rows, hasMore: page.hasMore };
}

/** Read one referenced event without scanning unrelated project event pages. */
export async function fetchStoryEvent(projectId: string, eventId: string): Promise<StoryEventResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/events/${encodeURIComponent(eventId)}?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryEventRow> | null;
  if (
    typeof payload?.id !== 'string' || payload.id !== eventId ||
    payload.project_id !== projectId
  ) {
    return { kind: 'failed', detail: 'event 响应缺少匹配的 id 或 project_id' };
  }
  return { kind: 'ok', event: payload as StoryEventRow };
}

export async function previewStoryContext(
  projectId: string,
  args: {
    scene: 'chapter_generation' | 'continuity_review' | 'outline_direction' | 'relationship_analysis';
    chapterId?: string | null;
    storyPositionId?: string | null;
    readerPositionId?: string | null;
    query?: string;
    scope?: 'pov' | 'author' | 'project';
    maxChars?: number;
    sourceIds?: string[];
    excludedSourceIds?: string[];
    editorSelection?: Record<string, unknown>;
  },
): Promise<StoryContextPreviewResult> {
  const result = await send('POST', `${ENDPOINT}/context/preview?${query(projectId, {})}`, {
    scene: args.scene,
    ...(args.chapterId ? { chapter_id: args.chapterId } : {}),
    ...(args.storyPositionId ? { story_position_id: args.storyPositionId } : {}),
    ...(args.readerPositionId ? { reader_position_id: args.readerPositionId } : {}),
    query: args.query ?? '',
    scope: args.scope ?? 'pov',
    ...(args.maxChars === undefined ? {} : { max_chars: args.maxChars }),
    source_ids: args.sourceIds ?? [],
    excluded_source_ids: args.excludedSourceIds ?? [],
    ...(args.editorSelection ? { editor_selection: args.editorSelection } : {}),
  });
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  const payload = result.payload as Partial<StoryContextPreview> | null;
  if (
    !payload || typeof payload.fingerprint !== 'string' ||
    !Array.isArray(payload.manifest) || !Array.isArray(payload.coverage_gaps)
  ) {
    return { kind: 'failed', detail: 'context preview 响应结构无效' };
  }
  return { kind: 'ok', preview: payload as StoryContextPreview };
}

/** Create an explicitly confirmed event and receive the snapshot commit made with it. */
export async function createStoryEvent(
  projectId: string,
  args: {
    title: string;
    summary?: string;
    positionId?: string;
    occurrence?: StoryEventRow['occurrence'];
  },
  message: string,
): Promise<StoryEventWriteResult> {
  const result = await send('POST', `${ENDPOINT}/events?${query(projectId, {})}`, {
    title: args.title,
    ...(args.summary ? { summary: args.summary } : {}),
    ...(args.positionId === undefined ? {} : { position_id: args.positionId }),
    ...(args.occurrence === undefined ? {} : { occurrence: args.occurrence }),
    confirm: true,
    message,
  });
  return committedEventResult(result);
}

function committedEventResult(
  result: { response: Response; payload: unknown } | Failure | Unauthorized,
): StoryEventWriteResult {
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };

  const payload = result.payload as (Partial<StoryEventRow> & { story_commit?: Partial<StoryCommitSummary> }) | null;
  const storyCommit = payload?.story_commit;
  if (
    !payload || typeof payload.id !== 'string' || !storyCommit ||
    typeof storyCommit.id !== 'string' || typeof storyCommit.message !== 'string' ||
    typeof storyCommit.author !== 'string' || typeof storyCommit.created_at !== 'string'
  ) {
    return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  }
  const { story_commit: _storyCommit, ...row } = payload;
  return {
    kind: 'ok',
    row: row as StoryEventRow,
    storyCommit: storyCommit as StoryCommitSummary,
  };
}

export async function patchStoryEvent(
  projectId: string,
  eventId: string,
  patch: {
    title?: string;
    summary?: string;
    position_id?: string | null;
    occurrence?: StoryEventRow['occurrence'];
    evidence?: unknown[];
    metadata?: Record<string, unknown>;
  },
  expectedRevisionId: string,
  expectedUpdatedAt: string,
  message: string,
): Promise<StoryEventWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/events/${encodeURIComponent(eventId)}?${query(projectId, {})}`,
    {
      ...patch,
      confirm: true,
      expected_revision_id: expectedRevisionId,
      expected_updated_at: expectedUpdatedAt,
      message,
    },
  );
  return committedEventResult(result);
}

export async function deleteStoryEvent(
  projectId: string,
  eventId: string,
  expectedRevisionId: string,
  expectedUpdatedAt: string,
  message: string,
): Promise<StoryEventWriteResult> {
  const result = await send(
    'DELETE',
    `${ENDPOINT}/events/${encodeURIComponent(eventId)}?${query(projectId, {})}`,
    {
      confirm: true,
      expected_revision_id: expectedRevisionId,
      expected_updated_at: expectedUpdatedAt,
      message,
    },
  );
  return committedEventResult(result);
}

export async function fetchThreadNodes(
  projectId: string,
  threadId: string,
  args: { limit?: number; offset?: number } = {},
): Promise<ThreadNodesResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/threads/${encodeURIComponent(threadId)}/nodes?${query(projectId, {
      limit: args.limit ?? 50,
      offset: args.offset ?? 0,
    })}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const page = pageRowsOf<StoryThreadNodeRow>(result.payload, 'nodes');
  if (page === null) return { kind: 'failed', detail: 'nodes 响应缺少列表或 has_more' };
  return { kind: 'ok', nodes: page.rows, hasMore: page.hasMore };
}

export async function createThreadNode(
  projectId: string,
  threadId: string,
  args: {
    stage: StoryThreadNodeRow['stage'];
    eventId?: string;
    positionId?: string;
    occurrence?: StoryThreadNodeRow['occurrence'];
    note?: string;
    message: string;
  },
): Promise<ThreadNodeWriteResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/threads/${encodeURIComponent(threadId)}/nodes?${query(projectId, {})}`,
    {
      stage: args.stage,
      ...(args.eventId === undefined ? {} : { event_id: args.eventId }),
      ...(args.positionId === undefined ? {} : { position_id: args.positionId }),
      ...(args.occurrence === undefined ? {} : { occurrence: args.occurrence }),
      ...(args.note === undefined ? {} : { note: args.note }),
      confirm: true,
      message: args.message,
    },
  );
  return committedThreadNodeResult(result);
}

function committedThreadNodeResult(
  result: { response: Response; payload: unknown } | Failure | Unauthorized,
): ThreadNodeWriteResult {
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };

  const payload = result.payload as (Partial<StoryThreadNodeRow> & {
    story_commit?: Partial<StoryCommitSummary>;
  }) | null;
  const storyCommit = payload?.story_commit;
  if (
    !payload || typeof payload.id !== 'string' || !storyCommit ||
    typeof storyCommit.id !== 'string' || typeof storyCommit.message !== 'string' ||
    typeof storyCommit.author !== 'string' || typeof storyCommit.created_at !== 'string'
  ) {
    return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  }
  const { story_commit: _storyCommit, ...row } = payload;
  return { kind: 'ok', row: row as StoryThreadNodeRow, storyCommit: storyCommit as StoryCommitSummary };
}

export async function patchThreadNode(
  projectId: string,
  nodeId: string,
  patch: {
    stage?: StoryThreadNodeRow['stage'];
    event_id?: string | null;
    position_id?: string | null;
    occurrence?: StoryThreadNodeRow['occurrence'];
    note?: string;
    evidence?: unknown[];
    metadata?: Record<string, unknown>;
  },
  expectedRevisionId: string,
  expectedUpdatedAt: string,
  message: string,
): Promise<ThreadNodeWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/thread-nodes/${encodeURIComponent(nodeId)}?${query(projectId, {})}`,
    {
      ...patch,
      confirm: true,
      expected_revision_id: expectedRevisionId,
      expected_updated_at: expectedUpdatedAt,
      message,
    },
  );
  return committedThreadNodeResult(result);
}

export async function deleteThreadNode(
  projectId: string,
  node: StoryThreadNodeRow,
  message: string,
): Promise<ThreadNodeWriteResult> {
  const result = await send(
    'DELETE',
    `${ENDPOINT}/thread-nodes/${encodeURIComponent(node.id)}?${query(projectId, {})}`,
    {
      confirm: true,
      expected_revision_id: node.revision_id,
      expected_updated_at: node.updated_at,
      message,
    },
  );
  return committedThreadNodeResult(result);
}

export async function createRelationship(
  projectId: string,
  args: { source_entity_id: string; target_entity_id: string; relation_type: string; confidence?: string },
): Promise<RelationshipWriteResult> {
  const body: Record<string, unknown> = {
    source_entity_id: args.source_entity_id,
    target_entity_id: args.target_entity_id,
    relation_type: args.relation_type,
  };
  if (args.confidence !== undefined) body.confidence = args.confidence;
  const result = await send('POST', `${ENDPOINT}/relationships?${query(projectId, {})}`, body);
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryRelationshipRow> | null;
  if (typeof payload?.id !== 'string') return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', row: payload as StoryRelationshipRow, sync: syncOf(payload) };
}

/** Update a relationship with its current CAS and return the Markdown operation receipt. */
export async function patchRelationship(
  projectId: string,
  relationshipId: string,
  patch: Partial<Pick<StoryRelationshipRow,
    | 'source_entity_id' | 'target_entity_id' | 'relation_type' | 'direction' | 'status'
    | 'confidence' | 'source' | 'visibility' | 'evidence' | 'notes' | 'valid_from' | 'valid_to'
  >>,
  expectedRevisionId: string,
  expectedUpdatedAt: string,
): Promise<RelationshipWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/relationships/${encodeURIComponent(relationshipId)}?${query(projectId, {})}`,
    { ...patch, expected_revision_id: expectedRevisionId, expected_updated_at: expectedUpdatedAt },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryRelationshipRow> | null;
  if (typeof payload?.id !== 'string') return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', row: payload as StoryRelationshipRow, sync: syncOf(payload) };
}

export async function fetchFacts(
  projectId: string,
  args: { entityId?: string; status?: string; predicate?: string; limit?: number; offset?: number },
): Promise<FactsResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/facts?${query(projectId, {
      entity_id: args.entityId,
      predicate: args.predicate,
      status: args.status,
      limit: args.limit ?? 50,
      offset: args.offset ?? 0,
    })}`,
  );
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryFactRow>(result.payload, 'facts');
  if (page === null) return { kind: 'failed', detail: 'facts 响应缺少列表或 has_more' };
  return { kind: 'ok', facts: page.rows, hasMore: page.hasMore };
}

/** Read a bounded project-scoped cognition slice for a character or referenced record. */
export async function fetchCognitions(
  projectId: string,
  args: {
    knowerEntityId?: string;
    recordType?: string;
    recordId?: string;
    limit?: number;
    offset?: number;
  },
): Promise<CognitionsResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/cognitions?${query(projectId, {
      knower_entity_id: args.knowerEntityId,
      record_type: args.recordType,
      record_id: args.recordId,
      limit: args.limit ?? 50,
      offset: args.offset ?? 0,
    })}`,
  );
  if (isTransport(result)) return result;
  const cognitions = rowsOf<StoryCognitionRow>(result.payload, 'cognitions');
  const payload = result.payload as { has_more?: unknown } | null;
  if (cognitions === null || typeof payload?.has_more !== 'boolean') {
    return { kind: 'failed', detail: 'cognitions 响应缺少列表或 has_more' };
  }
  return { kind: 'ok', cognitions, hasMore: payload.has_more };
}

export async function createStoryCognition(
  projectId: string,
  args: Pick<StoryCognitionRow,
    'knower_entity_id' | 'record_type' | 'record_id' | 'stance' | 'content' | 'from_position_id' | 'until_position_id'
  >,
): Promise<WriteResult<StoryCognitionRow>> {
  const result = await send('POST', `${ENDPOINT}/cognitions?${query(projectId, {})}`, args);
  return rowResult<StoryCognitionRow>(result, '人物认知');
}

export async function patchStoryCognition(
  projectId: string,
  cognitionId: string,
  patch: Partial<Pick<StoryCognitionRow,
    'knower_entity_id' | 'record_type' | 'record_id' | 'stance' | 'content' | 'from_position_id' | 'until_position_id'
  >>,
  expectedRevisionId: string,
  expectedUpdatedAt: string,
): Promise<WriteResult<StoryCognitionRow>> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/cognitions/${encodeURIComponent(cognitionId)}?${query(projectId, {})}`,
    { ...patch, expected_revision_id: expectedRevisionId, expected_updated_at: expectedUpdatedAt },
  );
  return rowResult<StoryCognitionRow>(result, '人物认知');
}

/** Register a fact. Empty fields are not sent: the server decides its own defaults. */
export async function createFact(
  projectId: string,
  args: {
    subject_entity_id: string;
    predicate: string;
    object_entity_id?: string | null;
    object_value?: string;
    status?: string;
    confidence?: string;
    notes?: string;
  },
): Promise<WriteResult<StoryFactRow>> {
  const result = await send('POST', `${ENDPOINT}/facts?${query(projectId, {})}`, {
    subject_entity_id: args.subject_entity_id,
    predicate: args.predicate,
    ...(args.object_entity_id ? { object_entity_id: args.object_entity_id } : {}),
    ...(args.object_value ? { object_value: args.object_value } : {}),
    ...(args.status === undefined ? {} : { status: args.status }),
    ...(args.confidence === undefined ? {} : { confidence: args.confidence }),
    ...(args.notes === undefined ? {} : { notes: args.notes }),
  });
  return rowResult<StoryFactRow>(result, 'fact');
}

/** Change a fact the author is looking at, carrying that row's own revision. */
export async function patchFact(
  projectId: string,
  factId: string,
  patch: Partial<Pick<StoryFactRow,
    | 'subject_entity_id' | 'predicate' | 'object_entity_id' | 'object_value' | 'status'
    | 'confidence' | 'source' | 'evidence' | 'notes' | 'source_stamp' | 'metadata'
  >>,
  expectedRevisionId: string,
): Promise<WriteResult<StoryFactRow>> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/facts/${encodeURIComponent(factId)}?${query(projectId, {})}`,
    { ...patch, expected_revision_id: expectedRevisionId },
  );
  return rowResult<StoryFactRow>(result, 'fact');
}

export async function createThread(
  projectId: string,
  args: {
    title: string;
    summary?: string;
    status?: string;
    entityIds?: string[];
    payoffMinChapter?: number | null;
    payoffMaxChapter?: number | null;
    payoffPriority?: string;
    threadKind?: string;
  },
): Promise<WriteResult<StoryThreadRow>> {
  const result = await send('POST', `${ENDPOINT}/threads?${query(projectId, {})}`, {
    title: args.title,
    ...(args.summary ? { summary: args.summary } : {}),
    ...(args.status === undefined ? {} : { status: args.status }),
    ...(args.entityIds && args.entityIds.length > 0 ? { entity_ids: args.entityIds } : {}),
    ...(args.payoffMinChapter === undefined ? {} : { payoff_min_chapter: args.payoffMinChapter }),
    ...(args.payoffMaxChapter === undefined ? {} : { payoff_max_chapter: args.payoffMaxChapter }),
    ...(args.payoffPriority === undefined ? {} : { payoff_priority: args.payoffPriority }),
    ...(args.threadKind === undefined ? {} : { thread_kind: args.threadKind }),
  });
  return rowResult<StoryThreadRow>(result, 'thread');
}

/** Apply an explicit author edit and receive the committed snapshot identity. */
export async function patchThread(
  projectId: string,
  threadId: string,
  patch: {
    title?: string;
    summary?: string;
    status?: string;
    entityIds?: string[];
    chapterIds?: string[];
    payoffMinChapter?: number | null;
    payoffMaxChapter?: number | null;
    payoffPriority?: string;
    threadKind?: string;
    sourceStamp?: string | null;
    metadata?: Record<string, unknown>;
  },
  expectedRevisionId: string,
  expectedUpdatedAt: string,
  message: string,
): Promise<ThreadPatchResult> {
  const {
    entityIds,
    chapterIds,
    payoffMinChapter,
    payoffMaxChapter,
    payoffPriority,
    threadKind,
    sourceStamp,
    ...changes
  } = patch;
  const result = await send(
    'PATCH',
    `${ENDPOINT}/threads/${encodeURIComponent(threadId)}?${query(projectId, {})}`,
    {
      ...changes,
      ...(entityIds === undefined ? {} : { entity_ids: entityIds }),
      ...(chapterIds === undefined ? {} : { chapter_ids: chapterIds }),
      ...(payoffMinChapter === undefined ? {} : { payoff_min_chapter: payoffMinChapter }),
      ...(payoffMaxChapter === undefined ? {} : { payoff_max_chapter: payoffMaxChapter }),
      ...(payoffPriority === undefined ? {} : { payoff_priority: payoffPriority }),
      ...(threadKind === undefined ? {} : { thread_kind: threadKind }),
      ...(sourceStamp === undefined ? {} : { source_stamp: sourceStamp }),
      confirm: true,
      expected_revision_id: expectedRevisionId,
      expected_updated_at: expectedUpdatedAt,
      message,
    },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;

  const payload = result.payload as Record<string, unknown> | null;
  const storyCommit = payload?.story_commit as Partial<StoryCommitSummary> | undefined;
  if (
    !payload ||
    typeof payload.id !== 'string' ||
    !storyCommit ||
    typeof storyCommit.id !== 'string' ||
    typeof storyCommit.message !== 'string' ||
    typeof storyCommit.author !== 'string' ||
    typeof storyCommit.created_at !== 'string'
  ) {
    return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  }
  const { story_commit: _storyCommit, ...row } = payload;
  return {
    kind: 'ok',
    row: row as unknown as StoryThreadRow,
    storyCommit: storyCommit as StoryCommitSummary,
  };
}

export async function fetchThreads(
  projectId: string,
  args: { status?: string; limit?: number; offset?: number },
): Promise<ThreadsResult> {
  const result = await send('GET', `${ENDPOINT}/threads?${query(projectId, {
    status: args.status,
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryThreadRow>(result.payload, 'threads');
  if (page === null) return { kind: 'failed', detail: 'threads 响应缺少列表或 has_more' };
  return { kind: 'ok', threads: page.rows, hasMore: page.hasMore };
}

export async function fetchEntityResources(
  projectId: string,
  entityId: string,
  upToChapterId?: string,
): Promise<StoryEntityResourcesResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/resources?${query(projectId, upToChapterId ? { up_to_chapter_id: upToChapterId } : {})}`,
  );
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryEntityResourcesResponse> | null;
  if (!payload || !Array.isArray(payload.items)) {
    return { kind: 'failed', detail: 'resources 响应格式无效' };
  }
  return { kind: 'ok', ledger: payload as StoryEntityResourcesResponse };
}

export async function recordEntityResourceDelta(
  projectId: string,
  entityId: string,
  args: {
    name: string;
    category?: string;
    chapterId?: string;
    valueAfter?: string;
    quantityAfter?: number | null;
    statusBadge?: string;
    note?: string;
    message: string;
  },
): Promise<StoryEntityResourceDeltaWriteResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/resources/deltas?${query(projectId, {})}`,
    {
      confirm: true,
      name: args.name,
      category: args.category ?? 'item',
      ...(args.chapterId ? { chapter_id: args.chapterId } : {}),
      value_after: args.valueAfter ?? '',
      ...(args.quantityAfter === undefined ? {} : { quantity_after: args.quantityAfter }),
      ...(args.statusBadge ? { status_badge: args.statusBadge } : {}),
      ...(args.note ? { note: args.note } : {}),
      message: args.message,
    },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  const payload = (result.payload ?? {}) as Record<string, unknown>;
  const storyCommit = payload.story_commit as Partial<StoryCommitSummary> | undefined;
  if (!storyCommit || typeof storyCommit.id !== 'string') {
    return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  }
  return { kind: 'ok', delta: payload, storyCommit: storyCommit as StoryCommitSummary };
}

export async function acceptStoryChangesetProposal(
  projectId: string,
  proposalId: string,
): Promise<{ kind: 'ok' } | Unauthorized | Refused | Failure> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/proposals/${encodeURIComponent(proposalId)}?${query(projectId, {})}`,
    { status: 'accepted' },
  );
  if (isTransport(result)) return result;
  const refusal = refused(result, [400, 409, 422]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  return { kind: 'ok' };
}

export async function rejectStoryChangesetProposal(
  projectId: string,
  proposalId: string,
): Promise<{ kind: 'ok' } | Unauthorized | Refused | Failure> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/proposals/${encodeURIComponent(proposalId)}?${query(projectId, {})}`,
    { status: 'rejected' },
  );
  if (isTransport(result)) return result;
  const refusal = refused(result, [400, 409, 422]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  return { kind: 'ok' };
}

export async function fetchStoryThread(projectId: string, threadId: string): Promise<ThreadResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/threads/${encodeURIComponent(threadId)}?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const thread = result.payload as Partial<StoryThreadRow> | null;
  if (typeof thread?.id !== 'string' || thread.project_id !== projectId) {
    return { kind: 'failed', detail: 'thread 响应缺少 id 或项目范围错误' };
  }
  return { kind: 'ok', thread: thread as StoryThreadRow };
}

export async function fetchThreadPayoffStatus(
  projectId: string,
  chapterId?: string,
): Promise<ThreadPayoffStatusResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/threads/payoff-status?${query(projectId, chapterId ? { chapter_id: chapterId } : {})}`,
  );
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryThreadPayoffStatus> | null;
  if (!payload || !Array.isArray(payload.items)) {
    return { kind: 'failed', detail: 'payoff-status 响应格式无效' };
  }
  return { kind: 'ok', status: payload as StoryThreadPayoffStatus };
}
