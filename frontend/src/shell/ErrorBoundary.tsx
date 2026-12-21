import { Component, type ReactNode } from 'react';

/**
 * 渲染错误的兜底界面。
 *
 * 为什么需要它（2026-11-22 审计 P2-5）：原来只有懒加载面被 `LazyFeatureRegion` 包住，
 * `ProjectShell` / `AgentWorkspace` / `Timeline` 自己抛错会整页白屏 —— 作者看到的是
 * 一片空白，既不知道发生了什么，也没有"回到工作区"的出口。
 *
 * 这里只做一件事：接住子树抛出的错误，画一块能读的说明 + 一个出口。
 * 它**不**吞掉错误信息：`error.message` 原样显示，方便作者回报。
 */

interface ErrorBoundaryProps {
  /** 出错区域的作者语言名字，例如「文稿」「图谱」。 */
  area: string;
  children: ReactNode;
  /** 出口：回到一个已知可用的工作面。 */
  onReturn: () => void;
  /** 覆盖默认文案（根级兜底用）。 */
  title?: string;
  description?: string;
  /** 出口按钮的文字。 */
  returnLabel?: string;
}

interface ErrorBoundaryState {
  error: Error | null;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: unknown): ErrorBoundaryState {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  render() {
    const { error } = this.state;
    const { area, children, onReturn, title, description, returnLabel } = this.props;
    if (!error) return children;

    // 资源过期（发版后旧 chunk 被删）与真正的渲染错误要说不同的话：
    // 前者刷新就好，后者刷新可能还会再犯。
    const resourceMayBeStale = /dynamically imported module|importing a module script failed|chunkloaderror|loading chunk/i
      .test(error.message);

    return (
      <section
        role="region"
        aria-label={`${area}加载失败`}
        data-testid={`${area}-load-error`}
        className="flex h-full min-h-0 min-w-0 flex-col items-center justify-center gap-3 rounded-window bg-page p-6 text-center text-ui"
      >
        <h2 className="text-ink font-semibold">{title ?? `${area}暂时无法加载`}</h2>
        <p role="alert" className="max-w-[52ch] text-ink-2">
          {description ?? (resourceMayBeStale
            ? `${area}资源可能已更新。需要更新页面；请先返回并处理未保存内容，再手动刷新。`
            : `${area}加载失败。请先返回并处理未保存内容，确认可以安全刷新后再手动刷新页面。`)}
        </p>
        <p className="max-w-[52ch] break-words font-mono text-meta text-ink-3 [overflow-wrap:anywhere]">
          {error.message}
        </p>
        <button
          type="button"
          onClick={() => {
            this.setState({ error: null });
            onReturn();
          }}
          className="rounded-control bg-field px-3 py-2 text-ui font-medium text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {returnLabel ?? '返回工作区'}
        </button>
      </section>
    );
  }
}
