import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  clearProviderPoolKey,
  fetchProvidersPool,
  testProviderPoolEntry,
  updateProviderPoolEntry,
  type ProviderPoolItem,
} from '../../services/simulations';
import { useSettingsStore } from '../../state/settings';
import { SharedProviderPool } from './SharedProviderPool';

vi.mock('../../services/simulations', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/simulations')>();
  return {
    ...actual,
    fetchProvidersPool: vi.fn(),
    updateProviderPoolEntry: vi.fn(),
    clearProviderPoolKey: vi.fn(),
    testProviderPoolEntry: vi.fn(),
    fetchProviderPoolModels: vi.fn(),
  };
});

const providers: ProviderPoolItem[] = [
  {
    id: 'local-openai',
    label: '本地模型',
    base_url: 'http://127.0.0.1:11434/v1',
    default_model: 'qwen2.5:14b',
    configured: true,
    has_api_key: false,
    disabled: false,
    timeout_seconds: 30,
    is_global_default: false,
    is_project_default: false,
  },
  {
    id: 'deepseek',
    label: 'DeepSeek',
    base_url: 'https://api.deepseek.com/v1',
    default_model: 'deepseek-chat',
    configured: true,
    has_api_key: true,
    disabled: false,
    timeout_seconds: 45,
    is_global_default: false,
    is_project_default: false,
  },
];

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchProvidersPool).mockResolvedValue({
    kind: 'ok',
    value: { project_id: 'alpha', default_provider: 'offline', default_model: '', providers },
  });
  vi.mocked(updateProviderPoolEntry).mockResolvedValue({
    kind: 'ok',
    value: { project_id: 'alpha', default_provider: 'offline', default_model: '', providers },
  });
  vi.mocked(clearProviderPoolKey).mockResolvedValue({
    kind: 'ok',
    value: { project_id: 'alpha', default_provider: 'offline', default_model: '', cleared: true, providers },
  });
  vi.mocked(testProviderPoolEntry).mockResolvedValue({
    kind: 'ok',
    value: { status: 'succeeded', provider: 'deepseek', model: 'deepseek-chat' },
  });
});

describe('SharedProviderPool', () => {
  it('explains a failed connection before offering the original diagnostic', async () => {
    vi.mocked(testProviderPoolEntry).mockResolvedValueOnce({
      kind: 'ok', value: { status: 'failed', code: 'provider_unavailable', message: 'provider connection failed' },
    });
    render(<SharedProviderPool projectId="alpha" providers={providers} />);
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    const verdict = await screen.findByTestId('connection-verdict');
    await waitFor(() => expect(verdict.textContent).toContain('请检查'));
    expect(screen.getByText(/provider_unavailable/).closest('details')?.open).toBe(false);
  });

  it('refreshes untouched fields without replacing drafts or carrying a key to another provider', () => {
    const { rerender } = render(<SharedProviderPool projectId="alpha" providers={providers} />);
    const model = screen.getByLabelText('服务默认模型') as HTMLInputElement;
    const key = screen.getByLabelText('模型服务 API 密钥') as HTMLInputElement;
    fireEvent.change(model, { target: { value: 'my-model' } });
    fireEvent.change(key, { target: { value: 'draft-key' } });
    const updated = [{ ...providers[0], base_url: 'http://localhost/v1' }, providers[1]];
    rerender(<SharedProviderPool projectId="alpha" providers={updated} />);
    expect((screen.getByLabelText('模型服务地址（Base URL）') as HTMLInputElement).value).toBe('http://localhost/v1');
    expect(model.value).toBe('my-model');
    expect(key.value).toBe('draft-key');
    rerender(<SharedProviderPool projectId="alpha" providers={[providers[1]]} />);
    expect(key.value).toBe('');
    expect(model.value).toBe('deepseek-chat');
  });

  it('tracks reasoning and window drafts and discards them against the latest settings', () => {
    const onDirtyChange = vi.fn();
    const props = { projectId: 'alpha', providers, onDirtyChange };
    const { rerender } = render(<SharedProviderPool {...props} discardToken={0} />);
    const effort = screen.getByLabelText('推理强度') as HTMLSelectElement;
    const windowSize = screen.getByLabelText('上下文长度上限') as HTMLInputElement;
    fireEvent.change(effort, { target: { value: 'high' } });
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);
    fireEvent.change(windowSize, { target: { value: '8192' } });
    rerender(<SharedProviderPool {...props} discardToken={1} />);
    expect(effort.value).toBe('none');
    expect(windowSize.value).toBe('');
    expect(onDirtyChange).toHaveBeenLastCalledWith(false);
  });

  it('stops automatically promoting a provider when a default appears during editing', () => {
    const { rerender } = render(<SharedProviderPool projectId="alpha" providers={providers} />);
    const withDefault = [providers[0], { ...providers[1], is_global_default: true }];
    rerender(<SharedProviderPool projectId="alpha" providers={withDefault} />);
    expect((screen.getByRole('checkbox') as HTMLInputElement).checked).toBe(false);
  });

  it('keeps the unsaved window override if saving the global default fails', async () => {
    const saveSpy = vi.spyOn(useSettingsStore.getState(), 'save').mockResolvedValue('failed');
    try {
      render(<SharedProviderPool projectId="alpha" providers={providers} />);
      const windowSize = screen.getByLabelText('上下文长度上限') as HTMLInputElement;
      fireEvent.change(windowSize, { target: { value: '8192' } });
      fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
      await screen.findByText(/设为默认失败/);
      expect(windowSize.value).toBe('8192');
    } finally {
      saveSpy.mockRestore();
    }
  });

  it('warns honestly when no global default provider is set instead of showing an offline form', async () => {
    render(<SharedProviderPool projectId="alpha" allowSetGlobalDefault />);

    expect(await screen.findByTestId('no-global-default-banner')).toBeTruthy();
    expect(screen.queryByText('离线模式')).toBeNull();
  });

  it('shows global default badge and lets the author promote a configured provider', async () => {
    const saveSpy = vi.spyOn(useSettingsStore.getState(), 'save').mockResolvedValue('ok');
    render(<SharedProviderPool projectId="alpha" allowSetGlobalDefault />);

    fireEvent.click(await screen.findByRole('button', { name: /DeepSeek/ }));
    fireEvent.click(await screen.findByRole('button', { name: '设为默认' }));

    await waitFor(() => expect(saveSpy).toHaveBeenCalledWith(expect.objectContaining({
      provider: 'deepseek',
      model: 'deepseek-chat',
      timeoutSeconds: 45,
    })));
    saveSpy.mockRestore();
  });

  it('reports dirty state and resets edits when discardToken increments', async () => {
    const onDirtyChange = vi.fn();
    const { rerender } = render(
      <SharedProviderPool projectId="alpha" allowSetGlobalDefault onDirtyChange={onDirtyChange} discardToken={0} />,
    );

    const keyInput = await screen.findByLabelText('模型服务 API 密钥') as HTMLInputElement;
    fireEvent.change(keyInput, { target: { value: 'sk-draft' } });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));

    rerender(
      <SharedProviderPool projectId="alpha" allowSetGlobalDefault onDirtyChange={onDirtyChange} discardToken={1} />,
    );
    await waitFor(() => expect(keyInput.value).toBe(''));
    expect(onDirtyChange).toHaveBeenLastCalledWith(false);
  });

  it('shows unverified local-openai neutrally, expands cloud providers by default, and exposes reasoningEffort & contextWindow', async () => {
    vi.mocked(fetchProvidersPool).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        default_provider: 'offline',
        default_model: '',
        providers: [
          ...providers,
          {
            id: 'openai',
            label: 'OpenAI',
            base_url: 'https://api.openai.com/v1',
            default_model: 'gpt-4.1',
            configured: false,
            has_api_key: false,
            disabled: false,
            timeout_seconds: 30,
            is_global_default: false,
            is_project_default: false,
          },
        ],
      },
    });
    render(<SharedProviderPool projectId="alpha" allowSetGlobalDefault />);

    expect(await screen.findByText('本地服务（未检测）')).toBeTruthy();
    expect(screen.getByRole('button', { name: /OpenAI/ })).toBeTruthy();
    expect(screen.getByLabelText('推理强度')).toBeTruthy();
    expect(screen.getByLabelText('上下文长度上限')).toBeTruthy();
  });
});
