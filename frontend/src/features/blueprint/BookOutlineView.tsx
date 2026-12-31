import { authorErrorDetail, beatKindLabel } from '../../lib/authorLabels';
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { Button } from '../../components/ui/Button';
import { fetchBlueprintOutline } from './services';
import type { BlueprintAlignment, BlueprintOutlineChapter } from './types';

import { OutlineDraft, type OutlineDraftProps, type OutlineViewMode } from './OutlineDraft';
import { OutlineDirectoryCheck } from './OutlineDirectoryCheck';
import { fetchThreads } from '../../services/story';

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

// The free outline edits the book draft. The chapter index below reads adopted
// chapter plans and never promotes the author's notes to a chapter by itself.
export function BookOutlineView({
  projectId, onOpenChapter, proposalAction, ...draft
}: {
  projectId: string;
  proposalAction?: ReactNode;
  onOpenChapter: (scopeKey: string, tab?: 'plan' | 'sandbox' | 'workflow') => void;
} & Partial<OutlineDraftProps>) {
  const [items, setItems] = useState<BlueprintOutlineChapter[]>([]);
  const [status, setStatus] = useState<'loading' | 'ready' | 'empty' | 'failed' | 'unauthorized'>('loading');
  const [detail, setDetail] = useState('');
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);
  const [chaptersOpen, setChaptersOpen] = useState(false);
  const [organizing, setOrganizing] = useState(false);
  const [viewMode, setViewMode] = useState<OutlineViewMode>('list');

  const loadToken = useRef(0);
  useEffect(() => {
    let active = true;
    loadToken.current++;
    setLoadingMore(false);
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
          ? authorErrorDetail(result.detail)
          : '未知读取结果。');
    });
    return () => { active = false; };
  }, [projectId, reloadToken]);

  const summary = useMemo(() => {
    let adoptedCount = 0;
    for (const chapter of items) {
      if (chapter.alignment === 'adopted') adoptedCount += 1;
    }
    return { adoptedCount, total: items.length };
  }, [items]);

  const loadMore = async () => {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    const token = ++loadToken.current;
    const result = await fetchBlueprintOutline(projectId, { limit: 20, cursor: nextCursor });
    if (token !== loadToken.current) return;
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
        ? authorErrorDetail(result.detail)
        : '读取更多章节失败。');
  };

  const showChapters = !draft.onChange || chaptersOpen || viewMode === 'threads';
  return (
    <div className="flex min-w-0 flex-col gap-4" data-testid="book-outline-view">
      {!draft.ideas && <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1 rounded-control bg-inset p-1" role="group" aria-label="大纲视图模式">
          {([['list', '文档'], ['board', '故事板'], ['threads', '故事线']] as const).map(([mode, label]) => (
            <button key={mode} type="button" aria-pressed={viewMode === mode} onClick={() => setViewMode(mode)}
              className={'min-h-8 rounded-control px-3 text-ui font-medium focus-visible:ring-2 focus-visible:ring-accent ' +
                (viewMode === mode ? 'bg-surface text-accent-ink shadow-btn' : 'text-ink-2 hover:bg-hover')}>
              {label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {draft.onChange && viewMode === 'list' && (
            <Button variant="quiet" size="sm" aria-expanded={organizing} onClick={() => setOrganizing(open => !open)}>
              {organizing ? '收起整理' : '整理段落'}
            </Button>
          )}
          {proposalAction}
        </div>
      </div>}
      {!draft.ideas && draft.value && draft.onPrepareChapter &&
        <OutlineDirectoryCheck key={projectId} projectId={projectId} value={draft.value} disabled={draft.disabled}
          onPrepareChapter={draft.onPrepareChapter} onOpenChapter={onOpenChapter} />}
      {draft.onChange && draft.value !== undefined &&
        <OutlineDraft projectId={projectId} {...draft} value={draft.value} onChange={draft.onChange} organizing={organizing} mode={viewMode} onMode={setViewMode} />}
      {!draft.ideas && status === 'ready' && (
        <header className="flex flex-wrap items-center gap-2 border-t border-line-soft pt-4">
          {draft.onChange && viewMode !== 'threads'
            ? <Button size="sm" variant="quiet" aria-expanded={chaptersOpen}
              onClick={() => setChaptersOpen(value => !value)}>{chaptersOpen ? '收起章纲' : '通读已建章节'}</Button>
            : <h4 className="text-ui font-semibold text-ink">已建章节</h4>}
          {showChapters && <>
          <span data-testid="book-outline-summary" className="text-meta text-ink-3">
            已采用 {summary.adoptedCount} / {summary.total} 章{nextCursor ? '（已加载）' : ''}
          </span>
          <Button className="ml-auto" size="sm" variant="quiet" onClick={() => setReloadToken(v => v + 1)}>刷新章纲</Button></>}
        </header>
      )}
      {!draft.ideas && viewMode === 'threads' && status === 'ready' && (
        <ChapterThreads key={projectId} projectId={projectId} chapters={items} onOpen={onOpenChapter} />
      )}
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
      {status === 'empty' && !draft.onChange ? (
        <p className="text-ui text-ink-3">还没有章节，随时可以从一段构思开始。</p>
      ) : null}

      {showChapters && !draft.ideas && status === 'ready' && viewMode !== 'threads' ? (
        <ol
          aria-label="全书大纲章节"
          data-view-mode={viewMode}
          className={
            viewMode === 'board'
              ? 'grid min-w-0 grid-cols-1 gap-3 @2xl:grid-cols-2'
              : 'flex min-w-0 flex-col gap-3'
          }
        >
          {items.map((chapter, index) => {
            const order = index + 1;
            return (
              <li
                key={chapter.chapter_id}
                className="flex min-w-0 flex-col border-b border-line-soft px-1 py-3 [overflow-wrap:anywhere]"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    aria-label={`第 ${order} 项`}
                    className="shrink-0 rounded-chip bg-surface px-2 py-0.5 font-mono text-meta text-ink-3 numeric"
                  >
                    {String(order).padStart(2, '0')}
                  </span>
                  <button
                    type="button"
                    className="min-w-0 flex-1 truncate text-left text-ui font-semibold text-ink hover:text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    onClick={() => onOpenChapter(chapter.scope_key)}
                  >
                    {chapter.title || '未命名章节'}
                  </button>
                  <span className={`shrink-0 rounded-chip bg-surface px-2 py-0.5 text-meta ${alignmentClass(chapter.alignment)}`}>
                    {ALIGNMENT_WORDS[chapter.alignment]}
                  </span>
                </div>

                {chapter.alignment === 'adopted' ? (
                  <div className="mt-2 flex flex-1 flex-col gap-2">
                    {chapter.direction && <p className="whitespace-pre-wrap break-words text-body leading-7 text-ink">{chapter.direction}</p>}
                    {chapter.goals?.map(goal => <p className="break-words text-ui text-ink-2" key={goal.id}>{goal.text}</p>)}
                    {chapter.purpose ? (
                      <p className="text-ui text-ink-2">本章目的：{chapter.purpose}</p>
                    ) : null}
                    {chapter.outline.length > 0 ? (
                      <>
                        <ol className="list-decimal space-y-1 pl-5 text-ui text-ink">
                          {chapter.outline.map((beat) => <li key={beat.id}>{beat.text}</li>)}
                        </ol>
                        {chapter.scene_beats?.length ? (
                          <div className="flex flex-wrap items-center gap-1 pt-1">
                            <span className="text-meta text-ink-3">
                              另有 {chapter.scene_beats.length} 场戏
                            </span>
                            {chapter.scene_beats.map((b) => (
                              <span
                                key={b.id}
                                className="rounded-chip bg-surface px-2 py-0.5 text-meta text-ink-2"
                              >
                                {b.title || beatKindLabel(b.beat_kind)}
                                {b.hook_label?.trim() ? ` · ${b.hook_label.trim()}` : ''}
                              </span>
                            ))}
                          </div>
                        ) : null}
                      </>
                    ) : chapter.scene_beats?.length ? (
                      <div className="flex flex-col gap-1">
                        <p className="text-meta text-ink-3">共 {chapter.scene_beats.length} 场戏</p>
                        <ol className="list-decimal space-y-1 pl-5 text-ui text-ink">
                          {chapter.scene_beats.map((beat) => (
                            <li key={beat.id}>
                              <span>
                                {beat.title || beatKindLabel(beat.beat_kind)}
                                {beat.subtext ? ` — ${beat.subtext}` : ''}
                              </span>
                              {beat.action && <p>{beat.action}</p>}
                              {beat.outcome && <p>{beat.outcome}</p>}
                              {beat.hook_label?.trim() ? (
                                <span className="ml-2 inline-block rounded-chip bg-surface px-2 py-0.5 text-meta text-ink-2">
                                  {beat.hook_label.trim()}
                                </span>
                              ) : null}
                            </li>
                          ))}
                        </ol>
                      </div>
                    ) : chapter.summary && !chapter.direction ? (
                      <p className="whitespace-pre-wrap break-words text-ui text-ink-2">{chapter.summary}</p>
                    ) : !chapter.direction && !chapter.purpose && !chapter.goals?.length && (
                      <p className="text-ui text-ink-3">可以留一句接下来想写的事。</p>
                    )}
                  </div>
                ) : (
                  <p className="mt-2 flex-1 text-ui text-ink-3">
                    {chapter.alignment === 'external-change'
                      ? '本章蓝图与采用版本不一致，请打开本章蓝图重新比较后采用。'
                      : chapter.alignment === 'legacy'
                        ? '本章蓝图有内容但尚未采用；采用后才会进入全书大纲。'
                        : '还没定下章纲。'}
                  </p>
                )}

                <div className="mt-3 flex flex-wrap items-center justify-end gap-2 border-t border-line-soft pt-2">
                  <Button size="xs" variant="secondary" onClick={() => onOpenChapter(chapter.scope_key)}>
                    打开本章蓝图
                  </Button>
                </div>
              </li>
            );
          })}
        </ol>
      ) : null}

      {showChapters && !draft.ideas && nextCursor ? (
        <Button size="sm" variant="quiet" disabled={loadingMore} onClick={() => void loadMore()}>
          {loadingMore ? '正在读取…' : '加载更多章节'}
        </Button>
      ) : null}
      {detail && status === 'ready' ? <p role="status" className="text-ui text-orange">{detail}</p> : null}
    </div>
  );
}

function ChapterThreads({ projectId, chapters, onOpen }: {
  projectId: string;
  chapters: BlueprintOutlineChapter[];
  onOpen: (scope: string) => void;
}) {
  const [names, setNames] = useState(new Map<string, string>());
  const [message, setMessage] = useState('');
  const ids = [...new Set(chapters.filter(c => c.alignment === 'adopted').flatMap(c => c.thread_ids ?? []))];
  const needed = ids.length > 0;
  useEffect(() => {
    if (!needed) return;
    let active = true;
    const load = async () => {
      setMessage('');
      const next = new Map<string, string>();
      for (let offset = 0; active; offset += 50) {
        const page = await fetchThreads(projectId, { limit: 50, offset });
        if (!active) return;
        if (page.kind !== 'ok') { setMessage('故事线名称暂时无法读取，仍可按章节查看。'); break; }
        const size = next.size;
        for (const thread of page.threads) next.set(thread.id, thread.title);
        if (!page.hasMore || next.size === size) break;
      }
      if (active) setNames(next);
    };
    void load();
    return () => { active = false; };
  }, [needed, projectId]);
  if (!needed) return <p className="text-meta text-ink-3">章纲关联故事线并采用后，会显示在这里。</p>;
  return (
    <section className="grid min-w-0 gap-4 border-t border-line-soft pt-4">

      {message && <p role="status" className="text-meta text-orange">{message}</p>}
      {ids.map((id, index) => (
        <div key={id}>
          <h5 className="text-ui font-semibold text-accent-ink">{names.get(id) || '故事线 ' + (index + 1)}</h5>
          {chapters.filter(c => c.alignment === 'adopted' && c.thread_ids?.includes(id)).map(c =>
            <button type="button" key={c.chapter_id} onClick={() => onOpen(c.scope_key)}
              className="block w-full border-l-2 border-line py-1 pl-3 text-left text-ui leading-6 text-ink [overflow-wrap:anywhere] hover:border-accent">
              <span className="mr-2 text-ink-3">{c.title}</span>{c.direction || c.purpose || c.outline[0]?.text || c.scene_beats?.[0]?.title || c.summary}
            </button>)}
        </div>
      ))}
    </section>
  );
}
