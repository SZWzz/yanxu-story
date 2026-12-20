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
          className="flex h-full min-h-7 w-full min-w-0 cursor-pointer select-none items-center justify-between gap-2 rounded-full px-2 py-0 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          aria-haspopup="dialog"
          aria-label={`选择模型，当前模型 ${modelSummary.fullLabel ?? modelSummary.label}`}
        >
          <span
            className={cn('max-w-[min(44vw,30rem)] truncate', {
              'text-ink-2': modelSummary.tone === 'ok',
              'text-orange': modelSummary.tone === 'warn',
              'text-red': modelSummary.tone === 'error',
              'text-ink-3': modelSummary.tone === 'neutral',
            })}
          >
            {modelSummary.label}
          </span>
          <NavArrowDown className="size-2.5" aria-hidden />
        </Popover.Trigger>
        <Popover.Content
          isNonModal
          placement="top end"
          offset={8}
          className="z-[70] w-fit max-w-[calc(100vw-16px)] max-h-[calc(100dvh-16px)] overflow-visible bg-transparent p-0 text-ink shadow-none"
        >
          <Popover.Dialog className="max-h-[calc(100dvh-16px)] outline-none">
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
