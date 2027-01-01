import { authorErrorDetail } from '../lib/authorLabels';
/**
 * Client for the signed official plugin market.
 *
 * The local engine talks to the market with the author's account token, verifies the
 * catalog signature, downloads and verifies the package, then installs it through the
 * normal plugin manager. The browser only sees this proxy.
 */

export interface MarketVersion {
  version: string;
  runtime?: 'python' | 'declarative';
  published_at?: string;
  min_app_version?: string;
  permissions?: string[];
  sha256?: string;
  size?: number;
  download_path?: string;
  changelog?: string;
  revoked?: boolean;
}

export interface MarketPlugin {
  id: string;
  runtime?: 'python' | 'declarative';
  name: string;
  summary?: { zh?: string; en?: string } | string;
  description?: string;
  categories?: string[];
  publisher?: string;
  publisher_fingerprint?: string;
  official?: boolean;
  versions?: MarketVersion[];
  installed?: boolean;
  installed_version?: string | null;
  enabled?: boolean | null;
}

export interface MarketCatalog {
  revision: string;
  generated_at: string;
  cached?: boolean;
  cached_at?: string;
  plugins: MarketPlugin[];
}

export type MarketResult =
  | { kind: 'ok'; catalog: MarketCatalog }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export interface MarketReview {
  id: string;
  name: string;
  version: string;
  publisher: string;
  trusted: boolean;
  fingerprint: string;
  runtime: 'python' | 'declarative';
  archiveSha256: string;
  permissions: string[];
}

export type MarketInstallResult =
  | { kind: 'ok'; installed: { id: string; version: string; fingerprint: string } }
  | { kind: 'review'; review: MarketReview }
  | { kind: 'unknown'; detail: string }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

function detailOf(payload: unknown, fallback: string): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === 'string' && message.trim()) return message;
  }
  return fallback;
}

export function marketSummary(plugin: MarketPlugin): string {
  if (typeof plugin.summary === 'string') return plugin.summary;
  return plugin.summary?.zh || plugin.summary?.en || plugin.description || '';
}

export function marketVersion(plugin: MarketPlugin): string {
  return firstInstallableVersion(plugin)?.version ?? '';
}

export function firstInstallableVersion(plugin: MarketPlugin): MarketVersion | null {
  if (!Array.isArray(plugin.versions)) return null;
  return plugin.versions.find((item) =>
    !item?.revoked && typeof item?.version === 'string' && item.version.trim(),
  ) ?? null;
}

function validMarketRow(item: MarketPlugin | null) {
  const optionalText = (value: unknown) => value == null || typeof value === 'string';
  const runtime = (value: unknown) => value == null || value === 'python' || value === 'declarative';
  return typeof item?.id === 'string' && item.id.trim() && typeof item.name === 'string' && item.name.trim()
    && optionalText(item.publisher) && optionalText(item.description) && optionalText(item.installed_version)
    && (optionalText(item.summary) || (item.summary && typeof item.summary === 'object'
      && !Array.isArray(item.summary) && optionalText(item.summary.zh) && optionalText(item.summary.en)))
    && runtime(item.runtime)
    && (item.versions == null || (Array.isArray(item.versions) && item.versions.every(row =>
      typeof row?.version === 'string' && row.version.trim() && runtime(row.runtime)
      && (row.revoked == null || typeof row.revoked === 'boolean'),
    )));
}

export async function fetchMarketplace(signal?: AbortSignal): Promise<MarketResult> {
  let response: Response;
  try {
    response = await fetch('/api/plugins/market', {
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
      signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: '本地服务没有响应。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload, `插件市场读取失败（${authorErrorDetail(`http_${response.status}`)}）。`) };
  const body = (payload ?? {}) as Record<string, unknown>;
  if (!Array.isArray(body.plugins) || !body.plugins.every(validMarketRow)
    || new Set(body.plugins.map(plugin => plugin.id)).size !== body.plugins.length) {
    return { kind: 'failed', detail: '无法读取插件市场的列表，请稍后刷新。' };
  }
  return {
    kind: 'ok',
    catalog: {
      revision: typeof body.revision === 'string' ? body.revision : '',
      generated_at: typeof body.generated_at === 'string' ? body.generated_at : '',
      cached: body.cached === true,
      cached_at: typeof body.cached_at === 'string' ? body.cached_at : '',
      plugins: body.plugins as MarketPlugin[],
    },
  };
}

export async function installMarketplacePlugin(
  id: string,
  version: string,
  trust: boolean,
  fingerprint?: string,
  archiveSha256?: string,
): Promise<MarketInstallResult> {
  if ((trust || fingerprint || archiveSha256) && (!fingerprint || !archiveSha256)) {
    return { kind: 'failed', detail: '缺少签名或安装包摘要，请重新核对插件。' };
  }
  const unknown = { kind: 'unknown', detail: '暂时无法确认是否安装成功，请核对最新插件列表。' } as const;
  let response: Response;
  try {
    response = await fetch('/api/plugins/market/install', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json', accept: 'application/json' },
      body: JSON.stringify({ id, version, trust, fingerprint, archive_sha256: archiveSha256 }),
    });
  } catch {
    return unknown;
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (response.status === 409) {
    const detail = (payload as { detail?: Record<string, unknown> } | null)?.detail;
    if (detail?.code === 'untrusted_publisher' || detail?.code === 'review_required') {
      const extra = detail.extra as Record<string, unknown> | undefined;
      if (typeof extra?.fingerprint !== 'string' || !extra.fingerprint.trim()
        || typeof extra.name !== 'string' || !extra.name.trim() || typeof extra.publisher !== 'string'
        || typeof extra.archive_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(extra.archive_sha256)
        || !Array.isArray(extra.permissions) || !extra.permissions.every(p => typeof p === 'string')
        || (extra.runtime !== 'python' && extra.runtime !== 'declarative')) {
        return { kind: 'failed', detail: '无法核对签名和权限，请重新读取插件。' };
      }
      return {
        kind: 'review',
        review: {
          id, version, name: extra.name, publisher: extra.publisher, trusted: detail.code === 'review_required',
          fingerprint: extra.fingerprint, runtime: extra.runtime, archiveSha256: extra.archive_sha256,
          permissions: extra.permissions,
        },
      };
    }
  }
  if (response.status >= 500 || response.status === 408) return unknown;
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload, `安装没有完成（${authorErrorDetail(`http_${response.status}`)}）。`) };
  const body = (payload ?? {}) as Record<string, unknown>;
  const installed = body.installed as Record<string, unknown> | undefined;
  if (installed?.id !== id || installed.version !== version
    || typeof installed.fingerprint !== 'string' || !installed.fingerprint
    || (fingerprint && installed.fingerprint !== fingerprint)) return unknown;
  return {
    kind: 'ok',
    installed: {
      id: installed.id,
      version: installed.version,
      fingerprint: installed.fingerprint,
    },
  };
}
