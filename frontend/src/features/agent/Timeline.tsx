import { memo, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useAgentStore } from '../../state/agent';
import { streamStatus } from '../../domain/agentStream';
import { projectTurnTranscript } from '../../domain/turnTranscript';
import type { TurnView } from '../../domain/agentStream';
import type { AgentEventPayload } from '../../domain/agentStream';
import type { AppLinkTarget } from '../../domain/appLinks';
import { fetchTurnOperations } from '../../services/agent';
import type { AgentOperationRow } from '../../services/agent';
import { ArtifactList } from './Artifacts';
import { childRunStatusLabel, ChildRuns, waitingHeading } from './ChildRuns';
import { ChapterReviewReport } from './ChapterReviewReport';
import {
  answerSources,
  executionCalls,
  memoryScopeNotice,
  runningActivityLabel,
  toolDisplayLabel,
} from './timeline/eventProjection';
import { extractTurnProposalLinks } from './timeline/proposalLinks';
import {
  AgentActivity,
  completedRunDurationMs,
  completedTaskDurationMs,
  ExecutionLog,
  processedDurationLabel,
  taskStartAt,
  turnTokenUsageLabel,
} from './timeline/ExecutionActivity';
import { ExecutionProcessGroup, groupTranscriptParts } from './timeline/ExecutionProcessGroup';
import { ApprovalItem } from './timeline/ApprovalCard';
import { APPROVAL_ACTION_LABELS } from './timeline/argLine';
import { UnknownRecovery } from './timeline/UnknownRecovery';
import { TurnOutcomeCard } from './timeline/TurnOutcomeCard';
import { AnswerBody, AnswerFooter } from './timeline/AnswerCard';
import { isProviderConfigFailure } from './timeline/errorClassification';
import { requestCompressionDialog } from './composerCompressionRequest';
import { triggerAgentStreamReconnect } from './useAgentStream';
import { extractTurnQuotedPassages, UserMessageQuotes } from './UserMessageQuotes';
import type { QuotedPassage } from '../../state/quotedPassages';
import { Button } from '../../components/ui/Button';
import { InlineNotice } from '../../components/ui/InlineNotice';
import { cn } from '../../lib/utils';

/**
 * The centre column's transcript (T14). One row per turn, in the order the author
 * sent them, and the *outcome* is whatever the durable events say — including the
 * ones that hurt: `provider_unavailable`, `canceled`, `unknown`. An empty answer is
 * never rendered as “the model said nothing”.
 */
/** 失败卡的可行动作：模型没配好时"再试一次"解决不了问题（UI-08）。 */
export function isProviderRecoveryFailure(code: string | null | undefined): boolean {
  return isProviderConfigFailure(code);
}

export function Timeline({
  projectId,
  sessionId,
  diagnosticsOpen: controlledDiagnosticsOpen,
  onDiagnosticsOpenChange,
  hideDiagnosticsTrigger = false,
  onOpenSettings,
  onOpenVersion,
  onOpenNarrativeTarget,
  onOpenDocument,
  onOpenAppLink,
}: {
  projectId: string;
  sessionId: string | null;
  diagnosticsOpen?: boolean;
  onDiagnosticsOpenChange?: (open: boolean) => void;
  hideDiagnosticsTrigger?: boolean;
  /** 就近「配置模型」：不取消已写的要求，也不重发。 */
  onOpenSettings?: () => void;
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint', proposalsView?: 'proposals' | 'workflows', proposalId?: string | null) => void;
  onOpenNarrativeTarget?: (target: 'threads' | 'book-blueprint') => void;
  onOpenDocument?: (path: string) => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
}) {
  const stream = useAgentStore((state) => (sessionId ? state.streams[sessionId] : undefined));
  /**
   * 这一步必须**分开选、再用 useMemo 拼对象**。
   *
   * 原来是一个直接返回对象字面量的 selector：zustand 用 Object.is 比较快照，字面量每次
   * 都是新对象，于是 React 认为 store 每渲染一次都变了 —— 有 pending 但还没有乐观消息
   * 时（点「按蓝图写章节」直接开跑就是这个状态）会撞上 "Maximum update depth exceeded"。
   */
  const optimisticMessage = useAgentStore((state) => (sessionId ? state.optimisticMessages[sessionId] : undefined));
  const pendingRequest = useAgentStore((state) => (sessionId ? state.pending[sessionId] : undefined));
  const submissionStatusOfSession = useAgentStore((state) => (sessionId ? state.submissions[sessionId]?.status : undefined));
  const submittingSession = useAgentStore((state) => (sessionId ? Boolean(state.submitting[sessionId]) : false));
  const pendingMessage = useMemo(() => {
    if (!sessionId) return null;
    if (optimisticMessage) return optimisticMessage;
    if (!pendingRequest) return null;
    if (submissionStatusOfSession === 'failed' || submissionStatusOfSession === 'canceled') return null;
    const active = submittingSession ||
      ['waiting_predecessor', 'preparing', 'compacting', 'queued'].includes(submissionStatusOfSession ?? '');
    return {
      id: pendingRequest.requestId,
      prompt: pendingRequest.content,
      submittedAt: pendingRequest.submittedAt ?? null,
      status: submissionStatusOfSession === 'outcome_unknown' || !active ? 'checking' as const : 'running' as const,
      context: pendingRequest.context,
    };
  }, [optimisticMessage, pendingRequest, sessionId, submissionStatusOfSession, submittingSession]);
  const submittedAtByTurn = useAgentStore((state) => state.submittedAtByTurn);
  const detail = useAgentStore((state) => state.detail);
  const sessions = useAgentStore((state) => state.sessions);
  const [localDiagnosticsOpen, setLocalDiagnosticsOpen] = useState(false);
  const [approvalHost, setApprovalHost] = useState<HTMLDivElement | null>(null);
  const timelineRef = useRef<HTMLOListElement | null>(null);
  const shouldAutoFollow = useRef(true);
  const [awayFromBottom, setAwayFromBottom] = useState(false);
  const previousSessionId = useRef(sessionId);
  const diagnosticsOpen = controlledDiagnosticsOpen ?? localDiagnosticsOpen;
  const diagnosticsId = `agent-diagnostics-${useId().replace(/:/g, '')}`;
  const setDiagnosticsOpen = (open: boolean) => {
    if (controlledDiagnosticsOpen === undefined) setLocalDiagnosticsOpen(open);
    onDiagnosticsOpenChange?.(open);
  };
  const session = sessions.find((row) => row.id === sessionId) ?? null;

  useLayoutEffect(() => {
    const timeline = timelineRef.current;
    if (!timeline || !stream || !sessionId) return;
    if (previousSessionId.current !== sessionId) {
      previousSessionId.current = sessionId;
      shouldAutoFollow.current = true;
      setAwayFromBottom(false);
    }
    if (!shouldAutoFollow.current) return;
    timeline.scrollTop = timeline.scrollHeight;
  }, [sessionId, stream?.projection.lastSequence, stream?.projection.order.length, pendingMessage?.id]);

  /**
   * 每个回合的事件数组必须**按回合**稳定（2026-11-22 审计 P2-11）。
   *
   * 只 memo 整个 Map 不够：`stream.projection.events` 每次都是新数组，Map 跟着重建，
   * 于是每个回合都拿到一个新数组，`TurnRow` 的 `memo` 全部失效。这里逐回合复用上一次
   * 的数组 —— 只有该回合真的多了事件才换新的。
   *
   * 这个 ref 必须放在下面那两个 early return **之前**：hook 数量不能随渲染变化。
   */
  const eventsByTurnRef = useRef<Map<string, AgentEventPayload[]>>(new Map());
  const eventsByTurn = useMemo(() => {
    const previous = eventsByTurnRef.current;
    const grouped = new Map<string, AgentEventPayload[]>();
    for (const event of stream?.projection.events ?? []) {
      if (!event.turn_id) continue;
      const rows = grouped.get(event.turn_id) ?? [];
      rows.push(event);
      grouped.set(event.turn_id, rows);
    }
    // 内容没变的回合沿用旧数组，引用相等 ⇒ `memo` 生效。
    for (const [turnId, rows] of grouped) {
      const before = previous.get(turnId);
      if (before && before.length === rows.length && before[before.length - 1] === rows[rows.length - 1]) {
        grouped.set(turnId, before);
      }
    }
    eventsByTurnRef.current = grouped;
    return grouped;
  }, [stream?.projection.events]);

  if (!sessionId) {
    return (
      // flex-1 不是装饰：这一格不生长，输入区就会跟着浮上去（见 AgentWorkspace 的阅读列注释）。
      <p className="min-h-0 flex-1 text-ui text-ink-3">
        还没有打开任务。左侧选一个，或新建一个。
      </p>
    );
  }
  if (!stream) {
    if (pendingMessage) {
      return (
        <ol
          ref={timelineRef}
          className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto pr-1 pb-2"
          aria-label="任务记录"
        >
          <PendingMessageRow message={pendingMessage} onOpenDocument={onOpenDocument} />
        </ol>
      );
    }
    return <p className="min-h-0 flex-1 text-ui text-ink-3">读取任务记录…</p>;
  }

  const status = streamStatus(stream.projection);
  const statusText = streamLabel(stream.status, status);
  const hideStatusVisually = stream.status === 'live' || stream.status === 'connecting';
  const turns = stream.projection.order.map((id) => stream.projection.turns[id]);
  const activeWaitingTurnId = turns.find((turn) => turn.outcome === 'waiting')?.turnId ?? null;
  const reviewRefreshKey = turns.map((turn) => `${turn.turnId}:${turn.outcome}`).join('|') || 'empty';

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      {/* 游标与事件数留在 DOM 里但不占住阅读区：`perf-budget.spec.ts` 数重放靠读这一串，
          所以它是「收起」不是「删掉」—— 收进 aria-hidden 的隐藏格里，展开技术诊断才看得见。 */}
      <span data-testid="stream-cursor" className="sr-only" aria-hidden>
        游标 #{stream.projection.lastSequence}
      </span>
      <div
        data-testid="stream-header"
        className="flex flex-wrap items-center gap-2 text-meta text-ink-3"
      >
        {statusText ? (
          <span
            data-testid="stream-status"
            className={cn(
              hideStatusVisually
                ? cn(statusTone(stream.status), 'sr-only')
                : cn(
                    'inline-flex items-center gap-2 rounded-full border px-2.5 py-0.5 font-medium',
                    stream.status === 'failed' || stream.status === 'unauthorized'
                      ? 'border-red/25 bg-red-tint/60 text-red'
                      : 'border-orange/25 bg-orange-tint/60 text-orange',
                  ),
            )}
          >
            {!hideStatusVisually ? (
              <span
                aria-hidden="true"
                className={cn(
                  'size-1.5 shrink-0 rounded-full',
                  stream.status === 'failed' || stream.status === 'unauthorized'
                    ? 'bg-red'
                    : 'bg-orange animate-pulse',
                )}
              />
            ) : null}
            {statusText}
          </span>
        ) : null}
        {stream.status === 'retry' || stream.status === 'failed' ? (
          <Button
            size="xs"
            variant="secondary"
            onClick={() => triggerAgentStreamReconnect(projectId, sessionId)}
          >
            立即重连
          </Button>
        ) : null}
        {stream.projection.missingFrom !== null && (
          <span
            role="status"
            className="inline-flex items-center rounded-chip border border-orange/25 bg-orange-tint/55 px-2 py-0.5 text-orange"
          >
            第 {stream.projection.missingFrom}–{stream.projection.missingTo} 条事件缺失，正在从持久记录补齐
          </span>
        )}
        {stream.projection.historyTruncated ? (
          <span
            role="status"
            className="inline-flex items-center rounded-chip border border-orange/25 bg-orange-tint/55 px-2 py-0.5 text-orange"
          >
            历史过程记录未完整恢复，可展开技术诊断查看。
          </span>
        ) : null}
        {session?.chapter_id ? (
          <span className="inline-flex items-center rounded-chip bg-inset px-2 py-0.5 text-ink-2">
            章节 {session.chapter_id}
          </span>
        ) : null}
        {!hideDiagnosticsTrigger ? (
          <Button
            size="xs"
            variant="quiet"
            aria-expanded={diagnosticsOpen}
            aria-controls={diagnosticsId}
            onClick={() => setDiagnosticsOpen(!diagnosticsOpen)}
          >
            {diagnosticsOpen ? '收起技术诊断' : '技术诊断'}
          </Button>
        ) : null}
      </div>

      {diagnosticsOpen ? (
        <div
          id={diagnosticsId}
          data-testid="stream-diagnostics"
          className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line-soft bg-inset px-3 py-2 font-mono text-meta text-ink-2 tabular-nums"
        >
          <span className="min-w-0 break-all">
            游标 #{stream.projection.lastSequence} · {stream.projection.events.length} 条事件 ·{' '}
            {turns.length} 个回合 · 项目 {projectId} · 任务 {sessionId}
          </span>
          <button
            type="button"
            aria-label="收起技术诊断"
            onClick={() => setDiagnosticsOpen(false)}
            className="inline-flex size-5 shrink-0 items-center justify-center rounded-full text-ink-3 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            ×
          </button>
        </div>
      ) : null}

      {detail ? (
        <InlineNotice tone="error" role="alert">
          {detail}
        </InlineNotice>
      ) : null}

      <div className="relative flex min-h-0 flex-1 flex-col">
        <ol
          ref={timelineRef}
          onScroll={(event) => {
            const timeline = event.currentTarget;
            const atBottom = timeline.scrollHeight - timeline.scrollTop - timeline.clientHeight <= 72;
            shouldAutoFollow.current = atBottom;
            setAwayFromBottom(!atBottom);
          }}
          className="flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto py-1 pr-1 pb-3"
          aria-label="任务记录"
        >
          {turns.length === 0 && !pendingMessage ? (
            <li className="my-auto flex flex-col items-center justify-center gap-3 py-10 text-center">
              <span
                aria-hidden="true"
                className="flex size-10 items-center justify-center rounded-card border border-line-soft bg-inset text-ink-3"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 20h9" />
                  <path d="M16.5 3.5a2.1 2.1 0 1 1 3 3L7 19l-4 1 1-4Z" />
                </svg>
              </span>
              <div className="flex flex-col gap-1">
                <p className="text-ui font-medium text-ink-2">这个任务还没有开始。在下面写下你想要的。</p>
                <p className="flex flex-wrap items-center justify-center gap-1 text-meta text-ink-3">
                  <span>输入</span>
                  <kbd className="rounded-chip border border-line-soft bg-inset px-1.5 py-0.5 font-mono text-meta text-ink-2">@</kbd>
                  <span>可引用角色、设定与章节，输入</span>
                  <kbd className="rounded-chip border border-line-soft bg-inset px-1.5 py-0.5 font-mono text-meta text-ink-2">/</kbd>
                  <span>可切换创作任务模式</span>
                </p>
              </div>
            </li>
          ) : (
            <>
              {turns.map((turn, index) => (
                <TurnRow
                  key={turn.turnId}
                  projectId={projectId}
                  sessionId={sessionId}
                  turn={turn}
                  submittedAt={submittedAtByTurn[turn.turnId] ?? null}
                  isLatestTurn={index === turns.length - 1 && !pendingMessage}
                  approvalHost={turn.turnId === activeWaitingTurnId ? approvalHost : null}
                  events={eventsByTurn.get(turn.turnId) ?? NO_EVENTS}
                  onOpenSettings={onOpenSettings}
                  onOpenVersion={onOpenVersion}
                  onOpenNarrativeTarget={onOpenNarrativeTarget}
                  onOpenDocument={onOpenDocument}
                  onOpenAppLink={onOpenAppLink}
                />
              ))}
              {pendingMessage ? <PendingMessageRow key={pendingMessage.id} message={pendingMessage} onOpenDocument={onOpenDocument} /> : null}
            </>
          )}
          {session?.chapter_id ? (
            <ChapterReviewReport
              key={`${sessionId}:${session.chapter_id}`}
              projectId={projectId}
              chapterId={session.chapter_id}
              refreshKey={reviewRefreshKey}
            />
          ) : null}
        </ol>
        {awayFromBottom ? (
          <div className="pointer-events-none absolute right-2 bottom-2 z-10 flex justify-end">
            <Button
              size="xs"
              variant="secondary"
              className="pointer-events-auto gap-1 rounded-full bg-surface/95 px-3 shadow-raised backdrop-blur-sm"
              aria-label="回到底部"
              onClick={() => {
                const timeline = timelineRef.current;
                if (!timeline) return;
                shouldAutoFollow.current = true;
                setAwayFromBottom(false);
                timeline.scrollTop = timeline.scrollHeight;
              }}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M6 9l6 6 6-6" />
              </svg>
              <span>{status === 'running' ? '正在生成 · 回到底部' : '回到底部'}</span>
            </Button>
          </div>
        ) : null}
      </div>
      <div
        ref={setApprovalHost}
        className="relative z-20 flex min-h-0 shrink-0 justify-center overflow-visible"
        data-testid="approval-dock"
      />
    </div>
  );
}

const TurnRow = memo(function TurnRow({
  projectId,
  sessionId,
  turn,
  submittedAt,
  isLatestTurn,
  approvalHost,
  events,
  onOpenSettings,
  onOpenVersion,
  onOpenNarrativeTarget,
  onOpenDocument,
  onOpenAppLink,
}: {
  projectId: string;
  sessionId: string;
  turn: TurnView;
  submittedAt: number | null;
  isLatestTurn: boolean;
  approvalHost: HTMLDivElement | null;
  events: AgentEventPayload[];
  onOpenSettings?: () => void;
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint', proposalsView?: 'proposals' | 'workflows', proposalId?: string | null) => void;
  onOpenNarrativeTarget?: (target: 'threads' | 'book-blueprint') => void;
  onOpenDocument?: (path: string) => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
}) {
  const retry = useAgentStore((state) => state.requestRetry);
  const regenerate = useAgentStore((state) => state.requestRegenerate);
  const resolve = useAgentStore((state) => state.requestInteraction);
  const [resolvingInteractionId, setResolvingInteractionId] = useState<string | null>(null);
  const [interactionErrors, setInteractionErrors] = useState<Record<string, string>>({});
  const [interactionResults, setInteractionResults] = useState<
    Record<string, { message: string; answer?: string }>
  >({});
  const [retryNeedsReview, setRetryNeedsReview] = useState(false);
  // 本轮被挡的记忆：作者看不到它，就分不清"没生效"和"不存在"。
  const memoryNotice = memoryScopeNotice(events);
  const running = turn.outcome === 'running';
  const inFlight = turn.outcome === 'running' || turn.outcome === 'waiting';
  const finished = !inFlight && turn.outcome !== 'none';
  const currentAttempt = turn.attempts.length === 0
    ? null
    : turn.attempts.reduce((latest, attempt) =>
        attempt.attempt_no > latest.attempt_no ? attempt : latest,
      );
  const currentAttemptHasTools = currentAttempt !== null && events.some(
    (event) => event.attempt_id === currentAttempt.id && event.type === 'tool_requested',
  );
  const canRegenerate = Boolean(
    isLatestTurn
      && turn.canRegenerate
      && turn.outcome === 'succeeded'
      && currentAttempt?.status === 'succeeded'
      && !currentAttemptHasTools,
  );
  const processedDurationMs = turn.assistantText && !inFlight
    ? submittedAt !== null
      ? completedTaskDurationMs(events, submittedAt)
      : completedRunDurationMs(events)
    : null;
  const tokenUsageLabel = turnTokenUsageLabel(turn);
  const startedAt = running ? taskStartAt(events, submittedAt) : null;
  const transcript = useMemo(
    () => projectTurnTranscript(events, turn),
    [events, turn.assistantText, turn.answerFinal, turn.outcome],
  );
  const renderItems = useMemo(() => groupTranscriptParts(transcript), [transcript]);
  const thoughtCount = transcript.filter(part => part.kind === 'thinking').length;
  const hasProcessGroup = renderItems.some(item => item.kind === 'process');
  const nonAnswerGroupCount = renderItems.filter(item => item.kind !== 'answer').length;
  const turnCalls = useMemo(() => executionCalls(events), [events]);
  const proposalLinks = useMemo(() => extractTurnProposalLinks(turnCalls), [turnCalls]);

  async function requestRetry() {
    const result = await retry(projectId, sessionId, turn.turnId);
    const detail = useAgentStore.getState().detail;
    if (result === 'failed' && detail.includes('retry_requires_reconciliation')) {
      setRetryNeedsReview(true);
    }
  }

  const resolveItem = async (
    item: Record<string, unknown>,
    action: { decision?: 'approve' | 'reject'; answer?: string },
  ) => {
    const interactionKey = String(item.interaction_id ?? item.tool_call_id ?? 'pending-item');
    if (resolvingInteractionId) return;
    setResolvingInteractionId(interactionKey);
    setInteractionErrors((current) => {
      const next = { ...current };
      delete next[interactionKey];
      return next;
    });
    try {
      const result = await resolve(projectId, sessionId, turn.turnId, {
        ...action,
        ...(typeof item.interaction_id === 'string' ? { interactionId: item.interaction_id } : {}),
        ...(typeof item.tool_call_id === 'string' ? { toolCallId: item.tool_call_id } : {}),
        ...(typeof item.version === 'number' ? { version: item.version } : {}),
      });
      if (result === 'ok') {
        const message = action.answer !== undefined
          ? '已提交回答，Agent 正在继续'
          : action.decision === 'approve'
            ? '已批准，Agent 正在继续'
            : '已拒绝';
        setInteractionResults((current) => ({
          ...current,
          [interactionKey]: {
            message,
            ...(action.answer !== undefined ? { answer: action.answer } : {}),
          },
        }));
        return;
      }
      const detail = useAgentStore.getState().detail;
      const message = result === 'not-found'
        ? '这条待处理项已不存在，请刷新后再试。'
        : result === 'unauthorized'
          ? '登录状态已失效，请重新登录后再试。'
          : detail || '请求没有完成，请重试。';
      setInteractionErrors((current) => ({ ...current, [interactionKey]: message }));
    } catch (error) {
      const detail = error instanceof Error ? error.message : '未知错误';
      setInteractionErrors((current) => ({ ...current, [interactionKey]: `请求失败：${detail}` }));
    } finally {
      setResolvingInteractionId(null);
    }
  };

  const isSubagentWakeup = turn.context?.trigger === 'subagent_wakeup';
  const turnQuotes = useMemo(
    () => (isSubagentWakeup ? [] : extractTurnQuotedPassages(turn.context)),
    [isSubagentWakeup, turn.context],
  );

  return (
    <li className="flex flex-col gap-2" data-turn={turn.turnId} data-outcome={turn.outcome}>
      {isSubagentWakeup ? (
        <SubagentWakeupBanner context={turn.context ?? {}} prompt={turn.prompt} />
      ) : turnQuotes.length > 0 ? (
        <div className="flex flex-col items-end gap-1">
          <UserMessageQuotes quotes={turnQuotes} onOpenDocument={onOpenDocument} />
          {turn.prompt ? (
            <p className="max-w-[min(var(--answer-max),88%)] self-end rounded-card border border-accent-ring/35 bg-accent-tint/85 px-4 py-3 text-body whitespace-pre-wrap break-words text-ink">
              {turn.prompt}
            </p>
          ) : null}
        </div>
      ) : turn.prompt ? (
        <p className="max-w-[min(var(--answer-max),88%)] self-end rounded-card border border-accent-ring/35 bg-accent-tint/85 px-4 py-3 text-body whitespace-pre-wrap break-words text-ink">
          {turn.prompt}
        </p>
      ) : null}

      {running ? (
        <AgentActivity startedAt={startedAt} label={runningActivityLabel(events)} />
      ) : null}

      {thoughtCount === 0 && !hasProcessGroup ? <ExecutionLog events={events} running={running} outcome={turn.outcome} /> : null}
      <div data-testid="turn-transcript" className="flex w-full flex-col gap-3">
        {renderItems.map((item) => (
          <div key={item.key} data-transcript-kind={item.kind} className="min-w-0">
            {item.kind === 'thinking' ? (
              <ExecutionLog
                events={item.part.events}
                durationEvents={nonAnswerGroupCount === 1 ? events : undefined}
                running={running && !item.part.closed}
                outcome={item.part.closed && item.partIndex < transcript.length - 1 ? 'succeeded' : turn.outcome}
              />
            ) : item.kind === 'process' ? (
              <ExecutionProcessGroup
                steps={item.steps}
                callsCount={item.callsCount}
                thinkingCount={item.thinkingCount}
                durationEvents={nonAnswerGroupCount === 1 ? events : undefined}
                running={running && !item.closed}
                outcome={turn.outcome}
                isLast={item.isLast}
                childRuns={turn.childRuns}
                onOpenVersion={onOpenVersion}
                onOpenNarrativeTarget={onOpenNarrativeTarget}
                onOpenAppLink={onOpenAppLink}
              />
            ) : (
              <div className="max-w-[var(--answer-max)]">
                <AnswerBody
                  projectId={projectId}
                  text={item.part.text}
                  streaming={running && !item.part.closed}
                  onOpenDocument={onOpenDocument}
                  onOpenAppLink={onOpenAppLink}
                />
              </div>
            )}
          </div>
        ))}
      </div>
      {proposalLinks.length > 0 ? (
        <div
          data-testid="turn-proposal-links"
          aria-label="本轮已暂存提案"
          className="flex max-w-[var(--answer-max)] flex-wrap items-center gap-2 px-1"
        >
          {proposalLinks.map((item) => (
            <button
              key={item.proposalId}
              type="button"
              onClick={() => {
                if (onOpenAppLink) onOpenAppLink(item.target);
                else onOpenVersion?.('proposals', 'proposals', item.proposalId);
              }}
              className="inline-flex items-center gap-1 rounded-control border border-line bg-surface px-2.5 py-1 text-ui text-accent-ink transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              查看提案 · {item.label} →
            </button>
          ))}
        </div>
      ) : null}
      {turn.assistantText ? (
        <div className="max-w-[var(--answer-max)]">
          {processedDurationMs !== null ? (
            <p
              data-testid="processed-time"
              className="mt-1 px-1 text-meta text-ink-3 tabular-nums"
            >
              {processedDurationLabel(processedDurationMs)}
              {tokenUsageLabel ? (
                <>
                  <span aria-hidden="true"> · </span>
                  <span data-testid="turn-usage" className="font-mono">{tokenUsageLabel}</span>
                </>
              ) : null}
            </p>
          ) : null}
          {memoryNotice ? (
            <p data-testid="memory-scope-notice" className="mt-1 px-1 text-meta text-ink-3">
              记忆：本轮 {memoryNotice.withheld + memoryNotice.unjudged} 条被挡（{memoryNotice.reason}）
            </p>
          ) : null}
          {!running ? (
            <AnswerFooter
              prompt={turn.prompt}
              text={turn.assistantText}
              projectId={projectId}
              sessionId={sessionId}
              turnId={turn.turnId}
              attemptId={currentAttempt?.id ?? null}
              initialFeedback={currentAttempt?.feedback ?? null}
              sources={answerSources(events)}
              canFollowUp={turn.outcome === 'succeeded'}
              canRegenerate={canRegenerate}
              onRegenerate={() => regenerate(projectId, sessionId, turn.turnId)}
            />
          ) : null}
        </div>
      ) : null}

      {turn.outcome === 'waiting' && approvalHost && !isChildWaitOnly(turn.waiting) ? createPortal(
        <InteractionDetail
          waiting={turn.waiting}
          onAction={resolveItem}
          resolvingInteractionId={resolvingInteractionId}
          interactionErrors={interactionErrors}
          interactionResults={interactionResults}
        />,
        approvalHost,
      ) : null}

      {retryNeedsReview ? (
        <AppliedOperationReview projectId={projectId} sessionId={sessionId} turnId={turn.turnId} />
      ) : null}

      {turn.outcome !== 'running' && turn.outcome !== 'succeeded' && !isChildWaitOnly(turn.waiting) ? (
        <TurnOutcomeCard
          projectId={projectId}
          sessionId={sessionId}
          turn={turn}
          finished={finished}
          retryNeedsReview={retryNeedsReview}
          onCompressContext={() => requestCompressionDialog(projectId, sessionId)}
          onOpenSettings={onOpenSettings}
          onRetry={() => void requestRetry()}
        >
          {/* unknown 不是"失败了再试一次"：那一笔可能已经落地，重试就是第二次写入。
              RTK §4 写明 outcome_unknown 不得被普通 retry 覆盖，所以这里既不给重试，
              也不许把它写成成功 —— 出口是服务端那一笔 operation 的账。 */}
          {turn.outcome === 'unknown' ? (
            <UnknownRecovery embedded projectId={projectId} sessionId={sessionId} turn={turn} />
          ) : null}
        </TurnOutcomeCard>
      ) : null}

      <ChildRuns
        projectId={projectId}
        sessionId={sessionId}
        turnId={turn.turnId}
        children={turn.childRuns ?? []}
        onChanged={() => void useAgentStore.getState().refreshSession(projectId, sessionId)}
      />
      <ArtifactList projectId={projectId} sessionId={sessionId} turnId={turn.turnId} attempts={turn.attempts} />
    </li>
  );
});

function SubagentWakeupBanner({
  context,
  prompt,
}: {
  context: Record<string, unknown>;
  prompt: string;
}) {
  const [open, setOpen] = useState(false);
  const payloadId = `subagent-wakeup-${useId().replace(/:/g, '')}`;
  const childRole = typeof context.child_role === 'string' && context.child_role.trim()
    ? context.child_role.trim()
    : '';
  const childRunId = typeof context.child_run_id === 'string' && context.child_run_id.trim()
    ? context.child_run_id.trim()
    : '';
  const childStatus = typeof context.child_status === 'string' && context.child_status.trim()
    ? context.child_status.trim()
    : '';
  const childRunIds = Array.isArray(context.child_run_ids)
    ? context.child_run_ids
      .map((item) => (typeof item === 'string' ? item.trim() : ''))
      .filter((item) => item.length > 0)
    : [];
  const childSummaries = Array.isArray(context.child_summaries)
    ? context.child_summaries
      .map((entry) => {
        if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null;
        const row = entry as Record<string, unknown>;
        const id = typeof row.child_run_id === 'string' ? row.child_run_id.trim() : '';
        if (!id) return null;
        return {
          child_run_id: id,
          role: typeof row.role === 'string' && row.role.trim() ? row.role.trim() : '',
          status: typeof row.status === 'string' && row.status.trim() ? row.status.trim() : '',
          completion: typeof row.completion === 'string' && row.completion.trim() ? row.completion.trim() : '',
        };
      })
      .filter((item): item is NonNullable<typeof item> => item !== null)
    : [];
  const declaredCount = typeof context.child_count === 'number' && Number.isFinite(context.child_count) && context.child_count > 0
    ? Math.floor(context.child_count)
    : 0;
  const childCount = declaredCount || Math.max(childRunIds.length, childSummaries.length);
  const isMultiChild = childCount > 1;
  const summaryItems = childSummaries.length > 0
    ? childSummaries
    : childRunIds.map((id) => ({ child_run_id: id, role: '', status: '', completion: '' }));
  const visibleSummaries = summaryItems.slice(0, 4);
  const overflowCount = Math.max(0, Math.max(childCount, summaryItems.length) - visibleSummaries.length);

  const dotClass = isMultiChild
    ? summaryItems.some((item) => item.status === 'running' || item.status === 'planned')
      ? 'bg-orange'
      : summaryItems.some((item) => item.status === 'failed' || item.status === 'outcome_unknown')
        ? 'bg-red'
        : summaryItems.length > 0 && summaryItems.every((item) => item.status === 'succeeded')
          ? 'bg-green'
          : 'bg-ink-3'
    : childStatus === 'succeeded'
      ? 'bg-green'
      : childStatus === 'running' || childStatus === 'planned'
        ? 'bg-orange'
        : childStatus === 'failed' || childStatus === 'outcome_unknown'
          ? 'bg-red'
          : 'bg-ink-3';

  return (
    <div
      data-testid="subagent-wakeup-banner"
      className="max-w-[var(--answer-max)] rounded-card border border-line-soft bg-inset/70 px-3 py-2 text-meta text-ink-2"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn('size-2 shrink-0 rounded-full', dotClass)} aria-hidden />
        <span className="font-medium text-ink">
          {isMultiChild ? `子代理回报自动唤醒（${childCount} 个完成）` : '子代理回报自动唤醒'}
        </span>
        {isMultiChild ? (
          <>
            {visibleSummaries.map((item) => (
              <span
                key={item.child_run_id}
                className="inline-flex items-center gap-1 rounded-chip bg-surface px-1.5 py-0.5 text-meta text-ink-2"
              >
                <span className={item.role ? 'font-medium' : 'font-mono'}>
                  {item.role || item.child_run_id.slice(0, 12)}
                </span>
                {item.status ? (
                  <span className="text-ink-3">{childRunStatusLabel(item.status)}</span>
                ) : null}
              </span>
            ))}
            {overflowCount > 0 ? (
              <span className="rounded-chip bg-surface px-1.5 py-0.5 text-meta font-medium text-ink-3">
                +{overflowCount}
              </span>
            ) : null}
          </>
        ) : (
          <>
            {childRole ? (
              <span className="rounded-chip bg-surface px-1.5 py-0.5 text-meta font-medium text-ink-2">
                {childRole}
              </span>
            ) : null}
            {childRunId ? (
              <span className="font-mono text-ink-3">{childRunId}</span>
            ) : null}
            {childStatus ? (
              <span className="text-ink-3">{childRunStatusLabel(childStatus)}</span>
            ) : null}
          </>
        )}
        {prompt ? (
          <button
            type="button"
            aria-expanded={open}
            aria-controls={payloadId}
            onClick={() => setOpen((value) => !value)}
            className="ml-auto text-meta text-ink-3 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {open ? '收起详情' : '查看详情'}
          </button>
        ) : null}
      </div>
      {open && prompt ? (
        <pre
          id={payloadId}
          data-testid="subagent-wakeup-payload"
          className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-control border border-line-soft bg-surface p-2 text-meta text-ink-2"
        >
          {prompt}
        </pre>
      ) : null}
    </div>
  );
}

function AppliedOperationReview({
  projectId,
  sessionId,
  turnId,
}: {
  projectId: string;
  sessionId: string;
  turnId: string;
}) {
  const [phase, setPhase] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [operations, setOperations] = useState<AgentOperationRow[]>([]);
  const [error, setError] = useState('');

  async function load() {
    setPhase('loading');
    const result = await fetchTurnOperations(projectId, sessionId, turnId);
    if (result.kind === 'ok') {
      setOperations(result.operations);
      setPhase('ready');
      return;
    }
    setError(result.kind === 'failed' ? result.detail : result.kind === 'unauthorized' ? '未授权' : '这一回合已经不在了');
    setPhase('failed');
  }

  useEffect(() => {
    void load();
    // The panel is mounted only after the server explicitly refuses an unsafe retry.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, sessionId, turnId]);

  const applied = operations.filter((operation) => {
    if (operation.status === 'applied') return true;
    if (operation.status !== 'reconciled' || !operation.result || typeof operation.result !== 'object') return false;
    return (operation.result as Record<string, unknown>).reconciled_as === 'applied';
  });

  return (
    <section
      data-testid="applied-operation-review"
      className="flex max-w-[var(--answer-max)] flex-col gap-3 rounded-card border border-orange/25 bg-orange-tint/35 px-4 py-3 text-ui text-ink"
    >
      <p role="status" className="leading-relaxed text-ink">
        这个旧回合缺少安全的继续记录。核对已落地的结果后，请新建请求继续。
      </p>
      {phase === 'loading' ? <p className="text-meta text-ink-2">正在读取已落地内容…</p> : null}
      {phase === 'failed' ? (
        <InlineNotice
          tone="error"
          role="alert"
          compact
          actions={
            <Button size="xs" variant="secondary" onClick={() => void load()}>
              重新读取
            </Button>
          }
        >
          读取已落地内容失败：{error}
        </InlineNotice>
      ) : null}
      {phase === 'ready' ? (
        applied.length === 0 ? (
          <p className="text-meta text-ink-2">账本中没有已确认落地的操作。</p>
        ) : (
          <ol className="flex flex-col gap-2" aria-label="已落地的操作结果">
            {applied.map((operation) => {
              const result = typeof operation.result === 'string'
                ? operation.result
                : JSON.stringify(operation.result ?? null, null, 2);
              return (
                <li
                  key={operation.operation_id}
                  className="flex flex-col gap-2 rounded-control border border-line-soft bg-surface/90 p-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-ink">{toolDisplayLabel(operation.tool_name)}</span>
                    <span className="rounded-chip bg-green-tint px-1.5 py-0.5 text-meta font-medium text-green">
                      已落地
                    </span>
                  </div>
                  {operation.preview?.target ? (
                    <span className="break-all font-mono text-meta text-ink-2">目标：{operation.preview.target}</span>
                  ) : null}
                  {operation.preview?.summary ? (
                    <span className="text-meta text-ink-2">{operation.preview.summary}</span>
                  ) : null}
                  {result ? (
                    <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-chip border border-line-soft bg-inset p-2 font-mono text-meta text-ink-2">
                      {result.slice(0, 8_000)}{result.length > 8_000 ? '…（已截断）' : ''}
                    </pre>
                  ) : null}
                </li>
              );
            })}
          </ol>
        )
      ) : null}
    </section>
  );
}

function PendingMessageRow({
  message,
  onOpenDocument,
}: {
  message: {
    id: string;
    prompt: string;
    submittedAt: number | null;
    status: 'running' | 'checking';
    quotedPassages?: readonly QuotedPassage[];
    context?: Record<string, unknown> | null;
  };
  onOpenDocument?: (path: string) => void;
}) {
  const quotes = useMemo(
    () => extractTurnQuotedPassages(message.context, message.quotedPassages),
    [message.context, message.quotedPassages],
  );
  return (
    <li className="flex flex-col gap-2" data-testid="pending-message" data-submission-status={message.status}>
      {quotes.length > 0 ? (
        <div className="flex flex-col items-end gap-1">
          <UserMessageQuotes quotes={quotes} onOpenDocument={onOpenDocument} />
          {message.prompt ? (
            <p className="max-w-[min(var(--answer-max),88%)] self-end rounded-card border border-accent-ring/35 bg-accent-tint/85 px-4 py-3 text-body whitespace-pre-wrap break-words text-ink">
              {message.prompt}
            </p>
          ) : null}
        </div>
      ) : message.prompt ? (
        <p className="max-w-[min(var(--answer-max),88%)] self-end rounded-card border border-accent-ring/35 bg-accent-tint/85 px-4 py-3 text-body whitespace-pre-wrap break-words text-ink">
          {message.prompt}
        </p>
      ) : null}
    </li>
  );
}

/**
 * What the author is being asked to approve. The event stream only carries the kind,
 * so this renders whatever the durable turn row supplied and says nothing about what
 * it does not have — an approval with no visible effect would be a rubber stamp.
 */
/**
 * 到期时间要说人话；原始 ISO 仍然可取用，因为它是要贴进工单里的东西。
 * 这一格与 `lib/time` 那条不同口径：审批到期量的是秒级倒计时，侧栏量的是"哪一版多久没动"，
 * 合成一条就会有一边说假话。
 */
/** `?? []` 每次渲染都是新数组，会让 `memo` 永远失效。 */
const NO_EVENTS: AgentEventPayload[] = [];

function InteractionDetail({
  waiting,
  onAction,
  resolvingInteractionId,
  interactionErrors,
  interactionResults,
}: {
  waiting: Record<string, unknown> | null;
  onAction: (item: Record<string, unknown>, action: { decision?: 'approve' | 'reject'; answer?: string }) => void;
  resolvingInteractionId: string | null;
  interactionErrors: Record<string, string>;
  interactionResults: Record<string, { message: string; answer?: string }>;
}) {
  const items = Array.isArray(waiting?.items) ? (waiting.items as Record<string, unknown>[]) : [];
  const expiresAt = typeof waiting?.expires_at === 'string' ? waiting.expires_at : null;
  const kind = String(waiting?.kind ?? 'approval');
  const pendingItems = items.filter((item) => {
    const key = String(item.interaction_id ?? item.tool_call_id ?? 'pending-item');
    return item.status !== 'resolved' && !interactionResults[key];
  });
  const lastResolvedItem = [...items].reverse().find((item) => {
    const key = String(item.interaction_id ?? item.tool_call_id ?? 'pending-item');
    return Boolean(interactionResults[key]);
  });
  const activeItem = pendingItems[0] ?? lastResolvedItem;
  if (!activeItem) return null;

  const activeKey = String(activeItem.interaction_id ?? activeItem.tool_call_id ?? 'pending-item');
  const activeIndex = items.indexOf(activeItem) + 1;
  const activeKind = String(activeItem.kind ?? kind);
  const toolName = String(activeItem.tool_name ?? '');
  const heading = waitingHeading(activeKind, toolName);

  if (activeKind === 'child_wait') {
    // 子代理任务无需作者回复或批准；进度与取消入口直接在时间线内的「子代理任务」条呈现，
    // 不在输入框上方重复弹出占位的浮空卡片。
    return null;
  }

  return (
    <section
      key={activeKey}
      role="region"
      aria-label={heading}
      className={cn(
        'approval-card-enter flex min-h-0 w-full max-w-xl flex-col overflow-hidden rounded-card bg-surface text-ui text-ink shadow-card',
        activeKind === 'question' || toolName === 'ask_user_question' || toolName === 'ask_story_direction'
          ? 'max-h-[min(42vh,28rem)]'
          : 'max-h-[min(60vh,40rem)]',
      )}
      data-testid="interaction-detail"
    >
      {pendingItems.length > 1 ? (
        <div
          data-testid="approval-queue-overview"
          className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line bg-inset px-3 py-1.5 text-meta text-ink-2"
        >
          <span className="font-medium text-ink">待处理队列（{pendingItems.length} 项）</span>
          <span className="min-w-0 truncate">
            {pendingItems
              .slice(1, 4)
              .map((row) => {
                const name = String(row.tool_name ?? '');
                const label = APPROVAL_ACTION_LABELS[name] ?? toolDisplayLabel(name);
                const rowArgs = row.args && typeof row.args === 'object' ? (row.args as Record<string, unknown>) : {};
                const previewObj = row.preview && typeof row.preview === 'object' ? (row.preview as Record<string, unknown>) : {};
                const target = typeof rowArgs.path === 'string'
                  ? rowArgs.path
                  : typeof previewObj.target === 'string'
                    ? previewObj.target
                    : '';
                return target ? `${label}（${target}）` : label;
              })
              .join(' · ')}
            {pendingItems.length > 4 ? ` 等 ${pendingItems.length - 1} 项` : ''}
          </span>
        </div>
      ) : null}
      <ApprovalItem
        key={activeKey}
        item={activeItem}
        waitingKind={activeKind}
        queueIndex={activeIndex}
        queueTotal={items.length}
        expiresAt={expiresAt}
        onAction={onAction}
        resolvingInteractionId={resolvingInteractionId}
        interactionErrors={interactionErrors}
        interactionResults={interactionResults}
      />
    </section>
  );
}

function isChildWaitOnly(waiting: TurnView['waiting']): boolean {
  if (!waiting) return false;
  const items = Array.isArray(waiting.items) ? (waiting.items as Array<Record<string, unknown>>) : [];
  if (items.length === 0) return waiting.kind === 'child_wait';
  return items.every((item) => String(item.kind ?? waiting.kind) === 'child_wait');
}

export function streamLabel(status: string, _sessionState = ''): string {
  if (status === 'unauthorized') return '需要登录';
  if (status === 'failed') return '事件流读取失败';
  if (status === 'retry') return '事件流中断，正在续传';
  if (status === 'connecting') return '连接中';
  if (status === 'closed') return '';
  // 常规态的「已连接」只作屏幕阅读器与自动化测试的就绪信号，页眉里视觉隐藏（含运行态，不再显示“正在接收事件”）；
  // `browser-tests/` 多支 spec 拿它当"可以开始操作"的等待条件。异常态（失败 / 重试 / 需要登录）照旧显示。
  return status === 'live' ? '已连接' : '';
}

function statusTone(status: string): string {
  if (status === 'failed' || status === 'unauthorized') return 'text-red';
  if (status === 'retry' || status === 'connecting') return 'text-orange';
  return 'text-green';
}
