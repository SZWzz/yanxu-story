import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchChapterWorkflow, isFailedAttempt, locatorKey, locatorLabel } from './workflowService';
import type { ChapterWorkflowItem, WorkflowLocator } from './types';

function stub(status: number, body: unknown) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => Response.json(body, { status }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

const runLocator: WorkflowLocator = { kind: 'narrative_run', run_id: 'run_1' };
const candidateLocator: WorkflowLocator = { kind: 'draft_candidate', candidate_id: 'cand_1', run_id: 'run_1' };
const artifactLocator: WorkflowLocator = {
  kind: 'agent_artifact', session_id: 's1', turn_id: 't1', artifact_id: 'a1',
};

function item(overrides: Partial<ChapterWorkflowItem> = {}): ChapterWorkflowItem {
  return {
    key: 'run:run_1',
    kind: 'outline',
    title: '提纲',
    status: 'succeeded',
    updated_at: '2026-10-04T00:00:01Z',
    freshness: { state: 'fresh', reason: '' },
    base_revision_id: 'rev_1',
    source_hash: null,
    source_kind: 'outline_result',
    source_id: 'run_1',
    selection_source: null,
    locator: runLocator,
    error_code: null,
    ...overrides,
  };
}

beforeEach(() => {
  vi.unstubAllGlobals();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('chapter workflow client', () => {
  it('sends the explicit project id, chapter id and paging options', async () => {
    const fetchMock = stub(200, {
      project_id: 'alpha', chapter_id: 'ch_1', chapter_revision_id: 'rev_1',
      chapter_content_hash: 'h', projection_fingerprint: 'fp', items: [], latest_attempt: null,
      next_cursor: null, has_more: false,
    });

    await fetchChapterWorkflow('alpha', 'ch_1', { limit: 20, cursor: 'c1' });

    const url = String(fetchMock.mock.calls[0]?.[0]);
    expect(url).toContain('/api/story/chapters/ch_1/workflow');
    expect(url).toContain('project_id=alpha');
    expect(url).toContain('limit=20');
    expect(url).toContain('cursor=c1');
  });

  it('maps 404/401/409/refused/network to distinct results', async () => {
    stub(404, {});
    expect(await fetchChapterWorkflow('alpha', 'ch_1')).toEqual({ kind: 'not-found' });

    stub(401, {});
    expect(await fetchChapterWorkflow('alpha', 'ch_1')).toEqual({ kind: 'unauthorized' });

    stub(409, { detail: { code: 'blueprint_cursor_stale' } });
    expect(await fetchChapterWorkflow('alpha', 'ch_1', { cursor: 'c' })).toEqual({ kind: 'stale' });

    stub(400, { detail: { code: 'scope_invalid', message: '章节不存在。' } });
    expect(await fetchChapterWorkflow('alpha', 'ch_1')).toEqual({ kind: 'refused', message: '章节不存在。' });

    vi.stubGlobal('fetch', vi.fn(async (_url: string, _init?: RequestInit) => { throw new TypeError('Failed to fetch'); }));
    expect(await fetchChapterWorkflow('alpha', 'ch_1')).toEqual({ kind: 'failed', detail: 'network' });
  });

  it('refuses a malformed page instead of rendering half of it', async () => {
    stub(200, { project_id: 'alpha' });

    expect(await fetchChapterWorkflow('alpha', 'ch_1')).toEqual({ kind: 'failed', detail: 'malformed_page' });
  });

  it('lets an abort propagate rather than reporting a failure', async () => {
    const abortError = new Error('aborted');
    abortError.name = 'AbortError';
    vi.stubGlobal('fetch', vi.fn(async (_url: string, _init?: RequestInit) => { throw abortError; }));

    await expect(fetchChapterWorkflow('alpha', 'ch_1')).rejects.toThrow('aborted');
  });

  it('labels and keys each locator without guessing a chapter', () => {
    expect(locatorLabel(runLocator)).toBe('运行 run_1');
    expect(locatorLabel(candidateLocator)).toBe('候选 cand_1');
    expect(locatorLabel(artifactLocator)).toBe('会话成果 a1');
    expect(locatorKey(runLocator)).toBe('run:run_1');
    expect(locatorKey(candidateLocator)).toBe('candidate:cand_1');
    expect(locatorKey(artifactLocator)).toBe('artifact:s1:t1:a1');
  });

  it('treats failed, canceled and unknown attempts as failures, not as success', () => {
    expect(isFailedAttempt(null)).toBe(false);
    expect(isFailedAttempt(item({ status: 'failed' }))).toBe(true);
    expect(isFailedAttempt(item({ status: 'canceled' }))).toBe(true);
    expect(isFailedAttempt(item({ status: 'outcome_unknown' }))).toBe(true);
    expect(isFailedAttempt(item({ status: 'succeeded' }))).toBe(false);
  });
});
