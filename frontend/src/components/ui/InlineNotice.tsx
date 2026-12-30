import type { ReactNode } from 'react';
import { cn } from '../../lib/utils';

export type InlineNoticeTone = 'error' | 'warning' | 'info' | 'success' | 'neutral';

const TONE_SURFACE: Record<InlineNoticeTone, string> = {
  error: 'border-red/25 bg-red-tint/55 text-ink',
  warning: 'border-orange/25 bg-orange-tint/55 text-ink',
  info: 'border-accent/25 bg-accent-tint/50 text-ink',
  success: 'border-green/25 bg-green-tint/65 text-ink',
  neutral: 'border-line-soft bg-inset text-ink-2',
};

const TONE_ICON: Record<InlineNoticeTone, string> = {
  error: 'text-red',
  warning: 'text-orange',
  info: 'text-accent-ink',
  success: 'text-green',
  neutral: 'text-ink-3',
};

const TONE_TITLE: Record<InlineNoticeTone, string> = {
  error: 'text-red',
  warning: 'text-orange',
  info: 'text-accent-ink',
  success: 'text-green',
  neutral: 'text-ink',
};

export function NoticeToneIcon({
  tone,
  className,
}: {
  tone: InlineNoticeTone;
  className?: string;
}) {
  return (
    <svg
      width="15"
      height="15"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={cn('shrink-0', TONE_ICON[tone], className)}
    >
      {tone === 'error' ? (
        <>
          <circle cx="12" cy="12" r="9.5" />
          <path d="M12 7.5v5.5" />
          <path d="M12 16.5h.01" />
        </>
      ) : tone === 'warning' ? (
        <>
          <path d="M10.3 3.9 2.4 17.5a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" />
          <path d="M12 9v4.5" />
          <path d="M12 17h.01" />
        </>
      ) : tone === 'success' ? (
        <>
          <circle cx="12" cy="12" r="9.5" />
          <path d="m8.5 12.5 2.3 2.3 4.7-5.3" />
        </>
      ) : (
        <>
          <circle cx="12" cy="12" r="9.5" />
          <path d="M12 11v5.5" />
          <path d="M12 7.5h.01" />
        </>
      )}
    </svg>
  );
}

/**
 * Calm, structured inline callout for errors, warnings, and transient statuses.
 * Uses a hairline tinted border + leading semantic icon + high-contrast body copy
 * so feedback stays legible and accountable without glaring color walls.
 */
export function InlineNotice({
  id,
  tone = 'neutral',
  role,
  title,
  compact = false,
  actions,
  onDismiss,
  dismissLabel = '关闭提示',
  className,
  children,
  'data-testid': testId,
}: {
  id?: string;
  tone?: InlineNoticeTone;
  role?: 'alert' | 'status' | 'note';
  title?: ReactNode;
  compact?: boolean;
  actions?: ReactNode;
  onDismiss?: () => void;
  dismissLabel?: string;
  className?: string;
  children: ReactNode;
  'data-testid'?: string;
}) {
  return (
    <div
      id={id}
      role={role}
      data-testid={testId}
      className={cn(
        'flex min-w-0 items-start gap-2 rounded-control border',
        compact ? 'px-2.5 py-1.5 text-meta' : 'px-3 py-2 text-ui',
        TONE_SURFACE[tone],
        className,
      )}
    >
      <NoticeToneIcon tone={tone} className={compact ? 'translate-y-[2px]' : 'translate-y-[3px]'} />
      <div className="min-w-0 flex-1 whitespace-pre-wrap break-words leading-relaxed">
        {title ? (
          <span className={cn('mr-2 font-medium', TONE_TITLE[tone])}>{title}</span>
        ) : null}
        {children}
      </div>
      {actions ? (
        <div className="flex shrink-0 items-center gap-1">{actions}</div>
      ) : null}
      {onDismiss ? (
        <button
          type="button"
          aria-label={dismissLabel}
          onClick={onDismiss}
          className="inline-flex size-5 shrink-0 items-center justify-center rounded-full text-ink-3 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          ×
        </button>
      ) : null}
    </div>
  );
}
