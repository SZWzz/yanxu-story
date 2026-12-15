import type { ReactNode } from 'react';
import { cn } from '../../lib/utils';

/** Native disclosure keeps fields mounted, including unsaved credentials. */
export function SettingsDetails({ title, description, children, className }: {
  title: string; description?: string; children: ReactNode; className?: string;
}) {
  return (
    <details className={cn('group min-w-0 border-t border-line-soft pt-3', className)}>
      <summary className="min-h-11 cursor-pointer rounded-control px-2 py-2 text-ui font-medium text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
        <span>{title}</span>
        {description ? <span className="mt-1 block pl-4 text-meta font-normal text-ink-3">{description}</span> : null}
      </summary>
      <div className="mt-3 grid min-w-0 gap-4 px-2">{children}</div>
    </details>
  );
}
