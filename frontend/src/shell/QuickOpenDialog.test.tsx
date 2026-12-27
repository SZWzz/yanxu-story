import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { QuickOpenDialog } from './QuickOpenDialog';
import { fetchChapters } from '../services/story';
import { fetchMaterialLibrary } from '../services/storyMaterials';
import { searchNotes } from '../services/documents';
import { useTreeStore } from '../state/tree';

vi.mock('../services/story', () => ({ fetchChapters: vi.fn() }));
vi.mock('../services/storyMaterials', () => ({ fetchMaterialLibrary: vi.fn() }));
vi.mock('../services/documents', () => ({ searchNotes: vi.fn() }));
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [{ id: 'ch-1', project_id: 'alpha', title: '顾宁归来', note_path: '章节/1.md' }] } as Awaited<ReturnType<typeof fetchChapters>>);
  vi.mocked(fetchMaterialLibrary).mockResolvedValue({ kind: 'ok', page: { items: [{ id: 'person-1', name: '顾宁', type_label: '人物', summary: '守灯人' }], has_more: false } } as Awaited<ReturnType<typeof fetchMaterialLibrary>>);
  vi.mocked(searchNotes).mockResolvedValue({ kind: 'ok', hits: [{ name: '线索.md', path: '资料/线索.md', folder: '资料', matches: [{ line_number: 2, context: '<script>顾宁</script>' }] }], hasMore: false });
});

describe('当前项目快开', () => {
  it('首尾键选择结果且保持输入焦点，组合输入期间不抢按键', async () => {
    const choose = vi.fn();
    render(<QuickOpenDialog projectId="alpha" projectName="甲" onClose={vi.fn()} onChoose={choose} />);
    const input = screen.getByRole('combobox');
    await screen.findByRole('option', { name: /顾宁归来/ });
    fireEvent.keyDown(input, { key: 'End' });
    expect(screen.getByRole('option', { name: /顾宁 人物/ }).getAttribute('aria-selected')).toBe('true');
    fireEvent.keyDown(input, { key: 'Home' });
    expect(screen.getByRole('option', { name: /顾宁归来/ }).getAttribute('aria-selected')).toBe('true');
    fireEvent.compositionStart(input);
    fireEvent.keyDown(input, { key: 'End', isComposing: true });
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
    expect(choose).not.toHaveBeenCalled();
  });

  it('检索失败不冒充成功的空结果', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'failed', detail: 'network' });
    vi.mocked(fetchMaterialLibrary).mockResolvedValue({ kind: 'failed', detail: 'network' });
    render(<QuickOpenDialog projectId="alpha" projectName="甲" onClose={vi.fn()} onChoose={vi.fn()} />);
    expect(await screen.findByText('暂时无法获得完整结果，请重试。')).toBeTruthy();
    expect(screen.queryByText('没有找到匹配内容')).toBeNull();
  });
  it('正文命中保留真实章节标题，清理服务端高亮标记而不渲染HTML', async () => {
    vi.mocked(searchNotes).mockResolvedValue({ kind: 'ok', hits: [{ name: '1.md', path: '章节/1.md', folder: '章节', matches: [{ line_number: 2, context: '顾宁抵达<mark class="search-highlight">海港</mark>。' }] }], hasMore: false });
    render(<QuickOpenDialog projectId="alpha" projectName="甲" onClose={vi.fn()} onChoose={vi.fn()} />);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: '海港' } });
    expect(await screen.findByRole('option', { name: /顾宁归来 章节正文/ })).toBeTruthy();
    expect(screen.getByText('顾宁抵达海港。')).toBeTruthy();
    expect(document.querySelector('mark')).toBeNull();
  });
  it('输入法组合期间不搜索或触发打开，提交中文后再查询', async () => {
    const choose = vi.fn();
    render(<QuickOpenDialog projectId="alpha" projectName="甲" onClose={vi.fn()} onChoose={choose} />);
    await screen.findByRole('option', { name: /顾宁归来/ });
    vi.mocked(fetchMaterialLibrary).mockClear();
    const input = screen.getByRole('combobox');
    fireEvent.compositionStart(input);
    fireEvent.change(input, { target: { value: 'zhong' } });
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 220)); });
    expect(fetchMaterialLibrary).not.toHaveBeenCalled();
    expect(choose).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: '顾宁' } });
    fireEvent.compositionEnd(input);
    await waitFor(() => expect(fetchMaterialLibrary).toHaveBeenCalledWith('alpha', expect.objectContaining({ q: '顾宁' })));
  });
  it('合并章节、人物资料与正文命中，键盘选择且正文片段按纯文本呈现', async () => {
    const choose = vi.fn();
    render(<QuickOpenDialog projectId="alpha" projectName="甲项目" onClose={vi.fn()} onChoose={choose} />);
    const input = screen.getByRole('combobox', { name: '搜索当前项目' });
    fireEvent.change(input, { target: { value: '顾宁' } });
    expect(await screen.findByRole('option', { name: /顾宁归来/ })).toBeTruthy();
    expect(screen.getByRole('option', { name: /顾宁 人物/ })).toBeTruthy();
    expect(screen.getByText('<script>顾宁</script>')).toBeTruthy();
    expect(document.querySelector('script')).toBeNull();
    expect(searchNotes).toHaveBeenLastCalledWith('alpha', '顾宁', expect.any(AbortSignal));
    fireEvent.keyDown(input, { key: 'ArrowDown' });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(choose).toHaveBeenCalledWith(expect.objectContaining({ kind: 'material', id: 'person-1' }));
  });

  it('旧查询和旧项目的迟到结果不进入新项目列表', async () => {
    let resolveOld!: (result: Awaited<ReturnType<typeof fetchMaterialLibrary>>) => void;
    vi.mocked(fetchMaterialLibrary).mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
    const view = render(<QuickOpenDialog projectId="alpha" projectName="甲" onClose={vi.fn()} onChoose={vi.fn()} />);
    await waitFor(() => expect(fetchMaterialLibrary).toHaveBeenCalled());
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
    vi.mocked(fetchMaterialLibrary).mockResolvedValue({ kind: 'ok', page: { items: [], has_more: false, total: 0, type_counts: {}, limit: 12, offset: 0, collection_revision_id: 'beta-revision' } });
    view.rerender(<QuickOpenDialog projectId="beta" projectName="乙" onClose={vi.fn()} onChoose={vi.fn()} />);
    await screen.findByText('没有找到匹配内容');
    await act(async () => resolveOld({ kind: 'ok', page: { items: [{ id: 'secret', name: '甲项目隐私' }], has_more: false } } as Awaited<ReturnType<typeof fetchMaterialLibrary>>));
    expect(screen.queryByText('甲项目隐私')).toBeNull();
  });

  it('某个检索失败时仍保留可用结果，并提供重试', async () => {
    vi.mocked(fetchMaterialLibrary).mockResolvedValue({ kind: 'failed', detail: 'network' });
    render(<QuickOpenDialog projectId="alpha" projectName="甲" onClose={vi.fn()} onChoose={vi.fn()} />);
    expect(await screen.findByRole('option', { name: /顾宁归来/ })).toBeTruthy();
    expect(screen.getByText(/资料检索暂不可用/)).toBeTruthy();
    expect(screen.getByRole('button', { name: '重新搜索' })).toBeTruthy();
  });

  it('支持用 1 个字搜索普通 Markdown 文稿文件名并解码实体 (W2A-T7)', async () => {
    useTreeStore.setState({
      projectId: 'alpha',
      status: 'ready',
      tree: {
        root: [
          {
            kind: 'folder',
            id: 'folder:随笔',
            path: '随笔',
            name: '随笔',
            children: [
              {
                kind: 'document',
                id: 'document:随笔/灯.md',
                path: '随笔/灯.md',
                name: '灯.md',
                documentId: 'doc-lamp',
                modified: '',
                size: 10,
                type: 'note',
                tags: [],
              },
            ],
          },
        ],
        orphaned: [],
      },
    });
    const choose = vi.fn();
    render(<QuickOpenDialog projectId="alpha" projectName="甲" onClose={vi.fn()} onChoose={choose} />);
    const input = screen.getByRole('combobox');
    fireEvent.change(input, { target: { value: '灯' } });
    const option = await screen.findByRole('option', { name: /灯 文稿/ });
    expect(option).toBeTruthy();
    fireEvent.click(option);
    expect(choose).toHaveBeenCalledWith(expect.objectContaining({ kind: 'document', path: '随笔/灯.md' }));
    useTreeStore.setState({ projectId: null, status: 'idle', tree: null });
  });
});
