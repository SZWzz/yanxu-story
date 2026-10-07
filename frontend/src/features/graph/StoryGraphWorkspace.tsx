import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { Search } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { SegmentedControl } from '../../components/ui/SegmentedControl';
import {
  fetchRelationTypes,
  fetchStoryGraph,
  type StoryGraphEdge,
  type StoryGraphNode,
  type StoryGraphProjection,
  type StoryGraphWithheld,
} from '../../services/story';
import { cn } from '../../lib/utils';
import { storyRelationTypeLabel } from '../story/storyLabels';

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
/** 力导向布图的迭代次数：固定值 ⇒ 同一张图每次落点相同（量具要的是可重复，不是随机好看）。 */
const LAYOUT_ITERATIONS = 140;

function estimateNodeWidth(label: string) {
  const textWidth = [...label].reduce(
    (width, character) => width + (character <= '\u00ff' ? 7 : 14),
    0,
  );
  return Math.ceil(textWidth + 32);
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

const KIND_LABEL: Record<string, string> = {
  character: '人物',
  place: '地点',
  organization: '组织',
  worldview: '世界设定',
  world: '世界设定',
  object: '物件',
  item: '物件',
  term: '术语',
  event: '事件',
};

const STATUS_LABEL: Record<string, string> = {
  active: '已确认',
  archived: '已归档',
  stale: '待核实',
  draft: '草稿',
  open: '进行中',
  ended: '已结束',
  unknown: '时点未知',
  disputed: '有争议',
};

const REASON_LABEL: Record<string, string> = {
  not_disclosed_in_scope: '这个身份在读者进度里还没披露。',
  story_time_not_reached: '故事时点还没走到这里。',
  pov_limited: '这条资料只有名单里点名的人能用。',
};

function nodeKey(node: { id: string; type: string }) {
  return `${node.type}:${node.id}`;
}

function kindLabel(node: StoryGraphNode) {
  if (node.type !== 'entity') return TYPE_LABEL[node.type];
  const kind = node.kind ?? '';
  return KIND_LABEL[kind] ?? (kind === '' ? '资料' : kind);
}

function statusLabel(status: string) {
  return STATUS_LABEL[status] ?? status;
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
}: {
  projectId: string;
  projectName: string;
  onOpenEntity: (entityId: string) => void;
}) {
  const [range, setRange] = useState<RangeMode>('full');
  const [viewerEntityId, setViewerEntityId] = useState('');
  const [focus, setFocus] = useState<Focus | null>(null);
  const [depth, setDepth] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [hiddenTypes, setHiddenTypes] = useState<ReadonlyArray<StoryGraphNode['type']>>([]);
  const [listing, setListing] = useState<ReadState<StoryGraphProjection>>({ kind: 'loading' });
  /** 关系类型的作者可读名（`/story/relation-types`）：图上不直接摆英文枚举 id。 */
  const [relationLabels, setRelationLabels] = useState<Record<string, string>>({});
  const [refreshing, setRefreshing] = useState(false);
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
    void fetchRelationTypes(projectId).then((result) => {
      if (!live || result.kind !== 'ok') return;
      setRelationLabels(Object.fromEntries(
        result.types.map((type) => [type.id, storyRelationTypeLabel(type.id, result.types)]),
      ));
    });
    return () => {
      live = false;
    };
  }, [projectId]);


  const graph = listing.kind === 'ready' ? listing.value : null;
  const withheld = graph?.withheld ?? [];
  const hasGraph = graph !== null;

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
    for (const node of graph?.nodes ?? []) {
      if (node.type === 'entity') byId.set(node.id, node.label);
    }
    return [...byId.entries()];
  }, [graph]);

  const visibleNodes = useMemo(
    () => (graph?.nodes ?? []).filter(
      (node) => !hiddenTypes.includes(node.type)
        && (search.trim() === '' || node.label.includes(search.trim())),
    ),
    [graph, hiddenTypes, search],
  );
  const visibleKeys = useMemo(() => new Set(visibleNodes.map(nodeKey)), [visibleNodes]);
  /** 受限记录的键：画虚线边与虚线点用它，别在渲染里再推一遍。 */
  const withheldKeys = useMemo(
    () => new Set(withheld.map((row) => `${row.record_type}:${row.record_id}`)),
    [withheld],
  );
  /**
   * 一条边留着，要两端都在图上：一端是可见节点，另一端**可以是受限记录** ——
   * 设计 215 明写"节点在图上、边在图上，只是名字不下发"，把这种边筛掉就等于
   * 把「有人指向一个你还不认识的人」这件事从画面上抹掉。
   */
  const visibleEdges = useMemo(() => {
    const onCanvas = (type: string, id: string) =>
      visibleKeys.has(`${type}:${id}`) || withheldKeys.has(`${type}:${id}`);
    return (graph?.edges ?? []).filter(
      (edge) => onCanvas(edge.source_type, edge.source) && onCanvas(edge.target_type, edge.target),
    );
  }, [graph, visibleKeys, withheldKeys]);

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

  const typeCounts = useMemo(() => {
    const counts = new Map<StoryGraphNode['type'], number>();
    for (const node of graph?.nodes ?? []) counts.set(node.type, (counts.get(node.type) ?? 0) + 1);
    return counts;
  }, [graph]);

  const selectedNode = (graph?.nodes ?? []).find((node) => nodeKey(node) === selected) ?? null;
  const selectedWithheld = withheld.find(
    (row) => row.graph_kind !== 'edge' && `withheld:${row.record_type}:${row.record_id}` === selected,
  ) ?? null;
  const outgoing = selectedNode ? visibleEdges.filter((edge) => edge.source === selectedNode.id && edge.source_type === selectedNode.type) : [];
  const incoming = selectedNode ? visibleEdges.filter((edge) => edge.target === selectedNode.id && edge.target_type === selectedNode.type) : [];
  const byKey = useMemo(
    () => new Map((graph?.nodes ?? []).map((node) => [nodeKey(node), node])),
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
  }

  return (
    <section aria-label="图谱工作面" data-theme-frame="theme-v2-canvas" className="@container flex h-full min-h-0 w-full min-w-0 flex-col gap-3 overflow-hidden rounded-window bg-page-v2 p-3 shadow-figma-workspace md:p-5">
      <header className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-3 gap-y-2">
        <h1 className="text-display font-semibold">图谱</h1>
        <span data-testid="graph-summary" className="font-mono text-meta text-ink-3">
          {projectName} · {graph?.nodes.length ?? 0} 个节点 · {graph?.edges.length ?? 0} 条关系 · {rangeLabel}
        </span>
        <label className="ml-auto flex h-8 w-full max-w-[220px] shrink-0 items-center gap-1.5 rounded-control bg-field px-2.5 text-ink-3 md:w-[220px]">
          <Search aria-hidden className="size-3.5 shrink-0" />
          <input
            aria-label="搜索节点"
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="搜索节点"
            className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3 focus-visible:ring-2 focus-visible:ring-accent"
          />
        </label>
      </header>

      <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-4 gap-y-2 text-ui text-ink-2">
        <div className="flex h-8 items-center gap-2">
          <span>范围</span>
          <SegmentedControl
            ariaLabel="图谱范围"
            options={['full', 'pov'] as const}
            value={focus ? 'full' : range}
            labels={{ full: '全项目', pov: '按视角人物' }}
            onChange={(value) => {
              setFocus(null);
              setRange(value);
              setSelected(null);
            }}
          />
        </div>
        {range === 'pov' && !focus ? (
          <label className="flex items-center gap-2">
            视角人物
            <select
              aria-label="视角人物"
              className="min-w-0 rounded-chip border border-line bg-surface px-2 py-1"
              value={viewerEntityId}
              onChange={(event) => {
                setViewerEntityId(event.target.value);
                setSelected(null);
              }}
            >
              <option value="">选一个人物</option>
              {viewerOptions.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
        ) : null}
        {focus ? (
          <>
            <label className="flex items-center gap-2">
              展开深度
              <select
                aria-label="图谱展开深度"
                className="min-w-0 rounded-chip border border-line bg-surface px-2 py-1"
                value={depth}
                onChange={(event) => setDepth(Number(event.target.value))}
              >
                <option value={1}>一跳</option>
                <option value={2}>二跳</option>
              </select>
            </label>
            <Button size="xs" variant="ghost" onClick={backToFull}>切回全项目</Button>
          </>
        ) : null}

        <div className="flex min-h-8 items-center gap-2">
          <span>只看</span>
          {GRAPH_NODE_TYPES.map((type) => {
            const count = typeCounts.get(type) ?? 0;
            if (count === 0) return null;
            const hidden = hiddenTypes.includes(type);
            return (
              <button
                key={type}
                type="button"
                aria-pressed={!hidden}
                onClick={() => setHiddenTypes((current) => (
                  current.includes(type) ? current.filter((item) => item !== type) : [...current, type]
                ))}
                className={cn(
                  'inline-flex h-6 items-center gap-1 rounded-chip px-2 text-ui transition-colors',
                  hidden ? 'bg-inset text-ink-3 line-through' : 'bg-accent-tint text-accent-ink',
                )}
              >
                {TYPE_LABEL[type]} <span className="font-mono text-meta">{count}</span>
              </button>
            );
          })}
        </div>

        <span className="ml-auto text-meta text-ink-3">
          {graph?.page
            ? `节点上限 ${graph.page.node_limit ?? '—'} · 边上限 ${graph.page.edge_limit ?? '—'} 只在焦点图生效；全量图不分页`
            : '节点上限 100 · 边上限 200 只在焦点图生效；全量图不分页'}
        </span>
      </div>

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
            这一屏到了上限：节点上限 {graph.page.node_limit ?? '—'}、边上限 {graph.page.edge_limit ?? '—'}，
            还有没画出来的部分。
          </span>
          <Button size="xs" variant="secondary" onClick={() => setReloadToken((token) => token + 1)}>
            重读这一屏
          </Button>
        </div>
      ) : null}

      {listing.kind === 'loading' ? <p role="status" className="text-ui text-ink-3">正在读取图谱…</p> : null}
      {listing.kind === 'failed' ? (
        <p role="alert" className="text-ui text-red">图谱读不到：{listing.message}</p>
      ) : null}

      {graph ? (
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto @3xl:flex-row @3xl:overflow-hidden">
          <div
            ref={graphCanvas}
            data-testid="graph-canvas"
            className="relative min-h-[360px] min-w-0 flex-1 overflow-auto rounded-card bg-surface shadow-card @3xl:min-h-0"
          >
            {refreshing ? <p role="status" className="absolute top-2 left-3 text-meta text-ink-3">正在更新图谱…</p> : null}
            {visibleNodes.length === 0 ? (
              <p className="p-4 text-ui text-ink-3">
                {search.trim() === '' ? '这个范围里没有可画的资料。' : `没有名字里带「${search.trim()}」的节点。`}
              </p>
            ) : null}
            <div className="relative mx-auto" style={{ height: points.height, width: points.width }}>
              <svg
                className="absolute inset-0 h-full w-full"
                viewBox={`0 0 ${points.width} ${points.height}`}
                preserveAspectRatio="none"
                role="presentation"
                aria-hidden="true"
              >
                {visibleEdges.map((edge) => {
                  const source = points.byKey.get(`${edge.source_type}:${edge.source}`);
                  const target = points.byKey.get(`${edge.target_type}:${edge.target}`);
                  if (!source || !target) return null;
                  const highlight = selectedNode !== null
                    && (edge.source === selectedNode.id || edge.target === selectedNode.id);
                  // 指向未披露记录的边画成虚线（Figma 215）：节点在、边在，但那一头没有名字。
                  const toWithheld = withheldKeys.has(`${edge.source_type}:${edge.source}`)
                    || withheldKeys.has(`${edge.target_type}:${edge.target}`);
                  return (
                    <g key={edge.id}>
                      <line
                        x1={source.x}
                        y1={source.y}
                        x2={target.x}
                        y2={target.y}
                        stroke={highlight ? 'var(--accent)' : 'var(--line-strong)'}
                        strokeWidth={highlight ? 1.5 : 1}
                        strokeDasharray={toWithheld ? '4 4' : undefined}
                      />
                    </g>
                  );
                })}
              </svg>
              {visibleNodes.map((node) => {
                const point = points.byKey.get(nodeKey(node));
                if (!point) return null;
                const isSelected = selected === nodeKey(node);
                return (
                  <button
                    key={nodeKey(node)}
                    type="button"
                    aria-pressed={isSelected}
                    title={`${node.label} · ${kindLabel(node)} · ${statusLabel(node.status)}`}
                    onClick={() => selectNode(nodeKey(node))}
                    style={{ left: point.x, top: point.y, transform: 'translate(-50%, -50%)', borderWidth: isSelected ? 1.5 : 1 }}
                    className={cn(
                      'absolute flex h-7 items-center gap-1.5 rounded-control border bg-surface px-2.5 text-ui whitespace-nowrap transition-colors',
                      isSelected ? 'border-accent bg-accent-tint text-accent-ink' : 'border-line-strong text-ink-2 hover:bg-hover',
                    )}
                  >
                    <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', isSelected ? 'bg-accent' : 'bg-ink-3')} />
                    {node.label}
                  </button>
                );
              })}
              {/* 受限记录留在图上：虚线槽 + 身份未披露。它们没有标签，也没有可画的边。 */}
              {withheld.filter((row) => row.graph_kind !== 'edge').map((row) => {
                const key = `withheld:${row.record_type}:${row.record_id}`;
                const point = points.byKey.get(`${row.record_type}:${row.record_id}`);
                if (!point) return null;
                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={selected === key}
                    onClick={() => selectNode(key)}
                    style={{
                      left: point.x,
                      top: point.y,
                      transform: 'translate(-50%, -50%)',
                    }}
                    className={cn(
                      'absolute flex h-7 items-center gap-1.5 rounded-control border border-dashed bg-surface px-2.5 text-ui whitespace-nowrap',
                      selected === key ? 'border-accent bg-accent-tint text-accent-ink' : 'border-line-strong text-ink-3 hover:text-ink-2',
                    )}
                  >
                    <span aria-hidden className="size-1.5 shrink-0 rounded-full border border-dashed border-line-strong" />
                    身份未披露
                  </button>
                );
              })}
            </div>
          </div>

          {selectedWithheld || selectedNode ? (
            <aside
              aria-label="选中节点"
              className="w-60 shrink-0 overflow-y-auto rounded-card bg-surface p-4 shadow-card"
            >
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
        <ul className="mt-2 flex flex-col gap-1.5">
          {rows.map((edge) => {
            const key = direction === 'out'
              ? `${edge.target_type}:${edge.target}`
              : `${edge.source_type}:${edge.source}`;
            const node = key === selectedKey ? null : byKey.get(key) ?? null;
            return (
              <li key={edge.id} className="flex h-7 min-w-0 items-center gap-2 rounded-chip bg-inset px-2.5 text-ui">
                <button
                  type="button"
                  className="min-w-0 flex-1 truncate text-left text-ink hover:text-accent-ink"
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
      <header className="mt-2 flex min-h-7 items-center gap-2">
        <h2 className="min-w-0 truncate text-display font-semibold">{node.label}</h2>
        <span className="shrink-0 rounded-chip bg-accent-tint px-2 py-0.5 text-meta text-accent-ink">{kindLabel(node)}</span>
      </header>
      <p className="mt-2 min-h-5 text-ui text-ink-2">{statusLabel(node.status)}</p>
      <dl className="mt-4 grid grid-cols-[96px_minmax(0,1fr)] gap-x-4">
        {[
          ['中心度', degree],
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
