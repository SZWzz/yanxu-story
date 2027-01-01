import { authorErrorDetail } from '../../lib/authorLabels';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { GraphUp, NavArrowDown } from 'iconoir-react';

import {
  Background,
  BackgroundVariant,
  MarkerType,
  ReactFlow,
  useNodesState,
  type Connection,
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
  type StoryGraphNode,
  type StoryGraphProjection,
  type StoryRelationTypeOption,
} from '../../services/story';
import { cn } from '../../lib/utils';
import {
  MATERIAL_GROUP_ORDER,
  storyEntityKindLabel,
  storyGraphStatusLabel,
  storyRelationTypeLabel,
} from '../story/storyLabels';
import { GraphTimelineView } from './GraphTimelineView';
import { estimateNodeWidth, layoutGraph } from './graphLayout';
import {
  edgeLabel,
  edgeVisual,
  entityKindGlyphClass,
  matchNode,
  normalizeFamily,
} from './graphVisuals';
import { useThemeStore } from '../../state/theme';
import {
  CANVAS_WIDTH,
  EMPTY_GRAPH_EDGES,
  EMPTY_GRAPH_NODES,
  EMPTY_WITHHELD,
  FitGraphOnScope,
  GRAPH_NODE_RENDER_CAP,
  GRAPH_NODE_TYPES,
  GraphCanvasControls,
  GraphLegend,
  TYPE_LABEL,
  clearGraphPositions,
  failureMessage,
  graphNodeTypes,
  kindLabel,
  nodeKey,
  readGraphPositions,
  recordTypeLabel,
  writeGraphPositions,
  type FlowGraphEdge,
  type FlowGraphNode,
  type Focus,
  type RangeMode,
  type ReadState,
  type StoredGraphPositions,
} from './graphCanvasParts';
import {
  GraphListView,
  NodeDetail,
  WithheldDetail,
} from './GraphInspectorPanels';

// React Flow syncs changed options by reference. A new object during a render
// would overwrite a single-node fit queued for the next animation frame.
const INITIAL_FIT_OPTIONS = { padding: 0.18, maxZoom: 1.25 };

type GraphWorkspaceProps = {
  projectId: string;
  projectName: string;
  onOpenEntity: (entityId: string) => void;
  /** 章节节点也能直接跳到正文：图谱上看到一章，不该再回文稿区自己找。 */
  onOpenChapter?: (chapterId: string) => void;
  onOpenMaterials?: () => void;
  /** 停靠在右侧 Dock 时隐藏页面自己的标题，避免与 Dock 标签重复。 */
  docked?: boolean;
};

export function StoryGraphWorkspace(props: GraphWorkspaceProps) {
  // Project-local filters, focus and the previous projection must change together.
  return <ProjectGraph key={props.projectId} {...props} />;
}

function ProjectGraph({
  projectId,
  projectName,
  onOpenEntity,
  onOpenChapter,
  onOpenMaterials,
  docked = false,
}: GraphWorkspaceProps) {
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
  /** 资料类别（人物/地点/组织…）单独一档：八种资料塞进一个「资料」桶等于没筛。 */
  const [hiddenKinds, setHiddenKinds] = useState<string[]>([]);
  /** 筛选默认收起，把画布高度还给关系图。 */
  const [filtersOpen, setFiltersOpen] = useState(false);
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

  useEffect(() => {
    let current = true;
    setRefreshing(true);
    const request = focus
      ? fetchStoryGraph(projectId, {
        mode: 'focus',
        focusType: focus.type,
        focusId: focus.id,
        depth,
      })
      : range === 'pov' && viewerEntityId !== ''
        ? fetchStoryGraph(projectId, { mode: 'pov', viewerEntityId })
        : fetchStoryGraph(projectId, { mode: 'full' });
    void request.then((result) => {
      if (!current) return;
      setRefreshing(false);
      setListing(result.kind === 'ok'
        ? { kind: 'ready', value: result.graph }
        : { kind: 'failed', message: failureMessage(result) });
    });
    return () => { current = false; };
  }, [projectId, focus, range, viewerEntityId, depth, reloadToken]);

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

  const graph = listing.kind === 'ready' ? listing.value : null;
  const showAllLabels = allLabels ?? (graph?.edges.length ?? 0) <= 30;
  const withheld = graph?.withheld ?? EMPTY_WITHHELD;
  const hasGraph = graph !== null;
  const emptyProject = graph?.nodes.length === 0 && !graph.edges.length && !withheld.length
    && !graph.scope.filtered && !graph.page?.truncated && range === 'full' && !focus
    && !search && !hiddenTypes.length && !hiddenKinds.length && !connectMode;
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
  /** 出现在这次投影里的资料类别，按图例顺序排，后面跟着表外类别。 */
  const kindOptions = useMemo(() => {
    const counts = new Map<string, number>();
    for (const node of graph?.nodes ?? EMPTY_GRAPH_NODES) {
      if (node.type !== 'entity') continue;
      const kind = node.kind ?? '';
      counts.set(kind, (counts.get(kind) ?? 0) + 1);
    }
    const order = MATERIAL_GROUP_ORDER.filter((kind) => counts.has(kind));
    const extra = [...counts.keys()].filter((kind) => !MATERIAL_GROUP_ORDER.includes(kind)).sort();
    return [...order, ...extra].map((kind) => ({
      kind,
      label: storyEntityKindLabel(kind),
      count: counts.get(kind) ?? 0,
    }));
  }, [graph]);

  const viewerOptions = useMemo(() => {
    const byId = new Map<string, string>();
    for (const node of graph?.nodes ?? EMPTY_GRAPH_NODES) {
      if (node.type === 'entity') byId.set(node.id, node.label);
    }
    return [...byId.entries()];
  }, [graph]);

  const filteredNodes = useMemo(
    () => (graph?.nodes ?? EMPTY_GRAPH_NODES).filter(
      (node) => !hiddenTypes.includes(node.type)
        && !(node.type === 'entity' && hiddenKinds.includes(node.kind ?? ''))
        && (search.trim() === '' || matchNode(node, search) !== null),
    ),
    [graph, hiddenTypes, hiddenKinds, search],
  );

  /**
   * 画布上限：布局是 O(n²)×140 次迭代跑在主线程，节点上千会直接卡住；而且那样的
   * 一团也没有作者读得懂的信息。超出就按度数取前 N 个，并明说截掉了多少。
   */
  const degreeByKey = useMemo(() => {
    const degrees = new Map<string, number>();
    for (const edge of graph?.edges ?? EMPTY_GRAPH_EDGES) {
      const source = `${edge.source_type}:${edge.source}`;
      const target = `${edge.target_type}:${edge.target}`;
      degrees.set(source, (degrees.get(source) ?? 0) + 1);
      degrees.set(target, (degrees.get(target) ?? 0) + 1);
    }
    return degrees;
  }, [graph]);

  const cappedNodes = useMemo(() => {
    if (filteredNodes.length <= GRAPH_NODE_RENDER_CAP) return filteredNodes;
    return [...filteredNodes]
      .sort((left, right) => (degreeByKey.get(nodeKey(right)) ?? 0) - (degreeByKey.get(nodeKey(left)) ?? 0))
      .slice(0, GRAPH_NODE_RENDER_CAP);
  }, [filteredNodes, degreeByKey]);

  const visibleNodes = cappedNodes;
  const cappedAway = filteredNodes.length - cappedNodes.length;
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
      ...visibleNodes.map((node) => ({
        id: node.id,
        type: node.type as string,
        label: node.label,
        kind: node.kind ?? '',
      })),
      ...withheld
        .filter((row) => row.graph_kind !== 'edge')
        .map((row) => ({ id: row.record_id, type: row.record_type, label: '身份未披露', kind: '' })),
    ];
    // 画布高度按"能放下多少行"算，但要贴近可视区的长宽比：只按最宽标签算列数时，
    // 56 个节点会得到 1700px 高的画布，fitView 一缩放字就小到读不出。
    const widestNode = Math.max(estimateNodeWidth('身份未披露'), ...layoutNodes.map(({ label }) => estimateNodeWidth(label)));
    const widthColumns = Math.max(1, Math.floor(Math.max(120, canvasWidth - 192) / (widestNode + 16)));
    const aspectColumns = Math.max(1, Math.round(Math.sqrt(layoutNodes.length * 1.6)));
    const columns = Math.max(widthColumns, aspectColumns);
    const height = Math.max(360, 120 + Math.ceil(layoutNodes.length / columns) * 132);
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
      nodeType: string,
      rawKind: string,
      isFocus = false,
    ): FlowGraphNode | null => {
      const point = points.byKey.get(layoutKey);
      if (!point) return null;
      const flowId = `${projectId}::${selectionKey}`;
      return {
        id: flowId,
        type: 'storyGraphNode',
        position: { x: point.x - estimateNodeWidth(label) / 2, y: point.y - 14 },
        selected: selected === selectionKey,
        zIndex: selected === selectionKey ? 10 : isFocus ? 5 : 1,
        className: highlightedNodeKeys && !highlightedNodeKeys.has(selectionKey.replace(/^withheld:/, '')) ? 'graph-node-muted' : undefined,
        draggable: true,
        connectable: !isWithheld && connectMode && isEntity,
        data: {
          selectionKey,
          storageKey,
          label,
          kind,
          rawKind,
          nodeType,
          isFocus,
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
        storyGraphStatusLabel(node.status),
        false,
        node.type === 'entity',
        node.type,
        node.kind ?? '',
        focus !== null && focus.id === node.id && focus.type === node.type,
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
          row.record_type,
          '',
        );
        return flowNode ? [flowNode] : [];
      });
    return [...materialNodes, ...withheldNodes];
  }, [connectMode, connectionSourceId, focus, highlightedNodeKeys, projectId, points, selected, visibleNodes, withheld]);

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
    const family = normalizeFamily(edge.family);
    const visual = edgeVisual(family, { highlighted: isHighlighted, withheld: toWithheld, muted });
    return [{
      id: `${projectId}::${edge.id}`,
      source: `${projectId}::${sourceSelectionKey}`,
      target: `${projectId}::${targetSelectionKey}`,
      type: 'default',
      // 故事线/章节边在画布上不常驻文字：它们每章都重复同一句（「故事线」「视角人物」），
      // 一屏十几条同字标签只会盖住节点。选中时才显示；清单与详情仍然照常写全。
      label: toWithheld || muted || (!showAllLabels && !isHighlighted)
        ? undefined
        : family === 'thread' || family === 'chapter'
          ? (isHighlighted ? edgeLabel(edge, relationLabels) : undefined)
          : edgeLabel(edge, relationLabels),
      labelStyle: { fill: 'var(--ink-3)', fontSize: 12 },
      labelBgStyle: { fill: 'var(--surface)', fillOpacity: 0.96 },
      labelBgPadding: [5, 3] as [number, number],
      labelBgBorderRadius: 4,
      markerEnd: { type: MarkerType.ArrowClosed, color: visual.stroke },
      style: {
        stroke: visual.stroke,
        strokeWidth: visual.strokeWidth,
        opacity: visual.opacity,
        strokeDasharray: visual.strokeDasharray,
      },
      data: { withheld: toWithheld },
      selectable: false,
      deletable: false,
      focusable: false,
    }];
  }), [highlightedNodeKeys, projectId, relationLabels, selectedNode, showAllLabels, visibleEdges, visibleKeys, withheldKeys]);

  const relationTypeOptions = useMemo(
    () => (relationTypes.kind === 'ready' ? relationTypes.value.filter((type) => type.active !== false) : []),
    [relationTypes],
  );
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
        setConnectionMessage({ kind: 'error', text: '正在核对关系是否保存，请先不要重复连线。' });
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
              : authorErrorDetail(result.detail);
        setConnectionMessage({ kind: 'error', text: `关系没有保存：${message}` });
      }
    } catch {
      setConnectionMessage({ kind: 'error', text: '暂时无法确认关系是否保存，请刷新图谱后核对。' });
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
  const activeFilterCount = hiddenTypes.length + hiddenKinds.length;
  const relationNameFiltered = !showAllLabels || Boolean(highlightedNodeKeys);
  const emphasisActive = Boolean(selectedNode && emphasizeSelection);
  const filterBadgeCount = activeFilterCount + (relationNameFiltered ? 1 : 0) + (emphasisActive ? 1 : 0);
  const filterDescription = [
    activeFilterCount > 0 ? `已隐藏 ${activeFilterCount} 个类型或类别` : '',
    relationNameFiltered ? '关系名称不是全部' : '',
    emphasisActive ? '突出选中节点的直接关联' : '',
  ].filter(Boolean).join('；') || '没有启用筛选';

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
    <section aria-label="图谱工作面" data-testid="graph-workspace" data-theme-frame="theme-v2-canvas" className={cn('@container flex h-full min-h-0 w-full min-w-0 flex-col gap-3 overflow-hidden bg-surface', docked ? 'p-3' : 'p-3 @2xl:p-6')}>
      <header className={cn('flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line-soft pb-3', docked ? 'min-h-10' : 'min-h-12')}>
        {!docked ? <h1 className="text-display font-semibold tracking-tight">图谱</h1> : null}
        {graph ? (
          <span data-testid="graph-summary" className="font-mono text-meta text-ink-3">
            {projectName} · {graph.nodes.length} 个节点 · {graph.edges.length} 条关系 · {rangeLabel}
          </span>
        ) : <span className="text-meta text-ink-3">{projectName}</span>}
        {!emptyProject && <SearchField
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
        </SearchField>}
        {canEditConnections && !emptyProject ? (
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
        ) : null}
      </header>

      <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-4 gap-y-2 text-ui text-ink-2">
        <div className="flex h-8 items-center gap-2">
          <span>读法</span>
          <ToggleButtonGroup
            aria-label="图谱读法"
            selectionMode="single"
            disallowEmptySelection
            selectedKeys={new Set([viewMode])}
            className="h-8 rounded-full border border-line-soft bg-inset p-1"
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
            className="h-8 rounded-full border border-line-soft bg-inset p-1"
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

        {!emptyProject && <Button
          size="xs"
          variant="quiet"
          aria-expanded={filtersOpen}
          aria-controls="graph-filters-panel"
          aria-description={filterDescription}
          className="min-h-11 sm:min-h-7"
          onClick={() => setFiltersOpen((value) => !value)}
        >
          筛选
          {filterBadgeCount > 0 ? (
            <span data-testid="graph-filter-indicator" className="rounded-chip bg-accent-tint px-1.5 text-meta font-medium text-accent-ink">
              {filterBadgeCount}
            </span>
          ) : null}
          <NavArrowDown aria-hidden className={cn('size-3 transition-transform', filtersOpen && 'rotate-180')} />
        </Button>}
      </div>

      {filtersOpen && !emptyProject ? (
        <div
          id="graph-filters-panel"
          role="group"
          aria-label="图谱筛选"
          data-testid="graph-filters-panel"
          className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 rounded-control border border-line bg-surface p-3 text-ui text-ink-2"
        >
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

          {kindOptions.length > 1 ? (
            <div className="flex min-h-8 items-center gap-2">
              <span>类别</span>
              <ToggleButtonGroup
                aria-label="资料类别"
                selectionMode="multiple"
                selectedKeys={new Set(kindOptions.map((entry) => entry.kind).filter((kind) => !hiddenKinds.includes(kind)))}
                className="flex min-h-8 flex-wrap items-center gap-1"
                onSelectionChange={(keys) => {
                  const selected = new Set([...keys].map(String));
                  setHiddenKinds(kindOptions.map((entry) => entry.kind).filter((kind) => !selected.has(kind)));
                }}
              >
                {kindOptions.map((entry) => (
                  <ToggleButton
                    key={entry.kind}
                    id={entry.kind}
                    size="sm"
                    className="inline-flex h-6 items-center gap-1 rounded-chip px-2 text-ui transition-colors data-[selected=true]:bg-accent-tint data-[selected=true]:text-accent-ink data-[selected=false]:bg-inset data-[selected=false]:text-ink-3 data-[selected=false]:line-through"
                  >
                    <span aria-hidden className={cn('shrink-0', entityKindGlyphClass(entry.kind))} />
                    {entry.label} <span className="font-mono text-meta">{entry.count}</span>
                  </ToggleButton>
                ))}
              </ToggleButtonGroup>
            </div>
          ) : null}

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
        </div>
      ) : null}

      {!emptyProject && <GraphLegend />}

      {cappedAway > 0 ? (
        <p role="status" data-testid="graph-node-cap" className="shrink-0 text-meta text-orange">
          节点太多，画布只画关联最多的 {GRAPH_NODE_RENDER_CAP} 个，另有 {cappedAway} 个没画。
          用搜索或「只看」缩小范围可以看到它们。
        </p>
      ) : null}

      {range === 'pov' && !focus && viewerEntityId === '' ? (
        <p role="status" data-testid="graph-pov-hint" className="shrink-0 text-meta text-ink-3">
          选一个视角人物之后，图上只留这个人能知道的资料。现在显示的还是全项目。
        </p>
      ) : null}

      {graph && visibleNodes.length > 0 && visibleEdges.length === 0 ? (
        <p role="status" data-testid="graph-no-edges" className="shrink-0 text-meta text-ink-3">
          这些节点之间还没有关系。{onOpenMaterials ? '去故事资料建立关系后，这里会连起来。' : ''}
        </p>
      ) : null}

      {search.trim() && visibleNodes.length > 0 ? (
        <section aria-label="节点搜索结果" className="shrink-0 rounded-control bg-surface px-3 py-2">
          <p className="text-meta text-ink-2">找到 {visibleNodes.length} 个节点{visibleNodes.length > 8 ? ' · 先显示前 8 个，可继续输入缩小范围' : ''} · 选择后查看关联</p>
          <ul className="mt-1 flex max-h-36 flex-wrap gap-1 overflow-y-auto">
            {visibleNodes.slice(0, 8).map(node => {
              // 搜「示例人物」跳出「示例人物」时要说清凭什么命中，否则看起来像搜错了。
              const match = matchNode(node, search);
              return (
                <li key={nodeKey(node)} className="min-w-0 max-w-full">
                  <Button size="sm" variant="quiet" className="max-w-full min-h-11 sm:min-h-8" aria-label={`定位${node.label}`} onClick={() => { setSearch(''); setSelected(nodeKey(node)); setLocateRequest(current => ({ id: `${projectId}::${nodeKey(node)}`, token: (current?.token ?? 0) + 1 })); }}>
                    <span className="truncate">{node.label}</span>
                    {match && match.field !== 'label' ? (
                      <span className="max-w-40 shrink-0 truncate text-meta text-ink-3" data-testid="graph-search-why">
                        {match.field === 'alias' ? `别名：${match.context}` : `简介：${match.context}`}
                      </span>
                    ) : null}
                    <span className="shrink-0 text-meta text-ink-3">{kindLabel(node)}</span>
                  </Button>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      {canEditConnections && (connectMode || relationTypes.kind === 'failed' || connectionMessage) ? (
        <div className="flex shrink-0 flex-wrap items-center gap-2 text-ui">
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
          <Button size="sm" variant="quiet" disabled={refreshing} onClick={() => setReloadToken((token) => token + 1)}>重新读取图谱</Button>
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
              entityOptions={canEditConnections ? viewerOptions.map(([id, label]) => ({ id, label })) : []}
              relationTypeOptions={canEditConnections
                ? relationTypeOptions.map((type) => ({ id: type.id, label: storyRelationTypeLabel(type.id, relationTypeOptions) }))
                : []}
              creatingRelationship={connectionBusy}
              onCreateRelationship={canEditConnections
                ? async (args) => {
                  setConnectionBusy(true);
                  setConnectionMessage(null);
                  const result = await createRelationship(projectId, args);
                  setConnectionBusy(false);
                  if (result.kind === 'ok') {
                    setConnectionMessage({ kind: 'status', text: '已登记资料关系，图谱已更新。' });
                    setReloadToken((token) => token + 1);
                  } else {
                    setConnectionMessage({ kind: 'error', text: `关系登记失败：${failureMessage(result)}` });
                  }
                }
                : undefined}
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
                icon={<GraphUp className="size-8" />}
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
            {!emptyProject && <ReactFlow<FlowGraphNode, FlowGraphEdge>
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
              nodesFocusable={false}
              edgesFocusable={false}
              elementsSelectable={false}
              panOnDrag
              zoomOnScroll
              minZoom={0.25}
              maxZoom={2.5}
              fitView
              fitViewOptions={INITIAL_FIT_OPTIONS}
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
            </ReactFlow>}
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
                  onOpenChapter={onOpenChapter}
                />
              ) : null}
            </aside>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
