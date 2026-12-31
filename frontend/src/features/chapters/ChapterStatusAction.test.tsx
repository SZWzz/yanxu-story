import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { fetchStoryChapter } from '../../services/story';
import { changeChapterStatus, readChapterStatusOperation } from '../../services/chapterStatus';
import { useDocumentsStore } from '../../state/documents';
import { ChapterStatusAction } from './ChapterStatusAction';

vi.mock('../../services/story', () => ({ fetchStoryChapter: vi.fn(), invalidateChapters: vi.fn() }));
vi.mock('../../services/chapterStatus', () => ({ changeChapterStatus: vi.fn(), readChapterStatusOperation: vi.fn() }));
const chapter = { id: 'ch1', title: '雨夜', note_path: '雨夜.md', status: 'planned',
  current_revision_id: 'rev1', updated_at: 'time1', content_hash: 'hash1', content: '已保存正文。' };
beforeEach(() => {
  vi.clearAllMocks(); sessionStorage.clear(); useDocumentsStore.getState().reset();
  vi.mocked(fetchStoryChapter).mockResolvedValue({ kind: 'ok', chapter } as never);
  vi.mocked(changeChapterStatus).mockResolvedValue({ kind: 'ok', result: {
    chapter_id: 'ch1', status: 'completed', current_revision_id: 'rev1', updated_at: 'time2',
    operation_id: 'op1', commit_id: 'commit1',
  } });
});

it('读取保存版本并明确确认以后才改变状态，不提交正文', async () => {
  const onChanged = vi.fn();
  render(<ChapterStatusAction projectId="alpha" chapterId="ch1" status="planned" onChanged={onChanged} />);
  fireEvent.click(screen.getByRole('button', { name: '确认本章完成' }));
  await screen.findByText('已保存正文。');
  expect(changeChapterStatus).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '确认完成' }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledOnce());
  expect(changeChapterStatus).toHaveBeenCalledWith('alpha', 'ch1', {
    status: 'completed', expected_revision_id: 'rev1', expected_updated_at: 'time1',
    expected_content_hash: 'hash1', operation_id: expect.any(String),
  });
});

it('有本地未保存正文时不允许确认旧的保存版本', async () => {
  useDocumentsStore.getState().openDocument({ documentId: 'doc1', path: '雨夜.md', content: '原文', fingerprint: 'fp' });
  useDocumentsStore.getState().updateDraft('doc1', '未保存的新句子');
  render(<ChapterStatusAction projectId="alpha" chapterId="ch1" status="planned" />);
  fireEvent.click(screen.getByRole('button', { name: '确认本章完成' }));
  expect(await screen.findByText(/正文有未保存修改/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: '确认完成' })).toBeNull();
  expect(changeChapterStatus).not.toHaveBeenCalled();
});

it('结果未知时保留原操作号，重新打开先核对回执，不重新发送', async () => {
  vi.mocked(changeChapterStatus).mockResolvedValue({ kind: 'unknown' });
  vi.mocked(readChapterStatusOperation).mockResolvedValue({ kind: 'pending' });
  const view = render(<ChapterStatusAction projectId="alpha" chapterId="ch1" status="planned" />);
  fireEvent.click(screen.getByRole('button', { name: '确认本章完成' }));
  await screen.findByText('已保存正文。');
  fireEvent.click(screen.getByRole('button', { name: '确认完成' }));
  await screen.findByRole('button', { name: '核对操作结果' });
  const operation = vi.mocked(changeChapterStatus).mock.calls[0][2].operation_id;
  view.unmount();
  render(<ChapterStatusAction projectId="alpha" chapterId="ch1" status="planned" />);
  fireEvent.click(screen.getByRole('button', { name: '确认本章完成' }));
  fireEvent.click(await screen.findByRole('button', { name: '核对操作结果' }));
  await waitFor(() => expect(readChapterStatusOperation).toHaveBeenCalledWith('alpha', 'ch1', operation));
  expect(changeChapterStatus).toHaveBeenCalledTimes(1);
});

it('实际已完成时不能继续确认过时的完成操作', async () => {
  vi.mocked(fetchStoryChapter).mockResolvedValue({kind:'ok',chapter:{...chapter,status:'completed'}} as never);
  const reload = vi.fn();
  render(<ChapterStatusAction projectId="alpha" chapterId="ch1" status="planned" onChanged={reload} />);
  fireEvent.click(screen.getByRole('button', {name:'确认本章完成'}));
  await waitFor(() => expect(reload).toHaveBeenCalledOnce());
  expect(screen.getByRole('alert').textContent).toContain('状态已变化');
  expect(screen.queryByRole('button', {name:'确认完成'})).toBeNull();
  expect(changeChapterStatus).not.toHaveBeenCalled();
});
