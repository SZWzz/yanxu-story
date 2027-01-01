import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createCommit,
  fetchCommitDiff,
  fetchCommits,
  restoreCommit,
  type CommitRow,
} from '../services/history';
import { useHistoryStore } from './history';

vi.mock('../services/history', () => ({
  fetchCommits: vi.fn(async () => ({ kind: 'ok', commits: [] })),
  fetchCommitDiff: vi.fn(),
  restoreCommit: vi.fn(),
  createCommit: vi.fn(),
}));

function row(over: Partial<CommitRow> = {}): CommitRow {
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

const diff = (over: Record<string, unknown> = {}) => ({
  kind: 'ok' as const,
  diff: {
    baseCommitId: 'commit_1',
    targetCommitId: null,
    projectChanged: false,
    collections: [
      { name: 'entities', added: 2, removed: 0, changed: 1, sample: ['ent_a'] },
      { name: 'facts', added: 0, removed: 0, changed: 0, sample: [] },
    ],
    ...over,
  },
});

beforeEach(() => {
  useHistoryStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchCommits).mockResolvedValue({ kind: 'ok', commits: [] });
});

describe('history store', () => {
  it('holds the commit list the server gave, for one project', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await useHistoryStore.getState().load('alpha');
    const state = useHistoryStore.getState();
    expect(fetchCommits).toHaveBeenCalledWith('alpha');
    expect(state.commits.map((item) => item.id)).toEqual(['commit_1']);
    expect(state.detail).toBe('');
  });

  it('says the list could not be read instead of leaving the panel on "no commits"', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await useHistoryStore.getState().load('alpha');

    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await useHistoryStore.getState().load('alpha');
    const state = useHistoryStore.getState();
    expect(state.commits).toEqual([]);
    expect(state.detail).toContain('连接中断');
  });

  it('opens the diff the server computed, and a stale answer cannot overwrite a newer one', async () => {
    await useHistoryStore.getState().load('alpha');
    vi.mocked(fetchCommitDiff).mockResolvedValueOnce(diff());
    await useHistoryStore.getState().openDiff('alpha', 'commit_1');
    expect(fetchCommitDiff).toHaveBeenCalledWith('alpha', 'commit_1');
    expect(useHistoryStore.getState().diff?.collections[0]).toMatchObject({ name: 'entities', added: 2 });

    // 关掉之后才回来的旧答复，不能再把 diff 填回面板。
    useHistoryStore.getState().closeDiff();
    let release: (value: unknown) => void = () => {};
    vi.mocked(fetchCommitDiff).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }) as never,
    );
    const pending = useHistoryStore.getState().openDiff('alpha', 'commit_1');
    await vi.waitFor(() => expect(fetchCommitDiff).toHaveBeenCalledTimes(2));
    useHistoryStore.getState().closeDiff();
    release(diff({ collections: [{ name: 'entities', added: 99, removed: 0, changed: 0, sample: [] }] }));
    await pending;
    expect(useHistoryStore.getState().diff).toBeNull();
  });

  it('a refused diff is the server’s sentence, and it blocks the restore path', async () => {
    await useHistoryStore.getState().load('alpha');
    vi.mocked(fetchCommitDiff).mockResolvedValueOnce({
      kind: 'refused',
      message: 'commit belongs to another project',
      code: 'http_400',
    });
    await useHistoryStore.getState().openDiff('alpha', 'commit_x');
    const state = useHistoryStore.getState();
    expect(state.diff).toBeNull();
    expect(state.diffDetail).toContain('commit belongs to another project');
  });

  it('a restore re-reads the list instead of splicing in a guessed row', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await useHistoryStore.getState().load('alpha');
    expect(fetchCommits).toHaveBeenCalledTimes(1);

    vi.mocked(restoreCommit).mockResolvedValueOnce({
      kind: 'ok',
      commit: row({ id: 'commit_after', message: 'Restore commit_1' }),
      checkpoint: row({ id: 'commit_cp' }),
      skippedChapters: [],
    });
    vi.mocked(fetchCommits).mockResolvedValueOnce({
      kind: 'ok',
      commits: [row({ id: 'commit_after' }), row({ id: 'commit_cp' }), row()],
    });

    expect(await useHistoryStore.getState().restore('commit_1')).toBe('ok');
    expect(restoreCommit).toHaveBeenCalledWith('alpha', 'commit_1');
    expect(fetchCommits).toHaveBeenCalledTimes(2);
    const state = useHistoryStore.getState();
    expect(state.commits.map((item) => item.id)).toEqual(['commit_after', 'commit_cp', 'commit_1']);
    // 作者必须知道 markdown 没被回滚 —— 这是这条链路上最容易误解的一句话。
    expect(state.notice).toContain('Markdown');
    expect(state.notice).not.toContain('undefined');
  });

  it('a refused restore keeps the list and says nothing was done', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await useHistoryStore.getState().load('alpha');
    vi.mocked(restoreCommit).mockResolvedValueOnce({
      kind: 'refused',
      message: 'commit belongs to another project',
      code: 'http_400',
    });

    expect(await useHistoryStore.getState().restore('commit_x')).toBe('refused');
    const state = useHistoryStore.getState();
    expect(state.notice).toContain('没有被执行');
    expect(state.notice).toContain('commit belongs to another project');
    expect(state.commits.map((item) => item.id)).toEqual(['commit_1']);
    expect(fetchCommits).toHaveBeenCalledTimes(1);
  });

  it('an answer that never came back is not reported as a success', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await useHistoryStore.getState().load('alpha');
    vi.mocked(restoreCommit).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });

    expect(await useHistoryStore.getState().restore('commit_1')).toBe('failed');
    const state = useHistoryStore.getState();
    expect(state.notice).toContain('恢复没有回话');
    expect(state.restoring).toBeNull();
  });

  it('a create prepends the row the server returned', async () => {
    await useHistoryStore.getState().load('alpha');
    vi.mocked(createCommit).mockResolvedValueOnce({
      kind: 'ok',
      row: row({ id: 'commit_new', message: '第二稿交稿', parent_id: null }),
    });

    expect(await useHistoryStore.getState().create('第二稿交稿')).toBe('ok');
    const state = useHistoryStore.getState();
    expect(state.commits.map((item) => item.id)).toEqual(['commit_new']);
    expect(state.notice).toContain('第二稿交稿');
  });

  it('a refused create never reaches the list', async () => {
    await useHistoryStore.getState().load('alpha');
    vi.mocked(createCommit).mockResolvedValueOnce({
      kind: 'refused',
      message: 'message is required',
      code: 'http_400',
    });

    expect(await useHistoryStore.getState().create('')).toBe('refused');
    const state = useHistoryStore.getState();
    expect(state.commits).toEqual([]);
    expect(state.notice).toContain('message is required');
  });

  it('drops the face when the project is left, and keeps a late list out', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await useHistoryStore.getState().load('alpha');
    expect(useHistoryStore.getState().commits).toHaveLength(1);

    let release: (value: unknown) => void = () => {};
    vi.mocked(fetchCommits).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }) as never,
    );
    const pending = useHistoryStore.getState().load('alpha');
    await vi.waitFor(() => expect(fetchCommits).toHaveBeenCalledTimes(2));
    useHistoryStore.getState().forgetProject('alpha');
    release({ kind: 'ok', commits: [row({ id: 'late' })] });
    await pending;
    expect(useHistoryStore.getState().commits).toEqual([]);
  });

  it('a restore for another project never fires', async () => {
    await useHistoryStore.getState().load('alpha');
    useHistoryStore.getState().forgetProject('alpha');
    expect(await useHistoryStore.getState().restore('commit_1')).toBe('failed');
    expect(restoreCommit).not.toHaveBeenCalled();
    expect(createCommit).not.toHaveBeenCalled();
  });
});
