import { useEffect, useId, useMemo, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { InlineNotice } from '../../components/ui/InlineNotice';
import type { AgentChildRunView } from '../../domain/agentStream';
import { cn } from '../../lib/utils';
import {
  cancelChildRun,
  fetchChildTranscript,
  readChildResult,
  type ChildTranscriptResponse,
  type ChildTranscriptStep,
} from '../../services/agent';
import { useAgentStore } from '../../state/agent';
import { useChildInspectorStore } from '../../state/childInspector';
import {
  childCompletionLabel,
  childRunErrorLabel,
  childRunIsActive,
  childRunStatusLabel,
  childStopReasonLabel,
  formatChildProgressActivity,
  isBlockedNeedsInput,
  isPartialWithFindings,
} from './ChildRuns';
import { resolveToolLabel } from './timeline/toolLabels';

type InspectorTab = 'trace' | 'result';

type GroupedTraceEntry =
  | { id: string; kind: 'task'; step: ChildTranscriptStep }
  | { id: string; kind: 'thinking'; step: ChildTranscriptStep; isLastThinking: boolean }
  | {
      id: string;
      kind: 'tool';
      callStep?: ChildTranscriptStep;
      resultStep?: ChildTranscriptStep;
    }
  | { id: string; kind: 'steering'; step: ChildTranscriptStep }
  | { id: string; kind: 'assistant'; step: ChildTranscriptStep }
  | { id: string; kind: 'other'; step: ChildTranscriptStep };

function groupTraceSteps(steps: ChildTranscriptStep[]): GroupedTraceEntry[] {
  const consumed = new Set<number>();
  const entries: GroupedTraceEntry[] = [];
  let lastThinkingPos = -1;
  for (let i = 0; i < steps.length; i += 1) {
    if (steps[i].kind === 'thinking') lastThinkingPos = i;
  }

  for (let i = 0; i < steps.length; i += 1) {
    if (consumed.has(i)) continue;
    const step = steps[i];

    if (step.kind === 'tool_call') {
      let matchIdx = -1;
      const callId = step.call_id?.trim();
      if (callId) {
        for (let j = i + 1; j < steps.length; j += 1) {
          if (!consumed.has(j) && steps[j].kind === 'tool_result' && steps[j].call_id?.trim() === callId) {
            matchIdx = j;
            break;
          }
        }
      }
      if (matchIdx < 0 && i + 1 < steps.length && !consumed.has(i + 1)) {
        const next = steps[i + 1];
        if (next.kind === 'tool_result' && (next.tool_name ?? '') === (step.tool_name ?? '')) {
          matchIdx = i + 1;
        }
      }
      if (matchIdx >= 0) {
        consumed.add(matchIdx);
        entries.push({
          id: `tool-${step.index}-${steps[matchIdx].index}`,
          kind: 'tool',
          callStep: step,
          resultStep: steps[matchIdx],
        });
      } else {
        entries.push({ id: `tool-${step.index}`, kind: 'tool', callStep: step });
      }
      continue;
    }

    if (step.kind === 'tool_result') {
      entries.push({ id: `tool-result-${step.index}`, kind: 'tool', resultStep: step });
      continue;
    }

    if (step.kind === 'thinking') {
      entries.push({
        id: `thinking-${step.index}`,
        kind: 'thinking',
        step,
        isLastThinking: i === lastThinkingPos,
      });
      continue;
    }

    if (step.kind === 'task') {
      entries.push({ id: `task-${step.index}`, kind: 'task', step });
      continue;
    }

    if (step.kind === 'steering') {
      entries.push({ id: `steering-${step.index}`, kind: 'steering', step });
      continue;
    }

    if (step.kind === 'assistant') {
      entries.push({ id: `assistant-${step.index}`, kind: 'assistant', step });
      continue;
    }

    entries.push({ id: `other-${step.index}-${step.kind}`, kind: 'other', step });
  }

  return entries;
}

function statusDotClass(child: AgentChildRunView): string {
  const active = childRunIsActive(child.status);
  if (child.status === 'succeeded') return 'bg-green';
  if (active || isPartialWithFindings(child) || isBlockedNeedsInput(child)) return 'bg-orange';
  if (child.status === 'cancelled') return 'bg-ink-3';
  return 'bg-red';
}

function childDisplayTitle(child: AgentChildRunView): string {
  return (
    child.role?.trim()
    || child.subagent_type?.trim()
    || (child.profile === 'staged-collaboration' ? '协作子代理' : '只读分析子代理')
  );
}

function childDisplayStatus(child: AgentChildRunView): string {
  if (isBlockedNeedsInput(child)) return '待澄清';
  if (isPartialWithFindings(child)) return '部分完成';
  return childRunStatusLabel(child.status);
}

function ThinkingTraceCard({
  step,
  defaultExpanded,
}: {
  step: ChildTranscriptStep;
  defaultExpanded: boolean;
}) {
  const isLong = step.summary.length > 300;
  const [expanded, setExpanded] = useState(!isLong || defaultExpanded);
  const bodyId = `child-think-${useId().replace(/:/g, '')}`;

  return (
    <div
      data-testid="child-trace-thinking"
      className="rounded-control border border-line-soft bg-inset px-3 py-2"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1 text-meta font-medium text-ink-2">
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.9"
            strokeLinecap="round"
            strokeLinejoin="round"
            className={cn('shrink-0', step.redacted ? 'text-ink-3' : 'text-accent-ink')}
            aria-hidden
          >
            <path d="M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6L12 3z" />
            <path d="M5 17l.7 1.8L7.5 19.5l-1.8.7L5 22l-.7-1.8-1.8-.7 1.8-.7L5 17z" />
          </svg>
          <span>{step.redacted ? '加密思考' : '推理思考'}</span>
        </span>
        {isLong ? (
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls={bodyId}
            onClick={() => setExpanded((v) => !v)}
            className="text-meta text-ink-3 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {expanded ? '收起' : '展开'}
          </button>
        ) : null}
      </div>
      <div
        id={bodyId}
        className={cn(
          'mt-1 whitespace-pre-wrap text-meta leading-relaxed text-ink-2',
          !expanded && isLong && 'line-clamp-3',
        )}
      >
        {step.summary || (step.redacted ? '模型未返回明文推理过程。' : '')}
      </div>
    </div>
  );
}

function ToolTraceCard({
  callStep,
  resultStep,
  parentActive,
}: {
  callStep?: ChildTranscriptStep;
  resultStep?: ChildTranscriptStep;
  parentActive: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const bodyId = `child-tool-${useId().replace(/:/g, '')}`;
  const toolName = (callStep?.tool_name ?? resultStep?.tool_name ?? '').trim();
  const label = toolName ? resolveToolLabel(toolName).detail : '工具调用';
  const isError = Boolean(resultStep?.is_error);
  const hasResult = Boolean(resultStep);
  const statusText = isError ? '异常' : hasResult ? '完成' : parentActive ? '执行中' : '已调用';
  const statusClass = isError
    ? 'bg-red-tint text-red'
    : hasResult
      ? 'bg-green-tint text-green'
      : 'bg-orange-tint text-orange';
  const preview = (resultStep?.summary || callStep?.summary || '').trim();
  const artifactRef = resultStep?.artifact_ref || callStep?.artifact_ref;

  return (
    <div
      data-testid="child-trace-tool"
      data-step-error={isError ? 'true' : undefined}
      className={cn(
        'overflow-hidden rounded-control border bg-surface',
        isError ? 'border-red' : 'border-line',
      )}
    >
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={bodyId}
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-meta transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <span className="min-w-0 flex-1 truncate font-medium text-ink">{label}</span>
        <span className={cn('shrink-0 rounded-chip px-1.5 py-0.5 text-meta font-medium', statusClass)}>
          {statusText}
        </span>
        <svg
          width="12"
          height="12"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden
          className={cn(
            'shrink-0 text-ink-3 transition-transform duration-200 motion-reduce:transition-none',
            expanded && 'rotate-180',
          )}
        >
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      {!expanded && preview ? (
        <p className="truncate border-t border-line-soft px-3 py-1 text-meta text-ink-3" title={preview}>
          {preview}
        </p>
      ) : null}
      {expanded ? (
        <div id={bodyId} className="space-y-2 border-t border-line-soft bg-inset px-3 py-2 text-meta">
          {callStep?.summary ? (
            <div>
              <p className="text-ink-3">调用参数</p>
              <pre className="mt-1 whitespace-pre-wrap break-all font-mono text-meta text-ink-2">
                {callStep.summary}
              </pre>
            </div>
          ) : null}
          {resultStep?.summary ? (
            <div>
              <p className={isError ? 'text-red' : 'text-ink-3'}>{isError ? '错误信息' : '返回结果'}</p>
              <p className={cn('mt-1 whitespace-pre-wrap break-words leading-relaxed', isError ? 'text-red' : 'text-ink-2')}>
                {resultStep.summary}
              </p>
            </div>
          ) : null}
          {artifactRef ? (
            <p className="inline-flex max-w-full items-center gap-1 rounded-chip bg-surface px-2 py-0.5 font-mono text-meta text-ink-3">
              <span className="truncate">{artifactRef}</span>
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function TaskTraceCard({
  step,
  defaultExpanded,
}: {
  step: ChildTranscriptStep;
  defaultExpanded: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const bodyId = `child-task-${useId().replace(/:/g, '')}`;

  return (
    <div className="rounded-control border border-line-soft bg-surface">
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={bodyId}
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-meta text-ink-2 transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <span className="font-medium text-ink">任务说明</span>
        <span className="text-ink-3">{expanded ? '收起' : '展开'}</span>
      </button>
      {expanded ? (
        <p id={bodyId} className="whitespace-pre-wrap border-t border-line-soft px-3 py-2 text-meta leading-relaxed text-ink-2">
          {step.summary}
        </p>
      ) : null}
    </div>
  );
}

export function ChildRunInspector({
  projectId,
  sessionId,
}: {
  projectId: string;
  sessionId: string;
}) {
  const selected = useChildInspectorStore((state) => state.selected);
  const openChild = useChildInspectorStore((state) => state.openChild);
  const closeChild = useChildInspectorStore((state) => state.closeChild);
  const turns = useAgentStore((state) => state.streams[sessionId]?.projection.turns);

  const [tab, setTab] = useState<InspectorTab>('trace');
  const [transcript, setTranscript] = useState<ChildTranscriptResponse | null>(null);
  const [transcriptLoading, setTranscriptLoading] = useState(false);
  const [transcriptError, setTranscriptError] = useState<string | null>(null);
  const [fullText, setFullText] = useState<string | null>(null);
  const [readingFull, setReadingFull] = useState(false);
  const [readingError, setReadingError] = useState<string | null>(null);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const fetchTicketRef = useRef(0);
  const lastTargetKeyRef = useRef<string | null>(null);

  const isCurrentTarget = Boolean(
    selected && selected.projectId === projectId && selected.sessionId === sessionId,
  );
  const turnId = isCurrentTarget ? selected!.turnId : '';
  const childRunId = isCurrentTarget ? selected!.childRunId : '';

  const siblings = useMemo(
    () => (turnId ? (turns?.[turnId]?.childRuns ?? []) : []),
    [turns, turnId],
  );
  const child = useMemo(
    () => siblings.find((item) => item.child_run_id === childRunId) ?? null,
    [siblings, childRunId],
  );

  const predecessorTarget = useMemo(() => {
    const prevId = child?.continued_from_child_run_id?.trim();
    if (!prevId || !turns) return null;
    for (const [candidateTurnId, turn] of Object.entries(turns)) {
      if ((turn.childRuns ?? []).some((item) => item.child_run_id === prevId)) {
        return { projectId, sessionId, turnId: candidateTurnId, childRunId: prevId };
      }
    }
    return null;
  }, [child?.continued_from_child_run_id, turns, projectId, sessionId]);

  const active = child ? childRunIsActive(child.status) : false;
  const charged = active && typeof child?.progress?.charged === 'number'
    ? child.progress.charged
    : (child?.budget?.charged ?? child?.budget_used ?? 0);
  const granted = active && typeof child?.progress?.granted === 'number'
    ? child.progress.granted
    : (child?.budget?.granted ?? undefined);
  const currentTool = child?.progress?.current_tool ?? '';

  useEffect(() => {
    if (!isCurrentTarget) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        closeChild();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isCurrentTarget, closeChild]);

  useEffect(() => {
    if (!isCurrentTarget || !childRunId || !turnId) return;
    const targetKey = `${projectId}:${sessionId}:${turnId}:${childRunId}`;
    const isNewTarget = lastTargetKeyRef.current !== targetKey;
    if (isNewTarget) {
      lastTargetKeyRef.current = targetKey;
      setTab('trace');
      setTranscript(null);
      setTranscriptError(null);
      setFullText(null);
      setReadingError(null);
      setCancelError(null);
    }
    if (!isNewTarget && !active) return;

    const ticket = ++fetchTicketRef.current;
    if (isNewTarget) setTranscriptLoading(true);
    void fetchChildTranscript(projectId, sessionId, turnId, childRunId).then((res) => {
      if (ticket !== fetchTicketRef.current) return;
      setTranscriptLoading(false);
      if ('kind' in res) {
        if (isNewTarget) setTranscriptError(res.detail || '读取执行过程失败。');
        return;
      }
      setTranscriptError(null);
      setTranscript(res);
    });
  }, [isCurrentTarget, projectId, sessionId, turnId, childRunId, active, charged, currentTool]);

  if (!isCurrentTarget) return null;

  if (!child) {
    return (
      <div
        role="complementary"
        aria-label="子代理详情与推理过程"
        data-testid="child-run-inspector"
        className="flex h-full flex-col bg-surface"
      >
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <h2 className="text-ui font-semibold text-ink">子代理详情</h2>
          <Button size="xs" variant="quiet" aria-label="收起子代理详情" onClick={closeChild}>
            收起
          </Button>
        </div>
        <div className="p-4 text-meta text-ink-3">
          未在当前会话中找到该子代理任务，可能正在同步或已被切换。
        </div>
      </div>
    );
  }

  const partial = isPartialWithFindings(child);
  const blocked = isBlockedNeedsInput(child);
  const dotClass = statusDotClass(child);
  const title = childDisplayTitle(child);
  const statusLabel = childDisplayStatus(child);
  const budgetSummary = granted !== undefined ? `${charged}/${granted} 步` : `${charged} 步`;
  const budgetPct = granted && granted > 0 ? Math.min(100, Math.round((charged / granted) * 100)) : 0;
  const budgetTooltip = child.budget
    ? `已用 ${charged} / 获批 ${granted ?? child.budget.granted} 次请求${
        child.budget.limited_by_cap ? `（申请 ${child.budget.requested}，按上限批准）` : ''
      }`
    : `已用 ${charged} ${child.budget_unit === 'model_requests' ? '次请求' : child.budget_unit}`;
  const activityText = active ? formatChildProgressActivity(child.progress) : '';
  const stopLabel = child.status === 'succeeded' ? '' : childStopReasonLabel(child.stop_reason);
  const truncated = Boolean(child.result?.truncated);
  const resultChars = Number(child.result?.result_chars ?? 0);

  const groupedEntries = groupTraceSteps(transcript?.steps ?? []);
  const thinkingCount = transcript?.thinking_count
    ?? (transcript?.steps ?? []).filter((s) => s.kind === 'thinking').length;
  const toolCallCount = transcript?.tool_call_count
    ?? (transcript?.steps ?? []).filter((s) => s.kind === 'tool_call').length;

  async function handleCancel() {
    setCancelBusy(true);
    setCancelError(null);
    const res = await cancelChildRun(projectId, sessionId, turnId, child!.child_run_id);
    setCancelBusy(false);
    if ('kind' in res) {
      setCancelError(res.detail || '取消失败。');
    }
  }

  async function handleReadFull() {
    if (fullText !== null) {
      setFullText(null);
      setReadingError(null);
      return;
    }
    setReadingFull(true);
    setReadingError(null);
    const res = await readChildResult(projectId, sessionId, turnId, child!.child_run_id);
    setReadingFull(false);
    if ('kind' in res) {
      setReadingError(res.detail || '读取全文失败。');
      return;
    }
    setFullText(res.text);
  }

  return (
    <div
      role="complementary"
      aria-label="子代理详情与推理过程"
      data-testid="child-run-inspector"
      className="flex h-full min-h-0 flex-col bg-surface"
    >
      <div className="sticky top-0 z-10 shrink-0 border-b border-line bg-surface px-4 py-3">
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <span
              className={cn(
                'size-2 shrink-0 rounded-full',
                dotClass,
                active && 'animate-pulse motion-reduce:animate-none',
              )}
              aria-hidden
            />
            <h2 className="truncate text-ui font-semibold text-ink">{title}</h2>
            <span
              className={cn(
                'shrink-0 rounded-chip px-1.5 py-0.5 text-meta font-medium',
                child.status === 'succeeded'
                  ? 'bg-green-tint text-green'
                  : active || partial || blocked
                    ? 'bg-orange-tint text-orange'
                    : child.status === 'cancelled'
                      ? 'bg-inset text-ink-3'
                      : 'bg-red-tint text-red',
              )}
            >
              {statusLabel}
            </span>
          </div>
          <Button size="xs" variant="quiet" aria-label="收起子代理详情" onClick={closeChild}>
            收起
          </Button>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-2 text-meta">
          {child.profile === 'staged-collaboration' ? (
            <span className="rounded-chip bg-accent-tint px-1.5 py-0.5 font-medium text-accent-ink">草案</span>
          ) : null}
          {child.execution_mode === 'background' ? (
            <span className="rounded-chip bg-inset px-1.5 py-0.5 font-medium text-ink-2">后台</span>
          ) : null}
          {child.model_tier === 'fast' ? (
            <span className="rounded-chip bg-inset px-1.5 py-0.5 font-medium text-ink-2">快速</span>
          ) : null}
          {child.continued_from_child_run_id?.trim() ? (
            predecessorTarget ? (
              <button
                type="button"
                onClick={() => openChild(predecessorTarget)}
                title={`跳转到前序任务 ${child.continued_from_child_run_id.trim()}`}
                className="rounded-chip bg-accent-tint px-1.5 py-0.5 font-medium text-accent-ink hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                续跑 ↗
              </button>
            ) : (
              <span
                className="rounded-chip bg-inset px-1.5 py-0.5 font-medium text-ink-2"
                title={`续跑自 ${child.continued_from_child_run_id.trim()}`}
              >
                续跑
              </span>
            )
          ) : null}
          {child.target_scope?.trim() ? (
            <span className="rounded-chip bg-inset px-1.5 py-0.5 text-ink-3">{child.target_scope}</span>
          ) : null}
          {active ? (
            <Button
              size="xs"
              variant="quiet"
              className="ml-auto"
              disabled={cancelBusy}
              onClick={() => void handleCancel()}
            >
              {cancelBusy ? '取消中…' : '取消'}
            </Button>
          ) : null}
        </div>

        <div className="mt-2 flex items-center gap-2">
          <div
            className="h-1 flex-1 overflow-hidden rounded-full bg-inset"
            aria-hidden
          >
            <div
              className={cn('h-full rounded-full transition-all', active ? 'bg-orange' : 'bg-accent')}
              style={{ width: `${granted ? budgetPct : charged > 0 ? 100 : 0}%` }}
            />
          </div>
          <span
            className="shrink-0 font-mono text-meta text-ink-3 tabular-nums"
            title={budgetTooltip}
          >
            {budgetSummary}
          </span>
        </div>

        {cancelError ? (
          <InlineNotice tone="error" role="alert" compact className="mt-2">
            {cancelError}
          </InlineNotice>
        ) : null}

        {siblings.length >= 2 ? (
          <div
            aria-label="切换同回合子代理"
            className="mt-2 flex gap-1 overflow-x-auto pb-1"
          >
            {siblings.map((sibling, idx) => {
              const isSelected = sibling.child_run_id === child.child_run_id;
              return (
                <button
                  key={sibling.child_run_id}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() =>
                    openChild({
                      projectId,
                      sessionId,
                      turnId,
                      childRunId: sibling.child_run_id,
                    })
                  }
                  className={cn(
                    'inline-flex shrink-0 items-center gap-1 rounded-chip border px-2 py-1 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    isSelected
                      ? 'border-accent bg-accent-tint font-medium text-accent-ink'
                      : 'border-line-soft bg-inset text-ink-2 hover:bg-hover',
                  )}
                >
                  <span
                    className={cn(
                      'size-2 shrink-0 rounded-full',
                      statusDotClass(sibling),
                      childRunIsActive(sibling.status) && 'animate-pulse motion-reduce:animate-none',
                    )}
                    aria-hidden
                  />
                  <span className="max-w-28 truncate">{sibling.role?.trim() || `#${idx + 1}`}</span>
                </button>
              );
            })}
          </div>
        ) : null}

        <div
          role="tablist"
          aria-label="子代理详情视图"
          className="mt-3 grid grid-cols-2 gap-1 rounded-control bg-inset p-1"
        >
          <button
            type="button"
            role="tab"
            data-testid="child-inspector-tab-trace"
            aria-selected={tab === 'trace'}
            onClick={() => setTab('trace')}
            className={cn(
              'rounded-chip px-2 py-1 text-meta font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              tab === 'trace' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
            )}
          >
            推理过程
          </button>
          <button
            type="button"
            role="tab"
            data-testid="child-inspector-tab-result"
            aria-selected={tab === 'result'}
            onClick={() => setTab('result')}
            className={cn(
              'rounded-chip px-2 py-1 text-meta font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              tab === 'result' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
            )}
          >
            结论与来源
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {tab === 'trace' ? (
          <div role="tabpanel" aria-label="推理过程" className="space-y-3">
            {active ? (
              <div className="flex items-center gap-2 rounded-control border border-orange bg-orange-tint px-3 py-2 text-meta text-ink">
                <span className="size-2 shrink-0 rounded-full bg-orange animate-pulse motion-reduce:animate-none" aria-hidden />
                <span className="min-w-0 truncate">{activityText || '正在推理思考'}</span>
              </div>
            ) : null}

            {child.clarification?.question ? (
              <div className="rounded-control border border-orange bg-orange-tint px-3 py-2 text-meta text-ink">
                <p className="font-medium text-ink">待澄清问题：{child.clarification.question}</p>
                {child.clarification.options?.length ? (
                  <ul className="mt-1 ml-4 list-disc space-y-1 text-ink-2">
                    {child.clarification.options.map((opt, idx) => (
                      <li key={`${idx}-${opt}`}>{opt}</li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}

            {transcript && (thinkingCount > 0 || toolCallCount > 0) ? (
              <div className="flex items-center gap-2 text-meta text-ink-3 tabular-nums">
                <span>{`思考 ${thinkingCount} 段 · 工具 ${toolCallCount} 次`}</span>
              </div>
            ) : null}

            {transcriptLoading ? (
              <p className="text-meta text-ink-3">正在加载推理过程…</p>
            ) : transcriptError ? (
              <InlineNotice tone="error" role="alert" compact>
                {transcriptError}
              </InlineNotice>
            ) : groupedEntries.length > 0 ? (
              <ol className="relative ml-2 space-y-3 border-l border-line pl-4">
                {groupedEntries.map((entry) => {
                  const markerClass = entry.kind === 'thinking'
                    ? 'bg-accent'
                    : entry.kind === 'tool'
                      ? entry.resultStep?.is_error
                        ? 'bg-red'
                        : entry.resultStep
                          ? 'bg-green'
                          : 'bg-orange'
                      : entry.kind === 'steering'
                        ? 'bg-accent-ink'
                        : entry.kind === 'assistant'
                          ? 'bg-green'
                          : 'bg-ink-3';
                  return (
                    <li key={entry.id} className="relative">
                      <span
                        className={cn(
                          'absolute top-2 -left-[21px] size-2 rounded-full ring-2 ring-surface',
                          markerClass,
                        )}
                        aria-hidden
                      />
                      {entry.kind === 'thinking' ? (
                        <ThinkingTraceCard
                          step={entry.step}
                          defaultExpanded={entry.isLastThinking}
                        />
                      ) : entry.kind === 'tool' ? (
                        <ToolTraceCard
                          callStep={entry.callStep}
                          resultStep={entry.resultStep}
                          parentActive={active}
                        />
                      ) : entry.kind === 'steering' ? (
                        <div className="rounded-control border border-accent bg-accent-tint px-3 py-2 text-meta">
                          <p className="font-medium text-accent-ink">父代理补充指令</p>
                          <p className="mt-1 whitespace-pre-wrap leading-relaxed text-ink">
                            {entry.step.summary}
                          </p>
                        </div>
                      ) : entry.kind === 'task' ? (
                        <TaskTraceCard
                          step={entry.step}
                          defaultExpanded={groupedEntries.length === 1}
                        />
                      ) : entry.kind === 'assistant' ? (
                        <div className="rounded-control border border-line bg-surface px-3 py-2 text-meta">
                          <p className="font-medium text-ink">阶段结论</p>
                          <p className="mt-1 whitespace-pre-wrap leading-relaxed text-ink-2">
                            {entry.step.summary}
                          </p>
                        </div>
                      ) : (
                        <div className="rounded-control border border-line-soft bg-inset px-3 py-2 text-meta text-ink-2">
                          {entry.step.summary}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ol>
            ) : (
              <p className="text-meta text-ink-3">暂无执行与推理记录。</p>
            )}

            {transcript && !transcript.complete ? (
              <p className="text-meta text-ink-3 tabular-nums">
                仅显示部分记录（共 {transcript.entry_count} 条）
              </p>
            ) : null}
          </div>
        ) : (
          <div role="tabpanel" aria-label="结论与来源" className="space-y-3 text-meta">
            {!active && (child.completion !== 'complete' || stopLabel) ? (
              <p className="text-ink-3">
                {childCompletionLabel(child.completion)}
                {stopLabel ? ` · ${stopLabel}` : ''}
              </p>
            ) : null}

            {child.error_code ? (
              <InlineNotice
                tone={partial || blocked ? 'warning' : 'error'}
                compact
              >
                {childRunErrorLabel(child.error_code)}
              </InlineNotice>
            ) : null}

            {child.clarification?.question ? (
              <div className="rounded-control border border-orange bg-orange-tint px-3 py-2 text-ink">
                <p className="font-medium">待澄清问题：{child.clarification.question}</p>
                {child.clarification.options?.length ? (
                  <ul className="mt-1 ml-4 list-disc space-y-1 text-ink-2">
                    {child.clarification.options.map((opt, idx) => (
                      <li key={`${idx}-${opt}`}>{opt}</li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}

            <div className="rounded-control border border-line bg-surface p-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-medium text-ink">结论</h3>
                {truncated ? (
                  <Button
                    size="xs"
                    variant="quiet"
                    disabled={readingFull}
                    onClick={() => void handleReadFull()}
                  >
                    {readingFull ? '读取中…' : fullText === null ? '读取全文' : '收起全文'}
                  </Button>
                ) : null}
              </div>
              {child.result?.findings ? (
                <p className="mt-2 whitespace-pre-wrap leading-relaxed text-ink">
                  {child.result.findings}
                </p>
              ) : (
                <p className="mt-2 text-ink-3">{active ? '任务仍在执行中，暂未生成最终结论。' : '暂无结论内容。'}</p>
              )}
              {truncated ? (
                <p className="mt-2 text-ink-3 tabular-nums">
                  已显示前 {child.result?.findings.length ?? 0} 字（共 {resultChars || '若干'} 字）
                </p>
              ) : null}
              {fullText !== null ? (
                <div className="mt-2 rounded-control border border-line-soft bg-inset p-2">
                  <p className="whitespace-pre-wrap leading-relaxed text-ink" data-testid="child-inspector-full-text">
                    {fullText}
                  </p>
                  {child.result?.result_sha256 ? (
                    <p className="mt-1 break-all font-mono text-meta text-ink-3" data-testid="child-inspector-full-hash">
                      sha256:{child.result.result_sha256}
                    </p>
                  ) : null}
                </div>
              ) : null}
              {readingError ? (
                <InlineNotice tone="error" role="alert" compact className="mt-2">
                  {readingError}
                </InlineNotice>
              ) : null}
            </div>

            {child.result?.sources?.length ? (
              <div className="rounded-control border border-line-soft bg-inset p-3">
                <h3 className="font-medium text-ink">引用来源</h3>
                <p className="mt-1 break-all text-ink-2">{child.result.sources.join('、')}</p>
                {child.result_version && Object.keys(child.result_version).length > 0 ? (
                  <p className="mt-1 break-all font-mono text-meta text-ink-3">
                    {Object.entries(child.result_version)
                      .map(([ref, version]) => `${ref}@${version}`)
                      .join('、')}
                  </p>
                ) : null}
              </div>
            ) : null}

            {child.checked && child.checked.length > 0 ? (
              <div className="rounded-control border border-line-soft bg-inset p-3">
                <h3 className="font-medium text-ink">已核证据</h3>
                <ul className="mt-1 ml-4 list-disc space-y-1 text-ink-2">
                  {child.checked.map((item, idx) => {
                    const label = item.ref || item.name || item.tool || item.artifact_ref || item.kind || '';
                    return label ? <li key={`${idx}-${label}`} className="break-all">{label}</li> : null;
                  })}
                </ul>
              </div>
            ) : null}

            {child.unverified && child.unverified.length > 0 ? (
              <div className="rounded-control border border-orange bg-orange-tint p-3">
                <h3 className="font-medium text-ink">未核 / 缺项</h3>
                <ul className="mt-1 ml-4 list-disc space-y-1 text-ink-2">
                  {child.unverified.map((item, idx) => (
                    <li key={`${idx}-${item}`}>{item}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
