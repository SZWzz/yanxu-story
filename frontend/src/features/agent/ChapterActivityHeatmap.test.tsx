import { fireEvent, render, screen, waitFor } from '@testing-library/react';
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
  it('没有写过正文时也保留首页章节活动和空热力图', async () => {
    vi.mocked(fetchChapterActivity).mockResolvedValueOnce({
      kind: 'ok', activity: { days: [], total: { revision_count: 0, chapter_count: 0 } },
    } as never);
    render(<ChapterActivityHeatmap projectId="alpha" />);
    await waitFor(() => expect(screen.queryByText('正在读取章节活动…')).toBeNull());
    expect(screen.getByRole('region', { name: '章节活动' })).toBeTruthy();
    expect(screen.getByText('已写入正文的改动，含手动修改。')).toBeTruthy();
    expect(screen.getByText('还没有已写入的章节正文改动。')).toBeTruthy();
    expect(screen.getByRole('img', { name: /每日章节正文改动热力图/ })).toBeTruthy();
  });

  it('切换到不可读的作品不展示上一本的统计或虚构的零值，恢复后能重试', async () => {
    const { rerender } = render(<ChapterActivityHeatmap projectId="alpha" />);
    expect(await screen.findByRole('img', { name: /每日章节正文改动热力图/ })).toBeTruthy();
    vi.mocked(fetchChapterActivity).mockResolvedValueOnce({ kind: 'failed', detail: 'offline' });
    rerender(<ChapterActivityHeatmap projectId="beta" />);
    expect((await screen.findByRole('alert')).textContent).toMatch(/暂时读不到/);
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.queryByRole('group', { name: '章节活动统计方式' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByRole('img', { name: /每日章节正文改动热力图/ })).toBeTruthy();
    expect(fetchChapterActivity).toHaveBeenLastCalledWith('beta');
  });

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
