import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { BranchSandboxResponse } from '../blueprint/types';
import type { PlotGraph } from './types';
import { PlotChoices } from './PlotChoices';
import { splitLines } from './PlotComparison';

const ref = { graph_id: 'g', revision: 2, route_id: 'main', node_ids: ['b'] };
const graph: PlotGraph = {
  id: 'g', project_id: 'p', chapter_id: 'c', title: '晚饭', session_id: 's', revision: 2, status: 'review',
  source: { kind: 'adopted' }, workflow_id: 'w', mode: 'new', content_hash: 'hash', selected_route_id: 'main',
  nodes: [{ id: 'a', title: '放下包' }, { id: 'b', title: '看表' }, { id: 'c', title: '汽笛' }],
  edges: [], routes: [{ id: 'main', title: '原线', node_ids: ['a', 'b', 'c'] }], proposals: [], issues: [],
};
const sandbox = {
  project_id: 'p', chapter_id: 'c', sandbox_id: 'round', graph_ref: ref, kept_branch_ids: ['A'],
  prompt_hint: '要不要点破', freshness: { state: 'fresh' }, generation_source: 'team',
  context_manifest: { chapter_direction: '都不肯开口' }, adopted_branch_id: 'B',
  branches: ['A', 'B'].map(id => ({
    id, title: '走向' + id, role: '人物顾问', summary: '他始终没说那封信的事', downstream_impact: ['错过船'],
    consistency_risks: ['渡口已经关闭'], suggested_direction: '话留到以后',
    suggested_beats: [{ id: id + '1', title: '添饭' + id, action: '盛满碗' }, { id: id + '2', title: '留门' + id }],
  })),
} as unknown as BranchSandboxResponse;

const common = { projectId: 'p', chapterId: 'c', sessionId: 's', graph, range: ref, sandbox };
afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

it('只预览两条多场想法，共同起点与汇合只出现一次，保留、试写、展开来源都不改图', () => {
  const keep = vi.fn();
  const trial = vi.fn();
  const fetch = vi.fn();
  vi.stubGlobal('fetch', fetch);
  render(<PlotChoices {...common} onTrial={trial} onKeep={keep} renderActions={b => <span>另存{b.id}</span>} />);
  expect(screen.getAllByText('放下包')).toHaveLength(1);
  expect(screen.getAllByText('汽笛')).toHaveLength(1);
  expect(screen.getByText('留门B')).toBeTruthy();
  expect(screen.getByText('上次存为提案的走向')).toBeTruthy();
  expect(screen.getByText('另存A')).toBeTruthy();
  const first = within(screen.getByText('添饭A').closest('article')!);
  fireEvent.click(first.getByText('取消保留'));
  expect(keep).toHaveBeenCalledWith('A');
  fireEvent.click(first.getByText('试写这一场'));
  expect(trial.mock.calls[0][0]).toMatch(/只试写这一场.*\n.*走向A/s);
  expect(trial.mock.calls[0][0]).not.toContain('走向B');
  expect(fetch).not.toHaveBeenCalled();
  expect(graph.revision).toBe(2);
});

it('多案成图需审阅差异，提交只传实际身份和操作号，不把点击当作选线', async () => {
  const urls: string[] = [];
  const commands: Record<string, unknown>[] = [];
  const open = vi.fn();
  const routes = ['A', 'B'].map(id => ({ id, title: '走向' + id, scenes: [{ id, title: '添饭' + id }] }));
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    urls.push(url);
    commands.push(JSON.parse(String(options.body)));
    return Response.json(url.includes('preview') ? {
      project_id: 'p', chapter_id: 'c', original: graph.nodes, routes, preview_hash: 'token', copy: false,
    } : { ...graph, revision: 3, routes: [...graph.routes, ...routes.map(row => ({ ...row, node_ids: [row.id] }))] });
  }));
  render(<PlotChoices {...common} onOpenGraph={open} />);
  fireEvent.click(screen.getByText(/放进剧情图 · 2/));
  const confirm = await screen.findByText('确认新增路线');
  expect(open).not.toHaveBeenCalled();
  expect(urls).toEqual(['/api/story/plot-graphs/alternatives/preview?project_id=p']);
  fireEvent.click(confirm);
  await waitFor(() => expect(open).toHaveBeenCalledWith('g'));
  expect(commands[1]).toEqual({
    ...commands[0], branch_ids: ['A', 'B'], graph_ref: ref, preview_hash: 'token', operation_id: expect.any(String),
  });
  expect(commands[1]).not.toHaveProperty('content');
});

it('失效或只有梗概的旧想法不能直接编成路线，另一章不展示', () => {
  const stale = { ...sandbox, freshness: { state: 'stale' } };
  const { rerender } = render(<PlotChoices {...common} sandbox={stale} />);
  expect(screen.getByText(/放进剧情图 · 2/).hasAttribute('disabled')).toBe(true);
  rerender(<PlotChoices {...common} sandbox={{ ...sandbox, branches: sandbox.branches.map(b => ({ ...b, suggested_beats: undefined })) }} />);
  expect(screen.queryByText(/只把这版编成路线/)).toBeNull();
  expect(screen.getAllByText(/只有摘要/)).toHaveLength(2);
  rerender(<PlotChoices {...common} chapterId="other" />);
  expect(screen.queryByTestId('plot-comparison')).toBeNull();
});

it('同名不同场不会伪造共同起点和汇合，全部共用也不会重复', () => {
  const lines = ['x', 'y'].map(id => ({ id, title: id, scenes: [{ id, title: '下雨' }] }));
  expect(splitLines(lines)).toMatchObject({ start: [], join: [] });
  const common = splitLines([lines[0], lines[0]]);
  expect(common.start).toHaveLength(1);
  expect(common.join).toEqual([]);
});

it('折叠模板中和问题、标题重复的描述，保留没有重复的后半句', () => {
  const trial = vi.fn();
  const branch = { ...sandbox.branches[0], title: '沉默', downstream_impact: ['沉默'],
    summary: '要不要点破\n做一个动作。', suggested_direction: '沉默' };
  render(<PlotChoices {...common} sandbox={{ ...sandbox, branches: [branch] }} onTrial={trial} />);
  expect(screen.getByText('做一个动作。')).toBeTruthy();
  expect(screen.queryByText(/要不要点破/)).toBeNull();
  expect(screen.getAllByText('沉默')).toHaveLength(1);
  fireEvent.click(screen.getByText('试写这一场'));
  expect(trial.mock.calls[0][0].match(/要不要点破/g)).toHaveLength(1);
});

it('换指定场景时只读显示其他范围或整章的历史推演', () => {
  render(<PlotChoices {...common} sandbox={{ ...sandbox, graph_ref: undefined }} />);
  expect(screen.getByText(/放进剧情图 · 2/).hasAttribute('disabled')).toBe(true);
});

it('模板的一场与标题相同时只显示一次，留下具体练习，不重复问题', () => {
  const branch = { ...sandbox.branches[0], title: '沉默', downstream_impact: ['下一章还会见面吗？'],
    summary: '要不要点破\n做一个动作。', suggested_direction: '要不要点破\n做一个动作。',
    suggested_beats: [{ id: 'x', beat_kind: 'scene', title: '沉默', subtext: '要不要点破\n做一个动作。' }] };
  render(<PlotChoices {...common} sandbox={{ ...sandbox, generation_source: 'template', branches: [branch] }} />);
  expect(screen.getByText('做一个动作。').closest('details')).toBeNull();
  expect(screen.queryByText(/要不要点破/)).toBeNull();
  expect(screen.getAllByText('沉默')).toHaveLength(1);
});

it('丢失导入回执后按所有预览路线核对，不将同一轮的别条路线当成成功', async () => {
  let id = '';
  let writes = 0;
  let complete = false;
  const open = vi.fn();
  const routes = ['A', 'B'].map(k => ({ id: k, title: '走向' + k, scenes: [{ id: k, title: '添饭' + k }] }));
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (url.includes('/preview?')) return Response.json({ project_id: 'p', chapter_id: 'c', preview_hash: 'token',
      original: graph.nodes, routes, copy: false, new_graph: false, preserved: [], join: null });
    if (url.includes('/operations/')) return Response.json({ project_id: 'p', kind: 'import_alternatives',
      graph_id: 'g', operation_id: id, revision: 3, status: 'succeeded' });
    if (url.includes('/alternatives?')) {
      writes++;
      id = JSON.parse(String(options.body)).operation_id;
      return Response.json({}, { status: 500 });
    }
    const imported = complete ? routes : routes.slice(0, 1);
    return Response.json({ ...graph, revision: 3,
      routes: [...graph.routes, ...imported.map(r => ({ ...r, node_ids: [r.id] }))],
      source: { ...graph.source, alternative_routes: Object.fromEntries(imported.map(r => [r.id, { sandbox_id: 'round', branch_id: r.id }])) } });
  }));
  const view = render(<PlotChoices {...common} onOpenGraph={open} />);
  fireEvent.click(screen.getByText(/放进剧情图 · 2/));
  fireEvent.click(await screen.findByText('确认新增路线'));
  await screen.findByText(/导入结果尚未确认/);
  view.unmount();
  render(<PlotChoices {...common} onOpenGraph={open} />);
  fireEvent.click(screen.getByText('核对导入结果'));
  await screen.findByText(/核对上次导入的路线/);
  expect(open).not.toHaveBeenCalled();
  complete = true;
  fireEvent.click(screen.getByText('核对导入结果'));
  await waitFor(() => expect(open).toHaveBeenCalledWith('g'));
  expect(writes).toBe(1);
});
