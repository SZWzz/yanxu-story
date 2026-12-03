import { useEffect, useState } from 'react';

import { fetchLicenseNotices, type LicenseNotice } from '../../services/licenses';

type State =
  | { kind: 'loading' }
  | { kind: 'ready'; notices: LicenseNotice[] }
  | { kind: 'failed'; detail: string };

/**
 * 安装包里随附的第三方许可全文（P1 合规）。
 *
 * 这里**不**内置一份摘要：许可是法律文本，界面只链接到 `/api/licenses/…` 的原文，
 * 复制到前端会让"包里的 notices"和"界面上显示的"变成两份可以各自漂移的东西。
 */
export function ThirdPartyNotices() {
  const [state, setState] = useState<State>({ kind: 'loading' });

  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    setState({ kind: 'loading' });
    void fetchLicenseNotices(controller.signal)
      .then((notices) => { if (live) setState({ kind: 'ready', notices }); })
      .catch((error: unknown) => {
        if (!live || (error as Error)?.name === 'AbortError') return;
        setState({ kind: 'failed', detail: (error as Error)?.message || 'unavailable' });
      });
    return () => { live = false; controller.abort(); };
  }, []);

  const linkClass = 'w-fit rounded-control text-ui text-accent-ink underline underline-offset-4 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent';

  return (
    <section aria-labelledby="third-party-title" className="space-y-3 border-t border-line pt-6">
      <h3 id="third-party-title" className="text-ui font-semibold text-ink">第三方许可</h3>
      <p className="text-ui text-ink-2">
        本产品包含以 MIT / Apache-2.0 等许可分发的第三方组件；全文随安装包分发，也可在这里查看。
      </p>
      {state.kind === 'loading' ? <p role="status" className="text-ui text-ink-2">正在读取许可全文…</p> : null}
      {state.kind === 'failed' ? (
        <p role="status" className="text-ui text-ink-2">许可全文暂时无法读取（{state.detail}）。</p>
      ) : null}
      {state.kind === 'ready' && state.notices.length === 0 ? (
        <p role="status" data-testid="third-party-empty" className="text-ui text-ink-2">
          这份安装里没有附带第三方许可全文。若你用的是正式安装包，请反馈——许可全文必须随包分发。
        </p>
      ) : null}
      {state.kind === 'ready' && state.notices.length > 0 ? (
        <ul data-testid="third-party-list" className="space-y-2">
          {state.notices.map((notice) => (
            <li key={notice.name}>
              <a className={linkClass} href={`/api/licenses/${encodeURIComponent(notice.name)}`} target="_blank" rel="noopener noreferrer">
                {notice.name}
              </a>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
