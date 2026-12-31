import { useWritingPosition } from './useWritingPosition';
import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useCreativeHandoff, clearCreativeHandoff } from '../../state/creativeHandoff';
import { Button } from '../../components/ui/Button';
import { ExploreWriting } from './ExploreWriting';
import { IdeaStarter } from '../creation-guidance/IdeaStarter';
import {
  canMoveOutline, groupByThread, markOutline, mergeOutline, moveOutline, outlineBlocks,
  outlinePassage, splitOutline, unmark, type OutlineBlock, type OutlineKind,
} from './outlineText';

export type OutlineViewMode = 'list' | 'board' | 'threads';
export interface OutlineDraftProps {
  value: string;
  projectId?: string;
  inlineActions?: (selection?: string) => ReactNode;
  sessionId?: string | null;
  ideas?: boolean;
  onShowOriginal?: () => void;
  onUseIdea?: (text: string) => void;
  chapterName?: string;
  onChange: (text: string) => void;
  disabled?: boolean;
  onExplore?: (text: string) => void;
  currentDraft?: string;
  onPrepareChapter?: (passage: string) => void;
}
const kinds: Record<OutlineKind, string> = { volume: '卷', chapter: '章', scene: '场景', idea: '灵感', note: '片段' };
const marks = [['卷', '# '], ['章', '## '], ['场景', '### '], ['灵感', '> '], ['故事线标记', '#']] as const;

// Textarea selection offsets count CRLF as a single newline.
function sourceOffset(value: string, offset: number) {
  let pos = offset;
  for (let i = value.indexOf('\r\n'); i >= 0 && i < pos; i = value.indexOf('\r\n', i + 2)) pos++;
  return pos;
}

function selectedRange(value: string, area: HTMLTextAreaElement) {
  return { value, start: sourceOffset(value, area.selectionStart), end: sourceOffset(value, area.selectionEnd) };
}

export function OutlineDraft({
  value, onChange, disabled, onExplore, projectId, sessionId, inlineActions, ideas, onShowOriginal, onUseIdea, chapterName, currentDraft, onPrepareChapter, mode, onMode, organizing,
}: OutlineDraftProps & { organizing: boolean; mode: OutlineViewMode; onMode: (mode: OutlineViewMode) => void }) {
  const transfer = useCreativeHandoff(s => s.pending);
  const idea = transfer?.kind === 'idea' && transfer.projectId === projectId && transfer.sessionId === sessionId ? transfer : null;
  const incoming = idea?.locateOnly ? null : idea;
  const [note, setNote] = useState('');
  const [editingIdea, setEditingIdea] = useState<{ source: typeof incoming; text: string } | null>(null);
  const ideaText = incoming ? editingIdea?.source === incoming ? editingIdea.text : incoming.text : note;
  const eol = value.includes('\r\n') ? '\r\n' : '\n';
  const appended = value + (value ? eol + eol : '') + '> ' + ideaText.replace(/\r?\n/g, eol);
  const tooLong = Array.from(appended).length > 20000;
  const blocks = useMemo(() => outlineBlocks(value), [value]);
  const returnTo = idea?.locateOnly ? blocks.find(block => block.kind === 'idea' && unmark(block.raw) === idea.text) : null;
  const original = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (!ideas || !idea?.locateOnly || !original.current) return;
    original.current.focus();
    clearCreativeHandoff(idea);
  }, [ideas, idea, returnTo]);
  const [selection, setSelection] = useState<ReturnType<typeof selectedRange> | null>(null);
  const [undo, setUndo] = useState<{ before: string; after: string } | null>(null);
  const [focus, setFocus] = useState<{ start: number; end: number } | null>(null);
  const field = useWritingPosition(projectId, 'book', !disabled && mode === 'list' && !ideas);
  const opened = useRef(false);
  useLayoutEffect(() => {
    if (disabled || opened.current || !field.current || ideas || incoming || mode !== 'list') return;
    opened.current = true;
    if (!value) field.current.focus({ preventScroll: true });
  }, [disabled, ideas, mode, incoming, value, field]);
  const dragging = useRef<{ index: number; value: string } | null>(null);
  const range = selection?.value === value ? selection : null;
  const selected = range ? value.slice(range.start, range.end) : '';
  const split = organizing && range ? splitOutline(value, range.start, blocks) : value;
  const focusOriginal = (start: number, end = start) => {
    setFocus({ start, end });
    if (ideas) onShowOriginal?.();
    onMode('list');
  };
  useLayoutEffect(() => {
    if (ideas || mode !== 'list') {
      setSelection(null);
      return;
    }
    if (!focus || !field.current) return;
    const area = field.current;
    area.focus();
    const toField = (pos: number) => value.slice(0, pos).replace(/\r\n/g, '\n').length;
    area.setSelectionRange(toField(focus.start), toField(focus.end));
    setSelection(selectedRange(value, area));
    setFocus(null);
  }, [focus, mode, value, ideas, field]);
  const change = (next: string) => {
    if (disabled || value === next) return;
    setUndo({ before: value, after: next });
    onChange(next);
  };
  const insert = (mark: string) => {
    if (!field.current) return;
    const { start, end } = selectedRange(value, field.current);
    const next = markOutline(value, start, end, mark);
    change(next.text);
    focusOriginal(next.start, next.end);
  };
  const untagged = mode === 'threads' ? blocks.filter(b => !b.tags.length) : [];
  const threadRow = (row: OutlineBlock) => (
    <button type="button" key={row.start} onClick={() => focusOriginal(row.start, row.end)}
      className="w-full whitespace-pre-wrap border-l-2 border-line py-1 pl-3 text-left text-body leading-7 text-ink [overflow-wrap:anywhere] hover:border-accent">
      {row.raw}
    </button>
  );

  return (
    <section aria-label="自由构思" className="min-w-0">
      {(ideas || incoming) && <div className="grid gap-2 pb-4">
        <textarea aria-label="随手记" placeholder="记下一句对白、一个画面……" rows={3}
          className="w-full resize-y rounded-control border border-line bg-surface px-3 py-2 text-body leading-7 text-ink"
          value={ideaText} disabled={disabled} onChange={e => incoming
            ? setEditingIdea({source: incoming, text: e.currentTarget.value}) : setNote(e.currentTarget.value)} />
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" disabled={disabled || tooLong || !ideaText.trim()} onClick={() => {
            change(appended);
            if (incoming) { clearCreativeHandoff(incoming); setEditingIdea(null); }
            else setNote('');
          }}>记下灵感</Button>
          {incoming && <Button size="sm" variant="quiet" onClick={() => clearCreativeHandoff(incoming)}>取消</Button>}
          <span className="text-meta text-ink-3">{tooLong ? '加入后会超过 20,000 字，请缩短这次选段。' :
            incoming ? '来自对话，确认后追加到大纲草稿。' : '保存在全书大纲里，随时可回到原句。'}</span>
        </div>
        {ideas && blocks.filter(block => block.kind === 'idea').map(block => <div key={block.start}
          className="flex flex-wrap items-start gap-2 border-t border-line-soft pt-3">
          <button type="button" ref={block === returnTo ? original : undefined} className="min-w-0 flex-1 whitespace-pre-wrap text-left text-body leading-7 text-ink [overflow-wrap:anywhere]"
            title="回到原句" onClick={() => focusOriginal(block.start, block.end)}>{unmark(block.raw)}</button>
          {projectId && <IdeaStarter projectId={projectId} source={{ kind: 'idea', text: unmark(block.raw) }} disabled={disabled} />}
          {onUseIdea && chapterName && <Button size="sm" variant="quiet" disabled={disabled}
            onClick={() => onUseIdea(unmark(block.raw))}>带到《{chapterName}》</Button>}
        </div>)}
      </div>}
      {!ideas && mode === 'list' && <>
        {blocks.some(b => b.kind === 'volume' || b.kind === 'chapter' || b.kind === 'scene') &&
          <details className="mb-2 text-ui text-ink-2">
            <summary className="cursor-pointer py-1">大纲段落</summary>
            <div className="grid max-h-48 gap-1 overflow-y-auto">
              {blocks.filter(b => b.kind !== 'idea' && b.kind !== 'note').map(b =>
                <button key={b.start} type="button" className="truncate py-1 text-left hover:text-accent-ink"
                  style={{ paddingLeft: b.kind === 'scene' ? '2rem' : b.kind === 'chapter' ? '1rem' : '0' }}
                  onClick={() => focusOriginal(b.start, b.end)}>{unmark(b.raw).split('\n')[0]}</button>)}
            </div>
          </details>}
        {organizing && <div className="flex flex-wrap items-center gap-1 pb-2" role="group" aria-label="整理大纲">
          <span className="mr-1 text-meta text-ink-3">标记</span>
          {marks.map(([label, mark]) => (
            <Button key={label} size="sm" variant="quiet" disabled={disabled}
              onClick={() => insert(mark)}>{label}</Button>
          ))}
          <Button size="sm" variant="quiet" disabled={disabled || split === value}
            onClick={() => {
              if (!range) return;
              change(split);
              focusOriginal(range.start + split.length - value.length);
            }}>从这里拆开</Button>
        </div>}
        <textarea
          ref={field} aria-label="大纲原文" disabled={disabled} rows={11}
          className="block min-h-48 w-full min-w-0 resize-y rounded-control border border-line bg-surface px-4 py-3 text-body leading-8 text-ink outline-none placeholder:text-ink-3 focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
          value={value}
          placeholder="先记下最想写的那一幕"
          onSelect={e => setSelection(selectedRange(value, e.currentTarget))}
          onChange={e => {
            const typed = e.currentTarget.value;
            const next = value.includes('\r\n') ? typed.replace(/\n/g, '\r\n') : typed;
            setSelection(selectedRange(next, e.currentTarget));
            setUndo(null);
            onChange(next);
          }}
        />
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          <p className="text-meta text-ink-3">
            {selected.trim() ? '只使用选中的文字' : '空行分隔片段。选中文字可以建章或试写。'}
          </p>
          {onPrepareChapter && selected.trim() && <Button size="sm" variant="secondary" disabled={disabled}
            onClick={() => onPrepareChapter(selected)}>用选段建章</Button>}
        </div>
        {inlineActions?.(selected.trim() ? selected : undefined)}
        {!inlineActions && selected.trim() && onExplore && <>
          <ExploreWriting text={selected.trim() || value} onExplore={onExplore} currentDraft={currentDraft} disabled={disabled} />
          <p className="text-meta text-ink-3">{selected.trim() ? '选段' : '大纲原文'}会填入对话，由你确认后发送。</p>
        </>}
        {selected.trim() && !onExplore && <p className="text-meta text-ink-3">选择对话后，可以请助手试写这一段。</p>}
      </>}
      {!ideas && mode === 'board' && <>
        <p className="mb-2 text-meta text-ink-3">{blocks.length ? '拖动或用箭头调整同级顺序。卷、章会带上所属场景，正文顺序不变。' : '先在文档里写一段，空行或标题会分出新片段。'}</p>
        <ol aria-label="大纲片段" className="grid grid-cols-1 gap-3 @2xl:grid-cols-2">
          {blocks.map((block, i) => {
            const body = unmark(block.raw);
            const name = Array.from(body.split('\n')[0]).slice(0, 30).join('') || kinds[block.kind];
            const next = block.until;
            const up = block.previous;
            return (
              <li key={i} draggable={!disabled}
                className={'group flex min-w-0 flex-col gap-2 rounded-control border border-line p-3 ' +
                  (block.kind === 'volume' ? 'col-span-full bg-field' : block.kind === 'idea' ? 'bg-accent-tint' : 'bg-surface')}
                onDragStart={e => { dragging.current = { index: i, value }; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', block.raw); }}
                onDragEnd={() => { dragging.current = null; }}
                onDragOver={e => {
                  const drag = dragging.current;
                  if (drag?.value === value && canMoveOutline(blocks, drag.index, i)) e.preventDefault();
                }}
                onDrop={e => {
                  e.preventDefault();
                  const drag = dragging.current;
                  if (drag?.value === value) change(moveOutline(value, drag.index, i));
                  dragging.current = null;
                }}
              >
                <div className="flex flex-wrap items-center gap-1">
                  <span className="mr-auto text-meta text-ink-3">{kinds[block.kind]}</span>
                  <Button size="xs" variant="quiet" aria-label={'上移 ' + name} disabled={disabled || !canMoveOutline(blocks, i, up)} onClick={() => change(moveOutline(value, i, up))}>↑</Button>
                  <Button size="xs" variant="quiet" aria-label={'下移 ' + name} disabled={disabled || !canMoveOutline(blocks, i, next)} onClick={() => change(moveOutline(value, i, next))}>↓</Button>
                </div>
                <button type="button" className="flex-1 whitespace-pre-wrap text-left text-body leading-7 text-ink [overflow-wrap:anywhere] hover:text-accent-ink"
                  onClick={() => focusOriginal(block.start, block.end)}>{body || '编辑片段'}</button>
                <div className="flex flex-wrap items-center gap-1 text-ink-3 [@media(hover:hover)]:opacity-0 group-focus-within:opacity-100 group-hover:opacity-100">
                  {i > 0 && <Button size="xs" variant="quiet" disabled={disabled} onClick={() => change(mergeOutline(value, i))}>并入上段</Button>}
                  {onPrepareChapter && block.kind !== 'volume' && <Button size="xs" variant="quiet" disabled={disabled}
                    onClick={() => onPrepareChapter(outlinePassage(value, blocks, i))}>用这段建章</Button>}
                </div>
              </li>
            );
          })}
        </ol>
      </>}
      {!ideas && mode === 'threads' && <>
        <p className="text-meta text-ink-3">在片段后写上 #父女 或 #旧事，同一段可以属于多条线。点原句回到文档。</p>
        {Array.from(groupByThread(blocks), ([name, rows]) => (
          <section key={name} className="mt-4 grid min-w-0 gap-1">
            <h4 className="text-ui font-semibold text-accent-ink">{name}</h4>
            {rows.map(threadRow)}
          </section>
        ))}
        {untagged.length > 0 && <details className="mt-4">
          <summary className="cursor-pointer text-ui text-ink-2">未分线的片段（{untagged.length}）</summary>
          <div className="mt-2 grid gap-1">{untagged.map(threadRow)}</div>
        </details>}
      </>}
      {!ideas && mode !== 'list' && inlineActions?.()}
      {undo && undo.after === value && <Button size="sm" variant="quiet" disabled={disabled} onClick={() => {
        onChange(undo.before); setUndo(null); setSelection(null);
      }}>撤销上次整理</Button>}
      {value.length > 19_000 && <p role="status" className="text-ui text-orange">
        大纲已有 {Array.from(value).length} 字，每份蓝图的大纲可保存 20,000 字。
      </p>}
    </section>
  );
}
