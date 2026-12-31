import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  cancelTurn,
  createSession,
  deleteSession,
  fetchSessionPage,
  fetchTimeline,
  resolveInteraction,
  patchSession,
  retryTurn,
  sendMessage,
  fetchMessageSubmission,
  cancelMessageSubmission,
  retryMessageSubmission,
  setAuthorizationMode,
  fetchArtifact,
  fetchArtifactPage,
  fetchProjectArtifact,
  fetchProjectArtifactPage,
  continueRecoveryCandidate,
  reviseArtifact,
  applyArtifact,
  previewArtifactApply,
  APPLY_STATUSES,
  fetchTurnOperations,
  reconcileOperation,
  RECONCILE_DECISIONS,
  streamAgentEvents,
  previewAgentContext,
  fetchAgentContextSuggestions,
  fetchAgentSkills,
  createAgentContextCompression,
  fetchAgentContextCompression,
  fetchLatestAgentContextCompression,
  confirmAgentContextCompression,
  cancelAgentContextCompression,
  fetchTeamCollaboration,
  updateTeamCollaboration,
  fetchChildTranscript,
  sendChildMessage,
} from './agent';
import type { AgentEventPayload } from '../domain/agentStream';

type Call = { method: string; url: string; body: unknown };
const realFetch = globalThis.fetch;
let calls: Call[] = [];
let queue: Array<{ status: number; body: unknown }> = [];

function respond(status = 200, body: unknown = {}) {
  queue.push({ status, body });
}

beforeEach(() => {
  calls = [];
  queue = [];
  globalThis.fetch = (async (url: string, init: RequestInit = {}) => {
    calls.push({
      method: String(init.method ?? 'GET'),
      url: String(url),
      body: init.body ? JSON.parse(String(init.body)) : undefined,
    });
    const next = queue.shift() ?? { status: 200, body: {} };
    return new Response(next.status === 204 ? null : JSON.stringify(next.body), {
      status: next.status,
      headers: { 'content-type': 'application/json' },
    });
  }) as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
  vi.useRealTimers();
});

const sessionPayload = {
  id: 's1',
  project_id: 'alpha',
  agent_id: 'a1',
  chapter_id: null,
  title: '续写第二章',
  context: {},
  authorization_mode: 'ask',
  created_at: '2026-09-20T10:00:00+00:00',
  updated_at: '2026-09-20T10:00:00+00:00',
  archived: false,
};

describe('context suggestions and team collaboration service', () => {
  it('searches bounded project context suggestions and validates their stable reference shape', async () => {
    respond(200, {
      project_id: 'alpha',
      query: '沈',
      items: [{
        source_id: 'entity:ent_1', kind: 'character', label: '示例人物', detail: '角色', selectable: true,
      }],
      has_more: false,
    });

    expect(await fetchAgentContextSuggestions('alpha', '沈')).toEqual({
      kind: 'ok',
      items: [{ sourceId: 'entity:ent_1', kind: 'character', label: '示例人物', detail: '角色', selectable: true }],
      hasMore: false,
    });
    expect(calls[0]).toEqual({
      method: 'GET',
      url: '/api/agent/context-suggestions?project_id=alpha&q=%E6%B2%88&limit=50',
      body: undefined,
    });
  });

  it('reads and updates session team collaboration state', async () => {
    const collaboration = {
      session_id: 's1',
      enabled: false,
      source: 'none',
      licensed: true,
      policy: { max_children_per_parent: 4, max_concurrency: 2, default_child_budget: 8, root_request_limit: 64 },
      active_turn_id: null,
      budget: { root_limit: 64, root_used: 0, root_remaining: 64, child_reserved: 0, child_used: 0 },
      counts: { total: 0, active: 0, planned: 0, running: 0, succeeded: 0, failed: 0, cancelled: 0, outcome_unknown: 0 },
      child_runs: [],
    };
    respond(200, collaboration);
    respond(200, { ...collaboration, enabled: true, source: 'author' });

    expect(await fetchTeamCollaboration('alpha', 's1')).toEqual({ kind: 'ok', collaboration });
    expect(await updateTeamCollaboration('alpha', 's1', true)).toEqual({
      kind: 'ok',
      collaboration: { ...collaboration, enabled: true, source: 'author' },
    });
    expect(calls.map((call) => `${call.method} ${call.url}`)).toEqual([
      'GET /api/agent/sessions/s1/team-collaboration?project_id=alpha',
      'PATCH /api/agent/sessions/s1/team-collaboration?project_id=alpha',
    ]);
    expect(calls[1].body).toEqual({ enabled: true });
  });
});

describe('session pages', () => {
  it('sends the cursor, search and archive parameters the backend understands', async () => {
    respond(200, { project_id: 'alpha', sessions: [sessionPayload], next_cursor: 'cur', has_more: true });
    const result = await fetchSessionPage('alpha', { limit: 20, cursor: 'cur0', search: '续写', archive: 'all' });
    expect(result).toEqual({
      kind: 'ok',
      sessions: [sessionPayload],
      nextCursor: 'cur',
      hasMore: true,
    });
    expect(calls[0].url).toBe(
      '/api/agent/sessions?project_id=alpha&limit=20&cursor=cur0&search=%E7%BB%AD%E5%86%99&archive=all',
    );
  });

  it('treats a page with no cursor as the end, not as an error', async () => {
    respond(200, { project_id: 'alpha', sessions: [], next_cursor: null, has_more: false });
    expect(await fetchSessionPage('alpha', {})).toEqual({
      kind: 'ok',
      sessions: [],
      nextCursor: null,
      hasMore: false,
    });
  });

  it('names an unusable cursor rather than retrying it forever', async () => {
    respond(400, { detail: 'invalid session cursor' });
    expect(await fetchSessionPage('alpha', { cursor: 'garbage' })).toEqual({
      kind: 'failed',
      detail: 'invalid session cursor',
    });
  });

  it('keeps unauthorized distinguishable from empty', async () => {
    respond(401, {});
    expect(await fetchSessionPage('alpha', {})).toEqual({ kind: 'unauthorized' });
  });
});

describe('session mutations', () => {
  it('creates a session in one named project', async () => {
    respond(200, sessionPayload);
    expect(await createSession('alpha', { title: '续写第二章' })).toMatchObject({ kind: 'ok', session: sessionPayload });
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/agent/sessions?project_id=alpha',
      body: { title: '续写第二章', authorization_mode: 'auto' },
    });
  });

  it('renames and archives only under a version', async () => {
    respond(200, { ...sessionPayload, title: '改名', updated_at: 'later' });
    const result = await patchSession('alpha', 's1', { title: '改名', expectedUpdatedAt: 'v1' });
    // Services hand back the backend's own field names; only the store renames.
    expect(result).toMatchObject({ kind: 'ok', session: { title: '改名', updated_at: 'later' } });
    expect(calls[0].body).toEqual({ title: '改名', expected_updated_at: 'v1' });
  });

  it('reports the two refusal reasons the author can act on', async () => {
    respond(409, { detail: { code: 'session_running', message: 'session is still running a turn' } });
    expect(await patchSession('alpha', 's1', { archived: true, expectedUpdatedAt: 'v1' })).toEqual({
      kind: 'running',
    });
    respond(409, { detail: { code: 'precondition_failed', message: 'x' } });
    expect(await patchSession('alpha', 's1', { archived: true, expectedUpdatedAt: 'v1' })).toEqual({
      kind: 'conflict',
      message: 'x',
    });
  });

  it('permanently deletes only through the version-checked project-scoped route', async () => {
    respond(204, null);
    expect(await deleteSession('alpha', 's1', 'v3')).toEqual({ kind: 'ok' });
    expect(calls[0]).toEqual({
      method: 'DELETE',
      url: '/api/agent/sessions/s1?project_id=alpha',
      body: { expected_updated_at: 'v3' },
    });

    respond(409, { detail: { code: 'session_not_archived', message: 'archive first' } });
    expect(await deleteSession('alpha', 's1', 'v3')).toEqual({ kind: 'not-archived' });
    respond(404, { detail: { code: 'not_found' } });
    expect(await deleteSession('alpha', 's1', 'v3')).toEqual({ kind: 'not-found' });
  });

  it('sends the request id that makes a resend idempotent', async () => {
    respond(202, { created: true, session: sessionPayload, turn: { id: 't1', status: 'queued' } });
    const result = await sendMessage('alpha', {
      sessionId: 's1',
      requestId: 'req-1',
      content: '写一段',
    });
    expect(result).toMatchObject({ kind: 'accepted', created: true, turn: { id: 't1', status: 'queued' } });
    // 没选任务类型就不发这个字段：让服务端的默认决定这是一次普通回答。
    expect(calls[0].body).toEqual({ request_id: 'req-1', content: '写一段' });

    respond(202, { created: true, session: sessionPayload, turn: { id: 't2', status: 'queued' } });
    await sendMessage('alpha', {
      sessionId: 's1',
      requestId: 'req-2',
      content: '接着写',
      workflow: 'continue_chapter',
    });
    expect(calls[1].body).toEqual({ request_id: 'req-2', content: '接着写', workflow: 'continue_chapter' });

    respond(202, { created: true, session: sessionPayload, turn: { id: 't3', status: 'queued' } });
    await sendMessage('alpha', { sessionId: 's1', requestId: 'req-3', content: '随便', workflow: '' });
    expect(calls[2].body).not.toHaveProperty('workflow');

    respond(202, { created: true, session: sessionPayload, turn: { id: 't4', status: 'queued' } });
    await sendMessage('alpha', {
      sessionId: 's1', requestId: 'req-4', content: '继续写',
      targetSelection: { kind: 'chapter', id: 'ch-target' },
    });
    expect(calls[3].body).toEqual({
      request_id: 'req-4', content: '继续写', target_selection: { kind: 'chapter', id: 'ch-target' },
    });
  });

  it('treats a durable preparation 202 as preparing instead of a malformed accepted turn', async () => {
    respond(202, {
      created: true,
      session: sessionPayload,
      turn: null,
      submission: {
        submission_id: 'submission-1', session_id: 's1', request_id: 'req-preparing',
        status: 'compacting', turn_id: null, preparation_attempt: 1,
        error_code: '', error_message: '', created_at: 'now', updated_at: 'now',
      },
    });

    expect(await sendMessage('alpha', {
      sessionId: 's1', requestId: 'req-preparing', content: '长任务',
    })).toMatchObject({
      kind: 'preparing',
      created: true,
      session: { id: 's1' },
      submission: { request_id: 'req-preparing', status: 'compacting' },
    });
  });

  it('queries, cancels and explicitly retries the same durable submission id', async () => {
    const submission = {
      submission_id: 'submission-1', session_id: 's1', request_id: 'req-preparing',
      status: 'preparing', turn_id: null, preparation_attempt: 1,
      error_code: '', error_message: '', created_at: 'now', updated_at: 'now', turn: null,
    };
    respond(200, submission);
    expect(await fetchMessageSubmission('alpha', 's1', 'req-preparing')).toMatchObject({
      kind: 'ok', submission: { request_id: 'req-preparing', status: 'preparing' },
    });

    respond(200, { submission: { ...submission, status: 'canceled' }, turn: null });
    expect(await cancelMessageSubmission('alpha', 's1', 'req-preparing')).toMatchObject({
      kind: 'ok', submission: { status: 'canceled' },
    });

    respond(202, {
      created: true, session: sessionPayload, turn: null,
      submission: { ...submission, preparation_attempt: 2, status: 'preparing' },
    });
    expect(await retryMessageSubmission('alpha', 's1', 'req-preparing')).toMatchObject({
      kind: 'preparing', submission: { request_id: 'req-preparing', preparation_attempt: 2 },
    });
    expect(calls.map(({ method, url }) => `${method} ${url}`)).toEqual([
      'GET /api/agent/sessions/s1/submissions/req-preparing?project_id=alpha',
      'POST /api/agent/sessions/s1/submissions/req-preparing/cancel?project_id=alpha',
      'POST /api/agent/sessions/s1/submissions/req-preparing/retry?project_id=alpha',
    ]);
  });

  it('bounds a stalled message submission and reports its transport outcome as unknown', async () => {
    vi.useFakeTimers();
    globalThis.fetch = ((_url: RequestInfo | URL, init: RequestInit = {}) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
      })) as typeof fetch;

    const result = sendMessage('alpha', {
      sessionId: 's1', requestId: 'req-stalled', content: '这条请求可能已经被服务端接收',
    });
    await vi.advanceTimersByTimeAsync(30_000);

    await expect(result).resolves.toEqual({ kind: 'failed', detail: 'network' });
  });

  it('sends one-shot reasoning and skill references as bounded request options', async () => {
    respond(202, { created: true, session: sessionPayload, turn: { id: 't-options', status: 'queued' } });

    await sendMessage('alpha', {
      sessionId: 's1', requestId: 'req-options', content: '检查这一段',
      reasoningEffort: 'high',
      skills: [{ name: 'story-review', fingerprint: 'a'.repeat(64) }],
    });

    expect(calls[0].body).toEqual({
      request_id: 'req-options', content: '检查这一段', reasoning_effort: 'high',
      skills: [{ name: 'story-review', fingerprint: 'a'.repeat(64) }],
    });
    expect(calls[0].body).not.toHaveProperty('provider');
    expect(calls[0].body).not.toHaveProperty('api_key');
  });

  it('loads safe Agent Skill descriptors through the project session', async () => {
    respond(200, {
      project_id: 'alpha', session_id: 's1', query: 'review',
      items: [{ name: 'story-review', description: 'Review story material.', fingerprint: 'b'.repeat(64) }],
      has_more: false,
    });

    const result = await fetchAgentSkills('alpha', 's1', { scope: 'author' }, 'review');

    expect(result).toEqual({
      kind: 'ok', items: [{ name: 'story-review', description: 'Review story material.', fingerprint: 'b'.repeat(64) }], hasMore: false,
    });
    expect(calls[0].url).toContain('/api/agent/sessions/s1/skills?');
    expect(calls[0].body).toEqual({ context: { scope: 'author' } });
  });

  it('按当前会话读取正文审读名单，不从技能搜索结果推断专家身份', async () => {
    const payload = {
      project_id: 'alpha', session_id: 's1', items: [], has_more: false,
      prose_reviewers: ['expert_deai', 'expert_style_consistency'],
    };
    const request = () => fetchAgentSkills('alpha', 's1', {}, 'expert-');
    respond(200, payload);
    expect(await request()).toEqual({
      kind: 'ok', items: [], hasMore: false, proseReviewers: payload.prose_reviewers,
    });
    expect(calls[0].url).toBe('/api/agent/sessions/s1/skills?project_id=alpha&q=expert-');
    respond(200, { ...payload, session_id: 'other' });
    expect((await request()).kind).toBe('failed');
    respond(200, { ...payload, prose_reviewers: [false] });
    expect((await request()).kind).toBe('failed');
  });

  it('creates, reads, confirms, and cancels a versioned context compression operation', async () => {
    const context = { scope: 'author', chapter_id: 'ch_1' };
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress/one', status: 'preview_ready',
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 12,
      expected_checkpoint_version: 2, summary: '作者希望保留灯塔线索。', error_code: '', error_message: '',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    respond(200, operation);
    expect(await createAgentContextCompression('alpha', 's1', 'compress/one', context)).toEqual({
      kind: 'ok', operation,
    });
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/agent/sessions/s1/context-compressions?project_id=alpha',
      body: { operation_id: 'compress/one', context },
    });

    respond(200, operation);
    expect(await fetchAgentContextCompression('alpha', 's1', 'compress/one')).toMatchObject({
      kind: 'ok', operation: { status: 'preview_ready' },
    });
    expect(calls[1].url).toContain('/context-compressions/compress%2Fone?');

    respond(200, { ...operation, status: 'confirmed' });
    expect(await confirmAgentContextCompression(
      'alpha', 's1', 'compress/one', 2, context,
    )).toMatchObject({ kind: 'ok', operation: { status: 'confirmed' } });
    expect(calls[2].body).toEqual({ expected_checkpoint_version: 2, context });

    respond(200, { ...operation, status: 'canceled', summary: '' });
    expect(await cancelAgentContextCompression('alpha', 's1', 'compress/one')).toMatchObject({
      kind: 'ok', operation: { status: 'canceled' },
    });
    expect(calls[3].body).toEqual({});
  });

  it('sends an explicit compression retry parent without changing normal creation requests', async () => {
    const context = { scope: 'author', chapter_id: 'ch_1' };
    respond(409, { detail: '原始来源已变化' });

    expect(await createAgentContextCompression(
      'alpha', 's1', 'compress-retry-child', context,
      { retryOfOperationId: 'compress-unknown-parent' },
    )).toEqual({ kind: 'conflict', message: '原始来源已变化' });
    expect(calls[0].body).toEqual({
      operation_id: 'compress-retry-child',
      context,
      retry_of_operation_id: 'compress-unknown-parent',
    });
  });

  it('fetches the latest recoverable compression operation by project and session', async () => {
    const operation = {
      project_id: 'alpha', session_id: 's1', operation_id: 'compress-latest', status: 'outcome_unknown',
      source_history_fingerprint: 'a'.repeat(64), covered_history_fingerprint: 'b'.repeat(64),
      scope_fingerprint: 'c'.repeat(64), covered_message_count: 4, expected_checkpoint_version: 1,
      summary: '', error_code: 'process_restarted', error_message: '结果未知。',
      version: 2, created_at: 'now', updated_at: 'now',
    };
    respond(200, operation);

    expect(await fetchLatestAgentContextCompression('alpha', 's1')).toEqual({ kind: 'ok', operation });
    expect(calls[0].method).toBe('GET');
    expect(calls[0].url).toBe('/api/agent/sessions/s1/context-compressions/latest?project_id=alpha');
  });

  it('keeps compression mutations unknown when the server response is lost', async () => {
    globalThis.fetch = (async () => { throw new TypeError('lost response'); }) as typeof fetch;
    expect(await createAgentContextCompression('alpha', 's1', 'compress-lost', { scope: 'author' })).toEqual({
      kind: 'unknown', detail: 'network',
    });
  });

  it('previews Agent context through the session with a server preparation binding', async () => {
    respond(200, {
      project_id: 'alpha', session_id: 's1', chapter_id: 'ch_1', scene: 'chapter_generation', scope: 'pov',
      fingerprint: 'ctx-fp', preparation_id: 'agentprep-ctx', viewer_filter_applied: true,
      purpose_applied: 'pov_generation', manifest: [], coverage_gaps: [],
      budget: { selected_count: 0, used_chars: 0, max_chars: 50000 }, pins: { resolved: [], refused: [] },
    });
    const context = { scene: 'chapter_generation', story_position_id: 'past', reader_position_id: 'reader-now' };
    expect(await previewAgentContext('alpha', 's1', context)).toMatchObject({
      kind: 'ok', preview: { fingerprint: 'ctx-fp', preparation_id: 'agentprep-ctx' },
    });
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/agent/sessions/s1/context-preview?project_id=alpha',
      body: { context },
    });
  });

  it('returns stale-context conflicts as a separate send outcome', async () => {
    respond(409, { detail: { code: 'context_preview_stale', message: 'context preview is stale' } });
    expect(await sendMessage('alpha', {
      sessionId: 's1', requestId: 'req-stale', content: '续写',
      context: { context_preparation_id: 'old', context_fingerprint: 'old-fp' },
    })).toEqual({ kind: 'context-stale', message: 'context preview is stale' });
  });

  it('reads a replayed submission as the same turn, not a second run', async () => {
    respond(200, { created: false, session: sessionPayload, turn: { id: 't1', status: 'running' } });
    expect(
      await sendMessage('alpha', { sessionId: 's1', requestId: 'req-1', content: '写一段' }),
    ).toMatchObject({ kind: 'accepted', created: false });
  });

  it('treats an unreadable accepted response as an unknown submission outcome', async () => {
    globalThis.fetch = (async () => ({
      ok: true,
      status: 202,
      json: async () => { throw new SyntaxError('truncated response body'); },
    }) as unknown as Response) as typeof fetch;

    expect(await sendMessage('alpha', {
      sessionId: 's1', requestId: 'req-uncertain', content: '首条连接中断后仍可能已入队',
    })).toEqual({ kind: 'unknown', detail: 'malformed submission payload' });
  });

  it('treats a server error as unknown because the turn may already be durable', async () => {
    respond(500, { detail: 'event persistence failed after turn creation' });

    expect(await sendMessage('alpha', {
      sessionId: 's1', requestId: 'req-server-error', content: '服务端可能已经创建了回合',
    })).toEqual({ kind: 'unknown', detail: 'http-500' });
  });

  it('surfaces the reused-request-id conflict as its own outcome', async () => {
    respond(409, { detail: 'request_id was already used with different content' });
    expect(
      await sendMessage('alpha', { sessionId: 's1', requestId: 'req-1', content: '改了的正文' }),
    ).toEqual({ kind: 'request-conflict', message: 'request_id was already used with different content' });
  });

  it('changes the authorization mode on the session, not per message', async () => {
    respond(200, { ...sessionPayload, authorization_mode: 'auto' });
    await setAuthorizationMode('alpha', 's1', 'auto');
    expect(calls[0]).toEqual({
      method: 'PATCH',
      url: '/api/agent/sessions/s1/authorization?project_id=alpha',
      body: { authorization_mode: 'auto' },
    });
  });

  it('cancels and retries by turn id', async () => {
    respond(200, { id: 't1', status: 'canceled' });
    expect(await cancelTurn('alpha', 's1', 't1')).toMatchObject({ kind: 'ok', turn: { id: 't1', status: 'canceled' } });
    respond(200, { id: 't1', status: 'queued' });
    expect(await retryTurn('alpha', 's1', 't1')).toMatchObject({ kind: 'ok', turn: { status: 'queued' } });
    expect(calls.map((call) => call.url)).toEqual([
      '/api/agent/sessions/s1/turns/t1/cancel?project_id=alpha',
      '/api/agent/sessions/s1/turns/t1/retry?project_id=alpha',
    ]);
  });

  it('sends an exact interaction identity and the right decision shape', async () => {
    respond(200, { id: 't1', status: 'queued' });
    await resolveInteraction('alpha', {
      sessionId: 's1', turnId: 't1', answer: '补全设定',
      interactionId: 'int_q1', toolCallId: 'call_q1', version: 2,
    });
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/agent/sessions/s1/turns/t1/interaction?project_id=alpha',
      body: {
        answer: '补全设定', interaction_id: 'int_q1', tool_call_id: 'call_q1', version: 2,
      },
    });

    respond(200, { id: 't1', status: 'queued' });
    await resolveInteraction('alpha', {
      sessionId: 's1', turnId: 't1', decision: 'approve',
      interactionId: 'int_a1', toolCallId: 'call_a1', version: 4,
    });
    expect(calls[1].body).toEqual({
      approved: true, decision: 'approve', interaction_id: 'int_a1', tool_call_id: 'call_a1', version: 4,
    });
  });

  it('reads a timeline with the cursor the reconnect needs', async () => {
    respond(200, {
      protocol_version: 1,
      project_id: 'alpha',
      session_id: 's1',
      epoch: 'epoch-1',
      watermark: 12,
      earliest_replayable_sequence: 1,
      cursor: 'opaque-cursor',
      timeline: {
        session: sessionPayload,
        turns: [],
        events: [],
        last_sequence: 12,
        has_more: false,
        next_cursor: 12,
      },
    });
    const result = await fetchTimeline('alpha', 's1');
    expect(result).toMatchObject({
      kind: 'ok',
      timeline: { last_sequence: 12, has_more: false, event_epoch: 'epoch-1', event_cursor: 'opaque-cursor' },
    });
    expect(calls[0].url).toBe('/api/agent/sessions/s1/events/recovery?project_id=alpha');
  });

  it('maps a vanished session to its own state', async () => {
    respond(404, { detail: 'agent session not found' });
    expect(await fetchTimeline('alpha', 'gone')).toEqual({ kind: 'not-found' });
  });

  it('paginates cold-open recovery replay through the lightweight /events endpoint', async () => {
    let callIndex = 0;
    globalThis.fetch = (async (url: string, request: RequestInit = {}) => {
      calls.push({ method: String(request.method ?? 'GET'), url: String(url), body: undefined });
      callIndex += 1;
      if (callIndex === 1) {
        return new Response(JSON.stringify({
          protocol_version: 1,
          project_id: 'alpha',
          session_id: 's1',
          epoch: 'epoch-1',
          watermark: 502,
          earliest_replayable_sequence: 1,
          cursor: 'opaque-502',
          timeline: {
            session: sessionPayload,
            turns: [{ id: 't1', status: 'succeeded', prompt: 'hi', assistant_text: 'hello' }],
            events: [],
            last_sequence: 502,
            has_more: false,
            next_cursor: 502,
          },
        }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (callIndex === 2) {
        const events = Array.from({ length: 500 }, (_, i) => ({
          sequence: i + 1,
          type: 'model_started',
          turn_id: 't1',
          payload: {},
        }));
        return new Response(JSON.stringify({
          session_id: 's1',
          events,
          last_sequence: 500,
          has_more: true,
          next_cursor: 500,
        }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      return new Response(JSON.stringify({
        session_id: 's1',
        events: [
          { sequence: 501, type: 'assistant_message_completed', turn_id: 't1', payload: { text: 'hello' } },
          { sequence: 502, type: 'run_finished', turn_id: 't1', payload: {} },
        ],
        last_sequence: 502,
        has_more: false,
        next_cursor: 502,
      }), { status: 200, headers: { 'content-type': 'application/json' } });
    }) as typeof fetch;

    const result = await fetchTimeline('alpha', 's1');
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.timeline.events).toHaveLength(502);
    expect(result.timeline.history_truncated).toBe(false);
    expect(calls.map((c) => c.url)).toEqual([
      '/api/agent/sessions/s1/events/recovery?project_id=alpha',
      '/api/agent/sessions/s1/events?project_id=alpha&after=0&limit=500',
      '/api/agent/sessions/s1/events?project_id=alpha&after=500&limit=500',
    ]);
  });

  it('uses lightweight /events for incremental timeline fetches when after is given', async () => {
    respond(200, {
      session_id: 's1',
      events: [{ sequence: 11, type: 'run_started', turn_id: 't2', payload: {} }],
      last_sequence: 11,
      has_more: false,
      next_cursor: 11,
    });
    const result = await fetchTimeline('alpha', 's1', 10);
    expect(result.kind).toBe('ok');
    expect(calls[0].url).toBe('/api/agent/sessions/s1/events?project_id=alpha&after=10&limit=200');
  });

  it('returns snapshot immediately when deferReplay is true and fires onSnapshot', async () => {
    const snapshots: number[] = [];
    respond(200, {
      protocol_version: 1,
      project_id: 'alpha',
      session_id: 's1',
      epoch: 'epoch-1',
      watermark: 12,
      earliest_replayable_sequence: 1,
      cursor: 'opaque-12',
      timeline: {
        session: sessionPayload,
        turns: [{ id: 't1', status: 'succeeded', prompt: 'hi', assistant_text: 'hello' }],
        events: [],
        last_sequence: 12,
        has_more: false,
        next_cursor: 12,
      },
    });
    const result = await fetchTimeline('alpha', 's1', undefined, undefined, {
      deferReplay: true,
      onSnapshot: (snap) => snapshots.push(snap.last_sequence),
    });
    expect(result.kind).toBe('ok');
    expect(snapshots).toEqual([12]);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe('/api/agent/sessions/s1/events/recovery?project_id=alpha');
  });
});

describe('event stream', () => {
  function streamingFetch(chunks: string[], init: { status?: number } = {}) {
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(new TextEncoder().encode(chunk));
        controller.close();
      },
    });
    globalThis.fetch = (async (url: string, request: RequestInit = {}) => {
      calls.push({ method: String(request.method ?? 'GET'), url: String(url), body: undefined });
      return new Response(stream, {
        status: init.status ?? 200,
        headers: { 'content-type': 'text/event-stream' },
      });
    }) as typeof fetch;
  }

  it('parses frames and reports them in order', async () => {
    streamingFetch([
      'id: c1\nevent: run_queued\ndata: {"sequence":1,"type":"run_queued","turn_id":"t1","payload":{}}\n\n',
      'id: c2\nevent: run_finished\ndata: {"sequence":2,"type":"run_finished","turn_id":"t1","payload":{}}\n\n',
    ]);
    const seen: AgentEventPayload[] = [];
    const statuses: string[] = [];
    await streamAgentEvents('alpha', 's1', {
      after: 0,
      onEvent: (event) => seen.push(event),
      onStatus: (status) => statuses.push(status),
    });
    expect(seen.map((event) => event.sequence)).toEqual([1, 2]);
    expect(seen.map((event) => event.cursor)).toEqual(['c1', 'c2']);
    expect(statuses.at(-1)).toBe('closed');
    expect(calls[0].url).toBe('/api/agent/sessions/s1/events/stream?project_id=alpha&after=0');
  });

  it('keeps both durable events and their cursors when CRLF spans network chunks', async () => {
    streamingFetch([
      'id: epoch:1\r\ndata: {"sequence":1,"type":"run_queued"}\r\n\r',
      '\nid: epoch:2\r',
      '\ndata: {"sequence":2,"type":"run_finished"}\r\n\r\n',
    ]);
    const seen: AgentEventPayload[] = [];
    await streamAgentEvents('alpha', 's1', {
      after: 0,
      onEvent: (event) => seen.push(event),
      onStatus: () => {},
    });
    expect(seen.map(({ sequence, cursor }) => [sequence, cursor])).toEqual([[1, 'epoch:1'], [2, 'epoch:2']]);
  });

  it('reassembles a frame split across network chunks', async () => {
    // Body shape copied from a real `GET /api/agent/sessions/{id}/events/stream`
    // response, including the row's own `id`/`status`/`session_id` fields.
    streamingFetch([
      'id: 7\nev',
      'ent: run_failed\ndata: {"sequ',
      'ence":7,"type":"run_failed","status":"failed","turn_id":"t1","payload":{"code":"provider_unavailable","message":"没有配置可用的 Agent 模型服务","retryable":true}}\n\n',
    ]);
    const seen: AgentEventPayload[] = [];
    await streamAgentEvents('alpha', 's1', {
      after: 6,
      onEvent: (event) => seen.push(event),
      onStatus: () => {},
    });
    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatchObject({ sequence: 7, type: 'run_failed', status: 'failed' });
    expect((seen[0].payload as { code: string }).code).toBe('provider_unavailable');
  });

  it('ignores comment lines and a missing trailing blank line', async () => {
    streamingFetch([': keep-alive\n\n', 'data: {"sequence":3,"type":"model_started","turn_id":"t1","payload":{}}']);
    const seen: number[] = [];
    await streamAgentEvents('alpha', 's1', { after: 2, onEvent: (event) => seen.push(event.sequence), onStatus: () => {} });
    expect(seen).toEqual([3]);
  });

  it('forwards ephemeral child_progress frames whose sequence is null without cursor', async () => {
    streamingFetch([
      'event: child_progress\ndata: {"sequence":null,"type":"child_progress","turn_id":"t1","status":"running","payload":{"child_run_id":"c1","charged":2,"granted":48,"current_tool":"get_story_rules"}}\n\n',
    ]);
    const seen: Array<{ type: string; sequence: number; cursor?: string; payload?: Record<string, unknown> }> = [];
    await streamAgentEvents('alpha', 's1', {
      after: 5,
      onEvent: (event) => seen.push(event),
      onStatus: () => {},
    });
    expect(seen).toHaveLength(1);
    expect(seen[0].type).toBe('child_progress');
    expect(seen[0].sequence).toBe(0);
    expect(seen[0].cursor).toBeUndefined();
    expect(seen[0].payload?.child_run_id).toBe('c1');
  });

  it('reports an unauthorized stream instead of pretending it is live', async () => {
    const statuses: string[] = [];
    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ detail: 'nope' }), { status: 401 })) as typeof fetch;
    await streamAgentEvents('alpha', 's1', {
      after: 0,
      onEvent: () => {},
      onStatus: (status) => statuses.push(status),
    });
    expect(statuses).toEqual(['unauthorized']);
  });

  it('reports an expired recovery cursor so the workspace can replace its snapshot', async () => {
    const statuses: string[] = [];
    globalThis.fetch = (async () => new Response(JSON.stringify({
      detail: { code: 'event_cursor_expired', message: 'recover from snapshot' },
    }), { status: 409 })) as typeof fetch;
    await streamAgentEvents('alpha', 's1', {
      after: 0,
      cursor: 'expired',
      onEvent: () => {},
      onStatus: (status) => statuses.push(status),
    });
    expect(statuses).toEqual(['cursor-expired']);
  });

  it('reports a dropped connection as retryable, not as a finished run', async () => {
    globalThis.fetch = (async () => {
      throw new TypeError('network gone');
    }) as typeof fetch;
    const statuses: string[] = [];
    await streamAgentEvents('alpha', 's1', {
      after: 4,
      onEvent: () => {},
      onStatus: (status) => statuses.push(status),
    });
    expect(statuses).toEqual(['retry']);
  });
});

const artifactSummary = {
  artifact_id: 'agent_artifact_1',
  project_id: 'alpha',
  session_id: 's1',
  turn_id: 't1',
  attempt_id: 'at1',
  kind: 'draft',
  title: '第一章结尾',
  artifact_version: 1,
  target_document_id: 'doc-1',
  target_chapter_id: null,
  base_fingerprint: 'fp-1',
  content_ref: 'sha256:abc',
  content_sha256: 'abc',
  content_chars: 12,
  source_manifest: { source: 'selection', path: '章节/第一章.md' },
  status: 'staged',
  incomplete: false,
  applicable: true,
  applied_operation_id: null,
  created_at: '2026-09-20T10:00:00+00:00',
  updated_at: '2026-09-20T10:00:00+00:00',
};

describe('artifacts', () => {
  it('continues a recovery candidate with an empty POST and preserves stale-source feedback', async () => {
    const continuedArtifact = {
      ...artifactSummary,
      incomplete: true,
      source_manifest: { source: 'chapter', recovery: { resolution_state: 'continued' } },
    };
    respond(202, {
      created: true,
      session: sessionPayload,
      turn: { id: 'recovery-turn', status: 'queued' },
      artifact: continuedArtifact,
    });
    const continued = await continueRecoveryCandidate('alpha', 's1', 'artifact/1');
    expect(continued).toMatchObject({
      kind: 'accepted', created: true, turn: { id: 'recovery-turn', status: 'queued' },
      artifact: continuedArtifact,
    });
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/agent/sessions/s1/artifacts/artifact%2F1/continue?project_id=alpha',
      body: undefined,
    });

    respond(409, {
      detail: { code: 'recovery_source_stale', message: '来源已变化，请查看或复制残稿。' },
    });
    expect(await continueRecoveryCandidate('alpha', 's1', 'artifact/1')).toEqual({
      kind: 'context-stale', message: '来源已变化，请查看或复制残稿。',
    });
  });

  it('asks for a page with the parameters the backend understands', async () => {
    respond(200, {
      project_id: 'alpha',
      session_id: 's1',
      artifacts: [artifactSummary],
      next_cursor: 'cur-2',
      has_more: true,
    });
    const page = await fetchArtifactPage('alpha', 's1', { limit: 2, cursor: 'cur-1', kind: 'draft', status: 'staged' });
    expect(calls[0].url).toBe(
      '/api/agent/sessions/s1/artifacts?project_id=alpha&limit=2&cursor=cur-1&kind=draft&status=staged',
    );
    // A summary row must never carry a body: a list of a hundred answers is not a way
    // to move a hundred texts.
    expect(page.kind).toBe('ok');
    if (page.kind === 'ok') {
      expect(page.artifacts[0].content).toBeUndefined();
      expect(page.nextCursor).toBe('cur-2');
      expect(page.hasMore).toBe(true);
    }
  });

  it('refuses to pretend a malformed page is an empty one', async () => {
    respond(200, { artifacts: 'not-a-list' });
    const page = await fetchArtifactPage('alpha', 's1');
    expect(page).toEqual({ kind: 'failed', detail: 'malformed artifact page' });
  });

  it('reads one artifact with its body, and keeps 404 separate from 401', async () => {
    respond(200, { ...artifactSummary, content: '夜色压下来。' });
    const one = await fetchArtifact('alpha', 's1', 'agent_artifact_1');
    expect(one.kind).toBe('ok');
    if (one.kind === 'ok') expect(one.artifact.content).toBe('夜色压下来。');

    respond(404, { detail: 'agent artifact not found' });
    expect(await fetchArtifact('alpha', 's1', 'gone')).toEqual({ kind: 'not-found' });

    respond(401, {});
    expect(await fetchArtifact('alpha', 's1', 'gone')).toEqual({ kind: 'unauthorized' });
  });

  it('reads a project-scoped artifact source across sessions', async () => {
    respond(200, { artifacts: [artifactSummary], next_cursor: 'next', has_more: true });
    expect(await fetchProjectArtifactPage('alpha', { limit: 20, cursor: 'older' })).toMatchObject({
      kind: 'ok', artifacts: [artifactSummary], nextCursor: 'next', hasMore: true,
    });
    expect(calls[0].url).toBe('/api/agent/artifacts?project_id=alpha&limit=20&cursor=older');

    respond(200, { ...artifactSummary, content: '上一版正文' });
    expect(await fetchProjectArtifact('alpha', 'source/1')).toMatchObject({
      kind: 'ok', artifact: { artifact_id: artifactSummary.artifact_id, content: '上一版正文' },
    });
    expect(calls[1].url).toBe('/api/agent/artifacts/source%2F1?project_id=alpha');

    respond(404, { detail: 'agent artifact not found' });
    expect(await fetchProjectArtifact('alpha', 'missing')).toEqual({ kind: 'not-found' });
  });

  it('sends only the fields the author changed, with the version it rendered', async () => {
    respond(200, { ...artifactSummary, artifact_version: 2, content: '改过的正文' });
    const revised = await reviseArtifact('alpha', 's1', 'agent_artifact_1', {
      expectedArtifactVersion: 1,
      content: '改过的正文',
    });
    expect(calls[0].method).toBe('PATCH');
    expect(calls[0].body).toEqual({ expected_artifact_version: 1, content: '改过的正文' });
    expect(revised.kind).toBe('ok');
  });

  it('leaves an untouched binding alone and sends an explicit unbinding', async () => {
    respond(200, { ...artifactSummary, artifact_version: 2 });
    await reviseArtifact('alpha', 's1', 'a1', { expectedArtifactVersion: 1, title: '只改标题' });
    // The store refuses to change what was not sent; sending a null would clear the
    // binding, so "not provided" has to stay absent from the body entirely.
    expect(calls[0].body).not.toHaveProperty('target_document_id');

    respond(200, { ...artifactSummary, artifact_version: 2, target_document_id: null });
    await reviseArtifact('alpha', 's1', 'a1', {
      expectedArtifactVersion: 1,
      targetDocumentId: null,
    });
    expect(calls[1].body).toMatchObject({ target_document_id: null });
  });

  it('sends an artifact source link or an explicit clear under the rendered version', async () => {
    respond(200, { ...artifactSummary, artifact_version: 2, parent_artifact_id: 'source-1' });
    await reviseArtifact('alpha', 's1', 'child-1', {
      expectedArtifactVersion: 1, parentArtifactId: 'source-1',
    });
    expect(calls[0].body).toEqual({ expected_artifact_version: 1, parent_artifact_id: 'source-1' });

    respond(200, { ...artifactSummary, artifact_version: 3, parent_artifact_id: null });
    await reviseArtifact('alpha', 's1', 'child-1', {
      expectedArtifactVersion: 2, parentArtifactId: null,
    });
    expect(calls[1].body).toEqual({ expected_artifact_version: 2, parent_artifact_id: null });
  });

  it('answers every documented refusal with its own kind', async () => {
    const cases: Array<[number, Record<string, unknown>, Record<string, unknown>]> = [
      [400, { detail: { code: 'precondition_required', message: 'expected_artifact_version is required' } }, { kind: 'precondition-required' }],
      [400, { detail: { code: 'empty_patch', message: 'no artifact field to change' } }, { kind: 'invalid', code: 'empty_patch' }],
      [400, { detail: { code: 'invalid_patch', message: 'invalid artifact status' } }, { kind: 'invalid', code: 'invalid_patch' }],
      [409, { detail: { code: 'precondition_failed', message: 'artifact version 1 is not the current 2' } }, { kind: 'conflict' }],
      [409, { detail: { code: 'artifact_not_editable', message: 'artifact is no longer editable' } }, { kind: 'not-editable' }],
      [404, { detail: 'agent artifact not found' }, { kind: 'not-found' }],
    ];
    for (const [status, body, expected] of cases) {
      queue.length = 0;
      calls.length = 0;
      respond(status, body);
      const result = await reviseArtifact('alpha', 's1', 'agent_artifact_1', {
        expectedArtifactVersion: 1,
        title: '改一下',
      });
      expect(result).toMatchObject(expected);
    }
  });

  it('asks for an apply with versions and one operation id, never the text', async () => {
    respond(200, {
      status: 'applied',
      replayed: false,
      operation_id: 'req-1',
      artifact: { ...artifactSummary, status: 'applied', applied_operation_id: 'req-1' },
    });
    const applied = await applyArtifact('alpha', 's1', 'agent_artifact_1', {
      artifactVersion: 1,
      requestId: 'req-1',
      targetVersion: 'fp-9',
    });
    expect(calls[0].method).toBe('POST');
    expect(calls[0].url).toBe('/api/agent/sessions/s1/artifacts/agent_artifact_1/apply?project_id=alpha');
    expect(calls[0].body).toEqual({ artifact_version: 1, request_id: 'req-1', target_version: 'fp-9' });
    // The body the author reviewed lives on the server; re-sending it would let the
    // browser write text that was never staged.
    expect(calls[0].body).not.toHaveProperty('content');
    expect(applied).toMatchObject({ kind: 'ok', status: 'applied', replayed: false, operationId: 'req-1' });
    if (applied.kind === 'ok' && applied.artifact) expect(applied.artifact.applied_operation_id).toBe('req-1');

    respond(200, { status: 'applied', replayed: true, operation_id: 'req-1' });
    await applyArtifact('alpha', 's1', 'agent_artifact_1', { artifactVersion: 1, requestId: 'req-1' });
    expect(calls[1].body).toMatchObject({ target_version: null });
  });

  it('reads a 409 refusal as an answer and an unknown status as no answer at all', async () => {
    respond(409, { status: 'stale', detail: '目标文档已被改过', artifact: artifactSummary });
    expect(
      await applyArtifact('alpha', 's1', 'agent_artifact_1', { artifactVersion: 1, requestId: 'req-1' }),
    ).toMatchObject({ kind: 'ok', status: 'stale', detail: '目标文档已被改过' });

    // A status this app cannot name says nothing about whether the file changed, so it
    // must not be folded into the retry-with-the-same-id set nor into a refusal.
    respond(409, { status: 'written_by_magic' });
    expect(
      await applyArtifact('alpha', 's1', 'agent_artifact_1', { artifactVersion: 1, requestId: 'req-1' }),
    ).toEqual({ kind: 'failed', detail: '未认识的 apply 结果：written_by_magic' });

    respond(400, { detail: { code: 'precondition_required', message: 'request_id is required' } });
    expect(
      await applyArtifact('alpha', 's1', 'agent_artifact_1', { artifactVersion: 1, requestId: '' }),
    ).toEqual({ kind: 'precondition-required' });

    respond(404, { detail: 'agent artifact not found' });
    expect(
      await applyArtifact('alpha', 's1', 'gone', { artifactVersion: 1, requestId: 'req-1' }),
    ).toEqual({ kind: 'not-found' });

    respond(401, {});
    expect(
      await applyArtifact('alpha', 's1', 'a1', { artifactVersion: 1, requestId: 'req-1' }),
    ).toEqual({ kind: 'unauthorized' });
  });

  it('names C-AR-12 placement refusal on both the read and the write channel', async () => {
    // `bad_placement` is the server saying "this artifact has no derivable write target".
    // Folding it into "answer never came back" would tell the author the write is
    // unaccounted for when the server already answered that it would not happen.
    respond(409, { status: 'bad_placement', detail: '成果没有可替换的区间，未写入' });
    expect(
      await applyArtifact('alpha', 's1', 'a1', { artifactVersion: 1, requestId: 'req-1' }),
    ).toMatchObject({ kind: 'ok', status: 'bad_placement', detail: '成果没有可替换的区间，未写入' });

    respond(200, { status: 'bad_placement', detail: '成果没有可替换的区间，未写入' });
    expect(
      await previewArtifactApply('alpha', 's1', 'a1', { artifactVersion: 1, targetVersion: 'fp' }),
    ).toEqual({ kind: 'ok', status: 'bad_placement', detail: '成果没有可替换的区间，未写入' });

    // The list is a set, so a status added on the server and forgotten here fails this
    // assertion instead of quietly reaching the author as "结果未确认".
    expect([...APPLY_STATUSES].sort()).toEqual(
      [
        'applied',
        'already_applied',
        'bad_placement',
        'incomplete',
        'integrity',
        'not_staged',
        'outcome_unknown',
        'stale',
        'stale_version',
        'target_missing',
        'awaiting_target',
      ].sort(),
    );
  });

  it('reads an apply preview as the exact text the write would produce', async () => {
    respond(200, { status: 'ready', placement: 'splice', written_text: '前\n重写后的段落。\n后', target_version: 'fp-9' });
    const plan = await previewArtifactApply('alpha', 's1', 'agent_artifact_1', {
      artifactVersion: 1,
      targetVersion: 'fp-9',
    });
    expect(calls[0].method).toBe('GET');
    expect(calls[0].url).toBe(
      '/api/agent/sessions/s1/artifacts/agent_artifact_1/apply-preview?project_id=alpha&artifact_version=1&target_version=fp-9',
    );
    // A preview is a read: no body, no operation id to spend.
    expect(calls[0].body).toBeUndefined();
    expect(plan).toEqual({
      kind: 'ok',
      status: 'ready',
      placement: 'splice',
      writtenText: '前\n重写后的段落。\n后',
      targetVersion: 'fp-9',
    });
  });

  it('carries a whole chapter confirmation only from the reviewed preview, without submitting draft text', async () => {
    const hash = 'a'.repeat(64);
    respond(200, { status: 'ready', placement: 'replace', written_text: '净稿', target_version: 'fp-9',
      replacement_hash: hash, review_content: '净稿' });
    const plan = await previewArtifactApply('alpha', 's1', 'a1', { artifactVersion: 1, targetVersion: 'fp-9' });
    expect(plan).toMatchObject({ status: 'ready', replacementHash: hash, reviewContent: '净稿' });
    if (plan.kind !== 'ok' || plan.status !== 'ready') throw new Error('preview missing');
    respond(200, { status: 'applied' });
    await applyArtifact('alpha', 's1', 'a1', { artifactVersion: 1, targetVersion: 'fp-9',
      requestId: 'write', replacementHash: plan.replacementHash });
    expect(calls[1].body).toEqual({ artifact_version: 1, request_id: 'write', target_version: 'fp-9', replacement_hash: hash });
  });

  it('carries a refused preview, and refuses to invent a placement', async () => {
    respond(200, { status: 'stale', detail: '目标已经不是引用时的那一版' });
    expect(
      await previewArtifactApply('alpha', 's1', 'a1', { artifactVersion: 1, targetVersion: 'fp' }),
    ).toEqual({ kind: 'ok', status: 'stale', detail: '目标已经不是引用时的那一版' });

    respond(200, { status: 'ready', placement: 'overwrite_something', written_text: 'x' });
    expect(
      await previewArtifactApply('alpha', 's1', 'a1', { artifactVersion: 1, targetVersion: 'fp' }),
    ).toEqual({ kind: 'failed', detail: '未认识的写入落点：overwrite_something' });

    respond(400, { detail: { code: 'precondition_required', message: 'artifact_version is required' } });
    expect(await previewArtifactApply('alpha', 's1', 'a1', { artifactVersion: 1, targetVersion: 'fp' })).toEqual({
      kind: 'precondition-required',
    });
  });
});

describe('unknown 回合的落盘记录与对账（F04 / U11）', () => {
  it('按回合读 operation，缺 id 的行不算「这一笔没有记录」', async () => {
    respond(200, {
      operations: [
        {
          operation_id: 'op1',
          turn_id: 't1',
          tool_name: 'write_chapter',
          status: 'outcome_unknown',
          preview: { target: 'notes/ch08.md', summary: '替换第八章结尾', before_hash: 'be', after_hash: 'af' },
        },
      ],
    });
    const result = await fetchTurnOperations('alpha', 's1', 't1');
    expect(calls[0]).toMatchObject({
      method: 'GET',
      url: '/api/agent/sessions/s1/turns/t1/operations?project_id=alpha',
      body: undefined,
    });
    // 字段名照服务端写的那样回来（本文件的规矩），UI 自己投影。
    expect(result).toMatchObject({
      kind: 'ok',
      operations: [
        {
          operation_id: 'op1',
          turn_id: 't1',
          tool_name: 'write_chapter',
          status: 'outcome_unknown',
          preview: { target: 'notes/ch08.md', summary: '替换第八章结尾' },
        },
      ],
    });

    respond(404, { detail: 'agent turn not found' });
    expect(await fetchTurnOperations('alpha', 's1', 'gone')).toEqual({ kind: 'not-found' });

    respond(401, {});
    expect(await fetchTurnOperations('alpha', 's1', 't1')).toEqual({ kind: 'unauthorized' });

    // 少一个 operation_id 的行不能读成「没有落盘记录」：那等于把一笔可能已经写进文件的
    // 操作说成「什么都没发生」，正是这一条要防的那类误报。
    respond(200, { operations: [{ status: 'outcome_unknown' }] });
    expect(await fetchTurnOperations('alpha', 's1', 't1')).toMatchObject({ kind: 'failed' });
  });

  it('对账只送作者选的那一个判定', async () => {
    respond(200, {
      operation: { operation_id: 'op1', status: 'reconciled', result: { reconciled_as: 'applied', verified: true } },
      turn: { id: 't1', status: 'unknown' },
    });
    const result = await reconcileOperation('alpha', {
      sessionId: 's1',
      turnId: 't1',
      operationId: 'op1',
      decision: 'applied',
    });
    expect(calls[0].method).toBe('POST');
    expect(calls[0].url).toBe('/api/agent/sessions/s1/turns/t1/operations/op1/reconcile?project_id=alpha');
    // 判定之外一个字都不带：目标、内容、哈希都由服务端自己从库里读、自己算。
    expect(calls[0].body).toEqual({ decision: 'applied' });
    expect(result).toMatchObject({ kind: 'ok', operation: { operation_id: 'op1', status: 'reconciled' } });
    // 回合状态由服务端说了算，客户端不拿对账答案去改写成「成功」。
    expect(result).toMatchObject({ turn: { status: 'unknown' } });
  });

  it('409 是「证不上、账本没动」，不是可以重来的失败', async () => {
    // 服务端会重算目标文件哈希来核这个判定；对不上就是拒绝，operation 仍是 outcome_unknown。
    respond(409, { detail: 'current target hash does not prove the requested reconcile decision' });
    expect(
      await reconcileOperation('alpha', {
        sessionId: 's1',
        turnId: 't1',
        operationId: 'op1',
        decision: 'not_applied',
      }),
    ).toEqual({
      kind: 'refused',
      detail: 'current target hash does not prove the requested reconcile decision',
    });

    respond(404, { detail: 'agent operation not found' });
    expect(
      await reconcileOperation('alpha', {
        sessionId: 's1',
        turnId: 't1',
        operationId: 'gone',
        decision: 'applied',
      }),
    ).toEqual({ kind: 'not-found' });

    respond(401, {});
    expect(
      await reconcileOperation('alpha', {
        sessionId: 's1',
        turnId: 't1',
        operationId: 'op1',
        decision: 'applied',
      }),
    ).toEqual({ kind: 'unauthorized' });
  });

  it('判定集合与服务端那两种字面量对齐，多一个少一个都失败', async () => {
    // `AgentOperationReconcileRequest.decision` 只有这两种；这里漂移一次，
    // 下一次就是送一个服务端会 422 的值。
    expect([...RECONCILE_DECISIONS].sort()).toEqual(['applied', 'not_applied']);
  });
});

describe('fetchChildTranscript', () => {
  it('fetches child transcript steps with project_id and returns normalized shape', async () => {
    respond(200, {
      child_run_id: 'child-bg-1',
      complete: true,
      entry_count: 2,
      steps: [
        { index: 0, kind: 'task', summary: '核对第三章时间线' },
        { index: 1, kind: 'tool_call', tool_name: 'get_story_fact', is_error: false, summary: '读取事实 fact-1' },
      ],
    });
    const result = await fetchChildTranscript('alpha', 's1', 't1', 'child/1');
    expect(calls[0]).toMatchObject({
      method: 'GET',
      url: '/api/agent/sessions/s1/turns/t1/child-runs/child%2F1/transcript?project_id=alpha',
      body: undefined,
    });
    expect(result).toEqual({
      child_run_id: 'child-bg-1',
      complete: true,
      entry_count: 2,
      steps: [
        { index: 0, kind: 'task', summary: '核对第三章时间线' },
        { index: 1, kind: 'tool_call', tool_name: 'get_story_fact', is_error: false, summary: '读取事实 fact-1' },
      ],
    });
  });

  it('maps unauthorized and non-ok responses to failed results', async () => {
    respond(401, {});
    expect(await fetchChildTranscript('alpha', 's1', 't1', 'child-1')).toEqual({
      kind: 'failed',
      detail: 'unauthorized',
    });

    respond(404, { detail: 'transcript not found' });
    expect(await fetchChildTranscript('alpha', 's1', 't1', 'child-1')).toEqual({
      kind: 'failed',
      detail: 'transcript not found',
    });
  });
});

describe('子代理追问', () => {
  it('只向目标子代理发自然语言和请求标识，并从过程响应读回终态', async () => {
    const child = { child_run_id: 'next', status: 'planned', continued_from_child_run_id: 'c/1', instruction: '接着查' };
    respond(202, { child });
    expect(await sendChildMessage('甲', 's/1', 't1', 'c/1', '接着查', 'r1')).toEqual({ child });
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/agent/sessions/s%2F1/turns/t1/child-runs/c%2F1/messages?project_id=%E7%94%B2',
      body: { message: '接着查', request_id: 'r1' },
    });
    respond(200, { child_run_id: 'next', steps: [], child: { ...child, status: 'failed' } });
    expect(await fetchChildTranscript('甲', 's/1', 't1', 'next')).toMatchObject({ child: { status: 'failed' } });
  });

  it('拒绝把空响应或不相关的子任务当作追问成功', async () => {
    for (const body of [{}, { child: { child_run_id: 'other', continued_from_child_run_id: 'wrong' } }]) {
      respond(200, body);
      expect(await sendChildMessage('p', 's1', 't1', 'c1', '核对', 'r1')).toMatchObject({ kind: 'failed' });
    }
    respond(409, { detail: { code: 'root_budget_exhausted', message: '本次任务的请求额度已用完。' } });
    expect(await sendChildMessage('p', 's1', 't1', 'c1', '核对', 'r1')).toEqual({
      kind: 'failed', detail: '本次任务的请求额度已用完。',
    });
  });
});
