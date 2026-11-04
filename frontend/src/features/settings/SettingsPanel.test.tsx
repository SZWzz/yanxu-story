import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchProviderModels, fetchProviderOptions } from '../../services/retrieval';
import { fetchModelSettings, saveModelSettings, testConnection, type ModelSettings } from '../../services/settings';
import { useSettingsStore } from '../../state/settings';
import { SettingsPanel } from './SettingsPanel';

vi.mock('../../services/retrieval', () => ({
  fetchProviderModels: vi.fn(),
  fetchProviderOptions: vi.fn(),
}));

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

async function selectOption(label: string, optionText: string) {
  const trigger = screen.getByRole('button', { name: new RegExp(label, 'i') });
  fireEvent.click(trigger);
  await waitFor(() => expect(trigger.getAttribute('aria-expanded')).toBe('true'));
  const listbox = await screen.findByRole('listbox', { name: new RegExp(label, 'i') });
  fireEvent.click(within(listbox).getByRole('option', { name: optionText }));
  await waitFor(() => expect(trigger.getAttribute('aria-expanded')).toBe('false'));
}

async function optionLabels(label: string): Promise<string[]> {
  const trigger = screen.getByRole('button', { name: new RegExp(label, 'i') });
  fireEvent.click(trigger);
  await waitFor(() => expect(trigger.getAttribute('aria-expanded')).toBe('true'));
  const listbox = await screen.findByRole('listbox', { name: new RegExp(label, 'i') });
  const options = within(listbox).getAllByRole('option');
  const labels = options.map((option) => option.textContent ?? '');
  fireEvent.click(within(listbox).getByRole('option', { selected: true }));
  await waitFor(() => expect(trigger.getAttribute('aria-expanded')).toBe('false'));
  return labels;
}

beforeEach(() => {
  useSettingsStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchProviderModels).mockReset();
  vi.mocked(fetchModelSettings).mockResolvedValue({ kind: 'ok', settings });
  vi.mocked(fetchProviderOptions).mockResolvedValue({
    kind: 'ok',
    providers: [
      { id: 'openai', label: 'OpenAI', baseUrl: 'https://api.openai.com/v1', model: 'gpt-5-mini' },
      { id: 'deepseek', label: 'DeepSeek', baseUrl: 'https://api.deepseek.com', model: 'deepseek-v4-flash' },
      { id: 'command-code', label: 'CommandCode', baseUrl: 'https://api.commandcode.ai/provider/v1', model: 'deepseek/deepseek-v4-flash' },
    ],
  });
  vi.mocked(fetchProviderModels).mockResolvedValue({
    kind: 'ok',
    catalog: { status: 'succeeded', provider: 'openai', models: ['gpt-x'], source: 'builtin', metadataSource: 'unknown' },
  });
});

describe('settings panel', () => {
  it('uses a keyboard-accessible component provider picker', async () => {
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /provider/i });
    expect(provider.tagName).toBe('BUTTON');
    provider.focus();
    fireEvent.keyDown(provider, { key: 'ArrowDown' });
    expect(await screen.findByRole('listbox')).toBeTruthy();
    expect(screen.getByRole('option', { name: 'OpenAI' })).toBeTruthy();
  });

  it('loads provider options from the server and refreshes models after switching provider', async () => {
    vi.mocked(fetchProviderModels)
      .mockResolvedValueOnce({
        kind: 'ok',
        catalog: { status: 'succeeded', provider: 'openai', models: ['gpt-x'], source: 'builtin', metadataSource: 'unknown' },
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        catalog: {
          status: 'succeeded', provider: 'deepseek', models: ['deepseek-v4-flash'],
          source: 'builtin', metadataSource: 'unknown',
        },
      });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /provider/i }) as HTMLButtonElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    expect(fetchProviderOptions).toHaveBeenCalledWith('alpha');

    fireEvent.change(screen.getByLabelText(/API Key/), { target: { value: 'sk-openai-only' } });
    await selectOption('provider', 'DeepSeek');
    await waitFor(() => expect(fetchProviderModels).toHaveBeenLastCalledWith('alpha', {
      provider: 'deepseek', baseUrl: 'https://api.deepseek.com', model: 'deepseek-v4-flash',
    }));
    expect((screen.getByLabelText('base url') as HTMLInputElement).value).toBe('https://api.deepseek.com');
    await waitFor(() => expect((screen.getByRole('combobox') as HTMLInputElement).value).toBe('deepseek-v4-flash'));
    expect((screen.getByLabelText(/API Key/) as HTMLInputElement).value).toBe('');
  });

  it('allows a manual model name when the provider catalog is available', async () => {
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);

    const model = await screen.findByRole('combobox') as HTMLInputElement;
    fireEvent.change(model, { target: { value: 'vendor/private-model' } });

    expect(model.value).toBe('vendor/private-model');
    expect(screen.getByRole('button', { name: /reasoning effort/i }).textContent).toContain('none');
  });

  it('uses the draft key to load CommandCode models and follows each model effort list', async () => {
    vi.mocked(fetchProviderModels).mockResolvedValue({
      kind: 'ok',
      catalog: {
        status: 'succeeded',
        provider: 'command-code',
        models: ['deepseek/deepseek-v4-flash', 'openai/gpt-5.5'],
        source: 'remote',
        metadataSource: 'unknown',
        reasoningEffortOptionsByModel: {
          'deepseek/deepseek-v4-flash': [{ value: 'none' }, { value: 'low' }, { value: 'high' }],
          'openai/gpt-5.5': [{ value: 'none' }, { value: 'medium' }],
        },
      },
    });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /provider/i }) as HTMLButtonElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    await selectOption('provider', 'CommandCode');
    fireEvent.change(screen.getByLabelText(/API Key/), { target: { value: 'cmd-draft-key' } });

    await waitFor(() => expect(fetchProviderModels).toHaveBeenLastCalledWith('alpha', {
      provider: 'command-code',
      baseUrl: 'https://api.commandcode.ai/provider/v1',
      model: 'deepseek/deepseek-v4-flash',
      apiKey: 'cmd-draft-key',
    }));
    expect(await optionLabels('model')).toEqual([
      'deepseek/deepseek-v4-flash', 'openai/gpt-5.5',
    ]);
    expect(await optionLabels('推理强度')).toEqual(['none', 'low', 'high']);

    await selectOption('推理强度', 'low');
    await selectOption('model', 'openai/gpt-5.5');
    expect(await optionLabels('推理强度')).toEqual(['none', 'medium']);
    expect(screen.getByRole('button', { name: /推理强度/ }).textContent).toContain('none');
  });

  it('keeps the generic CommandCode effort choices when the model catalog is unavailable', async () => {
    vi.mocked(fetchModelSettings).mockResolvedValueOnce({
      kind: 'ok',
      settings: {
        ...settings,
        reasoningEffort: 'minimal',
        reasoningEffortOptions: [{ value: 'none', label: 'none' }, { value: 'minimal', label: 'minimal' }],
      },
    });
    vi.mocked(fetchProviderModels).mockResolvedValue({
      kind: 'refused',
      code: 'catalog_unavailable',
      message: 'CommandCode catalog is unavailable',
    });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /provider/i }) as HTMLButtonElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    await waitFor(() => expect(screen.getByRole('button', { name: /推理强度/ }).textContent).toContain('minimal'));
    await selectOption('provider', 'CommandCode');

    const notice = await screen.findByTestId('model-catalog-note');
    expect(notice.textContent).toContain('CommandCode catalog is unavailable');
    const model = screen.getByLabelText('model') as HTMLInputElement;
    fireEvent.change(model, { target: { value: 'vendor/unlisted-model' } });
    expect(model.value).toBe('vendor/unlisted-model');
    expect(await optionLabels('推理强度')).toEqual(['none', 'low', 'medium', 'high', 'xhigh', 'max']);
    expect(screen.getByRole('button', { name: /推理强度/ }).textContent).toContain('none');
  });

  it('shows GLM-4.7-Flash thinking as an on/off mode instead of an effort ladder', async () => {
    vi.mocked(fetchModelSettings).mockResolvedValueOnce({
      kind: 'ok',
      settings: {
        ...settings,
        provider: 'glm',
        baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
        model: 'glm-4.7-flash',
        reasoningEffort: 'high',
        effectiveReasoningEffort: 'enabled',
        reasoningEffortOptions: [
          { value: 'none', label: '关闭思考' },
          { value: 'enabled', label: '开启思考' },
        ],
      },
    });
    vi.mocked(fetchProviderModels).mockResolvedValueOnce({
      kind: 'ok',
      catalog: {
        status: 'succeeded',
        provider: 'glm',
        models: ['glm-4.7-flash'],
        source: 'remote',
        metadataSource: 'provider',
        reasoningEffortOptionsByModel: {
          'glm-4.7-flash': [
            { value: 'none', label: '关闭思考' },
            { value: 'enabled', label: '开启思考' },
          ],
        },
      },
    });

    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);

    const thinkingMode = await screen.findByRole('button', { name: /思考模式/ });
    expect(await optionLabels('思考模式')).toEqual(['关闭思考', '开启思考']);
    expect(screen.getByText('思考模式')).toBeTruthy();
    expect(thinkingMode.textContent).toContain('开启思考');
  });

  it('tests the unsaved provider and endpoint draft instead of the previously saved provider', async () => {
    vi.mocked(fetchProviderModels).mockResolvedValue({
      kind: 'ok',
      catalog: {
        status: 'succeeded', provider: 'deepseek', models: ['deepseek-v4-flash'],
        source: 'remote', metadataSource: 'unknown',
      },
    });
    vi.mocked(testConnection).mockResolvedValue({
      kind: 'connected', provider: 'deepseek', model: 'deepseek-v4-flash',
    });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /provider/i }) as HTMLButtonElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    await selectOption('provider', 'DeepSeek');
    await waitFor(() => expect((screen.getByRole('combobox') as HTMLInputElement).value).toBe('deepseek-v4-flash'));
    fireEvent.change(screen.getByLabelText(/API Key/), { target: { value: 'sk-deepseek-draft' } });
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));

    await waitFor(() => expect(testConnection).toHaveBeenCalledWith('alpha', {
      provider: 'deepseek',
      baseUrl: 'https://api.deepseek.com',
      model: 'deepseek-v4-flash',
      apiKey: 'sk-deepseek-draft',
      reasoningEffort: 'none',
    }));
  });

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
    vi.mocked(fetchProviderModels).mockResolvedValue({
      kind: 'ok',
      catalog: { status: 'succeeded', provider: 'openai', models: [], source: 'builtin', metadataSource: 'unknown' },
    });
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
    await waitFor(() => expect(screen.getByRole('button', { name: /provider/i })).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('连不上'));
    expect(screen.getByTestId('connection-verdict').textContent).toContain('provider_unavailable');
  });

  it('names a simulated answer as simulated, and a real one as the provider it is', async () => {
    vi.mocked(testConnection).mockResolvedValueOnce({ kind: 'simulated' });
    render(<SettingsPanel projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByRole('button', { name: /provider/i })).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('模拟'));
    expect(screen.getByTestId('connection-verdict').textContent).not.toContain('连接成功');

    vi.mocked(testConnection).mockResolvedValueOnce({ kind: 'connected', provider: 'fake', model: 'fake-1' });
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('fake/fake-1'));
  });

});
