import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useState } from 'react';
import { Clock } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import { fetchStoryTimeline, type StoryTimeline } from '../../services/story';
import { TimeModelPanel } from '../story/TimeModelPanel';

/**
 * 时间线读法（2026-11-24 创作者缺失功能 4）+ 时间约定与位置管理整合。
 *
 * `story_positions` 与 `story_events` 的数据按顺序投影于此；
 * 历法、纪元与时间约定可在上方直接展开配置，不必再切去故事资料翻找。
 */
export function GraphTimelineView({ projectId }: { projectId: string }) {
  const [timeline, setTimeline] = useState<StoryTimeline | null>(null);
  const [detail, setDetail] = useState<string | null>(null);
  const [configOpen, setConfigOpen] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let cancelled = false;
    void fetchStoryTimeline(projectId).then((result) => {
      if (cancelled) return;
      if (result.kind === 'ok') {
        setDetail(null);
        setTimeline(result.timeline);
      } else {
        setDetail(result.kind === 'failed' ? authorErrorDetail(result.detail) : '需要登录。');
      }
    });
    return () => { cancelled = true; };
  }, [projectId, reloadToken]);

  const headerControls = (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="font-mono numeric text-meta text-ink-3">
        {timeline
          ? `${timeline.total_positions} 个时点 · ${timeline.total_events} 个事件 · 按故事发生顺序`
          : '故事时间线'}
      </p>
      <Button
        size="xs"
        variant={configOpen ? 'primary' : 'secondary'}
        aria-expanded={configOpen}
        onClick={() => setConfigOpen((open) => !open)}
      >
        {configOpen ? '收起时间约定与时点管理' : '时间约定与时点管理'}
      </Button>
    </div>
  );

  return (
    <div data-testid="graph-timeline" className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto rounded-card bg-surface p-4 shadow-card">
      {headerControls}

      {configOpen ? (
        <div className="rounded-control border border-line bg-inset/40 p-3">
          <TimeModelPanel projectId={projectId} onSaved={() => setReloadToken((token) => token + 1)} />
        </div>
      ) : null}

      {detail ? (
        <p role="alert" className="rounded-card border border-red/25 bg-red-tint p-4 text-ui text-red">时间线读不到：{detail}</p>
      ) : !timeline ? (
        <div role="status" aria-label="正在读取时间线" className="flex gap-3 overflow-hidden py-2">
          <span className="sr-only">正在读取时间线…</span>
          {[0, 1, 2].map((i) => (
            <div key={i} aria-hidden className="w-60 shrink-0 animate-pulse rounded-card border border-line-soft bg-page p-3">
              <div className="h-4 w-2/3 rounded-chip bg-inset" />
              <div className="mt-2 h-3 w-1/3 rounded-chip bg-inset" />
              <div className="mt-3 h-8 w-full rounded-control bg-inset" />
            </div>
          ))}
        </div>
      ) : timeline.positions.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-card border border-line-soft bg-inset/40 px-6 py-10 text-center text-ui text-ink-2">
          <span className="grid size-10 place-items-center rounded-full bg-surface text-ink-3">
            <Clock className="size-5" aria-hidden />
          </span>
          <p className="font-medium text-ink">还没有故事时点</p>
          <p className="max-w-[360px] text-meta text-ink-3">在上方设置故事历法，或请助手标出事件发生的时间，就能在这里按先后顺序查看。</p>
        </div>
      ) : (
        <>
          <ol aria-label="故事时间线" className="flex min-w-0 gap-4 overflow-x-auto pb-3 pt-2">
            {timeline.positions.map((position, index) => {
              const hasOccurred = position.occurred.length > 0;
              return (
                <li key={position.id} data-testid="timeline-position" className="relative flex w-60 shrink-0 flex-col gap-3">
                  {/* Continuous horizontal axis rail linking sequential story positions */}
                  <div aria-hidden className="relative flex h-5 items-center">
                    <span
                      className={cn(
                        'absolute left-0 right-[-16px] top-1/2 h-px -translate-y-1/2 bg-line-strong',
                        index === timeline.positions.length - 1 && 'right-1/2',
                      )}
                    />
                    <span
                      className={cn(
                        'relative z-10 size-3 rounded-full',
                        hasOccurred
                          ? 'bg-accent ring-4 ring-accent-tint'
                          : 'border-2 border-line-strong bg-surface',
                      )}
                    />
                    <span className="relative z-10 ml-2 rounded-chip bg-page px-1 font-mono text-meta text-ink-3 numeric">
                      #{index + 1}
                    </span>
                  </div>

                  <div className="flex flex-1 flex-col gap-2 rounded-card border border-line-soft bg-page p-3 transition-colors hover:border-line">
                    <div className="min-w-0">
                      <p className="break-words text-ui font-semibold text-ink">{position.label}</p>
                      {position.calendar_label ? (
                        <p className="mt-1 font-mono text-meta text-ink-3">{position.calendar_label}</p>
                      ) : null}
                    </div>
                    {position.occurred.length > 0 ? (
                      <div>
                        <p className="text-meta font-medium text-green">已发生（<span className="numeric">{position.occurred.length}</span>）</p>
                        <ul className="mt-1 space-y-1">
                          {position.occurred.map((event) => (
                            <li key={event.id} data-testid="timeline-event" className="break-words rounded-control border border-green/20 bg-green-tint/50 px-2 py-1 text-ui text-ink">
                              {event.title}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                    {position.planned.length > 0 ? (
                      <div>
                        <p className="text-meta font-medium text-ink-3">计划中（<span className="numeric">{position.planned.length}</span>）</p>
                        <ul className="mt-1 space-y-1">
                          {position.planned.map((event) => (
                            <li key={event.id} data-testid="timeline-event" className="break-words rounded-control border border-dashed border-line-strong bg-surface px-2 py-1 text-ui text-ink-2">
                              {event.title}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ol>
          {timeline.unplaced_events.length > 0 ? (
            <section aria-label="还没归位的事件" className="rounded-card border border-line-soft bg-inset/50 p-3">
              <p className="text-meta font-medium text-ink-2">还没归位的事件（<span className="font-mono numeric">{timeline.unplaced_events.length}</span>）</p>
              <ul className="mt-2 flex flex-wrap gap-1">
                {timeline.unplaced_events.map((event) => (
                  <li key={event.id} className="rounded-chip border border-line bg-surface px-2 py-1 text-ui text-ink-2">{event.title}</li>
                ))}
              </ul>
            </section>
          ) : null}
        </>
      )}
    </div>
  );
}
