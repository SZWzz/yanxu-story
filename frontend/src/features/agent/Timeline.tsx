import { useEffect, useId, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { useAgentStore } from '../../state/agent';
import { streamStatus } from '../../domain/agentStream';
import type { TurnView } from '../../domain/agentStream';
import type { AgentAttemptUsage } from '../../domain/agentStream';
import type { AgentEventPayload } from '../../domain/agentStream';
import { renderPreview } from '../../domain/preview';
import { fetchTurnOperations, reconcileOperation } from '../../services/agent';
import type { AgentOperationRow, ReconcileDecision } from '../../services/agent';
import { ArtifactList } from './Artifacts';
import { CHILD_WAIT_NOTE, ChildRuns } from './ChildRuns';
import { ChapterReviewReport } from './ChapterReviewReport';
import { Button } from '../../components/ui/Button';
import { StatusPill } from '../../components/ui/StatusPill';
import { cn } from '../../lib/utils';

/**
 * The centre column's transcript (T14). One row per turn, in the order the author
 * sent them, and the *outcome* is whatever the durable events say — including the
 * ones that hurt: `provider_unavailable`, `canceled`, `unknown`. An empty answer is
 * never rendered as “the model said nothing”.
 */
export function Timeline({
  projectId,
  sessionId,
  diagnosticsOpen: controlledDiagnosticsOpen,
  onDiagnosticsOpenChange,
  hideDiagnosticsTrigger = false,
}: {
  projectId: string;
  sessionId: string | null;
  diagnosticsOpen?: boolean;
  onDiagnosticsOpenChange?: (open: boolean) => void;
  hideDiagnosticsTrigger?: boolean;
}) {
  const stream = useAgentStore((state) => (sessionId ? state.streams[sessionId] : undefined));
  const detail = useAgentStore((state) => state.detail);
  const sessions = useAgentStore((state) => state.sessions);
  const [localDiagnosticsOpen, setLocalDiagnosticsOpen] = useState(false);
  const diagnosticsOpen = controlledDiagnosticsOpen ?? localDiagnosticsOpen;
  const setDiagnosticsOpen = (open: boolean) => {
    if (controlledDiagnosticsOpen === undefined) setLocalDiagnosticsOpen(open);
    onDiagnosticsOpenChange?.(open);
  };
  const session = sessions.find((row) => row.id === sessionId) ?? null;

  if (!sessionId) {
    return (
      // flex-1 不是装饰：这一格不生长，输入区就会跟着浮上去（见 AgentWorkspace 的阅读列注释）。
      <p className="min-h-0 flex-1 text-ui text-ink-3">
        还没有打开任务。左侧选一个，或直接新建一个创作任务——正文、设定和回收区都不会被顺带改动。
      </p>
    );
  }
  if (!stream) {
    return <p className="min-h-0 flex-1 text-ui text-ink-3">读取任务记录…</p>;
  }

  const status = streamStatus(stream.projection);
  const statusText = streamLabel(stream.status, status);
  const turns = stream.projection.order.map((id) => stream.projection.turns[id]);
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

      <ol className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto pr-1" aria-label="任务记录">
        {turns.length === 0 ? (
          <li className="text-ui text-ink-3">
            这个任务还没有回合。下面输入这一章想要什么；提交后所有状态都来自服务端事件。
          </li>
        ) : (
          turns.map((turn) => (
            <TurnRow
              key={turn.turnId}
              projectId={projectId}
              sessionId={sessionId}
              turn={turn}
              events={eventsByTurn.get(turn.turnId) ?? []}
            />
          ))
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
    </div>
  );
}

function TurnRow({
  projectId,
  sessionId,
  turn,
  events,
}: {
  projectId: string;
  sessionId: string;
  turn: TurnView;
  events: AgentEventPayload[];
}) {
  const cancel = useAgentStore((state) => state.requestCancel);
  const retry = useAgentStore((state) => state.requestRetry);
  const resolve = useAgentStore((state) => state.requestInteraction);
  const [resolvingInteractionId, setResolvingInteractionId] = useState<string | null>(null);
  const [interactionErrors, setInteractionErrors] = useState<Record<string, string>>({});
  const [interactionResults, setInteractionResults] = useState<
    Record<string, { message: string; answer?: string }>
  >({});
  const [retryNeedsReview, setRetryNeedsReview] = useState(false);
  const inFlight = turn.outcome === 'running' || turn.outcome === 'waiting';
  const finished = !inFlight && turn.outcome !== 'none';
  const processedDurationMs = turn.assistantText && !inFlight ? completedRunDurationMs(events) : null;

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
    <li className="flex flex-col gap-1" data-turn={turn.turnId} data-outcome={turn.outcome}>
      {turn.prompt ? (
        <p className="max-w-[var(--answer-max)] self-end rounded-card bg-accent-tint px-4 py-3 text-body">
          {turn.prompt}
        </p>
      ) : null}

      {turn.assistantText ? (
        <>
          {processedDurationMs !== null ? (
            <p
              data-testid="processed-time"
              className="max-w-[var(--answer-max)] px-1 text-meta text-ink-3 tabular-nums"
            >
              {processedDurationLabel(processedDurationMs)}
            </p>
          ) : null}
          <AnswerBody projectId={projectId} text={turn.assistantText} />
        </>
      ) : null}

      {turn.outcome === 'running' ? (
        <AgentActivity
          turn={turn}
          events={events}
          onCancel={() => void cancel(projectId, sessionId, turn.turnId)}
        />
      ) : null}

      <ExecutionLog events={events} />

      {turn.outcome === 'waiting' ? (
        <InteractionDetail
          waiting={turn.waiting}
          onAction={resolveItem}
          resolvingInteractionId={resolvingInteractionId}
          interactionErrors={interactionErrors}
          interactionResults={interactionResults}
        />
      ) : null}

      {retryNeedsReview ? (
        <AppliedOperationReview projectId={projectId} sessionId={sessionId} turnId={turn.turnId} />
      ) : null}

      {turn.outcome !== 'running' ? (
        <p className={cn('flex flex-wrap items-center gap-2 text-ui', toneOf(turn.outcome))}>
          <span>{outcomeLabel(turn.outcome)}</span>
          {turn.errorCode ? <span className="font-mono">（{turn.errorCode}）</span> : null}
          {turn.errorMessage ? <span className="min-w-0 truncate">{turn.errorMessage}</span> : null}
          {turn.attemptCount > 1 ? <span>第 {turn.attemptCount} 次尝试</span> : null}

          <span className="ml-auto flex items-center gap-1">
            {finished && turn.outcome !== 'succeeded' && turn.outcome !== 'unknown' && !retryNeedsReview ? (
              <Button size="xs" variant="quiet" onClick={() => void requestRetry()}>
                重试
              </Button>
            ) : null}
          </span>
        </p>
      ) : null}

      <AttemptUsage turn={turn} />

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
}

interface ExecutionStep {
  sequence: number;
  label: string;
  createdAt: string | null;
}

const TOOL_EVENT_TYPES = new Set(['tool_requested', 'tool_finished', 'approval_required']);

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
    });
  }
  return [...calls.values()].sort((left, right) => left.sequence - right.sequence);
}

function executionTone(status: string): string {
  if (status === '执行中') return 'bg-accent-tint text-accent-ink';
  if (status === '等待确认') return 'bg-orange-tint text-orange';
  if (status === '失败') return 'bg-red-tint text-red';
  if (status === '已完成') return 'bg-green-tint text-green';
  return 'bg-hover-2 text-ink-2';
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

const TERMINAL_RUN_EVENTS = new Set([
  'run_finished', 'run_succeeded', 'run_failed', 'run_canceled', 'run_expired', 'run_unknown',
]);

function completedRunDurationMs(events: AgentEventPayload[]): number | null {
  let terminal: AgentEventPayload | null = null;
  for (const event of events) {
    if (TERMINAL_RUN_EVENTS.has(event.type) && (!terminal || event.sequence > terminal.sequence)) terminal = event;
  }
  if (!terminal) return null;

  const usage = terminal.payload?.usage;
  if (usage && typeof usage === 'object' && !Array.isArray(usage)) {
    const durationMs = (usage as Record<string, unknown>).duration_ms;
    if (typeof durationMs === 'number' && Number.isFinite(durationMs) && durationMs >= 0) return durationMs;
  }

  const completedAt = Date.parse(terminal.created_at ?? '');
  if (!Number.isFinite(completedAt)) return null;

  let latestStart: { sequence: number; timestamp: number } | null = null;
  for (const event of events) {
    if ((event.type !== 'run_started' && event.type !== 'run_retry') || event.sequence >= terminal.sequence) continue;
    if (terminal.run_id && event.run_id && terminal.run_id !== event.run_id) continue;
    const timestamp = Date.parse(event.created_at ?? '');
    if (!Number.isFinite(timestamp)) continue;
    if (!latestStart || event.sequence > latestStart.sequence) latestStart = { sequence: event.sequence, timestamp };
  }
  if (!latestStart) return null;
  const durationMs = completedAt - latestStart.timestamp;
  return durationMs >= 0 ? durationMs : null;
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

function AgentActivity({
  turn,
  events,
  onCancel,
}: {
  turn: TurnView;
  events: AgentEventPayload[];
  onCancel: () => void;
}) {
  const calls = executionCalls(events);
  const activeCalls = calls.filter((call) => call.status === '执行中');
  const activeToolName = activeCalls[activeCalls.length - 1]?.toolName;
  const visibleCalls = calls.slice(-3);
  const startedAt = latestRunStart(events);

  return (
    <section
      data-testid="agent-activity"
      className="flex max-w-[var(--answer-max)] items-start gap-3 rounded-card bg-inset px-3 py-2.5"
    >
      <span className="mt-1 flex size-5 shrink-0 items-center justify-center">
        <AgentActivityLoader />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2">
          <p role="status" aria-live="polite" className="text-ui font-medium text-ink-2">
            <span data-testid="agent-activity-label" className="agent-activity-shimmer">
              {activeToolName ? (
                <>
                  正在执行{' '}<span className="font-mono">{activeToolName}</span>
                </>
              ) : turn.assistantText ? '正在生成回复' : '正在执行'}
            </span>
          </p>
          {startedAt !== null ? <AgentElapsedTime startedAt={startedAt} /> : null}
        </div>
        {visibleCalls.length > 0 ? (
          <ul className="mt-2 flex flex-wrap gap-2" aria-label="最近的工具步骤">
            {visibleCalls.map((call) => (
              <li
                key={call.key}
                className={cn(
                  'inline-flex min-h-6 items-center gap-2 rounded-full px-2 text-meta',
                  executionTone(call.status),
                )}
              >
                <span className="font-mono">{call.toolName}</span>
                <span>{call.status}</span>
              </li>
            ))}
            {calls.length > visibleCalls.length ? (
              <li className="inline-flex min-h-6 items-center rounded-full bg-hover-2 px-2 text-meta text-ink-3">
                还有 {calls.length - visibleCalls.length} 步
              </li>
            ) : null}
          </ul>
        ) : null}
      </div>
      <Button size="xs" variant="quiet" className="shrink-0" onClick={onCancel}>
        取消
      </Button>
    </section>
  );
}

function DisclosureRow({
  title,
  summary,
  children,
  className,
  panelClassName,
  testId,
}: {
  title: ReactNode;
  summary?: ReactNode;
  children: ReactNode;
  className?: string;
  panelClassName?: string;
  testId?: string;
}) {
  const [open, setOpen] = useState(false);
  const panelId = `agent-disclosure-${useId().replace(/:/g, '')}`;
  return (
    <div data-testid={testId} className={cn('min-w-0', className)}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((current) => !current)}
        className="group flex min-h-7 w-full min-w-0 items-center gap-2 rounded-control px-2 text-left text-meta text-ink-2 transition-colors duration-150 hover:bg-hover-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
      >
        <span className="min-w-0 flex-1 truncate">{title}</span>
        {summary ? <span className="shrink-0">{summary}</span> : null}
        <svg
          width="13"
          height="13"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
          className={cn('shrink-0 transition-transform duration-200 motion-reduce:transition-none', open && 'rotate-180')}
        >
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      <div
        id={panelId}
        aria-hidden={!open}
        inert={!open}
        className="grid transition-[grid-template-rows,opacity] duration-200 ease-out motion-reduce:transition-none"
        style={{ gridTemplateRows: open ? '1fr' : '0fr', opacity: open ? 1 : 0 }}
      >
        <div className={cn('min-h-0 overflow-hidden', panelClassName)}>{children}</div>
      </div>
    </div>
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

function ExecutionLog({ events }: { events: AgentEventPayload[] }) {
  const calls = executionCalls(events);
  if (calls.length === 0) return null;
  return (
    <DisclosureRow
      testId="execution-log"
      title="执行记录"
      summary={<span className="font-mono tabular-nums">{calls.length} 次工具操作</span>}
      className="ml-2 rounded-control bg-inset px-1 py-1 text-meta text-ink-2"
      panelClassName="px-1 pb-1"
    >
      <ol className="mt-1 flex flex-col gap-1" aria-label="工具调用步骤">
        {calls.map((call, index) => (
          <li key={call.key}>
            <DisclosureRow
              testId="execution-call"
              title={(
                <span className="flex min-w-0 items-center gap-2">
                  <span className="shrink-0 text-ink-3 tabular-nums">{index + 1}.</span>
                  <span className="truncate font-mono">{call.toolName}</span>
                </span>
              )}
              summary={(
                <span className={cn('inline-flex min-h-5 items-center rounded-full px-2 font-medium', executionTone(call.status))}>
                  {call.status}
                </span>
              )}
              className="rounded-control"
              panelClassName="pb-1 pl-8 pr-2"
            >
              <ol className="flex flex-col gap-1 border-t border-line pt-1.5" aria-label={`${call.toolName} 状态记录`}>
                {call.steps.map((step) => {
                  const timeLabel = stepTimeLabel(step.createdAt);
                  return (
                    <li key={step.sequence} className="flex min-w-0 items-center justify-between gap-3">
                      <span className="min-w-0 text-ui text-ink-2">{step.label}</span>
                      {timeLabel ? (
                        <time dateTime={step.createdAt ?? undefined} className="shrink-0 font-mono text-meta text-ink-3 tabular-nums">
                          {timeLabel}
                        </time>
                      ) : null}
                    </li>
                  );
                })}
              </ol>
            </DisclosureRow>
          </li>
        ))}
      </ol>
    </DisclosureRow>
  );
}

const ATTEMPT_STATUS_LABEL: Record<string, string> = {
  queued: '排队中', running: '执行中', waiting_user: '等待确认', succeeded: '已完成',
  failed: '失败', canceled: '已取消', expired: '已过期', outcome_unknown: '结果未知',
  resolved: '已交接', reconciled: '已核对',
};

function usageDetail(usage: AgentAttemptUsage | null): string {
  if (!usage) return '用量未知';
  const requests = usage.requests === null ? '请求数未知' : `请求 ${usage.requests} 次`;
  const tokens = [usage.input_tokens, usage.output_tokens, usage.total_tokens].every((value) => value === null)
    ? 'token 数未知'
    : `输入 ${usage.input_tokens ?? '未知'} · 输出 ${usage.output_tokens ?? '未知'} · 合计 ${usage.total_tokens ?? '未知'} tokens`;
  const cost = usage.cost !== null && usage.price_version
    ? `费用 ${usage.cost}（价格版本 ${usage.price_version}）`
    : '费用未知';
  return [requests, tokens, cost].join(' · ');
}

function attemptTone(status: string): string {
  if (status === 'succeeded' || status === 'resolved' || status === 'reconciled') return 'bg-green-tint text-green';
  if (status === 'failed' || status === 'expired') return 'bg-red-tint text-red';
  if (status === 'waiting_user' || status === 'outcome_unknown' || status === 'unknown') return 'bg-orange-tint text-orange';
  if (status === 'running') return 'bg-accent-tint text-accent-ink';
  return 'bg-hover-2 text-ink-2';
}

function AttemptUsage({ turn }: { turn: TurnView }) {
  if (turn.attempts.length === 0) return null;
  const attemptNoById = new Map(turn.attempts.map((attempt) => [attempt.id, attempt.attempt_no]));
  const aggregate = turn.usage;
  const summary = aggregate
    ? `${aggregate.attempts} 次 · ${aggregate.state === 'complete' ? '用量完整' : aggregate.state === 'partial' ? '用量部分可知' : '累计用量未知'}`
    : `${turn.attempts.length} 次`;
  return (
    <DisclosureRow
      testId="attempt-usage"
      title="尝试与用量"
      summary={<span className="font-mono tabular-nums">· {summary}</span>}
      className="ml-2 rounded-control bg-inset px-1 py-1 text-meta text-ink-2"
      panelClassName="px-1 pb-1"
    >
      <ol className="mt-1 flex flex-col gap-1 border-t border-line pt-1" aria-label="模型请求尝试">
        {turn.attempts
          .slice()
          .sort((left, right) => left.attempt_no - right.attempt_no)
          .map((attempt) => {
            const parentNo = attempt.retry_of_attempt_id
              ? attemptNoById.get(attempt.retry_of_attempt_id)
              : undefined;
            const retrySource = attempt.retry_of_attempt_id
              ? ` · 重试自第 ${parentNo ?? '?'} 次`
              : '';
            return (
              <li key={attempt.id} data-attempt={attempt.id}>
                <DisclosureRow
                  title={`第 ${attempt.attempt_no} 次`}
                  summary={(
                    <span className="flex shrink-0 items-center gap-1.5">
                      <span aria-hidden="true"> · </span>
                      <span className={cn('inline-flex min-h-5 items-center rounded-full px-2 font-medium', attemptTone(attempt.status))}>
                        {ATTEMPT_STATUS_LABEL[attempt.status] ?? '状态未知'}
                      </span>
                      {retrySource ? <span className="text-ink-3">{retrySource}</span> : null}
                    </span>
                  )}
                  className="rounded-control"
                  panelClassName="pb-1 pl-8 pr-2"
                >
                  <p className="border-t border-line pt-1.5 text-meta text-ink-3">{usageDetail(attempt.usage)}</p>
                </DisclosureRow>
              </li>
            );
          })}
      </ol>
    </DisclosureRow>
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

function ApprovalItem({
  item,
  waitingKind,
  onAction,
  resolvingInteractionId,
  interactionErrors,
  interactionResults,
}: {
  item: Record<string, unknown>;
  waitingKind: string;
  onAction: (item: Record<string, unknown>, action: { decision?: 'approve' | 'reject'; answer?: string }) => void;
  resolvingInteractionId: string | null;
  interactionErrors: Record<string, string>;
  interactionResults: Record<string, { message: string; answer?: string }>;
}) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const [answer, setAnswer] = useState('');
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
  const preview = typeof item.preview === 'string' ? item.preview : null;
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
    <li
      aria-label={`${resolvedMessage ? '已处理' : isQuestion ? '待回答' : '待确认'}：${operationLabel}`}
      className="flex flex-col gap-2 rounded-card border border-line bg-surface p-3 shadow-hairline"
      data-testid="approval-item"
    >
      <header className="flex min-w-0 items-start justify-between gap-3 border-b border-line pb-2">
        <div className="min-w-0">
          <p className="text-meta font-medium text-ink-3">{isQuestion ? 'Agent 提问' : '需要作者决定'}</p>
          <p className="mt-1 break-all font-mono text-ui font-medium text-ink">{operationLabel}</p>
        </div>
        <StatusPill tone={resolvedMessage ? 'green' : isQuestion ? 'accent' : 'orange'} testId="approval-status">
          {resolvedMessage ? '已处理' : isQuestion ? '等你回答' : '待你确认'}
        </StatusPill>
      </header>
      {isQuestion ? (
        <>
          <p className="whitespace-pre-wrap text-ink-2">{question || 'Agent 需要你补充信息。'}</p>
          {resolvedResult?.answer !== undefined ? (
            <p className="whitespace-pre-wrap text-ink-2">你的回答：{resolvedResult.answer}</p>
          ) : null}
          {!resolvedMessage ? (
            <>
              {options.length > 0 ? (
                <select
                  aria-label="选择回答"
                  value={options.includes(answer) ? answer : ''}
                  disabled={blocked}
                  onChange={(event) => setAnswer(event.currentTarget.value)}
                  className="h-7 max-w-full rounded-control bg-field px-2 text-ui text-ink"
                >
                  <option value="">选择一个建议，或直接输入回答</option>
                  {options.map((option) => <option key={option} value={option}>{option}</option>)}
                </select>
              ) : null}
              <textarea
                aria-label="回答问题"
                value={answer}
                disabled={blocked}
                onChange={(event) => setAnswer(event.currentTarget.value)}
                placeholder="写下你的回答"
                rows={2}
                className="w-full resize-y rounded-control border border-line bg-field px-3 py-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
              <Button
                size="xs"
                variant="primary"
                disabled={blocked || !answer.trim()}
                onClick={() => onAction(item, { answer: answer.trim() })}
              >
                {busy ? '正在提交…' : '提交回答'}
              </Button>
            </>
          ) : null}
        </>
      ) : null}
      {/* 批准之前作者要看得见"这一笔改哪里、绑的是哪一版"：这两个值服务端本来就发下来了
          （`public_pending` 的 args/version/preview），之前前端只把字符串参数拼成一行。 */}
      {!isQuestion && (path || boundVersion) ? (
        <dl className="grid min-w-0 gap-1 rounded-control bg-inset px-3 py-2 text-ui sm:grid-cols-[4rem_minmax(0,1fr)]">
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
        <span className="break-words rounded-control bg-inset px-3 py-2 text-ui text-ink-2">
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
          {/* 收起时不渲染那一段，而不是渲染了再用 CSS 藏起来：
              作者批准前要看的是"这一笔改哪里"，整篇预览铺开只会把批准按钮顶出视野。 */}
          {previewOpen ? (
            <span data-testid="approval-preview" className="max-h-56 overflow-auto whitespace-pre-wrap rounded-control bg-inset p-3 text-ui leading-5 text-ink-2">
              {preview}
            </span>
          ) : null}
        </>
      ) : null}
      {!isQuestion && !resolvedMessage ? (
        <span className="flex items-center justify-end gap-2 border-t border-line pt-2">
          <Button
            size="xs"
            variant="quiet"
            disabled={blocked}
            onClick={() => onAction(item, { decision: 'reject' })}
          >
            拒绝
          </Button>
          <Button
            size="xs"
            variant="primary"
            disabled={blocked}
            onClick={() => onAction(item, { decision: 'approve' })}
          >
            {busy ? '正在提交…' : '批准'}
          </Button>
        </span>
      ) : null}
      {resolvedMessage ? <p role="status" className="text-green">{resolvedMessage}</p> : null}
      {error ? <p role="alert" className="text-red">{error}</p> : null}
    </li>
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
function AnswerBody({ projectId, text }: { projectId: string; text: string }) {
  const html = useMemo(() => {
    try {
      return renderPreview(text, { currentPath: '', projectId });
    } catch {
      return null;
    }
  }, [text, projectId]);

  if (html === null) {
    return (
      <p data-testid="answer-body" className={cn(ANSWER_CLASS, 'whitespace-pre-wrap')}>
        {text}
      </p>
    );
  }
  return (
    <div data-testid="answer-body" className={ANSWER_CLASS}>
      <span dangerouslySetInnerHTML={{ __html: html }} />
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
  if (kind === 'child_wait' || items.some((item) => item.kind === 'child_wait')) {
    return (
      <section data-testid="child-wait-detail" role="status" className="text-ui text-ink-3">
        <p>等待只读子任务</p>
        <p>{CHILD_WAIT_NOTE}</p>
      </section>
    );
  }
  const hasQuestion = items.some(
    (item) => item.kind === 'question' || item.tool_name === 'ask_user_question' || item.tool_name === 'ask_story_direction',
  );
  const hasApproval = items.some((item) => item.kind === 'approval');
  const heading = kind === 'question' || (hasQuestion && !hasApproval)
    ? '等待作者回答'
    : kind === 'mixed' || (hasQuestion && hasApproval)
      ? '等待作者处理'
      : '等待批准的操作';
  const pendingCount = items.filter((item) => {
    const key = String(item.interaction_id ?? item.tool_call_id ?? 'pending-item');
    return !interactionResults[key];
  }).length;
  const visibleHeading = pendingCount === 0 && items.length > 0 ? '已提交的操作' : heading;
  const countLabel = pendingCount === 0 ? `${items.length} 项已提交` : `${pendingCount} 项待处理`;

  return (
    <ul className="flex flex-col gap-1 rounded-control bg-inset px-2 py-1.5 text-ui" data-testid="interaction-detail">
      <li className="text-ink-3">
        {visibleHeading}{items.length ? `（${countLabel}）` : ''}
        {expiresAt ? (
          <>
            <span data-testid="interaction-expires">{` · ${relativeFromNow(expiresAt)}`}</span>
            <span data-testid="interaction-expires-raw" className="sr-only">
              {expiresAt}
            </span>
          </>
        ) : null}
      </li>
      {items.map((item, index) => (
        <ApprovalItem
          key={String(item.interaction_id ?? item.tool_call_id ?? index)}
          item={item}
          waitingKind={kind}
          onAction={onAction}
          resolvingInteractionId={resolvingInteractionId}
          interactionErrors={interactionErrors}
          interactionResults={interactionResults}
        />
      ))}
    </ul>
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
