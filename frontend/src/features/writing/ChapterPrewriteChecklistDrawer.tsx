import { useEffect, useState } from 'react';
import { NavArrowDown } from 'iconoir-react';

import { fetchChapterCognitionGaps } from '../blueprint/services';
import type { ChapterCognitionGapsResponse } from '../blueprint/types';
import { fetchThreadPayoffStatus } from '../../services/story';
import type { StoryThreadPayoffItem } from '../../services/storyTypes';

/**
 * Collapsible pre-write checklist rendered inside the DocumentDock chapter header
 * so authors can inspect overdue payoffs and onstage cognition gaps without
 * leaving their active manuscript tab.
 */
export function ChapterPrewriteChecklistDrawer({
  projectId,
  chapterId,
  inline = false,
  onOpenStoryTarget,
}: {
  projectId: string;
  chapterId: string;
  inline?: boolean;
  onOpenStoryTarget?: (target: 'threads' | 'entities') => void;
}) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [payoffs, setPayoffs] = useState<StoryThreadPayoffItem[]>([]);
  const [cognitionGaps, setCognitionGaps] = useState<ChapterCognitionGapsResponse | null>(null);

  useEffect(() => {
    setPayoffs([]);
    setCognitionGaps(null);
  }, [projectId, chapterId]);

  useEffect(() => {
    if (!open || !projectId || !chapterId) return;
    let cancelled = false;
    setLoading(true);
    void Promise.allSettled([
      fetchThreadPayoffStatus(projectId, chapterId),
      fetchChapterCognitionGaps(projectId, { chapterId }),
    ]).then(([payoffRes, gapRes]) => {
      if (cancelled) return;
      if (payoffRes.status === 'fulfilled' && payoffRes.value.kind === 'ok') {
        setPayoffs(
          payoffRes.value.status.items.filter(
            (item) => item.urgency_status === 'overdue' || item.urgency_status === 'approaching',
          ),
        );
      }
      if (gapRes.status === 'fulfilled' && gapRes.value.kind === 'ok') {
        setCognitionGaps(gapRes.value.value);
      }
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [open, projectId, chapterId]);

  return (
    <details
      className={
        inline
          ? 'group open:order-last open:mt-2 open:basis-full open:rounded-control open:border open:border-line-soft open:bg-inset open:px-3 open:py-2.5'
          : 'mt-2 rounded-control bg-inset px-2 py-2'
      }
      data-testid="chapter-prewrite-checklist"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary
        className={
          inline
            ? 'inline-flex min-h-6 pointer-coarse:min-h-11 cursor-pointer list-none items-center gap-1 rounded-control px-1.5 py-0.5 text-meta text-ink-2 transition-colors hover:bg-hover hover:text-ink [&::-webkit-details-marker]:hidden'
            : 'flex min-h-7 pointer-coarse:min-h-11 cursor-pointer items-center justify-between gap-2 text-meta text-ink-2 hover:text-ink'
        }
        aria-label={inline ? '本章写前速览（伏笔窗口 · 人物认知差）' : undefined}
        title={inline ? '伏笔窗口 · 人物认知差' : undefined}
      >
        {inline ? (
          <>
            <span>写前速览</span>
            <NavArrowDown className="size-3.5 shrink-0 text-ink-3 transition-transform group-open:rotate-180" aria-hidden />
          </>
        ) : (
          <>
            <span>本章写前速览（伏笔窗口 · 人物认知差）</span>
            <span className="text-ink-3">{open ? '收起' : '展开'}</span>
          </>
        )}
      </summary>
      {open ? (
        <div className="mt-2 grid gap-2 border-t border-line-soft pt-2 text-meta text-ink-2">
          {loading ? (
            <p className="text-ink-3">正在读取本章伏笔与认知差…</p>
          ) : (
            <>
              <div>
                <p className="font-medium text-ink">临期 / 超期伏笔（<span className="numeric">{payoffs.length}</span>）</p>
                {payoffs.length > 0 ? (
                  <ul className="mt-1 space-y-1">
                    {payoffs.slice(0, 5).map((item) => (
                      <li key={item.thread_id} className="flex flex-wrap items-center gap-1">
                        <span
                          className={
                            item.urgency_status === 'overdue'
                              ? 'shrink-0 rounded-chip bg-red-tint px-1 py-0.5 text-meta font-medium text-red'
                              : 'shrink-0 rounded-chip bg-orange-tint px-1 py-0.5 text-meta font-medium text-orange'
                          }
                        >
                          {item.urgency_status === 'overdue' ? '超期' : '临近'}
                        </span>
                        <span className="min-w-0 text-ink">{item.title}</span>
                        {item.payoff_max_chapter !== null ? (
                          <span className="text-ink-3 numeric">（最晚第 {item.payoff_max_chapter} 章）</span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-1 text-ink-3">本章窗口内暂无临期或超期伏笔。</p>
                )}
              </div>
              <div>
                <p className="font-medium text-ink">
                  同场人物认知差（<span className="numeric">{cognitionGaps?.gap_count ?? 0}</span>）
                </p>
                {cognitionGaps && cognitionGaps.items.length > 0 ? (
                  <ul className="mt-1 space-y-1 pl-4 list-disc">
                    {cognitionGaps.items.slice(0, 4).map((item) => (
                      <li key={item.record_id}>
                        「{item.record_label}」：{item.hints.map((hint) => `${hint.entity_name}(${hint.stance_label})`).join(' / ')}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-1 text-ink-3">当前章节出场角色尚无秘密不对称或认知冲突。</p>
                )}
              </div>
              {onOpenStoryTarget ? (
                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => onOpenStoryTarget('threads')}
                    className="rounded-control border border-line bg-surface px-2 py-1 text-meta text-ink-2 transition-colors hover:border-line-strong hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    前往伏笔与故事线
                  </button>
                  <button
                    type="button"
                    onClick={() => onOpenStoryTarget('entities')}
                    className="rounded-control border border-line bg-surface px-2 py-1 text-meta text-ink-2 transition-colors hover:border-line-strong hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  >
                    查看角色资料与资源
                  </button>
                </div>
              ) : null}
            </>
          )}
        </div>
      ) : null}
    </details>
  );
}
