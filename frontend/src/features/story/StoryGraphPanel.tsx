import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useMemo, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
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

const ALL_RELATION_TYPES = '__storyide_all_relationship_types__';
const UNSPECIFIED_POSITION = '__storyide_any_story_position__';
const AUTHOR_VIEW = '__storyide_author_view__';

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
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{ x: number; y: number; originX: number; originY: number } | null>(null);

  const clampZoom = (value: number) => Math.max(0.5, Math.min(2.5, Math.round(value * 100) / 100));
  const resetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  useEffect(() => {
    setFocus({ id: initialFocus.id, type: initialFocus.type, label: initialFocus.label });
    setDepth(1);
    setSelectedEdgeId(null);
    setZoom(1);
    setPan({ x: 0, y: 0 });
  }, [initialFocus.id, initialFocus.type, initialFocus.label]);

  useEffect(() => {
    let current = true;
    void Promise.all([fetchRelationTypes(projectId), fetchStoryPositions(projectId)]).then(([typeResult, positionResult]) => {
      if (!current) return;
      setTypes(typeResult.kind === 'ok'
        ? { kind: 'ready', value: typeResult.types }
        : { kind: 'failed', message: typeResult.kind === 'unauthorized' ? '登录状态已失效' : authorErrorDetail(typeResult.detail) });
      setPositions(positionResult.kind === 'ok'
        ? { kind: 'ready', value: positionResult.positions }
        : { kind: 'failed', message: positionResult.kind === 'unauthorized' ? '登录状态已失效' : authorErrorDetail(positionResult.detail) });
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
                : authorErrorDetail(result.detail),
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
        <span className="text-meta text-ink-3">从“{focus.label}”沿故事关系查看相邻资料</span>
      </header>

      <div className="mt-2 flex flex-wrap items-end gap-2 text-ui">
        <ProjectSelect
          label="关系类型"
          ariaLabel="图谱关系类型"
          value={relationType || ALL_RELATION_TYPES}
          options={[
            { id: ALL_RELATION_TYPES, label: '全部关系' },
            ...(types.kind === 'ready' ? types.value.map((item) => ({
              id: item.id,
              label: storyRelationTypeLabel(item.id, types.value),
            })) : []),
          ]}
          className="min-w-36"
          triggerClassName="min-w-0 rounded-chip px-2 py-1"
          onChange={(next) => setRelationType(next === ALL_RELATION_TYPES ? '' : next ?? '')}
        />
        <ProjectSelect
          label="故事时点（关系阶段）"
          ariaLabel="图谱故事时点"
          value={atPositionId || UNSPECIFIED_POSITION}
          options={[
            { id: UNSPECIFIED_POSITION, label: '不指定' },
            ...(positions.kind === 'ready' ? positions.value.map((position) => ({
              id: position.id,
              label: position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`,
            })) : []),
          ]}
          className="min-w-40"
          triggerClassName="min-w-0 rounded-chip px-2 py-1"
          onChange={(next) => setAtPositionId(next === UNSPECIFIED_POSITION ? '' : next ?? '')}
        />
        <ProjectSelect
          label="读者进度（披露）"
          ariaLabel="图谱读者进度"
          value={readerPositionId || UNSPECIFIED_POSITION}
          options={[
            { id: UNSPECIFIED_POSITION, label: '不指定' },
            ...(positions.kind === 'ready' ? positions.value.map((position) => ({
              id: position.id,
              label: position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`,
            })) : []),
          ]}
          className="min-w-40"
          triggerClassName="min-w-0 rounded-chip px-2 py-1"
          onChange={(next) => setReaderPositionId(next === UNSPECIFIED_POSITION ? '' : next ?? '')}
        />
        <ProjectSelect
          label="视角人物"
          ariaLabel="图谱视角人物"
          value={viewerEntityId || AUTHOR_VIEW}
          options={[
            { id: AUTHOR_VIEW, label: '作者范围' },
            ...entityOptions.map((node) => ({ id: node.id, label: node.label })),
          ]}
          className="min-w-36"
          triggerClassName="min-w-0 rounded-chip px-2 py-1"
          onChange={(next) => setViewerEntityId(next === AUTHOR_VIEW ? '' : next ?? '')}
        />
        <ProjectSelect
          label="展开深度"
          ariaLabel="图谱展开深度"
          value={String(depth)}
          options={[{ id: '1', label: '一跳' }, { id: '2', label: '二跳' }]}
          className="min-w-28"
          triggerClassName="min-w-0 rounded-chip px-2 py-1"
          onChange={(next) => setDepth(next === '2' ? 2 : 1)}
        />
      </div>

      {types.kind === 'loading' || positions.kind === 'loading' ? (
        <p role="status" className="mt-2 text-ui text-ink-3">正在读取关系类型和故事位置…</p>
      ) : null}
      {types.kind === 'failed' ? <p role="alert" className="mt-2 text-ui text-red">关系类型读不到：{types.message}</p> : null}
      {positions.kind === 'failed' ? <p role="alert" className="mt-2 text-ui text-red">故事位置读不到：{positions.message}</p> : null}
      {listing.kind === 'loading' ? <p role="status" className="mt-2 text-ui text-ink-3">正在按当前焦点读取局部图…</p> : null}
      {listing.kind === 'failed' ? <p role="alert" className="mt-2 text-ui text-red">局部图读不到：{listing.message}</p> : null}
      {graph ? (
        <>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-meta text-ink-2">
            <span>{graph.nodes.length} 条资料 · {graph.edges.length} 条边</span>
            <span>{graph.scope.filtered ? '已按所选人物视角过滤' : '作者范围'}</span>
            {graph.scope.limited ? <span role="status" className="text-orange">部分资料受当前范围限制，隐藏身份不会显示。</span> : null}
            {graph.page?.truncated ? <span role="status" className="text-orange">已到本次上限；可从可见节点重新聚焦继续。</span> : null}
          </div>
          {refreshing ? <p role="status" className="mt-1 text-meta text-ink-3">正在更新当前局部图…</p> : null}
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-meta text-ink-3">
            <span>点击图上节点可直接打开对应资料；滚轮缩放、拖拽空白处平移。</span>
            <div className="flex items-center gap-1" role="group" aria-label="局部关系图缩放控制">
              <Button size="xs" variant="quiet" onClick={() => setZoom((z) => clampZoom(z - 0.2))}>缩小</Button>
              <span data-testid="story-graph-zoom-label" className="min-w-12 text-center font-mono text-ink-2">
                {Math.round(zoom * 100)}%
              </span>
              <Button size="xs" variant="quiet" onClick={() => setZoom((z) => clampZoom(z + 0.2))}>放大</Button>
              <Button size="xs" variant="quiet" onClick={resetView}>重置视图</Button>
            </div>
          </div>
          <div
            className="mt-1 max-h-80 overflow-hidden rounded-chip border border-line bg-inset select-none cursor-grab active:cursor-grabbing"
            onWheel={(event) => {
              event.preventDefault();
              setZoom((z) => clampZoom(z + (event.deltaY < 0 ? 0.15 : -0.15)));
            }}
            onPointerDown={(event) => {
              if ((event.target as Element).closest('[role="button"]')) return;
              dragRef.current = { x: event.clientX, y: event.clientY, originX: pan.x, originY: pan.y };
              event.currentTarget.setPointerCapture?.(event.pointerId);
            }}
            onPointerMove={(event) => {
              if (!dragRef.current) return;
              setPan({
                x: dragRef.current.originX + (event.clientX - dragRef.current.x),
                y: dragRef.current.originY + (event.clientY - dragRef.current.y),
              });
            }}
            onPointerUp={() => { dragRef.current = null; }}
            onPointerCancel={() => { dragRef.current = null; }}
          >
            <svg
              viewBox={`0 0 840 ${points.height}`}
              className="h-auto max-h-80 w-full"
              role="img"
              aria-label="局部关系图画布"
              preserveAspectRatio="xMinYMin meet"
            >
              <g transform={`translate(${pan.x} ${pan.y}) scale(${zoom})`}>
              {(() => {
                const pairCounts = new Map<string, number>();
                return graph.edges.map((row, edgeIndex) => {
                  const source = points.byKey.get(`${row.source_type}:${row.source}`);
                  const target = points.byKey.get(`${row.target_type}:${row.target}`);
                  if (!source || !target) return null;
                  const sameColumn = Math.abs(source.x - target.x) < 10;
                  const pairKey = [row.source, row.target].sort().join('::');
                  const seen = pairCounts.get(pairKey) ?? 0;
                  pairCounts.set(pairKey, seen + 1);
                  if (sameColumn) {
                    const dir = source.x > 600 ? -1 : 1;
                    const side = dir * (96 + seen * 24 + (edgeIndex % 2) * 18);
                    const xAnchor = source.x + dir * 88;
                    const cy = (source.y + target.y) / 2;
                    const cx = source.x + side * 1.4;
                    const labelX = 0.25 * xAnchor + 0.5 * cx + 0.25 * xAnchor;
                    return (
                      <g key={row.id}>
                        <path
                          d={`M ${xAnchor} ${source.y} Q ${cx} ${cy} ${xAnchor} ${target.y}`}
                          fill="none"
                          stroke={selectedEdgeId === row.id ? 'var(--accent)' : 'var(--line-strong)'}
                          strokeWidth={selectedEdgeId === row.id ? 2 : 1.5}
                        />
                        <text x={labelX} y={cy} textAnchor="middle" fill="var(--ink-2)" fontSize="12">
                          {shortLabel(row.label || row.type, 14)}
                        </text>
                      </g>
                    );
                  }
                  const x1 = source.x + (target.x >= source.x ? 88 : -88);
                  const x2 = target.x + (source.x >= target.x ? 88 : -88);
                  const curveOffset = seen === 0 ? 0 : (seen % 2 === 1 ? 1 : -1) * Math.ceil(seen / 2) * 28;
                  const midX = (x1 + x2) / 2;
                  const midY = (source.y + target.y) / 2 + curveOffset;
                  return (
                    <g key={row.id}>
                      {curveOffset !== 0 ? (
                        <path
                          d={`M ${x1} ${source.y} Q ${midX} ${midY} ${x2} ${target.y}`}
                          fill="none"
                          stroke={selectedEdgeId === row.id ? 'var(--accent)' : 'var(--line-strong)'}
                          strokeWidth={selectedEdgeId === row.id ? 2 : 1.5}
                        />
                      ) : (
                        <line
                          x1={x1}
                          y1={source.y}
                          x2={x2}
                          y2={target.y}
                          stroke={selectedEdgeId === row.id ? 'var(--accent)' : 'var(--line-strong)'}
                          strokeWidth={selectedEdgeId === row.id ? 2 : 1.5}
                        />
                      )}
                      <text x={midX} y={(source.y + target.y) / 2 + curveOffset * 0.5 - 5} textAnchor="middle" fill="var(--ink-2)" fontSize="12">
                        {shortLabel(row.label || row.type, 14)}
                      </text>
                    </g>
                  );
                });
              })()}
              {graph.nodes.map((node) => {
                const point = points.byKey.get(`${node.type}:${node.id}`);
                if (!point) return null;
                const isFocus = node.id === focus.id && node.type === focus.type;
                const activateNode = () => {
                  if (node.type === 'entity') onOpenEntity(node.id);
                  else setFocus({ id: node.id, type: node.type, label: node.label });
                };
                return (
                  <g
                    key={`${node.type}:${node.id}`}
                    role="button"
                    tabIndex={0}
                    aria-label={node.type === 'entity' ? `打开资料 ${node.label}` : `围绕 ${node.label} 聚焦`}
                    className="cursor-pointer focus:outline-none"
                    onClick={activateNode}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        activateNode();
                      }
                    }}
                  >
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
              </g>
            </svg>
          </div>
          <p className="mt-1 text-meta text-ink-3">下方节点和关系清单也可用键盘操作。</p>

          <div className="mt-2 grid grid-cols-1 gap-3 md:grid-cols-2">
            <section aria-label="局部图节点清单">
              <h4 className="text-ui font-medium">资料节点</h4>
              <ul className="mt-1 max-h-48 overflow-auto border-t border-line text-ui">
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
              <h4 className="text-ui font-medium">关系与关联</h4>
              {graph.edges.length ? (
                <ul className="mt-1 max-h-48 overflow-auto border-t border-line text-ui">
                  {graph.edges.map((row) => {
                    const source = nodesByKey.get(`${row.source_type}:${row.source}`);
                    const target = nodesByKey.get(`${row.target_type}:${row.target}`);
                    return (
                      <li key={row.id} className="flex min-w-0 items-start gap-2 border-b border-line py-1.5">
                        <button
                          type="button"
                          aria-pressed={selectedEdgeId === row.id}
                          className="min-w-0 flex-1 break-words rounded-chip px-1 py-1 text-left hover:bg-hover-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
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
              ) : <p className="mt-1 text-ui text-ink-3">这个焦点周围没有符合筛选条件的边。</p>}
              {edge && relationshipTarget ? (
                <div className="mt-2 flex flex-wrap items-center gap-2 rounded-chip border border-line bg-surface p-2">
                  <p className="min-w-0 flex-1 text-meta text-ink-2">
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
