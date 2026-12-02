import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { BlueprintChapterActions, BlueprintChapterDeleteDialog } from './BlueprintChapterActions';
import { fetchDocumentOperation, trashPath } from '../../services/documents';
import { recoveryStore } from '../../services/recovery';
import { useDocumentsStore } from '../../state/documents';
import { blueprintEditorIdentity, useEditorDrafts } from './editorDrafts';
import type { BlueprintChapterSummary, ChapterBlueprintContent } from './types';

vi.mock('../../services/documents', () => ({ trashPath: vi.fn(), fetchDocumentOperation: vi.fn(), newOperationId: () => 'chapter-delete-op' }));
vi.mock('../../services/recovery', () => ({ recoveryStore: { list: vi.fn(async () => []), save: vi.fn(), remove: vi.fn() } }));

const chapter: BlueprintChapterSummary = { chapter_id: 'delete-ch', title: '灯灭之后', note_path: '章节/灯灭.md', status: 'drafting', current_revision_id: 'rev-1', updated_at: '', scope_key: 'chapter:delete-ch', alignment: 'empty', adopted_revision_id: null, content_hash: 'h', diagnostics: [] };
const content: ChapterBlueprintContent = { kind: 'chapter', title: chapter.title, purpose: '', goals: [], direction: '', outline: [], conflict_and_emotion: '', author_notes: '', pov_entity_id: null, participant_entity_ids: [], references: [], thread_plans: [] };
const mount = (onDeleted = vi.fn(async () => {})) => render(<BlueprintChapterDeleteDialog projectId="alpha" chapter={chapter} onClose={vi.fn()} onDeleted={onDeleted} />);

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  useEditorDrafts.getState().reset();
  useDocumentsStore.getState().reset();
  vi.mocked(recoveryStore.list).mockResolvedValue([]);
  vi.mocked(trashPath).mockResolvedValue({ kind: 'applied', trashId: 'chapter-delete-op', trashedDocuments: 1, affectedChapters: [chapter.chapter_id] });
});

describe('蓝图章节操作', () => {
  it('菜单支持方向键与 Escape，焦点回到三点按钮', async () => {
    render(<BlueprintChapterActions chapter={chapter} onOpenDocument={vi.fn()} onDelete={vi.fn()} />);
    const trigger = screen.getByRole('button', { name: `${chapter.title}的更多操作` });
    fireEvent.click(trigger);
    expect(screen.getByRole('menu')).toBeTruthy();
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'ArrowDown' });
    expect(document.activeElement).toBe(screen.getByRole('menuitem', { name: '删除章节' }));
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it('只有明确确认才写入，连点不发送第二次删除', async () => {
    let settle!: (value: Awaited<ReturnType<typeof trashPath>>) => void;
    vi.mocked(trashPath).mockImplementation(() => new Promise((resolve) => { settle = resolve; }));
    const onDeleted = vi.fn(async () => {});
    mount(onDeleted);
    const confirm = screen.getByRole('button', { name: '确认删除章节' });
    await waitFor(() => expect((confirm as HTMLButtonElement).disabled).toBe(false));
    expect(trashPath).not.toHaveBeenCalled();
    fireEvent.click(confirm); fireEvent.click(confirm);
    await waitFor(() => expect(trashPath).toHaveBeenCalledTimes(1));
    expect(trashPath).toHaveBeenCalledWith('alpha', chapter.note_path, 'chapter-delete-op');
    settle({ kind: 'applied', trashId: 'chapter-delete-op', trashedDocuments: 1, affectedChapters: [chapter.chapter_id] });
    await waitFor(() => expect(onDeleted).toHaveBeenCalledOnce());
  });

  it('uses an explicit alert dialog for the destructive chapter confirmation', async () => {
    mount();

    const confirmation = screen.getByRole('alertdialog', { name: '删除章节？' });
    expect(confirmation.textContent).toContain(chapter.note_path);
    await waitFor(() => expect((screen.getByRole('button', { name: '确认删除章节' }) as HTMLButtonElement).disabled).toBe(false));
    expect(trashPath).not.toHaveBeenCalled();
  });

  it('未知结果关闭再打开仍只核对原 operation，已应用后刷新目录', async () => {
    vi.mocked(trashPath).mockResolvedValue({ kind: 'unknown', detail: 'timeout' });
    const first = mount();
    const confirm = screen.getByRole('button', { name: '确认删除章节' });
    await waitFor(() => expect((confirm as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(confirm);
    await screen.findByRole('button', { name: '核对操作结果' });
    first.unmount();
    const onDeleted = vi.fn(async () => {});
    mount(onDeleted);
    expect(screen.queryByRole('button', { name: '确认删除章节' })).toBeNull();
    vi.mocked(fetchDocumentOperation).mockResolvedValue({ kind: 'ok', status: 'running', errorCode: null });
    fireEvent.click(screen.getByRole('button', { name: '核对操作结果' }));
    await screen.findByText(/这次删除尚未确认/);
    vi.mocked(fetchDocumentOperation).mockResolvedValue({ kind: 'ok', status: 'applied', errorCode: null });
    fireEvent.click(screen.getByRole('button', { name: '核对操作结果' }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalledOnce());
    expect(fetchDocumentOperation).toHaveBeenLastCalledWith('alpha', 'chapter-delete-op');
    expect(trashPath).toHaveBeenCalledTimes(1);
  });

  it('未保存的蓝图阻止删除，作者文字不被清空', async () => {
    const identity = blueprintEditorIdentity('alpha', chapter.scope_key);
    useEditorDrafts.getState().seed(identity, { content, baseContentHash: 'h', baseAdoptedRevisionId: null });
    useEditorDrafts.getState().edit(identity, { ...content, purpose: '还没保存的作者内容' });
    mount();
    expect(await screen.findByRole('alert')).toHaveProperty('textContent', expect.stringContaining('未保存修改'));
    fireEvent.click(screen.getByRole('button', { name: '确认删除章节' }));
    expect(trashPath).not.toHaveBeenCalled();
    expect(useEditorDrafts.getState().read(identity)?.content).toMatchObject({ purpose: '还没保存的作者内容' });
  });

  it('尚未打开过的本地恢复稿也会阻止删除', async () => {
    vi.mocked(recoveryStore.list).mockResolvedValue([{ kind: 'blueprint', projectId: 'alpha', documentId: 'blueprint:chapter:delete-ch:new', path: '', draft: JSON.stringify(content), baseFingerprint: 'h', savedAt: new Date().toISOString() }]);
    mount();
    await screen.findByText(/本章还有本地未保存稿/);
    expect((screen.getByRole('button', { name: '确认删除章节' }) as HTMLButtonElement).disabled).toBe(true);
    expect(trashPath).not.toHaveBeenCalled();
  });

  it.each(['dirty', 'saving', 'unknown', 'sync-hold'] as const)('正文 %s 时不删除文件', async (state) => {
    const documents = useDocumentsStore.getState();
    documents.openDocument({ documentId: 'doc-delete', path: chapter.note_path, content: '正文基线', fingerprint: 'base' });
    if (state === 'dirty') documents.updateDraft('doc-delete', '未保存正文');
    else if (state === 'sync-hold') documents.applySyncHold('doc-delete', { promotionId: 'pending', codes: ['unconfirmed'] });
    else documents.setSaveState('doc-delete', { phase: state });
    mount();
    await screen.findByText(/本章正文有未保存修改或操作尚未确认/);
    expect((screen.getByRole('button', { name: '确认删除章节' }) as HTMLButtonElement).disabled).toBe(true);
    expect(trashPath).not.toHaveBeenCalled();
    expect(useDocumentsStore.getState().openDocuments).toHaveLength(1);
  });
});
