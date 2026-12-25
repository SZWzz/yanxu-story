import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ChapterActivityHeatmap } from './ChapterActivityHeatmap';
import { fetchChapterActivity } from '../../services/story';

vi.mock('../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchChapterActivity: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchChapterActivity).mockResolvedValue({
    kind: 'ok',
    activity: { days: [], total: { revision_count: 12, chapter_count: 3 } },
  } as never);
});

describe('ChapterActivityHeatmap', () => {
  it('默认展开热力图，不提供收起按钮', async () => {
    render(<ChapterActivityHeatmap projectId="alpha" />);
    expect(await screen.findByRole('img', { name: /每日章节正文改动热力图/ })).toBeTruthy();
    expect(screen.getByRole('group', { name: '章节活动统计方式' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /热力图/ })).toBeNull();
  });

  it('keeps the heatmap expanded but lightens empty cells and does not force a tall card', async () => {
    render(<ChapterActivityHeatmap projectId="alpha" />);
    const img = await screen.findByRole('img', { name: /每日章节正文改动热力图/ });
    expect(img.querySelector('[class*="bg-hover/60"]')).toBeTruthy();
    expect(img.querySelector('[class*="dark:bg-line/70"]')).toBeTruthy();
    expect(screen.getByRole('region', { name: '章节活动' }).className).not.toContain('min-h-[230px]');
  });
});
