import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fetchPendingProposals } from '../../services/version';
import { fetchLatestSeamReview } from './services';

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
  it('仅当前项目的全书响应显式开启定向设定，保留内容摘要', async () => {
    for (const flag of [true, false, undefined, 'true']) {
      stubJson(200, { project_id:'alpha', scope:{kind:'book'}, content_hash:'h', book_settings_available:flag });
      expect(await fetchBlueprintCurrent('alpha','book')).toMatchObject({
        kind:'ok', value:{content_hash:'h', book_settings_available:flag === true},
      });
    }
    stubJson(200, {project_id:'other',scope:{kind:'book'},book_settings_available:true});
    expect(await fetchBlueprintCurrent('alpha','book')).toMatchObject({kind:'failed'});
  });
  it('衔接检查限定章对时传递上章 ID，未指定时仍读取本章最新结果', async () => {
    const get = stubJson(200, {seam_review: null});
    await fetchLatestSeamReview('alpha', 'two', undefined, 'one/A');
    await fetchLatestSeamReview('alpha', 'two');
    expect(get.mock.calls[0][0]).toContain('/two/seam-review/latest?project_id=alpha&prev_chapter_id=one%2FA');
    expect(get.mock.calls[1][0]).toMatch(/\/two\/seam-review\/latest\?project_id=alpha$/);
  });
  it('reads proposals only for the selected project and scope, including a linked suggestion', async () => {
    const request = stubJson(200, { project_id: 'alpha', items: [] });
    const target = { scopeKey: 'chapter:c1', draftId: 'proposal-5' };
    expect(await fetchPendingProposals('alpha', target)).toMatchObject({ kind: 'ok' });
    const url = new URL(request.mock.calls[0][0], 'http://localhost');
    expect(url.searchParams.get('scope_key')).toBe('chapter:c1');
    expect(url.searchParams.get('draft_id')).toBe('proposal-5');
    stubJson(200, { project_id: 'other', items: [] });
    expect(await fetchPendingProposals('alpha', target)).toMatchObject({ kind: 'failed' });
  });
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

  it('posts a new working copy and uses the strict PATCH body to revise a saved draft', async () => {
    const fetchMock = stubJson(200, { draft_id: 'draft_1', revision: 1, status: 'editing' });

    await saveBlueprintDraft('alpha', {
      scope_key: 'book', content: { kind: 'book' }, operation_id: 'op_1', base_content_hash: 'h1',
    });
    await saveBlueprintDraft('alpha', {
      scope_key: 'book', content: { kind: 'book' }, operation_id: 'op_2', draft_id: 'draft_1',
      expected_draft_revision: 1,
    });

    expect(String(fetchMock.mock.calls[0]?.[0])).toContain('/api/story/blueprints/drafts?project_id=alpha');
    expect(fetchMock.mock.calls[0]?.[1]?.method).toBe('POST');
    expect(String(fetchMock.mock.calls[1]?.[0])).toContain('/api/story/blueprints/drafts/draft_1?project_id=alpha');
    expect(fetchMock.mock.calls[1]?.[1]?.method).toBe('PATCH');
    expect(JSON.parse(String(fetchMock.mock.calls[1]?.[1]?.body))).toEqual({
      content: { kind: 'book' }, expected_draft_revision: 1, operation_id: 'op_2',
    });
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

it('refuses to treat a different scope, operation or revision as the submitted draft', async () => {
  const value={project_id:'alpha',scope_key:'book',operation_id:'o',draft_id:'m',revision:2,status:'editing',
    content_hash:'new',base_content_hash:'old',updated_at:''};
  const request={scope_key:'book',operation_id:'o',draft_id:'m',expected_draft_revision:1,base_content_hash:'old',content:{}};
  for (const patch of [{scope_key:'chapter:2'},{operation_id:'other'},{revision:1},{project_id:'wrong'},{draft_id:'z'}]) {
    stubJson(200,{...value,...patch});
    expect((await saveBlueprintDraft('alpha',request)).kind).toBe('unknown');
  }
  stubJson(200,value);
  expect((await saveBlueprintDraft('alpha',request)).kind).toBe('ok');
  stubJson(200,{...value,adopted_from_draft_id:'wrong',revision_id:'r1'});
  expect((await adoptBlueprintDraft('alpha',{draft_id:'m',operation_id:'o',expected_current_hash:'old',
    expected_draft_revision:2,expected_adopted_revision_id:null})).kind).toBe('unknown');
});
