import { lazy, Suspense, useLayoutEffect, useRef, useState } from 'react';
import { OpenSelectHandGesture, ShieldCheck, WarningCircle } from 'iconoir-react';

import type { AuthorizationMode } from '../../services/agent';
import type { AgentContextSelection } from '../../state/agent';
import { COMPOSER_TOOL_CONTROL, COMPOSER_TOOL_ICON } from './composerToolStyles';

const LazyAuthorizationModePopover = lazy(() => import('./AuthorizationModePopover'));

export const AUTHORIZATION_MODE_OPTIONS: ReadonlyArray<{
  id: AuthorizationMode;
  label: string;
  hint: string;
}> = [
  { id: 'ask', label: '请求批准', hint: '修改前先问你。涉及删除等高风险操作时，会单独请你确认。' },
  { id: 'auto', label: '帮我批准', hint: '新任务默认使用。可直接修改普通故事资料，改正文或进行高风险操作前仍会请你确认。' },
  { id: 'full', label: '完全访问权限', hint: '助手可以直接使用所有可用工具，包括改稿和删除内容。Yanxu Story 的安全限制仍然有效。' },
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
  writePolicy,
  candidateLimit,
  onWritePolicy,
}: {
  value: AuthorizationMode;
  disabled: boolean;
  onChange: (mode: AuthorizationMode) => void;
  writePolicy?: AgentContextSelection['writePolicy'];
  candidateLimit?: boolean;
  onWritePolicy?: (value: AgentContextSelection['writePolicy']) => void;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  const selected = AUTHORIZATION_MODE_OPTIONS.find((option) => option.id === value) ?? AUTHORIZATION_MODE_OPTIONS[0];
  const TriggerIcon = MODE_ICONS[selected.id];
  const limit = writePolicy ? {
    no_write: '本次只读', candidate_only: '本次只给候选', no_candidate: '本次不建候选',
  }[writePolicy] : '';
  const label = `授权模式：${selected.label}${limit ? '，' + limit : ''}`;

  useLayoutEffect(() => {
    if (wasOpen.current && !open) {
      window.requestAnimationFrame(() => trigger.current?.focus({ preventScroll: true }));
    }
    wasOpen.current = open;
  }, [open]);

  return (
    <span className="relative inline-flex shrink-0">
      <button
        ref={trigger}
        type="button"
        data-testid="authorization-mode-trigger"
        aria-label={label}
        title={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-hidden={open || undefined}
        tabIndex={open ? -1 : undefined}
        disabled={disabled}
        className={COMPOSER_TOOL_CONTROL}
        onClick={() => setOpen(true)}
      >
        <TriggerIcon aria-hidden className={`${COMPOSER_TOOL_ICON} ${iconTone(selected.id)}`} />
        {/* 盾牌单独出现时，新作者读不出这是"授权模式"而不是"安全/锁"（2026-12-14）。 */}
        <span>{limit || '授权'}</span>
        {!limit && <span className="hidden text-meta text-ink-2 sm:inline">· {selected.label}</span>}
      </button>
      {open ? (
        <Suspense fallback={<span role="status" className="sr-only">正在打开授权方式…</span>}>
          <LazyAuthorizationModePopover
            value={value}
            disabled={disabled}
            onChange={onChange}
            writePolicy={writePolicy}
            candidateLimit={candidateLimit}
            onWritePolicy={onWritePolicy}
            onClose={() => setOpen(false)}
          />
        </Suspense>
      ) : null}
    </span>
  );
}
