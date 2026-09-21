import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchModelSettings, saveModelSettings, testConnection, type ModelSettings } from '../../services/settings';
import { useSettingsStore } from '../../state/settings';
import { useThemeStore } from '../../state/theme';
import { SettingsPanel } from './SettingsPanel';

vi.mock('../../services/settings', () => ({
  fetchModelSettings: vi.fn(),
  saveModelSettings: vi.fn(),
  testConnection: vi.fn(),
}));

const settings: ModelSettings = {
  provider: 'openai',
  baseUrl: 'https://api.example/v1',
  model: 'gpt-x',
  timeoutSeconds: 30,
  contextWindow: null,
  contextWindowSource: '',
  reasoningEffort: 'none',
  effectiveReasoningEffort: 'none',
  reasoningEffortFallback: null,
  reasoningEffortOptions: [{ value: 'none', label: 'none' }, { value: 'low', label: 'Low' }],
  hasApiKey: false,
  secretStorage: 'none',
  status: 'offline',
  scope: 'global',
};

beforeEach(() => {
  useSettingsStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchModelSettings).mockResolvedValue({ kind: 'ok', settings });
});

describe('settings panel', () => {
  it('never puts a key in the field it loads', async () => {
    vi.mocked(fetchModelSettings).mockResolvedValueOnce({
      kind: 'ok',
      settings: { ...settings, hasApiKey: true, secretStorage: 'keyring' },
    });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByTestId('settings-panel')).toBeTruthy());

    const field = screen.getByLabelText(/API Key/) as HTMLInputElement;
    expect(field.type).toBe('password');
    expect(field.value).toBe('');
    // 状态只说"配过了"，不说内容。
    expect(field.labels?.[0]?.textContent ?? '').toContain('已配置');
    expect(screen.getByRole('button', { name: '清除已存的密钥' })).toBeTruthy();
  });

  it('saves only what the author changed, and forgets the typed key afterwards', async () => {
    vi.mocked(saveModelSettings).mockResolvedValue({ kind: 'ok', settings: { ...settings, model: 'gpt-y' } });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByLabelText('model')).toBeTruthy());

    fireEvent.change(screen.getByLabelText('model'), { target: { value: 'gpt-y' } });
    fireEvent.change(screen.getByLabelText(/API Key/), { target: { value: 'sk-private' } });
    fireEvent.click(screen.getByRole('button', { name: '保存' }));

    await waitFor(() => expect(saveModelSettings).toHaveBeenCalled());
    expect(saveModelSettings).toHaveBeenCalledWith('alpha', { model: 'gpt-y', apiKey: 'sk-private' });
    await waitFor(() => expect((screen.getByLabelText(/API Key/) as HTMLInputElement).value).toBe(''));
    expect(screen.getByTestId('settings-panel').textContent).not.toContain('sk-private');
  });

  it('reports an unreachable provider with the server’s own code', async () => {
    vi.mocked(testConnection).mockResolvedValueOnce({
      kind: 'unreachable',
      code: 'provider_unavailable',
      message: 'provider connection failed',
    });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByLabelText('provider')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('连不上'));
    expect(screen.getByTestId('connection-verdict').textContent).toContain('provider_unavailable');
  });

  it('names a simulated answer as simulated, and a real one as the provider it is', async () => {
    vi.mocked(testConnection).mockResolvedValueOnce({ kind: 'simulated' });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByLabelText('provider')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('模拟'));
    expect(screen.getByTestId('connection-verdict').textContent).not.toContain('连接成功');

    vi.mocked(testConnection).mockResolvedValueOnce({ kind: 'connected', provider: 'fake', model: 'fake-1' });
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('fake/fake-1'));
  });

  it('the theme switch is what actually selects the second token set', async () => {
    // 深色令牌一直在 globals.css 里，此前没有任何东西挂上 .dark。
    document.documentElement.classList.remove('dark');
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByLabelText('provider')).toBeTruthy());

    fireEvent.click(screen.getByRole('tab', { name: '深色' }));
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(useThemeStore.getState().theme).toBe('dark');

    fireEvent.click(screen.getByRole('tab', { name: '浅色' }));
    expect(document.documentElement.classList.contains('dark')).toBe(false);
    document.documentElement.classList.remove('dark');
  });
});

