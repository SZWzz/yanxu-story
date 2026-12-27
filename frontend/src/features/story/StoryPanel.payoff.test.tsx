import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../services/story', async () => {
  const actual = await vi.importActual<typeof import('../../services/story')>('../../services/story');
  return {
    ...actual,
    fetchEntityTypes: vi.fn(),
    fetchRelationTypes: vi.fn(),
    fetchEntities: vi.fn(),
    fetchRelationships: vi.fn(),
    fetchFacts: vi.fn(),
    fetchThreads: vi.fn(),
    fetchThreadPayoffStatus: vi.fn(),
    patchThread: vi.fn(),
    fetchChapters: vi.fn(),
    fetchThreadNodes: vi.fn(),
    fetchStoryEvents: vi.fn(),
    fetchStoryPositions: vi.fn(),
  };
});

import {
  fetchChapters,
  fetchEntities,
  fetchEntityTypes,
  fetchFacts,
  fetchRelationTypes,
  fetchRelationships,
  fetchStoryEvents,
  fetchStoryPositions,
  fetchThreadNodes,
  fetchThreadPayoffStatus,
  fetchThreads,
  patchThread,
} from '../../services/story';
import { useStoryStore } from '../../state/story';
import { StoryPanel } from './StoryPanel';

describe('StoryPanel thread payoff windows', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useStoryStore.getState().reset();
    vi.mocked(fetchEntityTypes).mockResolvedValue({ kind: 'ok', types: [] });
    vi.mocked(fetchRelationTypes).mockResolvedValue({ kind: 'ok', types: [] });
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [], hasMore: false });
    vi.mocked(fetchRelationships).mockResolvedValue({ kind: 'ok', relationships: [], hasMore: false });
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [], hasMore: false });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
    vi.mocked(fetchThreadNodes).mockResolvedValue({ kind: 'ok', nodes: [], hasMore: false });
    vi.mocked(fetchStoryEvents).mockResolvedValue({ kind: 'ok', events: [], hasMore: false });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [], hasMore: false });
  });

  it('displays approaching and overdue payoff badges and saves payoff window edits', async () => {
    const threadRow = {
      id: 'thread_1',
      project_id: 'alpha',
      title: '青铜印信',
      summary: '半枚印信的来历',
      status: 'open',
      entity_ids: [],
      chapter_ids: [],
      payoff_min_chapter: 4,
      payoff_max_chapter: 6,
      payoff_priority: 'high',
      thread_kind: 'mystery',
      revision_id: 'rev_1',
      source_stamp: null,
      metadata: {},
      created_at: '2026-12-20T00:00:00Z',
      updated_at: '2026-12-20T00:00:00Z',
    };
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [threadRow], hasMore: false });
    vi.mocked(fetchThreadPayoffStatus).mockResolvedValue({
      kind: 'ok',
      status: {
        project_id: 'alpha',
        chapter_id: null,
        current_chapter_order: 8,
        overdue_count: 1,
        approaching_count: 1,
        on_track_count: 0,
        settled_count: 0,
        unscheduled_count: 0,
        items: [
          {
            thread_id: 'thread_1',
            title: '青铜印信',
            status: 'open',
            thread_kind: 'mystery',
            payoff_priority: 'high',
            payoff_min_chapter: 4,
            payoff_max_chapter: 6,
            urgency_status: 'overdue',
            overdue_by: 2,
            payoff_nodes_occurred: 0,
            payoff_nodes_planned: 1,
            node_count: 2,
          },
        ],
      },
    });
    vi.mocked(patchThread).mockResolvedValue({
      kind: 'ok',
      row: { ...threadRow, payoff_min_chapter: 6, payoff_max_chapter: 9, revision_id: 'rev_2' },
      storyCommit: {
        id: 'commit_1',
        project_id: 'alpha',
        message: '调整兑现窗口',
        author: 'author',
        parent_id: null,
        created_at: '2026-12-20T00:01:00Z',
      },
    });

    await act(async () => {
      useStoryStore.getState().setFace('threads');
    });

    render(<StoryPanel projectId="alpha" />);

    const summary = await screen.findByTestId('thread-payoff-summary');
    expect(summary.textContent).toContain('1 条临期 · 1 条超期');
    expect(screen.getByTestId('thread-payoff-badge-thread_1').textContent).toContain('超期未兑现 · 预期第 6 章');

    fireEvent.click(screen.getByRole('button', { name: '编辑故事线 青铜印信' }));
    fireEvent.change(screen.getByLabelText('预期最早兑现章'), { target: { value: '6' } });
    fireEvent.change(screen.getByLabelText('预期最晚兑现章'), { target: { value: '9' } });
    fireEvent.change(screen.getByLabelText('本次修改说明'), { target: { value: '调整兑现窗口' } });
    fireEvent.click(screen.getByRole('button', { name: '保存故事线' }));

    await waitFor(() => {
      expect(patchThread).toHaveBeenCalledWith(
        'alpha',
        'thread_1',
        expect.objectContaining({
          payoffMinChapter: 6,
          payoffMaxChapter: 9,
        }),
        'rev_1',
        '2026-12-20T00:00:00Z',
        '调整兑现窗口',
      );
    });
  });

  it('supports payoff urgency filters, quick resolve, and prefill agent workflow in threads face', async () => {
    const overdueThread = {
      id: 'thread_overdue',
      project_id: 'alpha',
      title: '青铜印信',
      summary: '半枚印信的来历',
      status: 'open',
      entity_ids: [],
      chapter_ids: [],
      payoff_min_chapter: 2,
      payoff_max_chapter: 4,
      payoff_priority: 'high',
      thread_kind: 'foreshadowing',
      revision_id: 'rev_o',
      source_stamp: null,
      metadata: {},
      created_at: '2026-12-20T00:00:00Z',
      updated_at: '2026-12-20T00:00:00Z',
    };
    const onTrackThread = {
      ...overdueThread,
      id: 'thread_ontrack',
      title: '北境密信',
      payoff_min_chapter: 10,
      payoff_max_chapter: 12,
      payoff_priority: 'normal',
      revision_id: 'rev_t',
    };
    vi.mocked(fetchThreads).mockResolvedValue({
      kind: 'ok',
      threads: [onTrackThread, overdueThread],
      hasMore: false,
    });
    vi.mocked(fetchThreadPayoffStatus).mockResolvedValue({
      kind: 'ok',
      status: {
        project_id: 'alpha',
        chapter_id: null,
        current_chapter_order: 6,
        overdue_count: 1,
        approaching_count: 0,
        on_track_count: 1,
        settled_count: 0,
        unscheduled_count: 0,
        items: [
          {
            thread_id: 'thread_overdue',
            title: '青铜印信',
            status: 'open',
            thread_kind: 'foreshadowing',
            payoff_priority: 'high',
            payoff_min_chapter: 2,
            payoff_max_chapter: 4,
            urgency_status: 'overdue',
            overdue_by: 2,
            payoff_nodes_occurred: 0,
            payoff_nodes_planned: 1,
            node_count: 1,
          },
          {
            thread_id: 'thread_ontrack',
            title: '北境密信',
            status: 'open',
            thread_kind: 'foreshadowing',
            payoff_priority: 'normal',
            payoff_min_chapter: 10,
            payoff_max_chapter: 12,
            urgency_status: 'on_track',
            overdue_by: 0,
            payoff_nodes_occurred: 0,
            payoff_nodes_planned: 1,
            node_count: 1,
          },
        ],
      },
    });
    vi.mocked(patchThread).mockResolvedValue({
      kind: 'ok',
      row: { ...overdueThread, status: 'resolved', revision_id: 'rev_o2' },
      storyCommit: {
        id: 'commit_o2',
        project_id: 'alpha',
        message: '标记伏笔「青铜印信」已回收兑现',
        author: 'author',
        parent_id: null,
        created_at: '2026-12-20T00:02:00Z',
      },
    });
    const onContinueWorkflow = vi.fn();
    await act(async () => {
      useStoryStore.getState().setFace('threads');
    });

    render(<StoryPanel projectId="alpha" onContinueWorkflow={onContinueWorkflow} />);

    await screen.findByText('青铜印信');
    const rows = screen.getAllByTestId('story-thread-row');
    expect(rows[0].textContent).toContain('青铜印信');

    fireEvent.click(screen.getByRole('button', { name: '超期未收' }));
    expect(screen.queryByText('北境密信')).toBeNull();
    expect(screen.getByText('青铜印信')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '带入对话推进' }));
    expect(onContinueWorkflow).toHaveBeenCalledWith(expect.stringContaining('青铜印信'));

    fireEvent.click(screen.getByRole('button', { name: '标记已回收' }));
    await waitFor(() => {
      expect(patchThread).toHaveBeenCalledWith(
        'alpha',
        'thread_overdue',
        expect.objectContaining({ status: 'resolved' }),
        'rev_o',
        '2026-12-20T00:00:00Z',
        expect.stringContaining('青铜印信'),
      );
    });
  });

  it('loads additional pages when filtering overdue threads so item #51+ stays reachable', async () => {
    const firstPage = Array.from({ length: 50 }, (_, index) => ({
      id: `thread_${index + 1}`,
      project_id: 'alpha',
      title: `常规线 ${index + 1}`,
      summary: '尚未到期的线索',
      status: 'open',
      entity_ids: [],
      chapter_ids: [],
      payoff_min_chapter: 20,
      payoff_max_chapter: 30,
      payoff_priority: 'normal',
      thread_kind: 'plot',
      revision_id: `rev_${index + 1}`,
      source_stamp: null,
      metadata: {},
      created_at: '2026-12-20T00:00:00Z',
      updated_at: '2026-12-20T00:00:00Z',
    }));
    const overduePageTwo = {
      ...firstPage[0],
      id: 'thread_55_overdue',
      title: '第五十五条超期伏笔',
      payoff_min_chapter: 1,
      payoff_max_chapter: 2,
      payoff_priority: 'high',
      revision_id: 'rev_55',
    };
    vi.mocked(fetchThreads)
      .mockResolvedValueOnce({ kind: 'ok', threads: firstPage, hasMore: true })
      .mockResolvedValueOnce({ kind: 'ok', threads: [overduePageTwo], hasMore: false });
    vi.mocked(fetchThreadPayoffStatus).mockResolvedValue({
      kind: 'ok',
      status: {
        project_id: 'alpha',
        chapter_id: null,
        current_chapter_order: 6,
        overdue_count: 1,
        approaching_count: 0,
        on_track_count: 50,
        settled_count: 0,
        unscheduled_count: 0,
        items: [
          {
            thread_id: 'thread_55_overdue',
            title: '第五十五条超期伏笔',
            status: 'open',
            thread_kind: 'foreshadowing',
            payoff_priority: 'high',
            payoff_min_chapter: 1,
            payoff_max_chapter: 2,
            urgency_status: 'overdue',
            overdue_by: 4,
            payoff_nodes_occurred: 0,
            payoff_nodes_planned: 1,
            node_count: 1,
          },
        ],
      },
    });
    await act(async () => {
      useStoryStore.getState().setFace('threads');
    });

    render(<StoryPanel projectId="alpha" />);
    await screen.findByText('常规线 1');

    fireEvent.click(screen.getByRole('button', { name: '超期未收' }));

    await waitFor(() => {
      expect(screen.getByText('第五十五条超期伏笔')).toBeTruthy();
    });
  });
});
