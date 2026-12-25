/**
 * 图谱布图。从工作面里拆出来，一是为了让"点挤成一团"这件事能被单测钉住，
 * 二是布局本身与 React Flow 无关：输入节点与边，输出坐标。
 *
 * 做法是**分簇播种 + 力导向收敛 + 碰撞消解**：
 *
 * 1. 播种按类别分扇区（人物 / 地点 / 组织 / 物件术语世界观 / 结构节点），
 *    所以力导向一开始就有"同类靠在一起"的秩序，不会从一团随机点里滚出来；
 * 2. 斥力、弹簧长度、迭代次数都随节点数与画布面积缩放 —— 固定的 6200/132 在
 *    50 个节点以上就压不住，实测 56 节点 82 条边会挤成中间一坨；
 * 3. 最后做碰撞消解，保证胶囊之间留出可见的缝。
 *
 * 没有随机数：同一份输入每次落点相同（量具要的是可重复）。
 */

export const GRAPH_NODE_MAX_WIDTH = 320;
const NODE_HEIGHT = 28;
const NODE_GAP = 16;

/** 胶囊宽度估算：中文按 14.5px、西文按 7.5px，加内衬后再截到上限。 */
export function estimateNodeWidth(label: string): number {
  const textWidth = [...label].reduce(
    (width, character) => width + (character <= '\u00ff' ? 7.5 : 14.5),
    0,
  );
  return Math.min(GRAPH_NODE_MAX_WIDTH, Math.ceil(textWidth + 36));
}

export interface LayoutNode {
  id: string;
  type: string;
  label: string;
  kind?: string;
}

export interface LayoutEdge {
  source: string;
  target: string;
  source_type: string;
  target_type: string;
}

export interface LayoutPoint {
  x: number;
  y: number;
  halfWidth: number;
}

export interface LayoutResult {
  byKey: Map<string, LayoutPoint>;
  width: number;
  height: number;
}

function hashSeed(value: string): number {
  let hash = 0;
  for (const char of value) hash = (hash * 31 + char.codePointAt(0)!) % 100000;
  return hash;
}

function nodeKey(node: { id: string; type: string }): string {
  return `${node.type}:${node.id}`;
}

/** 分簇扇区：同类资料靠在一起，结构节点（章节、故事线）落在更外的一圈。 */
function seedGroup(node: LayoutNode): { angle: number; radius: number } {
  if (node.type === 'chapter') return { angle: Math.PI * 0.25, radius: 1.05 };
  if (node.type === 'thread') return { angle: Math.PI * 1.25, radius: 1.05 };
  switch (node.kind) {
    case 'character':
      return { angle: Math.PI * 1.75, radius: 0.5 };
    case 'place':
    case 'location':
      return { angle: Math.PI * 0.15, radius: 0.62 };
    case 'organization':
    case 'faction':
      return { angle: Math.PI * 0.85, radius: 0.62 };
    case 'object':
    case 'item':
    case 'term':
      return { angle: Math.PI * 1.2, radius: 0.72 };
    case 'world':
    case 'worldview':
    case 'world_rule':
      return { angle: Math.PI * 0.5, radius: 0.78 };
    default:
      return { angle: Math.PI * 1.5, radius: 0.55 };
  }
}

/** 分组键：决定"同类聚在一起"和扇区播种，两者用同一套词。 */
function groupOf(node: LayoutNode): string {
  if (node.type !== 'entity') return node.type;
  const kind = node.kind ?? '';
  if (kind === 'location') return 'place';
  if (kind === 'item') return 'object';
  if (kind === 'worldview') return 'world';
  if (kind === 'faction') return 'organization';
  return kind || 'entity';
}

export function layoutGraph(
  nodes: LayoutNode[],
  edges: LayoutEdge[],
  width: number,
  height: number,
): LayoutResult {
  const padX = 96;
  const padY = 64;
  if (nodes.length === 0) return { byKey: new Map(), width, height: Math.max(320, height) };

  const nodeWidths = nodes.map(({ label }) => estimateNodeWidth(label));
  const layoutWidth = Math.max(width, ...nodeWidths.map((nodeWidth) => nodeWidth + padX * 2));
  const usableW = Math.max(layoutWidth - padX * 2, 120);
  const usableH = Math.max(height - padY * 2, 120);
  const centre = { x: layoutWidth / 2, y: height / 2 };
  const area = usableW * usableH;
  const count = nodes.length;

  const positions = nodes.map((node, index) => {
    const seed = hashSeed(nodeKey(node));
    const group = seedGroup(node);
    // 扇区内按哈希散开一点，避免同类节点从同一处出发。
    const jitter = ((seed % 17) / 17 - 0.5) * 0.28;
    const angle = group.angle + jitter + index * 0.02;
    const radius = group.radius + ((seed % 13) / 13 - 0.5) * 0.12;
    return {
      key: nodeKey(node),
      group: groupOf(node),
      halfWidth: nodeWidths[index] / 2,
      x: centre.x + Math.cos(angle) * (usableW / 2) * radius,
      y: centre.y + Math.sin(angle) * (usableH / 2) * radius,
    };
  });

  const indexOf = new Map(positions.map((point, index) => [point.key, index]));
  const links = edges.flatMap((edge) => {
    const source = indexOf.get(`${edge.source_type}:${edge.source}`);
    const target = indexOf.get(`${edge.target_type}:${edge.target}`);
    return source === undefined || target === undefined ? [] : [{ source, target }];
  });

  /**
   * 目标最近邻距离：每个节点分到的面积开方。所有物理量都从它推出来，
   * 于是节点变多时弹簧自然变长，而不是被固定值压成一团。
   */
  const spacing = Math.sqrt(area / Math.max(count, 1));
  const springLength = Math.min(Math.max(spacing * 1.05, 120), 320);
  const repulsion = springLength * springLength * 5.5;
  const springStrength = count > 60 ? 0.035 : 0.05;
  const gravity = count > 60 ? 0.006 : 0.01;
  /** 同类之间的相互吸引，比向心力强一档：它要压得住关系边的拉扯。 */
  const groupPull = 0.05;
  const iterations = count <= 24 ? 160 : count <= 70 ? 220 : 260;

  for (let step = 0; step < iterations; step += 1) {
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
    // 同类向心力：只靠弹簧的话，人物/地点/组织最后还是会搅在一起 —— 关系边比
    // 类别强得多。给每个类别一个很小的向心项，让"同类聚在一起"看得见。
    const groupTotals = new Map<string, { x: number; y: number; count: number }>();
    for (const point of positions) {
      const entry = groupTotals.get(point.group) ?? { x: 0, y: 0, count: 0 };
      entry.x += point.x;
      entry.y += point.y;
      entry.count += 1;
      groupTotals.set(point.group, entry);
    }
    for (const point of positions) {
      const entry = groupTotals.get(point.group);
      if (!entry || entry.count < 2) continue;
      const targetX = entry.x / entry.count;
      const targetY = entry.y / entry.count;
      point.x += (targetX - point.x) * groupPull;
      point.y += (targetY - point.y) * groupPull;
    }

    for (const point of positions) {
      point.x += (centre.x - point.x) * gravity;
      point.y += (centre.y - point.y) * gravity;
      point.x = Math.min(Math.max(point.x, padX + point.halfWidth), layoutWidth - padX - point.halfWidth);
      point.y = Math.min(Math.max(point.y, padY), height - padY);
    }
  }

  // 碰撞消解：斥力是点对点的，胶囊有宽度，最后再按可见尺寸推一遍。
  const halfHeight = NODE_HEIGHT / 2;
  const maxPasses = Math.min(Math.max(count * 6, 40), 420);
  for (let pass = 0; pass < maxPasses; pass += 1) {
    let moved = false;
    for (let a = 0; a < positions.length; a += 1) {
      for (let b = a + 1; b < positions.length; b += 1) {
        const first = positions[a];
        const second = positions[b];
        const dx = second.x - first.x;
        const dy = second.y - first.y;
        const overlapX = first.halfWidth + second.halfWidth + NODE_GAP - Math.abs(dx);
        const overlapY = halfHeight * 2 + NODE_GAP - Math.abs(dy);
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
        const beforeX = first.x + second.x;
        const beforeY = first.y + second.y;
        if (axis === 'x') {
          const xDistance = overlapX / 2 + 0.5;
          first.x = Math.min(Math.max(first.x - directionX * xDistance, padX + first.halfWidth), layoutWidth - padX - first.halfWidth);
          second.x = Math.min(Math.max(second.x + directionX * xDistance, padX + second.halfWidth), layoutWidth - padX - second.halfWidth);
        } else {
          first.y = Math.min(Math.max(first.y - directionY * distance, padY + halfHeight), height - padY - halfHeight);
          second.y = Math.min(Math.max(second.y + directionY * distance, padY + halfHeight), height - padY - halfHeight);
        }
        // 两个点都顶在边界上时，上面那一推会被夹回去 —— 这一对就永远分不开。
        // 这时沿另一根轴各让一步，用 pairSeed 决定让给谁，避免来回对称。
        if (Math.abs(first.x + second.x - beforeX) < 0.01 && Math.abs(first.y + second.y - beforeY) < 0.01) {
          const nudge = (overlapY <= overlapX ? overlapX : overlapY) / 2 + 0.5;
          const sign = pairSeed % 2 === 0 ? 1 : -1;
          first.y = Math.min(Math.max(first.y - sign * nudge, padY + halfHeight), height - padY - halfHeight);
          second.y = Math.min(Math.max(second.y + sign * nudge, padY + halfHeight), height - padY - halfHeight);
          first.x = Math.min(Math.max(first.x - directionX * nudge, padX + first.halfWidth), layoutWidth - padX - first.halfWidth);
          second.x = Math.min(Math.max(second.x + directionX * nudge, padX + second.halfWidth), layoutWidth - padX - second.halfWidth);
        }
        moved = true;
      }
    }
    if (!moved) break;
  }

  return {
    byKey: new Map(positions.map((point) => [point.key, { x: point.x, y: point.y, halfWidth: point.halfWidth }])),
    width: layoutWidth,
    height,
  };
}
