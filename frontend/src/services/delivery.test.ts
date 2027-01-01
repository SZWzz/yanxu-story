import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createDelivery,
  deliveryDownloadHref,
  fetchDeliveryAudit,
  fetchWordCount,
  listDeliveries,
  previewDelivery,
  saveWordCountTarget,
} from './delivery';

type Call = { method: string; url: string; body: unknown };
const calls: Call[] = [];

function respond(status = 200, body: unknown = {}) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({
        method: String(init?.method ?? 'GET'),
        url: String(input),
        body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
      });
      return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
    }),
  );
}

const READY = {
  status: 'ready',
  format: 'markdown',
  chapters: [{ id: 'c1' }],
  issues: [],
  chapter_count: 1,
  chapter_order: ['章节/第一章.md'],
  preflight: { blocking: [], warnings: [] },
};

const ROW = {
  id: 'delivery_1',
  artifact_id: 'delivery_1',
  project_id: 'alpha',
  format: 'markdown',
  status: 'generated',
  artifact_path: '/vault/.storyide/deliveries/alpha/delivery_1.md',
  manifest: { chapter_order: ['章节/第一章.md'] },
  created_at: '2026-09-21',
};

beforeEach(() => {
  calls.length = 0;
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe('delivery client', () => {
  it('requires the exact project, report and finding when following a preflight warning', async () => {
    const body = { project_id: 'alpha', id: 'audit_1', chapter_id: 'c2', freshness: { state: 'fresh' },
      report: { manual_report: { summary: '报告摘要' } },
      findings: [{ id: 'f1', message: '雨伞去向', source: { suggestion: '补一句交代' } }] };
    respond(200, body);
    expect(await fetchDeliveryAudit('alpha', 'audit_1', 'f1')).toMatchObject({
      kind: 'ok', summary: '报告摘要', findings: [{ id: 'f1', message: '雨伞去向', suggestion: '补一句交代' }],
    });
    expect(calls[0].url).toBe('/api/story/audits/audit_1?project_id=alpha');
    for (const changed of [{ project_id: 'beta' }, { id: 'other' }, { findings: [] }]) {
      respond(200, { ...body, ...changed });
      expect((await fetchDeliveryAudit('alpha', 'audit_1', 'f1')).kind).toBe('failed');
    }
  });

  it('asks preflight and the listing for one named project', async () => {
    respond(200, READY);
    await previewDelivery('alpha', 'markdown');
    respond(200, { deliveries: [ROW] });
    await listDeliveries('alpha');

    expect(calls[0].url).toBe('/api/story/deliveries/preview?project_id=alpha&format=markdown');
    expect(calls[1].url).toBe('/api/story/deliveries?project_id=alpha&limit=50');
    // 服务器给的绝对路径不进界面状态：只有"有没有文件"。
    expect(JSON.stringify(await listDeliveries('alpha').then((r) => (r.kind === 'ok' ? r.artifacts : r)))).not.toContain(
      '/vault/',
    );
  });

  it('reports a blocked preflight with the server’s own issue codes', async () => {
    respond(200, {
      status: 'blocked',
      format: 'markdown',
      chapters: [],
      issues: [{ code: 'no_chapters', message: '至少需要一章才能交付' }],
      chapter_count: 0,
      chapter_order: [],
    });
    const result = await previewDelivery('alpha');
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.preview.status).toBe('blocked');
    expect(result.preview.issues.map((issue) => issue.code)).toEqual(['no_chapters']);
  });

  it('keeps pending proposals as advisory warnings in an otherwise ready preflight', async () => {
    respond(200, {
      ...READY,
      preflight: { blocking: [], warnings: [{ code: 'pending_proposals', count: 2 }] },
    });

    const result = await previewDelivery('alpha');
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.preview.status).toBe('ready');
    expect(result.preview.issues).toEqual([]);
    expect(result.preview.warnings).toEqual([{ code: 'pending_proposals', count: 2 }]);
  });

  it('keeps chapter references so a blocked issue can open its manuscript', async () => {
    respond(200, {
      ...READY,
      status: 'blocked',
      chapters: [{ id: 'c1', title: '第一章', note_path: '章节/第一章.md', status: 'drafting' }],
      issues: [{ code: 'chapter_not_completed', chapter_id: 'c1', status: 'drafting' }],
    });

    const result = await previewDelivery('alpha');
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.preview.chapters).toEqual([
      { id: 'c1', title: '第一章', note_path: '章节/第一章.md', status: 'drafting' },
    ]);
  });

  it('拒绝错作品的历史、预检和生成回执', async () => {
    const other = { ...ROW, project_id: 'beta' };
    respond(200, { deliveries: [other] });
    expect((await listDeliveries('alpha')).kind).toBe('failed');
    respond(200, { ...READY, project_id: 'beta' });
    expect((await previewDelivery('alpha')).kind).toBe('failed');
    respond(200, other);
    expect((await createDelivery('alpha')).kind).toBe('failed');
  });

  it('服务端中断不能显示为已明确拒绝生成或成功读取空历史', async () => {
    respond(503, { deliveries: [] });
    expect((await listDeliveries('alpha')).kind).toBe('failed');
    expect((await createDelivery('alpha')).kind).toBe('failed');
  });

  it('keeps an unreadable preflight from looking like "ready with zero chapters"', async () => {
    respond(200, { status: 'ready' });
    await expect(previewDelivery('alpha')).resolves.toMatchObject({
      kind: 'failed',
      detail: 'delivery preview 缺少章节列表',
    });

    respond(200, { status: 'maybe' });
    await expect(previewDelivery('alpha')).resolves.toMatchObject({ kind: 'failed' });

    respond(200, {});
    await expect(listDeliveries('alpha')).resolves.toMatchObject({
      kind: 'failed',
      detail: 'deliveries 不是一行列表',
    });
  });

  it('surfaces the server’s own refusal when preflight has moved', async () => {
    // 界面看到 ready 也可能被服务器拒（章节在中间被改），那句 400 必须原样带回来。
    // `workflow_http_error` 把 detail 编成稳定 code（`story_narrative.NarrativeError.code`），
    // 所以这里带回来的是 'delivery_blocked' 这样的机器可读值。
    respond(400, { detail: 'delivery_blocked' });
    await expect(createDelivery('alpha')).resolves.toEqual({ kind: 'refused', message: 'delivery_blocked' });
    expect(calls[0].url).toBe('/api/story/deliveries?project_id=alpha');
    expect(calls[0].body).toEqual({ format: 'markdown' });
  });

  it('links downloads through the route, never through the stored path', async () => {
    expect(deliveryDownloadHref('alpha', 'delivery 1')).toBe(
      '/api/story/deliveries/delivery%201/download?project_id=alpha',
    );
  });
});

it('按交付快照的章节ID顺序读取历史标题，不从当前目录或文件名推断', async () => {
  respond(200, { deliveries: [{ ...ROW, manifest: {
    project_id: 'alpha', title: '当时的作品名', chapter_order: ['old/a.md', 'old/c.md'],
    chapters: ['c1', 'c3'], chapter_metadata: { c3: { title: '第三章 潮声' }, c1: { title: '第一章 旧信' } },
  } }] });
  expect(await listDeliveries('alpha')).toMatchObject({ kind: 'ok', artifacts: [{
    title: '当时的作品名', chapterTitles: ['第一章 旧信', '第三章 潮声'], chapterCount: 2,
  }] });
});

it.each([
  { chapter_order: ['第一章.md'] },
  { chapter_order: ['a.md', 'b.md'], chapters: ['c1', 'c2'], chapter_metadata: { c1: { title: '只有一章的标题' } } },
  { project_id: 'beta', chapter_order: ['a.md'], chapters: ['c1'], chapter_metadata: { c1: { title: '其他作品的标题' } } },
])('缺少完整可信范围时保留未知，不把路径当标题', async manifest => {
  respond(200, { deliveries: [{ ...ROW, manifest }] });
  expect(await listDeliveries('alpha')).toMatchObject({ kind: 'ok', artifacts: [{ chapterTitles: null }] });
});

it('新生成交付与历史列表使用同一份标题快照', async () => {
  respond(200, { ...ROW, manifest: { title: '定稿名', chapter_order: ['a.md'], chapters: ['c1'], chapter_metadata: { c1: { title: '旧标题' } } } });
  expect(await createDelivery('alpha')).toMatchObject({ kind: 'ok', artifact: { title: '定稿名', chapterTitles: ['旧标题'] } });
});

it('把交付的 freshness 带出来，并按章号重排选择顺序', async () => {
  // 2026-12-13 评审 P1：服务器知道这份交付已过期，界面以前把它丢了；
  // 章节顺序以前跟着作者点击顺序走（实测 1 → 3 → 2），目录不该这样排。
  respond(200, {
    deliveries: [{
      ...ROW,
      freshness: { state: 'stale', reason: 'chapter_set_changed' },
      manifest: {
        project_id: 'alpha',
        title: '示例作品',
        chapter_order: ['第一卷/第一章.md', '第一卷/第三章.md', '第一卷/第二章.md'],
        chapters: ['c1', 'c3', 'c2'],
        chapter_metadata: {
          c1: { title: '第一章 三年之辱' },
          c3: { title: '第三章 归处无名' },
          c2: { title: '第二章 灯下无光' },
        },
      },
    }],
  });

  expect(await listDeliveries('alpha')).toMatchObject({
    kind: 'ok',
    artifacts: [{
      chapterTitles: ['第一章 三年之辱', '第二章 灯下无光', '第三章 归处无名'],
      chapterOrderAdjusted: true,
      freshness: { state: 'stale', reason: 'chapter_set_changed' },
    }],
  });
});

// P0-1（2026-11-24 第二轮审计）：字数统计在真实应用上 100% 失败。
// 前端打的是 `/api/story/deliveries/word-count`，后端注册的是 `/api/story/word-count`。
// 以前没有任何测试覆盖这两个 URL，所以它一直没被发现。
it('字数统计打的是后端真正注册的那条路由', async () => {
  respond(200, { chapters: [], total: { words: 0, characters: 0 }, target: null });
  await fetchWordCount('alpha');
  expect(calls.at(-1)!.url).toBe('/api/story/word-count?project_id=alpha');
});

it('保存字数目标打的是后端真正注册的那条路由', async () => {
  respond(200, { target: { words: 1000, characters: null } });
  await saveWordCountTarget('alpha', { words: 1000, characters: null });
  expect(calls.at(-1)!.url).toBe('/api/story/word-count/target?project_id=alpha');
  expect(calls.at(-1)!.method).toBe('PUT');
});
