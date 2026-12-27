import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  backupDownloadUrl,
  buildBackupFilename,
  createProjectBackup,
  fetchProjectBackups,
  importProjectBackup,
  restoreProjectBackup,
  type ProjectBackupItem,
} from '../../services/backups';
import { fetchAppConfig, fetchHealth, type HealthReport } from '../../services/config';
import { fetchProjectCatalog, type ProjectCatalog } from '../../services/projects';
import { desktopBridge, desktopPhaseLabel, type DesktopStatus } from '../../services/desktop';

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
  if (status === 'degraded') return '降级';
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

/**
 * 「工作区」设置：显示后端真正写入的那一个绝对目录，并（只在桌面版里）提供切换入口。
 *
 * 三条界线：
 * 1. 显示的是 `/api/config` 报的 `workspaceRoot`，不是前端拼出来的路径 —— 界面说
 *    「项目会建在这里」时，那个位置必须就是后端实际写入的位置；
 * 2. 切换由主进程弹系统对话框并重启服务，浏览器页面拿不到也不该拿到任意路径；
 * 3. 切换**只换位置**：旧目录里的项目与 `.storyide` 不移动、不复制、不删除，文案必须说出来。
 */
export function WorkspacePanel({
  projectId,
  onSwitchProject,
}: {
  projectId?: string;
  onSwitchProject?: (projectId: string) => void;
} = {}) {
  const bridge = desktopBridge();
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [catalog, setCatalog] = useState<CatalogLoad>({ kind: 'loading' });
  const [health, setHealth] = useState<HealthLoad>({ kind: 'loading' });
  const [status, setStatus] = useState<DesktopStatus | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [backingUp, setBackingUp] = useState(false);
  const [backups, setBackups] = useState<ProjectBackupItem[]>([]);
  const [backupsLoading, setBackupsLoading] = useState(false);
  const [backupsError, setBackupsError] = useState<string | null>(null);
  const [restoreTarget, setRestoreTarget] = useState<ProjectBackupItem | null>(null);
  const [restoreName, setRestoreName] = useState('');
  const [restoring, setRestoring] = useState(false);
  const [importing, setImporting] = useState(false);
  const [lastRestored, setLastRestored] = useState<{ projectId: string; name: string } | null>(null);
  const importInputRef = useRef<HTMLInputElement>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const refresh = useCallback((signal?: AbortSignal) => {
    setLoad({ kind: 'loading' });
    return fetchAppConfig(signal).then((result) => {
      if (result.kind === 'ok' && result.config.workspaceRoot) {
        setLoad({ kind: 'ready', root: result.config.workspaceRoot });
        return;
      }
      setLoad({ kind: 'failed', detail: result.kind === 'ok' ? '后端没有报告工作区位置' : '读取工作区位置失败' });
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
    void bridge.getStatus().then((next) => {
      if (live) setStatus(next);
    });
    const unsubscribe = bridge.onStatus((next) => {
      if (live) setStatus(next);
    });
    return () => {
      live = false;
      unsubscribe();
    };
  }, [bridge, reloadToken]);

  const switchWorkspace = async () => {
    if (!bridge || busy) return;
    setBusy(true);
    setNotice(null);
    try {
      const result = await bridge.switchWorkspace();
      if (result.kind === 'canceled') setNotice('已取消，工作区没有改变。');
      else if (result.kind === 'refused') setNotice(result.status.error?.message ?? '这个位置不能用作工作区。');
      else if (result.kind === 'switched') setNotice('已切换工作区，本地引擎正在重启。');
    } catch {
      setNotice('切换没有完成；工作区保持不变。');
    } finally {
      setBusy(false);
    }
  };

  const reveal = async () => {
    if (!bridge) return;
    const result = await bridge.revealWorkspace();
    if (result.kind === 'failed') setNotice('无法打开这个文件夹。');
  };

  const restartEngine = async () => {
    if (!bridge || busy) return;
    setBusy(true);
    setNotice(null);
    try {
      await bridge.restartServer();
      setNotice('已请求重启本地引擎。');
    } catch {
      setNotice('重启本地引擎失败，请稍后重试。');
    } finally {
      setBusy(false);
    }
  };

  const refreshHealth = useCallback(async () => {
    const result = await fetchHealth();
    if (result.kind === 'ok') {
      setHealth({ kind: 'ready', health: result.health });
    }
  }, []);

  const refreshBackups = useCallback(async () => {
    if (!projectId) {
      setBackups([]);
      setBackupsError(null);
      return;
    }
    setBackupsLoading(true);
    setBackupsError(null);
    const result = await fetchProjectBackups(projectId);
    setBackupsLoading(false);
    if (result.kind === 'ok') {
      setBackups(result.backups);
      return;
    }
    setBackupsError(result.kind === 'unauthorized' ? '需要登录才能查看备份列表。' : result.detail);
  }, [projectId]);

  useEffect(() => {
    void refreshBackups();
  }, [refreshBackups, reloadToken]);

  const confirmRestore = async () => {
    if (!projectId || !restoreTarget || restoring) return;
    const trimmed = restoreName.trim();
    if (!trimmed) {
      setNotice('请输入恢复后的新副本名称。');
      return;
    }
    setRestoring(true);
    setNotice(null);
    const result = await restoreProjectBackup(projectId, restoreTarget.path, trimmed);
    setRestoring(false);
    if (result.kind !== 'ok') {
      setNotice(result.kind === 'unauthorized' ? '需要登录后才能恢复备份。' : `恢复失败：${result.detail}`);
      return;
    }
    setRestoreTarget(null);
    setRestoreName('');
    if (result.restoredProjectId) {
      setLastRestored({ projectId: result.restoredProjectId, name: result.name || trimmed });
    }
    setNotice(`已恢复为新项目「${result.name || trimmed}」（ID：${result.restoredProjectId || trimmed}），未覆盖当前文稿。`);
    setReloadToken((value) => value + 1);
  };

  const handleImportFile = async (file: File | undefined) => {
    if (!projectId || !file || importing) return;
    setImporting(true);
    setNotice(null);
    const result = await importProjectBackup(projectId, file);
    setImporting(false);
    if (result.kind !== 'ok') {
      setNotice(result.kind === 'unauthorized' ? '需要登录后才能导入备份。' : `导入失败：${result.detail}`);
      return;
    }
    if (result.restoredProjectId) {
      setLastRestored({ projectId: result.restoredProjectId, name: result.name });
    }
    setNotice(`已导入并恢复为新项目「${result.name}」（ID：${result.restoredProjectId}）。`);
    setReloadToken((value) => value + 1);
  };

  const backupNow = async () => {
    if (!projectId || backingUp) return;
    setBackingUp(true);
    setNotice(null);
    const filename = buildBackupFilename(projectId);
    const destination = load.kind === 'ready'
      ? `${load.root.replace(/[\\/]+$/, '')}/.storyide/backups/${filename}`
      : null;
    const result = await createProjectBackup(projectId, destination);
    setBackingUp(false);
    if (result.kind === 'unauthorized') {
      setNotice('需要登录后才能备份项目。');
      return;
    }
    if (result.kind === 'failed') {
      setNotice(`备份失败：${result.detail}`);
      return;
    }
    const relIdx = result.path.indexOf('.storyide/backups/');
    const displayPath = relIdx >= 0 ? result.path.slice(relIdx) : result.path;
    setNotice(`已创建备份：${displayPath}`);
    void refreshHealth();
    void refreshBackups();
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
          onClick={() => setReloadToken((value) => value + 1)}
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
                <dt className="w-28 shrink-0 text-ink-3">引擎内核版本</dt>
                <dd className="text-ink-2">{health.health.harness.installed}</dd>
              </div>
            ) : null}
            {health.health.code?.stale ? (
              <div className="flex gap-2 text-ui">
                <dt className="w-28 shrink-0 text-ink-3">代码</dt>
                <dd className="text-orange">进程代码落后于磁盘，需要重启</dd>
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
              {status ? desktopPhaseLabel(status.phase) : '正在读取桌面状态…'}
              {status?.hadExistingVault ? ' · 已打开现有工作区' : ''}
            </p>
            {status?.error ? (
              <p role="alert" className="text-ui text-red" data-testid="workspace-desktop-error">
                {status.error.message}
                {status.error.detail ? `（${status.error.detail}）` : ''}
              </p>
            ) : null}
          </div>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          {projectId ? (
            <Button
              size="sm"
              variant="accent"
              onClick={() => void backupNow()}
              disabled={backingUp}
              data-testid="workspace-backup-now"
            >
              {backingUp ? '正在备份…' : '立即备份当前项目'}
            </Button>
          ) : null}
          {bridge ? (
            <>
              <Button size="sm" variant="quiet" onClick={() => void switchWorkspace()} disabled={busy} data-testid="workspace-switch">
                {busy ? '正在切换…' : '更改位置…'}
              </Button>
              <Button size="sm" variant="quiet" onClick={() => void reveal()}>
                在文件管理器中打开
              </Button>
              <Button size="sm" variant="quiet" onClick={() => void restartEngine()} disabled={busy} data-testid="workspace-restart-engine">
                重启本地引擎
              </Button>
            </>
          ) : (
            <p className="text-ui text-ink-2" data-testid="workspace-browser-note">
              浏览器版由启动命令决定位置（<code>NOTES_DIR</code>）；桌面版可在此更改。
            </p>
          )}
        </div>
        {notice ? (
          <p role="status" className="text-ui text-ink-2" data-testid="workspace-notice">{notice}</p>
        ) : null}
        <p className="text-meta text-ink-3">
          更换位置不会移动旧数据；新项目建在当前工作区。
        </p>
      </section>

      {projectId ? (
        <section aria-label="项目备份与恢复" className="space-y-3 border-t border-line pt-4" data-testid="workspace-backups">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-ui font-semibold text-ink">项目备份与恢复</h3>
            <div className="flex flex-wrap items-center gap-2">
              <input
                ref={importInputRef}
                type="file"
                accept=".zip,application/zip"
                className="hidden"
                aria-label="选择外部备份文件"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = '';
                  void handleImportFile(file);
                }}
              />
              <Button
                size="sm"
                variant="quiet"
                disabled={importing}
                onClick={() => importInputRef.current?.click()}
              >
                {importing ? '正在导入…' : '导入外部备份…'}
              </Button>
              <Button size="sm" variant="quiet" disabled={backupsLoading} onClick={() => void refreshBackups()}>
                刷新列表
              </Button>
            </div>
          </div>
          {lastRestored && onSwitchProject ? (
            <div
              role="status"
              className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-green/40 bg-green-tint/40 px-3 py-2 text-ui text-ink"
            >
              <span>已恢复项目「{lastRestored.name}」（{lastRestored.projectId}），已在项目目录中登记。</span>
              <Button
                size="sm"
                variant="accent"
                onClick={() => onSwitchProject(lastRestored.projectId)}
              >
                立即切换到恢复的项目
              </Button>
            </div>
          ) : null}
          {backupsLoading ? (
            <p role="status" className="text-meta text-ink-3">正在读取备份列表…</p>
          ) : backupsError ? (
            <p role="alert" className="text-meta text-orange">{backupsError}</p>
          ) : backups.length === 0 ? (
            <p className="rounded-control border border-dashed border-line bg-inset/40 px-3 py-2 text-meta text-ink-3">
              暂无备份文件；点击上方「立即备份当前项目」生成第一份快照。
            </p>
          ) : (
            <ul className="divide-y divide-line-soft rounded-card border border-line bg-page">
              {backups.map((item) => (
                <li key={item.filename} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-ui">
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-2">
                      <span className="truncate font-mono text-ui text-ink">{item.filename}</span>
                      <span className={item.projectMatch ? 'rounded-chip bg-green-tint px-1.5 text-meta text-green' : 'rounded-chip bg-inset px-1.5 text-meta text-ink-3'}>
                        {item.projectMatch ? '当前项目' : '其他项目'}
                      </span>
                    </p>
                    <p className="text-meta text-ink-3">
                      {item.sizeBytes > 0 ? `${Math.max(1, Math.round(item.sizeBytes / 1024))} KB` : '未知大小'}
                      {item.createdAt ? ` · ${new Date(item.createdAt).toLocaleString('zh-CN')}` : ''}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <a
                      href={backupDownloadUrl(projectId, item.filename)}
                      download={item.filename}
                      className="inline-flex h-8 items-center rounded-control border border-line bg-field px-3 text-ui font-medium text-ink-2 transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      下载
                    </a>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setRestoreTarget(item);
                        setRestoreName(`${item.filename.replace(/\.zip$/i, '')}-restored`);
                      }}
                    >
                      恢复为新副本…
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}

          {restoreTarget ? (
            <div
              role="region"
              aria-label="恢复备份为新副本"
              className="space-y-3 rounded-card border border-accent-ring bg-accent-tint/30 p-3"
            >
              <p className="text-meta text-ink-2">
                将 <span className="font-mono text-ink">{restoreTarget.filename}</span> 恢复为新项目并登记到项目目录（标识符基于{' '}
                <span className="font-mono text-ink">{restoreName.trim() || '<副本名>'}</span>
                ），不会覆盖当前正在写的文稿。
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  aria-label="新副本名称"
                  value={restoreName}
                  onChange={(e) => setRestoreName(e.target.value)}
                  placeholder="例如：alpha-restored"
                  className="h-8 min-w-[200px] flex-1 rounded-control border border-line-strong bg-field px-3 font-mono text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
                <Button size="sm" variant="accent" disabled={restoring || !restoreName.trim()} onClick={() => void confirmRestore()}>
                  {restoring ? '正在恢复…' : '确认恢复'}
                </Button>
                <Button size="sm" variant="quiet" disabled={restoring} onClick={() => setRestoreTarget(null)}>
                  取消
                </Button>
              </div>
            </div>
          ) : null}
        </section>
      ) : null}
    </section>
  );
}
