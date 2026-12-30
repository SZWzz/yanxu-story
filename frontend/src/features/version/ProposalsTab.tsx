import { useCallback, useEffect, useRef, useState } from 'react';
import { Book, GitCommit } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import {
  approvalFieldLabel,
  canonProposalKindLabel,
  formatHumanValue,
} from '../../lib/authorLabels';
import { newOperationId } from '../../lib/operationId';
import { localDateTime } from '../../lib/time';
import { fetchChapters, fetchEntities } from '../../services/story';
import {
  fetchPendingCanonProposals,
  fetchPendingProposals,
  type CanonProposal,
  type PendingProposal,
} from '../../services/version';
import {
  adoptBlueprintDraft,
  fetchBlueprintCurrent,
  fetchBlueprintDraft,
  rejectBlueprintProposal,
} from '../blueprint/services';
import { useBlueprintStore } from '../blueprint/state';
import type { BlueprintContent, BlueprintCurrent } from '../blueprint/types';
import { useAgentStore } from '../../state/agent';
import { BlueprintProposalDiff } from './BlueprintProposalDiff';
import { StoryMaterialWorkflowPanel } from '../story/StoryMaterialWorkflowPanel';
import { SPLIT_LAYOUT, SPLIT_LIST, blueprintWriteErrorText } from './versionShared';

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
  const [selected, setSelected] = useState<SelectedProposal>(null);
  const [detail, setDetail] = useState<{
    draft: BlueprintContent;
    current: BlueprintCurrent;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [missingTargetNotice, setMissingTargetNotice] = useState<string | null>(null);
  const handledTarget = useRef<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [labels, setLabels] = useState<{
    entityNames: Map<string, string>;
    chapterTitles: Map<string, string>;
  }>({ entityNames: new Map(), chapterTitles: new Map() });

  const load = useCallback(async () => {
    setLoading(true);
    const [blueprints, canonResult] = await Promise.all([
      fetchPendingProposals(projectId),
      fetchPendingCanonProposals(projectId),
    ]);
    setLoading(false);
    if (blueprints.kind !== 'ok') {
      setError(blueprints.kind === 'failed' ? blueprints.detail : '提案读取失败');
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
  }, [load]);

  useEffect(() => {
    handledTarget.current = null;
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
  const selectedId = selectedProposal?.id ?? null;
  const selectedScopeKey = selectedProposal?.scope_key ?? null;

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
    if (!selectedId || !selectedScopeKey) {
      setDetail(null);
      return;
    }
    let live = true;
    void Promise.all([
      fetchBlueprintDraft(projectId, selectedId),
      fetchBlueprintCurrent(projectId, selectedScopeKey),
    ]).then(([draft, current]) => {
      if (!live) return;
      if (draft.kind !== 'ok' || current.kind !== 'ok') {
        setError('这一条提案读不出来');
        setDetail(null);
        return;
      }
      setDetail({ draft: draft.value.content, current: current.value });
    });
    return () => {
      live = false;
    };
  }, [projectId, selectedId, selectedScopeKey]);

  const adopt = useCallback(async () => {
    if (!selectedProposal) return;
    setBusy(true);
    setNotice(null);
    const current = await fetchBlueprintCurrent(projectId, selectedProposal.scope_key);
    if (current.kind !== 'ok') {
      setBusy(false);
      setNotice('读不到当前蓝图');
      return;
    }
    const result = await adoptBlueprintDraft(projectId, {
      draft_id: selectedProposal.id,
      expected_draft_revision: selectedProposal.revision,
      expected_current_hash: current.value.content_hash,
      expected_adopted_revision_id: current.value.adopted_revision_id,
      operation_id: newOperationId(),
    });
    setBusy(false);
    if (result.kind !== 'ok') {
      setNotice(blueprintWriteErrorText(result, '采用没有完成'));
      return;
    }
    setMissingTargetNotice(null);
    setNotice('已采用这一版蓝图。');
    await load();
  }, [projectId, selectedProposal, load]);

  const reject = useCallback(async () => {
    if (!selectedProposal) return;
    setBusy(true);
    setNotice(null);
    const result = await rejectBlueprintProposal(projectId, selectedProposal.id, {
      expected_draft_revision: selectedProposal.revision,
      operation_id: newOperationId(),
    });
    setBusy(false);
    if (result.kind !== 'ok') {
      setNotice(blueprintWriteErrorText(result, '驳回没有完成'));
      return;
    }
    setMissingTargetNotice(null);
    setNotice('已驳回这一条提案。');
    await load();
  }, [projectId, selectedProposal, load]);

  const copyToEdit = useCallback(() => {
    if (!selectedProposal || !detail) return;
    // 种子交给蓝图工作区去种：它读完 current 之后才种，否则会被编辑器挂载时的基线覆盖。
    useBlueprintStore
      .getState()
      .requestCopyToEdit(projectId, selectedProposal.scope_key, detail.draft);
    onOpenBlueprint?.(selectedProposal.scope_key);
  }, [selectedProposal, detail, projectId, onOpenBlueprint]);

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
          资料盘点工作流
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
          {loading ? '读取中…' : `${total} 条待确认 · ${proposals.length} 条蓝图 · ${canon.length} 条正典`}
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
              aria-selected={selected?.kind === 'blueprint' && selected.id === row.id}
              onClick={() => {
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
                {row.origin === 'ai' ? 'Agent 提案' : '手工副本'} · {localDateTime(row.updated_at)}
              </span>
            </button>
          ))}
          {canon.map((row) => {
            const ownerSessionId = sessionIdOfCanonProposal(row);
            const ownerInSessions = Boolean(
              ownerSessionId && sessions.some((session) => session.id === ownerSessionId),
            );
            const ownerTitle = ownerSessionId
              ? sessions.find((s) => s.id === ownerSessionId)?.title
              : undefined;
            const isSelected = selected?.kind === 'canon' && selected.id === row.id;
            const targetName = canonProposalTargetName(row, labels);
            const kindLabel = canonProposalKindLabel(row.kind);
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
                  onClick={() => {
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
                    正典提案 · {localDateTime(row.created_at)}
                    {ownerTitle ? ` · ${ownerTitle}` : ''}
                  </span>
                </button>
                {ownerSessionId && ownerInSessions && onSelectTask ? (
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
        {notice ? (
          <p role="status" className="mb-3 text-ui text-ink-2">
            {notice}
          </p>
        ) : null}
        {selectedProposal ? (
          <>
            <h2 className="text-body font-semibold text-ink">{selectedProposal.scope_label}</h2>
            <p className="text-meta text-ink-3">
              {selectedProposal.origin === 'ai' ? 'Agent 提案' : '手工副本'} ·{' '}
              {localDateTime(selectedProposal.updated_at)} ·{' '}
              {selectedProposal.freshness.state === 'fresh' ? '基于当前蓝图' : '基于旧版蓝图'}
            </p>
            {detail ? (
              <div className="mt-3" data-testid="version-proposal-diff">
                <BlueprintProposalDiff
                  before={detail.current.content}
                  after={detail.draft}
                  labels={labels}
                />
              </div>
            ) : (
              <p className="mt-3 text-ui text-ink-3">正在读取差异…</p>
            )}
            <div className="flex flex-wrap items-center gap-3 pt-4">
              <Button size="sm" variant="primary" disabled={busy} onClick={() => void adopt()}>
                {busy ? '正在处理…' : '采用这一版'}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={busy || !detail || !onOpenBlueprint}
                onClick={copyToEdit}
              >
                以此提案编辑
              </Button>
              <Button size="sm" variant="quiet" disabled={busy} onClick={() => void reject()}>
                驳回
              </Button>
              <span className="text-meta text-ink-3">
                采用会新增一个蓝图版本；当前这一版不会丢。
              </span>
            </div>
          </>
        ) : selectedCanon ? (
          <CanonProposalDetail
            proposal={selectedCanon}
            labels={labels}
            sessions={sessions}
            onSelectTask={onSelectTask}
          />
        ) : (
          <p className="text-ui text-ink-3">
            {canon.length > 0
              ? '正典提案在对话里确认；这里只列出它们，避免它们悄悄挂着。'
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
  labels,
  sessions,
  onSelectTask,
}: {
  proposal: CanonProposal;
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

  return (
    <div data-testid="version-canon-proposal-detail" className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-body font-semibold text-ink">
          {targetName ? `${kindLabel}：${targetName}` : kindLabel}
        </h2>
        <p className="text-meta text-ink-3">
          正典提案 · {localDateTime(proposal.created_at)}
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
        {ownerSessionId && ownerSession && onSelectTask ? (
          <Button size="sm" variant="primary" onClick={() => onSelectTask(ownerSessionId)}>
            前往对应对话确认 →
          </Button>
        ) : null}
        <span className="text-meta text-ink-3">
          正典提案需在发起它的对话中确认采用；此处可先核对详情，避免遗漏。
        </span>
      </div>
    </div>
  );
}
