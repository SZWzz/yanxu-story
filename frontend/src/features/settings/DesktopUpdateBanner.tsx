import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { desktopBridge, type DesktopUpdateState } from '../../services/desktop';

function formatMb(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 MB';
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function actionLabelForPlatform(platform: string): string {
  if (platform === 'win32') return '退出并安装';
  if (platform === 'darwin') return '打开安装包';
  return '打开所在目录';
}

export function DesktopUpdateBanner() {
  const bridge = desktopBridge();
  const [state, setState] = useState<DesktopUpdateState | null>(null);
  const [dismissedVersion, setDismissedVersion] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!bridge || !bridge.getUpdateState || !bridge.onUpdate) return;
    let live = true;
    void bridge.getUpdateState().then((snapshot) => {
      if (live && snapshot) setState(snapshot);
    }).catch(() => {});
    const unsubscribe = bridge.onUpdate((next) => {
      if (live) setState(next);
    });
    return () => {
      live = false;
      unsubscribe();
    };
  }, [bridge]);

  if (!bridge || !state) return null;
  const visible = state.phase === 'available' || state.phase === 'downloading' || state.phase === 'downloaded';
  if (!visible) return null;
  if ((state.phase === 'available' || state.phase === 'downloaded') && state.latestVersion && dismissedVersion === state.latestVersion) return null;

  const handleOpen = async () => {
    if (!bridge.openDownloadedUpdate) return;
    const res = await bridge.openDownloadedUpdate();
    if (res.message) setActionMessage(res.message);
  };

  const percent = Math.round(Math.max(0, Math.min(1, state.progress || 0)) * 100);

  return (
    <aside
      aria-label="桌面版更新提示"
      data-testid="desktop-update-banner"
      className="fixed bottom-4 right-4 z-40 w-[320px] max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-4 text-ui shadow-sm"
    >
      <div className="flex items-start justify-between gap-2">
        <p className="font-semibold text-ink">
          {state.phase === 'downloaded'
            ? `新版本 ${state.latestVersion ?? ''} 已就绪`
            : state.phase === 'downloading'
              ? `正在下载 ${state.latestVersion ?? ''}`
              : `发现新版本 ${state.latestVersion ?? ''}`}
        </p>
        {(state.phase === 'available' || state.phase === 'downloaded') && state.latestVersion ? (
          <button
            type="button"
            className="text-meta text-ink-3 hover:text-ink"
            onClick={() => setDismissedVersion(state.latestVersion)}
          >
            {state.phase === 'downloaded' ? '稍后提醒' : '暂不'}
          </button>
        ) : null}
      </div>

      {state.phase === 'downloading' ? (
        <div className="mt-2 space-y-2">
          <div className="h-2 w-full overflow-hidden rounded-full bg-field">
            <div className="h-full bg-accent transition-[width]" style={{ width: `${percent}%` }} />
          </div>
          <div className="flex items-center justify-between gap-2 text-meta text-ink-2">
            <span>{percent}% · {formatMb(state.downloadedBytes)} / {formatMb(state.totalBytes)}</span>
            <Button size="sm" variant="quiet" onClick={() => void bridge.cancelUpdateDownload?.()}>取消</Button>
          </div>
        </div>
      ) : state.phase === 'downloaded' ? (
        <div className="mt-2 space-y-2">
          <p className="text-meta text-ink-2">
            {actionMessage || (state.platform === 'darwin'
              ? '已通过 SHA-256 校验。打开后请退出程序并拖入「应用程序」覆盖。'
              : state.platform === 'win32'
                ? '已通过 SHA-256 校验。点击后将先停止本地引擎再启动安装程序。'
                : '已通过 SHA-256 校验。请解压后替换现有程序目录。')}
          </p>
          <Button size="sm" onClick={() => void handleOpen()}>{actionLabelForPlatform(state.platform)}</Button>
        </div>
      ) : (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {state.hasChecksum && state.assetName ? (
            <Button size="sm" onClick={() => void bridge.downloadUpdate?.()}>下载并校验</Button>
          ) : null}
          {state.releaseUrl ? (
            <a
              className="text-meta text-accent-ink underline underline-offset-4 hover:text-ink"
              href={state.releaseUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              查看发布页
            </a>
          ) : null}
        </div>
      )}
    </aside>
  );
}
