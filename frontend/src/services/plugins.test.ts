import { afterEach, describe, expect, it, vi } from 'vitest';

import { fetchPlugins, fetchPluginSettings, savePluginSettings, togglePlugin } from './plugins';

function respond(status = 200, body: unknown = {}) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify(body), {
      status,
      headers: { 'content-type': 'application/json' },
    })),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('plugin client', () => {
  it('reads the plugin list the server actually sends', async () => {
    respond(200, {
      plugins: [
        { id: 'note_stats', name: 'Note Statistics', version: '1.0.0', enabled: true, status: undefined, error: null, permissions: [], publisher: '', fingerprint: '' },
        { id: 'open_tasks', name: 'Open Tasks', version: '0.2.0', enabled: false, status: undefined, error: null, permissions: [], publisher: '', fingerprint: '' },
      ],
    });

    await expect(fetchPlugins()).resolves.toEqual({
      kind: 'ok',
      plugins: [
        { id: 'note_stats', name: 'Note Statistics', version: '1.0.0', enabled: true, status: undefined, error: null, permissions: [], publisher: '', fingerprint: '' },
        { id: 'open_tasks', name: 'Open Tasks', version: '0.2.0', enabled: false, status: undefined, error: null, permissions: [], publisher: '', fingerprint: '' },
      ],
    });
    expect(fetch).toHaveBeenCalledWith('/api/plugins', expect.objectContaining({ credentials: 'same-origin' }));
  });

  it('refuses a half-readable list instead of toggling the wrong plugin', async () => {
    respond(200, { plugins: [{ id: 'note_stats', name: 'Note Statistics' }] });

    await expect(fetchPlugins()).resolves.toEqual({
      kind: 'failed',
      detail: '插件列表里有无法识别的条目',
    });

    respond(200, { plugins: 'nope' });
    await expect(fetchPlugins()).resolves.toMatchObject({ kind: 'failed' });
  });

  it('maps auth and transport failures to explicit states', async () => {
    respond(401, { detail: 'Not authenticated' });
    await expect(fetchPlugins()).resolves.toEqual({ kind: 'unauthorized' });

    respond(500, { detail: 'boom' });
    await expect(fetchPlugins()).resolves.toEqual({ kind: 'failed', detail: 'http_500' });
  });

  it('posts the switch to the plugin-owned toggle route', async () => {
    respond(200, { success: true, plugin: 'note_stats', enabled: false });

    await expect(togglePlugin('note_stats', false)).resolves.toEqual({ kind: 'ok', enabled: false });

    const [url, init] = vi.mocked(fetch).mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/plugins/note_stats/toggle');
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({ enabled: false });
  });

  it('does not claim success when the server did not confirm the switch', async () => {
    respond(200, { plugin: 'note_stats' });
    await expect(togglePlugin('note_stats', true)).resolves.toEqual({
      kind: 'failed',
      detail: '插件状态没有确认',
    });
  });
});

describe('plugin settings', () => {
  it('reads values and the schema', async () => {
    respond(200, {
      values: { greeting: 'hi' },
      schema: { type: 'object', properties: { greeting: { type: 'string' } } },
    });

    await expect(fetchPluginSettings('demo')).resolves.toEqual({
      kind: 'ok',
      values: { greeting: 'hi' },
      schema: { type: 'object', properties: { greeting: { type: 'string' } } },
    });
    expect(fetch).toHaveBeenCalledWith('/api/plugins/demo/settings', expect.objectContaining({
      credentials: 'same-origin',
    }));
  });

  it('saves values and returns the server-confirmed document', async () => {
    respond(200, { values: { greeting: 'hello' } });

    await expect(savePluginSettings('demo', { greeting: 'hello' })).resolves.toEqual({
      kind: 'ok',
      values: { greeting: 'hello' },
      schema: null,
    });
    const [url, init] = vi.mocked(fetch).mock.calls.at(-1)!;
    expect(url).toBe('/api/plugins/demo/settings');
    expect(init).toMatchObject({ method: 'PUT', body: JSON.stringify({ greeting: 'hello' }) });
  });

  it('surfaces the server validation message', async () => {
    respond(400, { detail: { code: 'invalid_settings', message: '设置不合法：limit 必须 >= 1' } });

    await expect(savePluginSettings('demo', { limit: 0 })).resolves.toEqual({
      kind: 'failed',
      detail: '设置不合法：limit 必须 >= 1',
    });
  });
});

describe('plugin slot contributions', () => {
  it('keeps declared slots and drops malformed rows', async () => {
    respond(200, {
      plugins: [{
        id: 'quota', name: 'Quota', version: '0.3.0', enabled: true,
        slots: [
          { id: 'dock', slot: 'composer.dock', title: '额度', layout: { kind: 'readout', route: '/dock' } },
          { id: 'options', slot: 'settings.section', title: '额度选项', layout: { kind: 'settings' } },
          { id: 'broken', slot: 7 },
        ],
      }],
    });

    const result = await fetchPlugins();

    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.plugins[0].slots).toEqual([
      { id: 'dock', slot: 'composer.dock', title: '额度', layout: { kind: 'readout', route: '/dock' } },
      { id: 'options', slot: 'settings.section', title: '额度选项', layout: { kind: 'settings' } },
    ]);
  });
});
