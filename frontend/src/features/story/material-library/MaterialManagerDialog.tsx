import type { ReactNode } from 'react';

import { Button } from '../../../components/ui/Button';
import { Modal } from '@heroui/react';

/**
 * 资料管理弹层（2026-11-23 审计 P3-1）。
 *
 * 从 `StoryPanel.tsx` 搬出来：它只吃标题、关闭回调与内容，
 * 与资料库的筛选/选中状态无关。
 */

export function MaterialManagerDialog({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <Modal.Backdrop
      isOpen
      onOpenChange={(open) => { if (!open) onClose(); }}
      isDismissable
      className="fixed inset-0 z-[70] bg-ink/35 p-4"
    >
      <Modal.Container
        scroll="inside"
        size="lg"
        className="max-h-[85vh] w-[92vw] max-w-2xl"
      >
        <Modal.Dialog
          aria-labelledby="story-material-manager-dialog-title"
          className="flex max-h-[85vh] w-full flex-col overflow-hidden rounded-control border border-line bg-surface text-ink shadow-overlay"
        >
          <Modal.Header className="shrink-0 border-b border-line px-4 py-3">
            <div className="flex w-full min-w-0 items-center justify-between gap-3">
              <h2 id="story-material-manager-dialog-title" className="min-w-0 text-ui font-semibold text-ink">
                {title}
              </h2>
              <Button autoFocus size="xs" variant="quiet" onClick={onClose}>关闭</Button>
            </div>
          </Modal.Header>
          <Modal.Body className="min-h-0 flex-1 overflow-y-auto p-4">{children}</Modal.Body>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
