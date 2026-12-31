import { authorErrorDetail } from './lib/authorLabels';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fetchAppConfig, type AppConfig } from './services/config';
import { isMacDesktopShell } from './services/desktop';
import { fetchIdentityStatus, type IdentityProbe } from './services/identity';
import type { AccountStatus, AccountView } from './components/ui/AccountMenu';
import { fetchProjectCatalog, invalidateProjectCatalog, type ProjectCatalog } from './services/projects';
import { isBackgroundRun, useAgentStore } from './state/agent';
import { useLicensingStore } from './state/licensing';
import { useQuotedPassagesStore } from './state/quotedPassages';
import { useArtifactsStore } from './state/artifacts';
import { ProjectShell } from './shell/ProjectShell';
import { ErrorBoundary } from './shell/ErrorBoundary';
import { DesktopUpdateBanner } from './features/settings/DesktopUpdateBanner';
import { useLayoutStore } from './state/layout';
import { useThemeStore } from './state/theme';
import { useBlueprintStore } from './features/blueprint/state';
import { readWorkspaceLocation, sessionStillPresent, type WorkspaceLocationHint } from './state/workspaceLocation';
import type { WorkspaceSection } from './domain/workspace';
import type { SidebarTask } from './components/ui/SidebarNav';
import { updatedLabel } from './lib/time';
import { sessionTaskTitle } from './lib/taskTitle';

type ConfigState =
  | { kind: 'loading' }
  | { kind: 'ready'; config: AppConfig }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export function App() {
  const [state, setState] = useState<ConfigState>({ kind: 'loading' });
  /** The account service's answer; `null` while the first probe is in flight. */
  const [identityProbe, setIdentityProbe] = useState<IdentityProbe | null>(null);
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
  const [pendingSessionRestore, setPendingSessionRestore] = useState<WorkspaceLocationHint | null>(null);
  /** 作者是否已经自己点过项目/任务/工作面：点了就不让迟到的恢复抢回去。 */
  const userNavigated = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    setState({ kind: 'loading' });
    fetchAppConfig(controller.signal)
      .then((result) => {
        if (result.kind === 'ok') {
          setState({ kind: 'ready', config: result.config });
          // 闸门关着时这只是一次本地分支（不请求 /api/license）；开着才读授权。
          void useLicensingStore.getState().hydrate(result.config.licenseEnforced === true);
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

  // Account-service mode: ask once per load whether the NAS is reachable. A failure
  // here never blocks the workspace — `offline` keeps local writing available, and
  // only `unauthorized` asks the author to sign in again.
  useEffect(() => {
    if (state.kind !== 'ready' || !state.config.identity?.configured) {
      setIdentityProbe(null);
      return;
    }
    const controller = new AbortController();
    fetchIdentityStatus(controller.signal)
      .then((probe) => {
        if (!controller.signal.aborted) setIdentityProbe(probe);
      })
      .catch(() => {
        if (!controller.signal.aborted) setIdentityProbe({ kind: 'unreachable', detail: 'network' });
      });
    return () => controller.abort();
  }, [state]);

  const identityConfigured = state.kind === 'ready' && Boolean(state.config.identity?.configured);

  const identityNotice = useMemo<'offline' | 'unauthorized' | null>(() => {
    if (!identityConfigured || identityProbe === null) return null;
    if (identityProbe.kind === 'unauthorized') return 'unauthorized';
    if (identityProbe.kind === 'unreachable') return 'offline';
    if (identityProbe.snapshot.status === 'offline') return 'offline';
    if (identityProbe.snapshot.status === 'unauthorized') return 'unauthorized';
    return null;
  }, [identityConfigured, identityProbe]);

  /** What the sidebar avatar shows: local facts first, the live probe second. */
  const account = useMemo<AccountView | null>(() => {
    if (state.kind !== 'ready') return null;
    const identity = state.config.identity;
    if (identity?.configured) {
      const user = identityProbe?.kind === 'ok' ? identityProbe.snapshot.user : null;
      let status: AccountStatus = 'online';
      if (identityProbe?.kind === 'unreachable') status = 'offline';
      else if (identityProbe?.kind === 'unauthorized') status = 'revoked';
      else if (identityProbe?.snapshot.status === 'offline') status = 'offline';
      else if (identityProbe?.snapshot.status === 'unauthorized') status = 'revoked';
      else if (identityProbe?.snapshot.status === 'signed_out') status = 'revoked';
      return {
        mode: 'identity',
        displayName: user?.display_name || identity.displayName || '账号',
        email: user?.email || identity.email || '',
        status,
      };
    }
    if (state.config.authentication.enabled) {
      return { mode: 'password', displayName: '本地工作区', email: '', status: 'local' };
    }
    return null;
  }, [state, identityProbe]);

  const accountLoading = Boolean(identityConfigured && identityProbe === null);

  /**
   * 首页问候里用的作者名。只取"真的是一个人"的那一种：账号模式的显示名。
   * 密码工作区的 displayName 是「本地工作区」，把它拼进问候会变成
   * 「本地工作区，今天想把故事推进到哪一步？」——那是设备名，不是人。
   */
  const authorName = useMemo(() => {
    if (account?.mode !== 'identity') return '';
    const name = account.displayName.trim();
    return name && name !== '账号' ? name : '';
  }, [account]);

  const recheckIdentity = useCallback(() => {
    if (state.kind !== 'ready' || !state.config.identity?.configured) return;
    setIdentityProbe(null);
    fetchIdentityStatus()
      .then(setIdentityProbe)
      .catch(() => setIdentityProbe({ kind: 'unreachable', detail: 'network' }));
  }, [state]);

  const leaveForSignIn = useCallback(() => {
    window.location.assign('/login');
  }, []);

  const logoutAccount = useCallback(async () => {
    const path = identityConfigured ? '/api/auth/identity/logout' : '/logout';
    try {
      await fetch(path, { method: 'POST', credentials: 'same-origin' });
    } catch {
      // The local session is what matters; a failed remote revoke still lands on /login
      // and the next request will be refused if the server-side session is gone.
    }
    window.location.assign('/login');
  }, [identityConfigured]);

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

  /**
   * 新建/认领/删除之后的重读（2026-11-23 第三轮审计 P3）。
   *
   * 必须与 `reloadCatalog` 分开：`reloadCatalog` 是**读**入口（`useEffect` 与
   * `ProjectSwitcher` 都会调），在里面作废去重窗口等于每次读都作废 —— 那正是
   * 冷启动仍发两次的原因。只有**写**之后才作废。
   */
  const reloadCatalogAfterWrite = useCallback(async () => {
    invalidateProjectCatalog();
    await reloadCatalog();
  }, [reloadCatalog]);

  useEffect(() => {
    void reloadCatalog();
  }, [reloadCatalog, projectId]);

  const sessions = useAgentStore((store) => store.sessions);
  const activeSessionId = useAgentStore(store => store.activeSessionId);
  const sessionsProjectId = useAgentStore((store) => store.projectId);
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

  useEffect(() => {
    if (!projectId || sessionsProjectId !== projectId || status !== 'ready' ||
        !sessions.some(row => isBackgroundRun(row, activeSessionId))) return;
    const controller = new AbortController();
    let timer: number;
    const check = async () => {
      try {
        if (!document.hidden) await useAgentStore.getState().refreshBackgroundAttention(projectId, controller.signal);
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(check, 5000);
      }
    };
    timer = window.setTimeout(check, 5000);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [activeSessionId, projectId, sessions, sessionsProjectId, status]);

  const visibleTasks = useMemo<SidebarTask[]>(
    () =>
      sessions.map((session) => {
        const ctx = session.context && typeof session.context === 'object' ? session.context : null;
        const customAgentId = typeof ctx?.custom_agent_id === 'string' && ctx.custom_agent_id.trim()
          ? ctx.custom_agent_id.trim()
          : null;
        const customAgentName = typeof ctx?.custom_agent_name === 'string' && ctx.custom_agent_name.trim()
          ? ctx.custom_agent_name.trim()
          : null;
        return {
          id: session.id,
          title: sessionTaskTitle(session),
          updatedAtLabel: updatedLabel(session.updated_at),
          // 服务端那一格说它在等什么才算待办：`ask` 只是一种授权模式，一个空闲的 ask 任务
          // 与一个空闲的 full 任务在这一格上必须一模一样（F05 / G1）。
          attention: session.attention ?? null,
          archived: session.archived === true,
          customAgentId,
          customAgentName,
        };
      }),
    [sessions],
  );

  const onSearchChange = useCallback(
    (needle: string) => {
      if (!projectId) return;
      void setSearch(projectId, needle);
    },
    [projectId, setSearch],
  );

  const onNewTask = useCallback(async (targetAgent?: { agentId: string; name: string; roleKind?: string } | null) => {
    if (!projectId || createSessionInFlight.current) return;
    const requestedProjectId = projectId;
    const quotes = useQuotedPassagesStore.getState();
    createSessionInFlight.current = true;
    setCreatingSession(true);
    userNavigated.current = true;
    setPendingSessionRestore(null);
    try {
      const agent = useAgentStore.getState();
      if (agent.projectId !== requestedProjectId || agent.search || agent.archive !== 'active') {
        useAgentStore.setState({ search: '', archive: 'active' });
        await useAgentStore.getState().loadSessions(requestedProjectId, { archive: 'active' });
      }
      const context = targetAgent
        ? {
            custom_agent_id: targetAgent.agentId,
            custom_agent_name: targetAgent.name,
            ...(targetAgent.roleKind ? { custom_agent_role_kind: targetAgent.roleKind } : {}),
          }
        : undefined;
      const sessionId = await useAgentStore.getState().createSession(requestedProjectId, '', null, context);
      if (sessionId && currentProjectId.current === requestedProjectId) {
        if (quotes.passages === useQuotedPassagesStore.getState().passages) quotes.bindHomeQuotes(requestedProjectId, sessionId);
        setSelectedTaskId(sessionId);
      }
    } catch {
      useAgentStore.setState({ detail: '创建新对话失败，请重试。' });
    } finally {
      createSessionInFlight.current = false;
      setCreatingSession(false);
    }
  }, [projectId]);

  const onHome = useCallback(() => {
    userNavigated.current = true;
    setPendingSessionRestore(null);
    const activeSessionId = useAgentStore.getState().activeSessionId;
    if (activeSessionId) useAgentStore.getState().closeStream(activeSessionId);
    setSelectedTaskId(null);
  }, []);

  const handleSwitchProject = useCallback((next: string) => {
    userNavigated.current = true;
    setPendingSessionRestore(null);
    setActiveProjectId(next);
  }, []);

  const handleSelectTask = useCallback((taskId: string | null) => {
    userNavigated.current = true;
    setPendingSessionRestore(null);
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
    if (hint.sessionId) setPendingSessionRestore(hint);
  }, [state, catalogLoaded, catalog, projectId, visibleTasks]);

  useEffect(() => {
    if (!pendingSessionRestore) return;
    if (userNavigated.current) { setPendingSessionRestore(null); return; }
    if (projectId !== pendingSessionRestore.projectId || sessionsProjectId !== pendingSessionRestore.projectId || status !== 'ready') return;
    if (sessionStillPresent(pendingSessionRestore, visibleTasks)) setSelectedTaskId(pendingSessionRestore.sessionId);
    setPendingSessionRestore(null);
  }, [pendingSessionRestore, projectId, sessionsProjectId, status, visibleTasks]);

  const handleAuthorNavigate = useCallback(() => {
    userNavigated.current = true;
    setPendingSessionRestore(null);
  }, []);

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
        title="暂时打不开工作区"
        body={state.detail === 'ui_not_built'
          ? '缺少打开工作区所需的文件。请检查安装是否完整，或联系维护者。'
          : '写作服务没有响应。请确认应用已启动，然后重新连接。'}
        // 技术原因单独一行，不塞进中文句子；排查时仍看得到（malformed payload 等）。
        detail={state.detail}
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

  const macDesktop = isMacDesktopShell();

  return (
    <div className="flex h-dvh flex-col">
    {macDesktop ? (
      <div
        data-testid="mac-titlebar-drag"
        aria-hidden="true"
        className="mac-titlebar-drag h-9 w-full shrink-0 bg-canvas"
      />
    ) : null}
    {identityNotice ? (
      <div
        role="status"
        className="flex shrink-0 flex-wrap items-center justify-center gap-3 bg-ink px-4 py-2 text-ui text-canvas"
      >
        {identityNotice === 'offline' ? (
          <span>暂时连不上账号服务。作品仍保存在本机，稍后会自动重连。</span>
        ) : (
          <>
            <span>登录已失效，请重新登录后继续。</span>
            <a className="underline" href="/login">重新登录</a>
          </>
        )}
      </div>
    ) : null}
    <div className="min-h-0 flex-1">
    <ErrorBoundary
      area="工作区"
      title="工作区遇到了一个错误"
      description="工作区显示出错。请先返回首页，检查有没有未保存的修改，再刷新页面。"
      returnLabel="回到首页"
      onReturn={() => {
        // 回到一个已知可用的位置：清掉选中任务，让外壳重新渲染。
        setSelectedTaskId(null);
        setPendingSessionRestore(null);
        userNavigated.current = true;
      }}
    >
    <ProjectShell
      config={state.config}
      account={account}
      accountLoading={accountLoading}
      authorName={authorName}
      onAccountLogout={() => void logoutAccount()}
      onAccountRelogin={leaveForSignIn}
      onAccountSwitch={() => void logoutAccount()}
      onAccountRecheck={recheckIdentity}
      projectName={currentProjectName}
      projectConfigured={catalogLoaded && Boolean(catalog?.projects.some(project => project.id === projectId && !project.isImplicit))}
      hasConfiguredProjects={!catalogLoaded || Boolean(catalog?.projects.length)}
      projectId={projectId ?? state.config.story.projectId}
      onSwitchProject={handleSwitchProject}
      onProjectsChanged={() => void reloadCatalogAfterWrite()}
      conversationCount={catalog?.projects.find((row) => row.id === projectId)?.conversations
        ?? catalog?.unclaimed.find((row) => row.id === projectId)?.conversations}
      documentCount={catalog?.projects.find((row) => row.id === projectId)?.documents
        ?? catalog?.unclaimed.find((row) => row.id === projectId)?.documents}
      tasks={visibleTasks}
      selectedTaskId={selectedTaskId}
      initialSection={restoredSection}
      locationRestorePending={pendingSessionRestore !== null}
      onAuthorNavigate={handleAuthorNavigate}
      searchValue={search}
      onSearchChange={onSearchChange}
      archive={archive}
      onArchiveChange={(next) => {
        if (projectId) void setArchive(projectId, next);
      }}
      tasksLoading={status === 'loading' && visibleTasks.length === 0}
      tasksError={status === 'failed' ? `任务列表读取失败：${authorErrorDetail(detail)}` : null}
      hasMoreTasks={hasMore}
      loadingMoreTasks={loadingMore}
      onLoadMoreTasks={() => void loadMore()}
      onRetryTasks={() => { if (projectId) void loadSessions(projectId, { archive }); }}
      onSelectTask={handleSelectTask}
      onNewTask={(targetAgent) => void onNewTask(targetAgent)}
      onHome={onHome}
      newTaskPending={creatingSession}
      onSetTaskArchived={handleSetTaskArchived}
      onDeleteTask={handleDeleteTask}
    />
    </ErrorBoundary>
    <DesktopUpdateBanner />
    </div>
    </div>
  );
}

function CenterNotice({
  title,
  body,
  detail,
  action,
}: {
  title: string;
  body: string;
  detail?: string;
  action?: React.ReactNode;
}) {
  return (
    <main className="grid min-h-dvh place-content-center gap-2 bg-canvas p-8 text-ink">
      {isMacDesktopShell() ? (
        <div aria-hidden="true" className="mac-titlebar-drag fixed inset-x-0 top-0 h-9" />
      ) : null}
      <h1 className="text-display font-semibold">{title}</h1>
      <p className="max-w-[46ch] text-ui text-ink-2">{body}</p>
      {detail ? (
        <details className="max-w-[46ch] text-meta text-ink-3">
          <summary className="cursor-pointer">查看错误详情</summary>
          <p className="break-words font-mono [overflow-wrap:anywhere]">{detail}</p>
        </details>
      ) : null}
      {action}
    </main>
  );
}
