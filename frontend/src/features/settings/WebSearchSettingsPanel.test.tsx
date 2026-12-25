import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchWebSearchSettings } from '../../services/webSearchSettings';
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
  it('associates the SearXNG URL help text with its field', async () => {
    render(<WebSearchSettingsPanel />);

    const field = await screen.findByLabelText('SearXNG 地址') as HTMLInputElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    const descriptionId = field.getAttribute('aria-describedby');

    expect(descriptionId).toBeTruthy();
    expect(document.getElementById(descriptionId ?? '')?.textContent).toContain('远程实例需使用 HTTPS');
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
      .toContain('已加密保存在本机，不会回显');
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
    expect(strip.textContent).toContain('环境变量');
    expect(strip.textContent).toContain('当前实际命中');
  });

  it('reports dirty state and clears drafts on discardToken increment', async () => {
    const onDirtyChange = vi.fn();
    const { rerender } = render(<WebSearchSettingsPanel onDirtyChange={onDirtyChange} discardToken={0} />);

    const field = await screen.findByLabelText('SearXNG 地址') as HTMLInputElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    const { fireEvent } = await import('@testing-library/react');
    fireEvent.change(field, { target: { value: 'https://dirty.example.com' } });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));

    rerender(<WebSearchSettingsPanel onDirtyChange={onDirtyChange} discardToken={1} />);
    await waitFor(() => expect(field.value).toBe('https://search.example.com'));
    expect(onDirtyChange).toHaveBeenLastCalledWith(false);
  });
});
