import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import {
  applyDraftCandidate,
  fetchDraftCandidate,
  fetchStoryChapter,
  rejectDraftCandidate,
  saveDraftCandidate,
} from '../../services/story';
import { useDocumentsStore } from '../../state/documents';
import { useCandidateReviewDrafts } from '../../state/candidateReviewDrafts';
import { candidateRecoveryDocumentId } from '../../domain/recovery';
import { recoveryStore } from '../../services/recovery';
import { DraftCandidateReview } from './DraftCandidateReview';

vi.mock('../../services/story', () => ({
  applyDraftCandidate: vi.fn(),
  fetchDraftCandidate: vi.fn(),
  fetchStoryChapter: vi.fn(),
  rejectDraftCandidate: vi.fn(),
  saveDraftCandidate: vi.fn(),
}));

const original = '开头。\n\n原来的段落。\n\n结尾。';
const generated = '开头。\n\n模型建议的段落。\n\n结尾。';
const candidate = {
  id: 'candidate_1',
  chapter_id: 'chapter_1',
  base_revision_id: 'rev_1',
  content: generated,
  content_hash: 'generated_hash',
  original_content_hash: 'generated_hash',
  status: 'staged',
  freshness: { state: 'fresh', reason: '' },
  source_review: { chapter_revision_id: 'rev_1', body_hash: 'body_hash' },
};
const chapter = {
  id: 'chapter_1', project_id: 'alpha', note_path: '01.md', title: '第一章', status: 'drafting',
  pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_1',
  content_hash: 'body_hash', content: original, content_available: true, created_at: 't1', updated_at: 't2',
};

function renderReview() {
  return render(
    <DraftCandidateReview projectId="alpha" chapterId="chapter_1" candidateId="candidate_1" />,
  );
}

describe('DraftCandidateReview', () => {
  beforeEach(() => {
    useCandidateReviewDrafts.getState().reset();
    vi.mocked(fetchDraftCandidate).mockResolvedValue({ kind: 'ok', candidate });
    vi.mocked(fetchStoryChapter).mockResolvedValue({ kind: 'ok', chapter });
    vi.mocked(saveDraftCandidate).mockResolvedValue({
      kind: 'ok',
      receipt: {
        id: 'candidate_1', status: 'staged', content_hash: 'mixed_hash', base_revision_id: 'rev_1',
        updated_at: 't3', has_working_copy: true, freshness: { state: 'fresh', reason: '' },
      },
    });
    vi.mocked(applyDraftCandidate).mockResolvedValue({
      kind: 'ok',
      receipt: {
        draft: { id: 'candidate_1', status: 'applied', applied_revision_id: 'rev_2', content_hash: 'mixed_hash' },
        chapter: { id: 'chapter_1', current_revision_id: 'rev_2', content_hash: 'written_hash', updated_at: 't4' },
      },
    });
  });

  afterEach(async () => {
    vi.clearAllMocks();
    useDocumentsStore.getState().reset();
    useCandidateReviewDrafts.getState().reset();
    await recoveryStore.remove('alpha', candidateRecoveryDocumentId('chapter_1', 'candidate_1'));
  });

  it('combines paragraph choices and manual edits, then saves and applies the exact preview receipt', async () => {
    renderReview();

    const editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    expect(editor.value).toBe(original);
    fireEvent.click(screen.getByRole('checkbox', { name: /接受修稿/ }));
    expect(editor.value).toBe(generated);

    const manual = '开头。\n\n作者手工改过的段落。\n\n结尾。';
    fireEvent.change(editor, { target: { value: manual } });
    fireEvent.click(screen.getByRole('button', { name: '保存混合稿' }));

    await waitFor(() => expect(saveDraftCandidate).toHaveBeenCalledWith('alpha', 'candidate_1', {
      content: manual,
      expected_content_hash: 'generated_hash',
      expected_revision_id: 'rev_1',
    }));
    expect(await screen.findByText(/修改草稿已保存/)).toBeTruthy();

    fireEvent.change(editor, { target: { value: `${manual}\n尚未保存的新句子。` } });
    expect(screen.queryByText(/修改草稿已保存/)).toBeNull();
    expect((screen.getByRole('button', { name: '确认并写入正文' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '撤销上一步' }));
    expect(await screen.findByText(/修改草稿已保存/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '确认并写入正文' }));
    await waitFor(() => expect(applyDraftCandidate).toHaveBeenCalledWith('alpha', 'candidate_1', {
      expected_revision_id: 'rev_1',
      expected_candidate_hash: 'mixed_hash',
    }));
    expect(await screen.findByText('修订已写入章节。')).toBeTruthy();
  });

  it('labels the old and proposed passage sides inside each expandable paragraph diff', async () => {
    renderReview();

    const diffDetails = await screen.findByText('查看原稿与修稿');
    fireEvent.click(diffDetails);
    expect(screen.getByText('原稿段落')).toBeTruthy();
    expect(screen.getByText('修稿段落')).toBeTruthy();
    expect(screen.getByText('原来的段落。')).toBeTruthy();
    expect(screen.getByText('模型建议的段落。')).toBeTruthy();
  });

  it('restores a saved mixed candidate on remount and lets the author undo a new choice', async () => {
    const view = renderReview();

    let editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    expect(editor.value).toBe(original);
    fireEvent.click(screen.getByRole('checkbox', { name: /接受修稿/ }));
    expect(editor.value).toBe(generated);
    fireEvent.click(screen.getByRole('button', { name: '撤销上一步' }));
    expect(editor.value).toBe(original);
    fireEvent.click(screen.getByRole('checkbox', { name: /接受修稿/ }));
    expect(editor.value).toBe(generated);
    vi.mocked(saveDraftCandidate).mockResolvedValue({
      kind: 'ok',
      receipt: {
        id: 'candidate_1', status: 'staged', content_hash: 'generated_hash', base_revision_id: 'rev_1',
        updated_at: 't3', has_working_copy: true, freshness: { state: 'fresh', reason: '' },
      },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存混合稿' }));
    await waitFor(() => expect(saveDraftCandidate).toHaveBeenCalled());
    view.unmount();

    vi.mocked(fetchDraftCandidate).mockResolvedValue({
      kind: 'ok', candidate: { ...candidate, has_working_copy: true },
    });
    renderReview();
    editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    expect(editor.value).toBe(generated);
    const choice = screen.getByRole('checkbox', { name: /接受修稿/ }) as HTMLInputElement;
    expect(choice.checked).toBe(true);
    expect(await screen.findByText(/修改草稿已保存/)).toBeTruthy();

    fireEvent.click(choice);
    expect((screen.getByRole('button', { name: '确认并写入正文' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByText(/修改草稿已保存/)).toBeNull();
    fireEvent.click(choice);
    expect(choice.checked).toBe(true);
    expect(screen.getByText(/修改草稿已保存/)).toBeTruthy();
    expect((screen.getByRole('button', { name: '确认并写入正文' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('keeps the source text as the default when an empty candidate has no original-output hash', async () => {
    vi.mocked(fetchDraftCandidate).mockResolvedValue({
      kind: 'ok',
      candidate: {
        ...candidate,
        content: '',
        content_hash: 'empty_hash',
        original_content_hash: undefined,
      },
    });
    renderReview();

    const editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    expect(editor.value).toBe(original);
    const selection = screen.getByRole('checkbox', { name: /接受修稿/ }) as HTMLInputElement;
    expect(selection.checked).toBe(false);
  });

  it('blocks compare and write controls when the chapter advanced after the candidate was staged', async () => {
    vi.mocked(fetchStoryChapter).mockResolvedValue({
      kind: 'ok', chapter: { ...chapter, current_revision_id: 'rev_2', content: '作者更新后的正文。' },
    });
    renderReview();

    expect((await screen.findByRole('alert')).textContent).toMatch(/章节版本已变化/);
    expect((screen.getByRole('button', { name: '保存混合稿' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '确认并写入正文' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps an unsaved manual merge across 刷新候选和章节 for the same candidate hash', async () => {
    renderReview();

    const editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    const manual = '开头。\n\n作者正在手工合并的段落。\n\n结尾。';
    fireEvent.change(editor, { target: { value: manual } });

    fireEvent.click(screen.getByRole('button', { name: '刷新候选和章节' }));
    await waitFor(() => expect(vi.mocked(fetchDraftCandidate).mock.calls.length).toBe(2));

    const refreshed = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    expect(refreshed.value).toBe(manual);
  });

  it('keeps an unsaved manual merge and its undo stack when the review is closed and reopened', async () => {
    const view = renderReview();

    const editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    fireEvent.click(screen.getByRole('checkbox', { name: /接受修稿/ }));
    expect(editor.value).toBe(generated);
    const manual = '开头。\n\n作者手工合并后的段落。\n\n结尾。';
    fireEvent.change(editor, { target: { value: manual } });

    view.unmount();
    renderReview();

    const reopened = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    expect(reopened.value).toBe(manual);
    fireEvent.click(screen.getByRole('button', { name: '撤销上一步' }));
    expect((screen.getByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement).value).toBe(generated);
  });

  it('compares instead of silently replacing a dirty local merge when the server candidate changed', async () => {
    renderReview();

    const editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    const manual = '开头。\n\n本地还没保存的合并稿。\n\n结尾。';
    fireEvent.change(editor, { target: { value: manual } });
    vi.mocked(fetchDraftCandidate).mockResolvedValue({
      kind: 'ok',
      candidate: { ...candidate, content: '服务端另一个候选。', content_hash: 'remote_hash' },
    });

    fireEvent.click(screen.getByRole('button', { name: '刷新候选和章节' }));

    expect(await screen.findByText(/服务端候选已变化/)).toBeTruthy();
    expect((screen.getByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement).value).toBe(manual);
    expect((screen.getByRole('button', { name: '确认并写入正文' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('refuses to write the chapter while the target document has unsaved or unproven local changes', async () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'doc_1', path: '01.md', content: original, fingerprint: 'body_hash',
    });
    useDocumentsStore.getState().updateDraft('doc_1', `${original}\n尚未保存的本地句子。`);
    vi.mocked(fetchDraftCandidate).mockResolvedValue({ kind: 'ok', candidate: { ...candidate, has_working_copy: true } });

    renderReview();
    await screen.findByRole('textbox', { name: '混合修订正文' });
    fireEvent.click(screen.getByRole('button', { name: '确认并写入正文' }));

    expect(await screen.findByText(/正文有未保存的修改/)).toBeTruthy();
    expect(applyDraftCandidate).not.toHaveBeenCalled();
  });

  it('restores an unsaved candidate working copy from local recovery after a reload', async () => {
    await recoveryStore.save({
      kind: 'candidate',
      projectId: 'alpha',
      documentId: candidateRecoveryDocumentId('chapter_1', 'candidate_1'),
      path: '',
      draft: '上次没保存的合并稿。',
      baseFingerprint: 'generated_hash',
      savedAt: new Date().toISOString(),
      chapterId: 'chapter_1',
      candidateId: 'candidate_1',
    });

    renderReview();

    const editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    expect(await screen.findByText(/已恢复你上次未保存的候选工作副本/)).toBeTruthy();
    expect(editor.value).toBe('上次没保存的合并稿。');
  });

  it('mirrors an unsaved candidate working copy into local recovery', async () => {
    renderReview();
    const editor = await screen.findByRole('textbox', { name: '混合修订正文' }) as HTMLTextAreaElement;
    fireEvent.change(editor, { target: { value: '要持久化的本地稿。' } });

    await waitFor(async () => {
      const row = await recoveryStore.load('alpha', candidateRecoveryDocumentId('chapter_1', 'candidate_1'));
      expect(row?.draft).toBe('要持久化的本地稿。');
      expect(row?.kind).toBe('candidate');
    }, { timeout: 3000 });
  });

  it('supports Accept All, Clear All, Discard Candidate confirmation, 2-tab layout, and removes dev jargon (W2D-T3)', async () => {
    vi.mocked(rejectDraftCandidate).mockResolvedValue({
      kind: 'ok',
      candidate: { ...candidate, status: 'rejected' },
    });
    renderReview();

    // Default tab is 逐段审阅
    expect(await screen.findByRole('tab', { name: '逐段审阅' })).toBeTruthy();
    const previewTab = screen.getByRole('tab', { name: /合并后全文预览/ });
    expect(previewTab).toBeTruthy();

    // Developer jargon must not leak to authors
    expect(screen.queryByText(/rev_1/)).toBeNull();
    expect(screen.queryByText(/512 KiB/)).toBeNull();
    expect(screen.queryByText(/hash/i)).toBeNull();

    // Accept All / Clear All
    fireEvent.click(screen.getByRole('button', { name: '全部接受' }));
    const checkbox = screen.getByRole('checkbox', { name: /接受修稿/ }) as HTMLInputElement;
    expect(checkbox.checked).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '全部取消' }));
    expect(checkbox.checked).toBe(false);

    // Discard candidate requires inline confirmation
    fireEvent.click(screen.getByRole('button', { name: '放弃此候选' }));
    expect(rejectDraftCandidate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '确认放弃' }));
    await waitFor(() => expect(rejectDraftCandidate).toHaveBeenCalledWith('alpha', 'candidate_1'));
    expect(await screen.findByText('候选已放弃，未改动章节正文。')).toBeTruthy();
  });
});
