/**
 * Typed client for the retrieval-side settings families: 检索策略 / 向量 / 重排 /
 * Agentic 检索 / 项目 / 模型清单。
 *
 * 四条与后端一致的纪律：
 * - 密钥写入型：只发不回显；`clearApiKey` 是独立动作，不发就等于保留已存的那把；
 * - 相对权重：服务端只校验非负、有限、不全为 0 ⇒ 界面不写「合计 100%」；
 * - `context_budget_details` 的派生值是服务端当场算的，界面只读；
 * - Provider 的选项来自 `GET /story/model-settings/providers`；主模型与 Agentic 的模型清单
 *   分别走各自的服务端路由，复用相同的 Provider/模型能力元数据，不在前端写死品牌表。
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
  poolProviderId?: string;
  hasApiKey: boolean;
  credentialSource?: 'pool' | 'override' | 'env' | 'none';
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
  poolProviderId?: string;
  hasApiKey: boolean;
  credentialSource?: 'pool' | 'override' | 'env' | 'none';
  status: string;
  runtime: string;
  secretStorage: string;
}

export type LocalRagModelKind = 'embedding' | 'reranker';

export interface LocalRagModelStatus {
  kind: LocalRagModelKind;
  label: string;
  model: string;
  format: string;
  filename: string;
  sizeBytes: number;
  downloadedBytes: number;
  progress: number;
  status: 'not_downloaded' | 'partial' | 'downloading' | 'downloaded' | 'failed' | 'invalid';
  downloaded: boolean;
  running: boolean;
  port?: number | null;
  idleStopped?: boolean;
  error: string;
  runtimeError: string;
  serviceBaseUrl: string;
}

export interface LocalRagModelsStatus {
  engine: {
    available: boolean;
    message: string;
    binarySource?: 'bundled' | 'env' | 'path' | 'missing';
    hfEndpoint?: string;
    idleTimeoutSeconds?: number;
    runningCount?: number;
  };
  models: Record<LocalRagModelKind, LocalRagModelStatus>;
}

export interface AgenticRagSettings {
  scope: string;
  role: string;
  enabled: boolean;
  provider: string;
  baseUrl: string;
  model: string;
  reasoningEffort: string;
  reasoningEffortOptions: { value: string; label: string }[];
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

export interface SemanticRoutingSettings {
  scope: string;
  strategy: 'off' | 'rules_only' | 'rules_first' | 'decision_first';
  provider: 'typesafe' | 'command-code';
  providerLabel: string;
  baseUrl: string;
  model: string;
  contextWindowTokens: number | null;
  contextWindowSource: string;
  timeoutSeconds: number;
  hasApiKey: boolean;
  status: string;
  routingStatus: string;
  secretStorage: string;
  configuredToolRoutingMode: string;
  toolRoutingModeExplicit: boolean;
  toolRoutingMode: string;
  toolRoutingModeOverrideReason: string;
  providerCredentials: Record<string, { hasApiKey: boolean; secretStorage: string }>;
}

export interface ModelCatalog {
  status: string;
  provider: string;
  models: string[];
  source: string;
  metadataSource: string;
  modelMetadata?: Record<string, ModelMetadata>;
  reasoningEffortOptionsByModel?: Record<string, { value: string; label?: string }[]>;
  code?: string;
  message?: string;
}

export interface ModelMetadata {
  contextWindow: number | null;
  maxOutputTokens: number | null;
  contextWindowSource: string;
  metadataSource: string;
}

export interface ProviderOption {
  id: string;
  label: string;
  baseUrl: string;
  model: string;
}

export interface ProjectCounts {
  chapters: number;
  documents: number;
  conversations: number;
  entities: number;
  relationships: number;
  facts: number;
  threads: number;
}

export interface ProjectBlueprintOverview {
  bookAdopted: boolean;
  chaptersAdopted: number;
}

export interface StoryPublicationMetadata {
  title: string;
  author: string;
  description: string;
  language: string;
  cover_path: string;
}

export interface StoryProject {
  id: string;
  name: string;
  description: string;
  isImplicit: boolean;
  publication?: StoryPublicationMetadata;
  createdAt?: string;
  updatedAt?: string;
  counts?: ProjectCounts;
  blueprint?: ProjectBlueprintOverview;
  draftingCadenceMode?: DraftingCadenceMode;
}

export type DraftingCadenceMode = 'single_polish' | 'continuous_draft';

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

function reasoningEffortOptionsOf(value: unknown): { value: string; label: string }[] {
  if (!Array.isArray(value)) return [{ value: 'none', label: 'none' }];
  const options = value.flatMap((rawOption) => {
    if (!rawOption || typeof rawOption !== 'object' || Array.isArray(rawOption)) return [];
    const option = rawOption as Record<string, unknown>;
    if (typeof option.value !== 'string' || !option.value.trim()) return [];
    return [{
      value: option.value,
      label: typeof option.label === 'string' ? option.label : option.value,
    }];
  });
  return options.length ? options : [{ value: 'none', label: 'none' }];
}

function modelMetadataByModelOf(value: unknown): Record<string, ModelMetadata> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  const result: Record<string, ModelMetadata> = {};
  for (const [model, rawMetadata] of Object.entries(value as Record<string, unknown>)) {
    if (!model.trim() || !rawMetadata || typeof rawMetadata !== 'object' || Array.isArray(rawMetadata)) continue;
    const metadata = rawMetadata as Record<string, unknown>;
    const contextWindow = nullableNumber(metadata.context_window);
    const maxOutputTokens = nullableNumber(metadata.max_output_tokens);
    if (contextWindow === null && maxOutputTokens === null) continue;
    result[model] = {
      contextWindow,
      maxOutputTokens,
      contextWindowSource: stringOr(metadata.context_window_source),
      metadataSource: stringOr(metadata.metadata_source),
    };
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
  const source = body.credential_source;
  const credentialSource = source === 'pool' || source === 'override' || source === 'env' || source === 'none'
    ? source
    : 'none';
  return {
    scope: stringOr(body.scope, 'global'),
    provider: body.provider,
    baseUrl: stringOr(body.base_url),
    model: stringOr(body.model),
    timeoutSeconds: numberOr(body.timeout_seconds, 30),
    poolProviderId: stringOr(body.pool_provider_id),
    hasApiKey: body.has_api_key === true,
    credentialSource,
    status: stringOr(body.status, 'unconfigured'),
    runtime: stringOr(body.runtime, ''),
    dimensions: nullableNumber(body.dimensions),
    secretStorage: stringOr(body.secret_storage, 'process-memory'),
  };
}

function rerankerOf(payload: unknown): RerankerSettings | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || typeof body.provider !== 'string') return null;
  const source = body.credential_source;
  const credentialSource = source === 'pool' || source === 'override' || source === 'env' || source === 'none'
    ? source
    : 'none';
  return {
    scope: stringOr(body.scope, 'global'),
    provider: body.provider,
    baseUrl: stringOr(body.base_url),
    model: stringOr(body.model),
    timeoutSeconds: numberOr(body.timeout_seconds, 30),
    poolProviderId: stringOr(body.pool_provider_id),
    hasApiKey: body.has_api_key === true,
    credentialSource,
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
    reasoningEffort: stringOr(body.reasoning_effort, 'none'),
    reasoningEffortOptions: reasoningEffortOptionsOf(body.reasoning_effort_options),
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

function semanticRoutingOf(payload: unknown): SemanticRoutingSettings | null {
  const body = payload as Record<string, unknown> | null;
  if (!body || (body.provider !== 'typesafe' && body.provider !== 'command-code')) return null;
  const credentials = (body.provider_credentials ?? {}) as Record<string, Record<string, unknown>>;
  return {
    scope: stringOr(body.scope, 'global'),
    strategy: body.strategy === 'off' || body.strategy === 'rules_only' || body.strategy === 'decision_first'
      ? body.strategy
      : 'rules_first',
    provider: body.provider,
    providerLabel: stringOr(body.provider_label, body.provider === 'command-code' ? 'CommandCode' : 'TypeSafe'),
    baseUrl: stringOr(body.base_url),
    model: stringOr(body.model),
    contextWindowTokens: nullableNumber(body.context_window_tokens),
    contextWindowSource: stringOr(body.context_window_source, 'unknown'),
    timeoutSeconds: numberOr(body.timeout_seconds, 5),
    hasApiKey: body.has_api_key === true,
    status: stringOr(body.status, 'missing_api_key'),
    routingStatus: stringOr(body.routing_status, 'missing_api_key'),
    secretStorage: stringOr(body.secret_storage, 'none'),
    configuredToolRoutingMode: stringOr(body.configured_tool_routing_mode, 'shadow'),
    toolRoutingModeExplicit: body.tool_routing_mode_explicit === true,
    toolRoutingMode: stringOr(body.tool_routing_mode, 'shadow'),
    toolRoutingModeOverrideReason: stringOr(body.tool_routing_mode_override_reason, 'default'),
    providerCredentials: Object.fromEntries(
      Object.entries(credentials).map(([name, row]) => [
        name,
        { hasApiKey: row?.has_api_key === true, secretStorage: stringOr(row?.secret_storage, 'none') },
      ]),
    ),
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
  poolProviderId?: string;
};

function providerBody(patch: ProviderPatch): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (patch.provider !== undefined) body.provider = patch.provider;
  if (patch.baseUrl !== undefined) body.base_url = patch.baseUrl;
  if (patch.model !== undefined) body.model = patch.model;
  if (patch.timeoutSeconds !== undefined) body.timeout_seconds = patch.timeoutSeconds;
  if (patch.poolProviderId !== undefined) body.pool_provider_id = patch.poolProviderId;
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

function localRagModelsOf(payload: unknown): LocalRagModelsStatus | null {
  const body = payload as Record<string, unknown> | null;
  const engine = body?.engine as Record<string, unknown> | undefined;
  const models = body?.models as Record<string, unknown> | undefined;
  if (!engine || !models || typeof engine.available !== 'boolean') return null;
  const readModel = (kind: LocalRagModelKind): LocalRagModelStatus | null => {
    const value = models[kind] as Record<string, unknown> | undefined;
    if (!value || typeof value.kind !== 'string') return null;
    const statuses = ['not_downloaded', 'partial', 'downloading', 'downloaded', 'failed', 'invalid'] as const;
    const status = statuses.includes(value.status as (typeof statuses)[number])
      ? value.status as LocalRagModelStatus['status']
      : 'not_downloaded';
    return {
      kind,
      label: stringOr(value.label, kind),
      model: stringOr(value.model),
      format: stringOr(value.format),
      filename: stringOr(value.filename),
      sizeBytes: numberOr(value.size_bytes, 0),
      downloadedBytes: numberOr(value.downloaded_bytes, 0),
      progress: Math.max(0, Math.min(1, numberOr(value.progress, 0))),
      status,
      downloaded: value.downloaded === true,
      running: value.running === true,
      port: typeof value.port === 'number' ? value.port : null,
      idleStopped: value.idle_stopped === true,
      error: stringOr(value.error),
      runtimeError: stringOr(value.runtime_error),
      serviceBaseUrl: stringOr(value.service_base_url),
    };
  };
  const embedding = readModel('embedding');
  const reranker = readModel('reranker');
  if (!embedding || !reranker) return null;
  const rawSource = stringOr(engine.binary_source);
  const binarySource =
    rawSource === 'bundled' || rawSource === 'env' || rawSource === 'path' || rawSource === 'missing'
      ? rawSource
      : undefined;
  return {
    engine: {
      available: engine.available,
      message: stringOr(engine.message),
      binarySource,
      hfEndpoint: typeof engine.hf_endpoint === 'string' ? engine.hf_endpoint : undefined,
      idleTimeoutSeconds: typeof engine.idle_timeout_seconds === 'number' ? engine.idle_timeout_seconds : undefined,
      runningCount: typeof engine.running_count === 'number' ? engine.running_count : undefined,
    },
    models: { embedding, reranker },
  };
}

export async function fetchLocalRagModels(): Promise<
  { kind: 'ok'; status: LocalRagModelsStatus } | Unauthorized | Failure
> {
  const result = await send('GET', `${BASE}/local-rag-models`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: reason(result.payload) };
  const status = localRagModelsOf(result.payload);
  return status ? { kind: 'ok', status } : { kind: 'failed', detail: 'invalid model status' };
}

export async function startLocalRagModelDownload(kind: LocalRagModelKind): Promise<
  { kind: 'ok'; status: LocalRagModelsStatus } | Unauthorized | Failure
> {
  const result = await send('POST', `${BASE}/local-rag-models/${kind}/download`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: reason(result.payload) };
  const status = localRagModelsOf(result.payload);
  return status ? { kind: 'ok', status } : { kind: 'failed', detail: 'invalid model status' };
}

export async function startLocalRagModelService(kind: LocalRagModelKind): Promise<
  { kind: 'ok'; status: LocalRagModelsStatus } | Unauthorized | Failure
> {
  const result = await send('POST', `${BASE}/local-rag-models/${kind}/start`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: reason(result.payload) };
  const status = localRagModelsOf(result.payload);
  return status ? { kind: 'ok', status } : { kind: 'failed', detail: 'invalid model status' };
}

export async function stopLocalRagModelService(kind: LocalRagModelKind): Promise<
  { kind: 'ok'; status: LocalRagModelsStatus } | Unauthorized | Failure
> {
  const result = await send('POST', `${BASE}/local-rag-models/${kind}/stop`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: reason(result.payload) };
  const status = localRagModelsOf(result.payload);
  return status ? { kind: 'ok', status } : { kind: 'failed', detail: 'invalid model status' };
}

export async function importLocalRagModelFile(kind: LocalRagModelKind, file: File): Promise<
  { kind: 'ok'; status: LocalRagModelsStatus } | Unauthorized | Failure
> {
  const form = new FormData();
  form.append('file', file);
  let response: Response;
  try {
    response = await fetch(`${BASE}/local-rag-models/${kind}/import`, {
      method: 'POST',
      body: form,
      credentials: 'same-origin',
    });
  } catch (err) {
    return { kind: 'failed', detail: err instanceof Error ? err.message : String(err) };
  }
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (response.status === 401) return { kind: 'unauthorized' };
  if (!response.ok) return { kind: 'failed', detail: reason(payload) };
  const status = localRagModelsOf(payload);
  return status ? { kind: 'ok', status } : { kind: 'failed', detail: 'invalid model status' };
}

export async function updateLocalRagRuntimeSettings(patch: {
  hfEndpoint?: string;
  idleTimeoutSeconds?: number;
}): Promise<{ kind: 'ok'; status: LocalRagModelsStatus } | Unauthorized | Failure> {
  const body: Record<string, unknown> = {};
  if (patch.hfEndpoint !== undefined) body.hf_endpoint = patch.hfEndpoint;
  if (patch.idleTimeoutSeconds !== undefined) body.idle_timeout_seconds = patch.idleTimeoutSeconds;
  const result = await send('PATCH', `${BASE}/local-rag-models/runtime`, body);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: reason(result.payload) };
  const status = localRagModelsOf(result.payload);
  return status ? { kind: 'ok', status } : { kind: 'failed', detail: 'invalid model status' };
}

export async function stopAllLocalRagModels(): Promise<
  { kind: 'ok'; status: LocalRagModelsStatus } | Unauthorized | Failure
> {
  const result = await send('POST', `${BASE}/local-rag-models/stop-all`);
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: reason(result.payload) };
  const status = localRagModelsOf(result.payload);
  return status ? { kind: 'ok', status } : { kind: 'failed', detail: 'invalid model status' };
}

export const fetchAgenticRagSettings = (projectId: string) =>
  readSettings(projectId, `${BASE}/agentic-rag-settings`, agenticOf);

export function saveAgenticRagSettings(
  projectId: string,
  patch: ProviderPatch & {
    enabled?: boolean;
    reasoningEffort?: string;
    contextWindow?: number | null;
    defaultContextWindow?: number | null;
    maxOutputTokens?: number | null;
    contextWindowSource?: string;
    clearContextWindowOverride?: boolean;
  },
) {
  const body = providerBody(patch);
  if (patch.enabled !== undefined) body.enabled = patch.enabled;
  if (patch.reasoningEffort !== undefined) body.reasoning_effort = patch.reasoningEffort;
  if (patch.contextWindow !== undefined) body.context_window_override = patch.contextWindow;
  if (patch.defaultContextWindow !== undefined) body.context_window = patch.defaultContextWindow;
  if (patch.maxOutputTokens !== undefined) body.max_output_tokens = patch.maxOutputTokens;
  if (patch.contextWindowSource !== undefined) body.context_window_source = patch.contextWindowSource;
  if (patch.clearContextWindowOverride) body.clear_context_window_override = true;
  return writeSettings(projectId, `${BASE}/agentic-rag-settings`, body, agenticOf);
}

export const fetchSemanticRoutingSettings = (projectId: string) =>
  readSettings(projectId, `${BASE}/semantic-routing-settings`, semanticRoutingOf);

export function saveSemanticRoutingSettings(
  projectId: string,
  patch: {
    strategy: SemanticRoutingSettings['strategy'];
    provider?: SemanticRoutingSettings['provider'];
    model?: string;
    timeoutSeconds?: number;
    apiKey?: string;
    clearApiKey?: boolean;
  },
) {
  const body: Record<string, unknown> = { strategy: patch.strategy };
  if (patch.provider !== undefined) body.provider = patch.provider;
  if (patch.model !== undefined) body.model = patch.model;
  if (patch.timeoutSeconds !== undefined) body.timeout_seconds = patch.timeoutSeconds;
  if (patch.apiKey) body.api_key = patch.apiKey;
  if (patch.clearApiKey) body.clear_api_key = true;
  return writeSettings(projectId, `${BASE}/semantic-routing-settings`, body, semanticRoutingOf);
}

/**
 * Provider 与 Model 的真下拉选项。
 *
 * 服务端的 `status` 是这次查询自己的结论：`failed` 说的是「这个 provider 现在列不出模型」
 * （可能端点不可达），不是「没有模型」——两种情况都要照样把那句话带给作者。
 */
async function fetchModelCatalog(
  projectId: string,
  path: string,
  args: { provider?: string; baseUrl?: string; model?: string; apiKey?: string } = {},
): Promise<{ kind: 'ok'; catalog: ModelCatalog } | Refused | Unauthorized | Failure> {
  const body: Record<string, unknown> = {};
  if (args.provider !== undefined) body.provider = args.provider;
  if (args.baseUrl !== undefined) body.base_url = args.baseUrl;
  if (args.model !== undefined) body.model = args.model;
  if (args.apiKey) body.api_key = args.apiKey;
  const result = await send('POST', withProject(projectId, path), body);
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
      modelMetadata: modelMetadataByModelOf(payload.model_metadata),
      reasoningEffortOptionsByModel: reasoningEffortOptionsByModelOf(payload.reasoning_effort_options_by_model),
      code: typeof payload.code === 'string' ? payload.code : undefined,
      message: typeof payload.message === 'string' ? payload.message : undefined,
    },
  };
}

export const fetchAgenticRagModels = (
  projectId: string,
  args: { provider?: string; baseUrl?: string; model?: string; apiKey?: string } = {},
) => fetchModelCatalog(projectId, `${BASE}/agentic-rag-settings/models`, args);

export const fetchProviderModels = (
  projectId: string,
  args: { provider?: string; baseUrl?: string; model?: string; apiKey?: string } = {},
) => fetchModelCatalog(projectId, `${BASE}/model-settings/models`, args);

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
  const counts = body.counts && typeof body.counts === 'object'
    ? body.counts as Record<string, unknown>
    : null;
  const blueprint = body.blueprint && typeof body.blueprint === 'object'
    ? body.blueprint as Record<string, unknown>
    : null;
  const pub = body.publication && typeof body.publication === 'object'
    ? body.publication as Record<string, unknown>
    : null;
  return {
    id: body.id,
    name: stringOr(body.name),
    description: stringOr(body.description),
    isImplicit: body.is_implicit === true || body.is_implicit === 1,
    draftingCadenceMode: body.drafting_cadence_mode === 'continuous_draft' ? 'continuous_draft' : 'single_polish',
    publication: pub ? {
      title: stringOr(pub.title),
      author: stringOr(pub.author),
      description: stringOr(pub.description),
      language: stringOr(pub.language, 'zh-CN'),
      cover_path: stringOr(pub.cover_path),
    } : undefined,
    createdAt: stringOr(body.created_at) || undefined,
    updatedAt: stringOr(body.updated_at) || undefined,
    counts: counts ? {
      chapters: numberOr(counts.chapters, 0),
      documents: numberOr(counts.documents, 0),
      conversations: numberOr(counts.conversations, 0),
      entities: numberOr(counts.entities, 0),
      relationships: numberOr(counts.relationships, 0),
      facts: numberOr(counts.facts, 0),
      threads: numberOr(counts.threads, 0),
    } : undefined,
    blueprint: blueprint ? {
      bookAdopted: blueprint.book_adopted === true,
      chaptersAdopted: numberOr(blueprint.chapters_adopted, 0),
    } : undefined,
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

export function saveStoryProject(
  projectId: string,
  patch: {
    name?: string;
    description?: string;
    publication?: Partial<StoryPublicationMetadata>;
    draftingCadenceMode?: DraftingCadenceMode;
  },
) {
  const body: Record<string, unknown> = {};
  if (patch.name !== undefined) body.name = patch.name;
  if (patch.description !== undefined) body.description = patch.description;
  if (patch.publication !== undefined) body.publication = patch.publication;
  if (patch.draftingCadenceMode !== undefined) body.drafting_cadence_mode = patch.draftingCadenceMode;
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

// ── 索引状态 / 刷新（SV06 后端 + SV07 界面）─────────────────────────────────
// 状态是派生投影：只显示会影响动作的事实（本地加速/基础模式、待刷新/刷新中/无法核实）。
// 打开检索组只读一次状态，不建任务、不调用模型；刷新是作者动作，回执丢失先读原任务核对。

export type IndexPhase = 'missing' | 'dirty' | 'refreshing' | 'ready' | 'unavailable';
export type IndexBackend = 'python' | 'sqlite-vec';
export type IndexJobStatus =
  | 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled' | 'outcome_unknown';

export interface IndexStatus {
  projectId: string;
  phase: IndexPhase;
  backend: IndexBackend;
  backendReason: string | null;
  generationId: string | null;
  indexRevision: number;
  readyDocuments: number;
  dirtyDocuments: number;
  chunkCount: number;
  coverage: number;
  refreshJobId: string | null;
}

export interface IndexJob {
  projectId: string;
  jobId: string;
  status: IndexJobStatus;
  errorCode: string | null;
  errorMessage: string | null;
}

export type IndexStatusResult = { kind: 'ok'; status: IndexStatus } | Unauthorized | Failure;
export type IndexJobResult = { kind: 'ok'; job: IndexJob } | Refused | Unauthorized | Failure;

const INDEX_PHASES: readonly string[] = ['missing', 'dirty', 'refreshing', 'ready', 'unavailable'];
const INDEX_BACKENDS: readonly string[] = ['python', 'sqlite-vec'];
const INDEX_JOB_STATUSES: readonly string[] = [
  'queued', 'running', 'succeeded', 'failed', 'canceled', 'outcome_unknown',
];

function indexStatusOf(projectId: string, value: unknown): IndexStatus | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const body = value as Record<string, unknown>;
  // 缺项目身份、或身份不是这次请求的项目 ⇒ 伪成功，一律拒绝（切项目后旧响应不许写新项目）。
  if (stringOr(body.project_id) !== projectId) return null;
  const phase = stringOr(body.phase);
  const backend = stringOr(body.backend);
  if (!INDEX_PHASES.includes(phase) || !INDEX_BACKENDS.includes(backend)) return null;
  return {
    projectId,
    phase: phase as IndexPhase,
    backend: backend as IndexBackend,
    backendReason: typeof body.backend_reason === 'string' ? body.backend_reason : null,
    generationId: typeof body.generation_id === 'string' ? body.generation_id : null,
    indexRevision: numberOr(body.index_revision, 0),
    readyDocuments: numberOr(body.ready_documents, 0),
    dirtyDocuments: numberOr(body.dirty_documents, 0),
    chunkCount: numberOr(body.chunk_count, 0),
    coverage: numberOr(body.coverage, 0),
    refreshJobId: typeof body.refresh_job_id === 'string' ? body.refresh_job_id : null,
  };
}

function indexJobOf(projectId: string, value: unknown): IndexJob | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const body = value as Record<string, unknown>;
  if (stringOr(body.project_id) !== projectId) return null;
  const jobId = stringOr(body.job_id) || stringOr(body.id);
  const status = stringOr(body.status);
  // 不认识的 job 状态就是「无法核实」，绝不折算成成功或失败。
  if (!jobId || !INDEX_JOB_STATUSES.includes(status)) return null;
  const error = (body.error ?? null) as Record<string, unknown> | null;
  return {
    projectId,
    jobId,
    status: status as IndexJobStatus,
    errorCode: error && typeof error.code === 'string' ? error.code : null,
    errorMessage: error && typeof error.message === 'string' ? error.message : null,
  };
}

function refusedIndex(error: { response: Response; payload: unknown }) {
  const code = (error.payload as { detail?: { code?: string } } | null)?.detail?.code ?? 'index_rejected';
  return { kind: 'refused' as const, message: reason(error.payload), code };
}

/** 打开检索组只读一次索引状态：不建任务、不建索引、不调用模型。 */
export async function fetchIndexStatus(projectId: string): Promise<IndexStatusResult> {
  const result = await send('GET', withProject(projectId, `${BASE}/rag/index/status`));
  if (isTransport(result)) return result;
  if (!result.response.ok) return { kind: 'failed', detail: `http_${result.response.status}` };
  const status = indexStatusOf(projectId, result.payload);
  if (!status) return { kind: 'failed', detail: '索引状态响应缺项目身份或形状不认识' };
  return { kind: 'ok', status };
}

/** 作者显式刷新：默认只补变化（changed），也可以请求完整重建（full）。 */
export async function requestIndexRefresh(
  projectId: string,
  requestId: string,
  mode: 'changed' | 'full' = 'changed',
): Promise<IndexJobResult> {
  const result = await send('POST', withProject(projectId, `${BASE}/rag/index/refresh`), {
    request_id: requestId,
    mode,
  });
  if (isTransport(result)) return result;
  if (result.response.status >= 400) return refusedIndex(result);
  const job = indexJobOf(projectId, result.payload);
  if (!job) return { kind: 'failed', detail: '刷新入队响应缺任务身份' };
  return { kind: 'ok', job };
}

async function jobRequest(
  method: string,
  projectId: string,
  jobId: string,
  suffix = '',
  body?: Record<string, unknown>,
): Promise<IndexJobResult> {
  const result = await send(
    method,
    withProject(projectId, `${BASE}/jobs/${encodeURIComponent(jobId)}${suffix}`),
    body,
  );
  if (isTransport(result)) return result;
  if (result.response.status >= 400) return refusedIndex(result);
  const job = indexJobOf(projectId, result.payload);
  if (!job || job.jobId !== jobId) return { kind: 'failed', detail: '任务响应缺任务身份' };
  return { kind: 'ok', job };
}

/** 核对一个任务：回执丢失后先读原任务，不新发请求。 */
export const fetchIndexJob = (projectId: string, jobId: string) =>
  jobRequest('GET', projectId, jobId);

/** 执行一个已入队的刷新任务（服务端既有 worker 边界）。 */
export const runIndexJob = (projectId: string, jobId: string) =>
  jobRequest('POST', projectId, jobId, '/run', {});

/** 取消一个刷新任务。 */
export const cancelIndexJob = (projectId: string, jobId: string) =>
  jobRequest('POST', projectId, jobId, '/cancel');
