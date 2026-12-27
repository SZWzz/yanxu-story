import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ImportManuscriptDialog } from './ImportManuscriptDialog';

describe('ImportManuscriptDialog', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('previews split chapters from uploaded file and commits them', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          project_id: 'book-1',
          source_filename: 'novel.txt',
          format: 'txt',
          encoding: 'utf-8',
          split_mode: 'auto',
          total_chars: 120,
          items: [
            { index: 1, title: '第一章 雨夜', filename: '01-第一章 雨夜.md', content: '正文一', char_count: 50 },
            { index: 2, title: '第二章 孤灯', filename: '02-第二章 孤灯.md', content: '正文二', char_count: 70 },
          ],
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          project_id: 'book-1',
          created: 2,
          registered_chapters: 2,
        }),
      });
    vi.stubGlobal('fetch', fetchMock);
    const onImported = vi.fn();

    render(
      <ImportManuscriptDialog
        projectId="book-1"
        onClose={vi.fn()}
        onImported={onImported}
      />,
    );

    const fileInput = screen.getByLabelText('选择存稿文件');
    const file = new File(['第一章 雨夜\n正文一\n第二章 孤灯\n正文二'], 'novel.txt', { type: 'text/plain' });
    fireEvent.change(fileInput, { target: { files: [file] } });

    expect(await screen.findByTestId('import-preview-list')).toBeTruthy();
    expect(screen.getByText('第一章 雨夜')).toBeTruthy();
    expect(screen.getByText('第二章 孤灯')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /确认导入/ }));
    await waitFor(() => expect(onImported).toHaveBeenCalledWith({ created: 2, registeredChapters: 2 }));
    expect(String(fetchMock.mock.calls[0][0])).toContain('/api/notes/import/preview?project_id=book-1');
    expect(String(fetchMock.mock.calls[1][0])).toContain('/api/notes/import/commit?project_id=book-1');
  });
});
