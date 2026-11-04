import { useCallback, useEffect, useRef, useState } from 'react';
import { MoreHoriz } from 'iconoir-react';

import { EntityScopeSections } from './EntityScopeSections';
import { EntityAssetSlot } from './EntityAssetSlot';
import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { StoryGraphPanel } from './StoryGraphPanel';
import { EntityEditorFields } from './EntityEditorFields';
import { StoryResultPagination } from './StoryResultPagination';
import { STORY_SECTION_ACTION_CLASS } from './storyActionStyles';
import { RelationTypeManager } from './relation-types/RelationTypeManager';
import { availableRelationTypes } from './relation-types/relationTypeAvailability';
import { WorldRuleBindingSection } from './world-rule/WorldRuleBindingSection';
import { WorldRuleProfileEditor } from './world-rule/WorldRuleProfileEditor';
import { CharacterProfileEditor } from './character-profile/CharacterProfileEditor';
import { WorldProfileEditor } from './world-profile/WorldProfileEditor';
import { OrganizationProfileEditor } from './organization-profile/OrganizationProfileEditor';
import { FactionProfileEditor } from './faction-profile/FactionProfileEditor';
import { PlaceProfileEditor } from './place-profile/PlaceProfileEditor';
import { TermProfileEditor } from './term-profile/TermProfileEditor';
import { ObjectProfileEditor } from './object-profile/ObjectProfileEditor';
import { getEntityPresentationPolicy, type LegacyEntityManager } from './entity-presentation-policy';
import { MaterialInformationControl } from './material-library/MaterialInformationControl';
import { MaterialCandidatePreview } from './material-library/MaterialCandidatePreview';
import { MaterialFieldsSection } from './material-fields/MaterialFieldsSection';
import { MaterialReferenceValue } from './material-fields/MaterialReferenceValue';
import { MaterialEditActionsContext, type MaterialEditAction, type MaterialEditTarget } from './material-editing/materialEditActions';
import {
  useMaterialEditSection,
  type MaterialKeepOutcome,
  type MaterialSaveOutcome,
} from './material-editing/materialEditCoordinator';
import {
  discardDraft as removeStoredDraft,
  loadDraft,
  saveDraft,
} from './material-editing/materialDrafts';
import { WorldRuleOwnershipSummary } from './world-rule/WorldRuleOwnershipSummary';
import { EntityTimelineSection } from './entity-timeline/EntityTimelineSection';
import { EntityDeletionAction } from './entity-deletion/EntityDeletionAction';
import {
  createFact,
  createStoryCognition,
  FACT_STATUSES,
  fetchCognitions,
  fetchEntities,
  fetchEntity,
  fetchStoryPositions,
  fetchStoryGraph,
  fetchRelationship,
  fetchFacts,
  fetchRelationshipEpisodes,
  fetchRelationships,
  patchFact,
  patchStoryCognition,
  type EntityTypeOption,
  type StoryEntityRow,
  type StoryCognitionRow,
  type StoryFactRow,
  type StoryPositionRow,
  type StoryRelationshipRow,
  type StoryRelationshipEpisodeRow,
  type StoryRelationTypeOption,
} from '../../services/story';
import type { StoryWriteOutcome } from '../../state/story';
import {
  storyConfidenceLabel,
  storyEntityStatusLabel,
  storyFactStatusLabel,
  storyEntityKindLabel,
  storyRelationTypeLabel,
  storyRelationshipStatusLabel,
  storyThreadStatusLabel,
} from './storyLabels';

type Listing<T> = { kind: 'idle' | 'loading' } | { kind: 'ok'; rows: T[]; hasMore?: boolean } | { kind: 'failed'; detail: string };
type PagedListing<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ok'; rows: T[]; hasMore: boolean; offset: number }
  | { kind: 'failed'; detail: string };
type FactDraft = {
  subjectEntityId: string;
  predicate: string;
  objectMode: 'entity' | 'literal';
  objectEntityId: string;
  objectValue: string;
  status: string;
  confidence: string;
  notes: string;
};
type CognitionDraft = {
  knowerEntityId: string;
  target: string;
  stance: string;
  content: string;
  fromPositionId: string;
  untilPositionId: string;
};
const ENTITY_DETAIL_RESULT_PAGE_SIZE = 16;
const RELATIONSHIP_EPISODE_PAGE_SIZE = 49;

const COGNITION_STANCE_LABELS: Record<string, string> = {
  knows: '知道',
  believes: '相信',
  misbelieves: '误解',
  doubts: '怀疑',
  unaware: '明确不知情',
};

const COGNITION_RECORD_TYPE_LABELS: Record<string, string> = {
  entity: '资料',
  fact: '事实',
  relationship: '关系',
  thread: '故事线',
  chapter: '章节',
};

const COGNITION_STANCES = ['knows', 'believes', 'misbelieves', 'doubts', 'unaware'] as const;
const FACT_CONFIDENCE_OPTIONS = ['confirmed', 'probable', 'uncertain'] as const;

function failureText(result: { kind: string; detail?: string }) {
  if (result.kind === 'unauthorized') return '登录状态已失效';
  return result.detail || '读取失败';
}

function storyWriteFailureText(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'refused') return result.message || '服务端拒绝了这次修改。';
  if (result.kind === 'not-found') return '这条记录已经不存在。';
  if (result.kind === 'unauthorized') return '登录状态已失效。';
  if (result.kind === 'unknown-outcome') return '保存结果未知。';
  return result.detail || '保存失败。';
}

function cognitionTargetKey(recordType: string, recordId: string): string {
  return JSON.stringify([recordType, recordId]);
}

function parseCognitionTarget(value: string): { recordType: string; recordId: string } | null {
  try {
    const parsed: unknown = JSON.parse(value);
    return Array.isArray(parsed) && parsed.length === 2
      && typeof parsed[0] === 'string' && typeof parsed[1] === 'string'
      ? { recordType: parsed[0], recordId: parsed[1] }
      : null;
  } catch {
    return null;
  }
}

function evidenceText(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return '';
  const item = value as Record<string, unknown>;
  return [item.source, item.locator, item.quote]
    .filter((part): part is string => typeof part === 'string' && Boolean(part.trim()))
    .join(' · ');
}

function EvidenceList({ items }: { items: unknown[] }) {
  const rows = items.map(evidenceText).filter(Boolean);
  if (rows.length === 0) return <p className="text-ui text-ink-3">暂无登记的原文证据。</p>;
  return (
    <ul className="mt-1 space-y-1 text-ui text-ink-2">
      {rows.map((row, index) => <li key={`${index}:${row}`} className="break-words">{row}</li>)}
    </ul>
  );
}

function RelationshipPhases({
  projectId,
  relationshipId,
  refreshToken,
  expanded,
  onExpandedChange,
}: {
  projectId: string;
  relationshipId: string;
  refreshToken: number;
  expanded: boolean;
  onExpandedChange: (expanded: boolean) => void;
}) {
  const [episodes, setEpisodes] = useState<PagedListing<StoryRelationshipEpisodeRow> | { kind: 'idle' }>({ kind: 'idle' });
  const [positions, setPositions] = useState<PagedListing<StoryPositionRow> | null>(null);
  const [positionError, setPositionError] = useState<string | null>(null);
  const [loadingMoreEpisodes, setLoadingMoreEpisodes] = useState(false);
  const [loadingMorePositions, setLoadingMorePositions] = useState(false);
  const [episodePageStart, setEpisodePageStart] = useState(0);
  const [episodePageError, setEpisodePageError] = useState<string | null>(null);
  const [positionPageError, setPositionPageError] = useState<string | null>(null);
  const pageRequest = useRef(0);

  useEffect(() => {
    setEpisodes({ kind: 'idle' });
    setPositions(null);
    setPositionError(null);
    setLoadingMoreEpisodes(false);
    setLoadingMorePositions(false);
    setEpisodePageError(null);
    setPositionPageError(null);
    setEpisodePageStart(0);
    pageRequest.current += 1;
  }, [projectId, relationshipId, refreshToken]);

  const toggle = () => {
    const next = !expanded;
    onExpandedChange(next);
    if (!next || episodes.kind !== 'idle') return;
    setEpisodes({ kind: 'loading' });
    void Promise.all([
      fetchRelationshipEpisodes(projectId, relationshipId, { limit: 50, offset: 0 }),
      fetchStoryPositions(projectId, { limit: 50, offset: 0 }),
    ]).then(([episodeResult, positionResult]) => {
      setEpisodes(
        episodeResult.kind === 'ok'
          ? {
            kind: 'ok', rows: episodeResult.episodes,
            hasMore: episodeResult.hasMore ?? false, offset: episodeResult.episodes.length,
          }
          : { kind: 'failed', detail: failureText(episodeResult) },
      );
      if (positionResult.kind === 'ok') {
        setPositions({
          kind: 'ok', rows: positionResult.positions,
          hasMore: positionResult.hasMore ?? false, offset: positionResult.positions.length,
        });
      } else {
        setPositions(null);
        setPositionError(failureText(positionResult));
      }
    });
  };

  const loadMoreEpisodes = async (): Promise<number | null> => {
    if (episodes.kind !== 'ok' || !episodes.hasMore || loadingMoreEpisodes) return null;
    const nextStart = episodes.rows.length;
    const generation = pageRequest.current;
    setLoadingMoreEpisodes(true);
    setEpisodePageError(null);
    const result = await fetchRelationshipEpisodes(projectId, relationshipId, { limit: 50, offset: episodes.offset });
    if (pageRequest.current !== generation) return null;
    setLoadingMoreEpisodes(false);
    if (result.kind !== 'ok') {
      setEpisodePageError(failureText(result));
      return null;
    }
    setEpisodes((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.episodes.filter((row) => !current.rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.episodes.length,
      }
      : current);
    return result.episodes.length > 0 ? nextStart : null;
  };

  const loadMorePositions = async () => {
    if (positions?.kind !== 'ok' || !positions.hasMore || loadingMorePositions) return;
    const generation = pageRequest.current;
    setLoadingMorePositions(true);
    setPositionPageError(null);
    const result = await fetchStoryPositions(projectId, { limit: 50, offset: positions.offset });
    if (pageRequest.current !== generation) return;
    setLoadingMorePositions(false);
    if (result.kind !== 'ok') {
      setPositionPageError(failureText(result));
      return;
    }
    setPositions((current) => current?.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.positions.filter((row) => !current.rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.positions.length,
      }
      : current);
  };

  const positionsById = new Map((positions?.kind === 'ok' ? positions.rows : []).map((position) => [position.id, position.label]));
  const positionLabel = (id: string) => positionsById.get(id) ?? `未读到位置（${id}）`;
  const episodeRows = episodes.kind === 'ok' ? episodes.rows.slice(
    episodePageStart,
    episodePageStart + RELATIONSHIP_EPISODE_PAGE_SIZE,
  ) : [];

  return (
    <div className="mt-2">
      <Button
        size="xs"
        variant="quiet"
        aria-expanded={expanded}
        aria-controls={`relationship-phases-${relationshipId}`}
        onClick={toggle}
      >
        {expanded ? '收起故事阶段' : '查看故事阶段'}
      </Button>
      {expanded ? <div id={`relationship-phases-${relationshipId}`} className="mt-2">
        {episodes.kind === 'loading' ? <p role="status" className="text-ui text-ink-3">读取故事阶段中…</p> : null}
        {episodes.kind === 'failed' ? <p role="status" className="text-ui text-red">阶段读不到：{episodes.detail}</p> : null}
        {episodePageError ? <p role="alert" className="text-ui text-red">后续故事阶段读不到：{episodePageError}</p> : null}
      {episodes.kind === 'ok' && episodes.rows.length === 0 ? (
        <p className="text-ui text-ink-3">还没有登记阶段。</p>
      ) : null}
        {positionError ? <p role="status" className="text-ui text-ink-3">故事位置标签读不到：{positionError}</p> : null}
        {positionPageError ? <p role="alert" className="text-ui text-red">更多故事位置读不到：{positionPageError}</p> : null}
        {episodes.kind === 'ok' ? (
          <ul className="space-y-2">
            {episodeRows.map((episode) => (
              <li key={episode.id} className="rounded-chip border border-line bg-surface p-2" data-story-result-card>
                <p className="font-medium">{storyRelationshipStatusLabel(episode.status)} · {episode.occurrence === 'planned' ? '计划中' : '已发生'}</p>
                <p className="mt-1 break-words text-meta text-ink-3">
                  故事位置（故事内顺序）：{episode.start_position_id ? positionLabel(episode.start_position_id) : '起点未标'}
                  {' → '}{episode.end_position_id ? positionLabel(episode.end_position_id) : '未标终点（持续）'}
                </p>
                {episode.notes ? <p className="mt-1 break-words text-ui text-ink-2">{episode.notes}</p> : null}
                <EvidenceList items={episode.evidence} />
              </li>
            ))}
          </ul>
        ) : null}
        {episodes.kind === 'ok' ? <StoryResultPagination
          label="故事阶段"
          start={episodePageStart}
          count={episodes.rows.length}
          pageSize={RELATIONSHIP_EPISODE_PAGE_SIZE}
          hasMore={episodes.hasMore}
          loading={loadingMoreEpisodes}
          onPageStartChange={setEpisodePageStart}
          onLoadMore={loadMoreEpisodes}
        /> : null}
        {positions?.kind === 'ok' && positions.hasMore ? (
          <Button size="sm" variant="ghost" className="ml-2 mt-2" disabled={loadingMorePositions} onClick={() => void loadMorePositions()}>
            {loadingMorePositions ? '正在读取…' : '加载更多故事位置'}
          </Button>
        ) : null}
      </div> : null}
    </div>
  );
}

function RelationshipCard({
  projectId,
  relationship,
  relationTypes,
  refreshToken,
  phasesExpanded,
  onPhasesExpandedChange,
  otherName,
  namesById,
  entityOptions,
  onSave,
  onSaved,
}: {
  projectId: string;
  relationship: StoryRelationshipRow;
  relationTypes: readonly StoryRelationTypeOption[];
  refreshToken: number;
  phasesExpanded: boolean;
  onPhasesExpandedChange: (expanded: boolean) => void;
  otherName: string;
  namesById: ReadonlyMap<string, string>;
  entityOptions: ReadonlyArray<{ id: string; label: string }>;
  onSave: (
    row: StoryRelationshipRow,
    patch: Partial<Pick<StoryRelationshipRow, 'relation_type' | 'status' | 'confidence' | 'visibility' | 'notes'>>,
  ) => Promise<StoryWriteOutcome>;
  onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [rowAtEdit, setRowAtEdit] = useState(relationship);
  const initialDraft = {
    relation_type: relationship.relation_type,
    status: relationship.status,
    confidence: relationship.confidence,
    visibility: relationship.visibility,
    notes: relationship.notes,
  };
  const [base, setBase] = useState(initialDraft);
  const [draft, setDraft] = useState(initialDraft);
  const [conflict, setConflict] = useState(false);
  const [scopeExpanded, setScopeExpanded] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [latest, setLatest] = useState<
    | { kind: 'idle' | 'loading' }
    | { kind: 'ready'; row: StoryRelationshipRow }
    | { kind: 'failed'; detail: string }
  >({ kind: 'idle' });

  const beginEdit = () => {
    setRowAtEdit(relationship);
    const current = {
      relation_type: relationship.relation_type,
      status: relationship.status,
      confidence: relationship.confidence,
      visibility: relationship.visibility,
      notes: relationship.notes,
    };
    setBase(current);
    setDraft(current);
    setConflict(false);
    setLatest({ kind: 'idle' });
    setMessage(null);
    setEditing(true);
  };

  const cancelEdit = () => {
    if (saving) return;
    setEditing(false);
    setConflict(false);
    setLatest({ kind: 'idle' });
    setMessage(null);
  };

  const save = async () => {
    if (saving || conflict) return;
    const patch: Partial<Pick<StoryRelationshipRow, 'relation_type' | 'status' | 'confidence' | 'visibility' | 'notes'>> = {};
    for (const key of ['relation_type', 'status', 'confidence', 'visibility', 'notes'] as const) {
      if (draft[key] !== base[key]) patch[key] = draft[key];
    }
    if (!Object.keys(patch).length) {
      setEditing(false);
      return;
    }
    setSaving(true);
    setMessage(null);
    const outcome = await onSave(rowAtEdit, patch);
    setSaving(false);
    if (outcome === 'ok') {
      setEditing(false);
      setConflict(false);
      setLatest({ kind: 'idle' });
      onSaved();
      return;
    }
    setConflict(true);
    setLatest({ kind: 'idle' });
    setMessage(outcome === 'unknown-outcome'
      ? '关系保存结果未知。请先重新读取核对，再决定是否继续。'
      : '关系未保存。请读取服务器最新版，确认后再继续。');
  };

  const readLatest = async () => {
    setLatest({ kind: 'loading' });
    const result = await fetchRelationship(projectId, relationship.id);
    if (result.kind !== 'ok') {
      setLatest({ kind: 'failed', detail: failureText(result) });
      return;
    }
    setLatest({ kind: 'ready', row: result.relationship });
  };

  const rebaseDraft = () => {
    if (latest.kind !== 'ready') return;
    const fresh = {
      relation_type: latest.row.relation_type,
      status: latest.row.status,
      confidence: latest.row.confidence,
      visibility: latest.row.visibility,
      notes: latest.row.notes,
    };
    setDraft((current) => ({
      relation_type: current.relation_type === base.relation_type ? fresh.relation_type : current.relation_type,
      status: current.status === base.status ? fresh.status : current.status,
      confidence: current.confidence === base.confidence ? fresh.confidence : current.confidence,
      visibility: current.visibility === base.visibility ? fresh.visibility : current.visibility,
      notes: current.notes === base.notes ? fresh.notes : current.notes,
    }));
    setBase(fresh);
    setRowAtEdit(latest.row);
    setConflict(false);
    setLatest({ kind: 'idle' });
    setMessage(null);
  };

  return (
    <li className="rounded-chip border border-line bg-surface p-2" data-story-result-card>
      <p className="break-words">
        <span className="font-medium">{otherName}</span>
        <span className="mx-1 text-ink-2">· {storyRelationTypeLabel(relationship.relation_type, relationTypes)}</span>
        <span className="text-ink-3">{storyRelationshipStatusLabel(relationship.status)}</span>
      </p>
      {relationship.notes ? <p className="mt-1 break-words text-ui text-ink-2">{relationship.notes}</p> : null}
      <EvidenceList items={relationship.evidence} />
      {editing ? (
        <div className="mt-2 grid gap-2 rounded-chip border border-line p-2 sm:grid-cols-2">
          <ProjectSelect
            label="关系类型"
            ariaLabel="编辑关系类型"
            value={draft.relation_type}
            disabled={saving || conflict}
            options={relationTypes.map((type) => ({
              id: type.id, label: storyRelationTypeLabel(type.id, relationTypes),
            }))}
            onChange={(relationType) => setDraft((current) => ({
              ...current, relation_type: relationType ?? current.relation_type,
            }))}
          />
          <ProjectSelect
            label="关系状态"
            ariaLabel="关系状态"
            value={draft.status}
            disabled={saving || conflict}
            options={['active', 'ended', 'rumored', 'secret', 'disputed', 'unknown'].map((status) => ({
              id: status, label: storyRelationshipStatusLabel(status),
            }))}
            onChange={(status) => setDraft((current) => ({ ...current, status: status ?? current.status }))}
          />
          <ProjectSelect
            label="置信度"
            ariaLabel="关系置信度"
            value={draft.confidence}
            disabled={saving || conflict}
            options={FACT_CONFIDENCE_OPTIONS.map((confidence) => ({
              id: confidence, label: storyConfidenceLabel(confidence),
            }))}
            onChange={(confidence) => setDraft((current) => ({
              ...current, confidence: confidence ?? current.confidence,
            }))}
          />
          <ProjectSelect
            label="可见性"
            ariaLabel="关系可见性"
            value={draft.visibility}
            disabled={saving || conflict}
            options={[
              { id: 'public', label: '公开' },
              { id: 'pov-limited', label: '仅指名' },
              { id: 'private', label: '不公开' },
            ]}
            onChange={(visibility) => setDraft((current) => ({
              ...current, visibility: visibility ?? current.visibility,
            }))}
          />
          <ProjectTextAreaField
            label="关系说明"
            ariaLabel="关系说明"
            className="sm:col-span-2"
            value={draft.notes}
            disabled={saving || conflict}
            onChange={(notes) => setDraft((current) => ({ ...current, notes }))}
            rows={3}
          />
          {message ? <p role="status" className="text-ui text-ink-2">{message}</p> : null}
          {latest.kind === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取关系最新版…</p> : null}
          {latest.kind === 'failed' ? <p role="alert" className="text-ui text-red">关系读不到：{latest.detail}</p> : null}
          {latest.kind === 'ready' ? (
            <div className="rounded-chip bg-inset p-2 text-ui text-ink-2">
              <p>服务器最新版：{storyRelationTypeLabel(latest.row.relation_type, relationTypes)} · {storyRelationshipStatusLabel(latest.row.status)}{latest.row.notes ? ` · ${latest.row.notes}` : ''}</p>
              <Button size="sm" variant="ghost" className="mt-1" onClick={rebaseDraft}>
                保留草稿并基于最新版继续
              </Button>
            </div>
          ) : null}
          <div className="flex flex-wrap gap-2 sm:col-span-2">
            <Button size="sm" disabled={saving || conflict} onClick={() => void save()}>
              {saving ? '正在保存…' : '保存关系'}
            </Button>
            {conflict ? (
              <Button size="sm" variant="ghost" disabled={latest.kind === 'loading'} onClick={() => void readLatest()}>
                读取服务器最新版
              </Button>
            ) : null}
            <Button size="sm" variant="ghost" disabled={saving} onClick={cancelEdit}>取消编辑</Button>
          </div>
        </div>
      ) : (
        <Button size="xs" variant="quiet" className="mt-1" onClick={beginEdit}>编辑关系</Button>
      )}
      <Button
        size="xs"
        variant="quiet"
        className="mt-1"
        aria-expanded={scopeExpanded}
        onClick={() => setScopeExpanded((expanded) => !expanded)}
      >
        {scopeExpanded ? '收起可见性与披露' : '管理可见性与披露'}
      </Button>
      {scopeExpanded ? (
        <div className="mt-2 border-t border-line pt-2">
          <EntityScopeSections
            projectId={projectId}
            recordType="relationship"
            recordId={relationship.id}
            namesById={namesById}
            entityOptions={entityOptions}
            refreshToken={refreshToken}
          />
        </div>
      ) : null}
      <RelationshipPhases
        projectId={projectId}
        relationshipId={relationship.id}
        refreshToken={refreshToken}
        expanded={phasesExpanded}
        onExpandedChange={onPhasesExpandedChange}
      />
    </li>
  );
}

/** 卡片头那两格（名字/简介）在协调器里的区名。 */
export const SUMMARY_SECTION_ID = 'summary';

export function EntityDetailPanel({
  projectId,
  entity,
  kindLabel,
  namesById,
  entityOptions,
  relationTypes,
  sourcePath,
  refreshToken,
  onOpenSource,
  onOpenEntity,
  onEditStoryline,
  onOpenLegacyManager,
  onUpdate,
  onUpdateRelationship,
  onEntityReloaded,
  onDeleteEntity,
  onCreateRelationship,
  onRelationshipCreated,
  /** 从资料库列表的「编辑资料」进来时直接进编辑态（AM02）。 */
  startInEdit = false,
  editRequestToken = 0,
  materialTypeId = null,
}: {
  projectId: string;
  entity: StoryEntityRow;
  /** 这一类的作者可读名（服务端 `entity-types` 给的 label），卡片头上那枚徽章用它。 */
  kindLabel?: string;
  namesById: ReadonlyMap<string, string>;
  /** 「可见性 · 管理」里能点名的人（作者侧数据）。 */
  entityOptions?: ReadonlyArray<{ id: string; label: string }>;
  /** 兼容旧调用方；关联摘要只展示对象名和关系类型。 */
  entitySummaries?: Record<string, string>;
  relationTypes: StoryRelationTypeOption[];
  sourcePath: string | null;
  refreshToken: number;
  onOpenSource: (path: string) => void;
  onOpenEntity: (entityId: string) => void;
  onEditStoryline: (threadId?: string) => void;
  onOpenLegacyManager: (manager: LegacyEntityManager) => void;
  onUpdate: (
    entityId: string,
    patch: { name?: string; summary?: string },
    expectedRevisionId: string,
  ) => Promise<StoryWriteOutcome>;
  onUpdateRelationship: (
    relationship: StoryRelationshipRow,
    patch: Partial<Pick<StoryRelationshipRow, 'relation_type' | 'status' | 'confidence' | 'visibility' | 'notes'>>,
  ) => Promise<StoryWriteOutcome>;
  onEntityReloaded: (entity: StoryEntityRow) => void;
  onDeleteEntity: () => void;
  onCreateRelationship: (args: {
    source_entity_id: string;
    target_entity_id: string;
    relation_type: string;
  }) => Promise<StoryWriteOutcome>;
  onRelationshipCreated: () => void;
  startInEdit?: boolean;
  /** 条目的作者资料类型 id（列表投影给的 `type_id`），扩展属性目录按它取。 */
  materialTypeId?: string | null;
  editRequestToken?: number;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const cognitionRequest = useRef(0);
  const cognitionPositionRequest = useRef(0);
  const counterpartRequest = useRef(0);
  const [relationships, setRelationships] = useState<PagedListing<StoryRelationshipRow>>({ kind: 'loading' });
  const [facts, setFacts] = useState<PagedListing<StoryFactRow>>({ kind: 'loading' });
  const [cognitions, setCognitions] = useState<Listing<StoryCognitionRow>>({ kind: 'loading' });
  const [relationshipPageStart, setRelationshipPageStart] = useState(0);
  /** 候选建议建了字段之后，扩展属性块要重读目录。 */
  const [materialFieldsRefresh, setMaterialFieldsRefresh] = useState(0);
  const [factPageStart, setFactPageStart] = useState(0);
  const [cognitionPageStart, setCognitionPageStart] = useState(0);
  const [activeRelationshipPhaseId, setActiveRelationshipPhaseId] = useState<string | null>(null);
  const [loadingMoreCognitions, setLoadingMoreCognitions] = useState(false);
  const [loadingMoreRelationships, setLoadingMoreRelationships] = useState(false);
  const [loadingMoreFacts, setLoadingMoreFacts] = useState(false);
  const [relationshipPageError, setRelationshipPageError] = useState<string | null>(null);
  const [factPageError, setFactPageError] = useState<string | null>(null);
  const [factEditorId, setFactEditorId] = useState<string | null | 'new'>(null);
  const [factDraft, setFactDraft] = useState<FactDraft>({
    subjectEntityId: entity.id, predicate: '', objectMode: 'literal', objectEntityId: '', objectValue: '',
    status: 'active', confidence: 'confirmed', notes: '',
  });
  const [factSaving, setFactSaving] = useState(false);
  const [factEditorError, setFactEditorError] = useState<string | null>(null);
  const [factEditorNotice, setFactEditorNotice] = useState<string | null>(null);
  const [cognitionEditorId, setCognitionEditorId] = useState<string | null | 'new'>(null);
  const [cognitionDraft, setCognitionDraft] = useState<CognitionDraft>({
    knowerEntityId: entity.id, target: '', stance: 'knows', content: '', fromPositionId: '', untilPositionId: '',
  });
  const [cognitionPositions, setCognitionPositions] = useState<Listing<StoryPositionRow>>({ kind: 'idle' });
  const [loadingMoreCognitionPositions, setLoadingMoreCognitionPositions] = useState(false);
  const [cognitionPositionsPageError, setCognitionPositionsPageError] = useState<string | null>(null);
  const [cognitionSaving, setCognitionSaving] = useState(false);
  const [cognitionEditorError, setCognitionEditorError] = useState<string | null>(null);
  const [cognitionEditorNotice, setCognitionEditorNotice] = useState<string | null>(null);
  const relationshipRequest = useRef(0);
  const factRequest = useRef(0);
  const [graphOpen, setGraphOpen] = useState(false);
  const [detailView, setDetailView] = useState<'profile' | 'story'>('profile');
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [editActions, setEditActions] = useState<Partial<Record<MaterialEditTarget, MaterialEditAction>>>({});
  const registerEditAction = useCallback((target: MaterialEditTarget, action: MaterialEditAction) => {
    setEditActions((current) => ({ ...current, [target]: action }));
    return () => setEditActions((current) => current[target] === action ? { ...current, [target]: undefined } : current);
  }, []);
  const [summaryExpanded, setSummaryExpanded] = useState(false);
  useEffect(() => { setSummaryExpanded(false); }, [projectId, entity.id, entity.summary]);
  useEffect(() => { setDetailView('profile'); }, [projectId, entity.id]);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [editRevisionId, setEditRevisionId] = useState(entity.revision_id);
  const [draft, setDraft] = useState({ name: entity.name, summary: entity.summary });
  const [editBase, setEditBase] = useState({ name: entity.name, summary: entity.summary });
  const [reconcileRequired, setReconcileRequired] = useState(false);
  const [reconciliation, setReconciliation] = useState<
    | { kind: 'idle' | 'loading' }
    | { kind: 'ready'; entity: StoryEntityRow }
    | { kind: 'failed'; detail: string }
  >({ kind: 'idle' });
  const [relationshipFormOpen, setRelationshipFormOpen] = useState(false);
  const [relationshipDirection, setRelationshipDirection] = useState<'source' | 'target'>('source');
  const [relationshipType, setRelationshipType] = useState('');
  const [catalogRelationTypes, setCatalogRelationTypes] = useState(relationTypes);
  const [counterpartQuery, setCounterpartQuery] = useState('');
  const [counterparts, setCounterparts] = useState<PagedListing<StoryEntityRow>>({ kind: 'idle' });
  const [counterpartId, setCounterpartId] = useState('');
  const [counterpartNames, setCounterpartNames] = useState<Record<string, string>>({});
  const [counterpartLoadingMore, setCounterpartLoadingMore] = useState(false);
  const [relationshipSaving, setRelationshipSaving] = useState(false);
  const [relationshipMessage, setRelationshipMessage] = useState<string | null>(null);
  const selectedCounterpartKind = counterparts.kind === 'ok'
    ? counterparts.rows.find((row) => row.id === counterpartId)?.kind
    : undefined;
  const relationSourceKind = relationshipDirection === 'source' ? entity.kind : selectedCounterpartKind;
  const relationTargetKind = relationshipDirection === 'source' ? selectedCounterpartKind : entity.kind;
  const presentation = getEntityPresentationPolicy(entity.kind);
  const legacyManager = presentation.legacyManager;
  const legacyManagerActionLabel = legacyManager === 'events' ? '打开事件面板'
    : legacyManager === 'threads' ? '打开故事线'
      : legacyManager === 'facts' ? '打开事实面板' : null;
  const availableRelationshipTypes = availableRelationTypes(
    catalogRelationTypes,
    relationSourceKind,
    relationTargetKind,
  );

  useEffect(() => setCatalogRelationTypes(relationTypes), [relationTypes]);
  useEffect(() => {
    if (relationshipType && !availableRelationshipTypes.some((type) => type.id === relationshipType)) {
      setRelationshipType('');
    }
  }, [availableRelationshipTypes, relationshipType]);
  /**
   * 「关联章节 / 故事线」这两格的数据（Figma 204 的四行式）。
   * 图上一次读回这个资料的邻域就够了 —— 不为了两个数字再开第二条接口。
   */
  const [neighbours, setNeighbours] = useState<{
    chapters: string[];
    threads: Array<{ id: string; label: string; status: string }>;
  } | null>(null);
  /** 常用设定那一块的行：资料自己的 metadata。 */
  const metadataRows = Object.entries(entity.metadata ?? {}).flatMap(([key, value]) =>
    typeof value === 'string' || typeof value === 'number'
      ? [[key, String(value)] as [string, string]]
      : value === null || value === undefined || typeof value === 'object'
        ? []
        : [[key, String(value)] as [string, string]],
  );
  /** 卡片头那两个动作之外的都收进「⋯」（Figma 204）。 */
  const [moreOpen, setMoreOpen] = useState(false);

  const beginEditLocal = () => {
    setDraft({ name: entity.name, summary: entity.summary });
    setEditBase({ name: entity.name, summary: entity.summary });
    setEditRevisionId(entity.revision_id);
    setEditing(true);
    setReconcileRequired(false);
    setReconciliation({ kind: 'idle' });
  };

  // 列表行的「编辑资料」：面板按 entity id 重挂，所以挂载时 startInEdit 已经是 true；
  // 对同一条资料再点一次时靠 editRequestToken 变化重新进入编辑态。
  useEffect(() => {
    if (!startInEdit) return;
    beginEditLocal();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- beginEdit 只读当前 entity，没必要每次重建
  }, [startInEdit, editRequestToken]);

  const cancelEdit = () => {
    if (saving) return;
    setDraft({ name: entity.name, summary: entity.summary });
    setEditBase({ name: entity.name, summary: entity.summary });
    setEditing(false);
    setReconcileRequired(false);
    setReconciliation({ kind: 'idle' });
  };

  const saveEdit = async (): Promise<MaterialSaveOutcome> => {
    const name = draft.name.trim();
    if (!name || saving || reconcileRequired) return 'failed';
    const patch: { name?: string; summary?: string } = {};
    if (name !== editBase.name) patch.name = name;
    if (draft.summary !== editBase.summary) patch.summary = draft.summary;
    if (Object.keys(patch).length === 0) {
      setEditing(false);
      return 'saved';
    }
    setSaving(true);
    const outcome = await onUpdate(entity.id, patch, editRevisionId);
    setSaving(false);
    if (outcome === 'ok') {
      setDraft({ name, summary: draft.summary });
      setEditing(false);
      setReconcileRequired(false);
      setReconciliation({ kind: 'idle' });
      // 保存成功就不再需要这份草稿。
      removeStoredDraft(projectId, entity.id, SUMMARY_SECTION_ID);
      return 'saved';
    }
    setReconcileRequired(true);
    setReconciliation({ kind: 'idle' });
    return outcome === 'unknown-outcome' ? 'unknown' : 'failed';
  };

  /** 作者明确「保留草稿」时把名字/简介落盘；留不下就如实说。 */
  const keepSummaryDraft = (): MaterialKeepOutcome => {
    const result = saveDraft(projectId, entity.id, SUMMARY_SECTION_ID, {
      baseRevision: editRevisionId,
      payload: { name: draft.name, summary: draft.summary },
    });
    if (result.kind === 'too-large') return 'too-large';
    if (result.kind === 'too-many') return 'too-many';
    setEditing(false);
    return 'kept';
  };

  const summaryDirty = editing
    && (draft.name !== editBase.name || draft.summary !== editBase.summary);
  const summarySection = useMaterialEditSection({
    projectId,
    entityId: entity.id,
    sectionId: SUMMARY_SECTION_ID,
    dirty: summaryDirty,
    save: () => saveEdit(),
    keep: () => keepSummaryDraft(),
    discard: () => {
      removeStoredDraft(projectId, entity.id, SUMMARY_SECTION_ID);
      setDraft({ name: entity.name, summary: entity.summary });
      setEditBase({ name: entity.name, summary: entity.summary });
      setEditing(false);
      setReconcileRequired(false);
      setReconciliation({ kind: 'idle' });
    },
  });

  /** 进编辑态前先过协调器：别的编辑区脏就先把作者的选择问清楚。 */
  const beginEdit = () => {
    const claim = summarySection.enter();
    if (typeof claim === 'string') {
      if (claim !== 'blocked') beginEditLocal();
      return;
    }
    void claim.then((resolved) => {
      if (resolved !== 'blocked') beginEditLocal();
    });
  };

  // 上次明确留下的草稿回来了：连基线一起带回来，基线变了就要求显式核对。
  useEffect(() => {
    const stored = loadDraft(projectId, entity.id, SUMMARY_SECTION_ID);
    if (stored === null) return;
    const storedName = typeof stored.payload.name === 'string' ? stored.payload.name : entity.name;
    const storedSummary = typeof stored.payload.summary === 'string' ? stored.payload.summary : entity.summary;
    setDraft({ name: storedName, summary: storedSummary });
    setEditRevisionId(stored.baseRevision);
    setEditing(true);
    if (stored.baseRevision !== entity.revision_id) {
      setReconcileRequired(true);
      setReconciliation({ kind: 'idle' });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 只在换资料/换项目时恢复一次
  }, [projectId, entity.id]);

  const readLatest = async () => {
    if (reconciliation.kind === 'loading') return;
    setReconciliation({ kind: 'loading' });
    const result = await fetchEntity(projectId, entity.id);
    if (result.kind === 'ok' && result.entity.id === entity.id && result.entity.project_id === projectId) {
      onEntityReloaded(result.entity);
      setReconciliation({ kind: 'ready', entity: result.entity });
      return;
    }
    setReconciliation({
      kind: 'failed',
      detail: result.kind === 'not-found' ? '这条资料已不存在。' : failureText(result),
    });
  };

  const rebaseDraft = () => {
    if (reconciliation.kind !== 'ready') return;
    setDraft((current) => ({
      name: current.name === editBase.name ? reconciliation.entity.name : current.name,
      summary: current.summary === editBase.summary ? reconciliation.entity.summary : current.summary,
    }));
    setEditBase({ name: reconciliation.entity.name, summary: reconciliation.entity.summary });
    setEditRevisionId(reconciliation.entity.revision_id);
    setReconcileRequired(false);
    setReconciliation({ kind: 'idle' });
  };

  useEffect(() => {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      && window.matchMedia('(max-width: 767px)').matches) {
      headingRef.current?.focus({ preventScroll: true });
    }
  }, [entity.id]);

  useEffect(() => {
    let current = true;
    const cognitionGeneration = ++cognitionRequest.current;
    relationshipRequest.current += 1;
    factRequest.current += 1;
    setRelationships({ kind: 'loading' });
    setFacts({ kind: 'loading' });
    setCognitions({ kind: 'loading' });
    setRelationshipPageStart(0);
    setFactPageStart(0);
    setCognitionPageStart(0);
    setActiveRelationshipPhaseId(null);
    setLoadingMoreCognitions(false);
    setLoadingMoreRelationships(false);
    setLoadingMoreFacts(false);
    setRelationshipPageError(null);
    setFactPageError(null);
    const cognitionFilter = entity.kind === 'character'
      ? { knowerEntityId: entity.id }
      : { recordType: 'entity', recordId: entity.id };
    const needsRelationshipData = presentation.sections.relationshipSummary
      || presentation.sections.relationships || presentation.sections.evidence;
    const needsFactData = presentation.sections.relationshipSummary
      || presentation.sections.facts || presentation.sections.evidence;
    void Promise.all([
      needsRelationshipData
        ? fetchRelationships(projectId, { entityId: entity.id, limit: 50, offset: 0 })
        : Promise.resolve({ kind: 'ok' as const, relationships: [], hasMore: false }),
      needsFactData
        ? fetchFacts(projectId, { entityId: entity.id, limit: 50, offset: 0 })
        : Promise.resolve({ kind: 'ok' as const, facts: [], hasMore: false }),
      presentation.sections.cognitions
        ? fetchCognitions(projectId, { ...cognitionFilter, limit: 50, offset: 0 })
        : Promise.resolve({ kind: 'ok' as const, cognitions: [], hasMore: false }),
    ]).then(([relationshipResult, factResult, cognitionResult]) => {
      if (!current) return;
      setRelationships(
        relationshipResult.kind === 'ok'
          ? {
            kind: 'ok', rows: relationshipResult.relationships,
            hasMore: relationshipResult.hasMore ?? false, offset: relationshipResult.relationships.length,
          }
          : { kind: 'failed', detail: failureText(relationshipResult) },
      );
      setFacts(
        factResult.kind === 'ok'
          ? {
            kind: 'ok', rows: factResult.facts,
            hasMore: factResult.hasMore ?? false, offset: factResult.facts.length,
          }
          : { kind: 'failed', detail: failureText(factResult) },
      );
      if (cognitionRequest.current !== cognitionGeneration) return;
      setCognitions(
        cognitionResult.kind === 'ok'
          ? { kind: 'ok', rows: cognitionResult.cognitions, hasMore: cognitionResult.hasMore }
          : { kind: 'failed', detail: failureText(cognitionResult) },
      );
    });
    return () => {
      current = false;
      if (cognitionRequest.current === cognitionGeneration) cognitionRequest.current += 1;
      relationshipRequest.current += 1;
      factRequest.current += 1;
    };
  }, [projectId, entity.id, entity.kind, entity.revision_id, refreshToken,
    presentation.sections.relationshipSummary, presentation.sections.relationships,
    presentation.sections.evidence, presentation.sections.facts, presentation.sections.cognitions]);

  const cognitionFilter = entity.kind === 'character'
    ? { knowerEntityId: entity.id }
    : { recordType: 'entity', recordId: entity.id };

  const loadMoreCognitions = async (): Promise<number | null> => {
    if (cognitions.kind !== 'ok' || !cognitions.hasMore || loadingMoreCognitions) return null;
    const nextStart = cognitions.rows.length;
    const generation = cognitionRequest.current;
    setLoadingMoreCognitions(true);
    const result = await fetchCognitions(projectId, {
      ...cognitionFilter, limit: 50, offset: cognitions.rows.length,
    });
    if (cognitionRequest.current !== generation) return null;
    setLoadingMoreCognitions(false);
    if (result.kind !== 'ok') {
      setCognitions({ kind: 'failed', detail: failureText(result) });
      return null;
    }
    setCognitions((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.cognitions.filter((row) => !current.rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore,
      }
      : current);
    return result.cognitions.length > 0 ? nextStart : null;
  };

  const loadMoreRelationships = async (): Promise<number | null> => {
    if (relationships.kind !== 'ok' || !relationships.hasMore || loadingMoreRelationships) return null;
    const nextStart = relationships.rows.length;
    const generation = relationshipRequest.current;
    setLoadingMoreRelationships(true);
    setRelationshipPageError(null);
    const result = await fetchRelationships(projectId, {
      entityId: entity.id, limit: 50, offset: relationships.offset,
    });
    if (relationshipRequest.current !== generation) return null;
    setLoadingMoreRelationships(false);
    if (result.kind !== 'ok') {
      setRelationshipPageError(failureText(result));
      return null;
    }
    setRelationships((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.relationships.filter((row) => !current.rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.relationships.length,
      }
      : current);
    return result.relationships.length > 0 ? nextStart : null;
  };

  const loadMoreFacts = async (): Promise<number | null> => {
    if (facts.kind !== 'ok' || !facts.hasMore || loadingMoreFacts) return null;
    const nextStart = facts.rows.length;
    const generation = factRequest.current;
    setLoadingMoreFacts(true);
    setFactPageError(null);
    const result = await fetchFacts(projectId, { entityId: entity.id, limit: 50, offset: facts.offset });
    if (factRequest.current !== generation) return null;
    setLoadingMoreFacts(false);
    if (result.kind !== 'ok') {
      setFactPageError(failureText(result));
      return null;
    }
    setFacts((current) => current.kind === 'ok'
      ? {
        kind: 'ok',
        rows: [...current.rows, ...result.facts.filter((row) => !current.rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore ?? false,
        offset: current.offset + result.facts.length,
      }
      : current);
    return result.facts.length > 0 ? nextStart : null;
  };

  const beginRelationship = () => {
    setRelationshipFormOpen(true);
    setRelationshipDirection('source');
    setRelationshipType('');
    setCounterpartQuery('');
    setCounterpartId('');
    setCounterparts({ kind: 'idle' });
    setRelationshipMessage(null);
  };

  const searchCounterparts = async (append = false) => {
    if (counterpartLoadingMore) return;
    const offset = append && counterparts.kind === 'ok' ? counterparts.offset : 0;
    const request = append ? counterpartRequest.current : ++counterpartRequest.current;
    if (append) setCounterpartLoadingMore(true);
    else {
      setCounterparts({ kind: 'loading' });
      setCounterpartId('');
    }
    const result = await fetchEntities(projectId, {
      q: counterpartQuery.trim(), status: 'all', limit: 50, offset,
    });
    if (request !== counterpartRequest.current) return;
    setCounterpartLoadingMore(false);
    if (result.kind !== 'ok') {
      setCounterparts({ kind: 'failed', detail: failureText(result) });
      return;
    }
    setCounterpartNames((current) => ({
      ...current,
      ...Object.fromEntries(result.entities.map((row) => [row.id, row.name])),
    }));
    const candidates = result.entities.filter((row) => row.id !== entity.id);
    setCounterparts((current) => {
      const rows = append && current.kind === 'ok' ? current.rows : [];
      return {
        kind: 'ok',
        rows: [...rows, ...candidates.filter((row) => !rows.some((item) => item.id === row.id))],
        hasMore: result.hasMore ?? false,
        offset: offset + result.entities.length,
      };
    });
  };

  const submitRelationship = async () => {
    if (!counterpartId || !relationshipType || relationshipSaving) return;
    setRelationshipSaving(true);
    setRelationshipMessage(null);
    const args = relationshipDirection === 'source'
      ? { source_entity_id: entity.id, target_entity_id: counterpartId, relation_type: relationshipType }
      : { source_entity_id: counterpartId, target_entity_id: entity.id, relation_type: relationshipType };
    const outcome = await onCreateRelationship(args);
    setRelationshipSaving(false);
    if (outcome === 'ok') {
      setRelationshipMessage('关系已登记，正在重新读取当前资料。');
      setRelationshipFormOpen(false);
      onRelationshipCreated();
    } else {
      setRelationshipMessage(outcome === 'unknown-outcome'
        ? '登记结果未知。请重新读取关系核对后再继续，暂不要重复登记。'
        : '关系未登记，请检查原因并重新尝试。');
    }
  };

  const otherEntityName = (relationship: StoryRelationshipRow) => {
    const otherId = relationship.source_entity_id === entity.id
      ? relationship.target_entity_id
      : relationship.source_entity_id;
    return namesById.get(otherId) ?? counterpartNames[otherId] ?? otherId;
  };

  /** 当前草图「与X（关系类型）」；正文留在对方资料，不复制进摘要。 */
  const otherEntityLabel = (relationship: StoryRelationshipRow) => {
    const name = otherEntityName(relationship);
    return `${name}（${storyRelationTypeLabel(relationship.relation_type, catalogRelationTypes)}）`;
  };

  const authorEntityOptions = [...new Map([
    ...(entityOptions ?? []).map((option) => [option.id, option.label] as const),
    [entity.id, entity.name] as const,
  ])].map(([id, label]) => ({ id, label }));

  const cognitionTargetOptions = [
    ...(facts.kind === 'ok' ? facts.rows.map((row) => {
      const subject = namesById.get(row.subject_entity_id) ?? row.subject_entity_id;
      const object = row.object_entity_id
        ? namesById.get(row.object_entity_id) ?? row.object_entity_id
        : row.object_value || '（无对象）';
      return {
        value: cognitionTargetKey('fact', row.id),
        label: `事实 · ${subject} ${row.predicate} ${object}`,
      };
    }) : []),
    ...(relationships.kind === 'ok' ? relationships.rows.map((row) => ({
      value: cognitionTargetKey('relationship', row.id),
      label: `关系 · ${otherEntityName(row)} · ${storyRelationTypeLabel(row.relation_type, catalogRelationTypes)}`,
    })) : []),
    ...(neighbours?.threads ?? []).map((row) => ({
      value: cognitionTargetKey('thread', row.id),
      label: `故事线 · ${row.label}`,
    })),
  ];
  const editingCognitionRow = cognitionEditorId !== null && cognitionEditorId !== 'new' && cognitions.kind === 'ok'
    ? cognitions.rows.find((row) => row.id === cognitionEditorId) ?? null
    : null;
  const cognitionTargetChoices = editingCognitionRow
    && !cognitionTargetOptions.some((option) => option.value === cognitionTargetKey(editingCognitionRow.record_type, editingCognitionRow.record_id))
    ? [
      ...cognitionTargetOptions,
      {
        value: cognitionTargetKey(editingCognitionRow.record_type, editingCognitionRow.record_id),
        label: `当前记录 · ${COGNITION_RECORD_TYPE_LABELS[editingCognitionRow.record_type] ?? '相关资料'}`,
      },
    ]
    : cognitionTargetOptions;
  const factEntityOptionsById = new Map([
    ...authorEntityOptions.map((option) => [option.id, option.label] as const),
    ...[factDraft.subjectEntityId, factDraft.objectEntityId]
      .filter((id) => id !== '' && !authorEntityOptions.some((option) => option.id === id))
      .map((id) => [id, namesById.get(id) ?? `资料 ${id}`] as const),
  ]);
  const cognitionPositionOptions = cognitionPositions.kind === 'ok'
    ? cognitionPositions.rows
    : [];
  const selectedCognitionPositionIds = [cognitionDraft.fromPositionId, cognitionDraft.untilPositionId]
    .filter((id) => id !== '' && !cognitionPositionOptions.some((position) => position.id === id));
  const cognitionKnowerOptions = [...new Map([
    ...authorEntityOptions.map((option) => [option.id, option.label] as const),
    ...(cognitionDraft.knowerEntityId !== '' && !authorEntityOptions.some((option) => option.id === cognitionDraft.knowerEntityId)
      ? [[cognitionDraft.knowerEntityId, namesById.get(cognitionDraft.knowerEntityId) ?? `人物 ${cognitionDraft.knowerEntityId}`] as const]
      : []),
  ])];

  const beginFactCreate = () => {
    setFactDraft({
      subjectEntityId: entity.id, predicate: '', objectMode: 'literal', objectEntityId: '', objectValue: '',
      status: 'active', confidence: 'confirmed', notes: '',
    });
    setFactEditorError(null);
    setFactEditorNotice(null);
    setFactEditorId('new');
  };

  const beginFactEdit = (row: StoryFactRow) => {
    setFactDraft({
      subjectEntityId: row.subject_entity_id,
      predicate: row.predicate,
      objectMode: row.object_entity_id ? 'entity' : 'literal',
      objectEntityId: row.object_entity_id ?? '',
      objectValue: row.object_value ?? '',
      status: row.status,
      confidence: row.confidence,
      notes: row.notes,
    });
    setFactEditorError(null);
    setFactEditorNotice(null);
    setFactEditorId(row.id);
  };

  const submitFactEdit = async () => {
    if (factEditorId === null || factSaving) return;
    const predicate = factDraft.predicate.trim();
    const objectEntityId = factDraft.objectMode === 'entity' ? factDraft.objectEntityId : '';
    const objectValue = factDraft.objectMode === 'literal' ? factDraft.objectValue.trim() : '';
    if (!factDraft.subjectEntityId || !predicate || (!objectEntityId && !objectValue)) return;
    const existing = factEditorId === 'new' || facts.kind !== 'ok'
      ? null
      : facts.rows.find((row) => row.id === factEditorId) ?? null;
    if (factEditorId !== 'new' && !existing) {
      setFactEditorError('这条事实已经不在当前列表中，请重新读取后再编辑。');
      return;
    }
    setFactSaving(true);
    setFactEditorError(null);
    const result = existing
      ? await patchFact(projectId, existing.id, {
        subject_entity_id: factDraft.subjectEntityId,
        predicate,
        object_entity_id: objectEntityId || null,
        object_value: objectValue || null,
        status: factDraft.status,
        confidence: factDraft.confidence,
        notes: factDraft.notes,
      }, existing.revision_id)
      : await createFact(projectId, {
        subject_entity_id: factDraft.subjectEntityId,
        predicate,
        ...(objectEntityId ? { object_entity_id: objectEntityId } : {}),
        ...(objectValue ? { object_value: objectValue } : {}),
        status: factDraft.status,
        confidence: factDraft.confidence,
        notes: factDraft.notes,
      });
    setFactSaving(false);
    if (result.kind === 'ok') {
      setFactEditorId(null);
      setFactEditorNotice('事实已保存，正在重新读取。');
      onRelationshipCreated();
      return;
    }
    setFactEditorError(`事实未保存：${storyWriteFailureText(result)}`);
    if (result.kind === 'unknown-outcome' || result.kind === 'not-found'
      || (result.kind === 'refused' && result.code === 'revision_conflict')) {
      setFactEditorId(null);
      setFactEditorNotice(result.kind === 'unknown-outcome'
        ? '保存结果未知，已重新读取；核对结果后再继续。'
        : '事实版本已变化，已重新读取；请核对后再继续。');
      onRelationshipCreated();
    }
  };

  const beginCognitionCreate = () => {
    const firstTarget = cognitionTargetOptions[0]?.value ?? '';
    setCognitionDraft({
      knowerEntityId: entity.id, target: firstTarget, stance: 'knows', content: '',
      fromPositionId: '', untilPositionId: '',
    });
    setCognitionEditorError(null);
    setCognitionEditorNotice(null);
    setCognitionEditorId('new');
  };

  const beginCognitionEdit = (row: StoryCognitionRow) => {
    setCognitionDraft({
      knowerEntityId: row.knower_entity_id,
      target: cognitionTargetKey(row.record_type, row.record_id),
      stance: row.stance,
      content: row.content,
      fromPositionId: row.from_position_id ?? '',
      untilPositionId: row.until_position_id ?? '',
    });
    setCognitionEditorError(null);
    setCognitionEditorNotice(null);
    setCognitionEditorId(row.id);
  };

  const submitCognitionEdit = async () => {
    if (cognitionEditorId === null || cognitionSaving) return;
    const target = parseCognitionTarget(cognitionDraft.target);
    if (!target || !cognitionDraft.stance) return;
    const existing = cognitionEditorId === 'new' || cognitions.kind !== 'ok'
      ? null
      : cognitions.rows.find((row) => row.id === cognitionEditorId) ?? null;
    if (cognitionEditorId !== 'new' && !existing) {
      setCognitionEditorError('这条认知已经不在当前列表中，请重新读取后再编辑。');
      return;
    }
    setCognitionSaving(true);
    setCognitionEditorError(null);
    const values = {
      knower_entity_id: entity.kind === 'character' ? entity.id : cognitionDraft.knowerEntityId,
      record_type: target.recordType,
      record_id: target.recordId,
      stance: cognitionDraft.stance,
      content: cognitionDraft.content.trim(),
      from_position_id: cognitionDraft.fromPositionId || null,
      until_position_id: cognitionDraft.untilPositionId || null,
    };
    const result = existing
      ? await patchStoryCognition(projectId, existing.id, values, existing.revision_id, existing.updated_at)
      : await createStoryCognition(projectId, values);
    setCognitionSaving(false);
    if (result.kind === 'ok') {
      setCognitionEditorId(null);
      setCognitionEditorNotice('人物认知已保存，正在重新读取。');
      onRelationshipCreated();
      return;
    }
    setCognitionEditorError(`人物认知未保存：${storyWriteFailureText(result)}`);
    if (result.kind === 'unknown-outcome' || result.kind === 'not-found'
      || (result.kind === 'refused' && result.code === 'revision_conflict')) {
      setCognitionEditorId(null);
      setCognitionEditorNotice(result.kind === 'unknown-outcome'
        ? '保存结果未知，已重新读取；核对结果后再继续。'
        : '认知版本已变化，已重新读取；请核对后再继续。');
      onRelationshipCreated();
    }
  };

  const relationshipRows = relationships.kind === 'ok' ? relationships.rows : [];
  const visibleRelationships = activeRelationshipPhaseId
    ? relationshipRows.filter((row) => row.id === activeRelationshipPhaseId)
    : relationshipRows.slice(relationshipPageStart, relationshipPageStart + ENTITY_DETAIL_RESULT_PAGE_SIZE);
  const visibleCognitions = cognitions.kind === 'ok'
    ? cognitions.rows.slice(cognitionPageStart, cognitionPageStart + ENTITY_DETAIL_RESULT_PAGE_SIZE)
    : [];
  const visibleFacts = facts.kind === 'ok'
    ? facts.rows.slice(factPageStart, factPageStart + ENTITY_DETAIL_RESULT_PAGE_SIZE)
    : [];

  useEffect(() => {
    if (relationships.kind !== 'ok') return;
    const known = new Set(namesById.keys());
    const unknown = [
      ...new Set(relationships.rows.flatMap((row) => [row.source_entity_id, row.target_entity_id])),
    ]
      .filter((id) => !known.has(id) && counterpartNames[id] === undefined)
      .slice(0, 20);
    if (unknown.length === 0) return;
    let live = true;
    void Promise.all(
      unknown.map(async (id) => {
        const result = await fetchEntity(projectId, id);
        return result.kind === 'ok' ? ([id, result.entity.name] as const) : null;
      }),
    ).then((rows) => {
      if (!live) return;
      const found = rows.filter((row): row is readonly [string, string] => row !== null);
      if (found.length === 0) return;
      setCounterpartNames((current) => ({ ...current, ...Object.fromEntries(found.map(([id, name]) => [id, name])) }));
    });
    return () => {
      live = false;
    };
  }, [relationships, namesById, counterpartNames, projectId]);

  useEffect(() => {
    let live = true;
    setNeighbours(null);
    void fetchStoryGraph(projectId, { mode: 'focus', focusType: 'entity', focusId: entity.id, depth: 1 }).then(
      (result) => {
        if (!live || result.kind !== 'ok') return;
        const chapters = result.graph.nodes.filter((node) => node.type === 'chapter').map((node) => node.label);
        const threads = result.graph.nodes
          .filter((node) => node.type === 'thread')
          .map((node) => ({ id: node.id, label: node.label, status: node.status }));
        setNeighbours({ chapters, threads });
      },
    );
    return () => {
      live = false;
    };
  }, [projectId, entity.id, refreshToken]);

  useEffect(() => {
    if (cognitionEditorId === null) return;
    let live = true;
    const generation = ++cognitionPositionRequest.current;
    setCognitionPositions({ kind: 'loading' });
    setLoadingMoreCognitionPositions(false);
    setCognitionPositionsPageError(null);
    void fetchStoryPositions(projectId, { limit: 100, offset: 0 }).then((result) => {
      if (!live) return;
      setCognitionPositions(result.kind === 'ok'
        ? { kind: 'ok', rows: result.positions, hasMore: result.hasMore ?? false }
        : { kind: 'failed', detail: failureText(result) });
    });
    return () => {
      live = false;
      if (cognitionPositionRequest.current === generation) cognitionPositionRequest.current += 1;
    };
  }, [projectId, cognitionEditorId]);

  const loadMoreCognitionPositions = async () => {
    if (cognitionPositions.kind !== 'ok' || !cognitionPositions.hasMore || loadingMoreCognitionPositions) return;
    const generation = cognitionPositionRequest.current;
    setLoadingMoreCognitionPositions(true);
    const result = await fetchStoryPositions(projectId, {
      limit: 100, offset: cognitionPositions.rows.length,
    });
    if (cognitionPositionRequest.current !== generation) return;
    setLoadingMoreCognitionPositions(false);
    if (result.kind === 'ok') {
      setCognitionPositions((current) => current.kind === 'ok'
        ? { kind: 'ok', rows: [...current.rows, ...result.positions], hasMore: result.hasMore ?? false }
        : current);
      setCognitionPositionsPageError(null);
    } else {
      setCognitionPositionsPageError(failureText(result));
    }
  };

  /** 原文证据汇总：关系与事实两边登记的 evidence 合起来，按"有来源的在前"取最近一条。 */
  const evidenceRows = [
    ...(relationships.kind === 'ok' ? relationships.rows : []),
    ...(facts.kind === 'ok' ? facts.rows : []),
  ].flatMap((row) =>
    (Array.isArray(row.evidence) ? row.evidence : []).flatMap((item) => {
      const evidence = (item ?? {}) as Record<string, unknown>;
      const source = typeof evidence.source === 'string' ? evidence.source : '';
      if (source === '') return [];
      return [{
        source,
        locator: typeof evidence.locator === 'string' ? evidence.locator : '',
        quote: typeof evidence.quote === 'string' ? evidence.quote : '',
      }];
    }),
  );
  const associationMeta = relationships.kind === 'ok'
    ? `${relationships.hasMore || relationships.offset > 0 ? '已读 ' : ''}${relationships.rows.length} 条关联`
    : relationships.kind === 'failed' ? '关联读取失败'
      : relationships.kind === 'loading' ? '关联读取中' : '关联未读取';
  const evidenceMeta = relationships.kind === 'failed' || facts.kind === 'failed'
    ? '证据未完整读取'
    : relationships.kind === 'ok' && facts.kind === 'ok'
      ? `${relationships.hasMore || facts.hasMore || relationships.offset > 0 || facts.offset > 0 ? '已读 ' : ''}${evidenceRows.length} 条证据`
      : relationships.kind === 'loading' || facts.kind === 'loading' ? '证据读取中' : '证据未读取';
  const materialFieldsSection = !presentation.readOnlyCompatibility ? (
    <MaterialFieldsSection
      defaultExpanded
      compactRead
      projectId={projectId}
      entity={entity}
      onEntityReloaded={onEntityReloaded}
      materialTypeKey={materialTypeId ?? undefined}
      // 面板刷新与“候选建议建了字段”的本地刷新令牌都要传下去。
      refreshToken={refreshToken + materialFieldsRefresh}
    />
  ) : null;

  return (
    <MaterialEditActionsContext.Provider value={registerEditAction}>
    <aside
      aria-label={`${entity.name}详情`}
      className="@container/detail flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-card bg-surface"
      data-testid="story-entity-detail"
    >
      <div className="min-h-0 flex-1 overflow-auto" data-testid="entity-detail-content">
      {/* 卡头（Figma 204）：形象图槽位在左，名字与两枚徽章同一行，简介在下一行，
          右侧只留两个动作 —— 编辑 与 ⋯。来源文档与局部图都收进 ⋯ 里。 */}
      <header className="relative grid shrink-0 grid-cols-[auto_minmax(0,1fr)] items-start gap-x-4 gap-y-2 p-4 @min-[32rem]/detail:grid-rows-[min-content_1fr] @min-[32rem]/detail:p-6">
        <div className="@min-[32rem]/detail:row-span-2">
          <EntityAssetSlot
          initial={entity.name.slice(0, 1)}
          projectId={projectId}
          recordType="entity"
          recordId={entity.id}
          entityKind={entity.kind}
          refreshToken={refreshToken}
          />
        </div>
        <div className="min-w-0 @min-[32rem]/detail:pr-40">
          {editing ? (
            <EntityEditorFields
              kind={entity.kind}
              name={draft.name}
              summary={draft.summary}
              onNameChange={(name) => setDraft((current) => ({ ...current, name }))}
              onSummaryChange={(summary) => setDraft((current) => ({ ...current, summary }))}
            />
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <h2
                  ref={headingRef}
                  tabIndex={-1}
                  className="truncate text-display font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  title={entity.name}
                >
                  {entity.name}
                </h2>
                <span
                  data-testid="entity-kind-badge"
                  className="inline-flex h-[22px] items-center rounded-chip bg-accent-tint px-2 text-meta leading-[16.5px] text-accent-ink"
                >
                  {kindLabel ?? entity.kind}
                </span>
                <span
                  data-testid="entity-status-badge"
                  className={`inline-flex h-[22px] items-center rounded-chip px-2 text-meta leading-[16.5px] ${
                    entity.status === 'active' ? 'bg-green-tint text-green' : 'bg-inset text-ink-2'
                  }`}
                >
                  {storyEntityStatusLabel(entity.status)}
                </span>
              </div>
            </>
          )}
        </div>
        {!editing ? (
          <div className="col-span-2 flex min-w-0 flex-col gap-2 @min-[32rem]/detail:col-span-1 @min-[32rem]/detail:col-start-2">
            <p
              id={`entity-summary-${entity.id}`}
              data-testid="entity-summary"
              className={`max-w-prose whitespace-pre-line break-words text-body leading-7 text-ink ${entity.summary.length > 180 && !summaryExpanded ? 'line-clamp-3' : ''}`}
            >{entity.summary || '暂无简介'}</p>
            {entity.summary.length > 180 ? (
              <Button size="xs" variant="quiet" className="self-start" aria-expanded={summaryExpanded}
                aria-controls={`entity-summary-${entity.id}`} onClick={() => setSummaryExpanded((value) => !value)}>
                {summaryExpanded ? '收起简介' : '展开简介'}
              </Button>
            ) : null}
          </div>
        ) : null}
        <div className="col-span-2 flex items-center justify-end gap-1 @min-[32rem]/detail:absolute @min-[32rem]/detail:top-6 @min-[32rem]/detail:right-6">
              {!presentation.readOnlyCompatibility ? (
                <>
                  {!editing ? <Button size="sm" variant="quiet" aria-label="编辑资料" onClick={beginEdit}>编辑简介</Button> : null}
                  <ProjectSelect
                    label="选择编辑内容"
                    ariaLabel="选择编辑内容"
                    labelClassName="sr-only"
                    className="w-8! shrink-0"
                    triggerClassName="h-8 w-8! min-w-0! gap-0 px-1"
                    placeholder=""
                    value={null}
                    options={[
                      { id: 'summary', label: '名称与简介' },
                      ...(presentation.profileEditor && !presentation.readOnlyCompatibility ? [{ id: 'profile', label: '详细设定', disabled: !editActions.profile }] : []),
                      { id: 'attributes', label: '扩展属性', disabled: !editActions.attributes },
                    ]}
                    onChange={(target) => {
                      if (target === 'summary') beginEdit();
                      else if (target === 'profile' || target === 'attributes') {
                        setDetailView('profile');
                        editActions[target]?.();
                      }
                    }}
                  />
                </>
              ) : null}
          {editing ? null : (
            <>
              <div className="relative">
                <Button
                  size="sm"
                  variant="quiet"
                  aria-label="更多"
                  aria-expanded={moreOpen}
                  aria-haspopup="menu"
                  onClick={() => setMoreOpen((open) => !open)}
                >
                  <MoreHoriz className="size-4" aria-hidden />
                </Button>
                {moreOpen ? (
                  <div
                    role="menu"
                    aria-label="更多"
                    className="absolute top-8 right-0 z-30 w-48 rounded-control border border-line bg-surface p-1 shadow-overlay"
                  >
                    <button
                      type="button"
                      role="menuitem"
                      aria-expanded={graphOpen}
                      aria-controls={`story-graph-${entity.id}`}
                      onClick={() => {
                        setGraphOpen((open) => !open);
                        setMoreOpen(false);
                      }}
                      className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
                    >
                      {graphOpen ? '收起局部图' : '查看局部图'}
                    </button>
                    {sourcePath ? (
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          onOpenSource(sourcePath);
                          setMoreOpen(false);
                        }}
                        className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
                      >
                        打开 {sourcePath}
                      </button>
                    ) : null}
                    <div role="separator" className="my-1 border-t border-line" />
                    <EntityDeletionAction
                      projectId={projectId}
                      entity={entity}
                      onEntityReloaded={onEntityReloaded}
                      onDeleted={onDeleteEntity}
                    />
                  </div>
                ) : null}
              </div>
            </>
          )}
        </div>
      </header>

      {!presentation.readOnlyCompatibility ? (
        <nav aria-label="资料内容" className="mx-4 mb-2 flex gap-1 border-b border-line-soft pb-2 md:mx-6">
          {([{ id: 'profile', label: '设定' }, { id: 'story', label: '故事关联' }] as const).map((view) => (
            <button
              key={view.id}
              type="button"
              aria-pressed={detailView === view.id}
              aria-controls={`entity-${view.id}-${entity.id}`}
              onClick={() => setDetailView(view.id)}
              className={`min-h-9 rounded-control px-3 text-ui font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                detailView === view.id ? 'bg-hover-2 text-ink' : 'text-ink-2 hover:bg-hover hover:text-ink'
              }`}
            >
              {view.label}
            </button>
          ))}
        </nav>
      ) : null}
      <div className="px-4 pb-4 text-ui md:px-6 md:pb-6">
        {graphOpen ? (
          <div id={`story-graph-${entity.id}`}>
            <StoryGraphPanel
              key={`${projectId}:${entity.id}`}
              projectId={projectId}
              initialFocus={{ id: entity.id, type: 'entity', label: entity.name }}
              onOpenEntity={onOpenEntity}
            />
          </div>
        ) : null}
      {/* Keep both views mounted so switching never discards an author's draft. */}
      <div id={`entity-profile-${entity.id}`} hidden={detailView !== 'profile'} className="space-y-5">
        {materialFieldsSection}
        {presentation.profileEditor === 'world_rule' ? (
          <WorldRuleProfileEditor
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.profileEditor === 'world_rule' ? (
          <WorldRuleBindingSection
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.profileEditor === 'character' ? (
          <CharacterProfileEditor
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.profileEditor === 'world' ? (
          <WorldProfileEditor
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.sections.worldRuleOwnershipSummary ? (
          <WorldRuleOwnershipSummary
            projectId={projectId}
            world={entity}
            onOpenEntity={onOpenEntity}
          />
        ) : null}
        {presentation.profileEditor === 'organization' ? (
          <OrganizationProfileEditor
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.profileEditor === 'faction' ? (
          <FactionProfileEditor
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.profileEditor === 'place' ? (
          <PlaceProfileEditor
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.profileEditor === 'term' ? (
          <TermProfileEditor
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.profileEditor === 'object' ? (
          <ObjectProfileEditor
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
          />
        ) : null}
        {presentation.profileEditor === 'specialized_compatibility' ? (
          <section aria-label="专用资料兼容提示" className="rounded-chip border border-line bg-inset px-3 py-2.5">
            <h3 className="text-ui font-medium text-ink">旧版{presentation.legacyEntry}记录</h3>
            <p className="mt-1 text-ui text-ink-2">
              这条资料保留用于读取旧项目，不再通过通用资料编辑。请在{presentation.legacyEntry}专用区域新增或维护；删除仍可从右上角更多菜单操作。
            </p>
            {legacyManager && legacyManagerActionLabel ? (
              <Button
                size="sm"
                className="mt-2"
                onClick={() => onOpenLegacyManager(legacyManager)}
              >
                {legacyManagerActionLabel}
              </Button>
            ) : null}
          </section>
        ) : null}
        {editing && reconcileRequired ? (
          <section aria-label="资料版本冲突处理" className="rounded-chip border border-line-strong bg-surface p-2">
            <p className="text-ui text-ink-2">保存未确认。草稿仍保留；先读取服务器版本，再明确选择是否用它作为新版本基础。</p>
            {reconciliation.kind === 'failed' ? <p role="alert" className="mt-1 text-ui text-red">读取失败：{reconciliation.detail}</p> : null}
            {reconciliation.kind === 'ready' ? (
              <div className="mt-2 rounded-chip border border-line bg-inset p-2 text-ui">
                <p>服务器最新版：{reconciliation.entity.summary || '（暂无简介）'}</p>
                <p className="mt-1">你的草稿：{draft.summary || '（暂无简介）'}</p>
                <p className="mt-1 text-ink-3">服务器版本号：{reconciliation.entity.revision_id}</p>
                <Button size="sm" className="mt-2" onClick={rebaseDraft}>保留草稿并基于最新版继续</Button>
              </div>
            ) : null}
            <Button
              size="sm"
              variant="ghost"
              className="mt-2"
              disabled={reconciliation.kind === 'loading'}
              onClick={() => void readLatest()}
            >
              {reconciliation.kind === 'loading' ? '正在读取…' : '读取服务器最新版'}
            </Button>
          </section>
        ) : null}
        {/* 常用设定（Figma 204）：这一条资料自己写着的键值行。没有就不画这一块。 */}
        {metadataRows.length > 0 ? (
          <section aria-label="常用设定" data-testid="entity-settings-rows">
            <h3 className="text-ui text-ink-3">常用设定</h3>
            <dl className="mt-2 text-ui">
              {metadataRows.map(([key, value]) => (
                <div key={key} className="flex min-h-11 gap-4 border-b border-line-soft py-3">
                  <dt className="w-16 shrink-0 text-ink-2 md:w-30">{key}</dt>
                  <dd className="min-w-0 flex-1 break-words">{value}</dd>
                </div>
              ))}
            </dl>
          </section>
        ) : null}

        {/* 资料候选（AM22）：Agent 暂存的候选，只有作者勾选并采用才会写入。 */}
        {!presentation.readOnlyCompatibility ? (
          <MaterialCandidatePreview
            projectId={projectId}
            entity={entity}
            onEntityReloaded={onEntityReloaded}
            materialTypeKey={materialTypeId ?? undefined}
            onFieldsChanged={() => setMaterialFieldsRefresh((token) => token + 1)}
          />
        ) : null}
      </div>
      <div id={`entity-story-${entity.id}`} hidden={detailView !== 'story'} className="space-y-4">
        <p className="py-2 text-ui text-ink-2">查看这条资料与人物、章节和情节的联系。</p>
        {/* 关联四行式（Figma 204）：关系 / 关联章节 / 事实 / 故事线。
            下面是可编辑的明细 —— 摘要是作者的"一眼看清"，不是把明细换掉。 */}
       {presentation.sections.relationshipSummary ? <section aria-label="关联" data-testid="entity-relations-summary">
         <h3 className="text-ui text-ink-3">关联</h3>
          <dl className="mt-2 text-ui">
            <div className="flex min-h-11 min-w-0 items-start gap-4 border-b border-line-soft py-3">
              <dt className="w-16 shrink-0 text-ink-2 md:w-30">关系</dt>
              <dd className="min-w-0 flex-1 break-words text-ui text-ink">
                {relationships.kind === 'ok' ? relationships.rows.length : '—'} 条
                {relationships.kind === 'ok' && relationships.rows.length > 0 ? (
                  <span>
                    {' 与'}
                    {[...new Set(relationships.rows.map((row) => otherEntityLabel(row)))].slice(0, 4).join('、')}
                  </span>
                ) : null}
              </dd>
            </div>
            <div className="flex min-h-11 min-w-0 items-start gap-4 border-b border-line-soft py-3">
              <dt className="w-16 shrink-0 text-ink-2 md:w-30">关联章节</dt>
              <dd className="flex min-w-0 flex-1 flex-wrap items-center gap-2 break-words text-ui text-ink">
                <span className="min-w-0 flex-1 basis-full md:basis-auto">
                  {neighbours === null ? '读取中…' : `${neighbours.chapters.length} 处`}
                  {neighbours && neighbours.chapters.length > 0 ? (
                    <span> 最近：{neighbours.chapters.slice(0, 2).join('、')}</span>
                  ) : null}
                </span>
                <Button size="xs" variant="quiet" className={STORY_SECTION_ACTION_CLASS} onClick={() => onEditStoryline()}>
                  在故事线中管理章节关联
                </Button>
              </dd>
            </div>
            <div className="flex min-h-11 min-w-0 items-start gap-4 border-b border-line-soft py-3">
              <dt className="w-16 shrink-0 text-ink-2 md:w-30">事实</dt>
              <dd className="min-w-0 flex-1 break-words text-ui text-ink">
                {facts.kind === 'ok' ? `${facts.rows.length} 条` : '—'}
                {facts.kind === 'ok' && facts.rows.length > 0 ? (
                  <span>
                    {' '}
                    {facts.rows.filter((row) => row.status === 'active').length} 条已确认、
                    {facts.rows.filter((row) => row.status !== 'active').length} 条待核实
                  </span>
                ) : null}
              </dd>
            </div>
            <div className="flex min-h-11 min-w-0 items-start gap-4 border-b border-line-soft py-3">
              <dt className="w-16 shrink-0 text-ink-2 md:w-30">故事线</dt>
              <dd className="flex min-w-0 flex-1 flex-wrap items-center gap-2 break-words text-ui text-ink">
                <span className="min-w-0 flex-1 basis-full md:basis-auto">
                  {neighbours === null ? '读取中…' : `${neighbours.threads.length} 条`}
                  {neighbours && neighbours.threads.length > 0 ? (
                    <span>
                      {' '}
                      {neighbours.threads
                        .slice(0, 3)
                        .map((thread) => `${thread.label} · ${storyThreadStatusLabel(thread.status)}`)
                        .join('、')}
                    </span>
                  ) : null}
                </span>
                {neighbours?.threads.slice(0, 3).length ? (
                  <div className="ml-auto flex shrink-0 flex-wrap items-center justify-end gap-1">
                    {neighbours.threads.slice(0, 3).map((thread) => (
                      <Button
                        key={thread.id}
                        size="xs"
                        variant="quiet"
                        className={STORY_SECTION_ACTION_CLASS}
                        aria-label={`编辑故事线 ${thread.label}`}
                        onClick={() => onEditStoryline(thread.id)}
                      >
                        编辑「{thread.label}」
                      </Button>
                    ))}
                  </div>
                ) : null}
                {neighbours?.threads.length === 0 ? (
                  <Button size="xs" variant="quiet" className={STORY_SECTION_ACTION_CLASS} onClick={() => onEditStoryline()}>
                    打开故事线
                  </Button>
                ) : null}
              </dd>
            </div>
          </dl>
        </section> : null}

        {/* 原文证据（Figma 204）：一条汇总行 —— 有几条、最近一条在哪，以及跳过去的入口。 */}
        {presentation.sections.evidence ? <section aria-label="原文证据" data-testid="entity-evidence-row" className="border-b border-line-soft py-3">
          <div className="flex min-h-5 items-start gap-4 text-ui">
            <span className="w-16 shrink-0 text-ink-2 md:w-30">原文证据</span>
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
            <span>{evidenceRows.length} 条</span>
            <span className="min-w-0 break-words text-ink-2">
              {evidenceRows.length > 0
                ? `最近 ${evidenceRows[0].source}${evidenceRows[0].locator ? ` ${evidenceRows[0].locator}` : ''}`
                : '还没有登记原文证据'}
            </span>
            {evidenceRows.length > 0 && evidenceRows[0].source ? (
              <button
                type="button"
                onClick={() => onOpenSource(evidenceRows[0].source)}
                className="ml-auto shrink-0 text-accent-ink underline"
              >
                定位到原文
              </button>
            ) : null}
            </div>
          </div>
        </section> : null}

        {presentation.sections.relationships ? <section aria-label="关联人物与地点" className="border-t border-line pt-3">
          <div className="flex items-center gap-2">
            <h3 className="min-w-0 flex-1 font-medium">关联人物与地点</h3>
            {!relationshipFormOpen ? (
              <Button size="xs" variant="quiet" className={STORY_SECTION_ACTION_CLASS} onClick={beginRelationship}>
                登记一条关系
              </Button>
            ) : null}
          </div>
          {relationships.kind === 'loading' ? <p role="status" className="mt-1 text-ui text-ink-3">读取关系中…</p> : null}
          {relationships.kind === 'failed' ? <p role="status" className="mt-1 text-ui text-red">关系读不到：{relationships.detail}</p> : null}
          {relationships.kind === 'ok' && relationships.rows.length === 0 ? (
            <p className="mt-1 text-ui text-ink-3">还没有登记关联关系。</p>
          ) : null}
          {relationships.kind === 'ok' ? (
            <ul className="mt-1 space-y-2">
              {visibleRelationships.map((row) => (
                <RelationshipCard
                  key={`${row.id}:${refreshToken}`}
                  projectId={projectId}
                  relationship={row}
                  relationTypes={catalogRelationTypes}
                  refreshToken={refreshToken}
                  phasesExpanded={activeRelationshipPhaseId === row.id}
                  onPhasesExpandedChange={(expanded) => setActiveRelationshipPhaseId(expanded ? row.id : null)}
                  otherName={otherEntityName(row)}
                  namesById={namesById}
                  entityOptions={authorEntityOptions}
                  onSave={onUpdateRelationship}
                  onSaved={onRelationshipCreated}
                />
              ))}
            </ul>
          ) : null}
          {relationshipPageError ? <p role="alert" className="mt-1 text-ui text-red">后续关系读不到：{relationshipPageError}</p> : null}
          {relationships.kind === 'ok' && activeRelationshipPhaseId === null ? <StoryResultPagination
            label="关系"
            start={relationshipPageStart}
            count={relationships.rows.length}
            pageSize={ENTITY_DETAIL_RESULT_PAGE_SIZE}
            hasMore={relationships.hasMore}
            loading={loadingMoreRelationships}
            onPageStartChange={setRelationshipPageStart}
            onLoadMore={async () => {
              const nextStart = await loadMoreRelationships();
              return nextStart === null ? null : Math.floor(nextStart / ENTITY_DETAIL_RESULT_PAGE_SIZE) * ENTITY_DETAIL_RESULT_PAGE_SIZE;
            }}
          /> : null}
          {relationshipFormOpen ? (
            <div aria-label="新增关系表单" className="mt-2 rounded-chip border border-line bg-surface p-2">
              <div className="flex flex-wrap items-end gap-2">
                <ProjectTextField
                  label="搜索另一端资料"
                  ariaLabel="搜索另一端资料"
                  className="min-w-0 flex-1"
                  value={counterpartQuery}
                  onChange={setCounterpartQuery}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') {
                      event.preventDefault();
                      void searchCounterparts();
                    }
                  }}
                  placeholder="按名称或简介搜索"
                />
                <Button size="sm" variant="ghost" onClick={() => void searchCounterparts()}>搜索另一端</Button>
              </div>
              {counterparts.kind === 'loading' ? <p role="status" className="mt-1 text-ui text-ink-3">正在搜索资料…</p> : null}
              {counterparts.kind === 'failed' ? <p role="alert" className="mt-1 text-ui text-red">候选资料读不到：{counterparts.detail}</p> : null}
              <div className="mt-2 grid gap-2 sm:grid-cols-3">
                <ProjectSelect
                  label="关系另一端"
                  ariaLabel="关系另一端"
                  value={counterpartId}
                  placeholder="选择另一端"
                  disabled={counterparts.kind !== 'ok' || counterparts.rows.length === 0}
                  options={counterparts.kind === 'ok' ? counterparts.rows.map((row) => ({
                    id: row.id, label: `${row.name} · ${storyEntityKindLabel(row.kind)}`,
                  })) : []}
                  onChange={(id) => setCounterpartId(id ?? '')}
                />
                <div className="min-w-0">
                  <div className="flex flex-wrap items-end gap-2">
                    <ProjectSelect
                      label="关系类型"
                      ariaLabel="关系类型"
                      className="min-w-[140px] flex-1"
                      value={relationshipType}
                      placeholder="选择类型"
                      options={availableRelationshipTypes.map((type) => ({
                        id: type.id, label: storyRelationTypeLabel(type.id, catalogRelationTypes),
                      }))}
                      onChange={(id) => setRelationshipType(id ?? '')}
                    />
                    <RelationTypeManager
                      projectId={projectId}
                      types={catalogRelationTypes}
                      onTypesChange={setCatalogRelationTypes}
                    />
                  </div>
                  {counterpartId && !availableRelationshipTypes.length ? (
                    <p className="mt-1 text-meta text-ink-3">当前两个端点没有可用关系类型；可以调整目录或端点位置。</p>
                  ) : null}
                </div>
                <ProjectSelect
                  label="当前资料在关系中的位置"
                  ariaLabel="当前资料在关系中的位置"
                  value={relationshipDirection}
                  options={[
                    { id: 'source', label: '当前资料是起点' },
                    { id: 'target', label: '当前资料是终点' },
                  ]}
                  onChange={(direction) => setRelationshipDirection((direction ?? 'source') as 'source' | 'target')}
                />
              </div>
              {counterparts.kind === 'ok' && counterparts.hasMore ? (
                <Button
                  size="sm"
                  variant="ghost"
                  className="mt-2"
                  disabled={counterpartLoadingMore}
                  onClick={() => void searchCounterparts(true)}
                >
                  {counterpartLoadingMore ? '正在读取…' : '加载更多候选'}
                </Button>
              ) : null}
              {counterparts.kind === 'ok' && counterparts.rows.length === 0 ? (
                <p className="mt-1 text-ui text-ink-3">没有匹配的另一端资料，请调整搜索词。</p>
              ) : null}
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Button size="sm" disabled={!counterpartId || !relationshipType || relationshipSaving} onClick={() => void submitRelationship()}>
                  {relationshipSaving ? '正在登记…' : '确认登记关系'}
                </Button>
                <Button size="sm" variant="ghost" disabled={relationshipSaving} onClick={() => setRelationshipFormOpen(false)}>取消</Button>
                {relationshipMessage ? <p role="status" className="text-ui text-ink-2">{relationshipMessage}</p> : null}
                {!catalogRelationTypes.length ? <p role="alert" className="text-ui text-red">关系类型清单不可用，暂时不能登记。</p> : null}
              </div>
            </div>
          ) : null}
        </section> : null}

        {presentation.sections.facts && activeRelationshipPhaseId === null ? <section aria-label="相关事实">
          <div className="flex items-center gap-2">
            <h3 className="min-w-0 flex-1 font-medium">相关事实</h3>
            <Button size="xs" variant="quiet" className={STORY_SECTION_ACTION_CLASS} disabled={factEditorId !== null || authorEntityOptions.length === 0} onClick={beginFactCreate}>
              登记事实
            </Button>
          </div>
          {factEditorNotice ? <p role="status" className="mt-1 text-ui text-ink-2">{factEditorNotice}</p> : null}
          {facts.kind === 'loading' ? <p role="status" className="mt-1 text-ui text-ink-3">读取事实中…</p> : null}
          {facts.kind === 'failed' ? <p role="status" className="mt-1 text-ui text-red">事实读不到：{facts.detail}</p> : null}
          {facts.kind === 'ok' && facts.rows.length === 0 ? (
            <p className="mt-1 text-ui text-ink-3">还没有登记相关事实。</p>
          ) : null}
          {facts.kind === 'ok' ? (
            <ul className="mt-1 space-y-2">
              {visibleFacts.map((row) => {
                const subject = row.subject_entity_id === entity.id ? entity.name : namesById.get(row.subject_entity_id);
                return (
                  <li key={row.id} className="rounded-chip border border-line bg-surface p-2" data-story-result-card>
                    <p className="break-words">
                      <span className="font-medium">{subject ?? <MaterialReferenceValue projectId={projectId} entityId={row.subject_entity_id} onOpen={onOpenEntity} />}</span>
                      {' '}{row.predicate}{' '}
                      <span className="font-medium">{row.object_entity_id ? (
                        namesById.has(row.object_entity_id) ? (
                          <Button size="xs" variant="quiet" aria-label={`打开资料 ${namesById.get(row.object_entity_id)}`} onClick={() => onOpenEntity(row.object_entity_id!)}>
                            {namesById.get(row.object_entity_id)}
                          </Button>
                        ) : <MaterialReferenceValue projectId={projectId} entityId={row.object_entity_id} onOpen={onOpenEntity} />
                      ) : row.object_value || '（无对象）'}</span>
                    </p>
                    <p className="mt-1 text-meta text-ink-3">{storyFactStatusLabel(row.status)} · {storyConfidenceLabel(row.confidence)}</p>
                    <EvidenceList items={row.evidence} />
                    <Button size="xs" variant="quiet" className="mt-1" disabled={factEditorId !== null} onClick={() => beginFactEdit(row)}>
                      编辑事实
                    </Button>
                  </li>
                );
              })}
            </ul>
          ) : null}
          {factPageError ? <p role="alert" className="mt-1 text-ui text-red">后续事实读不到：{factPageError}</p> : null}
          {facts.kind === 'ok' ? <StoryResultPagination
            label="事实"
            start={factPageStart}
            count={facts.rows.length}
            pageSize={ENTITY_DETAIL_RESULT_PAGE_SIZE}
            hasMore={facts.hasMore}
            loading={loadingMoreFacts}
            onPageStartChange={setFactPageStart}
            onLoadMore={async () => {
              const nextStart = await loadMoreFacts();
              return nextStart === null ? null : Math.floor(nextStart / ENTITY_DETAIL_RESULT_PAGE_SIZE) * ENTITY_DETAIL_RESULT_PAGE_SIZE;
            }}
          /> : null}
          {factEditorId !== null ? (
            <div className="mt-2 grid gap-2 rounded-chip border border-line bg-inset p-2 sm:grid-cols-2" aria-label={factEditorId === 'new' ? '登记事实表单' : '编辑事实表单'}>
              <ProjectSelect
                label="事实主体"
                ariaLabel="事实主体"
                value={factDraft.subjectEntityId}
                disabled={factSaving}
                options={Array.from(factEntityOptionsById, ([id, label]) => ({ id, label }))}
                onChange={(subjectEntityId) => setFactDraft((current) => ({
                  ...current, subjectEntityId: subjectEntityId ?? current.subjectEntityId,
                }))}
              />
              <ProjectTextField
                label="事实谓词"
                ariaLabel="事实谓词"
                value={factDraft.predicate}
                disabled={factSaving}
                onChange={(predicate) => setFactDraft((current) => ({ ...current, predicate }))}
              />
              <ProjectSelect
                label="事实对象形式"
                ariaLabel="事实对象形式"
                value={factDraft.objectMode}
                disabled={factSaving}
                options={[
                  { id: 'literal', label: '文字' },
                  { id: 'entity', label: '另一条资料' },
                ]}
                onChange={(objectMode) => setFactDraft((current) => ({
                  ...current, objectMode: (objectMode ?? current.objectMode) as FactDraft['objectMode'],
                }))}
              />
              {factDraft.objectMode === 'entity' ? (
                <ProjectSelect
                  label="事实对象资料"
                  ariaLabel="事实对象资料"
                  value={factDraft.objectEntityId}
                  disabled={factSaving}
                  placeholder="选择资料"
                  options={Array.from(factEntityOptionsById, ([id, label]) => ({ id, label }))}
                  onChange={(objectEntityId) => setFactDraft((current) => ({
                    ...current, objectEntityId: objectEntityId ?? '',
                  }))}
                />
              ) : (
                <ProjectTextField
                  label="事实对象文字"
                  ariaLabel="事实对象文字"
                  value={factDraft.objectValue}
                  disabled={factSaving}
                  onChange={(objectValue) => setFactDraft((current) => ({ ...current, objectValue }))}
                />
              )}
              <ProjectSelect
                label="事实状态"
                ariaLabel="事实状态"
                value={factDraft.status}
                disabled={factSaving}
                options={FACT_STATUSES.map((status) => ({ id: status, label: storyFactStatusLabel(status) }))}
                onChange={(status) => setFactDraft((current) => ({ ...current, status: status ?? current.status }))}
              />
              <ProjectSelect
                label="事实置信度"
                ariaLabel="事实置信度"
                value={factDraft.confidence}
                disabled={factSaving}
                options={FACT_CONFIDENCE_OPTIONS.map((confidence) => ({
                  id: confidence, label: storyConfidenceLabel(confidence),
                }))}
                onChange={(confidence) => setFactDraft((current) => ({
                  ...current, confidence: confidence ?? current.confidence,
                }))}
              />
              <ProjectTextAreaField
                label="事实说明"
                ariaLabel="事实说明"
                className="sm:col-span-2"
                value={factDraft.notes}
                disabled={factSaving}
                onChange={(notes) => setFactDraft((current) => ({ ...current, notes }))}
                rows={3}
              />
              {factEditorError ? <p role="alert" className="text-ui text-red sm:col-span-2">{factEditorError}</p> : null}
              <div className="flex flex-wrap gap-2 sm:col-span-2">
                <Button
                  size="sm"
                  disabled={factSaving || !factDraft.subjectEntityId || !factDraft.predicate.trim()
                    || (factDraft.objectMode === 'entity' ? !factDraft.objectEntityId : !factDraft.objectValue.trim())}
                  onClick={() => void submitFactEdit()}
                >
                  {factSaving ? '正在保存…' : '保存事实'}
                </Button>
                <Button size="sm" variant="ghost" disabled={factSaving} onClick={() => { setFactEditorId(null); setFactEditorError(null); }}>取消</Button>
              </div>
            </div>
          ) : null}
        </section> : null}


        {(presentation.sections.timeline || presentation.sections.scope || presentation.sections.cognitions) ? (
          <details open={advancedOpen} onToggle={(event) => setAdvancedOpen(event.currentTarget.open)} className="border-t border-line-soft pt-4" data-testid="material-advanced-settings">
            <summary className="cursor-pointer rounded-control py-2 font-medium text-ink-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">时点、知情与可见范围</summary>
            <p className="mb-3 text-meta text-ink-2">需要检查某个时点、人物知情或读者披露时，在这里维护。</p>
            <div hidden={!advancedOpen} className="space-y-5">
        {presentation.sections.timeline && activeRelationshipPhaseId === null ? (
          <EntityTimelineSection
            key={`${projectId}:${entity.id}`}
            projectId={projectId}
            entity={entity}
            relationTypes={catalogRelationTypes}
            namesById={namesById}
            refreshToken={refreshToken}
            onOpenSource={onOpenSource}
          />
        ) : null}

        {/* 详情卡尾部两条只读事实：可见性与披露。判定与名单都来自服务端，这里只画。 */}
        {presentation.sections.scope && activeRelationshipPhaseId === null ? (
          <EntityScopeSections
            projectId={projectId}
            recordType="entity"
            recordId={entity.id}
            namesById={namesById}
            entityOptions={entityOptions}
            refreshToken={refreshToken}
          />
        ) : null}

        {/* 下面是可编辑的明细：关联（Figma 204 的「管理」那一侧要落在这里）。
            摘要在上面，作者的一手操作在这里，两边读的是同一份服务端数据。 */}
        {presentation.sections.scope ? (
          <section aria-label="信息范围" className="border-t border-line pt-3">
            <h3 className="text-ui font-medium text-ink">信息范围</h3>
            <MaterialInformationControl
              cognitionCount={cognitions.kind === 'ok' ? cognitions.rows.length : null}
              disclosureCount={null}
              modelReadable={null}
            />
          </section>
        ) : null}
        {presentation.sections.cognitions && activeRelationshipPhaseId === null ? <section
          aria-label={presentation.profileEditor === 'character' ? '人物认知摘要' : '相关人物认知摘要'}
        >
          <div className="flex items-center gap-2">
            <h3 className="min-w-0 flex-1 font-medium">
              {presentation.profileEditor === 'character' ? '人物认知摘要' : '相关人物认知摘要'}
            </h3>
            {presentation.profileEditor === 'character' ? (
              <Button
                size="xs"
                variant="quiet"
                className={STORY_SECTION_ACTION_CLASS}
                disabled={cognitionEditorId !== null || cognitionTargetOptions.length === 0}
                onClick={beginCognitionCreate}
              >
                登记人物认知
              </Button>
            ) : null}
          </div>
          {cognitionEditorNotice ? <p role="status" className="mt-1 text-ui text-ink-2">{cognitionEditorNotice}</p> : null}
          {cognitions.kind === 'loading' ? <p role="status" className="mt-1 text-ui text-ink-3">读取认知摘要中…</p> : null}
          {cognitions.kind === 'failed' ? <p role="alert" className="mt-1 text-ui text-red">认知摘要读不到：{cognitions.detail}</p> : null}
          {cognitions.kind === 'ok' && cognitions.rows.length === 0 ? (
            <p className="mt-1 text-ui text-ink-3">未登记认知；不能据此判断人物知情或不知情。</p>
          ) : null}
          {cognitions.kind === 'ok' && cognitions.rows.length > 0 ? (
            <ul className="mt-1 space-y-1">
              {visibleCognitions.map((row) => (
                <li key={row.id} className="rounded-chip border border-line bg-surface p-2" data-story-result-card>
                  {presentation.profileEditor !== 'character' ? (
                    <p className="text-meta text-ink-3">{row.knower_name || namesById.get(row.knower_entity_id) || `人物 ${row.knower_entity_id}`}</p>
                  ) : null}
                  <p className="mt-1 break-words">
                    <span className="mr-1 rounded-full bg-hover px-2 py-0.5 text-meta">
                      {COGNITION_STANCE_LABELS[row.stance] ?? `未识别状态：${row.stance}`}
                    </span>
                    {row.content || '未填写认知内容'}
                  </p>
                  <p className="mt-1 break-words text-meta text-ink-3">
                    对象：{cognitionTargetOptions.find((option) => option.value === cognitionTargetKey(row.record_type, row.record_id))?.label
                      ?? `当前记录 · ${COGNITION_RECORD_TYPE_LABELS[row.record_type] ?? '相关资料'}`}
                  </p>
                  {row.from_position_id || row.until_position_id ? (
                    <p className="mt-1 text-meta text-ink-3">
                      故事位置范围：{row.from_position_id ?? '未标起点'} → {row.until_position_id ?? '持续'}
                    </p>
                  ) : null}
                  <Button
                    size="xs"
                    variant="quiet"
                    className="mt-1"
                    disabled={cognitionEditorId !== null}
                    onClick={() => beginCognitionEdit(row)}
                  >
                    编辑认知
                  </Button>
                </li>
              ))}
            </ul>
          ) : null}
          {cognitions.kind === 'ok' ? <StoryResultPagination
            label="认知摘要"
            start={cognitionPageStart}
            count={cognitions.rows.length}
            pageSize={ENTITY_DETAIL_RESULT_PAGE_SIZE}
            hasMore={cognitions.hasMore === true}
            loading={loadingMoreCognitions}
            onPageStartChange={setCognitionPageStart}
            onLoadMore={async () => {
              const nextStart = await loadMoreCognitions();
              return nextStart === null ? null : Math.floor(nextStart / ENTITY_DETAIL_RESULT_PAGE_SIZE) * ENTITY_DETAIL_RESULT_PAGE_SIZE;
            }}
          /> : null}
          {cognitionEditorId !== null ? (
            <div className="mt-2 grid gap-2 rounded-chip border border-line bg-inset p-2 sm:grid-cols-2" aria-label={cognitionEditorId === 'new' ? '登记人物认知表单' : '编辑人物认知表单'}>
              {presentation.profileEditor !== 'character' ? (
                <ProjectSelect
                  label="认知人物"
                  ariaLabel="认知人物"
                  value={cognitionDraft.knowerEntityId}
                  disabled={cognitionSaving}
                  options={cognitionKnowerOptions.map(([id, label]) => ({ id, label }))}
                  onChange={(knowerEntityId) => setCognitionDraft((current) => ({
                    ...current, knowerEntityId: knowerEntityId ?? current.knowerEntityId,
                  }))}
                />
              ) : null}
              <ProjectSelect
                label="认知对象"
                ariaLabel="认知对象"
                className="sm:col-span-2"
                value={cognitionDraft.target}
                disabled={cognitionSaving}
                placeholder="选择事实、关系或故事线"
                options={cognitionTargetChoices.map((option) => ({ id: option.value, label: option.label }))}
                onChange={(target) => setCognitionDraft((current) => ({ ...current, target: target ?? '' }))}
              />
              <ProjectSelect
                label="认知状态"
                ariaLabel="认知状态"
                value={cognitionDraft.stance}
                disabled={cognitionSaving}
                options={COGNITION_STANCES.map((stance) => ({ id: stance, label: COGNITION_STANCE_LABELS[stance] }))}
                onChange={(stance) => setCognitionDraft((current) => ({ ...current, stance: stance ?? current.stance }))}
              />
              <ProjectTextAreaField
                label="认知内容"
                ariaLabel="认知内容"
                className="sm:col-span-2"
                value={cognitionDraft.content}
                disabled={cognitionSaving}
                onChange={(content) => setCognitionDraft((current) => ({ ...current, content }))}
                rows={3}
              />
              <ProjectSelect
                label="起始故事位置"
                ariaLabel="认知起始故事位置"
                value={cognitionDraft.fromPositionId}
                disabled={cognitionSaving}
                placeholder="未标起点"
                options={[
                  ...cognitionPositionOptions.map((position) => ({ id: position.id, label: position.label })),
                  ...selectedCognitionPositionIds.map((id) => ({ id, label: id })),
                ]}
                onChange={(fromPositionId) => setCognitionDraft((current) => ({
                  ...current, fromPositionId: fromPositionId ?? '',
                }))}
              />
              <ProjectSelect
                label="结束故事位置"
                ariaLabel="认知结束故事位置"
                value={cognitionDraft.untilPositionId}
                disabled={cognitionSaving}
                placeholder="持续"
                options={[
                  ...cognitionPositionOptions.map((position) => ({ id: position.id, label: position.label })),
                  ...selectedCognitionPositionIds.map((id) => ({ id, label: id })),
                ]}
                onChange={(untilPositionId) => setCognitionDraft((current) => ({
                  ...current, untilPositionId: untilPositionId ?? '',
                }))}
              />
              {cognitionPositions.kind === 'ok' && cognitionPositions.hasMore ? (
                <Button
                  size="xs"
                  variant="quiet"
                  className="justify-self-start sm:col-span-2"
                  disabled={loadingMoreCognitionPositions}
                  onClick={() => void loadMoreCognitionPositions()}
                >
                  {loadingMoreCognitionPositions ? '正在读取故事位置…' : '加载更多故事位置'}
                </Button>
              ) : null}
              {cognitionPositions.kind === 'loading' ? <p role="status" className="text-meta text-ink-3 sm:col-span-2">正在读取故事位置…</p> : null}
              {cognitionPositions.kind === 'failed' ? <p role="alert" className="text-meta text-red sm:col-span-2">故事位置读不到：{cognitionPositions.detail}</p> : null}
              {cognitionPositionsPageError ? <p role="alert" className="text-meta text-red sm:col-span-2">后续故事位置读不到：{cognitionPositionsPageError}</p> : null}
              {cognitionEditorError ? <p role="alert" className="text-ui text-red sm:col-span-2">{cognitionEditorError}</p> : null}
              <div className="flex flex-wrap gap-2 sm:col-span-2">
                <Button
                  size="sm"
                  disabled={cognitionSaving || !cognitionDraft.knowerEntityId || !parseCognitionTarget(cognitionDraft.target)}
                  onClick={() => void submitCognitionEdit()}
                >
                  {cognitionSaving ? '正在保存…' : '保存认知'}
                </Button>
                <Button size="sm" variant="ghost" disabled={cognitionSaving} onClick={() => { setCognitionEditorId(null); setCognitionEditorError(null); }}>取消</Button>
              </div>
            </div>
          ) : null}
        </section> : null}


            </div>
          </details>
        ) : null}

      </div>
      </div>
      </div>

      {/* 来源、版本与读取状态按需查看；简介编辑的保存动作始终可见。 */}
      <footer className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line-soft px-4 py-3 text-meta text-ink-3 md:px-6">
        <details className="min-w-0 flex-1">
          <summary className="w-fit cursor-pointer rounded-control text-ui text-ink-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">资料信息</summary>
          <div className="mt-2 space-y-1 break-words">
            <p>来源 · {sourcePath || '手工录入'}</p>
            <p data-testid="entity-header-meta" className="flex flex-wrap gap-x-2 text-meta text-ink-2 [overflow-wrap:anywhere]">
              <span title={entity.revision_id} aria-label={`资料版本 ${entity.revision_id}`}>{entity.revision_id.slice(0, 12)}</span>
              {presentation.sections.evidence ? <span>· {evidenceMeta}</span> : null}
              {presentation.sections.relationshipSummary ? <span>· {associationMeta}</span> : null}
            </p>
          </div>
        </details>
        {editing ? (
          <span className="ml-auto flex items-center gap-1">
            <Button size="sm" variant="ghost" aria-label="取消编辑" disabled={saving} onClick={cancelEdit}>
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              aria-label="保存资料"
              disabled={saving || !draft.name.trim()}
              onClick={() => void saveEdit()}
            >
              {saving ? '正在保存…' : '保存'}
            </Button>
          </span>
        ) : null}
      </footer>
    </aside>
    </MaterialEditActionsContext.Provider>
  );
}

export function EntityCreatePanel({
  entityTypes,
  kind,
  name,
  summary,
  busy,
  onKindChange,
  onNameChange,
  onSummaryChange,
  onCreate,
  onBack,
}: {
  entityTypes: EntityTypeOption[];
  kind: string;
  name: string;
  summary: string;
  busy: boolean;
  onKindChange: (value: string) => void;
  onNameChange: (value: string) => void;
  onSummaryChange: (value: string) => void;
  onCreate: () => void;
  onBack: () => void;
}) {
  return (
    <aside
      aria-label="新建设定"
      data-testid="story-entity-create"
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-control border border-line bg-inset p-3"
    >
      <header className="flex items-start gap-2 border-b border-line pb-2">
        <div className="min-w-0 flex-1">
          <h2 className="text-title font-semibold">新建资料</h2>
          <p className="mt-1 text-ui text-ink-2">先填名称和简介；保存后可在同一张资料卡继续完善。</p>
        </div>
        <Button size="sm" variant="quiet" disabled={busy} onClick={onBack}>取消</Button>
      </header>
      <form
        className="min-h-0 flex-1 overflow-auto py-3"
        aria-label="新建资料表单"
        onSubmit={(event) => { event.preventDefault(); onCreate(); }}
      >
        <ProjectSelect
          label="资料类型"
          ariaLabel="资料类型"
          className="mb-3"
          value={kind}
          options={entityTypes.filter((type) => type.creation_mode === 'entity').map((type) => ({
            id: type.id, label: storyEntityKindLabel(type.id, type.label),
          }))}
          onChange={(nextKind) => onKindChange(nextKind ?? kind)}
        />
        <EntityEditorFields
          kind={kind}
          name={name}
          summary={summary}
          onNameChange={onNameChange}
          onSummaryChange={onSummaryChange}
        />
        <div className="mt-3 flex justify-end">
          <Button type="submit" disabled={!name.trim() || busy}>
            {busy ? '正在创建…' : '创建资料'}
          </Button>
        </div>
      </form>
    </aside>
  );
}
