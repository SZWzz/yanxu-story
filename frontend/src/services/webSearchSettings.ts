export type WebSearchProvider = 'auto' | 'tavily' | 'exa' | 'brave' | 'searxng' | 'duckduckgo';
export type WebSearchApiKeyProvider = 'tavily' | 'exa' | 'brave';

export interface WebSearchSettings {
  provider: WebSearchProvider;
  searxngBaseUrl: string;
  providerFromEnvironment: boolean;
  searxngUrlFromEnvironment: boolean;
  apiKeys: Record<WebSearchApiKeyProvider, { saved: boolean; environment: boolean }>;
}

export type WebSearchSettingsResult =
  | { kind: 'ok'; settings: WebSearchSettings }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };
export type SaveWebSearchSettingsResult =
  | WebSearchSettingsResult
  | { kind: 'refused'; message: string; code: string };

async function send(method: string, body?: unknown): Promise<
  { response: Response; payload: unknown } | { kind: 'failed'; detail: string } | { kind: 'unauthorized' }
> {
  let response: Response;
  try {
    response = await fetch('/api/story/web-search-settings', {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  return { response, payload };
}

function reason(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  const typed = (detail ?? payload ?? {}) as { message?: unknown };
  return typeof typed.message === 'string' ? typed.message : 'http error';
}

function settingsOf(payload: unknown): WebSearchSettings | null {
  const body = payload as Record<string, unknown> | null;
  const providers: WebSearchProvider[] = ['auto', 'tavily', 'exa', 'brave', 'searxng', 'duckduckgo'];
  if (!body || typeof body.provider !== 'string' || !providers.includes(body.provider as WebSearchProvider)) return null;
  const rawKeys = body.api_keys as Record<string, unknown> | undefined;
  if (!rawKeys || typeof rawKeys !== 'object') return null;
  const apiKeys = {} as WebSearchSettings['apiKeys'];
  for (const provider of ['tavily', 'exa', 'brave'] as const) {
    const key = rawKeys[provider] as Record<string, unknown> | undefined;
    if (!key || typeof key.saved !== 'boolean' || typeof key.environment !== 'boolean') return null;
    apiKeys[provider] = { saved: key.saved, environment: key.environment };
  }
  return {
    provider: body.provider as WebSearchProvider,
    searxngBaseUrl: typeof body.searxng_base_url === 'string' ? body.searxng_base_url : '',
    providerFromEnvironment: body.provider_from_environment === true,
    searxngUrlFromEnvironment: body.searxng_url_from_environment === true,
    apiKeys,
  };
}

export async function fetchWebSearchSettings(): Promise<WebSearchSettingsResult> {
  const result = await send('GET');
  if ('kind' in result) return result;
  if (!result.response.ok) return { kind: 'failed', detail: reason(result.payload) };
  const settings = settingsOf(result.payload);
  if (!settings) return { kind: 'failed', detail: '网页搜索设置响应格式不正确。' };
  return { kind: 'ok', settings };
}

export async function saveWebSearchSettings(patch: {
  provider?: WebSearchProvider;
  searxngBaseUrl?: string;
  apiKeyProvider?: WebSearchApiKeyProvider;
  apiKey?: string;
  clearApiKey?: boolean;
}): Promise<SaveWebSearchSettingsResult> {
  const body: Record<string, unknown> = {};
  if (patch.provider !== undefined) body.provider = patch.provider;
  if (patch.searxngBaseUrl !== undefined) body.searxng_base_url = patch.searxngBaseUrl;
  if (patch.apiKeyProvider !== undefined) body.api_key_provider = patch.apiKeyProvider;
  if (patch.apiKey?.trim()) body.api_key = patch.apiKey.trim();
  if (patch.clearApiKey) body.clear_api_key = true;

  const result = await send('PUT', body);
  if ('kind' in result) return result;
  if (result.response.status >= 400) {
    const code = (result.payload as { detail?: { code?: string } } | null)?.detail?.code ?? 'web_search_settings_rejected';
    return { kind: 'refused', message: reason(result.payload), code };
  }
  const settings = settingsOf(result.payload);
  if (!settings) return { kind: 'failed', detail: '网页搜索设置响应格式不正确。' };
  return { kind: 'ok', settings };
}
