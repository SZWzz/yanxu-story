import { useEffect, useId, useRef, useState } from 'react';
import { Modal } from '@heroui/react';
import { Search } from 'iconoir-react';
import { Button } from '../components/ui/Button';
import { fetchChapters } from '../services/story';
import { fetchMaterialLibrary } from '../services/storyMaterials';
import { searchNotes } from '../services/documents';
import { flattenTree } from '../domain/tree';
import { plainSearchSnippet } from '../domain/searchSnippet';
import { useTreeStore } from '../state/tree';
import { cn } from '../lib/utils';

export type QuickOpenTarget =
  | { kind: 'chapter' | 'document'; id: string; path: string; label: string; type: string; detail: string }
  | { kind: 'material'; id: string; label: string; type: string; detail: string };
type SearchState = { key: string; rows: QuickOpenTarget[]; warnings: string[]; more: boolean };

async function bounded<T>(promise: Promise<T>): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try { return await Promise.race([promise, new Promise<never>((_, reject) => { timer = setTimeout(() => reject(new Error('search-timeout')), 8000); })]); }
  finally { if (timer) clearTimeout(timer); }
}

export function QuickOpenDialog({ projectId, projectName, onClose, onChoose }: {
  projectId: string;
  projectName: string;
  onClose: () => void;
  onChoose: (target: QuickOpenTarget) => void;
}) {
  const [query, setQuery] = useState('');
  const [composing, setComposing] = useState(false);
  const [retry, setRetry] = useState(0);
  const [active, setActive] = useState(0);
  const [state, setState] = useState<SearchState | null>(null);
  const id = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const needle = query.trim().slice(0, 200);
  const key = `${projectId}\u0000${needle}\u0000${retry}`;
  const ready = state?.key === key && !composing;
  const rows = ready ? state.rows : [];

  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    setActive(0);
    if (composing) return () => { live = false; controller.abort(); };
    const timer = setTimeout(() => {
      void Promise.allSettled([
        bounded(fetchChapters(projectId)),
        bounded(fetchMaterialLibrary(projectId, { q: needle, status: 'unarchived', sort: 'updated', limit: 12 })),
        needle.length >= 2 ? bounded(searchNotes(projectId, needle, controller.signal)) : Promise.resolve(null),
      ]).then(([chaptersResult, materialsResult, documentsResult]) => {
        if (!live) return;
        const next: QuickOpenTarget[] = [];
        const warnings: string[] = [];
        let more = false;
        const chapters = chaptersResult.status === 'fulfilled' ? chaptersResult.value : null;
        const materials = materialsResult.status === 'fulfilled' ? materialsResult.value : null;
        const documents = documentsResult.status === 'fulfilled' ? documentsResult.value : null;
        if (chapters?.kind === 'ok') {
          const matched = chapters.chapters.filter(chapter => chapter.project_id === projectId && chapter.note_path && `${chapter.title}\n${chapter.note_path}`.toLocaleLowerCase().includes(needle.toLocaleLowerCase()));
          more ||= matched.length > 12;
          next.push(...matched.slice(0, 12).map(chapter => ({ kind: 'chapter' as const, id: chapter.id, path: chapter.note_path, label: chapter.title, type: '章节', detail: chapter.note_path })));
        } else warnings.push('章节检索暂不可用');
        if (materials?.kind === 'ok') {
          more ||= materials.page.has_more;
          next.push(...materials.page.items.map(item => ({ kind: 'material' as const, id: item.id, label: item.name, type: item.type_label, detail: item.summary })));
        } else warnings.push('资料检索暂不可用');
        const treeState = useTreeStore.getState();
        if (treeState.projectId === projectId && treeState.tree) {
          const seenPaths = new Set(next.filter(row => row.kind !== 'material').map(row => row.path));
          const needleLower = needle.toLocaleLowerCase();
          const matchedDocs = flattenTree(treeState.tree.root)
            .filter(entry => entry.kind === 'document' && entry.documentId && !seenPaths.has(entry.path))
            .filter(entry => !needleLower || `${entry.name}\n${entry.path}`.toLocaleLowerCase().includes(needleLower));
          more ||= matchedDocs.length > 12;
          for (const doc of matchedDocs.slice(0, 12)) {
            next.push({
              kind: 'document',
              id: doc.path,
              path: doc.path,
              label: doc.name.replace(/\.md$/i, ''),
              type: '文稿',
              detail: doc.path,
            });
          }
        }
        if (documents?.kind === 'ok') {
          more ||= documents.hasMore;
          const chapterTitles = new Map(chapters?.kind === 'ok' ? chapters.chapters.filter(chapter => chapter.project_id === projectId).map(chapter => [chapter.note_path, chapter.title]) : []);
          const seen = new Set(next.filter(row => row.kind !== 'material').map(row => row.path));
          for (const hit of documents.hits) {
            if (seen.has(hit.path)) continue;
            seen.add(hit.path);
            const firstMatch = hit.matches[0];
            const detail = firstMatch
              ? plainSearchSnippet(firstMatch.context, firstMatch.plain_snippet, firstMatch.highlights).slice(0, 180)
              : hit.path;
            next.push({ kind: 'document', id: hit.path, path: hit.path, label: chapterTitles.get(hit.path) || hit.name.replace(/\.md$/i, ''), type: chapterTitles.has(hit.path) ? '章节正文' : '文稿', detail: detail || hit.path });
          }
        } else if (needle.length >= 2) warnings.push('文稿检索暂不可用');
        setState({ key, rows: next, warnings, more });
      });
    }, needle ? 180 : 0);
    return () => { live = false; clearTimeout(timer); controller.abort(); };
  }, [key, projectId, needle, composing]);

  useEffect(() => {
    document.getElementById(`${id}-result-${active}`)?.scrollIntoView?.({ block: 'nearest' });
  }, [active, state, id]);

  return <Modal.Backdrop isOpen isDismissable onOpenChange={open => { if (!open) onClose(); }} className="fixed inset-0 z-50 bg-scrim p-4">
    <Modal.Container placement="top" scroll="inside" size="lg" className="max-h-[85dvh] w-full max-w-xl">
      <Modal.Dialog aria-label="搜索与跳转" className="flex max-h-[85dvh] w-full flex-col overflow-hidden rounded-window bg-surface text-ink shadow-overlay">
        <Modal.Header className="shrink-0 border-b border-line px-4 py-3">
          <div className="flex w-full min-w-0 items-center gap-2">
            <Search className="size-4 shrink-0 text-ink-2" aria-hidden />
            <h2 className="min-w-0 flex-1 truncate text-title font-semibold">搜索与跳转</h2>
            <Button size="sm" variant="quiet" className="min-h-11 sm:min-h-8" onClick={onClose}>关闭</Button>
          </div>
          <p className="mt-1 truncate text-ui text-ink-2">仅当前项目：{projectName}</p>
          <input ref={inputRef} autoFocus role="combobox" aria-label="搜索当前项目" aria-autocomplete="list" aria-expanded={rows.length > 0} aria-controls={`${id}-results`} aria-activedescendant={rows[active] ? `${id}-result-${active}` : undefined} placeholder="章节、人物、资料或正文关键词" maxLength={200} value={query} onChange={event => setQuery(event.target.value)} onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)} onKeyDown={event => {
            if (event.nativeEvent.isComposing || composing) return;
            if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && rows.length) {
              event.preventDefault();
              setActive(current => (current + (event.key === 'ArrowDown' ? 1 : rows.length - 1)) % rows.length);
            } else if ((event.key === 'Home' || event.key === 'End') && rows.length && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
              event.preventDefault();
              setActive(event.key === 'Home' ? 0 : rows.length - 1);
            } else if (event.key === 'Enter' && rows[active]) {
              event.preventDefault();
              onChoose(rows[active]);
            }
          }} className="mt-3 h-11 w-full rounded-control border border-line bg-field px-3 text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:ring-2 focus-visible:ring-accent" />
        </Modal.Header>
        <Modal.Body className="min-h-0 overflow-y-auto p-2">
          {!ready ? <p role="status" className="p-3 text-ui text-ink-2">{composing ? '输入完成后搜索…' : '正在搜索…'}</p> : null}
          {ready && state.warnings.length ? <div role="status" className="flex flex-wrap items-center gap-2 px-3 py-2 text-ui text-ink-2"><span>{state.warnings.join('；')}。</span><Button size="xs" variant="quiet" onClick={() => setRetry(value => value + 1)}>重新搜索</Button></div> : null}
          {ready && !rows.length ? <p className="p-3 text-ui text-ink-2">{state.warnings.length ? '暂时无法获得完整结果，请重试。' : '没有找到匹配内容'}</p> : null}
          <ul id={`${id}-results`} role="listbox" aria-label="搜索结果" className="flex flex-col gap-1">
            {rows.map((row, index) => <li key={`${row.kind}:${row.id}`} id={`${id}-result-${index}`} role="option" aria-selected={index === active} onMouseDown={event => event.preventDefault()} onMouseEnter={() => setActive(index)} onClick={() => onChoose(row)} className={cn('min-w-0 cursor-pointer rounded-control px-3 py-3 text-ui', index === active ? 'bg-hover-2 text-ink' : 'text-ink-2 hover:bg-hover')}>
              <div className="flex min-w-0 items-center gap-2"><span className="min-w-0 flex-1 truncate font-medium">{row.label}</span><span className="shrink-0 text-meta text-ink-3">{row.type}</span></div>
              <p className="mt-1 truncate text-ui text-ink-2">{row.detail}</p>
            </li>)}
          </ul>
          {ready && state.more ? <p className="px-3 py-2 text-ui text-ink-2">当前显示部分结果，可增加关键词缩小范围。</p> : null}
        </Modal.Body>
        <Modal.Footer className="shrink-0 border-t border-line px-4 py-2 text-meta text-ink-3">↑ ↓ 选择 · Home / End 首尾 · Enter 打开 · Esc 关闭{needle.length < 2 ? ' · 两个字起检索正文' : ''}</Modal.Footer>
      </Modal.Dialog>
    </Modal.Container>
  </Modal.Backdrop>;
}
