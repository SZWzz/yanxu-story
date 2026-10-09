/**
 * Typed client for the provider settings face (T18 第 3 步).
 *
 * Two rules the whole module exists for:
 * - the api key is **write-only**: nothing here can read it back, and saving without a
 *   key must not quietly drop the one already stored (`clearApiKey` is explicit);
 * - a connection test is only evidence about a real provider. The server answers with
 *   `simulated`, so a reply the caller supplied itself can never render as "connected".
 */

export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };
export type Refused = { kind: 'refused'; message: string; code: string };

export interface ModelSettings {
  provider: string;
  baseUrl: string;
  model: string;
  timeoutSeconds: number;
  contextWindow: number | null;
  contextWindowSource: string;
  reasoningEffort: string;
  effectiveReasoningEffort: string;
  reasoningEffortFallback: string | null;
  reasoningEffortOptions: { value: string; label: string }[];
  hasApiKey: boolean;
  secretStorage: string;
  status: string;
  scope: string;
}

export type SettingsResult = { kind: 'ok'; settings: ModelSettings } | Unauthorized | Failure;
export type SaveResult = SettingsResult | Refused;

export type ConnectionResult =
  /** A real provider answered. This is the only shape that may say 连接成功. */
  | { kind: 'connected'; provider: string; model: string }
  /** A reply was supplied by the caller: the wiring works, the provider was not proven. */
  | { kind: 'simulated' }
  /** The provider answered that it cannot serve this request, with its own code. */
  | { kind: 'unreachable'; code: string; message: string }
  | Unauthorized
  | Failure;

export interface ProviderTestOptions {
  provider: string;
  baseUrl: string;
  model: string;
  apiKey?: string;
  reasoningEffort?: string;
  timeoutSeconds?: number;
}

const SETTINGS_PATH = '/api/story/model-settings';

async function send(method: string, url: string, body?: unknown): Promise<
  { response: Response; payload: unknown } | Failure | Unauthorized
> {
  let response: Response;
  try {
    response = await fetch(url, {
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

function isTransport(value: unknown): value is Failure | Unauthorized {
  return (
    typeof value === 'object' &&
    value !== null &&
    ((value as Failure).kind === 'failed' || (value as Unauthorized).kind === 'unauthorized')
  );
}

function reason(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  const typed = (detail ?? payload ?? {}) as { message?: unknown };
  return typeof typed.message === 'string' ? typed.message : 'http error';
}

const EFFORT_FALLBACK = { value: 'none', label: 'none' };

/** The server owns the effort vocabulary (a provider/model may support less). */
function effortOptionsOf(value: unknown): { value: string; label: string }[] {
  if (!Array.isArray(value)) return [];
  const mapped = value
    .map((item) => {
      if (typeof item === 'string') return { value: item, label: item };
      const typed = (item ?? {}) as { value?: unknown; label?: unknown };
      const option = typeof typed.value === 'string' ? typed.value : '';
      const label = typeof typed.label === 'string' ? typed.label : option;
      return option ? { value: option, label } : null;
    })
    .filter((item): item is { value: string; label: string } => item !== null);
  return mapped.length > 0 ? mapped : [EFFORT_FALLBACK];
}

function settingsOf(payload: unknown): ModelSettings | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || typeof body.provider !== 'string' || typeof body.has_api_key !== 'boolean') return null;
  return {
    provider: body.provider,
    baseUrl: typeof body.base_url === 'string' ? body.base_url : '',
    model: typeof body.model === 'string' ? body.model : '',
    timeoutSeconds: typeof body.timeout_seconds === 'number' ? body.timeout_seconds : 30,
    contextWindow: typeof body.context_window === 'number' ? body.context_window : null,
    contextWindowSource: typeof body.context_window_source === 'string' ? body.context_window_source : '',
    reasoningEffort: typeof body.reasoning_effort === 'string' ? body.reasoning_effort : 'none',
    effectiveReasoningEffort:
      typeof body.effective_reasoning_effort === 'string' ? body.effective_reasoning_effort : 'none',
    reasoningEffortFallback:
      typeof body.reasoning_effort_fallback === 'string' ? body.reasoning_effort_fallback : null,
    reasoningEffortOptions: effortOptionsOf(body.reasoning_effort_options),
    hasApiKey: body.has_api_key === true,
    secretStorage: typeof body.secret_storage === 'string' ? body.secret_storage : 'none',
    status: typeof body.status === 'string' ? body.status : 'offline',
    scope: typeof body.scope === 'string' ? body.scope : 'global',
  };
}

const withProject = (projectId: string, path: string) => `${path}?project_id=${encodeURIComponent(projectId)}`;

export async function fetchModelSettings(projectId: string): Promise<SettingsResult> {
  const result = await send('GET', withProject(projectId, SETTINGS_PATH));
  if (isTransport(result)) return result;
  const settings = settingsOf(result.payload);
  if (!settings) return { kind: 'failed', detail: 'model-settings 响应形状不认识' };
  return { kind: 'ok', settings };
}

/**
 * Save provider settings. `apiKey` is only sent when the author typed one; keeping the
 * stored key requires sending nothing, and removing it requires `clearApiKey: true`.
 */
export async function saveModelSettings(
  projectId: string,
  patch: {
    provider?: string;
    baseUrl?: string;
    model?: string;
    timeoutSeconds?: number;
    contextWindow?: number | null;
    reasoningEffort?: string;
    apiKey?: string;
    clearApiKey?: boolean;
  },
): Promise<SaveResult> {
  const body: Record<string, unknown> = {};
  if (patch.provider !== undefined) body.provider = patch.provider;
  if (patch.baseUrl !== undefined) body.base_url = patch.baseUrl;
  if (patch.model !== undefined) body.model = patch.model;
  if (patch.timeoutSeconds !== undefined) body.timeout_seconds = patch.timeoutSeconds;
  if (patch.contextWindow !== undefined) {
    body.context_window_override = patch.contextWindow;
    if (patch.contextWindow === null) body.clear_context_window_override = true;
  }
  if (patch.reasoningEffort !== undefined) body.reasoning_effort = patch.reasoningEffort;
  if (patch.apiKey) body.api_key = patch.apiKey;
  if (patch.clearApiKey) body.clear_api_key = true;

  const result = await send('PUT', withProject(projectId, SETTINGS_PATH), body);
  if (isTransport(result)) return result;
  if (result.response.status >= 400) {
    const code = (result.payload as { detail?: { code?: string } } | null)?.detail?.code ?? 'settings_rejected';
    return { kind: 'refused', message: reason(result.payload), code };
  }
  const settings = settingsOf(result.payload);
  if (!settings) return { kind: 'failed', detail: 'model-settings 响应形状不认识' };
  return { kind: 'ok', settings };
}

/**
 * Ask the server to inspect the configured provider's model catalog. This check does not
 * send a prompt to the provider or generate billable text. The UI never sends
 * `fake_response`: a simulated reply is a test fixture, and the panel must not be able
 * to produce one by accident.
 */
export async function testConnection(
  projectId: string,
  options?: ProviderTestOptions,
): Promise<ConnectionResult> {
  const body: Record<string, unknown> = {};
  if (options) {
    body.provider = options.provider;
    body.base_url = options.baseUrl;
    body.model = options.model;
    if (options.apiKey?.trim()) body.api_key = options.apiKey.trim();
    if (options.reasoningEffort !== undefined) body.reasoning_effort = options.reasoningEffort;
    if (options.timeoutSeconds !== undefined) body.timeout_seconds = options.timeoutSeconds;
  }
  const result = await send('POST', withProject(projectId, '/api/story/ai/test'), body);
  if (isTransport(result)) return result;
  if (result.response.status >= 400) {
    // 服务器没有给出 code 时，也要把状态本身带出来：一个含糊的"设置不对"会盖掉真实故障。
    return { kind: 'unreachable', code: `http_${result.response.status}`, message: reason(result.payload) };
  }
  const responseBody = (result.payload ?? {}) as Record<string, unknown>;
  if (responseBody.simulated === true) return { kind: 'simulated' };
  if (responseBody.status === 'succeeded') {
    return {
      kind: 'connected',
      provider: typeof responseBody.provider === 'string' ? responseBody.provider : '',
      model: typeof responseBody.model === 'string' ? responseBody.model : '',
    };
  }
  return {
    kind: 'unreachable',
    code: typeof responseBody.code === 'string' ? responseBody.code : 'provider_unavailable',
    message: typeof responseBody.message === 'string' ? responseBody.message : 'provider connection failed',
  };
}
