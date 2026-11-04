import { useCallback, useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchAppConfig } from '../../services/config';
import { desktopBridge, desktopPhaseLabel, type DesktopStatus } from '../../services/desktop';

type Load =
  | { kind: 'loading' }
  | { kind: 'ready'; root: string }
  | { kind: 'failed'; detail: string };

/**
 * 「工作区」设置：显示后端真正写入的那一个绝对目录，并（只在桌面版里）提供切换入口。
 *
 * 三条界线：
 * 1. 显示的是 `/api/config` 报的 `workspaceRoot`，不是前端拼出来的路径 —— 界面说
 *    「项目会建在这里」时，那个位置必须就是后端实际写入的位置；
 * 2. 切换由主进程弹系统对话框并重启服务，浏览器页面拿不到也不该拿到任意路径；
 * 3. 切换**只换位置**：旧目录里的项目与 `.storyide` 不移动、不复制、不删除，文案必须说出来。
 */
export function WorkspacePanel() {
  const bridge = desktopBridge();
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [status, setStatus] = useState<DesktopStatus | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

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
  }, [refresh]);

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
  }, [bridge]);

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

  return (
    <section aria-label="工作区" className="space-y-6" data-testid="workspace-panel">
      <header>
        <h2 className="text-title font-semibold text-ink">存储位置</h2>
        <p className="mt-1 text-ui text-ink-2">
          项目、文稿和 <code>.storyide</code> 状态都保存在下面这个文件夹里。
        </p>
      </header>

      <div className="space-y-1">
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
      </div>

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

      <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
        {bridge ? (
          <>
            <Button size="sm" variant="quiet" onClick={() => void switchWorkspace()} disabled={busy} data-testid="workspace-switch">
              {busy ? '正在切换…' : '更改位置…'}
            </Button>
            <Button size="sm" variant="quiet" onClick={() => void reveal()}>
              在文件管理器中打开
            </Button>
          </>
        ) : (
          <p className="text-ui text-ink-2" data-testid="workspace-browser-note">
            浏览器版的位置由启动命令决定（<code>NOTES_DIR</code> 或 <code>config.yaml</code> 的{' '}
            <code>storage.notes_dir</code>）；桌面版可以在这里直接更改。
          </p>
        )}
      </div>

      {notice ? (
        <p role="status" className="text-ui text-ink-2" data-testid="workspace-notice">{notice}</p>
      ) : null}

      <p className="text-meta text-ink-3">
        更换位置只切换工作区：旧位置的数据不会移动、复制或删除，仍然留在原来的文件夹里。
        新建项目会存放在当前工作区内，并按项目 ID 隔离。
      </p>
    </section>
  );
}
