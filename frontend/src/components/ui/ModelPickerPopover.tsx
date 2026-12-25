import type { ReactNode } from 'react';
import { Popover } from '@heroui/react';
import { NavArrowDown } from 'iconoir-react';

import { cn } from '../../lib/utils';
import type { ModelSummary } from './PromptBar';

export default function ModelPickerPopover({
  modelSummary,
  onClose,
  children,
}: {
  modelSummary: ModelSummary;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <span className="absolute inset-0 z-[70]">
      <Popover isOpen onOpenChange={(isOpen) => { if (!isOpen) onClose(); }}>
        <Popover.Trigger
          className="flex h-full min-h-7 w-full min-w-0 cursor-pointer select-none items-center justify-between gap-2 rounded-full border border-line-strong bg-hover px-2.5 py-0 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          aria-haspopup="dialog"
          aria-label={`选择模型，当前模型 ${modelSummary.fullLabel ?? modelSummary.label}`}
        >
          <span className="flex min-w-0 flex-1 items-center gap-2">
            <span
              aria-hidden="true"
              className={cn('size-1.5 shrink-0 rounded-full', {
                'bg-accent': modelSummary.tone === 'ok',
                'bg-orange': modelSummary.tone === 'warn',
                'bg-red': modelSummary.tone === 'error',
                'bg-ink-3': modelSummary.tone === 'neutral',
              })}
            />
            <span
              className={cn('max-w-[min(44vw,30rem)] truncate font-medium', {
                'text-ink-2': modelSummary.tone === 'ok',
                'text-orange': modelSummary.tone === 'warn',
                'text-red': modelSummary.tone === 'error',
                'text-ink-3': modelSummary.tone === 'neutral',
              })}
            >
              {modelSummary.label}
            </span>
          </span>
          <NavArrowDown className="size-3.5 shrink-0 rotate-180 text-ink-2 transition-transform duration-150" aria-hidden />
        </Popover.Trigger>
        <Popover.Content
          isNonModal
          placement="top end"
          offset={8}
          containerPadding={8}
          className="z-[70] w-fit max-w-[calc(100vw-16px)] max-h-[calc(100dvh-16px)] overflow-visible rounded-none bg-transparent p-0 text-ink shadow-none"
        >
          <Popover.Dialog className="max-h-[calc(100dvh-16px)] p-0 outline-none">
            <Popover.Heading className="sr-only">选择模型</Popover.Heading>
            <div
              onKeyDownCapture={(event) => {
                if (event.key !== 'Escape') return;
                event.preventDefault();
                event.stopPropagation();
                onClose();
              }}
            >
              {children}
            </div>
          </Popover.Dialog>
        </Popover.Content>
      </Popover>
    </span>
  );
}
