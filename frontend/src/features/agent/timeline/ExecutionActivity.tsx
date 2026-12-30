import { useEffect, useId, useState } from 'react';
import type { AgentEventPayload, TurnView } from '../../../domain/agentStream';
import { executionCalls, thinkingText } from './eventProjection';
import { cn } from '../../../lib/utils';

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

export function taskStartAt(events: AgentEventPayload[], submittedAt: number | null): number | null {
  // For locally submitted turns, the visible duration is end-to-end wall time:
  // context preparation and retries remain part of the answer's elapsed time.
  return submittedAt ?? latestRunStart(events);
}

const TERMINAL_RUN_EVENTS = new Set([
  'run_finished', 'run_succeeded', 'run_failed', 'run_canceled', 'run_expired', 'run_unknown',
]);
const RUN_DURATION_BOUNDARY_EVENTS = new Set([...TERMINAL_RUN_EVENTS, 'run_waiting']);

export function completedTaskDurationMs(events: AgentEventPayload[], submittedAt: number): number | null {
  const terminal = [...events]
    .filter((event) => TERMINAL_RUN_EVENTS.has(event.type))
    .sort((left, right) => left.sequence - right.sequence)
    .at(-1);
  const completedAt = Date.parse(terminal?.created_at ?? '');
  const startedAt = taskStartAt(events, submittedAt);
  if (startedAt === null || !Number.isFinite(completedAt) || completedAt < startedAt) return null;
  return completedAt - startedAt;
}

export function completedRunDurationMs(events: AgentEventPayload[]): number | null {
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

export function processedDurationLabel(durationMs: number): string {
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

export function turnTokenUsageLabel(turn: TurnView): string | null {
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

/** Displays live running activity status with an animated pixel loader and elapsed timer. */
export function AgentActivity({ startedAt, label = '正在运行' }: { startedAt: number | null; label?: string }) {
  return (
    <section
      data-testid="agent-activity"
      className="flex w-fit max-w-[var(--answer-max)] items-center gap-2 rounded-full border border-line-soft bg-inset/80 px-3 py-1.5"
    >
      <AgentActivityLoader />
      <p role="status" aria-live="polite" className="flex min-w-0 items-center gap-1 text-ui font-medium text-ink-2">
        <span data-testid="agent-activity-label" className="agent-activity-shimmer truncate">{label}</span>
      </p>
      {startedAt !== null ? <AgentElapsedTime startedAt={startedAt} /> : null}
    </section>
  );
}

const THOUGHT_PARAGRAPH_STAGGER_LIMIT = 3;

export function eventSpanDurationMs(events: AgentEventPayload[]): number | null {
  let minTs = Infinity;
  let maxTs = -Infinity;
  let count = 0;
  for (const event of events) {
    const timestamp = Date.parse(event.created_at ?? '');
    if (!Number.isFinite(timestamp)) continue;
    if (timestamp < minTs) minTs = timestamp;
    if (timestamp > maxTs) maxTs = timestamp;
    count += 1;
  }
  if (count < 2 || maxTs < minTs) return null;
  return maxTs - minTs;
}

export function formatCompactDuration(durationMs: number | null): string | null {
  if (durationMs === null || !Number.isFinite(durationMs) || durationMs < 0) return null;
  const totalSeconds = Math.max(0, Math.round(durationMs / 1_000));
  if (totalSeconds < 60) return `${totalSeconds} 秒`;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return seconds === 0 ? `${minutes} 分钟` : `${minutes} 分 ${seconds} 秒`;
}

function thinkingDuration(durationMs: number | null): string {
  // 已结束的思考步骤不再显示「思考中…」，能算出耗时则附带耗时，否则只显示「思考过程」。
  const formatted = formatCompactDuration(durationMs);
  return formatted ? `思考过程 · ${formatted}` : '思考过程';
}

function thinkingLabel(
  running: boolean,
  outcome: TurnView['outcome'],
  durationEvents: AgentEventPayload[],
  stepEvents: AgentEventPayload[],
  answerStarted = false,
): string {
  if (outcome === 'waiting') return '等待输入';
  if (outcome === 'failed') return '遇到错误后已停止';
  if (outcome === 'canceled') return '已取消';
  if (outcome === 'expired') return '已过期';
  if (outcome === 'unknown') return '状态未知';
  if (running && !answerStarted) return '思考';
  const runDuration = completedRunDurationMs(durationEvents);
  const spanDuration = eventSpanDurationMs(stepEvents);
  const effectiveDuration = runDuration ?? (spanDuration !== null && spanDuration >= 1_000 ? spanDuration : null);
  return thinkingDuration(effectiveDuration);
}

/** Expandable execution/reasoning log section inside a turn row. */
export function ExecutionLog({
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
  const label = thinkingLabel(running, outcome, durationEvents, events, answerStarted);
  const [manualExpanded, setManualExpanded] = useState<boolean | null>(null);
  const open = manualExpanded ?? false;
  const panelId = `agent-thinking-${useId().replace(/:/g, '')}`;

  if (calls.length === 0 && !reasoning && !hasThinkingActivity && !running) return null;
  const expandable = Boolean(reasoning) || (running && calls.length === 0);
  return (
    <div
      data-testid="execution-log"
      className="w-full max-w-[var(--answer-max)] px-1 text-meta text-ink-2"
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
            display: open ? 'grid' : 'none',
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
                  className="absolute top-0 bottom-1 left-[3px] w-px origin-top bg-line"
                  style={{
                    transform: open ? 'scaleY(1)' : 'scaleY(0)',
                    transition: 'transform 500ms cubic-bezier(0.23, 1, 0.32, 1)',
                  }}
                />
              ) : null}
              <div className="flex flex-col gap-1 py-1">
                {reasoning ? (
                  <div className="flex flex-col gap-1" aria-label="模型思考过程">
                    {reasoning.split(/\n{2,}/).filter(Boolean).map((paragraph, index) => (
                      <p key={`reasoning:${index}`} className="rounded-control px-1.5 py-0.5 text-meta leading-relaxed whitespace-pre-wrap text-ink-2" style={{ animation: `fade-up 320ms cubic-bezier(0.23, 1, 0.32, 1) ${Math.min(index, THOUGHT_PARAGRAPH_STAGGER_LIMIT - 1) * 120}ms both` }}>
                        {paragraph}
                      </p>
                    ))}
                  </div>
                ) : null}
                {!reasoning && thoughtRunning ? (
                  <p aria-hidden="true" className="agent-activity-shimmer py-1 text-meta">思考</p>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

export function ThinkingMark({ running }: { running: boolean }) {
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
      className={running ? 'agent-activity-shimmer whitespace-nowrap text-ui font-medium' : 'whitespace-nowrap text-ui font-medium text-ink-2'}
      style={running ? undefined : { animation: 'fade-in 350ms ease-out both' }}
    >
      {label}
    </span>
  );
}

export function DisclosureChevron({ open }: { open: boolean }) {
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
