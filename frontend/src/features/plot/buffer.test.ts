import { describe, expect, it, vi } from 'vitest';
import { memoryRecoveryStore } from '../../domain/recovery';
import { PlotBuffer } from './buffer';
import { addScene, contentOf } from './editor';
import { plotApi, PlotError } from './services';
import type { PlotGraph } from './types';

function setup() {
  const graph: PlotGraph = {
    id: 'g', project_id: 'p', chapter_id: 'ch', session_id: 's', workflow_id: 'g',
    title: '第一章', status: 'review', mode: 'new', content_hash: 'hash', revision: 5,
    routes: [{ id: 'r', title: '主线', node_ids: [] }], nodes: [], edges: [], selected_route_id: 'r',
    source: { kind: 'adopted' }, issues: [], proposals: [],
  };
  const store = memoryRecoveryStore();
  const api = { ...plotApi('p', 'ch'), write: vi.fn(), read: vi.fn(), operation: vi.fn() };
  const buffer = new PlotBuffer(graph, api, store);
  const draft = addScene(contentOf(graph), 0, { id: 'a', title: '提灯' });
  const next = { ...graph, ...draft, revision: 6 };
  return { api, store, graph, buffer, draft, next };
}

describe('剧情图编辑缓冲', () => {
  it('两个标签在同一版编辑，先返回的保存不得清除另一个窗口的本地副本', async () => {
    const { graph, buffer, draft, next, api, store } = setup();
    const other = new PlotBuffer(graph, api, store);
    buffer.edit(draft);
    other.edit(addScene(draft, 1, { id: 'b', title: '拒绝赴约' }));
    await Promise.all([other.persisted(), buffer.persisted()]);
    api.write.mockResolvedValue(next);
    await buffer.flush();
    await buffer.persisted();
    const remaining = await store.list('p');
    expect(remaining).toHaveLength(1);
    expect(remaining[0].draft).toContain('拒绝赴约');
  });
  it('离线后先核对，明确缺少回执才允许用相同操作号重试', async () => {
    const { buffer, draft, next, api } = setup();
    api.write.mockRejectedValueOnce(new PlotError('unknown', '网络中断')).mockResolvedValueOnce(next);
    api.operation.mockRejectedValue(new PlotError('missing', '无回执'));
    api.read.mockResolvedValue(next);
    buffer.edit(draft);
    await expect(buffer.flush()).rejects.toThrow();
    const id = api.write.mock.calls[0][1];
    await buffer.reconcile();
    expect(api.write).toHaveBeenCalledTimes(1);
    expect(buffer.snapshot().retryable).toBe(true);
    await buffer.retry();
    expect(api.write.mock.calls[1][1]).toBe(id);
    expect(buffer.snapshot().dirty).toBe(false);
  });
  it('冲突可读新版差异，原版内容保留至作者选择', async () => {
    const { buffer, draft, next, api } = setup();
    api.write.mockRejectedValueOnce(new PlotError('conflict', '版本变化'));
    api.read.mockResolvedValue(next);
    buffer.edit(draft);
    await expect(buffer.flush()).rejects.toThrow();
    await buffer.compareLatest();
    expect(buffer.snapshot().latest).toEqual(next);
    expect(buffer.snapshot().dirty).toBe(true);
  });
  it('保留在途的新修改，串行基于最新版本保存，撤销已保存版本仍为新修改', async () => {
    const { buffer, draft, next, api, store } = setup();
    const draft2 = addScene(draft, 1, { id: 'b', title: '离开' });
    api.write.mockResolvedValueOnce(next).mockResolvedValueOnce({ ...next, ...draft2, revision: 7 });
    buffer.edit(draft);
    const ongoing = buffer.flush();
    buffer.edit(draft2);
    expect(await ongoing).toBe(7);
    expect(api.write).toHaveBeenCalledTimes(2);
    expect(api.write.mock.calls[1][0].revision).toBe(6);
    expect(buffer.snapshot().content.nodes).toHaveLength(2);
    await buffer.persisted();
    expect(await store.list('p')).toEqual([]);
    buffer.undo();
    expect(buffer.snapshot()).toMatchObject({ dirty: true, content: draft });
    buffer.redo();
    expect(buffer.snapshot().content).toEqual(draft2);
  });
  it('未知结果重开面板后仍禁止重发，只能用原操作查询', async () => {
    const { graph, buffer, draft, next, api, store } = setup();
    api.write.mockRejectedValueOnce(new PlotError('unknown', '网络中断'));
    buffer.edit(draft);
    await expect(buffer.flush()).rejects.toThrow('网络中断');
    await buffer.persisted();
    const restored = new PlotBuffer(graph, api, store);
    await restored.loadRecovery();
    expect(restored.snapshot().pending?.id).toBe(api.write.mock.calls[0][1]);
    await expect(restored.flush()).rejects.toThrow();
    api.operation.mockResolvedValue({ graphId: 'g', revision: 6 });
    api.read.mockResolvedValue(next);
    await restored.reconcile();
    expect(api.write).toHaveBeenCalledTimes(1);
    expect(restored.snapshot()).toMatchObject({ graph: next, dirty: false, pending: null });
  });
  it('过期草稿不能覆盖服务器，新版本与本地显式取舍', async () => {
    const { buffer, draft, graph, api, store } = setup();
    buffer.edit(draft);
    await buffer.persisted();
    const restored = new PlotBuffer({ ...graph, revision: 8, content_hash: 'changed' }, api, store);
    await restored.loadRecovery();
    expect(restored.snapshot().recovery?.content).toEqual(draft);
    await expect(restored.flush()).rejects.toThrow();
    expect(api.write).not.toHaveBeenCalled();
    expect(restored.snapshot().content.nodes).toEqual([]);
  });
  it('冲突不能自动重试，编辑中和输入法合成期间不能确认', async () => {
    const { buffer, draft, api } = setup();
    const command = { kind: 'confirm', session_id: 's', route_id: 'r', mode: 'new' } as const;
    buffer.composing = true;
    buffer.edit(draft);
    await expect(buffer.flush()).rejects.toThrow();
    await expect(buffer.command(command)).rejects.toThrow();
    expect(api.write).not.toHaveBeenCalled();
    buffer.composing = false;
    api.write.mockRejectedValueOnce(new PlotError('conflict', '版本变化'));
    await expect(buffer.flush()).rejects.toThrow();
    await expect(buffer.flush()).rejects.toThrow();
    expect(api.write).toHaveBeenCalledTimes(1);
    expect(buffer.snapshot().content).toEqual(draft);
  });
});
