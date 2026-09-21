import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  activateLongTerm,
  fetchMemoryFace,
  forgetLongTerm,
  proposeLongTerm,
  replaceShortTerm,
} from './memory';

type Call = { method: string; url: string; body: unknown };
const calls: Call[] = [];

function respond(status = 200, body: unknown = {}) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({
        method: String(init?.method ?? 'GET'),
        url: String(input),
        body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
      });
      return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
    }),
  );
}

function row(over: Record<string, unknown> = {}) {
  return {
    id: 'agent_memory_1',
    project_id: 'alpha',
    agent_id: 'agent_1',
    kind: 'preference',
    title: '短句',
    content: '喜欢短句',
    summary: '',
    status: 'candidate',
    confidence: 0.5,
    revision: 1,
    created_at: '',
    updated_at: '',
    ...over,
  };
}

beforeEach(() => {
  calls.length = 0;
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe('agent memory client', () => {
  it('keeps the server’s two lists apart', async () => {
    respond(200, {
      project_id: 'alpha',
      agent: { status: 'available' },
      short_term: { content: '本轮记要', revision: 3 },
      memories: [row({ id: 'active_1', status: 'active' })],
      candidates: [row({ id: 'cand_1' })],
    });
    const result = await fetchMemoryFace('alpha');
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.face.active.map((item) => item.id)).toEqual(['active_1']);
    expect(result.face.candidates.map((item) => item.id)).toEqual(['cand_1']);
    expect(result.face.shortTerm?.revision).toBe(3);
    expect(calls[0].url).toContain('project_id=alpha');
  });

  it('refuses to read a malformed face as "no memories"', async () => {
    respond(200, { project_id: 'alpha' });
    await expect(fetchMemoryFace('alpha')).resolves.toMatchObject({
      kind: 'failed',
      detail: 'memory 响应形状不认识',
    });
  });

  it('proposes a long-term memory and reports the status the server gave it', async () => {
    respond(201, { project_id: 'alpha', agent_id: 'agent_1', memory: row() });
    const created = await proposeLongTerm('alpha', { kind: 'preference', content: '喜欢短句', title: '短句' });
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/agent/memory/long-term?project_id=alpha',
      body: { kind: 'preference', content: '喜欢短句', title: '短句', summary: '' },
    });
    expect(created.kind).toBe('ok');
    if (created.kind !== 'ok') return;
    // 「候选」是服务器说出来的，界面不自己盖章。
    expect(created.row.status).toBe('candidate');
  });

  it('carries the revision precondition into activate, forget and short-term replace', async () => {
    respond(200, { memory: row({ status: 'active', revision: 2 }) });
    await activateLongTerm('alpha', 'agent_memory_1', 1);
    expect(calls[0]).toMatchObject({
      method: 'POST',
      url: '/api/agent/memory/agent_memory_1/activate?project_id=alpha',
      body: { expected_revision: 1 },
    });

    respond(200, { memory: row({ status: 'forgotten' }) });
    await forgetLongTerm('alpha', 'agent_memory_1', 2);
    expect(calls[1]).toMatchObject({ method: 'DELETE', body: { expected_revision: 2 } });

    respond(200, { memory: row({ id: 'short_term', content: '新的本轮记要' }) });
    await replaceShortTerm('alpha', '新的本轮记要', null);
    // 首次写没有版本可比：不能把 null 当成 revision 0 发出去。
    expect(calls[2].body).toEqual({ content: '新的本轮记要' });
  });

  it('maps a revision conflict to a refusal with the server’s own code', async () => {
    respond(409, { detail: { code: 'revision_conflict', message: 'memory revision moved' } });
    await expect(activateLongTerm('alpha', 'agent_memory_1', 1)).resolves.toEqual({
      kind: 'refused',
      code: 'revision_conflict',
      message: 'memory revision moved',
    });

    respond(404, { detail: 'memory not found' });
    await expect(forgetLongTerm('alpha', 'gone', 1)).resolves.toEqual({ kind: 'not-found' });

    // 404 的形状怎么措辞不重要：不存在的行不是一条"拒绝"。
    respond(404, { detail: { code: 'not_found', message: 'memory not found' } });
    await expect(activateLongTerm('alpha', 'gone', 1)).resolves.toEqual({ kind: 'not-found' });

    respond(401, {});
    await expect(fetchMemoryFace('alpha')).resolves.toEqual({ kind: 'unauthorized' });
  });
});
