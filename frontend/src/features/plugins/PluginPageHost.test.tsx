import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchPlugins } from '../../services/plugins';
import { PluginPageHost, pluginBridgeResponse } from './PluginPageHost';

vi.mock('../../services/plugins', () => ({
  fetchPlugins: vi.fn(),
}));

const PAGE = {
  id: 'report',
  title: '审稿报告',
  nav: 'workspace',
  layout: { kind: 'list' },
};

const PLUGIN = {
  id: 'demo',
  name: 'Demo Plugin',
  version: '1.0.0',
  enabled: true,
  pages: [PAGE],
};

beforeEach(() => {
  vi.mocked(fetchPlugins).mockResolvedValue({ kind: 'ok', plugins: [PLUGIN] });
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
    items: [{ title: '第一章', subtitle: '开头', meta: '第 3 行' }],
  }), { status: 200, headers: { 'content-type': 'application/json' } })));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('plugin page host', () => {
  it('renders a declared list page with data from the plugin route', async () => {
    render(<PluginPageHost section="plugin:demo:report" projectId="default" />);

    expect(await screen.findByRole('heading', { name: '审稿报告' })).toBeTruthy();
    expect(screen.getByText('第一章')).toBeTruthy();
    expect(screen.getByText('开头')).toBeTruthy();
    expect(screen.getByText('第 3 行')).toBeTruthy();
    expect(fetch).toHaveBeenCalledWith(
      '/api/plugins/demo/page/report?project_id=default',
      expect.objectContaining({ credentials: 'same-origin' }),
    );
  });

  it('explains a page that disappeared after the plugin was disabled', async () => {
    vi.mocked(fetchPlugins).mockResolvedValueOnce({
      kind: 'ok', plugins: [{ ...PLUGIN, pages: [] }],
    });

    render(<PluginPageHost section="plugin:demo:report" projectId="default" />);

    expect(await screen.findByText('这个插件页面已不存在。')).toBeTruthy();
  });

  it('does not execute or trust arbitrary HTML from the data payload', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      items: [{ title: '<img src=x onerror=alert(1)>', subtitle: '<script>alert(1)</script>' }],
    }), { status: 200, headers: { 'content-type': 'application/json' } })));

    render(<PluginPageHost section="plugin:demo:report" projectId="default" />);

    expect(await screen.findByText('<img src=x onerror=alert(1)>')).toBeTruthy();
    expect(document.querySelector('img')).toBeNull();
    expect(document.querySelector('script')).toBeNull();
  });
});


describe('sandboxed iframe pages', () => {
  it('renders the plugin document without allow-same-origin', async () => {
    vi.mocked(fetchPlugins).mockResolvedValueOnce({
      kind: 'ok',
      plugins: [{
        ...PLUGIN,
        pages: [{
          id: 'overview', title: '插件概览', nav: 'workspace',
          layout: { kind: 'iframe', entry: 'pages/overview/index.html' },
        }],
      }],
    });

    render(<PluginPageHost section="plugin:demo:overview" projectId="default" />);

    const frame = await screen.findByTitle('Demo Plugin · 插件概览');
    expect(frame.tagName).toBe('IFRAME');
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts');
    expect(frame.getAttribute('src')).toBe(
      '/api/plugins/demo/pages/overview/index.html?project_id=default',
    );
    // The plugin document owns its own header: a host-rendered title +
    // publisher line above the frame duplicates it (Settings → 额度 showed the
    // same heading twice before the frame content).
    expect(screen.queryByRole('heading', { name: '插件概览' })).toBeNull();
    expect(screen.queryByText('Demo Plugin')).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  });

  it('only answers whitelisted bridge actions', () => {
    expect(pluginBridgeResponse('get_theme', 'default')).toMatchObject({
      ok: true,
      result: { theme: expect.any(String) },
    });
    expect(pluginBridgeResponse('get_context', 'alpha')).toEqual({
      ok: true,
      result: { projectId: 'alpha', theme: expect.any(String) },
    });
    expect(pluginBridgeResponse('delete_everything', 'default')).toEqual({
      ok: false,
      error: 'unsupported_action',
    });
  });
});
