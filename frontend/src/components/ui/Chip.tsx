import type { ReactNode } from 'react';

/** Ported from beautiful-ui `components/atoms/Chip.tsx` @ ff0f74d. */

const tones = {
  neutral: 'bg-inset text-ink-2',
  accent: 'bg-accent-tint text-accent-ink',
  orange: 'bg-orange-tint text-orange',
  red: 'bg-red-tint text-red',
} as const;

export type ChipTone = keyof typeof tones;

export function Chip({
  children,
  tone = 'neutral',
  className = '',
}: {
  children: ReactNode;
  tone?: ChipTone;
  className?: string;
}) {
  return (
    <code
      className={`inline rounded-md px-1.5 py-0.5 font-mono text-[12px]
        leading-none align-[-1px] ${tones[tone]} ${className}`}
    >
      {children}
    </code>
  );
}
