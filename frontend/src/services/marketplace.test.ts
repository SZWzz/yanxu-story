import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  fetchMarketplace,
  firstInstallableVersion,
  installMarketplacePlugin,
  marketSummary,
} from './marketplace';

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('marketplace client', () => {
  it('reads the engine market proxy and normalizes the catalog', async () => {
    respond(200, {
      revision: 'r1',
      generated_at: '2026-12-14T00:00:00Z',
      plugins: [{
        id: 'note_stats',
        name: 'Note Statistics',
        summary: { zh: '写作统计' },
        publisher: 'Yanxu Story',
        versions: [{ version: '1.0.0' }],
      }],
    });

    const result = await fetchMarketplace();

    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.catalog.revision).toBe('r1');
    expect(result.catalog.plugins[0].name).toBe('Note Statistics');
    expect(marketSummary(result.catalog.plugins[0])).toBe('写作统计');
    expect(firstInstallableVersion(result.catalog.plugins[0])?.version).toBe('1.0.0');
  });

  it('surfaces a login requirement without inventing a catalog', async () => {
    respond(401, { error: { code: 'unauthorized', message: 'login' } });
    await expect(fetchMarketplace()).resolves.toEqual({ kind: 'unauthorized' });
  });

  it('returns the publisher fingerprint when the first install is untrusted', async () => {
    respond(409, {
      detail: {
        code: 'untrusted_publisher',
        message: 'untrusted',
        extra: { publisher: 'Yanxu Story', fingerprint: 'sha256:abc' },
      },
    });

    await expect(installMarketplacePlugin('note_stats', '1.0.0', false)).resolves.toEqual({
      kind: 'untrusted',
      publisher: 'Yanxu Story',
      fingerprint: 'sha256:abc',
    });
  });

  it('returns the installed result after trusting', async () => {
    respond(200, {
      installed: { id: 'note_stats', version: '1.0.0', fingerprint: 'sha256:abc' },
    });

    await expect(installMarketplacePlugin('note_stats', '1.0.0', true)).resolves.toEqual({
      kind: 'ok',
      installed: { id: 'note_stats', version: '1.0.0', fingerprint: 'sha256:abc' },
    });
  });
});

it('插件列表缺失时提示重新读取，不把数据不完整当成没有插件', async () => {
  respond(200, {});
  await expect(fetchMarketplace()).resolves.toEqual({
    kind: 'failed',
    detail: '无法读取插件市场的列表，请稍后刷新。',
  });
});
