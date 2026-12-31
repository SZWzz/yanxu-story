import {
  isTransportFailure,
  numberOr,
  responseMessage,
  sendJson,
  stringOr,
  type HttpTransportFailure,
} from './httpClient';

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

type LocalModelResult = { kind: 'ok'; status: LocalRagModelsStatus } | HttpTransportFailure;

const BASE = '/api/story/local-rag-models';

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

function modelResult(response: Response, payload: unknown): LocalModelResult {
  if (!response.ok) return { kind: 'failed', detail: responseMessage(payload) };
  const status = localRagModelsOf(payload);
  return status ? { kind: 'ok', status } : { kind: 'failed', detail: 'invalid model status' };
}

async function request(method: 'GET' | 'POST' | 'PATCH', path: string, body?: unknown): Promise<LocalModelResult> {
  const result = await sendJson(method, path, body);
  if (isTransportFailure(result)) return result;
  return modelResult(result.response, result.payload);
}

export const fetchLocalRagModels = () => request('GET', BASE);

export const startLocalRagModelDownload = (kind: LocalRagModelKind) =>
  request('POST', `${BASE}/${kind}/download`);

export const startLocalRagModelService = (kind: LocalRagModelKind) =>
  request('POST', `${BASE}/${kind}/start`);

export const stopLocalRagModelService = (kind: LocalRagModelKind) =>
  request('POST', `${BASE}/${kind}/stop`);

export const stopAllLocalRagModels = () => request('POST', `${BASE}/stop-all`);

export async function importLocalRagModelFile(kind: LocalRagModelKind, file: File): Promise<LocalModelResult> {
  const form = new FormData();
  form.append('file', file);
  let response: Response;
  try {
    response = await fetch(`${BASE}/${kind}/import`, {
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
  return modelResult(response, payload);
}

export async function updateLocalRagRuntimeSettings(patch: {
  hfEndpoint?: string;
  idleTimeoutSeconds?: number;
}): Promise<LocalModelResult> {
  const body: Record<string, unknown> = {};
  if (patch.hfEndpoint !== undefined) body.hf_endpoint = patch.hfEndpoint;
  if (patch.idleTimeoutSeconds !== undefined) body.idle_timeout_seconds = patch.idleTimeoutSeconds;
  return request('PATCH', `${BASE}/runtime`, body);
}
