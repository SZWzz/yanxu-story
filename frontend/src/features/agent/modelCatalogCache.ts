import { fetchProviderModels, type ModelCatalog, type ModelMetadata } from '../../services/retrieval';

const CACHE_VERSION = 2;
const CACHE_PREFIX = 'storyide.model-catalog.v2';
const MAX_CACHE_CHARS = 512_000;

export const MODEL_CATALOG_CACHE_TTL_MS = 6 * 60 * 60 * 1_000;

export interface CachedModelCatalog {
  catalog: ModelCatalog;
  savedAt: number;
}

function normalizeBaseUrl(baseUrl: string): string {
  return String(baseUrl || '').trim().replace(/\/+$/, '');
}

function keyFor(projectId: string, provider: string, baseUrl: string): string {
  return `${CACHE_PREFIX}:${encodeURIComponent(projectId)}:${encodeURIComponent(provider)}:${encodeURIComponent(normalizeBaseUrl(baseUrl))}`;
}

function storage(): Storage | null {
  try {
    return typeof window === 'undefined' ? null : window.localStorage;
  } catch {
    return null;
  }
}

function recordOf(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function modelMetadataOf(value: unknown): Record<string, ModelMetadata> | undefined {
  const source = recordOf(value);
  if (!source) return undefined;
  const result: Record<string, ModelMetadata> = {};
  for (const [model, raw] of Object.entries(source)) {
    const metadata = recordOf(raw);
    if (!model.trim() || !metadata) continue;
    const contextWindow = metadata.contextWindow;
    const maxOutputTokens = metadata.maxOutputTokens;
    if ((contextWindow !== null && typeof contextWindow !== 'number')
      || (maxOutputTokens !== null && typeof maxOutputTokens !== 'number')) continue;
    result[model] = {
      contextWindow,
      maxOutputTokens,
      contextWindowSource: typeof metadata.contextWindowSource === 'string' ? metadata.contextWindowSource : '',
      metadataSource: typeof metadata.metadataSource === 'string' ? metadata.metadataSource : '',
    };
  }
  return result;
}

function reasoningOptionsOf(value: unknown): ModelCatalog['reasoningEffortOptionsByModel'] | undefined {
  const source = recordOf(value);
  if (!source) return undefined;
  const result: NonNullable<ModelCatalog['reasoningEffortOptionsByModel']> = {};
  for (const [model, rawOptions] of Object.entries(source)) {
    if (!model.trim() || !Array.isArray(rawOptions)) continue;
    const options = rawOptions.flatMap((rawOption) => {
      const option = recordOf(rawOption);
      if (typeof option?.value !== 'string' || !option.value.trim()) return [];
      return [{
        value: option.value,
        ...(typeof option.label === 'string' ? { label: option.label } : {}),
      }];
    });
    if (options.length) result[model] = options;
  }
  return result;
}

function catalogOf(value: unknown): ModelCatalog | null {
  const candidate = recordOf(value);
  if (!candidate || typeof candidate.status !== 'string' || typeof candidate.provider !== 'string') return null;
  if (!Array.isArray(candidate.models) || candidate.models.length > 2_000) return null;
  const models = candidate.models.filter(
    (model): model is string => typeof model === 'string' && model.trim().length > 0 && model.length <= 512,
  );
  return {
    status: candidate.status,
    provider: candidate.provider,
    models,
    source: typeof candidate.source === 'string' ? candidate.source : '',
    metadataSource: typeof candidate.metadataSource === 'string' ? candidate.metadataSource : '',
    modelMetadata: modelMetadataOf(candidate.modelMetadata),
    reasoningEffortOptionsByModel: reasoningOptionsOf(candidate.reasoningEffortOptionsByModel),
    code: typeof candidate.code === 'string' ? candidate.code : undefined,
    message: typeof candidate.message === 'string' ? candidate.message : undefined,
  };
}

export function readModelCatalogCache(
  projectId: string,
  provider: string,
  baseUrl = '',
): CachedModelCatalog | null {
  const target = storage();
  if (!target) return null;
  const key = keyFor(projectId, provider, baseUrl);
  try {
    const raw = target.getItem(key);
    if (!raw || raw.length > MAX_CACHE_CHARS) return null;
    const parsed = recordOf(JSON.parse(raw));
    if (parsed?.version !== CACHE_VERSION || typeof parsed.savedAt !== 'number') return null;
    const catalog = catalogOf(parsed.catalog);
    if (!catalog || catalog.provider !== provider || !Number.isFinite(parsed.savedAt)) return null;
    return { catalog, savedAt: parsed.savedAt };
  } catch {
    return null;
  }
}

export function writeModelCatalogCache(
  projectId: string,
  provider: string,
  baseUrl: string,
  catalog: ModelCatalog,
): void {
  const target = storage();
  if (!target || catalog.provider !== provider) return;
  try {
    const safeCatalog: ModelCatalog = {
      status: catalog.status,
      provider: catalog.provider,
      models: catalog.models,
      source: '',
      metadataSource: '',
      modelMetadata: catalog.modelMetadata,
      reasoningEffortOptionsByModel: catalog.reasoningEffortOptionsByModel,
    };
    const value = JSON.stringify({ version: CACHE_VERSION, savedAt: Date.now(), catalog: safeCatalog });
    if (value.length > MAX_CACHE_CHARS) return;
    target.setItem(keyFor(projectId, provider, baseUrl), value);
  } catch {
    // Browsers may disable or fill local storage. The picker remains usable without its cache.
  }
}

export type ModelCatalogResult = Awaited<ReturnType<typeof fetchProviderModels>>;

const inFlight = new Map<string, Promise<ModelCatalogResult>>();

/**
 * Fetch the saved provider's catalog once per (project, provider, base URL).
 *
 * The picker and the composer's background prefetch share this promise, so opening
 * the picker while a prefetch is in flight never starts a second provider request.
 */
export function requestModelCatalog(
  projectId: string,
  provider: string,
  baseUrl: string,
): Promise<ModelCatalogResult> {
  const key = keyFor(projectId, provider, baseUrl);
  const existing = inFlight.get(key);
  if (existing) return existing;
  const task = fetchProviderModels(projectId)
    .then((result) => {
      if (result.kind === 'ok') writeModelCatalogCache(projectId, provider, baseUrl, result.catalog);
      return result;
    })
    .finally(() => {
      inFlight.delete(key);
    });
  inFlight.set(key, task);
  return task;
}

/** Warm the picker's cache after settings load so the first open is instant. */
export function prefetchModelCatalog(projectId: string, provider: string, baseUrl: string): void {
  const cached = readModelCatalogCache(projectId, provider, baseUrl);
  if (
    cached
    && cached.catalog.status !== 'failed'
    && Date.now() - cached.savedAt < MODEL_CATALOG_CACHE_TTL_MS
  ) {
    return;
  }
  void requestModelCatalog(projectId, provider, baseUrl).catch(() => {
    // Prefetch is best-effort; the picker reports its own failures when opened.
  });
}
