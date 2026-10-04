import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchBlueprintChapters, fetchBlueprintCurrent, saveBlueprintDraft, adoptBlueprintDraft, fetchBlueprintOperation } from './services';

function stubJson(status: number, body: unknown) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => Response.json(body, { status }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

beforeEach(() => {
  vi.unstubAllGlobals();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('blueprint client', () => {
  it('always sends the explicit project id and scope key', async () => {
    const fetchMock = stubJson(200, { project_id: 'alpha', scope: { kind: 'book' }, content: {} });

    await fetchBlueprintCurrent('alpha', 'chapter:ch_1');

    const url = String(fetchMock.mock.calls[0]?.[0]);
    expect(url).toContain('/api/story/blueprints/current');
    expect(url).toContain('project_id=alpha');
    expect(url).toContain('scope_key=chapter%3Ach_1');
  });

  it('maps HTTP outcomes to states the author can act on', async () => {
    stubJson(404, {});
    expect(await fetchBlueprintCurrent('alpha', 'chapter:missing')).toEqual({ kind: 'not-found' });

    stubJson(401, {});
    expect(await fetchBlueprintCurrent('alpha', 'book')).toEqual({ kind: 'unauthorized' });

    stubJson(409, { detail: { code: 'blueprint_cursor_stale', message: 'stale' } });
    expect(await fetchBlueprintChapters('alpha', { cursor: 'c1' })).toEqual({ kind: 'stale' });

    stubJson(400, { detail: { code: 'scope_invalid', message: '未知的蓝图作用域。' } });
    expect(await fetchBlueprintCurrent('alpha', 'nonsense')).toEqual({
      kind: 'refused',
      message: '未知的蓝图作用域。',
    });
  });

  it('reports a dropped connection as failed instead of an empty blueprint', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_url: string, _init?: RequestInit) => { throw new TypeError('Failed to fetch'); }));

    expect(await fetchBlueprintCurrent('alpha', 'book')).toEqual({ kind: 'failed', detail: 'network' });
  });

  it('passes the limit and cursor through for the directory', async () => {
    const fetchMock = stubJson(200, { items: [], next_cursor: null, has_more: false });

    await fetchBlueprintChapters('alpha', { limit: 20, cursor: 'c2' });

    const url = String(fetchMock.mock.calls[0]?.[0]);
    expect(url).toContain('limit=20');
    expect(url).toContain('cursor=c2');
  });

  it('lets an abort propagate so a late response cannot be mistaken for a failure', async () => {
    const abortError = new Error('aborted');
    abortError.name = 'AbortError';
    vi.stubGlobal('fetch', vi.fn(async (_url: string, _init?: RequestInit) => { throw abortError; }));

    await expect(fetchBlueprintCurrent('alpha', 'book')).rejects.toThrow('aborted');
  });

  it('posts a new working copy to /drafts and an edit to the draft path', async () => {
    const fetchMock = stubJson(200, { draft_id: 'draft_1', revision: 1, status: 'editing' });

    await saveBlueprintDraft('alpha', {
      scope_key: 'book', content: { kind: 'book' }, operation_id: 'op_1', base_content_hash: 'h1',
    });
    await saveBlueprintDraft('alpha', {
      scope_key: 'book', content: { kind: 'book' }, operation_id: 'op_2', draft_id: 'draft_1',
      expected_draft_revision: 1,
    });

    expect(String(fetchMock.mock.calls[0]?.[0])).toContain('/api/story/blueprints/drafts?project_id=alpha');
    expect(String(fetchMock.mock.calls[1]?.[0])).toContain('/api/story/blueprints/drafts/draft_1?project_id=alpha');
    expect(fetchMock.mock.calls[1]?.[1]?.method).toBe('POST');
  });

  it('reports a dropped connection on a write as unknown, not as a failure to retry', async () => {
    vi.stubGlobal('fetch', vi.fn(async (_url: string, _init?: RequestInit) => { throw new TypeError('Failed to fetch'); }));

    expect(await saveBlueprintDraft('alpha', {
      scope_key: 'book', content: {}, operation_id: 'op_1',
    })).toEqual({ kind: 'unknown', detail: 'network' });
  });

  it('reports 5xx, 408 and a malformed receipt as unknown outcomes', async () => {
    stubJson(503, { detail: { code: 'outcome_unknown', message: 'may have landed' } });
    expect(await adoptBlueprintDraft('alpha', {
      draft_id: 'd', expected_draft_revision: 1, expected_current_hash: 'h',
      expected_adopted_revision_id: null, operation_id: 'op',
    })).toEqual({ kind: 'unknown', detail: 'http 503' });

    stubJson(408, {});
    expect(await saveBlueprintDraft('alpha', { scope_key: 'book', content: {}, operation_id: 'op' }))
      .toEqual({ kind: 'unknown', detail: 'http 408' });

    // 502 带一个非对象正文（损坏的成功回执）也只算未知。
    vi.stubGlobal('fetch', vi.fn(async (_url: string, _init?: RequestInit) => new Response('nope', { status: 200 })));
    expect(await saveBlueprintDraft('alpha', { scope_key: 'book', content: {}, operation_id: 'op' }))
      .toEqual({ kind: 'unknown', detail: 'malformed receipt' });
  });

  it('keeps the server conflict code so the UI can tell stale from draft conflict', async () => {
    stubJson(409, { detail: { code: 'blueprint_stale', message: '当前蓝图已变化' } });

    expect(await adoptBlueprintDraft('alpha', {
      draft_id: 'd', expected_draft_revision: 1, expected_current_hash: 'h',
      expected_adopted_revision_id: null, operation_id: 'op',
    })).toEqual({ kind: 'conflict', code: 'blueprint_stale', message: '当前蓝图已变化' });
  });

  it('reads an operation journal entry read-only', async () => {
    stubJson(200, { status: 'applied', receipt: { draft_id: 'draft_1' } });

    expect(await fetchBlueprintOperation('alpha', 'op_1')).toEqual({
      kind: 'ok', value: { status: 'applied', receipt: { draft_id: 'draft_1' } },
    });
  });
});
