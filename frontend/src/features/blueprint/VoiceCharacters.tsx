import { useEffect, useRef, useState } from 'react';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { Button } from '../../components/ui/Button';
import { fetchEntities, type StoryEntityRow } from '../../services/story';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { useStoryStore } from '../../state/story';

export type Character = { id: string; name: string };

export function isActiveCharacter(project: string, row: StoryEntityRow) {
  return row.project_id === project && row.kind === 'character' && row.status === 'active'
    && !!row.id && !!row.name;
}

/** A name from a previous query, project or canon version cannot select an actor. */
export function useCharacterRefresh(projectId: string) {
  const [canonVersion] = useChapterWorkflowChanges(projectId, 'blueprint');
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    if (!projectId) return;
    const unsubscribe = useStoryStore.subscribe((next, previous) => {
      if (next.projectId === projectId && next.entities !== previous.entities) setRefresh(value => value + 1);
    });
    const reload = (event: Event) => {
      if (event instanceof CustomEvent && event.detail?.projectId !== projectId) return;
      if (document.visibilityState !== 'hidden') setRefresh(value => value + 1);
    };
    window.addEventListener('focus', reload);
    window.addEventListener('storyide:story-changed', reload);
    document.addEventListener('visibilitychange', reload);
    return () => {
      unsubscribe();
      window.removeEventListener('focus', reload);
      window.removeEventListener('storyide:story-changed', reload);
      document.removeEventListener('visibilitychange', reload);
    };
  }, [projectId]);
  return canonVersion + refresh;
}

const FIRST = { query: '', offset: 0 };
function useVoiceCharacters(projectId: string) {
  const version = useCharacterRefresh(projectId ?? '');
  const [term, setTerm] = useState('');
  const [request, setRequest] = useState(FIRST);
  const [items, setItems] = useState<readonly Character[]>([]);
  const [offset, setOffset] = useState<number | null>(null);
  const [status, setStatus] = useState<'loading' | 'failed' | 'ready'>('loading');
  const key = JSON.stringify([projectId, version]);
  const previous = useRef(key);
  useEffect(() => {
    if (previous.current !== key) {
      previous.current = key;
      setItems([]);
      setTerm('');
      setOffset(null);
      setStatus('loading');
      if (request !== FIRST) {
        setRequest(FIRST);
        return;
      }
    }
    const controller = new AbortController();
    const { signal } = controller;
    setStatus('loading');
    if (!request.offset) setItems([]);
    const limit = 60;
    void fetchEntities(projectId, {
      kind: 'character', status: 'active', limit, offset: request.offset, q: request.query || undefined,
    }, signal).then(result => {
      if (signal.aborted) return;
      if (result.kind !== 'ok' || (result.hasMore && !result.entities.length)
        || result.entities.some(row => !isActiveCharacter(projectId, row))) {
        setStatus('failed');
        return;
      }
      const rows = result.entities.map(({ id, name }) => ({ id, name }));
      setItems(before => [...new Map([...(request.offset ? before : []), ...rows].map(row => [row.id, row])).values()]);
      setOffset((result.hasMore ?? rows.length === limit) ? request.offset + rows.length : null);
      setStatus('ready');
    }).catch(() => { if (!signal.aborted) setStatus('failed'); });
    return () => controller.abort();
  }, [projectId, request, key]);
  return {
    term, setTerm, query: request.query, version, offset,
    items, status,
    search: () => setRequest({query: term.trim(), offset: 0}),
    retry: () => setRequest({ ...request }),
    more: () => { if (offset) setRequest({ ...request, offset }); },
  };
}

export function VoiceCharacterPicker({ projectId, disabled, open }: {
  projectId: string; disabled: boolean; open: (id: string) => void;
}) {
  const list = useVoiceCharacters(projectId);
  const label = '查找要拟声音卡的角色';
  return <div className="grid gap-2 py-2">
    <p className="text-meta text-ink-3">选择人物后，在「说话方式」中请助手拟一张待审声音卡。</p>
    <div className="flex items-end gap-2">
      <ProjectTextField label={label} ariaLabel={label} className="min-w-0 flex-1" value={list.term}
        disabled={disabled} placeholder="按姓名搜索" onChange={list.setTerm}
        onKeyDown={event => {
          if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
          event.preventDefault();
          list.search();
        }} />
      <Button size="sm" variant="secondary" disabled={disabled} onClick={list.search}>搜索角色</Button>
    </div>
    {list.status === 'loading' && <p role="status" className="text-meta text-ink-3">正在读取角色…</p>}
    {list.status === 'failed' && <p role="alert" className="text-meta text-orange">角色暂时没读到 ·{' '}
      <Button size="xs" variant="quiet" disabled={disabled} onClick={list.retry}>重试</Button></p>}
    {list.status === 'ready' && !list.items.length && !list.offset && <p role="status" className="text-meta text-ink-2">
      {list.query ? '没有匹配角色' : '先整理人物资料，也可以稍后再写'}
    </p>}
    {list.status === 'ready' && !!list.items.length &&
      <div className="grid max-h-48 gap-1 overflow-y-auto">
        {list.items.map(row => <Button key={row.id} size="sm" variant="quiet" className="justify-start"
          disabled={disabled} onClick={() => open(row.id)}>{row.name} · {row.id}</Button>)}
      </div>}
    {list.status === 'ready' && list.offset !== null &&
      <Button size="sm" variant="quiet" disabled={disabled} onClick={list.more}>加载更多角色</Button>}
  </div>;
}
