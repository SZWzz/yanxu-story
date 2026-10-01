import { useCallback, useEffect, useMemo, useState } from 'react';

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

const CANVAS_WIDTH = 840;
/** 力导向布图的迭代次数：固定值 ⇒ 同一张图每次落点相同（量具要的是可重复，不是随机好看）。 */
const LAYOUT_ITERATIONS = 140;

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

function shortLabel(value: string, max = 22) {
  const chars = [...value];
  return chars.length > max ? `${chars.slice(0, max).join('')}…` : value;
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
  nodes: { id: string; type: string }[],
  edges: StoryGraphEdge[],
  width: number,
  height: number,
): { byKey: Map<string, { x: number; y: number }>; height: number } {
  const padX = 96;
  const padY = 64;
  if (nodes.length === 0) return { byKey: new Map(), height: Math.max(320, height) };

  const usableW = Math.max(width - padX * 2, 120);
  const usableH = Math.max(height - padY * 2, 120);
  const centre = { x: width / 2, y: height / 2 };
  const positions = nodes.map((node, index) => {
    const seed = hashSeed(`${node.type}:${node.id}`);
    // 起点落在一条椭圆上：足够分散，又不会有两条从同一处出发。
    const angle = (seed % 360) * (Math.PI / 180) + index * 0.35;
    const radius = 0.34 + ((seed % 23) / 23) * 0.28;
    return {
      key: nodeKey(node),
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
      point.x = Math.min(Math.max(point.x, padX), width - padX);
      point.y = Math.min(Math.max(point.y, padY), height - padY);
    }
  }
  return { byKey: new Map(positions.map((point) => [point.key, { x: point.x, y: point.y }])), height };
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
      setRelationLabels(Object.fromEntries(result.types.map((type) => [type.id, type.label ?? type.id])));
    });
    return () => {
      live = false;
    };
  }, [projectId]);


  const graph = listing.kind === 'ready' ? listing.value : null;
  const withheld = graph?.withheld ?? [];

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
      ...visibleNodes.map((node) => ({ id: node.id, type: node.type as string })),
      ...withheld
        .filter((row) => row.graph_kind !== 'edge')
        .map((row) => ({ id: row.record_id, type: row.record_type })),
    ];
    // 画布高度跟着节点数长：力导向布图要的是"散得开"，不是把 30 个节点挤进 320px。
    const height = Math.max(360, 120 + Math.ceil(layoutNodes.length / 3) * 96);
    return layoutGraph(layoutNodes, visibleEdges, CANVAS_WIDTH, height);
  }, [visibleNodes, visibleEdges, withheld]);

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

  const limitedCount = withheld.filter((row) => row.graph_kind !== 'edge').length;

  return (
    <section aria-label="图谱工作面" className="flex h-full min-w-0 flex-col gap-3 overflow-hidden p-4">
      <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1">
        <h1 className="text-[17px] font-semibold">图谱</h1>
        <span data-testid="graph-summary" className="text-[12px] text-ink-3">
          {projectName} · {graph?.nodes.length ?? 0} 个节点 · {graph?.edges.length ?? 0} 条关系 · {rangeLabel}
        </span>
        <label className="ml-auto flex items-center gap-2 text-[12px] text-ink-2">
          搜索节点
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            className="h-7 w-50 rounded-control bg-field px-2 text-[13px] text-ink shadow-inset-field placeholder:text-ink-3"
          />
        </label>
      </header>

      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 text-[12px] text-ink-2">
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
        {range === 'pov' && !focus ? (
          <label className="flex items-center gap-2">
            视角人物
            <select
              aria-label="视角人物"
              className="min-w-0 rounded border border-line bg-surface px-2 py-1"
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
                className="min-w-0 rounded border border-line bg-surface px-2 py-1"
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

        <span className="ml-2">只看</span>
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
                'rounded-full px-2 py-0.5 text-[12px] transition-colors',
                hidden ? 'bg-inset text-ink-3 line-through' : 'bg-accent-tint text-accent-ink',
              )}
            >
              {TYPE_LABEL[type]} {count}
            </button>
          );
        })}

        <span className="ml-auto text-[11px] text-ink-3">
          {graph?.page
            ? `节点上限 ${graph.page.node_limit ?? '—'} · 边上限 ${graph.page.edge_limit ?? '—'} 只在焦点图生效；全量图不分页`
            : '节点上限 100 · 边上限 200 只在焦点图生效；全量图不分页'}
        </span>
      </div>

      {graph?.scope.filtered ? (
        <p role="status" className="shrink-0 rounded-control bg-inset px-3 py-2 text-[12px] text-ink-2">
          已按所选人物视角过滤。部分资料受当前范围限制，隐藏身份不会显示。
        </p>
      ) : null}

      {/* 上限是服务端算的：三个数照抄 page，不在这里重算一遍，也不把「没截断」说成「有上限」。 */}
      {graph?.page?.truncated ? (
        <div
          data-testid="graph-truncated"
          role="status"
          className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-control border border-line-strong bg-inset px-3 py-2 text-[12px] text-ink-2"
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

      {listing.kind === 'loading' ? <p role="status" className="text-[12px] text-ink-3">正在读取图谱…</p> : null}
      {listing.kind === 'failed' ? (
        <p role="alert" className="text-[12px] text-red">图谱读不到：{listing.message}</p>
      ) : null}

      {graph ? (
        <div className="flex min-h-0 flex-1 gap-3">
          <div
            data-testid="graph-canvas"
            className="relative min-h-0 min-w-0 flex-1 overflow-auto rounded-[10px] border border-line bg-surface"
          >
            {refreshing ? <p role="status" className="absolute top-2 left-3 text-[11px] text-ink-3">正在更新图谱…</p> : null}
            {visibleNodes.length === 0 ? (
              <p className="p-4 text-[12px] text-ink-3">
                {search.trim() === '' ? '这个范围里没有可画的资料。' : `没有名字里带「${search.trim()}」的节点。`}
              </p>
            ) : null}
            <div className="relative mx-auto" style={{ height: points.height, minWidth: CANVAS_WIDTH }}>
              <svg
                className="absolute inset-0 h-full w-full"
                viewBox={`0 0 ${CANVAS_WIDTH} ${points.height}`}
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
                        strokeWidth={highlight ? 2 : 1.5}
                        strokeDasharray={toWithheld ? '4 4' : undefined}
                      />
                      <text
                        x={(source.x + target.x) / 2}
                        y={(source.y + target.y) / 2 - 5}
                        textAnchor="middle"
                        fill="var(--ink-3)"
                        fontSize="11"
                      >
                        {shortLabel(relationLabels[edge.type] || edge.label || edge.type, 12)}
                      </text>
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
                    style={{ left: point.x, top: point.y, transform: 'translate(-50%, -50%)' }}
                    className={cn(
                      'absolute flex items-center gap-1.5 rounded-full border bg-surface px-2.5 py-1 text-[12px] whitespace-nowrap transition-colors',
                      isSelected ? 'border-accent text-ink ring-2 ring-accent' : 'border-line-strong text-ink hover:bg-hover',
                    )}
                  >
                    {/* 点用 accent（设计 214 把每个节点的点都绑到 accent/default）；
                        类型由工具条的「资料 8 / 章节 3 / 故事线 1」与侧栏说，不靠点色猜。 */}
                    <span aria-hidden className="size-2.5 shrink-0 rounded-full bg-accent" />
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
                      'absolute flex items-center gap-1.5 rounded-full border border-dashed bg-surface px-2.5 py-1 text-[12px] whitespace-nowrap',
                      selected === key ? 'border-accent text-ink' : 'border-line-strong text-ink-3 hover:text-ink-2',
                    )}
                  >
                    <span aria-hidden className="size-2.5 shrink-0 rounded-full border border-dashed border-line-strong" />
                    身份未披露
                  </button>
                );
              })}
            </div>
          </div>

          <aside
            aria-label="选中节点"
            className="w-80 shrink-0 overflow-y-auto rounded-control border border-line bg-surface p-4"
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
            ) : (
              <p className="text-[12px] text-ink-3">
                点一个节点看它连着什么。
                {limitedCount > 0 ? `这一屏还有 ${limitedCount} 条记录受当前范围限制，只显示形态。` : ''}
              </p>
            )}
          </aside>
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
    <section className="py-3">
      <h3 className="text-[12px] font-medium text-ink-2">{title}</h3>
      {rows.length === 0 ? (
        <p className="mt-1 text-[12px] text-ink-3">没有。</p>
      ) : (
        <ul className="mt-1">
          {rows.map((edge) => {
            const key = direction === 'out'
              ? `${edge.target_type}:${edge.target}`
              : `${edge.source_type}:${edge.source}`;
            const node = key === selectedKey ? null : byKey.get(key) ?? null;
            return (
              <li key={edge.id} className="flex items-center gap-2 border-b border-line py-1.5 text-[12px]">
                <button
                  type="button"
                  className="min-w-0 flex-1 truncate text-left hover:text-ink"
                  onClick={() => onSelect(key)}
                >
                  {node?.label ?? '身份未披露'}
                </button>
                <span className="shrink-0 text-ink-3">{relationLabels[edge.type] ?? edge.label ?? edge.type}</span>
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
    <div>
      <header className="flex items-center gap-2">
        <span aria-hidden className="size-3 shrink-0 rounded-full bg-accent" />
        <h2 className="truncate text-[15px] font-semibold">{node.label}</h2>
        <span className="ml-auto shrink-0 text-[12px] text-ink-2">中心度 {degree}</span>
      </header>
      <div className="mt-2 flex flex-wrap gap-1.5 text-[12px]">
        <span className="rounded-full bg-inset px-2 py-0.5 text-ink-2">{kindLabel(node)}</span>
        <span className="rounded-full bg-inset px-2 py-0.5 text-ink-2">{statusLabel(node.status)}</span>
        <span className="rounded-full bg-inset px-2 py-0.5 text-ink-2">{TYPE_LABEL[node.type]}</span>
      </div>
      <div className="mt-3 border-t border-line">
        <LinkList title="它指向" rows={outgoing} direction="out" selectedKey={nodeKey(node)} byKey={byKey} relationLabels={relationLabels} onSelect={onSelect} />
      </div>
      <div className="border-t border-line">
        <LinkList title="谁指向它" rows={incoming} direction="in" selectedKey={nodeKey(node)} byKey={byKey} relationLabels={relationLabels} onSelect={onSelect} />
      </div>
      {graph.scope.limited ? (
        <p className="border-t border-line py-2 text-[11px] text-orange">
          这一屏有 {graph.withheld.filter((row) => row.graph_kind !== 'edge').length} 条记录受当前范围限制，只显示形态。
        </p>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <Button size="sm" variant="secondary" onClick={() => onFocus(node)}>以它为焦点看邻域</Button>
        {node.type === 'entity' ? (
          <Button size="sm" variant="quiet" onClick={() => onOpenEntity(node.id)}>打开资料</Button>
        ) : null}
      </div>
    </div>
  );
}

function WithheldDetail({ row, onBackToFull }: { row: StoryGraphWithheld; onBackToFull: () => void }) {
  const reason = REASON_LABEL[row.reason ?? ''] ?? '这一条在当前范围里不下发名字与简介。';
  return (
    <div>
      <header className="flex items-center gap-2">
        <span aria-hidden className="size-3 shrink-0 rounded-full border border-dashed border-line-strong" />
        <h2 className="truncate text-[15px] font-semibold text-ink-2">身份未披露</h2>
      </header>
      <div className="mt-2 flex flex-wrap gap-1.5 text-[12px]">
        <span className="rounded-full bg-inset px-2 py-0.5 text-ink-2">受限</span>
        <span className="rounded-full bg-inset px-2 py-0.5 text-ink-2">{recordTypeLabel(row.record_type)}</span>
      </div>
      <p className="mt-3 text-[12px] text-ink-2">
        能看到的只有形态：节点在图上、边在图上，但名字与简介不下发。
      </p>
      <section className="mt-3 border-t border-line pt-3">
        <h3 className="text-[12px] font-medium text-ink-2">为什么看不到</h3>
        <p className="mt-1 text-[12px] text-ink-2">{reason}</p>
      </section>
      <div className="mt-3 border-t border-line pt-3">
        <Button size="sm" variant="secondary" onClick={onBackToFull}>切回全项目</Button>
      </div>
    </div>
  );
}
