import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchProviderModels } from './retrieval';
import { fetchModelSettings, saveModelSettings, testConnection } from './settings';

type Call = { method: string; url: string; body: unknown };
const calls: Call[] = [];

function respond(status = 200, body: unknown = {}) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({
        method: String(init?.method ?? 'GET'),
        url: String(input),
        body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
      });
      return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
    }),
  );
}

const DTO = {
  provider: 'openai',
  base_url: 'https://api.example/v1',
  model: 'gpt-x',
  timeout_seconds: 45,
  context_window: 200000,
  context_window_source: 'manual',
  reasoning_effort: 'low',
  effective_reasoning_effort: 'low',
  reasoning_effort_fallback: null,
  reasoning_effort_options: [{ value: 'none' }, { value: 'low', label: 'Low' }],
  has_api_key: true,
  secret_storage: 'keyring',
  status: 'configured_unverified',
  scope: 'global',
};

beforeEach(() => {
  calls.length = 0;
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe('provider settings client', () => {
  it('parses per-model reasoning options from the model catalog', async () => {
    respond(200, {
      status: 'succeeded',
      provider: 'command-code',
      models: ['deepseek/deepseek-v4-flash'],
      source: 'remote',
      metadata_source: 'provider',
      reasoning_effort_options_by_model: {
        'deepseek/deepseek-v4-flash': [{ value: 'none' }, { value: 'low' }, { value: 'high' }],
      },
    });

    const result = await fetchProviderModels('alpha', {
      provider: 'command-code',
      baseUrl: 'https://api.commandcode.ai/provider/v1',
      model: 'deepseek/deepseek-v4-flash',
      apiKey: 'cmd-draft-key',
    });

    expect(calls[0].url).toBe('/api/story/model-settings/models?project_id=alpha');
    expect(calls[0].body).toEqual({
      provider: 'command-code',
      base_url: 'https://api.commandcode.ai/provider/v1',
      model: 'deepseek/deepseek-v4-flash',
      api_key: 'cmd-draft-key',
    });
    expect(result.kind).toBe('ok');
    if (result.kind === 'ok') {
      expect(result.catalog.reasoningEffortOptionsByModel).toEqual({
        'deepseek/deepseek-v4-flash': [{ value: 'none' }, { value: 'low' }, { value: 'high' }],
      });
    }
  });

  it('reads the settings without ever seeing the key', async () => {
    respond(200, DTO);
    const result = await fetchModelSettings('alpha');
    expect(calls[0].url).toBe('/api/story/model-settings?project_id=alpha');
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.settings.hasApiKey).toBe(true);
    expect(result.settings.timeoutSeconds).toBe(45);
    // 选项的 value/label 由服务端给：界面不自己编一份梯子。
    expect(result.settings.reasoningEffortOptions).toEqual([
      { value: 'none', label: 'none' },
      { value: 'low', label: 'Low' },
    ]);
    // 读回的 DTO 里根本没有密钥字段；客户端也不许造一个。
    expect('apiKey' in result.settings).toBe(false);
  });

  it('sends only what the author typed, and clears the key only when asked', async () => {
    respond(200, DTO);
    await saveModelSettings('alpha', { model: 'gpt-y' });
    expect(calls[0].body).toEqual({ model: 'gpt-y' });

    respond(200, { ...DTO, has_api_key: false });
    const cleared = await saveModelSettings('alpha', { clearApiKey: true });
    expect(calls[1].body).toEqual({ clear_api_key: true });
    expect(cleared.kind === 'ok' && cleared.settings.hasApiKey).toBe(false);
  });

  it('keeps a typed key in the write and never expects it back', async () => {
    respond(200, DTO);
    const saved = await saveModelSettings('alpha', { apiKey: 'sk-private' });
    expect(calls[0].body).toEqual({ api_key: 'sk-private' });
    expect(saved.kind).toBe('ok');
    // 响应的形状里若出现密钥，客户端不得把它带进状态。
    if (saved.kind === 'ok') expect(JSON.stringify(saved.settings)).not.toContain('sk-private');
  });

  it('treats a simulated connection test as its own answer, never as connected', async () => {
    respond(200, { status: 'succeeded', provider: 'fake', model: 'x', simulated: true });
    await expect(testConnection('alpha')).resolves.toEqual({ kind: 'simulated' });

    respond(200, { status: 'succeeded', provider: 'openai', model: 'gpt-x', simulated: false });
    await expect(testConnection('alpha')).resolves.toEqual({ kind: 'connected', provider: 'openai', model: 'gpt-x' });

    respond(200, { status: 'failed', code: 'provider_unavailable', message: 'provider connection failed', simulated: false });
    await expect(testConnection('alpha')).resolves.toMatchObject({
      kind: 'unreachable',
      code: 'provider_unavailable',
    });
  });

  it('sends the current unsaved provider fields only to the connection-test request', async () => {
    respond(200, { status: 'succeeded', provider: 'command-code', model: 'deepseek/deepseek-v4-flash' });
    await testConnection('alpha', {
      provider: 'command-code',
      baseUrl: 'https://api.commandcode.ai/provider/v1',
      model: 'deepseek/deepseek-v4-flash',
      apiKey: 'cmd-draft-key',
      reasoningEffort: 'none',
    });

    expect(calls[0].url).toBe('/api/story/ai/test?project_id=alpha');
    expect(calls[0].body).toEqual({
      provider: 'command-code',
      base_url: 'https://api.commandcode.ai/provider/v1',
      model: 'deepseek/deepseek-v4-flash',
      api_key: 'cmd-draft-key',
      reasoning_effort: 'none',
    });
  });

  it('never sends a fake_response of its own', async () => {
    respond(200, { status: 'failed', code: 'provider_unavailable', message: 'x', simulated: false });
    await testConnection('alpha');
    expect(calls[0].body).not.toHaveProperty('fake_response');
    expect(JSON.stringify(calls[0].body)).not.toContain('fake');
  });

  it('reports HTTP error responses from fetchModelSettings rather than shape-mismatching them', async () => {
    respond(500, { detail: 'settings store offline' });
    const result = await fetchModelSettings('alpha');
    expect(result).toEqual({ kind: 'failed', detail: 'settings store offline' });
  });

  it('maps optional fast subagent provider and model between camelCase and snake_case', async () => {
    respond(200, {
      ...DTO,
      subagent_fast_provider: 'deepseek',
      subagent_fast_model: 'deepseek-chat',
    });
    const fetched = await fetchModelSettings('alpha');
    expect(fetched.kind).toBe('ok');
    if (fetched.kind === 'ok') {
      expect(fetched.settings.subagentFastProvider).toBe('deepseek');
      expect(fetched.settings.subagentFastModel).toBe('deepseek-chat');
    }

    respond(200, {
      ...DTO,
      subagent_fast_provider: 'qwen',
      subagent_fast_model: 'qwen-turbo',
    });
    await saveModelSettings('alpha', {
      subagentFastProvider: 'qwen',
      subagentFastModel: 'qwen-turbo',
    });
    expect(calls[1].body).toEqual({
      subagent_fast_provider: 'qwen',
      subagent_fast_model: 'qwen-turbo',
    });

    respond(200, { ...DTO, subagent_fast_provider: '', subagent_fast_model: '' });
    await saveModelSettings('alpha', {
      subagentFastProvider: '',
      subagentFastModel: '',
    });
    expect(calls[2].body).toEqual({
      subagent_fast_provider: '',
      subagent_fast_model: '',
    });
  });
});
