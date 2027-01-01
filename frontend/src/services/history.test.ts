import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  DIFF_COLLECTIONS,
  createCommit,
  createCommitTag,
  deleteCommitTag,
  fetchCommitDiff,
  fetchCommitPage,
  fetchCommits,
  restoreCommit,
} from './history';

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

function commit(over: Record<string, unknown> = {}) {
  return {
    id: 'commit_1',
    project_id: 'alpha',
    message: '第一章定稿',
    author: 'author',
    parent_id: null,
    created_at: '2026-09-20T10:00:00',
    ...over,
  };
}

/** A diff body in the shape `StoryStateStore.diff_commit` actually answers with. */
function diffBody(over: Record<string, unknown> = {}) {
  const collections: Record<string, unknown> = {};
  for (const name of DIFF_COLLECTIONS) collections[name] = { added: [], removed: [], changed: [] };
  return {
    project_id: 'alpha',
    base_commit_id: 'commit_1',
    target_commit_id: null,
    project_changed: false,
    ...collections,
    ...over,
  };
}

beforeEach(() => {
  calls.length = 0;
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe('story history client', () => {
  it('writes a marker only to the intended version and reads exact deletion receipts', async () => {
    const name = '一校 / 二校';
    respond(201, { tag: { name, commit_id: 'next' } });
    expect((await createCommitTag('alpha', 'next', name, 'previous')).kind).toBe('ok');
    expect(calls[0].body).toEqual({ name, expected_commit_id: 'previous' });
    respond(200, { name, deleted: true });
    expect((await deleteCommitTag('alpha', name, 'next')).kind).toBe('ok');
    const url = new URL(calls[1].url, 'http://localhost');
    expect(url.pathname).toBe('/api/story/commit-tags');
    expect(url.searchParams.get('name')).toBe(name);
    expect(url.searchParams.get('expected_commit_id')).toBe('next');
  });

  it('treats a mismatched or interrupted tag result as unconfirmed', async () => {
    respond(201, { tag: { name: '一校', commit_id: 'other' } });
    expect((await createCommitTag('alpha', 'next', '一校')).kind).toBe('unknown');
    respond(200, { name: '二校', deleted: true });
    expect((await deleteCommitTag('alpha', '一校', 'next')).kind).toBe('unknown');
    respond(502);
    expect((await createCommitTag('alpha', 'next', '一校')).kind).toBe('unknown');
    expect((await deleteCommitTag('alpha', '一校', 'next')).kind).toBe('unknown');
  });

  it('rejects a foreign or duplicated marker before it can be moved', async () => {
    const tag = { name: '初版', commit_id: 'commit_1' };
    for (const tags of [[{ ...tag, project_id: 'foreign' }], [tag, tag], [null]]) {
      respond(200, { commits: [commit()], tags });
      expect((await fetchCommitPage('alpha')).kind).toBe('failed');
    }
  });

  it('refuses a mixed project timeline before exposing any row', async () => {
    respond(200, { commits: [commit(), commit({ project_id: 'other', id: 'foreign' })] });
    expect((await fetchCommits('alpha')).kind).toBe('failed');
    expect((await fetchCommitPage('alpha')).kind).toBe('failed');
  });

  it.each([
    { project_id: 'other' },
    { base_commit_id: 'other' },
    { target_commit_id: 'other' },
    { project_changed: 'unknown' },
    { entities: { added: [null], removed: [], changed: [] } },
    { entities: { added: [{ id: 'ent_a' }], removed: [{ id: 'ent_a' }], changed: [] } },
    { entities: { added: [], removed: [], changed: [{ id: 'ent_a', before: {}, after: { id: 'ent_b' } }] } },
    { entities: { added: [], removed: [], changed: [{ id: 'ent_a', before: { project_id: 'other' }, after: {} }] } },
  ])('rejects a malformed or unrelated comparison %j', async body => {
    respond(200, diffBody(body));
    expect((await fetchCommitDiff('alpha', 'commit_1')).kind).toBe('failed');
  });

  it('checks the requested comparison target and the saved message', async () => {
    respond(200, diffBody());
    expect((await fetchCommitDiff('alpha', 'commit_1', 'commit_2')).kind).toBe('failed');
    respond(200, commit({ project_id: 'other' }));
    expect((await createCommit('alpha', '第一章定稿')).kind).toBe('unknown');
    respond(200, commit());
    expect((await createCommit('alpha', '另一条修改')).kind).toBe('unknown');
  });

  it('requires two distinct versions in the current project after a restore', async () => {
    for (const checkpoint of [null, commit({ id: 'before', project_id: 'other' }), commit({ id: 'after' })]) {
      respond(200, { restored_from: 'commit_1', checkpoint, commit: commit({ id: 'after' }) });
      expect((await restoreCommit('alpha', 'commit_1')).kind).toBe('unknown');
    }
  });

  it.each([408, 500, 503])('leaves interrupted version writes unconfirmed (%i)', async status => {
    respond(status, {});
    expect((await createCommit('alpha', '交稿')).kind).toBe('unknown');
    expect((await restoreCommit('alpha', 'commit_1')).kind).toBe('unknown');
  });

  it('reads the commit list for one project and keeps the server’s order', async () => {
    respond(200, { commits: [commit({ id: 'newer' }), commit({ id: 'older' })] });
    const result = await fetchCommits('alpha');
    expect(calls[0].method).toBe('GET');
    expect(calls[0].url).toContain('/api/story/commits?project_id=alpha');
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    //  newest-first is the server's `ORDER BY created_at DESC`; the panel must not re-sort it.
    expect(result.commits.map((row) => row.id)).toEqual(['newer', 'older']);
    expect(result.commits[0].parent_id).toBeNull();
  });

  it('treats a list it cannot parse as a failure, never as "no history yet"', async () => {
    respond(200, { project_id: 'alpha' });
    await expect(fetchCommits('alpha')).resolves.toMatchObject({ kind: 'failed' });

    respond(200, { commits: [{ id: 'no_project_id' }] });
    await expect(fetchCommits('alpha')).resolves.toMatchObject({
      kind: 'failed',
      detail: 'malformed commit row',
    });
  });

  it('turns the server’s three id lists into counts and keeps sample ids', async () => {
    respond(
      200,
      diffBody({
        entities: {
          added: [{ id: 'ent_a' }, { id: 'ent_b' }],
          removed: [{ id: 'ent_c' }],
          changed: [{ id: 'ent_d', before: {}, after: {} }],
        },
        project_changed: true,
      }),
    );
    const result = await fetchCommitDiff('alpha', 'commit_1');
    expect(calls[0].url).toContain('/api/story/commits/commit_1/diff?project_id=alpha');
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.diff.baseCommitId).toBe('commit_1');
    expect(result.diff.targetCommitId).toBeNull();
    expect(result.diff.projectChanged).toBe(true);
    const entities = result.diff.collections.find((item) => item.name === 'entities');
    expect(entities).toMatchObject({ added: 2, removed: 1, changed: 1 });
    expect(entities?.sample).toEqual(['ent_a', 'ent_b', 'ent_c']);
    // Every other group the server answered with is still reported — the panel decides what
    // to hide, the client does not silently drop collections it finds boring.
    expect(result.diff.collections).toHaveLength(DIFF_COLLECTIONS.length);
  });

  it('reads a dropped collection as a shape change, not as "this commit changed nothing"', async () => {
    const body = diffBody();
    delete (body as Record<string, unknown>).facts;
    respond(200, body);
    await expect(fetchCommitDiff('alpha', 'commit_1')).resolves.toMatchObject({
      kind: 'failed',
      detail: 'diff 里认不出 facts 这一组',
    });
  });

  it('keeps the server’s own reason for a refusal', async () => {
    respond(400, { detail: 'commit belongs to another project' });
    await expect(fetchCommitDiff('alpha', 'commit_x')).resolves.toEqual({
      kind: 'refused',
      message: 'commit belongs to another project',
      code: 'http_400',
    });

    respond(404, { detail: 'commit not found' });
    await expect(restoreCommit('alpha', 'gone')).resolves.toEqual({ kind: 'not-found', message: 'commit not found', code: 'http_404' });

    respond(401, {});
    await expect(fetchCommits('alpha')).resolves.toEqual({ kind: 'unauthorized' });
  });

  it('posts an empty body for restore and only calls it ok when the answer names that commit', async () => {
    respond(200, {
      restored_from: 'commit_1',
      checkpoint: commit({ id: 'commit_cp' }),
      commit: commit({ id: 'commit_after', message: 'Restore commit_1' }),
    });
    const result = await restoreCommit('alpha', 'commit_1');
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/story/commits/commit_1/restore?project_id=alpha',
      body: {},
    });
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    // The checkpoint and the restore commit are both the server's rows.
    expect(result.checkpoint?.id).toBe('commit_cp');
    expect(result.commit.message).toBe('Restore commit_1');

    // An answer that points somewhere else is not a success we get to relabel.
    respond(200, { restored_from: 'commit_other', commit: commit(), checkpoint: null });
    await expect(restoreCommit('alpha', 'commit_1')).resolves.toMatchObject({ kind: 'unknown' });

    // Nor is a 200 that forgot the row.
    respond(200, { restored_from: 'commit_1' });
    await expect(restoreCommit('alpha', 'commit_1')).resolves.toMatchObject({ kind: 'unknown' });
  });

  it('creates a commit through the same route and reports the row the server made', async () => {
    respond(200, commit({ id: 'commit_new', parent_id: 'commit_1', message: '第二稿交稿' }));
    const result = await createCommit('alpha', '第二稿交稿');
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/story/commits?project_id=alpha',
      body: { message: '第二稿交稿' },
    });
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.row).toMatchObject({ id: 'commit_new', parent_id: 'commit_1', message: '第二稿交稿' });

    respond(400, { detail: 'message is required' });
    await expect(createCommit('alpha', '   ')).resolves.toMatchObject({
      kind: 'refused',
      message: 'message is required',
    });
  });

  it('encodes a commit id so an odd id cannot escape its path segment', async () => {
    respond(200, diffBody());
    await fetchCommitDiff('alpha', '../../etc/passwd');
    // The separators have to be neutralised: an id is one path segment, not a route.
    expect(calls[0].url).toContain('/api/story/commits/..%2F..%2Fetc%2Fpasswd/diff');
  });
});
