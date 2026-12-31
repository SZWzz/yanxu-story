import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchProviderModels, fetchProviderOptions } from '../../services/retrieval';
import { fetchModelSettings, saveModelSettings, testConnection, type ModelSettings } from '../../services/settings';
import { fetchProvidersPool } from '../../services/simulations';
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

vi.mock('../../services/simulations', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/simulations')>();
  return {
    ...actual,
    fetchProvidersPool: vi.fn(),
  };
});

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
  vi.mocked(fetchProvidersPool).mockResolvedValue({
    kind: 'ok',
    value: {
      project_id: 'alpha',
      default_provider: 'openai',
      default_model: 'gpt-x',
      providers: [
        {
          id: 'openai',
          label: 'OpenAI',
          base_url: 'https://api.openai.com/v1',
          default_model: 'gpt-x',
          configured: true,
          has_api_key: true,
          disabled: false,
          timeout_seconds: 30,
          is_global_default: true,
          is_project_default: false,
        },
        {
          id: 'deepseek',
          label: 'DeepSeek',
          base_url: 'https://api.deepseek.com',
          default_model: 'deepseek-chat',
          configured: true,
          has_api_key: true,
          disabled: false,
          timeout_seconds: 45,
          is_global_default: false,
          is_project_default: false,
        },
      ],
    },
  });
});

describe('settings panel', () => {
  it('does not replace a CommandCode model typed while its catalog was loading', async () => {
    vi.mocked(fetchModelSettings).mockResolvedValueOnce({
      kind: 'ok', settings: { ...settings, provider: 'command-code' },
    });
    let finish!: (result: Awaited<ReturnType<typeof fetchProviderModels>>) => void;
    vi.mocked(fetchProviderModels).mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    render(<SettingsPanel setupOnly projectId="alpha" onClose={vi.fn()} />);
    await waitFor(() => expect(fetchProviderModels).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText('模型'), { target: { value: 'my-model' } });
    finish({
      kind: 'ok',
      catalog: { status: 'succeeded', provider: 'command-code', models: ['default'], source: 'remote', metadataSource: '' },
    });
    expect((await screen.findByRole('combobox') as HTMLInputElement).value).toBe('my-model');
  });

  it('reads the latest model when a delayed catalog request starts without refetching per edit', async () => {
    render(<SettingsPanel setupOnly projectId="alpha" onClose={vi.fn()} />);
    await screen.findByRole('combobox');
    vi.mocked(fetchProviderModels).mockClear();
    fireEvent.change(screen.getByLabelText(/API 密钥/), { target: { value: 'draft-key' } });
    fireEvent.change(screen.getByLabelText('模型'), { target: { value: 'next-model' } });
    await waitFor(() => expect(fetchProviderModels).toHaveBeenCalledTimes(1));
    expect(fetchProviderModels).toHaveBeenCalledWith('alpha', expect.objectContaining({
      apiKey: 'draft-key', model: 'next-model',
    }));
    const model = await screen.findByRole('combobox');
    fireEvent.change(model, { target: { value: 'another-model' } });
    expect(screen.getByRole('combobox')).toBe(model);
  });

  it('推理选项显示中文，协议值保持原样', async () => {
    render(<SettingsPanel setupOnly projectId="alpha" onClose={vi.fn()} />);
    const effort = await screen.findByRole('button', { name: /推理强度/ });
    expect(effort.textContent).toContain('关闭');
    fireEvent.click(effort);
    expect(await screen.findByRole('option', { name: '低' })).toBeTruthy();
  });

  it('以作者语言说明已配置但未验证的状态，保留诊断标识', async () => {
    vi.mocked(fetchModelSettings).mockResolvedValueOnce({ kind: 'ok', settings: { ...settings, status: 'configured_unverified', hasApiKey: true } });
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    expect(await screen.findByText('服务商', { exact: true })).toBeTruthy();
    expect(screen.getByText('模型', { exact: true })).toBeTruthy();
    expect(screen.getByLabelText(/API 密钥/)).toBeTruthy();
    expect(screen.getByTestId('model-config-diagnostics').textContent).toContain('openai · configured_unverified');
  });
  it('reuses only model settings in initialization, reports dirty input and retains the shared model state', async () => {
    const dirty = vi.fn();
    const view = render(<SettingsPanel projectId="alpha" embedded setupOnly onDirtyChange={dirty} onClose={() => {}} />);
    const model = await screen.findByRole('textbox', { name: /模型/ });
    expect(screen.queryByRole('tablist', { name: '连接设置分类' })).toBeNull();
    fireEvent.change(model, { target: { value: 'another-model' } });
    await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(true));
    expect(testConnection).not.toHaveBeenCalled();
    expect(saveModelSettings).not.toHaveBeenCalled();
    view.unmount();
    expect(useSettingsStore.getState().projectId).toBe('alpha');
    expect(useSettingsStore.getState().settings?.model).toBe('gpt-x');
  });
  it('syncs the model draft when settings change outside the panel', async () => {
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    const model = await screen.findByRole('textbox', { name: /模型/ });
    expect(model).toHaveProperty('value', 'gpt-x');

    act(() => {
      useSettingsStore.setState({ settings: { ...settings, model: 'gpt-y' }, status: 'ready' });
    });
    await waitFor(() => expect(model).toHaveProperty('value', 'gpt-y'));
  });
  it('keeps an unsaved model draft when settings change outside the panel', async () => {
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    const model = await screen.findByRole('textbox', { name: /模型/ });
    fireEvent.change(model, { target: { value: 'draft-model' } });

    act(() => {
      useSettingsStore.setState({ settings: { ...settings, model: 'gpt-y' }, status: 'ready' });
    });
    await waitFor(() => expect(model).toHaveProperty('value', 'draft-model'));
  });
  it('preserves a window override draft across unrelated settings refreshes until discarded', async () => {
    const props = { setupOnly: true, projectId: 'alpha', onClose: vi.fn() };
    const { rerender } = render(<SettingsPanel {...props} discardToken={0} />);
    await screen.findByRole('combobox');
    fireEvent.click(screen.getByText('高级连接设置').closest('summary')!);
    const input = screen.getByLabelText('模型上下文窗口') as HTMLInputElement;
    fireEvent.change(input, { target: { value: '32768' } });
    act(() => {
      useSettingsStore.setState({ settings: { ...settings, timeoutSeconds: 45 }, status: 'ready' });
    });
    expect(input.value).toBe('32768');
    rerender(<SettingsPanel {...props} discardToken={1} />);
    expect(input.value).toBe('');
  });

  it('keeps technical connection overrides folded without discarding their draft', async () => {
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await screen.findByRole('textbox', { name: /模型/ });
    const disclosure = screen.getByText('高级连接设置').closest('details')!;
    expect(disclosure.open).toBe(false);
    fireEvent.click(screen.getByText('高级连接设置').closest('summary')!);
    const input = screen.getByRole('textbox', { name: /服务地址/ });
    fireEvent.change(input, { target: { value: 'https://draft.example/v1' } });
    fireEvent.click(screen.getByText('高级连接设置').closest('summary')!);
    expect(disclosure.open).toBe(false);
    fireEvent.click(screen.getByText('高级连接设置').closest('summary')!);
    expect(screen.getByRole('textbox', { name: /服务地址/ })).toHaveProperty('value', 'https://draft.example/v1');
    expect(saveModelSettings).not.toHaveBeenCalled();
  });

  it('focuses on model settings without bundling web search or MCP tabs', async () => {
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await screen.findByRole('textbox', { name: /模型/ });
    expect(screen.queryByRole('tablist', { name: '连接设置分类' })).toBeNull();
  });

  it('discards unsaved model drafts when discardToken increments', async () => {
    vi.mocked(fetchProviderModels).mockResolvedValue({ kind: 'failed', detail: 'offline catalog for draft test' });
    const onDirtyChange = vi.fn();
    const { rerender } = render(
      <SettingsPanel setupOnly projectId="alpha" onClose={() => {}} onDirtyChange={onDirtyChange} discardToken={0} />,
    );
    const model = await screen.findByRole('textbox', { name: /模型/ });
    fireEvent.change(model, { target: { value: '尚未保存的模型' } });
    await waitFor(() => expect(onDirtyChange).toHaveBeenLastCalledWith(true));

    rerender(
      <SettingsPanel setupOnly projectId="alpha" onClose={() => {}} onDirtyChange={onDirtyChange} discardToken={1} />,
    );
    await waitFor(() => expect((model as HTMLInputElement).value).toBe('gpt-x'));
    expect(onDirtyChange).toHaveBeenLastCalledWith(false);
  });

  it('嵌入完整设置页时只保留外层返回入口', async () => {
    render(<SettingsPanel projectId="alpha" onClose={() => {}} embedded />);
    await screen.findByRole('heading', { name: '模型服务', level: 2 });
    expect(screen.queryByRole('button', { name: /^关闭$/ })).toBeNull();
  });

  it('renders and saves optional fast subagent provider and model from the shared provider pool', async () => {
    vi.mocked(fetchModelSettings).mockResolvedValueOnce({
      kind: 'ok',
      settings: {
        ...settings,
        subagentFastProvider: '',
        subagentFastModel: '',
      },
    });
    vi.mocked(saveModelSettings).mockResolvedValueOnce({
      kind: 'ok',
      settings: {
        ...settings,
        subagentFastProvider: 'deepseek',
        subagentFastModel: 'deepseek-chat',
      },
    });

    render(<SettingsPanel projectId="alpha" onClose={() => {}} embedded />);
    expect(await screen.findByRole('heading', { name: '协作助手的快速模型（可选）' })).toBeTruthy();

    const providerSelect = screen.getByLabelText('协作助手的快速模型服务') as HTMLSelectElement;
    expect(providerSelect.value).toBe('');
    expect(within(providerSelect).getByRole('option', { name: '跟随主模型（仅关闭深度推理）' })).toBeTruthy();
    await waitFor(() =>
      expect(within(providerSelect).getByRole('option', { name: /DeepSeek（deepseek）/ })).toBeTruthy(),
    );

    const modelInput = screen.getByLabelText('协作助手的快速模型名称') as HTMLInputElement;
    fireEvent.change(providerSelect, { target: { value: 'deepseek' } });
    fireEvent.change(modelInput, { target: { value: 'deepseek-chat' } });

    const saveBtn = screen.getByRole('button', { name: '保存协作助手的快速模型设置' });
    fireEvent.click(saveBtn);

    await waitFor(() => expect(saveModelSettings).toHaveBeenCalledWith('alpha', {
      subagentFastProvider: 'deepseek',
      subagentFastModel: 'deepseek-chat',
    }));
  });

  it('uses a keyboard-accessible component provider picker', async () => {
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /服务商/ });
    expect(provider.tagName).toBe('BUTTON');
    provider.focus();
    fireEvent.keyDown(provider, { key: 'ArrowDown' });
    expect(await screen.findByRole('listbox')).toBeTruthy();
    expect(screen.getByRole('option', { name: 'OpenAI' })).toBeTruthy();
  });

  it('explains the local model preset without requiring an API key', async () => {
    vi.mocked(fetchProviderOptions).mockResolvedValue({
      kind: 'ok',
      providers: [
        { id: 'local-openai', label: '本地模型（OpenAI 兼容）', baseUrl: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:14b' },
      ],
    });
    vi.mocked(fetchModelSettings).mockResolvedValue({
      kind: 'ok',
      settings: { ...settings, provider: 'local-openai', baseUrl: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:14b' },
    });
    vi.mocked(fetchProviderModels).mockResolvedValue({
      kind: 'ok',
      catalog: { status: 'succeeded', provider: 'local-openai', models: ['qwen2.5:14b'], source: 'builtin', metadataSource: 'unknown' },
    });
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await screen.findByRole('button', { name: /服务商/ });
    expect(screen.getByTestId('local-model-note').textContent).toContain('本地模型通常不需要 API 密钥');
    expect(screen.getByLabelText(/API 密钥/)).toBeTruthy();
  });

  it('does not offer offline or fake as provider choices', async () => {
    vi.mocked(fetchProviderOptions).mockResolvedValue({
      kind: 'ok',
      providers: [
        { id: 'openai', label: 'OpenAI', baseUrl: 'https://api.openai.com/v1', model: 'gpt-5-mini' },
        { id: 'offline', label: '离线', baseUrl: '', model: '' },
        { id: 'fake', label: '模拟测试', baseUrl: '', model: '' },
      ],
    });
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await screen.findByRole('button', { name: /服务商/ });

    const labels = await optionLabels('服务商');

    expect(labels).toContain('OpenAI');
    expect(labels).not.toContain('离线');
    expect(labels).not.toContain('模拟测试');
  });

  it('shows domestic providers and subscription plans from the server catalog', async () => {
    vi.mocked(fetchProviderOptions).mockResolvedValue({
      kind: 'ok',
      providers: [
        {
          id: 'qwen',
          label: '通义千问',
          baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
          model: 'qwen-plus',
        },
        {
          id: 'qwen-coding',
          label: '通义千问 Coding Plan',
          baseUrl: 'https://coding.dashscope.aliyuncs.com/v1',
          model: 'qwen3.7-plus',
        },
        {
          id: 'kimi-coding',
          label: 'Kimi For Coding',
          baseUrl: 'https://api.kimi.com/coding/v1',
          model: 'k3.1-pro',
        },
        {
          id: 'doubao-coding',
          label: '火山方舟 Coding Plan',
          baseUrl: 'https://ark.cn-beijing.volces.com/api/coding/v3',
          model: 'doubao-seed-2.1-pro',
        },
      ],
    });
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await screen.findByRole('button', { name: /服务商/ });

    const labels = await optionLabels('服务商');

    expect(labels).toContain('通义千问');
    expect(labels).toContain('通义千问 Coding Plan');
    expect(labels).toContain('Kimi For Coding');
    expect(labels).toContain('火山方舟 Coding Plan');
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
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /服务商/ }) as HTMLButtonElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    expect(fetchProviderOptions).toHaveBeenCalledWith('alpha');

    fireEvent.change(screen.getByLabelText(/API 密钥/), { target: { value: 'sk-openai-only' } });
    await selectOption('服务商', 'DeepSeek');
    await waitFor(() => expect(fetchProviderModels).toHaveBeenLastCalledWith('alpha', {
      provider: 'deepseek', baseUrl: 'https://api.deepseek.com', model: 'deepseek-v4-flash',
    }));
    expect((screen.getByLabelText('服务地址') as HTMLInputElement).value).toBe('https://api.deepseek.com');
    await waitFor(() => expect((screen.getByRole('combobox') as HTMLInputElement).value).toBe('deepseek-v4-flash'));
    expect((screen.getByLabelText(/API 密钥/) as HTMLInputElement).value).toBe('');
  });

  it('allows a manual model name when the provider catalog is available', async () => {
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);

    const model = await screen.findByRole('combobox') as HTMLInputElement;
    fireEvent.change(model, { target: { value: 'vendor/private-model' } });

    expect(model.value).toBe('vendor/private-model');
    expect(screen.getByRole('button', { name: /推理强度/ }).textContent).toContain('关闭');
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
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /服务商/ }) as HTMLButtonElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    await selectOption('服务商', 'CommandCode');
    fireEvent.change(screen.getByLabelText(/API 密钥/), { target: { value: 'cmd-draft-key' } });

    await waitFor(() => expect(fetchProviderModels).toHaveBeenLastCalledWith('alpha', {
      provider: 'command-code',
      baseUrl: 'https://api.commandcode.ai/provider/v1',
      model: 'deepseek/deepseek-v4-flash',
      apiKey: 'cmd-draft-key',
    }));
    expect(await optionLabels('模型')).toEqual([
      'deepseek/deepseek-v4-flash', 'openai/gpt-5.5',
    ]);
    expect(await optionLabels('推理强度')).toEqual(['关闭', '低', '高']);

    await selectOption('推理强度', '低');
    await selectOption('模型', 'openai/gpt-5.5');
    expect(await optionLabels('推理强度')).toEqual(['关闭', '中']);
    expect(screen.getByRole('button', { name: /推理强度/ }).textContent).toContain('关闭');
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
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /服务商/ }) as HTMLButtonElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    await waitFor(() => expect(screen.getByRole('button', { name: /推理强度/ }).textContent).toContain('极低'));
    await selectOption('服务商', 'CommandCode');

    const notice = await screen.findByTestId('model-catalog-note');
    expect(notice.textContent).toContain('CommandCode catalog is unavailable');
    const model = screen.getByLabelText('模型') as HTMLInputElement;
    fireEvent.change(model, { target: { value: 'vendor/unlisted-model' } });
    expect(model.value).toBe('vendor/unlisted-model');
    expect(await optionLabels('推理强度')).toEqual(['关闭', '低', '中', '高', '极高', '最高']);
    expect(screen.getByRole('button', { name: /推理强度/ }).textContent).toContain('关闭');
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

    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);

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
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);

    const provider = await screen.findByRole('button', { name: /服务商/ }) as HTMLButtonElement;
    await waitFor(() => expect(provider.disabled).toBe(false));
    await selectOption('服务商', 'DeepSeek');
    await waitFor(() => expect((screen.getByRole('combobox') as HTMLInputElement).value).toBe('deepseek-v4-flash'));
    fireEvent.change(screen.getByLabelText(/API 密钥/), { target: { value: 'sk-deepseek-draft' } });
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
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByTestId('settings-panel')).toBeTruthy());

    const field = screen.getByLabelText(/API 密钥/) as HTMLInputElement;
    expect(field.type).toBe('password');
    expect(field.value).toBe('');
    // 状态只说"配过了"，不说内容。
    expect(field.labels?.[0]?.textContent ?? '').toContain('已配置');
  });

  it('saves only what the author changed, and forgets the typed key afterwards', async () => {
    vi.mocked(saveModelSettings).mockResolvedValue({ kind: 'ok', settings: { ...settings, model: 'gpt-y' } });
    vi.mocked(fetchProviderModels).mockResolvedValue({
      kind: 'ok',
      catalog: { status: 'succeeded', provider: 'openai', models: [], source: 'builtin', metadataSource: 'unknown' },
    });
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByLabelText('模型')).toBeTruthy());

    fireEvent.change(screen.getByLabelText('模型'), { target: { value: 'gpt-y' } });
    fireEvent.change(screen.getByLabelText(/API 密钥/), { target: { value: 'sk-private' } });
    fireEvent.click(screen.getByRole('button', { name: '保存 AI 配置' }));

    await waitFor(() => expect(saveModelSettings).toHaveBeenCalled());
    expect(saveModelSettings).toHaveBeenCalledWith('alpha', { model: 'gpt-y', apiKey: 'sk-private' });
    await waitFor(() => expect((screen.getByLabelText(/API 密钥/) as HTMLInputElement).value).toBe(''));
    expect(screen.getByTestId('settings-panel').textContent).not.toContain('sk-private');
  });

  it('reports an unreachable provider with the server’s own code', async () => {
    vi.mocked(testConnection).mockResolvedValueOnce({
      kind: 'unreachable',
      code: 'provider_unavailable',
      message: 'provider connection failed',
    });
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByRole('button', { name: /服务商/ })).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('连不上'));
    expect(screen.getByTestId('connection-verdict').textContent).toContain('provider_unavailable');
    expect(screen.getByText(/provider_unavailable/).closest('details')?.open).toBe(false);
  });

  it('names a simulated answer as simulated, and a real one as the provider it is', async () => {
    vi.mocked(testConnection).mockResolvedValueOnce({ kind: 'simulated' });
    render(<SettingsPanel setupOnly projectId="alpha" onClose={() => {}} />);
    await waitFor(() => expect(screen.getByRole('button', { name: /服务商/ })).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('模拟'));
    expect(screen.getByTestId('connection-verdict').textContent).not.toContain('连接成功');

    vi.mocked(testConnection).mockResolvedValueOnce({ kind: 'connected', provider: 'fake', model: 'fake-1' });
    fireEvent.click(screen.getByRole('button', { name: '测试连接' }));
    await waitFor(() => expect(screen.getByTestId('connection-verdict').textContent).toContain('fake/fake-1'));
  });

});
