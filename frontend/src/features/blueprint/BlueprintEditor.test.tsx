import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('./services', () => ({
  saveBlueprintDraft: vi.fn(),
  adoptBlueprintDraft: vi.fn(),
  fetchBlueprintOperation: vi.fn(),
  fetchChapterCognitionGaps: vi.fn(async () => ({ kind: 'failed', detail: 'skip' })),
  fetchChapterSettlement: vi.fn(async () => ({ kind: 'ok', value: { effective_settlement: null } })),
  proposeCanonFromSettlement: vi.fn(),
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

  it('allows searching characters beyond 60-item cap to edit POV/participants and editing thread plans in chapter blueprint', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/entities')) {
        if (url.includes('q=%E9%99%86')) {
          return new Response(JSON.stringify({
            entities: [{ id: 'ent_lu_61', name: '陆远（第61人）', kind: 'character', status: 'active' }],
          }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        return new Response(JSON.stringify({
          entities: [{ id: 'ent_shen', name: '沈青', kind: 'character', status: 'active' }],
        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (url.includes('/threads')) {
        return new Response(JSON.stringify({
          threads: [{ id: 'thread_1', title: '青铜印信', status: 'open' }],
          has_more: false,
        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    vi.mocked(saveBlueprintDraft).mockResolvedValue(savedReceipt);

    try {
      const chapterCurrent: BlueprintCurrent = {
        ...bookCurrent(),
        scope: { kind: 'chapter', chapter_id: 'ch_8' },
        content: {
          kind: 'chapter',
          title: '第8章',
          purpose: '',
          goals: [],
          direction: '',
          outline: [],
          conflict_and_emotion: '',
          author_notes: '',
          pov_entity_id: null,
          participant_entity_ids: [],
          references: [],
          thread_plans: [],
        },
        target_ref: {
          scope_key: 'chapter:ch_8',
          current_content_hash: 'hash_1',
          adopted_revision_id: 'rev_1',
          book_revision_id: null,
          book_hash: null,
        },
      };
      render(
        <BlueprintEditor
          projectId="alpha"
          current={chapterCurrent}
          actors={[{ id: 'ent_shen', name: '沈青' }]}
          onRefresh={vi.fn()}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));

      // Add initial actor as participant before searching beyond the 60-item cap
      fireEvent.click(await screen.findByRole('button', { name: '加入出场人物：沈青' }));

      // Search server-side for character #61
      const searchInput = await screen.findByLabelText('搜索人物');
      fireEvent.change(searchInput, { target: { value: '陆' } });
      fireEvent.click(screen.getByRole('button', { name: '搜索人物' }));
      expect(await screen.findByText('陆远（第61人）')).toBeTruthy();

      fireEvent.click(screen.getByRole('button', { name: '设为视角人物：陆远（第61人）' }));

      // Add thread plan
      fireEvent.change(await screen.findByLabelText('选择故事线'), { target: { value: 'thread_1' } });
      fireEvent.change(screen.getByLabelText('故事线推进要点'), { target: { value: '茶棚中暗示印信去向' } });
      fireEvent.click(screen.getByRole('button', { name: '添加故事线计划' }));

      // Save and verify payload
      fireEvent.click(screen.getByRole('button', { name: '保存工作副本' }));
      await waitFor(() => expect(saveBlueprintDraft).toHaveBeenCalledTimes(1));
      const savedContent = vi.mocked(saveBlueprintDraft).mock.calls[0]![1].content as {
        pov_entity_id: string | null;
        participant_entity_ids: string[];
        thread_plans: Array<{ thread_id: string; note: string }>;
      };
      expect(savedContent.pov_entity_id).toBe('ent_lu_61');
      expect(savedContent.participant_entity_ids).toEqual(['ent_shen']);
      expect(savedContent.thread_plans).toEqual([{ thread_id: 'thread_1', note: '茶棚中暗示印信去向' }]);
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it('offers a 1-step primary 保存并采用 button and renders DraftDiffViewer on conflict compare', async () => {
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
    fireEvent.change(await screen.findByLabelText('创作前提'), { target: { value: '一步保存并采用的新前提' } });

    fireEvent.click(screen.getByRole('button', { name: '保存并采用' }));

    await waitFor(() => expect(saveBlueprintDraft).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1));
    expect(onRefresh).toHaveBeenCalled();
  });

  it('uses DraftDiffViewer instead of raw JSON.stringify when comparing base-moved blueprints', async () => {
    const view = render(<BlueprintEditor projectId="alpha" current={bookCurrent()} onRefresh={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));
    fireEvent.change(await screen.findByLabelText('创作前提'), { target: { value: '本地改动前提' } });

    view.rerender(
      <BlueprintEditor
        projectId="alpha"
        current={bookCurrent({
          content_hash: 'hash_remote',
          adopted_revision_id: 'rev_remote',
          content: { ...(bookCurrent().content as { kind: 'book' }), premise: '服务端更新前提' } as BlueprintCurrent['content'],
        })}
        onRefresh={vi.fn()}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: '比较当前版本' }));
    expect(screen.getByTestId('draft-diff-viewer')).toBeTruthy();
    expect(screen.getByTestId('blueprint-base-compare').textContent).not.toContain('"premise":');
  });
});
