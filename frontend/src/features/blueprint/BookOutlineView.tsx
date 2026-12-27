import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchBlueprintOutline } from './services';
import type { BlueprintAlignment, BlueprintOutlineChapter } from './types';

const ALIGNMENT_WORDS: Record<BlueprintAlignment, string> = {
  empty: '尚未规划',
  adopted: '已采用',
  'external-change': '需重新比较',
  legacy: '有内容，尚未采用',
};

function alignmentClass(alignment: BlueprintAlignment): string {
  if (alignment === 'adopted') return 'text-green';
  if (alignment === 'external-change') return 'text-orange';
  return 'text-ink-3';
}

/**
 * 全书大纲：按章节聚合现有章节蓝图的 purpose + outline 节拍。
 *
 * 只读投影，不新建大纲表；未采用的章节只显示状态，不把工作副本当成已定大纲。
 */
export function BookOutlineView({
  projectId,
  onOpenChapter,
}: {
  projectId: string;
  onOpenChapter: (scopeKey: string) => void;
}) {
  const [items, setItems] = useState<BlueprintOutlineChapter[]>([]);
  const [status, setStatus] = useState<'loading' | 'ready' | 'empty' | 'failed' | 'unauthorized'>('loading');
  const [detail, setDetail] = useState('');
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let active = true;
    setStatus('loading');
    setItems([]);
    setNextCursor(null);
    setDetail('');
    void fetchBlueprintOutline(projectId, { limit: 20 }).then((result) => {
      if (!active) return;
      if (result.kind === 'ok') {
        setItems(result.value.items);
        setNextCursor(result.value.next_cursor);
        setStatus(result.value.items.length ? 'ready' : 'empty');
        return;
      }
      if (result.kind === 'unauthorized') {
        setStatus('unauthorized');
        setDetail('需要登录才能读取全书大纲。');
        return;
      }
      setStatus('failed');
      setDetail(result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? result.detail
          : '未知读取结果。');
    });
    return () => { active = false; };
  }, [projectId, reloadToken]);

  const loadMore = async () => {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    const result = await fetchBlueprintOutline(projectId, { limit: 20, cursor: nextCursor });
    setLoadingMore(false);
    if (result.kind === 'ok') {
      setItems((current) => [...current, ...result.value.items]);
      setNextCursor(result.value.next_cursor);
      return;
    }
    if (result.kind === 'stale') {
      setReloadToken((value) => value + 1);
      return;
    }
    setDetail(result.kind === 'refused'
      ? result.message
      : result.kind === 'failed'
        ? result.detail
        : '读取更多章节失败。');
  };

  return (
    <div className="flex min-w-0 flex-col gap-4" data-testid="book-outline-view">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-title font-semibold text-ink">全书大纲</h3>
          <p className="mt-1 text-meta text-ink-3">
            按章节汇总已采用的章节蓝图；点击章节打开本章蓝图。未采用的章节不会进入大纲。
          </p>
        </div>
        <Button size="sm" variant="quiet" onClick={() => setReloadToken((value) => value + 1)}>
          刷新大纲
        </Button>
      </header>

      {status === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取全书大纲…</p> : null}
      {status === 'failed' ? (
        <div role="alert" className="rounded-control bg-inset p-2 text-ui text-red">
          <p>全书大纲读取失败：{detail}</p>
          <Button className="mt-2" size="sm" variant="quiet" onClick={() => setReloadToken((value) => value + 1)}>
            重新读取大纲
          </Button>
        </div>
      ) : null}
      {status === 'unauthorized' ? (
        <p role="alert" className="rounded-control bg-inset p-2 text-ui text-ink-2">{detail}</p>
      ) : null}
      {status === 'empty' ? (
        <p className="text-ui text-ink-3">还没有章节；先在左侧新建章节并采用本章蓝图。</p>
      ) : null}

      {status === 'ready' ? (
        <ol className="flex min-w-0 flex-col gap-3" aria-label="全书大纲章节">
          {items.map((chapter) => (
            <li key={chapter.chapter_id} className="min-w-0 rounded-card border border-line bg-field px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className="min-w-0 flex-1 text-left text-ui font-semibold text-ink hover:text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  onClick={() => onOpenChapter(chapter.scope_key)}
                >
                  {chapter.title || '未命名章节'}
                </button>
                <span className={`shrink-0 rounded-chip bg-surface px-2 py-0.5 text-meta ${alignmentClass(chapter.alignment)}`}>
                  {ALIGNMENT_WORDS[chapter.alignment]}
                </span>
                <Button size="xs" variant="quiet" onClick={() => onOpenChapter(chapter.scope_key)}>
                  打开本章蓝图
                </Button>
              </div>
              {chapter.alignment === 'adopted' ? (
                <>
                  {chapter.purpose ? (
                    <p className="mt-2 text-ui text-ink-2">本章目的：{chapter.purpose}</p>
                  ) : null}
                  {chapter.outline.length > 0 ? (
                    <>
                      <ol className="mt-2 list-decimal space-y-1 pl-5 text-ui text-ink">
                        {chapter.outline.map((beat) => <li key={beat.id}>{beat.text}</li>)}
                      </ol>
                      {chapter.scene_beats?.length ? (
                        <p className="mt-2 text-meta text-ink-3">
                          另含 {chapter.scene_beats.length} 个场景节拍：{chapter.scene_beats.map((b) => b.title || b.beat_kind).join('、')}
                        </p>
                      ) : null}
                    </>
                  ) : chapter.scene_beats?.length ? (
                    <div className="mt-2 space-y-1">
                      <p className="text-meta text-ink-3">共 {chapter.scene_beats.length} 个场景节拍（提纲未填，已展示节拍预览）：</p>
                      <ol className="list-decimal space-y-1 pl-5 text-ui text-ink">
                        {chapter.scene_beats.map((beat) => (
                          <li key={beat.id}>
                            {beat.title || beat.beat_kind}
                            {beat.subtext ? ` — ${beat.subtext}` : ''}
                          </li>
                        ))}
                      </ol>
                    </div>
                  ) : (
                    <p className="mt-2 text-ui text-ink-3">本章大纲未填写。</p>
                  )}
                </>
              ) : (
                <p className="mt-2 text-ui text-ink-3">
                  {chapter.alignment === 'external-change'
                    ? '本章蓝图与采用版本不一致，请打开本章蓝图重新比较后采用。'
                    : chapter.alignment === 'legacy'
                      ? '本章蓝图有内容但尚未采用；采用后才会进入全书大纲。'
                      : '本章尚未规划；打开本章蓝图填写并采用。'}
                </p>
              )}
            </li>
          ))}
        </ol>
      ) : null}

      {nextCursor ? (
        <Button size="sm" variant="quiet" disabled={loadingMore} onClick={() => void loadMore()}>
          {loadingMore ? '正在读取…' : '加载更多章节'}
        </Button>
      ) : null}
      {detail && status === 'ready' ? <p role="status" className="text-ui text-orange">{detail}</p> : null}
    </div>
  );
}
