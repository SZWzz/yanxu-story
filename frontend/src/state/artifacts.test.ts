import { beforeEach, describe, expect, it, vi } from 'vitest';

import { artifactsForTurn, useArtifactsStore } from './artifacts';
import {
  applyArtifact,
  fetchArtifact,
  fetchArtifactPage,
  previewArtifactApply,
  reviseArtifact,
  type AgentArtifactRow,
} from '../services/agent';
import { readDocument } from '../services/documents';

vi.mock('../services/agent', () => ({
  fetchArtifactPage: vi.fn(),
  fetchArtifact: vi.fn(),
  reviseArtifact: vi.fn(),
  applyArtifact: vi.fn(),
  previewArtifactApply: vi.fn(),
}));

// The operation id must stay the real generator: these tests are about one id being
// reused, and a stubbed constant would make that assertion pass on its own.
vi.mock('../services/documents', async () => {
  const actual = await vi.importActual<typeof import('../services/documents')>('../services/documents');
  return { ...actual, readDocument: vi.fn() };
});

const row = (overrides: Partial<AgentArtifactRow> = {}): AgentArtifactRow => ({
  artifact_id: 'a1',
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
  content_chars: 4,
  source_manifest: {},
  status: 'staged',
  incomplete: false,
  applicable: true,
  applied_operation_id: null,
  created_at: '2026-09-20T10:00:00+00:00',
  updated_at: '2026-09-20T10:00:00+00:00',
  ...overrides,
});

const page = (artifacts: AgentArtifactRow[], nextCursor: string | null = null, hasMore = false) => ({
  kind: 'ok' as const,
  artifacts,
  nextCursor,
  hasMore,
});

beforeEach(() => {
  vi.clearAllMocks();
  useArtifactsStore.getState().reset();
  vi.mocked(fetchArtifactPage).mockResolvedValue(page([row()]));
  vi.mocked(fetchArtifact).mockResolvedValue({ kind: 'ok', artifact: row({ content: '夜色压下来。' }) });
  vi.mocked(readDocument).mockResolvedValue({
    kind: 'ok',
    path: 'drafts/ch1.md',
    content: '原正文',
    fingerprint: 'fp-new',
    truncated: false,
  });
});

describe('artifact store', () => {
  it('loads the page of the session it was pointed at', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    const state = useArtifactsStore.getState();
    expect(state.status).toBe('ready');
    expect(state.rows.map((item) => item.artifact_id)).toEqual(['a1']);
    expect(fetchArtifactPage).toHaveBeenCalledWith('alpha', 's1', { limit: 20, cursor: undefined });
  });

  it('drops a page that arrives after the author left the session', async () => {
    let releaseFirst: (value: ReturnType<typeof page>) => void = () => {};
    vi.mocked(fetchArtifactPage).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          releaseFirst = resolve;
        }),
    );
    const first = useArtifactsStore.getState().load('alpha', 's1');
    await useArtifactsStore.getState().load('alpha', 's2');

    releaseFirst(page([row({ artifact_id: 'late' })]));
    await first;

    expect(useArtifactsStore.getState().sessionId).toBe('s2');
    expect(useArtifactsStore.getState().rows.map((item) => item.artifact_id)).toEqual(['a1']);
  });

  it('fetches a body once, then reuses it', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    await useArtifactsStore.getState().openBody('alpha', 's1', 'a1');
    await useArtifactsStore.getState().openBody('alpha', 's1', 'a1');

    expect(fetchArtifact).toHaveBeenCalledTimes(1);
    expect(useArtifactsStore.getState().bodies.a1?.content).toBe('夜色压下来。');
  });

  it('keeps the server row after a revision and reports the outcome', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(reviseArtifact).mockResolvedValueOnce({
      kind: 'ok',
      artifact: row({ artifact_version: 2, title: '改后', content: '新正文' }),
    });

    const outcome = await useArtifactsStore.getState().revise('alpha', 's1', 'a1', {
      expectedArtifactVersion: 1,
      title: '改后',
    });

    expect(outcome).toBe('ok');
    expect(useArtifactsStore.getState().rows[0].artifact_version).toBe(2);
    expect(useArtifactsStore.getState().notice).toBeNull();
  });

  it('re-reads the page when the version it held was stale', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(reviseArtifact).mockResolvedValueOnce({ kind: 'conflict' });
    vi.mocked(fetchArtifactPage).mockClear();

    const outcome = await useArtifactsStore.getState().revise('alpha', 's1', 'a1', {
      expectedArtifactVersion: 1,
      title: '覆盖别人',
    });

    expect(outcome).toBe('conflict');
    // A silent overwrite would be the worst outcome here: the author must see the
    // version that is actually stored before trying again.
    expect(fetchArtifactPage).toHaveBeenCalled();
    // The re-read must not swallow the reason: `detail` belongs to loading, this note
    // belongs to the author's action.
    expect(useArtifactsStore.getState().detail).toBe('');
    await Promise.resolve();
    expect(useArtifactsStore.getState().notice).toContain('正在读取最新版本');
  });

  it('says so when the artifact can no longer be edited', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(reviseArtifact).mockResolvedValueOnce({ kind: 'not-editable' });
    expect(
      await useArtifactsStore.getState().revise('alpha', 's1', 'a1', {
        expectedArtifactVersion: 1,
        status: 'discarded',
      }),
    ).toBe('not-editable');
    expect(useArtifactsStore.getState().notice).toContain('不能再改写');
    // Changing session clears it with the rest of that session's view.
    await useArtifactsStore.getState().load('alpha', 's2');
    expect(useArtifactsStore.getState().notice).toBeNull();
  });

  it('refreshes only for the artifact frames of the session on screen', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(fetchArtifactPage).mockClear();

    useArtifactsStore.getState().noteArtifactEvent('s1', 'run_finished');
    useArtifactsStore.getState().noteArtifactEvent('s2', 'artifact_staged');
    expect(fetchArtifactPage).not.toHaveBeenCalled();

    useArtifactsStore.getState().noteArtifactEvent('s1', 'artifact_staged');
    await Promise.resolve();
    expect(fetchArtifactPage).toHaveBeenCalledTimes(1);
  });

  it('forgets the whole page when the project is left', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    useArtifactsStore.getState().forgetProject('beta');
    expect(useArtifactsStore.getState().rows).toHaveLength(1);
    useArtifactsStore.getState().forgetProject('alpha');
    expect(useArtifactsStore.getState().rows).toEqual([]);
    expect(useArtifactsStore.getState().projectId).toBeNull();
  });

  it('applies with one request id and reuses it when the answer was lost', async () => {
    vi.mocked(applyArtifact).mockResolvedValue({ kind: 'failed', detail: 'network' });
    const first = await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
      artifactVersion: 1,
      targetVersion: 'fp-1',
    });
    expect(first).toBe('failed');
    const requestId = vi.mocked(applyArtifact).mock.calls[0][3].requestId;
    expect(requestId).toMatch(/[0-9a-f-]{8,}/);

    vi.mocked(applyArtifact).mockResolvedValue({
      kind: 'ok',
      status: 'applied',
      replayed: true,
      operationId: requestId,
      artifact: row({ status: 'applied', applied_operation_id: 'replayed-by-me' }),
    });
    const second = await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
      artifactVersion: 1,
      targetVersion: 'fp-1',
    });
    expect(second).toBe('applied');
    // 重发必须用同一个 id：换一个 id 再打一次就真的又写了一遍。
    expect(vi.mocked(applyArtifact).mock.calls[1][3].requestId).toBe(requestId);
    // Compared as a list, so a row that never arrived fails as an assertion instead of
    // throwing on an undefined element.
    expect(
      useArtifactsStore
        .getState()
        .rows.map((item) => `${item.artifact_id}:${item.status}:${item.applied_operation_id}`),
    ).toEqual(['a1:applied:replayed-by-me']);
  });

  it('keeps a terminal refusal retryable only with the same id it was answered with', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(applyArtifact).mockResolvedValueOnce({ kind: 'ok', status: 'stale', detail: '目标已被改过' });
    expect(
      await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
        artifactVersion: 1,
        targetVersion: 'fp-1',
      }),
    ).toBe('stale');
    expect(useArtifactsStore.getState().notice).toContain('目标已被改过');

    // 目标变了就必须重读后再决定，旧的 operation id 不再复用。
    const before = vi.mocked(applyArtifact).mock.calls.length;
    vi.mocked(applyArtifact).mockResolvedValueOnce({
      kind: 'ok',
      status: 'applied',
      replayed: false,
      operationId: 'fresh',
      artifact: row({ status: 'applied', applied_operation_id: 'fresh' }),
    });
    expect(
      await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
        artifactVersion: 1,
        targetVersion: 'fp-2',
      }),
    ).toBe('applied');
    expect(vi.mocked(applyArtifact).mock.calls[before][3].requestId).not.toBe(
      vi.mocked(applyArtifact).mock.calls[before - 1][3].requestId,
    );
  });

  it('spends the id on a placement refusal instead of calling it an unanswered write', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(applyArtifact).mockResolvedValueOnce({
      kind: 'ok',
      status: 'bad_placement',
      detail: '成果没有可替换的区间，未写入',
    });
    expect(
      await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
        artifactVersion: 1,
        targetVersion: 'fp-1',
      }),
    ).toBe('bad-placement');
    expect(useArtifactsStore.getState().notice).toContain('认不出可写入的落点');

    // A refusal the server already answered must not be re-sent under the old id: the
    // next attempt is a fresh intent, so it mints a fresh operation id.
    const firstCallId = vi.mocked(applyArtifact).mock.calls[0][3].requestId;
    vi.mocked(applyArtifact).mockResolvedValueOnce({ kind: 'failed', detail: 'x' });
    await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
      artifactVersion: 1,
      targetVersion: 'fp-1',
    });
    expect(vi.mocked(applyArtifact).mock.calls[1][3].requestId).not.toBe(firstCallId);
  });

  it('marks an outcome_unknown attempt as unresolved without claiming applied', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(applyArtifact).mockResolvedValueOnce({
      kind: 'ok',
      status: 'outcome_unknown',
      detail: 'a matching operation is still running',
    });
    expect(
      await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
        artifactVersion: 1,
        targetVersion: 'fp-1',
      }),
    ).toBe('outcome-unknown');
    expect(useArtifactsStore.getState().rows[0].status).toBe('staged');
    expect(useArtifactsStore.getState().notice).toContain('未确认');
  });

  it('re-reads the page when the version it held was superseded by a revision', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(fetchArtifactPage).mockClear();
    vi.mocked(applyArtifact).mockResolvedValueOnce({
      kind: 'ok',
      status: 'stale_version',
      detail: '成果已修订到第 2 版',
    });
    expect(
      await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
        artifactVersion: 1,
        targetVersion: 'fp-1',
      }),
    ).toBe('stale-version');
    // Offering the same dead version again would just fail again; the author has to see
    // the version that is really stored.
    expect(fetchArtifactPage).toHaveBeenCalled();
    expect(useArtifactsStore.getState().notice).toContain('已经修订过');
  });

  it('reads the target once and keeps the version it read', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');

    expect(await useArtifactsStore.getState().readTarget('alpha', 's1', 'a1')).toBe('ok');
    expect(await useArtifactsStore.getState().readTarget('alpha', 's1', 'a1')).toBe('ok');
    expect(readDocument).toHaveBeenCalledTimes(1);
    expect(vi.mocked(readDocument).mock.calls[0][1]).toBe('doc-1');
    expect(useArtifactsStore.getState().targets.a1).toMatchObject({
      fingerprint: 'fp-new',
      content: '原正文',
    });
  });

  it('will not claim a version from a truncated read', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(readDocument).mockResolvedValueOnce({
      kind: 'ok',
      path: 'drafts/ch1.md',
      content: '半份',
      fingerprint: 'fp-new',
      truncated: true,
    });
    expect(await useArtifactsStore.getState().readTarget('alpha', 's1', 'a1')).toBe('truncated');
    expect(useArtifactsStore.getState().targets.a1).toBeUndefined();
    expect(useArtifactsStore.getState().notice).toContain('摘要');
  });

  it('refuses to compare against a target the artifact is not bound to', async () => {
    await useArtifactsStore
      .getState()
      .load('alpha', 's1');
    vi.mocked(fetchArtifactPage).mockResolvedValueOnce(page([row({ target_document_id: null, applicable: false })]));
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(readDocument).mockClear();

    expect(await useArtifactsStore.getState().readTarget('alpha', 's1', 'a1')).toBe('not-bound');
    // Asking the server for document "null" would be a request for something nobody chose.
    expect(readDocument).not.toHaveBeenCalled();
    expect(useArtifactsStore.getState().notice).toContain('没有绑定目标文档');
  });

  it('says which target it could not read', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(readDocument).mockResolvedValueOnce({ kind: 'failed', detail: 'document not found' });
    expect(await useArtifactsStore.getState().readTarget('alpha', 's1', 'a1')).toBe('failed');
    expect(useArtifactsStore.getState().notice).toContain('读不到目标文档');
    expect(useArtifactsStore.getState().targets.a1).toBeUndefined();
  });

  it('drops the target read the server just called stale', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    expect(await useArtifactsStore.getState().readTarget('alpha', 's1', 'a1')).toBe('ok');
    vi.mocked(applyArtifact).mockResolvedValueOnce({ kind: 'ok', status: 'stale', detail: '目标已被改过' });
    expect(
      await useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
        artifactVersion: 1,
        targetVersion: 'fp-new',
      }),
    ).toBe('stale');
    // Holding the old read would let the author press 应用 again on a version the server
    // has already refused.
    expect(useArtifactsStore.getState().targets.a1).toBeUndefined();
  });

  it('does not write an apply answer that arrives after the author left', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    let release: (value: { kind: 'ok'; status: 'applied'; artifact: AgentArtifactRow }) => void = () => {};
    vi.mocked(applyArtifact).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          release = resolve;
        }),
    );
    const attempt = useArtifactsStore.getState().apply('alpha', 's1', 'a1', {
      artifactVersion: 1,
      targetVersion: 'fp-1',
    });
    await useArtifactsStore.getState().load('alpha', 's2');
    release({
      kind: 'ok',
      status: 'applied',
      artifact: row({ artifact_id: 'late-row', session_id: 's2', status: 'applied' }),
    });

    expect(await attempt).toBe('failed');
    // A late answer must not land in the view that replaced it: the row it carries
    // belongs to a session nobody is looking at any more.
    expect(useArtifactsStore.getState().rows.map((item) => item.artifact_id)).toEqual(['a1']);
    // The held id goes with the rest of that view, and that is safe: a later re-send
    // from a fresh visit is refused by the artifact's own `already_applied` status.
  });

  it('compares against the text the server says it would write', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok',
      status: 'ready',
      placement: 'splice',
      writtenText: '第一章的开头。\n重写后的段落。',
      targetVersion: 'fp-new',
    });

    expect(await useArtifactsStore.getState().compare('alpha', 's1', 'a1')).toBe('ok');
    // 先读到目标，再拿那一版去问服务器：偏移是那一版上的坐标。
    expect(previewArtifactApply).toHaveBeenCalledWith('alpha', 's1', 'a1', {
      artifactVersion: 1,
      targetVersion: 'fp-new',
    });
    expect(useArtifactsStore.getState().previews.a1).toMatchObject({
      kind: 'ready',
      placement: 'splice',
      writtenText: '第一章的开头。\n重写后的段落。',
    });
  });

  it('keeps a refused preview visible and the write closed', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(previewArtifactApply).mockResolvedValueOnce({
      kind: 'ok',
      status: 'stale',
      detail: '目标已经不是引用时的那一版，请重新引用选段后再应用',
    });

    expect(await useArtifactsStore.getState().compare('alpha', 's1', 'a1')).toBe('refused');
    expect(useArtifactsStore.getState().previews.a1).toMatchObject({
      kind: 'refused',
      status: 'stale',
    });
  });

  it('drops the computed write when the author revises the artifact', async () => {
    await useArtifactsStore.getState().load('alpha', 's1');
    vi.mocked(previewArtifactApply).mockResolvedValue({
      kind: 'ok',
      status: 'ready',
      placement: 'replace',
      writtenText: '新文本',
      targetVersion: 'fp-new',
    });
    await useArtifactsStore.getState().compare('alpha', 's1', 'a1');
    expect(useArtifactsStore.getState().previews.a1?.kind).toBe('ready');

    vi.mocked(reviseArtifact).mockResolvedValueOnce({
      kind: 'ok',
      artifact: row({ artifact_version: 2, content: '作者改过的文本' }),
    });
    await useArtifactsStore.getState().revise('alpha', 's1', 'a1', {
      expectedArtifactVersion: 1,
      content: '作者改过的文本',
    });
    // 作者改过一个字，服务器算出来的那一版就作废了：必须重新算，不能拿旧结果去写。
    expect(useArtifactsStore.getState().previews.a1).toBeUndefined();
    expect(await useArtifactsStore.getState().compare('alpha', 's1', 'a1')).toBe('ok');
    expect(previewArtifactApply).toHaveBeenLastCalledWith('alpha', 's1', 'a1', {
      artifactVersion: 2,
      targetVersion: 'fp-new',
    });
  });

  it('groups rows by the turn that produced them', () => {
    const rows = [row({ artifact_id: 'a1', turn_id: 't1' }), row({ artifact_id: 'a2', turn_id: 't2' })];
    expect(artifactsForTurn(rows, 't1').map((item) => item.artifact_id)).toEqual(['a1']);
    expect(artifactsForTurn(rows, 't3')).toEqual([]);
  });
});
