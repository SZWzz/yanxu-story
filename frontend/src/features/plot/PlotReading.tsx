import { useId, useLayoutEffect, useRef, type ReactNode } from 'react';
import { ArrowDown, ArrowUp, Lock, NavArrowDown, WarningCircle } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import type { PlotEdge, PlotNode } from './types';

interface Props {
  overview: boolean;
  scenes: PlotNode[];
  edges: PlotEdge[];
  selected: string[];
  shared: Set<string>;
  counts: Map<string, number>;
  readOnly: boolean;
  previous: ReactNode;
  next: ReactNode;
  locateToken?: number;
  select: (id: string, multiple?: boolean) => void;
  jump: (id: string) => void;
  clear: () => void;
  review: (id: string) => void;
  move: (id: string, offset: number) => void;
}

// Read the live scene values, including unsaved edits. Never save a second
// summary that could outlive a change to the original action or outcome.
function storyLine(scene: PlotNode, overview: boolean) {
  const action = scene.action?.trim();
  const outcome = scene.outcome?.trim();
  if (!overview && action && outcome && !action.endsWith(outcome)) {
    return action + (/[。！？…」”!?]$/.test(action) ? '' : '。') + outcome;
  }
  return (overview ? outcome || action : action || outcome)
    || scene.goal?.trim() || scene.obstacle?.trim() || scene.location?.trim() || '';
}

function Connections({ index, blank, scenes, edges, jump }: Pick<Props, 'scenes' | 'edges' | 'jump'> & { index: number; blank: boolean }) {
  const scene = scenes[index];
  const links = edges.filter(edge => edge.from === scene.id || edge.to === scene.id);
  const neighbors = blank ? [scenes[index - 1], scenes[index + 1]].filter(n => n &&
    !links.some(edge => edge.from === n.id || edge.to === n.id)) : [];
  const motive = [['想做什么', scene.goal], ['难在哪里', scene.obstacle]]
    .filter(([, text]) => text?.trim() && !storyLine(scene, false).includes(text.trim()));
  if (!links.length && !motive.length && !neighbors.length) return null;
  return <div className="grid gap-2 border-t border-line bg-inset/60 px-4 py-3 text-ui leading-relaxed text-ink-2">
    {neighbors.map(n => <button key={n.id} type="button" className="text-left text-meta font-medium text-accent-ink hover:underline"
      onClick={() => jump(n.id)}>
      {n === scenes[index - 1] ? '上一场' : '下一场'} · {n.title || '待定场景'} <span aria-hidden>↗</span>
    </button>)}
    {motive.map(([label, text]) => <p key={label}><strong className="mr-2 text-meta font-medium text-ink">{label}</strong>{text}</p>)}
    {links.map(edge => {
      const incoming = edge.to === scene.id;
      const index = scenes.findIndex(n => n.id === (incoming ? edge.from : edge.to));
      const other = scenes[index];
      if (!other) return null;
      const relation = edge.kind === 'contrast' ? '对照' : edge.kind === 'echo' ? (incoming ? '呼应' : '铺垫到')
        : incoming ? '接着' : '引出';
      return <div key={edge.id}>
        <button type="button" className="max-w-full text-left text-meta font-medium text-accent-ink hover:underline"
          onClick={() => jump(other.id)}>
          {relation}第 {index + 1} 场 · {other.title || '待定场景'} <span aria-hidden>↗</span>
        </button>
        {edge.reason && <p>{edge.reason}</p>}
      </div>;
    })}
  </div>;
}

export function PlotReading({ overview, scenes, edges, selected, shared, counts, readOnly,
  previous, next, locateToken, select, clear, jump, review, move }: Props) {
  const label = useId();
  const scroll = useRef<HTMLDivElement>(null);
  const current = useRef<HTMLLIElement>(null);
  const focusAfterJump = useRef(false);
  const readScene = (id: string) => {
    focusAfterJump.current = true;
    jump(id);
  };
  const active = scenes.findIndex(scene => scene.id === selected[0]);

  // Keep selection in view without scrolling the surrounding writing workspace.
  useLayoutEffect(() => {
    const item = current.current;
    const box = scroll.current;
    if (!box || !item) return;
    if (focusAfterJump.current) {
      focusAfterJump.current = false;
      item.querySelector<HTMLButtonElement>('button[aria-expanded]')?.focus({ preventScroll: true });
    }
    const frame = box.getBoundingClientRect();
    const bounds = item.getBoundingClientRect();
    if (bounds.top < frame.top || bounds.bottom > frame.bottom) {
      box.scrollTop += bounds.top - frame.top - Math.max(8, (frame.height - bounds.height) / 3);
    }
  }, [active, overview, locateToken]);

  return <div ref={scroll} data-testid={overview ? 'plot-overview' : 'plot-reading'}
    className="absolute inset-0 overflow-y-auto overscroll-contain px-1 py-2">
    <div className={cn('mx-auto grid min-w-0 gap-4', overview ? 'max-w-3xl' : 'max-w-[35rem]')}>
      {previous}
      <ol aria-label={overview ? '全章场景' : '顺读场景'}
        className={cn('min-w-0', overview ? 'divide-y divide-line rounded-card bg-surface shadow-card' : 'grid gap-6')}>
        {scenes.map((scene, i) => {
          const id = scene.id;
          const chosen = selected.includes(id);
          const opened = !overview && i === active;
          const count = counts.get(id);
          const number = i + 1;
          const text = storyLine(scene, overview);
          const title = scene.title.trim() || '待定场景';
          const blank = !scene.title.trim() || ['unresolved', 'gap', 'breakpoint'].includes(scene.kind ?? '');
          const metadata = <>
            {scene.locked && <Lock className="size-3.5 shrink-0 text-ink-2" aria-label="已锁定" />}
            {shared.has(id) && <span className="text-meta text-ink-2">共享</span>}
          </>;
          const badge = count ? <Button size="xs" variant="quiet" aria-label={'第 ' + number + ' 场的 ' + count + ' 条建议'}
            className="shrink-0 gap-1 px-1.5 text-orange" onClick={() => review(id)}>
            <WarningCircle aria-hidden className="size-3.5" />{count}
          </Button> : null;
          return <li key={id} ref={active === i ? current : null} className={cn('relative min-w-0 [overflow-wrap:anywhere]',
            overview && 'flex items-center gap-1 px-1.5 first:rounded-t-card last:rounded-b-card',
            overview && chosen && 'bg-accent-tint')}>
            {!overview && i > 0 && <span aria-hidden className="pointer-events-none absolute -top-6 left-9 h-6 w-px bg-line-strong">
              <NavArrowDown className="absolute -left-[6.5px] bottom-0 size-3.5 text-ink-3" />
            </span>}
            {overview && <Button size="xs" variant="quiet" aria-label={'多选场景 ' + number} aria-pressed={chosen}
              title="选中场景，可多选"
              className="numeric w-7 shrink-0 px-1 text-ink-2 aria-pressed:bg-surface aria-pressed:text-accent-ink"
              onClick={() => select(id, true)}>{String(number).padStart(2, '0')}</Button>}
            <div className={cn('min-w-0 flex-1', !overview && 'overflow-hidden rounded-card border bg-surface shadow-card',
              !overview && (chosen ? 'border-accent ring-2 ring-accent/10' : blank ? 'border-dashed border-orange/70' : 'border-line'))}>
              <div className={cn(!overview && 'relative')}>
                <button type="button" aria-label={'第 ' + number + ' 场 · ' + title}
                  aria-describedby={label + '-story-' + i}
                  aria-expanded={overview ? undefined : opened} aria-controls={opened ? label + i : undefined}
                  className={cn('group block w-full min-w-0 text-left focus-visible:outline-offset-[-3px]',
                    overview ? 'grid items-baseline gap-x-3 py-2 @lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]' : 'px-4 py-3.5')}
                  onClick={event => {
                    if (event.shiftKey || event.ctrlKey || event.metaKey) select(id, true);
                    else if (overview) readScene(id);
                    else if (opened && selected.length === 1) clear();
                    else select(id);
                  }}
                  onKeyDown={event => {
                    if (!readOnly && !scene.locked && event.altKey && ['ArrowUp', 'ArrowDown'].includes(event.key)) {
                      event.preventDefault();
                      move(id, event.key === 'ArrowUp' ? -1 : 1);
                    }
                  }}>
                  <span className={cn('flex min-w-0 items-center gap-2', !overview && count && 'pr-10')}>
                    {!overview && <span className={cn('numeric text-ui', chosen ? 'text-accent-ink' : 'text-ink-2')}>
                      {String(number).padStart(2, '0')}</span>}
                    <span className={cn('min-w-0 flex-1 font-semibold group-hover:text-accent-ink',
                      overview ? 'truncate text-ui' : 'text-base', blank && 'text-orange')}>{title}</span>
                    {metadata}
                    {!overview && <NavArrowDown aria-hidden className={cn('size-4 shrink-0 text-ink-2', opened && 'rotate-180')} />}
                  </span>
                  <span id={label + '-story-' + i} className={cn('whitespace-pre-line', overview ? 'line-clamp-2 text-ui text-ink-2'
                    : 'mt-2 text-body leading-7 text-ink', !overview && (opened ? 'block' : 'line-clamp-4'),
                    !text && 'text-ink-2')}>
                    {text || (blank ? '这一场还没写。' : '还没写这一场发生了什么。')}
                  </span>
                </button>
                {!overview && badge && <div className="absolute right-2 top-3.5">{badge}</div>}
              </div>
              {opened && <div id={label + i}><Connections index={i} blank={blank} scenes={scenes} edges={edges} jump={readScene} /></div>}
            </div>
            {overview && badge}
            {overview && chosen && !readOnly && !scene.locked && <div className="flex shrink-0">
              {[-1, 1].map(offset => <Button key={offset} size="xs" variant="quiet" className="px-1"
                aria-label={(offset < 0 ? '上移' : '下移') + '第 ' + number + ' 场'}
                disabled={!scenes[i + offset]} onClick={() => move(id, offset)}>
                {offset < 0 ? <ArrowUp aria-hidden className="size-4" /> : <ArrowDown aria-hidden className="size-4" />}
              </Button>)}
            </div>}
          </li>;
        })}
      </ol>
      {next}
    </div>
  </div>;
}
