import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchStoryTimeModel, saveStoryTimeModel, type StoryTimeModel } from '../../services/story';
import { TimeModelPanel } from './TimeModelPanel';

vi.mock('../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  fetchStoryTimeModel: vi.fn(),
  saveStoryTimeModel: vi.fn(),
}));

const TIME_MODEL: StoryTimeModel = {
  settings: {
    project_id: 'alpha', calendar_name: '大曜历', era_name: '天启后', smallest_unit: '时辰',
    conventions: { leap_month: '每三年一次' }, revision_id: 'rev_time_1', updated_at: null,
  },
  positions: [],
  position_edges: [],
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchStoryTimeModel).mockResolvedValue({ kind: 'ok', timeModel: TIME_MODEL });
});

describe('TimeModelPanel', () => {
  it('keeps calendar convention drafts as editable JSON text and saves parsed settings with the current revision', async () => {
    vi.mocked(saveStoryTimeModel).mockResolvedValue({
      kind: 'ok',
      settings: { ...TIME_MODEL.settings, calendar_name: '新大曜历', revision_id: 'rev_time_2' },
      commit: { id: 'commit_time_1', message: '更新故事时间约定', created_at: '' },
    });
    render(<TimeModelPanel projectId="alpha" />);

    fireEvent.change(await screen.findByRole('textbox', { name: '历法名称' }), { target: { value: '新大曜历' } });
    const conventions = screen.getByRole('textbox', { name: '其他时间约定（JSON 对象）' }) as HTMLTextAreaElement;
    expect(conventions.classList.contains('textarea')).toBe(true);
    expect(conventions.value).toContain('每三年一次');
    fireEvent.change(conventions, { target: { value: '{"month_length": 30}' } });
    fireEvent.click(screen.getByRole('button', { name: '保存时间约定' }));

    await waitFor(() => expect(saveStoryTimeModel).toHaveBeenCalledWith('alpha', {
      calendar_name: '新大曜历',
      era_name: '天启后',
      smallest_unit: '时辰',
      conventions: { month_length: 30 },
      expected_revision_id: 'rev_time_1',
      commit_message: '更新故事时间约定',
    }));
    expect((await screen.findByRole('status')).textContent).toContain('commit_time_1');
  });
});
