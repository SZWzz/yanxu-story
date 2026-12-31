import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { Button } from '../../components/ui/Button';
import { newOperationId } from '../../lib/operationId';
import { readStorageString, removeStorageItem, writeStorageString } from '../../lib/storage';
import { recoveryStore } from '../../services/recovery';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { usePlotNavigation } from '../plotNavigation';
import { BranchSandboxPanel } from '../blueprint/BranchSandboxPanel';
import { PlotChoices } from './PlotChoices';
import { PlotBuffer } from './buffer';
import { PlotEditor } from './PlotEditor';
import { NewGraph } from './PlotSources';
import { plotApi, PlotError, type CreatePlot } from './services';
import { hasUnknownOutcome, plotStatusLabels, type PlotGraph, type PlotSummary, type PlotWorkspaceProps } from './types';

function initialGraph(items: PlotSummary[], sessionId: string | null) {
  const own = items.filter(g => !g.session_id || g.session_id === sessionId);
  const active = (g: PlotSummary) => g.status !== 'applied' && g.status !== 'canceled';
  return own.find(active) ?? items.find(active) ?? own.find(g => g.status === 'applied')
    ?? items.find(g => g.status === 'applied') ?? own[0] ?? items[0];
}

const noBuffer = () => () => {};

export function PlotWorkspace(props: PlotWorkspaceProps) {
  return <ChapterPlots key={JSON.stringify([props.projectId, props.chapterId, props.sessionId])} {...props} />;
}

function ChapterPlots(props: PlotWorkspaceProps) {
  const { projectId, chapterId, sessionId, target, refreshToken } = props;
  const api = useMemo(() => plotApi(projectId, chapterId), [projectId, chapterId]);
  const operationKey = 'storyide:plot-create:' + JSON.stringify([projectId, chapterId, sessionId]);
  const [pending, setPending] = useState(() => readStorageString(operationKey));
  const [retry, setRetry] = useState<CreatePlot | null>(null);
  const [active, setActive] = useState<PlotBuffer | null>(null);
  const [graphs, setGraphs] = useState<PlotSummary[]>([]);
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const manualId = useId();
  const [manual, setManual] = useState(false);
  const [explore, setExplore] = useState(false);
  const [reload, setReload] = useState(0);
  const [workflowVersion] = useChapterWorkflowChanges(projectId, 'plot');
  const [selection, setSelection] = useState<{ id: string; token?: number } | null>(null);
  const targetId = selection && selection.token === target?.token ? selection.id : target?.graphId;
  const current = useRef<PlotBuffer | null>(null);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!active) return;
    const refresh = () => setReload(n => n + 1);
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, [active]);

  useEffect(() => {
    const abort = new AbortController();
    controller.current = abort;
    const { signal } = abort;
    const load = async () => {
      setMessage('');
      const buffer = current.current;
      const previousId = buffer?.snapshot().graph.id;
      if (!buffer || (targetId && targetId !== previousId)) setLoading(true);
      const items = await api.list(signal);
      if (signal.aborted) return;
      setGraphs(items);
      const id = targetId || previousId || initialGraph(items, sessionId)?.id;
      if (!id) return;
      const graph = await api.read(id, signal);
      if (signal.aborted) return;
      if (buffer && previousId === id) {
        buffer.refresh(graph);
      } else {
        const next = new PlotBuffer(graph, api);
        await next.loadRecovery();
        if (signal.aborted) return;
        current.current = next;
        setActive(next);
        setShowNew(false);
      }
    };
    void load().catch(error => {
      if (!signal.aborted) setMessage(error instanceof PlotError && error.kind === 'missing'
        ? '无法找到指定剧情图，请检查章节或重新选择。' : '无法读取剧情图，请刷新核对。');
    }).finally(() => { if (!signal.aborted) setLoading(false); });
    return () => { controller.current?.abort(); };
  }, [api, sessionId, targetId, target?.token, refreshToken, reload, workflowVersion]);

  const create = async (request?: CreatePlot) => {
    if (creating || (request && pending && request !== retry) || (!request && !pending)) return;
    const id = pending || newOperationId();
    const documentId = 'plot-create:' + id;
    setCreating(true);
    setRetry(null);
    setMessage('');
    writeStorageString(operationKey, id);
    const clear = () => {
      setPending(null);
      removeStorageItem(operationKey);
      void recoveryStore.remove(projectId, documentId).catch(() => {});
    };
    try {
      let graph: PlotGraph;
      if (request) {
        await recoveryStore.save({
          kind: 'plot', projectId, chapterId, documentId, path: '', draft: JSON.stringify(request),
          savedAt: new Date().toISOString(), baseFingerprint: null,
        }).catch(() => {});
        graph = await api.create(id, request);
      } else graph = await api.read((await api.operation(id)).graphId);
      controller.current?.abort();
      const next = new PlotBuffer(graph, api);
      current.current = next;
      setGraphs(rows => [graph, ...rows.filter(row => row.id !== graph.id)]);
      setActive(next);
      setLoading(false);
      setSelection({ id: graph.id, token: target?.token });
      setShowNew(false);
      clear();
      usePlotNavigation.getState().reload();
    } catch (error) {
      if (!request || !(error instanceof PlotError) || error.kind === 'unknown') {
        setPending(id);
        setMessage('新建结果待核对，请稍后查询原操作。');
        if (!request && error instanceof PlotError && error.kind === 'missing') {
          const record = await recoveryStore.load(projectId, documentId).catch(() => null);
          if (record?.chapterId === chapterId && record.kind === 'plot') {
            try {
              const previous = JSON.parse(record.draft) as CreatePlot;
              if (previous.session_id === (sessionId ?? '')) setRetry(previous);
            } catch { setMessage('本机新建记录损坏，请核对已保存版本。'); }
          }
        }
      } else {
        setMessage(error.message);
        clear();
      }
    } finally {
      setCreating(false);
    }
  };
  const currentGraph = useSyncExternalStore(active?.subscribe ?? noBuffer, () => active?.snapshot().graph);
  const currentId = currentGraph?.id;
  const openImported = (id: string) => {
    setSelection({ id, token: target?.token });
    setExplore(false);
    usePlotNavigation.getState().reload();
    setReload(n => n + 1);
  };
  const visible = active && (!targetId || currentId === targetId);
  const selector = graphs.length > 1 && (
    <ProjectSelect className="w-auto min-w-0 max-w-40 @xl:max-w-60" label="剧情图" labelClassName="sr-only"
      triggerClassName="h-8 min-h-8 gap-1 px-2 [&>span]:truncate"
      options={graphs.map(summary => {
        const g = currentGraph?.id === summary.id ? currentGraph : summary;
        const status = plotStatusLabels[hasUnknownOutcome(g) ? 'outcome_unknown' : g.status];
        const other = g.session_id && g.session_id !== sessionId ? ' · 其他会话' : '';
        return { id: g.id, label: g.title + ' · V' + g.revision + ' · ' + status + other };
      })}
      value={targetId || currentId || null} disabled={creating}
      onChange={id => { if (id) setSelection({ id, token: target?.token }); }} />
  );
  const title = <h3 className="min-w-0 flex-1 truncate font-medium">{visible ? currentGraph?.title : '章节剧情图'}</h3>;
  const actions = <div className="flex flex-wrap gap-2">
    {visible && <Button size="xs" onClick={() => setShowNew(value => !value)} disabled={creating || !!pending}>
      {showNew ? '收起新建' : '新建图'}
    </Button>}
    <Button size="xs" variant="quiet" disabled={loading || creating} onClick={() => setReload(n => n + 1)}>刷新</Button>
  </div>;
  const newGraph = <NewGraph projectId={projectId} chapterId={chapterId} disabled={creating || !!pending} compact={!visible}
    create={request => void create({ ...request, session_id: sessionId ?? '' })} />;
  return (
    <section className="flex min-h-full min-w-0 flex-col gap-2 bg-page p-2 text-ui text-ink"
      style={{ backgroundImage: 'radial-gradient(var(--line) 0.8px, transparent 1px)', backgroundSize: '18px 18px' }}
      data-testid="plot-workspace" aria-label="章节剧情图">
      {!visible && <div className="flex flex-wrap items-center justify-between gap-2">
        {props.chapterControls}{selector || (!props.chapterControls && title)}{actions}
      </div>}
      {message && <p role="alert" className="text-meta text-orange">{message}</p>}
      {pending && <Button size="sm" disabled={creating} onClick={() => void create()}>核对新建结果</Button>}
      {retry && <Button size="sm" disabled={creating} onClick={() => void create(retry)}>重试新建剧情图</Button>}
      {loading && !visible && <p role="status" className="text-meta text-ink-3">读取剧情图…</p>}
      {!visible && !loading && !message && !pending && (
        <div className="grid min-w-0 flex-1 content-center justify-items-center gap-3 py-4">
          <p className="text-ui text-ink-2">本章还没有剧情图</p>
          <Button size="sm" className="min-h-11" aria-expanded={explore} onClick={() => setExplore(!explore)}>
            {explore ? '收起走向' : '换个走向'}
          </Button>
          {explore && <div className="w-full min-w-0 max-w-5xl rounded-card bg-surface p-4">
            <BranchSandboxPanel projectId={projectId} chapterId={chapterId} sessionId={sessionId} defaultOpen
              onPrefillTrial={props.onTrial} onPrefillTeam={props.onPrefillTeam}
              renderComparison={(sandbox, onKeep, renderActions) => <PlotChoices projectId={projectId} chapterId={chapterId}
                renderActions={renderActions}
                sessionId={sessionId} sandbox={sandbox} onTrial={props.onTrial} onKeep={onKeep} onOpenGraph={openImported} />} />
          </div>}
          {props.onPlan && <div className="flex flex-wrap justify-center gap-2">
            <Button size="sm" variant="primary" disabled={creating} onClick={() => props.onPlan?.()}>请助手编排</Button>
            <Button size="sm" disabled={creating} aria-expanded={manual} aria-controls={manualId}
              onClick={() => setManual(value => !value)}>手工建图</Button>
          </div>}
          <div id={manualId} className="w-full min-w-0 max-w-sm">
            {(!props.onPlan || manual) && newGraph}
          </div>
        </div>
      )}
      {visible && <PlotEditor {...props} key={currentId} buffer={active}
        chapterControls={<>{props.chapterControls}{selector}</>}
        graphTitle={!selector && title} graphActions={<>{actions}{showNew && newGraph}</>}
        target={target?.graphId === currentId ? target : null}
        reload={() => setReload(n => n + 1)} onImported={openImported}
        copy={creating || pending ? undefined : (content, graph) => void create({
          title: graph.title + ' · 副本', content, mode: graph.mode, session_id: sessionId ?? '',
          blueprint_draft_id: graph.status === 'stale' ? '' : graph.source.blueprint_draft_id,
        })} />}
    </section>
  );
}
