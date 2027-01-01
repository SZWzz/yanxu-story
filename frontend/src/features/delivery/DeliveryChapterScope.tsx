import { Button as HeroButton, Popover } from '@heroui/react';
import { NavArrowDown } from 'iconoir-react';
import { useState } from 'react';

import type { StoryChapterRow } from '../../services/story';

type Props = {
  chapters: StoryChapterRow[];
  selected: string[];
  onChange: (ids: string[]) => void;
};

export function DeliveryChapterScope({ chapters, selected, onChange }: Props) {
  const [query, setQuery] = useState('');
  const needle = query.trim().toLowerCase();
  const visible = !needle ? chapters : chapters.filter(chapter =>
    (chapter.title || chapter.note_path).toLowerCase().includes(needle));
  const summary = selected.length ? `已选 ${selected.length} 章` : `全部 ${chapters.length} 章`;
  return (
    <div className="shrink-0" data-testid="delivery-chapter-scope">
      <Popover onOpenChange={open => { if (!open) setQuery(''); }}>
        <HeroButton type="button" size="sm" variant="tertiary" aria-haspopup="dialog" aria-label={`交付范围，${summary}`}
          className="h-8 min-w-0 gap-1 rounded-control bg-field px-2 text-meta text-ink-2 hover:bg-hover pointer-coarse:min-h-11">
          {summary}
          <NavArrowDown aria-hidden className="size-3.5" />
        </HeroButton>
        <Popover.Content placement="bottom start" shouldFlip offset={4}
          className="w-[min(288px,calc(100vw-32px))] overflow-hidden rounded-card border border-line bg-surface p-0 text-ink shadow-overlay">
          <Popover.Dialog aria-label="选择交付章节"
            className="flex max-h-[min(24rem,60dvh)] flex-col overflow-auto p-2 text-ui outline-none">
            <div className="flex shrink-0 items-center justify-between border-b border-line-soft px-2">
              <Popover.Heading className="font-medium">{summary}</Popover.Heading>
              <button type="button" className="min-h-11 px-1 text-accent disabled:text-ink-3"
                disabled={!selected.length} onClick={() => onChange([])}>全部章节</button>
            </div>
            {chapters.length > 8 && (
              <input aria-label="搜索交付章节" placeholder="搜索章节" type="search" value={query}
                onChange={event => setQuery(event.target.value)}
                className="my-1 h-11 w-full shrink-0 rounded-control bg-field px-2 text-ui" />
            )}
            <div className="min-h-0 overflow-auto">
              {visible.map(chapter => {
                const checked = selected.includes(chapter.id);
                return (
                  <label key={chapter.id} className="flex min-h-11 cursor-pointer items-center gap-2 rounded-control px-2 py-1 hover:bg-hover">
                    <input type="checkbox" checked={checked} className="size-4 shrink-0 accent-accent"
                      onChange={() => onChange(checked
                        ? selected.filter(id => id !== chapter.id)
                        : [...selected, chapter.id])} />
                    <span className="min-w-0 break-all">{chapter.title || chapter.note_path}</span>
                  </label>
                );
              })}
              {!visible.length && <p className="p-3 text-ink-3">没有匹配的章节</p>}
            </div>
          </Popover.Dialog>
        </Popover.Content>
      </Popover>
    </div>
  );
}
