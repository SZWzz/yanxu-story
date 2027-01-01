import { responseMessage as reason, sendJson as send } from './httpClient';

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
  | { kind: 'unknown' }
  | { kind: 'refused'; message: string; code: string };

const SETTINGS_PATH = '/api/story/web-search-settings';

function settingsOf(payload: unknown): WebSearchSettings | null {
  const body = payload as Record<string, unknown> | null;
  const providers: WebSearchProvider[] = ['auto', 'tavily', 'exa', 'brave', 'searxng', 'duckduckgo'];
  if (!body || typeof body.provider !== 'string' || !providers.includes(body.provider as WebSearchProvider)) return null;
  if (typeof body.searxng_base_url !== 'string'
    || (body.provider_from_environment !== undefined && typeof body.provider_from_environment !== 'boolean')
    || (body.searxng_url_from_environment !== undefined && typeof body.searxng_url_from_environment !== 'boolean')) return null;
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
    searxngBaseUrl: body.searxng_base_url,
    providerFromEnvironment: body.provider_from_environment === true,
    searxngUrlFromEnvironment: body.searxng_url_from_environment === true,
    apiKeys,
  };
}

export async function fetchWebSearchSettings(): Promise<WebSearchSettingsResult> {
  const result = await send('GET', SETTINGS_PATH);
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

  const result = await send('PUT', SETTINGS_PATH, body);
  if ('kind' in result) return result.kind === 'failed' ? { kind: 'unknown' } : result;
  if (result.response.status === 408 || result.response.status >= 500) return { kind: 'unknown' };
  if (result.response.status >= 400) {
    const code = (result.payload as { detail?: { code?: string } } | null)?.detail?.code ?? 'web_search_settings_rejected';
    return { kind: 'refused', message: reason(result.payload), code };
  }
  const settings = settingsOf(result.payload);
  const url = patch.searxngBaseUrl?.trim().replace(/\/+$/, '');
  const saved = patch.apiKeyProvider && settings?.apiKeys[patch.apiKeyProvider].saved;
  if (!settings || (patch.provider !== undefined && patch.provider !== settings.provider)
    || (url !== undefined && url !== settings.searxngBaseUrl)
    || (patch.clearApiKey && saved !== false) || (patch.apiKey?.trim() && saved !== true)) {
    return { kind: 'unknown' };
  }
  return { kind: 'ok', settings };
}
