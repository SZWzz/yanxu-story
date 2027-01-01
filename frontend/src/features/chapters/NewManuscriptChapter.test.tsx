import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { createStoryChapter, fetchChapters, type StoryChapterRow } from '../../services/story';
import { fetchDocumentOperation } from '../../services/documents';
import { NewManuscriptChapter } from './NewManuscriptChapter';

vi.mock('../../services/story', () => ({
  createStoryChapter: vi.fn(), fetchChapters: vi.fn(), invalidateChapters: vi.fn(),
}));
vi.mock('../../services/documents', () => ({ fetchDocumentOperation: vi.fn() }));

const row = { project_id: 'book', id: 'c1', title: '灯塔', note_path: '章节/灯塔.md', status: 'drafting' } as StoryChapterRow;
const onCreated = vi.fn();
const onClose = vi.fn();
const mount = () => render(<NewManuscriptChapter projectId="book" onCreated={onCreated} onClose={onClose} />);
function submit() {
  fireEvent.change(screen.getByRole('textbox', { name: '章节标题' }), { target: { value: ' 灯塔 ' } });
  fireEvent.click(screen.getByRole('button', { name: '建立并开始写作' }));
}
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
  vi.mocked(createStoryChapter).mockResolvedValue({ kind: 'ok', chapter: row });
});

it('同名章节只写入新路径，空正文，作者确认前不建章', async () => {
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [row] });
  const path = '章节/灯塔-2.md';
  vi.mocked(createStoryChapter).mockResolvedValue({ kind: 'ok', chapter: { ...row, id: 'c2', note_path: path } });
  mount();
  expect(createStoryChapter).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: '建立并开始写作' })).toHaveProperty('disabled', true);
  submit();
  await waitFor(() => expect(onCreated).toHaveBeenCalledWith(path));
  expect(createStoryChapter).toHaveBeenCalledWith('book', {
    title: '灯塔', note_path: path, status: 'drafting', content: '', operation_id: expect.any(String),
  });
});

it('结果未知时只凭同一操作的成功回执和本书的目录定位，核对不会重发', async () => {
  vi.mocked(createStoryChapter).mockResolvedValue({ kind: 'unknown-outcome', detail: 'timeout' });
  vi.mocked(fetchDocumentOperation)
    .mockResolvedValueOnce({ kind: 'ok', status: 'running', errorCode: null })
    .mockResolvedValue({ kind: 'ok', status: 'applied', errorCode: null });
  mount();
  submit();
  const check = await screen.findByRole('button', { name: '核对创建结果' });
  const intent = vi.mocked(createStoryChapter).mock.calls[0][1].operation_id;
  expect(fetchDocumentOperation).toHaveBeenCalledWith('book', intent);
  expect(onCreated).not.toHaveBeenCalled();
  vi.mocked(fetchChapters).mockResolvedValueOnce({ kind: 'ok', chapters: [{ ...row, project_id: 'other' }] });
  fireEvent.click(check);
  await screen.findByText(/还没找到/);
  expect(onCreated).not.toHaveBeenCalled();
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [row] });
  fireEvent.click(screen.getByRole('button', { name: '核对创建结果' }));
  await waitFor(() => expect(onCreated).toHaveBeenCalledWith(row.note_path));
  expect(createStoryChapter).toHaveBeenCalledTimes(1);
  expect(fetchDocumentOperation).toHaveBeenLastCalledWith('book', intent);
});

it('读目录失败时不猜测空目录、不写入', async () => {
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'failed', detail: 'timeout' });
  mount();
  submit();
  expect((await screen.findByRole('alert')).textContent).toContain('目录');
  expect(createStoryChapter).not.toHaveBeenCalled();
});

it('创建时离开作品，迟到的回执不会打开另一作品的文件', async () => {
  let finish!: (value: Awaited<ReturnType<typeof createStoryChapter>>) => void;
  vi.mocked(createStoryChapter).mockReturnValue(new Promise(resolve => { finish = resolve; }));
  const { unmount } = mount();
  submit();
  await waitFor(() => expect(createStoryChapter).toHaveBeenCalledTimes(1));
  unmount();
  await act(async () => { finish({ kind: 'ok', chapter: row }); });
  expect(onCreated).not.toHaveBeenCalled();
});
