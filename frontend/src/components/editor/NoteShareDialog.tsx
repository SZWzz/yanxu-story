import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useState } from 'react';
import { Button } from '../ui/Button';

interface ShareInfo {
  shared: boolean;
  token?: string;
  url?: string;
  theme?: string;
}

function encodeNotePath(notePath: string): string {
  return notePath
    .split('/')
    .map((segment) => encodeURIComponent(segment))
    .join('/');
}

export function NoteShareDialog({
  projectId,
  notePath,
  title,
  onClose,
}: {
  projectId: string;
  notePath: string;
  title: string;
  onClose: () => void;
}) {
  const [info, setInfo] = useState<ShareInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const endpoint = `/api/share/${encodeNotePath(notePath)}?project_id=${encodeURIComponent(projectId)}`;

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    void fetch(endpoint, { credentials: 'same-origin' })
      .then(async (res) => {
        if (!live) return;
        const payload = await res.json().catch(() => null);
        if (!res.ok) {
          setError(`读取分享状态失败（${authorErrorDetail(`http_${res.status}`)}）`);
        } else {
          setInfo((payload as ShareInfo) ?? { shared: false });
        }
      })
      .catch(() => {
        if (live) setError('网络不可用，无法读取分享状态。');
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => { live = false; };
  }, [endpoint]);

  const createLink = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ theme: 'light' }),
      });
      const payload = await res.json().catch(() => null);
      if (!res.ok) {
        setError(`创建分享链接失败（${authorErrorDetail(`http_${res.status}`)}）`);
      } else {
        const body = payload as { token?: string; url?: string; theme?: string };
        setInfo({ shared: true, token: body.token, url: body.url, theme: body.theme });
        setNotice('已生成分享链接。');
      }
    } catch {
      setError('网络不可用，无法创建分享链接。');
    } finally {
      setBusy(false);
    }
  };

  const revokeLink = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await fetch(endpoint, { method: 'DELETE', credentials: 'same-origin' });
      if (!res.ok) {
        setError(`撤销分享失败（${authorErrorDetail(`http_${res.status}`)}）`);
      } else {
        setInfo({ shared: false });
        setNotice('已撤销分享链接，原地址立即失效。');
      }
    } catch {
      setError('网络不可用，无法撤销分享链接。');
    } finally {
      setBusy(false);
    }
  };

  const copyLink = async () => {
    if (!info?.url) return;
    try {
      await navigator.clipboard.writeText(info.url);
      setNotice('链接已复制到剪贴板。');
    } catch {
      setNotice('请手动选中并复制上方链接。');
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="分享文稿"
      data-testid="note-share-dialog"
      className="fixed inset-0 z-50 grid place-items-center bg-canvas/80 p-4"
      onKeyDown={(e) => { if (e.key === 'Escape' && !busy) onClose(); }}
    >
      <div className="flex w-full max-w-[460px] flex-col gap-3 rounded-window border border-line bg-surface p-4 text-ui text-ink shadow-overlay">
        <header className="flex items-center justify-between gap-2 border-b border-line-soft pb-2">
          <h2 className="truncate text-title font-semibold">分享：{title}</h2>
          <Button size="xs" variant="quiet" disabled={busy} onClick={onClose}>关闭</Button>
        </header>

        <p className="rounded-control border border-orange/30 bg-orange-tint px-3 py-2 text-meta text-orange">
          任何能打开链接的人都可以免登录阅读这篇文稿。通常只能在本机或局域网打开。若工作区已对外开放，请谨慎分享。
        </p>

        {loading ? <p role="status" className="text-meta text-ink-3">正在读取分享状态…</p> : null}
        {error ? <p role="alert" className="text-meta text-red">{error}</p> : null}
        {notice ? <p role="status" className="text-meta text-green">{notice}</p> : null}

        {!loading && info?.shared && info.url ? (
          <div className="space-y-2 rounded-card border border-line bg-inset p-3">
            <p className="text-meta font-medium text-ink-2">当前分享链接</p>
            <input
              readOnly
              aria-label="分享链接地址"
              value={info.url}
              className="h-8 w-full rounded-control border border-line-strong bg-field px-2 font-mono text-meta text-ink"
              onFocus={(e) => e.currentTarget.select()}
            />
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="accent" onClick={() => void copyLink()}>复制链接</Button>
              <Button size="sm" variant="danger" disabled={busy} onClick={() => void revokeLink()}>
                {busy ? '正在撤销…' : '撤销分享'}
              </Button>
            </div>
          </div>
        ) : null}

        {!loading && !info?.shared ? (
          <div className="flex items-center justify-between gap-2 rounded-card border border-dashed border-line bg-inset p-3">
            <span className="text-meta text-ink-2">这篇文稿尚未开启分享。</span>
            <Button size="sm" variant="accent" disabled={busy} onClick={() => void createLink()}>
              {busy ? '正在创建…' : '生成分享链接'}
            </Button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
