import { useState, type ReactNode } from 'react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import type { PlotNode } from './types';

export interface ReadingLine {
  id: string;
  title: string;
  scenes: PlotNode[];
  consequence?: string;
  actions?: ReactNode;
  current?: boolean;
}

/** Identical words in different scenes do not imply that two paths meet. */
export function splitLines(lines: ReadingLine[]) {
  const first = lines[0]?.scenes ?? [];
  const common = lines.length > 1 ? Math.min(...lines.map(row => row.scenes.length)) : 0;
  let head = 0;
  let tail = 0;
  while (head < common && lines.every(row => row.scenes[head].id === first[head].id)) head++;
  while (head + tail < common && lines.every(row => row.scenes.at(-1 - tail)?.id === first.at(-1 - tail)?.id)) tail++;
  return {
    start: first.slice(0, head), join: first.slice(first.length - tail),
    middle: lines.map(row => ({ ...row, scenes: row.scenes.slice(head, row.scenes.length - tail) })),
  };
}

function Story({ scene }: { scene: PlotNode }) {
  const text = [scene.action, scene.outcome].filter(Boolean).join(' ');
  return <div className="min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere]">
    <p className="text-ui font-medium text-ink">{scene.title || '未定场景'}</p>
    {text && <p className="mt-1 text-ui leading-relaxed text-ink-2">{text}</p>}
    {scene.locked && <span className="text-meta text-ink-3">锁定</span>}
  </div>;
}

function Common({ scenes, join = false }: { scenes: PlotNode[]; join?: boolean }) {
  const focus = join ? scenes[0] : scenes.at(-1);
  if (!focus) return null;
  const more = join ? scenes.slice(1) : scenes.slice(0, -1);
  return <div className={cn('relative z-10 mx-auto grid w-full max-w-xl gap-1 rounded-card border border-line bg-surface p-3',
    'max-h-[23dvh] overflow-auto', join ? 'bottom-0' : 'top-0', 'sticky @2xl:static @2xl:max-h-none')}>
    <span className="text-meta font-medium text-accent-ink">{join ? '汇合' : '共同起点'}</span>
    <Story scene={focus} />
    {more.length > 0 && <details className="text-meta text-ink-2">
      <summary className="cursor-pointer">{join ? '之后' : '之前'}还有 {more.length} 场</summary>
      {more.map(scene => <Story key={scene.id} scene={scene} />)}
    </details>}
  </div>;
}

export function PlotComparison({ lines, initial = 0 }: { lines: ReadingLine[]; initial?: number }) {
  const [focus, setFocus] = useState(initial);
  const { start, join, middle } = splitLines(lines);
  const active = Math.min(focus, middle.length - 1);
  return <section data-testid="plot-comparison" aria-label="走向对照" className="@container grid min-w-0 gap-3 text-ink">
    <Common scenes={start} />
    {middle.length > 1 && <div role="group" aria-label="切换走向" className="flex flex-wrap gap-1 @2xl:hidden">
      {middle.map((line, i) => <Button key={line.id} size="sm" className="min-h-11 max-w-full"
        aria-pressed={active === i} variant={active === i ? 'primary' : 'quiet'} onClick={() => setFocus(i)}>
        <span className="truncate">{line.current ? '当前' : '看「' + line.title + '」'}</span>
      </Button>)}
    </div>}
    <div className={cn('grid min-w-0 items-start gap-3',
      lines.length === 2 ? '@2xl:grid-cols-2' : lines.length > 2 && '@2xl:grid-cols-3')}>
      {middle.map((line, i) => <article key={line.id} role={line.current ? 'region' : undefined}
        aria-label={line.current ? '原来的走向' : undefined} className={cn(
        'relative grid min-w-0 gap-3 rounded-card border bg-surface p-3 [overflow-wrap:anywhere]',
        line.current ? 'border-line' : 'border-accent/35',
        i !== active && 'hidden @2xl:grid',
      )}>
        <header>
          <p className={cn('mb-1 text-meta', line.current ? 'text-ink-3' : 'text-accent-ink')}>{line.current ? '当前' : '备选'}</p>
          <h4 className="text-body font-semibold">{line.title || '未命名走向'}</h4>
        </header>
        {line.consequence && <p className="whitespace-pre-wrap text-ui leading-relaxed text-ink-2">{line.consequence}</p>}
        <ol className="grid gap-2 empty:hidden">
          {line.scenes.map(scene => line.scenes.length === 1 && scene.title === line.title
            && !scene.action && !scene.outcome && !scene.locked ? null
            : <li key={scene.id} className="border-l-2 border-line pl-2"><Story scene={scene} /></li>)}
        </ol>
        {line.actions}
      </article>)}
    </div>
    {!!join.length && <p className="text-meta text-ink-2">接回下一场时，看看人物的处境和已经知道的事能否对上。</p>}
    <Common scenes={join} join />
  </section>;
}
