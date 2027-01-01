import type { ReactNode } from 'react';
import type { TurnView } from '../../../domain/agentStream';
import { Button } from '../../../components/ui/Button';
import { cn } from '../../../lib/utils';
import {
  classifyTurnFailure,
  formatTurnFailureMessage,
  isProviderConfigFailure,
  type TurnFailureKind,
} from './errorClassification';
import { CopyDiagnosticsButton } from './UnknownRecovery';
import { useArtifactsStore } from '../../../state/artifacts';
import { focusPlotDraft, pendingPlotDraft } from '../plotDraftFocus';
import { isMaterialMentionFailure } from '../../../state/creativeTeam';
import type { ApplyReceipt } from './storyApplyReceipt';

const FAILURE_CATEGORY_LABEL: Partial<Record<TurnFailureKind, string>> = {
  context_overflow: '内容过长',
  rate_limited: '请求过于频繁',
  timeout: '响应超时',
  provider_config: '模型连接',
  conflict: '状态冲突',
};

function outcomeLabel(outcome: TurnView['outcome']): string {
  switch (outcome) {
    case 'running':
      return '正在执行';
    case 'waiting':
      return '等待你的确认';
    case 'succeeded':
      return '已完成';
    case 'failed':
      return '失败';
    case 'canceled':
      return '已取消';
    case 'expired':
      return '确认已过期';
    case 'unknown':
      return '结果未确认';
    default:
      return '排队中';
  }
}

function OutcomeIcon({ outcome }: { outcome: TurnView['outcome'] }) {
  const isDanger = outcome === 'failed' || outcome === 'expired';
  const isWarning = outcome === 'unknown' || outcome === 'waiting';
  return (
    <span
      aria-hidden="true"
      className={cn(
        'flex size-7 shrink-0 translate-y-[2px] items-center justify-center rounded-control',
        isDanger
          ? 'bg-red-tint text-red'
          : isWarning
            ? 'bg-orange-tint text-orange'
            : 'bg-hover text-ink-2',
      )}
    >
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        {outcome === 'expired' ? (
          <>
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v5l3 2" />
          </>
        ) : outcome === 'failed' ? (
          <>
            <circle cx="12" cy="12" r="9" />
            <path d="M12 8v5" />
            <path d="M12 16.5h.01" />
          </>
        ) : outcome === 'unknown' ? (
          <>
            <path d="M10.3 3.9 2.4 17.5a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" />
            <path d="M12 9v4.5" />
            <path d="M12 17h.01" />
          </>
        ) : outcome === 'waiting' ? (
          <>
            <circle cx="12" cy="12" r="9" />
            <path d="M10 9v6" />
            <path d="M14 9v6" />
          </>
        ) : (
          <>
            <circle cx="12" cy="12" r="9" />
            <path d="m8.5 8.5 7 7" />
          </>
        )}
      </svg>
    </span>
  );
}

/**
 * Structured outcome card for non-succeeded turns (failed, expired, canceled,
 * waiting, unknown). Keeps failure feedback calm, readable, and actionable while
 * tucking technical error codes inside an expandable diagnostic drawer.
 */
export function TurnOutcomeCard({
  projectId,
  sessionId,
  turn,
  isLatestTurn,
  finished,
  retryNeedsReview,
  incompleteApplies = [],
  onReviewProposals,
  onCompressContext,
  onOpenSettings,
  onRetry,
  children,
}: {
  projectId: string;
  sessionId: string;
  turn: TurnView;
  isLatestTurn: boolean;
  finished: boolean;
  retryNeedsReview: boolean;
  incompleteApplies?: ApplyReceipt[];
  onReviewProposals?: (proposalId: string | null) => void;
  onCompressContext: () => void;
  onOpenSettings?: () => void;
  onRetry: () => void;
  children?: ReactNode;
}) {
  const isDanger = turn.outcome === 'failed' || turn.outcome === 'expired';
  const isWarning = turn.outcome === 'unknown' || turn.outcome === 'waiting';
  const failureKind = classifyTurnFailure(turn.errorCode);
  const categoryLabel = turn.outcome === 'failed' ? FAILURE_CATEGORY_LABEL[failureKind] : undefined;
  const ref = turn.context?.plot_ref as { graph_id?: unknown; revision?: unknown } | undefined;
  const draft = useArtifactsStore(state => turn.outcome === 'failed' && turn.errorCode === 'agent_loop_circuit_open'
    && typeof ref?.graph_id === 'string' && typeof ref.revision === 'number'
    ? pendingPlotDraft(state.rows, projectId, sessionId, ref.graph_id, ref.revision) : undefined);
  const mistakenInvite = isMaterialMentionFailure(turn);
  const hasReceipts = incompleteApplies.length > 0;
  const displayError = hasReceipts && turn.errorCode === 'agent_plan_phase_violation'
    ? '已写入的内容会保留，请核对剩余提案。'
    : mistakenInvite
    ? '上次把资料引用误当成了助手邀请。' + (isLatestTurn ? '点「重试」可保留原问题和引用。' : '如需继续，请重新引用资料并发送。')
    : draft
    ? '这次操作重复尝试后已停止。之前的草稿仍在，可在右栏核对后确认写入。'
    : formatTurnFailureMessage(turn.errorCode, turn.errorMessage);
  const showCompress = failureKind === 'context_overflow';
  const showSettings = isProviderConfigFailure(turn.errorCode) && Boolean(onOpenSettings);
  const retryBlocked = (turn.errorCode === 'provider_invalid_output' && turn.retryable === false) || (mistakenInvite && !isLatestTurn);
  const showRetry = finished && !draft && !hasReceipts && turn.outcome !== 'unknown' && !retryNeedsReview && failureKind !== 'conflict' && !retryBlocked;
  const hasPrimaryFix = showCompress || showSettings;
  const hasActions = showCompress || showSettings || showRetry;
  const hasDiagnostics = Boolean(turn.errorCode || turn.errorMessage);
  const showRawTrace = Boolean(turn.errorMessage && displayError !== turn.errorMessage);

  return (
    <section
      data-testid="turn-outcome-card"
      className={cn(
        'max-w-[var(--answer-max)] min-w-0 overflow-hidden rounded-card border text-ui',
        isDanger
          ? 'border-red/25 bg-red-tint/35'
          : isWarning
            ? 'border-orange/25 bg-orange-tint/35'
            : 'border-line bg-inset/75',
      )}
    >
      <div className="flex min-w-0 items-start gap-3 px-4 py-3">
        <OutcomeIcon outcome={turn.outcome} />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={cn(
                'font-semibold',
                isDanger ? 'text-red' : isWarning ? 'text-orange' : 'text-ink',
              )}
            >
              {hasReceipts
                ? incompleteApplies.every(row => row.partial) ? '部分采用' : '采用结果暂无法确认'
                : outcomeLabel(turn.outcome)}
            </span>
            {categoryLabel ? (
              <span className="rounded-chip border border-line-soft bg-surface/85 px-1.5 py-0.5 text-meta text-ink-3">
                {categoryLabel}
              </span>
            ) : null}
            {turn.attemptCount > 1 ? (
              <span className="rounded-chip border border-line-soft bg-surface/85 px-1.5 py-0.5 font-mono text-meta text-ink-3 tabular-nums">
                第 {turn.attemptCount} 次尝试
              </span>
            ) : null}
          </div>
          {incompleteApplies.map((row, index) => (
            <p key={index} className="text-ui text-ink">{row.summary}</p>
          ))}
          {displayError ? (
            <p className="min-w-0 whitespace-pre-wrap break-words text-ui leading-relaxed text-ink">
              {displayError}
            </p>
          ) : null}
          {hasReceipts && onReviewProposals && (
            <Button size="sm" variant="secondary" className="self-start"
              onClick={() => onReviewProposals(incompleteApplies[0].nextId)}>
              核对剩余提案
            </Button>
          )}
          {draft && (
            <Button size="sm" variant="secondary" className="self-start"
              onClick={() => focusPlotDraft(projectId, sessionId, String(ref?.graph_id), Number(ref?.revision))}>
              查看待审草稿
            </Button>
          )}
        </div>
      </div>

      {children ? (
        <div
          className={cn(
            'border-t px-4 py-3',
            isDanger
              ? 'border-red/15 bg-surface/65'
              : isWarning
                ? 'border-orange/15 bg-surface/65'
                : 'border-line-soft bg-surface/65',
          )}
        >
          {children}
        </div>
      ) : null}

      {hasActions || hasDiagnostics ? (
        <div
          className={cn(
            'flex flex-col gap-2 border-t px-4 py-2',
            isDanger
              ? 'border-red/15 bg-surface/75'
              : isWarning
                ? 'border-orange/15 bg-surface/75'
                : 'border-line-soft bg-surface/75',
          )}
        >
          {hasActions ? (
            <div className="flex flex-wrap items-center gap-2">
              {showCompress ? (
                <Button size="xs" variant="secondary" onClick={onCompressContext}>
                  整理对话
                </Button>
              ) : null}
              {showSettings && onOpenSettings ? (
                <Button size="xs" variant="secondary" onClick={onOpenSettings}>
                  配置模型
                </Button>
              ) : null}
              {showRetry ? (
                <Button size="xs" variant={hasPrimaryFix ? 'quiet' : 'secondary'} onClick={onRetry}>
                  重试
                </Button>
              ) : null}
            </div>
          ) : null}

          {hasDiagnostics ? (
            <details className="group/diag text-meta text-ink-3">
              <summary className="inline-flex w-fit cursor-pointer list-none items-center gap-1 rounded-control px-1.5 py-1 text-meta text-ink-3 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent [&::-webkit-details-marker]:hidden">
                <svg
                  width="12"
                  height="12"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                  className="shrink-0 -rotate-90 transition-transform duration-150 group-open/diag:rotate-0 motion-reduce:transition-none"
                >
                  <path d="M6 9l6 6 6-6" />
                </svg>
                <span>错误诊断</span>
              </summary>
              <div className="mt-2 flex flex-col gap-2 rounded-control border border-line-soft bg-inset p-2.5 text-meta">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  {turn.errorCode ? (
                    <p className="min-w-0 break-all font-mono text-meta text-ink">{turn.errorCode}</p>
                  ) : (
                    <span className="text-ink-3">诊断信息</span>
                  )}
                  {turn.outcome !== 'unknown' ? (
                    <CopyDiagnosticsButton projectId={projectId} sessionId={sessionId} turn={turn} />
                  ) : null}
                </div>
                {showRawTrace ? (
                  <p className="max-h-36 overflow-auto whitespace-pre-wrap break-words rounded-chip border border-line-soft bg-surface/80 p-2 font-mono text-meta leading-relaxed text-ink-2">
                    {turn.errorMessage}
                  </p>
                ) : null}
              </div>
            </details>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
