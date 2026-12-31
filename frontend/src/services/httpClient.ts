export type Failure = { kind: 'failed'; detail: string };
export type Unauthorized = { kind: 'unauthorized' };
export type HttpTransportFailure = Failure | Unauthorized;
export type HttpResponse = { response: Response; payload: unknown };
export type HttpTransportResult = HttpResponse | HttpTransportFailure;

/**
 * 统一的同源 JSON 请求封装：处理网络失败、AbortError 透传与 401/403 未授权语义。
 */
export async function sendJson(
  method: string,
  url: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<HttpTransportResult> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  return { response, payload };
}

export function isTransportFailure(value: HttpTransportResult): value is HttpTransportFailure {
  return (
    typeof value === 'object' &&
    value !== null &&
    ((value as { kind?: string }).kind === 'unauthorized' ||
      (value as { kind?: string }).kind === 'failed')
  );
}

export function responseErrorDetail(payload: unknown, fallback = 'http error'): string {
  if (typeof payload !== 'object' || payload === null) return fallback;
  const record = payload as Record<string, unknown>;
  if (typeof record.detail === 'string' && record.detail.trim()) return record.detail;
  if (typeof record.message === 'string' && record.message.trim()) return record.message;
  if (typeof record.error === 'string' && record.error.trim()) return record.error;
  return fallback;
}

export const numberOr = (value: unknown, fallback = 0) => (typeof value === 'number' ? value : fallback);
export const stringOr = (value: unknown, fallback = '') => (typeof value === 'string' ? value : fallback);

/** FastAPI detail may be a string or an object. Prefer it over a top-level message. */
export function responseMessage(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  const typed = (detail ?? payload ?? {}) as { message?: unknown };
  return stringOr(typed.message, 'http error');
}
