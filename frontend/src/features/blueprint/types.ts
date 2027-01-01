/**
 * 蓝图 DTO（与后端 §1.3 返回形状一一对应）。
 *
 * 这些类型**不是**前端自己的模型：内容、hash、adopted 指针和 target_ref 都由服务端给出。
 * 浏览器不计算采用 hash、不猜当前版本，也不把「工作副本」当「采用版本」。
 */

export type BlueprintAlignment = 'empty' | 'adopted' | 'external-change' | 'legacy';

export interface BlueprintReference {
  kind: 'entity' | 'thread';
  id: string;
}

export interface BlueprintGoal {
  id: string;
  text: string;
}

export interface BlueprintBeat {
  id: string;
  text: string;
}

export interface BlueprintThreadPlan {
  thread_id: string;
  note: string;
}

export interface BlueprintStyleContrastPair {
  ai_pattern: string;
  preferred: string;
  note?: string;
}

export interface BlueprintStyleProfile {
  pov_distance?: 'unspecified' | 'close_third' | 'first_person' | 'omniscient' | string;
  sentence_rhythm?: 'unspecified' | 'action_short' | 'balanced' | 'atmospheric_long' | 'dialogue_driven' | string;
  default_scene_type?: 'auto' | 'confrontation' | 'action' | 'daily' | 'investigation' | 'general' | string;
  anti_ai_strictness?: 'strict' | 'standard' | 'off' | string;
  dialogue_ratio_hint?: string;
  custom_banned_phrases?: string[];
  voice_exemplars?: string[];
  contrast_pairs?: BlueprintStyleContrastPair[];
}

export interface BlueprintStylePreviewResult {
  voice_card_count?: number;
  compiled_text: string;
  scene_type: string;
  scene_label: string;
  estimated_tokens: number;
  active_banned_phrases: string[];
  forbidden_proper_nouns: string[];
  rule_subset_labels: string[];
  contrast_pairs?: BlueprintStyleContrastPair[];
  exemplar_count?: number;
}

export interface BlueprintReferenceIsolation {
  source_analysis_path: string;
  template_name: string;
  forbidden_proper_nouns: string[];
  local_replacement_hints: Record<string, string>;
}

export interface BlueprintAnalysisImportResult {
  source_analysis_path: string;
  template_name: string;
  suggested_structure: string;
  reference_isolation: BlueprintReferenceIsolation;
}

export interface BlueprintCharacterVoiceCard {
  entity_id: string;
  speech_traits: string;
  catchphrases: string[];
  taboo_phrases: string[];
}

export interface BookBlueprintContent {
  kind: 'book';
  premise: string;
  themes: string;
  synopsis: string;
  structure: string;
  style_requirements: string;
  style_profile?: BlueprintStyleProfile;
  character_voice_cards?: BlueprintCharacterVoiceCard[];
  reference_isolation?: BlueprintReferenceIsolation;
  author_notes: string;
  references: BlueprintReference[];
  thread_plans: BlueprintThreadPlan[];
  chapter_notes: { chapter_id: string; note: string }[];
}

export interface BlueprintSceneBeat {
  id: string;
  title: string;
  /** Known kinds use localized labels. Authors may also leave a scene untyped or name it. */
  beat_kind: string;
  action?: string;
  outcome?: string;
  emotion?: string;
  active_entity_id?: string | null;
  subtext: string;
  thread_node_id?: string | null;
  hook_label?: string;
}

export interface ChapterCognitionGapHint {
  entity_id: string;
  entity_name: string;
  stance: 'knows' | 'believes' | 'misbelieves' | 'doubts' | 'unaware' | string;
  stance_label: string;
  content: string;
}

export interface ChapterCognitionGapItem {
  record_type: string;
  record_id: string;
  record_label: string;
  has_gap: boolean;
  reader_disclosed: boolean;
  hints: ChapterCognitionGapHint[];
}

export interface ChapterCognitionGapsResponse {
  project_id: string;
  chapter_id: string | null;
  onstage_entity_ids: string[];
  gap_count: number;
  items: ChapterCognitionGapItem[];
  prompt_block: string;
}

export type BlueprintContinuityTransitionMode =
  | 'direct'
  | 'time_skip'
  | 'pov_shift'
  | 'flashback'
  | 'parallel';

export interface BlueprintContinuityEntryState {
  time_anchor?: string;
  location?: string;
  pov_knowledge?: string[];
  open_threads?: string[];
  emotional_state?: string;
}

export interface BlueprintContinuityExitState extends BlueprintContinuityEntryState {
  hook?: string;
}

export interface BlueprintContinuityInheritsFrom {
  chapter_id?: string | null;
  blueprint_revision_id?: string | null;
  settlement_id?: string | null;
}

export interface BlueprintContinuity {
  entry_state?: BlueprintContinuityEntryState;
  exit_state?: BlueprintContinuityExitState;
  inherits_from?: BlueprintContinuityInheritsFrom;
  transition_mode?: BlueprintContinuityTransitionMode | string;
  transition_note?: string;
}

export interface BlueprintPredecessorHandoff {
  available: boolean;
  source_kind:
    | 'none'
    | 'blueprint_empty'
    | 'blueprint_exit'
    | 'auto_settled'
    | 'author_edited'
    | 'auto_settlement'
    | 'author_settlement'
    | string;
  chapter_id: string | null;
  chapter_title: string;
  blueprint_revision_id: string | null;
  settlement_id: string | null;
  settlement_freshness?: { state: 'fresh' | 'stale' | string; reason?: string };
  settlement_stale?: boolean;
  exit_state: BlueprintContinuityExitState | null;
  deviations?: string[];
  new_facts?: string[];
  resolved_threads?: string[];
  explicit_target?: boolean;
}

export interface ChapterSettlementPayload {
  actual_exit_state: BlueprintContinuityExitState;
  deviations: string[];
  new_facts: string[];
  resolved_threads: string[];
}

export interface ChapterSettlementRecord {
  canon_proposal?: { proposal_id: string; status: 'pending' | 'rejected' | 'committed'; remaining_count: number };
  id: string;
  project_id: string;
  chapter_id: string;
  chapter_revision_id: string;
  based_on_content_hash: string;
  origin: 'auto' | 'author' | string;
  status: 'pending' | 'settled' | 'author_edited' | 'failed' | string;
  payload: ChapterSettlementPayload;
  error_code: string;
  error_message: string;
  model: string;
  provider: string;
  created_at: string;
  updated_at: string;
  freshness: { state: 'fresh' | 'stale' | string; reason?: string };
}

export interface ChapterSettlementSnapshot {
  project_id: string;
  chapter_id: string;
  effective_settlement: ChapterSettlementRecord | null;
  latest_settlement: ChapterSettlementRecord | null;
  history: ChapterSettlementRecord[];
}

export interface BatchSettlementItem {
  chapter_id: string;
  title: string;
  revision_id: string | null;
  status: 'settled' | 'skipped' | 'failed';
  reason?: string;
  code?: string;
  message?: string;
  settlement?: ChapterSettlementRecord;
}

export interface BatchSettlementResponse {
  items: BatchSettlementItem[];
  total_settled: number;
  total_skipped: number;
  total_failed: number;
  limit: number;
}

export interface ChapterSeamFindingWaiver {
  id: string;
  reason: string;
  scope: string;
  created_at: string;
}

export interface ChapterSeamFindingSource {
  kind?: string;
  prev_chapter_id?: string;
  prev_chapter_title?: string;
  prev_chapter_revision_id?: string;
  curr_chapter_id?: string;
  curr_chapter_revision_id?: string;
  prev_quote?: string;
  curr_quote?: string;
  suggestion?: string;
}

export interface ChapterSeamFinding {
  id: string;
  audit_id: string;
  rule_id: string;
  severity: 'error' | 'warning' | 'info' | string;
  message: string;
  status: string;
  source: ChapterSeamFindingSource;
  waived: boolean;
  waivers: ChapterSeamFindingWaiver[];
}

export interface ChapterSeamSuppressedFinding {
  rule_id: string;
  severity: string;
  message: string;
  prev_quote?: string;
  curr_quote?: string;
  suggestion?: string;
  waiver_id: string;
  waiver_reason: string;
}

export interface ChapterSeamReviewResult {
  audit_id: string;
  chapter_id: string;
  chapter_revision_id: string;
  prev_chapter_id: string | null;
  prev_chapter_title: string;
  prev_chapter_revision_id: string | null;
  curr_chapter_revision_id: string;
  transition_mode: string;
  summary: string;
  model: string;
  provider: string;
  findings: ChapterSeamFinding[];
  suppressed_findings: ChapterSeamSuppressedFinding[];
  freshness?: { state: 'fresh' | 'stale' | string; reason?: string };
  created_at?: string;
}

export interface BlueprintContinuityStatus {
  state:
    | 'no_predecessor'
    | 'aligned'
    | 'unlinked'
    | 'explicit_jump'
    | 'entry_drift'
    | 'predecessor_changed'
    | 'settlement_updated'
    | string;
  reason: string;
  warnings: string[];
}

export interface ChapterBlueprintContent {
  kind: 'chapter';
  title: string;
  purpose: string;
  goals: BlueprintGoal[];
  direction: string;
  outline: BlueprintBeat[];
  scene_beats?: BlueprintSceneBeat[];
  continuity?: BlueprintContinuity;
  conflict_and_emotion: string;
  author_notes: string;
  summary?: string;
  pov_entity_id: string | null;
  participant_entity_ids: string[];
  mentioned_entity_ids?: string[];
  references: BlueprintReference[];
  thread_plans: BlueprintThreadPlan[];
}

export type BlueprintContent = BookBlueprintContent | ChapterBlueprintContent;

export interface BlueprintDiagnostic {
  code: string;
  detail?: string;
  index?: number;
}

/** 章动作依赖的全书版本（服务端计算，前端不推导）。 */
export interface AuthorBlueprintTarget {
  scope_key: string;
  current_content_hash: string;
  adopted_revision_id: string | null;
  book_revision_id: string | null;
  book_hash: string | null;
}

export interface BlueprintCurrent {
  book_settings_available?: boolean;
  project_id: string;
  scope: { kind: 'book' } | { kind: 'chapter'; chapter_id: string };
  content: BlueprintContent;
  adopted_revision_id: string | null;
  content_hash: string;
  alignment: BlueprintAlignment;
  chapter_revision_id: string | null;
  chapter_updated_at: string | null;
  target_ref: AuthorBlueprintTarget;
  predecessor_handoff?: BlueprintPredecessorHandoff | null;
  continuity_status?: BlueprintContinuityStatus | null;
  /** B10 前恒为 null：不能假装「已支持起草」。 */
  draft_source: null;
  diagnostics: BlueprintDiagnostic[];
}

export interface BlueprintChapterSummary {
  chapter_id: string;
  title: string;
  note_path: string;
  status: string;
  current_revision_id: string | null;
  updated_at: string;
  scope_key: string;
  alignment: BlueprintAlignment;
  adopted_revision_id: string | null;
  content_hash: string;
  diagnostics: BlueprintDiagnostic[];
}

export interface BlueprintChapterPage {
  items: BlueprintChapterSummary[];
  next_cursor: string | null;
  has_more: boolean;
}

/** 全书大纲：按章节聚合的只读投影，数据来自现有章节蓝图。 */
export interface BlueprintOutlineChapter {
  chapter_id: string;
  title: string;
  note_path: string;
  status: string;
  scope_key: string;
  alignment: BlueprintAlignment;
  adopted_revision_id: string | null;
  content_hash: string;
  purpose: string;
  direction?: string;
  summary?: string;
  goals?: BlueprintGoal[];
  thread_ids?: string[];
  outline: BlueprintBeat[];
  scene_beats?: BlueprintSceneBeat[];
  diagnostics: BlueprintDiagnostic[];
}

export interface BlueprintOutlinePage {
  items: BlueprintOutlineChapter[];
  next_cursor: string | null;
  has_more: boolean;
}

/** 与其它服务一致的读取结果形状：作者能读到的状态彼此分开，不合并成「失败」。 */
export type BlueprintResult<T> =
  | { kind: 'ok'; value: T }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'refused'; message: string }
  | { kind: 'stale' }
  | { kind: 'failed'; detail: string };

/**
 * 写请求的结果形状。与读取的关键差别：**网络中断或 5xx 是 `unknown`，不是 `failed`** ——
 * 服务端可能已经写下去了，当成失败再发一次就是对结果的猜测。
 */
export type BlueprintWriteResult<T> =
  | { kind: 'ok'; value: T }
  | { kind: 'conflict'; code: string; message: string }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'refused'; message: string }
  | { kind: 'unknown'; detail: string };

export interface BlueprintDraftSummary {
  id: string;
  scope_key: string;
  revision: number;
  origin: 'manual' | 'ai' | string;
  status: 'editing' | 'proposed' | 'adopted' | 'rejected' | string;
  content_hash: string;
  base_content_hash: string;
  base_adopted_revision_id: string | null;
  base_book_revision_id: string | null;
  source: { kind?: string; id?: string; hash?: string; session_id?: string | null;
    book_settings?: { unavailable_voice_count?: number } } | null;
  freshness: { state: 'fresh' | 'stale' | 'unverifiable' | string; reason?: string };
  created_at: string;
  updated_at: string;
}

export interface BlueprintDraftDetail extends BlueprintDraftSummary {
  content: BlueprintContent;
  dependency: Record<string, unknown>;
}

export interface BlueprintDraftPage {
  project_id: string;
  scope_key: string;
  items: BlueprintDraftSummary[];
  next_cursor: string | null;
  has_more: boolean;
}

export interface BlueprintRevisionSummary {
  id: string;
  scope_key: string;
  content_hash: string;
  parent_revision_id: string | null;
  draft_id: string | null;
  source: { kind?: string; [key: string]: unknown };
  adopted_at: string;
  created_at: string;
}

export interface BlueprintRevisionDetail extends BlueprintRevisionSummary {
  content: BlueprintContent;
}

export interface BlueprintHistoryPage {
  project_id: string;
  scope_key: string;
  items: BlueprintRevisionSummary[];
  next_cursor: string | null;
  has_more: boolean;
}

export interface BlueprintDraftWriteReceipt {
  project_id: string;
  operation_id: string;
  scope_key: string;
  draft_id: string;
  revision: number;
  status: string;
  content_hash: string;
  base_content_hash: string;
  updated_at: string;
}

export interface BlueprintAdoptionReceipt {
  project_id: string;
  operation_id: string;
  scope_key: string;
  revision_id: string;
  content_hash: string;
  adopted_from_draft_id?: string;
  restored_from_revision_id?: string;
}

export interface BlueprintProposalFromSourceReceipt {
  project_id: string;
  operation_id: string;
  scope_key: string;
  proposal: BlueprintDraftSummary;
}

// --- 章成果投影（B08，与 backend/story_chapter_workflow.py 的 DTO 一一对应） ---------

export type WorkflowLocator =
  | { kind: 'narrative_run'; run_id: string }
  | { kind: 'draft_candidate'; candidate_id: string; run_id: string }
  | { kind: 'agent_artifact'; session_id: string; turn_id: string; artifact_id: string };

export type WorkflowItemKind = 'direction' | 'outline' | 'draft' | 'review' | 'revision' | 'recovery';

export type WorkflowFreshness =
  | { state: 'fresh'; reason?: string }
  | { state: 'stale'; reason?: string }
  | { state: 'unverifiable'; reason?: string };

export interface ChapterWorkflowItem {
  key: string;
  kind: WorkflowItemKind;
  title: string;
  status: string;
  updated_at: string;
  freshness: WorkflowFreshness;
  base_revision_id: string | null;
  source_hash: string | null;
  source_kind: string | null;
  source_id: string | null;
  /** B08 恒为 null；B10 起由服务端返回作者选定的来源。 */
  selection_source: AuthorWorkflowSource | null;
  locator: WorkflowLocator;
  error_code: string | null;
}

/** 作者选定的来源引用（§1.4）。B10 前都是 null：不能假装已支持起草。 */
export type AuthorWorkflowSource =
  | {
    kind: 'candidate_review';
    chapter_id: string;
    candidate_id: string;
    candidate_hash: string;
    base_revision_id: string;
  }
  | {
    kind: 'outline_draft';
    chapter_id: string;
    run_id: string;
    result_hash: string;
    base_revision_id: string;
  }
  | {
    kind: 'blueprint_draft';
    chapter_id: string;
    blueprint_revision_id: string;
    blueprint_hash: string;
    base_revision_id: string;
    book_revision_id: string | null;
    book_hash: string | null;
  };

export interface ChapterWorkflowPage {
  next_chapter?: { id: string; title: string } | null;
  project_id: string;
  chapter_id: string;
  chapter_revision_id: string | null;
  chapter_content_hash: string | null;
  projection_fingerprint: string;
  items: ChapterWorkflowItem[];
  latest_attempt: ChapterWorkflowItem | null;
  next_cursor: string | null;
  has_more: boolean;
}

export interface BranchContextManifest {
  project_id: string;
  chapter_id: string;
  chapter_title: string;
  chapter_direction?: string;
  chapter_purpose?: string;
  chapter_outline?: string[];
  chapter_scenes?: string[];
  overdue_thread_count: number;
  approaching_thread_count: number;
  unsettled_threads: Array<{ thread_id: string; title: string; urgency_status: string }>;
  resource_snapshot_count: number;
  depleted_resource_count: number;
  limited_resource_count: number;
  cognition_gap_count: number;
  style_scene_type: string;
  style_scene_label: string;
  style_estimated_tokens: number;
}

export interface BranchSandboxOption {
  child_run_id?: string;
  role?: string;
  custom_agent_id?: string;
  model?: string;
  provider?: string;
  suggested_beats?: BlueprintSceneBeat[];
  id: string;
  title: string;
  summary: string;
  status_tag: 'recommended' | 'high_conflict' | 'balanced' | string;
  downstream_impact: string[];
  consistency_risks: string[];
  suggested_direction: string;
}

export type BranchSandboxMode = 'auto' | 'model' | 'template';

export interface BranchSandboxFreshness {
  state: 'fresh' | 'stale' | string;
  reason?: string;
}

export type BranchGraphRef = import('../plot/services').ForkRange;
export interface BranchSandboxResponse {
  graph_ref?: BranchGraphRef | null;
  kept_branch_ids?: string[];
  sandbox_id: string;
  prompt_hint?: string;
  project_id: string;
  chapter_id: string;
  read_only: boolean;
  generation_source?: 'model' | 'template' | 'template_fallback' | string;
  model?: string;
  provider?: string;
  fallback_reason?: string;
  context_manifest: BranchContextManifest;
  branches: BranchSandboxOption[];
  adopted_branch_id: string | null;
  created_at: string;
  freshness?: BranchSandboxFreshness;
}

export interface BranchAdoptResponse {
  sandbox_id: string;
  branch_id: string;
  beats_mode?: 'append' | 'replace';
  draft: { draft_id: string; scope_key: string; revision: number; status?: string };
  freshness?: BranchSandboxFreshness;
}

export function isBookScope(scopeKey: string): boolean {
  return scopeKey === 'book';
}

export function chapterIdOfScope(scopeKey: string): string | null {
  return scopeKey.startsWith('chapter:') ? scopeKey.slice('chapter:'.length) : null;
}

export type BlindReaderPersonaId =
  | 'general_first_reader'
  | 'fanqie_fast_paced'
  | 'qidian_world_builder'
  | 'jinjiang_emotion'
  | 'custom';

export interface BlindReaderChannelItem {
  quote: string;
  paragraph_index: number;
  reaction: string;
  signal: 'positive' | 'friction' | 'spoiler_risk' | 'drop_interest' | string;
}

export interface BlindReaderChannels {
  transportation: BlindReaderChannelItem[];
  aesthetic: BlindReaderChannelItem[];
  social_simulation: BlindReaderChannelItem[];
  curiosity_prediction: BlindReaderChannelItem[];
  flow: BlindReaderChannelItem[];
}

export interface BlindReaderFinding {
  id: string;
  audit_id?: string;
  rule_id: string;
  severity: 'error' | 'warning' | 'info' | string;
  message: string;
  source?: Record<string, unknown>;
  waived: boolean;
  waivers: ChapterSeamFindingWaiver[];
}

export interface ChapterBlindReaderResult {
  audit_id: string;
  chapter_id: string;
  chapter_revision_id: string;
  persona: BlindReaderPersonaId | string;
  persona_label?: string;
  custom_persona_note?: string;
  window_chapter_ids: string[];
  window_coverage?: { chapter_id: string; title: string; read_chars: number; total_chars: number }[];
  window_chapters?: number | null;
  model: string;
  provider: string;
  summary: string;
  channels: BlindReaderChannels;
  findings: BlindReaderFinding[];
  freshness?: { state: 'fresh' | 'stale' | string; reason?: string };
  created_at?: string;
}

export interface ObservationDigest {
  project_id: string;
  drafting_cadence_mode: 'single_polish' | 'continuous_draft' | string;
  pending_settlement_chapter_count: number;
  pending_settlement_chapter_ids: string[];
  chapter_titles?: Record<string, string>;
  pending_canon_proposal_ids?: string[];
  observations?: Array<{
    kind: 'seam' | 'blind_reader' | 'style';
    chapter_id: string | null;
    audit_id: string;
    finding_id: string;
    message: string;
  }>;
  unwaived_observation_count: number;
  unwaived_observation_counts: {
    seam: number;
    style: number;
    blind_reader: number;
  };
  pending_canon_proposal_count: number;
  blocking_review_prompt: boolean;
  actions: string[];
  generated_at?: string;
}
