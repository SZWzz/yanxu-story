import { useId, useState } from 'react';
import { Button as HeroButton, Description, Popover, Radio, RadioGroup } from '@heroui/react';
import { OpenSelectHandGesture, ShieldCheck, WarningCircle } from 'iconoir-react';

import type { AuthorizationMode } from '../../services/agent';
import { COMPOSER_TOOL_CONTROL, COMPOSER_TOOL_ICON } from './composerToolStyles';
import './authorization-mode.css';

const OPTIONS: ReadonlyArray<{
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

export default function AuthorizationModePopover({
  value,
  disabled,
  onChange,
  onClose,
}: {
  value: AuthorizationMode;
  disabled: boolean;
  onChange: (mode: AuthorizationMode) => void;
  onClose: () => void;
}) {
  const [helpOpen, setHelpOpen] = useState(false);
  const helpId = useId();
  const selected = OPTIONS.find((option) => option.id === value) ?? OPTIONS[0];
  const TriggerIcon = MODE_ICONS[selected.id];

  function selectMode(nextValue: string) {
    const nextMode = nextValue as AuthorizationMode;
    if (nextMode !== value) onChange(nextMode);
    onClose();
  }

  function handleRadioKeyDownCapture(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      const radios = Array.from(
        event.currentTarget.querySelectorAll<HTMLInputElement>('input[type="radio"]:not(:disabled)'),
      );
      if (radios.length === 0) return;
      event.preventDefault();
      event.stopPropagation();
      const activeIndex = radios.indexOf(document.activeElement as HTMLInputElement);
      const delta = event.key === 'ArrowDown' || event.key === 'ArrowRight' ? 1 : -1;
      const nextIndex = activeIndex < 0 ? 0 : (activeIndex + delta + radios.length) % radios.length;
      radios[nextIndex]?.focus();
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      const target = document.activeElement as HTMLInputElement | null;
      if (target?.type === 'radio' && !target.disabled && event.currentTarget.contains(target)) {
        event.preventDefault();
        event.stopPropagation();
        selectMode(target.value);
      }
    }
  }

  return (
    <span className="absolute inset-0 z-50">
      <Popover isOpen onOpenChange={(isOpen) => { if (!isOpen) onClose(); }}>
        <Popover.Trigger>
          <HeroButton
            type="button"
            size="sm"
            variant="tertiary"
            data-testid="authorization-mode-popover-trigger"
            aria-label={`授权模式：${selected.label}`}
            aria-haspopup="dialog"
            isDisabled={disabled}
            className={`${COMPOSER_TOOL_CONTROL} border-line-strong bg-hover text-ink`}
          >
            <TriggerIcon aria-hidden className={`${COMPOSER_TOOL_ICON} ${iconTone(selected.id)}`} />
            <span>授权</span>
            <span className="hidden text-meta text-ink-3 sm:inline">· {selected.label}</span>
          </HeroButton>
        </Popover.Trigger>
        <Popover.Content
          placement="top start"
          offset={8}
          shouldFlip
          className="w-[min(360px,calc(100vw-16px))] max-h-[calc(100dvh-16px)] overflow-hidden rounded-window bg-surface p-0 text-ink shadow-overlay"
        >
          <Popover.Dialog
            aria-label="授权模式"
            className="max-h-[calc(100dvh-16px)] overflow-y-auto p-3 outline-none"
          >
            <div
              onKeyDownCapture={(event) => {
                if (event.key !== 'Escape') return;
                event.preventDefault();
                event.stopPropagation();
                onClose();
              }}
            >
              <header className="flex min-h-8 items-center justify-between gap-3 border-b border-line-soft px-1 pb-2">
                <Popover.Heading className="min-w-0 text-ui font-medium text-ink">
                  授权模式
                </Popover.Heading>
                <HeroButton
                  type="button"
                  size="sm"
                  variant="ghost"
                  aria-expanded={helpOpen}
                  aria-controls={helpOpen ? helpId : undefined}
                  className="h-7 min-w-0 shrink-0 rounded-full px-2 text-meta text-ink-3 hover:bg-hover hover:text-ink"
                  onPress={() => setHelpOpen((current) => !current)}
                >
                  了解更多
                </HeroButton>
              </header>
              {helpOpen ? (
                <p id={helpId} role="note" className="mt-2 rounded-control border border-line-soft bg-inset/60 px-2.5 py-2 text-meta text-ink-2">
                  授权仅作用于当前任务；完全访问仍受服务端安全规则限制。
                </p>
              ) : null}

              <div className="mt-1" onKeyDownCapture={handleRadioKeyDownCapture}>
                <RadioGroup
                  aria-label="授权模式"
                  value={value}
                  isDisabled={disabled}
                  onChange={selectMode}
                  className="gap-1"
                >
                  {OPTIONS.map((option) => {
                    const OptionIcon = MODE_ICONS[option.id];
                    return (
                      <div key={option.id} onClick={(event) => {
                        if (disabled) return;
                        if (!(event.target as Element).closest('[data-slot="radio-content"]')) selectMode(option.id);
                        else onClose();
                      }}>
                      <Radio value={option.id} isDisabled={disabled} className="authorization-mode-option">
                        <Radio.Content className="w-full text-left">
                          <Radio.Control>
                            <Radio.Indicator />
                          </Radio.Control>
                          <span className={`min-w-0 text-ui leading-5 font-medium ${option.id === 'full' ? 'text-orange' : 'text-ink'}`}>
                            {option.label}
                          </span>
                          <OptionIcon aria-hidden className={`ml-auto size-4 shrink-0 ${iconTone(option.id)}`} />
                        </Radio.Content>
                        <Description>
                          {option.hint}
                        </Description>
                      </Radio>
                      </div>
                    );
                  })}
                </RadioGroup>
              </div>
            </div>
          </Popover.Dialog>
        </Popover.Content>
      </Popover>
    </span>
  );
}
