import { useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, OpenSelectHandGesture, ShieldCheck, WarningCircle } from 'iconoir-react';

import type { AuthorizationMode } from '../../services/agent';

export const AUTHORIZATION_MODE_OPTIONS: ReadonlyArray<{
  id: AuthorizationMode;
  label: string;
  hint: string;
}> = [
  { id: 'ask', label: '请求批准', hint: '每次写入或修改项目内容前，先请求你批准。' },
  { id: 'auto', label: '帮我批准', hint: '低风险项目操作自动执行，高风险操作仍会请求批准。' },
  { id: 'full', label: '完全访问权限', hint: '允许直接使用全部已注册工具，仍受 StoryIDE 安全边界约束。' },
];

const EDGE = 8;
const MAX_WIDTH = 360;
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
  const [helpOpen, setHelpOpen] = useState(false);
  const [position, setPosition] = useState({ left: EDGE, top: EDGE, width: MAX_WIDTH, maxHeight: 320 });
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const panelId = useId();
  const selected = AUTHORIZATION_MODE_OPTIONS.find((option) => option.id === value) ?? AUTHORIZATION_MODE_OPTIONS[0];
  const TriggerIcon = MODE_ICONS[selected.id];

  useLayoutEffect(() => {
    if (!open || !trigger.current) return;

    const updatePosition = () => {
      const triggerRect = trigger.current?.getBoundingClientRect();
      if (!triggerRect) return;
      const viewportWidth = window.innerWidth;
      const viewportHeight = window.innerHeight;
      const width = Math.max(0, Math.min(MAX_WIDTH, viewportWidth - EDGE * 2));
      const maxHeight = Math.max(0, viewportHeight - EDGE * 2);
      const height = Math.min(panel.current?.scrollHeight || 288, maxHeight);
      const spaceAbove = triggerRect.top - EDGE;
      const spaceBelow = viewportHeight - triggerRect.bottom - EDGE;
      const openAbove = spaceAbove >= height || spaceAbove >= spaceBelow;
      const proposedTop = openAbove ? triggerRect.top - height - EDGE : triggerRect.bottom + EDGE;
      const left = Math.max(EDGE, Math.min(triggerRect.left, viewportWidth - width - EDGE));
      const top = Math.max(EDGE, Math.min(proposedTop, viewportHeight - height - EDGE));
      setPosition({ left, top, width, maxHeight });
    };

    updatePosition();

    const outside = (event: PointerEvent) => {
      if (!trigger.current?.contains(event.target as Node) && !panel.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('pointerdown', outside);
    window.addEventListener('resize', updatePosition);
    window.addEventListener('scroll', updatePosition, true);
    return () => {
      document.removeEventListener('pointerdown', outside);
      window.removeEventListener('resize', updatePosition);
      window.removeEventListener('scroll', updatePosition, true);
    };
  }, [open, helpOpen]);

  useLayoutEffect(() => {
    if (open) panel.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus();
  }, [open]);

  function close(returnFocus: boolean) {
    setOpen(false);
    if (returnFocus) trigger.current?.focus();
  }

  function handlePanelKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape') {
      event.preventDefault();
      close(true);
      return;
    }
    if (event.key === 'Tab') {
      close(false);
      return;
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    const options = Array.from(panel.current?.querySelectorAll<HTMLButtonElement>('[data-mode-option]') ?? []);
    if (options.length === 0) return;
    event.preventDefault();
    const index = options.indexOf(document.activeElement as HTMLButtonElement);
    const next = event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? options.length - 1
        : (index + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length;
    options[next]?.focus();
  }

  return (
    <>
      <button
        ref={trigger}
        type="button"
        data-testid="authorization-mode-trigger"
        aria-label={`授权模式：${selected.label}`}
        title={`授权模式：${selected.label}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        disabled={disabled}
        className="grid size-8 shrink-0 place-items-center rounded-full text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
        onClick={() => {
          setHelpOpen(false);
          setOpen((current) => !current);
        }}
      >
        <TriggerIcon aria-hidden className={`size-[17px] ${iconTone(selected.id)}`} />
      </button>

      {open && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={panel}
              id={panelId}
              role="dialog"
              aria-label="授权模式"
              aria-modal="false"
              style={{
                position: 'fixed',
                left: `${position.left}px`,
                top: `${position.top}px`,
                width: `${position.width}px`,
                maxHeight: `${position.maxHeight}px`,
                overflowY: 'auto',
              }}
              className="z-50 rounded-card border border-line bg-surface p-2 text-ink shadow-card"
              onKeyDown={handlePanelKeyDown}
            >
              <header className="flex min-h-8 items-center justify-between gap-3 px-2">
                <h2 className="text-ui font-medium">应如何批准 Agent 操作？</h2>
                <button
                  type="button"
                  aria-expanded={helpOpen}
                  aria-controls={`${panelId}-help`}
                  className="shrink-0 text-meta text-ink-3 underline underline-offset-2 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  onClick={() => setHelpOpen((current) => !current)}
                >
                  了解更多
                </button>
              </header>
              {helpOpen ? (
                <p id={`${panelId}-help`} role="note" className="px-2 pt-1 pb-2 text-meta text-ink-2">
                  授权仅作用于当前任务。完全访问权限仍受 StoryIDE 服务端安全规则限制。
                </p>
              ) : null}
              <div className="mt-1 flex flex-col gap-0.5">
                {AUTHORIZATION_MODE_OPTIONS.map((option) => {
                  const OptionIcon = MODE_ICONS[option.id];
                  const active = option.id === selected.id;
                  return (
                    <button
                      key={option.id}
                      type="button"
                      data-mode-option
                      aria-pressed={active}
                      className="flex min-h-[58px] w-full items-center gap-3 rounded-control px-2 py-2 text-left hover:bg-hover focus-visible:bg-hover focus-visible:outline-none"
                      onClick={() => {
                        if (!active) onChange(option.id);
                        close(true);
                      }}
                    >
                      <OptionIcon aria-hidden className={`size-[18px] shrink-0 ${iconTone(option.id)}`} />
                      <span className="min-w-0 flex-1">
                        <span className={`block text-ui leading-5 ${option.id === 'full' ? 'font-medium text-orange' : 'font-medium text-ink'}`}>
                          {option.label}
                        </span>
                        <span className={`block text-meta leading-4 ${option.id === 'full' ? 'text-orange' : 'text-ink-3'}`}>
                          {option.hint}
                        </span>
                      </span>
                      {active ? <Check aria-hidden className="size-4 shrink-0 text-ink-2" /> : null}
                    </button>
                  );
                })}
              </div>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
