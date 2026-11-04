import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useAgentStore } from '../../state/agent';
import { streamStatus } from '../../domain/agentStream';
import { projectTurnTranscript } from '../../domain/turnTranscript';
import type { AgentChildRunView, TurnView } from '../../domain/agentStream';
import type { AgentEventPayload } from '../../domain/agentStream';
import { renderPreview } from '../../domain/preview';
import { fetchTurnOperations, reconcileOperation, saveAnswerFeedback } from '../../services/agent';
import type { AgentAnswerFeedbackRating } from '../../domain/agentStream';
import type { AgentOperationRow, ReconcileDecision } from '../../services/agent';
import { ArtifactList } from './Artifacts';
import { CHILD_WAIT_NOTE, ChildRuns, childRunStatusLabel, waitingHeading } from './ChildRuns';
import { ChapterReviewReport } from './ChapterReviewReport';
import { Button } from '../../components/ui/Button';
import { GlideMenu } from '../../components/ui/GlideMenu';
import { cn } from '../../lib/utils';

/**
 * The centre column's transcript (T14). One row per turn, in the order the author
 * sent them, and the *outcome* is whatever the durable events say — including the
 * ones that hurt: `provider_unavailable`, `canceled`, `unknown`. An empty answer is
 * never rendered as “the model said nothing”.
 */
const PROVIDER_RECOVERY_CODES = new Set([
  'provider_unavailable',
  'provider_not_configured',
  'provider_auth',
  'provider_config_invalid',
]);

/** 失败卡的可行动作：模型没配好时"再试一次"解决不了问题（UI-08）。 */
export function isProviderRecoveryFailure(code: string | null | undefined): boolean {
  const value = String(code ?? '');
  return PROVIDER_RECOVERY_CODES.has(value) || value.startsWith('provider_');
}

export function Timeline({
  projectId,
  sessionId,
  diagnosticsOpen: controlledDiagnosticsOpen,
  onDiagnosticsOpenChange,
  hideDiagnosticsTrigger = false,
  onOpenSettings,
}: {
  projectId: string;
  sessionId: string | null;
  diagnosticsOpen?: boolean;
  onDiagnosticsOpenChange?: (open: boolean) => void;
  hideDiagnosticsTrigger?: boolean;
  /** 就近「配置模型」：不取消已写的要求，也不重发。 */
  onOpenSettings?: () => void;
}) {
  const stream = useAgentStore((state) => (sessionId ? state.streams[sessionId] : undefined));
  const pendingMessage = useAgentStore((state) => {
    if (!sessionId) return null;
    const optimistic = state.optimisticMessages[sessionId];
    if (optimistic) return optimistic;
    const request = state.pending[sessionId];
    if (!request) return null;
    const submissionStatus = state.submissions[sessionId]?.status;
    if (submissionStatus === 'failed' || submissionStatus === 'canceled') return null;
    const active = state.submitting[sessionId] ||
      ['waiting_predecessor', 'preparing', 'compacting', 'queued'].includes(submissionStatus ?? '');
    return {
      id: request.requestId,
      prompt: request.content,
      submittedAt: request.submittedAt ?? null,
      status: submissionStatus === 'outcome_unknown' || !active ? 'checking' as const : 'running' as const,
    };
  });
  const submittedAtByTurn = useAgentStore((state) => state.submittedAtByTurn);
  const detail = useAgentStore((state) => state.detail);
  const sessions = useAgentStore((state) => state.sessions);
  const [localDiagnosticsOpen, setLocalDiagnosticsOpen] = useState(false);
  const [approvalHost, setApprovalHost] = useState<HTMLDivElement | null>(null);
  const timelineRef = useRef<HTMLOListElement | null>(null);
  const shouldAutoFollow = useRef(true);
  const previousSessionId = useRef(sessionId);
  const diagnosticsOpen = controlledDiagnosticsOpen ?? localDiagnosticsOpen;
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
    }
    if (!shouldAutoFollow.current) return;
    timeline.scrollTop = timeline.scrollHeight;
  }, [sessionId, stream?.projection.lastSequence, stream?.projection.order.length, pendingMessage?.id]);

  if (!sessionId) {
    return (
      // flex-1 不是装饰：这一格不生长，输入区就会跟着浮上去（见 AgentWorkspace 的阅读列注释）。
      <p className="min-h-0 flex-1 text-ui text-ink-3">
        还没有打开任务。左侧选一个，或直接新建一个创作任务——正文、设定和回收区都不会被顺带改动。
      </p>
    );
  }
  if (!stream) {
    if (pendingMessage) {
      return (
        <ol
          ref={timelineRef}
          className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pr-1"
          aria-label="任务记录"
        >
          <PendingMessageRow message={pendingMessage} />
        </ol>
      );
    }
    return <p className="min-h-0 flex-1 text-ui text-ink-3">读取任务记录…</p>;
  }

  const status = streamStatus(stream.projection);
  const statusText = streamLabel(stream.status, status);
  const turns = stream.projection.order.map((id) => stream.projection.turns[id]);
  const activeWaitingTurnId = turns.find((turn) => turn.outcome === 'waiting')?.turnId ?? null;
  const eventsByTurn = new Map<string, AgentEventPayload[]>();
  for (const event of stream.projection.events) {
    if (!event.turn_id) continue;
    const rows = eventsByTurn.get(event.turn_id) ?? [];
    rows.push(event);
    eventsByTurn.set(event.turn_id, rows);
  }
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
              statusTone(stream.status),
              statusText === '已连接' && 'sr-only',
            )}
          >
            {statusText}
          </span>
        ) : null}
        {stream.projection.missingFrom !== null && (
          <span role="status" className="text-orange">
            第 {stream.projection.missingFrom}–{stream.projection.missingTo} 条事件缺失，正在从持久记录补齐
          </span>
        )}
        {stream.projection.historyTruncated ? (
          <span role="status" className="text-orange">
            历史过程记录未完整恢复，可展开技术诊断查看。
          </span>
        ) : null}
        {session?.chapter_id ? <span>章节 {session.chapter_id}</span> : null}
        {!hideDiagnosticsTrigger ? (
          <Button
            size="xs"
            variant="quiet"
            aria-expanded={diagnosticsOpen}
            onClick={() => setDiagnosticsOpen(!diagnosticsOpen)}
          >
            {diagnosticsOpen ? '收起技术诊断' : '技术诊断'}
          </Button>
        ) : null}
      </div>

      {diagnosticsOpen ? (
        <div data-testid="stream-diagnostics" className="rounded-control bg-inset px-2 py-1 font-mono text-meta text-ink-2">
          游标 #{stream.projection.lastSequence} · {stream.projection.events.length} 条事件 ·{' '}
          {turns.length} 个回合 · 项目 {projectId} · 任务 {sessionId}
        </div>
      ) : null}

      {detail ? (
        <p role="alert" className="rounded-control border border-red/40 bg-red-tint px-2 py-1 text-ui text-red">
          {detail}
        </p>
      ) : null}

      <ol
        ref={timelineRef}
        onScroll={(event) => {
          const timeline = event.currentTarget;
          shouldAutoFollow.current =
            timeline.scrollHeight - timeline.scrollTop - timeline.clientHeight <= 72;
        }}
        className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pr-1"
        aria-label="任务记录"
      >
        {turns.length === 0 && !pendingMessage ? (
          <li className="text-ui text-ink-3">
            这个任务还没有回合。下面输入这一章想要什么；提交后所有状态都来自服务端事件。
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
                events={eventsByTurn.get(turn.turnId) ?? []}
                onOpenSettings={onOpenSettings}
              />
            ))}
            {pendingMessage ? <PendingMessageRow key={pendingMessage.id} message={pendingMessage} /> : null}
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
      <div
        ref={setApprovalHost}
        className="relative z-20 flex min-h-0 shrink-0 justify-center overflow-visible"
        data-testid="approval-dock"
      />
    </div>
  );
}

function TurnRow({
  projectId,
  sessionId,
  turn,
  submittedAt,
  isLatestTurn,
  approvalHost,
  events,
  onOpenSettings,
}: {
  projectId: string;
  sessionId: string;
  turn: TurnView;
  submittedAt: number | null;
  isLatestTurn: boolean;
  approvalHost: HTMLDivElement | null;
  events: AgentEventPayload[];
  onOpenSettings?: () => void;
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
  const thoughtCount = transcript.filter(part => part.kind === 'thinking').length;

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

  return (
    <li className="flex flex-col gap-2" data-turn={turn.turnId} data-outcome={turn.outcome}>
      {turn.prompt ? (
        <p className="max-w-[var(--answer-max)] self-end rounded-card bg-accent-tint px-4 py-3 text-body">
          {turn.prompt}
        </p>
      ) : null}

      {running ? (
        <AgentActivity startedAt={startedAt} />
      ) : null}

      {thoughtCount === 0 ? <ExecutionLog events={events} running={running} outcome={turn.outcome} /> : null}
      <div data-testid="turn-transcript" className="flex w-full flex-col gap-3">
        {transcript.map((part, index) => (
          <div key={part.key} data-transcript-kind={part.kind} className="min-w-0">
            {part.kind === 'thinking' ? (
              <ExecutionLog
                events={part.events}
                durationEvents={thoughtCount === 1 ? events : undefined}
                running={running && !part.closed}
                outcome={part.closed && index < transcript.length - 1 ? 'succeeded' : turn.outcome}
              />
            ) : part.kind === 'tools' ? (
              <ToolCallChips calls={executionCalls(part.events)} childRuns={turn.childRuns} />
            ) : (
              <div className="max-w-[var(--answer-max)]">
                <AnswerBody projectId={projectId} text={part.text} streaming={running && !part.closed} />
              </div>
            )}
          </div>
        ))}
      </div>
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

      {turn.outcome === 'waiting' && approvalHost ? createPortal(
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

      {turn.outcome !== 'running' && turn.outcome !== 'succeeded' ? (
        <div className={cn('flex min-w-0 flex-wrap items-start gap-2 text-ui', toneOf(turn.outcome))}>
          <span>{outcomeLabel(turn.outcome)}</span>
          {turn.errorMessage ? <span className="min-w-0 flex-1 basis-40 whitespace-pre-wrap break-words">{turn.errorMessage.includes('provider=') || turn.errorMessage.includes('诊断：') ? '模型服务暂不可用，请检查模型连接后重试。' : turn.errorMessage}</span> : null}
          {turn.attemptCount > 1 ? <span>第 {turn.attemptCount} 次尝试</span> : null}

          <span className="ml-auto flex items-center gap-1">
            {isProviderRecoveryFailure(turn.errorCode) && onOpenSettings ? (
              <Button size="xs" variant="secondary" onClick={onOpenSettings}>
                配置模型
              </Button>
            ) : null}
            {finished && turn.outcome !== 'unknown' && !retryNeedsReview ? (
              <Button size="xs" variant="quiet" onClick={() => void requestRetry()}>
                重试
              </Button>
            ) : null}
          </span>
          {turn.errorCode || turn.errorMessage ? <details className="basis-full text-meta text-ink-3">
            <summary className="w-fit cursor-pointer rounded-control py-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">错误诊断</summary>
            <p className="mt-1 break-words font-mono">{turn.errorCode}</p>
            {turn.errorMessage && (turn.errorMessage.includes('provider=') || turn.errorMessage.includes('诊断：')) ? <p className="mt-1 whitespace-pre-wrap break-words">{turn.errorMessage}</p> : null}
          </details> : null}
        </div>
      ) : null}

      {/* unknown 不是"失败了再试一次"：那一笔可能已经落地，重试就是第二次写入。
          RTK §4 写明 outcome_unknown 不得被普通 retry 覆盖，所以这里既不给重试，
          也不许把它写成成功 —— 出口是服务端那一笔 operation 的账。 */}
      {turn.outcome === 'unknown' ? (
        <UnknownRecovery projectId={projectId} sessionId={sessionId} turn={turn} />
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
      className="flex flex-col gap-1 rounded-control bg-orange-tint px-2 py-1.5 text-ui text-ink"
    >
      <p role="status">这个旧回合缺少安全的继续记录。下面列出已经落地的操作结果；请核对后新建请求继续。</p>
      {phase === 'loading' ? <p className="text-ink-2">正在读取已落地内容…</p> : null}
      {phase === 'failed' ? (
        <p role="alert" className="text-red">
          读取已落地内容失败：{error}{' '}
          <Button size="xs" variant="quiet" onClick={() => void load()}>重新读取</Button>
        </p>
      ) : null}
      {phase === 'ready' ? (
        applied.length === 0 ? (
          <p className="text-ink-2">账本中没有已确认落地的操作。</p>
        ) : (
          <ol className="flex flex-col gap-2" aria-label="已落地的操作结果">
            {applied.map((operation) => {
              const result = typeof operation.result === 'string'
                ? operation.result
                : JSON.stringify(operation.result ?? null, null, 2);
              return (
                <li key={operation.operation_id} className="flex flex-col gap-1 border-t border-ink/10 pt-1">
                  <span className="font-mono">{operation.tool_name} · 已落地</span>
                  {operation.preview?.target ? <span className="break-all">目标：{operation.preview.target}</span> : null}
                  {operation.preview?.summary ? <span className="text-ink-2">{operation.preview.summary}</span> : null}
                  {result ? <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words font-mono text-meta">{result.slice(0, 8_000)}{result.length > 8_000 ? '…（已截断）' : ''}</pre> : null}
                </li>
              );
            })}
          </ol>
        )
      ) : null}
    </section>
  );
}

interface ExecutionCall {
  key: string;
  toolName: string;
  status: string;
  sequence: number;
  steps: ExecutionStep[];
  args: Record<string, unknown>;
  result: unknown;
}

interface ExecutionStep {
  sequence: number;
  label: string;
  createdAt: string | null;
}

const TOOL_EVENT_TYPES = new Set(['tool_requested', 'tool_finished', 'approval_required']);
const CODING_TOOL_NAMES = new Set(['read_file', 'write_file', 'apply_patch', 'run_bash', 'git_status', 'git_diff']);

function recordValue(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

function displayValue(value: unknown, maxLength = 500): string {
  return typeof value === 'string' ? value.trim().slice(0, maxLength) : '';
}

function stringValue(value: unknown, maxLength = 80_000): string {
  return typeof value === 'string' ? value.slice(0, maxLength) : '';
}

function executionStep(event: AgentEventPayload): ExecutionStep {
  const payload = event.payload ?? {};
  let label = '调用状态已更新';
  if (event.type === 'tool_requested') label = '工具调用已请求';
  else if (event.type === 'approval_required') label = '等待作者确认';
  else if (event.type === 'tool_finished') {
    const succeeded = event.status === 'succeeded' || payload.outcome === 'success';
    const failed = event.status === 'failed' || payload.outcome === 'failed';
    label = succeeded ? '工具调用已完成' : failed ? '工具调用失败' : '工具调用结束，结果未知';
  }
  return {
    sequence: event.sequence,
    label,
    createdAt: typeof event.created_at === 'string' ? event.created_at : null,
  };
}

function appendExecutionStep(steps: ExecutionStep[], step: ExecutionStep): ExecutionStep[] {
  if (steps.some((current) => current.sequence === step.sequence)) return steps;
  return [...steps, step].sort((left, right) => left.sequence - right.sequence);
}

function executionCalls(events: AgentEventPayload[]): ExecutionCall[] {
  const calls = new Map<string, ExecutionCall>();
  for (const event of events) {
    if (!TOOL_EVENT_TYPES.has(event.type)) continue;
    const payload = event.payload ?? {};
    const step = executionStep(event);
    if (event.type === 'approval_required') {
      const approvals = Array.isArray(payload.approvals) ? payload.approvals : [];
      for (const [index, raw] of approvals.entries()) {
        if (!raw || typeof raw !== 'object') continue;
        const approval = raw as Record<string, unknown>;
        const callId = typeof approval.tool_call_id === 'string' ? approval.tool_call_id : '';
        const key = callId || `approval:${event.sequence}:${index}`;
        const existing = calls.get(key);
        calls.set(key, {
          key,
          toolName: typeof approval.tool_name === 'string' ? approval.tool_name : '工具操作',
          status: '等待确认',
          sequence: existing?.sequence ?? event.sequence,
          steps: appendExecutionStep(existing?.steps ?? [], step),
          args: recordValue(approval.args),
          result: existing?.result,
        });
      }
      continue;
    }
    const callId = typeof payload.tool_call_id === 'string' ? payload.tool_call_id : '';
    const key = callId || `${event.type}:${event.sequence}`;
    const existing = calls.get(key);
    const toolName = typeof payload.tool_name === 'string' ? payload.tool_name : existing?.toolName ?? '工具操作';
    const succeeded = event.type === 'tool_finished'
      && (event.status === 'succeeded' || payload.outcome === 'success');
    const failed = event.type === 'tool_finished'
      && (event.status === 'failed' || payload.outcome === 'failed');
    calls.set(key, {
      key,
      toolName,
      status: succeeded ? '已完成' : failed ? '失败' : event.type === 'tool_requested' ? '执行中' : existing?.status ?? '状态未知',
      sequence: existing?.sequence ?? event.sequence,
      steps: appendExecutionStep(existing?.steps ?? [], step),
      args: recordValue(payload.args ?? existing?.args),
      result: event.type === 'tool_finished' ? payload.result : existing?.result,
    });
  }
  return [...calls.values()].sort((left, right) => left.sequence - right.sequence);
}

type SearchSource = { label: string; detail?: string; href?: string };

function thinkingText(events: AgentEventPayload[]): string {
  const chunks = events
    .filter((event) => event.type === 'assistant_thinking_delta')
    .sort((left, right) => left.sequence - right.sequence)
    .map((event) => stringValue(event.payload?.thinking_delta, 80_000));
  let remaining = 80_000;
  let text = '';
  for (const chunk of chunks) {
    if (remaining <= 0) break;
    const accepted = chunk.slice(0, remaining);
    text += accepted;
    remaining -= accepted.length;
  }
  // Some provider turns send only a whitespace reasoning delta. Keep genuine
  // text exactly as received, but treat whitespace-only output as no content
  // so the disclosure can keep its waiting indicator instead of an empty rail.
  return text.trim() ? text : '';
}

function isSearchCall(call: ExecutionCall): boolean {
  return /search/i.test(call.toolName);
}

function isCodingCall(call: ExecutionCall): boolean {
  return CODING_TOOL_NAMES.has(call.toolName.toLowerCase());
}

function searchQuery(call: ExecutionCall): string {
  return displayValue(call.args.query ?? call.args.q ?? call.args.search_query, 500);
}

function safeHttpHref(value: unknown): string | undefined {
  const raw = displayValue(value, 2_000);
  if (!raw) return undefined;
  try {
    const parsed = new URL(raw);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : undefined;
  } catch {
    return undefined;
  }
}

function searchSources(value: unknown): SearchSource[] {
  let result = value;
  if (typeof result === 'string') {
    try {
      result = JSON.parse(result);
    } catch {
      return [];
    }
  }
  const root = recordValue(result);
  const rows = Array.isArray(result)
    ? result
    : ['sources', 'results', 'matches', 'items'].flatMap((key) => Array.isArray(root[key]) ? root[key] as unknown[] : []);
  const seen = new Set<string>();
  return rows.slice(0, 12).flatMap((item): SearchSource[] => {
    const source = recordValue(item);
    const href = safeHttpHref(source.url ?? source.href ?? source.link);
    const path = displayValue(source.path ?? source.note_path, 400);
    const label = displayValue(source.title ?? source.label ?? source.name, 300) || path || displayValue(source.url, 300);
    if (!label || seen.has(label)) return [];
    seen.add(label);
    const line = typeof source.line === 'number' ? `第 ${source.line} 行` : '';
    const detail = displayValue(source.domain ?? line, 180) || line || undefined;
    return [{ label, ...(detail ? { detail } : {}), ...(href ? { href } : {}) }];
  });
}

function answerSources(events: AgentEventPayload[]): SearchSource[] {
  const seen = new Set<string>();
  return executionCalls(events)
    .filter((call) => isSearchCall(call) && call.status === '已完成')
    .flatMap((call) => searchSources(call.result))
    .filter((source) => {
      const key = source.href ?? source.label;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .slice(0, 12);
}

function codingSummary(call: ExecutionCall): { primary: string; secondary: string; mono: boolean } {
  const name = call.toolName.toLowerCase();
  const path = displayValue(call.args.path ?? call.args.file_path ?? call.args.target, 400);
  if (name === 'read_file') return { primary: 'Read', secondary: path, mono: true };
  if (name === 'write_file' || name === 'apply_patch') return { primary: 'Edit', secondary: path, mono: true };
  if (name === 'run_bash') return { primary: 'Run', secondary: displayValue(call.args.command, 400), mono: true };
  if (name === 'git_diff') return { primary: 'Diff', secondary: path, mono: true };
  if (name === 'git_status') return { primary: 'Git', secondary: path, mono: true };
  return { primary: call.toolName, secondary: path, mono: Boolean(path) };
}

type ToolChipIconKind = 'search' | 'write' | 'run' | 'read' | 'tool';

function toolChipSummary(call: ExecutionCall): { icon: ToolChipIconKind; label: string; detail: string; mono: boolean } {
  if (isSearchCall(call)) {
    const query = searchQuery(call);
    return { icon: 'search', label: '搜索', detail: query || call.toolName, mono: !query };
  }
  if (call.toolName === 'delegate_readonly_analysis') {
    return { icon: 'tool', label: '委派', detail: '只读分析 Agent', mono: false };
  }
  if (isCodingCall(call)) {
    const summary = codingSummary(call);
    const labels: Record<string, string> = {
      Read: '读取', Edit: '编辑', Run: '运行', Diff: '差异', Git: 'Git 状态',
    };
    const icons: Record<string, ToolChipIconKind> = {
      Read: 'read', Edit: 'write', Run: 'run', Diff: 'read', Git: 'read',
    };
    return {
      icon: icons[summary.primary] ?? 'tool',
      label: labels[summary.primary] ?? summary.primary,
      detail: summary.secondary || call.toolName,
      mono: summary.mono || !summary.secondary,
    };
  }
  const actionLabels: Array<[RegExp, string]> = [
    [/^(ask|answer)_/, '询问'],
    [/^request_/, '请求'],
    [/^(list|get|read)_/, '查看'],
    [/^(search|find|query)_/, '检索'],
    [/^stage_/, '暂存'],
    [/^(apply|write|create|update|save)_/, '写入'],
    [/^(delete|remove)_/, '移除'],
    [/^(run|execute)_/, '执行'],
    [/^(inspect|review)_/, '检查'],
  ];
  const action = actionLabels.find(([pattern]) => pattern.test(call.toolName.toLowerCase()))?.[1] ?? '调用';
  const detail = displayValue(
    call.args.path ?? call.args.file_path ?? call.args.target ?? call.args.query ?? call.args.q
      ?? call.args.question ?? call.args.title ?? call.args.name,
    240,
  ) || call.toolName;
  return { icon: 'tool', label: action, detail, mono: detail === call.toolName };
}

function ToolChipIcon({ kind, className }: { kind: ToolChipIconKind; className?: string }) {
  return (
    <svg
      width="13"
      height="13"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={cn('shrink-0', className)}
    >
      {kind === 'search' ? <><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></> : null}
      {kind === 'write' ? <path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z" /> : null}
      {kind === 'run' ? <><path d="m4 17 6-5-6-5" /><path d="M12 19h8" /></> : null}
      {kind === 'read' ? <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6" /></> : null}
      {kind === 'tool' ? <><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-1.8 3.1-.2-.1a1.7 1.7 0 0 0-1.8.1l-.2.1h-3.6l-.1-.2a1.7 1.7 0 0 0-1.5-1.1 1.7 1.7 0 0 0-1.2.4l-.2.1-3.1-1.8.1-.2a1.7 1.7 0 0 0-.1-1.8l-.1-.2v-3.6l.2-.1a1.7 1.7 0 0 0 1.1-1.5 1.7 1.7 0 0 0-.4-1.2l-.1-.2 1.8-3.1.2.1a1.7 1.7 0 0 0 1.8-.1l.2-.1h3.6l.1.2a1.7 1.7 0 0 0 1.5 1.1 1.7 1.7 0 0 0 1.2-.4l.2-.1 3.1 1.8-.1.2a1.7 1.7 0 0 0 .1 1.8l.1.2v3.6l-.2.1a1.7 1.7 0 0 0-1.1 1.5Z" /></> : null}
    </svg>
  );
}

function ToolCallChips({ calls, childRuns }: {
  calls: ExecutionCall[];
  childRuns: AgentChildRunView[];
}) {
  const [open, setOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [openRows, setOpenRows] = useState<Set<string>>(() => new Set());
  const groupId = `agent-tool-calls-${useId().replace(/:/g, '')}`;
  const recentCalls = showAll ? calls : calls.slice(-4);
  const earlierCount = calls.length - recentCalls.length;
  if (calls.length === 0) return null;

  function toggleRow(key: string) {
    setOpenRows((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  return (
    <section data-testid="tool-call-chips" className="w-full max-w-80 pb-1 px-1 text-ink-2" aria-label="工具调用">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={groupId}
        onClick={() => setOpen((current) => !current)}
        className="-mx-2 flex w-fit items-center gap-2 rounded-control px-1.5 py-1 text-[12.5px] transition-colors duration-100 hover:bg-hover-2"
      >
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
          className={cn('shrink-0 transition-transform duration-200', !open && '-rotate-90')}
        >
          <path d="M6 9l6 6 6-6" />
        </svg>
        <span className="tabular-nums">工具调用 · {calls.length}</span>
      </button>

      <div
        id={groupId}
        aria-hidden={!open}
        inert={!open}
        className="grid transition-[grid-template-rows,opacity] duration-300 motion-reduce:transition-none"
        style={{ display: open ? 'grid' : 'none', gridTemplateRows: open ? '1fr' : '0fr', opacity: open ? 1 : 0 }}
      >
        <div className="-mx-1 overflow-hidden px-1.5 pb-1">
          <ol className="mt-2 flex flex-col gap-1" aria-label="工具步骤">
            {recentCalls.map((call, index) => {
              const summary = toolChipSummary(call);
              const rowOpen = openRows.has(call.key);
              const detailId = `${groupId}-step-${index}`;
              return (
                <li key={call.key} style={{ animation: 'fade-up 240ms cubic-bezier(0.23,1,0.32,1) both' }}>
                  <button
                    type="button"
                    aria-expanded={rowOpen}
                    aria-controls={detailId}
                    onClick={() => toggleRow(call.key)}
                    className="group/row -mx-[3px] flex h-7 w-[calc(100%+6px)] min-w-0 items-center gap-2 rounded-control px-[3px] text-left transition-colors duration-100 hover:bg-hover-2"
                  >
                    <span className="relative flex size-4 shrink-0 items-center justify-center text-ink-3">
                      <ToolChipIcon
                        kind={summary.icon}
                        className={cn('transition-opacity duration-100 group-hover/row:opacity-0', rowOpen && 'opacity-0')}
                      />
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
                        className={cn(
                          'absolute transition-[opacity,transform] duration-150 group-hover/row:opacity-100',
                          rowOpen ? 'rotate-0 opacity-100' : '-rotate-90 opacity-0',
                        )}
                      >
                        <path d="M6 9l6 6 6-6" />
                      </svg>
                    </span>
                    <span className="shrink-0 text-[12.5px] font-medium text-ink">{summary.label}</span>
                    <span
                      title={summary.detail}
                      className={cn(
                        'inline-flex h-5.5 min-w-0 flex-1 items-center truncate rounded-chip bg-field px-1.5 text-[11.5px] text-ink-2 shadow-hairline transition-colors duration-100 group-hover/row:bg-hover-2',
                        summary.mono && 'font-mono',
                      )}
                    >
                      {summary.detail}
                    </span>
                  </button>

                  <div
                    id={detailId}
                    aria-hidden={!rowOpen}
                    inert={!rowOpen}
                    className="grid transition-[grid-template-rows,opacity] duration-300 motion-reduce:transition-none"
                    style={{
                      gridTemplateRows: rowOpen ? '1fr' : '0fr',
                      opacity: rowOpen ? 1 : 0,
                      transitionTimingFunction: 'cubic-bezier(0.23, 1, 0.32, 1)',
                    }}
                  >
                    <div className="min-h-0 overflow-hidden">
                      <div className="mt-1 mb-1 ml-2 flex flex-col gap-1 border-l border-line py-0.5 pl-3.5">
                        <div data-testid={`tool-call-detail-${call.key}`}>
                          <ToolCallDetails call={call} />
                          <ChildAgentAssociations
                            children={childRuns.filter((child) => child.tool_call_id === call.key)}
                          />
                        </div>
                      </div>
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>
          {earlierCount > 0 || showAll && calls.length > 4 ? (
            <button
              type="button"
              onClick={() => setShowAll((current) => !current)}
              className="mt-1 inline-flex h-7 items-center rounded-chip px-1.5 text-[11.5px] text-ink-3 underline decoration-transparent underline-offset-2 transition-colors hover:text-ink-2 hover:decoration-current"
            >
              {showAll ? '收起较早调用' : `+${earlierCount} 个较早调用`}
            </button>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function ToolCallDetails({ call }: { call: ExecutionCall }) {
  if (isSearchCall(call)) {
    const sources = searchSources(call.result);
    if (sources.length > 0) return <SearchTrace calls={[call]} />;
  }

  return (
    <>
      <ol className="flex flex-col gap-1" aria-label={`${call.toolName} 状态记录`}>
        {call.steps.map((step) => {
          const timeLabel = stepTimeLabel(step.createdAt);
          return (
            <li key={step.sequence} className="flex min-w-0 items-center justify-between gap-3">
              <span className="min-w-0 text-[11.5px] leading-[1.6] text-ink-2">{step.label}</span>
              {timeLabel ? <time dateTime={step.createdAt ?? undefined} className="shrink-0 font-mono text-[10.5px] text-ink-3 tabular-nums">{timeLabel}</time> : null}
            </li>
          );
        })}
        {call.steps.length === 0 ? <li className="text-[11.5px] text-ink-3">暂无状态记录</li> : null}
      </ol>
      {call.toolName === 'apply_story_proposals' ? <StoryApplyBusinessSummary result={call.result} /> : null}
    </>
  );
}

function childAgentProfileLabel(profile: string): string {
  if (profile === 'readonly-analysis') return '只读分析子 Agent';
  return '子 Agent';
}

function ChildAgentAssociations({ children }: { children: AgentChildRunView[] }) {
  if (children.length === 0) return null;
  return (
    <ul
      aria-label="调用的子 Agent"
      className="mt-2 flex flex-col gap-1 border-t border-line/70 pt-1.5"
      data-testid="child-agent-association"
    >
      {children.map((child) => (
        <li key={child.child_run_id} className="min-w-0 text-[11.5px] leading-[1.6]">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-medium text-ink-2">{childAgentProfileLabel(child.profile)}</span>
            <span className="text-ink-3">{childRunStatusLabel(child.status)}</span>
          </p>
          {child.instruction ? (
            <p className="mt-1 whitespace-pre-wrap break-words text-ink-3">{child.instruction}</p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

const ACTIVITY_ORBIT_ORDER = [0, 1, 2, 5, 8, 7, 6, 3];
const ACTIVITY_ORBIT_DELAYS = Array.from({ length: 9 }, (_, index) => {
  const step = ACTIVITY_ORBIT_ORDER.indexOf(index);
  return step < 0 ? null : step * 110;
});

function AgentActivityLoader() {
  return (
    <span aria-hidden data-testid="agent-thinking-loader" className="grid shrink-0 grid-cols-[repeat(3,4px)] gap-[1.5px]">
      {ACTIVITY_ORBIT_DELAYS.map((delay, index) => (
        <span
          key={index}
          className="size-1 rounded-none bg-ink"
          style={{
            opacity: delay === null ? 0.07 : 0.15,
            animation: delay === null ? 'none' : `agent-pixel-on 950ms ease-in-out ${delay}ms infinite`,
          }}
        />
      ))}
    </span>
  );
}

function latestRunStart(events: AgentEventPayload[]): number | null {
  let latest: { sequence: number; timestamp: number } | null = null;
  for (const event of events) {
    if (event.type !== 'run_started' && event.type !== 'run_retry') continue;
    const timestamp = Date.parse(event.created_at ?? '');
    if (!Number.isFinite(timestamp)) continue;
    if (!latest || event.sequence > latest.sequence) latest = { sequence: event.sequence, timestamp };
  }
  return latest?.timestamp ?? null;
}

function taskStartAt(events: AgentEventPayload[], submittedAt: number | null): number | null {
  // For locally submitted turns, the visible duration is end-to-end wall time:
  // context preparation and retries remain part of the answer's elapsed time.
  return submittedAt ?? latestRunStart(events);
}

function completedTaskDurationMs(events: AgentEventPayload[], submittedAt: number): number | null {
  const terminal = [...events]
    .filter((event) => TERMINAL_RUN_EVENTS.has(event.type))
    .sort((left, right) => left.sequence - right.sequence)
    .at(-1);
  const completedAt = Date.parse(terminal?.created_at ?? '');
  const startedAt = taskStartAt(events, submittedAt);
  if (startedAt === null || !Number.isFinite(completedAt) || completedAt < startedAt) return null;
  return completedAt - startedAt;
}

const TERMINAL_RUN_EVENTS = new Set([
  'run_finished', 'run_succeeded', 'run_failed', 'run_canceled', 'run_expired', 'run_unknown',
]);
const RUN_DURATION_BOUNDARY_EVENTS = new Set([...TERMINAL_RUN_EVENTS, 'run_waiting']);

function completedRunDurationMs(events: AgentEventPayload[]): number | null {
  const ordered = [...events].sort((left, right) => left.sequence - right.sequence);
  let activeStart: {
    timestamp: number;
    runId?: string;
    attemptId?: string;
    fromRetry: boolean;
  } | null = null;
  let totalDurationMs = 0;
  let measuredSegments = 0;
  let durationUnknown = false;

  for (const event of ordered) {
    if (event.type === 'run_retry') {
      // A deliberate retry/regeneration is a new timing scope. Approval resumes
      // do not emit run_retry, so their earlier execution segments stay included.
      totalDurationMs = 0;
      measuredSegments = 0;
      durationUnknown = false;
      const timestamp = Date.parse(event.created_at ?? '');
      activeStart = Number.isFinite(timestamp)
        ? { timestamp, runId: event.run_id, attemptId: event.attempt_id, fromRetry: true }
        : null;
      continue;
    }

    if (event.type === 'run_started') {
      const timestamp = Date.parse(event.created_at ?? '');
      if (!Number.isFinite(timestamp)) {
        activeStart = null;
        continue;
      }
      // run_retry is queued before run_started; use the actual start time when
      // available, without treating that queue-to-start gap as model work.
      if (activeStart && !activeStart.fromRetry) durationUnknown = true;
      activeStart = {
        timestamp,
        runId: event.run_id,
        attemptId: event.attempt_id,
        fromRetry: false,
      };
      continue;
    }

    if (!RUN_DURATION_BOUNDARY_EVENTS.has(event.type)) continue;

    const rawUsage = event.payload?.usage;
    const rawDuration = rawUsage && typeof rawUsage === 'object' && !Array.isArray(rawUsage)
      ? (rawUsage as Record<string, unknown>).duration_ms
      : undefined;
    const reportedDuration = typeof rawDuration === 'number'
      && Number.isFinite(rawDuration)
      && rawDuration >= 0
      ? rawDuration
      : null;

    let segmentDuration = reportedDuration;
    if (activeStart) {
      const sameAttempt = !activeStart.attemptId || !event.attempt_id || activeStart.attemptId === event.attempt_id;
      const sameRun = !activeStart.runId || !event.run_id || activeStart.runId === event.run_id;
      if (!sameAttempt || !sameRun) {
        durationUnknown = true;
        segmentDuration = null;
      } else if (segmentDuration === null) {
        const completedAt = Date.parse(event.created_at ?? '');
        const elapsed = completedAt - activeStart.timestamp;
        if (Number.isFinite(completedAt) && elapsed >= 0) segmentDuration = elapsed;
      }
    }

    if (segmentDuration === null) durationUnknown = true;
    else {
      totalDurationMs += segmentDuration;
      measuredSegments += 1;
    }
    activeStart = null;
  }

  return measuredSegments > 0 && !durationUnknown && activeStart === null ? totalDurationMs : null;
}

function processedDurationLabel(durationMs: number): string {
  const milliseconds = Math.max(0, Math.round(durationMs));
  if (milliseconds < 1_000) return `已处理时间 ${milliseconds} 毫秒`;

  const tenthsOfSeconds = Math.round(milliseconds / 100);
  if (tenthsOfSeconds < 600) return `已处理时间 ${(tenthsOfSeconds / 10).toFixed(1)} 秒`;

  const totalSeconds = Math.round(milliseconds / 1_000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  if (minutes < 60) return seconds === 0
    ? `已处理时间 ${minutes} 分钟`
    : `已处理时间 ${minutes} 分 ${seconds} 秒`;

  const hours = Math.floor(minutes / 60);
  const remainingMinutes = minutes % 60;
  return remainingMinutes === 0
    ? `已处理时间 ${hours} 小时`
    : `已处理时间 ${hours} 小时 ${remainingMinutes} 分`;
}

function turnTokenUsageLabel(turn: TurnView): string | null {
  if (turn.attempts.length === 0) return null;
  const inputTokens = turn.usage?.input_tokens;
  const outputTokens = turn.usage?.output_tokens;
  if (
    typeof inputTokens !== 'number' || !Number.isFinite(inputTokens) ||
    typeof outputTokens !== 'number' || !Number.isFinite(outputTokens)
  ) return '用量：未知';
  return `用量：${new Intl.NumberFormat('zh-CN').format(inputTokens + outputTokens)} token`;
}

function elapsedLabel(startedAt: number, now: number): string {
  const seconds = Math.max(0, Math.floor((now - startedAt) / 1000));
  if (seconds < 60) return `已运行 ${seconds} 秒`;
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = seconds % 60;
  return remainingSeconds === 0
    ? `已运行 ${minutes} 分钟`
    : `已运行 ${minutes} 分 ${remainingSeconds} 秒`;
}

function AgentElapsedTime({ startedAt }: { startedAt: number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <span role="timer" aria-label="运行时长" className="shrink-0 font-mono text-meta text-ink-3 tabular-nums">
      {elapsedLabel(startedAt, now)}
    </span>
  );
}

function AgentActivity({ startedAt, label = '正在运行' }: { startedAt: number | null; label?: string }) {
  return (
    <section
      data-testid="agent-activity"
      className="flex w-full max-w-[var(--answer-max)] flex-col gap-2 px-1"
    >
      <div className="flex w-full flex-wrap items-center gap-2">
        <AgentActivityLoader />
        <p role="status" aria-live="polite" className="flex min-w-0 items-center gap-1 text-ui font-medium text-ink-2">
          <span data-testid="agent-activity-label" className="agent-activity-shimmer">{label}</span>
        </p>
        {startedAt !== null ? <AgentElapsedTime startedAt={startedAt} /> : null}
      </div>
    </section>
  );
}

function PendingMessageRow({
  message,
}: {
  message: { id: string; prompt: string; submittedAt: number | null; status: 'running' | 'checking' };
}) {
  return (
    <li className="flex flex-col gap-2" data-testid="pending-message" data-submission-status={message.status}>
      {message.prompt ? (
        <p className="max-w-[var(--answer-max)] self-end rounded-card bg-accent-tint px-4 py-3 text-body">
          {message.prompt}
        </p>
      ) : null}
    </li>
  );
}

function stepTimeLabel(createdAt: string | null): string | null {
  if (!createdAt) return null;
  const timestamp = Date.parse(createdAt);
  if (!Number.isFinite(timestamp)) return null;
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(timestamp);
}

function ExecutionStepIcon({ status }: { status: string }) {
  if (status === '执行中') {
    return (
      <span
        aria-hidden="true"
        className="size-3 shrink-0 rounded-full border-[1.5px] border-line-strong"
        style={{ animation: 'spin 700ms linear infinite', borderTopColor: 'var(--ink-2)' }}
      />
    );
  }
  if (status === '已完成') {
    return (
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="shrink-0 text-ink-3">
        <path d="M20 6L9 17l-5-5" />
      </svg>
    );
  }
  if (status === '失败') {
    return (
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" aria-hidden="true" className="shrink-0 text-red">
        <path d="M18 6 6 18M6 6l12 12" />
      </svg>
    );
  }
  return <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-ink-3" />;
}

function SearchTrace({ calls }: { calls: ExecutionCall[] }) {
  return (
    <div className="flex flex-col gap-1" aria-label="搜索轨迹">
      {calls.map((call) => {
        const query = searchQuery(call);
        const sources = searchSources(call.result);
        return (
          <div key={call.key} className="flex flex-col gap-1">
            {query ? (
              <div className="flex min-h-6 items-center gap-2 rounded-control px-1.5" style={{ animation: 'fade-in 300ms ease-out both' }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--ink-3)" strokeWidth="2" strokeLinecap="round" aria-hidden="true" className="shrink-0">
                  <circle cx="11" cy="11" r="7" />
                  <path d="M21 21l-4.3-4.3" />
                </svg>
                <span className="min-w-0 text-[12.5px] text-ink-2">{query}</span>
              </div>
            ) : null}
            {sources.map((source, index) => {
              const row = (
                <>
                  <span className={cn('flex size-3.5 shrink-0 items-center justify-center rounded-full text-white', ['bg-accent', 'bg-orange', 'bg-green'][index % 3])} aria-hidden="true">
                    <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" className="shrink-0">
                      <circle cx="12" cy="12" r="9" />
                      <path d="M3.5 12h17M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" />
                    </svg>
                  </span>
                  <span className="min-w-0 truncate text-[12.5px] text-ink">{source.label}</span>
                  {source.detail ? <span className="shrink-0 text-[11.5px] text-ink-3">{source.detail}</span> : null}
                </>
              );
              const className = 'flex min-h-7 w-full items-center gap-2 rounded-control px-1.5 py-0.5 text-left transition-colors duration-150 hover:bg-hover';
              return (
                <div key={`${call.key}:${source.label}`} className="flex flex-col">
                  {source.href ? <a href={source.href} target="_blank" rel="noreferrer" className={className}>{row}</a> : <div className={className}>{row}</div>}
                </div>
              );
            })}
            {!query && sources.length === 0 ? (
              <div className="flex min-h-7 items-center gap-2 rounded-control px-1.5 py-0.5 text-[12.5px] text-ink-2">
                <ExecutionStepIcon status={call.status} />
                <span>{call.toolName}</span>
                <span className="ml-auto text-[11.5px] text-ink-3">{call.status}</span>
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

function nonNegativeCount(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 64 ? value : null;
}

function businessId(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const candidate = value.trim();
  return candidate && candidate.length <= 240 && !/[\u0000-\u001f\u007f]/.test(candidate) ? candidate : null;
}

function StoryApplyBusinessSummary({ result }: { result: unknown }) {
  const business = recordValue(recordValue(result).business_result);
  if (business.schema_version !== 1 || business.kind !== 'story_proposal_apply') return null;

  const state = business.state === 'complete' || business.state === 'partial' ? business.state : 'unknown';
  const requested = nonNegativeCount(business.requested_count);
  const committed = nonNegativeCount(business.committed_count);
  const already = nonNegativeCount(business.already_committed_count);
  const failed = nonNegativeCount(business.failed_count);
  const notAttempted = nonNegativeCount(business.not_attempted_count);
  const verifiedCounts = [requested, committed, already, failed, notAttempted].every((value) => value !== null);
  const complete = state === 'complete' && business.complete === true && verifiedCounts;
  const partial = state === 'partial' && business.complete === false && verifiedCounts;
  const applied = Array.isArray(business.applied) ? business.applied.slice(0, 64) : [];
  const failedItems = Array.isArray(business.failed) ? business.failed.slice(0, 64) : [];
  const notAttemptedIds = Array.isArray(business.not_attempted_proposal_ids)
    ? business.not_attempted_proposal_ids.slice(0, 64)
    : [];

  return (
    <section data-testid="story-apply-business-result" aria-label="资料采用结果" className="mt-2 rounded-control border border-line bg-inset px-2.5 py-2 text-ui text-ink-2">
      <p className="font-medium text-ink">
        {complete ? '采用完成' : partial ? '部分采用' : '采用结果暂无法确认'}
      </p>
      {complete ? (
        <p className="mt-1 text-ink-2">新写入 {committed} 项，之前已采用 {already} 项。</p>
      ) : null}
      {partial ? (
        <p className="mt-1 text-ink-2">新写入 {committed} 项，之前已采用 {already} 项，{failed} 项失败，{notAttempted} 项未尝试。</p>
      ) : null}
      {!complete && !partial ? <p className="mt-1 text-ink-2">请核对故事资料与提交记录后再继续。</p> : null}
      {applied.length > 0 || failedItems.length > 0 || notAttemptedIds.length > 0 ? (
        <ul className="mt-1 flex flex-col gap-1 text-ink-3">
          {applied.map((item, index) => {
            const row = recordValue(item);
            const proposalId = businessId(row.proposal_id);
            if (!proposalId) return null;
            if (row.status === 'committed') {
              const commitId = businessId(row.commit_id);
              return commitId ? <li key={`committed:${proposalId}:${index}`}>已提交：Story Commit {commitId}</li> : null;
            }
            return row.status === 'already_committed'
              ? <li key={`existing:${proposalId}:${index}`}>之前已采用：{proposalId}</li>
              : null;
          })}
          {failedItems.map((item, index) => {
            const proposalId = businessId(recordValue(item).proposal_id);
            return proposalId ? <li key={`failed:${proposalId}:${index}`}>采用失败：{proposalId}</li> : null;
          })}
          {notAttemptedIds.map((value, index) => {
            const proposalId = businessId(value);
            return proposalId ? <li key={`not-attempted:${proposalId}:${index}`}>未尝试：{proposalId}</li> : null;
          })}
        </ul>
      ) : null}
    </section>
  );
}

const THOUGHT_AUTO_OPEN_DELAY_MS = 800;
const THOUGHT_PARAGRAPH_STAGGER_LIMIT = 3;

function thinkingDuration(durationMs: number | null): string {
  if (durationMs === null) return '思考完成';
  const seconds = Math.max(0, Math.round(durationMs / 1_000));
  return `思考完成耗时 ${seconds} 秒`;
}

function thinkingLabel(
  running: boolean,
  outcome: TurnView['outcome'],
  events: AgentEventPayload[],
  answerStarted = false,
): string {
  if (outcome === 'waiting') return '等待输入';
  if (outcome === 'failed') return '遇到错误后已停止';
  if (outcome === 'canceled') return '已取消';
  if (outcome === 'expired') return '已过期';
  if (outcome === 'unknown') return '状态未知';
  if (answerStarted) return running ? thinkingDuration(null) : thinkingDuration(completedRunDurationMs(events));
  return running || outcome !== 'succeeded' ? '思考' : thinkingDuration(completedRunDurationMs(events));
}

function ExecutionLog({
  events,
  durationEvents = events,
  running = false,
  outcome = 'none',
}: {
  events: AgentEventPayload[];
  durationEvents?: AgentEventPayload[];
  running?: boolean;
  outcome?: TurnView['outcome'];
}) {
  const calls = executionCalls(events);
  const reasoning = thinkingText(events);
  const hasThinkingActivity = events.some((event) => event.type === 'assistant_thinking_delta');
  const latestRunStartSequence = events.reduce<number | null>(
    (latest, event) => event.type === 'run_started' ? Math.max(latest ?? event.sequence, event.sequence) : latest,
    null,
  );
  const answerStarted = events.some((event) => {
    if (latestRunStartSequence !== null && event.sequence <= latestRunStartSequence) return false;
    if (event.type === 'assistant_message_delta') {
      return typeof event.payload?.text_delta === 'string' && event.payload.text_delta.length > 0;
    }
    return event.type === 'assistant_message_completed'
      && typeof event.payload?.text === 'string'
      && event.payload.text.length > 0;
  });
  const thoughtRunning = running && !answerStarted;
  const label = thinkingLabel(running, outcome, durationEvents, answerStarted);
  const [manualExpanded, setManualExpanded] = useState<boolean | null>(null);
  const [autoExpanded, setAutoExpanded] = useState(false);
  const open = manualExpanded ?? (autoExpanded && thoughtRunning);
  const traceRef = useRef<HTMLDivElement | null>(null);
  const [lineHeight, setLineHeight] = useState(0);
  const panelId = `agent-thinking-${useId().replace(/:/g, '')}`;

  useEffect(() => {
    if (thoughtRunning) {
      if (autoExpanded) return;
      const timer = window.setTimeout(() => setAutoExpanded(true), THOUGHT_AUTO_OPEN_DELAY_MS);
      return () => window.clearTimeout(timer);
    }
    if (!autoExpanded) return;
    setAutoExpanded(false);
  }, [autoExpanded, thoughtRunning]);

  useLayoutEffect(() => {
    if (traceRef.current) setLineHeight(traceRef.current.offsetHeight);
  }, [events.length, events.at(-1)?.sequence, open, reasoning, running]);

  if (calls.length === 0 && !reasoning && !hasThinkingActivity && !running) return null;
  const expandable = Boolean(reasoning) || (running && calls.length === 0);
  return (
    <div
      data-testid="execution-log"
      className="w-full max-w-[23.75rem] px-1 text-meta text-ink-2"
    >
      {expandable ? (
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setManualExpanded((current) => !(current ?? open))}
          className="-mx-2 flex w-fit items-center gap-2 rounded-control px-1.5 py-1 text-left transition-colors duration-100 hover:bg-hover-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          <ThinkingMark running={thoughtRunning} />
          <ThinkingLabel label={label} running={thoughtRunning} />
          <DisclosureChevron open={open} />
        </button>
      ) : (
        <div className="-mx-2 flex w-fit items-center gap-2 px-1.5 py-1">
          <ThinkingMark running={false} />
          <ThinkingLabel label={label} running={false} />
        </div>
      )}
      {expandable ? (
        <div
          id={panelId}
          aria-hidden={!open}
          inert={!open}
          className="grid transition-[grid-template-rows,opacity] duration-400 motion-reduce:transition-none"
          style={{
            gridTemplateRows: open ? '1fr' : '0fr',
            opacity: open ? 1 : 0,
            transitionTimingFunction: 'cubic-bezier(0.23, 1, 0.32, 1)',
          }}
        >
          <div className="min-h-0 overflow-hidden">
            <div className="relative mt-1 ml-[5px] pl-4">
              {reasoning || thoughtRunning ? (
                <span
                  aria-hidden="true"
                  className="absolute left-[3px] w-px bg-line"
                  style={{
                    top: -8,
                    height: lineHeight ? Math.max(0, lineHeight - 2) : 0,
                    transition: 'height 500ms cubic-bezier(0.23, 1, 0.32, 1)',
                  }}
                />
              ) : null}
              <div ref={traceRef} className="flex flex-col gap-1 py-1">
                {reasoning ? (
                  <div className="flex flex-col gap-1" aria-label="模型思考过程">
                    {reasoning.split(/\n{2,}/).filter(Boolean).map((paragraph, index) => (
                      <p key={`reasoning:${index}`} className="rounded-control px-1.5 py-0.5 text-[12.5px] leading-relaxed whitespace-pre-wrap text-ink-2" style={{ animation: `fade-up 320ms cubic-bezier(0.23, 1, 0.32, 1) ${Math.min(index, THOUGHT_PARAGRAPH_STAGGER_LIMIT - 1) * 120}ms both` }}>
                        {paragraph}
                      </p>
                    ))}
                  </div>
                ) : null}
                {!reasoning && thoughtRunning ? (
                  <p aria-hidden="true" className="agent-activity-shimmer py-1 text-[12.5px]">思考</p>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ThinkingMark({ running }: { running: boolean }) {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill={running ? 'var(--ink-2)' : 'var(--ink-3)'} aria-hidden="true" className="shrink-0" style={{ transition: 'fill 200ms ease-out' }}>
      <path d="M12 2l2.4 7.2L22 12l-7.6 2.8L12 22l-2.4-7.2L2 12l7.6-2.8z" />
    </svg>
  );
}

function ThinkingLabel({ label, running }: { label: string; running: boolean }) {
  return (
    <span
      role={running ? 'status' : undefined}
      className={running ? 'agent-activity-shimmer whitespace-nowrap text-[13px] font-medium' : 'whitespace-nowrap text-[13px] font-medium text-ink-2'}
      style={running ? undefined : { animation: 'fade-in 350ms ease-out both' }}
    >
      {label}
    </span>
  );
}

function DisclosureChevron({ open }: { open: boolean }) {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="var(--ink-3)"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={cn('shrink-0 transition-transform duration-300 motion-reduce:transition-none', open && 'rotate-180')}
    >
      <path d="M6 9l6 6 6-6" />
    </svg>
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
function relativeFromNow(iso: string, now = Date.now()): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return '过期时间无法解析';
  const seconds = Math.round((then - now) / 1000);
  if (seconds <= 0) return '已经过期';
  if (seconds < 60) return `${seconds} 秒后过期`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟后过期`;
  return `${Math.round(minutes / 60)} 小时后过期`;
}

/** 超过这个长度的字符串参数收着，给展开出口；短的就直接排。 */
const ARG_FOLD = 120;
const isLongString = (value: unknown): value is string => typeof value === 'string' && value.length > ARG_FOLD;

function ArgLine({ label, value }: { label: string; value: string }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="flex flex-col gap-1">
      <span className="text-ink-2">
        {label}（{value.length} 字）
      </span>
      <button
        type="button"
        onClick={() => setOpen((opened) => !opened)}
        aria-expanded={open}
        className="self-start text-meta text-ink-2 underline"
      >
        {open ? '收起完整正文' : '展开完整正文'}
      </button>
      {open ? (
        <span data-testid={`approval-arg-${label}`} className="whitespace-pre-wrap text-ink-2">
          {value}
        </span>
      ) : null}
    </span>
  );
}

const APPROVAL_ACTION_LABELS: Record<string, string> = {
  apply_patch: '修改文件',
  create_story_audit: '执行连续性检查',
  create_story_delivery: '生成交付稿',
  create_story_narrative_run: '启动故事创作任务',
  create_story_setting_run: '启动设定生成任务',
  forget_agent_memory: '删除 Agent 记忆',
  manage_skill: '修改 Agent 技能',
  run_bash: '运行命令',
  stage_blueprint_proposal: '暂存蓝图修改',
  write_chapter: '写入章节',
  write_document: '写入文稿',
  write_file: '写入文件',
};

function approvalTitle(toolName: string, path: string | null): string {
  const action = APPROVAL_ACTION_LABELS[toolName]
    ?? '执行这项操作';
  const target = path?.split(/[\\/]/).filter(Boolean).at(-1);
  return `允许 Agent ${action}${target ? `「${target}」` : ''}吗？`;
}

const APPROVAL_PREVIEW_FIELD_LABELS: Record<string, string> = {
  aliases: '别名',
  content: '正文',
  metadata: '补充资料',
  name: '名称',
  relation_type: '关系类型',
  status: '状态',
  summary: '简介',
  title: '标题',
};

function approvalPreviewValue(value: unknown): string {
  if (typeof value === 'string') return value || '（空）';
  if (value === null || value === undefined) return '（空）';
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value) ?? String(value);
  } catch {
    return String(value);
  }
}

/**
 * Pending approvals carry a bounded structured preview from the server. Keep the
 * card's existing string-preview contract, but render only author-relevant fields;
 * hashes, fingerprints, and the approval baseline must never become card copy.
 */
function approvalPreviewText(value: unknown): string | null {
  if (typeof value === 'string') return value.trim() || null;
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;

  const preview = value as Record<string, unknown>;
  const lines: string[] = [];
  if (typeof preview.summary === 'string' && preview.summary.trim()) lines.push(preview.summary.trim());
  if (typeof preview.target === 'string' && preview.target.trim()) lines.push(`目标：${preview.target.trim()}`);

  const before = preview.before && typeof preview.before === 'object' && !Array.isArray(preview.before)
    ? preview.before as Record<string, unknown>
    : {};
  const after = preview.after && typeof preview.after === 'object' && !Array.isArray(preview.after)
    ? preview.after as Record<string, unknown>
    : {};
  const changedFields = Array.isArray(preview.changed_fields)
    ? preview.changed_fields.filter((field): field is string => typeof field === 'string')
    : [];
  const fields = changedFields.length > 0 ? changedFields : Object.keys(after);
  const changes = fields.flatMap((field) => {
    if (!(field in after) || Object.is(before[field], after[field])) return [];
    return [`${APPROVAL_PREVIEW_FIELD_LABELS[field] ?? field}：${approvalPreviewValue(before[field])} → ${approvalPreviewValue(after[field])}`];
  });
  if (changes.length > 0) lines.push('变更内容：', ...changes);
  if (typeof preview.diff === 'string' && preview.diff.trim()) lines.push(preview.diff.trim());

  const text = lines.join('\n').trim();
  if (!text) return null;
  return text.length > 12_000 ? `${text.slice(0, 12_000)}\n…预览已截断` : text;
}

function ApprovalItem({
  item,
  waitingKind,
  queueIndex,
  queueTotal,
  expiresAt,
  onAction,
  resolvingInteractionId,
  interactionErrors,
  interactionResults,
}: {
  item: Record<string, unknown>;
  waitingKind: string;
  queueIndex: number;
  queueTotal: number;
  expiresAt: string | null;
  onAction: (item: Record<string, unknown>, action: { decision?: 'approve' | 'reject'; answer?: string }) => void;
  resolvingInteractionId: string | null;
  interactionErrors: Record<string, string>;
  interactionResults: Record<string, { message: string; answer?: string }>;
}) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const [answer, setAnswer] = useState('');
  const [multipleAnswers, setMultipleAnswers] = useState(false);
  const [selectedOptions, setSelectedOptions] = useState<number[]>([]);
  const answerInputId = useId();
  const args = item.args && typeof item.args === 'object' ? (item.args as Record<string, unknown>) : {};
  const toolName = String(item.tool_name ?? '');
  const itemKind = String(item.kind ?? waitingKind);
  const isQuestion =
    itemKind === 'question' || toolName === 'ask_user_question' || toolName === 'ask_story_direction';
  const question = typeof args.question === 'string'
    ? args.question
    : typeof item.question === 'string'
      ? item.question
      : '';
  const options = Array.isArray(args.options)
    ? args.options.filter((option): option is string => typeof option === 'string')
    : [];
  const chosenAnswers = options.filter((_option, index) => selectedOptions.includes(index)).join('\n');
  const submissionAnswer = multipleAnswers
    ? [chosenAnswers, answer.trim() ? `${chosenAnswers ? '补充：' : ''}${answer.trim()}` : ''].filter(Boolean).join('\n\n')
    : answer.trim();
  const toggleAnswerMode = () => {
    if (multipleAnswers) {
      setAnswer(submissionAnswer);
      setSelectedOptions([]);
    } else {
      const selectedIndex = options.indexOf(answer);
      if (selectedIndex >= 0) {
        setSelectedOptions([selectedIndex]);
        setAnswer('');
      }
    }
    setMultipleAnswers((multiple) => !multiple);
  };
  const interactionKey = String(item.interaction_id ?? item.tool_call_id ?? 'pending-item');
  const busy = resolvingInteractionId === interactionKey;
  const blocked = resolvingInteractionId !== null;
  const error = interactionErrors[interactionKey];
  const resolvedResult = interactionResults[interactionKey];
  const resolvedMessage = resolvedResult?.message;
  const path = typeof args.path === 'string' ? args.path : null;
  const boundVersion =
    typeof args.expected_hash === 'string'
      ? args.expected_hash
      : typeof item.version === 'number'
        ? String(item.version)
        : null;
  const preview = approvalPreviewText(item.preview);
  const requiresRevalidation = item.revalidation_code === 'approval_revalidation_required';
  const questionFields = isQuestion ? ['question', 'options'] : [];
  const otherArgs = Object.entries(args).filter(
    ([key]) => key !== 'path' && key !== 'expected_hash' && !questionFields.includes(key),
  );
  // 长的那一类（写文件的正文）单独成行并可展开：把它们挤进一个 `truncate` 的行，
  // 作者批准的就是自己没读到的东西 —— 这一格是真后端量出来的（见进度记录 card 那一档）。
  const stringArgs = otherArgs.filter(([, value]) => isLongString(value));
  const restArgs = otherArgs.filter(([, value]) => !isLongString(value));
  const operationLabel = toolName || String(item.kind ?? '未知操作');

  return (
    <div
      role="group"
      aria-label={`${resolvedMessage ? '已处理' : isQuestion ? '待回答' : '待确认'}：${operationLabel}`}
      className="flex min-h-0 flex-1 flex-col"
      data-testid="approval-item"
    >
      <div data-testid="approval-item-body" className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3">
        <header className="flex min-w-0 items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="break-words pr-1 text-body font-medium leading-5 text-ink">
              {isQuestion ? question || 'Agent 需要你补充信息。' : approvalTitle(toolName, path)}
            </h3>
            {!isQuestion ? (
              <p data-testid="approval-status" className="mt-1 text-meta font-mono text-ink-3">
                {operationLabel}
              </p>
            ) : null}
          </div>
          {!isQuestion ? (
            <span className="shrink-0 rounded-full bg-orange-tint px-2 py-1 text-meta font-medium text-orange">
              需要批准
            </span>
          ) : null}
        </header>
        {isQuestion ? (
          <>
            {resolvedResult?.answer !== undefined ? (
              <p className="whitespace-pre-wrap text-ink-2">你的回答：{resolvedResult.answer}</p>
            ) : null}
            {!resolvedMessage ? (
              <>
                {options.length > 0 ? (
                  <>
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-meta text-ink-3">{multipleAnswers ? '可选择多项' : '选择一项，或输入回答'}</p>
                      <Button size="xs" variant="quiet" disabled={blocked} aria-pressed={multipleAnswers} onClick={toggleAnswerMode}>
                        {multipleAnswers ? '改为单选' : '改为多选'}
                      </Button>
                    </div>
                    <GlideMenu
                      role="group"
                      aria-label={multipleAnswers ? '选择回答（可多选）' : '选择回答'}
                      className="mt-1 flex min-w-0 flex-col gap-1"
                    >
                      {options.map((option, index) => {
                        const selected = multipleAnswers
                          ? selectedOptions.includes(index)
                          : answer === option;
                        return (
                          <button
                            key={`${index}:${option}`}
                            type="button"
                            data-menu-row
                            aria-pressed={selected}
                            disabled={blocked}
                            onClick={() => {
                              if (multipleAnswers) {
                                setSelectedOptions((current) => selected
                                  ? current.filter((value) => value !== index)
                                  : [...current, index]);
                              } else {
                                setAnswer(option);
                              }
                            }}
                            className="relative z-10 flex min-h-8 items-center gap-2 rounded-control px-1.5 text-left transition-colors duration-100 disabled:pointer-events-none disabled:opacity-50"
                          >
                            <span className={cn(
                              'grid size-4 shrink-0 place-items-center transition-colors duration-150',
                              multipleAnswers ? 'rounded-chip' : 'rounded-full',
                              selected
                                ? 'bg-ink text-canvas'
                                : 'text-transparent shadow-[inset_0_0_0_1.5px_var(--line-strong)]',
                            )}>
                              {multipleAnswers ? (
                                <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                  <path d="M20 6L9 17l-5-5" />
                                </svg>
                              ) : (
                                <span className={cn('size-1.5 rounded-full bg-canvas transition-transform duration-150', selected ? 'scale-100' : 'scale-0')} />
                              )}
                            </span>
                            <span className={cn('min-w-0 break-words text-[13px] leading-5', selected ? 'text-ink' : 'text-ink-2')}>
                              {option}
                            </span>
                          </button>
                        );
                      })}
                      <label
                        data-menu-row
                        htmlFor={answerInputId}
                        className="relative z-10 flex min-h-8 items-center rounded-control px-1.5 py-1 transition-colors duration-100"
                      >
                        <span className="sr-only">
                          {multipleAnswers ? '补充说明（可选）' : '也可以补充说明'}
                        </span>
                        <textarea
                          id={answerInputId}
                          aria-label={multipleAnswers ? '补充说明（可选）' : '也可以补充说明'}
                          value={answer}
                          disabled={blocked}
                          onChange={(event) => setAnswer(event.currentTarget.value)}
                          placeholder={multipleAnswers ? '补充其他要求…' : '也可以补充说明…'}
                          rows={Math.min(3, Math.max(1, answer.split('\n').length))}
                          className="max-h-20 min-h-6 min-w-0 flex-1 resize-none overflow-y-auto bg-transparent pl-1.5 py-1 text-[13px] leading-5 text-ink outline-none placeholder:text-ink-3"
                        />
                      </label>
                    </GlideMenu>
                  </>
                ) : null}
                {options.length === 0 ? (
                  <>
                    <label htmlFor={answerInputId} className="text-meta text-ink-3">回答问题</label>
                    <textarea
                      id={answerInputId}
                      value={answer}
                      disabled={blocked}
                      onChange={(event) => setAnswer(event.currentTarget.value)}
                      placeholder="写下你的回答"
                      rows={2}
                      className="w-full resize-y rounded-control border border-line bg-field px-3 py-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    />
                  </>
                ) : null}
              </>
            ) : null}
          </>
        ) : null}
        {!isQuestion && requiresRevalidation ? (
          <p role="note" className="rounded-control bg-orange/5 px-3 py-2 text-ui text-ink-2">
            原审批无法与当前调用逐项核对，请先重新检查下方预览，再决定是否批准。
          </p>
        ) : null}
        {/* 批准之前作者要看得见“这一笔改哪里、绑的是哪一版”。 */}
        {!isQuestion && (path || boundVersion) ? (
          <dl className="grid min-w-0 gap-x-2 gap-y-1 border-t border-line pt-2 text-ui sm:grid-cols-[3.5rem_minmax(0,1fr)]">
            {path ? <>
              <dt className="text-ink-3">目标</dt>
              <dd className="min-w-0 break-all font-mono text-ink-2">{path}</dd>
            </> : null}
            {boundVersion ? <>
              <dt className="text-ink-3">版本</dt>
              <dd className="min-w-0 break-all font-mono text-ink-2">{boundVersion}</dd>
            </> : null}
          </dl>
        ) : null}
        {!isQuestion ? stringArgs.map(([key, value]) => (
          <ArgLine key={key} label={key} value={String(value)} />
        )) : null}
        {!isQuestion && restArgs.length > 0 ? (
          <span className="break-words text-ui text-ink-2">
            {restArgs.map(([key, value]) => `${key}: ${String(value)}`).join(' · ')}
          </span>
        ) : null}
        {!isQuestion && preview ? (
          <>
            <button
              type="button"
              onClick={() => setPreviewOpen((open) => !open)}
              aria-expanded={previewOpen}
              className="self-start text-meta font-medium text-accent-ink underline underline-offset-2"
            >
              {previewOpen ? '收起完整预览' : `展开完整预览（${preview.length} 字）`}
            </button>
            {previewOpen ? (
              <span data-testid="approval-preview" className="max-h-56 overflow-auto whitespace-pre-wrap rounded-control bg-field p-3 text-ui leading-5 text-ink-2">
                {preview}
              </span>
            ) : null}
          </>
        ) : null}
        {resolvedMessage ? <p role="status" className="text-green">{resolvedMessage}</p> : null}
        {error ? <p role="alert" className="text-red">{error}</p> : null}
      </div>

      {!resolvedMessage ? (
        <footer data-testid="approval-submit-footer" className="flex shrink-0 items-center justify-between gap-3 border-t border-line px-3 py-2.5">
          <div className="flex min-w-0 items-center gap-2 text-ui font-medium tabular-nums text-ink-3" aria-live="polite">
            <span
              data-testid="approval-step-counter"
              aria-label={`第 ${queueIndex} 项，共 ${queueTotal} 项`}
              className="inline-flex overflow-hidden"
            >
              <span className="approval-step-roll" aria-hidden="true">{queueIndex} / {queueTotal}</span>
            </span>
            {expiresAt ? (
              <>
                <span aria-hidden="true">·</span>
                <span data-testid="interaction-expires" className="truncate">{relativeFromNow(expiresAt)}</span>
                <span data-testid="interaction-expires-raw" className="sr-only">{expiresAt}</span>
              </>
            ) : null}
          </div>
          {isQuestion ? (
            <Button
              size="sm"
              variant="primary"
              disabled={blocked || !submissionAnswer}
              onClick={() => onAction(item, { answer: submissionAnswer })}
            >
              {busy ? '正在提交…' : '提交回答'}
            </Button>
          ) : (
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="quiet"
                disabled={blocked}
                onClick={() => onAction(item, { decision: 'reject' })}
              >
                拒绝
              </Button>
              <Button
                size="sm"
                variant="accent"
                disabled={blocked}
                onClick={() => onAction(item, { decision: 'approve' })}
              >
                {busy ? '正在提交…' : '批准'}
              </Button>
            </div>
          )}
        </footer>
      ) : null}
    </div>
  );
}

/** 作者带走的一串事实：只有定位用的 id、码与次数，不含模型原文。 */
export function turnDiagnostics(projectId: string, sessionId: string | null, turn: TurnView): string {
  return [
    `project=${projectId}`,
    `session=${sessionId ?? ''}`,
    `turn=${turn.turnId}`,
    `outcome=${turn.outcome}`,
    `code=${turn.errorCode ?? ''}`,
    `message=${turn.errorMessage ?? ''}`,
    `attempts=${turn.attemptCount}`,
  ].join('\n');
}

/**
 * 复制失败不许说"已复制"：这一串是作者拿去查问题的，静默失败等于给了一个假凭据。
 */
function CopyDiagnosticsButton({ projectId, sessionId, turn }: { projectId: string; sessionId: string | null; turn: TurnView }) {
  const [outcome, setOutcome] = useState<'idle' | 'copied' | 'refused'>('idle');
  return (
    <Button
      size="xs"
      variant="quiet"
      className="ml-1"
      onClick={() => {
        const text = turnDiagnostics(projectId, sessionId, turn);
        const clipboard = typeof navigator === 'undefined' ? undefined : navigator.clipboard;
        if (!clipboard?.writeText) {
          setOutcome('refused');
          return;
        }
        clipboard.writeText(text).then(
          () => setOutcome('copied'),
          () => setOutcome('refused'),
        );
      }}
    >
      {outcome === 'copied' ? '已复制' : outcome === 'refused' ? '复制失败，请手动记录' : '复制诊断信息'}
    </Button>
  );
}

/** `store.reconcile_operation` 唯一接受的三种工具；只读那一笔不需要判定，也不该给判定。 */
const RECONCILABLE_TOOLS = new Set(['write_file', 'apply_patch', 'write_chapter']);

/** 外部（MCP）操作的核对由**服务端证据**决定：按钮触发核对，不接受作者的判定。 */
function externalVerification(row: AgentOperationRow): { available: boolean; tool: string } {
  const binding = row.preview?.mcp_binding;
  if (!binding || binding.kind !== 'mcp') return { available: false, tool: '' };
  const tool = String(binding.verification?.remote_name ?? '');
  return { available: Boolean(tool), tool };
}

const OPERATION_STATUS: Record<string, string> = {
  planned: '计划中',
  running: '执行中',
  applied: '已落地',
  failed: '失败',
  outcome_unknown: '结果未知',
  reconciled: '已对账',
  stale: '已被取代',
};

/**
 * The way out of `unknown` is the server's ledger for that turn, not a resend.
 *
 * The read is on-click rather than on-mount: a column of unknown turns must not each
 * fire a request, and a verdict control that appeared by itself would read as if the
 * system had already concluded something. The verdict itself writes, so it is offered
 * only for the three tools the route accepts, on rows still sitting in
 * `outcome_unknown`, and the evidence (target hash, chapter revision) is recomputed
 * server-side — a verdict that does not hold comes back as a refusal and the ledger
 * stays as it was.
 */
function UnknownRecovery({
  projectId,
  sessionId,
  turn,
}: {
  projectId: string;
  sessionId: string;
  turn: TurnView;
}) {
  const [phase, setPhase] = useState<'idle' | 'loading' | 'ready' | 'failed'>('idle');
  const [operations, setOperations] = useState<AgentOperationRow[]>([]);
  const [readDetail, setReadDetail] = useState('');
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [verdict, setVerdict] = useState<string | null>(null);

  async function open() {
    setPhase('loading');
    const result = await fetchTurnOperations(projectId, sessionId, turn.turnId);
    if (result.kind === 'ok') {
      setOperations(result.operations);
      setPhase('ready');
      return;
    }
    setReadDetail(result.kind === 'not-found' ? '这一回合已经不在了' : result.kind === 'unauthorized' ? '未授权' : result.detail);
    setPhase('failed');
  }

  async function verifyExternally(row: AgentOperationRow) {
    setPendingId(row.operation_id);
    // `decision: null` = 请服务端用批准的只读工具去核对；证据不足会作为 refusal 回来。
    const result = await reconcileOperation(projectId, {
      sessionId,
      turnId: turn.turnId,
      operationId: row.operation_id,
      decision: null,
    });
    setPendingId(null);
    if (result.kind === 'ok') {
      setOperations((prev) =>
        prev.map((item) => (item.operation_id === row.operation_id ? result.operation : item)),
      );
      const applied = result.operation.status === 'reconciled'
        && (result.operation.result as { reconciled_as?: string } | undefined)?.reconciled_as === 'applied';
      setVerdict(
        `已按服务端证据对账：${applied ? '已经落地' : '没有落地'}。这条结论来自只读核对工具，不是点击本身。`,
      );
      return;
    }
    if (result.kind === 'refused') {
      setVerdict(`未核对：${result.detail}。这一笔仍是结果未知。`);
      return;
    }
    setVerdict(
      `未核对：${
        result.kind === 'not-found' ? '这一笔记录已经不在了' : result.kind === 'unauthorized' ? '未授权' : result.detail
      }。这一笔仍是结果未知。`,
    );
  }

  async function decide(row: AgentOperationRow, decision: ReconcileDecision) {
    setPendingId(row.operation_id);
    const result = await reconcileOperation(projectId, {
      sessionId,
      turnId: turn.turnId,
      operationId: row.operation_id,
      decision,
    });
    setPendingId(null);
    if (result.kind === 'ok') {
      setOperations((prev) =>
        prev.map((item) => (item.operation_id === row.operation_id ? result.operation : item)),
      );
      setVerdict(`已对账为${decision === 'applied' ? '已经落地' : '没有落地'}（服务端已核对目标证据）`);
      return;
    }
    if (result.kind === 'refused') {
      setVerdict(`未对账：服务端核对目标后证不上这个判定（${result.detail}）。这一笔仍是结果未知。`);
      return;
    }
    setVerdict(
      `未对账：${
        result.kind === 'not-found' ? '这一笔记录已经不在了' : result.kind === 'unauthorized' ? '未授权' : result.detail
      }。不能确定账本有没有动，请重新读一次落盘记录。`,
    );
  }

  return (
    <div className="flex flex-col gap-1 rounded-control bg-orange-tint px-2 py-1.5 text-ui text-ink">
      <p role="status">
        服务端没有确认这一版是否落地。重试可能造成第二次写入，所以这里不提供重试；
        先看这一笔登记了什么，再由作者判定它有没有落地。
        <CopyDiagnosticsButton projectId={projectId} sessionId={sessionId} turn={turn} />
      </p>

      {phase === 'idle' || phase === 'loading' ? (
        <Button size="xs" variant="quiet" className="self-start" disabled={phase === 'loading'} onClick={() => void open()}>
          {phase === 'loading' ? '读取落盘记录…' : '查这一笔的落盘记录'}
        </Button>
      ) : null}

      {phase === 'failed' ? (
        <p data-testid="operation-read-failed" className="text-red">
          读取落盘记录失败：{readDetail}
          <Button size="xs" variant="quiet" className="ml-1" onClick={() => void open()}>
            再读一次
          </Button>
        </p>
      ) : null}

      {phase === 'ready' ? (
        <ul className="flex flex-col gap-1" data-testid="operation-list">
          {operations.length === 0 ? (
            <li className="text-ink-2">这一回合没有登记任何落盘操作，因此也没有可判定的写入。</li>
          ) : null}
          {operations.map((row) => (
            <li key={row.operation_id} className="flex flex-col gap-1">
              <span className="font-mono">{row.tool_name}</span>
              {row.preview?.target ? <span className="break-all">{row.preview.target}</span> : null}
              {row.preview?.summary ? <span className="text-ink-2">{row.preview.summary}</span> : null}
              <span>
                {OPERATION_STATUS[row.status] ?? row.status}
                {row.preview?.mcp_binding?.kind === 'mcp' && row.status === 'outcome_unknown' ? (
                  externalVerification(row).available ? (
                    <Button
                      size="xs"
                      variant="quiet"
                      className="ml-1"
                      disabled={pendingId !== null}
                      onClick={() => void verifyExternally(row)}
                    >
                      核对服务端证据
                    </Button>
                  ) : (
                    <span className="ml-1 text-ink-3">
                      外部操作：项目未配置核对证据，这一笔保持结果未知
                    </span>
                  )
                ) : null}
                {RECONCILABLE_TOOLS.has(row.tool_name) && row.status === 'outcome_unknown' ? (
                  <span className="ml-1 inline-flex gap-1">
                    <Button
                      size="xs"
                      variant="quiet"
                      disabled={pendingId !== null}
                      onClick={() => void decide(row, 'applied')}
                    >
                      已经落地
                    </Button>
                    <Button
                      size="xs"
                      variant="quiet"
                      disabled={pendingId !== null}
                      onClick={() => void decide(row, 'not_applied')}
                    >
                      没有落地
                    </Button>
                  </span>
                ) : null}
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      {verdict ? (
        <p data-testid="reconcile-result" className="text-ink-2">
          {verdict}
        </p>
      ) : null}
    </div>
  );
}

/** 回复正文的排版面：15px、1.75 行距（`text-body`）、行长由 `--answer-max` 收（实测在浏览器门里量）。 */
const ANSWER_CLASS = cn(
  'answer-body max-w-[var(--answer-max)] px-1 py-1 text-body break-words',
  '[&_h1]:text-display [&_h2]:text-title [&_h3]:text-body [&_h1]:font-semibold [&_h2]:font-semibold [&_h3]:font-semibold [&_h1]:mt-2 [&_h1]:mb-1 [&_h2]:mt-2 [&_h2]:mb-1 [&_h3]:mt-2 [&_h3]:mb-1',
  '[&_p]:my-1 [&_ul]:my-1 [&_ol]:my-1 [&_ul]:list-disc [&_ol]:list-decimal [&_ul]:pl-5 [&_ol]:pl-5',
  '[&_code]:font-mono [&_code]:text-ui [&_pre]:my-1 [&_pre]:overflow-x-auto [&_blockquote]:border-l-2 [&_blockquote]:pl-2 [&_a]:underline',
);

/**
 * The assistant's own words, typeset instead of dumped.
 *
 * The renderer is the document preview's: marked → an inert <template> → the project's
 * link/asset policy → DOMPurify, so a model answer cannot smuggle a script or a live
 * `javascript:` link into the reading column, and a `storyide:` link stays inert the same
 * way it does in a document. A chat answer is anchored to no file, so relative targets
 * resolve against nothing and get blocked — that is the safe direction for a mistake.
 * If the pipeline itself throws, the author's text still has to reach the screen: the
 * fallback is the plain string, never an error box and never the HTML source.
 */
function AnswerBody({
  projectId,
  text,
  streaming = false,
}: {
  projectId: string;
  text: string;
  streaming?: boolean;
}) {
  const html = useMemo(() => {
    try {
      return renderPreview(text, { currentPath: '', projectId });
    } catch {
      return null;
    }
  }, [text, projectId]);
  const cursor = streaming ? (
    <span
      aria-hidden="true"
      data-testid="answer-streaming-cursor"
      className="ml-1 inline-block h-3 w-0.5 translate-y-0.5 rounded-full bg-ink"
    />
  ) : null;

  if (html === null) {
    return (
      <p data-testid="answer-body" className={cn(ANSWER_CLASS, 'whitespace-pre-wrap')}>
        {text}{cursor}
      </p>
    );
  }
  return (
    <div data-testid="answer-body" className={ANSWER_CLASS}>
      <span dangerouslySetInnerHTML={{ __html: html }} />
      {cursor}
    </div>
  );
}

interface AnswerFollowUp {
  label: string;
  prompt: string;
}

const ANSWER_FOLLOW_UP_LIMIT = 2;
const GENERIC_FOLLOW_UP_TOPICS = new Set(['总结', '结论', '小结', '概述', '整体', '如下', '其他']);

function cleanFollowUpTopic(value: string): string {
  return value
    .replace(/^\s*(?:[-*+]\s+|\d+[.)、]\s*)/u, '')
    .replace(/^#{1,6}\s*/u, '')
    .replace(/\*\*|__|~~|`/gu, '')
    .replace(/^[一二三四五六七八九十0-9]+、\s*/u, '')
    .replace(/\s+/gu, ' ')
    .replace(/[。！？!?；;，,：:]+$/u, '')
    .trim()
    .slice(0, 48);
}

function followUpTerms(value: string): Set<string> {
  const terms = new Set<string>();
  const chunks = value.toLocaleLowerCase().match(/[\u3400-\u9fff]{2,}|[a-z0-9][a-z0-9._/-]*/giu) ?? [];
  for (const chunk of chunks) {
    if (/^[\u3400-\u9fff]+$/u.test(chunk)) {
      for (let index = 0; index < chunk.length - 1; index += 1) {
        terms.add(chunk.slice(index, index + 2));
      }
    } else {
      terms.add(chunk);
    }
  }
  return terms;
}

/**
 * Build suggestions from this turn's own prompt and answer. We use answer
 * headings, labeled bullets, quoted phrases, and code terms as topic candidates;
 * a suggestion is omitted when the answer provides no concrete topic to follow.
 */
function answerFollowUps(prompt: string, answer: string): AnswerFollowUp[] {
  const candidates: string[] = [];
  const boundedAnswer = answer.slice(0, 80_000);
  const headings = boundedAnswer.matchAll(/^#{1,6}\s+(.+?)\s*#*\s*$/gmu);
  for (const match of headings) candidates.push(match[1]);

  const labeledBullets = boundedAnswer.matchAll(/^\s*(?:[-*+]\s+|\d+[.)、]\s+)\*\*([^*\n]{2,48})\*\*/gmu);
  for (const match of labeledBullets) candidates.push(match[1]);

  const quotedPhrases = boundedAnswer.matchAll(/[“「『]([^”」』\n]{2,32})[”」』]/gu);
  for (const match of quotedPhrases) candidates.push(match[1]);

  const codeTerms = boundedAnswer.matchAll(/`([^`\n]{2,32})`/gu);
  for (const match of codeTerms) candidates.push(match[1]);

  const seen = new Set<string>();
  const topics = candidates.flatMap((candidate) => {
    const topic = cleanFollowUpTopic(candidate);
    if (
      topic.length < 2 || GENERIC_FOLLOW_UP_TOPICS.has(topic) || seen.has(topic.toLocaleLowerCase())
    ) return [];
    seen.add(topic.toLocaleLowerCase());
    return [topic];
  }).slice(0, 40);

  const promptTerms = followUpTerms(prompt.slice(0, 4_000));
  return topics
    .map((topic, order) => {
      const topicTerms = followUpTerms(topic);
      let relevance = 0;
      for (const term of topicTerms) {
        if (promptTerms.has(term)) relevance += term.length > 2 ? 2 : 1;
      }
      return { topic, order, relevance };
    })
    .sort((left, right) => right.relevance - left.relevance || left.order - right.order)
    .slice(0, ANSWER_FOLLOW_UP_LIMIT)
    .map(({ topic }) => ({
      label: `展开「${topic}」`,
      prompt: `请结合本轮对话，进一步展开「${topic}」，并说明它与我刚才问题的关系。`,
    }));
}

function AnswerFooter({
  prompt,
  text,
  projectId,
  sessionId,
  turnId,
  attemptId,
  initialFeedback,
  sources,
  canFollowUp,
  canRegenerate,
  onRegenerate,
}: {
  prompt: string;
  text: string;
  projectId: string;
  sessionId: string;
  turnId: string;
  attemptId: string | null;
  initialFeedback: AgentAnswerFeedbackRating;
  sources: SearchSource[];
  canFollowUp: boolean;
  canRegenerate: boolean;
  onRegenerate: () => Promise<'ok' | 'failed' | 'unauthorized' | 'not-found'>;
}) {
  const prefillComposer = useAgentStore((state) => state.prefillComposer);
  const sourceListId = useId();
  const followUps = useMemo(() => answerFollowUps(prompt, text), [prompt, text]);
  const [copyOutcome, setCopyOutcome] = useState<'idle' | 'copied' | 'failed'>('idle');
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [feedback, setFeedback] = useState<AgentAnswerFeedbackRating>(initialFeedback);
  const [savingFeedback, setSavingFeedback] = useState(false);
  const [feedbackNotice, setFeedbackNotice] = useState('');
  const [feedbackError, setFeedbackError] = useState('');
  const [regenerating, setRegenerating] = useState(false);
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    setFeedback(initialFeedback);
    setFeedbackNotice('');
    setFeedbackError('');
  }, [attemptId, initialFeedback]);

  async function copyAnswer() {
    const clipboard = typeof navigator === 'undefined' ? undefined : navigator.clipboard;
    if (!clipboard?.writeText) {
      setCopyOutcome('failed');
      return;
    }
    try {
      await clipboard.writeText(text);
      setCopyOutcome('copied');
    } catch {
      setCopyOutcome('failed');
    }
  }

  async function saveFeedback(rating: Exclude<AgentAnswerFeedbackRating, null>) {
    if (!attemptId || savingFeedback) return;
    const previous = feedback;
    const next = previous === rating ? null : rating;
    setFeedback(next);
    setFeedbackNotice('');
    setFeedbackError('');
    setSavingFeedback(true);
    try {
      const result = await saveAnswerFeedback(projectId, sessionId, turnId, attemptId, next);
      if (result.kind === 'ok') {
        setFeedback(result.rating);
        setFeedbackNotice(result.rating ? '反馈已记录' : '反馈已撤销');
        return;
      }
      setFeedback(previous);
      setFeedbackError(
        result.kind === 'not-found'
          ? '这条回答已不存在，请刷新后再试。'
          : result.kind === 'unauthorized'
            ? '登录状态已失效，请重新登录后再试。'
            : result.detail || '反馈没有保存，请重试。',
      );
    } catch (error) {
      setFeedback(previous);
      setFeedbackError(error instanceof Error ? `反馈没有保存：${error.message}` : '反馈没有保存，请重试。');
    } finally {
      setSavingFeedback(false);
    }
  }

  async function regenerateAnswer() {
    if (regenerating) return;
    setRegenerating(true);
    setActionError('');
    try {
      const result = await onRegenerate();
      if (result !== 'ok') {
        setActionError(
          result === 'not-found'
            ? '这条回答已不存在，请刷新后再试。'
            : result === 'unauthorized'
              ? '登录状态已失效，请重新登录后再试。'
              : useAgentStore.getState().detail || '重生成没有完成，请重试。',
        );
      }
    } catch (error) {
      setActionError(error instanceof Error ? `重生成失败：${error.message}` : '重生成没有完成，请重试。');
    } finally {
      setRegenerating(false);
    }
  }

  function addFollowUp(prompt: string) {
    const currentDraft = useAgentStore.getState().drafts[sessionId] ?? '';
    prefillComposer(currentDraft.trim() ? `${currentDraft}\n\n${prompt}` : prompt);
  }

  return (
    <div className="mt-2 flex flex-col gap-2 px-1" data-testid="answer-footer">
      <div className="flex min-h-7 items-center gap-2 text-meta text-ink-3">
        <Button
          size="xs"
          variant="quiet"
          className="size-7 px-0"
          aria-label={copyOutcome === 'copied' ? '回答已复制' : '复制回答'}
          title={copyOutcome === 'copied' ? '回答已复制' : '复制回答'}
          onClick={() => void copyAnswer()}
        >
          {copyOutcome === 'copied' ? (
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="m5 12 4 4L19 6" />
            </svg>
          ) : (
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <rect x="8" y="8" width="13" height="13" rx="2" />
              <path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3" />
            </svg>
          )}
        </Button>
        {canRegenerate ? (
          <Button
            size="xs"
            variant="quiet"
            className="size-7 px-0"
            aria-label="重新生成回答"
            title="重新生成回答"
            disabled={regenerating}
            onClick={() => void regenerateAnswer()}
          >
            <svg className={cn(regenerating && 'animate-spin')} width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M20 11a8.1 8.1 0 0 0-15.5-3.5L3 10" />
              <path d="M3 4v6h6" />
              <path d="M4 13a8.1 8.1 0 0 0 15.5 3.5L21 14" />
              <path d="M21 20v-6h-6" />
            </svg>
          </Button>
        ) : null}
        {canFollowUp && attemptId ? (
          <>
            <Button
              size="xs"
              variant="quiet"
              className={cn('size-7 px-0', feedback === 'up' && 'text-accent')}
              aria-label="喜欢这个回答"
              aria-pressed={feedback === 'up'}
              title="喜欢这个回答"
              disabled={savingFeedback}
              onClick={() => void saveFeedback('up')}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M7 10v11" />
                <path d="M14 5.5 13 10h5.8a2 2 0 0 1 2 2.3l-1.1 6.8a2 2 0 0 1-2 1.9H7V10l4.3-6a1.8 1.8 0 0 1 2.7 1.5Z" />
                <path d="M4 10H2v11h2" />
              </svg>
            </Button>
            <Button
              size="xs"
              variant="quiet"
              className={cn('size-7 px-0', feedback === 'down' && 'text-accent')}
              aria-label="不喜欢这个回答"
              aria-pressed={feedback === 'down'}
              title="不喜欢这个回答"
              disabled={savingFeedback}
              onClick={() => void saveFeedback('down')}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <g transform="rotate(180 12 12)">
                  <path d="M7 10v11" />
                  <path d="M14 5.5 13 10h5.8a2 2 0 0 1 2 2.3l-1.1 6.8a2 2 0 0 1-2 1.9H7V10l4.3-6a1.8 1.8 0 0 1 2.7 1.5Z" />
                  <path d="M4 10H2v11h2" />
                </g>
              </svg>
            </Button>
          </>
        ) : null}
        {feedbackNotice ? <span role="status">{feedbackNotice}</span> : null}
        {copyOutcome === 'failed' ? <span role="status">复制失败</span> : null}
        {copyOutcome === 'copied' ? <span role="status">已复制</span> : null}

        {sources.length > 0 ? (
          <button
            type="button"
            data-testid="answer-sources"
            className="ml-1 inline-flex min-h-7 items-center gap-2 rounded-full px-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            aria-expanded={sourcesOpen}
            aria-controls={sourceListId}
            aria-label={`${sources.length} 个回答来源`}
            onClick={() => setSourcesOpen((open) => !open)}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
              <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" />
            </svg>
            <span>{sources.length} 个来源</span>
            <svg className={cn('transition-transform', sourcesOpen && 'rotate-180')} width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="m6 9 6 6 6-6" />
            </svg>
          </button>
        ) : null}
      </div>

      {feedbackError || actionError ? (
        <p role="alert" className="text-meta text-red">{feedbackError || actionError}</p>
      ) : null}

      {sources.length > 0 ? (
        <ul
          id={sourceListId}
          hidden={!sourcesOpen}
          className="flex flex-col border-t border-line pt-1"
          aria-label="回答来源"
        >
          {sources.map((source, index) => (
            <li key={`${source.href ?? source.label}:${index}`}>
              {source.href ? (
                <a
                  href={source.href}
                  target="_blank"
                  rel="noreferrer"
                  className="flex min-h-8 items-center gap-2 rounded-control px-2 text-ui text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <span className="min-w-0 truncate">{source.label}</span>
                  {source.detail ? <span className="ml-auto shrink-0 text-meta text-ink-3">{source.detail}</span> : null}
                </a>
              ) : (
                <span className="flex min-h-8 items-center gap-2 rounded-control px-2 text-ui text-ink-2">
                  <span className="min-w-0 truncate">{source.label}</span>
                  {source.detail ? <span className="ml-auto shrink-0 text-meta text-ink-3">{source.detail}</span> : null}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : null}

      {canFollowUp && followUps.length > 0 ? (
        <div className="flex flex-col gap-1 pt-1" aria-label="继续追问">
          <span className="px-2 text-ui text-ink-3">继续追问</span>
          {followUps.map((followUp) => (
            <button
              key={followUp.label}
              type="button"
              className="flex min-h-9 items-center gap-2 rounded-control border-b border-line px-2 text-left text-ui text-ink transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              onClick={() => addFollowUp(followUp.prompt)}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--ink-3)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="m9 14-5 5 5 5" />
                <path d="M20 4v7a6 6 0 0 1-6 6H4" />
              </svg>
              <span>{followUp.label}</span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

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
    // 只读子任务：作者答不了这一笔（孩子跑完由服务端结算），所以这里不给输入框/批准按钮，
    // 只说明在等什么，并把作者能做的事指向对话里的「只读子任务」块（那里有取消）。
    return (
      <section
        role="region"
        aria-label={heading}
        className="approval-card-enter flex w-full max-w-80 flex-col gap-1 rounded-card bg-surface px-3 py-2 text-ui text-ink shadow-card"
        data-testid="child-wait-detail"
      >
        <p className="font-medium">{heading}</p>
        <p className="text-ink-3">{CHILD_WAIT_NOTE}</p>
      </section>
    );
  }

  return (
    <section
      key={activeKey}
      role="region"
      aria-label={heading}
      className="approval-card-enter flex max-h-[min(42vh,28rem)] min-h-0 w-full max-w-80 flex-col overflow-hidden rounded-card bg-surface text-ui text-ink shadow-card"
      data-testid="interaction-detail"
    >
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
      return '结果未确认（服务端没有确认这一版已落地）';
    default:
      return '排队中';
  }
}

function toneOf(outcome: TurnView['outcome']): string {
  if (outcome === 'failed' || outcome === 'expired') return 'text-red';
  if (outcome === 'unknown' || outcome === 'waiting') return 'text-orange';
  if (outcome === 'canceled') return 'text-ink-2';
  return 'text-ink-3';
}

export function streamLabel(status: string, sessionState: string): string {
  if (status === 'unauthorized') return '需要登录';
  if (status === 'failed') return '事件流读取失败';
  if (status === 'retry') return '事件流中断，正在续传';
  if (status === 'connecting') return '连接中';
  if (status === 'closed') return '';
  // 常规态的「已连接」只作屏幕阅读器与自动化测试的就绪信号，页眉里视觉隐藏；`browser-tests/` 里
  // 7 支 spec、16 处断言拿它当"可以开始操作"的等待条件（`agent-workspace`、`retry`、
  // `approval`、`artifacts`、`cancel`、`agent-tasks`、`approval-expiry`）。异常态（失败 / 重试 / 需要登录）照旧显示。
  return sessionState === 'running' ? '正在接收事件' : status === 'live' ? '已连接' : '';
}

function statusTone(status: string): string {
  if (status === 'failed' || status === 'unauthorized') return 'text-red';
  if (status === 'retry' || status === 'connecting') return 'text-orange';
  return 'text-green';
}
