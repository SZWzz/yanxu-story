import { useCallback, useEffect, useMemo, useState } from 'react';
import { fetchAppConfig, type AppConfig } from './services/config';
import { useAgentStore } from './state/agent';
import { useArtifactsStore } from './state/artifacts';
import { ProjectShell } from './shell/ProjectShell';
import { useLayoutStore } from './state/layout';
import { useThemeStore } from './state/theme';
import type { SidebarTask } from './components/ui/SidebarNav';

type ConfigState =
  | { kind: 'loading' }
  | { kind: 'ready'; config: AppConfig }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export function App() {
  const [state, setState] = useState<ConfigState>({ kind: 'loading' });
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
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
  }, []);

  // 主题在服务端渲染之前就要落到 DOM 上：否则刷新会先闪一下浅色。
  useEffect(() => {
    useThemeStore.getState().hydrate();
  }, []);

  const projectId = state.kind === 'ready' ? state.config.story.projectId : null;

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
  const createAndOpen = useAgentStore((store) => store.createAndOpen);
  const forgetProject = useAgentStore((store) => store.forgetProject);

  // Every hook runs above the early returns, so switching between a notice screen
  // and the shell cannot change the hook order.
  useEffect(() => {
    if (!projectId) return;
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
        updatedAtLabel: session.updated_at,
        // A session left in `ask` is waiting for the author somewhere; the rail is
        // where that shows, because the timeline only opens once they select it.
        needsAttention: session.authorization_mode === 'ask',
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
    if (!projectId) return;
    const created = await createAndOpen(projectId, '未命名任务');
    if (created) setSelectedTaskId(created);
  }, [projectId, createAndOpen]);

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
      />
    );
  }

  if (state.kind === 'loading') {
    return <CenterNotice title="正在连接本地工作区" body="读取 /api/config…" />;
  }

  return (
    <ProjectShell
      config={state.config}
      projectId={state.config.story.projectId}
      tasks={visibleTasks}
      selectedTaskId={selectedTaskId}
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
      onSelectTask={setSelectedTaskId}
      onNewTask={() => void onNewTask()}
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
      <h1 className="text-[17px] font-semibold">{title}</h1>
      <p className="max-w-[46ch] text-[13px] text-ink-2">{body}</p>
      {action}
    </main>
  );
}
