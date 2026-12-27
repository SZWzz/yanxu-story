import { useEffect, useRef } from 'react';
import { Button as HeroButton } from '@heroui/react';

import { handleFocusTrapKey } from '../lib/focusTrap';

export interface DirtyTabCloseDialogProps {
  title: string;
  path: string;
  saving?: boolean;
  onSaveAndClose: () => void;
  onDiscardAndClose: () => void;
  onCancel: () => void;
}

/**
 * 关闭有未保存修改的标签页时的显式确认对话框（替代原生 window.alert）。
 * 三个明确出口：保存并关闭 / 放弃未保存修改并关闭 / 取消。
 */
export function DirtyTabCloseDialog({
  title,
  path,
  saving = false,
  onSaveAndClose,
  onDiscardAndClose,
  onCancel,
}: DirtyTabCloseDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    cancelRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !event.isComposing) {
        event.preventDefault();
        event.stopPropagation();
        onCancel();
        return;
      }
      if (handleFocusTrapKey(event, dialogRef.current)) event.preventDefault();
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [onCancel]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-label="未保存修改确认"
        className="flex w-full max-w-md flex-col gap-3 rounded-window border border-line bg-surface p-4 text-ink shadow-overlay"
      >
        <h3 className="text-title font-semibold">「{title}」有未保存修改</h3>
        <p className="text-ui text-ink-2">
          路径：<span className="font-mono text-meta">{path}</span>。关闭前请选择如何处理当前未保存内容。
        </p>
        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          <HeroButton
            ref={cancelRef}
            variant="ghost"
            size="sm"
            onPress={onCancel}
          >
            取消
          </HeroButton>
          <HeroButton
            variant="tertiary"
            size="sm"
            className="text-red"
            onPress={onDiscardAndClose}
          >
            放弃未保存修改并关闭
          </HeroButton>
          <HeroButton
            variant="primary"
            size="sm"
            isDisabled={saving}
            onPress={onSaveAndClose}
          >
            {saving ? '保存中…' : '保存并关闭'}
          </HeroButton>
        </div>
      </div>
    </div>
  );
}
