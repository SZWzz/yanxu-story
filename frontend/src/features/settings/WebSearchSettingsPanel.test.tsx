import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchWebSearchSettings, saveWebSearchSettings } from '../../services/webSearchSettings';
import { WebSearchSettingsPanel } from './WebSearchSettingsPanel';

vi.mock('../../services/webSearchSettings', () => ({
  fetchWebSearchSettings: vi.fn(),
  saveWebSearchSettings: vi.fn(),
}));

const settings = {
  provider: 'searxng' as const,
  searxngBaseUrl: 'https://search.example.com',
  providerFromEnvironment: false,
  searxngUrlFromEnvironment: false,
  apiKeys: {
    tavily: { saved: true, environment: false },
    exa: { saved: false, environment: false },
    brave: { saved: false, environment: false },
  },
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchWebSearchSettings).mockResolvedValue({ kind: 'ok', settings });
});

describe('WebSearchSettingsPanel HeroUI fields', () => {
  it('blocks edits when the initial read fails and retries the read without a write', async () => {
    vi.mocked(fetchWebSearchSettings).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    render(<WebSearchSettingsPanel />);
    await screen.findByRole('alert');
    const save = screen.getByRole('button', { name: '保存网页搜索设置' });
    expect((save as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '重新读取网页搜索设置' }));
    expect(await screen.findByDisplayValue(settings.searxngBaseUrl)).toBeTruthy();
    expect(saveWebSearchSettings).not.toHaveBeenCalled();
    expect((save as HTMLButtonElement).disabled).toBe(false);
  });

  it('never resends a key when a reply is lost and only submits the changed fields', async () => {
    const active = { ...settings, provider: 'tavily' as const };
    vi.mocked(fetchWebSearchSettings).mockResolvedValue({ kind: 'ok', settings: active });
    vi.mocked(saveWebSearchSettings).mockResolvedValueOnce({ kind: 'unknown' });
    render(<WebSearchSettingsPanel />);
    const key = await screen.findByLabelText('Tavily API 密钥') as HTMLInputElement;
    fireEvent.change(key, { target: { value: 'synthetic-key' } });
    const save = screen.getByRole('button', { name: '保存网页搜索设置' });
    fireEvent.click(save);
    await screen.findByRole('alert');
    expect(saveWebSearchSettings).toHaveBeenCalledWith({ apiKeyProvider: 'tavily', apiKey: 'synthetic-key' });
    expect((save as HTMLButtonElement).disabled).toBe(true);
    expect(key.value).toBe('');
    fireEvent.click(screen.getByRole('button', { name: '重新读取网页搜索设置' }));
    await waitFor(() => expect(fetchWebSearchSettings).toHaveBeenCalledTimes(2));
    expect(saveWebSearchSettings).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/无法核对密钥内容/)).toBeTruthy();
  });

  it('clears only the chosen local key and keeps unrelated fields untouched', async () => {
    const active = { ...settings, provider: 'tavily' as const };
    vi.mocked(fetchWebSearchSettings).mockResolvedValueOnce({ kind: 'ok', settings: active });
    vi.mocked(saveWebSearchSettings).mockResolvedValueOnce({
      kind: 'ok', settings: { ...active, apiKeys: { ...active.apiKeys, tavily: { saved: false, environment: false } } },
    });
    render(<WebSearchSettingsPanel />);
    fireEvent.click(await screen.findByRole('button', { name: '清除本机密钥' }));
    await screen.findByText('已清除本机保存的密钥。');
    expect(saveWebSearchSettings).toHaveBeenCalledWith({ apiKeyProvider: 'tavily', clearApiKey: true });
  });

  it('does not label the local automatic fallback as current when the system selects the provider', async () => {
    vi.mocked(fetchWebSearchSettings).mockResolvedValueOnce({
      kind: 'ok', settings: { ...settings, provider: 'auto', providerFromEnvironment: true },
    });
    render(<WebSearchSettingsPanel />);
    await screen.findByText(/系统已指定搜索服务/);
    expect(screen.queryByText('当前使用')).toBeNull();
  });

  it('asks before dropping an unsaved secret on a provider switch and never sends it to a different service', async () => {
    vi.mocked(fetchWebSearchSettings).mockResolvedValueOnce({ kind: 'ok', settings: { ...settings, provider: 'tavily' } });
    render(<WebSearchSettingsPanel />);
    const key = await screen.findByLabelText('Tavily API 密钥') as HTMLInputElement;
    fireEvent.change(key, { target: { value: 'synthetic-key' } });
    const dropdown = document.querySelector('select') as HTMLSelectElement;
    fireEvent.change(dropdown, { target: { value: 'exa' } });
    expect(screen.getByText(/切换搜索服务会清空/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '继续填写' }));
    expect(key.value).toBe('synthetic-key');
    fireEvent.change(dropdown, { target: { value: 'exa' } });
    fireEvent.click(screen.getByRole('button', { name: '放弃输入并切换' }));
    expect((screen.getByLabelText('Exa API 密钥') as HTMLInputElement).value).toBe('');
    expect(saveWebSearchSettings).not.toHaveBeenCalled();
  });

  it('associates the SearXNG URL help text with its field', async () => {
    render(<WebSearchSettingsPanel />);

    const field = await screen.findByLabelText('SearXNG 地址') as HTMLInputElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    const descriptionId = field.getAttribute('aria-describedby');

    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId ?? '')?.textContent).toContain('远程服务需使用 HTTPS');
  });

  it('keeps saved API keys write-only and associates their status text', async () => {
    vi.mocked(fetchWebSearchSettings).mockResolvedValue({
      kind: 'ok',
      settings: { ...settings, provider: 'tavily' },
    });
    render(<WebSearchSettingsPanel />);

    const field = await screen.findByLabelText('Tavily API 密钥') as HTMLInputElement;
    expect(field.type).toBe('password');
    expect(field.value).toBe('');
    const descriptionId = field.getAttribute('aria-describedby');
    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId ?? '')?.textContent)
      .toContain('密钥已加密保存在本机，不再显示');
  });

  it('shows priority status strip when auto-select is active and highlights the active hit', async () => {
    vi.mocked(fetchWebSearchSettings).mockResolvedValue({
      kind: 'ok',
      settings: {
        ...settings,
        provider: 'auto',
        apiKeys: {
          tavily: { saved: false, environment: false },
          exa: { saved: true, environment: false },
          brave: { saved: false, environment: true },
        },
      },
    });
    render(<WebSearchSettingsPanel />);

    const strip = await screen.findByTestId('web-search-auto-status');
    expect(strip.textContent).toContain('Tavily');
    expect(strip.textContent).toContain('Exa');
    expect(strip.textContent).toContain('Brave');
    expect(strip.textContent).toContain('SearXNG');
    expect(strip.textContent).toContain('DuckDuckGo');
    expect(strip.textContent).toContain('本机已存');
    expect(strip.textContent).toContain('系统设置');
    expect(strip.textContent).toContain('当前使用');
  });

  it('reports dirty state and clears drafts on discardToken increment', async () => {
    const onDirtyChange = vi.fn();
    const { rerender } = render(<WebSearchSettingsPanel onDirtyChange={onDirtyChange} discardToken={0} />);

    const field = await screen.findByLabelText('SearXNG 地址') as HTMLInputElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    fireEvent.change(field, { target: { value: 'https://dirty.example.com' } });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));

    rerender(<WebSearchSettingsPanel onDirtyChange={onDirtyChange} discardToken={1} />);
    await waitFor(() => expect(field.value).toBe('https://search.example.com'));
    expect(onDirtyChange).toHaveBeenLastCalledWith(false);
  });
});
