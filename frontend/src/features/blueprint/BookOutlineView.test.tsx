import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('../../services/story', () => ({ fetchThreads: vi.fn() }));
import { fetchThreads } from '../../services/story';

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
    expect(screen.getAllByText(/1 场戏/)).toHaveLength(2);
  });

  it('renders compact progress summary and toggles storyboard view without filter clutter', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({
      kind: 'ok',
      value: page([
        chapter({
          chapter_id: 'ch_1',
          title: '第一章',
          scope_key: 'chapter:ch_1',
          alignment: 'adopted',
          scene_beats: [
            { id: 'sb-1', title: '钟声骤响', beat_kind: 'hook', subtext: '', hook_label: '章末悬念' },
          ],
        }),
        chapter({
          chapter_id: 'ch_2',
          title: '第二章',
          scope_key: 'chapter:ch_2',
          alignment: 'legacy',
        }),
        chapter({
          chapter_id: 'ch_3',
          title: '第三章',
          scope_key: 'chapter:ch_3',
          alignment: 'empty',
        }),
      ]),
    });
    const onOpenChapter = vi.fn();
    render(<BookOutlineView projectId="alpha" onOpenChapter={onOpenChapter} />);

    const summary = await screen.findByTestId('book-outline-summary');
    expect(summary.textContent).toBe('已采用 1 / 3 章');
    expect(screen.getByText(/章末悬念/)).toBeTruthy();

    // Filter chip row and redundant workflow button removed
    expect(screen.queryByRole('group', { name: '大纲状态筛选' })).toBeNull();
    expect(screen.queryByRole('button', { name: '起草与审稿' })).toBeNull();

    // Storyboard view toggle
    const list = screen.getByRole('list', { name: '全书大纲章节' });
    expect(list.getAttribute('data-view-mode')).toBe('list');
    fireEvent.click(screen.getByRole('button', { name: '故事板' }));
    expect(list.getAttribute('data-view-mode')).toBe('board');

    fireEvent.click(screen.getAllByRole('button', { name: '打开本章蓝图' })[0]!);
    expect(onOpenChapter).toHaveBeenCalledWith('chapter:ch_1');
  });
});

describe('先写大纲，再分章节', () => {
  it('全书还没有章节时，文档、故事板和故事线操作同一份原文', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({ kind: 'ok', value: page([]) });
    const onChange = vi.fn();
    const renderText = (value: string) => <BookOutlineView projectId="alpha" onOpenChapter={vi.fn()} value={value} onChange={onChange} />;
    const { rerender } = render(renderText(''));
    const field = await screen.findByRole('textbox', { name: '大纲原文' });
    const value = '## 晚饭\n再盛一点。 #父女\n\n> 一封信 #往事';
    fireEvent.change(field, { target: { value } });
    expect(onChange).toHaveBeenLastCalledWith(value);
    rerender(renderText(value));
    fireEvent.click(screen.getByRole('button', { name: '故事板' }));
    fireEvent.click(screen.getByRole('button', { name: /下移.*晚饭/ }));
    expect(onChange).toHaveBeenLastCalledWith('> 一封信 #往事\n\n## 晚饭\n再盛一点。 #父女');
    fireEvent.click(screen.getByRole('button', { name: '故事线' }));
    expect(screen.getByRole('heading', { name: '父女' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /再盛一点/ }));
    const original = screen.getByRole('textbox', { name: '大纲原文' }) as HTMLTextAreaElement;
    await waitFor(() => expect(original.value.slice(original.selectionStart, original.selectionEnd)).toContain('再盛一点'));
  });

  it('选中段落只带走这段，能先试写、带入章纲，不能擅自建章', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({ kind: 'ok', value: page([]) });
    const explore = vi.fn();
    const prepare = vi.fn();
    render(<BookOutlineView projectId="alpha" onOpenChapter={vi.fn()} value="开场。她挂好了包。结局。" onChange={vi.fn()} onExplore={explore} onPrepareChapter={prepare} />);
    const field = await screen.findByRole('textbox', { name: '大纲原文' }) as HTMLTextAreaElement;
    field.setSelectionRange(3, 9);
    fireEvent.select(field);
    fireEvent.click(screen.getByRole('button', { name: '试写这一场' }));
    expect(explore.mock.calls[0][0]).toContain('她挂好了包。');
    expect(explore.mock.calls[0][0]).not.toContain('结局');
    expect(prepare).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '用选段建章' }));
    expect(prepare).toHaveBeenCalledWith('她挂好了包。');
  });

  it('整理工具按需展开，切换标记替换旧的层级，收起时保留焦点', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({ kind: 'ok', value: page([]) });
    const change = vi.fn();
    render(<BookOutlineView projectId="alpha" onOpenChapter={vi.fn()} value="## 山路" onChange={change} />);
    const area = await screen.findByRole('textbox', { name: '大纲原文' }) as HTMLTextAreaElement;
    expect(screen.queryByRole('button', { name: '卷' })).toBeNull();
    area.setSelectionRange(3,3);
    fireEvent.click(screen.getByRole('button', {name:'整理段落'}));
    fireEvent.click(screen.getByRole('button', {name:'场景'}));
    expect(change).toHaveBeenLastCalledWith('### 山路');
    expect(document.activeElement).toBe(area);
  });

  it('在故事线里能从已采用的走向回到章节，未采用的内容不会带入', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({kind:'ok',value:page([
      chapter({direction:'他又坐下。',thread_ids:['f']}),
      chapter({chapter_id:'other',alignment:'legacy',direction:'不该出现',thread_ids:['f']}),
    ])});
    vi.mocked(fetchThreads).mockResolvedValue({kind:'ok',threads:[{id:'f',title:'那顿饭'}],hasMore:false} as never);
    const open = vi.fn();
    render(<BookOutlineView projectId="alpha" onOpenChapter={open} />);
    await screen.findByText('他又坐下。');
    expect(fetchThreads).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button',{name:'故事线'}));
    expect(await screen.findByText('那顿饭')).toBeTruthy();
    expect(screen.queryByText(/不该出现/)).toBeNull();
    fireEvent.click(screen.getByRole('button',{name:/他又坐下/}));
    expect(open).toHaveBeenCalledWith('chapter:ch_1');
  });

  it('只填走向、目标或摘要也能通读，不把未采用的草稿标成已定', async () => {
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({ kind: 'ok', value: page([
      chapter({ purpose: '', outline: [], direction: '他又坐了回去。', goals: [{id:'1',text:'保留沉默'}] }),
      chapter({ chapter_id:'ch_2', purpose:'', outline:[], summary:'天亮时买了两份早饭。' }),
    ]) });
    render(<BookOutlineView projectId="alpha" onOpenChapter={vi.fn()} />);
    expect(await screen.findByText('他又坐了回去。')).toBeTruthy();
    expect(screen.getByText('保留沉默')).toBeTruthy();
    expect(screen.getByText('天亮时买了两份早饭。')).toBeTruthy();
    expect(screen.queryByText('本章大纲未填写。')).toBeNull();
  });
});
