import { afterEach, describe, expect, it, vi } from 'vitest';

import { fetchPlugins, fetchPluginSettings, inspectPlugin, installPlugin, savePluginSettings, togglePlugin, uninstallPlugin } from './plugins';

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
  it('requires the correct switch and complete uninstall result', async () => {
    for (const body of [{ plugin: 'other', enabled: true }, { plugin: 'demo', enabled: false }]) {
      respond(200, { success: true, ...body });
      expect((await togglePlugin('demo', true)).kind).toBe('failed');
    }
    for (const body of [{ success: true, plugin: 'other', plugins: [] }, { plugin: 'demo', plugins: [] },
      { plugin: 'demo', success: true, plugins: [{ id: 'demo', name: 'demo', version: '1', enabled: false }] }]) {
      respond(200, body);
      expect((await uninstallPlugin('demo')).kind).toBe('failed');
    }
  });

  it('never treats a list or an incomplete write reply as a confirmed settings document', async () => {
    respond(200, { values: [] });
    expect((await fetchPluginSettings('demo')).kind).toBe('failed');
    for (const [status, values] of [[503, {}], [200, []], [200, { title: 'old' }], [200, {}]] as const) {
      respond(status, { values });
      expect((await savePluginSettings('demo', { title: 'new' })).kind).toBe('unknown');
    }
  });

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


it('requires an unambiguous installation receipt matching the signed file', async () => {
  const file = new File(['zip'], 'demo.yxplugin');
  const row = { id: 'demo', name: 'Demo', enabled: true, version: '1.0', fingerprint: 'sha256:a' };
  for (const body of [
    { plugins: [row] },
    { installed: { ...row, fingerprint: 'sha256:b' }, plugins: [row] },
    { installed: row, plugins: [{ ...row, version: '1.1' }] },
  ]) {
    respond(200, body);
    expect((await installPlugin(file, 'sha256:a', true, 'f'.repeat(64))).kind).toBe('unknown');
  }
  respond(503, {});
  expect((await installPlugin(file, 'sha256:a', true, 'f'.repeat(64))).kind).toBe('unknown');
  respond(200, { installed: row, plugins: [row] });
  expect((await installPlugin(file, 'sha256:a', true, 'f'.repeat(64))).kind).toBe('ok');
  const body = vi.mocked(fetch).mock.calls.at(-1)?.[1]?.body as FormData;
  expect(body.get('archive_sha256')).toBe('f'.repeat(64));
});

it('requires the package digest, runtime and permissions before asking the author to trust a file', async () => {
  const file = new File(['zip'], 'demo.yxplugin');
  const manifest = { id: 'demo', version: '1.2.0', name: 'Demo', permissions: ['notes:read'], runtime: 'python' };
  const report = { manifest, fingerprint: 'sha256:demo', archive_sha256: 'a'.repeat(64), trusted: false };
  for (const body of [
    { ...report, archive_sha256: null },
    { ...report, manifest: { ...manifest, runtime: 'unsupported' } },
    { ...report, manifest: { ...manifest, permissions: null } },
  ]) {
    respond(200, body);
    expect((await inspectPlugin(file)).kind).toBe('failed');
  }
  respond(200, report);
  expect((await inspectPlugin(file)).kind).toBe('ok');
});
