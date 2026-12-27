import { useId, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { cancelChildRun, cancelTurnChildRuns, readChildResult } from '../../services/agent';
import type { AgentChildRunView } from '../../domain/agentStream';
import { cn } from '../../lib/utils';

/**
 * 这一回合名下的只读子任务（HA05）：可折叠的状态、结果、来源与取消入口。
 *
 * 作者语义（2026-10-17）：模型或作者显式委派只读分析，父子关系由服务端创建；孩子不能写正典、
 * 改权限、执行命令，也不能再委派。所以这一块只呈现事实：它在做什么、做到哪一步、结论是什么、
 * 用了多少额度 —— 需要作者决策的东西一件都不在这里（正典写入仍走原有审批卡）。
 *
 * SA04：单孩子取消（不伤兄弟）、长结论有界预览 + 按需读全文（哈希与字符数可核对）、
 * 失败/取消/未知都给作者可读文案（不直接把内部错误码当正文）。
 */

const STATUS_LABEL: Record<string, string> = {
  planned: '已登记，等待执行',
  running: '正在分析',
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
  author_cancelled: '作者取消了这次只读分析。',
  parent_cancelled: '所属任务被取消，这次只读分析没有继续。',
  child_run_failed: '子任务没有跑完（模型或工具失败）；结果未产出。',
  provider_bad_request: '模型服务拒绝了请求，请检查模型设置和请求格式。',
  provider_unavailable: '模型服务暂时无法连接，请稍后重试或检查模型配置。',
  provider_timeout: '模型服务响应超时，这次分析没有完成。',
  provider_failed: '模型服务未能完成响应，这次分析没有完成。',
  outcome_unknown: '结果未知：进程中断且无法确认是否产生过结论。',
  // RB03：额度用尽按「这次分析自己的请求次数」说，不说成服务商冷却/限频——那是另一件事。
  'child-budget-exhausted': '这次只读分析的额度已经用完（请求次数含中断尝试里已经发出去的），没有再次派发。',
  usage_limit_exceeded: '这次只读分析的请求次数已经用完，最后一次没能形成结论。',
  child_requested_author_interaction: '子任务想回问作者：首版不代替作者回答，所以这次分析以失败结束。',
};

/** 完成度文案：与执行终态分开读 —— 「失败」不必然等于「没有结论」。 */
const COMPLETION_LABEL: Record<string, string> = {
  complete: '完整结论',
  partial: '部分结论',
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
  provider_failure: '模型服务未完成响应',
  child_completed: '模型自己收尾',
};

export function childStopReasonLabel(reason: string | undefined): string {
  if (!reason) return '';
  return STOP_REASON_LABEL[reason] ?? '';
}

/**
 * 挂起卡片上的标题。`child_wait` 不是「等作者」：这一笔由服务端在孩子跑完后结算，作者能做的是
 * 取消（入口在展开的「只读子任务」里），所以它必须有自己的措辞 —— 用「等待作者回答」会把作者
 * 引向一个他们答不了的输入框。
 */
export function waitingHeading(kind: string, toolName: string): string {
  if (kind === 'child_wait') return '等待只读子任务';
  if (kind === 'question' || toolName === 'ask_user_question' || toolName === 'ask_story_direction') {
    return '等待作者回答';
  }
  return '等待批准的操作';
}

export const CHILD_WAIT_NOTE = '正在等只读子任务返回结论；进度与取消入口在下面的「只读子任务」里。';

export function childRunStatusLabel(status: string): string {
  return STATUS_LABEL[status] ?? '状态未知';
}

export function childRunErrorLabel(code: string): string {
  return ERROR_LABEL[code] ?? '这次只读分析没有完成；原因未记录。';
}

/** 只有还在等/在跑的孩子才谈得上取消；终态给取消按钮等于让作者点一个不会发生的事。 */
export function childRunIsActive(status: string): boolean {
  return status === 'planned' || status === 'running';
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
  const [fullText, setFullText] = useState<string | null>(null);
  const fullTextId = `child-run-full-text-${useId().replace(/:/g, '')}`;
  const [reading, setReading] = useState(false);
  const [readingFailure, setReadingFailure] = useState<string | null>(null);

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

  const truncated = Boolean(child.result?.truncated);
  const resultChars = Number(child.result?.result_chars ?? 0);
  const budget = child.budget ?? null;
  const stopLabel = child.status === 'succeeded' ? '' : childStopReasonLabel(child.stop_reason);
  const unverified = child.unverified ?? [];

  return (
    <li className="rounded-control border border-line-soft bg-field p-2.5 text-ui" data-testid="child-run">
      <p className="flex flex-wrap items-center gap-2">
        <span
          className={cn(
            'rounded-chip px-2 py-0.5 text-meta font-medium',
            child.status === 'succeeded' && 'bg-green-tint text-green',
            childRunIsActive(child.status) && 'bg-orange-tint text-orange',
            (child.status === 'failed' || child.status === 'outcome_unknown') && 'bg-red-tint text-red',
            child.status === 'cancelled' && 'bg-inset text-ink-3',
          )}
        >
          {childRunStatusLabel(child.status)}
        </span>
        <span className="rounded-chip bg-inset px-2 py-0.5 font-mono text-meta text-ink-3 tabular-nums" data-testid="child-run-budget">
          {budget
            ? `已用 ${budget.charged} / 获批 ${budget.granted} 次请求${
                budget.limited_by_cap ? `（申请 ${budget.requested}，按上限批准）` : ''
              }`
            : `已用 ${child.budget_used} ${
                child.budget_unit === 'model_requests' ? '次请求' : child.budget_unit
              }`}
        </span>
        <span className="text-meta text-ink-3" data-testid="child-run-completion">
          {childCompletionLabel(child.completion)}
          {stopLabel ? ` · ${stopLabel}` : ''}
        </span>
        {childRunIsActive(child.status) ? (
          <Button
            size="xs"
            variant="quiet"
            className="ml-auto"
            disabled={busy}
            aria-label={`取消这一个只读子任务：${child.instruction.slice(0, 40)}`}
            onClick={() => void cancelOne()}
          >
            {busy ? '正在取消…' : '取消这一个'}
          </Button>
        ) : null}
      </p>
      <p className="mt-2 whitespace-pre-wrap text-ink">{child.instruction}</p>
      {child.result?.findings ? (
        <p className="mt-2 whitespace-pre-wrap border-t border-line-soft pt-2 text-ink-2">{child.result.findings}</p>
      ) : null}
      {truncated ? (
        <p className="mt-1 flex flex-wrap items-center gap-2 text-ink-3">
          <span>
            结论较长：上面是前 {child.result?.findings.length ?? 0} 字，共 {resultChars || '若干'} 字。
          </span>
          <Button
            size="xs"
            variant="quiet"
            disabled={reading}
            aria-expanded={fullText !== null}
            aria-controls={fullTextId}
            onClick={() => void readFull()}
          >
            {reading ? '正在读取…' : fullText === null ? '读取全文' : '收起全文'}
          </Button>
        </p>
      ) : null}
      {fullText !== null ? (
        <div id={fullTextId} className="mt-1 rounded-card border border-line bg-inset px-2 py-1">
          <p className="whitespace-pre-wrap text-ink" data-testid="child-run-full-text">
            {fullText}
          </p>
          {child.result?.result_sha256 ? (
            <p className="mt-1 break-all text-ink-3" data-testid="child-run-full-hash">
              内容摘要 sha256:{child.result.result_sha256}
            </p>
          ) : null}
        </div>
      ) : null}
      {readingFailure ? <p className="mt-1 text-red">{readingFailure}</p> : null}
      {child.result?.sources?.length ? (
        <p className="mt-1 text-ink-3">来源：{child.result.sources.join('、')}</p>
      ) : null}
      {child.result_version && Object.keys(child.result_version).length > 0 ? (
        <p className="mt-1 text-ink-3">
          版本：
          {Object.entries(child.result_version)
            .map(([ref, version]) => `${ref}@${version}`)
            .join('、')}
        </p>
      ) : null}
      {unverified.length > 0 ? (
        <div className="mt-1 text-ink-3" data-testid="child-run-unverified">
          <p>未核 / 缺项：</p>
          <ul className="ml-4 list-disc">
            {unverified.map((item, index) => (
              <li key={`${index}-${item}`}>{item}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {child.checked && child.checked.length > 0 ? (
        <p className="mt-1 break-all text-ink-3" data-testid="child-run-checked">
          已读：{child.checked
            .map((item) => item.ref || item.name || item.tool || item.artifact_ref || item.kind || '')
            .filter((item) => item)
            .slice(0, 8)
            .join('、')}
        </p>
      ) : null}
      {child.error_code ? <p className="mt-1 text-red">{childRunErrorLabel(child.error_code)}</p> : null}
      {failure ? <p className="mt-1 text-red">{failure}</p> : null}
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

  return (
    <section className="mt-2 rounded-card border border-line bg-surface" data-testid="child-runs">
      <button
        type="button"
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-ui text-ink-3"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="font-medium text-ink">只读子任务</span>
        <span>
          {children.length} 个
          {active.length > 0 ? ` · ${active.length} 个进行中` : ''}
        </span>
        <span className="ml-auto">{open ? '收起' : '展开'}</span>
      </button>
      {open ? (
        <ul id={listId} className="space-y-2 border-t border-line px-3 py-2">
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
          {active.length > 0 ? (
            <li>
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => void cancelAll()}>
                {busy ? '正在取消…' : '取消全部子任务'}
              </Button>
            </li>
          ) : null}
          {failure ? <li className="text-red">{failure}</li> : null}
        </ul>
      ) : null}
    </section>
  );
}
