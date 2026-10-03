import { useEffect, useMemo, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  fetchRelationTypes,
  fetchStoryGraph,
  fetchStoryPositions,
  type StoryGraphNode,
  type StoryGraphProjection,
  type StoryPositionRow,
  type StoryRelationTypeOption,
} from '../../services/story';
import { storyRelationTypeLabel } from './storyLabels';

type Focus = Pick<StoryGraphNode, 'id' | 'type' | 'label'>;
type ReadState<T> = { kind: 'loading' } | { kind: 'ready'; value: T } | { kind: 'failed'; message: string };

function shortLabel(value: string, max = 22) {
  const chars = [...value];
  return chars.length > max ? `${chars.slice(0, max).join('')}…` : value;
}

function pointFor(node: StoryGraphNode, index: number, count: number, height: number) {
  const columns = [92, 420, 748];
  const x = columns[Math.min(node.level, 2)];
  const y = node.level === 0 ? height / 2 : 42 + index * Math.max(68, (height - 84) / Math.max(count, 1));
  return { x, y };
}

function statusText(value: string) {
  if (value === 'active') return '进行中';
  if (value === 'ended') return '已结束';
  if (value === 'unknown') return '时点未知';
  if (value === 'disputed') return '有争议';
  return value;
}

export function StoryGraphPanel({
  projectId,
  initialFocus,
  onOpenEntity,
}: {
  projectId: string;
  initialFocus: Focus;
  onOpenEntity: (entityId: string) => void;
}) {
  const [focus, setFocus] = useState<Focus>(initialFocus);
  const [relationType, setRelationType] = useState('');
  const [atPositionId, setAtPositionId] = useState('');
  const [readerPositionId, setReaderPositionId] = useState('');
  const [viewerEntityId, setViewerEntityId] = useState('');
  const [depth, setDepth] = useState(1);
  const [types, setTypes] = useState<ReadState<StoryRelationTypeOption[]>>({ kind: 'loading' });
  const [positions, setPositions] = useState<ReadState<StoryPositionRow[]>>({ kind: 'loading' });
  const [listing, setListing] = useState<ReadState<StoryGraphProjection>>({ kind: 'loading' });
  const [refreshing, setRefreshing] = useState(false);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);

  useEffect(() => {
    setFocus(initialFocus);
    setDepth(1);
    setSelectedEdgeId(null);
  }, [initialFocus.id, initialFocus.type, initialFocus.label]);

  useEffect(() => {
    let current = true;
    void Promise.all([fetchRelationTypes(projectId), fetchStoryPositions(projectId)]).then(([typeResult, positionResult]) => {
      if (!current) return;
      setTypes(typeResult.kind === 'ok'
        ? { kind: 'ready', value: typeResult.types }
        : { kind: 'failed', message: typeResult.kind === 'unauthorized' ? '登录状态已失效' : typeResult.detail });
      setPositions(positionResult.kind === 'ok'
        ? { kind: 'ready', value: positionResult.positions }
        : { kind: 'failed', message: positionResult.kind === 'unauthorized' ? '登录状态已失效' : positionResult.detail });
    });
    return () => { current = false; };
  }, [projectId]);

  useEffect(() => {
    let current = true;
    setRefreshing(true);
    setSelectedEdgeId(null);
    void fetchStoryGraph(projectId, {
      focusType: focus.type,
      focusId: focus.id,
      relationshipType: relationType,
      atPositionId,
      readerPositionId,
      viewerEntityId,
      depth,
      nodeLimit: 100,
      edgeLimit: 200,
    }).then((result) => {
      if (!current) return;
      setRefreshing(false);
      if (result.kind === 'ok') {
        setListing({ kind: 'ready', value: result.graph });
      } else {
        setListing({
          kind: 'failed',
          message: result.kind === 'unauthorized'
            ? '登录状态已失效'
            : result.kind === 'not-found'
              ? '焦点资料已不存在，请重新选择。'
              : result.kind === 'refused'
                ? result.message
                : result.detail,
        });
      }
    });
    return () => { current = false; };
  }, [projectId, focus.type, focus.id, relationType, atPositionId, readerPositionId, viewerEntityId, depth]);

  const graph = listing.kind === 'ready' ? listing.value : null;
  const nodesByKey = useMemo(
    () => new Map((graph?.nodes ?? []).map((node) => [`${node.type}:${node.id}`, node])),
    [graph],
  );
  const edge = graph?.edges.find((row) => row.id === selectedEdgeId) ?? null;
  const entityOptions = (graph?.nodes ?? []).filter((node) => node.type === 'entity');
  const points = useMemo(() => {
    const grouped = new Map<number, StoryGraphNode[]>();
    for (const node of graph?.nodes ?? []) {
      const rows = grouped.get(node.level) ?? [];
      rows.push(node);
      grouped.set(node.level, rows);
    }
    const count = Math.max(1, ...[...grouped.values()].map((rows) => rows.length));
    const height = Math.max(260, 84 + count * 70);
    const byKey = new Map<string, { x: number; y: number }>();
    for (const [level, rows] of grouped) {
      rows.forEach((node, index) => byKey.set(`${node.type}:${node.id}`, pointFor(node, index, rows.length, height)));
      if (level === 0 && rows.length === 1) byKey.set(`${rows[0].type}:${rows[0].id}`, { x: 92, y: height / 2 });
    }
    return { byKey, height };
  }, [graph]);

  const relationshipTarget = edge
    ? [
      { id: edge.source, type: edge.source_type },
      { id: edge.target, type: edge.target_type },
    ].find((endpoint) => endpoint.type === 'entity'
      && (endpoint.id !== focus.id || focus.type !== 'entity'))?.id
      ?? [
        { id: edge.source, type: edge.source_type },
        { id: edge.target, type: edge.target_type },
      ].find((endpoint) => endpoint.type === 'entity')?.id
      ?? null
    : null;

  return (
    <section className="mt-3 border-t border-line pt-3" aria-label="局部关系图" data-testid="story-graph-panel">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 className="font-medium">局部关系图</h3>
        <span className="text-[11px] text-ink-3">从“{focus.label}”沿故事关系查看相邻资料</span>
      </header>

      <div className="mt-2 flex flex-wrap items-end gap-2 text-[12px]">
        <label className="flex min-w-36 flex-col gap-1">
          关系类型
          <select
            aria-label="图谱关系类型"
            className="min-w-0 rounded border border-line bg-surface px-2 py-1"
            value={relationType}
            onChange={(event) => setRelationType(event.target.value)}
          >
            <option value="">全部关系</option>
            {types.kind === 'ready' ? types.value.map((item) => (
              <option key={item.id} value={item.id}>{storyRelationTypeLabel(item.id, types.value)}</option>
            )) : null}
          </select>
        </label>
        <label className="flex min-w-40 flex-col gap-1">
          故事时点（关系阶段）
          <select
            aria-label="图谱故事时点"
            className="min-w-0 rounded border border-line bg-surface px-2 py-1"
            value={atPositionId}
            onChange={(event) => setAtPositionId(event.target.value)}
          >
            <option value="">不指定</option>
            {positions.kind === 'ready' ? positions.value.map((position) => (
              <option key={position.id} value={position.id}>
                {position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`}
              </option>
            )) : null}
          </select>
        </label>
        <label className="flex min-w-40 flex-col gap-1">
          读者进度（披露）
          <select
            aria-label="图谱读者进度"
            className="min-w-0 rounded border border-line bg-surface px-2 py-1"
            value={readerPositionId}
            onChange={(event) => setReaderPositionId(event.target.value)}
          >
            <option value="">不指定</option>
            {positions.kind === 'ready' ? positions.value.map((position) => (
              <option key={position.id} value={position.id}>
                {position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`}
              </option>
            )) : null}
          </select>
        </label>
        <label className="flex min-w-36 flex-col gap-1">
          视角人物
          <select
            aria-label="图谱视角人物"
            className="min-w-0 rounded border border-line bg-surface px-2 py-1"
            value={viewerEntityId}
            onChange={(event) => setViewerEntityId(event.target.value)}
          >
            <option value="">作者范围</option>
            {viewerEntityId && !entityOptions.some((node) => node.id === viewerEntityId) ? (
              <option value={viewerEntityId}>{viewerEntityId}</option>
            ) : null}
            {entityOptions.map((node) => <option key={node.id} value={node.id}>{node.label}</option>)}
          </select>
        </label>
        <label className="flex min-w-28 flex-col gap-1">
          展开深度
          <select
            aria-label="图谱展开深度"
            className="min-w-0 rounded border border-line bg-surface px-2 py-1"
            value={depth}
            onChange={(event) => setDepth(Number(event.target.value))}
          >
            <option value={1}>一跳</option>
            <option value={2}>二跳</option>
          </select>
        </label>
      </div>

      {types.kind === 'loading' || positions.kind === 'loading' ? (
        <p role="status" className="mt-2 text-[12px] text-ink-3">正在读取关系类型和故事位置…</p>
      ) : null}
      {types.kind === 'failed' ? <p role="alert" className="mt-2 text-[12px] text-red">关系类型读不到：{types.message}</p> : null}
      {positions.kind === 'failed' ? <p role="alert" className="mt-2 text-[12px] text-red">故事位置读不到：{positions.message}</p> : null}
      {listing.kind === 'loading' ? <p role="status" className="mt-2 text-[12px] text-ink-3">正在按当前焦点读取局部图…</p> : null}
      {listing.kind === 'failed' ? <p role="alert" className="mt-2 text-[12px] text-red">局部图读不到：{listing.message}</p> : null}
      {graph ? (
        <>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink-2">
            <span>{graph.nodes.length} 条资料 · {graph.edges.length} 条边</span>
            <span>{graph.scope.filtered ? '已按所选人物视角过滤' : '作者范围'}</span>
            {graph.scope.limited ? <span role="status" className="text-orange">部分资料受当前范围限制，隐藏身份不会显示。</span> : null}
            {graph.page?.truncated ? <span role="status" className="text-orange">已到本次上限；可从可见节点重新聚焦继续。</span> : null}
          </div>
          {refreshing ? <p role="status" className="mt-1 text-[11px] text-ink-3">正在更新当前局部图…</p> : null}
          <div className="mt-2 max-h-80 overflow-auto rounded border border-line bg-inset" aria-hidden="true">
            <svg
              viewBox={`0 0 840 ${points.height}`}
              className="h-auto w-full"
              role="presentation"
              preserveAspectRatio="xMinYMin meet"
            >
              {graph.edges.map((row) => {
                const source = points.byKey.get(`${row.source_type}:${row.source}`);
                const target = points.byKey.get(`${row.target_type}:${row.target}`);
                if (!source || !target) return null;
                const x1 = source.x + (target.x >= source.x ? 88 : -88);
                const x2 = target.x + (source.x >= target.x ? 88 : -88);
                return (
                  <g key={row.id}>
                    <line x1={x1} y1={source.y} x2={x2} y2={target.y} stroke="var(--line-strong)" strokeWidth="1.5" />
                    <text x={(x1 + x2) / 2} y={(source.y + target.y) / 2 - 5} textAnchor="middle" fill="var(--ink-2)" fontSize="11">
                      {shortLabel(row.label || row.type, 14)}
                    </text>
                  </g>
                );
              })}
              {graph.nodes.map((node) => {
                const point = points.byKey.get(`${node.type}:${node.id}`);
                if (!point) return null;
                const isFocus = node.id === focus.id && node.type === focus.type;
                return (
                  <g key={`${node.type}:${node.id}`}>
                    <title>{node.label} · {node.type} · {node.status}</title>
                    <rect
                      x={point.x - 88}
                      y={point.y - 23}
                      width="176"
                      height="46"
                      rx="6"
                      fill="var(--surface)"
                      stroke={isFocus ? 'var(--accent)' : 'var(--line-strong)'}
                      strokeWidth={isFocus ? 2 : 1}
                    />
                    <text x={point.x} y={point.y + 4} textAnchor="middle" fill="var(--ink)" fontSize="12">
                      {shortLabel(node.label)}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
          <p className="mt-1 text-[11px] text-ink-3">图形用于快速查看相邻关系；下方节点和关系清单可用键盘操作。</p>

          <div className="mt-2 grid grid-cols-1 gap-3 md:grid-cols-2">
            <section aria-label="局部图节点清单">
              <h4 className="text-[12px] font-medium">资料节点</h4>
              <ul className="mt-1 max-h-48 overflow-auto border-t border-line text-[12px]">
                {graph.nodes.map((node) => (
                  <li key={`${node.type}:${node.id}`} className="flex min-w-0 items-center gap-2 border-b border-line py-1.5">
                    <Button
                      size="xs"
                      variant="quiet"
                      className="min-w-0 flex-1 justify-start break-words text-left"
                      aria-pressed={node.id === focus.id && node.type === focus.type}
                      onClick={() => setFocus({ id: node.id, type: node.type, label: node.label })}
                    >
                      围绕「{node.label}」聚焦
                    </Button>
                    <span className="shrink-0 text-ink-3">{node.type} · {statusText(node.status)}</span>
                  </li>
                ))}
              </ul>
            </section>
            <section aria-label="局部图关系清单">
              <h4 className="text-[12px] font-medium">关系与关联</h4>
              {graph.edges.length ? (
                <ul className="mt-1 max-h-48 overflow-auto border-t border-line text-[12px]">
                  {graph.edges.map((row) => {
                    const source = nodesByKey.get(`${row.source_type}:${row.source}`);
                    const target = nodesByKey.get(`${row.target_type}:${row.target}`);
                    return (
                      <li key={row.id} className="flex min-w-0 items-start gap-2 border-b border-line py-1.5">
                        <button
                          type="button"
                          aria-pressed={selectedEdgeId === row.id}
                          className="min-w-0 flex-1 break-words rounded px-1 py-1 text-left hover:bg-hover-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                          onClick={() => setSelectedEdgeId(row.id)}
                        >
                          <span className="font-medium">{source?.label ?? row.source}</span>
                          <span className="mx-1 text-ink-2">{row.label || row.type}</span>
                          <span className="font-medium">{target?.label ?? row.target}</span>
                          <span className="ml-1 text-ink-3">{statusText(row.phase?.status ?? row.status)}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              ) : <p className="mt-1 text-[12px] text-ink-3">这个焦点周围没有符合筛选条件的边。</p>}
              {edge && relationshipTarget ? (
                <div className="mt-2 flex flex-wrap items-center gap-2 rounded border border-line bg-surface p-2">
                  <p className="min-w-0 flex-1 text-[11px] text-ink-2">
                    {edge.family === 'relationship'
                      ? `关系阶段：${statusText(edge.phase?.status ?? edge.status)}${edge.phase?.reason ? `（${edge.phase.reason}）` : ''}。`
                      : '原文证据可在关联资料详情中查看。'}
                  </p>
                  <Button size="xs" variant="quiet" onClick={() => onOpenEntity(relationshipTarget)}>
                    打开资料与证据
                  </Button>
                </div>
              ) : null}
            </section>
          </div>
          {graph.page?.can_continue && graph.page.continuation === 'increase-depth' ? (
            <Button size="sm" variant="ghost" className="mt-2" onClick={() => setDepth(2)}>
              再展开一层
            </Button>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
