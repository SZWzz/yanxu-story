import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ResumeWriting } from './ResumeWriting';
import { fetchChapters } from '../../services/story';
import { useAgentStore } from '../../state/agent';
import type { AgentSessionRow } from '../../services/agent';
import { useDocumentsStore } from '../../state/documents';
vi.mock('../../services/story', () => ({ fetchChapters: vi.fn() }));
const chapter = (id: string, at: string) => ({ id, project_id: 'a', note_path: `章节/${id}.md`, title: id, updated_at: at });
beforeEach(() => { vi.clearAllMocks(); useDocumentsStore.getState().reset(); useAgentStore.setState({ projectId: null, sessions: [] }); });
describe('ResumeWriting', () => {
  it('跳过归档章和已确认无法打开的文件，继续可编辑的最近章节', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [
      { ...chapter('旧结局', '2026-03-03'), status: 'archived' },
      { ...chapter('已移走', '2026-03-02'), content_available: false },
      chapter('正文', '2026-03-01'),
    ] } as Awaited<ReturnType<typeof fetchChapters>>);
    const open = vi.fn();
    render(<ResumeWriting projectId="a" onOpenDocument={open} onOpenBlueprint={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: '继续写作：正文' }));
    expect(open).toHaveBeenCalledWith('章节/正文.md');
  });
  it('恢复写作时把排队的任务与已开工、已完成区分开', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
    useAgentStore.setState({ projectId: 'a', sessions: [
      { id: 'done', project_id: 'a', title: '第二章', attention: null, archived: false, updated_at: '2026-02-02' },
      { id: 'queue', project_id: 'a', title: '第三章', attention: 'queued', archived: false, updated_at: '2026-02-01' },
    ] as AgentSessionRow[] });
    render(<ResumeWriting projectId="a" onOpenDocument={vi.fn()} onOpenBlueprint={vi.fn()} onSelectTask={vi.fn()} />);
    await waitFor(() => expect(fetchChapters).toHaveBeenCalledWith('a'));
    expect(screen.getByText(/任务排队中/)).toBeTruthy();
    expect(screen.getByRole('button', { name: '返回任务：第三章' })).toBeTruthy();
  });
  it('never offers another project buffer even when the file path is identical', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
    useDocumentsStore.getState().openDocument({ projectId: 'a', documentId: 'a-document', path: '同名手记.md', content: '原文', fingerprint: 'f' });
    useDocumentsStore.getState().updateDraft('a-document', 'A 的私有草稿');
    render(<ResumeWriting projectId="b" onOpenDocument={vi.fn()} onOpenBlueprint={vi.fn()} />);
    await waitFor(() => expect(fetchChapters).toHaveBeenCalledWith('b'));
    expect(screen.queryByRole('button', { name: '继续写作：同名手记.md' })).toBeNull();
    expect(useDocumentsStore.getState().openDocuments[0].draft).toBe('A 的私有草稿');
  });

  it('returns to a waiting task without sending, retrying or applying it, and hides other project tasks', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
    useAgentStore.setState({ projectId: 'a', sessions: [
      { id: 'recent', project_id: 'a', title: '普通任务', attention: null, archived: false, updated_at: '2026-02-02' },
      { id: 'waiting', project_id: 'a', title: '蓝图待确认', attention: 'waiting', archived: false, updated_at: '2026-02-01' },
    ] as AgentSessionRow[] });
    const select = vi.fn();
    const view = render(<ResumeWriting projectId="a" onOpenDocument={vi.fn()} onOpenBlueprint={vi.fn()} onSelectTask={select} />);
    fireEvent.click(screen.getByRole('button', { name: '返回任务：蓝图待确认' }));
    expect(select).toHaveBeenCalledWith('waiting');
    view.rerender(<ResumeWriting projectId="b" onOpenDocument={vi.fn()} onOpenBlueprint={vi.fn()} onSelectTask={select} />);
    expect(screen.queryByRole('button', { name: '返回任务：蓝图待确认' })).toBeNull();
    await waitFor(() => expect(fetchChapters).toHaveBeenCalledWith('b'));
  });

  it('opens the most recently saved chapter through the existing document path', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [chapter('旧章', '2026-01-01'), chapter('新章', '2026-02-01')] } as Awaited<ReturnType<typeof fetchChapters>>);
    const open = vi.fn();
    render(<ResumeWriting projectId="a" onOpenDocument={open} onOpenBlueprint={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: '继续写作：新章' }));
    expect(open).toHaveBeenCalledWith('章节/新章.md');
  });
  it('prefers the active buffer and keeps unsaved text in its existing owner', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
    useDocumentsStore.getState().openDocument({ projectId: 'a', documentId: 'd', path: '手记.md', content: '原文', fingerprint: 'f' });
    useDocumentsStore.getState().updateDraft('d', '未保存作者文字');
    const open = vi.fn();
    render(<ResumeWriting projectId="a" onOpenDocument={open} onOpenBlueprint={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '继续写作：手记.md' }));
    expect(open).toHaveBeenCalledWith('手记.md');
    expect(useDocumentsStore.getState().openDocuments[0].draft).toBe('未保存作者文字');
    await waitFor(() => expect(fetchChapters).toHaveBeenCalledWith('a'));
  });
  it('ignores a previous project response and offers retry on failure', async () => {
    let settle!: (value: Awaited<ReturnType<typeof fetchChapters>>) => void;
    vi.mocked(fetchChapters).mockImplementationOnce(() => new Promise(resolve => { settle = resolve; })).mockResolvedValueOnce({ kind: 'failed', detail: 'network' }).mockResolvedValueOnce({ kind: 'ok', chapters: [] });
    const props = { onOpenDocument: vi.fn(), onOpenBlueprint: vi.fn() };
    const view = render(<ResumeWriting projectId="a" {...props} />);
    view.rerender(<ResumeWriting projectId="b" {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: '重试读取最近章节' }));
    settle({ kind: 'ok', chapters: [chapter('旧项目', '2026-01-01')] } as Awaited<ReturnType<typeof fetchChapters>>);
    await waitFor(() => expect(fetchChapters).toHaveBeenCalledTimes(3));
    expect(screen.queryByText('旧项目')).toBeNull();
  });
});
