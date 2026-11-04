import { lazy, Suspense, useLayoutEffect, useRef, useState } from 'react';
import { OpenSelectHandGesture, ShieldCheck, WarningCircle } from 'iconoir-react';

import type { AuthorizationMode } from '../../services/agent';

const LazyAuthorizationModePopover = lazy(() => import('./AuthorizationModePopover'));

export const AUTHORIZATION_MODE_OPTIONS: ReadonlyArray<{
  id: AuthorizationMode;
  label: string;
  hint: string;
}> = [
  { id: 'ask', label: '请求批准', hint: '普通写入前先请求你批准；高风险操作始终单独确认。' },
  { id: 'auto', label: '帮我批准', hint: '新任务默认使用此模式：普通故事资料修改直接写入，高风险操作仍会请求批准。' },
  { id: 'full', label: '完全访问权限', hint: '允许直接使用全部已注册工具，仍受 Yanxu Story 安全边界约束。' },
];

const MODE_ICONS = {
  ask: OpenSelectHandGesture,
  auto: ShieldCheck,
  full: WarningCircle,
} as const;

function iconTone(mode: AuthorizationMode): string {
  if (mode === 'auto') return 'text-accent-ink';
  if (mode === 'full') return 'text-orange';
  return 'text-ink-2';
}

export function AuthorizationModeControl({
  value,
  disabled,
  onChange,
}: {
  value: AuthorizationMode;
  disabled: boolean;
  onChange: (mode: AuthorizationMode) => void;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  const selected = AUTHORIZATION_MODE_OPTIONS.find((option) => option.id === value) ?? AUTHORIZATION_MODE_OPTIONS[0];
  const TriggerIcon = MODE_ICONS[selected.id];

  useLayoutEffect(() => {
    if (wasOpen.current && !open) {
      window.requestAnimationFrame(() => trigger.current?.focus({ preventScroll: true }));
    }
    wasOpen.current = open;
  }, [open]);

  return (
    <span className="relative inline-flex size-8 shrink-0">
      <button
        ref={trigger}
        type="button"
        data-testid="authorization-mode-trigger"
        aria-label={`授权模式：${selected.label}`}
        title={`授权模式：${selected.label}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-hidden={open || undefined}
        tabIndex={open ? -1 : undefined}
        disabled={disabled}
        className="grid h-[27px] w-8 shrink-0 self-center place-items-center rounded-full text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
        onClick={() => setOpen(true)}
      >
        <TriggerIcon aria-hidden className={`size-[17px] ${iconTone(selected.id)}`} />
      </button>
      {open ? (
        <Suspense fallback={<span role="status" className="sr-only">正在打开授权方式…</span>}>
          <LazyAuthorizationModePopover
            value={value}
            disabled={disabled}
            onChange={onChange}
            onClose={() => setOpen(false)}
          />
        </Suspense>
      ) : null}
    </span>
  );
}
