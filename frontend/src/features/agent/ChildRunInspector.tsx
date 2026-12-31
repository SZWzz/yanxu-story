import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { InlineNotice } from '../../components/ui/InlineNotice';
import { cn } from '../../lib/utils';
import { cancelChildRun, cancelTurnChildRuns } from '../../services/agent';
import { useAgentStore } from '../../state/agent';
import { childTargetKey, useChildInspectorStore, type SelectedChildRunTarget } from '../../state/childInspector';
import { ChildConversation } from './ChildConversation';
import { childDisplayTitle, childThreads } from './childThreads';
import { useChildConversation } from './useChildConversation';
import { childDisplayStatus, childRunIsActive } from './ChildRuns';
import { creativeMemberStatus, creativeReport } from './CreativeTeamResult';

const statusStyles = {
  active: { dot: 'bg-orange', badge: 'bg-orange-tint text-orange' },
  warning: { dot: 'bg-orange', badge: 'bg-orange-tint text-orange' },
  success: { dot: 'bg-green', badge: 'bg-green-tint text-green' },
  cancelled: { dot: 'bg-ink-3', badge: 'bg-inset text-ink-3' },
  error: { dot: 'bg-red', badge: 'bg-red-tint text-red' },
};

export function ChildRunInspector({
  projectId,
  sessionId,
}: {
  projectId: string;
  sessionId: string;
}) {
  const selected = useChildInspectorStore((state) => state.selected);
  if (!selected || selected.projectId !== projectId || selected.sessionId !== sessionId) return null;
  return <ChildRunDetail key={childTargetKey(selected)} target={selected} />;
}

function ChildRunDetail({ target }: { target: SelectedChildRunTarget }) {
  const { projectId, sessionId, turnId, childRunId } = target;
  const turn = useAgentStore(state =>
    state.projectId === projectId ? state.streams[sessionId]?.projection.turns[turnId] : undefined);
  const openChild = useChildInspectorStore((state) => state.openChild);
  const closeChild = useChildInspectorStore((state) => state.closeChild);
  const { child, history, siblings, transcript, error: transcriptError, reload } = useChildConversation(target);
  const header = useRef<HTMLHeadingElement>(null);
  const transcriptLoading = !transcript && !transcriptError;
  const [cancelling, setCancelling] = useState<'one' | 'all' | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const prior = history.at(-2);
  const predecessorTarget = prior
    ? { projectId, sessionId, turnId: prior.turnId, childRunId: prior.child.child_run_id }
    : null;
  const threads = childThreads(siblings);
  const canCancelAll = threads.filter(({ child }) => childRunIsActive(child.status)).length >= 2;
  const active = child ? childRunIsActive(child.status) : false;
  const charged = active && typeof child?.progress?.charged === 'number'
    ? child.progress.charged
    : (child?.budget?.charged ?? child?.budget_used ?? 0);
  const granted = active && typeof child?.progress?.granted === 'number'
    ? child.progress.granted
    : (child?.budget?.granted ?? undefined);

  useEffect(() => {
    const previous = document.activeElement;
    header.current?.focus({ preventScroll: true });
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing) {
        closeChild();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      if (previous instanceof HTMLElement && previous.isConnected && document.activeElement === document.body) {
        previous.focus({ preventScroll: true });
      }
    };
  }, [closeChild]);

  if (!child) {
    return (
      <div
        role="complementary"
        aria-label="协作助手对话"
        data-testid="child-run-inspector"
        className="flex h-full flex-col bg-surface"
      >
        <div className="flex items-center justify-between border-b border-line px-4 py-3">
          <h2 className="text-ui font-semibold text-ink">协作助手对话</h2>
          <Button size="xs" variant="quiet" aria-label="收起协作助手详情" onClick={closeChild}>
            收起
          </Button>
        </div>
        <div className="p-4 text-meta text-ink-3">
          {transcriptLoading ? '正在同步协作助手对话…' : transcriptError || '当前对话中没有这项协作任务。'}
          {!transcriptLoading ? <Button size="sm" variant="quiet" onClick={reload}>重试</Button> : null}
        </div>
      </div>
    );
  }

  const thread = threads.find(row => row.child.child_run_id === childRunId);
  const root = thread?.root ?? child;
  const title = thread?.name ?? childDisplayTitle(root);
  const roleTitle = root.role?.trim() && root.subagent_type?.trim()
    ? `${title} · 类型：${root.subagent_type.trim()}` : title;
  const members = turn && creativeReport(turn)?.members;
  const member = members?.find(row => row.child_run_id === root.child_run_id);
  const memberInfo = member && [member.reason, member.provider, member.model].filter(Boolean).join(' · ');
  // An author's follow-up keeps the invitation metadata but has its own result.
  function statusFor(run: typeof root) {
    const receipt = members?.find(row => row.child_run_id === run.child_run_id);
    return receipt ? creativeMemberStatus(receipt.status) : childDisplayStatus(run);
  }
  const status = statusFor(child);
  const budgetSummary = granted !== undefined ? `${charged}/${granted} 次请求` : `${charged} 次请求`;
  const budgetTooltip = child.budget
    ? `已用 ${charged} / 获批 ${granted ?? child.budget.granted} 次请求${
        child.budget.limited_by_cap ? `（申请 ${child.budget.requested}，按上限批准）` : ''
      }`
    : `已用 ${charged} ${child.budget_unit === 'model_requests' ? '次请求' : child.budget_unit}`;
  async function handleCancel(scope: 'one' | 'all') {
    setCancelling(scope);
    setCancelError(null);
    const res = scope === 'all'
      ? await cancelTurnChildRuns(projectId, sessionId, turnId)
      : await cancelChildRun(projectId, sessionId, turnId, childRunId);
    setCancelling(null);
    if ('kind' in res) {
      setCancelError(res.detail || '取消失败。');
    } else {
      reload();
      void useAgentStore.getState().refreshSession(projectId, sessionId);
    }
  }

  return (
    <div
      role="complementary"
      aria-label="协作助手对话"
      data-testid="child-run-inspector"
      className="flex h-full min-h-0 flex-col bg-surface"
    >
      <div className="sticky top-0 z-10 shrink-0 border-b border-line bg-surface px-4 py-3">
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <span
              className={cn(
                'size-2 shrink-0 rounded-full',
                statusStyles[status.tone].dot,
                active && 'animate-pulse motion-reduce:animate-none',
              )}
              aria-hidden
            />
            <h2 ref={header} tabIndex={-1} className="truncate text-body font-semibold text-ink outline-none" title={roleTitle}>{title}</h2>
            <span
              className={cn(
                'shrink-0 rounded-chip px-1.5 py-0.5 text-meta font-medium',
                statusStyles[status.tone].badge,
              )}
            >
              {status.label}
            </span>
          </div>
          <Button size="xs" variant="quiet" aria-label="收起协作助手详情" onClick={closeChild}>
            收起
          </Button>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-2 text-meta">
          {child.profile === 'staged-collaboration' ? (
            <span className="rounded-chip bg-accent-tint px-1.5 py-0.5 font-medium text-accent-ink">草案</span>
          ) : null}
          {child.execution_mode === 'background' ? (
            <span className="rounded-chip bg-inset px-1.5 py-0.5 font-medium text-ink-2" title="在后台处理，完成后主对话会自动继续">后台</span>
          ) : null}
          {child.model_tier === 'fast' ? (
            <span className="rounded-chip bg-inset px-1.5 py-0.5 font-medium text-ink-2">快速</span>
          ) : null}
          {!child.author_followup && child.continued_from_child_run_id?.trim() ? (
            predecessorTarget ? (
              <button
                type="button"
                onClick={() => openChild(predecessorTarget, predecessorTarget.turnId === turnId ? siblings : [])}
                title={`跳转到前序任务 ${child.continued_from_child_run_id.trim()}`}
                className="rounded-chip bg-accent-tint px-1.5 py-0.5 font-medium text-accent-ink hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                接续 ↗
              </button>
            ) : (
              <span
                className="rounded-chip bg-inset px-1.5 py-0.5 font-medium text-ink-2"
                title={`接续任务 ${child.continued_from_child_run_id.trim()}`}
              >
                接续
              </span>
            )
          ) : null}
          {child.target_scope?.trim() ? (
            <span className="max-w-full truncate rounded-chip bg-inset px-1.5 py-0.5 text-ink-2" title={child.target_scope}>{child.target_scope}</span>
          ) : null}
          <span data-testid="child-run-budget" className="shrink-0 font-mono text-meta tabular-nums text-ink-2" title={budgetTooltip}>
            {budgetSummary}{child.budget?.limited_by_cap ? ' · 按上限' : ''}
          </span>
          {active ? (
            <Button
              size="xs"
              variant="quiet"
              className="ml-auto"
              disabled={cancelling !== null}
              onClick={() => void handleCancel('one')}
            >
              {cancelling === 'one' ? '取消中…' : '取消'}
            </Button>
          ) : null}
          {canCancelAll ? (
            <Button size="xs" variant="quiet" disabled={cancelling !== null} onClick={() => void handleCancel('all')}>
              {cancelling === 'all' ? '正在取消…' : '取消全部子任务'}
            </Button>
          ) : null}
        </div>
        {memberInfo ? <p className="mt-1 text-meta text-ink-2 [overflow-wrap:anywhere]">{memberInfo}</p> : null}

        {transcriptError ? (
          <div className="mt-2 flex items-center gap-1 text-meta text-ink-2">
            <span role="alert">{transcriptError}</span>
            <Button size="xs" variant="quiet" onClick={reload}>重试</Button>
          </div>
        ) : null}
        {cancelError ? (
          <InlineNotice tone="error" role="alert" compact className="mt-2">
            {cancelError}
          </InlineNotice>
        ) : null}

        {threads.length >= 2 ? (
          <div
            aria-label="切换本轮协作助手"
            className="mt-2 flex gap-1 overflow-x-auto pb-1"
          >
            {threads.map(({ child: sibling, name }) => {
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
                    }, siblings)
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
                      statusStyles[statusFor(sibling).tone].dot,
                      childRunIsActive(sibling.status) && 'animate-pulse motion-reduce:animate-none',
                    )}
                    aria-hidden
                  />
                  <span className="max-w-28 truncate" title={name}>{name}</span>
                </button>
              );
            })}
          </div>
        ) : null}
      </div>
      <ChildConversation target={target} history={history} siblings={siblings} transcript={transcript} />
    </div>
  );
}
