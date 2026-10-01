import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { StoryResultPagination } from './StoryResultPagination';

describe('StoryResultPagination', () => {
  it('keeps a newly fetched partial page aligned for previous-page navigation', async () => {
    const onPageStartChange = vi.fn();
    const onLoadMore = vi.fn().mockResolvedValue(50);
    render(
      <StoryResultPagination
        label="故事阶段"
        start={49}
        count={50}
        pageSize={49}
        hasMore
        onPageStartChange={onPageStartChange}
        onLoadMore={onLoadMore}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '加载更多故事阶段' }));
    await waitFor(() => expect(onPageStartChange).toHaveBeenCalledWith(49));
  });
});
