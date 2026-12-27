import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('./services', () => ({
  fetchBlueprintOutline: vi.fn(),
}));

import { fetchBlueprintOutline } from './services';
import { BookOutlineView } from './BookOutlineView';
import type { BlueprintOutlineChapter, BlueprintOutlinePage } from './types';

function chapter(overrides: Partial<BlueprintOutlineChapter> = {}): BlueprintOutlineChapter {
  return {
    chapter_id: 'ch_1',
    title: '第一章',
    note_path: '章节/1.md',
    status: 'draft',
    scope_key: 'chapter:ch_1',
    alignment: 'adopted',
    adopted_revision_id: 'rev_1',
    content_hash: 'h',
    purpose: '让主角第一次看见灯塔',
    outline: [
      { id: 'beat-1', text: '雾里先听见钟声' },
      { id: 'beat-2', text: '灯火才亮' },
    ],
    diagnostics: [],
    ...overrides,
  };
}

function page(items: BlueprintOutlineChapter[], nextCursor: string | null = null): BlueprintOutlinePage {
  return { items, next_cursor: nextCursor, has_more: nextCursor !== null };
}

beforeEach(() => {
  vi.resetAllMocks();
});

describe('BookOutlineView', () => {
  it('shows adopted chapter purpose and outline beats, and opens the chapter blueprint', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({
      kind: 'ok',
      value: page([
        chapter(),
        chapter({
          chapter_id: 'ch_2',
          title: '第二章',
          scope_key: 'chapter:ch_2',
          alignment: 'legacy',
          purpose: '未采用的目的',
          outline: [{ id: 'beat-3', text: '未采用的大纲' }],
        }),
      ]),
    });
    const onOpenChapter = vi.fn();
    render(<BookOutlineView projectId="alpha" onOpenChapter={onOpenChapter} />);

    expect(await screen.findByText(/让主角第一次看见灯塔/)).toBeTruthy();
    expect(screen.getByText('雾里先听见钟声')).toBeTruthy();
    expect(screen.getByText('灯火才亮')).toBeTruthy();
    expect(screen.getByText('有内容，尚未采用')).toBeTruthy();
    expect(screen.queryByText('未采用的大纲')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '第一章' }));
    expect(onOpenChapter).toHaveBeenCalledWith('chapter:ch_1');
    fireEvent.click(screen.getAllByRole('button', { name: '打开本章蓝图' })[1]);
    expect(onOpenChapter).toHaveBeenCalledWith('chapter:ch_2');
  });

  it('shows an empty state and a readable failure with retry', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValueOnce({ kind: 'ok', value: page([]) });
    const { unmount } = render(<BookOutlineView projectId="alpha" onOpenChapter={vi.fn()} />);
    expect(await screen.findByText(/还没有章节/)).toBeTruthy();
    unmount();

    vi.mocked(fetchBlueprintOutline).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    render(<BookOutlineView projectId="alpha" onOpenChapter={vi.fn()} />);
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText(/全书大纲读取失败/)).toBeTruthy();
    expect(screen.getByRole('button', { name: '重新读取大纲' })).toBeTruthy();
  });

  it('loads the next page without dropping the first page', async () => {
    vi.mocked(fetchBlueprintOutline)
      .mockResolvedValueOnce({ kind: 'ok', value: page([chapter()], 'cursor-1') })
      .mockResolvedValueOnce({
        kind: 'ok',
        value: page([chapter({ chapter_id: 'ch_2', title: '第二章', scope_key: 'chapter:ch_2' })]),
      });
    render(<BookOutlineView projectId="alpha" onOpenChapter={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: '加载更多章节' }));

    await waitFor(() => expect(fetchBlueprintOutline).toHaveBeenCalledTimes(2));
    expect(await screen.findByText('第二章')).toBeTruthy();
    expect(screen.getByText('第一章')).toBeTruthy();
  });

  it('shows scene beats preview when outline is empty and shows beat count alongside outline', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({
      kind: 'ok',
      value: page([
        chapter({
          chapter_id: 'ch_beats_only',
          title: '第三章',
          scope_key: 'chapter:ch_beats_only',
          outline: [],
          scene_beats: [
            { id: 'sb-1', title: '茶棚试探', beat_kind: 'conflict', subtext: '彼此防备' },
          ],
        }),
        chapter({
          chapter_id: 'ch_both',
          title: '第四章',
          scope_key: 'chapter:ch_both',
          scene_beats: [
            { id: 'sb-2', title: '码头交接', beat_kind: 'reveal', subtext: '' },
          ],
        }),
      ]),
    });
    render(<BookOutlineView projectId="alpha" onOpenChapter={vi.fn()} />);
    expect(await screen.findByText(/茶棚试探/)).toBeTruthy();
    expect(screen.queryByText('本章大纲未填写。')).toBeNull();
    expect(screen.getAllByText(/1 个场景节拍/)).toHaveLength(2);
  });
});
