import { useLayoutEffect, useRef } from 'react';
import { AlertDialog, Button } from '@heroui/react';
import type { MaterialLeaveChoice, MaterialLeaveReason } from './materialEditCoordinator';

import './material-leave-dialog.css';

const REASON_TEXT: Record<MaterialLeaveReason, string> = {
  'switch-section': '要切换到另一个编辑区。',
  'switch-entity': '要打开另一条资料。',
  'switch-project': '要切换到另一个项目。',
  'switch-workspace': '要离开故事资料面。',
  'close-detail': '要关闭这条资料。',
  'delete-entity': '要删除故事资料，相关记录也可能被清理。',
};

/**
 * 离开确认（AM03）：只有真的还有未保存输入时才会被打开。
 *
 * 四档与协调器一一对应，取消最保守：Escape 走 `cancel`，不替作者丢字。
 * 焦点先落在「保存并离开」（不丢输入的那一档），键盘可以直接决定。
 */
export function MaterialLeaveDialog({
  reason,
  sectionTitle,
  entityName,
  onChoose,
}: {
  reason: MaterialLeaveReason;
  /** 哪个区还有未保存输入，例如「人物设定」。 */
  sectionTitle?: string;
  entityName?: string;
  onChoose: (choice: MaterialLeaveChoice) => void;
}) {
  const dialogFrame = useRef<HTMLDivElement>(null);
  const subject = [entityName, sectionTitle].filter(Boolean).join(' · ');
  const choose = (choice: MaterialLeaveChoice) => onChoose(choice);

  useLayoutEffect(() => {
    // HeroUI 3.2.6's React Aria Dialog does not forward aria-modal; retain the existing modal contract.
    dialogFrame.current
      ?.querySelector<HTMLElement>('[data-slot="alert-dialog-dialog"]')
      ?.setAttribute('aria-modal', 'true');
  }, []);

  return (
    <AlertDialog.Backdrop
      isOpen
      isDismissable={false}
      isKeyboardDismissDisabled={false}
      onOpenChange={(isOpen) => {
        if (!isOpen) choose('cancel');
      }}
      className="fixed inset-0 z-50 bg-ink/30 p-4"
    >
      <AlertDialog.Container placement="center" className="w-full max-w-sm">
        <div ref={dialogFrame} style={{ display: 'contents' }}>
          <AlertDialog.Dialog className="rounded-control border border-line bg-surface p-4 text-ink shadow-overlay">
          <AlertDialog.Header>
            <AlertDialog.Heading className="text-ui font-semibold text-ink">
              还有未保存的输入
            </AlertDialog.Heading>
          </AlertDialog.Header>
          <AlertDialog.Body className="mt-1 text-ui text-ink-2">
            {REASON_TEXT[reason]}
            {subject ? `未保存的是「${subject}」。` : ''}
            先决定这些输入怎么处理。
          </AlertDialog.Body>
          <AlertDialog.Footer className="mt-3 flex flex-wrap items-center gap-2">
            <Button autoFocus type="button" size="sm" variant="primary" onPress={() => choose('save')}>
              保存并离开
            </Button>
            <Button type="button" size="sm" variant="secondary" onPress={() => choose('keep')}>
              保留草稿并离开
            </Button>
            <Button type="button" size="sm" variant="danger" onPress={() => choose('discard')}>
              放弃修改
            </Button>
            <Button type="button" size="sm" variant="tertiary" onPress={() => choose('cancel')}>
              取消
            </Button>
          </AlertDialog.Footer>
          </AlertDialog.Dialog>
        </div>
      </AlertDialog.Container>
    </AlertDialog.Backdrop>
  );
}
