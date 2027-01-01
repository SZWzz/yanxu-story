import { useEffect, useState } from 'react';
import { Book, GitCommit, Label, Page } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import { BlueprintTab } from './BlueprintTab';
import { CanonTab } from './CanonTab';
import { ProposalsTab } from './ProposalsTab';
import { ProseTab } from './ProseTab';

/**
 * 版本管理（2026-12-11）。
 *
 * 三个标签，三件不同的事：
 * - 正典检查点：结构化状态的快照。恢复只回退正典，不动正文、修订链与提案。
 * - 正文版本：一章的修订链。恢复会写回文件并产生一条新修订。
 * - 蓝图版本：每个 scope 的采用版本。恢复按那一版内容新增一个采用版本。
 *
 * 三者分开是因为它们的"恢复"动的东西不一样；混在一个按钮里，一次误点就会覆盖
 * 作者正在写的东西。
 */

type Tab = 'canon' | 'prose' | 'blueprint' | 'proposals';

const TABS: { id: Tab; label: string; icon: typeof GitCommit }[] = [
  { id: 'canon', label: '设定版本', icon: GitCommit },
  { id: 'prose', label: '正文版本', icon: Page },
  { id: 'blueprint', label: '蓝图版本', icon: Book },
  { id: 'proposals', label: '提案与盘点', icon: Label },
];

export function VersionWorkspace({
  projectId,
  onClose,
  onOpenBlueprint,
  onSelectTask,
  onContinueWorkflow,
  initialTab = 'canon',
  initialProposalsView = 'proposals',
  initialProposalId = null,
  navigationToken,
  docked = false,
}: {
  projectId: string;
  onClose: () => void;
  /** 「以此提案编辑」：把提案复制成工作副本，再跳到蓝图工作区。 */
  onOpenBlueprint?: (scopeKey: string) => void;
  onSelectTask?: (sessionId: string) => void;
  onContinueWorkflow?: (prompt: string) => void;
  initialTab?: Tab;
  initialProposalsView?: 'proposals' | 'workflows';
  initialProposalId?: string | null;
  navigationToken?: number;
  docked?: boolean;
}) {
  const [tab, setTab] = useState<Tab>(initialTab);
  useEffect(() => {
    setTab(initialTab);
  }, [initialTab, navigationToken]);

  return (
    <div className="@container flex h-full min-h-0 flex-col bg-surface" data-testid="version-workspace">
      <header className={cn(
        'flex min-h-14 shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line-soft bg-surface px-5 py-2',
        docked && 'min-h-10 gap-x-2 px-3 py-1.5',
      )}>
        <h1 className={docked ? 'sr-only' : 'shrink-0 whitespace-nowrap text-display font-semibold tracking-tight text-ink'}>版本管理</h1>
        <div
          className={cn(
            'flex max-w-full min-w-0 items-center gap-1 rounded-control bg-inset p-0.5 @max-md:w-full @max-md:gap-0 @max-[320px]:grid @max-[320px]:grid-cols-2',
            docked ? 'w-full' : '@max-md:order-last',
          )}
          role="tablist"
          aria-label="版本管理视图"
        >
          {TABS.map((item, index) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                tabIndex={active ? 0 : -1}
                aria-selected={active}
                data-testid={`version-tab-${item.id}`}
                onClick={() => setTab(item.id)}
                onKeyDown={(event) => {
                  const nextIndex =
                    event.key === 'ArrowRight'
                      ? (index + 1) % TABS.length
                      : event.key === 'ArrowLeft'
                        ? (index - 1 + TABS.length) % TABS.length
                        : event.key === 'Home'
                          ? 0
                          : event.key === 'End'
                            ? TABS.length - 1
                            : -1;
                  if (nextIndex < 0) return;
                  event.preventDefault();
                  const nextTab = TABS[nextIndex];
                  setTab(nextTab.id);
                  const sibling = event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[nextIndex];
                  sibling?.focus();
                }}
                className={cn(
                  'flex shrink-0 items-center justify-center gap-1 rounded-control text-ui whitespace-nowrap focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
                  'min-h-8 grow px-1.5 @max-md:text-meta @md:px-2.5 pointer-coarse:min-h-11',
                  active ? 'bg-surface text-ink shadow-btn' : 'text-ink-2 hover:bg-hover',
                )}
              >
                <Icon width={13} height={13} aria-hidden="true" className="hidden @md:block" />
                {item.label}
              </button>
            );
          })}
        </div>
        {!docked ? (
          <Button size="sm" variant="quiet" className="ml-auto h-8 shrink-0 rounded-control! bg-field px-3.5 text-ui text-ink-2 shadow-none hover:bg-hover" onClick={onClose}>
            返回工作区
          </Button>
        ) : null}
      </header>
      <div className="min-h-0 flex-1">
        {tab === 'canon' ? <CanonTab key={projectId} projectId={projectId} /> : null}
        {tab === 'prose' ? <ProseTab key={projectId} projectId={projectId} /> : null}
        {tab === 'blueprint' ? <BlueprintTab key={JSON.stringify([projectId, navigationToken])} projectId={projectId} onOpenBlueprint={onOpenBlueprint} /> : null}
        {tab === 'proposals' ? (
          <ProposalsTab
            key={JSON.stringify([projectId, navigationToken])}
            projectId={projectId}
            onOpenBlueprint={onOpenBlueprint}
            onSelectTask={onSelectTask}
            initialView={initialProposalsView}
            targetProposalId={initialProposalId}
            targetToken={navigationToken}
            onContinueWorkflow={onContinueWorkflow}
          />
        ) : null}
      </div>
    </div>
  );
}
