import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchWebSearchSettings, saveWebSearchSettings } from './webSearchSettings';

const value = {
  provider: 'tavily', searxng_base_url: 'https://search.example.test',
  provider_from_environment: false, searxng_url_from_environment: false,
  api_keys: { tavily: { saved: true, environment: false }, exa: { saved: false, environment: false },
    brave: { saved: false, environment: false } },
};
function send(body: unknown, status = 200) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status })));
}
afterEach(() => vi.unstubAllGlobals());

describe('网页搜索设置回执', () => {
  it('guards saved URLs and distinguishes malformed data from a local default', async () => {
    send({ ...value, searxng_base_url: undefined });
    expect((await fetchWebSearchSettings()).kind).toBe('failed');
    send({ ...value, provider_from_environment: 'false' });
    expect((await fetchWebSearchSettings()).kind).toBe('failed');
    send(value);
    expect((await saveWebSearchSettings({ searxngBaseUrl: 'https://search.example.test/' })).kind).toBe('ok');
  });
  it('does not confirm a different service, key presence or address', async () => {
    send(value);
    expect((await saveWebSearchSettings({ provider: 'auto' })).kind).toBe('unknown');
    expect((await saveWebSearchSettings({ searxngBaseUrl: '' })).kind).toBe('unknown');
    expect((await saveWebSearchSettings({ apiKeyProvider: 'tavily', clearApiKey: true })).kind).toBe('unknown');
    expect((await saveWebSearchSettings({ apiKeyProvider: 'brave', apiKey: 'test' })).kind).toBe('unknown');
  });
  it('does not allow retries after a lost reply', async () => {
    for (const status of [200, 408, 503]) {
      send({}, status);
      expect((await saveWebSearchSettings({ provider: 'auto' })).kind).toBe('unknown');
    }
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('network')));
    expect((await saveWebSearchSettings({ provider: 'auto' })).kind).toBe('unknown');
    send({ detail: '无效' }, 400);
    expect((await saveWebSearchSettings({ provider: 'auto' })).kind).toBe('refused');
  });
});
