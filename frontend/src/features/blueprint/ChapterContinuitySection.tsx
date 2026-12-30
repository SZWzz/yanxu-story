import { useEffect, useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { ProjectTextAreaField } from '../../components/forms/ProjectTextAreaField';
import {
  CONTINUITY_TRANSITION_MODE_LABELS,
  continuitySourceKindLabel,
  continuityStatusLabel,
} from '../../lib/authorLabels';
import { fetchChapterSettlement, proposeCanonFromSettlement } from './services';
import type {
  BlueprintContinuity,
  BlueprintContinuityEntryState,
  BlueprintContinuityExitState,
  BlueprintContinuityStatus,
  BlueprintPredecessorHandoff,
  ChapterBlueprintContent,
  ChapterSettlementRecord,
} from './types';

const TRANSITION_OPTIONS = Object.entries(CONTINUITY_TRANSITION_MODE_LABELS).map(([id, label]) => ({
  id,
  label,
}));

const PROPOSAL_STATUS_LABELS: Record<string, string> = {
  pending: '待作者采用',
  proposed: '待作者采用',
  committed: '已采用并写入正典',
  adopted: '已采用',
  rejected: '已驳回',
  superseded: '已被取代',
};

const UNMATCHED_ITEM_KIND_LABELS: Record<string, string> = {
  new_fact: '新事实',
  resolved_thread: '已收束线索',
};

type UnmatchedSettlementItem = {
  kind: string;
  text: string;
  reason?: string;
  message?: string;
};

function proposalStatusLabel(status?: string | null): string {
  if (!status) return '待作者采用';
  return PROPOSAL_STATUS_LABELS[status] ?? status;
}

function unmatchedItemKindLabel(kind: string): string {
  return UNMATCHED_ITEM_KIND_LABELS[kind] ?? kind;
}

function linesToList(value: string): string[] {
  return value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
}

function listToLines(items?: string[]): string {
  return Array.isArray(items) ? items.join('\n') : '';
}

function compactState<T extends BlueprintContinuityEntryState>(state: T): T | undefined {
  const hasAny = Object.values(state).some((value) =>
    Array.isArray(value) ? value.length > 0 : Boolean(String(value ?? '').trim()),
  );
  return hasAny ? state : undefined;
}

export function isStaleContinuityStatus(status?: BlueprintContinuityStatus | null): boolean {
  return status?.state === 'predecessor_changed' || status?.state === 'settlement_updated';
}

export function ChapterContinuitySection({
  projectId,
  chapterId,
  content,
  predecessorHandoff,
  continuityStatus,
  disabled,
  refreshToken,
  onOpenProposalLink,
  onChange,
}: {
  projectId?: string;
  chapterId?: string;
  content: ChapterBlueprintContent;
  predecessorHandoff?: BlueprintPredecessorHandoff | null;
  continuityStatus?: BlueprintContinuityStatus | null;
  disabled?: boolean;
  refreshToken?: number;
  onOpenProposalLink?: (link: string) => void;
  onChange: (next: ChapterBlueprintContent) => void;
}) {
  const continuity: BlueprintContinuity = content.continuity ?? {};
  const entry: BlueprintContinuityEntryState = continuity.entry_state ?? {};
  const exit: BlueprintContinuityExitState = continuity.exit_state ?? {};
  const stale = isStaleContinuityStatus(continuityStatus);
  const [effectiveSettlement, setEffectiveSettlement] = useState<ChapterSettlementRecord | null>(null);
  const [proposalBusy, setProposalBusy] = useState(false);
  const [proposalNotice, setProposalNotice] = useState<string | null>(null);
  const [proposalError, setProposalError] = useState<string | null>(null);
  const [proposalLink, setProposalLink] = useState<string | null>(null);
  const [unmatchedItems, setUnmatchedItems] = useState<UnmatchedSettlementItem[]>([]);
  const scopeKey = `${projectId ?? ''}:${chapterId ?? ''}`;
  const scopeKeyRef = useRef(scopeKey);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    scopeKeyRef.current = scopeKey;
    setEffectiveSettlement(null);
    setProposalBusy(false);
    setProposalNotice(null);
    setProposalError(null);
    setProposalLink(null);
    setUnmatchedItems([]);
  }, [projectId, chapterId, scopeKey]);

  useEffect(() => {
    if (!projectId || !chapterId || typeof fetchChapterSettlement !== 'function') {
      setEffectiveSettlement(null);
      return;
    }
    const controller = new AbortController();
    let active = true;
    void fetchChapterSettlement(projectId, chapterId, controller.signal)
      .then((result) => {
        if (!active || controller.signal.aborted) return;
        setEffectiveSettlement(result.kind === 'ok' ? result.value.effective_settlement : null);
      })
      .catch(() => {
        if (active && !controller.signal.aborted) setEffectiveSettlement(null);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [projectId, chapterId, refreshToken]);

  const settlementStale = effectiveSettlement?.freshness?.state === 'stale';
  const settlementHasUpdates = Boolean(
    (effectiveSettlement?.payload?.new_facts?.length ?? 0)
    || (effectiveSettlement?.payload?.resolved_threads?.length ?? 0),
  );

  const proposeCanon = async () => {
    if (!projectId || !chapterId || proposalBusy) return;
    const targetScope = scopeKey;
    setProposalBusy(true);
    setProposalError(null);
    setProposalNotice(null);
    setProposalLink(null);
    setUnmatchedItems([]);
    const result = await proposeCanonFromSettlement(projectId, chapterId);
    if (!mountedRef.current || scopeKeyRef.current !== targetScope) return;
    setProposalBusy(false);
    if (result.kind === 'ok') {
      const nextUnmatched = Array.isArray(result.unmatched_items) ? result.unmatched_items : [];
      setUnmatchedItems(nextUnmatched);
      if (result.proposal) {
        const nextLink = result.link
          ?? (result.proposal.proposal_id
            ? `yanxu://version/proposals?proposal=${encodeURIComponent(result.proposal.proposal_id)}`
            : null);
        setProposalLink(nextLink);
        setProposalNotice(
          `已生成待审正典同步提案（${proposalStatusLabel(result.proposal.status)}）。正典尚未修改。`,
        );
      } else {
        setProposalLink(null);
        setProposalNotice(result.message ?? '未找到可直接映射的正典变更项，请根据未匹配清单手动核对。');
      }
      return;
    }
    if (result.kind === 'unauthorized') {
      setProposalError('登录状态已失效，无法生成正典同步提案。');
      return;
    }
    setProposalError(result.message || '正典同步提案生成失败。');
  };

  const updateContinuity = (patch: Partial<BlueprintContinuity>) => {
    const merged: BlueprintContinuity = {
      ...continuity,
      ...patch,
    };
    const nextEntry = merged.entry_state ? compactState(merged.entry_state) : undefined;
    const nextExit = merged.exit_state ? compactState(merged.exit_state) : undefined;
    const hasInherits = Boolean(
      merged.inherits_from?.chapter_id
        || merged.inherits_from?.blueprint_revision_id
        || merged.inherits_from?.settlement_id,
    );
    const mode = merged.transition_mode || 'direct';
    const note = merged.transition_note ?? '';

    if (!nextEntry && !nextExit && !hasInherits && mode === 'direct' && !note.trim()) {
      const rest = { ...content };
      delete rest.continuity;
      onChange(rest);
      return;
    }

    onChange({
      ...content,
      continuity: {
        transition_mode: mode,
        transition_note: note,
        ...(nextEntry ? { entry_state: nextEntry } : {}),
        ...(nextExit ? { exit_state: nextExit } : {}),
        ...(hasInherits ? { inherits_from: merged.inherits_from } : {}),
      },
    });
  };

  const syncFromPredecessor = () => {
    if (!predecessorHandoff?.exit_state || !predecessorHandoff.chapter_id) return;
    const upstream = predecessorHandoff.exit_state;
    updateContinuity({
      transition_mode: continuity.transition_mode || 'direct',
      inherits_from: {
        chapter_id: predecessorHandoff.chapter_id,
        blueprint_revision_id: predecessorHandoff.blueprint_revision_id,
        settlement_id: predecessorHandoff.settlement_id,
      },
      entry_state: {
        time_anchor: upstream.time_anchor ?? '',
        location: upstream.location ?? '',
        pov_knowledge: [...(upstream.pov_knowledge ?? [])],
        open_threads: [...(upstream.open_threads ?? [])],
        emotional_state: upstream.emotional_state ?? '',
      },
    });
  };

  return (
    <section
      aria-label="跨章承接"
      data-testid="chapter-continuity-section"
      className="grid gap-3 rounded-card border border-line bg-inset p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="text-ui font-semibold text-ink">跨章承接</h4>
          {continuityStatus?.state ? (
            <span
              className={
                stale
                  ? 'rounded-full border border-orange/40 bg-surface px-2 py-0.5 text-meta font-medium text-orange'
                  : 'rounded-full border border-line-strong bg-surface px-2 py-0.5 text-meta text-ink-2'
              }
            >
              {continuityStatusLabel(continuityStatus.state)}
            </span>
          ) : null}
        </div>
        {predecessorHandoff?.available && predecessorHandoff.exit_state ? (
          <Button
            size="xs"
            variant="secondary"
            disabled={disabled}
            onClick={syncFromPredecessor}
          >
            同步上一章出口到入场
          </Button>
        ) : null}
      </div>

      {stale && continuityStatus?.reason ? (
        <div
          role="alert"
          data-testid="continuity-stale-banner"
          className="rounded-control border border-orange/40 bg-surface px-3 py-2 text-meta text-orange"
        >
          {continuityStatus.reason}
        </div>
      ) : null}

      {projectId && chapterId ? (
        <div className="grid gap-2 rounded-control border border-line bg-surface p-2.5">
          {settlementStale ? (
            <p role="status" data-testid="canon-sync-stale-guidance" className="text-meta text-orange">
              正文已改动，先重跑结算再同步。
            </p>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-meta text-ink-2">
                {effectiveSettlement
                  ? settlementHasUpdates
                    ? '本章有效结算包含可同步的新事实或已解决线索。'
                    : '本章有效结算暂无可同步的正典更新项。'
                  : '本章暂无有效结算。'}
              </p>
              {effectiveSettlement && settlementHasUpdates ? (
                <Button
                  size="xs"
                  variant="secondary"
                  disabled={disabled || proposalBusy}
                  onClick={() => { void proposeCanon(); }}
                >
                  {proposalBusy ? '正在整理提案…' : '生成正典同步提案'}
                </Button>
              ) : null}
            </div>
          )}
          {proposalNotice ? (
            <div className="flex flex-wrap items-center gap-2">
              <p role="status" data-testid="canon-sync-notice" className="text-meta text-green">
                {proposalNotice}
              </p>
              {proposalLink && onOpenProposalLink ? (
                <Button
                  size="xs"
                  variant="secondary"
                  data-testid="canon-sync-proposal-link"
                  onClick={() => onOpenProposalLink(proposalLink)}
                >
                  前往待审提案
                </Button>
              ) : null}
            </div>
          ) : null}
          {unmatchedItems.length > 0 ? (
            <details
              open={proposalLink === null || undefined}
              data-testid="canon-sync-unmatched-list"
              className="rounded-control border border-orange/30 bg-inset px-2.5 py-2 text-meta"
            >
              <summary className="cursor-pointer font-medium text-orange">
                未匹配项（{unmatchedItems.length} 项）
              </summary>
              <ul className="mt-2 grid gap-1 text-ink-2">
                {unmatchedItems.map((item, idx) => (
                  <li key={`${item.kind}:${item.text}:${idx}`} className="flex flex-wrap items-baseline gap-2">
                    <span className="rounded-chip border border-line bg-surface px-1.5 py-0.5 text-meta text-ink-2">
                      {unmatchedItemKindLabel(item.kind)}
                    </span>
                    <span className="text-ink">{item.text}</span>
                    {item.message || item.reason ? (
                      <span className="text-ink-3">（{item.message || item.reason}）</span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
          {proposalError ? (
            <p role="alert" data-testid="canon-sync-error" className="text-meta text-orange">
              {proposalError}
            </p>
          ) : null}
        </div>
      ) : null}

      {!stale && continuityStatus?.warnings?.length ? (
        <ul className="grid gap-1 rounded-control border border-line bg-surface px-3 py-2 text-meta text-ink-2">
          {continuityStatus.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      ) : null}

      {predecessorHandoff?.available && predecessorHandoff.exit_state ? (
        <p className="text-meta text-ink-2">
          上游来源：{predecessorHandoff.chapter_title || '上一章'}（
          {continuitySourceKindLabel(predecessorHandoff.source_kind)}）
          {predecessorHandoff.exit_state.time_anchor ? ` · 时间：${predecessorHandoff.exit_state.time_anchor}` : ''}
          {predecessorHandoff.exit_state.location ? ` · 地点：${predecessorHandoff.exit_state.location}` : ''}
        </p>
      ) : null}

      <div className="grid gap-2 sm:grid-cols-2">
        <ProjectSelect
          label="过渡方式"
          ariaLabel="过渡方式"
          value={continuity.transition_mode || 'direct'}
          disabled={disabled}
          options={TRANSITION_OPTIONS}
          onChange={(value) => updateContinuity({ transition_mode: value || 'direct' })}
        />
        <ProjectTextField
          label="过渡说明"
          value={continuity.transition_note ?? ''}
          disabled={disabled}
          placeholder="例如：跳过雨夜赶路；切换至配角线"
          onChange={(value) => updateContinuity({ transition_note: value })}
        />
      </div>

      <div className="grid gap-2 rounded-control border border-line bg-surface p-2">
        <h5 className="text-meta font-medium text-ink-2">入场状态（开篇约束）</h5>
        <div className="grid gap-2 sm:grid-cols-3">
          <ProjectTextField
            label="入场时间锚"
            value={entry.time_anchor ?? ''}
            disabled={disabled}
            placeholder="例如：雨夜三更"
            onChange={(value) => updateContinuity({ entry_state: { ...entry, time_anchor: value } })}
          />
          <ProjectTextField
            label="入场地点"
            value={entry.location ?? ''}
            disabled={disabled}
            placeholder="例如：渡口茶棚"
            onChange={(value) => updateContinuity({ entry_state: { ...entry, location: value } })}
          />
          <ProjectTextField
            label="入场情绪与关系"
            value={entry.emotional_state ?? ''}
            disabled={disabled}
            placeholder="例如：戒备未消"
            onChange={(value) => updateContinuity({ entry_state: { ...entry, emotional_state: value } })}
          />
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <ProjectTextAreaField
            label="入场视角已知（每行一条）"
            value={listToLines(entry.pov_knowledge)}
            rows={2}
            disabled={disabled}
            onChange={(value) =>
              updateContinuity({ entry_state: { ...entry, pov_knowledge: linesToList(value) } })
            }
          />
          <ProjectTextAreaField
            label="承接未决线索（每行一条）"
            value={listToLines(entry.open_threads)}
            rows={2}
            disabled={disabled}
            onChange={(value) =>
              updateContinuity({ entry_state: { ...entry, open_threads: linesToList(value) } })
            }
          />
        </div>
      </div>

      <div className="grid gap-2 rounded-control border border-line bg-surface p-2">
        <h5 className="text-meta font-medium text-ink-2">计划出口状态与章末钩子</h5>
        <div className="grid gap-2 sm:grid-cols-3">
          <ProjectTextField
            label="出口时间锚"
            value={exit.time_anchor ?? ''}
            disabled={disabled}
            placeholder="例如：破晓前"
            onChange={(value) => updateContinuity({ exit_state: { ...exit, time_anchor: value } })}
          />
          <ProjectTextField
            label="出口地点"
            value={exit.location ?? ''}
            disabled={disabled}
            placeholder="例如：城南码头"
            onChange={(value) => updateContinuity({ exit_state: { ...exit, location: value } })}
          />
          <ProjectTextField
            label="出口情绪与关系"
            value={exit.emotional_state ?? ''}
            disabled={disabled}
            placeholder="例如：决意追查"
            onChange={(value) => updateContinuity({ exit_state: { ...exit, emotional_state: value } })}
          />
        </div>
        <ProjectTextField
          label="章末钩子"
          value={exit.hook ?? ''}
          disabled={disabled}
          placeholder="例如：船底响起三声叩击"
          onChange={(value) => updateContinuity({ exit_state: { ...exit, hook: value } })}
        />
        <div className="grid gap-2 sm:grid-cols-2">
          <ProjectTextAreaField
            label="出口视角新增已知（每行一条）"
            value={listToLines(exit.pov_knowledge)}
            rows={2}
            disabled={disabled}
            onChange={(value) =>
              updateContinuity({ exit_state: { ...exit, pov_knowledge: linesToList(value) } })
            }
          />
          <ProjectTextAreaField
            label="章末遗留线索（每行一条）"
            value={listToLines(exit.open_threads)}
            rows={2}
            disabled={disabled}
            onChange={(value) =>
              updateContinuity({ exit_state: { ...exit, open_threads: linesToList(value) } })
            }
          />
        </div>
      </div>
    </section>
  );
}
