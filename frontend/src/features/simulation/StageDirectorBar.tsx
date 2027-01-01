import { Play } from 'iconoir-react';
import { Button } from '../../components/ui/Button';

type Props = {
  text: string;
  busy: boolean;
  running: boolean;
  onTextChange: (value: string) => void;
  onSend: () => void;
  onStep: () => void;
  onRun: () => void;
  onCancel: () => void;
};

export function StageDirectorBar({ text, busy, running, onTextChange, onSend, onStep, onRun, onCancel }: Props) {
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2 pt-1">
      <div className="composer-pill-ring min-w-0 flex-[1_1_16rem] rounded-full">
        <div className="flex min-h-10 items-center gap-2 rounded-full bg-surface pr-2 pl-3">
          <input
            aria-label="导演干预指令"
            placeholder="输入导演指令…"
            value={text}
            onChange={event => onTextChange(event.target.value)}
            onKeyDown={event => {
              if (event.nativeEvent.isComposing || event.keyCode === 229) return;
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                onSend();
              }
            }}
            className="h-9 min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3"
          />
          <Button size="xs" variant="quiet" className="shrink-0 rounded-full" disabled={busy || !text.trim()} onClick={onSend}>
            发送指令
          </Button>
        </div>
      </div>
      <div className="ml-auto flex max-w-full flex-wrap items-center justify-end gap-2">
        <Button size="sm" variant="accent" className="h-10 rounded-full px-3" disabled={busy} onClick={onStep}>
          <Play className="size-3" aria-hidden />
          推进下一回合
        </Button>
        {running ? (
          <Button size="sm" variant="quiet" className="h-10 rounded-full px-3" onClick={onCancel}>取消</Button>
        ) : (
          <Button size="sm" variant="secondary" className="h-10 rounded-full px-3" disabled={busy} onClick={onRun}>
            连续推演
          </Button>
        )}
      </div>
    </div>
  );
}
