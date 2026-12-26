import { afterEach, expect, it, vi } from 'vitest';

import { checkForAppUpdates, compareAppVersions, PROJECT_RELEASES_URL, resolveUpdateChannel } from './appUpdates';

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

it('resolves effective update channel from explicit selection or current version', () => {
  expect(resolveUpdateChannel('auto', '0.6.4a1')).toBe('prerelease');
  expect(resolveUpdateChannel('auto', '0.6.4-a1')).toBe('prerelease');
  expect(resolveUpdateChannel('auto', '0.6.4')).toBe('stable');
  expect(resolveUpdateChannel('stable', '0.6.4a1')).toBe('stable');
  expect(resolveUpdateChannel('prerelease', '0.6.4')).toBe('prerelease');
});

it('checks the prerelease channel via /releases and picks the highest non-draft release', async () => {
  const fetcher = vi.fn(async () => new Response(JSON.stringify([
    { tag_name: 'internal-0.6.6a1', draft: true, prerelease: true },
    { tag_name: 'v0.6.4a2', draft: false, prerelease: true },
    { tag_name: 'v0.6.5a1', draft: false, prerelease: true },
    { tag_name: 'v0.6.3', draft: false, prerelease: false },
  ])));
  vi.stubGlobal('fetch', fetcher);
  expect(await checkForAppUpdates('0.6.4a1', undefined, { channel: 'auto' })).toEqual({
    kind: 'available',
    latestVersion: 'v0.6.5a1',
    releaseUrl: `${PROJECT_RELEASES_URL}/tag/v0.6.5a1`,
    channel: 'prerelease',
  });
  expect(fetcher).toHaveBeenCalledWith(
    'https://api.github.com/repos/SZWzz/yanxu-story/releases?per_page=20',
    expect.objectContaining({ credentials: 'omit', referrerPolicy: 'no-referrer' }),
  );
});

it.each([
  ['0.6.0', 'v0.6.1', -1], ['0.9.0', 'v0.10.0', -1], ['1.0.0', '0.9.9', 1],
  ['0.6.0', 'v0.6.0', 0], ['1.0.0+local', '1.0.0+release', 0],
  ['0.6.4a1', '0.6.4-a1', 0],
  ['0.6.0a1', '0.6.0', -1], ['0.6.0a1', '0.6.0a2', -1],
  ['0.6.0a10', '0.6.0a2', 1], ['0.6.0b1', '0.6.0rc1', -1],
  ['1.0.0-rc.2', '1.0.0-rc.10', -1], ['1.0.0-rc.2', '1.0.0', -1],
  ['1.0.0-beta', '1.0.0-alpha', 1], ['1.0.0-beta', '1.0.0-beta.1', -1],
  ['1.0.0-1', '1.0.0-alpha', -1], ['nightly', '1.0.0', null],
  ['01.0.0', '1.0.0', null], ['1.0.0-01', '1.0.0', null],
] as const)('compares %s and %s by version precedence', (current, latest, expected) => {
  expect(compareAppVersions(current, latest)).toBe(expected);
});

it.each([
  ['0.6.0', 'v0.7.0', 'available'], ['0.6.0', 'v0.6.0', 'current'],
  ['0.6.0a1', 'v0.6.0', 'available'],
  ['0.7.0', 'v0.6.0', 'ahead'], ['development', 'release-2026', 'uncomparable'],
] as const)('reports %s against %s as %s without sending local credentials', async (current, tag, kind) => {
  const fetcher = vi.fn(async () => new Response(JSON.stringify({ tag_name: tag, draft: false, prerelease: false, html_url: 'https://untrusted.invalid' })));
  vi.stubGlobal('fetch', fetcher);
  expect(await checkForAppUpdates(current, undefined, { channel: 'stable' })).toEqual({ kind, latestVersion: tag, releaseUrl: `${PROJECT_RELEASES_URL}/tag/${tag}` });
  expect(fetcher).toHaveBeenCalledWith('https://api.github.com/repos/SZWzz/yanxu-story/releases/latest', expect.objectContaining({
    credentials: 'omit', referrerPolicy: 'no-referrer', headers: { accept: 'application/vnd.github+json' },
  }));
});

it('does not call a missing release up to date', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })));
  expect(await checkForAppUpdates('0.6.0')).toEqual({ kind: 'not-found', channel: 'stable' });
});

it.each([403, 429, 500])('reports HTTP %s as a failure', async (status) => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status })));
  expect(await checkForAppUpdates('0.6.0')).toMatchObject({ kind: 'failed' });
});

it.each([null, {}, { tag_name: 'v1.0.0', draft: true, prerelease: false }, { tag_name: 'v1.0.0', draft: false, prerelease: true }])('refuses malformed or unpublished release data', async (body) => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body))));
  expect(await checkForAppUpdates('0.6.0')).toMatchObject({ kind: 'failed' });
});

it('times out a hanging lookup and lets the user retry', async () => {
  vi.useFakeTimers();
  vi.stubGlobal('fetch', vi.fn((_url: string, options: RequestInit) => new Promise<Response>((_resolve, reject) => {
    options.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
  })));
  const result = checkForAppUpdates('0.6.0');
  await vi.advanceTimersByTimeAsync(12_000);
  expect(await result).toEqual({ kind: 'failed', message: '检查更新超时，请稍后重试。' });
});

it('reports network failures explicitly', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline'); }));
  expect(await checkForAppUpdates('0.6.0')).toMatchObject({ kind: 'failed', message: expect.stringContaining('网络') });
});
