import { authorErrorDetail } from '../../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { EntityScopeSections } from '../EntityScopeSections';
import { ProjectTextAreaField } from '../../../components/forms/ProjectTextAreaField';
import { storyConfidenceLabel, storyRelationTypeLabel, storyRelationshipStatusLabel } from '../storyLabels';
import {
  fetchRelationship,
  fetchRelationshipEpisodes,
  fetchStoryPositions,
  type StoryPositionRow,
  type StoryRelationshipEpisodeRow,
  type StoryRelationshipRow,
  type StoryRelationTypeOption,
} from '../../../services/story';
import { StoryResultPagination } from '../StoryResultPagination';
import type { StoryWriteOutcome } from '../../../state/story';

const FACT_CONFIDENCE_OPTIONS = ['confirmed', 'probable', 'uncertain'] as const;
const RELATIONSHIP_EPISODE_PAGE_SIZE = 49;

/** 分页列表的三种状态（与 `EntityDetailPanel` 里那份同形）。 */
type PagedListing<T> =
  | { kind: 'idle' | 'loading' }
  | { kind: 'ok'; rows: T[]; hasMore: boolean; offset: number }
  | { kind: 'failed'; detail: string };

/**
 * 资料的关系与证据（2026-11-23 审计 P3-1）。
 *
 * 从 `EntityDetailPanel.tsx` 搬出来：证据列表、关系阶段、关系卡。
 * 它们只吃关系行与回调，不碰资料本体的编辑状态。
 */

export function failureText(result: { kind: string; detail?: string }) {
  if (result.kind === 'unauthorized') return '登录状态已失效';
  return authorErrorDetail(result.detail || '读取失败');
}

export function storyWriteFailureText(result: { kind: string; message?: string; detail?: string }): string {
  if (result.kind === 'refused') return result.message || '未能保存，请核对修改内容。';
  if (result.kind === 'not-found') return '这条记录已经不存在。';
  if (result.kind === 'unauthorized') return '登录状态已失效。';
  if (result.kind === 'unknown-outcome') return '保存结果未知。';
  return authorErrorDetail(result.detail || '保存失败。');
}

export function cognitionTargetKey(recordType: string, recordId: string): string {
  return JSON.stringify([recordType, recordId]);
}

export function parseCognitionTarget(value: string): { recordType: string; recordId: string } | null {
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

export function evidenceText(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return '';
  const item = value as Record<string, unknown>;
  return [item.source, item.locator, item.quote]
    .filter((part): part is string => typeof part === 'string' && Boolean(part.trim()))
    .join(' · ');
}

export function EvidenceList({ items, compactEmpty = false }: { items: unknown[]; compactEmpty?: boolean }) {
  const rows = items.map(evidenceText).filter(Boolean);
  if (rows.length === 0) return <p className={compactEmpty ? 'mt-2 text-meta text-ink-3' : 'text-ui text-ink-3'}>暂无登记的原文证据。</p>;
  return (
    <ul className="mt-1 space-y-1 text-ui text-ink-2">
      {rows.map((row, index) => <li key={`${index}:${row}`} className="break-words">{row}</li>)}
    </ul>
  );
}

export function RelationshipPhases({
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
        {episodes.kind === 'failed' ? <p role="status" className="text-ui text-red">阶段读不到：{authorErrorDetail(episodes.detail)}</p> : null}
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

export function RelationshipCard({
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
  const [managementOpen, setManagementOpen] = useState(false);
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
      : '关系未保存。请读取最新保存的版本，确认后再继续。');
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
    <li className="material-relationship border-b border-line-soft py-4" data-story-result-card>
      <p className="flex min-w-0 flex-wrap items-center gap-2 break-words [overflow-wrap:anywhere]">
        <span className="text-body font-medium text-ink">{otherName}</span>
        <span className="rounded-chip bg-accent-tint px-2 py-0.5 text-ui text-accent-ink">{storyRelationTypeLabel(relationship.relation_type, relationTypes)}</span>
        <span className="text-meta text-ink-3">{storyRelationshipStatusLabel(relationship.status)}</span>
      </p>
      {relationship.notes ? <p className="mt-2 max-w-prose whitespace-pre-wrap break-words [overflow-wrap:anywhere] text-body leading-7 text-ink">{relationship.notes}</p> : null}
      <EvidenceList items={relationship.evidence} compactEmpty />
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
          {latest.kind === 'failed' ? <p role="alert" className="text-ui text-red">关系读不到：{authorErrorDetail(latest.detail)}</p> : null}
          {latest.kind === 'ready' ? (
            <div className="rounded-chip bg-inset p-2 text-ui text-ink-2">
              <p>最新保存的版本：{storyRelationTypeLabel(latest.row.relation_type, relationTypes)} · {storyRelationshipStatusLabel(latest.row.status)}{latest.row.notes ? ` · ${latest.row.notes}` : ''}</p>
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
                读取最新保存的版本
              </Button>
            ) : null}
            <Button size="sm" variant="ghost" disabled={saving} onClick={cancelEdit}>取消编辑</Button>
          </div>
        </div>
      ) : (
        <Button size="xs" variant="quiet" className="mt-1" onClick={beginEdit}>编辑关系</Button>
      )}
      <div className="mt-2 text-ui text-ink-2">
        <Button size="xs" variant="quiet" aria-expanded={managementOpen}
          aria-controls={`relationship-management-${relationship.id}`}
          onClick={() => {
            if (managementOpen && phasesExpanded) onPhasesExpandedChange(false);
            setManagementOpen((open) => !open);
          }}>更多关系操作</Button>
        <div id={`relationship-management-${relationship.id}`} hidden={!managementOpen}>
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
        </div>
      </div>
    </li>
  );
}

/** 卡片头那两格（名字/简介）在协调器里的区名。 */
