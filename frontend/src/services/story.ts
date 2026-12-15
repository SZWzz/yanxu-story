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
export type Refused = { kind: 'refused'; message: string; /** 服务端拒收时给的机器码（有就带上）。 */ code?: string };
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

export interface StoryCognitionRow {
  id: string;
  project_id: string;
  knower_entity_id: string;
  knower_name?: string;
  record_type: string;
  record_id: string;
  stance: string;
  content: string;
  from_position_id: string | null;
  until_position_id: string | null;
  evidence: unknown[];
  metadata: Record<string, unknown>;
  revision_id: string;
  created_at: string;
  updated_at: string;
}

export interface StoryEntityOption {
  id: string;
  kind: string;
  label: string;
  matched_by?: string;
}

export interface StoryWorldRuleOwner {
  rule_id: string;
  owner_world_id: string | null;
  owner_world: { id: string; kind: 'world'; name: string } | null;
  revision_id: string;
  document_sync?: StoryDocumentSync;
}

export type StoryWorldRuleOwnerResult =
  | { kind: 'ok'; owner: StoryWorldRuleOwner }
  | NotFound
  | Unauthorized
  | Failure;
export type StoryWorldRuleOwnerWriteResult =
  | { kind: 'ok'; owner: StoryWorldRuleOwner }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export type CharacterProfileField = 'gender' | 'appearance' | 'personality' | 'preferences' | 'goals' | 'background';
export type StoryCharacterProfileData = Partial<Record<CharacterProfileField, string>>;
export interface StoryCharacterProfile {
  entity_id: string;
  profile: StoryCharacterProfileData;
  revision_id: string;
  document_sync?: StoryDocumentSync;
}
export type StoryCharacterProfileResult =
  | { kind: 'ok'; profile: StoryCharacterProfile }
  | NotFound
  | Unauthorized
  | Failure;
export type StoryCharacterProfileWriteResult =
  | { kind: 'ok'; profile: StoryCharacterProfile }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export type WorldRuleProfileField = 'scope' | 'conditions' | 'effect' | 'limits_exceptions';
export type StoryWorldRuleProfileData = Partial<Record<WorldRuleProfileField, string>>;
export interface StoryWorldRuleProfile {
  entity_id: string;
  profile: StoryWorldRuleProfileData;
  revision_id: string;
  document_sync?: StoryDocumentSync;
}
export type StoryWorldRuleProfileResult =
  | { kind: 'ok'; profile: StoryWorldRuleProfile }
  | NotFound
  | Unauthorized
  | Failure;
export type StoryWorldRuleProfileWriteResult =
  | { kind: 'ok'; profile: StoryWorldRuleProfile }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export interface StoryRelationTypeOption {
  id: string;
  label: string;
  aliases?: string[];
  direction?: 'directed' | 'symmetric' | string;
  source_kinds?: string[];
  target_kinds?: string[];
  active?: boolean;
  custom?: boolean;
  revision_id?: string;
  created_at?: string;
  updated_at?: string;
}

export type StoryRelationTypeWriteResult =
  | { kind: 'ok'; relationType: StoryRelationTypeOption & { revision_id: string } }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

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

export interface StoryTimeSettings {
  project_id: string;
  calendar_name: string;
  era_name: string;
  smallest_unit: string;
  conventions: Record<string, unknown>;
  revision_id: string;
  updated_at: string | null;
}

export interface StoryTimeModel {
  settings: StoryTimeSettings;
  positions: StoryPositionRow[];
  position_edges: Array<{
    id: string;
    project_id: string;
    kind: 'precedence' | 'cause' | string;
    from_position_id: string;
    to_position_id: string;
    note: string;
    created_at: string;
  }>;
}

export interface StoryEntityStateField {
  field_kind: 'core' | 'profile' | 'extension' | string;
  field_id: string;
  label: string;
  status: 'known' | 'unknown' | 'unanchored' | 'conflict' | string;
  value: unknown;
  current_value: unknown;
  changes: Array<{
    id: string;
    effective_position_id: string;
    before: unknown;
    after: unknown;
    evidence: unknown[];
    source: string;
    created_at: string;
  }>;
}

export interface StoryEntityTimelineEvent {
  event: StoryEventRow;
  storyline_refs: Array<{
    thread_id: string;
    thread_title: string;
    node_id: string;
    stage: 'plant' | 'progress' | 'payoff';
    position_id: string | null;
    occurrence: 'occurred' | 'planned';
    evidence: unknown[];
  }>;
}

export interface StoryEntityTimelineRelationship {
  relationship: StoryRelationshipRow;
  at_position: {
    relationship_id: string;
    at_position_id: string;
    status: string;
    episode: StoryRelationshipEpisodeRow | null;
    candidates: StoryRelationshipEpisodeRow[];
    occurrence: string | null;
    reason: string;
  };
  episodes: StoryRelationshipEpisodeRow[];
  episodes_truncated: boolean;
}

export interface StoryEntityTimelineProjection {
  entity: StoryEntityRow;
  position: StoryPositionRow & {
    chapter: { id: string; title: string; note_path: string } | null;
  };
  relationships: StoryEntityTimelineRelationship[];
  unplaced_relationships: Array<{
    relationship: StoryRelationshipRow;
    episodes: StoryRelationshipEpisodeRow[];
  }>;
  events: StoryEntityTimelineEvent[];
  untimed_events: StoryEntityTimelineEvent[];
  untimed_facts: StoryFactRow[];
  entity_state?: {
    entity_id: string;
    position: StoryPositionRow;
    fields: StoryEntityStateField[];
  };
  coverage: {
    relationship_count: number;
    unplaced_relationship_count: number;
    event_count: number;
    untimed_event_count: number;
    fact_count: number;
    state_field_count?: number;
    truncated: Record<string, boolean>;
  };
}

export type StoryEntityTimelineResult =
  | { kind: 'ok'; timeline: StoryEntityTimelineProjection }
  | NotFound
  | Unauthorized
  | Refused
  | Failure;

export type StoryTimeModelResult =
  | { kind: 'ok'; timeModel: StoryTimeModel }
  | Unauthorized
  | Failure;

export type StoryTimeModelWriteResult =
  | { kind: 'ok'; settings: StoryTimeSettings; commit: { id: string; message: string; created_at: string } }
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export interface StoryAssetRow {
  id: string;
  project_id: string;
  record_type: string;
  record_id: string;
  /** 槽：portrait / scene / illustration / emblem —— 比例由它决定。 */
  role: string;
  /** `POST /upload-media` 回来的相对路径；像素文件不在库里。 */
  media_path: string;
  label: string;
  created_at: string;
  updated_at: string;
}

export type StoryAssetsResult =
  | { kind: 'ok'; assets: StoryAssetRow[]; hasMore: boolean }
  | Unauthorized
  | Failure;
export type StoryAssetWriteResult =
  | { kind: 'ok'; asset: StoryAssetRow }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export async function fetchStoryAssets(
  projectId: string,
  args: { recordType: string; recordId: string; limit?: number; offset?: number },
): Promise<StoryAssetsResult> {
  const result = await send('GET', `${ENDPOINT}/assets?${query(projectId, {
    record_type: args.recordType,
    record_id: args.recordId,
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryAssetRow>(result.payload, 'assets');
  if (page === null) return { kind: 'failed', detail: 'assets 响应缺少列表或 has_more' };
  return { kind: 'ok', assets: page.rows, hasMore: page.hasMore };
}

function assetWriteResult(
  result: { response: Response; payload: unknown } | Failure | Unauthorized,
): StoryAssetWriteResult {
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const asset = result.payload as Partial<StoryAssetRow> | null;
  if (typeof asset?.id !== 'string') return { kind: 'failed', detail: 'asset 响应缺少 id' };
  return { kind: 'ok', asset: asset as StoryAssetRow };
}

/** 把已上传的图片挂到某个槽；同一个槽再挂一次是换图。 */
export async function attachStoryAsset(
  projectId: string,
  args: { recordType: string; recordId: string; role: string; mediaPath: string; label?: string },
): Promise<StoryAssetWriteResult> {
  const result = await send('POST', `${ENDPOINT}/assets?${query(projectId, {})}`, {
    record_type: args.recordType,
    record_id: args.recordId,
    role: args.role,
    media_path: args.mediaPath,
    label: args.label ?? '',
  });
  return assetWriteResult(result);
}

export async function removeStoryAsset(projectId: string, assetId: string): Promise<StoryAssetWriteResult> {
  const result = await send(
    'DELETE',
    `${ENDPOINT}/assets/${encodeURIComponent(assetId)}?${query(projectId, {})}`,
  );
  return assetWriteResult(result);
}

/**
 * 上传一张图片拿回相对路径。挂靠是另一件事（`attachStoryAsset`）：
 * 上传成功而挂靠失败时，文件在，槽还空着 —— 这两步不能塌成一个动作。
 */
export async function uploadStoryMedia(
  projectId: string,
  file: File,
): Promise<{ kind: 'ok'; path: string; mediaType: string } | Refused | Unauthorized | Failure> {
  const form = new FormData();
  form.append('file', file);
  let response: Response;
  try {
    response = await fetch(`/api/upload-media?project_id=${encodeURIComponent(projectId)}`, {
      method: 'POST',
      credentials: 'same-origin',
      body: form,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload = (await response.json().catch(() => null)) as Record<string, unknown> | null;
  if (response.status >= 400) {
    return { kind: 'refused', message: detailOf(payload), code: `http_${response.status}` };
  }
  const path = typeof payload?.path === 'string' ? payload.path : '';
  if (path === '') return { kind: 'failed', detail: 'upload-media 响应缺少 path' };
  return { kind: 'ok', path, mediaType: typeof payload?.type === 'string' ? payload.type : '' };
}

export interface StoryVisibilityGrantRow {
  id: string;
  project_id: string;
  record_type: string;
  record_id: string;
  /** 作者点名的那个视角人物；名单是作者侧数据，名字不进模型输入。 */
  entity_id: string;
  created_at: string;
  updated_at: string;
}

/** 一条披露：谁（读者或某人物）在第几幕被告知。与「事情发生在第几幕」分开存。 */
export interface StoryDisclosureRow {
  id: string;
  project_id: string;
  record_type: string;
  record_id: string;
  /** `reader` 或某个 entity_id。 */
  audience: string;
  position_id: string | null;
  evidence: unknown[];
  metadata: Record<string, unknown>;
  revision_id: string;
  created_at: string;
  updated_at: string;
}

/**
 * 一处范围判定的答复（`GET /story/scope`）。
 *
 * `visibility` 只有关系那一类记录才有这一列，别的类型服务端回空串——空串的意思是
 * “这一类资料没有逐条可见性，按两轴判”，不是“公开”。
 */
export interface StoryRecordScope {
  record_type: string;
  record_id: string;
  viewer_entity_id: string | null;
  purpose: string;
  visibility: string;
  /** 名单上有几个人。模型只拿这个数，拿不到名字。 */
  pov_grant_count: number;
  occurred_at_position_id: string | null;
  disclosed_at_position_id: string | null;
  evidence_state: string;
  degraded: boolean;
  allowed?: boolean;
  reasons?: string[];
  reason?: string;
}

export interface ChapterGoalEvidence {
  quote: string;
  start: number;
  end: number;
  revision_id: string;
}

export interface ChapterGoalResult {
  goal_id: string;
  status: 'completed' | 'unmet' | 'unknown';
  reason: string;
  evidence: ChapterGoalEvidence[];
}

export interface ChapterGoalReport {
  protocol_version: number;
  state: 'valid' | 'unconfigured';
  goal_state: 'configured' | 'unconfigured';
  verification: 'pending_author_review';
  chapter_id: string;
  chapter_revision_id: string;
  body_hash: string;
  goals_fingerprint: string;
  goals: Array<{ id: string; text: string }>;
  results: ChapterGoalResult[];
  freshness: { state: 'fresh' | 'stale'; reason: string };
}

export interface StoryReviewFinding {
  rule_id: string;
  severity: string;
  message: string;
  source?: Record<string, unknown>;
}

export interface LatestNarrativeReviewProjection {
  run: { id: string; status: string; created_at: string; error_code: string | null } | null;
  chapter: { id: string; title: string };
  /** A locator is only returned while the bound chapter revision and goals are current. */
  source_path: string | null;
  /**
   * B11：报告审的是什么。有显式来源时是候选/提纲等，旧记录由服务端归一为 `chapter_body`；
   * 证据的 offset 属于这个来源，所以前端不能一律去开当前 Markdown。
   */
  source_kind?: 'chapter_body' | 'candidate_review' | string | null;
  source_id?: string | null;
  source_hash?: string | null;
  base_revision_id?: string | null;
  goal_report: ChapterGoalReport | null;
  findings: StoryReviewFinding[];
  report_fingerprint: string | null;
}

export type LatestNarrativeReviewResult =
  | { kind: 'ok'; projection: LatestNarrativeReviewProjection }
  | NotFound
  | Refused
  | Unauthorized
  | Failure;

export interface ChapterReviewRevisionRun {
  id: string;
  status: string;
  created_at: string;
  updated_at: string;
  error_code: string | null;
}

export interface ChapterReviewRevisionCandidateSummary {
  id: string;
  title: string;
  status: string;
  created_at: string;
  updated_at: string;
  source_review: {
    run_id: string;
    report_fingerprint: string;
    chapter_revision_id: string;
    body_hash: string;
  };
}

export interface ChapterReviewRevisionState {
  report_run_id: string;
  revision_run: ChapterReviewRevisionRun | null;
  candidate: ChapterReviewRevisionCandidateSummary | null;
}

export interface ChapterReviewRevisionRequest {
  report_fingerprint: string;
  selections: Array<{ key: string; note: string }>;
  author_instruction: string;
  idempotency_key: string;
}

export interface DraftCandidateView {
  id: string;
  title?: string;
  content: string;
  status?: string;
  narrative_run_id?: string;
  chapter_id?: string;
  base_revision_id?: string;
  content_hash?: string;
  original_content_hash?: string;
  has_working_copy?: boolean;
  freshness?: { state?: string; reason?: string };
  source_review?: { chapter_revision_id?: string; body_hash?: string };
  [key: string]: unknown;
}

export interface DraftCandidateWriteReceipt {
  id: string;
  status: string;
  content_hash: string;
  base_revision_id: string;
  updated_at: string;
  has_working_copy: boolean;
  freshness: { state: string; reason: string };
}

export interface DraftCandidateApplyReceipt {
  draft: { id: string; status: string; applied_revision_id: string | null; content_hash: string | null };
  chapter: { id: string; current_revision_id: string; content_hash: string | null; updated_at: string };
}

export type DraftCandidateWriteResult =
  | { kind: 'ok'; receipt: DraftCandidateWriteReceipt }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export type DraftCandidateApplyResult =
  | { kind: 'ok'; receipt: DraftCandidateApplyReceipt }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export type ChapterReviewRevisionStateResult =
  | { kind: 'ok'; state: ChapterReviewRevisionState }
  | NotFound
  | Refused
  | Unauthorized
  | Failure;

export type ChapterReviewRevisionWriteResult =
  | { kind: 'ok'; run: ChapterReviewRevisionRun }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export type NarrativeRunExecutionResult =
  | { kind: 'ok'; run: ChapterReviewRevisionRun & { kind: 'draft'; job_id: string } }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export interface NarrativeRunRecoveryState {
  id: string;
  kind: string;
  status: string;
  updated_at: string;
  error_code: string | null;
}

export type NarrativeRunRetryResult =
  | { kind: 'ok'; run: NarrativeRunRecoveryState }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export type DraftCandidateResult =
  | { kind: 'ok'; candidate: DraftCandidateView }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export interface StoryGraphNode {
  id: string;
  type: 'entity' | 'chapter' | 'thread';
  kind?: string;
  label: string;
  status: string;
  level: number;
  /** 资料节点的别名与简介：图谱搜索要能搜到「示例人物」「灯座夹层」这类词。 */
  aliases?: string[];
  summary?: string;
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
/** POV 读法里被判出范围的记录：只有类型/id/理由，没有名字也没有正文。 */
export interface StoryGraphWithheld {
  record_type: string;
  record_id: string;
  reason?: string;
  graph_kind?: 'node' | 'edge';
}
export interface StoryGraphPage {
  depth: number;
  node_limit: number | null;
  edge_limit: number | null;
  truncated: boolean;
  can_continue: boolean;
  continuation: string | null;
}
export interface StoryGraphProjection {
  project_id: string | null;
  nodes: StoryGraphNode[];
  edges: StoryGraphEdge[];
  scope: {
    purpose?: string;
    viewer_entity_id: string | null;
    at_position_id: string | null;
    reader_position_id: string | null;
    filtered: boolean;
    limited: boolean;
  };
  /**
   * 只有焦点邻域有 page。全量图与 POV 图后端不分页，这里就是 null ——
   * null 说的是“这一读法没有分页”，不是“上限是 100/200”。
   */
  page: StoryGraphPage | null;
  /** POV 读法的不透明排除清单；为空不代表“已核过”，只能说明这一次没有排除项。 */
  withheld: StoryGraphWithheld[];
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
  content?: string;
  content_available?: boolean;
  created_at: string;
  updated_at: string;
}

export interface StoryChapterActivityDay {
  date: string;
  revision_count: number;
  chapter_count: number;
  first_activity_chapter_count: number;
}

export interface StoryChapterActivity {
  days: StoryChapterActivityDay[];
  total: { revision_count: number; chapter_count: number };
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

export type EntityCreationMode = 'entity' | 'specialized' | 'legacy_alias' | 'legacy';

export interface EntityTypeOption {
  id: string;
  label: string;
  creation_mode: EntityCreationMode;
  canonical_kind: string | null;
}

export type EntityTypesResult = { kind: 'ok'; types: EntityTypeOption[] } | Unauthorized | Failure;
export type EntitiesResult =
  | { kind: 'ok'; entities: StoryEntityRow[]; options: StoryEntityOption[]; hasMore?: boolean }
  | Unauthorized
  | Failure;
export type EntityResult = { kind: 'ok'; entity: StoryEntityRow } | NotFound | Unauthorized | Failure;
export type RelationshipResult = { kind: 'ok'; relationship: StoryRelationshipRow } | NotFound | Unauthorized | Failure;
export type RelationshipsResult = { kind: 'ok'; relationships: StoryRelationshipRow[]; hasMore?: boolean } | Unauthorized | Failure;
export type CognitionsResult = { kind: 'ok'; cognitions: StoryCognitionRow[]; hasMore: boolean } | Unauthorized | Failure;
export type RelationshipEpisodesResult = { kind: 'ok'; episodes: StoryRelationshipEpisodeRow[]; hasMore?: boolean } | NotFound | Unauthorized | Failure;
export type StoryPositionsResult = { kind: 'ok'; positions: StoryPositionRow[]; hasMore?: boolean } | Unauthorized | Failure;
export type StoryGraphResult = { kind: 'ok'; graph: StoryGraphProjection } | Refused | NotFound | Unauthorized | Failure;
export type StoryEventsResult = { kind: 'ok'; events: StoryEventRow[]; hasMore?: boolean } | Unauthorized | Failure;
export type StoryEventResult = { kind: 'ok'; event: StoryEventRow } | NotFound | Unauthorized | Failure;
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
export type ThreadNodesResult = { kind: 'ok'; nodes: StoryThreadNodeRow[]; hasMore?: boolean } | NotFound | Unauthorized | Failure;
export type ThreadNodeWriteResult =
  | { kind: 'ok'; row: StoryThreadNodeRow; storyCommit: StoryCommitSummary }
  | Refused
  | NotFound
  | Unauthorized
  | Failure
  | UnknownOutcome;
export type ChaptersResult = { kind: 'ok'; chapters: StoryChapterRow[] } | Unauthorized | Failure;
export type ChapterActivityResult = { kind: 'ok'; activity: StoryChapterActivity } | Unauthorized | Failure;
export type FactsResult = { kind: 'ok'; facts: StoryFactRow[]; hasMore?: boolean } | Unauthorized | Failure;
export type ThreadsResult = { kind: 'ok'; threads: StoryThreadRow[]; hasMore?: boolean } | Unauthorized | Failure;
export type ThreadResult = { kind: 'ok'; thread: StoryThreadRow } | NotFound | Unauthorized | Failure;
export type WriteResult<T> = { kind: 'ok'; row: T; sync: StoryDocumentSync | null } | Refused | NotFound | Unauthorized | Failure | UnknownOutcome;
export type EntityWriteResult = WriteResult<StoryEntityRow> | UnknownOutcome;
export interface StoryEntityDeleteReceipt {
  record_type: 'entity';
  record_id: string;
  deleted: true;
  document_sync: {
    changed: boolean;
    removed_blocks: number;
    results: unknown[];
  };
  cascaded: {
    relationships: number;
    facts: number;
    detached_threads: number;
  };
}
export type EntityDeleteResult =
  | { kind: 'ok'; receipt: StoryEntityDeleteReceipt }
  | Refused
  | NotFound
  | Unauthorized
  | Failure
  | UnknownOutcome;
export type RelationshipWriteResult = WriteResult<StoryRelationshipRow> | UnknownOutcome;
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

function refusalCodeOf(payload: unknown): string | undefined {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (!detail || typeof detail !== 'object') return undefined;
  const code = (detail as { code?: unknown }).code;
  return typeof code === 'string' ? code : undefined;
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

function pageRowsOf<T>(payload: unknown, field: string): { rows: T[]; hasMore: boolean } | null {
  const rows = rowsOf<T>(payload, field);
  const hasMore = (payload as { has_more?: unknown } | null)?.has_more;
  return rows === null || typeof hasMore !== 'boolean' ? null : { rows, hasMore };
}

function isObjectRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isChapterGoalReport(value: unknown): value is ChapterGoalReport {
  if (!isObjectRecord(value)) return false;
  if (
    !['valid', 'unconfigured'].includes(String(value.state)) ||
    !['configured', 'unconfigured'].includes(String(value.goal_state)) ||
    value.verification !== 'pending_author_review' ||
    !['fresh', 'stale'].includes(String((value.freshness as Record<string, unknown> | null)?.state)) ||
    typeof (value.freshness as Record<string, unknown> | null)?.reason !== 'string' ||
    typeof value.chapter_id !== 'string' ||
    typeof value.chapter_revision_id !== 'string' ||
    typeof value.body_hash !== 'string' ||
    typeof value.goals_fingerprint !== 'string' ||
    !Array.isArray(value.goals) ||
    !Array.isArray(value.results)
  ) return false;
  const goalsValid = value.goals.every((goal) =>
    isObjectRecord(goal) && typeof goal.id === 'string' && typeof goal.text === 'string');
  const resultsValid = value.results.every((result) => {
    if (
      !isObjectRecord(result) ||
      typeof result.goal_id !== 'string' ||
      !['completed', 'unmet', 'unknown'].includes(String(result.status)) ||
      typeof result.reason !== 'string' ||
      !Array.isArray(result.evidence)
    ) return false;
    return result.evidence.every((evidence) =>
      isObjectRecord(evidence) &&
      typeof evidence.quote === 'string' &&
      Number.isInteger(evidence.start) &&
      Number.isInteger(evidence.end) &&
      Number(evidence.start) >= 0 &&
      Number(evidence.end) > Number(evidence.start) &&
      typeof evidence.revision_id === 'string');
  });
  return goalsValid && resultsValid;
}

function isLatestNarrativeReviewProjection(value: unknown): value is LatestNarrativeReviewProjection {
  if (!isObjectRecord(value) || !isObjectRecord(value.chapter)) return false;
  if (typeof value.chapter.id !== 'string' || typeof value.chapter.title !== 'string') return false;
  if (value.run !== null && (
    !isObjectRecord(value.run) ||
    typeof value.run.id !== 'string' ||
    typeof value.run.status !== 'string' ||
    typeof value.run.created_at !== 'string' ||
    !(value.run.error_code === null || typeof value.run.error_code === 'string')
  )) return false;
  if (!(value.source_path === null || typeof value.source_path === 'string')) return false;
  if (!(value.goal_report === null || isChapterGoalReport(value.goal_report))) return false;
  if (!Array.isArray(value.findings) || !value.findings.every((finding) =>
    isObjectRecord(finding) &&
    typeof finding.rule_id === 'string' &&
    typeof finding.severity === 'string' &&
    typeof finding.message === 'string' &&
    (finding.source === undefined || isObjectRecord(finding.source)))) return false;
  if (!(value.report_fingerprint === null || typeof value.report_fingerprint === 'string')) return false;
  if (value.goal_report && value.goal_report.chapter_id !== value.chapter.id) return false;
  if (value.goal_report?.freshness.state !== 'fresh' && value.source_path !== null) return false;
  return true;
}

/** Read the bounded author-facing projection; raw job results remain server-owned. */
export async function fetchLatestNarrativeReviewReport(
  projectId: string,
  chapterId: string,
): Promise<LatestNarrativeReviewResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/narrative-runs/latest-review?${query(projectId, { chapter_id: chapterId })}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  if (!isLatestNarrativeReviewProjection(result.payload)) {
    return { kind: 'failed', detail: 'latest narrative review report response is malformed' };
  }
  return { kind: 'ok', projection: result.payload };
}

function isChapterReviewRevisionState(value: unknown): value is ChapterReviewRevisionState {
  if (!isObjectRecord(value) || typeof value.report_run_id !== 'string') return false;
  if (value.revision_run !== null && (
    !isObjectRecord(value.revision_run) ||
    typeof value.revision_run.id !== 'string' ||
    typeof value.revision_run.status !== 'string' ||
    typeof value.revision_run.created_at !== 'string' ||
    typeof value.revision_run.updated_at !== 'string' ||
    !(value.revision_run.error_code === null || typeof value.revision_run.error_code === 'string')
  )) return false;
  if (value.candidate !== null && (
    !isObjectRecord(value.candidate) ||
    typeof value.candidate.id !== 'string' ||
    typeof value.candidate.title !== 'string' ||
    typeof value.candidate.status !== 'string' ||
    typeof value.candidate.created_at !== 'string' ||
    typeof value.candidate.updated_at !== 'string' ||
    !isObjectRecord(value.candidate.source_review) ||
    typeof value.candidate.source_review.run_id !== 'string' ||
    typeof value.candidate.source_review.report_fingerprint !== 'string' ||
    typeof value.candidate.source_review.chapter_revision_id !== 'string' ||
    typeof value.candidate.source_review.body_hash !== 'string'
  )) return false;
  return true;
}

/** Recover a confirmed revision and candidate without exposing generated body text. */
export async function fetchChapterReviewRevisionState(
  projectId: string,
  reviewRunId: string,
): Promise<ChapterReviewRevisionStateResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(reviewRunId)}/revision?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  if (!isChapterReviewRevisionState(result.payload) || result.payload.report_run_id !== reviewRunId) {
    return { kind: 'failed', detail: 'review revision state response is malformed' };
  }
  return { kind: 'ok', state: result.payload };
}

/** Author-confirm the exact review selection; transport/5xx outcomes keep the key for reconciliation. */
export async function confirmChapterReviewRevision(
  projectId: string,
  reviewRunId: string,
  request: ChapterReviewRevisionRequest,
): Promise<ChapterReviewRevisionWriteResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(reviewRunId)}/revise?${query(projectId, {})}`,
    request,
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Record<string, unknown> | null;
  if (
    !payload || typeof payload.id !== 'string' ||
    typeof payload.status !== 'string' ||
    typeof payload.created_at !== 'string' || typeof payload.updated_at !== 'string' ||
    !(payload.error_code === null || typeof payload.error_code === 'string')
  ) return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return {
    kind: 'ok',
    run: {
      id: payload.id,
      status: payload.status,
      created_at: payload.created_at,
      updated_at: payload.updated_at,
      error_code: payload.error_code,
    },
  };
}

/** Run a confirmed durable narrative job through the server's worker boundary. */
export async function runNarrativeRun(
  projectId: string,
  runId: string,
): Promise<NarrativeRunExecutionResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}/run?${query(projectId, {})}`,
    {},
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Record<string, unknown> | null;
  if (
    !payload || typeof payload.id !== 'string' || payload.kind !== 'draft' ||
    typeof payload.status !== 'string' || typeof payload.job_id !== 'string' ||
    typeof payload.created_at !== 'string' || typeof payload.updated_at !== 'string'
  ) return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  const error = payload.error;
  const errorCode = isObjectRecord(error) && typeof error.code === 'string' ? error.code : null;
  return {
    kind: 'ok',
    run: {
      id: payload.id,
      kind: 'draft',
      status: payload.status,
      job_id: payload.job_id,
      created_at: payload.created_at,
      updated_at: payload.updated_at,
      error_code: errorCode,
    },
  };
}

function narrativeRunRecoveryState(payload: unknown): NarrativeRunRecoveryState | null {
  if (!isObjectRecord(payload)) return null;
  if (
    typeof payload.id !== 'string' || typeof payload.kind !== 'string' ||
    typeof payload.status !== 'string' || typeof payload.updated_at !== 'string'
  ) return null;
  const error = isObjectRecord(payload.error) ? payload.error : null;
  const errorCode = typeof error?.code === 'string'
    ? error.code
    : typeof payload.error_code === 'string'
      ? payload.error_code
      : null;
  return {
    id: payload.id,
    kind: payload.kind,
    status: payload.status,
    updated_at: payload.updated_at,
    error_code: errorCode,
  };
}

async function readNarrativeRunRecoveryState(
  projectId: string,
  runId: string,
): Promise<{ kind: 'ok'; run: NarrativeRunRecoveryState } | NotFound | Refused | Unauthorized | Failure> {
  const result = await send(
    'GET',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const run = narrativeRunRecoveryState(result.payload);
  return run ? { kind: 'ok', run } : { kind: 'failed', detail: 'malformed_narrative_run' };
}

/**
 * Retry one failed run and execute its queued job. Ambiguous writes are reconciled by reading the
 * same run once; an unreadable outcome never causes another retry submission.
 */
export async function retryAndRunNarrativeRun(
  projectId: string,
  runId: string,
  idempotencyKey: string,
): Promise<NarrativeRunRetryResult> {
  const retried = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}/retry?${query(projectId, {})}`,
    { idempotency_key: idempotencyKey },
  );
  const retryUnknown = unknownWriteOutcome(retried);
  if (retryUnknown) {
    const observed = await readNarrativeRunRecoveryState(projectId, runId);
    if (observed.kind !== 'ok') return retryUnknown;
    if (observed.run.status === 'succeeded') return observed;
    if (observed.run.status !== 'queued') {
      return { kind: 'unknown-outcome', detail: `retry_response_lost_status_${observed.run.status}` };
    }
  } else if (isTransport(retried)) {
    return retried;
  } else {
    if (retried.response.status === 404) return { kind: 'not-found' };
    const refusal = refused(retried, [400, 409, 413]);
    if (refusal) return refusal;
    if (!retried.response.ok) return { kind: 'failed', detail: `http_${retried.response.status}` };
    const queuedRun = narrativeRunRecoveryState(retried.payload);
    if (!queuedRun) {
      const observed = await readNarrativeRunRecoveryState(projectId, runId);
      if (observed.kind === 'ok' && observed.run.status === 'succeeded') return observed;
      if (observed.kind !== 'ok' || observed.run.status !== 'queued') {
        return { kind: 'unknown-outcome', detail: 'malformed_retry_response' };
      }
    } else if (queuedRun.status !== 'queued') {
      return { kind: 'ok', run: queuedRun };
    }
  }

  const executed = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}/run?${query(projectId, {})}`,
    {},
  );
  const executeUnknown = unknownWriteOutcome(executed);
  if (executeUnknown) {
    const observed = await readNarrativeRunRecoveryState(projectId, runId);
    if (observed.kind === 'ok' && ['succeeded', 'failed', 'stale', 'canceled'].includes(observed.run.status)) {
      return observed;
    }
    return executeUnknown;
  }
  if (isTransport(executed)) return executed;
  if (executed.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(executed, [400, 409, 413]);
  if (refusal) return refusal;
  if (!executed.response.ok) return { kind: 'failed', detail: `http_${executed.response.status}` };
  const run = narrativeRunRecoveryState(executed.payload);
  if (run) return { kind: 'ok', run };
  const observed = await readNarrativeRunRecoveryState(projectId, runId);
  if (observed.kind === 'ok' && ['succeeded', 'failed', 'stale', 'canceled'].includes(observed.run.status)) {
    return observed;
  }
  return { kind: 'unknown-outcome', detail: 'malformed_run_response' };
}

/** Stage only the server-generated run output as an author-reviewable draft candidate. */
export async function stageNarrativeDraftCandidate(
  projectId: string,
  runId: string,
): Promise<DraftCandidateResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/narrative-runs/${encodeURIComponent(runId)}/stage-draft?${query(projectId, {})}`,
    {},
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as DraftCandidateView | null;
  if (!payload || typeof payload.id !== 'string') return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', candidate: payload };
}

/** Read the full author-visible candidate only when the author opens it. */
export async function fetchDraftCandidate(
  projectId: string,
  candidateId: string,
): Promise<DraftCandidateResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/draft-candidates/${encodeURIComponent(candidateId)}?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as DraftCandidateView | null;
  if (!payload || typeof payload.id !== 'string' || typeof payload.content !== 'string') {
    return { kind: 'failed', detail: 'draft candidate response is malformed' };
  }
  return { kind: 'ok', candidate: payload };
}

export type ChapterCreateResult =
  | { kind: 'ok'; chapter: StoryChapterRow }
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

/**
 * 新建章节（B07）：复用服务端既有的章创建路径（ChapterDocumentAdapter/DocumentService），
 * 并带稳定 operation_id。结果未知时只能去只读核对那个 operation，不得再 POST 一章。
 */
export async function createStoryChapter(
  projectId: string,
  args: { title: string; note_path: string; operation_id: string; status?: string; content?: string },
): Promise<ChapterCreateResult> {
  const result = await send('POST', `${ENDPOINT}/chapters?${query(projectId, {})}`, {
    status: 'planned',
    ...args,
    content: args.content ?? '',
  });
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

export async function saveDraftCandidate(
  projectId: string,
  candidateId: string,
  args: { content: string; expected_content_hash: string; expected_revision_id: string },
): Promise<DraftCandidateWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/draft-candidates/${encodeURIComponent(candidateId)}?${query(projectId, {})}`,
    args,
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const receipt = result.payload as DraftCandidateWriteReceipt | null;
  if (
    !receipt
    || typeof receipt.id !== 'string'
    || typeof receipt.content_hash !== 'string'
    || typeof receipt.base_revision_id !== 'string'
    || typeof receipt.updated_at !== 'string'
    || typeof receipt.has_working_copy !== 'boolean'
  ) return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', receipt };
}

export async function applyDraftCandidate(
  projectId: string,
  candidateId: string,
  args: { expected_revision_id: string; expected_candidate_hash: string },
): Promise<DraftCandidateApplyResult> {
  const result = await send(
    'POST',
    `${ENDPOINT}/draft-candidates/${encodeURIComponent(candidateId)}/apply?${query(projectId, {})}`,
    args,
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409, 413]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const receipt = result.payload as DraftCandidateApplyReceipt | null;
  if (
    !receipt
    || typeof receipt.draft?.id !== 'string'
    || typeof receipt.draft.status !== 'string'
    || typeof receipt.chapter?.id !== 'string'
    || typeof receipt.chapter.current_revision_id !== 'string'
  ) return { kind: 'unknown-outcome', detail: 'malformed_success_response' };
  return { kind: 'ok', receipt };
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

  const result = await send('GET', `${ENDPOINT}/chapters?${query(projectId, { status })}`);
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

export type StoryVisibilityGrantsResult =
  | { kind: 'ok'; grants: StoryVisibilityGrantRow[]; hasMore: boolean }
  | Unauthorized
  | Failure;
export type StoryDisclosuresResult =
  | { kind: 'ok'; disclosures: StoryDisclosureRow[]; hasMore: boolean }
  | Unauthorized
  | Failure;
export type StoryRecordScopeResult = { kind: 'ok'; scope: StoryRecordScope } | NotFound | Unauthorized | Failure;

export async function fetchStoryVisibilityGrants(
  projectId: string,
  args: { recordType: string; recordId: string; limit?: number; offset?: number },
): Promise<StoryVisibilityGrantsResult> {
  const result = await send('GET', `${ENDPOINT}/visibility-grants?${query(projectId, {
    record_type: args.recordType,
    record_id: args.recordId,
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryVisibilityGrantRow>(result.payload, 'grants');
  if (page === null) return { kind: 'failed', detail: 'visibility-grants 响应缺少列表或 has_more' };
  return { kind: 'ok', grants: page.rows, hasMore: page.hasMore };
}

export async function fetchStoryDisclosures(
  projectId: string,
  args: { recordType: string; recordId: string; limit?: number; offset?: number },
): Promise<StoryDisclosuresResult> {
  const result = await send('GET', `${ENDPOINT}/disclosures?${query(projectId, {
    record_type: args.recordType,
    record_id: args.recordId,
    limit: args.limit ?? 50,
    offset: args.offset ?? 0,
  })}`);
  if (isTransport(result)) return result;
  const page = pageRowsOf<StoryDisclosureRow>(result.payload, 'disclosures');
  if (page === null) return { kind: 'failed', detail: 'disclosures 响应缺少列表或 has_more' };
  return { kind: 'ok', disclosures: page.rows, hasMore: page.hasMore };
}

function worldRuleOwnerFromPayload(payload: unknown): StoryWorldRuleOwner | null {
  if (!payload || typeof payload !== 'object') return null;
  const owner = payload as Partial<StoryWorldRuleOwner>;
  if (
    typeof owner.rule_id !== 'string' ||
    (owner.owner_world_id !== null && typeof owner.owner_world_id !== 'string') ||
    typeof owner.revision_id !== 'string'
  ) return null;
  if (owner.owner_world !== null && (
    typeof owner.owner_world !== 'object' || typeof owner.owner_world.id !== 'string' ||
    owner.owner_world.kind !== 'world' || typeof owner.owner_world.name !== 'string'
  )) return null;
  return owner as StoryWorldRuleOwner;
}

export async function fetchWorldRuleOwner(
  projectId: string,
  ruleId: string,
): Promise<StoryWorldRuleOwnerResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(ruleId)}/world-owner?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const owner = worldRuleOwnerFromPayload(result.payload);
  return owner ? { kind: 'ok', owner } : { kind: 'failed', detail: 'world-owner 响应格式无效' };
}

export async function patchWorldRuleOwner(
  projectId: string,
  ruleId: string,
  ownerWorldId: string | null,
  expectedRevisionId: string,
): Promise<StoryWorldRuleOwnerWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/entities/${encodeURIComponent(ruleId)}/world-owner?${query(projectId, {})}`,
    { owner_world_id: ownerWorldId, expected_revision_id: expectedRevisionId },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const owner = worldRuleOwnerFromPayload(result.payload);
  return owner ? { kind: 'ok', owner } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}

function characterProfileFromPayload(payload: unknown): StoryCharacterProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const profile = payload as Partial<StoryCharacterProfile>;
  if (
    typeof profile.entity_id !== 'string' ||
    typeof profile.revision_id !== 'string' ||
    !profile.profile || typeof profile.profile !== 'object' || Array.isArray(profile.profile)
  ) return null;
  const keys: CharacterProfileField[] = ['gender', 'appearance', 'personality', 'preferences', 'goals', 'background'];
  for (const key of Object.keys(profile.profile)) {
    if (!keys.includes(key as CharacterProfileField) || typeof profile.profile[key as CharacterProfileField] !== 'string') return null;
  }
  return profile as StoryCharacterProfile;
}

export async function fetchCharacterProfile(
  projectId: string,
  entityId: string,
): Promise<StoryCharacterProfileResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/profile?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const profile = characterProfileFromPayload(result.payload);
  return profile ? { kind: 'ok', profile } : { kind: 'failed', detail: '人物档案响应格式无效' };
}

export async function patchCharacterProfile(
  projectId: string,
  entityId: string,
  profile: StoryCharacterProfileData,
  expectedRevisionId: string,
): Promise<StoryCharacterProfileWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/profile?${query(projectId, {})}`,
    { profile, expected_revision_id: expectedRevisionId },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const saved = characterProfileFromPayload(result.payload);
  return saved ? { kind: 'ok', profile: saved } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}

function worldRuleProfileFromPayload(payload: unknown): StoryWorldRuleProfile | null {
  if (!payload || typeof payload !== 'object') return null;
  const profile = payload as Partial<StoryWorldRuleProfile>;
  if (
    typeof profile.entity_id !== 'string' ||
    typeof profile.revision_id !== 'string' ||
    !profile.profile || typeof profile.profile !== 'object' || Array.isArray(profile.profile)
  ) return null;
  const keys: WorldRuleProfileField[] = ['scope', 'conditions', 'effect', 'limits_exceptions'];
  for (const key of Object.keys(profile.profile)) {
    if (!keys.includes(key as WorldRuleProfileField) || typeof profile.profile[key as WorldRuleProfileField] !== 'string') return null;
  }
  return profile as StoryWorldRuleProfile;
}

export async function fetchWorldRuleProfile(
  projectId: string,
  entityId: string,
): Promise<StoryWorldRuleProfileResult> {
  const result = await send(
    'GET',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/world-rule-profile?${query(projectId, {})}`,
  );
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const profile = worldRuleProfileFromPayload(result.payload);
  return profile ? { kind: 'ok', profile } : { kind: 'failed', detail: '世界规则设定响应格式无效' };
}

export async function patchWorldRuleProfile(
  projectId: string,
  entityId: string,
  profile: StoryWorldRuleProfileData,
  expectedRevisionId: string,
): Promise<StoryWorldRuleProfileWriteResult> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/entities/${encodeURIComponent(entityId)}/world-rule-profile?${query(projectId, {})}`,
    { profile, expected_revision_id: expectedRevisionId },
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) {
    const code = refusalCodeOf(result.payload);
    return code ? { ...refusal, code } : refusal;
  }
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const saved = worldRuleProfileFromPayload(result.payload);
  return saved ? { kind: 'ok', profile: saved } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}

export async function createStoryDisclosure(
  projectId: string,
  args: Pick<StoryDisclosureRow, 'record_type' | 'record_id' | 'audience' | 'position_id'>,
): Promise<WriteResult<StoryDisclosureRow>> {
  const result = await send('POST', `${ENDPOINT}/disclosures?${query(projectId, {})}`, args);
  return rowResult<StoryDisclosureRow>(result, '披露');
}

export async function patchStoryDisclosure(
  projectId: string,
  disclosureId: string,
  patch: Partial<Pick<StoryDisclosureRow, 'record_type' | 'record_id' | 'audience' | 'position_id'>>,
  expectedRevisionId: string,
  expectedUpdatedAt: string,
): Promise<WriteResult<StoryDisclosureRow>> {
  const result = await send(
    'PATCH',
    `${ENDPOINT}/disclosures/${encodeURIComponent(disclosureId)}?${query(projectId, {})}`,
    { ...patch, expected_revision_id: expectedRevisionId, expected_updated_at: expectedUpdatedAt },
  );
  return rowResult<StoryDisclosureRow>(result, '披露');
}

export type StoryGrantWriteResult =
  | { kind: 'ok'; grant: StoryVisibilityGrantRow }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

/** 名单是作者侧数据，只有作者改得动：给这条资料点名一个人。 */
export async function addStoryVisibilityGrant(
  projectId: string,
  args: { recordType: string; recordId: string; entityId: string },
): Promise<StoryGrantWriteResult> {
  const result = await send('POST', `${ENDPOINT}/visibility-grants?${query(projectId, {})}`, {
    record_type: args.recordType,
    record_id: args.recordId,
    entity_id: args.entityId,
  });
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const grant = result.payload as Partial<StoryVisibilityGrantRow> | null;
  if (typeof grant?.id !== 'string') return { kind: 'failed', detail: 'visibility-grants 响应缺少 id' };
  return { kind: 'ok', grant: grant as StoryVisibilityGrantRow };
}

/** 撤名是"作者改了主意"：找不到那一条要报出来，不能静默当成功。 */
export async function removeStoryVisibilityGrant(
  projectId: string,
  grantId: string,
): Promise<StoryGrantWriteResult> {
  const result = await send(
    'DELETE',
    `${ENDPOINT}/visibility-grants/${encodeURIComponent(grantId)}?${query(projectId, {})}`,
  );
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const grant = result.payload as Partial<StoryVisibilityGrantRow> | null;
  if (typeof grant?.id !== 'string') return { kind: 'failed', detail: 'visibility-grants 响应缺少 id' };
  return { kind: 'ok', grant: grant as StoryVisibilityGrantRow };
}

/** 一处范围判定；详情卡只读它，不在前端另写一套可见性判断。 */
export async function fetchStoryRecordScope(
  projectId: string,
  args: { recordType: string; recordId: string },
): Promise<StoryRecordScopeResult> {
  const result = await send('GET', `${ENDPOINT}/scope?${query(projectId, {
    record_type: args.recordType,
    record_id: args.recordId,
  })}`);
  if (isTransport(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = result.payload as Partial<StoryRecordScope> | null;
  if (typeof payload?.record_id !== 'string') return { kind: 'failed', detail: 'scope 响应缺少 record_id' };
  return {
    kind: 'ok',
    scope: {
      ...(payload as StoryRecordScope),
      visibility: typeof payload.visibility === 'string' ? payload.visibility : '',
      pov_grant_count: typeof payload.pov_grant_count === 'number' ? payload.pov_grant_count : 0,
      evidence_state: typeof payload.evidence_state === 'string' ? payload.evidence_state : '',
      degraded: payload.degraded === true,
    },
  };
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
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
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

/**
 * 时间线（2026-11-24 创作者缺失功能 4）。
 *
 * 只读视图：`story_positions` 与 `story_events` 的数据早就在，此前没有视图。
 */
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

/**
 * 角色出场统计（2026-11-24 创作者缺失功能 5）。
 *
 * `entities` 表没有 chapter 列，出场只能经三条来源推断。每条带 `via` 标注来源 ——
 * 「关系推断的出场」与「认知登记的出场」证据强度不同，界面文案要说「按已登记的证据」。
 */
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

/* ── 本章字数目标（2026-12-13） ───────────────────────────────────────── */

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
