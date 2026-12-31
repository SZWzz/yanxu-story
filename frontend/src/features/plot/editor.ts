import { newOperationId } from '../../lib/operationId';
import type { PlotContent, PlotEdge, PlotNode, PlotRoute } from './types';

export const contentOf = ({ nodes, edges, routes, selected_route_id }: PlotContent): PlotContent =>
  ({ nodes, edges, routes, selected_route_id });

export function routeOf(doc: PlotContent) {
  return doc.routes.find(r => r.id === doc.selected_route_id);
}

export function routeScenes(doc: PlotContent): PlotNode[] {
  const nodes = new Map(doc.nodes.map(n => [n.id, n]));
  return (routeOf(doc)?.node_ids ?? []).flatMap(id => nodes.get(id) ?? []);
}

export function routeEdges(doc: PlotContent): PlotEdge[] {
  return doc.edges.filter(e => e.route_id === doc.selected_route_id);
}

export function updateRoute(doc: PlotContent, fields: Partial<Pick<PlotRoute, 'title' | 'node_ids'>>) {
  return { ...doc, routes: doc.routes.map(r => r.id === doc.selected_route_id ? { ...r, ...fields } : r) };
}

export function addScene(doc: PlotContent, index: number, scene: PlotNode): PlotContent {
  const route = routeOf(doc);
  if (!route || doc.nodes.some(n => n.id === scene.id)) return doc;
  const ids = [...route.node_ids];
  ids.splice(index, 0, scene.id);
  return updateRoute({ ...doc, nodes: [...doc.nodes, scene] }, { node_ids: ids });
}

export function moveScene(doc: PlotContent, id: string, offset: number): PlotContent {
  const ids = [...(routeOf(doc)?.node_ids ?? [])];
  const i = ids.indexOf(id);
  if (i < 0 || i + offset < 0 || i + offset >= ids.length || !offset) return doc;
  ids.splice(i, 1);
  ids.splice(i + offset, 0, id);
  return updateRoute(doc, { node_ids: ids });
}

function copyNode(node: PlotNode): PlotNode {
  return { ...node, id: newOperationId(), modified_by: 'author', locked: false };
}

export function duplicateScene(doc: PlotContent, id: string): PlotContent {
  const route = routeOf(doc);
  const source = doc.nodes.find(n => n.id === id);
  if (!route || !source || !route.node_ids.includes(id)) return doc;
  return addScene(doc, route.node_ids.indexOf(id) + 1, copyNode(source));
}

export function setLock(doc: PlotContent, ids: string[], locked: boolean): PlotContent {
  return { ...doc, nodes: doc.nodes.map(n => ids.includes(n.id) ? { ...n, locked } : n) };
}

function withoutOrphans(doc: PlotContent): PlotContent {
  const used = new Set(doc.routes.flatMap(r => r.node_ids));
  return { ...doc, nodes: doc.nodes.filter(n => used.has(n.id)) };
}

export function removeScene(doc: PlotContent, id: string): PlotContent {
  const route = routeOf(doc);
  if (!route?.node_ids.includes(id)) return doc;
  const edges = doc.edges.filter(e => e.route_id !== route.id || (e.from !== id && e.to !== id));
  return withoutOrphans(updateRoute({ ...doc, edges }, { node_ids: route.node_ids.filter(n => n !== id) }));
}

export function removeRoute(doc: PlotContent): PlotContent {
  const routes = doc.routes.filter(r => r.id !== doc.selected_route_id);
  if (!routes.length) return doc;
  const edges = doc.edges.filter(e => e.route_id !== doc.selected_route_id);
  return withoutOrphans({ ...doc, routes, edges, selected_route_id: routes[0].id });
}

/** 分叉只复制指定区间，其余节点（包括汇合点）仍由两条路线共享。 */
export function forkRoute(doc: PlotContent, title: string, from?: string, until?: string, select = false): PlotContent {
  const route = routeOf(doc);
  if (!route) return doc;
  const id = newOperationId();
  const edges = routeEdges(doc).map(e => ({ ...e, id: newOperationId(), route_id: id }));
  const next = {
    ...doc,
    selected_route_id: id,
    routes: [...doc.routes, { ...route, title, id }],
    edges: [...doc.edges, ...edges],
  };
  const interval = from ? route.node_ids.slice(route.node_ids.indexOf(from), until ? route.node_ids.indexOf(until) : undefined) : [];
  const forked = interval.reduce(makePrivate, next);
  return select ? forked : { ...forked, selected_route_id: doc.selected_route_id };
}

export function makePrivate(doc: PlotContent, id: string): PlotContent {
  const source = doc.nodes.find(n => n.id === id);
  const route = routeOf(doc);
  if (!route?.node_ids.includes(id) || !source || source.locked) return doc;
  const copy = copyNode(source);
  const remap = (nodeId: string) => nodeId === id ? copy.id : nodeId;
  const edges = doc.edges.map(e => e.route_id !== route.id ? e : { ...e, from: remap(e.from), to: remap(e.to) });
  const nodes = [...doc.nodes, copy];
  return withoutOrphans(updateRoute({ ...doc, nodes, edges }, { node_ids: route.node_ids.map(remap) }));
}

export function connect(doc: PlotContent, from: string, to: string, kind: PlotEdge['kind'], reason: string): PlotContent {
  const route = routeOf(doc);
  if (from === to || !route?.node_ids.includes(from) || !route.node_ids.includes(to)) return doc;
  const edge = { id: newOperationId(), route_id: route.id, from, to, kind, reason };
  return { ...doc, edges: [...doc.edges, edge] };
}
