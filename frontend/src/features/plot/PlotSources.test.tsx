import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { ChapterBlueprintContent } from '../blueprint/types';
import { NewGraph, PlotSources } from './PlotSources';
import { PlotBuffer } from './buffer';
import { plotApi } from './services';
import type { PlotGraph } from './types';

const blueprint: ChapterBlueprintContent = {
  kind: 'chapter', title: '雨巷', purpose: '', goals: [], outline: [],
  direction: '只写她等到天明。', conflict_and_emotion: '', author_notes: '',
  pov_entity_id: null, participant_entity_ids: [], references: [], thread_plans: [],
};

function sync(changes: Partial<PlotGraph> = {}) {
  const graph: PlotGraph = {
    id: 'graph', project_id: 'p', chapter_id: 'c', session_id: 's', workflow_id: 'w',
    revision: 1, title: '雨巷', status: 'review', mode: 'new', content_hash: 'hash',
    nodes: [{ id: 'n', title: '等候', kind: '余韵', action: '她收起伞。', emotion: '释然' }],
    edges: [], routes: [{ id: 'r', title: '主线', node_ids: ['n'] }], selected_route_id: 'r',
    source: { kind: 'proposal', blueprint, blueprint_draft_id: 'draft' }, issues: [], proposals: [],
  };
  const writes: { url: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes('/chapter-preview?')) {
      const body = JSON.parse(String(options.body));
      return Response.json({
        project_id: 'p', chapter_id: 'c', graph_id: graph.id, revision: graph.revision, route_id: 'r', mode: body.mode,
        preview_hash: 'v1', before: [{ id: 'before', title: '旧场' }],
        after: [{ id: 'new', title: '等候', beat_kind: '余韵', action: '她收起伞。', emotion: '释然' }],
      });
    }
    if (options.body) {
      writes.push({ url, body: JSON.parse(String(options.body)) });
      return Response.json({ draft_id: 'new', status: 'editing', project_id: 'p', scope_key: 'chapter:c',
        operation_id: JSON.parse(String(options.body)).operation_id, revision: 1 });
    }
    if (url.includes('/current?')) return Response.json({
      project_id: 'p', scope: { kind: 'chapter', chapter_id: 'c' },
      content: { ...blueprint, direction: '已采用的走向' }, content_hash: 'current',
      adopted_revision_id: 'r1', target_ref: { book_revision_id: 'b1' },
    });
    if (url.includes('/plot-graphs/graph?')) return Response.json({ ...graph, ...changes });
    return Response.json({ project_id: 'p', scope_key: 'chapter:c', items: [] });
  }));
  render(<PlotSources graph={graph} content={graph} buffer={new PlotBuffer(graph, plotApi('p', 'c'))}
    disabled={false} rebindDisabled={false} />);
  fireEvent.click(screen.getByText(/蓝图来源 ·/));
  fireEvent.click(screen.getByText('带回章节构思'));
  return writes;
}

afterEach(() => vi.unstubAllGlobals());

function newFromBlueprint(revision = 2) {
  const draft = {
    id: 'draft', revision: 2, content_hash: 'copy', base_adopted_revision_id: 'r1', base_book_revision_id: 'b1',
    freshness: { state: 'fresh' }, status: 'editing', scope_key: 'chapter:c', updated_at: '2026-12-31',
  };
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.includes('/drafts?')) return Response.json({ project_id: 'p', scope_key: 'chapter:c', items: [draft] });
    if (url.includes('/drafts/draft?')) return Response.json({ ...draft, revision, content: blueprint });
    return Response.json({
      project_id: 'p', scope: { kind: 'chapter', chapter_id: 'c' }, alignment: 'adopted',
      content: blueprint, content_hash: 'current', adopted_revision_id: 'r1', target_ref: { book_revision_id: 'b1' },
    });
  }));
  const create = vi.fn();
  render(<NewGraph projectId="p" chapterId="c" disabled={false} create={create} />);
  return create;
}

it('从已采用的蓝图带入整段走向时附带读到的版本与摘要值', async () => {
  const create = newFromBlueprint();
  fireEvent.click(screen.getByText('从章节蓝图建图'));
  await waitFor(() => expect(create).toHaveBeenCalled());
  expect(create.mock.calls[0][0]).toMatchObject({
    content: { nodes: [{ action: blueprint.direction }] },
    expected_blueprint: { adopted_revision_id: 'r1', book_revision_id: 'b1', content_hash: 'current', draft_revision: null },
  });
});

it('从手工草稿建图时保留作者选中的草稿版本与摘要值', async () => {
  const create = newFromBlueprint();
  fireEvent.click(screen.getByText('选择蓝图提案'));
  fireEvent.click(await screen.findByText(/据此建图 · 手工副本/));
  await waitFor(() => expect(create).toHaveBeenCalled());
  expect(create.mock.calls[0][0]).toMatchObject({
    blueprint_draft_id: 'draft',
    expected_blueprint: { adopted_revision_id: 'r1', book_revision_id: 'b1', content_hash: 'copy', draft_revision: 2 },
  });
});

it('读取详情时发现与列表中的手工稿版本不同，先请作者重选', async () => {
  const create = newFromBlueprint(3);
  fireEvent.click(screen.getByText('选择蓝图提案'));
  fireEvent.click(await screen.findByText(/据此建图 · 手工副本/));
  await screen.findByText(/已更新，请重新选择/);
  expect(create).not.toHaveBeenCalled();
});

it('对照原文后独立另存图上的场景，保留提案的走向，已采用版本只作依据', async () => {
  const writes = sync();
  expect(screen.getByText(blueprint.direction)).toBeTruthy();
  await screen.findByText('旧场');
  expect(screen.getByText(/她收起伞/)).toBeTruthy();
  expect(writes).toHaveLength(0);
  fireEvent.click(screen.getByText('替换原有场景'));
  fireEvent.click(await screen.findByRole('button', { name: '另存章节草稿' }));
  await screen.findByText(/已保存为独立蓝图副本/);
  expect(writes).toHaveLength(1);
  expect(writes[0].url).toContain('/chapter-draft?');
  expect(writes[0].body).toMatchObject({
    chapter_id: 'c', expected_revision: 1, route_id: 'r', mode: 'replace', preview_hash: 'v1',
  });
});

it('打开图后若服务端核对出来源过期，不用最新的蓝图版本保存旧图', async () => {
  const writes = sync({ status: 'stale' });
  await screen.findByText(/重新绑定后再同步/);
  expect(writes).toHaveLength(0);
});

it('别处更新了剧情图，先核对版本再另存', async () => {
  const writes = sync({ revision: 2 });
  await screen.findByText(/刷新后再同步/);
  expect(writes).toHaveLength(0);
});

it('回执丢失时既核对本图操作，也对照草稿版本与摘要值，禁止重新写入', async () => {
  localStorage.clear();
  const writes = sync();
  const save = await screen.findByRole('button', { name: '另存章节草稿' });
  let id = '';
  let checks = 0;
  let hash = 'newer';
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes('/chapter-draft?')) {
      id = JSON.parse(String(options.body)).operation_id;
      writes.push({ url, body: options.body });
      return Response.json({}, { status: 500 });
    }
    if (url.includes('/plot-graphs/operations/')) {
      checks++;
      return Response.json({ project_id: 'p', operation_id: id, graph_id: 'graph', revision: 1, kind: 'return_chapter', status: 'succeeded' });
    }
    if (url.includes('/drafts/new?')) return Response.json({ id: 'new', scope_key: 'chapter:c', revision: 1,
      status: 'editing', content_hash: hash });
    return Response.json({ project_id: 'p', operation_id: id, kind: 'save_draft', status: 'applied',
      receipt: { project_id: 'p', scope_key: 'chapter:c', draft_id: 'new', operation_id: id, status: 'editing',
        revision: 1, content_hash: 'saved' } });
  }));
  fireEvent.click(save);
  await screen.findByText(/保存结果待核对/);
  fireEvent.click(screen.getByText('核对蓝图副本'));
  await screen.findByText(/草稿已变化或暂时无法核对/);
  hash = 'saved';
  fireEvent.click(screen.getByText('核对蓝图副本'));
  await screen.findByText(/已保存为独立蓝图副本/);
  expect(checks).toBe(2);
  expect(writes).toHaveLength(1);
  localStorage.clear();
});
