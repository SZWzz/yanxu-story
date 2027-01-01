import { beforeEach, describe, expect, it, vi } from 'vitest';

import { claimProject, createProject, deleteProject, fetchProjectCatalog, invalidateProjectCatalog } from './projects';
import { recoveryStore } from './recovery';
import { readStorageString, writeStorageString, removeStorageItem } from '../lib/storage';

// 模块级的去重窗口会跨测试保留，每条用例前清掉。
beforeEach(() => { invalidateProjectCatalog(); });

it.each([
  ['创建', () => createProject({ projectId: 'alpha', name: '秋江' })],
  ['命名', () => claimProject('alpha', { name: '秋江' })],
] as const)('%s作品区分明确拒绝与未能核对的回执', async (_label, write) => {
  const good = { id: 'alpha', name: '秋江', is_implicit: false };
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(Response.json({ detail: 'invalid' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json({}, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ ...good, id: 'other' }))
    .mockResolvedValueOnce(Response.json({ ...good, is_implicit: true }))
    .mockResolvedValueOnce(Response.json({ id: 'alpha' }))
    .mockResolvedValueOnce(Response.json(good)));
  try {
    expect((await write()).kind).toBe('refused');
    for (let i = 0; i < 4; i++) expect((await write()).kind).toBe('failed');
    expect((await write()).kind).toBe('ok');
  } finally {
    vi.unstubAllGlobals();
  }
});

it('删除项目遇到服务端异常时要求先核对，明确的拒绝仍显示原因', async () => {
  const send = vi.fn().mockResolvedValueOnce(Response.json({ detail: 'busy' }, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ detail: 'refused' }, { status: 409 }));
  vi.stubGlobal('fetch', send);
  try {
    expect(await deleteProject('alpha')).toMatchObject({ kind: 'failed', detail: expect.stringContaining('核对') });
    expect((await deleteProject('alpha')).kind).toBe('refused');
  } finally {
    vi.unstubAllGlobals();
  }
});

it('只在删除项目的回执核对成功后清理该项目的剧情图草稿、视口和操作号', async () => {
  const keys = (id: string) => [
    'storyide:plot-layout:v1:' + JSON.stringify([id, 'ch', 'g', 'r']),
    'storyide:plot-layout:v1:' + JSON.stringify([id, 'ch', 'g', 'r']) + ':view',
    'storyide:plot-create:' + JSON.stringify([id, 'ch', 'session']),
    'storyide:plot-to-blueprint:' + JSON.stringify([id, 'g']),
  ];
  for (const projectId of ['a', 'a2']) {
    await recoveryStore.save({ kind: 'plot', projectId, documentId: 'plot:g', path: '', draft: '场景',
      baseFingerprint: 'hash', savedAt: new Date().toISOString() });
    keys(projectId).forEach(k => writeStorageString(k, 'layout'));
  }
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({}, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ project_id: 'a2', deleted: true }))
    .mockResolvedValueOnce(Response.json({ project_id: 'a', deleted: true }));
  vi.stubGlobal('fetch', fetch);
  try {
    await deleteProject('a');
    await deleteProject('a');
    expect((await recoveryStore.list('a'))).toHaveLength(1);
    expect(keys('a').every(k => !!readStorageString(k))).toBe(true);
    await deleteProject('a');
    expect(await recoveryStore.list('a')).toHaveLength(0);
    expect(keys('a').every(k => !readStorageString(k))).toBe(true);
    expect(await recoveryStore.list('a2')).toHaveLength(1);
    expect(keys('a2').every(k => !!readStorageString(k))).toBe(true);
  } finally {
    vi.unstubAllGlobals();
    [...keys('a'), ...keys('a2')].forEach(removeStorageItem);
    await recoveryStore.remove('a', 'plot:g');
    await recoveryStore.remove('a2', 'plot:g');
  }
});

/**
 * 2026-11-22 审计 P2-8：首屏 `/api/story/projects` 请求两次。
 *
 * `App` 读一次目录（项目切换器 + 左栏计数），`ProjectSetupDialog` 打开时又读一次。
 * 两次都打同一个接口、同一份数据 —— 首屏白付一个往返。这里钉住"同一时刻的并发读
 * 只发一次请求"，同时钉住"读完之后再读会真的重新请求"（不缓存过期数据）。
 */

const catalogBody = (projects: unknown[] = []) => JSON.stringify({
  projects,
  unclaimed_projects: [],
  workspace_root: '/tmp/vault',
});

describe('项目目录读取去重', () => {
  it('新副本注册后作废旧请求，迟到的旧目录不能盖掉新项目', async () => {
    let finish!: (res: Response) => void;
    const first = new Promise<Response>((resolve) => { finish = resolve; });
    const send = vi.fn().mockReturnValueOnce(first)
      .mockResolvedValueOnce(new Response(catalogBody([{ id: 'copy', name: '新副本' }])));
    vi.stubGlobal('fetch', send);
    try {
      const stale = fetchProjectCatalog();
      invalidateProjectCatalog();
      const current = fetchProjectCatalog();
      const count = send.mock.calls.length;
      if (count > 1) await current;
      finish(new Response(catalogBody([])));
      await stale;
      expect(count).toBe(2);
      expect(await fetchProjectCatalog()).toMatchObject({ catalog: { projects: [{ id: 'copy' }] } });
      expect(send).toHaveBeenCalledTimes(2);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it.each([null, {}, { projects: [null] }, { projects: [{ id: '' }] }])(
    '目录异常时禁止用空项目列表引导新建 %#', async (body) => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body)));
      try {
        expect((await fetchProjectCatalog()).kind).toBe('failed');
      } finally {
        vi.unstubAllGlobals();
      }
    },
  );

  it('并发调用只发一次请求', async () => {
    const fetchMock = vi.fn(async () => new Response(
      catalogBody([{ id: 'alpha', name: '夜航船', conversations: 1, documents: 2 }]),
      { status: 200, headers: { 'content-type': 'application/json' } },
    ));
    vi.stubGlobal('fetch', fetchMock);
    try {
      const [first, second] = await Promise.all([
        fetchProjectCatalog(),
        fetchProjectCatalog(),
      ]);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(first.kind).toBe('ok');
      expect(second.kind).toBe('ok');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('过了去重窗口之后再读，会真的重新请求（不缓存过期数据）', async () => {
    const fetchMock = vi.fn(async () => new Response(catalogBody(), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await fetchProjectCatalog();
      // 2026-11-23 第三轮审计 P3：加了 1 秒的短时去重窗口，跨过它才是"下一次读"。
      await new Promise((resolve) => setTimeout(resolve, 1200));
      await fetchProjectCatalog();
      expect(fetchMock).toHaveBeenCalledTimes(2);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('失败之后不把失败结果留给下一次（下一次要重新试）', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response('boom', { status: 500 }))
      .mockResolvedValueOnce(new Response(catalogBody(), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      const failed = await fetchProjectCatalog();
      expect(failed.kind).toBe('failed');
      const retried = await fetchProjectCatalog();
      expect(retried.kind).toBe('ok');
      expect(fetchMock).toHaveBeenCalledTimes(2);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

/**
 * 2026-11-23 第三轮审计 P3：冷启动 `/api/story/projects` 请求两次。
 *
 * 上一轮加的是**在途**去重（并发时只发一次），但 `App` 与 `ProjectSwitcher`
 * 是**串行**各读一次 —— 第一次读完之后第二次又发。实测冷启动 8 个 API 调用里
 * 有 2 个是同一个目录请求。
 */
describe('目录读取的短时去重', () => {
  it('串行紧挨着的两次读只发一次请求', async () => {
    const fetchMock = vi.fn(async () => new Response(catalogBody(), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await fetchProjectCatalog();
      await fetchProjectCatalog();
      expect(fetchMock).toHaveBeenCalledTimes(1);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('新建/认领之后作废窗口，下一次读真的打到服务端', async () => {
    const fetchMock = vi.fn(async () => new Response(catalogBody(), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      await fetchProjectCatalog();
      invalidateProjectCatalog();
      await fetchProjectCatalog();
      expect(fetchMock).toHaveBeenCalledTimes(2);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
