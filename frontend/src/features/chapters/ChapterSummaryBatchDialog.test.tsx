import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

import { proposeChapterSummariesBatch, saveChapterSummary } from '../../services/chapterSummary';
import { ChapterSummaryBatchDialog } from './ChapterSummaryBatchDialog';

vi.mock('../../services/chapterSummary', () => ({
  proposeChapterSummariesBatch: vi.fn(),
  saveChapterSummary: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

it('proposes staged batch drafts, skips existing chapters, and saves only on explicit author confirmation', async () => {
  vi.mocked(proposeChapterSummariesBatch).mockResolvedValue({
    kind: 'ok',
    value: {
      items: [
        {
          chapterId: 'ch-1',
          title: '第一章',
          revisionId: 'r1',
          status: 'skipped',
          reason: 'already_has_summary',
        },
        {
          chapterId: 'ch-2',
          title: '第二章',
          revisionId: 'r2',
          contract: { goals: [{ text: '推进线索' }] },
          status: 'proposed',
          summaryDraft: '沈墨交付火漆信。',
          model: 'stub-model',
        },
      ],
      totalProposed: 1,
      totalSkipped: 1,
      totalFailed: 0,
      limit: 6,
      staged: true,
    },
  });
  vi.mocked(saveChapterSummary).mockResolvedValue({
    kind: 'ok',
    value: { contract: { goals: [{ text: '推进线索' }], summary: '沈墨交付火漆信。' }, revisionId: 'r3' },
  });

  const onSaved = vi.fn();
  render(<ChapterSummaryBatchDialog projectId="p1" open onClose={() => {}} onChapterSaved={onSaved} />);
  fireEvent.click(screen.getByRole('button', { name: '开始起草草案' }));

  expect(await screen.findByText('已跳过：已有摘要')).toBeTruthy();
  expect(await screen.findByDisplayValue('沈墨交付火漆信。')).toBeTruthy();
  expect(saveChapterSummary).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button', { name: '采用此章摘要' }));
  await waitFor(() => {
    expect(saveChapterSummary).toHaveBeenCalledWith(
      'p1',
      'ch-2',
      { goals: [{ text: '推进线索' }] },
      '沈墨交付火漆信。',
      'r2',
    );
  });
  expect(onSaved).toHaveBeenCalledWith('ch-2', '沈墨交付火漆信。');
});

it('enforces 500-char limit, shows truncation notice, supports onlyMissing toggle, save-all, and Escape/reopen reset', async () => {
  vi.mocked(proposeChapterSummariesBatch).mockResolvedValue({
    kind: 'ok',
    value: {
      items: [
        {
          chapterId: 'ch-1',
          title: '第一章',
          revisionId: 'r1',
          contract: {},
          status: 'proposed',
          summaryDraft: '超'.repeat(505),
          bodyTruncated: true,
          model: 'stub-model',
        },
        {
          chapterId: 'ch-2',
          title: '第二章',
          revisionId: 'r2',
          contract: {},
          status: 'proposed',
          summaryDraft: '有效的第二章摘要。',
          bodyTruncated: false,
          model: 'stub-model',
        },
      ],
      totalProposed: 2,
      totalSkipped: 0,
      totalFailed: 0,
      limit: 6,
      staged: true,
    },
  });
  vi.mocked(saveChapterSummary).mockResolvedValue({
    kind: 'ok',
    value: { contract: { summary: '有效的第二章摘要。' }, revisionId: 'r3' },
  });

  const onClose = vi.fn();
  const onSaved = vi.fn();
  const { rerender } = render(<ChapterSummaryBatchDialog projectId="p1" open onClose={onClose} onChapterSaved={onSaved} />);

  // Toggle include existing summaries
  const includeExisting = screen.getByLabelText('包含已有摘要的章节');
  fireEvent.click(includeExisting);
  fireEvent.click(screen.getByRole('button', { name: '开始起草草案' }));

  await waitFor(() =>
    expect(proposeChapterSummariesBatch).toHaveBeenCalledWith(
      'p1',
      expect.objectContaining({ onlyMissing: false, limit: 6 }),
      expect.any(AbortSignal),
    ),
  );

  // Truncation notice & 500-char counter / block on chapter 1
  expect(await screen.findByText(/正文超 1\.2 万字/)).toBeTruthy();
  expect(screen.getByText('505 / 500')).toBeTruthy();

  // Save-all saves only valid chapter 2, skipping invalid chapter 1
  fireEvent.click(screen.getByRole('button', { name: /全部保存/ }));
  await waitFor(() => {
    expect(saveChapterSummary).toHaveBeenCalledTimes(1);
    expect(saveChapterSummary).toHaveBeenCalledWith('p1', 'ch-2', {}, '有效的第二章摘要。', 'r2');
  });
  expect(onSaved).toHaveBeenCalledWith('ch-2', '有效的第二章摘要。');

  // Escape closes
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
  expect(onClose).toHaveBeenCalledTimes(1);

  // Close & reopen resets state
  rerender(<ChapterSummaryBatchDialog projectId="p1" open={false} onClose={onClose} onChapterSaved={onSaved} />);
  rerender(<ChapterSummaryBatchDialog projectId="p1" open onClose={onClose} onChapterSaved={onSaved} />);
  expect(screen.queryByText(/正文超 1\.2 万字/)).toBeNull();
});
