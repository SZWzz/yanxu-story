import { useCallback, useEffect, useRef, useState } from 'react';
import { Book, GitCommit } from 'iconoir-react';

import { VOICE_FIELDS } from '../story/character-profile/characterProfileFields';
import { useChapterActions } from '../chapters/ChapterActions';
import { Button } from '../../components/ui/Button';
import {
  authorErrorDetail,
  approvalFieldLabel,
  canonProposalKindLabel,
  formatHumanValue,
} from '../../lib/authorLabels';
import { copyReviewedProposal, matchesProposal, proposalIsFresh, useProposalDecisions } from './blueprintReview';
import { localDateTime } from '../../lib/time';
import { fetchChapters, fetchEntities } from '../../services/story';
import {
  fetchPendingCanonProposals,
  fetchPendingProposals,
  type CanonProposal,
  type PendingProposal,
} from '../../services/version';
import {
  fetchBlueprintCurrent,
  fetchBlueprintDraft,
} from '../blueprint/services';
import type { BlueprintCurrent, BlueprintDraftDetail } from '../blueprint/types';
import { useAgentStore } from '../../state/agent';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { BlueprintProposalDiff } from './BlueprintProposalDiff';
import { StoryMaterialWorkflowPanel } from '../story/StoryMaterialWorkflowPanel';
import { settlementChapter, SettlementProposalReview } from './SettlementProposalReview';
import { SPLIT_LAYOUT, SPLIT_LIST } from './versionShared';

function sessionIdOfCanonProposal(row: CanonProposal): string | null {
  const payload = row.payload ?? {};
  for (const key of ['session_id', 'source_session_id']) {
    const val = payload[key];
    if (typeof val === 'string' && val.trim()) return val.trim();
  }
  const source = payload.source;
  if (source && typeof source === 'object' && !Array.isArray(source)) {
    const nested = (source as Record<string, unknown>).session_id;
    if (typeof nested === 'string' && nested.trim()) return nested.trim();
  }
  const scope = payload.scope;
  if (scope && typeof scope === 'object' && !Array.isArray(scope)) {
    const nested = (scope as Record<string, unknown>).session_id;
    if (typeof nested === 'string' && nested.trim()) return nested.trim();
  }
  const fromOperation = row.operation_id?.split(':')[0]?.trim();
  if (fromOperation) return fromOperation;
  return null;
}

type SelectedProposal = { kind: 'blueprint' | 'canon'; id: string } | null;

function canonProposalTargetName(
  row: CanonProposal,
  labels: { entityNames: Map<string, string>; chapterTitles: Map<string, string> },
): string | null {
  const affected = row.affected ?? {};
  const after = row.after ?? {};
  const payload = row.payload ?? {};
  const changes =
    payload.changes && typeof payload.changes === 'object' && !Array.isArray(payload.changes)
      ? (payload.changes as Record<string, unknown>)
      : {};
  const directName =
    (typeof affected.entity_name === 'string' && affected.entity_name.trim()) ||
    (typeof after.name === 'string' && after.name.trim()) ||
    (typeof after.title === 'string' && after.title.trim()) ||
    (typeof changes.name === 'string' && changes.name.trim()) ||
    (typeof changes.title === 'string' && changes.title.trim());
  if (directName) return directName;
  if (typeof affected.entity_id === 'string' && labels.entityNames.has(affected.entity_id)) {
    return labels.entityNames.get(affected.entity_id) ?? null;
  }
  if (typeof affected.chapter_id === 'string' && labels.chapterTitles.has(affected.chapter_id)) {
    return labels.chapterTitles.get(affected.chapter_id) ?? null;
  }
  return null;
}

function canonPreviewEntries(row: CanonProposal): Array<{
  key: string;
  label: string;
  beforeText: string | null;
  afterText: string;
}> {
  const before = row.before ?? {};
  const source =
    row.after && Object.keys(row.after).length > 0
      ? row.after
      : row.payload && typeof row.payload.changes === 'object' && row.payload.changes && !Array.isArray(row.payload.changes)
        ? (row.payload.changes as Record<string, unknown>)
        : row.payload ?? {};
  const hiddenKeys = new Set([
    'expected_revision_id',
    'expected_updated_at',
    'expected_source_fingerprint',
    'expected_profile_revisions',
    'expected_input_fingerprint',
    'expected_content_fingerprint',
    'expected_extension_definition_revisions',
    'source_fingerprint',
    'session_id',
    'source_session_id',
    'scope',
  ]);
  const entries: Array<{ key: string; label: string; beforeText: string | null; afterText: string }> = [];
  for (const [key, value] of Object.entries(source)) {
    if (hiddenKeys.has(key)) continue;
    const afterText = formatHumanValue(value);
    const hasBefore = Object.prototype.hasOwnProperty.call(before, key) && before[key] !== undefined;
    const beforeText = hasBefore ? formatHumanValue(before[key]) : null;
    if (beforeText !== null && beforeText === afterText) continue;
    entries.push({ key, label: approvalFieldLabel(key), beforeText, afterText });
    if (entries.length >= 16) break;
  }
  return entries;
}

function firstAvailableSelection(
  blueprints: PendingProposal[],
  canonRows: CanonProposal[],
): SelectedProposal {
  if (blueprints[0]) return { kind: 'blueprint', id: blueprints[0].id };
  if (canonRows[0]) return { kind: 'canon', id: canonRows[0].id };
  return null;
}

export function ProposalsTab({
  projectId,
  onOpenBlueprint,
  onSelectTask,
  initialView = 'proposals',
  onContinueWorkflow,
  targetProposalId = null,
  targetToken,
}: {
  projectId: string;
  onOpenBlueprint?: (scopeKey: string) => void;
  onSelectTask?: (sessionId: string) => void;
  initialView?: 'proposals' | 'workflows';
  onContinueWorkflow?: (prompt: string) => void;
  targetProposalId?: string | null;
  targetToken?: number;
}) {
  const sessions = useAgentStore((state) => state.sessions);
  const [view, setView] = useState<'proposals' | 'workflows'>(initialView);
  const [proposals, setProposals] = useState<PendingProposal[]>([]);
  const [canon, setCanon] = useState<CanonProposal[]>([]);
  const [proposalVersion] = useChapterWorkflowChanges(projectId, 'proposal');
  const [selected, setSelected] = useState<SelectedProposal>(null);
  const [review, setReview] = useState<{
    proposal: PendingProposal;
    draft: BlueprintDraftDetail;
    current: BlueprintCurrent;
  } | null>(null);
  const [reviewError, setReviewError] = useState('');
  const listEpoch = useRef(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const navigation = useChapterActions();
  const [notice, setNotice] = useState<string | null>(null);
  const [returnTo, setReturnTo] = useState<{ projectId: string; chapterId: string; message: string } | null>(null);
  const [missingTargetNotice, setMissingTargetNotice] = useState<string | null>(null);
  const handledTarget = useRef<string | null>(null);
  const decisions = useProposalDecisions(projectId);
  const { busy } = decisions;
  const [labels, setLabels] = useState<{
    entityNames: Map<string, string>;
    chapterTitles: Map<string, string>;
  }>({ entityNames: new Map(), chapterTitles: new Map() });

  const load = useCallback(async () => {
    const epoch = ++listEpoch.current;
    setLoading(true);
    setReview(null);
    setReviewError('');
    const [blueprints, canonResult] = await Promise.all([
      fetchPendingProposals(projectId),
      fetchPendingCanonProposals(projectId),
    ]);
    if (epoch !== listEpoch.current) return;
    setLoading(false);
    if (blueprints.kind !== 'ok') {
      setError(blueprints.kind === 'failed' ? authorErrorDetail(blueprints.detail) : '提案读取失败');
      return;
    }
    const canonRows = canonResult.kind === 'ok' ? canonResult.proposals : [];
    setError('');
    setProposals(blueprints.proposals);
    setCanon(canonRows);
    setSelected((current) => {
      if (current?.kind === 'blueprint' && blueprints.proposals.some((row) => row.id === current.id)) {
        return current;
      }
      if (current?.kind === 'canon' && canonRows.some((row) => row.id === current.id)) {
        return current;
      }
      return firstAvailableSelection(blueprints.proposals, canonRows);
    });
  }, [projectId]);

  useEffect(() => {
    void load();
    return () => { listEpoch.current += 1; };
  }, [load, decisions.epoch, proposalVersion]);

  useEffect(() => {
    handledTarget.current = null;
    setNotice(null);
    setReturnTo(null);
    setMissingTargetNotice(null);
  }, [projectId]);

  useEffect(() => {
    let live = true;
    void Promise.all([
      fetchChapters(projectId),
      fetchEntities(projectId, { limit: 200 }),
    ]).then(([chaptersResult, entitiesResult]) => {
      if (!live) return;
      setLabels({
        chapterTitles:
          chaptersResult.kind === 'ok'
            ? new Map(chaptersResult.chapters.map((row) => [row.id, row.title]))
            : new Map(),
        entityNames:
          entitiesResult.kind === 'ok'
            ? new Map(entitiesResult.entities.map((row) => [row.id, row.name]))
            : new Map(),
      });
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  const selectedProposal = selected?.kind === 'blueprint'
    ? (proposals.find((row) => row.id === selected.id) ?? null)
    : null;
  const selectedCanon = selected?.kind === 'canon'
    ? (canon.find((row) => row.id === selected.id) ?? null)
    : null;
  const chapterId = selectedCanon && settlementChapter(selectedCanon);
  // Do not display the previous diff for even one render while the selection changes.
  const detail = !loading && !error && review?.proposal === selectedProposal
    && review.current.project_id === projectId ? review : null;
  const canAdopt = detail && proposalIsFresh(detail);
  const blocked = busy || decisions.pending.some(op => op.scope === selectedProposal?.scope_key);
  useEffect(() => {
    if (!targetProposalId) {
      setMissingTargetNotice(null);
      return;
    }
    setView('proposals');
    if (loading) return;
    const key = `${targetToken ?? 0}:${targetProposalId}`;
    if (handledTarget.current === key) return;
    handledTarget.current = key;
    const scrollToSelector = (selector: string) => {
      const scroll = () => {
        document.querySelector<HTMLElement>(selector)?.scrollIntoView?.({ block: 'nearest' });
      };
      if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
        window.requestAnimationFrame(scroll);
      } else {
        scroll();
      }
    };
    if (proposals.some((row) => row.id === targetProposalId)) {
      setSelected({ kind: 'blueprint', id: targetProposalId });
      setMissingTargetNotice(null);
      scrollToSelector(`[data-testid="version-proposal-row"][data-proposal-id="${targetProposalId}"]`);
      return;
    }
    if (canon.some((row) => row.id === targetProposalId)) {
      setSelected({ kind: 'canon', id: targetProposalId });
      setMissingTargetNotice(null);
      scrollToSelector(`[data-testid="version-canon-proposal-row"][data-proposal-id="${targetProposalId}"]`);
      return;
    }
    setMissingTargetNotice('该提案已采用、已驳回或不存在于当前项目。');
    setSelected(firstAvailableSelection(proposals, canon));
  }, [canon, loading, proposals, targetProposalId, targetToken]);

  useEffect(() => {
    setReview(null);
    setReviewError('');
    if (!selectedProposal || loading || error) return;
    let live = true;
    void Promise.all([
      fetchBlueprintDraft(projectId, selectedProposal.id),
      fetchBlueprintCurrent(projectId, selectedProposal.scope_key),
    ]).then(([draft, current]) => {
      if (!live) return;
      if (draft.kind !== 'ok' || current.kind !== 'ok'
        || !matchesProposal(projectId, selectedProposal, draft.value, current.value)) {
        setReviewError('无法核对这份提案。请重新读取后再决定。');
        return;
      }
      setReview({ proposal: selectedProposal, draft: draft.value, current: current.value });
    }).catch(() => {
      if (live) setReviewError('暂时读不到提案，请稍后再试。');
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedProposal, loading, error]);

  async function decide(action: 'adopt' | 'reject') {
    if (blocked || !detail || (action === 'adopt' && !canAdopt)) return;
    setNotice(null);
    const epoch = listEpoch.current;
    const result = await decisions.decide(detail, action);
    if (epoch !== listEpoch.current) return;
    if (result === 'applied') {
      setMissingTargetNotice(null);
      setNotice(action === 'adopt' ? '已采用这一版蓝图。' : '已驳回这一条提案。');
    } else if (result === 'conflict') {
      setReview(null);
      setReviewError('提案或蓝图有更新，请重新核对。');
    }
  }

  function copyToEdit() {
    if (blocked || !detail || !onOpenBlueprint) return;
    copyReviewedProposal(detail);
    onOpenBlueprint(detail.proposal.scope_key);
  }

  useEffect(() => {
    setView(initialView);
  }, [initialView]);

  const total = proposals.length + canon.length;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center gap-1 border-b border-line-soft px-4 py-2">
        <Button
          size="xs"
          variant={view === 'proposals' ? 'primary' : 'quiet'}
          aria-pressed={view === 'proposals'}
          onClick={() => setView('proposals')}
        >
          待审提案
        </Button>
        <Button
          size="xs"
          variant={view === 'workflows' ? 'primary' : 'quiet'}
          aria-pressed={view === 'workflows'}
          onClick={() => setView('workflows')}
        >
          核对资料
        </Button>
      </div>
      {view === 'workflows' ? (
        <div className="min-h-0 flex-1 overflow-auto p-4">
          <StoryMaterialWorkflowPanel
            projectId={projectId}
            onContinue={onContinueWorkflow ?? (() => undefined)}
          />
        </div>
      ) : (
    <div className={`${SPLIT_LAYOUT} min-h-0 flex-1`} data-testid="version-proposals">
      <div className={SPLIT_LIST}>
        <div className="shrink-0 border-b border-line-soft px-3 py-2 font-mono numeric text-meta text-ink-3">
          {loading ? '读取中…' : `${total} 条待确认 · ${proposals.length} 条蓝图 · ${canon.length} 条设定`}
        </div>
        {missingTargetNotice ? (
          <p
            role="status"
            data-testid="proposal-target-notice"
            className="border-b border-line-soft px-3 py-2 text-ui text-orange"
          >
            {missingTargetNotice}
          </p>
        ) : null}
        <div role="listbox" aria-label="待审提案" className="min-h-0 flex-1 overflow-auto py-1">
          {error ? <p className="px-3 py-2 text-ui text-orange">{error}</p> : null}
          {proposals.map((row) => (
            <button
              key={row.id}
              type="button"
              role="option"
              data-testid="version-proposal-row"
              data-proposal-id={row.id}
              disabled={busy || loading}
              aria-selected={selected?.kind === 'blueprint' && selected.id === row.id}
              onClick={() => {
                setNotice(null);
                setSelected({ kind: 'blueprint', id: row.id });
                setMissingTargetNotice(null);
              }}
              className={
                selected?.kind === 'blueprint' && selected.id === row.id
                  ? 'flex w-full flex-col gap-1 bg-accent-tint px-3 py-2 text-left'
                  : 'flex w-full flex-col gap-1 px-3 py-2 text-left hover:bg-hover'
              }
            >
              <span className="flex items-center gap-1">
                <Book width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
                <span className="truncate text-ui text-ink">{row.scope_label}</span>
                <span className="flex-1" />
                <span
                  className={
                    row.freshness.state === 'fresh'
                      ? 'rounded-chip bg-green/15 px-1 text-meta text-green'
                      : 'rounded-chip bg-orange/15 px-1 text-meta text-orange'
                  }
                >
                  {row.freshness.state === 'fresh' ? '有效' : '已过期'}
                </span>
              </span>
              <span className="text-meta text-ink-3">
                {row.origin === 'ai' ? '助手提案' : '手工副本'} · {localDateTime(row.updated_at)}
              </span>
            </button>
          ))}
          {canon.map((row) => {
            const sourceChapter = settlementChapter(row);
            const ownerSessionId = sessionIdOfCanonProposal(row);
            const ownerInSessions = Boolean(
              ownerSessionId && sessions.some((session) => session.id === ownerSessionId),
            );
            const ownerTitle = ownerSessionId
              ? sessions.find((s) => s.id === ownerSessionId)?.title
              : undefined;
            const isSelected = selected?.kind === 'canon' && selected.id === row.id;
            const targetName = sourceChapter ? labels.chapterTitles.get(sourceChapter) : canonProposalTargetName(row, labels);
            const kindLabel = sourceChapter ? '章末回顾' : canonProposalKindLabel(row.kind);
            return (
              <div
                key={row.id}
                role="option"
                data-testid="version-canon-proposal-row"
                data-proposal-id={row.id}
                aria-selected={isSelected}
                className={
                  isSelected
                    ? 'flex flex-col gap-1 bg-accent-tint px-3 py-2'
                    : 'flex flex-col gap-1 px-3 py-2 hover:bg-hover'
                }
              >
                <button
                  type="button"
                  disabled={busy || loading}
                  onClick={() => {
                    setNotice(null);
                    setSelected({ kind: 'canon', id: row.id });
                    setMissingTargetNotice(null);
                  }}
                  className="flex w-full flex-col gap-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <span className="flex items-center gap-1">
                    <GitCommit width={12} height={12} aria-hidden="true" className="shrink-0 text-ink-3" />
                    <span className="truncate text-ui text-ink">
                      {targetName ? `${kindLabel}：${targetName}` : kindLabel}
                    </span>
                  </span>
                  <span className="text-meta text-ink-3">
                    设定提案 · {localDateTime(row.created_at)}
                    {ownerTitle ? ` · ${ownerTitle}` : ''}
                  </span>
                </button>
                {sourceChapter ? null : ownerSessionId && ownerInSessions && onSelectTask ? (
                  <Button
                    size="xs"
                    variant="quiet"
                    className="self-start"
                    onClick={() => onSelectTask(ownerSessionId)}
                  >
                    前往对应对话确认 →
                  </Button>
                ) : (
                  <span className="text-meta text-ink-3">在对话里确认</span>
                )}
              </div>
            );
          })}
          {!loading && total === 0 ? (
            <p className="px-3 py-2 text-ui text-ink-3">没有待确认的提案。</p>
          ) : null}
        </div>
      </div>
      <div className="min-h-0 min-w-0 overflow-auto px-5 py-4">
        {decisions.pending.map(op => (
          <div role="alert" key={op.operation} className="mb-3 flex flex-wrap gap-1 text-ui text-orange">
            {op.action === 'adopt' ? '采用' : op.action === 'reject' ? '驳回' : '另存'}结果待核对
            <Button variant="secondary" disabled={busy} onClick={async () => {
              const result = await decisions.check(op);
              if (result) setNotice(result === 'applied' ? '上次操作已生效。' : '上次操作未生效。');
            }}>核对结果</Button>
          </div>
        ))}
        {decisions.error && <p role="alert" className="text-ui text-orange">{decisions.error}</p>}
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
            {returnTo?.projectId === projectId && returnTo.message === notice && navigation?.projectId === projectId && (
              <Button size="xs" variant="quiet" onClick={() => navigation.workflow(returnTo.chapterId, 'continuity')}>返回本章</Button>
            )}
          </p>
        ) : null}
        {selectedProposal ? (
          <>
            <h2 className="text-body font-semibold text-ink">{selectedProposal.scope_label}</h2>
            <p className="text-meta text-ink-3">
              {selectedProposal.origin === 'ai' ? '助手提案' : '手工副本'} ·{' '}
              {localDateTime(selectedProposal.updated_at)} ·{' '}
              {(detail ? canAdopt : selectedProposal.freshness.state === 'fresh') ? '基于当前蓝图' : '基于旧版蓝图'}
            </p>
            {detail ? (
              <div className="mt-3" data-testid="version-proposal-diff">
                <BlueprintProposalDiff
                  before={detail.current.content}
                  after={detail.draft.content}
                  projectId={projectId}
                  unavailableVoices={detail.draft.source?.book_settings?.unavailable_voice_count}
                  labels={labels}
                />
              </div>
            ) : reviewError ? (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <p className="text-ui text-orange" role="alert">{reviewError}</p>
                <Button size="sm" variant="quiet" onClick={() => void load()}>重新读取提案</Button>
              </div>
            ) : (
              <p className="mt-3 text-ui text-ink-3">正在读取差异…</p>
            )}
            <div className="flex flex-wrap items-center gap-3 pt-4">
              <Button size="sm" variant="primary" disabled={blocked || !canAdopt} onClick={() => void decide('adopt')}>
                {busy ? '正在处理…' : '采用这一版'}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={blocked || !detail || !onOpenBlueprint}
                onClick={copyToEdit}
              >
                以此提案编辑
              </Button>
              <Button size="sm" variant="quiet" disabled={blocked || !detail} onClick={() => void decide('reject')}>
                驳回
              </Button>
              <span className="text-meta text-ink-3">
                {detail && !canAdopt ? '蓝图有更新。可以复制提案，对照后再编辑。' : '采用会新增一个蓝图版本，当前版本仍会保留。'}
              </span>
            </div>
          </>
        ) : selectedCanon && chapterId ? (
          !loading && !error && <SettlementProposalReview
            key={JSON.stringify([projectId, selectedCanon.id])}
            projectId={projectId}
            chapterId={chapterId}
            title={labels.chapterTitles.get(chapterId)}
            row={selectedCanon}
            onResolved={message => {
              setReturnTo({ projectId, chapterId, message });
              setNotice(message);
              setMissingTargetNotice(null);
              setCanon(rows => rows.filter(row => row.id !== selectedCanon.id));
            }}
          />
        ) : selectedCanon ? (
          <CanonProposalDetail
            proposal={selectedCanon}
            onOpenVoice={navigation?.projectId === projectId
              ? entityId => navigation.open({ kind: 'story-entity', entityId }) : undefined}
            labels={labels}
            sessions={sessions}
            onSelectTask={onSelectTask}
          />
        ) : (
          <p className="text-ui text-ink-3">
            {canon.length > 0
              ? '请回到原对话确认是否采用设定提案。'
              : '没有待确认的提案。'}
          </p>
        )}
      </div>
    </div>
      )}
    </div>
  );
}

function CanonProposalDetail({
  proposal,
  onOpenVoice,
  labels,
  sessions,
  onSelectTask,
}: {
  proposal: CanonProposal;
  onOpenVoice?: (id: string) => void;
  labels: { entityNames: Map<string, string>; chapterTitles: Map<string, string> };
  sessions: readonly { id: string; title?: string }[];
  onSelectTask?: (sessionId: string) => void;
}) {
  const ownerSessionId = sessionIdOfCanonProposal(proposal);
  const ownerSession = ownerSessionId
    ? sessions.find((session) => session.id === ownerSessionId) ?? null
    : null;
  const kindLabel = canonProposalKindLabel(proposal.kind);
  const targetName = canonProposalTargetName(proposal, labels);
  const entries = canonPreviewEntries(proposal);
  const risks = proposal.risks ?? [];
  const profile = proposal.after?.profile;
  const voiceId = proposal.kind === 'material_update' && typeof proposal.payload?.entity_id === 'string' &&
    profile && typeof profile === 'object' && VOICE_FIELDS.some(field => ('builtin:' + field.id) in profile)
    ? proposal.payload.entity_id : null;

  return (
    <div data-testid="version-canon-proposal-detail" className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-body font-semibold text-ink">
          {targetName ? `${kindLabel}：${targetName}` : kindLabel}
        </h2>
        <p className="text-meta text-ink-3">
          设定提案 · {localDateTime(proposal.created_at)}
          {ownerSession?.title ? ` · 来自对话「${ownerSession.title}」` : ''}
        </p>
      </div>
      {proposal.commit_message ? (
        <p className="rounded-control border border-line-soft bg-inset px-3 py-2 text-ui text-ink-2">
          {proposal.commit_message}
        </p>
      ) : null}
      {entries.length > 0 ? (
        <section className="flex flex-col gap-2" aria-label="变更内容">
          <h3 className="text-meta font-medium text-ink-3">变更内容预览</h3>
          <dl className="flex flex-col divide-y divide-line-soft rounded-control border border-line-soft bg-surface">
            {entries.map((entry) => (
              <div key={entry.key} className="flex flex-col gap-1 px-3 py-2 text-ui">
                <dt className="text-meta font-medium text-ink-3">{entry.label}</dt>
                <dd className="whitespace-pre-wrap break-words text-ink">
                  {entry.beforeText !== null ? (
                    <span className="text-ink-3 line-through">{entry.beforeText}</span>
                  ) : null}
                  {entry.beforeText !== null ? <span aria-hidden="true" className="px-2 text-ink-3">→</span> : null}
                  <span>{entry.afterText}</span>
                </dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}
      {risks.length > 0 ? (
        <section className="flex flex-col gap-1" aria-label="风险提示">
          <h3 className="text-meta font-medium text-orange">风险提示</h3>
          <ul className="flex flex-col gap-1 rounded-control border border-orange/25 bg-orange-tint/40 px-3 py-2 text-ui text-ink-2">
            {risks.map((risk, index) => (
              <li key={`${risk.code ?? 'risk'}:${index}`}>
                {risk.message || risk.code || '请注意核对关联设定'}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <div className="flex flex-wrap items-center gap-3 pt-2">
        {voiceId && onOpenVoice ? (
          <Button size="sm" variant="primary" onClick={() => onOpenVoice(voiceId)}>在人物资料中审阅</Button>
        ) : ownerSessionId && ownerSession && onSelectTask ? (
          <Button size="sm" variant="primary" onClick={() => onSelectTask(ownerSessionId)}>
            前往对应对话确认 →
          </Button>
        ) : null}
        <span className="text-meta text-ink-3">
          {voiceId ? '在对应人物资料中逐项核对助手建议，选择要采用的内容。' : '请核对修改内容，再回到原对话决定是否采用。'}
        </span>
      </div>
    </div>
  );
}
