import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import { DocumentDock } from './DocumentDock';
import { useDocumentsStore } from '../state/documents';
import { useTreeStore } from '../state/tree';
import { fetchChapters } from '../services/story';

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
});

describe('DocumentDock · 就近跳转（B13）', () => {
  it('本章操作菜单在点回正文或完成跳转后收起', async () => {
    openDocument('章节/1.md');
    renderDock({ onOpenBlueprint: vi.fn() });
    const trigger = await screen.findByRole('button', { name: '本章操作' });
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

  it('keeps open tabs and line numbers while showing dock side as an icon', async () => {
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
    expect(tabs.textContent).toContain('章节/第一章.md');
    await waitFor(() => expect(document.querySelector('.cm-gutter.cm-lineNumbers')).toBeTruthy());

    const dockSide = screen.getByRole('button', { name: '文稿栏停靠方向' });
    expect(dockSide.textContent?.trim()).toBe('');
    expect(dockSide.querySelector('svg')).toBeTruthy();
    fireEvent.click(dockSide);
    expect(onToggleDockSide).toHaveBeenCalledOnce();
  });
});
