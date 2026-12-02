import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('./services', () => ({
  saveBlueprintDraft: vi.fn(),
  adoptBlueprintDraft: vi.fn(),
  fetchBlueprintOperation: vi.fn(),
}));

import { adoptBlueprintDraft, fetchBlueprintOperation, saveBlueprintDraft } from './services';
import { BlueprintEditor } from './BlueprintEditor';
import { persistEditorDraft, removeEditorDraft, useEditorDrafts, type EditorDraftIdentity } from './editorDrafts';
import type { BlueprintCurrent } from './types';

function bookCurrent(overrides: Partial<BlueprintCurrent> = {}): BlueprintCurrent {
  return {
    project_id: 'alpha',
    scope: { kind: 'book' },
    content: {
      kind: 'book',
      premise: '服务端前提',
      themes: '',
      synopsis: '',
      structure: '',
      style_requirements: '',
      author_notes: '',
      references: [],
      thread_plans: [],
      chapter_notes: [],
    },
    adopted_revision_id: 'rev_1',
    content_hash: 'hash_1',
    alignment: 'adopted',
    chapter_revision_id: null,
    chapter_updated_at: null,
    target_ref: {
      scope_key: 'book',
      current_content_hash: 'hash_1',
      adopted_revision_id: 'rev_1',
      book_revision_id: null,
      book_hash: null,
    },
    draft_source: null,
    diagnostics: [],
    ...overrides,
  };
}

function renderEditor(current = bookCurrent(), onRefresh = vi.fn()) {
  render(<BlueprintEditor projectId="alpha" current={current} onRefresh={onRefresh} />);
  return onRefresh;
}

const savedReceipt = {
  kind: 'ok' as const,
  value: {
    project_id: 'alpha', operation_id: 'op_1', scope_key: 'book', draft_id: 'draft_1',
    revision: 1, status: 'editing', content_hash: 'hash_2', base_content_hash: 'hash_2',
    updated_at: '2026-10-04T00:00:00Z',
  },
};

beforeEach(() => {
  vi.resetAllMocks();
  useEditorDrafts.getState().reset();
  void removeEditorDraft({ projectId: 'alpha', scopeKey: 'book', draftId: null });
});

describe('BlueprintEditor', () => {
  it('starts from the adopted baseline and only unlocks the form after 编辑蓝图', async () => {
    renderEditor();

    expect(screen.getByText(/采用版本 rev_1/)).toBeTruthy();
    expect(screen.queryByTestId('book-blueprint-editor')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));

    const premise = (await screen.findByLabelText('创作前提')) as HTMLTextAreaElement;
    expect(premise.value).toBe('服务端前提');
    expect(screen.getByRole('button', { name: '采用此版本' }).hasAttribute('disabled')).toBe(true);
  });

  it('associates the structure hint with its textarea for assistive technology', async () => {
    renderEditor();
    fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));

    const structure = await screen.findByRole('textbox', { name: '整体结构' });
    const describedBy = structure.getAttribute('aria-describedby')?.split(/\s+/) ?? [];
    expect(describedBy.some((id) => document.getElementById(id)?.textContent?.includes('卷册结构本版不做'))).toBe(true);
  });

  it('saves a working copy without changing the adopted version, then adopts it', async () => {
    vi.mocked(saveBlueprintDraft).mockResolvedValue(savedReceipt);
    vi.mocked(adoptBlueprintDraft).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha', operation_id: 'op_2', scope_key: 'book', revision_id: 'rev_2',
        content_hash: 'hash_2', adopted_from_draft_id: 'draft_1',
      },
    });
    const onRefresh = renderEditor();
    fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));
    fireEvent.change(await screen.findByLabelText('创作前提'), { target: { value: '作者改过的前提' } });

    expect(screen.getByText(/有未保存修改/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '保存工作副本' }));

    await waitFor(() => expect(saveBlueprintDraft).toHaveBeenCalledTimes(1));
    const [, request] = vi.mocked(saveBlueprintDraft).mock.calls[0]!;
    expect(request).toMatchObject({
      scope_key: 'book',
      base_content_hash: 'hash_1',
      base_adopted_revision_id: 'rev_1',
      draft_id: null,
    });
    expect((request.content as { premise: string }).premise).toBe('作者改过的前提');
    expect(await screen.findByText(/采用版本尚未改变/)).toBeTruthy();
    // 保存**没有**刷新 current：采用版本还没变。
    expect(onRefresh).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '采用此版本' }));
    await waitFor(() => expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1));
    expect(vi.mocked(adoptBlueprintDraft).mock.calls[0]![1]).toMatchObject({
      draft_id: 'draft_1',
      expected_draft_revision: 1,
      expected_current_hash: 'hash_1',
      expected_adopted_revision_id: 'rev_1',
    });
    expect(await screen.findByText(/已采用/)).toBeTruthy();
    expect(onRefresh).toHaveBeenCalled();
  });

  it('refuses to adopt a draft whose local input was never saved', async () => {
    renderEditor();
    fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));
    fireEvent.change(await screen.findByLabelText('创作前提'), { target: { value: '还没保存' } });

    expect(screen.getByRole('button', { name: '采用此版本' }).hasAttribute('disabled')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '采用此版本' }));
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('freezes on an unknown save outcome and offers only a read-only reconcile', async () => {
    vi.mocked(saveBlueprintDraft).mockResolvedValue({ kind: 'unknown', detail: 'network' });
    renderEditor();
    fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));
    fireEvent.change(await screen.findByLabelText('创作前提'), { target: { value: '未知结果的那一版' } });

    fireEvent.click(screen.getByRole('button', { name: '保存工作副本' }));

    expect(await screen.findByText(/保存结果未知/)).toBeTruthy();
    expect(screen.getByText(/不会重复提交/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '保存工作副本' }));
    expect(saveBlueprintDraft).toHaveBeenCalledTimes(1);

    vi.mocked(fetchBlueprintOperation).mockResolvedValue({ kind: 'ok', value: { status: 'absent' } });
    fireEvent.click(screen.getByRole('button', { name: '核对操作结果' }));

    expect(await screen.findByText(/那次操作没有应用/)).toBeTruthy();
    expect((screen.getByLabelText('创作前提') as HTMLTextAreaElement).value).toBe('未知结果的那一版');
  });

  it('restores an unsaved working copy after a reload instead of losing the author text', async () => {
    const identity: EditorDraftIdentity = { projectId: 'alpha', scopeKey: 'book', draftId: null };
    const drafts = useEditorDrafts.getState();
    drafts.seed(identity, {
      content: bookCurrent().content,
      baseContentHash: 'hash_1',
      baseAdoptedRevisionId: 'rev_1',
    });
    drafts.edit(identity, {
      ...(bookCurrent().content as { kind: 'book' }),
      premise: '上次没保存的前提',
    } as BlueprintCurrent['content']);
    await persistEditorDraft(identity, useEditorDrafts.getState().read(identity)!);
    useEditorDrafts.getState().reset();

    renderEditor();

    expect(await screen.findByText(/已恢复你上次未保存的蓝图工作副本/)).toBeTruthy();
    expect((screen.getByLabelText('创作前提') as HTMLTextAreaElement).value).toBe('上次没保存的前提');
  });

  it('keeps the author text when the server refuses with a conflict', async () => {
    vi.mocked(saveBlueprintDraft).mockResolvedValue({
      kind: 'conflict', code: 'blueprint_stale', message: '当前蓝图已变化；请刷新后再保存副本。',
    });
    renderEditor();
    fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));
    fireEvent.change(await screen.findByLabelText('创作前提'), { target: { value: '冲突时的本地文字' } });

    fireEvent.click(screen.getByRole('button', { name: '保存工作副本' }));

    expect(await screen.findByText(/当前蓝图已变化/)).toBeTruthy();
    expect((screen.getByLabelText('创作前提') as HTMLTextAreaElement).value).toBe('冲突时的本地文字');
    // 冲突不是未知结果：可以再次保存（inFlight 已清）。
    expect(screen.queryByText(/不会重复提交/)).toBeNull();
  });
});
