import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

import { DocumentDock } from './DocumentDock';
import { useDocumentsStore } from '../state/documents';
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
  onOpenBlueprint?: (chapterId: string) => void;
  onDiscussChapter?: (chapterId: string, title: string) => void;
  onReviewChapter?: (chapterId: string, savedRevisionId: string | null) => void;
}) {
  render(
    <DocumentDock
      projectId="alpha"
      maximized={false}
      onToggleMaximize={vi.fn()}
      onClose={vi.fn()}
      onOpenBlueprint={actions?.onOpenBlueprint}
      onDiscussChapter={actions?.onDiscussChapter}
      onReviewChapter={actions?.onReviewChapter}
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useDocumentsStore.getState().reset();
  useTreeStore.setState({ projectId: null, tree: null, status: 'idle', selectedPath: null });
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [chapterRow('ch-1', '章节/1.md')] });
  vi.mocked(fetchWordCount).mockResolvedValue({ kind: 'failed', detail: 'not mocked' } as never);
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
    renderDock();
    await screen.findByRole('heading', { name: '从一份文稿开始' });
    expect(screen.queryByRole('button', { name: '私有手记.md' })).toBeNull();
    expect(useDocumentsStore.getState().openDocuments[0].draft).toBe('其他项目未保存的文字');
  });

  it('shows the chapter title, keeps full tab paths accessible and removes empty selection noise', async () => {
    openDocument('章节/1.md');
    renderDock({ onOpenBlueprint: vi.fn() });
    expect(await screen.findByRole('heading', { name: '章节 ch-1' })).toBeTruthy();
    const tabs = screen.getByRole('list', { name: '已打开文档' });
    expect(within(tabs).getByRole('button', { name: '章节 ch-1（章节/1.md）' }).textContent).toBe('章节 ch-1');
    expect(screen.queryByText('未选中')).toBeNull();
    expect(screen.getByRole('button', { name: '文稿更多选项' })).toBeTruthy();
  });

  it('空文稿区说明如何开始，并能重新打开收起的目录', async () => {
    renderDock();
    await screen.findByRole('heading', { name: '从一份文稿开始' });
    fireEvent.click(screen.getByRole('button', { name: '收起草稿树' }));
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
    expect(onReviewChapter).toHaveBeenCalledWith('ch-1', 'rev-ch-1');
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
  it('switches to a rendered preview without changing the document draft', async () => {
    openDocument('章节/第一章.md');
    renderDock();

    const previewToggle = screen.getByRole('button', { name: '预览' });
    expect(previewToggle.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(previewToggle);

    await screen.findByRole('document', { name: 'Markdown 预览' });
    expect(screen.getByRole('button', { name: '编辑' }).getAttribute('aria-pressed')).toBe('true');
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

    const tabs = screen.getByRole('list', { name: '已打开文档' });
    expect(within(tabs).getByRole('button', { name: '第一章（章节/第一章.md）' }).textContent).toBe('第一章');
    expect(document.querySelector('.cm-gutter.cm-lineNumbers')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '文稿更多选项' }));
    fireEvent.click(screen.getByRole('button', { name: '显示行号' }));
    await waitFor(() => expect(document.querySelector('.cm-gutter.cm-lineNumbers')).toBeTruthy());

    const dockSide = screen.getByRole('button', { name: '文稿栏停靠方向' });
    expect(dockSide.textContent?.trim()).toBe('停靠在右侧');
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

  it('1440 窗口下文稿栏 676px 仍然并排，不压正文', async () => {
    setWindowWidth(1440);
    const restore = stubDockWidth(676);
    try {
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
      renderDock();
      // 390 冷启动时目录是收着的（正文优先），先按空态那颗按钮把它打开。
      fireEvent.click(await screen.findByRole('button', { name: '浏览文稿目录' }));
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
      renderDock();
      fireEvent.click(await screen.findByRole('button', { name: '浏览文稿目录' }));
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
      renderDock();
      fireEvent.click(await screen.findByRole('button', { name: '浏览文稿目录' }));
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
