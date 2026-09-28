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

export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };
/** The server understood us and said no: the author must see the reason, not a spinner. */
export type Refused = { kind: 'refused'; message: string };
export type NotFound = { kind: 'not-found' };
/** A write may have landed, but its response was lost or unusable; reconcile before retrying. */
export type UnknownOutcome = { kind: 'unknown-outcome'; detail: string };

export interface StoryEntityRow {
  id: string;
  project_id: string;
  kind: string;
  name: string;
  summary: string;
  aliases: string[];
  status: string;
  metadata: Record<string, unknown>;
  revision_id: string;
  source_stamp: string | null;
  created_at: string;
  updated_at: string;
}

export interface StoryEntityOption {
  id: string;
  kind: string;
  label: string;
  matched_by?: string;
}

export interface StoryRelationshipRow {
  id: string;
  project_id: string;
  source_entity_id: string;
  target_entity_id: string;
  relation_type: string;
  direction: string | null;
  status: string;
  confidence: string;
  source: string;
  visibility: string;
  revision_id: string;
  source_stamp: string | null;
  evidence: unknown[];
  notes: string;
  valid_from: string | null;
  valid_to: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface StoryRelationshipEpisodeRow {
  id: string;
  project_id: string;
  relationship_id: string;
  start_position_id: string | null;
  end_position_id: string | null;
  status: string;
  occurrence: string;
  origin: string;
  overlap_accepted: boolean;
  notes: string;
  evidence: unknown[];
  metadata: Record<string, unknown>;
  revision_id: string;
  created_at: string;
  updated_at: string;
}

export interface StoryPositionRow {
  id: string;
  project_id: string;
  label: string;
  chapter_id: string | null;
  ordinal: number | null;
  calendar_label: string;
  revision_id: string;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface StoryGraphNode {
  id: string;
  type: 'entity' | 'chapter' | 'thread';
  kind?: string;
  label: string;
  status: string;
  level: number;
  scope?: Record<string, unknown>;
}
export interface StoryGraphEdge {
  id: string;
  source: string;
  target: string;
  source_type: 'entity' | 'chapter' | 'thread';
  target_type: 'entity' | 'chapter' | 'thread';
  family: 'relationship' | 'fact' | 'thread';
  type: string;
  label: string;
  status: string;
  level: number;
  phase?: { status: string; occurrence: string | null; reason: string };
  scope?: Record<string, unknown>;
}
export interface StoryGraphProjection {
  project_id: string;
  nodes: StoryGraphNode[];
  edges: StoryGraphEdge[];
  scope: {
    purpose: string;
    viewer_entity_id: string | null;
    at_position_id: string | null;
    reader_position_id: string | null;
    filtered: boolean;
    limited: boolean;
  };
  page: {
    depth: number;
    node_limit: number;
    edge_limit: number;
    truncated: boolean;
    can_continue: boolean;
    continuation: string | null;
  };
}

export interface StoryEventRow {
  id: string;
  project_id: string;
  title: string;
  summary: string;
  position_id: string | null;
  occurrence: 'occurred' | 'planned';
  evidence: unknown[];
  metadata: Record<string, unknown>;
  revision_id: string;
  created_at: string;
  updated_at: string;
}

export interface StoryThreadNodeRow {
  id: string;
  project_id: string;
  thread_id: string;
  stage: 'plant' | 'progress' | 'payoff';
  event_id: string | null;
  position_id: string | null;
  occurrence: 'occurred' | 'planned';
  note: string;
  evidence: unknown[];
  metadata: Record<string, unknown>;
  revision_id: string;
  created_at: string;
  updated_at: string;
}

export interface StoryChapterRow {
  id: string;
  project_id: string;
  note_path: string;
  title: string;
  status: string;
  pov_entity_id: string | null;
  participant_entity_ids: string[];
  contract: Record<string, unknown>;
  current_revision_id: string;
  content_hash: string;
  created_at: string;
  updated_at: string;
}

export interface StoryFactRow {
  id: string;
  project_id: string;
  subject_entity_id: string;
  predicate: string;
  object_entity_id: string | null;
  object_value: string | null;
  status: string;
  confidence: string;
  source: string;
  evidence: unknown[];
  notes: string;
  revision_id: string;
  source_stamp: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface StoryThreadRow {
  id: string;
  project_id: string;
  title: string;
  summary: string;
  status: string;
  entity_ids: string[];
  chapter_ids: string[];
  revision_id: string;
  source_stamp: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface StoryCommitSummary {
  id: string;
  project_id: string;
  message: string;
  author: string;
  parent_id: string | null;
  created_at: string;
}

/** Where a structured record's author-facing markdown lives, when the server says so. */
export interface StoryDocumentSync {
  path: string | null;
  changed: boolean;
  operationId: string | null;
  chapterRevisionId: string | null;
}

export interface EntityTypeOption {
  id: string;
  label: string;
}

export type EntityTypesResult = { kind: 'ok'; types: EntityTypeOption[] } | Unauthorized | Failure;
export type EntitiesResult =
  | { kind: 'ok'; entities: StoryEntityRow[]; options: StoryEntityOption[]; hasMore?: boolean }
  | Unauthorized
  | Failure;
export type EntityResult = { kind: 'ok'; entity: StoryEntityRow } | NotFound | Unauthorized | Failure;
export type RelationshipsResult = { kind: 'ok'; relationships: StoryRelationshipRow[] } | Unauthorized | Failure;
export type RelationshipEpisodesResult = { kind: 'ok'; episodes: StoryRelationshipEpisodeRow[] } | NotFound | Unauthorized | Failure;
export type StoryPositionsResult = { kind: 'ok'; positions: StoryPositionRow[] } | Unauthorized | Failure;
export type StoryGraphResult = { kind: 'ok'; graph: StoryGraphProjection } | Refused | NotFound | Unauthorized | Failure;
export type StoryEventsResult = { kind: 'ok'; events: StoryEventRow[] } | Unauthorized | Failure;
export interface StoryContextManifestRow {
  source_id: string;
  type: string;
  label: string;
  path: string;
  locator?: string;
  excerpt: string;
  selected: boolean;
  omitted_reason: string;
  omitted_code: string;
  included_chars?: number;
  partial?: boolean;
}
export interface StoryContextPreview {
  project_id: string;
  scene: string;
  chapter_id: string;
  scope: string;
  fingerprint: string;
  viewer_filter_applied: boolean;
  purpose_applied: string;
  manifest: StoryContextManifestRow[];
  coverage_gaps: Array<{ kind: string; detail: string; source_id?: string }>;
  budget: { selected_count: number; used_chars: number; max_chars: number } & Record<string, unknown>;
  pins: { resolved: string[]; refused: Array<{ source_id: string; reason: string }> };
}
export type StoryContextPreviewResult =
  | { kind: 'ok'; preview: StoryContextPreview }
  | Refused
  | NotFound
  | Unauthorized
  | Failure;
export type StoryEventWriteResult =
  | { kind: 'ok'; row: StoryEventRow; storyCommit: StoryCommitSummary }
  | Refused
  | NotFound
  | Unauthorized
  | Failure
  | UnknownOutcome;
export type ThreadNodesResult = { kind: 'ok'; nodes: StoryThreadNodeRow[] } | NotFound | Unauthorized | Failure;
export type ThreadNodeWriteResult =
  | { kind: 'ok'; row: StoryThreadNodeRow; storyCommit: StoryCommitSummary }
  | Refused
  | NotFound
  | Unauthorized
  | Failure
  | UnknownOutcome;
export type ChaptersResult = { kind: 'ok'; chapters: StoryChapterRow[] } | Unauthorized | Failure;
export type FactsResult = { kind: 'ok'; facts: StoryFactRow[] } | Unauthorized | Failure;
export type ThreadsResult = { kind: 'ok'; threads: StoryThreadRow[] } | Unauthorized | Failure;
export type WriteResult<T> = { kind: 'ok'; row: T; sync: StoryDocumentSync | null } | Refused | NotFound | Unauthorized | Failure;
export type ThreadPatchResult =
  | { kind: 'ok'; row: StoryThreadRow; storyCommit: StoryCommitSummary }
  | Refused
  | NotFound
  | Unauthorized
  | Failure
  | UnknownOutcome;

/**
 * The status values the server accepts (`FACT_STATUSES` / `THREAD_STATUSES` in
 * `backend/story_state.py`). `tests/test_story_history_gates.py` compares both lists
 * against the store's own sets: a status the panel offers but the server rejects would
 * only show up as an error the author cannot avoid by any choice they make.
 */
export const FACT_STATUSES = ['active', 'superseded', 'disputed', 'archived'] as const;
export const THREAD_STATUSES = ['open', 'resolved', 'dormant', 'archived'] as const;
export const THREAD_NODE_STAGES = ['plant', 'progress', 'payoff'] as const;

const ENDPOINT = '/api/story';

async function send(
  method: string,
  url: string,
  body?: unknown,
): Promise<{ response: Response; payload: unknown } | Failure | Unauthorized> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  return { response, payload };
}

function isTransport(value: unknown): value is Failure | Unauthorized {
  return typeof value === 'object' && value !== null && ((value as Failure).kind === 'failed' || (value as Unauthorized).kind === 'unauthorized');
}

function detailOf(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  const typed = (detail ?? {}) as { message?: unknown };
  return typeof typed.message === 'string' ? typed.message : 'http error';
}

function refused(result: { response: Response; payload: unknown }, allowed: number[]): Refused | null {
  return allowed.includes(result.response.status) ? { kind: 'refused', message: detailOf(result.payload) } : null;
}

function unknownWriteOutcome(
  result: { response: Response; payload: unknown } | Failure | Unauthorized,
): UnknownOutcome | null {
  if (isTransport(result)) {
    return result.kind === 'failed' ? { kind: 'unknown-outcome', detail: result.detail } : null;
  }
  return result.response.status >= 500
    ? { kind: 'unknown-outcome', detail: `http_${result.response.status}` }
    : null;
}

const query = (projectId: string, extra: Record<string, string | number | undefined>) => {
  const parts = [`project_id=${encodeURIComponent(projectId)}`];
  for (const [key, value] of Object.entries(extra)) {
    if (value === undefined || value === '') continue;
    parts.push(`${key}=${encodeURIComponent(String(value))}`);
  }
  return parts.join('&');
};

function rowsOf<T>(payload: unknown, field: string): T[] | null {
  const value = (payload as Record<string, unknown> | null)?.[field];
  return Array.isArray(value) ? (value as T[]) : null;
}

function syncOf(payload: unknown): StoryDocumentSync | null {
  const sync = (payload as Record<string, unknown> | null)?.document_sync;
  if (typeof sync !== 'object' || sync === null) return null;
  const typed = sync as Record<string, unknown>;
  return {
    path: typeof typed.path === 'string' ? typed.path : null,
    changed: typed.changed === true,
    operationId: typeof typed.operation_id === 'string' ? typed.operation_id : null,
    chapterRevisionId: typeof typed.chapter_revision_id === 'string' ? typed.chapter_revision_id : null,
  };
}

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
): Promise<{ kind: 'ok'; types: { id: string; label?: string; direction?: string }[] } | Unauthorized | Failure> {
  const result = await send('GET', `${ENDPOINT}/relation-types?${query(projectId, {})}`);
  if (isTransport(result)) return result;
  const types = rowsOf<{ id: string; label?: string; direction?: string }>(result.payload, 'relation_types');
  if (types === null) return { kind: 'failed', detail: 'relation_types 不是一行列表' };
  return { kind: 'ok', types };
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

export async function fetchChapters(projectId: string, status?: string): Promise<ChaptersResult> {
  const result = await send('GET', `${ENDPOINT}/chapters?${query(projectId, { status })}`);
  if (isTransport(result)) return result;
  const chapters = rowsOf<StoryChapterRow>(result.payload, 'chapters');
  if (chapters === null) return { kind: 'failed', detail: 'chapters 不是一行列表' };
  return { kind: 'ok', chapters };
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
): Promise<WriteResult<StoryEntityRow>> {
  const result = await send('POST', `${ENDPOINT}/entities?${query(projectId, {})}`, {
    kind: args.kind,
    name: args.name,
    summary: args.summary ?? '',
    aliases: args.aliases ?? [],
    ...(args.status === undefined ? {} : { status: args.status }),
  });
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400]);
  if (refusal) return refusal;
  const payload = result.payload as Partial<StoryEntityRow> | null;
  if (typeof payload?.id !== 'string') return { kind: 'failed', detail: 'entity 响应缺少 id' };
  return { kind: 'ok', row: payload as StoryEntityRow, sync: syncOf(payload) };
}

export async function updateEntity(
  projectId: string,
  entityId: string,
  patch: { summary?: string; status?: string; aliases?: string[] },
  expectedRevisionId: string,
): Promise<WriteResult<StoryEntityRow>> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}?${query(projectId, {})}`,
    { ...patch, expected_revision_id: expectedRevisionId },
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  const payload = result.payload as Partial<StoryEntityRow> | null;
  if (typeof payload?.id !== 'string') return { kind: 'failed', detail: 'entity 响应缺少 id' };
  return { kind: 'ok', row: payload as StoryEntityRow, sync: syncOf(payload) };
}

export async function fetchRelationships(
  projectId: string,
  args: { entityId?: string; relationType?: string; status?: string },
): Promise<RelationshipsResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/relationships?${query(projectId, {
      entity_id: args.entityId,
      relation_type: args.relationType,
      status: args.status,
    })}`,
  );
  if (isTransport(result)) return result;
  const relationships = rowsOf<StoryRelationshipRow>(result.payload, 'relationships');
  if (relationships === null) return { kind: 'failed', detail: 'relationships 不是一行列表' };
  return { kind: 'ok', relationships };
}

export async function fetchRelationshipEpisodes(
  projectId: string,
  relationshipId: string,
): Promise<RelationshipEpisodesResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/relationships/${encodeURIComponent(relationshipId)}/episodes?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const episodes = rowsOf<StoryRelationshipEpisodeRow>(result.payload, 'episodes');
  if (episodes === null) return { kind: 'failed', detail: 'episodes 不是一行列表' };
  return { kind: 'ok', episodes };
}

export async function fetchStoryPositions(projectId: string): Promise<StoryPositionsResult> {
  const result = await send('GET', `${ENDPOINT}/positions?${query(projectId, {})}`);
  if (isTransport(result)) return result;
  const positions = rowsOf<StoryPositionRow>(result.payload, 'positions');
  if (positions === null) return { kind: 'failed', detail: 'positions 不是一行列表' };
  return { kind: 'ok', positions };
}

export async function fetchStoryGraph(
  projectId: string,
  args: {
    focusType: StoryGraphNode['type'];
    focusId: string;
    relationshipType?: string;
    atPositionId?: string;
    readerPositionId?: string;
    viewerEntityId?: string;
    depth?: number;
    nodeLimit?: number;
    edgeLimit?: number;
  },
): Promise<StoryGraphResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/graph?${query(projectId, {
      focus_type: args.focusType,
      focus_id: args.focusId,
      relationship_type: args.relationshipType,
      at_position_id: args.atPositionId,
      reader_position_id: args.readerPositionId,
      viewer_entity_id: args.viewerEntityId,
      depth: args.depth ?? 1,
      node_limit: args.nodeLimit ?? 100,
      edge_limit: args.edgeLimit ?? 200,
    })}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400]);
  if (refusal) return refusal;
  if (result.response.status >= 500) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryGraphProjection> | null;
  if (!Array.isArray(payload?.nodes) || !Array.isArray(payload?.edges)
    || typeof payload.page !== 'object' || payload.page === null
    || typeof payload.scope !== 'object' || payload.scope === null) {
    return { kind: 'failed', detail: 'story graph 响应缺少 nodes、edges、scope 或 page' };
  }
  return { kind: 'ok', graph: payload as StoryGraphProjection };
}

export async function fetchStoryEvents(projectId: string): Promise<StoryEventsResult> {
  const result = await send('GET', `${ENDPOINT}/events?${query(projectId, {})}`);
  if (isTransport(result)) return result;
  const events = rowsOf<StoryEventRow>(result.payload, 'events');
  if (events === null) return { kind: 'failed', detail: 'events 不是一行列表' };
  return { kind: 'ok', events };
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

export async function fetchThreadNodes(projectId: string, threadId: string): Promise<ThreadNodesResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/threads/${encodeURIComponent(threadId)}/nodes?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const nodes = rowsOf<StoryThreadNodeRow>(result.payload, 'nodes');
  if (nodes === null) return { kind: 'failed', detail: 'nodes 不是一行列表' };
  return { kind: 'ok', nodes };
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
): Promise<WriteResult<StoryRelationshipRow>> {
  const body: Record<string, unknown> = {
    source_entity_id: args.source_entity_id,
    target_entity_id: args.target_entity_id,
    relation_type: args.relation_type,
  };
  if (args.confidence !== undefined) body.confidence = args.confidence;
  const result = await send('POST', `${ENDPOINT}/relationships?${query(projectId, {})}`, body);
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  const payload = result.payload as Partial<StoryRelationshipRow> | null;
  if (typeof payload?.id !== 'string') return { kind: 'failed', detail: 'relationship 响应缺少 id' };
  return { kind: 'ok', row: payload as StoryRelationshipRow, sync: syncOf(payload) };
}

export async function fetchFacts(
  projectId: string,
  args: { entityId?: string; status?: string },
): Promise<FactsResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/facts?${query(projectId, { entity_id: args.entityId, status: args.status })}`,
  );
  if (isTransport(result)) return result;
  const facts = rowsOf<StoryFactRow>(result.payload, 'facts');
  if (facts === null) return { kind: 'failed', detail: 'facts 不是一行列表' };
  return { kind: 'ok', facts };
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
  },
): Promise<WriteResult<StoryFactRow>> {
  const result = await send('POST', `${ENDPOINT}/facts?${query(projectId, {})}`, {
    subject_entity_id: args.subject_entity_id,
    predicate: args.predicate,
    ...(args.object_entity_id ? { object_entity_id: args.object_entity_id } : {}),
    ...(args.object_value ? { object_value: args.object_value } : {}),
    ...(args.status === undefined ? {} : { status: args.status }),
  });
  return rowResult<StoryFactRow>(result, 'fact');
}

/** Change a fact the author is looking at, carrying that row's own revision. */
export async function patchFact(
  projectId: string,
  factId: string,
  patch: { status?: string },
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
  args: { title: string; summary?: string; status?: string; entityIds?: string[] },
): Promise<WriteResult<StoryThreadRow>> {
  const result = await send('POST', `${ENDPOINT}/threads?${query(projectId, {})}`, {
    title: args.title,
    ...(args.summary ? { summary: args.summary } : {}),
    ...(args.status === undefined ? {} : { status: args.status }),
    ...(args.entityIds && args.entityIds.length > 0 ? { entity_ids: args.entityIds } : {}),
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
    sourceStamp?: string | null;
    metadata?: Record<string, unknown>;
  },
  expectedRevisionId: string,
  expectedUpdatedAt: string,
  message: string,
): Promise<ThreadPatchResult> {
  const { entityIds, chapterIds, sourceStamp, ...changes } = patch;
  const result = await send(
    'PATCH',
    `${ENDPOINT}/threads/${encodeURIComponent(threadId)}?${query(projectId, {})}`,
    {
      ...changes,
      ...(entityIds === undefined ? {} : { entity_ids: entityIds }),
      ...(chapterIds === undefined ? {} : { chapter_ids: chapterIds }),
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

function rowResult<T>(
  result: { response: Response; payload: unknown } | Failure | Unauthorized,
  field: string,
): WriteResult<T> {
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  const payload = result.payload as Record<string, unknown> | null;
  if (!payload || typeof payload.id !== 'string') {
    return { kind: 'failed', detail: `${field} 响应缺少 id` };
  }
  return { kind: 'ok', row: payload as T, sync: syncOf(payload) };
}

export async function fetchThreads(
  projectId: string,
  args: { status?: string },
): Promise<ThreadsResult> {
  const result = await send('GET', `${ENDPOINT}/threads?${query(projectId, { status: args.status })}`);
  if (isTransport(result)) return result;
  const threads = rowsOf<StoryThreadRow>(result.payload, 'threads');
  if (threads === null) return { kind: 'failed', detail: 'threads 不是一行列表' };
  return { kind: 'ok', threads };
}
