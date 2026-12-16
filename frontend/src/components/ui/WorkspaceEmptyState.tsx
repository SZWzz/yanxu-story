import type { ReactNode } from 'react';
import { Button } from './Button';
import { cn } from '../../lib/utils';

/** Quiet, actionable guidance for a workspace without a selected item. */
export function WorkspaceEmptyState({
  label,
  title,
  description,
  icon,
  action,
  children,
  className,
}: {
  label: string;
  title: string;
  description?: ReactNode;
  icon?: ReactNode;
  action?: { label: string; onClick: () => void };
  /** 空态里的下一步（例如最近打开的三条资料）；没有就只显示说明。 */
  children?: ReactNode;
  className?: string;
}) {
  return (
    <section
      aria-label={label}
      className={cn('flex min-h-0 flex-1 items-center justify-center px-6 py-10', className)}
    >
      <div className="flex w-full max-w-sm flex-col items-center gap-3 text-center">
        {icon ? <span aria-hidden="true" className="mb-1 text-ink-3">{icon}</span> : null}
        <h2 className="text-title font-semibold text-ink">{title}</h2>
        {description ? <p className="text-ui leading-relaxed text-ink-2">{description}</p> : null}
        {children ? <div className="flex w-full flex-col gap-1">{children}</div> : null}
        {action ? <Button className="mt-2 min-h-11 sm:min-h-9" size="md" variant="primary" onClick={action.onClick}>{action.label}</Button> : null}
      </div>
    </section>
  );
}
