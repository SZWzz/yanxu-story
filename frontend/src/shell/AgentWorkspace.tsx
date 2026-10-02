import { useCallback, useEffect, useState } from 'react';

import { Composer } from '../features/agent/Composer';
import { Timeline } from '../features/agent/Timeline';
import { cn } from '../lib/utils';
import { StoryPanel } from '../features/story/StoryPanel';
import { StoryGraphWorkspace } from '../features/graph/StoryGraphWorkspace';
import { DeliveryPanel } from '../features/delivery/DeliveryPanel';
import { TaskContextPanel } from '../features/agent/TaskContextPanel';
import { Button } from '../components/ui/Button';
import { MoreHoriz, NavArrowDown, Plus, TextSquare } from 'iconoir-react';
import { useArtifactsStore } from '../state/artifacts';
import { useDocumentsStore } from '../state/documents';
import { useSettingsStore } from '../state/settings';
import { useStoryStore } from '../state/story';
import type { AppConfig } from '../services/config';
import type { WorkspaceSection } from '../domain/workspace';

/**
 * The centre pane. It lays out the transcript and the composer; it never scrolls or
 * focuses in response to arriving events, because a new Agent message must not steal
 * the author's caret or scroll position (main plan §3.2).
 */
export function AgentWorkspace({
  config,
  projectId,
  sessionId,
  taskTitle,
  workspaceSection,
  onOpenDocuments,
  onSelectTask,
  onOpenSettings,
  onWorkspaceSelect,
  onNewTask,
}: {
  config: AppConfig;
  projectId: string;
  sessionId: string | null;
  taskTitle: string | null;
  workspaceSection: WorkspaceSection;
  onOpenDocuments: () => void;
  onSelectTask: (taskId: string) => void;
  onOpenSettings: () => void;
  onWorkspaceSelect: (section: WorkspaceSection) => void;
  /** 空态那一颗「新建对话」用的就是它（和轨道分组头里那个 ＋ 是同一个动作）。 */
  onNewTask?: () => void;
}) {
  const loadArtifacts = useArtifactsStore((state) => state.load);
  const [taskContextOpen, setTaskContextOpen] = useState(false);
  const [taskContextMounted, setTaskContextMounted] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const openChapterDocument = useCallback((path: string) => {
    useDocumentsStore.getState().requestOpenPath(path);
    onOpenDocuments();
  }, [onOpenDocuments]);
  useEffect(() => {
    if (!sessionId) return;
    void loadArtifacts(projectId, sessionId);
  }, [projectId, sessionId, loadArtifacts]);
  useEffect(() => {
    // 输入区那一格模型摘要要有真话可说：设置面在项目就绪时读一次，
    // 而不是等作者打开设置面板才读（那时输入区已经说了半天的「未配置模型」）。
    void useSettingsStore.getState().load(projectId);
  }, [projectId]);

  // 图谱是整块工作面，不是“对话列里多一点内容”：它自己带页头、工具条和图布，
  // 并且不开输入区 —— 在图谱上写小说是没有意义的一件事。
  if (workspaceSection === 'graph') {
    return (
      <section aria-label="当前工作区" className="flex h-full min-w-0 flex-col overflow-hidden">
        <StoryGraphWorkspace
          projectId={projectId}
          projectName={config.name}
          onOpenEntity={(entityId) => {
            // 打开动作的所有者仍是故事资料面：这里只挂上请求，然后把工作面切过去。
            useStoryStore.getState().requestEntityOpen(entityId);
            onWorkspaceSelect('story');
          }}
        />
      </section>
    );
  }

  return (
    <section
      aria-label="当前任务对话"
      className="flex h-full min-w-0 flex-col gap-3 overflow-hidden p-4"
    >
      {/* 页头（Figma 101/102）：只有任务名（有任务时）与两个动作 —— 文稿 / 更多。
          应用名、项目 id、「多目标任务」都从这一行拿掉：前两个是轨道那一格的读数，
          第三个收进「更多」。 */}
      <header className="flex h-7 shrink-0 items-center gap-3">
        {taskTitle ? (
          // `min-w-0` 是必需的：flex 子项默认不肯缩到内容宽度以下，长任务名会把
          // 390px 的视口撑出横向滚动（narrow-faces 那条量具量的就是这个）。
          <h1 className="min-w-0 shrink truncate text-[15px] font-semibold">{taskTitle}</h1>
        ) : null}
        {/* 门禁用的“外壳就绪”标记：画面上看不到它，也不占据页头那一行的高度。 */}
        <span data-testid="workspace-status" className="sr-only">
          项目 {projectId}
        </span>
        <span className="flex-1" />
        <Button
          variant="quiet"
          size="sm"
          /* `shrink-0 whitespace-nowrap`：窄屏下这一格不许被挤成两行 ——
             设计 203 里它是 71×27 的一格，标题才负责收着。 */
          className="shrink-0 rounded-full whitespace-nowrap"
          aria-label="打开文稿"
          onClick={onOpenDocuments}
        >
          文稿
          <NavArrowDown className="size-3 rotate-90" aria-hidden />
        </Button>
        <div className="relative">
          <Button
            variant="quiet"
            size="xs"
            aria-label="更多"
            aria-expanded={moreOpen}
            aria-haspopup="menu"
            onClick={() => setMoreOpen((open) => !open)}
          >
            <MoreHoriz className="size-4" aria-hidden />
          </Button>
          {moreOpen ? (
            <div
              role="menu"
              aria-label="更多"
              className="absolute top-8 right-0 z-30 w-40 rounded-lg border border-line bg-surface p-1 shadow-overlay"
            >
              <button
                type="button"
                role="menuitem"
                aria-pressed={taskContextOpen}
                onClick={() => {
                  setTaskContextOpen((open) => !open);
                  setTaskContextMounted(true);
                  setMoreOpen(false);
                }}
                className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-[12px] text-ink-2 hover:bg-hover hover:text-ink"
              >
                {taskContextOpen ? '收起多目标任务' : '多目标任务'}
              </button>
            </div>
          ) : null}
        </div>
      </header>

      {/* 阅读列：正文与输入区共享同一条居中的宽度上限，且**所有界面状态都从这里长出去** ——
          之前没有会话时 Timeline 提前返回一个不生长的 <p>，输入区就跟着浮到页面上四分之一处
          （F01 实测：空态距底 594px，工作态 20px，跳 604px）。 */}
      <div
        className={cn(
          'mx-auto flex min-h-0 w-full flex-1 flex-col gap-3',
          // 故事资料与交付不走阅读列：Figma 204 是铺满工作区的两栏，205 是一张宽卡。
          workspaceSection === 'story' || workspaceSection === 'delivery'
            ? 'max-w-none'
            : 'max-w-[var(--reading-max)]',
        )}
      >
        {taskContextMounted ? (
          <div hidden={!taskContextOpen} className="max-h-[42%] shrink-0 overflow-y-auto">
            <TaskContextPanel projectId={projectId} sessionId={sessionId} />
          </div>
        ) : null}
        {workspaceSection === 'story' ? (
          <StoryPanel projectId={projectId} />
        ) : workspaceSection === 'delivery' ? (
          <DeliveryPanel projectId={projectId} onOpenDocument={openChapterDocument} />
        ) : sessionId === null ? (
          // 空态（Figma 101）：居中、图标底 48×48、一句「还没有对话」与一颗新建按钮。
          <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center">
            <span aria-hidden className="grid size-12 place-items-center rounded-xl bg-hover-2 text-ink-2">
              <TextSquare className="size-[22px]" />
            </span>
            <p className="text-[15px] font-semibold">还没有对话</p>
            <p className="max-w-[42ch] text-[12px] text-ink-2">
              左侧是这个项目的全部对话，也可以直接新建一个。
            </p>
            {onNewTask ? (
              <button
                type="button"
                onClick={onNewTask}
                className="mt-1 inline-flex h-8 items-center gap-1.5 rounded-full bg-ink px-3.5 text-[13px] text-surface hover:opacity-90"
              >
                <Plus className="size-4" aria-hidden />
                新建对话
              </button>
            ) : null}
          </div>
        ) : (
          <Timeline projectId={projectId} sessionId={sessionId} />
        )}
        <Composer
          projectId={projectId}
          sessionId={sessionId}
          onOpenSettings={onOpenSettings}
          onOpenDocument={openChapterDocument}
          onSessionCreated={onSelectTask}
        />
      </div>
    </section>
  );
}
