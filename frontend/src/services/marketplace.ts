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

export type MarketInstallResult =
  | { kind: 'ok'; installed: { id: string; version: string; fingerprint: string } }
  | { kind: 'untrusted'; publisher: string; fingerprint: string }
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
  return plugin.versions?.[0]?.version || '';
}

export function firstInstallableVersion(plugin: MarketPlugin): MarketVersion | null {
  return (plugin.versions || []).find((version) => !version.revoked) || null;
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
  if (!Array.isArray(body.plugins)) return { kind: 'failed', detail: '无法读取插件市场的列表，请稍后刷新。' };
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
): Promise<MarketInstallResult> {
  let response: Response;
  try {
    response = await fetch('/api/plugins/market/install', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json', accept: 'application/json' },
      body: JSON.stringify({ id, version, trust }),
    });
  } catch {
    return { kind: 'failed', detail: '本地服务没有响应。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (response.status === 409) {
    const detail = (payload as { detail?: Record<string, unknown> } | null)?.detail;
    if (detail?.code === 'untrusted_publisher') {
      const extra = detail.extra as Record<string, unknown> | undefined;
      return {
        kind: 'untrusted',
        publisher: typeof extra?.publisher === 'string' ? extra.publisher : '',
        fingerprint: typeof extra?.fingerprint === 'string' ? extra.fingerprint : '',
      };
    }
  }
  if (!response.ok) return { kind: 'failed', detail: detailOf(payload, `安装没有完成（${authorErrorDetail(`http_${response.status}`)}）。`) };
  const body = (payload ?? {}) as Record<string, unknown>;
  const installed = body.installed as Record<string, unknown> | undefined;
  if (!installed || typeof installed.id !== 'string' || typeof installed.version !== 'string') {
    return { kind: 'failed', detail: '暂时无法确认是否安装成功，请刷新插件列表核对。' };
  }
  return {
    kind: 'ok',
    installed: {
      id: installed.id,
      version: installed.version,
      fingerprint: typeof installed.fingerprint === 'string' ? installed.fingerprint : '',
    },
  };
}
