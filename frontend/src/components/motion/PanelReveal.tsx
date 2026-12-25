import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '../../lib/utils';

/**
 * Controlled CSS panel reveal transition (opacity + subtle 6px vertical shift
 * over 180ms).
 *
 *   - Driven by an explicit `open` prop (no window/document/scroll reads).
 *   - Uses a plain CSS transition (no scroll trigger or animation library).
 *   - Keeps children mounted while closed, so focus and editor state survive a
 *     collapse.
 *   - Jumps to the end state under prefers-reduced-motion.
 */
export function PanelReveal({
  open,
  children,
  className,
  labelledBy,
}: {
  open: boolean;
  children: ReactNode;
  className?: string;
  labelledBy?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(open);

  // Mount while closed but painted as hidden; flip to visible one frame before the
  // transition so the browser has a starting value to animate from.
  useEffect(() => {
    if (open) setVisible(true);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const node = ref.current;
    if (!node) return;
    const frame = requestAnimationFrame(() => node.setAttribute('data-open', 'true'));
    return () => cancelAnimationFrame(frame);
  }, [open, visible]);

  return (
    <div
      ref={ref}
      data-open={open ? 'true' : 'false'}
      data-panel-reveal=""
      role={labelledBy ? undefined : 'group'}
      aria-labelledby={labelledBy}
      aria-hidden={open ? undefined : true}
      inert={open ? undefined : true}
      className={cn('panel-reveal', className)}
      onTransitionEnd={() => {
        if (!open) setVisible(false);
      }}
    >
      {children}
    </div>
  );
}
