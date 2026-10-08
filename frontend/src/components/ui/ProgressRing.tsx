import type { CSSProperties, ReactNode } from 'react';

type ProgressTone = 'accent' | 'green' | 'orange' | 'red';

const TONE_COLOR: Record<ProgressTone, string> = {
  accent: 'var(--accent)',
  green: 'var(--green)',
  orange: 'var(--orange)',
  red: 'var(--red)',
};

/** Compact, accessible progress indicator for work with a real numerator and denominator. */
export function ProgressRing({
  value,
  max,
  label,
  valueText,
  tone = 'accent',
  size = 30,
  children,
}: {
  value: number;
  max: number;
  label: string;
  valueText?: string;
  tone?: ProgressTone;
  size?: number;
  children?: ReactNode;
}) {
  const safeMax = Number.isFinite(max) && max > 0 ? max : 1;
  const safeValue = Number.isFinite(value) ? Math.min(safeMax, Math.max(0, value)) : 0;
  const stroke = 2.5;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const style = { width: size, height: size } satisfies CSSProperties;

  return (
    <span
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={safeMax}
      aria-valuenow={safeValue}
      aria-valuetext={valueText ?? `${safeValue}/${safeMax}`}
      className="relative inline-flex shrink-0 items-center justify-center"
      style={style}
    >
      <svg aria-hidden="true" width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="absolute inset-0 -rotate-90">
        <circle cx={size / 2} cy={size / 2} r={radius} fill="none" stroke="var(--line)" strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={TONE_COLOR[tone]}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - safeValue / safeMax)}
          style={{ transition: 'stroke-dashoffset 400ms cubic-bezier(0.23,1,0.32,1)' }}
        />
      </svg>
      <span aria-hidden="true" className="relative font-mono text-meta font-medium tabular-nums text-ink-2">
        {children ?? safeValue}
      </span>
    </span>
  );
}
