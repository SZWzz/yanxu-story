import { afterEach, describe, expect, it, vi } from 'vitest';

import { createProjectBackup, fetchProjectBackups, importProjectBackup, restoreProjectBackup } from './backups';

const saved = { project_id: 'alpha', path: 'D:\\vault\\.storyide\\backups\\alpha.zip' };
const restored = {
  project_id: 'copy',
  restored_project_id: 'copy',
  source_project_id: 'beta',
  path: '/vault/.storyide/projects/copy/notes',
  name: '雾钟校对稿',
};
const archive = {
  path: saved.path,
  filename: 'alpha.zip',
  project_match: true,
  created_at: '2026-12-25T10:00:00Z',
  size_bytes: 4096,
};

function respond(payload: unknown, status = 200) {
  const send = vi.fn().mockResolvedValue(Response.json(payload, { status }));
  vi.stubGlobal('fetch', send);
  return send;
}

afterEach(() => vi.unstubAllGlobals());

describe('备份回执', () => {
  it('由服务端分配文件名，核对保存路径和项目', async () => {
    const send = respond(saved);
    expect(await createProjectBackup('alpha')).toEqual({ kind: 'ok', projectId: 'alpha', path: saved.path });
    expect(JSON.parse(send.mock.calls[0][1].body)).toEqual({ path: null });
    expect(send).toHaveBeenCalledTimes(1);
  });

  it.each([null, { path: saved.path }, { ...saved, project_id: 'beta' }, { ...saved, path: '  ' }])(
    '未收到本项目的有效备份路径时保留未知结果 %#', async (payload) => {
      respond(payload);
      expect(await createProjectBackup('alpha')).toMatchObject({ kind: 'unconfirmed', detail: expect.stringContaining('备份列表') });
    },
  );

  it.each([
    null, {}, { project_id: 'beta', backups: [archive] }, { project_id: 'alpha', backups: [null] },
    { project_id: 'alpha', backups: [{ ...archive, project_match: 'false' }] },
    { project_id: 'alpha', backups: [{ ...archive, filename: 'other.zip' }] },
  ])('列表损坏或归属不明时显示读取失败 %#', async (payload) => {
    respond(payload);
    expect((await fetchProjectBackups('alpha')).kind).toBe('failed');
  });

  it('保留工作区其他项目的备份并正确标注来源', async () => {
    respond({ project_id: 'beta', backups: [{ ...archive, project_match: false }] });
    expect(await fetchProjectBackups('beta')).toMatchObject({
      kind: 'ok', backups: [{ filename: 'alpha.zip', sizeBytes: 4096, projectMatch: false }],
    });
  });
});

describe.each([
  ['恢复', () => restoreProjectBackup('alpha', saved.path, restored.name)],
  ['导入', () => importProjectBackup('alpha', new File(['abc'], 'external.zip'))],
] as const)('%s备份', (_label, run) => {
  it('允许从工作区的另一份原稿恢复，要求回执指向新项目', async () => {
    respond(restored);
    expect(await run()).toMatchObject({ kind: 'ok', restoredProjectId: 'copy', name: restored.name, path: restored.path });
  });

  it.each([
    null, {}, { ...restored, restored_project_id: '' }, { ...restored, path: null },
    { ...restored, project_id: 'different' }, { ...restored, restored_project_id: 'alpha', project_id: 'alpha' },
    { ...restored, name: '  ' }, { ...restored, target_path: '/another-project' },
  ])('无法确认新项目时不会提示成功，也不会自动重发 %#', async (payload) => {
    const send = respond(payload);
    expect(await run()).toMatchObject({ kind: 'unconfirmed', detail: expect.stringContaining('项目列表') });
    expect(send).toHaveBeenCalledTimes(1);
  });

  it('区分明确拒绝和连接中断、服务器出错', async () => {
    respond({ detail: 'invalid archive' }, 400);
    expect(await run()).toEqual({ kind: 'failed', detail: 'invalid archive' });
    respond(null, 401);
    expect((await run()).kind).toBe('unauthorized');
    respond(null, 503);
    expect((await run()).kind).toBe('unconfirmed');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
    expect((await run()).kind).toBe('unconfirmed');
  });
});
