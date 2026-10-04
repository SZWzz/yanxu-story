import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchWorldRules } from './storyWorldRules';

const PAGE = {
  world_id: 'world/one',
  rules: [{ id: 'rule/one', name: '灵气', summary: '会逐年衰减' }],
  has_more: false,
};

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe('world rules service', () => {
  it('loads a bounded world-scoped summary page', async () => {
    respond(200, PAGE);
    await expect(fetchWorldRules('alpha', 'world/one', { limit: 20, offset: 0 })).resolves.toEqual({
      kind: 'ok', worldId: 'world/one', rules: PAGE.rules, hasMore: false,
    });
    expect(fetch).toHaveBeenCalledWith(
      '/api/story/worlds/world%2Fone/rules?project_id=alpha&limit=20&offset=0',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    );
  });

  it('rejects malformed summary rows', async () => {
    respond(200, { ...PAGE, rules: [{ id: 'rule/one', name: '灵气', summary: '会逐年衰减', extra: true }] });
    await expect(fetchWorldRules('alpha', 'world/one')).resolves.toEqual({ kind: 'failed', detail: 'world rules 响应格式无效' });
  });
});
