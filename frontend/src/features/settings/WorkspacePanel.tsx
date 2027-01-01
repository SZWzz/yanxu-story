import { useCallback, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { SettingsDetails } from './SettingsDetails';
import { WorkspaceBackups } from './WorkspaceBackups';
import { fetchAppConfig, fetchHealth, type HealthReport } from '../../services/config';
import { fetchProjectCatalog, invalidateProjectCatalog, type ProjectCatalog } from '../../services/projects';
import { desktopBridge, desktopPhaseLabel, type DesktopStatus, UNKNOWN_WORKSPACE_SWITCH, workspaceSwitchIssue } from '../../services/desktop';

type Load =
  | { kind: 'loading' }
  | { kind: 'ready'; root: string }
  | { kind: 'failed'; detail: string };

type CatalogLoad =
  | { kind: 'loading' }
  | { kind: 'ready'; catalog: ProjectCatalog }
  | { kind: 'failed'; detail: string };

type HealthLoad =
  | { kind: 'loading' }
  | { kind: 'ready'; health: HealthReport }
  | { kind: 'failed'; detail: string };

function healthStatusLabel(status: string): string {
  if (status === 'healthy') return '正常';
  if (status === 'degraded') return '部分功能受限';
  return status || '未知';
}

function healthStatusClass(status: string): string {
  if (status === 'healthy') return 'text-green';
  if (status === 'degraded') return 'text-orange';
  return 'text-ink-3';
}

function backupAgeLabel(ageSeconds: number | null | undefined): string {
  if (typeof ageSeconds !== 'number' || !Number.isFinite(ageSeconds)) return '未知';
  if (ageSeconds < 60) return '刚刚';
  if (ageSeconds < 3600) return `${Math.round(ageSeconds / 60)} 分钟前`;
  if (ageSeconds < 86400) return `${Math.round(ageSeconds / 3600)} 小时前`;
  return `${Math.round(ageSeconds / 86400)} 天前`;
}

interface WorkspacePanelProps {
  projectId?: string;
  onSwitchProject?: (projectId: string) => void;
}

/**
 * 「工作区」设置：显示后端真正写入的那一个绝对目录，并（只在桌面版里）提供切换入口。
 *
 * 三条界线：
 * 1. 显示的是 `/api/config` 报的 `workspaceRoot`，不是前端拼出来的路径 —— 界面说
 *    「项目会建在这里」时，那个位置必须就是后端实际写入的位置；
 * 2. 切换由主进程弹系统对话框并重启服务，浏览器页面拿不到也不该拿到任意路径；
 * 3. 切换**只换位置**：旧目录里的项目与 `.storyide` 不移动、不复制、不删除，文案必须说出来。
 */
export function WorkspacePanel(props: WorkspacePanelProps = {}) {
  return <WorkspaceContent key={props.projectId} {...props} />;
}

function WorkspaceContent({ projectId, onSwitchProject }: WorkspacePanelProps) {
  const bridge = desktopBridge();
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [catalog, setCatalog] = useState<CatalogLoad>({ kind: 'loading' });
  const [health, setHealth] = useState<HealthLoad>({ kind: 'loading' });
  const [status, setStatus] = useState<DesktopStatus | null>(null);
  const [statusFailed, setStatusFailed] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<'switch' | 'restart' | null>(null);
  const [archiving, setArchiving] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  const refresh = useCallback((signal?: AbortSignal) => {
    setLoad({ kind: 'loading' });
    return fetchAppConfig(signal).then((result) => {
      if (result.kind === 'ok' && result.config.workspaceRoot) {
        setLoad({ kind: 'ready', root: result.config.workspaceRoot });
        return;
      }
      setLoad({ kind: 'failed', detail: result.kind === 'ok' ? '无法确认工作区位置，请刷新工作区信息' : '读取工作区位置失败' });
    }).catch((error: unknown) => {
      if ((error as Error)?.name === 'AbortError') return;
      setLoad({ kind: 'failed', detail: '读取工作区位置失败' });
    });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh, reloadToken]);

  useEffect(() => {
    let live = true;
    setCatalog({ kind: 'loading' });
    void fetchProjectCatalog().then((result) => {
      if (!live) return;
      if (result.kind === 'ok') {
        setCatalog({ kind: 'ready', catalog: result.catalog });
        return;
      }
      setCatalog({
        kind: 'failed',
        detail: result.kind === 'unauthorized' ? '需要登录才能读取项目列表。' : '项目列表暂时无法读取。',
      });
    }).catch(() => {
      if (live) setCatalog({ kind: 'failed', detail: '项目列表暂时无法读取。' });
    });
    return () => { live = false; };
  }, [reloadToken]);

  useEffect(() => {
    let live = true;
    setHealth({ kind: 'loading' });
    void fetchHealth().then((result) => {
      if (!live) return;
      if (result.kind === 'ok') {
        setHealth({ kind: 'ready', health: result.health });
        return;
      }
      setHealth({
        kind: 'failed',
        detail: result.kind === 'unauthorized' ? '需要登录才能读取服务状态。' : '服务状态暂时读不到。',
      });
    }).catch(() => {
      if (live) setHealth({ kind: 'failed', detail: '服务状态暂时读不到。' });
    });
    return () => { live = false; };
  }, [reloadToken]);

  useEffect(() => {
    if (!bridge) return;
    let live = true;
    let received = false;
    setStatusFailed(false);
    const unsubscribe = bridge.onStatus((next) => {
      if (!live) return;
      received = true;
      setStatus(next);
      setStatusFailed(false);
    });
    void bridge.getStatus().then((next) => {
      if (live && !received) setStatus(next);
    }).catch(() => {
      if (!live || received) return;
      setStatus(null);
      setStatusFailed(true);
    });
    return () => {
      live = false;
      unsubscribe();
    };
  }, [bridge, reloadToken]);

  const switchWorkspace = async () => {
    if (!bridge || busy || archiving) return;
    setBusy('switch');
    setNotice(null);
    try {
      const result = await bridge.switchWorkspace();
      if (result.kind === 'canceled') setNotice('已取消，工作区没有改变。');
      else setNotice(workspaceSwitchIssue(result) ?? '已切换工作区。');
    } catch {
      setNotice(UNKNOWN_WORKSPACE_SWITCH);
    } finally {
      setBusy(null);
    }
  };

  const reveal = async () => {
    if (!bridge) return;
    const result = await bridge.revealWorkspace().catch(() => null);
    setNotice(result?.kind === 'opened' ? null : '无法打开这个文件夹。请核对存储位置。');
  };

  const restartEngine = async () => {
    if (!bridge || busy || archiving) return;
    setBusy('restart');
    setNotice(null);
    const unknown = '无法确认本地服务是否重启。请刷新工作区信息。';
    try {
      const result = await bridge.restartServer();
      setNotice(result.kind === 'restarted' && result.status?.phase === 'ready'
        ? '本地服务已重启。'
        : result.status?.error?.message || unknown);
    } catch {
      setNotice(unknown);
    } finally {
      setBusy(null);
    }
  };

  const refreshWorkspace = () => {
    invalidateProjectCatalog();
    setReloadToken((value) => value + 1);
  };

  const totals = catalog.kind === 'ready'
    ? (() => {
      const all = [...catalog.catalog.projects, ...catalog.catalog.unclaimed];
      return {
        projects: catalog.catalog.projects.length,
        unclaimed: catalog.catalog.unclaimed.length,
        documents: all.reduce((sum, row) => sum + row.documents, 0),
        conversations: all.reduce((sum, row) => sum + row.conversations, 0),
      };
    })()
    : null;

  return (
    <section aria-label="工作区" className="space-y-6" data-testid="workspace-panel">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-title font-semibold text-ink">工作区</h2>
          <p className="mt-1 text-ui text-ink-2">当前工作区的位置、项目概览与服务状态。</p>
        </div>
        <Button
          size="sm"
          variant="quiet"
          onClick={refreshWorkspace}
          disabled={archiving || busy !== null}
          data-testid="workspace-refresh"
        >
          刷新工作区信息
        </Button>
      </header>

      <section aria-label="存储位置" className="space-y-2">
        <h3 className="text-ui font-semibold text-ink">存储位置</h3>
        <span className="block text-meta text-ink-3">当前工作区</span>
        {load.kind === 'loading' ? (
          <p role="status" className="text-ui text-ink-2" data-testid="workspace-root-loading">正在读取工作区位置…</p>
        ) : null}
        {load.kind === 'failed' ? (
          <p role="alert" className="text-ui text-red" data-testid="workspace-root-failed">{load.detail}</p>
        ) : null}
        {load.kind === 'ready' ? (
          <code
            data-testid="workspace-root"
            className="block break-all rounded-control bg-field px-3 py-2 font-mono text-ui text-ink"
          >
            {load.root}
          </code>
        ) : null}
      </section>

      <section aria-label="工作区概览" className="space-y-3 border-t border-line pt-4" data-testid="workspace-overview">
        <h3 className="text-ui font-semibold text-ink">工作区概览</h3>
        {catalog.kind === 'loading' ? (
          <p role="status" className="text-ui text-ink-3">正在读取项目概览…</p>
        ) : null}
        {catalog.kind === 'failed' ? (
          <p role="alert" className="text-ui text-orange">{catalog.detail}</p>
        ) : null}
        {catalog.kind === 'ready' && totals ? (
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-control bg-field px-3 py-2">
              <dt className="text-meta text-ink-3">项目</dt>
              <dd className="text-title font-semibold text-ink tabular-nums" data-testid="workspace-project-count">{totals.projects}</dd>
            </div>
            {totals.unclaimed > 0 ? (
              <div className="rounded-control bg-field px-3 py-2">
                <dt className="text-meta text-ink-3">未命名项目</dt>
                <dd className="text-title font-semibold text-ink tabular-nums">{totals.unclaimed}</dd>
              </div>
            ) : null}
            <div className="rounded-control bg-field px-3 py-2">
              <dt className="text-meta text-ink-3">文稿</dt>
              <dd className="text-title font-semibold text-ink tabular-nums" data-testid="workspace-document-count">{totals.documents}</dd>
            </div>
            <div className="rounded-control bg-field px-3 py-2">
              <dt className="text-meta text-ink-3">对话</dt>
              <dd className="text-title font-semibold text-ink tabular-nums" data-testid="workspace-conversation-count">{totals.conversations}</dd>
            </div>
          </dl>
        ) : null}
      </section>

      <section aria-label="服务状态" className="space-y-3 border-t border-line pt-4" data-testid="workspace-health">
        <h3 className="text-ui font-semibold text-ink">服务状态</h3>
        {health.kind === 'loading' ? (
          <p role="status" className="text-ui text-ink-3">正在读取服务状态…</p>
        ) : null}
        {health.kind === 'failed' ? (
          <p role="alert" className="text-ui text-orange">{health.detail}</p>
        ) : null}
        {health.kind === 'ready' ? (
          <dl className="grid gap-2 sm:grid-cols-2">
            <div className="flex gap-2 text-ui">
              <dt className="w-28 shrink-0 text-ink-3">服务</dt>
              <dd className={`font-medium ${healthStatusClass(health.health.status)}`} data-testid="workspace-health-status">
                {healthStatusLabel(health.health.status)}
              </dd>
            </div>
            {health.health.version ? (
              <div className="flex gap-2 text-ui">
                <dt className="w-28 shrink-0 text-ink-3">版本</dt>
                <dd className="text-ink-2">{health.health.version}</dd>
              </div>
            ) : null}
            {health.health.harness?.installed ? (
              <div className="flex gap-2 text-ui">
                <dt className="w-28 shrink-0 text-ink-3">AI 助手版本</dt>
                <dd className="text-ink-2">{health.health.harness.installed}</dd>
              </div>
            ) : null}
            {health.health.code?.stale ? (
              <div className="flex gap-2 text-ui">
                <dt className="w-28 shrink-0 text-ink-3">更新</dt>
                <dd className="text-orange">发现程序更新，请重启本地服务。</dd>
              </div>
            ) : null}
            {health.health.backup ? (
              <div className="flex gap-2 text-ui">
                <dt className="w-28 shrink-0 text-ink-3">备份</dt>
                <dd className={health.health.backup.stale ? 'text-orange' : 'text-ink-2'}>
                  {backupAgeLabel(health.health.backup.age_seconds)}
                  {health.health.backup.stale ? ' · 需要备份' : ''}
                </dd>
              </div>
            ) : null}
          </dl>
        ) : null}
      </section>

      <section aria-label="工作区操作" className="space-y-3 border-t border-line pt-4">
        <h3 className="text-ui font-semibold text-ink">工作区操作</h3>
        {bridge ? (
          <div className="space-y-2">
            <span className="block text-meta text-ink-3">桌面版状态</span>
            <p role="status" className="text-ui text-ink-2" data-testid="workspace-desktop-status">
              {status ? desktopPhaseLabel(status.phase) : statusFailed ? '无法读取桌面状态，请刷新工作区信息。' : '正在读取桌面状态…'}
              {status?.hadExistingVault ? ' · 已打开现有工作区' : ''}
            </p>
            {status?.notice && <p role="status" className="text-ui text-orange">{status.notice}</p>}
            {status?.error ? (
              <div role="alert" className="text-ui text-red" data-testid="workspace-desktop-error">
                {status.error.message}
                {status.error.detail ? <SettingsDetails title="查看错误详情">{status.error.detail}</SettingsDetails> : null}
              </div>
            ) : null}
          </div>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          {bridge ? (
            <>
              <Button size="sm" variant="quiet" onClick={() => void switchWorkspace()} disabled={busy !== null || archiving} data-testid="workspace-switch">
                {busy === 'switch' ? '正在切换…' : '更改位置…'}
              </Button>
              <Button size="sm" variant="quiet" onClick={() => void reveal()}>
                在文件管理器中打开
              </Button>
              <Button size="sm" variant="quiet" onClick={() => void restartEngine()} disabled={busy !== null || archiving} data-testid="workspace-restart-engine">
                {busy === 'restart' ? '正在重启…' : '重启本地服务'}
              </Button>
            </>
          ) : (
            <p className="text-ui text-ink-2" data-testid="workspace-browser-note">
              浏览器版使用启动时指定的文件夹（<code>NOTES_DIR</code>）。桌面版可在这里更改位置。
            </p>
          )}
        </div>
        {notice ? (
          <p role="status" className="text-ui text-ink-2" data-testid="workspace-notice">{notice}</p>
        ) : null}
        <p className="text-meta text-ink-3">
          更换位置不会移动旧数据。新项目保存在当前工作区，切回原来的文件夹即可查看旧项目。
        </p>
      </section>

      {projectId ? (
        <WorkspaceBackups
          projectId={projectId}
          reloadToken={reloadToken}
          onReload={refreshWorkspace}
          onSwitchProject={onSwitchProject}
          switching={busy !== null}
          onBusyChange={setArchiving}
        />
      ) : null}
    </section>
  );
}
