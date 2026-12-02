import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ReferenceProgressControls } from './ReferenceProgressControls';

const positions = [
  {
    id: 'pos-1',
    project_id: 'project-1',
    label: '灯塔初见',
    chapter_id: 'chapter-1',
    ordinal: 1,
    calendar_label: '',
    revision_id: 'revision-1',
    metadata: {},
    created_at: '',
    updated_at: '',
  },
];

describe('ReferenceProgressControls HeroUI selection semantics', () => {
  afterEach(cleanup);

  it('keeps unlimited and same-as-story options while forwarding explicit positions', async () => {
    const onStoryPositionChange = vi.fn();
    const onReaderPositionChange = vi.fn();

    const view = render(renderControls('', '', onStoryPositionChange, onReaderPositionChange));

    const storySelect = screen.getByTestId('reference-progress-story');
    fireEvent.click(storySelect);
    const storyList = await screen.findByRole('listbox');
    expect(within(storyList).getByRole('option', { name: '不限定故事进度' })).not.toBeNull();
    fireEvent.click(within(storyList).getByRole('option', { name: '1 · 灯塔初见' }));
    expect(onStoryPositionChange).toHaveBeenCalledWith('pos-1');

    view.rerender(renderControls('pos-1', '', onStoryPositionChange, onReaderPositionChange));
    fireEvent.click(screen.getByTestId('reference-progress-story'));
    const storyResetList = await screen.findByRole('listbox');
    fireEvent.click(within(storyResetList).getByRole('option', { name: '不限定故事进度' }));
    expect(onStoryPositionChange).toHaveBeenLastCalledWith('');

    const readerSelect = screen.getByTestId('reference-progress-reader');
    fireEvent.click(readerSelect);
    const readerList = await screen.findByRole('listbox');
    expect(within(readerList).getByRole('option', { name: '与故事进度相同' })).not.toBeNull();
    fireEvent.click(within(readerList).getByRole('option', { name: '1 · 灯塔初见' }));
    expect(onReaderPositionChange).toHaveBeenCalledWith('pos-1');
  });
});

function renderControls(
  storyPositionId: string,
  readerPositionId: string,
  onStoryPositionChange: (value: string) => void,
  onReaderPositionChange: (value: string) => void,
) {
  return (
    <ReferenceProgressControls
      storyPositionId={storyPositionId}
      readerPositionId={readerPositionId}
      storyPositions={positions}
      disabled={false}
      onStoryPositionChange={onStoryPositionChange}
      onReaderPositionChange={onReaderPositionChange}
    />
  );
}
