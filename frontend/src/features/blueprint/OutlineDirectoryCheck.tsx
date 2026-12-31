import { useEffect, useMemo, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { outlineBlocks, outlinePassage, unmark, type OutlineBlock } from './outlineText';
import { fetchBlueprintChapters } from './services';
import type { BlueprintChapterSummary } from './types';

const titleOf = (block: OutlineBlock) => unmark(block.raw).split(/\r?\n/, 1)[0].trim();
const keyOf = (title: string) => title.normalize('NFKC').replace(/\s+/gu, ' ').trim();

function compare(blocks: OutlineBlock[], chapters: BlueprintChapterSummary[]) {
  const names = new Map<string, number>();
  const directory = new Map<string, number[]>();
  chapters.forEach((chapter, index) => {
    const key = keyOf(chapter.title);
    const positions = directory.get(key) ?? [];
    positions.push(index);
    directory.set(key, positions);
  });
  const planned = blocks.flatMap((block, index) => {
    if (block.kind !== 'chapter') return [];
    const title = titleOf(block);
    const key = keyOf(title);
    names.set(key, (names.get(key) ?? 0) + 1);
    return [{ title, index, key, volume: block.parent }];
  });
  const rows = planned.map(row => {
    const matches = directory.get(row.key) ?? [];
    const ambiguous = !row.key || names.get(row.key)! > 1 || matches.length > 1;
    return { ...row, ambiguous, position: ambiguous ? undefined : matches[0] };
  });
  // Missing and unplanned chapters shift absolute positions. Only compare the
  // relative order of unambiguous matches, in the server's manuscript order.
  const order = rows.flatMap(row => row.position === undefined ? [] : [row.position]).sort((a, b) => a - b);
  const ambiguous = rows.filter(row => row.ambiguous).length;
  const extra = chapters.filter(chapter => !names.has(keyOf(chapter.title)));
  return { rows, order, extra, ambiguous, missing: rows.length - order.length - ambiguous };
}

export function OutlineDirectoryCheck({ projectId, value, disabled, onOpenChapter, onPrepareChapter }: {
  projectId: string;
  value: string;
  disabled?: boolean;
  onOpenChapter: (scopeKey: string) => void;
  onPrepareChapter: (passage: string) => void;
}) {
  const blocks = useMemo(() => outlineBlocks(value), [value]);
  const [open, setOpen] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [chapters, setChapters] = useState<BlueprintChapterSummary[]>();
  const [error, setError] = useState('');
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const { signal } = controller;
    const load = async () => {
      const rows: BlueprintChapterSummary[] = [];
      const seen = new Set<string>();
      let cursor: string | null = null;
      do {
        const result = await fetchBlueprintChapters(projectId, { limit: 50, cursor }, signal);
        if (signal.aborted) return;
        if (result.kind === 'stale') return setError('目录已变化，请重新核对。');
        if (result.kind !== 'ok') throw new Error();
        rows.push(...result.value.items);
        cursor = result.value.next_cursor;
        if (result.value.has_more !== !!cursor || (cursor && seen.has(cursor))) throw new Error();
        if (cursor) seen.add(cursor);
      } while (cursor);
      setChapters(rows);
    };
    void load().catch(() => { if (!signal.aborted) setError('目录未读完整，暂时无法判断哪些章待建。'); });
    return () => controller.abort();
  }, [projectId, open, refresh]);

  if (!blocks.some(block => block.kind === 'chapter')) return null;
  const result = chapters && compare(blocks, chapters);
  let matched = 0;
  return <section aria-label="卷纲与目录" className="min-w-0 text-ui text-ink-2">
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="quiet" aria-expanded={open} onClick={() => {
        setChapters(undefined);
        setError('');
        setOpen(!open);
      }}>{open ? '收起卷纲核对' : '核对卷纲与目录'}</Button>
      {open && (result || error) && <Button size="xs" variant="quiet" onClick={() => {
        setChapters(undefined);
        setError('');
        setRefresh(n => n + 1);
      }}>重新核对</Button>}
    </div>
    {open && (result && chapters ? <>
      <p className="my-1 font-medium text-ink">已关联 {result.order.length} 章 · 待建 {result.missing} 章 · 需核对 {result.ambiguous} 章</p>
      <p className="text-meta text-ink-3">按唯一同名标题临时关联。建章前可修改标题并确认，文稿顺序保持不变。</p>
      <div className="mt-2 max-h-72 overflow-auto">
        {result.rows.map(({ index, title, volume, ambiguous, position }, i) => {
          const chapter = position === undefined ? null : chapters[position];
          const moved = position !== undefined && position !== result.order[matched++];
          return <div key={index}>
            {volume >= 0 && volume !== result.rows[i - 1]?.volume && <h4 className="mt-2 font-medium text-ink">{titleOf(blocks[volume])}</h4>}
            <div className="flex flex-wrap items-center gap-2 border-b border-line-soft py-1">
              <span className="min-w-0 flex-1 break-words">{title || '章名待补'}</span>
              {ambiguous ? <span className="text-meta text-orange">请核对章名是否重复或缺失</span>
                : chapter ? <>
                  <span className="text-meta">{moved && '顺序不同 · '}目录第 {position! + 1} 项</span>
                  <Button size="xs" variant="quiet" disabled={disabled} aria-label={'打开《' + title + '》的章纲'}
                    onClick={() => onOpenChapter(chapter.scope_key)}>打开章纲</Button>
                </> : <Button size="xs" variant="secondary" disabled={disabled} aria-label={'准备新建《' + title + '》'}
                  onClick={() => onPrepareChapter(outlinePassage(value, blocks, index))}>准备建章</Button>}
            </div>
          </div>;
        })}
        {result.extra.map(chapter => <button key={chapter.chapter_id} type="button" disabled={disabled}
          className="block min-h-8 text-left hover:underline" onClick={() => onOpenChapter(chapter.scope_key)}>
          仅在目录 · {chapter.title || chapter.note_path}
        </button>)}
      </div>
    </> : error ? <p role="alert">{error}</p> : <p role="status">正在核对完整目录…</p>)}
  </section>;
}
