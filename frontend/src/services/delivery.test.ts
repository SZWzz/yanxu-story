import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createDelivery,
  deliveryDownloadHref,
  listDeliveries,
  previewDelivery,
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
