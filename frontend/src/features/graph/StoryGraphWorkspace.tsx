import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import {
  Background,
  BackgroundVariant,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  useNodesInitialized,
  useNodesState,
  useReactFlow,
  useStore,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import { Label, SearchField, ToggleButton, ToggleButtonGroup } from '@heroui/react';
import './story-graph.css';
import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { Button } from '../../components/ui/Button';
import { WorkspaceEmptyState } from '../../components/ui/WorkspaceEmptyState';
import {
  createRelationship,
  fetchRelationTypes,
  fetchStoryGraph,
  type StoryGraphEdge,
  type StoryGraphNode,
  type StoryGraphProjection,
  type StoryGraphWithheld,
  type StoryRelationTypeOption,
} from '../../services/story';
import { cn } from '../../lib/utils';
import { storyEntityKindLabel, storyGraphStatusLabel, storyRelationTypeLabel } from '../story/storyLabels';
import { GraphTimelineView } from './GraphTimelineView';
import { useThemeStore } from '../../state/theme';

/**
 * 图谱工作面：同一个投影的三种读法（全项目 / 按视角人物 / 焦点邻域）。
 *
 * 三条不能糊的界线：
 * 1. 全量图与 POV 图**不分页** —— 后端只对焦点邻域给 `page`，所以这里也只在焦点态说上限；
 * 2. 侧栏的「它指向 / 谁指向它」是把这一次响应里的 edges 按方向筛一遍，没有第二条接口；
 * 3. 受限记录（`withheld`）留在图上，画成虚线槽＋「身份未披露」。藏起来会让作者以为那条资料
 *    不存在，而事实是它存在、只是这个名字在这个视角里还没披露。
 */

type RangeMode = 'full' | 'pov';
type ReadState<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; value: T }
  | { kind: 'failed'; message: string };

type Focus = Pick<StoryGraphNode, 'id' | 'type' | 'label'>;

const CANVAS_WIDTH = 880;
const GRAPH_NODE_MAX_WIDTH = 320;
const GRAPH_LAYOUT_STORAGE_PREFIX = 'storyide:graph-layout:v1:';
const EMPTY_GRAPH_NODES: StoryGraphNode[] = [];
const EMPTY_GRAPH_EDGES: StoryGraphEdge[] = [];
const EMPTY_WITHHELD: StoryGraphWithheld[] = [];
/** 力导向布图的迭代次数：固定值 ⇒ 同一张图每次落点相同（量具要的是可重复，不是随机好看）。 */
const LAYOUT_ITERATIONS = 140;

type CanvasPosition = { x: number; y: number };
type StoredGraphPositions = { projectId: string; positions: Record<string, CanvasPosition> };
type FlowGraphNodeData = {
  selectionKey: string;
  storageKey: string;
  label: string;
  kind: string;
  status: string;
  withheld: boolean;
  isConnectionSource: boolean;
  canConnect: boolean;
};
type FlowGraphNode = Node<FlowGraphNodeData, 'storyGraphNode'>;
type FlowGraphEdge = Edge<{ withheld: boolean }>;

function readGraphPositions(projectId: string): Record<string, CanvasPosition> {
  try {
    const raw = window.localStorage.getItem(`${GRAPH_LAYOUT_STORAGE_PREFIX}${projectId}`);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    return Object.fromEntries(Object.entries(parsed).flatMap(([key, value]) => {
      if (!value || typeof value !== 'object') return [];
      const position = value as Partial<CanvasPosition>;
      return Number.isFinite(position.x) && Number.isFinite(position.y)
        ? [[key, { x: position.x as number, y: position.y as number }]]
        : [];
    }));
  } catch {
    return {};
  }
}

function writeGraphPositions(projectId: string, positions: Record<string, CanvasPosition>) {
  try {
    window.localStorage.setItem(`${GRAPH_LAYOUT_STORAGE_PREFIX}${projectId}`, JSON.stringify(positions));
  } catch {
    // Layout persistence is a convenience; a disabled/full storage must not block graph editing.
  }
}

function clearGraphPositions(projectId: string) {
  try {
    window.localStorage.removeItem(`${GRAPH_LAYOUT_STORAGE_PREFIX}${projectId}`);
  } catch {
    // Keep the in-memory reset available if browser storage is unavailable.
  }
}

function estimateNodeWidth(label: string) {
  const textWidth = [...label].reduce(
    (width, character) => width + (character <= '\u00ff' ? 7 : 14),
    0,
  );
  return Math.min(GRAPH_NODE_MAX_WIDTH, Math.ceil(textWidth + 32));
}

const TYPE_LABEL: Record<StoryGraphNode['type'], string> = {
  entity: '资料',
  chapter: '章节',
  thread: '故事线',
};

/** 只有这三种是真的节点；「事实」在图里是边，不是节点，所以不在这里假装有个开关。 */
const GRAPH_NODE_TYPES: readonly StoryGraphNode['type'][] = ['entity', 'chapter', 'thread'];

/** 受限存根只报 record_type 字符串；认识的才翻成中文，其余原样说。 */
function recordTypeLabel(recordType: string) {
  return TYPE_LABEL[recordType as StoryGraphNode['type']] ?? recordType;
}

const REASON_LABEL: Record<string, string> = {
  not_disclosed_in_scope: '这个身份在读者进度里还没披露。',
  story_time_not_reached: '故事时点还没走到这里。',
  pov_limited: '这条资料只有名单里点名的人能用。',
};

function nodeKey(node: { id: string; type: string }) {
  return `${node.type}:${node.id}`;
}

/**
 * 类型与状态的中文只从 `storyLabels.ts` 取（2026-11-23 审计 P1-1）。
 *
 * 这里原来自己维护一份 `KIND_LABEL` / `STATUS_LABEL`，与规范表漂移后
 * `world_rule` / `faction` / `planned` / `completed` 都原样显示成英文。
 * 两份表就是两个真相 —— 现在只剩一份。
 */
function kindLabel(node: StoryGraphNode) {
  if (node.type !== 'entity') return TYPE_LABEL[node.type];
  const kind = node.kind ?? '';
  return kind === '' ? '资料' : storyEntityKindLabel(kind);
}

function statusLabel(status: string) {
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
        className={cn(
          'flex h-7 items-center gap-1 rounded-control border px-2.5 text-ui whitespace-nowrap transition-colors',
          data.withheld && 'border-dashed',
          data.isConnectionSource && 'ring-2 ring-accent/40',
          selected
            ? 'border-accent bg-accent-tint text-accent-ink'
            : data.withheld
              ? 'border-line-strong bg-surface text-ink-3 hover:text-ink-2'
              : 'border-line-strong bg-surface text-ink-2 hover:bg-hover',
        )}
      >
        <span
          aria-hidden
          className={cn(
            'size-1.5 shrink-0 rounded-full',
            selected ? 'bg-accent' : data.withheld ? 'border border-dashed border-line-strong' : 'bg-ink-3',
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

const graphNodeTypes = { storyGraphNode: StoryGraphCanvasNode };

function graphMotionDuration(duration: number): number {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 0 : duration;
}

function GraphCanvasControls({ onResetLayout }: { onResetLayout: () => void }) {
  const { fitView, zoomIn, zoomOut } = useReactFlow<FlowGraphNode, FlowGraphEdge>();
  return (
    <div
      role="group"
      aria-label="画布缩放与布局"
      className="absolute bottom-3 left-3 z-10 flex items-center gap-1 rounded-control border border-line bg-surface/95 p-1 shadow-card backdrop-blur"
    >
      <Button size="xs" variant="ghost" aria-label="放大图谱" title="放大" onClick={() => { void zoomIn({ duration: graphMotionDuration(140) }); }}>
        +
      </Button>
      <Button size="xs" variant="ghost" aria-label="缩小图谱" title="缩小" onClick={() => { void zoomOut({ duration: graphMotionDuration(140) }); }}>
        −
      </Button>
      <Button size="xs" variant="ghost" aria-label="适配画布" title="适配画布" onClick={() => { void fitView({ padding: 0.18, maxZoom: 1.25, duration: graphMotionDuration(180) }); }}>
        适配
      </Button>
      <span aria-hidden className="mx-1 h-4 w-px bg-line-strong" />
      <Button size="xs" variant="ghost" aria-label="重置节点布局" title="重置节点布局" onClick={onResetLayout}>
        重置布局
      </Button>
    </div>
  );
}

function FitGraphOnScope({ scopeKey, nodeCount, locateRequest }: {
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
    // 等节点量测和响应式布局稳定；小幅尺寸变化保留平移，大幅缩放重新适配。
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
        // 窗口变化后以作者选中的节点为阅读锚点，避免全图适配把文字压到几像素。
        // 只调整视口；节点坐标和持久化布局保持原值。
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

/**
 * 布图（Figma 214/215 的「图布 · 力导向」）。
 *
 * 设计里节点是**散布**的，不是三列分层 —— 之前按 level 分三列画，关系一多就变成
 * 三条竖线上的点阵，"谁跟谁近"这个唯一的空间信号就没了。
 *
 * 这里是确定性的：起点由 id 的字符和决定（同一张图每次同一个形状），
 * 然后跑固定次数的斥力 + 边上的弹簧 + 向心引力。没有随机数，也没有物理引擎依赖。
 */
function hashSeed(value: string): number {
  let hash = 0;
  for (const char of value) hash = (hash * 31 + char.codePointAt(0)!) % 100000;
  return hash;
}

function layoutGraph(
  nodes: { id: string; type: string; label: string }[],
  edges: StoryGraphEdge[],
  width: number,
  height: number,
): { byKey: Map<string, { x: number; y: number }>; width: number; height: number } {
  const padX = 96;
  const padY = 64;
  if (nodes.length === 0) return { byKey: new Map(), width, height: Math.max(320, height) };

  const nodeWidths = nodes.map(({ label }) => estimateNodeWidth(label));
  const layoutWidth = Math.max(width, ...nodeWidths.map((nodeWidth) => nodeWidth + padX * 2));
  const usableW = Math.max(layoutWidth - padX * 2, 120);
  const usableH = Math.max(height - padY * 2, 120);
  const centre = { x: layoutWidth / 2, y: height / 2 };
  const positions = nodes.map((node, index) => {
    const seed = hashSeed(`${node.type}:${node.id}`);
    // 起点落在一条椭圆上：足够分散，又不会有两条从同一处出发。
    const angle = (seed % 360) * (Math.PI / 180) + index * 0.35;
    const radius = 0.34 + ((seed % 23) / 23) * 0.28;
    return {
      key: nodeKey(node),
      halfWidth: nodeWidths[index] / 2,
      x: centre.x + Math.cos(angle) * usableW * radius,
      y: centre.y + Math.sin(angle) * usableH * radius,
    };
  });
  const indexOf = new Map(positions.map((point, index) => [point.key, index]));
  const links = edges.flatMap((edge) => {
    const source = indexOf.get(`${edge.source_type}:${edge.source}`);
    const target = indexOf.get(`${edge.target_type}:${edge.target}`);
    return source === undefined || target === undefined ? [] : [{ source, target }];
  });

  const repulsion = 6200;
  const springLength = 132;
  const springStrength = 0.06;
  const gravity = 0.012;
  for (let step = 0; step < LAYOUT_ITERATIONS; step += 1) {
    // 配对斥力：节点数由接口的上限兜着（全量图也不分页，但一张小说关系图不会到上千）。
    for (let a = 0; a < positions.length; a += 1) {
      for (let b = a + 1; b < positions.length; b += 1) {
        const dx = positions[b].x - positions[a].x;
        const dy = positions[b].y - positions[a].y;
        const distanceSq = Math.max(dx * dx + dy * dy, 1);
        const force = repulsion / distanceSq;
        const distance = Math.sqrt(distanceSq);
        const fx = (dx / distance) * force;
        const fy = (dy / distance) * force;
        positions[a].x -= fx;
        positions[a].y -= fy;
        positions[b].x += fx;
        positions[b].y += fy;
      }
    }
    for (const link of links) {
      const a = positions[link.source];
      const b = positions[link.target];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const distance = Math.max(Math.sqrt(dx * dx + dy * dy), 1);
      const pull = (distance - springLength) * springStrength;
      const fx = (dx / distance) * pull;
      const fy = (dy / distance) * pull;
      a.x += fx;
      a.y += fy;
      b.x -= fx;
      b.y -= fy;
    }
    for (const point of positions) {
      point.x += (centre.x - point.x) * gravity;
      point.y += (centre.y - point.y) * gravity;
      point.x = Math.min(Math.max(point.x, padX + point.halfWidth), layoutWidth - padX - point.halfWidth);
      point.y = Math.min(Math.max(point.y, padY), height - padY);
    }
  }

  // Force repulsion is center-based; settle remaining pill collisions using their visible label widths.
  const halfHeight = 14;
  const gap = 10;
  for (let pass = 0; pass < Math.min(nodes.length, 16); pass += 1) {
    let moved = false;
    for (let a = 0; a < positions.length; a += 1) {
      for (let b = a + 1; b < positions.length; b += 1) {
        const first = positions[a];
        const second = positions[b];
        const dx = second.x - first.x;
        const dy = second.y - first.y;
        const overlapX = first.halfWidth + second.halfWidth + gap - Math.abs(dx);
        const overlapY = halfHeight * 2 + gap - Math.abs(dy);
        if (overlapX <= 0 || overlapY <= 0) continue;

        const pairSeed = hashSeed(`${first.key}:${second.key}`);
        const directionX = dx === 0 ? (pairSeed % 2 === 0 ? 1 : -1) : Math.sign(dx);
        const directionY = dy === 0 ? (pairSeed % 2 === 0 ? 1 : -1) : Math.sign(dy);
        let axis: 'x' | 'y' = overlapY <= overlapX ? 'y' : 'x';
        const distance = (axis === 'y' ? overlapY : overlapX) / 2 + 0.5;
        if (axis === 'y') {
          const minY = padY + halfHeight;
          const maxY = height - padY - halfHeight;
          const nextFirstY = first.y - directionY * distance;
          const nextSecondY = second.y + directionY * distance;
          if (nextFirstY < minY || nextFirstY > maxY || nextSecondY < minY || nextSecondY > maxY) axis = 'x';
        }
        if (axis === 'x') {
          const xDistance = overlapX / 2 + 0.5;
          first.x = Math.min(Math.max(first.x - directionX * xDistance, padX + first.halfWidth), layoutWidth - padX - first.halfWidth);
          second.x = Math.min(Math.max(second.x + directionX * xDistance, padX + second.halfWidth), layoutWidth - padX - second.halfWidth);
        } else {
          first.y = Math.min(Math.max(first.y - directionY * distance, padY + halfHeight), height - padY - halfHeight);
          second.y = Math.min(Math.max(second.y + directionY * distance, padY + halfHeight), height - padY - halfHeight);
        }
        moved = true;
      }
    }
    if (!moved) break;
  }

  return {
    byKey: new Map(positions.map((point) => [point.key, { x: point.x, y: point.y }])),
    width: layoutWidth,
    height,
  };
}

function failureMessage(result: { kind: string; message?: string; detail?: string }) {
  if (result.kind === 'unauthorized') return '登录状态已失效';
  if (result.kind === 'not-found') return '焦点资料已不存在，请重新选择。';
  if (result.kind === 'refused') return result.message ?? '服务端拒绝了这次读取。';
  return result.detail ?? '未知错误';
}

export function StoryGraphWorkspace({
  projectId,
  projectName,
  onOpenEntity,
  onOpenMaterials,
}: {
  projectId: string;
  projectName: string;
  onOpenEntity: (entityId: string) => void;
  onOpenMaterials?: () => void;
}) {
  const resolvedTheme = useThemeStore((state) => state.resolved);
  const [range, setRange] = useState<RangeMode>('full');
  const [viewerEntityId, setViewerEntityId] = useState('');
  const [focus, setFocus] = useState<Focus | null>(null);
  const [depth, setDepth] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);
  /**
   * 画布 / 清单两种读法（2026-11-22 审计 P1-4）。
   *
   * `docs/FUTURE_WORK.md:46` 要求保留「图的清单替代」：画布是 `role="application"`，
   * 读屏与键盘用户需要一条不依赖空间位置的读法。清单不是第二套导航 —— 点一条节点
   * 仍然回到画布并选中它。
   */
  const [viewMode, setViewMode] = useState<'canvas' | 'list' | 'timeline'>('canvas');
  /**
   * 清单排序（2026-11-23 审计 P2-1）。`null` = 保持后端顺序，不替作者决定。
   * 64 行时想找「关系最多的」只能自己扫，所以度数也要能排。
   */
  const [sort, setSort] = useState<{ key: 'name' | 'kind' | 'status' | 'degree'; dir: 'asc' | 'desc' } | null>(null);
  const [emphasizeSelection, setEmphasizeSelection] = useState(true);
  const [search, setSearch] = useState('');
  const [allLabels, setAllLabels] = useState<boolean | null>(null);
  const selectedDetailRef = useRef<HTMLElement>(null);
  const [locateRequest, setLocateRequest] = useState<{ id: string; token: number } | null>(null);
  useEffect(() => {
    if (!locateRequest) return;
    const frame = requestAnimationFrame(() => selectedDetailRef.current?.focus({ preventScroll: true }));
    return () => cancelAnimationFrame(frame);
  }, [locateRequest]);
  const [hiddenTypes, setHiddenTypes] = useState<ReadonlyArray<StoryGraphNode['type']>>([]);
  const [listing, setListing] = useState<ReadState<StoryGraphProjection>>({ kind: 'loading' });
  const [relationTypes, setRelationTypes] = useState<ReadState<StoryRelationTypeOption[]>>({ kind: 'loading' });
  const [connectionType, setConnectionType] = useState('');
  const [connectMode, setConnectMode] = useState(false);
  const [connectionSourceId, setConnectionSourceId] = useState<string | null>(null);
  const [connectionBusy, setConnectionBusy] = useState(false);
  const [connectionMessage, setConnectionMessage] = useState<{ kind: 'status' | 'error'; text: string } | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [storedGraphPositions, setStoredGraphPositions] = useState<StoredGraphPositions>(() => ({
    projectId,
    positions: readGraphPositions(projectId),
  }));
  const [flowNodes, setFlowNodes, onFlowNodesChange] = useNodesState<FlowGraphNode>([]);
  /** 焦点读法是有上限的；重读用的是同一个焦点，不是「换一个更小的范围」。 */
  const [reloadToken, setReloadToken] = useState(0);
  const graphCanvas = useRef<HTMLDivElement | null>(null);
  const [canvasWidth, setCanvasWidth] = useState(CANVAS_WIDTH);

  const load = useCallback(async () => {
    setRefreshing(true);
    const result = focus
      ? await fetchStoryGraph(projectId, {
        mode: 'focus',
        focusType: focus.type,
        focusId: focus.id,
        depth,
      })
      : range === 'pov' && viewerEntityId !== ''
        ? await fetchStoryGraph(projectId, { mode: 'pov', viewerEntityId })
        : await fetchStoryGraph(projectId, { mode: 'full' });
    setRefreshing(false);
    if (result.kind === 'ok') {
      setListing({ kind: 'ready', value: result.graph });
      return;
    }
    setListing({ kind: 'failed', message: failureMessage(result) });
  }, [projectId, focus, range, viewerEntityId, depth, reloadToken]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    let live = true;
    setRelationTypes({ kind: 'loading' });
    void fetchRelationTypes(projectId).then((result) => {
      if (!live) return;
      if (result.kind === 'ok') {
        setRelationTypes({ kind: 'ready', value: result.types });
        setConnectionType((current) => result.types.some((type) => type.id === current && type.active !== false)
          ? current
          : result.types.find((type) => type.active !== false)?.id ?? '');
      } else {
        setRelationTypes({ kind: 'failed', message: failureMessage(result) });
      }
    });
    return () => {
      live = false;
    };
  }, [projectId]);

  useEffect(() => {
    setStoredGraphPositions({ projectId, positions: readGraphPositions(projectId) });
    setAllLabels(null);
    setEmphasizeSelection(true);
    setLocateRequest(null);
  }, [projectId]);


  const graph = listing.kind === 'ready' ? listing.value : null;
  const showAllLabels = allLabels ?? (graph?.edges.length ?? 0) <= 30;
  const withheld = graph?.withheld ?? EMPTY_WITHHELD;
  const hasGraph = graph !== null;
  const relationLabels = useMemo(() => Object.fromEntries(
    (relationTypes.kind === 'ready' ? relationTypes.value : []).map((type) => [
      type.id,
      storyRelationTypeLabel(type.id, relationTypes.kind === 'ready' ? relationTypes.value : []),
    ]),
  ), [relationTypes]);

  useEffect(() => {
    const element = graphCanvas.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const resizeObserver = new ResizeObserver(([entry]) => {
      setCanvasWidth(Math.max(320, Math.round(entry.contentRect.width)));
    });
    resizeObserver.observe(element);
    setCanvasWidth(Math.max(320, Math.round(element.getBoundingClientRect().width)));
    return () => resizeObserver.disconnect();
  }, [hasGraph]);

  /** 视角人物选项只能来自服务端已经给过的资料节点，不在前端编名单。 */
  const viewerOptions = useMemo(() => {
    const byId = new Map<string, string>();
    for (const node of graph?.nodes ?? EMPTY_GRAPH_NODES) {
      if (node.type === 'entity') byId.set(node.id, node.label);
    }
    return [...byId.entries()];
  }, [graph]);

  const visibleNodes = useMemo(
    () => (graph?.nodes ?? EMPTY_GRAPH_NODES).filter(
      (node) => !hiddenTypes.includes(node.type)
        && (search.trim() === '' || node.label.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())),
    ),
    [graph, hiddenTypes, search],
  );
  const visibleKeys = useMemo(() => new Set(visibleNodes.map(nodeKey)), [visibleNodes]);
  /** 受限记录的键：画虚线边与虚线点用它，别在渲染里再推一遍。 */
  const withheldKeys = useMemo(
    () => new Set(withheld.map((row) => `${row.record_type}:${row.record_id}`)),
    [withheld],
  );
  const selectedNode = (graph?.nodes ?? EMPTY_GRAPH_NODES).find((node) => nodeKey(node) === selected) ?? null;
  /**
   * 一条边留着，要两端都在图上：一端是可见节点，另一端**可以是受限记录** ——
   * 设计 215 明写"节点在图上、边在图上，只是名字不下发"，把这种边筛掉就等于
   * 把「有人指向一个你还不认识的人」这件事从画面上抹掉。
   */
  const visibleEdges = useMemo(() => {
    const onCanvas = (type: string, id: string) =>
      visibleKeys.has(`${type}:${id}`) || withheldKeys.has(`${type}:${id}`);
    return (graph?.edges ?? EMPTY_GRAPH_EDGES).filter(
      (edge) => onCanvas(edge.source_type, edge.source) && onCanvas(edge.target_type, edge.target),
    );
  }, [graph, visibleKeys, withheldKeys]);

  const highlightedNodeKeys = useMemo(() => {
    if (!emphasizeSelection || !selectedNode || connectMode) return null;
    const selectedKey = nodeKey(selectedNode);
    const keys = new Set([selectedKey]);
    for (const edge of visibleEdges) {
      const source = `${edge.source_type}:${edge.source}`;
      const target = `${edge.target_type}:${edge.target}`;
      if (source === selectedKey || target === selectedKey) { keys.add(source); keys.add(target); }
    }
    return keys;
  }, [emphasizeSelection, selectedNode, connectMode, visibleEdges]);

  const points = useMemo(() => {
    // 受限记录也是布图的参与者：不给他们落点，指向他们的边就没有另一头可连
    // （设计 215 那条"指向未披露者的虚线"正是这么画出来的）。
    const layoutNodes = [
      ...visibleNodes.map((node) => ({ id: node.id, type: node.type as string, label: node.label })),
      ...withheld
        .filter((row) => row.graph_kind !== 'edge')
        .map((row) => ({ id: row.record_id, type: row.record_type, label: '身份未披露' })),
    ];
    // 画布高度随可容纳列数变化，避免长标签把节点挤成重叠的一团。
    const widestNode = Math.max(estimateNodeWidth('身份未披露'), ...layoutNodes.map(({ label }) => estimateNodeWidth(label)));
    const columns = Math.max(1, Math.floor(Math.max(120, canvasWidth - 192) / (widestNode + 16)));
    const height = Math.max(360, 120 + Math.ceil(layoutNodes.length / columns) * 120);
    return layoutGraph(layoutNodes, visibleEdges, canvasWidth, height);
  }, [visibleNodes, visibleEdges, withheld, canvasWidth]);

  const effectiveStoredPositions = useMemo(
    () => storedGraphPositions.projectId === projectId
      ? storedGraphPositions.positions
      : readGraphPositions(projectId),
    [projectId, storedGraphPositions],
  );

  const inputFlowNodes = useMemo<FlowGraphNode[]>(() => {
    const makeNode = (
      selectionKey: string,
      storageKey: string,
      layoutKey: string,
      label: string,
      kind: string,
      status: string,
      isWithheld: boolean,
      isEntity: boolean,
    ): FlowGraphNode | null => {
      const point = points.byKey.get(layoutKey);
      if (!point) return null;
      const flowId = `${projectId}::${selectionKey}`;
      return {
        id: flowId,
        type: 'storyGraphNode',
        position: { x: point.x - estimateNodeWidth(label) / 2, y: point.y - 14 },
        selected: selected === selectionKey,
        className: highlightedNodeKeys && !highlightedNodeKeys.has(selectionKey.replace(/^withheld:/, '')) ? 'graph-node-muted' : undefined,
        draggable: true,
        connectable: !isWithheld && connectMode && isEntity,
        data: {
          selectionKey,
          storageKey,
          label,
          kind,
          status,
          withheld: isWithheld,
          isConnectionSource: connectionSourceId === flowId,
          canConnect: !isWithheld && connectMode && isEntity,
        },
      };
    };

    const materialNodes = visibleNodes.flatMap((node) => {
      const flowNode = makeNode(
        nodeKey(node),
        nodeKey(node),
        nodeKey(node),
        node.label,
        kindLabel(node),
        statusLabel(node.status),
        false,
        node.type === 'entity',
      );
      return flowNode ? [flowNode] : [];
    });
    const withheldNodes = withheld
      .filter((row) => row.graph_kind !== 'edge')
      .flatMap((row) => {
        const selectionKey = `withheld:${row.record_type}:${row.record_id}`;
        const layoutKey = `${row.record_type}:${row.record_id}`;
        const flowNode = makeNode(
          selectionKey,
          selectionKey,
          layoutKey,
          '身份未披露',
          recordTypeLabel(row.record_type),
          '受当前范围限制',
          true,
          false,
        );
        return flowNode ? [flowNode] : [];
      });
    return [...materialNodes, ...withheldNodes];
  }, [connectMode, connectionSourceId, highlightedNodeKeys, projectId, points, selected, visibleNodes, withheld]);

  useEffect(() => {
    setFlowNodes((current) => {
      const existingById = new Map(current.map((node) => [node.id, node]));
      return inputFlowNodes.map((node) => {
        const existing = existingById.get(node.id);
        return {
          ...node,
          position: effectiveStoredPositions[node.data.storageKey] ?? existing?.position ?? node.position,
        };
      });
    });
  }, [effectiveStoredPositions, inputFlowNodes, setFlowNodes]);

  const inputFlowEdges = useMemo<FlowGraphEdge[]>(() => visibleEdges.flatMap((edge) => {
    const sourceKey = `${edge.source_type}:${edge.source}`;
    const targetKey = `${edge.target_type}:${edge.target}`;
    const sourceSelectionKey = withheldKeys.has(sourceKey) && !visibleKeys.has(sourceKey)
      ? `withheld:${sourceKey}`
      : sourceKey;
    const targetSelectionKey = withheldKeys.has(targetKey) && !visibleKeys.has(targetKey)
      ? `withheld:${targetKey}`
      : targetKey;
    const toWithheld = sourceSelectionKey.startsWith('withheld:') || targetSelectionKey.startsWith('withheld:');
    const isHighlighted = selectedNode !== null && (
      (edge.source === selectedNode.id && edge.source_type === selectedNode.type)
      || (edge.target === selectedNode.id && edge.target_type === selectedNode.type)
    );
    const muted = highlightedNodeKeys !== null && !isHighlighted;
    return [{
      id: `${projectId}::${edge.id}`,
      source: `${projectId}::${sourceSelectionKey}`,
      target: `${projectId}::${targetSelectionKey}`,
      type: 'default',
      label: toWithheld || muted || (!showAllLabels && !isHighlighted) ? undefined : relationLabels[edge.type] ?? edge.label ?? edge.type,
      labelStyle: { fill: 'var(--ink-3)', fontSize: 11 },
      labelBgStyle: { fill: 'var(--surface)', fillOpacity: 0.96 },
      labelBgPadding: [5, 3] as [number, number],
      labelBgBorderRadius: 4,
      markerEnd: { type: MarkerType.ArrowClosed, color: isHighlighted ? 'var(--accent)' : 'var(--story-graph-edge)' },
      style: {
        stroke: isHighlighted ? 'var(--accent)' : 'var(--story-graph-edge)',
        strokeWidth: isHighlighted ? 1.8 : 1.25,
        opacity: muted ? 0.12 : 1,
        strokeDasharray: toWithheld ? '4 4' : undefined,
      },
      data: { withheld: toWithheld },
      selectable: false,
      deletable: false,
      focusable: false,
    }];
  }), [highlightedNodeKeys, projectId, relationLabels, selectedNode, showAllLabels, visibleEdges, visibleKeys, withheldKeys]);

  const relationTypeOptions = relationTypes.kind === 'ready'
    ? relationTypes.value.filter((type) => type.active !== false)
    : [];
  const canEditConnections = range === 'full'
    && focus === null
    && graph !== null
    && !graph.scope.filtered
    && !graph.scope.limited;

  useEffect(() => {
    if (!canEditConnections) setConnectMode(false);
  }, [canEditConnections]);

  const handleConnect = useCallback(async (connection: Connection) => {
    if (!connectMode || connectionBusy || !connection.source || !connection.target) return;
    const sourceNode = flowNodes.find((node) => node.id === connection.source);
    const targetNode = flowNodes.find((node) => node.id === connection.target);
    const source = graph?.nodes.find((node) => nodeKey(node) === sourceNode?.data.selectionKey);
    const target = graph?.nodes.find((node) => nodeKey(node) === targetNode?.data.selectionKey);
    const relationType = relationTypeOptions.find((type) => type.id === connectionType);

    if (!source || !target || source.type !== 'entity' || target.type !== 'entity') {
      setConnectionMessage({ kind: 'error', text: '只能在两份可见资料之间创建关系。' });
      return;
    }
    if (source.id === target.id) {
      setConnectionMessage({ kind: 'error', text: '关系需要连接两份不同的资料。' });
      return;
    }
    if (!relationType) {
      setConnectionMessage({ kind: 'error', text: '先选择一种可用的关系类型。' });
      return;
    }
    if (relationType.source_kinds?.length && !relationType.source_kinds.includes(source.kind ?? '')) {
      setConnectionMessage({ kind: 'error', text: `「${relationType.label}」不能从这类资料发起。` });
      return;
    }
    if (relationType.target_kinds?.length && !relationType.target_kinds.includes(target.kind ?? '')) {
      setConnectionMessage({ kind: 'error', text: `「${relationType.label}」不能连接到这类资料。` });
      return;
    }

    setConnectionBusy(true);
    setConnectionMessage({ kind: 'status', text: '正在保存关系…' });
    try {
      const result = await createRelationship(projectId, {
        source_entity_id: source.id,
        target_entity_id: target.id,
        relation_type: relationType.id,
      });
      if (result.kind === 'ok') {
        setConnectionMessage({ kind: 'status', text: '关系已保存，正在更新图谱。' });
        setConnectMode(false);
        setConnectionSourceId(null);
        setReloadToken((token) => token + 1);
      } else if (result.kind === 'unknown-outcome') {
        setConnectionMessage({ kind: 'error', text: '关系写入结果未知，正在重读图谱核对；请先不要重复连线。' });
        setConnectMode(false);
        setConnectionSourceId(null);
        setReloadToken((token) => token + 1);
      } else {
        const message = result.kind === 'refused'
          ? result.message
          : result.kind === 'unauthorized'
            ? '登录状态已失效。'
            : result.kind === 'not-found'
              ? '其中一份资料已不存在，请刷新图谱后重试。'
              : result.detail;
        setConnectionMessage({ kind: 'error', text: `关系没有保存：${message}` });
      }
    } catch {
      setConnectionMessage({ kind: 'error', text: '关系写入结果未知，请重读图谱核对后再继续。' });
      setConnectMode(false);
      setConnectionSourceId(null);
      setReloadToken((token) => token + 1);
    } finally {
      setConnectionBusy(false);
    }
  }, [connectionBusy, connectionType, connectMode, flowNodes, graph, projectId, relationTypeOptions]);

  const handleNodeDragStop = useCallback((_event: unknown, node: FlowGraphNode) => {
    const nextPosition = { x: node.position.x, y: node.position.y };
    setStoredGraphPositions((current) => {
      const positions = current.projectId === projectId ? current.positions : readGraphPositions(projectId);
      const updated = { ...positions, [node.data.storageKey]: nextPosition };
      writeGraphPositions(projectId, updated);
      return { projectId, positions: updated };
    });
  }, [projectId]);

  function resetGraphLayout() {
    clearGraphPositions(projectId);
    setStoredGraphPositions({ projectId, positions: {} });
    setFlowNodes(inputFlowNodes.map((node) => ({ ...node })));
  }

  const typeCounts = useMemo(() => {
    const counts = new Map<StoryGraphNode['type'], number>();
    for (const node of graph?.nodes ?? EMPTY_GRAPH_NODES) counts.set(node.type, (counts.get(node.type) ?? 0) + 1);
    return counts;
  }, [graph]);
  const visibleTypeKeys = GRAPH_NODE_TYPES.filter((type) =>
    (typeCounts.get(type) ?? 0) > 0 && !hiddenTypes.includes(type),
  );

  const selectedWithheld = withheld.find(
    (row) => row.graph_kind !== 'edge' && `withheld:${row.record_type}:${row.record_id}` === selected,
  ) ?? null;
  const outgoing = selectedNode ? visibleEdges.filter((edge) => edge.source === selectedNode.id && edge.source_type === selectedNode.type) : [];
  const incoming = selectedNode ? visibleEdges.filter((edge) => edge.target === selectedNode.id && edge.target_type === selectedNode.type) : [];
  const byKey = useMemo(
    () => new Map((graph?.nodes ?? EMPTY_GRAPH_NODES).map((node) => [nodeKey(node), node])),
    [graph],
  );

  const rangeLabel = focus
    ? `邻域 · ${focus.label}`
    : range === 'pov' && viewerEntityId !== ''
      ? `按视角人物 · ${viewerOptions.find(([id]) => id === viewerEntityId)?.[1] ?? viewerEntityId}`
      : '全项目';

  function selectNode(key: string) {
    setSelected((current) => (current === key ? null : key));
  }

  function backToFull() {
    setFocus(null);
    setRange('full');
    setViewerEntityId('');
    setSelected(null);
    setConnectMode(false);
    setConnectionMessage(null);
  }

  return (
    <section aria-label="图谱工作面" data-theme-frame="theme-v2-canvas" className="@container flex h-full min-h-0 w-full min-w-0 flex-col gap-3 overflow-hidden rounded-window bg-page-v2 p-3 shadow-figma-workspace md:p-5">
      <header className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-3 gap-y-2">
        <h1 className="text-display font-semibold">图谱</h1>
        <span data-testid="graph-summary" className="font-mono text-meta text-ink-3">
          {projectName} · {graph?.nodes.length ?? 0} 个节点 · {graph?.edges.length ?? 0} 条关系 · {rangeLabel}
        </span>
        <SearchField
          variant="secondary"
          value={search}
          onChange={setSearch}
          className="ml-auto w-full max-w-[220px] shrink-0 md:w-[220px]"
        >
          <Label className="sr-only">搜索节点</Label>
          <SearchField.Group className="flex h-8 items-center gap-1 rounded-control bg-field px-2.5 text-ink-3">
            <SearchField.SearchIcon className="size-3.5 shrink-0" />
            <SearchField.Input
              placeholder="搜索节点"
              className="min-w-0 flex-1 bg-transparent p-0 text-ui text-ink outline-none placeholder:text-ink-3"
            />
            <SearchField.ClearButton aria-label="清空搜索" />
          </SearchField.Group>
        </SearchField>
      </header>

      <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-4 gap-y-2 text-ui text-ink-2">
        <div className="flex h-8 items-center gap-2">
          <span>读法</span>
          <ToggleButtonGroup
            aria-label="图谱读法"
            selectionMode="single"
            disallowEmptySelection
            selectedKeys={new Set([viewMode])}
            className="h-8 rounded-full bg-line/60 p-0.5"
            onSelectionChange={(keys) => {
              const value = [...keys][0];
              if (value !== 'canvas' && value !== 'list' && value !== 'timeline') return;
              setViewMode(value);
            }}
          >
            <ToggleButton
              id="canvas"
              className="h-7 rounded-full px-3 text-ui data-[selected=true]:bg-surface data-[selected=true]:text-ink data-[selected=true]:shadow-hairline data-[selected=false]:bg-transparent data-[selected=false]:text-ink-2"
            >
              画布
            </ToggleButton>
            <ToggleButton
              id="list"
              className="h-7 rounded-full px-3 text-ui data-[selected=true]:bg-surface data-[selected=true]:text-ink data-[selected=true]:shadow-hairline data-[selected=false]:bg-transparent data-[selected=false]:text-ink-2"
            >
              清单
            </ToggleButton>
            <ToggleButton
              id="timeline"
              className="h-7 rounded-full px-3 text-ui data-[selected=true]:bg-surface data-[selected=true]:text-ink data-[selected=true]:shadow-hairline data-[selected=false]:bg-transparent data-[selected=false]:text-ink-2"
            >
              时间线
            </ToggleButton>
          </ToggleButtonGroup>
        </div>
        <div className="flex h-8 items-center gap-2">
          <span>范围</span>
          <ToggleButtonGroup
            aria-label="图谱范围"
            selectionMode="single"
            disallowEmptySelection
            selectedKeys={new Set([focus ? 'full' : range])}
            className="h-8 rounded-full bg-line/60 p-0.5"
            onSelectionChange={(keys) => {
              const value = [...keys][0];
              if (value !== 'full' && value !== 'pov') return;
              setFocus(null);
              setRange(value);
              setSelected(null);
              setConnectMode(false);
              setConnectionMessage(null);
            }}
          >
            <ToggleButton
              id="full"
              className="h-7 rounded-full px-3 text-ui data-[selected=true]:bg-surface data-[selected=true]:text-ink data-[selected=true]:shadow-hairline data-[selected=false]:bg-transparent data-[selected=false]:text-ink-2"
            >
              全项目
            </ToggleButton>
            <ToggleButton
              id="pov"
              className="h-7 rounded-full px-3 text-ui data-[selected=true]:bg-surface data-[selected=true]:text-ink data-[selected=true]:shadow-hairline data-[selected=false]:bg-transparent data-[selected=false]:text-ink-2"
            >
              按视角人物
            </ToggleButton>
          </ToggleButtonGroup>
        </div>
        {range === 'pov' && !focus ? (
          <div className="flex items-center gap-2">
            <span>视角人物</span>
            <ProjectSelect
              label="视角人物"
              ariaLabel="视角人物"
              value={viewerEntityId}
              placeholder="选一个人物"
              options={viewerOptions.map(([id, label]) => ({ id, label }))}
              onChange={(value) => {
                setViewerEntityId(value ?? '');
                setSelected(null);
              }}
              className="w-[150px] shrink-0"
              labelClassName="sr-only"
              triggerClassName="h-8! min-w-0! rounded-chip! border! border-line! bg-surface! px-2! py-1! text-ui!"
            />
          </div>
        ) : null}
        {focus ? (
          <>
            <div className="flex items-center gap-2">
              <span>展开深度</span>
              <ProjectSelect
                label="图谱展开深度"
                ariaLabel="图谱展开深度"
                value={String(depth)}
                options={[{ id: '1', label: '一跳' }, { id: '2', label: '二跳' }]}
                onChange={(value) => { if (value !== null) setDepth(Number(value)); }}
                className="w-[96px] shrink-0"
                labelClassName="sr-only"
                triggerClassName="h-8! min-w-0! rounded-chip! border! border-line! bg-surface! px-2! py-1! text-ui!"
              />
            </div>
            <Button size="xs" variant="ghost" onClick={backToFull}>切回全项目</Button>
          </>
        ) : null}

        <div className="flex min-h-8 items-center gap-2">
          <span>只看</span>
          <ToggleButtonGroup
            aria-label="图谱节点类型筛选"
            selectionMode="multiple"
            selectedKeys={new Set(visibleTypeKeys)}
            className="flex min-h-8 flex-wrap items-center gap-1"
            onSelectionChange={(keys) => {
              const selectedTypes = new Set([...keys].map(String));
              setHiddenTypes(GRAPH_NODE_TYPES.filter((type) =>
                (typeCounts.get(type) ?? 0) > 0 && !selectedTypes.has(type),
              ));
            }}
          >
            {GRAPH_NODE_TYPES.map((type) => {
              const count = typeCounts.get(type) ?? 0;
              if (count === 0) return null;
              return (
                <ToggleButton
                  key={type}
                  id={type}
                  size="sm"
                  className="inline-flex h-6 items-center gap-1 rounded-chip px-2 text-ui transition-colors data-[selected=true]:bg-accent-tint data-[selected=true]:text-accent-ink data-[selected=false]:bg-inset data-[selected=false]:text-ink-3 data-[selected=false]:line-through"
                >
                  {TYPE_LABEL[type]} <span className="font-mono text-meta">{count}</span>
                </ToggleButton>
              );
            })}
          </ToggleButtonGroup>
        </div>

        {selectedNode && !connectMode ? <Button size="xs" variant="quiet" aria-label="突出直接关联"
          aria-pressed={emphasizeSelection} title="突出选中节点和直接关联，其他节点保留并淡化"
          className={cn('min-h-11 sm:min-h-7', emphasizeSelection && 'bg-accent-tint text-accent-ink')}
          onClick={() => setEmphasizeSelection((value) => !value)}>突出直接关联</Button> : null}
        <Button size="xs" variant="quiet" className="min-h-11 sm:min-h-7" aria-label="显示全部关系名称" aria-pressed={!highlightedNodeKeys && showAllLabels} onClick={() => {
          if (highlightedNodeKeys) { setEmphasizeSelection(false); setAllLabels(true); }
          else setAllLabels(!showAllLabels);
        }}>
          {highlightedNodeKeys ? '关系名称：直接关联' : showAllLabels ? '关系名称：全部' : '关系名称：选中时'}
        </Button>
        <span className="ml-auto text-meta text-ink-3">
          {graph?.page
            ? `当前视图最多显示 ${graph.page.node_limit ?? '—'} 个节点、${graph.page.edge_limit ?? '—'} 条边。`
            : '当前视图最多显示 100 个节点、200 条边。'}
        </span>
      </div>

      {search.trim() && visibleNodes.length > 0 ? (
        <section aria-label="节点搜索结果" className="shrink-0 rounded-control bg-surface px-3 py-2">
          <p className="text-meta text-ink-2">找到 {visibleNodes.length} 个节点{visibleNodes.length > 8 ? ' · 先显示前 8 个，可继续输入缩小范围' : ''} · 选择后查看关联</p>
          <ul className="mt-1 flex max-h-36 flex-wrap gap-1 overflow-y-auto">
            {visibleNodes.slice(0, 8).map(node => (
              <li key={nodeKey(node)} className="min-w-0 max-w-full">
                <Button size="sm" variant="quiet" className="max-w-full min-h-11 sm:min-h-8" aria-label={`定位${node.label}`} onClick={() => { setSearch(''); setSelected(nodeKey(node)); setLocateRequest(current => ({ id: `${projectId}::${nodeKey(node)}`, token: (current?.token ?? 0) + 1 })); }}>
                  <span className="truncate">{node.label}</span><span className="shrink-0 text-meta text-ink-3">{kindLabel(node)}</span>
                </Button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {canEditConnections ? (
        <div className="flex shrink-0 flex-wrap items-center gap-2 text-ui">
          <Button
            size="xs"
            variant={connectMode ? 'primary' : 'secondary'}
            aria-pressed={connectMode}
            disabled={relationTypes.kind !== 'ready' || relationTypeOptions.length === 0 || connectionBusy}
            onClick={() => {
              setConnectMode((current) => !current);
              setConnectionSourceId(null);
              setConnectionMessage(null);
            }}
          >
            {connectMode ? '结束连线' : '连接资料'}
          </Button>
          {connectMode ? (
            <>
              <div className="flex items-center gap-2 text-ink-2">
                <span>关系类型</span>
                <ProjectSelect
                  label="画布关系类型"
                  ariaLabel="画布关系类型"
                  value={connectionType}
                  options={relationTypeOptions.map((type) => ({
                    id: type.id,
                    label: storyRelationTypeLabel(type.id, relationTypeOptions),
                  }))}
                  onChange={(value) => { if (value !== null) setConnectionType(value); }}
                  disabled={connectionBusy}
                  className="w-[144px] shrink-0"
                  labelClassName="sr-only"
                  triggerClassName="h-8! min-w-0! rounded-chip! border! border-line! bg-surface! px-2! py-1! text-ui!"
                />
              </div>
              <span role="status" className="text-meta text-ink-3">
                拖动连接点，或依次点选起点和目标资料。
              </span>
            </>
          ) : null}
          {relationTypes.kind === 'failed' ? (
            <span role="alert" className="text-meta text-red">关系类型读不到：{relationTypes.message}</span>
          ) : null}
          {connectionMessage ? (
            <span role={connectionMessage.kind === 'error' ? 'alert' : 'status'} className={connectionMessage.kind === 'error' ? 'text-meta text-red' : 'text-meta text-ink-3'}>
              {connectionMessage.text}
            </span>
          ) : null}
        </div>
      ) : null}

      {graph?.scope.filtered ? (
        <p role="status" className="shrink-0 rounded-control bg-inset px-3 py-2 text-ui text-ink-2">
          已按所选人物视角过滤。部分资料受当前范围限制，隐藏身份不会显示。
        </p>
      ) : null}

      {/* 上限是服务端算的：三个数照抄 page，不在这里重算一遍，也不把「没截断」说成「有上限」。 */}
      {graph?.page?.truncated ? (
        <div
          data-testid="graph-truncated"
          role="status"
          className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-control border border-line-strong bg-inset px-3 py-2 text-ui text-ink-2"
        >
          <span>
            这一屏到了显示上限：{graph.page.node_limit ?? '—'} 个节点、{graph.page.edge_limit ?? '—'} 条边，
            还有没画出来的部分。
          </span>
          <Button size="xs" variant="secondary" onClick={() => setReloadToken((token) => token + 1)}>
            重读这一屏
          </Button>
        </div>
      ) : null}

      {listing.kind === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取图谱…</p> : null}
      {listing.kind === 'failed' ? (
        <div className="flex flex-wrap items-center gap-3 text-ui">
          <p role="alert" className="min-w-0 break-words text-red">图谱读不到：{listing.message}</p>
          <Button size="sm" variant="quiet" disabled={refreshing} onClick={() => void load()}>重新读取图谱</Button>
        </div>
      ) : null}

      {graph ? (
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto @3xl:flex-row @3xl:overflow-hidden">
          {viewMode === 'timeline' ? (
            <GraphTimelineView projectId={projectId} />
          ) : viewMode === 'list' ? (
            visibleNodes.length === 0 ? (
              <WorkspaceEmptyState
                className="rounded-card bg-surface shadow-card"
                label="图谱空状态"
                title={search.trim() || hiddenTypes.length ? '没有匹配的节点' : '从故事资料连接起图谱'}
                description={search.trim() || hiddenTypes.length
                  ? '调整搜索或显示类型，查看这个范围中的节点。'
                  : '已建立的人物、地点、章节与故事线会显示在这里。'}
                action={search.trim() || hiddenTypes.length
                  ? { label: '清除图谱筛选', onClick: () => { setSearch(''); setHiddenTypes([]); } }
                  : focus || range !== 'full'
                    ? { label: '返回全项目', onClick: backToFull }
                    : onOpenMaterials ? { label: '前往故事资料', onClick: onOpenMaterials } : undefined}
              />
            ) : (
            <GraphListView
              nodes={visibleNodes}
              edges={visibleEdges}
              withheld={withheld}
              relationLabels={relationLabels}
              sort={sort}
              onSortChange={setSort}
              onSelect={(key) => {
                // 清单不是第二套导航：选中后回到画布，让作者接着看空间关系。
                setSelected(key);
                setViewMode('canvas');
              }}
            />
            )
          ) : (
          <div
            ref={graphCanvas}
            data-testid="graph-canvas"
            aria-label="可交互图谱画布"
            className="relative min-h-[360px] min-w-0 flex-1 overflow-hidden rounded-card bg-surface shadow-card @3xl:min-h-0"
          >
            {refreshing ? <p role="status" className="absolute top-2 left-3 z-10 text-meta text-ink-3">正在更新图谱…</p> : null}
            {inputFlowNodes.length === 0 ? (
              <WorkspaceEmptyState
                className="absolute inset-0 z-10"
                label="图谱空状态"
                title={search.trim() || hiddenTypes.length ? '没有匹配的节点' : '从故事资料连接起图谱'}
                description={search.trim() || hiddenTypes.length
                  ? '调整搜索或显示类型，查看这个范围中的节点。'
                  : '已建立的人物、地点、章节与故事线会显示在这里。'}
                action={search.trim() || hiddenTypes.length
                  ? { label: '清除图谱筛选', onClick: () => { setSearch(''); setHiddenTypes([]); } }
                  : focus || range !== 'full'
                    ? { label: '返回全项目', onClick: backToFull }
                    : onOpenMaterials ? { label: '前往故事资料', onClick: onOpenMaterials } : undefined}
              />
            ) : null}
            <ReactFlow<FlowGraphNode, FlowGraphEdge>
              colorMode={resolvedTheme}
              nodes={flowNodes}
              edges={inputFlowEdges}
              nodeTypes={graphNodeTypes}
              onNodesChange={onFlowNodesChange}
              onNodeClick={(_event, node) => {
                if (!connectMode) {
                  selectNode(node.data.selectionKey);
                  return;
                }
                if (!node.data.storageKey.startsWith('entity:')) {
                  setConnectionMessage({ kind: 'error', text: '只能连接两份资料，章节和故事线不能作为端点。' });
                  return;
                }
                if (!connectionSourceId) {
                  setConnectionSourceId(node.id);
                  setConnectionMessage({ kind: 'status', text: `已选起点：${node.data.label}。再选一份资料作为目标。` });
                  return;
                }
                if (connectionSourceId === node.id) {
                  setConnectionMessage({ kind: 'error', text: '请选择另一份资料作为目标。' });
                  return;
                }
                void handleConnect({
                  source: connectionSourceId,
                  target: node.id,
                  sourceHandle: 'source',
                  targetHandle: 'target',
                });
              }}
              onPaneClick={() => setSelected(null)}
              onNodeDragStop={handleNodeDragStop}
              onConnect={(connection) => { void handleConnect(connection); }}
              isValidConnection={(connection) => {
                if (!connection.source || !connection.target || connection.source === connection.target) return false;
                const source = flowNodes.find((node) => node.id === connection.source);
                const target = flowNodes.find((node) => node.id === connection.target);
                return source?.data.storageKey.startsWith('entity:') === true
                  && target?.data.storageKey.startsWith('entity:') === true;
              }}
              nodesConnectable={connectMode && canEditConnections}
              nodesDraggable
              nodesFocusable
              edgesFocusable={false}
              elementsSelectable={false}
              panOnDrag
              zoomOnScroll
              minZoom={0.25}
              maxZoom={2.5}
              fitView
              fitViewOptions={{ padding: 0.18, maxZoom: 1.25 }}
              deleteKeyCode={null}
              proOptions={{ hideAttribution: true }}
              className="h-full w-full"
              style={{ minHeight: 360 }}
            >
              <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="var(--line-strong)" />
              <GraphCanvasControls onResetLayout={resetGraphLayout} />
              <FitGraphOnScope
                scopeKey={`${projectId}:${range}:${focus?.id ?? viewerEntityId}`}
                nodeCount={flowNodes.length}
                locateRequest={locateRequest}
              />
            </ReactFlow>
          </div>
          )}

          {selectedWithheld || selectedNode ? (
            <aside
              aria-label="选中节点"
              ref={selectedDetailRef}
              tabIndex={-1}
              className="w-full shrink-0 overflow-y-auto rounded-card bg-surface p-4 shadow-card @3xl:w-60"
            >
              <div className="mb-2 flex justify-end">
                <Button size="xs" variant="quiet" aria-label="关闭节点详情" onClick={() => {
                  graphCanvas.current?.querySelector<HTMLButtonElement>('.react-flow__node.selected button')?.focus();
                  setSelected(null);
                }}>关闭</Button>
              </div>
              {selectedWithheld ? (
                <WithheldDetail row={selectedWithheld} onBackToFull={backToFull} />
              ) : selectedNode ? (
                <NodeDetail
                  node={selectedNode}
                  graph={graph}
                  outgoing={outgoing}
                  incoming={incoming}
                  byKey={byKey}
                  relationLabels={relationLabels}
                  onSelect={selectNode}
                  onFocus={(node) => {
                    setFocus({ id: node.id, type: node.type, label: node.label });
                    setDepth(1);
                    setSelected(null);
                  }}
                  onOpenEntity={onOpenEntity}
                />
              ) : null}
            </aside>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

/**
 * 图谱的清单读法（2026-11-22 审计 P1-4）。
 *
 * 画布是 `role="application"`：读屏用户拿不到"哪个节点连着哪个"的空间信息，
 * 键盘用户要按 Tab 逐个走 42 个节点才知道图里有什么。清单把同一份投影摊成两张表，
 * 数量、类型、关系名都来自服务端这一次的响应，不另算。
 *
 * 它**不是**第二套导航：点一条节点只是选中它并回到画布，作者接着看空间关系。
 */
type GraphSortKey = 'name' | 'kind' | 'status' | 'degree';
type GraphSort = { key: GraphSortKey; dir: 'asc' | 'desc' } | null;

function GraphListView({
  nodes,
  edges,
  withheld,
  relationLabels,
  sort,
  onSortChange,
  onSelect,
}: {
  nodes: StoryGraphNode[];
  edges: StoryGraphProjection['edges'];
  withheld: StoryGraphWithheld[];
  relationLabels: Record<string, string>;
  sort: GraphSort;
  onSortChange: (next: GraphSort) => void;
  onSelect: (key: string) => void;
}) {
  const labelOf = (type: string, id: string) => {
    const node = nodes.find((row) => row.type === type && row.id === id);
    if (node) return node.label;
    const hidden = withheld.find((row) => row.graph_kind !== 'edge' && row.record_type === type && row.record_id === id);
    return hidden ? '身份未披露' : id;
  };
  const degree = new Map<string, number>();
  for (const edge of edges) {
    degree.set(`${edge.source_type}:${edge.source}`, (degree.get(`${edge.source_type}:${edge.source}`) ?? 0) + 1);
    degree.set(`${edge.target_type}:${edge.target}`, (degree.get(`${edge.target_type}:${edge.target}`) ?? 0) + 1);
  }

  /** 点同一列表头切换方向；换列时从升序开始（度数从高到低更常用，所以它反过来）。 */
  const toggleSort = (key: GraphSortKey) => {
    if (sort?.key === key) {
      onSortChange({ key, dir: sort.dir === 'asc' ? 'desc' : 'asc' });
      return;
    }
    onSortChange({ key, dir: key === 'degree' ? 'desc' : 'asc' });
  };
  const ariaSort = (key: GraphSortKey) =>
    sort?.key === key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none';

  const sortedNodes = (() => {
    if (!sort) return nodes;
    const factor = sort.dir === 'asc' ? 1 : -1;
    const value = (node: StoryGraphNode) => {
      if (sort.key === 'name') return node.label;
      if (sort.key === 'kind') return kindLabel(node);
      if (sort.key === 'status') return statusLabel(node.status);
      return degree.get(nodeKey(node)) ?? 0;
    };
    return [...nodes].sort((left, right) => {
      const a = value(left);
      const b = value(right);
      if (typeof a === 'number' && typeof b === 'number') return (a - b) * factor;
      return String(a).localeCompare(String(b), 'zh-CN') * factor;
    });
  })();

  /**
   * 表头按钮。写成普通函数而不是内联组件：内联组件每次渲染都是新类型，
   * React 会卸载重建整棵子树，`aria-sort` 与焦点都会丢。
   */
  const sortHeader = (label: string, sortKey: GraphSortKey, align?: 'right') => (
    <th scope="col" aria-sort={ariaSort(sortKey)} className={`pb-1 font-normal ${align === 'right' ? 'text-right' : ''}`}>
      <button
        type="button"
        onClick={() => toggleSort(sortKey)}
        className="inline-flex min-h-8 items-center gap-1 rounded-chip px-1 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        {label}
        <span aria-hidden className="text-meta">{sort?.key === sortKey ? (sort.dir === 'asc' ? '↑' : '↓') : '↕'}</span>
      </button>
    </th>
  );

  return (
    <div
      data-testid="graph-list"
      className="flex min-h-0 min-w-0 flex-1 flex-col gap-4 overflow-y-auto rounded-card bg-surface p-4 shadow-card"
    >
      <section aria-label="节点清单">
        <h2 className="text-ui font-semibold text-ink">节点 · {nodes.length}</h2>
        <table className="mt-2 w-full table-fixed border-collapse text-ui">
          <thead>
            <tr className="text-left text-meta text-ink-3">
              {sortHeader('名称', 'name')}
              {sortHeader('类型', 'kind')}
              {sortHeader('状态', 'status')}
              {sortHeader('关系', 'degree', 'right')}
            </tr>
          </thead>
          <tbody>
            {sortedNodes.map((node) => {
              const key = nodeKey(node);
              return (
                <tr key={key} data-testid="graph-list-node" className="border-t border-line-soft">
                  <td className="min-w-0 py-1 pr-2">
                    <button
                      type="button"
                      onClick={() => onSelect(key)}
                      className="min-h-11 w-full min-w-0 break-words text-left text-ink hover:text-accent-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent sm:min-h-8 [overflow-wrap:anywhere]"
                    >
                      {node.label}
                    </button>
                  </td>
                  <td className="py-1 pr-2 text-ink-2">{kindLabel(node)}</td>
                  <td className="py-1 pr-2 text-ink-3">{statusLabel(node.status)}</td>
                  <td className="py-1 text-right font-mono text-meta text-ink-3">{degree.get(key) ?? 0}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      <section aria-label="关系清单">
        <h2 className="text-ui font-semibold text-ink">关系 · {edges.length}</h2>
        <table className="mt-2 w-full table-fixed border-collapse text-ui">
          <thead>
            <tr className="text-left text-meta text-ink-3">
              <th scope="col" className="w-[38%] pb-1 font-normal">起点</th>
              <th scope="col" className="w-[24%] pb-1 font-normal">关系</th>
              <th scope="col" className="w-[38%] pb-1 font-normal">终点</th>
            </tr>
          </thead>
          <tbody>
            {edges.map((edge) => (
              <tr key={edge.id} data-testid="graph-list-edge" className="border-t border-line-soft">
                <td className="min-w-0 py-1 pr-2 break-words text-ink [overflow-wrap:anywhere]">
                  {labelOf(edge.source_type, edge.source)}
                </td>
                <td className="py-1 pr-2 text-ink-2">{relationLabels[edge.type] ?? edge.label ?? edge.type}</td>
                <td className="min-w-0 py-1 break-words text-ink [overflow-wrap:anywhere]">
                  {labelOf(edge.target_type, edge.target)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

function LinkList({
  title,
  rows,
  direction,
  selectedKey,
  byKey,
  relationLabels,
  onSelect,
}: {
  title: string;
  rows: StoryGraphProjection['edges'];
  /** 这一段列的是本节点的出发边还是到达边；另一端就是另一头。 */
  direction: 'out' | 'in';
  selectedKey: string;
  byKey: Map<string, StoryGraphNode>;
  relationLabels: Record<string, string>;
  onSelect: (key: string) => void;
}) {
  return (
    <section>
      <h3 className="text-ui font-medium text-ink">{title}</h3>
      {rows.length === 0 ? (
        <p className="mt-2 text-meta text-ink-3">没有。</p>
      ) : (
        <ul className="mt-2 flex flex-col gap-2">
          {rows.map((edge) => {
            const key = direction === 'out'
              ? `${edge.target_type}:${edge.target}`
              : `${edge.source_type}:${edge.source}`;
            const node = key === selectedKey ? null : byKey.get(key) ?? null;
            return (
              <li key={edge.id} className="flex min-h-11 min-w-0 items-start gap-2 rounded-control bg-inset px-2.5 py-2 text-ui sm:min-h-8">
                <button
                  type="button"
                  className="min-w-0 flex-1 break-words text-left text-ink [overflow-wrap:anywhere] hover:text-accent-ink"
                  onClick={() => onSelect(key)}
                >
                  {node?.label ?? '身份未披露'}
                </button>
                <span className="shrink-0 text-meta text-ink-3">{relationLabels[edge.type] ?? edge.label ?? edge.type}</span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function NodeDetail({
  node,
  graph,
  outgoing,
  incoming,
  byKey,
  relationLabels,
  onSelect,
  onFocus,
  onOpenEntity,
}: {
  node: StoryGraphNode;
  graph: StoryGraphProjection;
  outgoing: StoryGraphProjection['edges'];
  incoming: StoryGraphProjection['edges'];
  byKey: Map<string, StoryGraphNode>;
  relationLabels: Record<string, string>;
  onSelect: (key: string) => void;
  onFocus: (node: StoryGraphNode) => void;
  onOpenEntity: (entityId: string) => void;
}) {
  const degree = new Set([...outgoing, ...incoming].map((edge) => edge.id)).size;
  return (
    <div className="flex flex-col">
      <div className="flex h-6 items-center gap-2 text-meta text-ink-3">
        <span aria-hidden className="size-2 shrink-0 rounded-full bg-accent" />
        <span>选中节点</span>
      </div>
      <header className="mt-2 flex min-h-7 flex-wrap items-start gap-2">
        <h2 className="min-w-0 max-w-full break-words [overflow-wrap:anywhere] text-display font-semibold">{node.label}</h2>
        <span className="shrink-0 rounded-chip bg-accent-tint px-2 py-0.5 text-meta text-accent-ink">{kindLabel(node)}</span>
      </header>
      <p className="mt-2 min-h-5 text-ui text-ink-2">{statusLabel(node.status)}</p>
      <dl className="mt-4 grid grid-cols-[96px_minmax(0,1fr)] gap-x-4">
        {[
          ['关联总数', degree],
          ['它指向', outgoing.length],
          ['谁指向它', incoming.length],
        ].map(([label, value]) => (
          <div key={label} className="col-span-2 grid h-8 grid-cols-[96px_minmax(0,1fr)] items-center gap-4">
            <dt className="text-meta text-ink-3">{label}</dt>
            <dd className="font-mono text-meta text-ink">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-4 border-t border-line-soft pt-4">
        <LinkList title="它指向" rows={outgoing} direction="out" selectedKey={nodeKey(node)} byKey={byKey} relationLabels={relationLabels} onSelect={onSelect} />
      </div>
      <div className="mt-3 border-t border-line-soft pt-3">
        <LinkList title="谁指向它" rows={incoming} direction="in" selectedKey={nodeKey(node)} byKey={byKey} relationLabels={relationLabels} onSelect={onSelect} />
      </div>
      {graph.scope.limited ? (
        <p className="mt-3 border-t border-line-soft pt-3 text-meta text-orange">
          这一屏有 {graph.withheld.filter((row) => row.graph_kind !== 'edge').length} 条记录受当前范围限制，只显示形态。
        </p>
      ) : null}
      <div className="mt-4 flex flex-col gap-2 border-t border-line-soft pt-4">
        <Button className="h-8 w-full rounded-control!" size="sm" variant="accent" onClick={() => onFocus(node)}>以它为焦点看邻域</Button>
        {node.type === 'entity' ? (
          <Button className="h-8 w-full rounded-control! bg-field shadow-none hover:bg-hover" size="sm" variant="quiet" onClick={() => onOpenEntity(node.id)}>打开资料</Button>
        ) : null}
      </div>
    </div>
  );
}

function WithheldDetail({ row, onBackToFull }: { row: StoryGraphWithheld; onBackToFull: () => void }) {
  const reason = REASON_LABEL[row.reason ?? ''] ?? '这一条在当前范围里不下发名字与简介。';
  return (
    <div className="flex flex-col">
      <div className="flex h-6 items-center gap-2 text-meta text-ink-3">
        <span aria-hidden className="size-2 shrink-0 rounded-full border border-dashed border-line-strong" />
        <span>选中节点</span>
      </div>
      <header className="mt-2 flex min-h-7 items-center gap-2">
        <h2 className="truncate text-title font-semibold text-ink">身份未披露</h2>
        <span className="shrink-0 rounded-chip bg-inset px-2 py-0.5 text-meta text-ink-2">{recordTypeLabel(row.record_type)}</span>
      </header>
      <p className="mt-3 text-ui text-ink-2">
        能看到的只有形态：节点在图上、边在图上，但名字与简介不下发。
      </p>
      <section className="mt-4 border-t border-line-soft pt-4">
        <h3 className="text-ui font-medium text-ink">为什么看不到</h3>
        <p className="mt-1 text-ui text-ink-2">{reason}</p>
      </section>
      <div className="mt-4 border-t border-line-soft pt-4">
        <Button className="h-8 w-full rounded-control!" size="sm" variant="accent" onClick={onBackToFull}>切回全项目</Button>
      </div>
    </div>
  );
}
