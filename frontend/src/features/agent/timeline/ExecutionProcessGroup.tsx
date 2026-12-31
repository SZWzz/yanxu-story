import { useId, useMemo, useState } from 'react';
import type { AgentChildRunView, AgentEventPayload, TurnView } from '../../../domain/agentStream';
import type { AppLinkTarget } from '../../../domain/appLinks';
import type { TurnTranscriptPart } from '../../../domain/turnTranscript';
import { executionCalls, thinkingText, toolChipSummary, type ExecutionCall } from './eventProjection';
import { resolveToolLabel } from './toolLabels';
import {
  completedRunDurationMs,
  DisclosureChevron,
  eventSpanDurationMs,
  formatCompactDuration,
  ThinkingMark,
} from './ExecutionActivity';
import { ToolCallRow } from './ToolCalls';
import type { ChildThread } from '../childThreads';

export type ProcessStep =
  | Extract<TurnTranscriptPart, { kind: 'thinking' }>
  | (Extract<TurnTranscriptPart, { kind: 'tools' }> & { calls: ExecutionCall[] });

const DELEGATIONS = new Set(['delegate_readonly_analysis', 'delegate_staged_task', 'continue_child_run']);

export type TranscriptRenderItem =
  | { kind: 'children'; key: string; threads: ChildThread[] }
  | { kind: 'answer'; key: string; part: Extract<TurnTranscriptPart, { kind: 'answer' }> }
  | { kind: 'thinking'; key: string; part: Extract<TurnTranscriptPart, { kind: 'thinking' }>; partIndex: number }
  | {
      kind: 'process';
      key: string;
      steps: ProcessStep[];
      callsCount: number;
      thinkingCount: number;
      closed: boolean;
      isLast: boolean;
    };

/**
 * 方案 A：在渲染层把正文之间连续的 `thinking` / `tools` 片段聚合为单个折叠组，
 * 不改动 `projectTurnTranscript` 的纯事件投影契约。
 * 仅有 1 段纯思考且 0 次工具调用时保持为简洁的 `thinking` 单行。
 */
export function groupTranscriptParts(parts: TurnTranscriptPart[], threads: ChildThread[] = []): TranscriptRenderItem[] {
  const remaining = new Set(threads);
  const steps = parts.map(part => part.kind === 'tools' ? { ...part, calls: executionCalls(part.events) } : part);
  const tools = steps.filter(step => step.kind === 'tools');
  const calls = tools.flatMap(step => step.calls);
  // Older histories can omit tool_call_id. Only coalesce an unambiguous, whole read-only batch.
  const legacyBatch = tools.length === 1 && calls.length === threads.length
    && calls.every(call => call.toolName === 'delegate_readonly_analysis' && call.status !== '失败')
    && threads.every(({ root }) => root.profile === 'readonly-analysis'
      && (!root.tool_call_id || calls.some(call => call.key === root.tool_call_id)));
  let delegated: ChildThread[] = [];
  const items: TranscriptRenderItem[] = [];
  let buffer: ProcessStep[] = [];
  let bufferStartIndex = 0;

  function flush(isLast: boolean) {
    if (!buffer.length && !delegated.length) return;
    const callsCount = buffer.reduce(
      (total, step) => step.kind === 'tools' ? total + step.calls.length : total,
      0,
    );
    const thinkingCount = buffer.filter((step) => step.kind === 'thinking').length;
    if (buffer.length === 1 && buffer[0].kind === 'thinking' && callsCount === 0) {
      items.push({ kind: 'thinking', key: buffer[0].key, part: buffer[0], partIndex: bufferStartIndex });
    } else if (buffer.length) {
      items.push({
        kind: 'process',
        key: `process:${buffer[0].key}`,
        steps: buffer,
        callsCount,
        thinkingCount,
        closed: buffer.every((step) => step.closed),
        isLast,
      });
    }
    buffer = [];
    if (delegated.length) {
      items.push({ kind: 'children', key: 'children:' + delegated[0].root.child_run_id, threads: delegated });
      delegated = [];
    }
  }

  for (let index = 0; index < steps.length; index += 1) {
    const part = steps[index];
    if (part.kind === 'answer') {
      flush(false);
      items.push({ kind: 'answer', key: part.key, part });
    } else {
      if (buffer.length === 0) bufferStartIndex = index;
      if (part.kind === 'thinking') {
        buffer.push(part);
        continue;
      }
      // A real child thread replaces its tool row. Failed or unmatched attempts stay inspectable.
      const visible = part.calls.filter(call => {
        if (call.status === '失败' || !DELEGATIONS.has(call.toolName)) return true;
        const matches = threads.filter(thread => remaining.has(thread)
          && (legacyBatch || thread.root.tool_call_id === call.key));
        for (const thread of matches) {
          remaining.delete(thread);
          delegated.push(thread);
        }
        return matches.length === 0 && !legacyBatch;
      });
      if (visible.length) buffer.push({ ...part, calls: visible });
    }
  }
  flush(true);
  if (remaining.size) {
    // Row-only recovery can lack the original tool events. Keep the entry next to the answer.
    const index = items.at(-1)?.kind === 'answer' ? items.length - 1 : items.length;
    items.splice(index, 0, { kind: 'children', key: 'children:unmatched', threads: [...remaining] });
  }
  return items;
}

function outcomeSuffixLabel(outcome: TurnView['outcome'], hasActiveChild = false): string | null {
  if (outcome === 'waiting') return hasActiveChild ? '协作助手执行中' : '等待输入';
  if (outcome === 'failed') return '已停止';
  if (outcome === 'canceled') return '已取消';
  if (outcome === 'expired') return '已过期';
  if (outcome === 'unknown') return '状态未知';
  return null;
}

function activeToolLabel(call: ExecutionCall): string {
  const summary = toolChipSummary(call);
  if (summary.mono && summary.detail) return `${summary.label} ${summary.detail}`;
  return resolveToolLabel(call.toolName).detail;
}

function processSummaryLabel({
  steps,
  allCalls,
  callsCount,
  thinkingCount,
  running,
  outcome,
  isLast,
  durationMs,
  fromRunDuration,
  hasActiveChild,
}: {
  steps: ProcessStep[];
  allCalls: ExecutionCall[];
  callsCount: number;
  thinkingCount: number;
  running: boolean;
  outcome: TurnView['outcome'];
  isLast: boolean;
  durationMs: number | null;
  fromRunDuration: boolean;
  hasActiveChild: boolean;
}): string {
  if (running) {
    const activeCall = [...allCalls].reverse().find(
      (call) => call.status === '执行中' || call.status === '等待确认',
    );
    if (activeCall) {
      if (activeCall.status === '等待确认') {
        return `等待确认 · 已使用 ${callsCount} 次工具`;
      }
      return `正在执行 · ${activeToolLabel(activeCall)} · 已使用 ${callsCount} 次工具`;
    }
    const lastStep = steps.at(-1);
    if (lastStep?.kind === 'thinking') {
      return callsCount > 0 ? `正在思考 · 已使用 ${callsCount} 次工具` : `正在思考 · ${thinkingCount} 步`;
    }
    return callsCount > 0 ? `正在执行 · 已使用 ${callsCount} 次工具` : '正在思考';
  }

  const parts: string[] = [
    callsCount > 0 ? `执行过程 · ${callsCount} 次工具操作` : `思考过程 · ${thinkingCount} 步`,
  ];
  const canShowDuration = durationMs !== null && (fromRunDuration || durationMs >= 1_000);
  const durationText = canShowDuration ? formatCompactDuration(durationMs) : null;
  if (durationText) parts.push(durationText);
  const suffix = isLast ? outcomeSuffixLabel(outcome, hasActiveChild) : null;
  if (suffix) parts.push(suffix);
  return parts.join(' · ');
}

function thinkingStepLabel(events: AgentEventPayload[], stepRunning: boolean): string {
  if (stepRunning) return '思考';
  const spanMs = eventSpanDurationMs(events);
  const formatted = spanMs !== null && spanMs >= 1_000 ? formatCompactDuration(spanMs) : null;
  return formatted ? `思考 · ${formatted}` : '思考';
}

/**
 * 连续的思考与工具调用聚合为单个可折叠「执行过程」时间线组。
 * 默认折叠（运行与结束态均克制防跳动）；用户手动展开后在流更新和结束后保持展开。
 */
export function ExecutionProcessGroup({
  steps,
  callsCount,
  thinkingCount,
  durationEvents,
  running,
  outcome,
  isLast,
  childRuns,
  onOpenVersion,
  onOpenNarrativeTarget,
  onOpenAppLink,
}: {
  steps: ProcessStep[];
  callsCount: number;
  thinkingCount: number;
  durationEvents?: AgentEventPayload[];
  running: boolean;
  outcome: TurnView['outcome'];
  isLast: boolean;
  childRuns: AgentChildRunView[];
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint', proposalsView?: 'proposals' | 'workflows', proposalId?: string | null) => void;
  onOpenNarrativeTarget?: (target: 'threads' | 'book-blueprint') => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
}) {
  const stepViews = useMemo(() => steps.map((step) => ({
    step,
    reasoning: step.kind === 'thinking' ? thinkingText(step.events) : '',
    calls: step.kind === 'tools' ? step.calls : [],
  })), [steps]);

  const allCalls = useMemo(
    () => stepViews.flatMap((view) => view.calls),
    [stepViews],
  );

  const { durationMs, fromRunDuration } = useMemo(() => {
    const groupEvents = steps.flatMap((step) => step.events);
    if (durationEvents) {
      const turnDuration = completedRunDurationMs(durationEvents);
      if (turnDuration !== null) return { durationMs: turnDuration, fromRunDuration: true };
    }
    const groupRunDuration = completedRunDurationMs(groupEvents);
    if (groupRunDuration !== null) return { durationMs: groupRunDuration, fromRunDuration: true };
    return { durationMs: eventSpanDurationMs(groupEvents), fromRunDuration: false };
  }, [durationEvents, steps]);

  const hasActiveChild = Boolean(
    childRuns?.some((child) => child.status === 'planned' || child.status === 'running'),
  );
  const visuallyRunning = running || (outcome === 'waiting' && hasActiveChild);

  const label = processSummaryLabel({
    steps,
    allCalls,
    callsCount,
    thinkingCount,
    running,
    outcome,
    isLast,
    durationMs,
    fromRunDuration,
    hasActiveChild,
  });

  const items = stepViews.map(({ step, reasoning, calls }): ProcessItem => {
    if (step.kind === 'tools') return { kind: 'tools', key: step.key, calls };
    const inProgress = running && !step.closed;
    return { kind: 'thinking', key: step.key, text: reasoning,
      label: thinkingStepLabel(step.events, inProgress), running: inProgress };
  });
  return (
    <ExecutionProcessList
      items={items} label={label} running={visuallyRunning}
      onOpenVersion={onOpenVersion} onOpenNarrativeTarget={onOpenNarrativeTarget} onOpenAppLink={onOpenAppLink}
    />
  );
}

export type ProcessItem =
  | { kind: 'thinking' | 'note'; key: string; text: string; label: string; running?: boolean }
  | { kind: 'tools'; key: string; calls: ExecutionCall[] };

/** Main turns and archived subagent replies share the same inline disclosure and tool rows. */
export function ExecutionProcessList({
  items, label, running, onOpenVersion, onOpenNarrativeTarget, onOpenAppLink,
}: Pick<React.ComponentProps<typeof ToolCallRow>,
  'onOpenVersion' | 'onOpenNarrativeTarget' | 'onOpenAppLink'> & {
    items: ProcessItem[]; label: string; running: boolean;
  }) {
  const [open, setOpen] = useState(false);
  const [openRows, setOpenRows] = useState<Set<string>>(() => new Set());
  const panelId = `agent-process-${useId().replace(/:/g, '')}`;

  function toggleRow(key: string) {
    setOpenRows((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  return (
    <section
      data-testid="execution-process-group"
      aria-label="执行过程"
      className="w-full max-w-[var(--answer-max)] px-1 text-meta text-ink-2"
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen(!open)}
        className="-mx-2 flex max-w-[calc(100%+1rem)] min-w-0 items-center gap-2 rounded-control px-1.5 py-1 text-left transition-colors duration-100 hover:bg-hover-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
      >
        <ThinkingMark running={running} />
        <span
          role={running ? 'status' : undefined}
          className={running
            ? 'agent-activity-shimmer min-w-0 truncate text-ui font-medium tabular-nums'
            : 'min-w-0 truncate text-ui font-medium text-ink-2 tabular-nums'}
        >
          {label}
        </span>
        <DisclosureChevron open={open} />
      </button>

      <div
        id={panelId}
        aria-hidden={!open}
        inert={!open}
        className="grid transition-[grid-template-rows,opacity] duration-300 motion-reduce:transition-none"
        style={{
          display: open ? 'grid' : 'none',
          gridTemplateRows: open ? '1fr' : '0fr',
          opacity: open ? 1 : 0,
          transitionTimingFunction: 'cubic-bezier(0.23, 1, 0.32, 1)',
        }}
      >
        <div className="min-h-0 overflow-hidden">
          <div className="mt-1 ml-[5px] flex flex-col gap-2 border-l border-line py-1 pl-3.5">
            {items.map((view, stepIndex) => {
              if (view.kind !== 'tools') {
                if (!view.text && !view.running) return null;
                return (
                  <div key={view.key} data-process-step={view.kind} className="min-w-0">
                    <div className="flex items-center gap-1 text-meta font-medium text-ink-3">
                      <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-ink-3/60" />
                      <span className={view.running ? 'agent-activity-shimmer' : undefined}>{view.label}</span>
                    </div>
                    {view.text ? (
                      <div className="mt-1 flex flex-col gap-1" aria-label={view.kind === 'thinking' ? '模型思考过程' : view.label}>
                        {view.text.split(/\n{2,}/).filter(Boolean).map((paragraph, pIndex) => (
                          <p
                            key={`${view.key}:p:${pIndex}`}
                            className="text-meta leading-relaxed whitespace-pre-wrap break-words text-ink-2"
                          >
                            {paragraph}
                          </p>
                        ))}
                      </div>
                    ) : null}
                  </div>
                );
              }
              if (view.calls.length === 0) return null;
              return (
                <ol key={view.key} data-process-step="tools" className="flex flex-col gap-1" aria-label="工具步骤">
                  {view.calls.map((call, callIndex) => (
                    <ToolCallRow
                      key={call.key}
                      call={call}
                      detailId={`${panelId}-step-${stepIndex}-${callIndex}`}
                      open={openRows.has(call.key)}
                      onToggle={toggleRow}
                      onOpenVersion={onOpenVersion}
                      onOpenNarrativeTarget={onOpenNarrativeTarget}
                      onOpenAppLink={onOpenAppLink}
                    />
                  ))}
                </ol>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
