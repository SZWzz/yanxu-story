import type { Failure, Unauthorized, UnknownOutcome } from './storyTypes';

export type { Failure, Unauthorized, UnknownOutcome };

export const STORY_ENDPOINT = '/api/story';

export { isTransportFailure as isTransport, sendJson as send } from './httpClient';
export type { HttpResponse, HttpTransportFailure, HttpTransportResult } from './httpClient';

import {
  isTransportFailure,
  responseErrorDetail,
  type HttpResponse,
  type HttpTransportResult,
} from './httpClient';
import type { Refused, StoryDocumentSync, WriteResult } from './storyTypes';

export function detailOf(payload: unknown): string {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (detail && typeof detail === 'object') return responseErrorDetail(detail);
  return 'http error';
}

export function refusalCodeOf(payload: unknown): string | undefined {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (!detail || typeof detail !== 'object') return undefined;
  const code = (detail as { code?: unknown }).code;
  return typeof code === 'string' ? code : undefined;
}

export function refused(result: HttpResponse, allowed: number[]): Refused | null {
  return allowed.includes(result.response.status)
    ? { kind: 'refused', message: detailOf(result.payload) }
    : null;
}

export function unknownWriteOutcome(result: HttpTransportResult): UnknownOutcome | null {
  if (isTransportFailure(result)) {
    return result.kind === 'failed' ? { kind: 'unknown-outcome', detail: result.detail } : null;
  }
  return result.response.status >= 500
    ? { kind: 'unknown-outcome', detail: `http_${result.response.status}` }
    : null;
}

export const storyQuery = (projectId: string, extra: Record<string, string | number | undefined>) => {
  const parts = [`project_id=${encodeURIComponent(projectId)}`];
  for (const [key, value] of Object.entries(extra)) {
    if (value === undefined || value === '') continue;
    parts.push(`${key}=${encodeURIComponent(String(value))}`);
  }
  return parts.join('&');
};

export function rowsOf<T>(payload: unknown, field: string): T[] | null {
  const value = (payload as Record<string, unknown> | null)?.[field];
  return Array.isArray(value) ? (value as T[]) : null;
}

export function pageRowsOf<T>(payload: unknown, field: string): { rows: T[]; hasMore: boolean } | null {
  const rows = rowsOf<T>(payload, field);
  const hasMore = (payload as { has_more?: unknown } | null)?.has_more;
  return rows === null || typeof hasMore !== 'boolean' ? null : { rows, hasMore };
}

export function isObjectRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function syncOf(payload: unknown): StoryDocumentSync | null {
  const sync = (payload as Record<string, unknown> | null)?.document_sync;
  if (typeof sync !== 'object' || sync === null) return null;
  const typed = sync as Record<string, unknown>;
  return {
    path: typeof typed.path === 'string' ? typed.path : null,
    changed: typed.changed === true,
    operationId: typeof typed.operation_id === 'string' ? typed.operation_id : null,
    chapterRevisionId: typeof typed.chapter_revision_id === 'string' ? typed.chapter_revision_id : null,
  };
}

export function rowResult<T>(
  result: HttpTransportResult,
  field: string,
): WriteResult<T> {
  const unknown = unknownWriteOutcome(result);
  if (unknown) return unknown;
  if (isTransportFailure(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  const refusal = refused(result, [400, 409]);
  if (refusal) return refusal;
  const payload = result.payload as Record<string, unknown> | null;
  if (!payload || typeof payload.id !== 'string') {
    return { kind: 'failed', detail: `${field} 响应缺少 id` };
  }
  return { kind: 'ok', row: payload as T, sync: syncOf(payload) };
}
