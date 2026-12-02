import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createCommit, fetchCommitDiff, fetchCommits, restoreCommit } from '../../services/history';
import { useHistoryStore } from '../../state/history';
import { HistoryPanel } from './HistoryPanel';
import type { CommitRow } from '../../services/history';

vi.mock('../../services/history', () => ({
  fetchCommits: vi.fn(async () => ({ kind: 'ok', commits: [] })),
  fetchCommitDiff: vi.fn(),
  restoreCommit: vi.fn(),
  createCommit: vi.fn(async () => ({ kind: 'failed', detail: 'not stubbed' })),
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

async function mount() {
  render(<HistoryPanel projectId="alpha" />);
  await waitFor(() => expect(fetchCommits).toHaveBeenCalled());
  await act(async () => {});
}

beforeEach(() => {
  useHistoryStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchCommits).mockResolvedValue({ kind: 'ok', commits: [] });
});

describe('history panel', () => {
  it('keeps the version explanation until the server confirms the new commit', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [] });
    let finishCreate: (value: unknown) => void = () => {};
    vi.mocked(createCommit).mockImplementationOnce(
      () => new Promise((resolve) => { finishCreate = resolve; }) as never,
    );
    await mount();

    const input = screen.getByRole('textbox', { name: '本版说明' }) as HTMLInputElement;
    fireEvent.change(input, { target: { value: '第三章修订稿' } });
    fireEvent.click(screen.getByRole('button', { name: '存为新版本' }));
    expect(createCommit).toHaveBeenCalledWith('alpha', '第三章修订稿');
    expect(input.value).toBe('第三章修订稿');

    finishCreate({ kind: 'ok', row: row({ message: '第三章修订稿' }) });
    await waitFor(() => expect(input.value).toBe(''));
  });

  it('keeps the version explanation when creating a commit is refused', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [] });
    vi.mocked(createCommit).mockResolvedValueOnce({
      kind: 'refused', message: 'revision conflict', code: 'http_409',
    });
    await mount();

    const input = screen.getByRole('textbox', { name: '本版说明' }) as HTMLInputElement;
    fireEvent.change(input, { target: { value: '第三章修订稿' } });
    fireEvent.click(screen.getByRole('button', { name: '存为新版本' }));

    await screen.findByRole('status');
    expect(input.value).toBe('第三章修订稿');
  });

  it('does not submit the version form while the IME is choosing a candidate', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [] });
    await mount();

    const input = screen.getByRole('textbox', { name: '本版说明' }) as HTMLInputElement;
    fireEvent.change(input, { target: { value: '第三章修订稿' } });
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true, keyCode: 229 });

    expect(createCommit).not.toHaveBeenCalled();
    expect(input.value).toBe('第三章修订稿');
  });

  it('lists the commits the server returned, with the message it stored', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({
      kind: 'ok',
      commits: [row(), row({ id: 'commit_0', message: '开场白改写', author: 'agent' })],
    });
    await mount();

    const rows = screen.getAllByTestId('history-commit-row');
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('第一章定稿');
    expect(rows[0].textContent).toContain('commit_1');
    expect(rows[1].textContent).toContain('开场白改写');
    expect(rows[1].textContent).toContain('agent');
  });

  it('says the list could not be read instead of showing "no commits yet"', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await mount();

    expect(screen.getByText(/读不到故事历史：network/)).toBeTruthy();
    expect(screen.queryByText(/还没有一条提交/)).toBeNull();
  });

  it('shows only the groups the server reported as changed', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await mount();
    vi.mocked(fetchCommitDiff).mockResolvedValueOnce({
      kind: 'ok',
      diff: {
        baseCommitId: 'commit_1',
        targetCommitId: null,
        projectChanged: false,
        collections: [
          { name: 'entities', added: 2, removed: 1, changed: 0, sample: ['ent_a'] },
          { name: 'facts', added: 0, removed: 0, changed: 0, sample: [] },
        ],
      },
    });

    fireEvent.click(screen.getByRole('button', { name: '看差异' }));
    await waitFor(() => expect(fetchCommitDiff).toHaveBeenCalledWith('alpha', 'commit_1'));

    const shown = await screen.findByTestId('history-diff');
    expect(shown.textContent).toContain('设定');
    expect(shown.textContent).toContain('2 新增');
    expect(shown.textContent).toContain('1 删除');
    // 没有变化的那一组不占位置：作者要看的是"这一版和现在差在哪"。
    expect(shown.textContent).not.toContain('事实');
    expect(screen.queryByTestId('history-collection-facts')).toBeNull();
  });

  it('says so when a commit really does match the current structured state', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await mount();
    vi.mocked(fetchCommitDiff).mockResolvedValueOnce({
      kind: 'ok',
      diff: {
        baseCommitId: 'commit_1',
        targetCommitId: null,
        projectChanged: false,
        collections: [{ name: 'entities', added: 0, removed: 0, changed: 0, sample: [] }],
      },
    });

    fireEvent.click(screen.getByRole('button', { name: '看差异' }));
    await waitFor(() => expect(screen.getByTestId('history-diff').textContent).toContain('没有差异'));
  });

  it('makes the author confirm before a restore, and the confirmation says what it does not undo', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await mount();

    const trigger = screen.getByRole('button', { name: '回到这一版' });
    fireEvent.click(trigger);
    const dialog = await screen.findByRole('alertdialog', { name: '确认回到这一版' });
    expect(dialog.textContent).toContain('第一章定稿');
    // 最容易误解的一句：恢复只回退结构化状态，正文文件不动。
    expect(dialog.textContent).toContain('Markdown');
    expect(dialog.textContent).toContain('不会');
    // 确认之前，一次写都没有发生。
    expect(restoreCommit).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '先不恢复' }));
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    expect(document.activeElement).toBe(trigger);
    expect(restoreCommit).not.toHaveBeenCalled();
  });

  it('restores only through the server route, once', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await mount();
    vi.mocked(restoreCommit).mockResolvedValueOnce({
      kind: 'ok',
      commit: row({ id: 'commit_after' }),
      checkpoint: null,
    });

    fireEvent.click(screen.getByRole('button', { name: '回到这一版' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认回到这一版' }));

    await waitFor(() => expect(restoreCommit).toHaveBeenCalledTimes(1));
    expect(restoreCommit).toHaveBeenCalledWith('alpha', 'commit_1');
    // 服务端确认之后重新读列表：面板上的行仍然是服务端的答复。
    await waitFor(() => expect(fetchCommits).toHaveBeenCalledTimes(2));
    expect((await screen.findByRole('status')).textContent).toContain('正文文件没有被改动');
  });

  it('locks the row buttons while a restore is in flight', async () => {
    // 恢复之后 store 会重读列表：这里让每次读取都答同样的两行，才谈得上"按钮又活了"。
    vi.mocked(fetchCommits).mockResolvedValue({
      kind: 'ok',
      commits: [row(), row({ id: 'commit_2', message: '第二版' })],
    });
    await mount();
    let release: (value: unknown) => void = () => {};
    vi.mocked(restoreCommit).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }) as never,
    );

    fireEvent.click(screen.getAllByRole('button', { name: '回到这一版' })[0]);
    fireEvent.click(await screen.findByRole('button', { name: '确认回到这一版' }));
    await waitFor(() => expect(restoreCommit).toHaveBeenCalledTimes(1));

    // 一次正典写还没回话，就不该能再开第二次确认。
    const triggers = screen.getAllByRole('button', { name: '回到这一版' });
    expect(triggers).toHaveLength(2);
    expect(triggers[0].hasAttribute('disabled')).toBe(true);
    expect(triggers[1].hasAttribute('disabled')).toBe(true);

    release({ kind: 'ok', commit: row({ id: 'commit_after' }), checkpoint: null });
    await waitFor(() => expect(screen.getAllByRole('button', { name: '回到这一版' })[0].hasAttribute('disabled')).toBe(false));
  });

  it('keeps a refusal on screen and leaves the rows alone', async () => {
    vi.mocked(fetchCommits).mockResolvedValueOnce({ kind: 'ok', commits: [row()] });
    await mount();
    vi.mocked(restoreCommit).mockResolvedValueOnce({
      kind: 'refused',
      message: 'commit belongs to another project',
      code: 'http_400',
    });

    fireEvent.click(screen.getByRole('button', { name: '回到这一版' }));
    fireEvent.click(await screen.findByRole('button', { name: '确认回到这一版' }));

    const notice = await screen.findByRole('status');
    expect(notice.textContent).toContain('没有被执行');
    expect(notice.textContent).toContain('commit belongs to another project');
    expect(screen.getAllByTestId('history-commit-row')).toHaveLength(1);
  });
});
