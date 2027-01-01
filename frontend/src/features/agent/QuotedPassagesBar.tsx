import { Quote } from 'iconoir-react';
import { ComposerHint, HintAction, HintDismiss } from './composer/ComposerHint';
import type { QuotedPassage } from '../../state/quotedPassages';

function passageLabel(passage: QuotedPassage): string {
  const file = passage.path.split('/').pop()?.replace(/\.md$/i, '') || passage.path;
  return `${file} 第 ${passage.start + 1}–${passage.end} 字`;
}

function passageSnippet(text: string): string {
  const normalized = text.replace(/\s+/g, ' ').trim();
  if (normalized.length <= 36) return normalized;
  return `${normalized.slice(0, 36)}…`;
}

export function QuotedPassagesBar({
  passages,
  disabled = false,
  onRemove,
  onClear,
}: {
  passages: readonly QuotedPassage[];
  disabled?: boolean;
  onRemove: (id: string) => void;
  onClear: () => void;
}) {
  if (passages.length === 0) return null;

  return (
    <div
      data-testid="composer-quoted-passages"
      role="list"
      aria-label="已引用文稿段落"
      className="min-w-0 divide-y divide-line/70"
    >
      {passages.map((passage, index) => {
        const label = passageLabel(passage);
        return (
          <ComposerHint
            key={passage.id}
            icon={Quote}
            role="listitem"
            data-testid="composer-quoted-passage"
            title={`${passage.path} 第 ${passage.start + 1}–${passage.end} 字：${passage.text}`}
            actions={<>
              {index === 0 && passages.length > 1 && (
                <HintAction disabled={disabled} aria-label="清空全部引用" onClick={onClear}>清空引用</HintAction>
              )}
              <HintDismiss label={`移除引用 ${label}`} disabled={disabled} onClick={() => onRemove(passage.id)} />
            </>}
          >
            <div className="flex items-center gap-2">
              <span className="min-w-0 truncate font-medium text-ink">{label}</span>
              <span className="min-w-0 flex-1 truncate text-ink-3">“{passageSnippet(passage.text)}”</span>
              {passage.dirty && <span className="shrink-0 text-orange">未保存</span>}
            </div>
          </ComposerHint>
        );
      })}
    </div>
  );
}
