import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ChapterSeamReviewPanel } from './ChapterSeamReviewPanel';
import * as services from './services';
import type { ChapterSeamReviewResult } from './types';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    fetchLatestSeamReview: vi.fn(),
    runChapterSeamReview: vi.fn(),
    waiveSeamFinding: vi.fn(),
  };
});

function makeReview(overrides: Partial<ChapterSeamReviewResult> = {}): ChapterSeamReviewResult {
  return {
    audit_id: 'audit-1',
    chapter_id: 'ch-2',
    chapter_revision_id: 'rev-2',
    prev_chapter_id: 'ch-1',
    prev_chapter_title: '第一章 雨夜渡口',
    prev_chapter_revision_id: 'rev-1',
    curr_chapter_revision_id: 'rev-2',
    transition_mode: 'direct',
    summary: '存在一处时间跳变需要作者核对。',
    model: 'stub',
    provider: 'openai',
    findings: [
      {
        id: 'finding-1',
        audit_id: 'audit-1',
        rule_id: 'seam.time_jump',
        severity: 'warning',
        message: '从三更暴雨直接跳至正午艳阳。',
        status: 'active',
        source: {
          kind: 'seam_review',
          prev_quote: '三更暴雨，林夜握紧账册。',
          curr_quote: '正午艳阳照进茶馆。',
          suggestion: '补充时间过渡或标记为有意跳跃。',
        },
        waived: false,
        waivers: [],
      },
    ],
    suppressed_findings: [
      {
        rule_id: 'seam.emotion_reset',
        severity: 'info',
        message: '情绪跨度较大。',
        waiver_id: 'w-old',
        waiver_reason: '有意留白',
      },
    ],
    created_at: '2026-12-29T12:00:00+00:00',
    ...overrides,
  };
}

describe('ChapterSeamReviewPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('剧情图只显示指定的两章，点击检查时固定上章', async () => {
    vi.mocked(services.fetchLatestSeamReview).mockResolvedValue({
      kind: 'ok', value: { seam_review: makeReview({ prev_chapter_id: 'old' }) },
    });
    vi.mocked(services.runChapterSeamReview).mockResolvedValue({ kind: 'ok', seamReview: makeReview() });
    render(<ChapterSeamReviewPanel projectId="proj-1" chapterId="ch-2" prevChapterId="ch-1" />);
    await screen.findByText('暂无检查报告');
    expect(services.fetchLatestSeamReview).toHaveBeenCalledWith('proj-1', 'ch-2', expect.any(AbortSignal), 'ch-1');
    expect(screen.queryByText('时间衔接不清')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '检查章节衔接' }));
    await screen.findByText('时间衔接不清');
    expect(services.runChapterSeamReview).toHaveBeenCalledWith('proj-1', 'ch-2', { prevChapterId: 'ch-1' });
    fireEvent.click(screen.getByRole('button', { name: '刷新' }));
    await screen.findByText('暂无检查报告');
    expect(screen.queryByText(/衔接检查完成/)).toBeNull();
  });

  it.each(['chapter_revision_changed', 'seam_source_changed'])('过期或无法核验的检查不能显示通过或继续忽略旧提醒（%s）', async (reason) => {
    vi.mocked(services.fetchLatestSeamReview)
      .mockResolvedValueOnce({ kind: 'ok', value: { seam_review: makeReview({
        freshness: { state: 'stale', reason }, findings: [],
      }) } })
      .mockResolvedValueOnce({ kind: 'ok', value: { seam_review: makeReview({
        freshness: { state: 'stale', reason: 'input_fingerprint_changed' },
      }) } });
    render(<ChapterSeamReviewPanel projectId="proj-1" chapterId="ch-2" />);
    await screen.findByText(/正文已变更，需重新检查/);
    expect(screen.queryByText('没有发现明显的衔接问题。')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '刷新' }));
    await screen.findByText(/检查依据已变更，需重新检查/);
    expect(screen.queryByRole('button', { name: '标记为有意跳跃' })).toBeNull();
  });

  it('renders latest seam review with dual-side quotes, Chinese labels, and suppressed count', async () => {
    vi.mocked(services.fetchLatestSeamReview).mockResolvedValue({
      kind: 'ok',
      value: { seam_review: makeReview() },
    });

    render(<ChapterSeamReviewPanel projectId="proj-1" chapterId="ch-2" />);

    await waitFor(() => {
      expect(screen.getByText('时间衔接不清')).toBeTruthy();
    });
    expect(screen.getByText('对比：第一章 雨夜渡口')).toBeTruthy();
    expect(screen.getByText('警告')).toBeTruthy();
    expect(screen.getByText('三更暴雨，林夜握紧账册。')).toBeTruthy();
    expect(screen.getByText('正午艳阳照进茶馆。')).toBeTruthy();
    expect(screen.getByTestId('seam-suppressed-count').textContent).toContain('1');
    expect(document.body.textContent).not.toContain('seam.time_jump');
    expect(document.body.textContent).not.toContain('seam.emotion_reset');
  });

  it('runs seam review and surfaces explicit error on provider failure', async () => {
    vi.mocked(services.fetchLatestSeamReview).mockResolvedValue({
      kind: 'ok',
      value: { seam_review: null },
    });
    vi.mocked(services.runChapterSeamReview).mockResolvedValue({
      kind: 'failed',
      code: 'provider_unavailable',
      message: '未配置可用模型服务。',
    });

    render(<ChapterSeamReviewPanel projectId="proj-1" chapterId="ch-2" />);
    await waitFor(() => {
      expect(screen.getByText('暂无检查报告')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: '检查章节衔接' }));
    await waitFor(() => {
      expect(screen.getByTestId('seam-review-error').textContent).toContain('模型服务暂不可用');
    });
  });

  it('waives an active finding as intentional jump and updates status', async () => {
    vi.mocked(services.fetchLatestSeamReview).mockResolvedValue({
      kind: 'ok',
      value: { seam_review: makeReview({ suppressed_findings: [] }) },
    });
    vi.mocked(services.waiveSeamFinding).mockResolvedValue({
      kind: 'ok',
      waiver: {
        id: 'waiver-1',
        finding_id: 'finding-1',
        reason: '悬念留白处理',
        scope: 'chapter',
      },
    });

    render(<ChapterSeamReviewPanel projectId="proj-1" chapterId="ch-2" />);
    await waitFor(() => {
      expect(screen.getByText('时间衔接不清')).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText('忽略原因'), { target: { value: '悬念留白处理' } });
    fireEvent.click(screen.getByRole('button', { name: '标记为有意跳跃' }));

    await waitFor(() => {
      expect(services.waiveSeamFinding).toHaveBeenCalledWith('proj-1', 'finding-1', '悬念留白处理');
    });
    expect(screen.getByText('已忽略（有意跳跃）')).toBeTruthy();
    expect(screen.getByText('忽略原因：悬念留白处理')).toBeTruthy();
  });

  it('shows clean empty-findings message when seam review passes', async () => {
    vi.mocked(services.fetchLatestSeamReview).mockResolvedValue({
      kind: 'ok',
      value: { seam_review: makeReview({ findings: [], suppressed_findings: [] }) },
    });

    render(<ChapterSeamReviewPanel projectId="proj-1" chapterId="ch-2" />);
    await waitFor(() => {
      expect(screen.getByText('没有发现明显的衔接问题。')).toBeTruthy();
    });
  });
});
