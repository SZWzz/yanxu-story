import { useState } from 'react';

import { Button } from '../../components/ui/Button';
import { cancelTurnChildRuns } from '../../services/agent';
import type { AgentChildRunView } from '../../domain/agentStream';
import { cn } from '../../lib/utils';

/**
 * 这一回合名下的只读子任务（HA05）：可折叠的状态、结果与取消入口。
 *
 * 作者语义（2026-10-17）：模型或作者显式委派只读分析，父子关系由服务端创建；孩子不能写正典、
 * 改权限、执行命令，也不能再委派。所以这一块只呈现事实：它在做什么、做到哪一步、结论是什么、
 * 用了多少额度 —— 需要作者决策的东西一件都不在这里（正典写入仍走原有审批卡）。
 */

const STATUS_LABEL: Record<string, string> = {
  planned: '已登记，等待执行',
  running: '正在分析',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
  outcome_unknown: '结果未知',
};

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

/** 只有还在等/在跑的孩子才谈得上取消；终态给取消按钮等于让作者点一个不会发生的事。 */
export function childRunIsActive(status: string): boolean {
  return status === 'planned' || status === 'running';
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
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  if (children.length === 0) return null;

  const active = children.filter((child) => childRunIsActive(child.status));

  async function cancel() {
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
    <section className="mt-2 rounded-lg border border-border/70 bg-surface/60" data-testid="child-runs">
      <button
        type="button"
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-muted-foreground"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="font-medium text-foreground">只读子任务</span>
        <span>
          {children.length} 个
          {active.length > 0 ? ` · ${active.length} 个进行中` : ''}
        </span>
        <span className="ml-auto">{open ? '收起' : '展开'}</span>
      </button>
      {open ? (
        <ul className="space-y-2 border-t border-border/60 px-3 py-2">
          {children.map((child) => (
            <li key={child.child_run_id} className="text-xs" data-testid="child-run">
              <p className="flex items-center gap-2">
                <span
                  className={cn(
                    'rounded px-1.5 py-0.5',
                    child.status === 'succeeded' && 'bg-emerald-500/10 text-emerald-700',
                    childRunIsActive(child.status) && 'bg-amber-500/10 text-amber-700',
                    (child.status === 'failed' || child.status === 'outcome_unknown') &&
                      'bg-rose-500/10 text-rose-700',
                    child.status === 'cancelled' && 'bg-muted text-muted-foreground',
                  )}
                >
                  {childRunStatusLabel(child.status)}
                </span>
                <span className="text-muted-foreground">
                  额度 {child.budget_used} / {child.budget_reserved} {child.budget_unit === 'model_requests' ? '次请求' : child.budget_unit}
                </span>
              </p>
              <p className="mt-1 whitespace-pre-wrap text-foreground">{child.instruction}</p>
              {child.result?.findings ? (
                <p className="mt-1 whitespace-pre-wrap text-muted-foreground">{child.result.findings}</p>
              ) : null}
              {child.result?.truncated ? (
                <p className="mt-1 text-muted-foreground">（结论较长，这里显示的是前一段。）</p>
              ) : null}
              {child.result?.sources?.length ? (
                <p className="mt-1 text-muted-foreground">来源：{child.result.sources.join('、')}</p>
              ) : null}
              {child.result_version && Object.keys(child.result_version).length > 0 ? (
                <p className="mt-1 text-muted-foreground">
                  版本：
                  {Object.entries(child.result_version)
                    .map(([ref, version]) => `${ref}@${version}`)
                    .join('、')}
                </p>
              ) : null}
              {child.error_code ? (
                <p className="mt-1 text-rose-700">{child.error_code}</p>
              ) : null}
            </li>
          ))}
          {active.length > 0 ? (
            <li>
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => void cancel()}>
                {busy ? '正在取消…' : '取消子任务'}
              </Button>
            </li>
          ) : null}
          {failure ? <li className="text-rose-700">{failure}</li> : null}
        </ul>
      ) : null}
    </section>
  );
}
