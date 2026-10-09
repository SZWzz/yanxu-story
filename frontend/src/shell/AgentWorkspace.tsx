import { useCallback, useEffect, useState } from 'react';

import { Composer } from '../features/agent/Composer';
import { Timeline } from '../features/agent/Timeline';
import { cn } from '../lib/utils';
import { StoryPanel } from '../features/story/StoryPanel';
import { StoryGraphWorkspace } from '../features/graph/StoryGraphWorkspace';
import { DeliveryPanel } from '../features/delivery/DeliveryPanel';
import { BlueprintWorkspace } from '../features/blueprint/BlueprintWorkspace';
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
  onOpenBlueprint,
  browsedChapterId = null,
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
  /** 从任务面板深链到某一章的蓝图（B13）。 */
  onOpenBlueprint?: (chapterId: string) => void;
  /** 空态那一颗「新建对话」用的就是它（和轨道分组头里那个 ＋ 是同一个动作）。 */
  onNewTask?: () => void;
  /** 蓝图面此刻浏览的那一章（B10）：与任务绑定的章不同时，Composer 会先让作者选。 */
  browsedChapterId?: string | null;
}) {
  const loadArtifacts = useArtifactsStore((state) => state.load);
  const [taskContextOpen, setTaskContextOpen] = useState(false);
  const [taskContextMounted, setTaskContextMounted] = useState(false);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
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
      className={cn(
        'flex h-full min-w-0 flex-col overflow-hidden',
        workspaceSection === 'task'
          ? 'gap-2 rounded-window bg-surface p-3 pb-4 shadow-figma-workspace'
          : 'gap-0 bg-transparent p-0',
      )}
    >
      {/* 门禁用的"外壳就绪"标记：画面上看不到它，也不占页头那一行的高度。
          它跟着**工作区**走，不是跟着页头走 —— 工作面（故事资料/交付）没有页头，
          但量具照样得知道外壳已就绪。 */}
      <span data-testid="workspace-status" className="sr-only">
        项目 {projectId}
      </span>
      {/* 页头（Figma 101/102）：只有任务名（有任务时）与两个动作 —— 文稿 / 更多。
          应用名、项目 id、「多目标任务」都从这一行拿掉：前两个是轨道那一格的读数，
          第三个收进「更多」。
          Figma 204/205 的中栏里没有这一行（那两帧只有左栏＋中栏，中栏自带页头），
          所以工作面不画它：文稿入口在轨道那一格，交付/故事资料不需要它。 */}
      {workspaceSection === 'task' ? (
      <header className="flex h-7 shrink-0 items-center gap-3">
        {taskTitle !== null ? (
          // `min-w-0` 是必需的：flex 子项默认不肯缩到内容宽度以下，长任务名会把
          // 390px 的视口撑出横向滚动（narrow-faces 那条量具量的就是这个）。
          <h1 className="min-w-0 shrink truncate text-display font-semibold">
            {taskTitle.trim() || '未命名任务'}
          </h1>
        ) : null}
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
              className="absolute top-8 right-0 z-30 w-40 rounded-control border border-line bg-surface p-1 shadow-overlay"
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
                className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
              >
                {taskContextOpen ? '收起多目标任务' : '多目标任务'}
              </button>
              {sessionId ? (
                <button
                  type="button"
                  role="menuitem"
                  aria-pressed={diagnosticsOpen}
                  onClick={() => {
                    setDiagnosticsOpen((open) => !open);
                    setMoreOpen(false);
                  }}
                  className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
                >
                  {diagnosticsOpen ? '收起技术诊断' : '技术诊断'}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </header>
      ) : null}

      {/* 阅读列：正文与输入区共享同一条居中的宽度上限，且**所有界面状态都从这里长出去** ——
          之前没有会话时 Timeline 提前返回一个不生长的 <p>，输入区就跟着浮到页面上四分之一处
          （F01 实测：空态距底 594px，工作态 20px，跳 604px）。 */}
      <div
        className={cn(
          'mx-auto flex min-h-0 w-full flex-1 flex-col',
          // 故事资料/交付/蓝图不走阅读列：Figma 204 是铺满工作区的两栏，205 是一张宽卡；
          // 蓝图是项目级规划面，同样铺满。
          workspaceSection === 'story' || workspaceSection === 'delivery' || workspaceSection === 'blueprint'
            ? 'max-w-none gap-0'
            : 'max-w-[var(--reading-max)] gap-2',
        )}
      >
        {taskContextMounted ? (
          <div hidden={!taskContextOpen} className="max-h-[42%] shrink-0 overflow-y-auto">
            <TaskContextPanel projectId={projectId} sessionId={sessionId} />
          </div>
        ) : null}
        {workspaceSection === 'story' ? (
          <StoryPanel projectId={projectId} />
        ) : workspaceSection === 'blueprint' ? (
          <BlueprintWorkspace projectId={projectId} sessionId={sessionId} onOpenDocument={openChapterDocument} onOpenStory={onWorkspaceSelect} />
        ) : workspaceSection === 'delivery' ? (
          <DeliveryPanel projectId={projectId} onOpenDocument={openChapterDocument} onOpenBlueprint={onOpenBlueprint} />
        ) : sessionId === null ? (
          // 空态（Figma 101）：居中、图标底 48×48、一句「还没有对话」与一颗新建按钮。
          <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center">
            <span aria-hidden className="grid size-12 place-items-center rounded-card bg-hover-2 text-ink-2">
              <TextSquare className="size-[22px]" />
            </span>
            <p className="text-title font-semibold">还没有对话</p>
            <p className="max-w-[42ch] text-ui text-ink-2">
              左侧是这个项目的全部对话，也可以直接新建一个。
            </p>
            {onNewTask ? (
              <button
                type="button"
                onClick={onNewTask}
                className="mt-1 inline-flex h-8 items-center gap-2 rounded-full bg-ink px-3.5 text-ui text-surface hover:opacity-90"
              >
                <Plus className="size-4" aria-hidden />
                新建对话
              </button>
            ) : null}
          </div>
        ) : (
          <Timeline
            projectId={projectId}
            sessionId={sessionId}
            diagnosticsOpen={diagnosticsOpen}
            onDiagnosticsOpenChange={setDiagnosticsOpen}
            hideDiagnosticsTrigger
          />
        )}
        {/* 输入区只属于"对话"这一面。Figma 204/205/214 那三帧的工作面里只有
            左栏与中栏，没有输入区 —— 在故事资料或交付上写小说是没有意义的一件事。 */}
        {workspaceSection === 'task' ? (
          <Composer
            projectId={projectId}
            sessionId={sessionId}
            onOpenSettings={onOpenSettings}
            onOpenDocument={openChapterDocument}
            onOpenBlueprint={onOpenBlueprint}
            onSessionCreated={onSelectTask}
            browsedChapterId={browsedChapterId}
            onSelectTask={onSelectTask}
          />
        ) : null}
      </div>
    </section>
  );
}
