import { afterEach, describe, expect, it, vi } from 'vitest';
import { plotApi } from './services';
import { flushPlotForPrompt, registerPlotFlush } from './flush';
import type { PlotGraph } from './types';
import { contentOf } from './editor';

const graph: PlotGraph = {
  id: 'g1', project_id: 'a b', chapter_id: 'ch', session_id: 's', workflow_id: 'w',
  title: '图一', status: 'review', mode: 'continue', content_hash: 'hash', revision: 5,
  routes: [{ id: 'r', title: '主线', node_ids: [] }], nodes: [], edges: [], selected_route_id: 'r',
  source: { kind: 'none' }, issues: [], proposals: [],
};
const api = plotApi('a b', 'ch');
const save = () => api.write(graph, 'k', { kind: 'save', content: contentOf(graph) });

afterEach(() => vi.unstubAllGlobals());

describe('剧情图 HTTP 约束', () => {
  it.each([{ graph_id: 'other' }, { project_id: 'other' }, { patch: { locked: 'false' } }, { patch: { id: 'other' } }])(
    '拒绝不属于当前图或可能改写节点身份的审查结果 %o', async override => {
      const reply = {
        id: 'audit', status: 'completed', graph_id: graph.id, revision: 5, round: 0, completed: 1, total: 1, message: '',
        ...override, issues: [{ node_id: 'n', role: 'logic', severity: 'high', message: '时间冲突', suggestion: '延后一天',
          patch: override.patch ?? { time_anchor: '明日' } }],
      };
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(reply)));
      await expect(api.audit(graph.id)).rejects.toMatchObject({ kind: 'refused' });
    });
  it.each([['author'], ['logic', 'logic'], ['pacing', 'continuity']])('拒绝未知重复或过量的超时角色 %s', async (...timed_out_roles) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({
      id: 'audit', status: 'timed_out', graph_id: graph.id, revision: 5, round: 0,
      completed: 1, total: 2, message: '', issues: [], timed_out_roles,
    })));
    await expect(api.audit(graph.id)).rejects.toMatchObject({ kind: 'refused' });
  });
  it('绑定项目、版本和操作号，仅提交内容', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ ...graph, revision: 6 }));
    vi.stubGlobal('fetch', fetch);
    expect((await save()).revision).toBe(6);
    expect(fetch.mock.calls[0][0]).toBe('/api/story/plot-graphs/g1?project_id=a+b');
    const options = fetch.mock.calls[0][1];
    expect(options.method).toBe('PATCH');
    expect(JSON.parse(options.body)).toEqual({ operation_id: 'k', expected_revision: 5, content: contentOf(graph) });
  });
  it.each([409, 503, 0, 403, 200])('不能把失败当作成功或自行重发 %s', async (status) => {
    const fetch = vi.fn();
    if (status === 0) fetch.mockRejectedValue(new Error('掉线'));
    else fetch.mockResolvedValue(Response.json({ detail: { message: '写入异常' } }, { status }));
    vi.stubGlobal('fetch', fetch);
    await expect(save()).rejects.toMatchObject({ kind: status === 409 ? 'conflict' : status === 403 ? 'refused' : 'unknown' });
    expect(fetch).toHaveBeenCalledTimes(1);
  });
  it.each([{ project_id: 'B' }, { chapter_id: 'ch2' }, { id: 'g2' }])('忽略越界回包 %o', async (override) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ ...graph, ...override })));
    await expect(api.read('g1')).rejects.toMatchObject({ kind: 'refused' });
  });
  it('确认仅限当前版本、会话、明确路线和写作模式', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ ...graph, confirmation_id: 'yes', status: 'confirmed_pending' }));
    vi.stubGlobal('fetch', fetch);
    await api.write(graph, 'confirm', { kind: 'confirm', session_id: 's', mode: 'rewrite', route_id: 'r' });
    expect(fetch.mock.calls[0][0]).toContain('/g1/workflows/w/confirm?');
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
      expected_revision: 5, operation_id: 'confirm', session_id: 's', route_id: 'r', mode: 'rewrite',
    });
  });
});

it('引用发送前只冲刷绑定的图，保存失败阻断发送，卸载后可核对原始版本', async () => {
  const save = vi.fn().mockResolvedValueOnce(7).mockRejectedValue(new Error('未保存'));
  const release = registerPlotFlush('p', 's', 'g', save);
  expect(await flushPlotForPrompt('p2', 's', 'g', 5)).toBe(5);
  expect(await flushPlotForPrompt('p', 's', 'g', 5)).toBe(7);
  await expect(flushPlotForPrompt('p', 's', 'g', 5)).rejects.toThrow('未保存');
  release();
  expect(await flushPlotForPrompt('p', 's', 'g', 5)).toBe(5);
});
