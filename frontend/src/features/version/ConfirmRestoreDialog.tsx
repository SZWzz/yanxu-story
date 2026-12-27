import { useEffect, useId, useRef } from 'react';

import { Button } from '../../components/ui/Button';
import { handleFocusTrapKey } from '../../lib/focusTrap';

export interface ConfirmRestoreDialogProps {
  open: boolean;
  title: string;
  targetLabel: string;
  impact: string;
  confirmLabel: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmRestoreDialog({
  open,
  title,
  targetLabel,
  impact,
  confirmLabel,
  busy = false,
  onConfirm,
  onCancel,
}: ConfirmRestoreDialogProps) {
  const titleId = useId();
  const descId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    cancelRef.current?.focus();
  }, [open]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        tabIndex={-1}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && !busy) {
            event.stopPropagation();
            onCancel();
            return;
          }
          if (handleFocusTrapKey(event, dialogRef.current)) {
            event.preventDefault();
          }
        }}
        className="w-full max-w-md rounded-card border border-line bg-surface p-5 shadow-card"
      >
        <h3 id={titleId} className="text-body font-semibold text-ink">
          {title}
        </h3>
        <div id={descId} className="mt-3 space-y-2 text-ui text-ink-2">
          <p>
            <span className="text-ink-3">目标版本：</span>
            <span className="font-medium text-ink">{targetLabel}</span>
          </p>
          <p className="rounded-control border border-line-soft bg-inset px-3 py-2 text-meta text-ink-2">
            {impact}
          </p>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <Button
            ref={cancelRef}
            size="sm"
            variant="secondary"
            disabled={busy}
            onClick={onCancel}
          >
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            disabled={busy}
            onClick={onConfirm}
          >
            {busy ? '正在处理…' : confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
