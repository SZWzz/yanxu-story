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
        extra: {
          publisher: 'Yanxu Story', fingerprint: 'sha256:abc', runtime: 'python',
          permissions: ['notes:read'], archive_sha256: 'c'.repeat(64), name: '笔记统计',
        },
      },
    });

    await expect(installMarketplacePlugin('note_stats', '1.0.0', false)).resolves.toEqual({
      kind: 'review',
      review: {
        id: 'note_stats', name: '笔记统计', version: '1.0.0', publisher: 'Yanxu Story', trusted: false,
        fingerprint: 'sha256:abc', runtime: 'python', permissions: ['notes:read'], archiveSha256: 'c'.repeat(64),
      },
    });
  });

  it('returns the installed result after trusting', async () => {
    respond(200, {
      installed: { id: 'note_stats', version: '1.0.0', fingerprint: 'sha256:abc' },
    });

    await expect(installMarketplacePlugin('note_stats', '1.0.0', true, 'sha256:abc', 'a'.repeat(64))).resolves.toEqual({
      kind: 'ok',
      installed: { id: 'note_stats', version: '1.0.0', fingerprint: 'sha256:abc' },
    });
  });
});

it('binds a new trust decision to the displayed fingerprint', async () => {
  respond(200, { installed: { id: 'demo', version: '1.0', fingerprint: 'sha256:expected' } });
  await installMarketplacePlugin('demo', '1.0', true, 'sha256:expected', 'a'.repeat(64));
  expect(JSON.parse(String(vi.mocked(fetch).mock.calls[0]?.[1]?.body))).toMatchObject({
    id: 'demo', version: '1.0', trust: true, fingerprint: 'sha256:expected', archive_sha256: 'a'.repeat(64),
  });
});

it.each([
  { id: 'other', version: '1.0', fingerprint: 'sha256:expected' },
  { id: 'demo', version: '2.0', fingerprint: 'sha256:expected' },
  { id: 'demo', version: '1.0', fingerprint: 'sha256:changed' },
])('rechecks mismatched market receipts %o', async (installed) => {
  respond(200, { installed });
  const result = await installMarketplacePlugin('demo', '1.0', true, 'sha256:expected', 'a'.repeat(64));
  expect(result.kind).toBe('unknown');
});

it('distinguishes a lost installation response from a refusal', async () => {
  respond(503, {});
  expect((await installMarketplacePlugin('demo', '1.0', false)).kind).toBe('unknown');
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
  expect((await installMarketplacePlugin('demo', '1.0', false)).kind).toBe('unknown');
});

it('插件列表缺失时提示重新读取，不把数据不完整当成没有插件', async () => {
  respond(200, {});
  await expect(fetchMarketplace()).resolves.toEqual({
    kind: 'failed',
    detail: '无法读取插件市场的列表，请稍后刷新。',
  });
});

it('confirms the exact package even when the publisher is already trusted', async () => {
  respond(200, { installed: { id: 'demo', version: '1.2', fingerprint: 'sha256:publisher' } });
  await installMarketplacePlugin('demo', '1.2', false, 'sha256:publisher', 'd'.repeat(64));
  expect(JSON.parse(String(vi.mocked(fetch).mock.calls[0]?.[1]?.body))).toMatchObject({
    trust: false, fingerprint: 'sha256:publisher', archive_sha256: 'd'.repeat(64),
  });
});

it.each([{}, { permissions: ['log'], runtime: 'python' }, { permissions: [null] }])(
  'refuses incomplete confirmation data %o', async (extra) => {
    respond(409, { detail: { code: 'untrusted_publisher', extra: {
      name: '测试', publisher: 'Demo', fingerprint: 'sha256:abc', ...extra,
    } } });
    expect((await installMarketplacePlugin('demo', '1.0', false)).kind).toBe('failed');
  },
);

it.each([{ publisher: {} }, { summary: { zh: [] } }, { installed_version: {} }, { versions: [null] }])(
  'rejects malformed catalog fields before rendering %o', async (row) => {
    respond(200, { plugins: [{ id: 'demo', name: '演示', ...row }] });
    expect((await fetchMarketplace()).kind).toBe('failed');
  },
);
