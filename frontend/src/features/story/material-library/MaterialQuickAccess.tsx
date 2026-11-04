import { useEffect, useState } from 'react';
import { Button } from '../../../components/ui/Button';
import { fetchChapters, fetchStoryGraph } from '../../../services/story';
import type { RecentMaterial } from './materialRecents';

type ChapterRead = { identity: string } & (
  | { kind: 'loading' }
  | { kind: 'failed'; message: string }
  | { kind: 'ready'; title: string; items: { id: string; name: string }[]; limited: boolean }
);

export function MaterialQuickAccess({ projectId, recent, activePath, onOpen, onClear }: {
  projectId: string;
  recent: readonly RecentMaterial[];
  activePath: string | null;
  onOpen: (id: string) => void;
  onClear: () => void;
}) {
  const [view, setView] = useState<'recent' | 'chapter'>('recent');
  const [reload, setReload] = useState(0);
  const [chapter, setChapter] = useState<ChapterRead>({ identity: '', kind: 'loading' });
  const identity = JSON.stringify([projectId, activePath]);
  useEffect(() => {
    if (view !== 'chapter' || !activePath) return;
    let live = true;
    setChapter({ identity, kind: 'loading' });
    void (async () => {
      const directory = await fetchChapters(projectId);
      if (!live) return;
      if (directory.kind !== 'ok') throw new Error('章节目录读取失败，请重试。');
      const row = directory.chapters.find((item) => item.project_id === projectId && item.note_path === activePath);
      if (!row) throw new Error('当前文稿不是已登记章节，请打开章节正文后再查看。');
      const result = await fetchStoryGraph(projectId, {
        mode: 'focus', focusType: 'chapter', focusId: row.id, depth: 2, nodeLimit: 50, edgeLimit: 100,
      });
      if (!live) return;
      if (result.kind !== 'ok' || result.graph.project_id !== projectId) throw new Error('本章关联资料读取失败，请重试。');
      setChapter({
        identity, kind: 'ready', title: row.title || row.note_path,
        items: [...new Map(result.graph.nodes.filter((node) => node.type === 'entity').map((node) => [node.id, { id: node.id, name: node.label }])).values()],
        limited: result.graph.page?.truncated === true || result.graph.scope.limited,
      });
    })().catch((error: unknown) => {
      if (live) setChapter({ identity, kind: 'failed', message: error instanceof Error ? error.message : '本章资料读取失败，请重试。' });
    });
    return () => { live = false; };
  }, [projectId, activePath, identity, view, reload]);

  if (recent.length === 0 && !activePath) return null;
  const readingChapter = view === 'chapter' && Boolean(activePath);
  const loaded = chapter.identity === identity && chapter.kind === 'ready' ? chapter : null;
  return (
    <section aria-label="快速查阅" className="shrink-0 border-b border-line-soft pb-2">
      <div className="flex flex-wrap items-center gap-1 pb-1">
        <Button size="xs" variant="quiet" aria-pressed={!readingChapter} onClick={() => setView('recent')}>最近查看</Button>
        <Button size="xs" variant="quiet" aria-pressed={readingChapter} disabled={!activePath} title={activePath ?? '打开章节正文后可查看已关联资料'} onClick={() => setView('chapter')}>本章资料</Button>
        {readingChapter ? (
          <Button size="xs" variant="quiet" className="ml-auto" aria-label="刷新本章资料" onClick={() => setReload((value) => value + 1)}>刷新</Button>
        ) : recent.length ? (
          <Button size="xs" variant="quiet" className="ml-auto" aria-label="清空最近查看" onClick={onClear}>清空</Button>
        ) : null}
      </div>
      {!readingChapter ? (
        <>
          {recent.length === 0 ? <p className="px-1 text-meta text-ink-2">打开过的资料会出现在这里，本次打开期间保留。</p> : null}
          <ul className="flex max-h-24 flex-wrap gap-1 overflow-auto">
            {recent.map((row) => <li key={row.id} className="max-w-full"><Button size="xs" variant="quiet" className="max-w-full" aria-label={`最近查看 ${row.name}`} title={row.name} onClick={() => onOpen(row.id)}><span className="truncate">{row.name}</span></Button></li>)}
          </ul>
        </>
      ) : (
        <div className="px-1">
          {chapter.identity !== identity || chapter.kind === 'loading' ? <p role="status" className="text-meta text-ink-2">正在读取本章已登记关联…</p> : null}
          {chapter.identity === identity && chapter.kind === 'failed' ? <p role="status" className="text-meta text-ink-2">{chapter.message}</p> : null}
          {loaded ? <>
            <p className="mb-1 truncate text-meta text-ink-2" title={loaded.title}>{loaded.title} · 已登记关联</p>
            <ul className="flex max-h-32 flex-wrap gap-1 overflow-auto">
              {loaded.items.map((row) => <li key={row.id} className="max-w-full"><Button size="xs" variant="quiet" className="max-w-full" aria-label={`本章资料 ${row.name}`} title={row.name} onClick={() => onOpen(row.id)}><span className="truncate">{row.name}</span></Button></li>)}
            </ul>
            {loaded.items.length === 0 ? <p className="text-meta text-ink-2">{loaded.limited ? '已读取范围内没有关联资料。' : '尚未登记本章关联资料，可在故事线或蓝图中补充。'}</p> : null}
            {loaded.limited ? <p className="mt-1 text-meta text-ink-2">仅显示本次已读取的关联范围。</p> : null}
          </> : null}
        </div>
      )}
    </section>
  );
}
