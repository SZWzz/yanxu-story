import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { fetchAgentContextSuggestions } from '../../services/agent';
import { fetchStoryPositions } from '../../services/story';
import { KnowledgeScopePicker } from './KnowledgeScopePicker';

vi.mock('../../services/agent', () => ({
  fetchAgentContextSuggestions: vi.fn(),
}));

vi.mock('../../services/story', () => ({
  fetchStoryPositions: vi.fn(async () => ({ kind: 'ok', positions: [], hasMore: false })),
}));

const selectableCharacter = {
  sourceId: 'character-1',
  kind: 'character' as const,
  label: '林晚',
  detail: '人物',
  selectable: true,
};

const unavailableCharacter = {
  sourceId: 'character-2',
  kind: 'character' as const,
  label: '周岚',
  detail: '人物',
  selectable: false,
};

describe('KnowledgeScopePicker HeroUI selection semantics', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('keeps author and character scope in one searchable radio group and restores focus after selection', async () => {
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({
      kind: 'ok',
      items: [selectableCharacter, unavailableCharacter],
      hasMore: false,
    });
    const onSelect = vi.fn();

    render(
      <KnowledgeScopePicker
        projectId="project-1"
        mode="character"
        compactLabel="林晚视角"
        fullLabel="林晚视角"
        selectedViewer={selectableCharacter}
        onSelect={onSelect}
      />,
    );

    const trigger = screen.getByTestId('pov-status');
    fireEvent.click(trigger);

    const dialog = await screen.findByRole('dialog', { name: '选择本次知识范围' }, { timeout: 5000 });
    expect(dialog.getAttribute('aria-modal')).not.toBe('true');
    expect(screen.getByRole('searchbox', { name: '搜索人物视角' })).not.toBeNull();
    expect(screen.getByRole('radiogroup', { name: '人物视角' })).not.toBeNull();

    const selectedCharacter = await screen.findByRole('radio', { name: '以林晚为人物视角' });
    expect((selectedCharacter as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole('radio', { name: '以周岚为人物视角' }) as HTMLInputElement).disabled).toBe(true);

    fireEvent.click(screen.getByRole('radio', { name: /作者/ }));
    expect(onSelect).toHaveBeenCalledWith('author');
    await waitFor(() => expect(document.activeElement).toBe(trigger));
    expect(screen.queryByRole('dialog', { name: '选择本次知识范围' })).toBeNull();
  });

  it('点击作者说明也能选中作者范围，只提交一次选择', async () => {
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({ kind: 'ok', items: [selectableCharacter], hasMore: false });
    const onSelect = vi.fn();
    render(<KnowledgeScopePicker projectId="project-1" mode="character" compactLabel="林晚视角" fullLabel="林晚视角" selectedViewer={selectableCharacter} onSelect={onSelect} />);
    fireEvent.click(screen.getByTestId('pov-status'));
    fireEvent.click(await screen.findByText('按作者可用资料回答'));
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect).toHaveBeenCalledWith('author');
    expect(screen.queryByRole('dialog', { name: '选择本次知识范围' })).toBeNull();
  });

  it('提供「跟随任务默认」选项且方向键浏览不会误提交关闭', async () => {
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({ kind: 'ok', items: [selectableCharacter], hasMore: false });
    const onSelect = vi.fn();
    render(<KnowledgeScopePicker projectId="project-1" mode="character" compactLabel="林晚视角" fullLabel="林晚视角" selectedViewer={selectableCharacter} onSelect={onSelect} />);
    fireEvent.click(screen.getByTestId('pov-status'));

    const dialog = await screen.findByRole('dialog', { name: '选择本次知识范围' });
    const inheritRadio = await screen.findByRole('radio', { name: /跟随任务默认/ });
    inheritRadio.focus();
    fireEvent.keyDown(inheritRadio, { key: 'ArrowDown' });

    expect(screen.getByRole('dialog', { name: '选择本次知识范围' })).toBeTruthy();
    expect(onSelect).not.toHaveBeenCalled();

    fireEvent.click(inheritRadio);
    expect(onSelect).toHaveBeenCalledWith('inherit');
    expect(screen.queryByRole('dialog', { name: '选择本次知识范围' })).toBeNull();
    expect(dialog).toBeTruthy();
  });

  it('作者与跟随任务默认模式不渲染故事时间点选择，也不请求时间点列表', async () => {
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({ kind: 'ok', items: [selectableCharacter], hasMore: false });
    const onStoryPositionChange = vi.fn();
    const { rerender } = render(
      <KnowledgeScopePicker
        projectId="project-1"
        mode="author"
        compactLabel="作者"
        fullLabel="作者"
        selectedViewer={null}
        storyPositionId=""
        onStoryPositionChange={onStoryPositionChange}
        onSelect={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByTestId('pov-status'));
    await screen.findByRole('dialog', { name: '选择本次知识范围' });
    expect(screen.queryByTestId('pov-story-position-select')).toBeNull();
    expect(fetchStoryPositions).not.toHaveBeenCalled();

    rerender(
      <KnowledgeScopePicker
        projectId="project-1"
        mode="inherit"
        compactLabel="任务默认"
        fullLabel="跟随任务默认视角"
        selectedViewer={null}
        storyPositionId=""
        onStoryPositionChange={onStoryPositionChange}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.queryByTestId('pov-story-position-select')).toBeNull();
    expect(fetchStoryPositions).not.toHaveBeenCalled();
  });

  it('人物视角模式下懒加载故事时间点并回调 onStoryPositionChange', async () => {
    vi.mocked(fetchAgentContextSuggestions).mockResolvedValue({ kind: 'ok', items: [selectableCharacter], hasMore: false });
    vi.mocked(fetchStoryPositions).mockResolvedValue({
      kind: 'ok',
      positions: [
        {
          id: 'pos-1', project_id: 'project-1', label: '灯塔初见', chapter_id: 'ch-1', ordinal: 1,
          calendar_label: '', revision_id: 'rev-1', metadata: {}, created_at: '', updated_at: '',
        },
        {
          id: 'pos-2', project_id: 'project-1', label: '夜渡归来', chapter_id: 'ch-2', ordinal: null,
          calendar_label: '', revision_id: 'rev-2', metadata: {}, created_at: '', updated_at: '',
        },
      ],
      hasMore: false,
    });
    const onStoryPositionChange = vi.fn();
    render(
      <KnowledgeScopePicker
        projectId="project-1"
        mode="character"
        compactLabel="林晚"
        fullLabel="人物 · 林晚"
        selectedViewer={selectableCharacter}
        storyPositionId=""
        onStoryPositionChange={onStoryPositionChange}
        onSelect={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByTestId('pov-status'));
    const select = await screen.findByTestId('pov-story-position-select') as HTMLSelectElement;
    expect(fetchStoryPositions).toHaveBeenCalledWith('project-1');
    await waitFor(() => expect(select.disabled).toBe(false));
    expect(screen.getByRole('option', { name: '不限时间点（全部已发生）' })).toBeTruthy();
    expect(screen.getByRole('option', { name: '1 · 灯塔初见' })).toBeTruthy();
    expect(screen.getByRole('option', { name: '夜渡归来' })).toBeTruthy();

    fireEvent.change(select, { target: { value: 'pos-1' } });
    expect(onStoryPositionChange).toHaveBeenCalledWith('pos-1');

    fireEvent.change(select, { target: { value: '' } });
    expect(onStoryPositionChange).toHaveBeenLastCalledWith('');
  });
});
