import { afterEach, expect, it, vi } from 'vitest';
import { readCreationGuide, readGuideOperation, updateCreationGuide } from './service';
afterEach(() => vi.unstubAllGlobals());
it('不把残缺事实响应展示为空作品', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    project_id: 'alpha', instance: 'i', eligible: true, phase: 'exploring',
    control: { status: 'idle', version: 0, skipped: [] }, facts: {}, blueprint: { source_changed: false },
  }))));
  expect(await readCreationGuide('alpha', 's1')).toEqual({ kind: 'failed' });
});
it('写回执不完整时保留未知结果', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    project_id: 'alpha', operation_id: 'op1', control: { version: 1 },
  }))));
  expect(await updateCreationGuide('alpha', { session_id: 's1', action: 'start', expected_version: 0, operation_id: 'op1' })).toEqual({ kind: 'unknown' });
});
it('核对回执缺少控制事实时不能宣布成功', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    status: 'applied', receipt: { project_id: 'alpha', operation_id: 'op1' },
  }))));
  expect(await readGuideOperation('alpha', 's1', 'op1')).toEqual({ kind: 'failed' });
});
