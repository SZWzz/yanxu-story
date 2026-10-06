/**
 * 索引状态/刷新的 typed client（SV07）。
 *
 * 这一层只做两件事：把服务端字段解析成界面能用的形状，以及**拒绝缺身份的伪成功**。
 * 一个缺 `project_id`/`job_id` 的 200 响应不是"状态就绪"，一个不认识的 job 状态也不是
 * 成功或失败——都必须是 `failed`，界面才不会显示一个假的"索引就绪"。
 */

import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import {
  cancelIndexJob,
  fetchIndexJob,
  fetchIndexStatus,
  requestIndexRefresh,
  runIndexJob,
} from './retrieval';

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
    return new Response(JSON.stringify(next.body), {
      status: next.status,
      headers: { 'content-type': 'application/json' },
    });
  }) as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
});

const statusPayload = {
  project_id: 'alpha',
  phase: 'dirty',
  backend: 'python',
  backend_reason: 'import-ModuleNotFoundError',
  generation_id: 'gen-1',
  index_revision: 2,
  ready_documents: 3,
  dirty_documents: 1,
  chunk_count: 12,
  coverage: 0.75,
  refresh_job_id: 'job_9',
};

describe('fetchIndexStatus', () => {
  it('reads one project-scoped status without creating anything', async () => {
    respond(200, statusPayload);

    const result = await fetchIndexStatus('alpha');

    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(calls).toEqual([{ method: 'GET', url: '/api/story/rag/index/status?project_id=alpha', body: undefined }]);
    expect(result.status).toMatchObject({
      projectId: 'alpha',
      phase: 'dirty',
      backend: 'python',
      backendReason: 'import-ModuleNotFoundError',
      indexRevision: 2,
      readyDocuments: 3,
      dirtyDocuments: 1,
      chunkCount: 12,
      coverage: 0.75,
      refreshJobId: 'job_9',
    });
  });

  it('refuses a status that belongs to another project instead of writing it into this one', async () => {
    respond(200, { ...statusPayload, project_id: 'beta' });
    const result = await fetchIndexStatus('alpha');
    expect(result.kind).toBe('failed');
  });

  it('refuses an unknown phase or backend rather than showing a made-up state', async () => {
    respond(200, { ...statusPayload, phase: 'almost-ready' });
    expect((await fetchIndexStatus('alpha')).kind).toBe('failed');
    respond(200, { ...statusPayload, backend: 'numpy' });
    expect((await fetchIndexStatus('alpha')).kind).toBe('failed');
  });

  it('reports a network failure rather than pretending the index is ready', async () => {
    globalThis.fetch = (async () => {
      throw new TypeError('network down');
    }) as typeof fetch;
    expect(await fetchIndexStatus('alpha')).toEqual({ kind: 'failed', detail: 'network' });
  });
});

describe('requestIndexRefresh', () => {
  it('sends request_id and mode, and maps the queued job', async () => {
    respond(202, { project_id: 'alpha', job_id: 'job_1', status: 'queued', reused: false });

    const result = await requestIndexRefresh('alpha', 'req-1', 'full');

    expect(calls).toEqual([{
      method: 'POST',
      url: '/api/story/rag/index/refresh?project_id=alpha',
      body: { request_id: 'req-1', mode: 'full' },
    }]);
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.job).toMatchObject({ projectId: 'alpha', jobId: 'job_1', status: 'queued' });
  });

  it('maps a server refusal with its own code', async () => {
    respond(409, { detail: { code: 'idempotency_conflict', message: 'same request_id, different body' } });
    expect(await requestIndexRefresh('alpha', 'req-1', 'changed')).toEqual({
      kind: 'refused',
      code: 'idempotency_conflict',
      message: 'same request_id, different body',
    });
  });

  it('refuses an accepted response that carries no job identity', async () => {
    respond(202, { project_id: 'alpha', status: 'queued' });
    const result = await requestIndexRefresh('alpha', 'req-1', 'changed');
    expect(result.kind).toBe('failed');
  });
});

describe('job reads and actions', () => {
  const jobPayload = {
    id: 'job_1', project_id: 'alpha', task: 'story.rag_index.refresh', status: 'failed',
    error: { code: 'rag_index_provider_unavailable', message: 'the embedding provider was unavailable' },
  };

  it('reads the original job by its id for reconciliation', async () => {
    respond(200, jobPayload);
    const result = await fetchIndexJob('alpha', 'job_1');
    expect(calls[0]).toEqual({ method: 'GET', url: '/api/story/jobs/job_1?project_id=alpha', body: undefined });
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.job).toMatchObject({
      jobId: 'job_1',
      status: 'failed',
      errorCode: 'rag_index_provider_unavailable',
    });
  });

  it('runs and cancels the same job id, each through its own endpoint', async () => {
    respond(200, { ...jobPayload, status: 'succeeded', error: null });
    expect((await runIndexJob('alpha', 'job_1')).kind).toBe('ok');
    expect(calls[0]).toEqual({
      method: 'POST', url: '/api/story/jobs/job_1/run?project_id=alpha', body: {},
    });

    respond(200, { ...jobPayload, status: 'canceled', error: null });
    expect((await cancelIndexJob('alpha', 'job_1')).kind).toBe('ok');
    expect(calls[1]).toEqual({
      method: 'POST', url: '/api/story/jobs/job_1/cancel?project_id=alpha', body: undefined,
    });
  });

  it('refuses an unknown job status instead of folding it into success or failure', async () => {
    respond(200, { ...jobPayload, status: 'probably-fine' });
    expect((await fetchIndexJob('alpha', 'job_1')).kind).toBe('failed');
  });

  it('refuses a job response whose identity does not match the request', async () => {
    respond(200, { ...jobPayload, id: 'job_other' });
    expect((await fetchIndexJob('alpha', 'job_1')).kind).toBe('failed');
  });
});
