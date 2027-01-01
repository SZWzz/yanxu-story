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
  it('服务读取失败时提供重试，不把不可用误报为尚未配置', async () => {
    vi.mocked(fetchProvidersPool).mockResolvedValueOnce({ kind: 'failed', detail: 'network_error' });
    render(<SharedProviderPool projectId="alpha" />);
    expect((await screen.findByRole('alert')).textContent).toMatch(/模型服务/);
    expect(screen.queryByTestId('no-global-default-banner')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '重新读取模型服务' }));
    expect(await screen.findByLabelText('服务默认模型')).toBeTruthy();
  });

  it('大目录默认收起，可按模型和服务商检索，选中后直接编辑', () => {
    const catalog = Array.from({ length: 10 }, (_, i) => ({
      ...providers[1], id: 'cloud-' + i, label: '云服务 ' + i, configured: false, has_api_key: false, default_model: 'writer-' + i,
    }));
    render(<SharedProviderPool projectId="alpha" providers={[...providers, ...catalog]} />);
    const toggle = screen.getByRole('button', { name: /添加模型服务/ });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(toggle);
    fireEvent.change(screen.getByRole('searchbox', { name: '查找模型服务' }), { target: { value: 'WRITER-7' } });
    expect(screen.queryByRole('button', { name: /云服务 6/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /云服务 7/ }));
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect((screen.getByLabelText('服务默认模型') as HTMLInputElement).value).toBe('writer-7');
  });

  it('非默认服务保存和清除手动上下文长度，不影响全局默认模型', async () => {
    const pool = [{ ...providers[0], is_global_default: true }, providers[1]];
    const { rerender } = render(<SharedProviderPool projectId="alpha" providers={pool} />);
    fireEvent.click(screen.getByRole('button', { name: /DeepSeek/ }));
    const field = screen.getByLabelText('上下文长度上限');
    fireEvent.change(field, { target: { value: '8192' } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
    await waitFor(() => expect(updateProviderPoolEntry).toHaveBeenCalledWith(
      'alpha', 'deepseek', expect.objectContaining({ context_window: 8192 }),
    ));
    rerender(<SharedProviderPool projectId="alpha" providers={[pool[0], { ...pool[1], context_window: 8192 }]} />);
    fireEvent.change(field, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
    await waitFor(() => expect(updateProviderPoolEntry).toHaveBeenLastCalledWith(
      'alpha', 'deepseek', expect.objectContaining({ context_window: null }),
    ));
  });

  it('不把服务商的上下文元数据写成手动覆盖，也不默默修正无效的数值', async () => {
    const pool = [{ ...providers[0], context_window: 65536, context_window_source: 'provider' }];
    render(<SharedProviderPool projectId="alpha" providers={pool} allowSetGlobalDefault={false} />);
    const field = screen.getByLabelText('上下文长度上限') as HTMLInputElement;
    expect(field.value).toBe('');
    fireEvent.change(field, { target: { value: '100' } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
    expect(screen.getByRole('alert').textContent).toContain('1024');
    expect(updateProviderPoolEntry).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: '' } });
    fireEvent.change(screen.getByRole('spinbutton', { name: /最长等待时间/ }), { target: { value: '400' } });
    fireEvent.click(screen.getByRole('button', { name: '保存设置' }));
    expect(screen.getByRole('alert').textContent).toContain('300');
    expect(updateProviderPoolEntry).not.toHaveBeenCalled();
  });

  it('未保存服务切换需要确认，放弃后不带入另一个服务的密钥', () => {
    render(<SharedProviderPool projectId="alpha" providers={providers} />);
    const key = screen.getByLabelText('模型服务 API 密钥') as HTMLInputElement;
    fireEvent.change(key, { target: { value: 'only-a-draft' } });
    fireEvent.click(screen.getByRole('button', { name: /DeepSeek/ }));
    expect(key.value).toBe('only-a-draft');
    fireEvent.click(screen.getByRole('button', { name: '继续编辑' }));
    expect(key.value).toBe('only-a-draft');
    fireEvent.click(screen.getByRole('button', { name: /DeepSeek/ }));
    fireEvent.click(screen.getByRole('button', { name: '放弃并切换' }));
    expect(key.value).toBe('');
    expect((screen.getByLabelText('服务默认模型') as HTMLInputElement).value).toBe('deepseek-chat');
    expect(updateProviderPoolEntry).not.toHaveBeenCalled();
  });

  it('连接结论只对应实际测试过的地址、密钥和模型', async () => {
    render(<SharedProviderPool projectId="alpha" providers={providers} />);
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    expect(await screen.findByText(/连接正常/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('服务默认模型'), { target: { value: 'other-model' } });
    expect(screen.queryByTestId('connection-verdict')).toBeNull();
    expect(screen.getByText('本地服务（未检测）')).toBeTruthy();
  });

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
