import type { AgentEventPayload, TimelineBody } from '../../domain/agentStream';
import type { Failure, Unauthorized } from '../httpClient';
import { codes, isFailure, isUnauthorized, query, send } from './transport';

export type TimelineResult =
  | { kind: 'ok'; timeline: TimelineBody & { last_sequence: number; has_more: boolean } }
  | { kind: 'not-found' }
  | Unauthorized
  | Failure;

export interface FetchTimelineOptions {
  /**
   * Called immediately when the authoritative recovery snapshot arrives, before
   * historical replay event pagination starts.
   */
  onSnapshot?: (snapshot: TimelineBody & { last_sequence: number; has_more: boolean }) => void;
  /**
   * When true, `fetchTimeline` returns the authoritative recovery snapshot
   * immediately without blocking on historical `/events` pagination.
   */
  deferReplay?: boolean;
}

export interface ReplayTimelineEventsOptions {
  fromSequence: number;
  watermark: number;
  pageSize?: number;
  maxBytes?: number;
  signal?: AbortSignal;
  onPage?: (events: AgentEventPayload[]) => void;
}

export interface ReplayTimelineEventsResult {
  kind: 'ok' | 'aborted' | 'not-found';
  events: AgentEventPayload[];
  historyTruncated: boolean;
  lastSequence: number;
}

const DEFAULT_RECOVERY_EVENT_PAGE_SIZE = 500;
const DEFAULT_MAX_RECOVERY_EVENT_BYTES = 32 * 1024 * 1024;
const INCREMENTAL_EVENT_PAGE_SIZE = 200;

export async function replayTimelineEvents(
  projectId: string,
  sessionId: string,
  options: ReplayTimelineEventsOptions,
): Promise<ReplayTimelineEventsResult> {
  const limit = options.pageSize ?? DEFAULT_RECOVERY_EVENT_PAGE_SIZE;
  const maxBytes = options.maxBytes ?? DEFAULT_MAX_RECOVERY_EVENT_BYTES;
  const watermark = options.watermark;
  const replayEvents: AgentEventPayload[] = [];
  let replayAfter = Math.max(0, options.fromSequence);
  let replayEventBytes = 0;
  let historyTruncated = false;

  while (replayAfter < watermark) {
    if (options.signal?.aborted) {
      return { kind: 'aborted', events: replayEvents, historyTruncated: true, lastSequence: replayAfter };
    }
    const pageResult = await send(
      'GET',
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/events?${query(projectId, { after: replayAfter, limit })}`,
      { signal: options.signal },
    );
    if (options.signal?.aborted) {
      return { kind: 'aborted', events: replayEvents, historyTruncated: true, lastSequence: replayAfter };
    }
    if (isFailure(pageResult) || isUnauthorized(pageResult)) {
      historyTruncated = true;
      break;
    }
    if (pageResult.response.status === 404) {
      return { kind: 'not-found', events: replayEvents, historyTruncated: true, lastSequence: replayAfter };
    }
    if (!pageResult.response.ok) {
      historyTruncated = true;
      break;
    }
    const page = pageResult.body as { events?: AgentEventPayload[] } | null;
    if (!page || !Array.isArray(page.events)) {
      historyTruncated = true;
      break;
    }
    const pageEvents = page.events.filter((event) => (
      Number.isSafeInteger(event.sequence)
      && event.sequence > replayAfter
      && event.sequence <= watermark
    ));
    if (pageEvents.length === 0) {
      historyTruncated = true;
      break;
    }
    const pageBytes = new TextEncoder().encode(JSON.stringify(pageEvents)).byteLength;
    if (replayEventBytes + pageBytes > maxBytes) {
      historyTruncated = true;
      break;
    }
    replayEvents.push(...pageEvents);
    replayEventBytes += pageBytes;
    const nextSequence = pageEvents[pageEvents.length - 1].sequence;
    if (nextSequence <= replayAfter) {
      historyTruncated = true;
      break;
    }
    replayAfter = nextSequence;
    options.onPage?.(pageEvents);
    if (page.events.length < limit && replayAfter < watermark) {
      historyTruncated = true;
      break;
    }
  }
  if (replayAfter < watermark) historyTruncated = true;
  return { kind: 'ok', events: replayEvents, historyTruncated, lastSequence: replayAfter };
}

export async function fetchTimeline(
  projectId: string,
  sessionId: string,
  after?: number,
  signal?: AbortSignal,
  options?: FetchTimelineOptions,
): Promise<TimelineResult> {
  const recoveryMode = after === undefined;
  const result = await send(
    'GET',
    recoveryMode
      ? `/api/agent/sessions/${encodeURIComponent(sessionId)}/events/recovery?${query(projectId)}`
      : `/api/agent/sessions/${encodeURIComponent(sessionId)}/events?${query(projectId, { after, limit: INCREMENTAL_EVENT_PAGE_SIZE })}`,
    { signal },
  );
  if (isFailure(result) || isUnauthorized(result)) return result;
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) return { kind: 'failed', detail: codes(result.body).detail };
  let body = result.body as TimelineBody | null;
  if (recoveryMode) {
    const recovery = result.body as {
      project_id?: unknown;
      session_id?: unknown;
      protocol_version?: unknown;
      epoch?: unknown;
      watermark?: unknown;
      earliest_replayable_sequence?: unknown;
      cursor?: unknown;
      timeline?: TimelineBody;
    } | null;
    if (
      !recovery ||
      recovery.project_id !== projectId ||
      recovery.session_id !== sessionId ||
      recovery.protocol_version !== 1 ||
      typeof recovery.epoch !== 'string' ||
      typeof recovery.cursor !== 'string' ||
      typeof recovery.watermark !== 'number' ||
      typeof recovery.earliest_replayable_sequence !== 'number' ||
      !recovery.timeline ||
      recovery.timeline.last_sequence !== recovery.watermark
    ) {
      return { kind: 'failed', detail: 'malformed event recovery snapshot' };
    }
    const watermark = Number(recovery.watermark);
    const earliestSequence = Math.max(1, recovery.earliest_replayable_sequence);
    const replayFromSequence = earliestSequence - 1;
    const snapshot: TimelineBody & { last_sequence: number; has_more: boolean } = {
      ...recovery.timeline,
      events: [],
      last_sequence: recovery.timeline.last_sequence,
      has_more: false,
      replay_from_sequence: replayFromSequence,
      history_truncated: false,
      event_protocol_version: 1,
      event_epoch: recovery.epoch,
      event_cursor: recovery.cursor,
      event_watermark: recovery.watermark,
      earliest_replayable_sequence: recovery.earliest_replayable_sequence,
    };
    options?.onSnapshot?.(snapshot);
    if (options?.deferReplay) {
      return { kind: 'ok', timeline: snapshot };
    }
    const replay = await replayTimelineEvents(projectId, sessionId, {
      fromSequence: replayFromSequence,
      watermark,
      signal,
    });
    if (replay.kind === 'not-found') return { kind: 'not-found' };
    body = {
      ...snapshot,
      events: replay.events,
      history_truncated: replay.historyTruncated,
    };
  }
  if (!body || typeof body.last_sequence !== 'number') {
    return { kind: 'failed', detail: 'malformed timeline' };
  }
  return {
    kind: 'ok',
    timeline: { ...body, last_sequence: body.last_sequence, has_more: body.has_more === true },
  };
}

export type StreamStatus = 'open' | 'closed' | 'retry' | 'unauthorized' | 'failed' | 'cursor-expired';

/**
 * One pass of the durable event stream.
 *
 * A fetch + manual parse, not `EventSource`: the backend labels every frame with
 * `event: <type>`, and an `EventSource` only delivers unnamed frames — a typed
 * listener list would silently drop any event type added later. Reconnects are the
 * store's job and always resume from the last sequence it saw.
 */
export async function streamAgentEvents(
  projectId: string,
  sessionId: string,
  handlers: {
    after: number;
    cursor?: string | null;
    onEvent: (event: AgentEventPayload) => void;
    onStatus: (status: StreamStatus, detail?: string) => void;
    signal?: AbortSignal;
  },
): Promise<void> {
  const url = `/api/agent/sessions/${encodeURIComponent(sessionId)}/events/stream?${query(projectId, {
    // Keep the numeric cursor for older diagnostics/instrumentation. The server
    // treats the opaque epoch-bound cursor as authoritative whenever it exists.
    after: handlers.after,
    cursor: handlers.cursor ?? undefined,
  })}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      credentials: 'same-origin',
      headers: { accept: 'text/event-stream', 'x-agent-event-protocol': '1' },
      signal: handlers.signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') {
      handlers.onStatus('closed');
      return;
    }
    handlers.onStatus('retry', 'network');
    return;
  }
  if (response.status === 401 || response.status === 403) {
    handlers.onStatus('unauthorized');
    return;
  }
  if (response.status === 409) {
    const body = await response.json().catch(() => null);
    const { code, detail } = codes(body);
    if (code === 'event_cursor_expired') {
      handlers.onStatus('cursor-expired', detail);
      return;
    }
  }
  if (!response.ok || !response.body) {
    handlers.onStatus('failed', `http ${response.status}`);
    return;
  }

  handlers.onStatus('open');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      // A CRLF pair can straddle reads. Normalize after joining so cursors
      // and frame boundaries are identical for LF and CRLF responses.
      buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, '\n');
      let boundary = buffer.indexOf('\n\n');
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        emit(frame, handlers.onEvent);
        boundary = buffer.indexOf('\n\n');
      }
    }
    // A server that closes without a trailing blank line still gets its last frame read.
    emit(buffer, handlers.onEvent);
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') {
      handlers.onStatus('closed');
      return;
    }
    handlers.onStatus('retry', 'stream dropped');
    return;
  }
  handlers.onStatus('closed');
}

function emit(frame: string, onEvent: (event: AgentEventPayload) => void) {
  const data: string[] = [];
  let cursor: string | undefined;
  for (const line of frame.split('\n')) {
    if (line === '' || line.startsWith(':')) continue;
    if (line.startsWith('id:')) cursor = line.slice(3).replace(/^ /, '');
    if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
  }
  if (!data.length) return;
  let parsed: unknown;
  try {
    parsed = JSON.parse(data.join('\n'));
  } catch {
    return;
  }
  const event = parsed as AgentEventPayload;
  if (typeof event?.type !== 'string') return;
  if (event.type === 'child_progress' && (event.sequence === null || event.sequence === undefined)) {
    onEvent({ ...event, sequence: 0 });
    return;
  }
  if (typeof event?.sequence !== 'number') return;
  onEvent(cursor ? { ...event, cursor } : event);
}
