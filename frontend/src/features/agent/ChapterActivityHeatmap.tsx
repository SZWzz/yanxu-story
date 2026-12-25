import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import {
  fetchChapterActivity,
  type StoryChapterActivity,
  type StoryChapterActivityDay,
} from '../../services/story';
import { cn } from '../../lib/utils';

type ActivityView = 'daily' | 'weekly' | 'total';
type LoadState = 'loading' | 'ready' | 'failed' | 'unauthorized';

const VIEW_OPTIONS: Array<{ id: ActivityView; label: string }> = [
  { id: 'daily', label: '每天' },
  { id: 'weekly', label: '每周' },
  { id: 'total', label: '累计总量' },
];

function dateKey(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function formatCount(value: number): string {
  return new Intl.NumberFormat('zh-CN').format(value);
}

function weekOfMonth(date: string): number {
  const [year, month, day] = date.split('-').map(Number);
  const firstWeekday = new Date(year, month - 1, 1).getDay();
  return Math.floor((day + firstWeekday - 1) / 7) + 1;
}

function weeklyActivityLabel(week: { first: string; revisions: number }): string {
  const month = Number(week.first.slice(5, 7));
  const day = Number(week.first.slice(8, 10));
  return `从 ${month} 月 ${day} 日开始的第 ${weekOfMonth(week.first)} 周 · 正文修改 ${formatCount(week.revisions)} 次`;
}

function activityLabel(day: StoryChapterActivityDay | undefined, date: string): string {
  if (!day || day.revision_count === 0) return `${date} · 没有章节正文改动`;
  return `${date} · 正文修改 ${formatCount(day.revision_count)} 次，涉及 ${formatCount(day.chapter_count)} 章`;
}

function intensity(count: number): string {
  if (count === 0) return 'bg-hover/60 dark:bg-line/70';
  if (count === 1) return 'bg-accent opacity-35';
  if (count <= 3) return 'bg-accent opacity-60';
  if (count <= 6) return 'bg-accent opacity-80';
  return 'bg-accent';
}

function cumulativeIntensity(count: number, total: number): string {
  if (count === 0 || total === 0) return 'bg-hover/60 dark:bg-line/70';
  const ratio = count / total;
  if (ratio < 0.3) return 'bg-accent opacity-35';
  if (ratio < 0.55) return 'bg-accent opacity-60';
  if (ratio < 0.8) return 'bg-accent opacity-80';
  return 'bg-accent';
}

export function ChapterActivityHeatmap({ projectId }: { projectId: string }) {
  const [view, setView] = useState<ActivityView>('daily');
  const [hoveredWeek, setHoveredWeek] = useState<number | null>(null);
  const [activity, setActivity] = useState<StoryChapterActivity | null>(null);
  const [loadState, setLoadState] = useState<LoadState>('loading');
  const requestSequence = useRef(0);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (loadState !== 'ready') return;
    const alignRight = () => {
      const node = scrollRef.current;
      if (!node || node.scrollWidth <= node.clientWidth) return;
      node.scrollLeft = node.scrollWidth;
    };
    alignRight();
    window.addEventListener('resize', alignRight);
    return () => window.removeEventListener('resize', alignRight);
  }, [loadState, view]);

  const load = useCallback(async () => {
    const sequence = ++requestSequence.current;
    setLoadState('loading');
    const result = await fetchChapterActivity(projectId);
    if (sequence !== requestSequence.current) return;
    if (result.kind === 'ok') {
      setActivity(result.activity);
      setLoadState('ready');
    } else {
      setLoadState(result.kind === 'unauthorized' ? 'unauthorized' : 'failed');
    }
  }, [projectId]);

  useEffect(() => {
    void load();
    return () => {
      requestSequence.current += 1;
    };
  }, [load]);

  const calendar = useMemo(() => {
    const now = new Date();
    now.setHours(0, 0, 0, 0);
    const start = new Date(now);
    // Start on Sunday and keep 53 complete week columns, matching a rolling year.
    start.setDate(start.getDate() - 364 - now.getDay());
    const today = dateKey(now);
    const byDate = new Map((activity?.days ?? []).map((day) => [day.date, day] as const));
    const rawCells = Array.from({ length: 371 }, (_, index) => {
      const date = new Date(start);
      date.setDate(start.getDate() + index);
      const key = dateKey(date);
      return { date: key, day: byDate.get(key), future: key > today };
    });
    const firstVisibleDate = rawCells[0]?.date ?? '';
    const firstActivitiesFromView = (activity?.days ?? []).reduce(
      (sum, day) => sum + (day.date >= firstVisibleDate ? day.first_activity_chapter_count : 0),
      0,
    );
    let cumulativeChapterCount = Math.max(
      0,
      (activity?.total.chapter_count ?? 0) - firstActivitiesFromView,
    );
    const cells = rawCells.map((cell) => {
      if (!cell.future) {
        cumulativeChapterCount += cell.day?.first_activity_chapter_count ?? 0;
      }
      return { ...cell, cumulativeChapterCount };
    });
    const months = cells.flatMap((cell, index) => (
      !cell.future && cell.date.endsWith('-01')
        ? [{ column: Math.floor(index / 7) + 1, label: `${Number(cell.date.slice(5, 7))}月` }]
        : []
    ));
    const weeks = Array.from({ length: 53 }, (_, index) => {
      const days = cells.slice(index * 7, index * 7 + 7).filter((cell) => !cell.future);
      const revisions = days.reduce((sum, cell) => sum + (cell.day?.revision_count ?? 0), 0);
      const first = cells[index * 7]?.date ?? '';
      const last = days.at(-1)?.date ?? '';
      return { first, last, revisions };
    });
    return { cells, months, weeks };
  }, [activity]);

  const total = activity?.total ?? { revision_count: 0, chapter_count: 0 };

  return (
    <section
      aria-label="章节活动"
      className="row-start-5 mx-auto w-full min-w-0 shrink-0 max-w-[var(--reading-max)] rounded-card border border-line bg-surface p-4 sm:p-5"
    >
      <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div className="min-w-0 max-w-full">
          <h2 className="text-ui font-semibold text-ink">章节活动</h2>
          <p className="mt-1 text-meta text-ink-3">
            已写入正文的改动，含手动修改。
          </p>
        </div>
        <div role="group" aria-label="章节活动统计方式" className="flex shrink-0 items-center gap-1 rounded-full bg-line/60 p-0.5">
          {VIEW_OPTIONS.map((option) => (
            <button
              key={option.id}
              type="button"
              aria-pressed={view === option.id}
              onClick={() => setView(option.id)}
              className={cn(
                'rounded-full px-2.5 py-1 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent motion-reduce:transition-none',
                view === option.id ? 'bg-surface font-medium text-ink shadow-hairline' : 'text-ink-3 hover:text-ink',
              )}
            >
              {option.label}
            </button>
          ))}
        </div>
      </header>

      {loadState === 'loading' ? (
        <div role="status" className="mt-4 space-y-3">
          <p className="text-meta text-ink-3">正在读取章节活动…</p>
          <div
            aria-hidden="true"
            className="grid grid-flow-col grid-rows-7 gap-[3px] overflow-hidden opacity-35"
            style={{ gridTemplateColumns: 'repeat(53, minmax(8px, 1fr))' }}
          >
            {Array.from({ length: 371 }, (_, index) => (
              <span key={index} className="aspect-square min-w-2 rounded-chip bg-hover" />
            ))}
          </div>
        </div>
      ) : loadState !== 'ready' ? (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <p role="alert" className="text-ui text-ink-2">
            {loadState === 'unauthorized' ? '登录后才能查看章节活动。' : '暂时读不到章节活动。'}
          </p>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-control px-2 py-1 text-meta text-accent-ink hover:bg-accent-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            重试
          </button>
        </div>
      ) : view === 'total' ? (
        <div ref={scrollRef} className="mt-4 overflow-x-auto pb-1">
          <div
            role="img"
            aria-label="过去约一年的累计章节数量热力图。每天一格，颜色表示截至当天累计有正文改动的不同章节数。悬停方格可查看累计章节数。"
            className="grid grid-flow-col grid-rows-7 gap-[3px]"
            style={{ gridTemplateColumns: 'repeat(53, minmax(8px, 1fr))' }}
          >
            {calendar.cells.map((cell) => (
              <span
                key={cell.date}
                aria-hidden="true"
                title={cell.future ? undefined : `${cell.date} · 截至当天累计涉及 ${formatCount(cell.cumulativeChapterCount)} 章 · 当天涉及 ${formatCount(cell.day?.chapter_count ?? 0)} 章`}
                className={cn(
                  'aspect-square min-w-2 rounded-chip',
                  cell.future ? 'bg-transparent' : cumulativeIntensity(cell.cumulativeChapterCount, total.chapter_count),
                )}
              />
            ))}
          </div>
          <div
            aria-hidden="true"
            className="mt-1 grid whitespace-nowrap text-meta leading-4 text-ink-3"
            style={{ gridTemplateColumns: 'repeat(53, minmax(8px, 1fr))' }}
          >
            {calendar.months.map((month) => (
              <span key={`${month.column}-${month.label}`} style={{ gridColumnStart: month.column }}>
                {month.label}
              </span>
            ))}
          </div>
          {total.revision_count === 0 ? (
            <p className="mt-2 text-meta text-ink-3">还没有已写入的章节正文改动。</p>
          ) : null}
          <p className="mt-1 text-meta text-ink-3 sm:hidden">← 左右滑动查看全年活动</p>
        </div>
      ) : view === 'daily' ? (
        <div ref={scrollRef} className="mt-4 overflow-x-auto pb-1">
          <div
            role="img"
            aria-label="过去约一年的每日章节正文改动热力图。悬停方格可查看当天的修改次数和涉及章节。"
            className="grid grid-flow-col grid-rows-7 gap-[3px]"
            style={{ gridTemplateColumns: 'repeat(53, minmax(8px, 1fr))' }}
          >
            {calendar.cells.map((cell) => (
              <span
                key={cell.date}
                aria-hidden="true"
                title={cell.future ? undefined : activityLabel(cell.day, cell.date)}
                className={cn(
                  'aspect-square min-w-2 rounded-chip',
                  cell.future ? 'bg-transparent' : intensity(cell.day?.revision_count ?? 0),
                )}
              />
            ))}
          </div>
          <div
            aria-hidden="true"
            className="mt-1 grid whitespace-nowrap text-meta leading-4 text-ink-3"
            style={{ gridTemplateColumns: 'repeat(53, minmax(8px, 1fr))' }}
          >
            {calendar.months.map((month) => (
              <span key={`${month.column}-${month.label}`} style={{ gridColumnStart: month.column }}>
                {month.label}
              </span>
            ))}
          </div>
          {total.revision_count === 0 ? (
            <p className="mt-2 text-meta text-ink-3">还没有已写入的章节正文改动。</p>
          ) : null}
          <p className="mt-1 text-meta text-ink-3 sm:hidden">← 左右滑动查看全年活动</p>
        </div>
      ) : (
        <div ref={scrollRef} className="mt-4 overflow-x-auto pb-1">
          <div
            role="img"
            aria-label="过去约一年的每周章节正文改动热力图。方格按每天的正文修改次数着色；悬停任一方格会高亮该周七格，并显示该周修改总数。"
            className="grid grid-flow-col grid-rows-7 gap-[3px]"
            style={{ gridTemplateColumns: 'repeat(53, minmax(8px, 1fr))' }}
            onMouseLeave={() => setHoveredWeek(null)}
          >
            {calendar.cells.map((cell, index) => {
              const weekIndex = Math.floor(index / 7);
              const week = calendar.weeks[weekIndex];
              return (
                <span
                  key={cell.date}
                  aria-hidden="true"
                  title={weeklyActivityLabel(week)}
                  onMouseEnter={() => setHoveredWeek(weekIndex)}
                  className={cn(
                    'aspect-square min-w-2 rounded-chip',
                    cell.future ? 'bg-transparent' : intensity(cell.day?.revision_count ?? 0),
                    hoveredWeek === weekIndex && 'relative z-10 ring-1 ring-accent ring-offset-1 ring-offset-surface',
                  )}
                />
              );
            })}
          </div>
          <div
            aria-hidden="true"
            className="mt-1 grid whitespace-nowrap text-meta leading-4 text-ink-3"
            style={{ gridTemplateColumns: 'repeat(53, minmax(8px, 1fr))' }}
          >
            {calendar.months.map((month) => (
              <span key={`${month.column}-${month.label}`} style={{ gridColumnStart: month.column }}>
                {month.label}
              </span>
            ))}
          </div>
          {total.revision_count === 0 ? (
            <p className="mt-1 text-meta text-ink-3">还没有已写入的章节正文改动。</p>
          ) : null}
          <p className="mt-1 text-meta text-ink-3 sm:hidden">← 左右滑动查看全年活动</p>
        </div>
      )}
    </section>
  );
}
