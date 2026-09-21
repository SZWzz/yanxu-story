import type { ReactNode } from 'react';
import { cva } from 'class-variance-authority';
import { cn } from '../../lib/utils';

/** Ported from beautiful-ui `components/atoms/StatusPill.tsx` @ ff0f74d. */

const statusPillVariants = cva(
  'inline-flex h-6 items-center gap-1.5 rounded-full px-2.5 text-[13px] font-medium leading-none',
  {
    variants: {
      tone: {
        green: 'bg-green-tint text-green',
        orange: 'bg-orange-tint text-orange',
        red: 'bg-red-tint text-red',
        accent: 'bg-accent-tint text-accent-ink',
        neutral: 'bg-inset text-ink-2',
      },
    },
    defaultVariants: { tone: 'neutral' },
  },
);

export type StatusTone = 'green' | 'orange' | 'red' | 'accent' | 'neutral';

const dotColor: Record<StatusTone, string> = {
  green: 'bg-green',
  orange: 'bg-orange',
  red: 'bg-red',
  accent: 'bg-accent',
  neutral: 'bg-ink-3',
};

export function StatusPill({
  tone = 'neutral',
  children,
  dot = true,
  className,
  testId,
}: {
  tone?: StatusTone;
  children: ReactNode;
  dot?: boolean;
  className?: string;
  /** Stable hook for the browser gate, so it never selects on styling. */
  testId?: string;
}) {
  return (
    <span data-testid={testId} className={cn(statusPillVariants({ tone }), className)}>
      {dot && <span aria-hidden className={cn('size-1.5 rounded-full', dotColor[tone])} />}
      {children}
    </span>
  );
}
