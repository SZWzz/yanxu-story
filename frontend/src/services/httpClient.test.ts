import { afterEach, describe, expect, it, vi } from 'vitest';

import { listDeliveries } from './delivery';
import { fetchMcpServers } from './mcpSettings';
import { fetchMemoryFace } from './memory';
import { fetchProjectCatalog, invalidateProjectCatalog } from './projects';
import { fetchRetrievalSettings } from './retrieval';
import { fetchWebSearchSettings } from './webSearchSettings';

afterEach(() => {
  vi.unstubAllGlobals();
  invalidateProjectCatalog();
});

describe('same-origin JSON clients', () => {
  it.each([
    ['projects', fetchProjectCatalog],
    ['delivery', () => listDeliveries('alpha')],
    ['memory', () => fetchMemoryFace('alpha')],
    ['MCP', fetchMcpServers],
    ['retrieval', () => fetchRetrievalSettings('alpha')],
    ['web search', fetchWebSearchSettings],
  ] as const)('%s distinguishes cancellation, network failure and expired credentials', async (_, request) => {
    const aborted = new DOMException('canceled', 'AbortError');
    const fetch = vi.fn()
      .mockRejectedValueOnce(aborted)
      .mockRejectedValueOnce(new TypeError())
      .mockResolvedValueOnce(new Response('', { status: 401 }))
      .mockResolvedValueOnce(new Response('', { status: 403 }));
    vi.stubGlobal('fetch', fetch);
    await expect(request()).rejects.toBe(aborted);
    expect(await request()).toEqual({ kind: 'failed', detail: 'network' });
    expect(await request()).toEqual({ kind: 'unauthorized' });
    expect(await request()).toEqual({ kind: 'unauthorized' });
    expect(fetch).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
      method: 'GET', credentials: 'same-origin',
    }));
  });
});
