import type { ReactNode } from 'react';
import { NavArrowRight } from 'iconoir-react';
import { cn } from '../../lib/utils';

/** Single-line entry to a conversation's dock tab. Keep the action and status visible on narrow screens. */
export function TranscriptAction({ icon, action, name, status, tone, current, ...button }: {
  icon: ReactNode;
  action: string;
  name?: string;
  status: string;
  tone?: 'warning' | 'error';
  current: boolean;
  id?: string;
  title: string;
  onClick: () => void;
  'data-testid': string;
}) {
  return (
    <button type="button" {...button} aria-current={current || undefined}
      className={cn(
        'inline-flex min-h-8 max-w-full items-center gap-2 rounded-control px-1 text-left text-ui whitespace-nowrap',
        'hover:bg-hover-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent pointer-coarse:min-h-11',
        current ? 'bg-accent-tint text-accent-ink' : 'text-ink-2 hover:text-ink',
      )}>
      {icon}
      <span className="shrink-0">{action}</span>
      {name && <span className="min-w-0 truncate font-medium">{name}</span>}
      <span aria-hidden>·</span>
      <span aria-live="polite" className={cn('shrink-0 text-meta',
        tone === 'error' && 'text-red', tone === 'warning' && 'text-orange',
      )}>{status}</span>
      <NavArrowRight className="size-3.5 shrink-0" aria-hidden />
    </button>
  );
}
