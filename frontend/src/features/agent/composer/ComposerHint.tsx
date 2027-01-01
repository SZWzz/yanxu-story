import type { ComponentProps, ReactNode } from 'react';
import { InfoCircle, NavArrowDown, WarningCircle, WarningTriangle, Xmark } from 'iconoir-react';
import { Button } from '../../../components/ui/Button';
import { cn } from '../../../lib/utils';

type HintIcon = typeof InfoCircle;

const tones = {
  neutral: { icon: InfoCircle, color: 'text-ink-3' },
  active: { icon: InfoCircle, color: 'text-accent-ink' },
  warning: { icon: WarningTriangle, color: 'text-orange' },
  error: { icon: WarningCircle, color: 'text-red' },
};

/** Keep the icon aligned to the first line when actions wrap or details expand. */
export function ComposerHint({
  tone = 'neutral', icon, children, actions, wrapActions, className, ...props
}: ComponentProps<'div'> & {
  tone?: keyof typeof tones;
  icon?: HintIcon;
  actions?: ReactNode;
  wrapActions?: boolean;
}) {
  const Icon = icon ?? tones[tone].icon;
  return (
    <div {...props} className={cn('flex min-w-0 items-start gap-2 py-1 pr-1 pl-3 text-meta text-ink-2 pointer-coarse:py-0', className)}>
      <span className={cn('grid h-7 shrink-0 place-items-center pointer-coarse:h-11', tones[tone].color)}>
        <Icon aria-hidden className="size-4" />
      </span>
      <div className="flex min-h-7 min-w-0 flex-1 flex-wrap items-center gap-x-2 pointer-coarse:min-h-11">
        <div className={cn('min-w-0 flex-1 [overflow-wrap:anywhere]', wrapActions && 'basis-40')}>
          {children}
        </div>
        {actions && <div className="ml-auto flex max-w-full flex-wrap items-center justify-end gap-1 self-start">{actions}</div>}
      </div>
    </div>
  );
}

export function HintAction({ icon: Icon, className, children, ...props }: ComponentProps<'button'> & { icon?: HintIcon }) {
  return (
    <Button size="xs" variant="quiet" {...props}
      className={cn(
        'h-7 max-w-full text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent pointer-coarse:min-h-11',
        Icon && 'w-7 p-0 text-ink-3 pointer-coarse:min-w-11',
        className,
      )}>
      {Icon ? <Icon aria-hidden className="size-4" /> : children}
    </Button>
  );
}

export function HintDismiss({ label = '关闭提示', ...props }: ComponentProps<'button'> & { label?: string }) {
  return <HintAction icon={Xmark} aria-label={label} title={label} {...props} />;
}

export function HintSummary({ children, className, ...props }: ComponentProps<'summary'>) {
  return (
    <summary {...props} className={cn(
      'flex min-h-7 cursor-pointer list-none items-center gap-2 rounded-control hover:text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent pointer-coarse:min-h-11 [&::-webkit-details-marker]:hidden',
      className,
    )}>
      {children}
      <span className="ml-auto grid w-7 shrink-0 place-items-center pointer-coarse:w-11">
        <NavArrowDown aria-hidden className="size-4 text-ink-3 transition-transform group-open:rotate-180 motion-reduce:transition-none" />
      </span>
    </summary>
  );
}
