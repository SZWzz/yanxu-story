import { useCallback, useEffect, useRef, useState } from 'react';
import { SidebarNav, type SidebarTask } from '../components/ui/SidebarNav';
import { DocumentDock } from './DocumentDock';
import { AgentWorkspace } from './AgentWorkspace';
import { SettingsPanel } from '../features/settings/SettingsPanel';
import { useAgentStream } from '../features/agent/useAgentStream';
import { useLayoutStore } from '../state/layout';
import { LAYOUT, conversationWidth, mainWidth } from '../domain/layout';
import type { WorkspaceSection } from '../domain/workspace';
import type { ArchiveFilter } from '../services/agent';
import type { AppConfig } from '../services/config';

/**
 * Three-pane shell: project/task rail, agent conversation, document workspace.
 *
 * All layout state lives in `state/layout` (one owner, per project) so a
 * maximize, a collapse or a remount cannot lose the author's arrangement.
 */
export function ProjectShell({
  config,
  projectId,
  tasks,
  selectedTaskId,
  searchValue,
  onSearchChange,
  archive = 'active',
  onArchiveChange,
  tasksLoading = false,
  tasksError = null,
  hasMoreTasks = false,
  loadingMoreTasks = false,
  onLoadMoreTasks,
  onSelectTask,
  onNewTask,
}: {
  config: AppConfig;
  projectId: string;
  tasks: readonly SidebarTask[];
  selectedTaskId: string | null;
  searchValue: string;
  onSearchChange: (value: string) => void;
  archive?: ArchiveFilter;
  onArchiveChange?: (value: ArchiveFilter) => void;
  tasksLoading?: boolean;
  tasksError?: string | null;
  hasMoreTasks?: boolean;
  loadingMoreTasks?: boolean;
  onLoadMoreTasks?: () => void;
  onSelectTask: (taskId: string) => void;
  onNewTask: () => void;
}) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [workspaceSection, setWorkspaceSection] = useState<WorkspaceSection>('task');
  const sidebarCollapsed = useLayoutStore((state) => state.sidebarCollapsed);
  const sidebarIsDrawer = useLayoutStore((state) => state.sidebarIsDrawer);
  const dockOpen = useLayoutStore((state) => state.dockOpen);
  const dockWidthPx = useLayoutStore((state) => state.dockWidthPx);
  const mode = useLayoutStore((state) => state.mode);
  const pane = useLayoutStore((state) => state.pane);
  const viewportWidth = useLayoutStore((state) => state.viewportWidth);
  const setViewport = useLayoutStore((state) => state.setViewport);
  const setDockWidth = useLayoutStore((state) => state.setDockWidth);
  const resizeDockBy = useLayoutStore((state) => state.resizeDockBy);
  const setSidebarCollapsed = useLayoutStore((state) => state.setSidebarCollapsed);
  const openDock = useLayoutStore((state) => state.openDock);
  const closeDock = useLayoutStore((state) => state.closeDock);
  const toggleDockMaximized = useLayoutStore((state) => state.toggleDockMaximized);
  const showTaskPane = useLayoutStore((state) => state.showTaskPane);
  const showDocumentPane = useLayoutStore((state) => state.showDocumentPane);

  const [dragging, setDragging] = useState(false);
  const regionRef = useRef<HTMLDivElement>(null);
  const settingsRef = useRef<HTMLElement>(null);
  /** 弹层关掉之后焦点要回到打开它的那个控件，否则键盘作者得从头 Tab 一遍才能继续干活。 */
  const settingsOpener = useRef<HTMLElement | null>(null);

  function openSettings() {
    settingsOpener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setSettingsOpen(true);
  }

  function closeSettings() {
    setSettingsOpen(false);
    settingsOpener.current?.focus();
    settingsOpener.current = null;
  }

  useEffect(() => {
    if (!settingsOpen) return;
    settingsRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeSettings();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [settingsOpen]);

  const activateWorkspace = useCallback(
    (section: WorkspaceSection) => {
      setWorkspaceSection(section);
      const layout = useLayoutStore.getState();
      if (layout.mode === 'maximized') toggleDockMaximized();
      else if (layout.mode === 'single-pane' && layout.pane === 'document') showTaskPane();
      // 选中的工作区需要可见：从窄屏抽屉进入资料/交付后收起遮挡正文的抽屉。
      if (layout.sidebarIsDrawer) setSidebarCollapsed(true);
    },
    [setSidebarCollapsed, showTaskPane, toggleDockMaximized],
  );

  const selectTask = useCallback(
    (taskId: string) => {
      onSelectTask(taskId);
      activateWorkspace('task');
    },
    [activateWorkspace, onSelectTask],
  );

  const createTask = useCallback(() => {
    activateWorkspace('task');
    onNewTask();
  }, [activateWorkspace, onNewTask]);

  // The connection is owned here rather than inside the conversation pane: maximising
  // the document workspace unmounts that pane, and an author who is reading a file
  // mid-turn must not lose the stream they are waiting on.
  useAgentStream(projectId, selectedTaskId);

  useEffect(() => {
    const node = regionRef.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      const box = entry.contentRect;
      setViewport(Math.round(box.width), Math.round(box.height));
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [setViewport]);

  const startDrag = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (event.button !== 0) return;
      const node = event.currentTarget;
      node.setPointerCapture(event.pointerId);
      setDragging(true);

      const move = (moveEvent: PointerEvent) => {
        const bounds = regionRef.current?.getBoundingClientRect();
        if (!bounds) return;
        // The dock is right-anchored, so dragging left widens it.
        setDockWidth(bounds.right - moveEvent.clientX);
      };
      const stop = () => {
        node.removeEventListener('pointermove', move);
        node.removeEventListener('pointerup', stop);
        node.removeEventListener('pointercancel', stop);
        if (node.hasPointerCapture(event.pointerId)) node.releasePointerCapture(event.pointerId);
        setDragging(false);
      };
      node.addEventListener('pointermove', move);
      node.addEventListener('pointerup', stop);
      node.addEventListener('pointercancel', stop);
    },
    [setDockWidth],
  );

  // One decision table, so the render below cannot drift out of sync with the mode.
  // A single-pane layout must show exactly one face: rendering both let the dock's
  // fixed width push the conversation off screen.
  const showDock =
    dockOpen &&
    (mode === 'split' ||
      mode === 'maximized' ||
      (mode === 'single-pane' && pane === 'document'));
  const showTask =
    mode === 'single-pane'
      ? pane === 'task'
      : mode === 'maximized'
        ? false
        : !dockOpen || mode === 'split';
  const showSeparator = mode === 'split' && showDock;

  const selected = tasks.find((task) => task.id === selectedTaskId) ?? null;
  // The panes divide what is left after the rail, not the whole window — and a rail that
  // floats as a drawer takes nothing at all.
  const roomPx = mainWidth(viewportWidth, sidebarCollapsed || sidebarIsDrawer);
  const maxDock = Math.max(LAYOUT.dockMinPx, roomPx - LAYOUT.conversationMinPx);

  return (
    <div
      ref={regionRef}
      data-resizing={dragging ? 'true' : 'false'}
      className="flex h-dvh bg-canvas text-ink"
    >
      {/* 窄窗口里展开侧栏是一层浮起来的抽屉：240px 栏 + 360px 正文放不下 390px 的窗口
          （F01 量到那一档本来就有 6px 页面级横溢）。点遮罩收起，作者永远有一条出路。 */}
      {sidebarIsDrawer ? (
        <button
          type="button"
          aria-label="关闭任务侧栏"
          onClick={() => setSidebarCollapsed(true)}
          className="fixed inset-0 z-20 bg-canvas/70"
        />
      ) : null}
      <div
        data-rail-mode={sidebarIsDrawer ? 'drawer' : 'inline'}
        className={
          sidebarIsDrawer
            ? 'fixed inset-y-0 left-0 z-30 w-60 shadow-overlay'
            : `shrink-0 overflow-hidden ${sidebarCollapsed ? 'w-9' : 'w-60'}`
        }
      >
        <SidebarNav
          projectName={config.name}
          tasks={tasks}
          selectedTaskId={selectedTaskId}
          collapsed={sidebarCollapsed}
          workspaceSection={workspaceSection}
          onWorkspaceSelect={activateWorkspace}
          onCollapsedChange={setSidebarCollapsed}
          onSelectTask={selectTask}
          onNewTask={createTask}
          onOpenDocuments={openDock}
          onOpenSettings={openSettings}
          searchValue={searchValue}
          onSearchChange={onSearchChange}
          archive={archive}
          onArchiveChange={onArchiveChange}
          loading={tasksLoading}
          error={tasksError}
          hasMore={hasMoreTasks}
          loadingMore={loadingMoreTasks}
          onLoadMore={onLoadMoreTasks}
        />
      </div>

      <div className="flex min-w-0 flex-1 gap-2">
        {showTask && (
          <div
            className="min-w-0 flex-1"
            style={
              mode === 'split' ? { maxWidth: conversationWidth(roomPx, dockWidthPx) } : undefined
            }
          >
            <AgentWorkspace
              config={config}
              projectId={projectId}
              sessionId={selectedTaskId}
              taskTitle={selected?.title ?? null}
              workspaceSection={workspaceSection}
              onOpenDocuments={openDock}
              onSelectTask={onSelectTask}
              onOpenSettings={openSettings}
            />
          </div>
        )}

        {showSeparator && (
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="调整文稿工作区宽度"
            aria-valuenow={dockWidthPx}
            aria-valuemin={LAYOUT.dockMinPx}
            aria-valuemax={maxDock}
            tabIndex={0}
            onPointerDown={startDrag}
            onKeyDown={(event) => {
              // Arrow keys follow the dock's geometry: left grows, right shrinks.
              if (event.key === 'ArrowLeft') {
                event.preventDefault();
                resizeDockBy(LAYOUT.resizeStepPx);
              } else if (event.key === 'ArrowRight') {
                event.preventDefault();
                resizeDockBy(-LAYOUT.resizeStepPx);
              } else if (event.key === 'Home') {
                event.preventDefault();
                setDockWidth(LAYOUT.dockMinPx);
              } else if (event.key === 'End') {
                event.preventDefault();
                setDockWidth(maxDock);
              }
            }}
            className="w-2 shrink-0 cursor-col-resize touch-none rounded-full bg-line hover:bg-line-strong"
          />
        )}

        {showDock && (
          <div
            className="min-w-0 shrink-0"
            style={{ width: mode === 'maximized' ? '100%' : dockWidthPx }}
          >
            <DocumentDock
              projectId={projectId}
              autosaveDelayMs={config.autosaveDelayMs}
              maximized={mode === 'maximized'}
              onToggleMaximize={toggleDockMaximized}
              onClose={closeDock}
            />
          </div>
        )}

        {mode === 'single-pane' && dockOpen && (
          <nav aria-label="工作面切换" className="absolute bottom-4 left-1/2 flex -translate-x-1/2 gap-2">
            <button
              type="button"
              onClick={showTaskPane}
              aria-pressed={pane === 'task'}
              className="rounded-full bg-surface px-3 py-1 text-[12px] shadow-card"
            >
              任务
            </button>
            <button
              type="button"
              onClick={showDocumentPane}
              aria-pressed={pane === 'document'}
              className="rounded-full bg-surface px-3 py-1 text-[12px] shadow-card"
            >
              文稿
            </button>
          </nav>
        )}
      </div>

      {settingsOpen ? (
        <div
          role="presentation"
          data-testid="settings-backdrop"
          // 只有点在遮罩自己身上才关：面板是这格的子节点，点在面板里会冒泡上来，
          // 少了这层 target 判断就是"改到一半顺手把整个弹层关掉"。
          onClick={(event) => {
            if (event.target === event.currentTarget) closeSettings();
          }}
          className="fixed inset-0 z-40 flex items-center justify-center bg-canvas/80 p-6"
        >
          <div className="h-[min(680px,90dvh)] w-full max-w-[720px]">
            <SettingsPanel projectId={projectId} onClose={closeSettings} ref={settingsRef} />
          </div>
        </div>
      ) : null}
    </div>
  );
}
