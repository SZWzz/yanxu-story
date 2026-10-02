import { useEffect, useRef, useState } from 'react';
import { ArrowRight, MoreHoriz, TextSquare } from 'iconoir-react';

import { EntityScopeSections } from './EntityScopeSections';
import { EntityAssetSlot } from './EntityAssetSlot';
import { Button } from '../../components/ui/Button';
import { StoryGraphPanel } from './StoryGraphPanel';
import { EntityEditorFields } from './EntityEditorFields';
import { StoryResultPagination } from './StoryResultPagination';
import {
  fetchCognitions,
  fetchEntities,
  fetchEntity,
  fetchStoryGraph,
  fetchRelationship,
  fetchFacts,
  fetchRelationshipEpisodes,
  fetchRelationships,
  fetchStoryPositions,
  type StoryEntityRow,
  type StoryCognitionRow,
  type StoryFactRow,
  type StoryPositionRow,
  type StoryRelationshipRow,
  type StoryRelationshipEpisodeRow,
} from '../../services/story';
import type { StoryWriteOutcome } from '../../state/story';

type Listing<T> = { kind: 'idle' | 'loading' } | { kind: 'ok'; rows: T[]; hasMore?: boolean } | { kind: 'failed'; detail: string };
type PagedListing<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ok'; rows: T[]; hasMore: boolean; offset: number }
  | { kind: 'failed'; detail: string };
const ENTITY_DETAIL_RESULT_PAGE_SIZE = 16;
const RELATIONSHIP_EPISODE_PAGE_SIZE = 49;

const COGNITION_STANCE_LABELS: Record<string, string> = {
  knows: '知道',
  believes: '相信',
  misbelieves: '误解',
  doubts: '怀疑',
  unaware: '明确不知情',
};

/** 故事线的状态也用作者的话（设计里写「推进中」）。 */
const THREAD_STATUS_LABELS: Record<string, string> = {
  open: '推进中',
  resolved: '已收束',
  dormant: '搁置',
  archived: '已归档',
};

/** 状态徽章用作者的话（Figma 204 的「已确认」），不是 `active` 这种枚举值。 */
const ENTITY_STATUS_LABELS: Record<string, string> = {
  active: '已确认',
  archived: '已归档',
  stale: '待核实',
};

function failureText(result: { kind: string; detail?: string }) {
  if (result.kind === 'unauthorized') return '登录状态已失效';
  return result.detail || '读取失败';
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
  if (rows.length === 0) return <p className="text-[12px] text-ink-3">暂无登记的原文证据。</p>;
  return (
    <ul className="mt-1 space-y-1 text-[12px] text-ink-2">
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
        {episodes.kind === 'loading' ? <p role="status" className="text-[12px] text-ink-3">读取故事阶段中…</p> : null}
        {episodes.kind === 'failed' ? <p role="status" className="text-[12px] text-red">阶段读不到：{episodes.detail}</p> : null}
        {episodePageError ? <p role="alert" className="text-[12px] text-red">后续故事阶段读不到：{episodePageError}</p> : null}
      {episodes.kind === 'ok' && episodes.rows.length === 0 ? (
        <p className="text-[12px] text-ink-3">还没有登记阶段。</p>
      ) : null}
        {positionError ? <p role="status" className="text-[12px] text-ink-3">故事位置标签读不到：{positionError}</p> : null}
        {positionPageError ? <p role="alert" className="text-[12px] text-red">更多故事位置读不到：{positionPageError}</p> : null}
        {episodes.kind === 'ok' ? (
          <ul className="space-y-2">
            {episodeRows.map((episode) => (
              <li key={episode.id} className="rounded-md border border-line bg-surface p-2" data-story-result-card>
                <p className="font-medium">{episode.status} · {episode.occurrence === 'planned' ? '计划中' : '已发生'}</p>
                <p className="mt-1 break-words text-[11px] text-ink-3">
                  故事位置（故事内顺序）：{episode.start_position_id ? positionLabel(episode.start_position_id) : '起点未标'}
                  {' → '}{episode.end_position_id ? positionLabel(episode.end_position_id) : '未标终点（持续）'}
                </p>
                {episode.notes ? <p className="mt-1 break-words text-[12px] text-ink-2">{episode.notes}</p> : null}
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
  refreshToken,
  phasesExpanded,
  onPhasesExpandedChange,
  otherName,
  onSave,
  onSaved,
}: {
  projectId: string;
  relationship: StoryRelationshipRow;
  refreshToken: number;
  phasesExpanded: boolean;
  onPhasesExpandedChange: (expanded: boolean) => void;
  otherName: string;
  onSave: (
    row: StoryRelationshipRow,
    patch: Partial<Pick<StoryRelationshipRow, 'status' | 'notes'>>,
  ) => Promise<StoryWriteOutcome>;
  onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [rowAtEdit, setRowAtEdit] = useState(relationship);
  const [base, setBase] = useState({ status: relationship.status, notes: relationship.notes });
  const [draft, setDraft] = useState({ status: relationship.status, notes: relationship.notes });
  const [conflict, setConflict] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [latest, setLatest] = useState<
    | { kind: 'idle' | 'loading' }
    | { kind: 'ready'; row: StoryRelationshipRow }
    | { kind: 'failed'; detail: string }
  >({ kind: 'idle' });

  const beginEdit = () => {
    setRowAtEdit(relationship);
    setBase({ status: relationship.status, notes: relationship.notes });
    setDraft({ status: relationship.status, notes: relationship.notes });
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
    const patch: Partial<Pick<StoryRelationshipRow, 'status' | 'notes'>> = {};
    if (draft.status !== base.status) patch.status = draft.status;
    if (draft.notes !== base.notes) patch.notes = draft.notes;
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
    const fresh = { status: latest.row.status, notes: latest.row.notes };
    setDraft((current) => ({
      status: current.status === base.status ? fresh.status : current.status,
      notes: current.notes === base.notes ? fresh.notes : current.notes,
    }));
    setBase(fresh);
    setRowAtEdit(latest.row);
    setConflict(false);
    setLatest({ kind: 'idle' });
    setMessage(null);
  };

  return (
    <li className="rounded-md border border-line bg-surface p-2" data-story-result-card>
      <p className="break-words">
        <span className="font-medium">{otherName}</span>
        <span className="mx-1 text-ink-2">· {relationship.relation_type}</span>
        <span className="text-ink-3">{relationship.status}</span>
      </p>
      {relationship.notes ? <p className="mt-1 break-words text-[12px] text-ink-2">{relationship.notes}</p> : null}
      <EvidenceList items={relationship.evidence} />
      {editing ? (
        <div className="mt-2 space-y-2 rounded-md border border-line p-2">
          <label className="block text-[11px] text-ink-3">
            关系状态
            <select
              aria-label="关系状态"
              className="mt-1 block w-full rounded border border-line bg-inset px-2 py-1 text-[13px] text-ink"
              value={draft.status}
              disabled={saving || conflict}
              onChange={(event) => setDraft((current) => ({ ...current, status: event.target.value }))}
            >
              {['active', 'ended', 'rumored', 'secret', 'disputed', 'unknown'].map((status) => (
                <option key={status} value={status}>{status}</option>
              ))}
            </select>
          </label>
          <label className="block text-[11px] text-ink-3">
            关系说明
            <textarea
              aria-label="关系说明"
              className="mt-1 min-h-16 w-full resize-y rounded border border-line bg-inset px-2 py-1 text-[13px] text-ink"
              value={draft.notes}
              disabled={saving || conflict}
              onChange={(event) => setDraft((current) => ({ ...current, notes: event.target.value }))}
            />
          </label>
          {message ? <p role="status" className="text-[12px] text-ink-2">{message}</p> : null}
          {latest.kind === 'loading' ? <p role="status" className="text-[12px] text-ink-3">正在读取关系最新版…</p> : null}
          {latest.kind === 'failed' ? <p role="alert" className="text-[12px] text-red">关系读不到：{latest.detail}</p> : null}
          {latest.kind === 'ready' ? (
            <div className="rounded bg-inset p-2 text-[12px] text-ink-2">
              <p>服务器最新版：{latest.row.status}{latest.row.notes ? ` · ${latest.row.notes}` : ''}</p>
              <Button size="sm" variant="ghost" className="mt-1" onClick={rebaseDraft}>
                保留草稿并基于最新版继续
              </Button>
            </div>
          ) : null}
          <div className="flex flex-wrap gap-1.5">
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

export function EntityDetailPanel({
  projectId,
  entity,
  kindLabel,
  namesById,
  entityOptions,
  entitySummaries = {},
  relationTypes,
  sourcePath,
  refreshToken,
  onOpenSource,
  onOpenEntity,
  onUpdate,
  onUpdateRelationship,
  onEntityReloaded,
  onCreateRelationship,
  onRelationshipCreated,
  onBack,
}: {
  projectId: string;
  entity: StoryEntityRow;
  /** 这一类的作者可读名（服务端 `entity-types` 给的 label），卡片头上那枚徽章用它。 */
  kindLabel?: string;
  namesById: ReadonlyMap<string, string>;
  /** 「可见性 · 管理」里能点名的人（作者侧数据）。 */
  entityOptions?: ReadonlyArray<{ id: string; label: string }>;
  /** 列表里已经加载过的那些资料的简介：关联行写「与X（简介）」时先看这里。 */
  entitySummaries?: Record<string, string>;
  relationTypes: { id: string; label?: string }[];
  sourcePath: string | null;
  refreshToken: number;
  onOpenSource: (path: string) => void;
  onOpenEntity: (entityId: string) => void;
  onUpdate: (
    entityId: string,
    patch: { name?: string; summary?: string },
    expectedRevisionId: string,
  ) => Promise<StoryWriteOutcome>;
  onUpdateRelationship: (
    relationship: StoryRelationshipRow,
    patch: Partial<Pick<StoryRelationshipRow, 'status' | 'notes'>>,
  ) => Promise<StoryWriteOutcome>;
  onEntityReloaded: (entity: StoryEntityRow) => void;
  onCreateRelationship: (args: {
    source_entity_id: string;
    target_entity_id: string;
    relation_type: string;
  }) => Promise<StoryWriteOutcome>;
  onRelationshipCreated: () => void;
  onBack: () => void;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const cognitionRequest = useRef(0);
  const counterpartRequest = useRef(0);
  const [relationships, setRelationships] = useState<PagedListing<StoryRelationshipRow>>({ kind: 'loading' });
  const [facts, setFacts] = useState<PagedListing<StoryFactRow>>({ kind: 'loading' });
  const [cognitions, setCognitions] = useState<Listing<StoryCognitionRow>>({ kind: 'loading' });
  const [relationshipPageStart, setRelationshipPageStart] = useState(0);
  const [factPageStart, setFactPageStart] = useState(0);
  const [cognitionPageStart, setCognitionPageStart] = useState(0);
  const [activeRelationshipPhaseId, setActiveRelationshipPhaseId] = useState<string | null>(null);
  const [loadingMoreCognitions, setLoadingMoreCognitions] = useState(false);
  const [loadingMoreRelationships, setLoadingMoreRelationships] = useState(false);
  const [loadingMoreFacts, setLoadingMoreFacts] = useState(false);
  const [relationshipPageError, setRelationshipPageError] = useState<string | null>(null);
  const [factPageError, setFactPageError] = useState<string | null>(null);
  const relationshipRequest = useRef(0);
  const factRequest = useRef(0);
  const [graphOpen, setGraphOpen] = useState(false);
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
  const [counterpartQuery, setCounterpartQuery] = useState('');
  const [counterparts, setCounterparts] = useState<PagedListing<StoryEntityRow>>({ kind: 'idle' });
  const [counterpartId, setCounterpartId] = useState('');
  const [counterpartNames, setCounterpartNames] = useState<Record<string, string>>({});
  /** 对端的简介：设计里那一行写的是「与李元朗（守城人）」，括号里是它的简介。 */
  const [counterpartSummaries, setCounterpartSummaries] = useState<Record<string, string>>({});
  const [counterpartLoadingMore, setCounterpartLoadingMore] = useState(false);
  const [relationshipSaving, setRelationshipSaving] = useState(false);
  const [relationshipMessage, setRelationshipMessage] = useState<string | null>(null);
  /**
   * 「关联章节 / 故事线」这两格的数据（Figma 204 的四行式）。
   * 图上一次读回这个资料的邻域就够了 —— 不为了两个数字再开第二条接口。
   */
  const [neighbours, setNeighbours] = useState<{
    chapters: string[];
    threads: Array<{ label: string; status: string }>;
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

  const beginEdit = () => {
    setDraft({ name: entity.name, summary: entity.summary });
    setEditBase({ name: entity.name, summary: entity.summary });
    setEditRevisionId(entity.revision_id);
    setEditing(true);
    setReconcileRequired(false);
    setReconciliation({ kind: 'idle' });
  };

  const cancelEdit = () => {
    if (saving) return;
    setDraft({ name: entity.name, summary: entity.summary });
    setEditBase({ name: entity.name, summary: entity.summary });
    setEditing(false);
    setReconcileRequired(false);
    setReconciliation({ kind: 'idle' });
  };

  const saveEdit = async () => {
    const name = draft.name.trim();
    if (!name || saving || reconcileRequired) return;
    const patch: { name?: string; summary?: string } = {};
    if (name !== editBase.name) patch.name = name;
    if (draft.summary !== editBase.summary) patch.summary = draft.summary;
    if (Object.keys(patch).length === 0) {
      setEditing(false);
      return;
    }
    setSaving(true);
    const outcome = await onUpdate(entity.id, patch, editRevisionId);
    setSaving(false);
    if (outcome === 'ok') {
      setDraft({ name, summary: draft.summary });
      setEditing(false);
      setReconcileRequired(false);
      setReconciliation({ kind: 'idle' });
    } else {
      setReconcileRequired(true);
      setReconciliation({ kind: 'idle' });
    }
  };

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
    void Promise.all([
      fetchRelationships(projectId, { entityId: entity.id, limit: 50, offset: 0 }),
      fetchFacts(projectId, { entityId: entity.id, limit: 50, offset: 0 }),
      fetchCognitions(projectId, { ...cognitionFilter, limit: 50, offset: 0 }),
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
  }, [projectId, entity.id, entity.kind, refreshToken]);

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

  /** 「与X（简介）」：简介读不到就只写名字，不编一句话。 */
  const otherEntityLabel = (relationship: StoryRelationshipRow) => {
    const otherId = relationship.source_entity_id === entity.id
      ? relationship.target_entity_id
      : relationship.source_entity_id;
    const name = otherEntityName(relationship);
    const summary = entitySummaries[otherId] ?? counterpartSummaries[otherId];
    return summary ? `${name}（${summary}）` : name;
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
        return result.kind === 'ok' ? ([id, result.entity.name, result.entity.summary] as const) : null;
      }),
    ).then((rows) => {
      if (!live) return;
      const found = rows.filter((row): row is readonly [string, string, string] => row !== null);
      if (found.length === 0) return;
      setCounterpartNames((current) => ({ ...current, ...Object.fromEntries(found.map(([id, name]) => [id, name])) }));
      setCounterpartSummaries((current) => ({
        ...current,
        ...Object.fromEntries(found.filter(([, , summary]) => summary !== '').map(([id, , summary]) => [id, summary])),
      }));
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
          .map((node) => ({ label: node.label, status: node.status }));
        setNeighbours({ chapters, threads });
      },
    );
    return () => {
      live = false;
    };
  }, [projectId, entity.id, refreshToken]);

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

  return (
    <aside
      aria-label={`${entity.name}详情`}
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-window bg-surface shadow-card"
      data-testid="story-entity-detail"
    >
      {/* 卡头（Figma 204）：形象图槽位在左，名字与两枚徽章同一行，简介在下一行，
          右侧只留两个动作 —— 编辑 与 ⋯。来源文档与局部图都收进 ⋯ 里。 */}
      <header className="flex items-start gap-4 border-b border-line p-4">
        {/* 设计 204 的卡头从槽位开始（桌面两栏常驻，不需要"退回去"）；
            窄屏是单栏，退回列表还得靠它。 */}
        <Button size="sm" variant="ghost" className="shrink-0 md:hidden" onClick={onBack}>
          返回人物与地点
        </Button>
        <EntityAssetSlot
          initial={entity.name.slice(0, 1)}
          projectId={projectId}
          recordType="entity"
          recordId={entity.id}
          entityKind={entity.kind}
          refreshToken={refreshToken}
        />
        <div className="min-w-0 flex-1">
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
                  className="truncate text-[17px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  title={entity.name}
                >
                  {entity.name}
                </h2>
                <span data-testid="entity-kind-badge" className="rounded-full bg-inset px-2 py-0.5 text-[11px] text-ink-2">
                  {kindLabel ?? entity.kind}
                </span>
                <span data-testid="entity-status-badge" className="rounded-full bg-inset px-2 py-0.5 text-[11px] text-ink-2">
                  {ENTITY_STATUS_LABELS[entity.status] ?? entity.status}
                </span>
              </div>
              <p className="mt-1.5 break-words text-[13px] text-ink-2">{entity.summary || '暂无简介'}</p>
            </>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {editing ? null : (
            <>
              <Button size="sm" variant="quiet" aria-label="编辑资料" onClick={beginEdit}>
                编辑
              </Button>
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
                    className="absolute top-8 right-0 z-30 w-48 rounded-lg border border-line bg-surface p-1 shadow-overlay"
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
                      className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-[12px] text-ink-2 hover:bg-hover hover:text-ink"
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
                        className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-[12px] text-ink-2 hover:bg-hover hover:text-ink"
                      >
                        打开 {sourcePath}
                      </button>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </>
          )}
        </div>
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-auto py-3 text-[13px]">
        {editing && reconcileRequired ? (
          <section aria-label="资料版本冲突处理" className="rounded-md border border-line-strong bg-surface p-2">
            <p className="text-[12px] text-ink-2">保存未确认。草稿仍保留；先读取服务器版本，再明确选择是否用它作为新版本基础。</p>
            {reconciliation.kind === 'failed' ? <p role="alert" className="mt-1 text-[12px] text-red">读取失败：{reconciliation.detail}</p> : null}
            {reconciliation.kind === 'ready' ? (
              <div className="mt-2 rounded border border-line bg-inset p-2 text-[12px]">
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
        {metadataRows.length > 0 && activeRelationshipPhaseId === null ? (
          <section aria-label="常用设定" data-testid="entity-settings-rows">
            <h3 className="text-[12px] text-ink-3">常用设定</h3>
            <dl className="mt-2 space-y-1.5 text-[13px]">
              {metadataRows.map(([key, value]) => (
                <div key={key} className="flex gap-3">
                  <dt className="w-12 shrink-0 text-ink-3">{key}</dt>
                  <dd className="min-w-0 flex-1 break-words">{value}</dd>
                </div>
              ))}
            </dl>
          </section>
        ) : null}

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
        {/* 关联四行式（Figma 204）：关系 / 关联章节 / 事实 / 故事线。
            下面是可编辑的明细 —— 摘要是作者的"一眼看清"，不是把明细换掉。 */}
        <section aria-label="关联" data-testid="entity-relations-summary">
          <h3 className="text-[12px] text-ink-3">关联</h3>
          <dl className="mt-2 text-[13px]">
            <div className="flex items-start gap-2 border-t border-line py-2.5">
              <ArrowRight className="mt-1 size-3 shrink-0 text-ink-3" aria-hidden />
              <dt className="w-16 shrink-0 text-ink-3">关系</dt>
              <dd className="min-w-0 flex-1">
                {relationships.kind === 'ok' ? relationships.rows.length : '—'} 条
                {relationships.kind === 'ok' && relationships.rows.length > 0 ? (
                  <span className="text-ink-2">
                    {' 与'}
                    {[...new Set(relationships.rows.map((row) => otherEntityLabel(row)))].slice(0, 4).join('、')}
                  </span>
                ) : null}
              </dd>
            </div>
            <div className="flex items-start gap-2 border-t border-line py-2.5">
              <ArrowRight className="mt-1 size-3 shrink-0 text-ink-3" aria-hidden />
              <dt className="w-16 shrink-0 text-ink-3">关联章节</dt>
              <dd className="min-w-0 flex-1">
                {neighbours === null ? '读取中…' : `${neighbours.chapters.length} 处`}
                {neighbours && neighbours.chapters.length > 0 ? (
                  <span className="text-ink-2"> 最近：{neighbours.chapters.slice(0, 2).join('、')}</span>
                ) : null}
              </dd>
            </div>
            <div className="flex items-start gap-2 border-t border-line py-2.5">
              <ArrowRight className="mt-1 size-3 shrink-0 text-ink-3" aria-hidden />
              <dt className="w-16 shrink-0 text-ink-3">事实</dt>
              <dd className="min-w-0 flex-1">
                {facts.kind === 'ok' ? `${facts.rows.length} 条` : '—'}
                {facts.kind === 'ok' && facts.rows.length > 0 ? (
                  <span className="text-ink-2">
                    {' '}
                    {facts.rows.filter((row) => row.status === 'active').length} 条已确认、
                    {facts.rows.filter((row) => row.status !== 'active').length} 条待核实
                  </span>
                ) : null}
              </dd>
            </div>
            <div className="flex items-start gap-2 border-t border-line py-2.5">
              <ArrowRight className="mt-1 size-3 shrink-0 text-ink-3" aria-hidden />
              <dt className="w-16 shrink-0 text-ink-3">故事线</dt>
              <dd className="min-w-0 flex-1">
                {neighbours === null ? '读取中…' : `${neighbours.threads.length} 条`}
                {neighbours && neighbours.threads.length > 0 ? (
                  <span className="text-ink-2">
                    {' '}
                    {neighbours.threads
                      .slice(0, 3)
                      .map((thread) => `${thread.label} · ${THREAD_STATUS_LABELS[thread.status] ?? thread.status}`)
                      .join('、')}
                  </span>
                ) : null}
              </dd>
            </div>
          </dl>
        </section>

        {/* 原文证据（Figma 204）：一条汇总行 —— 有几条、最近一条在哪，以及跳过去的入口。 */}
        <section aria-label="原文证据" data-testid="entity-evidence-row" className="border-t border-line py-2.5">
          <div className="flex flex-wrap items-center gap-2 text-[13px]">
            <TextSquare className="size-3.5 shrink-0 text-ink-3" aria-hidden />
            <span>{evidenceRows.length} 条原文证据</span>
            <span className="text-ink-3">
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
        </section>

        {/* 详情卡尾部两条只读事实：可见性与披露。判定与名单都来自服务端，这里只画。 */}
        {activeRelationshipPhaseId === null ? (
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
        <h3 className="border-t border-line pt-3 text-[12px] text-ink-3">关联明细（可编辑）</h3>
        <section aria-label="关联人物与地点">
          <h3 className="font-medium">关联人物与地点</h3>
          {relationships.kind === 'loading' ? <p role="status" className="mt-1 text-[12px] text-ink-3">读取关系中…</p> : null}
          {relationships.kind === 'failed' ? <p role="status" className="mt-1 text-[12px] text-red">关系读不到：{relationships.detail}</p> : null}
          {relationships.kind === 'ok' && relationships.rows.length === 0 ? (
            <p className="mt-1 text-[12px] text-ink-3">还没有登记关联关系。</p>
          ) : null}
          {relationships.kind === 'ok' ? (
            <ul className="mt-1 space-y-2">
              {visibleRelationships.map((row) => (
                <RelationshipCard
                  key={`${row.id}:${refreshToken}`}
                  projectId={projectId}
                  relationship={row}
                  refreshToken={refreshToken}
                  phasesExpanded={activeRelationshipPhaseId === row.id}
                  onPhasesExpandedChange={(expanded) => setActiveRelationshipPhaseId(expanded ? row.id : null)}
                  otherName={otherEntityName(row)}
                  onSave={onUpdateRelationship}
                  onSaved={onRelationshipCreated}
                />
              ))}
            </ul>
          ) : null}
          {relationshipPageError ? <p role="alert" className="mt-1 text-[12px] text-red">后续关系读不到：{relationshipPageError}</p> : null}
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
            <div aria-label="新增关系表单" className="mt-2 rounded-md border border-line bg-surface p-2">
              <div className="flex flex-wrap items-end gap-2">
                <label className="min-w-0 flex-1 text-[11px] text-ink-3">
                  搜索另一端资料
                  <input
                    aria-label="搜索另一端资料"
                    className="mt-1 block w-full rounded border border-line bg-inset px-2 py-1 text-[13px] text-ink"
                    value={counterpartQuery}
                    onChange={(event) => setCounterpartQuery(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') {
                        event.preventDefault();
                        void searchCounterparts();
                      }
                    }}
                    placeholder="按名称或简介搜索"
                  />
                </label>
                <Button size="sm" variant="ghost" onClick={() => void searchCounterparts()}>搜索另一端</Button>
              </div>
              {counterparts.kind === 'loading' ? <p role="status" className="mt-1 text-[12px] text-ink-3">正在搜索资料…</p> : null}
              {counterparts.kind === 'failed' ? <p role="alert" className="mt-1 text-[12px] text-red">候选资料读不到：{counterparts.detail}</p> : null}
              <div className="mt-2 grid gap-2 sm:grid-cols-3">
                <label className="text-[11px] text-ink-3">
                  关系另一端
                  <select
                    aria-label="关系另一端"
                    className="mt-1 block w-full rounded border border-line bg-inset px-2 py-1 text-[13px] text-ink"
                    value={counterpartId}
                    onChange={(event) => setCounterpartId(event.target.value)}
                    disabled={counterparts.kind !== 'ok' || counterparts.rows.length === 0}
                  >
                    <option value="">选择另一端</option>
                    {counterparts.kind === 'ok' ? counterparts.rows.map((row) => (
                      <option key={row.id} value={row.id}>{row.name} · {row.kind}</option>
                    )) : null}
                  </select>
                </label>
                <label className="text-[11px] text-ink-3">
                  关系类型
                  <select
                    aria-label="关系类型"
                    className="mt-1 block w-full rounded border border-line bg-inset px-2 py-1 text-[13px] text-ink"
                    value={relationshipType}
                    onChange={(event) => setRelationshipType(event.target.value)}
                  >
                    <option value="">选择类型</option>
                    {relationTypes.map((type) => <option key={type.id} value={type.id}>{type.label ?? type.id}</option>)}
                  </select>
                </label>
                <label className="text-[11px] text-ink-3">
                  当前资料在关系中的位置
                  <select
                    aria-label="当前资料在关系中的位置"
                    className="mt-1 block w-full rounded border border-line bg-inset px-2 py-1 text-[13px] text-ink"
                    value={relationshipDirection}
                    onChange={(event) => setRelationshipDirection(event.target.value as 'source' | 'target')}
                  >
                    <option value="source">当前资料是起点</option>
                    <option value="target">当前资料是终点</option>
                  </select>
                </label>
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
                <p className="mt-1 text-[12px] text-ink-3">没有匹配的另一端资料，请调整搜索词。</p>
              ) : null}
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Button size="sm" disabled={!counterpartId || !relationshipType || relationshipSaving} onClick={() => void submitRelationship()}>
                  {relationshipSaving ? '正在登记…' : '确认登记关系'}
                </Button>
                <Button size="sm" variant="ghost" disabled={relationshipSaving} onClick={() => setRelationshipFormOpen(false)}>取消</Button>
                {relationshipMessage ? <p role="status" className="text-[12px] text-ink-2">{relationshipMessage}</p> : null}
                {!relationTypes.length ? <p role="alert" className="text-[12px] text-red">关系类型清单不可用，暂时不能登记。</p> : null}
              </div>
            </div>
          ) : (
            <Button size="sm" variant="ghost" className="mt-2" onClick={beginRelationship}>登记一条关系</Button>
          )}
        </section>

        {activeRelationshipPhaseId === null ? <section aria-label={entity.kind === 'character' ? '人物认知摘要' : '相关人物认知摘要'}>
          <h3 className="font-medium">{entity.kind === 'character' ? '人物认知摘要' : '相关人物认知摘要'}</h3>
          {cognitions.kind === 'loading' ? <p role="status" className="mt-1 text-[12px] text-ink-3">读取认知摘要中…</p> : null}
          {cognitions.kind === 'failed' ? <p role="alert" className="mt-1 text-[12px] text-red">认知摘要读不到：{cognitions.detail}</p> : null}
          {cognitions.kind === 'ok' && cognitions.rows.length === 0 ? (
            <p className="mt-1 text-[12px] text-ink-3">未登记认知；不能据此判断人物知情或不知情。</p>
          ) : null}
          {cognitions.kind === 'ok' && cognitions.rows.length > 0 ? (
            <ul className="mt-1 space-y-1">
              {visibleCognitions.map((row) => (
                <li key={row.id} className="rounded-md border border-line bg-surface p-2" data-story-result-card>
                  {entity.kind !== 'character' ? (
                    <p className="text-[11px] text-ink-3">{row.knower_name || namesById.get(row.knower_entity_id) || `人物 ${row.knower_entity_id}`}</p>
                  ) : null}
                  <p className="mt-0.5 break-words">
                    <span className="mr-1 rounded-full bg-hover px-2 py-0.5 text-[11px]">
                      {COGNITION_STANCE_LABELS[row.stance] ?? `未识别状态：${row.stance}`}
                    </span>
                    {row.content || '未填写认知内容'}
                  </p>
                  {row.from_position_id || row.until_position_id ? (
                    <p className="mt-1 text-[11px] text-ink-3">
                      故事位置范围：{row.from_position_id ?? '未标起点'} → {row.until_position_id ?? '持续'}
                    </p>
                  ) : null}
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
        </section> : null}

        {activeRelationshipPhaseId === null ? <section aria-label="相关事实">
          <h3 className="font-medium">相关事实</h3>
          {facts.kind === 'loading' ? <p role="status" className="mt-1 text-[12px] text-ink-3">读取事实中…</p> : null}
          {facts.kind === 'failed' ? <p role="status" className="mt-1 text-[12px] text-red">事实读不到：{facts.detail}</p> : null}
          {facts.kind === 'ok' && facts.rows.length === 0 ? (
            <p className="mt-1 text-[12px] text-ink-3">还没有登记相关事实。</p>
          ) : null}
          {facts.kind === 'ok' ? (
            <ul className="mt-1 space-y-2">
              {visibleFacts.map((row) => {
                const subject = namesById.get(row.subject_entity_id) ?? row.subject_entity_id;
                const object = row.object_entity_id
                  ? namesById.get(row.object_entity_id) ?? row.object_entity_id
                  : row.object_value || '（无对象）';
                return (
                  <li key={row.id} className="rounded-md border border-line bg-surface p-2" data-story-result-card>
                    <p className="break-words"><span className="font-medium">{subject}</span> {row.predicate} <span className="font-medium">{object}</span></p>
                    <p className="mt-1 text-[11px] text-ink-3">{row.status} · {row.confidence}</p>
                    <EvidenceList items={row.evidence} />
                  </li>
                );
              })}
            </ul>
          ) : null}
          {factPageError ? <p role="alert" className="mt-1 text-[12px] text-red">后续事实读不到：{factPageError}</p> : null}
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
        </section> : null}

      </div>

      {/* 卡脚（Figma 204）：来源与修订次数是只读事实；写操作的按钮在卡头。 */}
      <footer className="flex items-center gap-2 border-t border-line px-4 py-2.5 text-[11px] text-ink-3">
        <span>
          来源 · {sourcePath ? sourcePath : '手工录入'}
        </span>
        {/* 设计写的是「修订 N 次」，服务端只给当前版本号 —— 报版本号，不编一个次数。 */}
        <span>版本 {entity.revision_id.slice(0, 12)}</span>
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
  entityTypes: { id: string; label: string }[];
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
      className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-lg border border-line bg-inset p-3"
    >
      <header className="flex items-start gap-2 border-b border-line pb-2">
        <Button size="sm" variant="ghost" className="shrink-0" onClick={onBack}>
          返回人物与地点
        </Button>
        <div className="min-w-0 flex-1">
          <h2 className="text-[15px] font-semibold">新建资料</h2>
          <p className="mt-1 text-[12px] text-ink-2">先填名称和简介；保存后可在同一张资料卡继续完善。</p>
        </div>
        <Button size="sm" variant="quiet" disabled={busy} onClick={onBack}>取消</Button>
      </header>
      <form
        className="min-h-0 flex-1 overflow-auto py-3"
        aria-label="新建资料表单"
        onSubmit={(event) => { event.preventDefault(); onCreate(); }}
      >
        <label className="mb-3 block text-[11px] text-ink-3">
          资料类型
          <select
            aria-label="资料类型"
            className="mt-1 block w-full rounded border border-line bg-surface px-2 py-1 text-[13px] text-ink"
            value={kind}
            onChange={(event) => onKindChange(event.target.value)}
          >
            {entityTypes.map((type) => <option key={type.id} value={type.id}>{type.label}</option>)}
          </select>
        </label>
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
