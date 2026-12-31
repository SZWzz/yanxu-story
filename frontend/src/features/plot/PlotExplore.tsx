import { useLayoutEffect, useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { BranchSandboxPanel } from '../blueprint/BranchSandboxPanel';
import type { PlotBuffer } from './buffer';
import { routeScenes } from './editor';
import { PlotChoices } from './PlotChoices';
import { PlotComparison } from './PlotComparison';
import { ReturnToChapter } from './ReturnToChapter';
import type { PlotGraph, PlotWorkspaceProps } from './types';

interface Props extends Pick<PlotWorkspaceProps, 'sessionId' | 'onTrial' | 'onPrefillTeam'> {
  graph: PlotGraph;
  buffer: PlotBuffer;
  startId?: string;
  compare: boolean;
  disabled: boolean;
  close: () => void;
  imported: (id: string) => void;
  select?: (id: string) => void;
}

export function PlotExplore({ graph, buffer, sessionId, onTrial, onPrefillTeam, startId, compare,
  disabled, close, imported, select }: Props) {
  const closeButton = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => { closeButton.current?.focus({ preventScroll: true }); }, []);
  const scenes = routeScenes(graph);
  const first = scenes.findIndex(n => n.id === startId);
  const [until, setUntil] = useState(() => first < 0 ? '' : scenes[first + 1]?.id ?? '');
  const [keep, setKeep] = useState<string[]>([]);
  const end = until ? scenes.findIndex(n => n.id === until) : scenes.length;
  const interval = first < 0 ? scenes : scenes.slice(first, end);
  const range = interval.length ? {
    graph_id: graph.id, revision: graph.revision, route_id: graph.selected_route_id, node_ids: interval.map(n => n.id),
  } : undefined;
  const preserve = interval.filter(n => n.locked || keep.includes(n.id));
  const next = scenes[end];
  const summary = first < 0 ? '本章其他走向' : '从「' + scenes[first].title + '」开始' +
    (next ? '，接回「' + next.title + '」' : '，独立到章末');
  const prompt = [summary, preserve.length ? '保留原场景「' + preserve.map(n => n.title).join('」「') + '」' : '']
    .filter(Boolean).join('。');
  const routes = [...graph.routes].sort((a, b) => Number(b.id === graph.selected_route_id) - Number(a.id === graph.selected_route_id));
  return <section aria-label={compare ? '已保存的走向' : '换个走向'}
    className="absolute inset-0 z-40 overflow-y-auto overscroll-contain rounded-card bg-page p-3 text-ui text-ink [overflow-wrap:anywhere]"
    onKeyDown={e => { if (e.key === 'Escape' && !e.nativeEvent.isComposing && !e.defaultPrevented) close(); }}>
    <div className="mx-auto grid min-w-0 max-w-5xl gap-4">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">{compare ? '对照走向' : '换个走向'}</h3>
        <Button ref={closeButton} variant="quiet" className="min-h-11" onClick={close}>结束对照</Button>
      </header>
      {compare ? <>
        <PlotComparison lines={routes.map(route => {
          const current = route.id === graph.selected_route_id;
          const rows = routeScenes({ ...graph, selected_route_id: route.id });
          return {
            id: route.id, title: route.title, scenes: rows, current,
            actions: <>
              {!current && select && <Button size="sm" className="min-h-11" disabled={disabled}
                onClick={() => select(route.id)}>选用这条路线</Button>}
              <ReturnToChapter graph={graph} api={buffer.api} routeId={route.id} disabled={disabled || !rows.length} />
            </>,
          };
        })} />
        {graph.confirmation_id && <p className="text-ink-2">原图已经确认。要继续改动，请从副本开始。</p>}
      </> : <>
        <div className="grid min-w-0 gap-2">
          <p className="font-medium">{summary}</p>
          {first >= 0 && first + 1 < scenes.length && <label className="flex min-w-0 flex-wrap items-center gap-2">
            接回哪一场
            <select value={until} onChange={e => { setUntil(e.target.value); setKeep([]); }}
              className="min-h-11 min-w-0 max-w-full rounded-control border border-line bg-surface px-2 text-ink">
              {scenes.slice(first + 1).map(n => <option key={n.id} value={n.id}>{n.title || '未定场景'}</option>)}
              <option value="">独立到章末</option>
            </select>
          </label>}
          <details className="text-meta text-ink-2">
            <summary className="cursor-pointer py-2">要保留的场景 · {preserve.length} / {interval.length}</summary>
            {interval.map(n => <label className="flex min-h-11 items-center gap-2" key={n.id}>
              <input type="checkbox" disabled={n.locked} checked={!!n.locked || keep.includes(n.id)}
                onChange={e => setKeep(e.target.checked ? [...keep, n.id] : keep.filter(id => id !== n.id))} />
              {n.title}{n.locked ? '（已锁定）' : ''}
            </label>)}
          </details>
        </div>
        <BranchSandboxPanel key={JSON.stringify([range, keep])} projectId={graph.project_id}
          chapterId={graph.chapter_id} sessionId={sessionId} defaultOpen sceneContext={prompt} graphRef={range}
          onPrefillTrial={onTrial} onPrefillTeam={onPrefillTeam}
          renderComparison={(sandbox, onKeep, renderActions) => <PlotChoices projectId={graph.project_id} chapterId={graph.chapter_id}
            renderActions={renderActions}
            sessionId={sessionId} graph={graph} sandbox={sandbox} range={range} keepIds={keep}
            onTrial={onTrial} onKeep={onKeep} onOpenGraph={imported} disabled={disabled} />} />
      </>}
    </div>
  </section>;
}
