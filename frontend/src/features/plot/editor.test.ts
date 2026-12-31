import { describe, expect, it } from 'vitest';
import { addScene, connect, removeScene, moveScene, forkRoute, makePrivate, routeScenes, routeEdges, duplicateScene, setLock } from './editor';
import type { PlotContent } from './types';

const source = (): PlotContent => ({
  selected_route_id: 'main',
  routes: [{ id: 'main', title: '主线', node_ids: ['A', 'B'] }],
  nodes: [{ id: 'B', title: '赴约', locked: true }, { id: 'A', title: '收到信' }],
  edges: [{ id: 'E', route_id: 'main', from: 'A', to: 'B', kind: 'cause', reason: '信中约定在渡口见' }],
});

describe('剧情编排的场景与路线', () => {
  it('只用选中路线的顺序，插入与移动不凭空改变因果', () => {
    const original = source();
    const next = addScene(original, 1, { id: 'X', title: '核对笔迹' });
    expect(routeScenes(next).map(n => n.id)).toEqual(['A', 'X', 'B']);
    const moved = moveScene(next, 'X', -1);
    expect(routeScenes(moved).map(n => n.id)).toEqual(['X', 'A', 'B']);
    expect(moved.edges).toEqual(original.edges);
    expect(original).toEqual(source());
  });
  it('复制时生成新身份、移除作者锁，锁定范围不改写原对象', () => {
    const copy = duplicateScene(source(), 'B');
    const copied = routeScenes(copy)[2]!;
    expect(copied.title).toContain('赴约');
    expect(copied.id).not.toBe('B');
    expect(copied.locked).toBeFalsy();
    expect(routeScenes(setLock(copy, ['A', copied.id], true)).every(node => node.locked)).toBe(true);
    expect(routeScenes(copy)[0]!.locked).toBeFalsy();
  });
  it('创建备选后可将共享节点独立出来，改线和删除不污染其他路线', () => {
    const fork = forkRoute(source(), '拒绝赴约', undefined, undefined, true);
    expect(fork.selected_route_id).not.toBe('main');
    expect(routeScenes(fork).map(n => n.id)).toEqual(['A', 'B']);
    const next = makePrivate(fork, 'A');
    const id = routeScenes(next)[0]!.id;
    expect(id).not.toBe('A');
    expect(routeEdges(next)[0]?.from).toBe(id);
    expect(routeEdges(next)[0]?.id).not.toBe('E');
    const removed = removeScene(next, 'B');
    expect(routeEdges(removed)).toEqual([]);
    expect(removed.nodes.map(n => n.id)).toContain('B');
    expect(removed.edges).toEqual(source().edges);
    expect(removeScene(removed, id).nodes).toEqual(source().nodes);
  });
  it('只能在本路线内连线，因果和时序分别保持', () => {
    const doc = source();
    expect(connect(doc, 'A', 'outside', 'cause', '')).toBe(doc);
    expect(connect(doc, 'A', 'A', 'cause', '')).toBe(doc);
    const next = connect(doc, 'B', 'A', 'contrast', '首尾呼应');
    expect(next.edges[1]?.reason).toBe('首尾呼应');
    expect(next.routes).toEqual(doc.routes);
  });
});

it('新增路线默认不切线，直到明确选用；共享场景只改本线时连线同步分离', () => {
  const original = source();
  const next = forkRoute(original, '备选', 'A', 'B');
  expect(next.selected_route_id).toBe('main');
  expect(next.routes[1].node_ids[0]).not.toBe('A');
  expect(next.routes[1].node_ids[1]).toBe('B');
  expect(next.edges[1].from).toBe(next.routes[1].node_ids[0]);
});
