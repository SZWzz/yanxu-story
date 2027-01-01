import { Book } from 'iconoir-react';
import { BOOK_SECTION_LABELS, type BookSelection } from '../chapterTask';
import { ComposerHint, HintAction } from './ComposerHint';

export function BookSelectionHint({ selection, voiceTarget, voiceName, discussionOnly, disabled, onCancel }: {
  selection?: BookSelection;
  voiceTarget?: string;
  voiceName?: string;
  discussionOnly: boolean;
  disabled: boolean;
  onCancel: () => void;
}) {
  const scope = (
    <span>
      <span className="font-medium text-ink">{discussionOnly ? '只讨论' : '本次只拟'}</span>
      {' · '}{voiceTarget
        ? <span title={voiceTarget}>{voiceName || voiceTarget}的声音卡</span>
        : selection?.sections.map(key => BOOK_SECTION_LABELS[key as keyof typeof BOOK_SECTION_LABELS] ?? key).join('、')}
    </span>
  );
  return (
    <ComposerHint role="status" aria-label={voiceTarget ? '本次角色声音' : '本次全书设定'} icon={Book} tone="active" actions={
      <HintAction disabled={disabled} onClick={onCancel}>取消本次选择</HintAction>
    }>
      {scope}
    </ComposerHint>
  );
}
