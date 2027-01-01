import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Label } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import type { CommitRow } from '../../services/history';
import { humanCommitMessage } from './commitLabels';

interface Props {
  children: ReactNode;
  commits: CommitRow[];
  currentId: string;
  tags: { name: string; commit_id: string }[];
  disabled: boolean;
  save: (name: string, previousId: string) => Promise<boolean>;
}

export function VersionTagEditor({ children, commits, currentId, tags, disabled, save }: Props) {
  const trigger = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState('');
  const name = value.trim();
  const owner = tags.find(tag => tag.name === name)?.commit_id;
  const previous = commits.find(row => row.id === owner);
  const moving = !!owner && owner !== currentId;
  const tooLong = [...name].length > 60;
  const ready = !!name && !tooLong && !disabled && owner !== currentId;

  useEffect(() => {
    if (open) input.current?.focus();
  }, [open]);

  function close() {
    setOpen(false);
    setValue('');
    trigger.current?.focus();
  }

  async function submit() {
    if (ready && await save(name, owner ?? '')) close();
  }

  return (
    <div className="border-b border-line-soft pb-3">
      <div className="flex items-start justify-between gap-3">
        {children}
        <Button
          ref={trigger}
          size="xs"
          variant="secondary"
          aria-expanded={open}
          className="shrink-0 pointer-coarse:min-h-11"
          onClick={() => open ? close() : setOpen(true)}
          disabled={disabled && !open}
        >
          <Label width={12} height={12} aria-hidden="true" />
          标记这一版
        </Button>
      </div>
      {open && (
        <div
          className="mt-2 rounded-control bg-inset p-2"
          onKeyDown={event => {
            if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
            if (event.key === 'Escape') {
              event.stopPropagation();
              event.preventDefault();
              close();
            }
          }}
        >
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={input}
              aria-label="标记名称"
              value={value}
              disabled={disabled}
              onChange={event => setValue(event.target.value)}
              onKeyDown={event => {
                if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
                event.preventDefault();
                if (!moving) void submit();
              }}
              placeholder="例如，投稿版"
              className="h-8 min-w-0 flex-1 rounded-control border border-line bg-field px-2 text-ui pointer-coarse:h-11"
            />
            <Button size="sm" disabled={!ready} variant="primary" className="pointer-coarse:min-h-11" onClick={() => void submit()}>
              {moving ? '移到这一版' : '保存标记'}
            </Button>
          </div>
          {tooLong || owner ? (
            <p role="status" className="mt-2 text-meta text-ink-2 [overflow-wrap:anywhere]">
              {tooLong ? '标记最多可写 60 个字。'
                : moving ? `这个标记已用于${previous ? '「' + humanCommitMessage(previous.message) + '」' : '另一版'}，移动后原版本会失去这个标记。`
                  : '这一版已有该标记。'}
            </p>
          ) : null}
        </div>
      )}
    </div>
  );
}
