import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fetchAppConfig, type AppConfig } from './services/config';
import { fetchProjectCatalog, type ProjectCatalog } from './services/projects';
import { useAgentStore } from './state/agent';
import { useArtifactsStore } from './state/artifacts';
import { ProjectShell } from './shell/ProjectShell';
import { useLayoutStore } from './state/layout';
import { useThemeStore } from './state/theme';
import { useBlueprintStore } from './features/blueprint/state';
import { readWorkspaceLocation, sessionStillPresent } from './state/workspaceLocation';
import type { WorkspaceSection } from './domain/workspace';
import type { SidebarTask } from './components/ui/SidebarNav';
import { updatedLabel } from './lib/time';

type ConfigState =
  | { kind: 'loading' }
  | { kind: 'ready'; config: AppConfig }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export function App() {
  const [state, setState] = useState<ConfigState>({ kind: 'loading' });
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [creatingSession, setCreatingSession] = useState(false);
  const createSessionInFlight = useRef(false);
  /** 活动项目由**前端**持有：每条请求都显式带 project_id，不需要服务端“切换”。 */
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<ProjectCatalog | null>(null);
  /** 目录读回来了没有：没读回来之前不许把「未命名项目」当成结论说出去。 */
  const [catalogLoaded, setCatalogLoaded] = useState(false);
  /** 配置读取失败后的真重试：失败不是终点，按钮每次都会重新发一次请求。 */
  const [configAttempt, setConfigAttempt] = useState(0);
  /** 刷新后恢复的工作面；null 表示没有（或不可信）提示，走默认。 */
  const [restoredSection, setRestoredSection] = useState<WorkspaceSection | null>(null);
  const restoreAttempted = useRef(false);
  /** 作者是否已经自己点过项目/任务/工作面：点了就不让迟到的恢复抢回去。 */
  const userNavigated = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    setState({ kind: 'loading' });
    fetchAppConfig(controller.signal)
      .then((result) => {
        if (result.kind === 'ok') {
          setState({ kind: 'ready', config: result.config });
          // 服务端的 defaultTheme 以前没人读；现在它只在作者没存过偏好时预置一次。
          useThemeStore.getState().applyServerDefault(result.config.defaultTheme);
        } else if (result.kind === 'unauthorized') setState({ kind: 'unauthorized' });
        else setState({ kind: 'failed', detail: 'detail' in result ? result.detail : result.kind });
      })
      .catch((error: unknown) => {
        if ((error as Error)?.name === 'AbortError') return;
        setState({ kind: 'failed', detail: 'unexpected error' });
      });
    return () => controller.abort();
  }, [configAttempt]);

  // 主题在服务端渲染之前就要落到 DOM 上：否则刷新会先闪一下浅色。
  useEffect(() => {
    useThemeStore.getState().hydrate();
  }, []);

  const projectId = activeProjectId ?? (state.kind === 'ready' ? state.config.story.projectId : null);
  const currentProjectId = useRef(projectId);
  currentProjectId.current = projectId;

  // 目录（项目切换器 + 左栏那两个数字）读一次，新建/认领/删除之后再读。
  const reloadCatalog = useCallback(async () => {
    const result = await fetchProjectCatalog();
    if (result.kind === 'ok') {
      setCatalog(result.catalog);
      setCatalogLoaded(true);
    }
  }, []);

  useEffect(() => {
    void reloadCatalog();
  }, [reloadCatalog, projectId]);

  const sessions = useAgentStore((store) => store.sessions);
  const status = useAgentStore((store) => store.status);
  const detail = useAgentStore((store) => store.detail);
  const search = useAgentStore((store) => store.search);
  const archive = useAgentStore((store) => store.archive);
  const hasMore = useAgentStore((store) => store.hasMore);
  const loadingMore = useAgentStore((store) => store.loadingMore);
  const loadSessions = useAgentStore((store) => store.loadSessions);
  const loadMore = useAgentStore((store) => store.loadMore);
  const setSearch = useAgentStore((store) => store.setSearch);
  const setArchive = useAgentStore((store) => store.setArchive);
  const setArchived = useAgentStore((store) => store.setArchived);
  const deleteSession = useAgentStore((store) => store.deleteSession);
  const forgetProject = useAgentStore((store) => store.forgetProject);

  // Every hook runs above the early returns, so switching between a notice screen
  // and the shell cannot change the hook order.
  useEffect(() => {
    if (!projectId) return;
    // 换项目就是换工作区：上一个项目的选中任务、文稿与资料都不跟着过去。
    setSelectedTaskId(null);
    useLayoutStore.getState().hydrate();
    useLayoutStore.getState().setProject(projectId);
    void loadSessions(projectId);
    return () => {
      forgetProject(projectId);
      useArtifactsStore.getState().forgetProject(projectId);
    };
  }, [projectId, loadSessions, forgetProject]);

  const visibleTasks = useMemo<SidebarTask[]>(
    () =>
      sessions.map((session) => ({
        id: session.id,
        title: session.title || '未命名任务',
        updatedAtLabel: updatedLabel(session.updated_at),
        // 服务端那一格说它在等什么才算待办：`ask` 只是一种授权模式，一个空闲的 ask 任务
        // 与一个空闲的 full 任务在这一格上必须一模一样（F05 / G1）。
        attention: session.attention ?? null,
        archived: session.archived === true,
      })),
    [sessions],
  );

  const onSearchChange = useCallback(
    (needle: string) => {
      if (!projectId) return;
      void setSearch(projectId, needle);
    },
    [projectId, setSearch],
  );

  const onNewTask = useCallback(async () => {
    if (!projectId || createSessionInFlight.current) return;
    const requestedProjectId = projectId;
    createSessionInFlight.current = true;
    setCreatingSession(true);
    userNavigated.current = true;
    try {
      const agent = useAgentStore.getState();
      if (agent.projectId !== requestedProjectId || agent.search || agent.archive !== 'active') {
        useAgentStore.setState({ search: '', archive: 'active' });
        await useAgentStore.getState().loadSessions(requestedProjectId, { archive: 'active' });
      }
      const sessionId = await useAgentStore.getState().createSession(requestedProjectId, '');
      if (sessionId && currentProjectId.current === requestedProjectId) setSelectedTaskId(sessionId);
    } catch {
      useAgentStore.setState({ detail: '创建新对话失败，请重试。' });
    } finally {
      createSessionInFlight.current = false;
      setCreatingSession(false);
    }
  }, [projectId]);

  const onHome = useCallback(() => {
    userNavigated.current = true;
    const activeSessionId = useAgentStore.getState().activeSessionId;
    if (activeSessionId) useAgentStore.getState().closeStream(activeSessionId);
    setSelectedTaskId(null);
  }, []);

  const handleSwitchProject = useCallback((next: string) => {
    userNavigated.current = true;
    setActiveProjectId(next);
  }, []);

  const handleSelectTask = useCallback((taskId: string) => {
    userNavigated.current = true;
    setSelectedTaskId(taskId);
  }, []);

  const handleSetTaskArchived = useCallback(
    (sessionId: string, archived: boolean) => {
      if (!projectId) return Promise.resolve('failed' as const);
      return setArchived(projectId, sessionId, archived);
    },
    [projectId, setArchived],
  );

  const handleDeleteTask = useCallback(
    async (sessionId: string) => {
      if (!projectId) return 'failed' as const;
      const result = await deleteSession(projectId, sessionId);
      if (result === 'ok') {
        if (selectedTaskId === sessionId) setSelectedTaskId(null);
        await reloadCatalog();
      }
      return result;
    },
    [projectId, deleteSession, selectedTaskId, reloadCatalog],
  );

  // 刷新后只恢复**导航身份**：项目 + 工作面（+ 蓝图作用域/会话 id）。
  // 项目/会话必须在已加载的真实数据里存在才认；不自动新建任务、不自动发送任何东西。
  // 位置：必须在下面那三个 early return **之前** —— 否则 loading 与 ready 两次渲染的
  // hook 数量不一致（实测报 “Rendered more hooks than during the previous render”）。
  useEffect(() => {
    if (state.kind !== 'ready' || !catalogLoaded || !catalog) return;
    if (restoreAttempted.current) return;
    // 作者已经点过项目/任务/工作面：这一轮不再替他把位置改回去。
    if (userNavigated.current) {
      restoreAttempted.current = true;
      return;
    }
    restoreAttempted.current = true;
    const hint = readWorkspaceLocation();
    if (!hint) return;
    const knownProject = catalog.projects.some((row) => row.id === hint.projectId)
      || catalog.unclaimed.some((row) => row.id === hint.projectId)
      || hint.projectId === state.config.story.projectId;
    if (!knownProject) return; // 项目已删除/不可见：留在当前项目，不打开同名任务
    if (hint.projectId !== projectId) setActiveProjectId(hint.projectId);
    setRestoredSection(hint.section);
    if (hint.blueprintScopeKey) {
      void useBlueprintStore.getState().selectScope(hint.projectId, hint.blueprintScopeKey);
    }
    if (sessionStillPresent(hint, visibleTasks)) setSelectedTaskId(hint.sessionId);
  }, [state, catalogLoaded, catalog, projectId, visibleTasks]);

  if (state.kind === 'unauthorized') {
    return (
      <CenterNotice
        title="需要登录"
        body="这个工作区开启了访问密码。"
        action={
          <a className="text-ink underline" href="/login">
            前往登录
          </a>
        }
      />
    );
  }

  if (state.kind === 'failed') {
    return (
      <CenterNotice
        title="无法连接后端"
        body={`本地服务没有响应（${state.detail}）。确认 backend.main:app 已启动后重试。`}
        action={
          <button
            type="button"
            className="mt-1 inline-flex h-9 items-center justify-center rounded-full bg-ink px-4 text-ui text-surface hover:opacity-90"
            onClick={() => setConfigAttempt((attempt) => attempt + 1)}
          >
            重新连接
          </button>
        }
      />
    );
  }

  if (state.kind === 'loading') {
    return <CenterNotice title="正在连接本地工作区" body="读取 /api/config…" />;
  }

  // 左栏顶部那一格显示的是**项目名**（Figma 101：决裂之后的小说 / 007 的「未命名项目」），
  // 不是应用名。目录里查不到这个 id 只有两种可能：它是个还没命名的隐式项目（首次运行、
  // 一行都还没写），或者目录还没读回来 —— 前者说「未命名项目」，后者先不说结论。
  const currentProjectName = catalogLoaded
    ? catalog?.projects.find((row) => row.id === projectId)?.name ?? '未命名项目'
    : state.config.name;

  return (
    <ProjectShell
      config={state.config}
      projectName={currentProjectName}
      projectId={projectId ?? state.config.story.projectId}
      onSwitchProject={handleSwitchProject}
      onProjectsChanged={() => void reloadCatalog()}
      conversationCount={catalog?.projects.find((row) => row.id === projectId)?.conversations
        ?? catalog?.unclaimed.find((row) => row.id === projectId)?.conversations}
      documentCount={catalog?.projects.find((row) => row.id === projectId)?.documents
        ?? catalog?.unclaimed.find((row) => row.id === projectId)?.documents}
      tasks={visibleTasks}
      selectedTaskId={selectedTaskId}
      initialSection={restoredSection}
      searchValue={search}
      onSearchChange={onSearchChange}
      archive={archive}
      onArchiveChange={(next) => {
        if (projectId) void setArchive(projectId, next);
      }}
      tasksLoading={status === 'loading' && visibleTasks.length === 0}
      tasksError={status === 'failed' ? `任务列表读取失败：${detail}` : null}
      hasMoreTasks={hasMore}
      loadingMoreTasks={loadingMore}
      onLoadMoreTasks={() => void loadMore()}
      onSelectTask={handleSelectTask}
      onNewTask={() => void onNewTask()}
      onHome={onHome}
      newTaskPending={creatingSession}
      onSetTaskArchived={handleSetTaskArchived}
      onDeleteTask={handleDeleteTask}
    />
  );
}

function CenterNotice({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: React.ReactNode;
}) {
  return (
    <main className="grid min-h-dvh place-content-center gap-2 bg-canvas p-8 text-ink">
      <h1 className="text-display font-semibold">{title}</h1>
      <p className="max-w-[46ch] text-ui text-ink-2">{body}</p>
      {action}
    </main>
  );
}
