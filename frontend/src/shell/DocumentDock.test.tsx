import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { EditorView } from '@codemirror/view';

import { DocumentDock } from './DocumentDock';
import { useDocumentsStore } from '../state/documents';
import { useQuotedPassagesStore } from '../state/quotedPassages';
import { useTreeStore } from '../state/tree';
import { saveDocument } from '../services/documents';
import { fetchChapters } from '../services/story';
import { fetchWordCount } from '../services/delivery';

vi.mock('../services/documents', async () => ({
  ...(await vi.importActual<typeof import('../services/documents')>('../services/documents')),
  fetchDocumentTree: vi.fn(async () => ({
    kind: 'ok',
    notes: { notes: [], folders: [] },
    documents: [],
  })),
  fetchTrash: vi.fn(async () => ({ kind: 'ok', entries: [] })),
  readDocument: vi.fn(async () => ({ kind: 'failed', detail: 'not mocked' })),
  saveDocument: vi.fn(),
  fetchDocumentOperation: vi.fn(),
  fetchDocumentVersion: vi.fn(async () => ({ kind: 'ok', fingerprint: 'fp_1' })),
}));

vi.mock('../services/story', async () => ({
  ...(await vi.importActual<typeof import('../services/story')>('../services/story')),
  fetchChapters: vi.fn(),
  fetchChapterWordTarget: vi.fn(async () => ({ kind: 'ok', words: null })),
  saveChapterWordTarget: vi.fn(async (_projectId: string, _chapterId: string, words: number | null) => ({ kind: 'ok', words })),
}));

vi.mock('../services/delivery', async () => ({
  ...(await vi.importActual<typeof import('../services/delivery')>('../services/delivery')),
  fetchWordCount: vi.fn(),
}));

const chapterRow = (id: string, notePath: string) => ({
  id,
  project_id: 'alpha',
  note_path: notePath,
  title: `章节 ${id}`,
  status: 'draft',
  pov_entity_id: null,
  participant_entity_ids: [],
  contract: {},
  current_revision_id: `rev-${id}`,
  content_hash: `hash-${id}`,
  content_available: true,
  created_at: '',
  updated_at: '',
});

function openDocument(path: string) {
  useDocumentsStore.getState().openDocument({
    documentId: `doc:${path}`,
    path,
    content: '正文',
    fingerprint: 'fp_1',
  });
}

function renderDock(actions?: {
  onOpenChapterPlot?: (chapterId: string) => void;
  onOpenChapterWorkflow?: (chapterId: string) => void;
  onOpenBlueprint?: (chapterId: string) => void;
  onDiscussChapter?: (chapterId: string, title: string) => void;
  onReviewChapter?: (chapterId: string, savedRevisionId: string | null, title: string) => void;
  showStartPage?: boolean;
}) {
  render(
    <DocumentDock
      projectId="alpha"
      maximized={false}
      onToggleMaximize={vi.fn()}
      onClose={vi.fn()}
      onOpenBlueprint={actions?.onOpenBlueprint}
      onOpenChapterPlot={actions?.onOpenChapterPlot}
      onOpenChapterWorkflow={actions?.onOpenChapterWorkflow}
      onDiscussChapter={actions?.onDiscussChapter}
      onReviewChapter={actions?.onReviewChapter}
      showStartPage={actions?.showStartPage}
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useDocumentsStore.getState().reset();
  useQuotedPassagesStore.getState().reset();
  useTreeStore.setState({ projectId: null, tree: null, status: 'idle', selectedPath: null });
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [chapterRow('ch-1', '章节/1.md')] });
  vi.mocked(fetchWordCount).mockResolvedValue({ kind: 'failed', detail: 'not mocked' } as never);
});

describe('DocumentDock · 停靠与文稿开始页', () => {
  it('renders 开始 as the dock-level page and tab, not nested inside the manuscript workspace', async () => {
    const search = vi.fn();
    const story = vi.fn();
    const openWorkspace = vi.fn();
    useTreeStore.setState({ projectId: 'alpha', tree: { root: [], orphaned: [] }, status: 'ready', selectedPath: null });
    render(<DocumentDock projectId="alpha" maximized={false} showStartPage onToggleMaximize={vi.fn()} onClose={vi.fn()} onQuickOpen={search} onOpenStoryTarget={story} onOpenDocumentsWorkspace={openWorkspace} />);
    const dockTabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(dockTabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');
    expect(within(dockTabs).queryByRole('tab', { name: '文稿' })).toBeNull();
    expect(within(dockTabs).queryByRole('button', { name: '关闭文稿' })).toBeNull();
    // Start is a peer dock page, with no manuscript header, toolbar, paper, or tree.
    expect(screen.queryByTestId('manuscript-paper')).toBeNull();
    expect(screen.queryByRole('heading', { name: '文稿' })).toBeNull();
    expect(screen.queryByRole('group', { name: '文稿操作' })).toBeNull();
    expect(screen.queryByTestId('dock-tree')).toBeNull();
    const guide = screen.getByRole('region', { name: '开始' });
    const grid = within(guide).getByRole('list', { name: '写作者入口' });
    expect(within(grid).getAllByRole('listitem')).toHaveLength(2);
    expect(within(grid).getByRole('button', { name: '文稿' })).toBeTruthy();
    expect(within(grid).queryByRole('button', { name: /新建文稿/ })).toBeNull();
    expect(within(grid).queryByRole('button', { name: /浏览文稿目录/ })).toBeNull();
    // 没有停靠宿主时，只剩落回中栏的两个故事入口。
    expect(within(within(guide).getByRole('navigation', { name: '在右侧打开' })).getAllByRole('button')).toHaveLength(2);

    const searchButton = within(guide).getByRole('button', { name: '搜索与跳转' });
    expect(searchButton.getAttribute('aria-keyshortcuts')).toBe('Meta+K Control+K');
    fireEvent.click(searchButton);
    expect(search).toHaveBeenCalledOnce();
    fireEvent.click(within(guide).getByRole('button', { name: /故事资料/ }));
    expect(story).toHaveBeenLastCalledWith('entities');
    fireEvent.click(within(guide).getByRole('button', { name: /故事线/ }));
    expect(story).toHaveBeenLastCalledWith('threads');
    fireEvent.click(within(grid).getByRole('button', { name: '文稿' }));
    expect(openWorkspace).toHaveBeenCalledOnce();
    expect(useDocumentsStore.getState().openDocuments).toHaveLength(0);
  });

  it('names the current manuscript on the start page and returns to its open draft', async () => {
    openDocument('章节/1.md');
    const openWorkspace = vi.fn();
    render(<DocumentDock projectId="alpha" maximized={false} showStartPage onToggleMaximize={vi.fn()} onClose={vi.fn()} onOpenBlueprint={vi.fn()} onOpenDocumentsWorkspace={openWorkspace} />);
    const entry = within(screen.getByRole('region', { name: '开始' })).getByRole('button', { name: '文稿' });
    expect(await within(entry).findByText('章节 ch-1')).toBeTruthy();
    expect(screen.getByRole('heading', { name: '继续写作' })).toBeTruthy();
    expect(entry.getAttribute('title')).toContain('章节/1.md');
    fireEvent.click(entry);
    expect(openWorkspace).toHaveBeenCalledOnce();
    expect(useDocumentsStore.getState().activeDocumentId).toBe('doc:章节/1.md');
  });

  it('uses the actual dock side and describes each destination to keyboard and screen reader users', () => {
    render(<DocumentDock projectId="alpha" maximized={false} dockSide="left" showStartPage onToggleMaximize={vi.fn()} onClose={vi.fn()} onOpenDockSection={vi.fn()} />);
    const hub = screen.getByRole('navigation', { name: '在左侧打开' });
    expect(within(hub).getByRole('button', { name: '剧情图', description: /场景/ })).toBeTruthy();
    expect(hub.textContent).not.toContain('对话留在中栏');
  });

  it('docks every hub entry into the right column when a dock host is present', () => {
    const dock = vi.fn();
    const story = vi.fn();
    useTreeStore.setState({ projectId: 'alpha', tree: { root: [], orphaned: [] }, status: 'ready', selectedPath: null });
    render(<DocumentDock projectId="alpha" maximized={false} showStartPage onToggleMaximize={vi.fn()} onClose={vi.fn()} onOpenStoryTarget={story} onOpenDockSection={dock} />);
    const hub = within(screen.getByRole('region', { name: '开始' })).getByRole('navigation', { name: '在右侧打开' });
    expect(within(hub).getAllByRole('button')).toHaveLength(8);
    fireEvent.click(within(hub).getByRole('button', { name: '剧情图' }));
    expect(dock).toHaveBeenLastCalledWith('plot', undefined);
    fireEvent.click(within(hub).getByRole('button', { name: '故事线' }));
    expect(dock).toHaveBeenLastCalledWith('story', 'threads');
    fireEvent.click(within(hub).getByRole('button', { name: '图谱' }));
    expect(dock).toHaveBeenLastCalledWith('graph', undefined);
    expect(story).not.toHaveBeenCalled();
  });

  it('keeps the original document workspace (tree, header, paper and original empty state) when opened from the left navigation', async () => {
    useTreeStore.setState({ projectId: 'alpha', tree: { root: [], orphaned: [] }, status: 'ready', selectedPath: null });
    render(
      <DocumentDock
        projectId="alpha"
        maximized={false}
        showStartPage={false}
        onToggleMaximize={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    expect(screen.queryByRole('region', { name: '开始' })).toBeNull();
    expect(screen.queryByRole('tab', { name: '开始' })).toBeNull();
    expect(screen.getByRole('tab', { name: '文稿' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('button', { name: '关闭文稿' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: '文稿' })).toBeNull();
    expect(screen.getByTestId('manuscript-paper')).toBeTruthy();
    expect(await screen.findByRole('heading', { name: '从一份文稿开始' })).toBeTruthy();
    expect(screen.getByTestId('dock-tree')).toBeTruthy();
    expect(screen.queryByRole('group', { name: '文稿操作' })).toBeNull();
    expect(screen.queryByRole('button', { name: '文稿更多选项' })).toBeNull();
    expect(screen.getByRole('button', { name: '新建章节' })).toBeTruthy();
  });

  it('hides the duplicate 文稿 title in the dock and shows the active title only in focus mode', async () => {
    openDocument('章节/1.md');
    const { unmount } = render(
      <DocumentDock projectId="alpha" maximized={false} onToggleMaximize={vi.fn()} onClose={vi.fn()} />,
    );
    expect(screen.queryByRole('heading', { name: '文稿' })).toBeNull();
    unmount();
    render(
      <DocumentDock projectId="alpha" maximized={false} focused onOpenBlueprint={vi.fn()} onToggleMaximize={vi.fn()} onClose={vi.fn()} />,
    );
    expect(await screen.findByRole('heading', { name: '章节 ch-1' })).toBeTruthy();
  });

  it('opens 文稿 from the start page, then keeps both tabs available while switching between start, workspace and document tabs', async () => {
    useTreeStore.setState({ projectId: 'alpha', tree: { root: [], orphaned: [] }, status: 'ready', selectedPath: null });
    function ControlledDock() {
      const [start, setStart] = useState(true);
      const [documentsOpen, setDocumentsOpen] = useState(false);
      return (
        <DocumentDock
          projectId="alpha"
          maximized={false}
          showStartPage={start}
          startTabOpen
          documentsTabOpen={documentsOpen}
          onOpenDocumentsWorkspace={() => { setStart(false); setDocumentsOpen(true); }}
          onShowStartPage={() => setStart(true)}
          onSelectDockView={(view) => { if (view === 'documents') { setStart(false); setDocumentsOpen(true); } }}
          onToggleMaximize={vi.fn()}
          onClose={vi.fn()}
        />
      );
    }
    render(<ControlledDock />);
    expect(screen.getByRole('region', { name: '开始' })).toBeTruthy();
    const tabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');
    expect(within(tabs).queryByRole('tab', { name: '文稿' })).toBeNull();

    fireEvent.click(within(screen.getByRole('region', { name: '开始' })).getByRole('button', { name: '文稿' }));
    expect(screen.queryByRole('region', { name: '开始' })).toBeNull();
    expect(screen.getByTestId('manuscript-paper')).toBeTruthy();
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('false');
    expect(within(tabs).getByRole('tab', { name: '文稿' }).getAttribute('aria-selected')).toBe('true');

    act(() => openDocument('第一章.md'));
    // Opening a document keeps the start page and its tab available.
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('false');
    expect(within(tabs).getByRole('tab', { name: '文稿' }).getAttribute('aria-selected')).toBe('false');
    expect(within(tabs).getByRole('tab', { name: '第一章（第一章.md）' }).getAttribute('aria-selected')).toBe('true');

    act(() => openDocument('第二章.md'));
    fireEvent.click(within(tabs).getByRole('tab', { name: '文稿' }));
    expect(screen.queryByRole('region', { name: '开始' })).toBeNull();
    expect(screen.getByTestId('manuscript-paper')).toBeTruthy();
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('false');
    expect(within(tabs).getByRole('tab', { name: '第二章（第二章.md）' }).getAttribute('aria-selected')).toBe('true');
    fireEvent.click(within(tabs).getByRole('tab', { name: '第一章（第一章.md）' }));
    expect(useDocumentsStore.getState().activeDocumentId).toBe('doc:第一章.md');
    expect(within(tabs).getByRole('tab', { name: '第一章（第一章.md）' }).getAttribute('aria-selected')).toBe('true');
    expect(within(tabs).getByRole('tab', { name: '第二章（第二章.md）' }).getAttribute('aria-selected')).toBe('false');

    fireEvent.click(screen.getByRole('button', { name: '关闭 第二章.md' }));
    expect(within(tabs).queryByRole('tab', { name: '第二章（第二章.md）' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '关闭 第一章.md' }));
    // With no documents left, the original workspace remains and 文稿 is selected.
    expect(within(tabs).getByRole('tab', { name: '文稿' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('heading', { name: '从一份文稿开始' })).toBeTruthy();
    fireEvent.click(within(tabs).getByRole('tab', { name: '开始' }));
    expect(screen.getByRole('region', { name: '开始' })).toBeTruthy();
    expect(within(tabs).getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');
  });
});

describe('DocumentDock · 就近跳转（B13）', () => {
  it('专注时也能从文稿菜单打开搜索，不依赖实体键盘', () => {
    openDocument('章节/1.md');
    const search = vi.fn();
    render(<DocumentDock projectId="alpha" maximized focused onToggleMaximize={vi.fn()} onClose={vi.fn()} onQuickOpen={search} />);
    const more = screen.getByRole('button', { name: '文稿更多选项' });
    fireEvent.click(more);
    fireEvent.click(screen.getByRole('button', { name: '搜索与跳转' }));
    expect(search).toHaveBeenCalledOnce();
    expect(more.closest('details')?.open).toBe(false);
  });
  it('does not pause this project autosave because another retained project has a conflict', async () => {
    useDocumentsStore.getState().openDocument({ projectId: 'beta', documentId: 'foreign-conflict', path: '另一项目.md', content: '旧稿', fingerprint: 'fp' });
    useDocumentsStore.setState({ conflictFor: 'foreign-conflict' });
    useDocumentsStore.getState().openDocument({ projectId: 'alpha', documentId: 'current', path: '当前.md', content: '原文', fingerprint: 'fp_1' });
    useDocumentsStore.getState().updateDraft('current', '当前项目修改');
    vi.mocked(saveDocument).mockResolvedValue({ kind: 'ok', fingerprint: 'fp_2', authorFingerprint: 'fp_2', path: '当前.md', replayed: false, storySync: null, receiptPhase: 'none' });
    render(<DocumentDock projectId="alpha" maximized onToggleMaximize={vi.fn()} onClose={vi.fn()} autosaveDelayMs={10} />);
    await waitFor(() => expect(saveDocument).toHaveBeenCalledWith('alpha', expect.objectContaining({ documentId: 'current', content: '当前项目修改' })));
    expect(useDocumentsStore.getState().conflictFor).toBe('foreign-conflict');
  });

  it('keeps another project buffer intact while excluding it from this writing surface', async () => {
    useDocumentsStore.getState().openDocument({ projectId: 'beta', documentId: 'foreign', path: '私有手记.md', content: '其他项目文字', fingerprint: 'fp' });
    useDocumentsStore.getState().updateDraft('foreign', '其他项目未保存的文字');
    renderDock({ showStartPage: true });
    await screen.findByRole('heading', { name: '从这里开始写作' });
    expect(screen.queryByRole('button', { name: '私有手记.md' })).toBeNull();
    expect(screen.getByRole('region', { name: '开始' }).textContent).not.toContain('私有手记');
    expect(useDocumentsStore.getState().openDocuments[0].draft).toBe('其他项目未保存的文字');
  });

  it('shows the chapter title, keeps full tab paths accessible and removes empty selection noise', async () => {
    openDocument('章节/1.md');
    renderDock({ onOpenBlueprint: vi.fn() });
    expect(await screen.findByRole('heading', { name: '章节 ch-1' })).toBeTruthy();
    const tabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(tabs).getByRole('tab', { name: '章节 ch-1（章节/1.md）' }).textContent).toBe('章节 ch-1');
    expect(screen.queryByText('未选中')).toBeNull();
    expect(screen.getByRole('button', { name: '文稿更多选项' })).toBeTruthy();
  });

  it('原本文稿工作区收起目录后，空态仍可重新打开目录', async () => {
    useTreeStore.setState({ projectId: 'alpha', tree: { root: [], orphaned: [] }, status: 'ready', selectedPath: null });
    render(
      <DocumentDock
        projectId="alpha"
        maximized={false}
        showStartPage={false}
        onToggleMaximize={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    await screen.findByRole('heading', { name: '从一份文稿开始' });
    fireEvent.click(screen.getByRole('button', { name: '收起草稿树' }));
    expect(screen.queryByTestId('dock-tree')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '浏览文稿目录' }));
    expect(await screen.findByTestId('dock-tree')).toBeTruthy();
    expect(useDocumentsStore.getState().openDocuments).toHaveLength(0);
  });

  it('本章操作菜单在点回正文或完成跳转后收起', async () => {
    openDocument('章节/1.md');
    renderDock({ onOpenBlueprint: vi.fn() });
    const trigger = await screen.findByRole('button', { name: '文稿更多选项' });
    const menu = trigger.closest('details')!;
    fireEvent.click(trigger);
    expect(menu.open).toBe(true);
    fireEvent.pointerDown(document.body);
    expect(menu.open).toBe(false);
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole('button', { name: '打开本章蓝图' }));
    expect(menu.open).toBe(false);
  });
  it('opens this document\u2019s chapter blueprint, resolving the chapter from the server directory', async () => {
    const onOpenBlueprint = vi.fn();
    openDocument('章节/1.md');
    renderDock({ onOpenBlueprint });

    const action = await screen.findByRole('button', { name: '打开本章蓝图' });
    fireEvent.click(action);

    expect(onOpenBlueprint).toHaveBeenCalledWith('ch-1');
  });

  it('从文稿菜单打开当前正文的剧情图，保留未保存的改动', async () => {
    const onOpenChapterPlot = vi.fn();
    openDocument('章节/1.md');
    useDocumentsStore.getState().updateDraft('doc:章节/1.md', '未保存的正文');
    renderDock({ onOpenChapterPlot });
    const trigger = await screen.findByRole('button', { name: '文稿更多选项' });
    fireEvent.click(trigger);
    fireEvent.click(await screen.findByRole('button', { name: '打开本章剧情图' }));
    expect(trigger.closest('details')!.open).toBe(false);
    expect(onOpenChapterPlot).toHaveBeenCalledWith('ch-1');
    expect(useDocumentsStore.getState().openDocuments[0].draft).toBe('未保存的正文');
  });

  it('routes drafting and review from the active manuscript without writing it', async () => {
    const onOpenChapterWorkflow = vi.fn();
    openDocument('章节/1.md');
    renderDock({ onOpenChapterWorkflow });
    const trigger = await screen.findByRole('button', { name: '文稿更多选项' });
    fireEvent.click(trigger);
    fireEvent.click(await screen.findByRole('button', { name: '起草与审稿' }));
    expect(trigger.closest('details')!.open).toBe(false);
    expect(onOpenChapterWorkflow).toHaveBeenCalledWith('ch-1');
    expect(useDocumentsStore.getState().openDocuments[0].draft).toBe('正文');
  });

  it('offers no chapter action for a document no chapter claims', async () => {
    openDocument('设定/随笔.md');
    renderDock({ onOpenBlueprint: vi.fn() });

    await waitFor(() => expect(fetchChapters).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: '打开本章蓝图' })).toBeNull();
  });

  it('draws nothing extra when the shell did not wire the blueprint face', async () => {
    openDocument('章节/1.md');
    renderDock();

    // 没有回调就不去读章节目录，也不画按钮（不伪造一个跳不动的入口）。
    expect(screen.queryByRole('button', { name: '打开本章蓝图' })).toBeNull();
    expect(fetchChapters).not.toHaveBeenCalled();
  });
  it('offers discussing this chapter and reviewing its saved version, and names that version', async () => {
    const onDiscussChapter = vi.fn();
    const onReviewChapter = vi.fn();
    openDocument('章节/1.md');
    renderDock({ onOpenBlueprint: vi.fn(), onDiscussChapter, onReviewChapter });

    fireEvent.click(await screen.findByRole('button', { name: '讨论本章' }));
    expect(onDiscussChapter).toHaveBeenCalledWith('ch-1', '章节 ch-1');

    // 「审阅已保存正文」得说清神的是哪一版：脏稿在旁边时更要紧。
    const review = screen.getByRole('button', { name: /审阅已保存正文/ });
    expect(review.getAttribute('aria-label')).toContain('rev-ch-1');
    fireEvent.click(review);
    expect(onReviewChapter).toHaveBeenCalledWith('ch-1', 'rev-ch-1', '章节 ch-1');
  });

  it('says the review reads the saved version when there are unsaved changes on screen', async () => {
    openDocument('章节/1.md');
    useDocumentsStore.getState().updateDraft('doc:章节/1.md', '改到一半的正文');
    renderDock({ onOpenBlueprint: vi.fn(), onReviewChapter: vi.fn() });

    const review = await screen.findByRole('button', { name: /审阅已保存正文/ });
    expect(review.textContent).toContain('不含未保存修改');
  });

  it('draws no chapter actions at all when the shell wired none of them', async () => {
    openDocument('章节/1.md');
    renderDock();

    expect(screen.queryByRole('button', { name: '讨论本章' })).toBeNull();
    expect(screen.queryByRole('button', { name: /审阅已保存正文/ })).toBeNull();
  });
});

describe('DocumentDock · 文稿工作面', () => {
  it('switches between edit, split, and preview modes without changing the document draft (W3B-T2)', async () => {
    openDocument('章节/第一章.md');
    renderDock();

    const editBtn = screen.getByRole('button', { name: '编辑' });
    const splitBtn = screen.getByRole('button', { name: '分屏' });
    const previewBtn = screen.getByRole('button', { name: '预览' });
    expect(editBtn.getAttribute('aria-pressed')).toBe('true');
    expect(splitBtn.getAttribute('aria-pressed')).toBe('false');
    expect(previewBtn.getAttribute('aria-pressed')).toBe('false');

    fireEvent.click(splitBtn);
    expect(splitBtn.getAttribute('aria-pressed')).toBe('true');
    await screen.findByRole('document', { name: 'Markdown 预览' });
    expect(document.querySelector('#document-editor')).toBeTruthy();

    fireEvent.click(previewBtn);
    await screen.findByRole('document', { name: 'Markdown 预览' });
    expect(previewBtn.getAttribute('aria-pressed')).toBe('true');
    expect(useDocumentsStore.getDraft('doc:章节/第一章.md')?.draft).toBe('正文');
  });

  it('keeps full tab paths available and configures line numbers and docking from options', async () => {
    const onToggleDockSide = vi.fn();
    openDocument('章节/第一章.md');
    render(
      <DocumentDock
        projectId="alpha"
        maximized
        onToggleMaximize={vi.fn()}
        onClose={vi.fn()}
        dockSide="right"
        onToggleDockSide={onToggleDockSide}
      />,
    );

    const tabs = screen.getByRole('tablist', { name: '已打开文档' });
    expect(within(tabs).getByRole('tab', { name: '第一章（章节/第一章.md）' }).textContent).toBe('第一章');
    expect(document.querySelector('.cm-gutter.cm-lineNumbers')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '文稿更多选项' }));
    fireEvent.click(screen.getByRole('button', { name: '显示行号' }));
    await waitFor(() => expect(document.querySelector('.cm-gutter.cm-lineNumbers')).toBeTruthy());

    const dockSide = within(tabs.closest('header')!).getByRole('button', { name: '文稿栏停靠方向' });
    // Direction is now a compact dock-strip control at every viewport, including 开始.
    expect(dockSide.getAttribute('aria-label')).toBe('文稿栏停靠方向');
    expect(dockSide.getAttribute('aria-pressed')).toBe('false');
    expect(dockSide.parentElement?.getAttribute('title')).toContain('现在在右边');
    expect(dockSide.querySelector('svg')).toBeTruthy();
    fireEvent.click(dockSide);
    expect(onToggleDockSide).toHaveBeenCalledOnce();
  });
});

/**
 * 覆盖层只在**窗口**放不下两栏时出现（2026-11-22 审计 P1-1）。
 *
 * 旧规则拿文稿栏宽度 `< 760` 当窄：1440 窗口下文稿栏默认 676px，于是每一台笔记本
 * 一开文稿就把文件树变成浮层、压住正文首行 269px。这里钉住三件事：
 * 宽窗口并排、窄窗口覆盖、覆盖态有出口（遮罩 / Escape / 焦点不逃）。
 */
describe('DocumentDock · 草稿树覆盖层判据', () => {
  function setWindowWidth(width: number) {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: width });
  }

  /** jsdom 没有布局：给文稿栏一个真实宽度，让 ResizeObserver 的首次测量有数。 */
  function stubDockWidth(width: number) {
    const original = HTMLElement.prototype.getBoundingClientRect;
    HTMLElement.prototype.getBoundingClientRect = function patched(this: HTMLElement) {
      if (this.id === 'document-panel') {
        return { x: 0, y: 0, top: 0, left: 0, right: width, bottom: 800, width, height: 800, toJSON: () => ({}) } as DOMRect;
      }
      return original.call(this);
    };
    return () => { HTMLElement.prototype.getBoundingClientRect = original; };
  }

  it('查看协作助手时隐藏的草稿树不会拦截 Escape', () => {
    setWindowWidth(800);
    const restore = stubDockWidth(500);
    try {
      render(
        <DocumentDock
          projectId="alpha"
          maximized={false}
          onToggleMaximize={vi.fn()}
          onClose={vi.fn()}
          dockView="child"
          showDocumentsContent={false}
        />,
      );
      expect(screen.queryByTestId('dock-tree')).toBeNull();
      expect(fireEvent.keyDown(document, { key: 'Escape' })).toBe(true);
    } finally {
      restore();
    }
  });

  it('1440 窗口下文稿栏 676px 仍然并排，不压正文', async () => {
    setWindowWidth(1440);
    const restore = stubDockWidth(676);
    try {
      openDocument('章节/1.md');
      renderDock();
      const tree = await screen.findByTestId('dock-tree');
      expect(tree.getAttribute('role')).toBeNull();
      expect(screen.queryByTestId('dock-tree-scrim')).toBeNull();
    } finally {
      restore();
    }
  });

  it('390 窗口下是覆盖层，并带遮罩与对话框语义', async () => {
    setWindowWidth(390);
    const restore = stubDockWidth(390);
    try {
      openDocument('章节/1.md');
      renderDock();
      // 390 冷启动时目录是收着的（正文优先）。
      fireEvent.click(await screen.findByRole('button', { name: '展开草稿树' }));
      const tree = await screen.findByTestId('dock-tree');
      expect(tree.getAttribute('role')).toBe('dialog');
      expect(tree.getAttribute('aria-modal')).toBe('true');
      expect(tree.getAttribute('aria-label')).toBe('草稿树');
      expect(screen.getByTestId('dock-tree-scrim')).toBeTruthy();
    } finally {
      restore();
    }
  });

  it('覆盖层点遮罩收起目录', async () => {
    setWindowWidth(390);
    const restore = stubDockWidth(390);
    try {
      openDocument('章节/1.md');
      renderDock();
      fireEvent.click(await screen.findByRole('button', { name: '展开草稿树' }));
      await screen.findByTestId('dock-tree');
      fireEvent.click(screen.getByTestId('dock-tree-scrim'));
      await waitFor(() => expect(screen.queryByTestId('dock-tree')).toBeNull());
    } finally {
      restore();
    }
  });

  it('覆盖层按 Escape 收起目录', async () => {
    setWindowWidth(390);
    const restore = stubDockWidth(390);
    try {
      openDocument('章节/1.md');
      renderDock();
      fireEvent.click(await screen.findByRole('button', { name: '展开草稿树' }));
      await screen.findByTestId('dock-tree');
      fireEvent.keyDown(document, { key: 'Escape' });
      await waitFor(() => expect(screen.queryByTestId('dock-tree')).toBeNull());
    } finally {
      restore();
    }
  });
});

describe('DocumentDock · 章节契约（2026-12-08）', () => {
  it('写作时能看见当前章的契约目标与作者备注，不用切到蓝图面', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: [
        {
          ...chapterRow('ch-1', '章节/1.md'),
          contract: {
            goals: [
              { id: 'g1', text: '顾宁仍压在炼气三层，不得跳级' },
              { id: 'g2', text: '系统提示只用【任务】/【奖励】/【警告】三类' },
            ],
            author_notes: '【红线】不结算因果，反噬留到本卷后段。',
          },
        },
      ],
    });
    openDocument('章节/1.md');
    render(<DocumentDock projectId="alpha" maximized onToggleMaximize={vi.fn()} onClose={vi.fn()} onOpenBlueprint={vi.fn()} />);

    const panel = await screen.findByTestId('chapter-contract');
    expect(panel).toBeTruthy();
    expect(panel.textContent).toContain('顾宁仍压在炼气三层');
    expect(panel.textContent).toContain('系统提示只用');
    expect(panel.textContent).toContain('不结算因果');
    expect(panel.className).toContain('open:basis-full');
    expect(panel.className).toContain('open:bg-inset');
    expect(panel.className).not.toMatch(/(^|\s)bg-inset(\s|$)/);
  });

  it('没有契约时不画一个空面板', async () => {
    openDocument('章节/1.md');
    render(<DocumentDock projectId="alpha" maximized onToggleMaximize={vi.fn()} onClose={vi.fn()} onOpenBlueprint={vi.fn()} />);
    await waitFor(() => expect(fetchChapters).toHaveBeenCalled());
    expect(screen.queryByTestId('chapter-contract')).toBeNull();
  });
});

describe('DocumentDock · 章节导航（2026-12-08）', () => {
  it('写作时能直接跳到上一章/下一章，不用回文件树点', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: [
        chapterRow('ch-1', '章节/1.md'),
        chapterRow('ch-2', '章节/2.md'),
        chapterRow('ch-3', '章节/3.md'),
      ],
    });
    openDocument('章节/2.md');
    render(<DocumentDock projectId="alpha" maximized onToggleMaximize={vi.fn()} onClose={vi.fn()} onOpenBlueprint={vi.fn()} />);

    const previous = await screen.findByRole('button', { name: '上一章' });
    const next = await screen.findByRole('button', { name: '下一章' });
    expect(previous).toBeTruthy();
    expect(next).toBeTruthy();
  });

  it('第一章没有上一章、最后一章没有下一章：按钮禁用而不是消失', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: [chapterRow('ch-1', '章节/1.md'), chapterRow('ch-2', '章节/2.md')],
    });
    openDocument('章节/1.md');
    render(<DocumentDock projectId="alpha" maximized onToggleMaximize={vi.fn()} onClose={vi.fn()} onOpenBlueprint={vi.fn()} />);

    const previous = await screen.findByRole('button', { name: '上一章' });
    expect((previous as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('DocumentDock · 写作进度（2026-12-08）', () => {
  it('写作时状态栏显示全书字数与目标，不用切到交付面', async () => {
    vi.mocked(fetchWordCount).mockResolvedValue({
      kind: 'ok',
      report: {
        chapters: [],
        total: { words: 24302, characters: 24302 },
        target: { words: 300000 },
      },
    } as never);
    openDocument('章节/1.md');
    render(<DocumentDock projectId="alpha" maximized onToggleMaximize={vi.fn()} onClose={vi.fn()} />);

    const progress = await screen.findByTestId('dock-project-progress');
    expect(progress.textContent).toContain('24,302');
    expect(progress.textContent).toContain('300,000');
  });

  it('读不到字数时说明读不到，不静默消失', async () => {
    vi.mocked(fetchWordCount).mockResolvedValue({ kind: 'failed', detail: 'http_500' } as never);
    openDocument('章节/1.md');
    render(<DocumentDock projectId="alpha" maximized onToggleMaximize={vi.fn()} onClose={vi.fn()} />);

    const progress = await screen.findByTestId('dock-project-progress');
    expect(progress.textContent).toContain('读不到');
  });
});

describe('文档内大纲', () => {
  beforeEach(() => {
    useDocumentsStore.getState().reset();
    useTreeStore.setState({
      projectId: 'alpha',
      tree: { notes: [], folders: [], documents: [], orphaned: [] },
      status: 'ready',
      selectedPath: null,
    } as never);
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] } as never);
    vi.mocked(fetchWordCount).mockResolvedValue({
      kind: 'ok',
      report: { chapters: [], total: { words: 0, characters: 0 }, target: null },
    } as never);
    useDocumentsStore.getState().openDocument({
      documentId: 'doc:章节/1.md',
      path: '章节/1.md',
      content: '# 第一章 入铺五年\n\n正文一段。\n\n## 一、井边的账\n\n又一段。',
      fingerprint: 'fp_1',
    });
  });

  it('打开大纲后列出标题，点击跳转到那一行', async () => {
    const jump = vi.fn();
    const original = useDocumentsStore.getState().requestEditorSelection;
    useDocumentsStore.setState({ requestEditorSelection: jump });
    renderDock();
    const toolbar = await screen.findByRole('group', { name: '文稿布局' });
    // 工具栏与「文稿更多选项」里各有一颗同名开关；这里量的是工具栏那颗（不在 details 里）。
    const toggle = within(toolbar)
      .getAllByRole('button', { name: '文档大纲' })
      .find((element) => element.closest('details') === null);
    if (!toggle) throw new Error('toolbar outline toggle not found');
    fireEvent.click(toggle);

    const outline = await screen.findByTestId('document-outline');
    expect(within(outline).getByRole('button', { name: '第一章 入铺五年' })).toBeTruthy();
    expect(within(outline).getByRole('button', { name: '一、井边的账' })).toBeTruthy();

    fireEvent.click(within(outline).getByRole('button', { name: '一、井边的账' }));

    // 跳转走的是既有的选区请求通道：编辑器收到它就会滚到那里。
    const offset = '# 第一章 入铺五年\n\n正文一段。\n\n'.length;
    expect(jump).toHaveBeenCalledWith('doc:章节/1.md', { start: offset, end: offset }, expect.any(Number));
    useDocumentsStore.setState({ requestEditorSelection: original });
  });

  it('没有标题时大纲开关不可用', async () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'doc:章节/2.md',
      path: '章节/2.md',
      content: '只有正文。',
      fingerprint: 'fp_2',
    });
    renderDock();

    const toolbar = await screen.findByRole('group', { name: '文稿布局' });
    // 工具栏与「文稿更多选项」里各有一颗同名开关；这里量的是工具栏那颗（不在 details 里）。
    const toggle = within(toolbar)
      .getAllByRole('button', { name: '文档大纲' })
      .find((element) => element.closest('details') === null);
    if (!toggle) throw new Error('toolbar outline toggle not found');
    expect(toggle.hasAttribute('disabled') || toggle.getAttribute('aria-disabled') === 'true').toBe(true);
  });
});

describe('本章字数目标', () => {
  it('显示目标与完成比例，也能从文稿头部设一个', async () => {
    const { fetchChapterWordTarget, saveChapterWordTarget } = await import('../services/story');
    vi.mocked(fetchChapterWordTarget).mockResolvedValue({ kind: 'ok', words: 3000 });
    useDocumentsStore.getState().reset();
    useTreeStore.setState({ projectId: 'alpha', tree: null, status: 'idle', selectedPath: null });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [chapterRow('ch-1', '章节/1.md')] });
    vi.mocked(fetchWordCount).mockResolvedValue({ kind: 'ok', report: { chapters: [], total: { words: 0, characters: 0 }, target: null } } as never);
    useDocumentsStore.getState().openDocument({
      documentId: 'doc:章节/1.md',
      path: '章节/1.md',
      content: '正文',
      fingerprint: 'fp_1',
    });

    renderDock({ onOpenBlueprint: vi.fn() });
    const button = await screen.findByTestId('chapter-word-target');
    await waitFor(() => expect(button.textContent).toContain('3,000'));

    fireEvent.click(button);
    const input = await screen.findByLabelText('本章字数目标');
    fireEvent.change(input, { target: { value: '4500' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => expect(saveChapterWordTarget).toHaveBeenCalledWith('alpha', 'ch-1', 4500));
  });
});

describe('专注写作与入口层级', () => {
  it('专注模式隐藏章节元数据与底栏，仅保留标题、保存状态和退出入口', async () => {
    useDocumentsStore.getState().reset();
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: [
        {
          ...chapterRow('ch-1', '章节/1.md'),
          title: '第一章 雨夜',
          contract: { goals: [{ id: 'g1', text: '立住人物冲突' }], author_notes: '克制描写' },
        },
      ],
    });
    openDocument('章节/1.md');
    render(
      <DocumentDock
        projectId="alpha"
        maximized={false}
        focused
        onToggleFocus={vi.fn()}
        onToggleMaximize={vi.fn()}
        onOpenBlueprint={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    expect(await screen.findByRole('heading', { name: '第一章 雨夜' })).toBeTruthy();
    expect(screen.getByTestId('focus-save-status').textContent).toContain('已同步');
    expect(screen.getByRole('button', { name: '退出专注' })).toBeTruthy();
    expect(screen.queryByTestId('chapter-neighbours')).toBeNull();
    expect(screen.queryByTestId('chapter-contract')).toBeNull();
    expect(screen.queryByTestId('chapter-prewrite-checklist')).toBeNull();
    expect(screen.queryByTestId('dock-project-progress')).toBeNull();
    expect(screen.queryByRole('button', { name: '预览' })).toBeNull();
    expect(screen.queryByRole('button', { name: '保存' })).toBeNull();
  });

  it('常规工具栏外露专注入口，保存按钮在已同步时禁用、有改动或结果未知时可点', async () => {
    useDocumentsStore.getState().reset();
    openDocument('章节/1.md');
    render(
      <DocumentDock
        projectId="alpha"
        maximized={false}
        focused={false}
        onToggleFocus={vi.fn()}
        onToggleMaximize={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    const layout = await screen.findByRole('group', { name: '文稿布局' });
    const focusButton = within(layout)
      .getAllByRole('button', { name: '专注写作' })
      .find((el) => el.closest('details') === null);
    expect(focusButton).toBeTruthy();

    const saveButton = screen.getByRole('button', { name: '保存' });
    expect(saveButton.hasAttribute('disabled') || saveButton.getAttribute('aria-disabled') === 'true').toBe(true);

    useDocumentsStore.getState().updateDraft('doc:章节/1.md', '正文改动');
    await waitFor(() => {
      expect(saveButton.hasAttribute('disabled')).toBe(false);
      expect(saveButton.getAttribute('aria-disabled')).not.toBe('true');
    });

    useDocumentsStore.setState((state) => ({
      openDocuments: state.openDocuments.map((doc) => ({ ...doc, dirty: false })),
      saveStates: {
        ...state.saveStates,
        'doc:章节/1.md': { phase: 'unknown', attempt: 1, savedAt: null, detail: null },
      },
    }));
    await waitFor(() => {
      expect(saveButton.hasAttribute('disabled')).toBe(false);
      expect(saveButton.getAttribute('aria-disabled')).not.toBe('true');
    });
  });

  it('savePhaseText reports conflict phase explicitly and truncated document shows read-only warning', async () => {
    const { savePhaseText } = await import('./DocumentDock');
    expect(savePhaseText(true, { phase: 'conflict', attempt: 0, savedAt: null })).toBe('存在版本冲突，请处理');

    useDocumentsStore.getState().reset();
    useDocumentsStore.getState().openDocument({
      documentId: 'doc:big.md',
      path: 'big.md',
      content: '仅前 2MB 内容',
      fingerprint: 'fp_big',
      truncated: true,
    });
    renderDock();
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText(/超过 2 MB/)).toBeTruthy();
    const saveButton = screen.getByRole('button', { name: '保存' });
    expect(saveButton.hasAttribute('disabled') || saveButton.getAttribute('aria-disabled') === 'true').toBe(true);
  });
});

describe('DocumentDock · Wave 2A regressions', () => {
  it('累加今日字数与连续写作天数，不再卡死为 0 (W2A-T1)', async () => {
    localStorage.removeItem('storyide.writing-stats.v1');
    openDocument('章节/1.md');
    renderDock();
    const badge = await screen.findByTestId('dock-today-progress');
    expect(badge.textContent).toContain('今日 0 字');

    act(() => {
      const fiftyWords = '风吹过山谷的时候，少年握紧手中的旧灯笼，脚步没有停下。远处的钟声一声声敲在石阶上，像是在提醒他不要回头看。';
      useDocumentsStore.getState().updateDraft('doc:章节/1.md', fiftyWords);
    });
    await waitFor(() => expect(badge.textContent).not.toContain('今日 0 字'));
    const raw = JSON.parse(localStorage.getItem('storyide.writing-stats.v1') ?? '{}') as { days?: Record<string, { words: number }> };
    const values = Object.values(raw.days ?? {});
    expect(values.length).toBeGreaterThanOrEqual(1);
    expect(values[0].words).toBeGreaterThanOrEqual(40);
  });

  it('上一章/下一章按中文章节自然顺序切换 (W2A-T3)', async () => {
    const names = ['第一章', '第二章', '第三章', '第四章', '第五章', '第六章', '第七章', '第八章', '第九章', '第十章'];
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: names.map((name, idx) => chapterRow(`ch-${idx + 1}`, `章节/${name}.md`)),
    });
    useTreeStore.setState({
      projectId: 'alpha',
      status: 'ready',
      tree: {
        root: names.map((name, idx) => ({
          kind: 'document' as const,
          id: `document:章节/${name}.md`,
          path: `章节/${name}.md`,
          name: `${name}.md`,
          documentId: `doc-${idx + 1}`,
          modified: '',
          size: 2,
          type: 'note',
          tags: [],
        })),
        orphaned: [],
      },
    });
    openDocument('章节/第二章.md');
    const { readDocument } = await import('../services/documents');
    vi.mocked(readDocument).mockResolvedValue({
      kind: 'ok',
      path: '章节/第三章.md',
      content: '第三章正文',
      fingerprint: 'fp_3',
      truncated: false,
    });
    renderDock({ onOpenBlueprint: vi.fn() });

    const next = await screen.findByRole('button', { name: '下一章' });
    fireEvent.click(next);
    await waitFor(() => expect(readDocument).toHaveBeenCalledWith('alpha', 'doc-3'));
  });

  it('普通 Markdown 文稿显示「设为故事章节」按钮，点击后调用 promote 并刷新章节栏 (W2A-T4)', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify(chapterRow('ch-new', '散稿/楔子.md')), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.mocked(fetchChapters).mockResolvedValueOnce({ kind: 'ok', chapters: [] });
    vi.mocked(fetchChapters).mockResolvedValueOnce({ kind: 'ok', chapters: [chapterRow('ch-new', '散稿/楔子.md')] });
    openDocument('散稿/楔子.md');
    renderDock({ onOpenBlueprint: vi.fn() });

    const promoteButton = await screen.findByRole('button', { name: '设为故事章节' });
    fireEvent.click(promoteButton);

    await waitFor(() => expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining('/api/story/drafts/promote'),
      expect.objectContaining({ method: 'POST' }),
    ));
    expect(await screen.findByTestId('chapter-neighbours')).toBeTruthy();
    fetchSpy.mockRestore();
  });

  it('关闭脏标签弹出放弃/保存/取消对话框并监听 beforeunload (W2A-T5)', async () => {
    openDocument('章节/1.md');
    useDocumentsStore.getState().updateDraft('doc:章节/1.md', '未保存改动');
    renderDock();

    const unloadEvent = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(unloadEvent);
    expect(unloadEvent.defaultPrevented).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: '关闭 章节/1.md' }));
    const dialog = await screen.findByRole('alertdialog', { name: /未保存修改/ });
    expect(within(dialog).getByRole('button', { name: '保存并关闭' })).toBeTruthy();
    expect(within(dialog).getByRole('button', { name: '取消' })).toBeTruthy();
    fireEvent.click(within(dialog).getByRole('button', { name: '放弃未保存修改并关闭' }));

    await waitFor(() => expect(useDocumentsStore.getState().openDocuments).toHaveLength(0));
  });

  it('挂载时发现未恢复的本机草稿并展示提示胶囊 (W2A-T6)', async () => {
    const { recoveryStore } = await import('../services/recovery');
    await recoveryStore.save({
      kind: 'document',
      projectId: 'alpha',
      documentId: 'doc-lost',
      path: '章节/失联草稿.md',
      draft: '崩溃前写的内容',
      baseFingerprint: 'fp_old',
      savedAt: new Date().toISOString(),
    });
    renderDock();
    expect(await screen.findByTestId('recoverable-drafts-banner')).toBeTruthy();
    await recoveryStore.remove('alpha', 'doc-lost');
  });

  it('状态栏显示正文 N 字与真实选区字数，并在保存/变更事件后刷新全书字数 (W3B-T3)', async () => {
    vi.mocked(fetchWordCount)
      .mockResolvedValueOnce({
        kind: 'ok',
        report: { chapters: [], total: { words: 100, characters: 100 }, target: null },
      } as never)
      .mockResolvedValueOnce({
        kind: 'ok',
        report: { chapters: [], total: { words: 250, characters: 250 }, target: null },
      } as never);

    useDocumentsStore.getState().openDocument({
      documentId: 'doc:wc.md',
      path: 'wc.md',
      content: '**你好**，世界！',
      fingerprint: 'fp_1',
    });
    useDocumentsStore.getState().setSelection('doc:wc.md', { start: 0, end: 6 });
    renderDock();

    expect(screen.getByText('正文 6 字')).toBeTruthy();
    // 选中 "**你好**" -> 剥离星号后为 2 字，而非 UTF-16 offset 差值 6
    expect(screen.getByText(/选中 2 字/)).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId('dock-project-progress').textContent).toContain('100'));

    window.dispatchEvent(new Event('storyide:word-count-changed'));
    await waitFor(() => expect(screen.getByTestId('dock-project-progress').textContent).toContain('250'));
  });

  it('选中正文通过悬浮气泡累积多段引用，且不再渲染状态栏引用按钮', async () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'doc:quote.md',
      path: 'quote.md',
      content: '风从江面吹来。灯塔在雾中亮起。',
      fingerprint: 'fp_1',
    });
    renderDock();
    const editorDom = await screen.findByLabelText('文档正文');
    const host = editorDom.closest<HTMLElement>('.cm-editor');
    const view = host && EditorView.findFromDOM(host);
    if (!view) throw new Error('CodeMirror view did not mount');

    expect(screen.queryByTestId('quote-selection-to-composer')).toBeNull();
    expect(screen.queryByTestId('editor-selection-bubble')).toBeNull();

    act(() => view.dispatch({ selection: { anchor: 0, head: 6 } }));
    expect(screen.queryByTestId('quote-selection-to-composer')).toBeNull();
    fireEvent.click(screen.getByTestId('bubble-quote-selection'));
    expect(useQuotedPassagesStore.getState().passages).toHaveLength(1);
    expect(useQuotedPassagesStore.getState().passages[0]).toMatchObject({
      documentId: 'doc:quote.md',
      path: 'quote.md',
      start: 0,
      end: 6,
      text: '风从江面吹来',
    });

    act(() => view.dispatch({ selection: { anchor: 7, head: 14 } }));
    fireEvent.click(screen.getByTestId('bubble-quote-selection'));
    expect(useQuotedPassagesStore.getState().passages).toHaveLength(2);
    expect(useQuotedPassagesStore.getState().passages[1].text).toBe('灯塔在雾中亮起');

    act(() => view.dispatch({ selection: { anchor: 7, head: 14 } }));
    fireEvent.click(screen.getByTestId('bubble-rewrite-selection'));
    expect(useQuotedPassagesStore.getState().passages).toHaveLength(1);
    expect(useQuotedPassagesStore.getState().pendingWorkflow).toBe('rewrite_selection');
  });
});

describe('文稿标签管理', () => {
  beforeEach(() => localStorage.clear());
  const tabs = () => within(screen.getByRole('tablist', { name: '已打开文档' }));
  const tab = (file: string) => tabs().getByRole('tab', { name: file + '（' + file + '.md）' });
  const item = (name: string) => screen.getByRole('menuitem', { name });

  it('pins, reorders and restores dormant tabs without saving prose or mixing workspaces', () => {
    openDocument('一.md');
    openDocument('二.md');
    const dock = (root: string, projectId = 'alpha') => <DocumentDock workspaceRoot={root} projectId={projectId} maximized={false} onToggleMaximize={vi.fn()} onClose={vi.fn()} />;
    const view = render(dock('root'));
    fireEvent.contextMenu(tab('二'));
    fireEvent.click(item('固定标签'));
    expect(tabs().getAllByRole('tab')[0].textContent).toBe('二');
    expect(tabs().queryByRole('button', { name: '关闭 二.md' })).toBeNull();
    fireEvent.contextMenu(tab('一'));
    fireEvent.click(item('向左移动'));
    expect(tabs().getAllByRole('tab').map(node => node.textContent)).toEqual(['二', '一', '文稿']);
    view.unmount();
    useDocumentsStore.getState().reset();
    expect(JSON.stringify(localStorage)).not.toContain('正文');
    const next = render(dock('root'));
    expect(tabs().getAllByRole('tab').map(node => node.textContent)).toEqual(['二', '一', '文稿']);
    expect(useDocumentsStore.getState().openDocuments).toHaveLength(0);
    next.unmount();
    const other = render(dock('other'));
    expect(tabs().getAllByRole('tab')).toHaveLength(1);
    other.unmount();
    render(dock('root', 'beta'));
    expect(tabs().getAllByRole('tab')).toHaveLength(1);
  });

  it('moves through history without replacing a draft, preserves unsaved and pinned tabs on close others', () => {
    openDocument('一.md');
    openDocument('二.md');
    openDocument('三.md');
    openDocument('四.md');
    useDocumentsStore.getState().updateDraft('doc:一.md', '待定的结尾');
    renderDock();
    fireEvent.click(tab('二'));
    fireEvent.click(screen.getByRole('button', { name: '后退' }));
    expect(tab('四').getAttribute('aria-selected')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: '前进' }));
    expect(tab('二').getAttribute('aria-selected')).toBe('true');
    fireEvent.contextMenu(tab('三'));
    fireEvent.click(item('固定标签'));
    fireEvent.contextMenu(tab('二'));
    fireEvent.click(item('关闭其他标签'));
    expect(useDocumentsStore.getState().openDocuments.map(doc => doc.path)).toEqual(['一.md','二.md','三.md']);
    expect(useDocumentsStore.getDraft('doc:一.md')?.draft).toBe('待定的结尾');
    fireEvent.click(screen.getByRole('button', { name: '打开新标签' }));
    expect(item('重新打开关闭的标签').getAttribute('disabled')).toBeNull();
    fireEvent.keyDown(item('重新打开关闭的标签'), { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
  });
});

describe('文稿和本章联动', () => {
  it('opens 本章 directly from a chapter without switching the active manuscript', async () => {
    const open = vi.fn();
    openDocument('章节/1.md');
    render(<DocumentDock projectId="alpha" maximized={false} onOpenSection={open} onToggleMaximize={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: '本章资料' }));
    expect(open).toHaveBeenCalledWith('context');
    expect(useDocumentsStore.getState().activeDocumentId).toBe('doc:章节/1.md');
  });

  it('keeps the close confirmation available on 开始 when a background tab is dirty', async () => {
    openDocument('雨夜.md');
    useDocumentsStore.getState().updateDraft('doc:雨夜.md', '还没保存');
    renderDock({ showStartPage: true });
    fireEvent.click(screen.getByRole('button', { name: '关闭 雨夜.md' }));
    fireEvent.click(await screen.findByRole('button', { name: '取消' }));
    expect(useDocumentsStore.getDraft('doc:雨夜.md')?.draft).toBe('还没保存');
    expect(screen.getByRole('tab', { name: '开始' }).getAttribute('aria-selected')).toBe('true');
  });
});

describe('文稿标签的恢复和关闭', () => {
  it('brings unresolved local recovery back to the author even on a single tab close', async () => {
    openDocument('待核对.md');
    useDocumentsStore.getState().proposeRecovery('doc:待核对.md', '断电前的文字', '2026-11-23T08:07:00Z');
    openDocument('其他.md');
    const select = vi.fn();
    render(<DocumentDock projectId="alpha" showStartPage onSelectDockView={select} maximized={false} onToggleMaximize={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '关闭 待核对.md' }));
    expect(useDocumentsStore.getState().recoveryPrompt?.draft).toBe('断电前的文字');
    expect(useDocumentsStore.getState().activeDocumentId).toBe('doc:待核对.md');
    expect(select).toHaveBeenCalledWith('documents');
  });

  it('does not close a clean tab still waiting for a save receipt', () => {
    openDocument('回执.md');
    useDocumentsStore.getState().setSaveState('doc:回执.md', { phase: 'unknown' });
    renderDock();
    fireEvent.click(screen.getByRole('button', { name: '关闭 回执.md' }));
    expect(useDocumentsStore.getState().saveStates['doc:回执.md']?.phase).toBe('unknown');
  });

  it('keeps a pinned tab when directory refresh fails, without treating it as deleted', async () => {
    const { dockStorageKey, writeDockMemory } = await import('./dockMemory');
    const storage = dockStorageKey('offline', 'alpha');
    writeDockMemory(storage, { active: 'file:夜航.md', open: ['file:夜航.md'], pinned: ['file:夜航.md'], closed: [], recent: [] });
    const load = vi.spyOn(useTreeStore.getState(), 'load').mockImplementation(async () => {
      useTreeStore.setState({ projectId: 'alpha', status: 'failed' });
    });
    try {
      render(<DocumentDock projectId="alpha" workspaceRoot="offline" maximized={false} onToggleMaximize={vi.fn()} onClose={vi.fn()} />);
      await waitFor(() => expect(load).toHaveBeenCalled());
      expect(screen.getByRole('tab', { name: '夜航（夜航.md）' }).getAttribute('aria-description')).toBe('已固定');
      expect(screen.queryByText(/项目里找不到/)).toBeNull();
    } finally {
      load.mockRestore();
      localStorage.removeItem(storage);
    }
  });

  it('restores just the active tab by path and respects explicit navigation', async () => {
    const { dockStorageKey, writeDockMemory } = await import('./dockMemory');
    const storage = dockStorageKey('active', 'alpha');
    const seed = () => writeDockMemory(storage, { active:'file:夜航.md', open: ['file:雾港.md', 'file:夜航.md'], pinned: [], closed: [], recent: [] });
    const dock = <DocumentDock projectId="alpha" workspaceRoot="active" maximized={false} onToggleMaximize={vi.fn()} onClose={vi.fn()} />;
    const requested = vi.spyOn(useDocumentsStore.getState(), 'requestOpenPath');
    try {
      seed();
      const first = render(dock);
      await waitFor(() => expect(requested.mock.calls.map(args => args[0])).toEqual(['夜航.md']));
      first.unmount();
      requested.mockClear();
      seed();
      useDocumentsStore.getState().requestOpenPath('刚点的.md');
      render(dock);
      expect(requested.mock.calls.map(args => args[0])).toEqual(['刚点的.md']);
    } finally {
      requested.mockRestore();
      localStorage.removeItem(storage);
    }
  });
});
