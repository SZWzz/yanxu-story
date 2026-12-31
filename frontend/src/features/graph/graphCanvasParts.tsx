import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';
import {
  Handle,
  Position,
  useNodesInitialized,
  useReactFlow,
  useStore,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import { NavArrowDown } from 'iconoir-react';

import { Button } from '../../components/ui/Button';
import { readStorageJson, removeStorageItem, writeStorageJson } from '../../lib/storage';
import { cn } from '../../lib/utils';
import type { StoryGraphEdge, StoryGraphNode, StoryGraphWithheld } from '../../services/story';
import { storyEntityKindLabel, storyGraphStatusLabel } from '../story/storyLabels';
import { GRAPH_NODE_MAX_WIDTH } from './graphLayout';
import {
  ENTITY_KIND_LEGEND,
  edgeFamilyLabel,
  entityKindGlyphClass,
  structuralNodeClass,
} from './graphVisuals';

export type RangeMode = 'full' | 'pov';
export type ReadState<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; value: T }
  | { kind: 'failed'; message: string };

export type Focus = Pick<StoryGraphNode, 'id' | 'type' | 'label'>;

export const CANVAS_WIDTH = 880;
export const GRAPH_LAYOUT_STORAGE_PREFIX = 'storyide:graph-layout:v1:';
export const EMPTY_GRAPH_NODES: StoryGraphNode[] = [];
export const EMPTY_GRAPH_EDGES: StoryGraphEdge[] = [];
export const EMPTY_WITHHELD: StoryGraphWithheld[] = [];

export type CanvasPosition = { x: number; y: number };
export type StoredGraphPositions = { projectId: string; positions: Record<string, CanvasPosition> };
export type FlowGraphNodeData = {
  selectionKey: string;
  storageKey: string;
  label: string;
  kind: string;
  rawKind: string;
  nodeType: string;
  isFocus: boolean;
  status: string;
  withheld: boolean;
  isConnectionSource: boolean;
  canConnect: boolean;
};
export type FlowGraphNode = Node<FlowGraphNodeData, 'storyGraphNode'>;
export type FlowGraphEdge = Edge<{ withheld: boolean }>;

export function readGraphPositions(projectId: string): Record<string, CanvasPosition> {
  const parsed = readStorageJson<Record<string, unknown>>(`${GRAPH_LAYOUT_STORAGE_PREFIX}${projectId}`);
  if (!parsed || typeof parsed !== 'object') return {};
  return Object.fromEntries(
    Object.entries(parsed).flatMap(([key, value]) => {
      if (!value || typeof value !== 'object') return [];
      const position = value as Partial<CanvasPosition>;
      return Number.isFinite(position.x) && Number.isFinite(position.y)
        ? [[key, { x: position.x as number, y: position.y as number }]]
        : [];
    }),
  );
}

export function writeGraphPositions(projectId: string, positions: Record<string, CanvasPosition>) {
  writeStorageJson(`${GRAPH_LAYOUT_STORAGE_PREFIX}${projectId}`, positions);
}

export function clearGraphPositions(projectId: string) {
  removeStorageItem(`${GRAPH_LAYOUT_STORAGE_PREFIX}${projectId}`);
}

export const TYPE_LABEL: Record<StoryGraphNode['type'], string> = {
  entity: '资料',
  chapter: '章节',
  thread: '故事线',
};

export const GRAPH_NODE_TYPES: readonly StoryGraphNode['type'][] = ['entity', 'chapter', 'thread'];
export const GRAPH_NODE_RENDER_CAP = 120;

export function recordTypeLabel(recordType: string) {
  return TYPE_LABEL[recordType as StoryGraphNode['type']] ?? recordType;
}

export const REASON_LABEL: Record<string, string> = {
  not_disclosed_in_scope: '这个身份在读者进度里还没披露。',
  story_time_not_reached: '故事时点还没走到这里。',
  pov_limited: '这条资料只有名单里点名的人能用。',
};

export function nodeKey(node: { id: string; type: string }) {
  return `${node.type}:${node.id}`;
}

export function kindLabel(node: StoryGraphNode) {
  if (node.type !== 'entity') return TYPE_LABEL[node.type];
  const kind = node.kind ?? '';
  return kind === '' ? '资料' : storyEntityKindLabel(kind);
}

export function statusLabel(status: string) {
  return storyGraphStatusLabel(status);
}

function StoryGraphCanvasNode({ data, selected }: NodeProps<FlowGraphNode>) {
  return (
    <div className="relative">
      <Handle
        id="target"
        type="target"
        position={Position.Left}
        isConnectable={data.canConnect}
        aria-label={`连接到${data.label}`}
        data-testid={data.canConnect ? 'graph-connectable-handle' : undefined}
        className={cn(
          '!size-2 !border-2 !border-surface !bg-accent',
          !data.canConnect && '!pointer-events-none !opacity-0',
        )}
      />
      <button
        type="button"
        aria-pressed={selected}
        title={`${data.label} · ${data.kind} · ${data.status}`}
        style={{ maxWidth: GRAPH_NODE_MAX_WIDTH }}
        data-kind={data.kind}
        data-node-type={data.nodeType}
        data-focus={data.isFocus ? 'true' : undefined}
        className={cn(
          'flex h-7 items-center gap-1 rounded-control border px-2.5 text-ui whitespace-nowrap transition-colors',
          data.withheld && 'border-dashed',
          data.isConnectionSource && 'ring-2 ring-accent/40',
          data.isFocus && !selected && 'ring-2 ring-accent/50',
          selected
            ? 'border-accent bg-accent-tint text-accent-ink'
            : data.withheld
              ? 'border-line-strong bg-surface text-ink-3 hover:text-ink-2'
              : cn('border-line-strong hover:bg-hover', structuralNodeClass(data.nodeType)),
        )}
      >
        <span
          aria-hidden
          className={cn(
            'shrink-0',
            data.withheld
              ? 'size-1.5 rounded-full border border-dashed border-line-strong'
              : entityKindGlyphClass(data.rawKind),
          )}
        />
        <span className="min-w-0 truncate">{data.label}</span>
      </button>
      <Handle
        id="source"
        type="source"
        position={Position.Right}
        isConnectable={data.canConnect}
        aria-label={`从${data.label}连接`}
        data-testid={data.canConnect ? 'graph-connectable-handle' : undefined}
        className={cn(
          '!size-2 !border-2 !border-surface !bg-accent',
          !data.canConnect && '!pointer-events-none !opacity-0',
        )}
      />
    </div>
  );
}

export const graphNodeTypes = { storyGraphNode: StoryGraphCanvasNode };

export function graphMotionDuration(duration: number): number {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 0 : duration;
}

export function GraphLegend() {
  const [open, setOpen] = useState(false);
  return (
    <div
      data-testid="graph-legend"
      aria-label="图谱图例"
      className="flex min-h-6 shrink-0 flex-col gap-1 text-meta text-ink-3"
    >
      <button
        type="button"
        aria-expanded={open}
        aria-label={open ? '收起图例' : '展开图例'}
        onClick={() => setOpen((value) => !value)}
        className="flex w-fit items-center gap-1 rounded-chip px-1 text-meta text-ink-3 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        图例
        <NavArrowDown
          aria-hidden
          className={cn('size-3 transition-transform', open && 'rotate-180')}
        />
      </button>
      {open ? (
      <div className="-mx-1 flex min-h-6 items-center gap-x-4 overflow-x-auto px-1 whitespace-nowrap [scrollbar-width:none]">
      <span className="flex items-center gap-1">
        <svg aria-hidden width="18" height="6" viewBox="0 0 18 6">
          <line x1="0" y1="3" x2="18" y2="3" stroke="var(--story-graph-edge)" strokeWidth="1.6" />
        </svg>
        {edgeFamilyLabel('relationship')}
      </span>
      <span className="flex items-center gap-1">
        <svg aria-hidden width="18" height="6" viewBox="0 0 18 6">
          <line x1="0" y1="3" x2="18" y2="3" stroke="var(--story-graph-fact)" strokeWidth="1.6" strokeDasharray="3 3" />
        </svg>
        {edgeFamilyLabel('fact')}
      </span>
      <span className="flex items-center gap-1">
        <svg aria-hidden width="18" height="6" viewBox="0 0 18 6">
          <line x1="0" y1="3" x2="18" y2="3" stroke="var(--story-graph-thread)" strokeWidth="2" />
        </svg>
        {edgeFamilyLabel('thread')}
      </span>
      <span className="flex items-center gap-1">
        <svg aria-hidden width="18" height="6" viewBox="0 0 18 6">
          <line x1="0" y1="3" x2="18" y2="3" stroke="var(--story-graph-edge)" strokeWidth="1.6" strokeDasharray="6 4" />
        </svg>
        身份未披露
      </span>
      <span className="flex shrink-0 items-center gap-x-3">
        {ENTITY_KIND_LEGEND.map((entry) => (
          <span key={entry.label} className="flex items-center gap-1">
            <span aria-hidden className={cn('shrink-0', entityKindGlyphClass(entry.kind))} />
            {entry.label}
          </span>
        ))}
      </span>
      <span className="flex items-center gap-1">
        <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-ink-2" />
        章节（灰底）
      </span>
      <span className="flex items-center gap-1">
        <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-accent-ink" />
        故事线（青底）
      </span>
      </div>
      ) : null}
    </div>
  );
}

export function GraphCanvasControls({ onResetLayout }: { onResetLayout: () => void }) {
  const { fitView, zoomIn, zoomOut } = useReactFlow<FlowGraphNode, FlowGraphEdge>();
  return (
    <div
      role="group"
      aria-label="画布缩放与布局"
      className="absolute bottom-3 left-3 z-10 flex items-center gap-1 rounded-control bg-surface/95 p-1 shadow-card backdrop-blur"
    >
      <Button size="xs" variant="ghost" className="pointer-coarse:min-h-11" aria-label="放大图谱" title="放大" onClick={() => { void zoomIn({ duration: graphMotionDuration(140) }); }}>
        +
      </Button>
      <Button size="xs" variant="ghost" className="pointer-coarse:min-h-11" aria-label="缩小图谱" title="缩小" onClick={() => { void zoomOut({ duration: graphMotionDuration(140) }); }}>
        −
      </Button>
      <Button size="xs" variant="ghost" className="pointer-coarse:min-h-11" aria-label="适配画布" title="适配画布" onClick={() => { void fitView({ padding: 0.18, maxZoom: 1.25, duration: graphMotionDuration(180) }); }}>
        适配
      </Button>
      <span aria-hidden className="mx-1 h-4 w-px bg-line-strong" />
      <Button size="xs" variant="ghost" className="pointer-coarse:min-h-11" aria-label="重置节点布局" title="重置节点布局" onClick={onResetLayout}>
        重置布局
      </Button>
    </div>
  );
}

export function FitGraphOnScope({ scopeKey, nodeCount, locateRequest }: {
  scopeKey: string; nodeCount: number; locateRequest: { id: string; token: number } | null;
}) {
  const { fitView, getNodes, getViewport } = useReactFlow<FlowGraphNode, FlowGraphEdge>();
  const width = useStore((state) => state.width);
  const height = useStore((state) => state.height);
  const nodesInitialized = useNodesInitialized();
  const fittedScope = useRef<string | null>(null);
  const fittedSize = useRef<{ width: number; height: number } | null>(null);
  const locatedRequest = useRef<typeof locateRequest>(null);
  useEffect(() => {
    if (!nodesInitialized || nodeCount === 0 || !width || !height) return;
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        const nodes = getNodes(), selected = nodes.filter((node) => node.selected);
        if (locateRequest && locatedRequest.current !== locateRequest && nodes.some(node => node.id === locateRequest.id)) {
          locatedRequest.current = locateRequest;
          fittedScope.current = scopeKey;
          fittedSize.current = { width, height };
          void fitView({ nodes: [{ id: locateRequest.id }], padding: 0.3, minZoom: 1, maxZoom: 1.25, duration: graphMotionDuration(160) });
          return;
        }
        const { x, y, zoom } = getViewport();
        const visible = (node: FlowGraphNode, whole: boolean) => {
          const left = node.position.x * zoom + x, top = node.position.y * zoom + y;
          const right = left + (node.measured?.width ?? 120) * zoom;
          const bottom = top + (node.measured?.height ?? 28) * zoom;
          return whole ? left >= 0 && right <= width && top >= 0 && bottom <= height : right > 0 && left < width && bottom > 0 && top < height;
        };
        const sameScope = fittedScope.current === scopeKey;
        const prior = fittedSize.current;
        const resized = prior !== null && (
          Math.abs(width / prior.width - 1) >= 0.25 || Math.abs(height / prior.height - 1) >= 0.25
        );
        if (sameScope && !resized && (selected.length ? selected.every(node => visible(node, true)) : nodes.some(node => visible(node, false)))) return;
        fittedScope.current = scopeKey;
        fittedSize.current = { width, height };
        const anchor = selected[0];
        const selectionMinZoom = anchor ? Math.max(0.25, Math.min(
          1,
          (width - 24) / (anchor.measured?.width ?? 120),
          (height - 24) / (anchor.measured?.height ?? 28),
        )) : 1;
        void fitView({
          ...(sameScope && selected.length ? { nodes: selected, minZoom: selectionMinZoom } : {}),
          padding: 0.18, maxZoom: 1.25, duration: graphMotionDuration(160),
        });
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [fitView, getNodes, getViewport, width, height, locateRequest, nodeCount, nodesInitialized, scopeKey]);
  return null;
}

export function failureMessage(result: { kind: string; message?: string; detail?: string }) {
  if (result.kind === 'unauthorized') return '登录状态已失效';
  if (result.kind === 'not-found') return '焦点资料已不存在，请重新选择。';
  if (result.kind === 'refused') return result.message ?? '暂时无法查看这项资料。';
  return authorErrorDetail(result.detail ?? '未知错误');
}
