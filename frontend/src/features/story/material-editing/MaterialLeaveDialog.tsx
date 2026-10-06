import { Button } from '../../../components/ui/Button';
import type { MaterialLeaveChoice, MaterialLeaveReason } from './materialEditCoordinator';

const REASON_TEXT: Record<MaterialLeaveReason, string> = {
  'switch-section': '要切换到另一个编辑区。',
  'switch-entity': '要打开另一条资料。',
  'switch-project': '要切换到另一个项目。',
  'close-detail': '要关闭这条资料。',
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
  const titleId = 'material-leave-title';
  const subject = [entityName, sectionTitle].filter(Boolean).join(' · ');

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-ink/30 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="w-full max-w-sm rounded-control border border-line bg-surface p-4 shadow-overlay"
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            event.stopPropagation();
            onChoose('cancel');
          }
        }}
      >
        <h2 id={titleId} className="text-ui font-semibold text-ink">还有未保存的输入</h2>
        <p className="mt-1 text-ui text-ink-2">
          {REASON_TEXT[reason]}
          {subject ? `未保存的是「${subject}」。` : ''}
          先决定这些输入怎么处理。
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button autoFocus size="sm" onClick={() => onChoose('save')}>保存并离开</Button>
          <Button size="sm" variant="quiet" onClick={() => onChoose('keep')}>保留草稿并离开</Button>
          <Button size="sm" variant="quiet" onClick={() => onChoose('discard')}>放弃修改</Button>
          <Button size="sm" variant="ghost" onClick={() => onChoose('cancel')}>取消</Button>
        </div>
      </div>
    </div>
  );
}
