import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Lock, Plus, WarningCircle } from 'iconoir-react';
import {
  BaseEdge, EdgeLabelRenderer, getSmoothStepPath, getStraightPath, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider,
  useReactFlow, useStore,
  type Edge, type EdgeProps, type Node, type NodeProps, type Viewport,
} from '@xyflow/react';
import { readStorageJson, removeStorageItem, writeStorageJson } from '../../lib/storage';
import { cn } from '../../lib/utils';
import { useThemeStore } from '../../state/theme';
import { FitGraphOnScope, GraphCanvasControls } from '../graph/graphCanvasParts';
import '../graph/story-graph.css';
import { boundaryLabel, NeighborCard, type Boundaries, type Side } from './PlotContinuity';
import { edgeLabels, layoutPositions } from './projection';
import type { PlotEdge, PlotNode } from './types';

type Card = Node<{
  scene: PlotNode; number: number; shared: boolean; count: number; onReview?: (id: string) => void;
}, 'scene'>;

function SceneCard({ data, selected, isConnectable }: NodeProps<Card>) {
  const { scene, number, shared, count, onReview } = data;
  const action = scene.action?.trim();
  const result = scene.outcome?.trim();
  const summary = action || result || scene.goal || scene.location || '还没写这场戏';
  return (
    <div className={cn(
      'group w-56 rounded-card border bg-surface px-3 py-2.5 transition-shadow',
      selected ? 'border-accent shadow-raised ring-2 ring-accent/20' : 'border-transparent shadow-card hover:shadow-raised',
    )}>
      <Handle id="in" type="target" position={Position.Top} isConnectable={false} className="!opacity-0" />
      <Handle id="out" type="source" position={Position.Bottom} isConnectable={false} className="!opacity-0" />
      <Handle id="relation" type="target" position={Position.Right} isConnectable={false} className="!pointer-events-none !opacity-0" />
      <Handle id="target" type="target" position={Position.Left} isConnectable={isConnectable}
        aria-label={'连接到' + scene.title} className="!size-2.5 !border-2 !border-surface !bg-line-strong group-hover:!bg-accent" />
      <Handle id="source" type="source" position={Position.Right} isConnectable={isConnectable}
        aria-label={'从这里连线 ' + scene.title} className="!size-2.5 !border-2 !border-surface !bg-accent" />
      <div className="flex items-center gap-2 text-meta text-ink-2">
        <span className="numeric shrink-0 font-medium text-accent-ink">{String(number).padStart(2, '0')}</span>
        <strong className="min-w-0 flex-1 truncate text-ui font-semibold text-ink" title={scene.title}>{scene.title || '待定场景'}</strong>
        {scene.locked && <Lock aria-label="已锁定" className="size-3.5 shrink-0" />}
        {shared && <span className="shrink-0">共享</span>}
        {count > 0 && <button type="button" disabled={!onReview}
          className="nodrag nopan flex shrink-0 items-center gap-1 rounded-control bg-orange-tint px-1.5 py-0.5 font-medium text-orange"
          aria-label={'第 ' + number + ' 场的 ' + count + ' 条建议'}
          onDoubleClick={event => event.stopPropagation()}
          onClick={event => { event.stopPropagation(); onReview?.(scene.id); }}>
          <WarningCircle aria-hidden className="size-3" />{count}</button>}
      </div>
      <p className="mt-1 line-clamp-2 text-ui leading-5 text-ink-2 [overflow-wrap:anywhere]" title={summary}>{summary}</p>
      {action && result && action !== result && <p className="mt-1 truncate text-meta text-ink" title={result}>
        <span className="mr-1 text-ink-2">结果</span>{result}
      </p>}
    </div>
  );
}

type Boundary = Node<{ boundaries: Boundaries; side: Side; expanded: boolean; toggle: () => void }, 'boundary'>;

function ReadonlyChapter({ data }: NodeProps<Boundary>) {
  const prev = data.side === 'previous';
  return <>
    <Handle type={prev ? 'source' : 'target'} id={prev ? 'out' : 'in'}
      position={prev ? Position.Bottom : Position.Top} isConnectable={false} className="!pointer-events-none !opacity-0" />
    <NeighborCard {...data} />
  </>;
}

const nodeTypes = { scene: SceneCard, boundary: ReadonlyChapter };

type Order = Edge<{ index: number; insert?: (index: number) => void }, 'order'>;

function SceneOrder(props: EdgeProps<Order>) {
  const [path, x, y] = getStraightPath(props);
  const { index, insert } = props.data!;
  return <>
    <BaseEdge path={path} style={props.style} markerEnd={props.markerEnd} />
    {insert && <EdgeLabelRenderer>
      <button type="button" aria-label={'在第 ' + index + ' 场后插入场景'}
        className="nodrag nopan pointer-events-auto absolute grid size-6 place-items-center rounded-full border border-line bg-surface text-ink-2 hover:text-accent-ink"
        style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y}px)` }}
        onClick={event => { event.stopPropagation(); insert(index); }}>
        <Plus aria-hidden className="size-3.5" />
      </button>
    </EdgeLabelRenderer>}
  </>;
}

// On a narrow dock, put the short explanation between the insert button and
// the right-hand connector, leaving the full reason in its title.
function ReasonEdge(props: EdgeProps<Edge<{ edge: PlotEdge }>>) {
  const narrow = useStore(state => state.width < 500);
  const [path, x, y] = getSmoothStepPath(props);
  const reason = props.data!.edge.reason.trim();
  const short = reason.length > 7 ? reason.slice(0, 7) + '…' : reason;
  return <BaseEdge path={path} style={props.style} markerEnd={props.markerEnd}
    labelX={narrow ? x - 57 : x} labelY={y} labelStyle={props.labelStyle} labelBgStyle={props.labelBgStyle}
    label={narrow ? <tspan><title>{reason}</title>{short}</tspan> : props.label} />;
}

const edgeTypes = { order: SceneOrder, reason: ReasonEdge };

/** Keep the reader's current point under the centre of a resized dock. */
function KeepViewCenter() {
  const { getViewport, setViewport } = useReactFlow();
  const width = useStore(s => s.width);
  const height = useStore(s => s.height);
  const last = useRef({ width, height });
  useLayoutEffect(() => {
    if (!width || !height) return;
    const previous = last.current;
    last.current = { width, height };
    if (!previous.width || !previous.height || (width === previous.width && height === previous.height)) return;
    const { x, y, zoom } = getViewport();
    void setViewport({ x: x + (width - previous.width) / 2, y: y + (height - previous.height) / 2, zoom });
  }, [getViewport, height, setViewport, width]);
  return null;
}

interface Props {
  scope: string;
  scenes: PlotNode[];
  edges: PlotEdge[];
  shared: Set<string>;
  selected: string[];
  issueCounts?: Map<string, number>;
  onReview?: (id: string) => void;
  boundaries?: Boundaries;
  clearSelection?: () => void;
  locate: { id: string; token: number } | null;
  readOnly: boolean;
  select: (id: string, multiple?: boolean) => void;
  inspect: (id: string) => void;
  insert: (index: number) => void;
  connect: (from: string, to: string, edge?: PlotEdge) => void;
}

/** React Flow 只负责布局、定位、连线手势。画布拖动不进入编辑队列。 */
export function PlotCanvas(props: Props) {
  const { scenes, edges, selected, readOnly, select, inspect, insert, connect, scope, shared } = props;
  const key = 'storyide:plot-layout:v1:' + scope;
  const theme = useThemeStore(state => state.resolved);
  const [sizes, setSizes] = useState<Record<string, Card['measured']>>({});
  const [positions, setPositions] = useState(() => layoutPositions(key));
  const [expanded, setExpanded] = useState({ previous: false, next: false });
  const [reset, setReset] = useState(0);
  const [view] = useState(() => {
    const cached = readStorageJson<Viewport>(key + ':view');
    return cached && [cached.x, cached.y, cached.zoom].every(Number.isFinite) && cached.zoom > 0
      && (cached.x !== 0 || cached.y !== 0 || cached.zoom !== 1) ? cached : undefined;
  });
  const nodes: (Card | Boundary)[] = scenes.map((scene, i) => ({
    id: scene.id, type: 'scene', selected: selected.includes(scene.id),
    measured: sizes[scene.id],
    position: positions[scene.id] ?? { x: 44, y: 36 + i * 144 },
    data: {
      scene, number: i + 1, shared: shared.has(scene.id), count: props.issueCounts?.get(scene.id) ?? 0,
      onReview: props.onReview,
    },
    ariaLabel: '场景 ' + (i + 1) + ' ' + (scene.title || '待定') + (scene.locked ? ' 已锁定' : '')
      + (props.issueCounts?.get(scene.id) ? ' ' + props.issueCounts.get(scene.id) + ' 条审查建议' : ''),
  }));
  const arrows = useMemo<Edge[]>(() => [
    ...scenes.slice(1).map((scene, i) => ({
      id: 'order:' + scene.id, source: scenes[i].id, target: scene.id,
      sourceHandle: 'out', targetHandle: 'in', type: 'order', selectable: false, focusable: false,
      ariaLabel: '第 ' + (i + 1) + ' 场接第 ' + (i + 2) + ' 场',
      markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--ink-3)' },
      style: { stroke: 'var(--ink-3)', strokeWidth: 1.4 },
      data: { index: i + 1, insert: readOnly ? undefined : insert },
    })),
    ...edges.map(e => {
      const related = selected.includes(e.from) || selected.includes(e.to);
      const reason = e.reason.trim();
      const summary = reason.length > 10 ? reason.slice(0, 10) + '…' : reason;
      return {
        id: 'link:' + e.id, source: e.from, target: e.to, sourceHandle: 'source', targetHandle: 'relation',
        type: related && reason ? 'reason' : 'smoothstep', ariaLabel: edgeLabels[e.kind] + ' ' + e.reason,
        label: related && reason
          ? <tspan><title>{reason}</title>{edgeLabels[e.kind]} · {summary}</tspan>
          : edgeLabels[e.kind],
        markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--accent)' },
        labelStyle: { fill: 'var(--accent-ink)', fontSize: 12, pointerEvents: 'auto' as const },
        labelBgStyle: { fill: 'var(--accent-tint)' },
        style: { stroke: 'var(--accent)', strokeWidth: related ? 2 : 1.5, strokeDasharray: '5 3' },
        data: { edge: e },
      };
    }),
  ], [scenes, edges, selected, readOnly, insert]);

  const { boundaries } = props;
  const links: Edge[] = [];
  const sceneIds = new Set(scenes.map(n => n.id));
  const top = Math.min(...nodes.map(n => n.position.y));
  const bottom = Math.max(...nodes.map(n => n.position.y + (n.measured?.height ?? 84)));
  for (const side of ['previous', 'next'] as const) {
    const item = boundaries?.[side];
    if (!boundaries || (!item && !(side === 'next' && boundaries.openDocuments)) || !scenes.length) continue;
    const prev = side === 'previous';
    const anchor = nodes[prev ? 0 : scenes.length - 1];
    let id = 'boundary-' + side;
    while (sceneIds.has(id)) id += '-';
    nodes.push({
      id, type: 'boundary', selectable: false, draggable: false, connectable: false, focusable: false,
      measured: sizes[id], origin: [0, prev ? 1 : 0],
      position: { x: anchor.position.x, y: prev ? top - 58 : bottom + 58 },
      data: { side, boundaries, expanded: expanded[side], toggle: () => setExpanded(s => ({ ...s, [side]: !s[side] })) },
    });
    const { title, color } = item ? boundaryLabel(item, boundaries.dirty) : { title: '', color: 'var(--line-strong)' };
    links.push({
      id: 'seam:' + side, type: 'straight', source: prev ? id : anchor.id, target: prev ? anchor.id : id,
      sourceHandle: 'out', targetHandle: 'in', data: item ? { side } : undefined, selectable: false, interactionWidth: 28,
      markerEnd: { type: MarkerType.ArrowClosed, color }, style: { stroke: color, strokeDasharray: '3 4', strokeWidth: 1.5 },
      label: title, labelStyle: { fill: color, fontWeight: 500 }, ariaLabel: item ? item.title + ' · ' + title : '章末',
      labelBgStyle: { fill: 'var(--surface)', stroke: 'var(--line)' }, labelBgPadding: [8, 5], labelBgBorderRadius: 10,
    });
  }
  const anchor = props.locate?.id ?? selected[0];
  const entry = anchor && sceneIds.has(anchor) ? [{ id: anchor }] : scenes.slice(0, 2).map(({ id }) => ({ id }));

  return (
    <div className="relative min-h-52 w-full flex-1 overflow-hidden" data-testid="plot-canvas">
      <ReactFlowProvider>
      <div className="absolute inset-x-0 top-0 bottom-10 @xl:bottom-0">
      <ReactFlow<Card | Boundary> key={reset} nodes={nodes} edges={links.length ? [...arrows, ...links] : arrows}
        nodeTypes={nodeTypes} edgeTypes={edgeTypes} colorMode={theme}
        style={{ background: 'transparent' }}
        minZoom={0.18} maxZoom={2} defaultViewport={reset ? undefined : view}
        fitView={!view || !!reset} fitViewOptions={{ nodes: entry, padding: 0.18, minZoom: 1, maxZoom: 1.08 }}
        nodesConnectable={!readOnly} deleteKeyCode={null} multiSelectionKeyCode={null} zoomOnDoubleClick={false}
        proOptions={{ hideAttribution: true }}
        onPaneClick={props.clearSelection}
        onNodeClick={(event, node) => { if (node.type === 'scene') select(node.id, event.shiftKey || event.ctrlKey || event.metaKey); }}
        onNodeDoubleClick={(_, node) => { if (node.type === 'scene') inspect(node.id); }}
        onNodesChange={changes => {
          // 受控节点保留测量结果，右栏缩放后 FitGraphOnScope 才能识别已就绪的节点。
          const measured = changes.flatMap(change => change.type === 'dimensions' && change.dimensions
            ? [[change.id, change.dimensions] as const] : []);
          if (measured.length) setSizes(before => ({ ...before, ...Object.fromEntries(measured) }));
          const moved = changes.filter(change => change.type === 'position' && change.position && sceneIds.has(change.id));
          if (!moved.length) return;
          const next = { ...positions };
          for (const change of moved) {
            if (change.type === 'position' && change.position) next[change.id] = change.position;
          }
          setPositions(next);
          if (moved.some(change => change.type === 'position' && !change.dragging)) writeStorageJson(key, next);
        }}
        onKeyDown={event => {
          if (event.key !== 'Enter' || (event.target as HTMLElement).closest('button')) return;
          const id = (event.target as HTMLElement).closest<HTMLElement>('.react-flow__node')?.dataset.id;
          if (id && sceneIds.has(id)) inspect(id);
        }}
        onEdgeClick={(_, edge) => {
          if (edge.data?.side === 'previous' || edge.data?.side === 'next') {
            const side = edge.data.side;
            const item = boundaries?.[side];
            if (boundaries && item) boundaries.open(side, boundaryLabel(item, boundaries.dirty).view);
            return;
          }
          if (readOnly) return;
          if (edge.data?.edge) connect(edge.source, edge.target, edge.data.edge as PlotEdge);
        }}
        onConnect={({ source, target }) => {
          if (source !== target && sceneIds.has(source) && sceneIds.has(target)) connect(source, target);
        }}
        onMoveEnd={(event, viewport) => { if (event) writeStorageJson(key + ':view', viewport); }}
      >
        {props.locate
          ? <FitGraphOnScope scopeKey={scope} nodeCount={nodes.length} locateRequest={props.locate} />
          : <KeepViewCenter />}
      </ReactFlow>
      </div>
      <div className="absolute inset-x-0 bottom-0 [&>div]:bottom-0 [&>div]:left-0">
        <GraphCanvasControls onResetLayout={() => {
          removeStorageItem(key);
          removeStorageItem(key + ':view');
          setPositions({});
          setReset(value => value + 1);
        }} />
      </div>
      </ReactFlowProvider>
    </div>
  );
}
