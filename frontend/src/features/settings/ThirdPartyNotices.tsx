import { useEffect, useState } from 'react';
import { Modal } from '@heroui/react';
import { Check, Copy, OpenNewWindow, Page, Xmark } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { MarkdownPreview } from '../../components/editor/MarkdownPreview';
import { fetchLicenseNotices, fetchLicenseText, type LicenseNotice } from '../../services/licenses';

type State =
  | { kind: 'loading' }
  | { kind: 'ready'; notices: LicenseNotice[] }
  | { kind: 'failed'; detail: string };

type ViewerState =
  | { kind: 'loading' }
  | { kind: 'ready'; text: string }
  | { kind: 'failed'; detail: string };

const KNOWN_NOTICE_META: Record<string, { order: number; title: string; badge: string; description: string }> = {
  'yanxu-story-frontend-third-party-notices.md': {
    order: 1,
    title: '前端第三方依赖许可清单',
    badge: '摘要',
    description: '前端直接依赖、来源与许可边界',
  },
  'yanxu-story-backend-third-party-notices.md': {
    order: 2,
    title: '后端与离线浏览器库许可清单',
    badge: '摘要',
    description: 'Python 运行时依赖与随包浏览器库',
  },
  'beautiful-ui-MIT.txt': {
    order: 3,
    title: 'beautiful-ui 许可声明',
    badge: 'MIT',
    description: '部分界面原语与交互模式参考',
  },
  'react-bits-MIT-Commons-Clause.txt': {
    order: 4,
    title: 'react-bits 许可声明',
    badge: 'MIT + CC',
    description: 'PanelReveal 动效参考（禁止单独再分发组件）',
  },
  'frontend-bundled-licenses.txt': {
    order: 5,
    title: '前端依赖完整许可原文',
    badge: '原文合集',
    description: '自动汇总的运行时 npm 包许可全文',
  },
  'backend-runtime-licenses.txt': {
    order: 6,
    title: '后端依赖完整许可原文',
    badge: '原文合集',
    description: '自动汇总的 Python 依赖许可全文',
  },
};

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function noticeUrl(name: string): string {
  return `/api/licenses/${encodeURIComponent(name)}`;
}

/**
 * 安装包里随附的第三方许可全文（P1 合规）。
 *
 * 这里**不**内置一份摘要：许可是法律文本，弹窗与链接都直接读取 `/api/licenses/…` 原文；
 * `.md` 经既有安全预览器 `MarkdownPreview` 排版呈现，`.txt` 以舒适的等宽卡片展示。
 */
export function ThirdPartyNotices() {
  const [state, setState] = useState<State>({ kind: 'loading' });
  const [selected, setSelected] = useState<LicenseNotice | null>(null);
  const [viewer, setViewer] = useState<ViewerState>({ kind: 'loading' });
  const [copied, setCopied] = useState(false);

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

  useEffect(() => {
    if (!selected) return;
    let live = true;
    const controller = new AbortController();
    setViewer({ kind: 'loading' });
    setCopied(false);
    void fetchLicenseText(selected.name, controller.signal)
      .then((text) => { if (live) setViewer({ kind: 'ready', text }); })
      .catch((error: unknown) => {
        if (!live || (error as Error)?.name === 'AbortError') return;
        setViewer({ kind: 'failed', detail: (error as Error)?.message || 'unavailable' });
      });
    return () => { live = false; controller.abort(); };
  }, [selected]);

  const handleCopy = async () => {
    if (viewer.kind !== 'ready') return;
    try {
      await navigator.clipboard.writeText(viewer.text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  const selectedMeta = selected ? KNOWN_NOTICE_META[selected.name] : undefined;
  const selectedIsMarkdown = selected ? /\.md$/i.test(selected.name) : false;
  const availableNotices = state.kind === 'ready'
    ? [...state.notices].sort((a, b) => {
      const orderA = KNOWN_NOTICE_META[a.name]?.order ?? 99;
      const orderB = KNOWN_NOTICE_META[b.name]?.order ?? 99;
      return orderA !== orderB ? orderA - orderB : a.name.localeCompare(b.name);
    })
    : [];

  const handleOpenInternalNotice = (target: string) => {
    const clean = target.replace(/^\.\//, '');
    const matched = availableNotices.find((item) => item.name === clean);
    if (matched) setSelected(matched);
  };

  return (
    <section aria-labelledby="third-party-title" className="space-y-3 border-t border-line pt-5">
      <h3 id="third-party-title" className="text-ui font-semibold text-ink">第三方许可</h3>
      {state.kind === 'loading' ? <p role="status" className="text-ui text-ink-2">正在读取许可全文…</p> : null}
      {state.kind === 'failed' ? (
        <p role="status" className="text-ui text-ink-2">许可全文暂时无法读取（{state.detail}）。</p>
      ) : null}
      {state.kind === 'ready' && state.notices.length === 0 ? (
        <p role="status" data-testid="third-party-empty" className="rounded-control border border-dashed border-line bg-inset/40 px-3 py-2 text-ui text-ink-2">
          这份安装没有附带第三方许可全文；正式安装包必须带。
        </p>
      ) : null}
      {state.kind === 'ready' && availableNotices.length > 0 ? (
        <ul data-testid="third-party-list" className="divide-y divide-line-soft overflow-hidden rounded-card border border-line bg-page">
          {availableNotices.map((notice) => {
            const meta = KNOWN_NOTICE_META[notice.name];
            const title = meta?.title ?? notice.name;
            return (
              <li key={notice.name}>
                <button
                  type="button"
                  onClick={() => setSelected(notice)}
                  className="flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
                >
                  <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-control border border-line-soft bg-field text-ink-2">
                    <Page className="size-4" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="text-ui font-medium text-ink">{title}</span>
                      {meta?.badge ? (
                        <span className="shrink-0 rounded-chip bg-accent-tint px-1.5 text-meta font-medium text-accent-ink">
                          {meta.badge}
                        </span>
                      ) : null}
                    </span>
                    <span className="mt-1 block truncate text-meta text-ink-3">
                      {meta?.description ? `${meta.description} · ` : ''}
                      <span className="font-mono">{notice.name}</span>
                      {' · '}
                      <span className="tabular-nums">{formatBytes(notice.bytes)}</span>
                    </span>
                  </span>
                  <span className="shrink-0 text-meta font-medium text-accent-ink">
                    查看
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}

      <Modal.Backdrop
        isOpen={selected !== null}
        isDismissable
        onOpenChange={(next) => {
          if (!next) setSelected(null);
        }}
        className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 max-sm:p-0"
      >
        <Modal.Container
          placement="center"
          scroll="inside"
          size="lg"
          className="flex w-full max-w-[840px] flex-col p-0 max-sm:max-w-none"
        >
          <Modal.Dialog
            aria-label={selectedMeta?.title ?? selected?.name ?? '第三方许可'}
            data-testid="license-notice-modal"
            className="flex max-h-[86dvh] w-full flex-col overflow-hidden rounded-window bg-surface text-ink shadow-overlay outline-none max-sm:h-dvh max-sm:max-h-dvh max-sm:rounded-none"
          >
            <Modal.Header className="shrink-0 border-b border-line px-5 py-4 max-sm:px-4">
              <div className="flex w-full min-w-0 items-center gap-3">
                <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-control border border-line-soft bg-field text-ink-2">
                  <Page className="size-4" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Modal.Heading className="truncate text-title font-semibold text-ink">
                      {selectedMeta?.title ?? selected?.name}
                    </Modal.Heading>
                    {selectedMeta?.badge ? (
                      <span className="shrink-0 rounded-chip bg-accent-tint px-1.5 text-meta font-medium text-accent-ink">
                        {selectedMeta.badge}
                      </span>
                    ) : null}
                  </div>
                  {selected ? (
                    <p className="mt-1 truncate font-mono text-meta text-ink-3">
                      {selected.name} · {formatBytes(selected.bytes)}
                    </p>
                  ) : null}
                </div>
                <Button
                  size="sm"
                  variant="quiet"
                  aria-label="关闭许可详情"
                  className="size-8 shrink-0 p-0"
                  onClick={() => setSelected(null)}
                >
                  <Xmark aria-hidden className="size-4" />
                </Button>
              </div>
            </Modal.Header>

            <Modal.Body className="min-h-0 flex-1 overflow-y-auto px-5 py-4 max-sm:px-4">
              {viewer.kind === 'loading' ? (
                <p role="status" className="py-8 text-center text-ui text-ink-3">正在加载许可内容…</p>
              ) : viewer.kind === 'failed' ? (
                <div role="alert" className="space-y-3 rounded-card border border-red/30 bg-red-tint/30 p-4 text-ui text-ink">
                  <p>暂时无法在应用内读取这份许可内容（{viewer.detail}）。</p>
                  {selected ? (
                    <a
                      href={noticeUrl(selected.name)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-accent-ink underline underline-offset-4"
                    >
                      <span>改为在新标签页打开原文</span>
                      <OpenNewWindow aria-hidden className="size-3.5" />
                    </a>
                  ) : null}
                </div>
              ) : selectedIsMarkdown ? (
                <div className="min-w-0">
                  <MarkdownPreview
                    source={viewer.text}
                    currentPath={selected?.name ?? ''}
                    projectId="licenses"
                    onOpenDocument={handleOpenInternalNotice}
                    onOpenAttachment={() => undefined}
                    onBlocked={() => undefined}
                  />
                </div>
              ) : (
                <pre
                  data-testid="license-notice-plaintext"
                  className="mx-auto max-w-prose whitespace-pre-wrap break-words rounded-card border border-line-soft bg-field p-5 font-mono text-meta leading-relaxed text-ink"
                >
                  {viewer.text}
                </pre>
              )}
            </Modal.Body>

            <Modal.Footer className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-line px-5 py-3 max-sm:px-4">
              {selected ? (
                <a
                  href={noticeUrl(selected.name)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-control px-1 py-1 text-meta font-medium text-ink-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <span>打开原文</span>
                  <OpenNewWindow aria-hidden className="size-3.5" />
                </a>
              ) : <span />}
              <div className="flex items-center gap-2">
                {viewer.kind === 'ready' ? (
                  <Button size="sm" variant="quiet" onClick={() => void handleCopy()}>
                    {copied ? <Check aria-hidden className="size-3.5 text-green" /> : <Copy aria-hidden className="size-3.5" />}
                    <span>{copied ? '已复制' : '复制全文'}</span>
                  </Button>
                ) : null}
                <Button size="sm" variant="secondary" onClick={() => setSelected(null)}>
                  关闭
                </Button>
              </div>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </section>
  );
}
