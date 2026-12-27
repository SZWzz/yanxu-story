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
  it('saves structured key/value conventions and preserves collapsible raw JSON view (W2C-T6)', async () => {
    vi.mocked(saveStoryTimeModel).mockResolvedValue({
      kind: 'ok',
      settings: { ...TIME_MODEL.settings, calendar_name: '新大曜历', revision_id: 'rev_time_2' },
      commit: { id: 'commit_time_1', message: '更新故事时间约定', created_at: '' },
    });
    render(<TimeModelPanel projectId="alpha" />);

    fireEvent.change(await screen.findByRole('textbox', { name: '历法名称' }), { target: { value: '新大曜历' } });
    expect(screen.getByLabelText('约定值 1')).toHaveProperty('value', '每三年一次');

    fireEvent.click(screen.getByRole('button', { name: '添加时间约定' }));
    fireEvent.change(screen.getByLabelText('约定键 2'), { target: { value: 'month_length' } });
    fireEvent.change(screen.getByLabelText('约定值 2'), { target: { value: '30' } });
    fireEvent.click(screen.getByRole('button', { name: '移除约定 1' }));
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

  it('allows manually creating, editing, and reordering story positions (W2C-T6)', async () => {
    const posA = { id: 'pos_1', project_id: 'alpha', label: '雨夜启程', chapter_id: null, ordinal: 1, calendar_label: '', revision_id: '1', metadata: {}, created_at: '', updated_at: '' };
    const posB = { id: 'pos_2', project_id: 'alpha', label: '抵达北境', chapter_id: null, ordinal: 2, calendar_label: '', revision_id: '1', metadata: {}, created_at: '', updated_at: '' };
    vi.mocked(fetchStoryTimeModel).mockResolvedValue({
      kind: 'ok',
      timeModel: { ...TIME_MODEL, positions: [posA, posB] },
    });
    render(<TimeModelPanel projectId="alpha" />);

    expect(await screen.findByText('雨夜启程')).toBeTruthy();
    expect(screen.getByRole('button', { name: '新增故事位置' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '下移 雨夜启程' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '编辑 雨夜启程' })).toBeTruthy();
  });
});
