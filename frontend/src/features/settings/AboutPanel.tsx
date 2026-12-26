import { useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchAppConfig } from '../../services/config';
import { desktopBridge, type DesktopUpdateChannel, type DesktopUpdateState } from '../../services/desktop';
import {
  checkForAppUpdates,
  PROJECT_GITHUB_URL,
  PROJECT_RELEASES_URL,
  type AppUpdateResult,
  type UpdateChannel,
} from '../../services/appUpdates';
import { LicensePanel } from './LicensePanel';
import { ThirdPartyNotices } from './ThirdPartyNotices';

type VersionState = { kind: 'loading' } | { kind: 'ready'; version: string; harnessVersion: string | null } | { kind: 'failed' };

function formatMb(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 MB';
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function updateMessage(result: AppUpdateResult): string {
  if (result.kind === 'failed') return result.message;
  const label = result.channel === 'prerelease' ? '内测预览版本' : '正式版本';
  if (result.kind === 'not-found') return `未找到可公开查询的${label}，可前往发布页查看。`;
  if (result.kind === 'available') return `发现新版本 ${result.latestVersion}`;
  if (result.kind === 'current') return `当前已是最新${label}。`;
  if (result.kind === 'ahead') return `当前版本高于最新${label} ${result.latestVersion}。`;
  return `找到发布版本 ${result.latestVersion}，暂时无法与当前版本比较。`;
}

function desktopInstallLabel(platform: string): string {
  if (platform === 'win32') return '退出并安装更新';
  if (platform === 'darwin') return '打开安装包';
  return '打开所在目录';
}

export function AboutPanel() {
  const bridge = desktopBridge();
  const hasDesktopUpdater = Boolean(bridge && bridge.checkForUpdates && bridge.getUpdateState);

  const [version, setVersion] = useState<VersionState>({ kind: 'loading' });
  const [reload, setReload] = useState(0);
  const [checking, setChecking] = useState(false);
  const [channel, setChannel] = useState<UpdateChannel>('auto');
  const [update, setUpdate] = useState<AppUpdateResult | null>(null);
  const [desktopUpdate, setDesktopUpdate] = useState<DesktopUpdateState | null>(null);
  const [installNotice, setInstallNotice] = useState<string | null>(null);
  const checkRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    setVersion({ kind: 'loading' });
    void fetchAppConfig(controller.signal).then((result) => {
      if (!live) return;
      setVersion(result.kind === 'ok' && result.config.version.trim()
        ? {
          kind: 'ready', version: result.config.version.trim(),
          harnessVersion: typeof result.config.harnessVersion === 'string' ? result.config.harnessVersion.trim() || null : null,
        } : { kind: 'failed' });
    }).catch(() => { if (live) setVersion({ kind: 'failed' }); });
    return () => { live = false; controller.abort(); };
  }, [reload]);

  useEffect(() => {
    if (!hasDesktopUpdater || !bridge?.getUpdateState) return;
    let live = true;
    void bridge.getUpdateState().then((snapshot) => {
      if (live && snapshot) {
        setDesktopUpdate(snapshot);
        setChannel(snapshot.channel);
      }
    }).catch(() => {});
    const unsubscribe = bridge.onUpdate?.((next) => {
      if (!live) return;
      setDesktopUpdate(next);
      setChannel(next.channel);
    });
    return () => {
      live = false;
      unsubscribe?.();
    };
  }, [bridge, hasDesktopUpdater]);

  useEffect(() => () => { checkRequest.current?.abort(); }, []);

  const handleChannelChange = (next: UpdateChannel) => {
    setChannel(next);
    if (hasDesktopUpdater && bridge?.setUpdatePreferences) {
      void bridge.setUpdatePreferences({ channel: next as DesktopUpdateChannel }).then((res) => {
        if (res.state) setDesktopUpdate(res.state);
      }).catch(() => {});
    }
  };

  const handleAutoCheckChange = (checked: boolean) => {
    if (!hasDesktopUpdater || !bridge?.setUpdatePreferences) return;
    void bridge.setUpdatePreferences({ autoCheck: checked }).then((res) => {
      if (res.state) setDesktopUpdate(res.state);
    }).catch(() => {});
  };

  const check = async () => {
    if (version.kind !== 'ready' || checking) return;
    setInstallNotice(null);
    if (hasDesktopUpdater && bridge?.checkForUpdates) {
      setChecking(true);
      try {
        const next = await bridge.checkForUpdates({ channel: channel as DesktopUpdateChannel });
        setDesktopUpdate(next);
      } finally {
        setChecking(false);
      }
      return;
    }
    const controller = new AbortController();
    checkRequest.current = controller;
    setChecking(true);
    setUpdate(null);
    const result = await checkForAppUpdates(version.version, controller.signal, { channel });
    if (controller.signal.aborted) return;
    setUpdate(result);
    setChecking(false);
  };

  const handleOpenDownloaded = async () => {
    if (!bridge?.openDownloadedUpdate) return;
    const res = await bridge.openDownloadedUpdate();
    if (res.message) setInstallNotice(res.message);
  };

  const isDesktopChecking = checking || desktopUpdate?.phase === 'checking';
  const isDesktopDownloading = desktopUpdate?.phase === 'downloading';
  const downloadPercent = Math.round(Math.max(0, Math.min(1, desktopUpdate?.progress || 0)) * 100);
  const releaseUrl = hasDesktopUpdater ? desktopUpdate?.releaseUrl : (update && 'releaseUrl' in update ? update.releaseUrl : null);

  const linkClass = 'w-fit rounded-control text-ui text-accent-ink underline underline-offset-4 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent';
  return (
    <section aria-label="关于" className="space-y-8" data-testid="about-panel">
      <header className="flex items-center gap-4">
        <img src="/static/logo.svg" alt="" width={48} height={48} className="size-12 shrink-0" />
        <div className="min-w-0">
          <h2 className="text-title font-semibold text-ink">关于 Yanxu Story</h2>
          <p className="mt-1 text-ui text-ink-2">本地优先的长篇创作工作区</p>
        </div>
      </header>

      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] items-center gap-x-6 gap-y-3 text-ui">
        <div className="contents">
          <dt className="text-ink-2">当前版本</dt>
          <dd className="flex min-w-0 flex-wrap items-center gap-3 text-ink">
            <span data-testid="about-version" className="break-all font-mono">
              {version.kind === 'ready' ? `v${version.version.replace(/^[vV]/, '')}` : version.kind === 'loading' ? '正在读取…' : '版本信息暂时无法读取'}
            </span>
            {version.kind === 'failed' ? <Button size="sm" variant="quiet" onClick={() => setReload((value) => value + 1)}>重新读取版本</Button> : null}
          </dd>
        </div>
        <div className="contents">
          <dt className="text-ink-2">Harness 版本</dt>
          <dd data-testid="about-harness-version" className="min-w-0 break-all font-mono text-ink">
            {version.kind === 'loading' ? '正在读取…' : version.kind === 'ready' && version.harnessVersion ? `v${version.harnessVersion.replace(/^[vV]/, '')}` : '暂时无法读取'}
          </dd>
        </div>
      </dl>

      <LicensePanel />

      <section aria-labelledby="about-license-title" className="space-y-2 border-t border-line pt-5">
        <h3 id="about-license-title" className="text-ui font-semibold text-ink">本软件许可</h3>
        <p className="text-ui text-ink-2">
          Yanxu Story 以 GNU Affero General Public License v3 或更高版本（AGPL-3.0-or-later）发布；
          完整许可文本见
          <a className={linkClass} href={`${PROJECT_GITHUB_URL}/blob/main/LICENSE`} target="_blank" rel="noopener noreferrer">项目仓库</a>。
          如果你修改了本程序并让用户经网络与之交互，AGPL 第 13 条要求向他们提供对应源码。
        </p>
      </section>

      <ThirdPartyNotices />

      <section aria-labelledby="about-updates-title" className="space-y-3 border-t border-line pt-5">
        <h3 id="about-updates-title" className="text-ui font-semibold text-ink">软件更新</h3>
        <div className="flex flex-wrap items-center gap-4 text-ui text-ink-2">
          <label className="flex items-center gap-2">
            <span>更新通道</span>
            <select
              aria-label="更新通道"
              value={channel}
              disabled={isDesktopDownloading}
              onChange={(event) => handleChannelChange(event.target.value as UpdateChannel)}
              className="h-8 rounded-control border border-line bg-field px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <option value="auto">自动跟随当前版本</option>
              <option value="stable">正式版</option>
              <option value="prerelease">内测预览版</option>
            </select>
          </label>
          {hasDesktopUpdater ? (
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={desktopUpdate?.autoCheck ?? true}
                onChange={(event) => handleAutoCheckChange(event.target.checked)}
              />
              <span>启动时静默检查更新</span>
            </label>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            size="sm"
            disabled={isDesktopChecking || isDesktopDownloading || version.kind !== 'ready'}
            onClick={() => void check()}
          >
            {isDesktopChecking ? '正在检查…' : '检查更新'}
          </Button>
          {hasDesktopUpdater && desktopUpdate?.phase === 'available' && desktopUpdate.hasChecksum && desktopUpdate.assetName ? (
            <Button size="sm" onClick={() => void bridge?.downloadUpdate?.()}>
              下载并校验{desktopUpdate.assetSize ? ` (${formatMb(desktopUpdate.assetSize)})` : ''}
            </Button>
          ) : null}
          {hasDesktopUpdater && desktopUpdate?.phase === 'downloading' ? (
            <Button size="sm" variant="quiet" onClick={() => void bridge?.cancelUpdateDownload?.()}>
              取消下载
            </Button>
          ) : null}
          {hasDesktopUpdater && desktopUpdate?.phase === 'downloaded' ? (
            <Button size="sm" onClick={() => void handleOpenDownloaded()}>
              {desktopInstallLabel(desktopUpdate.platform)}
            </Button>
          ) : null}
          <a className={linkClass} href={PROJECT_RELEASES_URL} target="_blank" rel="noopener noreferrer">查看所有版本</a>
          {releaseUrl ? (
            <a className={linkClass} href={releaseUrl} target="_blank" rel="noopener noreferrer">查看发布说明</a>
          ) : null}
        </div>
        {hasDesktopUpdater && desktopUpdate?.phase === 'downloading' ? (
          <div className="max-w-md space-y-2">
            <div className="h-2 w-full overflow-hidden rounded-full bg-field">
              <div className="h-full bg-accent transition-[width]" style={{ width: `${downloadPercent}%` }} />
            </div>
            <p role="status" aria-live="polite" className="text-meta text-ink-2">
              {downloadPercent}% · {formatMb(desktopUpdate.downloadedBytes)} / {formatMb(desktopUpdate.totalBytes)}
            </p>
          </div>
        ) : null}
        {hasDesktopUpdater && desktopUpdate?.phase !== 'idle' && desktopUpdate?.phase !== 'downloading' ? (
          <p role="status" aria-live="polite" aria-atomic="true" className="text-ui text-ink-2">
            {isDesktopChecking ? '正在查询最新版本…' : installNotice || desktopUpdate?.message || ''}
            {desktopUpdate?.phase === 'available' && desktopUpdate.assetName && !desktopUpdate.hasChecksum
              ? '（该发布缺少 SHA-256 校验值，已禁用应用内自动下载，请前往发布页核对下载。）'
              : ''}
            {desktopUpdate?.phase === 'downloaded'
              ? desktopUpdate.platform === 'win32'
                ? ' 将先安全停止本地引擎，再启动安装程序（不会删除作品数据）。'
                : desktopUpdate.platform === 'darwin'
                  ? ' 打开后请先退出 Yanxu Story，再将新版本拖入「应用程序」覆盖。'
                  : ' 请解压后替换现有程序目录。'
              : ''}
          </p>
        ) : !hasDesktopUpdater && (checking || update) ? (
          <p role="status" aria-live="polite" aria-atomic="true" className="text-ui text-ink-2">
            {checking ? '正在查询最新版本…' : update ? updateMessage(update) : ''}
          </p>
        ) : null}
      </section>

      <section aria-labelledby="about-project-title" className="space-y-3 border-t border-line pt-5">
        <h3 id="about-project-title" className="text-ui font-semibold text-ink">项目与反馈</h3>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          <a className={linkClass} href={PROJECT_GITHUB_URL} target="_blank" rel="noopener noreferrer">GitHub · SZWzz/yanxu-story</a>
          <a className={linkClass} href={`${PROJECT_GITHUB_URL}/issues`} target="_blank" rel="noopener noreferrer">反馈问题与建议</a>
        </div>
      </section>
    </section>
  );
}
