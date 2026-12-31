import { isTransportFailure, sendJson, type Failure, type Unauthorized } from '../httpClient';

type Code = { code?: unknown; message?: unknown };

export function codes(body: unknown): { code: string; detail: string } {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return { code: detail, detail };
  const typed = (detail ?? {}) as Code;
  return {
    code: typeof typed.code === 'string' ? typed.code : 'unknown_code',
    detail: typeof typed.message === 'string' ? typed.message : 'http error',
  };
}

export function query(projectId: string, extra: Record<string, string | number | undefined> = {}) {
  const parts = [`project_id=${encodeURIComponent(projectId)}`];
  for (const [key, value] of Object.entries(extra)) {
    if (value === undefined || value === '') continue;
    parts.push(`${key}=${encodeURIComponent(String(value))}`);
  }
  return parts.join('&');
}

export async function send(
  method: string,
  url: string,
  init: { body?: unknown; signal?: AbortSignal; timeoutMs?: number } = {},
): Promise<{ response: Response; body: unknown } | Failure | Unauthorized> {
  const timeoutController =
    Number.isFinite(init.timeoutMs) && Number(init.timeoutMs) > 0 ? new AbortController() : null;
  let timedOut = false;
  let timeoutId: ReturnType<typeof setTimeout> | undefined;
  let removeCallerAbort: (() => void) | undefined;
  if (timeoutController && init.signal) {
    const forwardAbort = () => timeoutController.abort(init.signal?.reason);
    if (init.signal.aborted) forwardAbort();
    else {
      init.signal.addEventListener('abort', forwardAbort, { once: true });
      removeCallerAbort = () => init.signal?.removeEventListener('abort', forwardAbort);
    }
  }
  if (timeoutController) {
    timeoutId = setTimeout(() => {
      timedOut = true;
      timeoutController.abort();
    }, Number(init.timeoutMs));
  }
  try {
    const result = await sendJson(method, url, init.body, timeoutController?.signal ?? init.signal);
    if (isTransportFailure(result)) return result;
    return { response: result.response, body: result.payload };
  } catch (error) {
    if (timedOut) return { kind: 'failed', detail: 'network' };
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  } finally {
    if (timeoutId !== undefined) clearTimeout(timeoutId);
    removeCallerAbort?.();
  }
}

export const AGENT_REQUEST_TIMEOUT_MS = 30_000;

export function isFailure(value: unknown): value is Failure {
  return typeof value === 'object' && value !== null && (value as Failure).kind === 'failed';
}
export function isUnauthorized(value: unknown): value is Unauthorized {
  return typeof value === 'object' && value !== null && (value as Unauthorized).kind === 'unauthorized';
}

export type AgentSendResult = Awaited<ReturnType<typeof send>>;
