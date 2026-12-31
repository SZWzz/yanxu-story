import { Community } from 'iconoir-react';

import type { ChildTranscriptStep } from '../../services/agent';
import type { AgentChildRunView } from '../../domain/agentStream';
import { TranscriptAction } from './TranscriptAction';
import { useChildInspectorStore } from '../../state/childInspector';
import { reviewText } from '../plot/reviewText';
import { childThreads } from './childThreads';
import { resolveToolLabel } from './timeline/toolLabels';

const STATUS_LABEL: Record<string, string> = {
  planned: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
  outcome_unknown: '结果未知',
};

const SCOPE_UNCONFIRMED = '无法确认可用的资料范围，任务未开始。请重新安排任务。';

/** 内部错误码 → 作者可读文案。认不出来的码说「原因未记录」，不把码本身当正文。 */
const ERROR_LABEL: Record<string, string> = {
  'child-expert-skill-unavailable': '专家技能未安装或无法读取，任务尚未开始。',
  'child-scope-unprovable': SCOPE_UNCONFIRMED,
  child_scope_unprovable: SCOPE_UNCONFIRMED,
  child_deadline_near: '接近本次任务的时限，协作助手已提前收尾。可以继续追问未核对的内容。',
  child_deadline_exceeded: '已达到运行时限，协作助手未能继续分析。',
  'child-deadline-exceeded': '超过了这次任务的期限，没有开始新的分析。',
  child_cancelled: '已取消。',
  author_cancelled: '作者取消了这次协作任务。',
  parent_cancelled: '所属任务被取消，这次协作任务没有继续。',
  child_run_failed: '模型或工具出错，这次协作没有得出结论。',
  provider_bad_request: '模型服务未接受这次任务，请检查模型设置后重试。',
  provider_unavailable: '暂时连不上模型服务，请稍后重试或检查模型设置。',
  provider_timeout: '模型服务响应超时，这次分析没有完成。',
  provider_failed: '模型服务未能完成响应，这次分析没有完成。',
  outcome_unknown: '任务中断，无法确认是否得出结论。',
  // RB03：额度用尽按「这次分析自己的请求次数」说，不说成服务商冷却/限频——那是另一件事。
  'child-budget-exhausted': '协作额度已用完，任务没有重新开始。中断前已发出的请求也计入用量。',
  usage_limit_exceeded: '协作请求次数已用完，最后一次没有得出结论。',
  child_partial_budget_exhausted: '本次协作的请求次数已用完，已保留部分结论与来源。',
  child_partial_output_truncated: '回答超过单次长度上限，已保留部分结论。',
  child_partial_completion: '协作助手未能核对全部内容，已保留部分结论与来源。',
  child_request_budget_exhausted: '这次协作任务的请求次数已经用完，没有形成结论。',
  output_incomplete: '回答超过单次长度上限，已保留部分结论。',
  child_requested_author_interaction: '协作助手需要你回答问题，这次任务未能完成。',
  child_needs_parent_input: '协作助手需要补充信息，正在等你或主助手说明。',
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
  child_deadline_near: '接近时限，提前收尾',
  child_deadline_exceeded: '超过期限',
  parent_cancelled: '所属任务被取消',
  child_cancelled: '已取消',
  child_requested_author_interaction: '需要作者回答',
  child_needs_parent_input: '等待澄清',
  provider_failure: '模型服务未完成响应',
  child_output_truncated: '输出被截断',
  child_completed: '已结束回答',
};

export function childStopReasonLabel(reason: string | undefined): string {
  if (!reason) return '';
  return STOP_REASON_LABEL[reason] ?? '';
}

/**
 * 挂起卡片上的标题。`child_wait` 不是「等作者」：这一笔由服务端在子代理跑完后结算，作者能做的是
 * 取消（入口在协作助手对话里），所以它必须有自己的措辞 —— 用「等待作者回答」会把作者
 * 引向一个他们答不了的输入框。
 */
export function waitingHeading(kind: string, toolName: string): string {
  if (kind === 'child_wait') return '等待协作任务';
  if (kind === 'question' || toolName === 'ask_user_question' || toolName === 'ask_story_direction') {
    return '等待作者回答';
  }
  return '等待批准的操作';
}

export const CHILD_WAIT_NOTE = '正在等待协作助手回复。点击协作任务的调用记录即可查看进度或取消任务。';

export function childRunStatusLabel(value: string | AgentChildRunView): string {
  const status = typeof value === 'string' ? value : value.status;
  if (typeof value !== 'string' && (status === 'failed' || status === 'cancelled')
    && (value.error_code === 'child_deadline_exceeded' || value.error_code === 'child-deadline-exceeded'
      || value.error_code === 'provider_timeout')) {
    if (isPlotReview(value)) return '审查超时';
    if (value.child_run_id.startsWith('child_creative_')) return '已超时';
  }
  return STATUS_LABEL[status] ?? '状态未知';
}

export function childRunErrorLabel(code: string): string {
  return ERROR_LABEL[code] ?? '这次协作任务没有完成；原因未记录。';
}

/** 只有还在等/在跑的孩子才谈得上取消；终态给取消按钮等于让作者点一个不会发生的事。 */
export function childRunIsActive(status: string): boolean {
  return status === 'planned' || status === 'running';
}

export function isPlotReview(child: AgentChildRunView) {
  return child.child_run_id.startsWith('child_plot_review_');
}

export function childTaskText(child: AgentChildRunView) {
  return isPlotReview(child) ? '读一读这章的剧情，给出具体的修改建议。' : child.instruction;
}

/** Only the canvas validates scene references and offers edits. Here we show the reviewer's words. */
export function childFindingsText(child: AgentChildRunView, text: string, truncated = false): string {
  if (!isPlotReview(child)) return text;
  if (truncated) return '审查意见还没读完。';
  const unreadable = '这份审查意见无法完整显示，请到剧情图核对。';
  try {
    const report = JSON.parse(text);
    const issues = report?.issues;
    if (!Array.isArray(issues) || issues.length > 6 || Object.keys(report).length !== 1) return unreadable;
    if (!issues.length) return child.status === 'succeeded' && child.completion === 'complete'
      ? '这位审查员没有列出建议。' : unreadable;
    const notes: string[] = [];
    for (const item of issues) {
      if (typeof item?.message !== 'string' || typeof item.suggestion !== 'string'
        || Object.keys(item).some(key => !['node_id', 'severity', 'message', 'suggestion', 'patch'].includes(key))) return unreadable;
      const message = reviewText(item.message).trim();
      const suggestion = reviewText(item.suggestion).trim();
      if (!message || !suggestion) return unreadable;
      notes.push(message + '\n' + suggestion);
    }
    return notes.join('\n\n');
  } catch {
    return unreadable;
  }
}

export function childTraceView(child: AgentChildRunView, step: ChildTranscriptStep): ChildTranscriptStep {
  if (!isPlotReview(child)) return step;
  if (step.kind === 'task') return { ...step, summary: childTaskText(child) };
  // Trace summaries can end halfway through the result.
  if (step.kind === 'assistant' && /"issues"\s*:/.test(step.summary)) {
    return { ...step, summary: '请在协作助手对话中查看审查意见。' };
  }
  return step;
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

export function isExpert(child: AgentChildRunView): boolean {
  return child.profile === 'readonly-analysis' && !isPlotReview(child) && (
    child.expert_kind === 'builtin' || child.expert_kind === 'project' || child.child_run_id.startsWith('child_creative_')
  );
}

export function formatChildProgressActivity(progress: AgentChildRunView['progress']): string {
  if (!progress) return '';
  if (progress.current_tool?.trim()) return resolveToolLabel(progress.current_tool.trim()).running;
  return progress.activity?.trim() ?? '';
}

export interface ChildDisplayStatus {
  label: string;
  tone: 'active' | 'success' | 'warning' | 'error' | 'cancelled';
}

export function childDisplayStatus(child: AgentChildRunView): ChildDisplayStatus {
  const label = childRunStatusLabel(child);
  if (child.status === 'outcome_unknown') return { label, tone: 'error' };
  if (isBlockedNeedsInput(child)) return { label: '待澄清', tone: 'warning' };
  if (isPartialWithFindings(child) || (child.status === 'succeeded' && (child.partial || child.completion === 'partial'))) {
    return { label: '部分完成', tone: 'warning' };
  }
  if (childRunIsActive(child.status)) return { label, tone: 'active' };
  if (child.status === 'cancelled') return { label, tone: 'cancelled' };
  if (child.status !== 'succeeded') return { label, tone: 'error' };
  // A child_result can arrive before its findings or the validated branch report.
  if (isExpert(child) && (child.child_run_id.startsWith('child_creative_') || !child.result?.findings?.trim())) {
    return { label: '待核对', tone: 'warning' };
  }
  return { label, tone: 'success' };
}

interface ChildRunProps {
  projectId: string;
  sessionId: string;
  turnId: string;
}

export function ChildCall({ projectId, sessionId, turnId, childRunId, runs, name, status }: ChildRunProps & {
  childRunId: string;
  runs: AgentChildRunView[];
  name: string;
  status: ChildDisplayStatus;
}) {
  const selected = useChildInspectorStore(({ active, selected }) => active
    && selected?.projectId === projectId && selected.sessionId === sessionId
    && selected.turnId === turnId && selected.childRunId === childRunId);
  return (
    <TranscriptAction
      data-testid="child-run"
      icon={<Community className="size-4 shrink-0" aria-hidden />}
      current={selected}
      action="调用"
      name={name}
      status={status.label}
      tone={status.tone === 'error' || status.tone === 'warning' ? status.tone : undefined}
      title={'在右栏查看' + name + '的对话'}
      onClick={() => useChildInspectorStore.getState().openChild({ projectId, sessionId, turnId, childRunId }, runs)}
    />
  );
}

export function ChildRuns({ children: runs, threads = childThreads(runs), ...scope }: ChildRunProps & {
  children: AgentChildRunView[];
  threads?: ReturnType<typeof childThreads>;
}) {
  if (!threads.length) return null;
  return (
    <div className="flex min-w-0 max-w-[var(--answer-max)] flex-col items-start" data-testid="child-runs">
      {threads.map(({ child, root, name }) => (
        <ChildCall key={root.child_run_id} {...scope} childRunId={child.child_run_id} runs={runs}
          name={name} status={childDisplayStatus(child)} />
      ))}
    </div>
  );
}
