/**
 * Typed client for the retrieval-side settings families: 检索策略 / 向量 / 重排 /
 * Agentic 检索 / 项目 / 模型清单。
 *
 * 四条与后端一致的纪律：
 * - 密钥写入型：只发不回显；`clearApiKey` 是独立动作，不发就等于保留已存的那把；
 * - 相对权重：服务端只校验非负、有限、不全为 0 ⇒ 界面不写「合计 100%」；
 * - `context_budget_details` 的派生值是服务端当场算的，界面只读；
 * - Provider 的选项来自 `GET /story/model-settings/providers`；Model 的选项来自
 *   `POST /story/model-settings/models`，不在前端写死品牌表。
 */

export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };
export type Refused = { kind: 'refused'; message: string; code: string };

export type SettingsWriteResult<T> = { kind: 'ok'; settings: T } | Refused | Unauthorized | Failure;

export interface RetrievalSettings {
  scope: string;
  enabled: boolean;
  maxResults: number;
  includeStoryData: boolean;
  retrievalMode: string;
  indexScope: string;
  cjkSupport: boolean;
  weights: { lexical: number; dense: number; graph: number };
}

export interface EmbeddingSettings {
  scope: string;
  provider: string;
  baseUrl: string;
  model: string;
  timeoutSeconds: number;
  hasApiKey: boolean;
  status: string;
  runtime: string;
  dimensions: number | null;
  secretStorage: string;
}

export interface RerankerSettings {
  scope: string;
  provider: string;
  baseUrl: string;
  model: string;
  timeoutSeconds: number;
  hasApiKey: boolean;
  status: string;
  runtime: string;
  secretStorage: string;
}

export interface AgenticRagSettings {
  scope: string;
  role: string;
  enabled: boolean;
  provider: string;
  baseUrl: string;
  model: string;
  timeoutSeconds: number;
  contextWindow: number | null;
  maxOutputTokens: number | null;
  /** 服务端当场算的三行；null 表示没有窗口就报不出有效输入。 */
  effectiveInputTokens: number | null;
  effectiveOutputTokens: number | null;
  effectiveInputChars: number | null;
  contextWindowSource: string;
  hasApiKey: boolean;
  status: string;
  secretStorage: string;
  providerCredentials: Record<string, { hasApiKey: boolean; secretStorage: string }>;
  maxRounds: number;
}

export interface ModelCatalog {
  status: string;
  provider: string;
  models: string[];
  source: string;
  metadataSource: string;
  reasoningEffortOptionsByModel?: Record<string, { value: string; label?: string }[]>;
  code?: string;
  message?: string;
}

export interface ProviderOption {
  id: string;
  label: string;
  baseUrl: string;
  model: string;
}

export interface StoryProject {
  id: string;
  name: string;
  description: string;
  isImplicit: boolean;
}

const BASE = '/api/story';

async function send(
  method: string,
  url: string,
  body?: unknown,
): Promise<{ response: Response; payload: unknown } | Failure | Unauthorized> {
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

const withProject = (projectId: string, path: string) => `${path}?project_id=${encodeURIComponent(projectId)}`;
const numberOr = (value: unknown, fallback: number) => (typeof value === 'number' ? value : fallback);
const stringOr = (value: unknown, fallback = '') => (typeof value === 'string' ? value : fallback);
const nullableNumber = (value: unknown) => (typeof value === 'number' ? value : null);

function reasoningEffortOptionsByModelOf(value: unknown): Record<string, { value: string; label?: string }[]> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  const result: Record<string, { value: string; label?: string }[]> = {};
  for (const [model, rawOptions] of Object.entries(value as Record<string, unknown>)) {
    if (!model.trim() || !Array.isArray(rawOptions)) continue;
    const options = rawOptions.flatMap((rawOption) => {
      if (!rawOption || typeof rawOption !== 'object' || Array.isArray(rawOption)) return [];
      const option = rawOption as Record<string, unknown>;
      if (typeof option.value !== 'string' || !option.value.trim()) return [];
      return [{
        value: option.value,
        ...(typeof option.label === 'string' ? { label: option.label } : {}),
      }];
    });
    if (options.length) result[model] = options;
  }
  return result;
}

function retrievalOf(payload: unknown): RetrievalSettings | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || typeof body.enabled !== 'boolean') return null;
  const weights = (body.weights ?? {}) as Record<string, unknown>;
  return {
    scope: stringOr(body.scope, 'global'),
    enabled: body.enabled,
    maxResults: numberOr(body.max_results, 20),
    includeStoryData: body.include_story_data === true,
    retrievalMode: stringOr(body.retrieval_mode, 'hybrid'),
    indexScope: stringOr(body.index_scope, ''),
    cjkSupport: body.cjk_support === true,
    weights: {
      lexical: numberOr(weights.lexical, 0),
      dense: numberOr(weights.dense, 0),
      graph: numberOr(weights.graph, 0),
    },
  };
}

function embeddingOf(payload: unknown): EmbeddingSettings | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || typeof body.provider !== 'string') return null;
  return {
    scope: stringOr(body.scope, 'global'),
    provider: body.provider,
    baseUrl: stringOr(body.base_url),
    model: stringOr(body.model),
    timeoutSeconds: numberOr(body.timeout_seconds, 30),
    hasApiKey: body.has_api_key === true,
    status: stringOr(body.status, 'unconfigured'),
    runtime: stringOr(body.runtime, ''),
    dimensions: nullableNumber(body.dimensions),
    secretStorage: stringOr(body.secret_storage, 'process-memory'),
  };
}

function rerankerOf(payload: unknown): RerankerSettings | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || typeof body.provider !== 'string') return null;
  return {
    scope: stringOr(body.scope, 'global'),
    provider: body.provider,
    baseUrl: stringOr(body.base_url),
    model: stringOr(body.model),
    timeoutSeconds: numberOr(body.timeout_seconds, 30),
    hasApiKey: body.has_api_key === true,
    status: stringOr(body.status, 'unconfigured'),
    runtime: stringOr(body.runtime, ''),
    secretStorage: stringOr(body.secret_storage, 'process-memory'),
  };
}

function agenticOf(payload: unknown): AgenticRagSettings | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || typeof body.provider !== 'string') return null;
  const credentials = (body.provider_credentials ?? {}) as Record<string, Record<string, unknown>>;
  return {
    scope: stringOr(body.scope, 'global'),
    role: stringOr(body.role, 'agentic_rag'),
    enabled: body.enabled === true,
    provider: body.provider,
    baseUrl: stringOr(body.base_url),
    model: stringOr(body.model),
    timeoutSeconds: numberOr(body.timeout_seconds, 15),
    contextWindow: nullableNumber(body.context_window),
    maxOutputTokens: nullableNumber(body.max_output_tokens),
    effectiveInputTokens: nullableNumber(body.effective_input_tokens),
    effectiveOutputTokens: nullableNumber(body.effective_output_tokens),
    effectiveInputChars: nullableNumber(body.effective_input_chars),
    contextWindowSource: stringOr(body.context_window_source),
    hasApiKey: body.has_api_key === true,
    status: stringOr(body.status, 'unconfigured'),
    secretStorage: stringOr(body.secret_storage, 'process-memory'),
    providerCredentials: Object.fromEntries(
      Object.entries(credentials).map(([name, row]) => [
        name,
        { hasApiKey: row?.has_api_key === true, secretStorage: stringOr(row?.secret_storage, '') },
      ]),
    ),
    maxRounds: numberOr(body.max_rounds, 2),
  };
}

async function readSettings<T>(
  projectId: string,
  path: string,
  parse: (payload: unknown) => T | null,
): Promise<{ kind: 'ok'; settings: T } | Unauthorized | Failure> {
  const result = await send('GET', withProject(projectId, path));
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const settings = parse(result.payload);
  if (!settings) return { kind: 'failed', detail: `${path} 响应形状不认识` };
  return { kind: 'ok', settings };
}

async function writeSettings<T>(
  projectId: string,
  path: string,
  body: Record<string, unknown>,
  parse: (payload: unknown) => T | null,
): Promise<SettingsWriteResult<T>> {
  const result = await send('PUT', withProject(projectId, path), body);
  if (isTransport(result)) return result;
  if (result.response.status >= 400) {
    const code = (result.payload as { detail?: { code?: string } } | null)?.detail?.code ?? 'settings_rejected';
    return { kind: 'refused', message: reason(result.payload), code };
  }
  const settings = parse(result.payload);
  if (!settings) return { kind: 'failed', detail: `${path} 响应形状不认识` };
  return { kind: 'ok', settings };
}

export const fetchRetrievalSettings = (projectId: string) =>
  readSettings(projectId, `${BASE}/rag-settings`, retrievalOf);

export function saveRetrievalSettings(
  projectId: string,
  patch: {
    enabled?: boolean;
    maxResults?: number;
    includeStoryData?: boolean;
    retrievalMode?: string;
    lexicalWeight?: number;
    denseWeight?: number;
    graphWeight?: number;
  },
) {
  const body: Record<string, unknown> = {};
  if (patch.enabled !== undefined) body.enabled = patch.enabled;
  if (patch.maxResults !== undefined) body.max_results = patch.maxResults;
  if (patch.includeStoryData !== undefined) body.include_story_data = patch.includeStoryData;
  if (patch.retrievalMode !== undefined) body.retrieval_mode = patch.retrievalMode;
  if (patch.lexicalWeight !== undefined) body.lexical_weight = patch.lexicalWeight;
  if (patch.denseWeight !== undefined) body.dense_weight = patch.denseWeight;
  if (patch.graphWeight !== undefined) body.graph_weight = patch.graphWeight;
  return writeSettings(projectId, `${BASE}/rag-settings`, body, retrievalOf);
}

export type ProviderPatch = {
  provider?: string;
  baseUrl?: string;
  model?: string;
  apiKey?: string;
  clearApiKey?: boolean;
  timeoutSeconds?: number;
};

function providerBody(patch: ProviderPatch): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (patch.provider !== undefined) body.provider = patch.provider;
  if (patch.baseUrl !== undefined) body.base_url = patch.baseUrl;
  if (patch.model !== undefined) body.model = patch.model;
  if (patch.timeoutSeconds !== undefined) body.timeout_seconds = patch.timeoutSeconds;
  if (patch.apiKey) body.api_key = patch.apiKey;
  if (patch.clearApiKey) body.clear_api_key = true;
  return body;
}

export const fetchEmbeddingSettings = (projectId: string) =>
  readSettings(projectId, `${BASE}/embedding-settings`, embeddingOf);

export const saveEmbeddingSettings = (projectId: string, patch: ProviderPatch) =>
  writeSettings(projectId, `${BASE}/embedding-settings`, providerBody(patch), embeddingOf);

export const fetchRerankerSettings = (projectId: string) =>
  readSettings(projectId, `${BASE}/reranker-settings`, rerankerOf);

export const saveRerankerSettings = (projectId: string, patch: ProviderPatch) =>
  writeSettings(projectId, `${BASE}/reranker-settings`, providerBody(patch), rerankerOf);

export const fetchAgenticRagSettings = (projectId: string) =>
  readSettings(projectId, `${BASE}/agentic-rag-settings`, agenticOf);

export function saveAgenticRagSettings(
  projectId: string,
  patch: ProviderPatch & {
    enabled?: boolean;
    contextWindow?: number | null;
    maxOutputTokens?: number | null;
    clearContextWindowOverride?: boolean;
  },
) {
  const body = providerBody(patch);
  if (patch.enabled !== undefined) body.enabled = patch.enabled;
  if (patch.contextWindow !== undefined) body.context_window_override = patch.contextWindow;
  if (patch.maxOutputTokens !== undefined) body.max_output_tokens = patch.maxOutputTokens;
  if (patch.clearContextWindowOverride) body.clear_context_window_override = true;
  return writeSettings(projectId, `${BASE}/agentic-rag-settings`, body, agenticOf);
}

/**
 * Provider 与 Model 的真下拉选项。
 *
 * 服务端的 `status` 是这次查询自己的结论：`failed` 说的是「这个 provider 现在列不出模型」
 * （可能端点不可达），不是「没有模型」——两种情况都要照样把那句话带给作者。
 */
export async function fetchProviderModels(
  projectId: string,
  args: { provider?: string; baseUrl?: string; model?: string; apiKey?: string } = {},
): Promise<{ kind: 'ok'; catalog: ModelCatalog } | Refused | Unauthorized | Failure> {
  const body: Record<string, unknown> = {};
  if (args.provider !== undefined) body.provider = args.provider;
  if (args.baseUrl !== undefined) body.base_url = args.baseUrl;
  if (args.model !== undefined) body.model = args.model;
  if (args.apiKey) body.api_key = args.apiKey;
  const result = await send('POST', withProject(projectId, `${BASE}/model-settings/models`), body);
  if (isTransport(result)) return result;
  if (result.response.status >= 400) {
    const code = (result.payload as { detail?: { code?: string } } | null)?.detail?.code ?? 'models_rejected';
    return { kind: 'refused', message: reason(result.payload), code };
  }
  const payload = (result.payload ?? {}) as Record<string, unknown>;
  const models = Array.isArray(payload.models)
    ? payload.models.filter((row): row is string => typeof row === 'string')
    : [];
  return {
    kind: 'ok',
    catalog: {
      status: stringOr(payload.status, 'failed'),
      provider: stringOr(payload.provider),
      models,
      source: stringOr(payload.source),
      metadataSource: stringOr(payload.metadata_source),
      reasoningEffortOptionsByModel: reasoningEffortOptionsByModelOf(payload.reasoning_effort_options_by_model),
      code: typeof payload.code === 'string' ? payload.code : undefined,
      message: typeof payload.message === 'string' ? payload.message : undefined,
    },
  };
}

export async function fetchProviderOptions(
  projectId: string,
): Promise<{ kind: 'ok'; providers: ProviderOption[] } | Unauthorized | Failure> {
  const result = await send('GET', withProject(projectId, `${BASE}/model-settings/providers`));
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const payload = (result.payload ?? {}) as Record<string, unknown>;
  if (!Array.isArray(payload.providers)) return { kind: 'failed', detail: 'Provider 清单响应形状不认识' };
  const providers = payload.providers
    .map((row) => {
      const option = (row ?? {}) as Record<string, unknown>;
      return typeof option.id === 'string' && typeof option.label === 'string'
        ? {
            id: option.id,
            label: option.label,
            baseUrl: stringOr(option.base_url),
            model: stringOr(option.model),
          }
        : null;
    })
    .filter((row): row is ProviderOption => row !== null);
  if (providers.length === 0) return { kind: 'failed', detail: 'Provider 清单为空' };
  return { kind: 'ok', providers };
}

function projectOf(payload: unknown): StoryProject | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || typeof body.id !== 'string') return null;
  return {
    id: body.id,
    name: stringOr(body.name),
    description: stringOr(body.description),
    isImplicit: body.is_implicit === true || body.is_implicit === 1,
  };
}

export async function fetchStoryProject(
  projectId: string,
): Promise<{ kind: 'ok'; project: StoryProject } | Unauthorized | Failure> {
  const result = await send('GET', withProject(projectId, `${BASE}/project`));
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const project = projectOf(result.payload);
  if (!project) return { kind: 'failed', detail: 'project 响应缺少 id' };
  return { kind: 'ok', project };
}

export function saveStoryProject(projectId: string, patch: { name?: string; description?: string }) {
  const body: Record<string, unknown> = {};
  if (patch.name !== undefined) body.name = patch.name;
  if (patch.description !== undefined) body.description = patch.description;
  return writeSettings(projectId, `${BASE}/project`, body, projectOf);
}

/* ------------------------------------------------------------------ *
 * 检索试跑（Figma 210）：拿一句话跑一次现在的设置，看它到底取回了什么。
 * 判据来自服务端那份 trace —— 界面只负责把条数与档位画出来，不自己数。
 * ------------------------------------------------------------------ */

export interface RetrievalTrial {
  providerStatus: string;
  retrievalMode: string;
  reranker: { status: string; reason?: string };
  index: { status: string; chunkCount: number };
  trace: { mode: string; status: string };
  manuscripts: { count: number; sample: string };
  storyRecords: { count: number; samples: string[] };
  graphRecords: { count: number; samples: string[] };
}

function trialOf(payload: unknown): RetrievalTrial | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || !Array.isArray(body.results)) return null;
  const rows = (value: unknown) => (Array.isArray(value) ? value : []);
  const firstText = (row: unknown) => {
    const typed = (row ?? {}) as Record<string, unknown>;
    return stringOr(typed.text ?? typed.excerpt ?? typed.summary ?? typed.label);
  };
  const labelOf = (row: unknown) => {
    const typed = (row ?? {}) as Record<string, unknown>;
    return stringOr(typed.label ?? typed.title ?? typed.id);
  };
  const story = rows(body.story_results);
  const graph = rows(body.graph_results);
  return {
    providerStatus: stringOr(body.provider_status, 'unknown'),
    retrievalMode: stringOr(body.retrieval_mode, 'hybrid'),
    reranker: {
      status: stringOr((body.reranker as Record<string, unknown> | undefined)?.status, 'unknown'),
      reason: stringOr((body.reranker as Record<string, unknown> | undefined)?.reason),
    },
    index: {
      status: stringOr((body.index as Record<string, unknown> | undefined)?.status, 'unknown'),
      chunkCount: numberOr((body.index as Record<string, unknown> | undefined)?.chunk_count, 0),
    },
    trace: {
      mode: stringOr((body.trace as Record<string, unknown> | undefined)?.mode, ''),
      status: stringOr((body.trace as Record<string, unknown> | undefined)?.status, ''),
    },
    manuscripts: { count: rows(body.results).length, sample: firstText(rows(body.results)[0]) },
    storyRecords: { count: story.length, samples: story.slice(0, 4).map(labelOf).filter(Boolean) },
    graphRecords: { count: graph.length, samples: graph.slice(0, 4).map(labelOf).filter(Boolean) },
  };
}

/** 一次试跑：只读，不写任何设置、不改索引。 */
export async function runRetrievalTrial(
  projectId: string,
  query: string,
): Promise<{ kind: 'ok'; trial: RetrievalTrial } | Unauthorized | Failure> {
  const result = await send(
    'GET',
    withProject(projectId, `${BASE}/rag/search?q=${encodeURIComponent(query)}&limit=20`),
  );
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const trial = trialOf(result.payload);
  if (!trial) return { kind: 'failed', detail: 'rag/search 响应缺少 results' };
  return { kind: 'ok', trial };
}
