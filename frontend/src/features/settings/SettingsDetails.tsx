import type { ReactNode } from 'react';
import { NavArrowRight } from 'iconoir-react';
import { cn } from '../../lib/utils';

/** Native disclosure keeps fields mounted, including unsaved credentials. */
export function SettingsDetails({ title, description, children, className }: {
  title: string; description?: string; children: ReactNode; className?: string;
}) {
  return (
    <details className={cn('group min-w-0 border-t border-line-soft pt-3', className)}>
      <summary className="min-h-11 cursor-pointer list-none rounded-control px-2 py-2 text-ui font-medium text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent [&::-webkit-details-marker]:hidden">
        <span className="flex items-center justify-between gap-2">
          <span>{title}</span>
          <NavArrowRight aria-hidden className="size-4 shrink-0 text-ink-3 transition-transform duration-150 group-open:rotate-90 motion-reduce:transition-none" />
        </span>
        {description ? <span className="mt-1 block text-meta font-normal text-ink-3">{description}</span> : null}
      </summary>
      <div className="mt-3 grid min-w-0 gap-4 px-2">{children}</div>
    </details>
  );
}
