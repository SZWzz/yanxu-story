import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import { authorErrorDetail } from '../../lib/authorLabels';
import { handleFocusTrapKey } from '../../lib/focusTrap';
import { Button } from '../ui/Button';

interface ShareProps {
  projectId: string;
  notePath: string;
  title: string;
  pendingSave?: boolean;
  onClose: () => void;
}

type ShareState = { shared: false } | { shared: true; url: string };

function confirmedLink(body: unknown, projectId: string): string | null {
  if (!body || typeof body !== 'object' || !('url' in body) || !('token' in body)
    || typeof body.url !== 'string' || typeof body.token !== 'string' || !body.token) return null;
  try {
    const url = new URL(body.url);
    if (!['http:', 'https:'].includes(url.protocol) || !url.pathname.endsWith('/share/' + body.token)
      || url.searchParams.get('project_id') !== projectId) return null;
    return url.href;
  } catch {
    return null;
  }
}

export function NoteShareDialog(props: ShareProps) {
  const encoded = props.notePath.split('/').map(encodeURIComponent).join('/');
  const endpoint = `/api/share/${encoded}?project_id=${encodeURIComponent(props.projectId)}`;
  return <NoteSharePanel key={endpoint} {...props} endpoint={endpoint} />;
}

function NoteSharePanel({
  projectId, title, pendingSave, onClose, endpoint,
}: ShareProps & { endpoint: string }) {
  const [info, setInfo] = useState<ShareState | null>(null);
  const [reading, setReading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef<HTMLButtonElement>(null);

  // The submitting button is disabled, then replaced. Move focus after the
  // DOM commit so Escape and Tab never fall through to the editor.
  useLayoutEffect(() => {
    (busy ? panel : close).current?.focus();
  }, [busy, reading]);

  useEffect(() => {
    if (!reading) return;
    const controller = new AbortController();
    void (async () => {
      try {
        const res = await fetch(endpoint, {
          credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
        });
        const payload = await res.json().catch(() => null);
        if (controller.signal.aborted) return;
        if (!res.ok) {
          setError(`读取分享状态失败（${authorErrorDetail(`http_${res.status}`)}）`);
        } else if (payload?.shared === false) {
          setInfo({ shared: false });
        } else {
          const url = confirmedLink(payload, projectId);
          if (payload?.shared === true && url) setInfo({ shared: true, url });
          else setError('未确认这篇文稿的分享状态，请重新读取。');
        }
      } catch {
        if (!controller.signal.aborted) setError('网络不可用，无法读取分享状态。');
      } finally {
        if (!controller.signal.aborted) setReading(false);
      }
    })();
    return () => controller.abort();
  }, [endpoint, projectId, reading]);

  const changeLink = async () => {
    if (!info || busy || (!info.shared && pendingSave)) return;
    const revoke = info.shared;
    setBusy(true);
    setNotice('');
    setError('');
    try {
      const res = await fetch(endpoint, {
        credentials: 'same-origin',
        ...(revoke ? { method: 'DELETE' } : {
          method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ theme: 'light' }),
        }),
      });
      const payload = await res.json().catch(() => null);
      if (!res.ok || payload?.success !== true) throw new Error('missing receipt');
      if (revoke) {
        setInfo({ shared: false });
        setNotice('已撤销分享链接，原地址立即失效。');
      } else {
        const url = confirmedLink(payload, projectId);
        if (!url) throw new Error('missing link');
        setInfo({ shared: true, url });
        setNotice('已生成分享链接。');
      }
    } catch {
      setInfo(null);
      setError(`${revoke ? '撤销' : '创建'}结果未确认，请重新读取分享状态。`);
    } finally {
      setBusy(false);
    }
  };

  const copyLink = async () => {
    if (!info?.shared) return;
    try {
      await navigator.clipboard.writeText(info.url);
      setNotice('链接已复制到剪贴板。');
    } catch {
      setNotice('请选择并手动复制链接。');
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4">
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label="分享文稿"
        aria-busy={busy}
        tabIndex={-1}
        data-testid="note-share-dialog"
        className="flex max-h-[calc(100dvh-32px)] w-full min-w-0 max-w-md flex-col gap-3 overflow-y-auto rounded-window border border-line bg-surface p-4 text-ui text-ink shadow-overlay"
        onKeyDown={event => {
          if (event.key === 'Escape' && !event.nativeEvent.isComposing) {
            event.preventDefault();
            event.stopPropagation();
            if (!busy) onClose();
          }
          if ((busy && event.key === 'Tab') || handleFocusTrapKey(event, panel.current)) event.preventDefault();
        }}
      >
        <header className="flex items-center justify-between gap-2">
          <h2 className="min-w-0 truncate text-title font-semibold" title={title}>分享《{title}》</h2>
          <Button ref={close} size="sm" className="shrink-0" variant="quiet" onClick={onClose} disabled={busy}>关闭</Button>
        </header>
        <p className="leading-relaxed text-ink-2">
          获得链接的人无需登录，即可阅读这篇文稿和之后保存的修改。链接通常只在本机或局域网内可用。
        </p>
        {pendingSave && <p className="text-meta text-orange">有未保存或待核对的修改，分享页只显示已保存的正文。</p>}
        {reading && <p role="status" className="text-meta text-ink-3">正在读取分享状态…</p>}
        {error && <p role="alert" className="text-meta text-red">{error}</p>}
        {notice && <p role="status" className="text-meta text-ink-2">{notice}</p>}
        {info?.shared && (
          <input
            readOnly
            aria-label="分享链接地址"
            value={info.url}
            className="h-11 w-full min-w-0 rounded-control border border-line-strong bg-field px-2 font-mono text-meta text-ink sm:h-8"
            onFocus={(event) => event.currentTarget.select()}
          />
        )}
        {!reading && (
          <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
            {!info ? (
              <Button variant="secondary" onClick={() => { setError(''); setReading(true); }}>重新读取</Button>
            ) : info.shared ? (
              <>
                <Button variant="quiet" disabled={busy} className="mr-auto text-red" onClick={() => void changeLink()}>
                  {busy ? '正在撤销…' : '撤销分享'}
                </Button>
                <Button variant="accent" disabled={busy} onClick={() => void copyLink()}>复制链接</Button>
              </>
            ) : (
              <Button variant="accent" disabled={busy || pendingSave} onClick={() => void changeLink()}>
                {busy ? '正在创建…' : '生成分享链接'}
              </Button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
