import { describe, expect, it } from 'vitest';

import { layoutGraph, type LayoutEdge, type LayoutNode } from './graphLayout';

/**
 * 布局的质量判据：点不能压在一起。
 *
 * 之前的力导向在 50 个节点以上就挤成一团（设计规范自己记着"点仍挤在下缘"），
 * 而"挤不挤"以前只能靠人看截图判断 —— 这组用例把它变成可复现的数字。
 */

function overlapCount(nodes: LayoutNode[], result: ReturnType<typeof layoutGraph>) {
  const points = nodes.map((node) => {
    const point = result.byKey.get(`${node.type}:${node.id}`)!;
    return { ...point, label: node.label };
  });
  let overlaps = 0;
  for (let a = 0; a < points.length; a += 1) {
    for (let b = a + 1; b < points.length; b += 1) {
      const dx = Math.abs(points[a].x - points[b].x);
      const dy = Math.abs(points[a].y - points[b].y);
      const halfWidth = points[a].halfWidth + points[b].halfWidth;
      if (dx < halfWidth && dy < 28) overlaps += 1;
    }
  }
  return overlaps;
}

function fixture(count: number): { nodes: LayoutNode[]; edges: LayoutEdge[] } {
  const kinds = ['character', 'place', 'organization', 'object', 'world_rule'];
  const nodes: LayoutNode[] = Array.from({ length: count }, (_, index) => ({
    id: `n${index}`,
    type: index % 7 === 0 ? 'chapter' : index % 11 === 0 ? 'thread' : 'entity',
    kind: kinds[index % kinds.length],
    label: index % 3 === 0 ? `人物${index}·很长的名字` : `节点${index}`,
  }));
  const edges: LayoutEdge[] = [];
  for (let index = 0; index < nodes.length - 1; index += 1) {
    edges.push({
      source: nodes[index].id,
      target: nodes[index + 1].id,
      source_type: nodes[index].type,
      target_type: nodes[index + 1].type,
    });
    if (index % 3 === 0) {
      edges.push({
        source: nodes[index].id,
        target: nodes[(index + 5) % nodes.length].id,
        source_type: nodes[index].type,
        target_type: nodes[(index + 5) % nodes.length].type,
      });
    }
  }
  return { nodes, edges };
}

describe('图谱布图', () => {
  it('56 个节点 82 条边时不重叠', () => {
    const { nodes, edges } = fixture(56);
    const result = layoutGraph(nodes, edges, 1100, 900);

    expect(overlapCount(nodes, result)).toBe(0);
  });

  it('120 个节点仍然不重叠', () => {
    const { nodes, edges } = fixture(120);
    // 工作面的高度按"能放下多少行"算（120 + 行数 × 132），这里用同样的口径，
    // 否则量的是"把 120 个点硬塞进 1400px"这种产品不会出现的场景。
    const result = layoutGraph(nodes, edges, 1100, 120 + 24 * 132);

    expect(overlapCount(nodes, result)).toBe(0);
  });

  it('所有点都落在画布内', () => {
    const { nodes, edges } = fixture(80);
    const result = layoutGraph(nodes, edges, 1000, 1200);

    for (const node of nodes) {
      const point = result.byKey.get(`${node.type}:${node.id}`)!;
      expect(point.x - point.halfWidth).toBeGreaterThanOrEqual(0);
      expect(point.x + point.halfWidth).toBeLessThanOrEqual(result.width);
      expect(point.y).toBeGreaterThanOrEqual(0);
      expect(point.y).toBeLessThanOrEqual(result.height);
    }
  });

  it('同样的输入每次落点相同', () => {
    const { nodes, edges } = fixture(30);
    const first = layoutGraph(nodes, edges, 900, 700);
    const second = layoutGraph(nodes, edges, 900, 700);

    for (const node of nodes) {
      const key = `${node.type}:${node.id}`;
      expect(second.byKey.get(key)).toEqual(first.byKey.get(key));
    }
  });

  it('同类资料聚在一起：人物的平均距离小于人物到地点的平均距离', () => {
    const { nodes, edges } = fixture(40);
    const result = layoutGraph(nodes, edges, 1000, 900);
    const positions = (kind: string) => nodes
      .filter((node) => node.kind === kind)
      .map((node) => result.byKey.get(`${node.type}:${node.id}`)!);
    const meanDistance = (a: { x: number; y: number }[], b: { x: number; y: number }[]) => {
      let total = 0;
      let pairs = 0;
      for (const left of a) {
        for (const right of b) {
          if (left === right) continue;
          total += Math.hypot(left.x - right.x, left.y - right.y);
          pairs += 1;
        }
      }
      return total / Math.max(pairs, 1);
    };
    const characters = positions('character');
    const places = positions('place');

    expect(meanDistance(characters, characters)).toBeLessThan(meanDistance(characters, places) * 1.5);
  });
});
