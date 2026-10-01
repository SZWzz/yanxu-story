import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import {
  applyDraftCandidate,
  fetchDraftCandidate,
  fetchStoryChapter,
  saveDraftCandidate,
} from '../../services/story';
import { DraftCandidateReview } from './DraftCandidateReview';

vi.mock('../../services/story', () => ({
  applyDraftCandidate: vi.fn(),
  fetchDraftCandidate: vi.fn(),
  fetchStoryChapter: vi.fn(),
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

  afterEach(() => {
    vi.clearAllMocks();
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
    expect(await screen.findByText(/预览版本 mixed_hash/)).toBeTruthy();

    fireEvent.change(editor, { target: { value: `${manual}\n尚未保存的新句子。` } });
    expect(screen.queryByText(/预览版本 mixed_hash/)).toBeNull();
    expect((screen.getByRole('button', { name: '确认并写入正文' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '撤销上一步' }));
    expect(await screen.findByText(/预览版本 mixed_hash/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '确认并写入正文' }));
    await waitFor(() => expect(applyDraftCandidate).toHaveBeenCalledWith('alpha', 'candidate_1', {
      expected_revision_id: 'rev_1',
      expected_candidate_hash: 'mixed_hash',
    }));
    expect(await screen.findByText('修订已写入章节。')).toBeTruthy();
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
    expect((await screen.findByText(/预览版本 generated_hash/)).textContent).toContain('目标章节版本 rev_1');

    fireEvent.click(choice);
    expect((screen.getByRole('button', { name: '确认并写入正文' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole('region', { name: '改动预览' })).toBeNull();
    fireEvent.click(choice);
    expect(choice.checked).toBe(true);
    expect(screen.getByRole('region', { name: '改动预览' })).toBeTruthy();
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
});
