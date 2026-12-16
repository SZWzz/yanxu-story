import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchPlugins } from '../../services/plugins';
import { PluginSlotHost, fetchPluginSlots } from './PluginSlotHost';

vi.mock('../../services/plugins', () => ({
  fetchPlugins: vi.fn(),
}));

const PLUGIN = {
  id: 'quota',
  name: 'Command Code Quota',
  version: '0.3.0',
  enabled: true,
  pages: [
    { id: 'overview', title: '额度', nav: 'settings', layout: { kind: 'iframe', entry: 'pages/overview/index.html' } },
  ],
  slots: [
    { id: 'dock', slot: 'composer.dock', title: '额度', layout: { kind: 'readout', route: '/dock' } },
    { id: 'options', slot: 'settings.section', title: '额度选项', layout: { kind: 'settings' } },
  ],
};

beforeEach(() => {
  vi.mocked(fetchPlugins).mockResolvedValue({ kind: 'ok', plugins: [PLUGIN] });
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
    text: '5h 4% · 周 40% · 月 70%', tone: 'ok', icon: 'bolt',
    parts: [
      { label: '5h', percent: 4, tone: 'ok' },
      { label: '周', percent: 40, tone: 'ok' },
      { label: '月', percent: 70, tone: 'warn' },
    ],
  }), { status: 200, headers: { 'content-type': 'application/json' } })));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe('plugin slot host', () => {
  it('renders a clickable dock readout with a hollow bolt and percentage text', async () => {
    render(<PluginSlotHost slot="composer.dock" projectId="alpha" />);

    const button = await screen.findByRole('button', { name: /Command Code Quota · 额度/ });
    expect(button.textContent).toContain('5h');
    expect(button.textContent).toContain('4%');
    expect(button.textContent).toContain('周');
    expect(button.textContent).toContain('40%');
    expect(button.textContent).toContain('月');
    expect(button.textContent).toContain('70%');
    expect(button.querySelector('svg')?.getAttribute('fill')).toBe('none');
    expect(button.getAttribute('aria-expanded')).toBe('false');
    expect(fetch).toHaveBeenCalledWith(
      expect.stringMatching(/^\/api\/plugins\/quota\/dock\?project_id=alpha(&_=.*)?$/),
      expect.objectContaining({ credentials: 'same-origin' }),
    );
  });

  it('opens the plugin page in a popup from the dock readout', async () => {
    render(<PluginSlotHost slot="composer.dock" projectId="alpha" />);

    fireEvent.click(await screen.findByRole('button', { name: /Command Code Quota · 额度/ }));
    const dialog = await screen.findByRole('dialog', { name: 'Command Code Quota · 额度' });
    const frame = await within(dialog).findByTitle('Command Code Quota · 额度');
    expect(frame.getAttribute('src')).toBe('/api/plugins/quota/pages/overview/index.html?project_id=alpha');

    fireEvent.click(screen.getByRole('button', { name: '关闭弹窗' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('hides the readout when the plugin disables it', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      enabled: false, text: '', tone: 'ok',
    }), { status: 200, headers: { 'content-type': 'application/json' } })));

    const { container } = render(<PluginSlotHost slot="composer.dock" projectId="alpha" />);

    await waitFor(() => expect(container.querySelector('[data-plugin-slot-item]')).toBeNull());
  });

  it('renders nothing when no plugin contributes to the slot', async () => {
    vi.mocked(fetchPlugins).mockResolvedValueOnce({ kind: 'ok', plugins: [{ ...PLUGIN, slots: [] }] });

    const { container } = render(<PluginSlotHost slot="composer.dock" projectId="alpha" />);

    await waitFor(() => expect(container.querySelector('[data-plugin-slot]')).toBeNull());
    expect(fetch).not.toHaveBeenCalled();
  });

  it('ignores disabled plugins and never exposes their route', async () => {
    vi.mocked(fetchPlugins).mockResolvedValueOnce({
      kind: 'ok',
      plugins: [{ ...PLUGIN, enabled: false }],
    });

    expect(await fetchPluginSlots('composer.dock')).toEqual([]);
  });

  it('does not interpret readout text as HTML', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      text: '<img src=x onerror=alert(1)>',
    }), { status: 200, headers: { 'content-type': 'application/json' } })));

    render(<PluginSlotHost slot="composer.dock" projectId="alpha" />);

    expect(await screen.findByText('<img src=x onerror=alert(1)>')).toBeTruthy();
    expect(document.querySelector('img')).toBeNull();
  });

  it('marks a failed readout as unavailable instead of hiding the plugin', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 500 })));

    render(<PluginSlotHost slot="composer.dock" projectId="alpha" />);

    expect(await screen.findByText('额度：暂时不可用')).toBeTruthy();
  });

  it('hands a settings slot to the host form renderer', async () => {
    render(
      <PluginSlotHost
        slot="settings.section"
        projectId="alpha"
        renderSettings={({ plugin, slot }) => <p>{plugin.name} · {slot.title}</p>}
      />,
    );

    expect(await screen.findByText('Command Code Quota · 额度选项')).toBeTruthy();
    expect(fetch).not.toHaveBeenCalled();
  });
});
