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

export type ProcessStep = Extract<TurnTranscriptPart, { kind: 'thinking' | 'tools' }>;

export type TranscriptRenderItem =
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
export function groupTranscriptParts(parts: TurnTranscriptPart[]): TranscriptRenderItem[] {
  const items: TranscriptRenderItem[] = [];
  let buffer: ProcessStep[] = [];
  let bufferStartIndex = 0;

  function flush(isLast: boolean) {
    if (buffer.length === 0) return;
    const callsCount = buffer.reduce(
      (total, step) => step.kind === 'tools' ? total + executionCalls(step.events).length : total,
      0,
    );
    const thinkingCount = buffer.filter((step) => step.kind === 'thinking').length;
    if (buffer.length === 1 && buffer[0].kind === 'thinking' && callsCount === 0) {
      items.push({ kind: 'thinking', key: buffer[0].key, part: buffer[0], partIndex: bufferStartIndex });
    } else {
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
  }

  for (let index = 0; index < parts.length; index += 1) {
    const part = parts[index];
    if (part.kind === 'answer') {
      flush(false);
      items.push({ kind: 'answer', key: part.key, part });
    } else {
      if (buffer.length === 0) bufferStartIndex = index;
      buffer.push(part);
    }
  }
  flush(true);
  return items;
}

function outcomeSuffixLabel(outcome: TurnView['outcome'], hasActiveChild = false): string | null {
  if (outcome === 'waiting') return hasActiveChild ? '子代理执行中' : '等待输入';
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
        return `等待确认 · 已调用 ${callsCount} 次工具`;
      }
      return `正在执行 · ${activeToolLabel(activeCall)} · 已调用 ${callsCount} 次工具`;
    }
    const lastStep = steps.at(-1);
    if (lastStep?.kind === 'thinking') {
      return callsCount > 0 ? `正在思考 · 已调用 ${callsCount} 次工具` : `正在思考 · ${thinkingCount} 步`;
    }
    return callsCount > 0 ? `正在执行 · 已调用 ${callsCount} 次工具` : '正在思考';
  }

  const parts: string[] = [
    callsCount > 0 ? `执行过程 · ${callsCount} 次工具调用` : `思考过程 · ${thinkingCount} 步`,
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
  const [manualExpanded, setManualExpanded] = useState<boolean | null>(null);
  const [openRows, setOpenRows] = useState<Set<string>>(() => new Set());
  const open = manualExpanded ?? false;
  const panelId = `agent-process-${useId().replace(/:/g, '')}`;

  const stepViews = useMemo(() => steps.map((step) => ({
    step,
    reasoning: step.kind === 'thinking' ? thinkingText(step.events) : '',
    calls: step.kind === 'tools' ? executionCalls(step.events) : [],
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
        onClick={() => setManualExpanded((current) => !(current ?? open))}
        className="-mx-2 flex max-w-[calc(100%+1rem)] min-w-0 items-center gap-2 rounded-control px-1.5 py-1 text-left transition-colors duration-100 hover:bg-hover-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
      >
        <ThinkingMark running={visuallyRunning} />
        <span
          role={visuallyRunning ? 'status' : undefined}
          className={visuallyRunning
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
            {stepViews.map((view, stepIndex) => {
              const stepRunning = running && !view.step.closed;
              if (view.step.kind === 'thinking') {
                if (!view.reasoning && !stepRunning) return null;
                const nodeLabel = thinkingStepLabel(view.step.events, stepRunning);
                return (
                  <div key={view.step.key} data-process-step="thinking" className="min-w-0">
                    <div className="flex items-center gap-1 text-meta font-medium text-ink-3">
                      <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-ink-3/60" />
                      <span className={stepRunning ? 'agent-activity-shimmer' : undefined}>{nodeLabel}</span>
                    </div>
                    {view.reasoning ? (
                      <div className="mt-1 flex flex-col gap-1" aria-label="模型思考过程">
                        {view.reasoning.split(/\n{2,}/).filter(Boolean).map((paragraph, pIndex) => (
                          <p
                            key={`${view.step.key}:p:${pIndex}`}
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
                <ol key={view.step.key} data-process-step="tools" className="flex flex-col gap-1" aria-label="工具步骤">
                  {view.calls.map((call, callIndex) => (
                    <ToolCallRow
                      key={call.key}
                      call={call}
                      childRuns={childRuns}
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
