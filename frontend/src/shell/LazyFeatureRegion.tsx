import { Component, type ReactNode } from 'react';

interface LazyFeatureErrorBoundaryProps {
  area: string;
  children: ReactNode;
  onReturn: () => void;
}

interface LazyFeatureErrorBoundaryState {
  error: Error | null;
}

class LazyFeatureErrorBoundary extends Component<
  LazyFeatureErrorBoundaryProps,
  LazyFeatureErrorBoundaryState
> {
  state: LazyFeatureErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: unknown): LazyFeatureErrorBoundaryState {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  render() {
    const { error } = this.state;
    const { area, children, onReturn } = this.props;
    if (!error) return children;

    const resourceMayBeStale = /dynamically imported module|importing a module script failed|chunkloaderror|loading chunk/i
      .test(error.message);

    return (
      <section
        role="region"
        aria-label={`${area}加载失败`}
        data-testid={`${area}-load-error`}
        className="flex h-full min-h-0 min-w-0 flex-col items-center justify-center gap-3 rounded-window bg-page p-6 text-center text-ui"
      >
        <h2 className="text-ink font-semibold text-ink">{area}暂时无法加载</h2>
        <p role="alert" className="max-w-[52ch] text-ink-2">
          {resourceMayBeStale
            ? `${area}资源可能已更新。需要更新页面；请先返回并处理未保存内容，再手动刷新。`
            : `${area}加载失败。请先返回并处理未保存内容，确认可以安全刷新后再手动刷新页面。`}
        </p>
        <button
          type="button"
          onClick={onReturn}
          className="rounded-control bg-field px-3 py-2 text-ui font-medium text-ink-2 hover:bg-hover"
        >
          返回工作区
        </button>
      </section>
    );
  }
}

export function LazyFeatureRegion({
  area,
  children,
  onReturn,
}: LazyFeatureErrorBoundaryProps) {
  return (
    <LazyFeatureErrorBoundary area={area} onReturn={onReturn}>
      {children}
    </LazyFeatureErrorBoundary>
  );
}

export function LazyFeatureLoading({ area, onReturn }: { area: string; onReturn: () => void }) {
  return (
    <section
      role="status"
      aria-label={`正在加载${area}`}
      aria-busy="true"
      data-testid={`${area}-loading`}
      className="flex h-full min-h-0 min-w-0 flex-col items-center justify-center gap-3 rounded-window bg-page p-6 text-center text-ui"
    >
      <span
        aria-hidden="true"
        className="h-2 w-36 animate-pulse rounded-full bg-accent-tint motion-reduce:animate-none"
      />
      <p className="text-ink-2">正在加载{area}…</p>
      <button
        type="button"
        onClick={onReturn}
        className="rounded-control bg-field px-3 py-2 text-ui font-medium text-ink-2 hover:bg-hover"
      >
        返回工作区
      </button>
    </section>
  );
}
