import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchPlugins,
  installPlugin,
  inspectPlugin,
  togglePlugin,
  uninstallPlugin,
  fetchPluginSettings,
  savePluginSettings,
} from '../../services/plugins';
import {
  fetchMarketplace,
  installMarketplacePlugin,
} from '../../services/marketplace';
import { PluginsSettingsPanel } from './PluginsSettingsPanel';

vi.mock('../../services/plugins', () => ({
  fetchPlugins: vi.fn(),
  togglePlugin: vi.fn(),
  inspectPlugin: vi.fn(),
  installPlugin: vi.fn(),
  uninstallPlugin: vi.fn(),
  fetchPluginSettings: vi.fn(),
  savePluginSettings: vi.fn(),
}));

vi.mock('../../services/marketplace', () => ({
  fetchMarketplace: vi.fn(),
  installMarketplacePlugin: vi.fn(),
  marketSummary: (plugin: { summary?: string; description?: string }) => plugin.summary || plugin.description || '',
  marketVersion: (plugin: { versions?: { version: string }[] }) => plugin.versions?.[0]?.version || '',
}));

const PLUGINS = [
  {
    id: 'note_stats', name: 'Note Statistics', version: '1.0.0', enabled: true,
    status: 'running' as const, error: null, publisher: 'Yanxu', permissions: ['notes:read'],
    settingsSchema: {
      properties: {
        greeting: { type: 'string' as const, title: '问候语' },
        limit: { type: 'integer' as const, title: '上限', minimum: 1 },
      },
    },
  },
  { id: 'open_tasks', name: 'Open Tasks', version: '0.2.0', enabled: false, status: 'stopped' as const, error: null, publisher: 'Yanxu', permissions: [] },
];

const INSPECTION = {
  manifest: {
    id: 'demo_plugin',
    name: 'Demo Plugin',
    version: '1.2.3',
    publisher: 'Test Publisher',
    description: '',
    permissions: ['notes:read', 'notes:write'],
  },
  fingerprint: 'sha256:abcdef0123456789',
  publicKey: 'public-key',
  trusted: false,
  archiveSha256: 'archive',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchPlugins).mockResolvedValue({ kind: 'ok', plugins: PLUGINS });
  vi.mocked(togglePlugin).mockResolvedValue({ kind: 'ok', enabled: false });
  vi.mocked(inspectPlugin).mockResolvedValue({ kind: 'ok', inspection: INSPECTION });
  vi.mocked(installPlugin).mockResolvedValue({ kind: 'ok', plugins: [...PLUGINS, {
    id: 'demo_plugin', name: 'Demo Plugin', version: '1.2.3', enabled: true, status: 'running' as const, error: null, publisher: 'Test Publisher', permissions: ['notes:read', 'notes:write'],
  }] });
  vi.mocked(uninstallPlugin).mockResolvedValue({ kind: 'ok', plugins: [PLUGINS[1]] });
  vi.mocked(fetchMarketplace).mockResolvedValue({
    kind: 'ok',
    catalog: {
      revision: 'r1',
      generated_at: '2026-12-14T00:00:00Z',
      plugins: [{
        id: 'market_demo',
        name: 'Market Demo',
        summary: 'From the market',
        publisher: 'Yanxu Story',
        publisher_fingerprint: 'sha256:market',
        versions: [{ version: '1.2.0', permissions: ['log'] }],
        installed: false,
      }],
    },
  });
  vi.mocked(installMarketplacePlugin).mockImplementation(async (_id, version, trust) => (
    trust
      ? { kind: 'ok', installed: { id: 'market_demo', version, fingerprint: 'sha256:market' } }
      : { kind: 'untrusted', publisher: 'Yanxu Story', fingerprint: 'sha256:market' }
  ));
  vi.mocked(fetchPluginSettings).mockResolvedValue({
    kind: 'ok',
    values: { greeting: 'hi', limit: 10 },
    schema: { properties: { greeting: { type: 'string' }, limit: { type: 'integer' } } },
  });
  vi.mocked(savePluginSettings).mockResolvedValue({
    kind: 'ok',
    values: { greeting: 'hello', limit: 20 },
    schema: null,
  });
});

describe('plugins settings panel', () => {
  it('lists what is installed with id, version, publisher and current state', async () => {
    render(<PluginsSettingsPanel />);

    const rows = await screen.findAllByTestId('plugin-row');
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('Note Statistics');
    expect(rows[0].textContent).toContain('note_stats');
    expect(rows[0].textContent).toContain('v1.0.0');
    expect(rows[0].textContent).toContain('Yanxu');
    expect(rows[0].textContent).toContain('已启用');
    expect(rows[1].textContent).toContain('已停用');
  });

  it('switches one plugin and reflects the server-confirmed state', async () => {
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');

    fireEvent.click(screen.getByRole('button', { name: '停用 Note Statistics' }));

    await waitFor(() => expect(togglePlugin).toHaveBeenCalledWith('note_stats', false));
    await waitFor(() => expect(screen.getAllByTestId('plugin-row')[0].textContent).toContain('已停用'));
  });

  it('keeps the old state and explains a refused switch', async () => {
    vi.mocked(togglePlugin).mockResolvedValueOnce({ kind: 'failed', detail: 'http_500' });
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');

    fireEvent.click(screen.getByRole('button', { name: '停用 Note Statistics' }));

    const notice = await screen.findByRole('status');
    expect(notice.textContent).toContain('请刷新列表');
    expect(notice.textContent).not.toContain('http_500');
    expect(screen.getAllByTestId('plugin-row')[0].textContent).toContain('已启用');
  });

  it('shows a real retry when the list could not be read', async () => {
    vi.mocked(fetchPlugins).mockResolvedValueOnce({ kind: 'failed', detail: 'http_503' });
    render(<PluginsSettingsPanel />);

    const error = await screen.findByRole('alert');
    expect(error.textContent).toContain('无法读取插件列表');
    expect(error.textContent).not.toContain('http_503');
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('Note Statistics')).toBeTruthy();
  });

  it('teaches the install step when nothing is installed', async () => {
    vi.mocked(fetchPlugins).mockResolvedValueOnce({ kind: 'ok', plugins: [] });
    render(<PluginsSettingsPanel />);

    const empty = await screen.findByTestId('plugins-empty');
    expect(empty.textContent).toContain('还没有安装插件');
    expect(empty.textContent).toContain('安装插件');
    expect(empty.textContent).toContain('.yxplugin');
  });

  it('inspects a package, shows publisher fingerprint and permissions, then trusts and installs', async () => {
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');
    const file = new File(['zip'], 'demo.yxplugin', { type: 'application/zip' });

    fireEvent.change(screen.getByLabelText('选择插件包'), { target: { files: [file] } });

    const review = await screen.findByTestId('plugin-install-review');
    expect(review.textContent).toContain('Demo Plugin');
    expect(review.textContent).toContain('Test Publisher');
    expect(review.textContent).toContain('新发布者');
    expect(within(review).getByTestId('plugin-fingerprint').textContent).toBe(INSPECTION.fingerprint);
    expect(review.textContent).toContain('读取正文');
    expect(review.textContent).toContain('改写正文');
    expect(inspectPlugin).toHaveBeenCalledWith(file);

    fireEvent.click(within(review).getByRole('button', { name: '信任并安装' }));

    await waitFor(() => expect(installPlugin).toHaveBeenCalledWith(
      file, INSPECTION.fingerprint, true,
    ));
    expect(await screen.findByText('已安装 Demo Plugin。')).toBeTruthy();
    expect(screen.queryByTestId('plugin-install-review')).toBeNull();
  });

  it('lists mounted read-only skills, knowledge, material types and blueprint fields before install', async () => {
    vi.mocked(inspectPlugin).mockResolvedValueOnce({
      kind: 'ok',
      inspection: {
        ...INSPECTION,
        manifest: {
          ...INSPECTION.manifest,
          runtime: 'python',
          mountedSkills: [{ name: 'system-mystery-flow', path: 'skills/system-mystery-flow/SKILL.md', title: '系统流流程' }],
          mountedKnowledge: [{ name: 'trope-dict', path: 'knowledge/tropes.json', title: '套路词典' }],
          materialTypes: [{
            key: 'goldfinger_rules',
            label: '金手指规则',
            base_kind: 'world_rule',
            fields: [{ key: 'cost', label: '代价', type: 'text' }],
          }],
          blueprintFields: [{ key: 'goldfinger_usage', label: '金手指使用' }],
        },
      },
    });
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');
    const file = new File(['zip'], 'demo.yxplugin', { type: 'application/zip' });

    fireEvent.change(screen.getByLabelText('选择插件包'), { target: { files: [file] } });

    const review = await screen.findByTestId('plugin-install-review');
    expect(within(review).getByTestId('plugin-review-skills').textContent).toContain('skills/system-mystery-flow/SKILL.md');
    expect(within(review).getByTestId('plugin-review-knowledge').textContent).toContain('套路词典');
    expect(within(review).getByTestId('plugin-review-material-types').textContent).toContain('金手指规则');
    expect(within(review).getByTestId('plugin-review-material-types').textContent).toContain('世界规则');
    expect(within(review).getByTestId('plugin-review-material-types').textContent).not.toContain('world_rule');
    expect(within(review).getByTestId('plugin-review-blueprint-fields').textContent).toContain('goldfinger_usage');
  });

  it('names the provider-key permission when a package asks to read it', async () => {
    vi.mocked(inspectPlugin).mockResolvedValueOnce({
      kind: 'ok',
      inspection: {
        ...INSPECTION,
        manifest: { ...INSPECTION.manifest, permissions: ['network', 'provider:read'] },
      },
    });
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');
    const file = new File(['zip'], 'demo.yxplugin', { type: 'application/zip' });

    fireEvent.change(screen.getByLabelText('选择插件包'), { target: { files: [file] } });

    const review = await screen.findByTestId('plugin-install-review');
    expect(review.textContent).toContain('联网');
    expect(review.textContent).toContain('读取模型服务密钥');
  });

  it('installs a trusted publisher without asking to pin the key again', async () => {
    vi.mocked(inspectPlugin).mockResolvedValueOnce({
      kind: 'ok', inspection: { ...INSPECTION, trusted: true },
    });
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');
    const file = new File(['zip'], 'demo.yxplugin', { type: 'application/zip' });

    fireEvent.change(screen.getByLabelText('选择插件包'), { target: { files: [file] } });
    const review = await screen.findByTestId('plugin-install-review');
    expect(review.textContent).toContain('发布者已信任');
    fireEvent.click(within(review).getByRole('button', { name: '安装' }));

    await waitFor(() => expect(installPlugin).toHaveBeenCalledWith(file, INSPECTION.fingerprint, false));
  });

  it('refuses an untrusted package until the author confirms the fingerprint', async () => {
    vi.mocked(inspectPlugin).mockResolvedValueOnce({ kind: 'failed', detail: '签名校验失败：包内容或清单被改过' });
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');

    fireEvent.change(screen.getByLabelText('选择插件包'), {
      target: { files: [new File(['zip'], 'bad.yxplugin', { type: 'application/zip' })] },
    });

    expect(await screen.findByText('签名校验失败：包内容或清单被改过')).toBeTruthy();
    expect(screen.queryByTestId('plugin-install-review')).toBeNull();
  });

  it('asks before uninstalling and removes the plugin on confirmation', async () => {
    render(<PluginsSettingsPanel />);
    const rows = await screen.findAllByTestId('plugin-row');

    fireEvent.click(within(rows[0]).getByRole('button', { name: '卸载 Note Statistics' }));
    expect(uninstallPlugin).not.toHaveBeenCalled();
    expect(within(rows[0]).getByText(/卸载会删除插件包/)).toBeTruthy();

    fireEvent.click(within(rows[0]).getByRole('button', { name: '确认卸载' }));

    await waitFor(() => expect(uninstallPlugin).toHaveBeenCalledWith('note_stats'));
    expect(await screen.findByText('已卸载 Note Statistics。')).toBeTruthy();
    expect(screen.getAllByTestId('plugin-row')).toHaveLength(1);
  });

  it('edits a plugin settings document through the schema-driven form', async () => {
    render(<PluginsSettingsPanel />);
    const row = (await screen.findAllByTestId('plugin-row'))[0];

    fireEvent.click(within(row).getByRole('button', { name: 'Note Statistics 设置' }));

    const form = await screen.findByTestId('plugin-settings-form');
    expect(fetchPluginSettings).toHaveBeenCalledWith('note_stats');
    const greeting = await within(form).findByLabelText('问候语');
    expect((greeting as HTMLInputElement).value).toBe('hi');

    fireEvent.change(greeting, { target: { value: 'hello' } });
    fireEvent.change(within(form).getByLabelText('上限'), { target: { value: '20' } });
    fireEvent.click(within(form).getByRole('button', { name: '保存' }));

    await waitFor(() => expect(savePluginSettings).toHaveBeenCalledWith(
      'note_stats', { greeting: 'hello', limit: 20 },
    ));
    expect(await within(form).findByText('已保存')).toBeTruthy();
  });

  it('keeps settings on the plugin page instead of duplicating the row entry', async () => {
    vi.mocked(fetchPlugins).mockResolvedValueOnce({
      kind: 'ok',
      plugins: [{
        ...PLUGINS[0],
        pages: [{
          id: 'overview', title: '概览', nav: 'settings',
          layout: { kind: 'iframe', entry: 'pages/overview/index.html' },
        }],
      }],
    });
    render(<PluginsSettingsPanel />);
    const row = (await screen.findAllByTestId('plugin-row'))[0];
    expect(within(row).queryByRole('button', { name: 'Note Statistics 设置' })).toBeNull();
  });


  it('browses the signed market and installs after confirming the publisher', async () => {
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');

    fireEvent.click(screen.getByRole('button', { name: '发现插件' }));
    expect(await screen.findByText('Market Demo')).toBeTruthy();
    expect(fetchMarketplace).toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '安装' }));
    await waitFor(() => expect(installMarketplacePlugin).toHaveBeenCalledWith(
      'market_demo', '1.2.0', false,
    ));
    expect(await screen.findByText('首次安装 Market Demo 需要信任发布者')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '信任并安装' }));
    await waitFor(() => expect(installMarketplacePlugin).toHaveBeenLastCalledWith(
      'market_demo', '1.2.0', true,
    ));
    await waitFor(() => expect(installMarketplacePlugin).toHaveBeenCalledTimes(2));
    expect(await screen.findByText(/已安装 Market Demo/)).toBeTruthy();
  });

  it('explains that an unconfigured local market is replaced by manual .yxplugin install', async () => {
    vi.mocked(fetchMarketplace).mockResolvedValue({
      kind: 'failed',
      detail: '插件市场未配置；本地版可手动安装 .yxplugin 插件包。',
    });
    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');

    fireEvent.click(screen.getByRole('button', { name: '发现插件' }));

    expect(await screen.findByText(/手动安装 \.yxplugin/)).toBeTruthy();
    expect(screen.queryByText('登录账号后可见')).toBeNull();
  });

  it('shows upfront banner, unlocks declarative install/enable, and blocks python plugins when sandbox is unavailable', async () => {
    vi.mocked(fetchPlugins).mockResolvedValueOnce({
      kind: 'ok',
      plugins: [
        { ...PLUGINS[0], id: 'py_plugin', name: 'Py Plugin', enabled: false, runtime: 'python' },
        { ...PLUGINS[1], id: 'decl_plugin', name: 'Decl Plugin', enabled: false, runtime: 'declarative' },
      ],
      sandboxAvailable: false,
      sandboxUnavailableReason: 'Windows 的 AppContainer 隔离尚未实现；Python 插件暂不可用',
    });
    render(<PluginsSettingsPanel />);
    const banner = await screen.findByTestId('plugin-sandbox-unavailable-banner');
    expect(banner.textContent).toContain('无法安全运行 Python 插件');
    expect(screen.getByText(/Windows 的 AppContainer/).closest('details')?.open).toBe(false);
    // File picker button stays enabled so authors can inspect declarative .yxplugin packages.
    expect((screen.getByRole('button', { name: '安装插件' }) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByRole('button', { name: '启用 Py Plugin' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '启用 Decl Plugin' }) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByRole('button', { name: '卸载 Py Plugin' }) as HTMLButtonElement).disabled).toBe(false);

    // Declarative package can be inspected and confirmed for install.
    vi.mocked(inspectPlugin).mockResolvedValueOnce({
      kind: 'ok',
      inspection: {
        ...INSPECTION,
        trusted: true,
        manifest: {
          ...INSPECTION.manifest,
          id: 'decl_new',
          name: 'Decl New',
          runtime: 'declarative',
          permissions: [],
        },
      },
    });
    fireEvent.change(screen.getByLabelText('选择插件包'), {
      target: { files: [new File(['zip'], 'decl.yxplugin', { type: 'application/zip' })] },
    });
    const declReview = await screen.findByTestId('plugin-install-review');
    expect(declReview.textContent).toContain('此插件无需运行 Python 代码，安装后即可使用');
    expect(within(declReview).queryByTestId('plugin-python-sandbox-block')).toBeNull();
    expect((within(declReview).getByRole('button', { name: '安装' }) as HTMLButtonElement).disabled).toBe(false);

    // Python package can be inspected but confirm-install is blocked with clear reason.
    vi.mocked(inspectPlugin).mockResolvedValueOnce({
      kind: 'ok',
      inspection: {
        ...INSPECTION,
        trusted: true,
        manifest: {
          ...INSPECTION.manifest,
          id: 'py_new',
          name: 'Py New',
          runtime: 'python',
          permissions: [],
        },
      },
    });
    fireEvent.change(screen.getByLabelText('选择插件包'), {
      target: { files: [new File(['zip'], 'py.yxplugin', { type: 'application/zip' })] },
    });
    const pyReview = await screen.findByTestId('plugin-install-review');
    expect(within(pyReview).getByTestId('plugin-python-sandbox-block').textContent).toContain('系统的安全隔离功能');
    expect((within(pyReview).getByRole('button', { name: '安装' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('ignores out-of-order inspect responses when a newer file is selected', async () => {
    let resolveFirst!: (value: Awaited<ReturnType<typeof inspectPlugin>>) => void;
    let resolveSecond!: (value: Awaited<ReturnType<typeof inspectPlugin>>) => void;
    vi.mocked(inspectPlugin)
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecond = resolve; }));

    render(<PluginsSettingsPanel />);
    await screen.findByText('Note Statistics');

    fireEvent.change(screen.getByLabelText('选择插件包'), {
      target: { files: [new File(['zip1'], 'first.yxplugin', { type: 'application/zip' })] },
    });
    expect(await screen.findByTestId('plugin-inspecting')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('选择插件包'), {
      target: { files: [new File(['zip2'], 'second.yxplugin', { type: 'application/zip' })] },
    });
    resolveSecond({
      kind: 'ok',
      inspection: {
        ...INSPECTION,
        manifest: { ...INSPECTION.manifest, id: 'second', name: 'Second Plugin', runtime: 'declarative' },
      },
    });
    expect((await screen.findByTestId('plugin-install-review')).textContent).toContain('Second Plugin');

    resolveFirst({
      kind: 'ok',
      inspection: {
        ...INSPECTION,
        manifest: { ...INSPECTION.manifest, id: 'first', name: 'First Plugin', runtime: 'declarative' },
      },
    });
    await waitFor(() => {
      expect(screen.getByTestId('plugin-install-review').textContent).toContain('Second Plugin');
      expect(screen.getByTestId('plugin-install-review').textContent).not.toContain('First Plugin');
    });
  });
});
