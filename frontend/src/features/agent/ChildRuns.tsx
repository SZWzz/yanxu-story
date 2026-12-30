import { useId, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { InlineNotice } from '../../components/ui/InlineNotice';
import {
  cancelChildRun,
  cancelTurnChildRuns,
  fetchChildTranscript,
  readChildResult,
  type ChildTranscriptResponse,
  type ChildTranscriptStep,
} from '../../services/agent';
import type { AgentChildRunView } from '../../domain/agentStream';
import { cn } from '../../lib/utils';
import { useChildInspectorStore } from '../../state/childInspector';
import { resolveToolLabel } from './timeline/toolLabels';

/**
 * 这一回合名下的子代理任务（HA05）：可折叠的状态、结果、来源与取消入口。
 *
 * 作者语义：模型或作者显式委派分析或暂存草案/提案协作，父子关系由服务端创建；孩子不能直接写正典、
 * 改权限、执行命令，也不能再委派。所以这一块只呈现事实：它在做什么、做到哪一步、结论是什么、
 * 用了多少额度 —— 需要作者决策的东西一件都不在这里（正典写入仍走原有审批卡）。
 *
 * SA04：单孩子取消（不伤兄弟）、长结论有界预览 + 按需读全文（哈希与字符数可核对）、
 * 失败/取消/未知都给作者可读文案（不直接把内部错误码当正文）。
 */

const STATUS_LABEL: Record<string, string> = {
  planned: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
  outcome_unknown: '结果未知',
};

/** 内部错误码 → 作者可读文案。认不出来的码说「原因未记录」，不把码本身当正文。 */
const ERROR_LABEL: Record<string, string> = {
  child_scope_unprovable: '这份资料范围无法核验，所以没有执行；可以重新发起一次委派。',
  'child-deadline-exceeded': '超过了这次任务的期限，没有开始新的分析。',
  child_cancelled: '已取消。',
  author_cancelled: '作者取消了这次子代理任务。',
  parent_cancelled: '所属任务被取消，这次子代理任务没有继续。',
  child_run_failed: '子代理任务没有跑完（模型或工具失败）；结果未产出。',
  provider_bad_request: '模型服务拒绝了请求，请检查模型设置和请求格式。',
  provider_unavailable: '模型服务暂时无法连接，请稍后重试或检查模型配置。',
  provider_timeout: '模型服务响应超时，这次分析没有完成。',
  provider_failed: '模型服务未能完成响应，这次分析没有完成。',
  outcome_unknown: '结果未知：进程中断且无法确认是否产生过结论。',
  // RB03：额度用尽按「这次分析自己的请求次数」说，不说成服务商冷却/限频——那是另一件事。
  'child-budget-exhausted': '这次子代理任务的额度已经用完（请求次数含中断尝试里已经发出去的），没有再次派发。',
  usage_limit_exceeded: '这次子代理任务的请求次数已经用完，最后一次没能形成结论。',
  child_partial_budget_exhausted: '已达到这次子代理任务的请求次数上限，已保留已产出的部分结论与来源。',
  child_partial_output_truncated: '子代理输出触达单次长度上限被截断，已保留已产出的部分结论。',
  child_partial_completion: '子代理未完全核完所有内容，已保留已产出的部分结论与来源。',
  child_request_budget_exhausted: '这次子代理任务的请求次数已经用完，没有形成结论。',
  output_incomplete: '子代理输出触达单次长度上限被截断，已保留已产出的部分结论。',
  child_requested_author_interaction: '子代理想回问作者：首版不代替作者回答，所以这次任务以失败结束。',
  child_needs_parent_input: '子代理遇到需要确认的歧义，已暂停等待主代理或作者澄清。',
};

/** 完成度文案：与执行终态分开读 —— 「失败」不必然等于「没有结论」。 */
const COMPLETION_LABEL: Record<string, string> = {
  complete: '完整结论',
  partial: '部分结论',
  blocked: '待澄清',
  none: '没有结论',
  unknown: '完成度未知',
};

export function childCompletionLabel(completion: string | undefined): string {
  if (!completion) return COMPLETION_LABEL.unknown;
  return COMPLETION_LABEL[completion] ?? COMPLETION_LABEL.unknown;
}

/** 停止原因文案：只在终态不是成功、也不是作者取消时显示，避免把技术码当正文。 */
const STOP_REASON_LABEL: Record<string, string> = {
  child_request_budget_exhausted: '请求次数用完',
  child_deadline_exceeded: '超过期限',
  parent_cancelled: '所属任务被取消',
  child_cancelled: '已取消',
  child_requested_author_interaction: '需要作者回答',
  child_needs_parent_input: '等待澄清',
  provider_failure: '模型服务未完成响应',
  child_output_truncated: '输出被截断',
  child_completed: '模型自己收尾',
};

export function childStopReasonLabel(reason: string | undefined): string {
  if (!reason) return '';
  return STOP_REASON_LABEL[reason] ?? '';
}

/**
 * 挂起卡片上的标题。`child_wait` 不是「等作者」：这一笔由服务端在子代理跑完后结算，作者能做的是
 * 取消（入口在展开的「子代理任务」里），所以它必须有自己的措辞 —— 用「等待作者回答」会把作者
 * 引向一个他们答不了的输入框。
 */
export function waitingHeading(kind: string, toolName: string): string {
  if (kind === 'child_wait') return '等待子代理任务';
  if (kind === 'question' || toolName === 'ask_user_question' || toolName === 'ask_story_direction') {
    return '等待作者回答';
  }
  return '等待批准的操作';
}

export const CHILD_WAIT_NOTE = '正在等待子代理任务返回结论；进度与取消入口在时间线内的「子代理任务」里。';

export function childRunStatusLabel(status: string): string {
  return STATUS_LABEL[status] ?? '状态未知';
}

export function childRunErrorLabel(code: string): string {
  return ERROR_LABEL[code] ?? '这次子代理任务没有完成；原因未记录。';
}

/** 只有还在等/在跑的孩子才谈得上取消；终态给取消按钮等于让作者点一个不会发生的事。 */
export function childRunIsActive(status: string): boolean {
  return status === 'planned' || status === 'running';
}

export function isPartialWithFindings(child: AgentChildRunView): boolean {
  return (
    child.delivery_state === 'partial_with_evidence' ||
    (child.status === 'failed' && child.completion === 'partial' && Boolean(child.result?.findings))
  );
}

export function isBlockedNeedsInput(child: AgentChildRunView): boolean {
  return (
    child.delivery_state === 'blocked_needs_input' ||
    child.completion === 'blocked' ||
    Boolean(child.clarification?.question)
  );
}

function transcriptStepLabel(step: ChildTranscriptStep): string {
  const toolName = step.tool_name?.trim();
  if (toolName) return resolveToolLabel(toolName).detail;
  if (step.kind === 'steering') return '补充指令';
  if (step.kind === 'task') return '任务';
  if (step.kind === 'assistant') return '思考/答复';
  return step.kind;
}

export function formatChildProgressActivity(progress: AgentChildRunView['progress']): string {
  if (!progress) return '';
  if (progress.current_tool?.trim()) return resolveToolLabel(progress.current_tool.trim()).running;
  return progress.activity?.trim() ?? '';
}

function ChildRunItem({
  projectId,
  sessionId,
  turnId,
  child,
  onChanged,
}: {
  projectId: string;
  sessionId: string;
  turnId: string;
  child: AgentChildRunView;
  onChanged?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [instructionOpen, setInstructionOpen] = useState(false);
  const instructionId = `child-run-instruction-${useId().replace(/:/g, '')}`;
  const [fullText, setFullText] = useState<string | null>(null);
  const fullTextId = `child-run-full-text-${useId().replace(/:/g, '')}`;
  const [reading, setReading] = useState(false);
  const [readingFailure, setReadingFailure] = useState<string | null>(null);
  const [transcriptOpen, setTranscriptOpen] = useState(false);
  const transcriptId = `child-run-transcript-${useId().replace(/:/g, '')}`;
  const [transcript, setTranscript] = useState<ChildTranscriptResponse | null>(null);
  const [transcriptLoading, setTranscriptLoading] = useState(false);
  const [transcriptError, setTranscriptError] = useState<string | null>(null);
  const isSelected = useChildInspectorStore((state) =>
    Boolean(
      state.selected
      && state.selected.projectId === projectId
      && state.selected.sessionId === sessionId
      && state.selected.childRunId === child.child_run_id,
    ),
  );
  const toggleInspector = useChildInspectorStore((state) => state.toggleChild);
  const openInspector = useChildInspectorStore((state) => state.openChild);

  async function cancelOne() {
    setBusy(true);
    setFailure(null);
    const result = await cancelChildRun(projectId, sessionId, turnId, child.child_run_id);
    setBusy(false);
    if ('kind' in result) {
      setFailure(result.detail || '取消失败。');
      return;
    }
    onChanged?.();
  }

  async function readFull() {
    if (fullText !== null) {
      setFullText(null);
      setReadingFailure(null);
      return;
    }
    setReading(true);
    setReadingFailure(null);
    const result = await readChildResult(projectId, sessionId, turnId, child.child_run_id);
    setReading(false);
    if ('kind' in result) {
      setReadingFailure(result.detail || '读取全文失败。');
      return;
    }
    setFullText(result.text);
  }

  async function toggleTranscript() {
    if (transcriptOpen) {
      setTranscriptOpen(false);
      return;
    }
    setTranscriptOpen(true);
    if (transcript !== null && !active) return;
    setTranscriptLoading(true);
    setTranscriptError(null);
    const result = await fetchChildTranscript(projectId, sessionId, turnId, child.child_run_id);
    setTranscriptLoading(false);
    if ('kind' in result) {
      setTranscriptError(result.detail || '读取执行过程失败。');
      return;
    }
    setTranscript(result);
  }

  function handleCardClick(event: React.MouseEvent<HTMLLIElement>) {
    const target = event.target as HTMLElement | null;
    if (target?.closest('button, a, input, select, textarea')) return;
    openInspector({
      projectId,
      sessionId,
      turnId,
      childRunId: child.child_run_id,
    });
  }

  const active = childRunIsActive(child.status);
  const truncated = Boolean(child.result?.truncated);
  const resultChars = Number(child.result?.result_chars ?? 0);
  const budget = child.budget ?? null;
  const stopLabel = child.status === 'succeeded' ? '' : childStopReasonLabel(child.stop_reason);
  const unverified = child.unverified ?? [];
  const longInstruction = child.instruction.length > 90 || child.instruction.includes('\n');

  const liveCharged = active && typeof child.progress?.charged === 'number'
    ? child.progress.charged
    : undefined;
  const liveGranted = active && typeof child.progress?.granted === 'number'
    ? child.progress.granted
    : undefined;
  const budgetSummary = budget
    ? `${liveCharged ?? budget.charged}/${liveGranted ?? budget.granted} 步`
    : liveCharged !== undefined && liveGranted !== undefined
      ? `${liveCharged}/${liveGranted} 步`
      : `${liveCharged ?? child.budget_used} 步`;
  const budgetTooltip = budget
    ? `已用 ${liveCharged ?? budget.charged} / 获批 ${liveGranted ?? budget.granted} 次请求${
        budget.limited_by_cap ? `（申请 ${budget.requested}，按上限批准）` : ''
      }`
    : `已用 ${liveCharged ?? child.budget_used} ${child.budget_unit === 'model_requests' ? '次请求' : child.budget_unit}`;
  const activityText = active ? formatChildProgressActivity(child.progress) : '';

  const partialWithFindings = isPartialWithFindings(child);
  const blockedNeedsInput = isBlockedNeedsInput(child);
  const showCompletion = !active && (child.completion !== 'complete' || Boolean(stopLabel));
  const dotClass = child.status === 'succeeded'
    ? 'bg-green'
    : active || partialWithFindings || blockedNeedsInput
      ? 'bg-orange'
      : child.status === 'cancelled'
        ? 'bg-ink-3'
        : 'bg-red';
  const statusLabel = blockedNeedsInput
    ? '待澄清'
    : partialWithFindings
      ? '部分完成'
      : childRunStatusLabel(child.status);

  return (
    <li
      data-testid="child-run"
      onClick={handleCardClick}
      className={cn(
        'cursor-pointer px-3 py-3 text-ui transition-colors',
        isSelected
          ? 'bg-accent-tint/25 ring-1 ring-inset ring-accent/40'
          : 'hover:bg-hover/60',
      )}
    >
      <div className="flex flex-wrap items-center gap-2 text-meta">
        <span
          className={cn(
            'inline-flex items-center gap-1 rounded-chip px-1.5 py-0.5 font-medium',
            child.status === 'succeeded'
              ? 'bg-green-tint text-green'
              : active || partialWithFindings || blockedNeedsInput
                ? 'bg-orange-tint text-orange'
                : child.status === 'cancelled'
                  ? 'bg-inset text-ink-3'
                  : 'bg-red-tint text-red',
          )}
        >
          <span
            className={cn('size-2 shrink-0 rounded-full', dotClass, active && 'animate-pulse motion-reduce:animate-none')}
            aria-hidden
          />
          {statusLabel}
        </span>
        {child.profile === 'staged-collaboration' ? (
          <span className="rounded-chip bg-accent-tint px-1.5 py-0.5 text-meta font-medium text-accent-ink">
            草案
          </span>
        ) : null}
        {(child.role?.trim() || child.subagent_type?.trim()) ? (
          <span
            className="rounded-chip bg-inset px-1.5 py-0.5 text-meta font-semibold text-ink"
            data-testid="child-run-role"
            title={
              child.role?.trim() && child.subagent_type?.trim()
                ? `类型：${child.subagent_type.trim()}`
                : undefined
            }
          >
            {child.role?.trim() || child.subagent_type?.trim()}
          </span>
        ) : null}
        {child.model_tier === 'fast' ? (
          <span
            className="rounded-chip bg-inset px-1.5 py-0.5 text-meta font-medium text-ink-2"
            data-testid="child-run-model-tier"
          >
            快速
          </span>
        ) : null}
        {child.execution_mode === 'background' ? (
          <span
            className="rounded-chip bg-inset px-1.5 py-0.5 text-meta font-medium text-ink-2"
            data-testid="child-run-background"
            title="后台异步运行，完成后自动唤醒主对话"
          >
            后台
          </span>
        ) : null}
        {child.continued_from_child_run_id?.trim() ? (
          <span
            className="rounded-chip bg-inset px-1.5 py-0.5 text-meta font-medium text-ink-2"
            data-testid="child-run-continued"
            title={`续跑自 ${child.continued_from_child_run_id.trim()}`}
          >
            续跑
          </span>
        ) : null}
        <span
          className="rounded-chip bg-inset px-1.5 py-0.5 font-mono text-ink-3 tabular-nums"
          title={budgetTooltip}
          data-testid="child-run-budget"
        >
          {budgetSummary}
          {budget?.limited_by_cap ? ' · 按上限' : ''}
        </span>
        {child.target_scope?.trim() ? (
          <span className="text-ink-3" data-testid="child-run-target-scope">
            范围：{child.target_scope}
          </span>
        ) : null}
        {showCompletion ? (
          <span className="text-ink-3" data-testid="child-run-completion">
            {childCompletionLabel(child.completion)}
            {stopLabel ? ` · ${stopLabel}` : ''}
          </span>
        ) : null}
        <div className="ml-auto flex items-center gap-2">
          <button
            type="button"
            data-testid="child-run-inspect-button"
            aria-pressed={isSelected}
            onClick={() =>
              toggleInspector({
                projectId,
                sessionId,
                turnId,
                childRunId: child.child_run_id,
              })
            }
            className={cn(
              'rounded-chip px-2 py-0.5 text-meta font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              isSelected
                ? 'bg-accent-tint text-accent-ink'
                : 'bg-inset text-ink-2 hover:bg-hover hover:text-ink',
            )}
          >
            推理与详情
          </button>
          {child.status !== 'planned' ? (
            <button
              type="button"
              data-testid="child-run-transcript-toggle"
              aria-expanded={transcriptOpen}
              aria-controls={transcriptId}
              onClick={() => void toggleTranscript()}
              className="text-meta text-ink-3 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {transcriptOpen ? '收起过程' : '查看过程'}
            </button>
          ) : null}
          {active ? (
            <Button
              size="xs"
              variant="quiet"
              disabled={busy}
              aria-label={`取消这一个子代理任务：${child.instruction.slice(0, 40)}`}
              onClick={() => void cancelOne()}
            >
              {busy ? '取消中…' : '取消'}
            </Button>
          ) : null}
        </div>
      </div>
      {activityText ? (
        <div className="mt-2 flex items-center gap-2 rounded-control border border-line-soft bg-inset px-2 py-1 text-meta text-ink-2">
          <span className="size-2 shrink-0 rounded-full bg-orange animate-pulse motion-reduce:animate-none" aria-hidden />
          <p className="min-w-0 truncate" data-testid="child-run-progress" title={activityText}>
            {activityText}
          </p>
        </div>
      ) : null}
      <div className="mt-1">
        <p
          id={instructionId}
          className={cn(
            'whitespace-pre-wrap text-meta text-ink-2',
            !instructionOpen && longInstruction && 'line-clamp-2',
          )}
        >
          {child.instruction}
        </p>
        {longInstruction ? (
          <button
            type="button"
            aria-expanded={instructionOpen}
            aria-controls={instructionId}
            onClick={() => setInstructionOpen((value) => !value)}
            className="mt-1 text-meta text-ink-3 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {instructionOpen ? '收起指令' : '展开指令'}
          </button>
        ) : null}
      </div>
      {child.result?.findings ? (
        <p className="mt-2 whitespace-pre-wrap border-t border-line-soft pt-2 text-ink">{child.result.findings}</p>
      ) : null}
      {truncated ? (
        <p className="mt-1 flex flex-wrap items-center gap-2 text-meta text-ink-3">
          <span>
            已显示前 {child.result?.findings.length ?? 0} 字（共 {resultChars || '若干'} 字）
          </span>
          <Button
            size="xs"
            variant="quiet"
            disabled={reading}
            aria-expanded={fullText !== null}
            aria-controls={fullTextId}
            onClick={() => void readFull()}
          >
            {reading ? '读取中…' : fullText === null ? '读取全文' : '收起全文'}
          </Button>
        </p>
      ) : null}
      {fullText !== null ? (
        <div id={fullTextId} className="mt-1 rounded-control border border-line-soft bg-inset px-2 py-1">
          <p className="whitespace-pre-wrap text-meta text-ink" data-testid="child-run-full-text">
            {fullText}
          </p>
          {child.result?.result_sha256 ? (
            <p className="mt-1 break-all font-mono text-meta text-ink-3" data-testid="child-run-full-hash">
              sha256:{child.result.result_sha256}
            </p>
          ) : null}
        </div>
      ) : null}
      {readingFailure ? (
        <InlineNotice tone="error" role="alert" compact className="mt-2">
          {readingFailure}
        </InlineNotice>
      ) : null}
      {child.result?.sources?.length ? (
        <p className="mt-1 text-meta text-ink-3">来源：{child.result.sources.join('、')}</p>
      ) : null}
      {child.result_version && Object.keys(child.result_version).length > 0 ? (
        <p className="mt-1 text-meta text-ink-3">
          版本：
          {Object.entries(child.result_version)
            .map(([ref, version]) => `${ref}@${version}`)
            .join('、')}
        </p>
      ) : null}
      {unverified.length > 0 ? (
        <div className="mt-1 text-meta text-ink-3" data-testid="child-run-unverified">
          <p>未核 / 缺项：</p>
          <ul className="ml-4 list-disc">
            {unverified.map((item, index) => (
              <li key={`${index}-${item}`}>{item}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {child.checked && child.checked.length > 0 ? (
        <p className="mt-1 break-all text-meta text-ink-3" data-testid="child-run-checked">
          已读：{child.checked
            .map((item) => item.ref || item.name || item.tool || item.artifact_ref || item.kind || '')
            .filter((item) => item)
            .slice(0, 8)
            .join('、')}
        </p>
      ) : null}
      {child.clarification?.question ? (
        <div
          data-testid="child-run-clarification"
          className="mt-2 rounded-control border border-orange/40 bg-orange-tint/60 px-3 py-2 text-meta text-ink"
        >
          <p className="font-medium text-ink">待澄清问题：{child.clarification.question}</p>
          {child.clarification.options?.length ? (
            <ul className="mt-1 ml-4 list-disc space-y-1 text-ink-2">
              {child.clarification.options.map((option, index) => (
                <li key={`${index}-${option}`}>{option}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      {transcriptOpen ? (
        <div
          id={transcriptId}
          data-testid="child-run-transcript"
          className="mt-2 rounded-control border border-line-soft bg-inset px-3 py-2 text-meta"
        >
          {transcriptLoading ? (
            <p className="text-ink-3">加载执行过程中…</p>
          ) : transcriptError ? (
            <InlineNotice tone="error" role="alert" compact>
              {transcriptError}
            </InlineNotice>
          ) : transcript && transcript.steps.length > 0 ? (
            <>
              <ol className="flex flex-col gap-1">
                {transcript.steps.map((step) => (
                  <li
                    key={`${step.index}-${step.kind}`}
                    data-step-error={step.is_error ? 'true' : undefined}
                    className={cn(
                      'flex min-w-0 items-start gap-2 rounded-chip px-2 py-1',
                      step.is_error ? 'bg-red-tint text-red' : 'bg-surface text-ink-2',
                    )}
                  >
                    <span className="shrink-0 font-medium text-ink">{transcriptStepLabel(step)}</span>
                    <span className="min-w-0 flex-1 truncate" title={step.summary}>
                      {step.summary}
                    </span>
                  </li>
                ))}
              </ol>
              {!transcript.complete ? (
                <p className="mt-1 text-meta text-ink-3">
                  仅显示部分记录（共 {transcript.entry_count} 条）
                </p>
              ) : null}
            </>
          ) : (
            <p className="text-ink-3">暂无执行过程记录。</p>
          )}
        </div>
      ) : null}
      {child.error_code ? (
        <InlineNotice
          tone={partialWithFindings || blockedNeedsInput ? 'warning' : 'error'}
          compact
          className="mt-2"
        >
          {childRunErrorLabel(child.error_code)}
        </InlineNotice>
      ) : null}
      {failure ? (
        <InlineNotice tone="error" role="alert" compact className="mt-2">
          {failure}
        </InlineNotice>
      ) : null}
    </li>
  );
}

export function ChildRuns({
  projectId,
  sessionId,
  turnId,
  children,
  onChanged,
}: {
  projectId: string;
  sessionId: string;
  turnId: string;
  children: AgentChildRunView[];
  /** 取消成功之后让上层重新读一次时间线（子任务状态与父任务回合都变了）。 */
  onChanged?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const listId = `child-runs-list-${useId().replace(/:/g, '')}`;
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  if (children.length === 0) return null;

  const active = children.filter((child) => childRunIsActive(child.status));
  const hasHardFailure = children.some(
    (child) =>
      child.status === 'outcome_unknown' ||
      (child.status === 'failed' && !isPartialWithFindings(child) && !isBlockedNeedsInput(child)),
  );
  const hasPartialOrBlocked = children.some(
    (child) => isPartialWithFindings(child) || isBlockedNeedsInput(child),
  );
  const allSucceeded = children.every((child) => child.status === 'succeeded');
  const headerDotClass = active.length > 0
    ? 'bg-orange animate-pulse'
    : hasHardFailure
      ? 'bg-red'
      : hasPartialOrBlocked
        ? 'bg-orange'
        : allSucceeded
          ? 'bg-green'
          : 'bg-ink-3';

  async function cancelAll() {
    setBusy(true);
    setFailure(null);
    const result = await cancelTurnChildRuns(projectId, sessionId, turnId);
    setBusy(false);
    if ('kind' in result) {
      setFailure(result.detail || '取消失败。');
      return;
    }
    onChanged?.();
  }

  const rolePreviews = children
    .map((child) => child.role?.trim() || child.subagent_type?.trim() || '')
    .filter(Boolean)
    .slice(0, 3);

  return (
    <section
      className="mt-2 max-w-[var(--answer-max)] overflow-hidden rounded-card border border-line bg-surface shadow-hairline"
      data-testid="child-runs"
    >
      <button
        type="button"
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-meta text-ink-3 transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((value) => !value)}
      >
        <span className={cn('size-2 shrink-0 rounded-full', headerDotClass)} aria-hidden />
        <span className="font-medium text-ink">子代理任务</span>
        <span className="rounded-chip bg-inset px-1.5 py-0.5 tabular-nums text-ink-2">
          {children.length} 个
        </span>
        {active.length > 0 ? (
          <span className="rounded-chip bg-orange-tint px-1.5 py-0.5 font-medium tabular-nums text-orange">
            {active.length} 个运行中
          </span>
        ) : null}
        {!open && rolePreviews.length > 0 ? (
          <span className="hidden min-w-0 items-center gap-1 overflow-hidden sm:flex">
            {rolePreviews.map((role, idx) => (
              <span
                key={`${idx}-${role}`}
                className="max-w-24 truncate rounded-chip bg-inset px-1.5 py-0.5 text-meta text-ink-3"
              >
                {role}
              </span>
            ))}
          </span>
        ) : null}
        <span className="ml-auto inline-flex shrink-0 items-center gap-1">
          <span>{open ? '收起' : '展开'}</span>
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
            className={cn('shrink-0 transition-transform duration-200 motion-reduce:transition-none', open && 'rotate-180')}
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
        </span>
      </button>
      {open ? (
        <ul id={listId} className="divide-y divide-line-soft border-t border-line-soft">
          {children.map((child) => (
            <ChildRunItem
              key={child.child_run_id}
              projectId={projectId}
              sessionId={sessionId}
              turnId={turnId}
              child={child}
              onChanged={onChanged}
            />
          ))}
          {active.length >= 2 ? (
            <li className="px-3 py-2">
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => void cancelAll()}>
                {busy ? '正在取消…' : '取消全部子任务'}
              </Button>
            </li>
          ) : null}
          {failure ? (
            <li className="px-3 py-2">
              <InlineNotice tone="error" role="alert" compact>{failure}</InlineNotice>
            </li>
          ) : null}
        </ul>
      ) : null}
    </section>
  );
}
