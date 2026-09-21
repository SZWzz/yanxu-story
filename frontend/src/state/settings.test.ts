import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchModelSettings, saveModelSettings, testConnection, type ModelSettings } from '../services/settings';
import { useSettingsStore } from './settings';

vi.mock('../services/settings', () => ({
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
  reasoningEffortOptions: [{ value: 'none', label: 'none' }],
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

describe('settings store', () => {
  it('holds only the non-secret view of the provider', async () => {
    await useSettingsStore.getState().load('alpha');
    const state = useSettingsStore.getState();
    expect(state.settings?.provider).toBe('openai');
    expect(state.settings?.hasApiKey).toBe(false);
    // 存储里不许出现任何像密钥的字段值。
    expect(JSON.stringify(state.settings)).not.toMatch(/api_key|apiKey/);
  });

  it('says which provider it could not read instead of showing an empty form', async () => {
    vi.mocked(fetchModelSettings).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await useSettingsStore.getState().load('alpha');
    expect(useSettingsStore.getState().detail).toBe('network');
    expect(useSettingsStore.getState().settings).toBeNull();
  });

  it('clears an earlier connection verdict when the provider settings change', async () => {
    await useSettingsStore.getState().load('alpha');
    vi.mocked(testConnection).mockResolvedValueOnce({ kind: 'connected', provider: 'openai', model: 'gpt-x' });
    await useSettingsStore.getState().runTest();
    expect(useSettingsStore.getState().test.kind).toBe('connected');

    vi.mocked(saveModelSettings).mockResolvedValueOnce({ kind: 'ok', settings: { ...settings, model: 'gpt-y' } });
    await useSettingsStore.getState().save({ model: 'gpt-y' });
    // 换了模型还挂着上一条"连接成功"，就是拿旧答案给新配置背书。
    expect(useSettingsStore.getState().test.kind).toBe('idle');
    expect(useSettingsStore.getState().settings?.model).toBe('gpt-y');
  });

  it('never lets a simulated answer be called a successful connection', async () => {
    await useSettingsStore.getState().load('alpha');
    vi.mocked(testConnection).mockResolvedValueOnce({ kind: 'simulated' });
    expect(await useSettingsStore.getState().runTest()).toBe('simulated');
    const test = useSettingsStore.getState().test;
    expect(test.kind).toBe('simulated');
    expect(JSON.stringify(test)).not.toContain('连接成功');
  });

  it('keeps the provider’s own failure code visible', async () => {
    await useSettingsStore.getState().load('alpha');
    vi.mocked(testConnection).mockResolvedValueOnce({
      kind: 'unreachable',
      code: 'provider_unavailable',
      message: 'provider connection failed',
    });
    await useSettingsStore.getState().runTest();
    expect(useSettingsStore.getState().test).toMatchObject({ kind: 'unreachable', code: 'provider_unavailable' });
  });

  it('a refused save is reported and leaves the loaded settings alone', async () => {
    await useSettingsStore.getState().load('alpha');
    vi.mocked(saveModelSettings).mockResolvedValueOnce({
      kind: 'refused',
      message: 'unsupported model provider: dragon',
      code: 'invalid_settings',
    });
    expect(await useSettingsStore.getState().save({ provider: 'dragon' })).toBe('refused');
    const state = useSettingsStore.getState();
    expect(state.notice).toContain('unsupported model provider: dragon');
    expect(state.settings?.provider).toBe('openai');
  });

  it('drops everything when the project is left', async () => {
    await useSettingsStore.getState().load('alpha');
    useSettingsStore.getState().forgetProject('beta');
    expect(useSettingsStore.getState().settings).not.toBeNull();
    useSettingsStore.getState().forgetProject('alpha');
    expect(useSettingsStore.getState().settings).toBeNull();
    expect(useSettingsStore.getState().projectId).toBeNull();
  });
});
