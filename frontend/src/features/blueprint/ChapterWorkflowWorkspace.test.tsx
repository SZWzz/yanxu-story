import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

vi.mock('./ChapterWorkflowDigestBar', () => ({
  ChapterWorkflowDigestBar: ({ projectId, refreshToken }: { projectId: string; refreshToken?: number }) => (
    <div data-testid="mock-digest-bar">{`digest:${projectId}:${refreshToken ?? 0}`}</div>
  ),
}));
vi.mock('./WorkflowSourceSelection', () => ({
  WorkflowSourceSelection: ({ chapterId, blueprintPreview }: { chapterId: string; blueprintPreview?: string }) => (
    <div data-testid="mock-source-selection">{`sources:${chapterId}`}{blueprintPreview}</div>
  ),
}));
vi.mock('./ChapterWorkflowPanel', () => ({
  ChapterWorkflowPanel: ({ chapterId }: { chapterId: string }) => (
    <div data-testid="mock-workflow-panel">{`workflow:${chapterId}`}</div>
  ),
}));
vi.mock('./ChapterSettlementPanel', () => ({
  ChapterSettlementPanel: ({ chapterId }: { chapterId: string }) => (
    <div data-testid="mock-settlement-panel">{`settlement:${chapterId}`}</div>
  ),
}));
vi.mock('./ChapterSeamReviewPanel', () => ({
  ChapterSeamReviewPanel: ({ chapterId }: { chapterId: string }) => (
    <div data-testid="mock-seam-panel">{`seam:${chapterId}`}</div>
  ),
}));
vi.mock('./ChapterBlindReaderPanel', () => ({
  ChapterBlindReaderPanel: ({ chapterId }: { chapterId: string }) => (
    <div data-testid="mock-blind-reader-panel">{`blind:${chapterId}`}</div>
  ),
}));
vi.mock('../agent/ChapterReviewReport', () => ({
  ChapterReviewBody: ({ chapterId }: { chapterId: string }) => (
    <div data-testid="mock-review-body">{`review:${chapterId}`}</div>
  ),
}));

import { ChapterWorkflowWorkspace } from './ChapterWorkflowWorkspace';
import type { BlueprintChapterSummary, BlueprintCurrent } from './types';

function mockCurrent(): BlueprintCurrent {
  return {
    project_id: 'alpha',
    scope: { kind: 'chapter', chapter_id: 'ch_1' },
    content: {
      kind: 'chapter',
      title: '第一章',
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
    adopted_revision_id: 'rev_1',
    content_hash: 'hash_1',
    alignment: 'adopted',
    chapter_revision_id: 'chap_rev_1',
    chapter_updated_at: null,
    target_ref: {
      scope_key: 'chapter:ch_1',
      current_content_hash: 'hash_1',
      adopted_revision_id: 'rev_1',
      book_revision_id: null,
      book_hash: null,
    },
    draft_source: null,
    diagnostics: [],
  };
}

function mockChapter(): BlueprintChapterSummary {
  return {
    chapter_id: 'ch_1',
    title: '第一章 雾港',
    note_path: '章节/1.md',
    status: 'draft',
    current_revision_id: 'rev_1',
    updated_at: '',
    scope_key: 'chapter:ch_1',
    alignment: 'adopted',
    adopted_revision_id: 'rev_1',
    content_hash: 'hash_1',
    diagnostics: [],
  };
}

function renderWorkflow(overrides: Partial<Parameters<typeof ChapterWorkflowWorkspace>[0]> = {}) {
  return render(
    <ChapterWorkflowWorkspace
      projectId="alpha"
      chapterId="ch_1"
      chapters={[mockChapter()]}
      current={mockCurrent()}
      composerDraft=""
      authorSourceKey={null}
      workflowSyncVersion={1}
      onSelectSource={vi.fn()}
      onPrefill={vi.fn()}
      onSettlementChanged={vi.fn()}
      onAuditChanged={vi.fn()}
      onOpenLocator={vi.fn()}
      onSelectChapter={vi.fn()}
      onOpenOutline={vi.fn()}
      {...overrides}
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('ChapterWorkflowWorkspace', () => {
  it('identifies the adopted chapter by the author’s direction and hides the digest until needed', () => {
    const current = mockCurrent();
    if (current.content.kind === 'chapter') current.content.direction = '女儿把包放下来。';
    renderWorkflow({ current });
    expect(screen.getByTestId('mock-source-selection').textContent).toContain('女儿把包放下来。');
    expect(screen.getByTestId('mock-digest-bar').closest('details')?.open).toBe(false);
  });
  it('defaults to the drafting stage while keeping the digest bar visible', () => {
    renderWorkflow();

    expect(screen.getByTestId('workflow-orientation-note').textContent).toContain('在对话中请助手读稿');
    expect(screen.getByTestId('mock-digest-bar').textContent).toBe('digest:alpha:1');
    expect(screen.getByRole('tab', { name: '起草与来源' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByTestId('mock-source-selection')).toBeTruthy();
    expect(screen.getByTestId('mock-workflow-panel')).toBeTruthy();
    expect(screen.queryByTestId('mock-settlement-panel')).toBeNull();
    expect(screen.queryByTestId('mock-blind-reader-panel')).toBeNull();
  });

  it('switches cleanly between continuity, review, and all stages', () => {
    renderWorkflow();

    fireEvent.click(screen.getByRole('tab', { name: '回顾与衔接' }));
    expect(screen.getByTestId('mock-settlement-panel')).toBeTruthy();
    expect(screen.getByTestId('mock-seam-panel')).toBeTruthy();
    expect(screen.queryByTestId('mock-source-selection')).toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: '盲读与审稿' }));
    expect(screen.getByTestId('mock-blind-reader-panel')).toBeTruthy();
    expect(screen.getByTestId('mock-review-body')).toBeTruthy();
    expect(screen.queryByTestId('mock-settlement-panel')).toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: '全部面板' }));
    expect(screen.getByRole('heading', { name: '1 · 起草与来源' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: '2 · 回顾与衔接' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: '3 · 盲读与审稿' })).toBeTruthy();
    expect(screen.getByTestId('mock-source-selection')).toBeTruthy();
    expect(screen.getByTestId('mock-settlement-panel')).toBeTruthy();
    expect(screen.getByTestId('mock-blind-reader-panel')).toBeTruthy();
  });

  it('offers actionable quick-jump buttons when viewing book scope without a selected chapter', () => {
    const onSelectChapter = vi.fn();
    const onOpenOutline = vi.fn();
    renderWorkflow({ chapterId: null, onSelectChapter, onOpenOutline });

    expect(screen.getByTestId('mock-digest-bar')).toBeTruthy();
    expect(screen.getByTestId('workflow-book-scope-empty')).toBeTruthy();
    expect(screen.queryByRole('tablist', { name: '起草与审稿步骤' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '选择「第一章 雾港」' }));
    expect(onSelectChapter).toHaveBeenCalledWith('chapter:ch_1');

    fireEvent.click(screen.getByRole('button', { name: '在全书大纲中选章' }));
    expect(onOpenOutline).toHaveBeenCalledTimes(1);
  });
});
