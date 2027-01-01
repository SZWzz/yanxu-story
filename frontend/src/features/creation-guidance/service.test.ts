import { afterEach, expect, it, vi } from 'vitest';
import { readCreationGuide, readGuideOperation, updateCreationGuide } from './service';
afterEach(() => vi.unstubAllGlobals());
it('章节进度必须属于当前目标且版本、正文状态与步骤可识别', async () => {
  const progress = {
    version: 1, step: 'plan_plot', chapter_id: 'chosen', fingerprint: 'p1', alignment: 'adopted',
    blueprint_revision_id: 'v1', plot: null, body: { state: 'empty', revision_id: null, fingerprint: 'body' },
  };
  const read = async (patch: object) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      project_id: 'alpha', instance: 'i', eligible: false, phase: 'ready_to_write', fingerprint: 'f1',
      control: { status: 'active', version: 1, skipped: [], source_book_revision_id: null, target_chapter_id: 'chosen' },
      facts: { manuscript: 'absent', materials: false, book_alignment: 'empty' },
      blueprint: { scope_key: 'book', draft_id: null, draft_revision: null, adopted_revision_id: null, content_hash: 'h', source_changed: false },
      chapter: { id: 'chosen', title: '旧信', adopted_revision_id: 'v1', alignment: 'adopted', progress: { ...progress, ...patch } },
    }))));
    return (await readCreationGuide('alpha', 's1')).kind;
  };
  expect(await read({})).toBe('ok');
  for (const patch of [{ chapter_id: 'other' }, { version: 2 }, { step: 'unknown' }, { body: {} }, { plot: { status: 'review' } }]) {
    expect(await read(patch)).toBe('failed');
  }
});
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
