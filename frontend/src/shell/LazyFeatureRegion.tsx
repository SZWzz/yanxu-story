import type { ReactNode } from 'react';
import { ErrorBoundary } from './ErrorBoundary';

interface LazyFeatureRegionProps {
  area: string;
  children: ReactNode;
  onReturn: () => void;
}

export function LazyFeatureRegion({
  area,
  children,
  onReturn,
}: LazyFeatureRegionProps) {
  return (
    <ErrorBoundary area={area} onReturn={onReturn}>
      {children}
    </ErrorBoundary>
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
        className="rounded-control bg-field px-3 py-2 text-ui font-medium text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        返回工作区
      </button>
    </section>
  );
}
