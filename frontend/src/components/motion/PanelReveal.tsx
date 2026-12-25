import { useEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '../../lib/utils';

/**
 * Adapted from react-bits `src/ts-tailwind/Animations/AnimatedContent/AnimatedContent.tsx`
 * @ fcf6679d19cb012bc3ab0888bbae315ef2bd298c (MIT + Commons Clause — see
 * docs/licenses/yanxu-story-frontend-third-party-notices.md).
 *
 * The original is scroll-triggered: it registers ScrollTrigger as a module side
 * effect, hides its child with `invisible`, and reveals it when the element scrolls
 * into view. None of that is wanted here, so this version:
 *   - is driven by an explicit `open` prop (no window/document/scroll reads),
 *   - uses a CSS transition instead of GSAP for a 180ms / 6px move,
 *   - keeps children mounted while closed, so focus and editor state survive a
 *     collapse (main plan §3.2 "收起编辑器不等于关闭文档"),
 *   - jumps to the end state under prefers-reduced-motion.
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
