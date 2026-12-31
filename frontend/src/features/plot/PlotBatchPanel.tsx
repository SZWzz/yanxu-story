import { useEffect, useState } from 'react';
import { newOperationId } from '../../lib/operationId';
import { sendJson, responseMessage, isTransportFailure } from '../../services/httpClient';
import { useAgentStore } from '../../state/agent';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { usePlotNavigation } from '../plotNavigation';

export interface Batch {
  id: string; session_id: string; project_id: string; mode: 'step' | 'continuous';
  revision: number; status: 'active' | 'paused' | 'completed' | 'canceled';
  current_chapter_id: string | null;
  items: { chapter_id: string; title: string; graph_id: string | null; status: string }[];
}
interface Props {
  projectId: string; sessionId: string; chapters: { id: string; title: string }[];
  onSelectChapter?: () => void; onPrefill: (text: string) => void;
  canPrefill?: (chapterId: string) => boolean;
}
const actionStyle = 'rounded-control border border-line bg-surface px-2 py-1 text-ui text-ink hover:bg-hover disabled:opacity-50';

export function PlotBatchPanel({ projectId, sessionId, chapters, onSelectChapter, onPrefill, canPrefill }: Props) {
  const refresh = usePlotNavigation(s => s.refresh);
  const [changes] = useChapterWorkflowChanges(projectId, 'plot');
  const [batches, setBatches] = useState<Batch[]>([]);
  const [mode, setMode] = useState<Batch['mode']>('step');
  const [ids, setIds] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const path = '/api/story/plot-batches';
  const scoped = batches.filter(row => row.project_id === projectId && row.session_id === sessionId);
  const current = scoped.find(row => row.status === 'active' || row.status === 'paused');
  const completed = scoped.filter(row => row.status === 'completed');
  const step = current?.items.find(item => item.chapter_id === current.current_chapter_id);
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ project_id: projectId, session_id: sessionId });
    void sendJson('GET', path + '?' + params, undefined, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (isTransportFailure(result) || !result.response.ok) {
        setError('无法读取连写队列，请刷新核对。');
        return;
      }
      const rows = (result.payload as { items?: Batch[] })?.items;
      if (Array.isArray(rows)) setBatches(rows);
    }).catch(() => {});
    return () => controller.abort();
  }, [projectId, sessionId, refresh, changes]);

  async function submit(action?: 'cancel' | 'pause' | 'resume') {
    setBusy(true);
    setError('');
    const endpoint = action && current ? '/' + encodeURIComponent(current.id) + '/' + action : '';
    const body = action && current ? { expected_revision: current.revision } : { session_id: sessionId, chapter_ids: ids, mode };
    try {
      const result = await sendJson('POST', path + endpoint + '?' + new URLSearchParams({ project_id: projectId }),
        { ...body, operation_id: newOperationId() });
      if (isTransportFailure(result)) setError('操作结果未知，请先核对连写队列。');
      else if (!result.response.ok) setError(responseMessage(result.payload));
      else setIds([]);
    } finally {
      setBusy(false);
      usePlotNavigation.getState().reload();
    }
  }
  function open(item: Batch['items'][number]) {
    usePlotNavigation.getState().focus({ projectId, sessionId, chapterId: item.chapter_id, graphId: item.graph_id ?? '' });
    onSelectChapter?.();
  }
  function next() {
    if (!step || !current || current.status !== 'active') return;
    const chapterId = step.chapter_id;
    open(step);
    if (step.graph_id || canPrefill?.(chapterId) === false) return;
    usePlotNavigation.getState().attach({ projectId, sessionId, chapterId, chapterTitle: step.title });
    useAgentStore.getState().setAuthorWorkflowSource(null, projectId, sessionId);
    useAgentStore.getState().setWorkflow('continue_chapter');
    onPrefill('请编排《' + step.title + '》的剧情图。先检查章节蓝图，等我确认后起草正文。');
  }
  return <section aria-label="连写队列" className="max-h-[42%] shrink-0 overflow-auto border-b border-line bg-page px-3 py-2 text-ui text-ink-2">
    <h3 className="text-ink">逐章连写{current ? ' · ' + (current.status === 'paused' ? '已暂停' : step?.status === 'draft_ready' ? '待确认正文' : '进行中') : ''}</h3>
    {error && <p role="alert">{error}</p>}
    {current ? <>
      <ol className="my-2 list-inside list-decimal">
        {current.items.map(item => <li key={item.chapter_id} aria-current={item === step ? 'step' : undefined}>
          {item.title}{item === step ? ' · 当前章' : ''}
          {item.status === 'applied' ? ' · 已应用' : item.status === 'draft_ready' ? ' · 待审稿' : item.status === 'stale' ? ' · 需重新核对' : ''}
        </li>)}
      </ol>
      <div className="flex flex-wrap gap-2">
        {step && current.status === 'active' && <button type="button" className={actionStyle} disabled={busy} onClick={next}>
          {step.graph_id ? '查看当前图' : '编排本章'}
        </button>}
        <button type="button" className={actionStyle} disabled={busy} onClick={() => submit(current.status === 'paused' ? 'resume' : 'pause')}>
          {current.status === 'paused' ? '恢复连写' : '暂停连写'}
        </button>
        <button type="button" className={actionStyle} disabled={busy} onClick={() => submit('cancel')}>结束队列</button>
      </div>
    </> : null}
    {completed.map((batch, index) => <details key={batch.id} open={!current && index === 0}
      className="my-2 border-t border-line py-1">
      <summary className="cursor-pointer">已完成 · {batch.items.length} 章 · {batch.items[0]?.title} 至 {batch.items.at(-1)?.title}</summary>
      <ol className="mt-1 list-inside list-decimal">
        {batch.items.map(item => <li key={item.chapter_id}>
          <button type="button" className="min-h-8 text-left text-accent-ink hover:underline" disabled={!item.graph_id}
            onClick={() => open(item)} aria-label={'查看《' + item.title + '》的剧情图'}>{item.title}</button>
        </li>)}
      </ol>
    </details>)}
    {!current && <>
      <p className="my-2">按勾选顺序编排，每章单独确认。</p>
      <div className="max-h-48 overflow-auto">
        {chapters.map(({ id, title }) => <label key={id} className="flex items-center gap-2 py-1">
          <input type="checkbox" checked={ids.includes(id)} onChange={e => setIds(e.target.checked ? [...ids, id] : ids.filter(x => x !== id))} />
          {ids.includes(id) ? ids.indexOf(id) + 1 + '. ' : ''}{title}
        </label>)}
      </div>
      <label className="my-2 flex items-center gap-2">
        <input type="checkbox" checked={mode === 'continuous'} onChange={e => setMode(e.target.checked ? 'continuous' : 'step')} />
        允许暂用前章待审稿衔接，关闭时等待前章应用
      </label>
      <button type="button" className={actionStyle} disabled={busy || ids.length < 2} onClick={() => submit()}>创建连写队列</button>
    </>}
  </section>;
}
