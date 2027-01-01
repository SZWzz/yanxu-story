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
export interface CharacterVoice {
  speech_traits?: string;
  catchphrases?: string[];
  taboo_phrases?: string[];
  dialogue_example?: string;
}
export type StoryCharacterProfileData = Partial<Record<CharacterProfileField, string>> & CharacterVoice;
export interface StoryCharacterProfile {
  voice_available?: boolean;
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

export interface StoryRecordScope {
  record_type: string;
  record_id: string;
  viewer_entity_id: string | null;
  purpose: string;
  visibility: string;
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
  source_path: string | null;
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
  page: StoryGraphPage | null;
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
  payoff_min_chapter?: number | null;
  payoff_max_chapter?: number | null;
  payoff_priority?: 'high' | 'normal' | 'low' | string;
  thread_kind?: string;
  revision_id: string;
  source_stamp: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export type ThreadPayoffUrgency = 'overdue' | 'approaching' | 'on_track' | 'settled' | 'unscheduled';

export interface StoryThreadPayoffItem {
  thread_id: string;
  title: string;
  status: string;
  thread_kind: string;
  payoff_priority: string;
  payoff_min_chapter: number | null;
  payoff_max_chapter: number | null;
  urgency_status: ThreadPayoffUrgency;
  overdue_by: number;
  payoff_nodes_occurred: number;
  payoff_nodes_planned: number;
  node_count: number;
}

export interface StoryThreadPayoffStatus {
  project_id: string;
  chapter_id: string | null;
  current_chapter_order: number;
  overdue_count: number;
  approaching_count: number;
  on_track_count: number;
  settled_count: number;
  unscheduled_count: number;
  items: StoryThreadPayoffItem[];
}

export interface StoryEntityResourceItem {
  resource_id: string;
  name: string;
  category: string;
  category_label: string;
  unit: string;
  value_after: string;
  quantity_after: number | null;
  status_badge: string;
  status_label: string;
  latest_chapter_id: string | null;
  latest_chapter_title: string;
  latest_evidence_paragraph: number | null;
  latest_note: string;
}

export interface StoryEntityResourcePendingAction {
  name: string;
  category: string;
  value_after: string;
  status_badge: string;
  evidence_paragraph: number | null;
  note: string;
  chapter_id: string | null;
}

export interface StoryEntityResourcePendingProposal {
  proposal_id: string;
  created_at: string;
  actions: StoryEntityResourcePendingAction[];
}

export interface StoryEntityResourcesResponse {
  project_id: string;
  entity_id: string;
  up_to_chapter_id: string | null;
  cutoff_chapter_order: number | null;
  items: StoryEntityResourceItem[];
  pending_proposals: StoryEntityResourcePendingProposal[];
}

export type StoryEntityResourcesResult =
  | { kind: 'ok'; ledger: StoryEntityResourcesResponse }
  | Unauthorized
  | Failure;

export type StoryEntityResourceDeltaWriteResult =
  | { kind: 'ok'; delta: Record<string, unknown>; storyCommit: StoryCommitSummary }
  | NotFound
  | Refused
  | Unauthorized
  | Failure
  | UnknownOutcome;

export interface StoryCommitSummary {
  id: string;
  project_id: string;
  message: string;
  author: string;
  parent_id: string | null;
  created_at: string;
}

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
export type ThreadPayoffStatusResult = { kind: 'ok'; status: StoryThreadPayoffStatus } | Unauthorized | Failure;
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
