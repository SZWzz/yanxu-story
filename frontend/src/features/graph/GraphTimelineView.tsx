import { useEffect, useState } from 'react';

import { fetchStoryTimeline, type StoryTimeline } from '../../services/story';

/**
 * 时间线读法（2026-11-24 创作者缺失功能 4）。
 *
 * `story_positions` 与 `story_events` 的数据早就在，但此前没有视图 ——
 * 多线叙事靠它查矛盾。
 *
 * **只读**：拖拽改 `ordinal` 是写操作，会与既有 CAS 冲突，不在这个视图里做。
 */
export function GraphTimelineView({ projectId }: { projectId: string }) {
  const [timeline, setTimeline] = useState<StoryTimeline | null>(null);
  const [detail, setDetail] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void fetchStoryTimeline(projectId).then((result) => {
      if (cancelled) return;
      if (result.kind === 'ok') setTimeline(result.timeline);
      else setDetail(result.kind === 'failed' ? result.detail : '需要登录。');
    });
    return () => { cancelled = true; };
  }, [projectId]);

  if (detail) {
    return <p role="alert" className="rounded-card bg-surface p-4 text-ui text-red">时间线读不到：{detail}</p>;
  }
  if (!timeline) {
    return <p role="status" className="rounded-card bg-surface p-4 text-ui text-ink-3">正在读取时间线…</p>;
  }
  if (timeline.positions.length === 0) {
    return (
      <div className="rounded-card bg-surface p-4 text-ui text-ink-2">
        <p className="font-medium text-ink">还没有故事时点</p>
        <p className="mt-1 text-ink-3">在故事资料里登记「故事位置」之后，这里会按发生顺序排出来。</p>
      </div>
    );
  }

  return (
    <div data-testid="graph-timeline" className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto rounded-card bg-surface p-4 shadow-card">
      <p className="font-mono numeric text-meta text-ink-3">
        {timeline.total_positions} 个时点 · {timeline.total_events} 个事件 · 按故事发生顺序
      </p>
      <ol aria-label="故事时间线" className="flex min-w-0 gap-3 overflow-x-auto pb-2">
        {timeline.positions.map((position) => (
          <li key={position.id} data-testid="timeline-position" className="flex w-56 shrink-0 flex-col gap-2 rounded-chip border border-line-soft p-2">
            <div className="min-w-0">
              <p className="break-words font-medium text-ink">{position.label}</p>
              {position.calendar_label ? (
                <p className="text-meta text-ink-3">{position.calendar_label}</p>
              ) : null}
            </div>
            {position.occurred.length > 0 ? (
              <div>
                <p className="text-meta text-ink-3">已发生</p>
                <ul className="mt-1 space-y-1">
                  {position.occurred.map((event) => (
                    <li key={event.id} data-testid="timeline-event" className="break-words rounded-chip bg-inset px-2 py-1 text-ui text-ink">
                      {event.title}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {position.planned.length > 0 ? (
              <div>
                <p className="text-meta text-ink-3">计划中</p>
                <ul className="mt-1 space-y-1">
                  {position.planned.map((event) => (
                    <li key={event.id} data-testid="timeline-event" className="break-words rounded-chip border border-dashed border-line px-2 py-1 text-ui text-ink-2">
                      {event.title}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </li>
        ))}
      </ol>
      {timeline.unplaced_events.length > 0 ? (
        <section aria-label="还没归位的事件" className="border-t border-line-soft pt-2">
          <p className="text-meta text-ink-3">还没归位的事件（<span className="font-mono numeric">{timeline.unplaced_events.length}</span>）</p>
          <ul className="mt-1 flex flex-wrap gap-1">
            {timeline.unplaced_events.map((event) => (
              <li key={event.id} className="rounded-chip bg-inset px-2 py-1 text-ui text-ink-2">{event.title}</li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
