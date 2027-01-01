import { Button as HeroButton, Popover } from '@heroui/react';
import { Lock, Plus } from 'iconoir-react';
import { useState } from 'react';
import { Button } from '../../components/ui/Button';

type Props = {
  includePrivate: boolean;
  onPrivateChange: (value: boolean) => void;
  onCreateAgent: () => void;
};

export function StageViewOptions({ includePrivate, onPrivateChange, onCreateAgent }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <Popover isOpen={open} onOpenChange={setOpen}>
      <HeroButton type="button" size="sm" variant="ghost" aria-haspopup="dialog"
        className="h-8 min-w-0 rounded-control px-2 text-ui text-ink-2 hover:bg-hover pointer-coarse:min-h-11">
        更多
      </HeroButton>
      <Popover.Content placement="bottom end" shouldFlip offset={4}
        className="w-[min(16rem,calc(100vw-32px))] overflow-hidden rounded-card border border-line bg-surface p-0 text-ink shadow-overlay">
        <Popover.Dialog aria-label="推演选项" className="max-h-[60dvh] space-y-1 overflow-y-auto p-3 outline-none">
          <p className="flex items-start gap-1 px-1 text-meta text-ink-3">
            <Lock className="mt-1 size-3 shrink-0" aria-hidden />
            角色只看到自己知道的信息。
          </p>
          <label className="flex min-h-11 cursor-pointer items-center gap-2 rounded-control px-1 text-ui text-ink-2 hover:bg-hover">
            <input type="checkbox" checked={includePrivate} className="size-4 shrink-0 accent-accent"
              onChange={event => onPrivateChange(event.target.checked)} />
            显示私有/导演视角
          </label>
          <Button size="sm" variant="quiet" className="min-h-11 w-full justify-start"
            onClick={() => { setOpen(false); onCreateAgent(); }}>
            <Plus className="size-3.5" aria-hidden />
            新建智能体
          </Button>
        </Popover.Dialog>
      </Popover.Content>
    </Popover>
  );
}
