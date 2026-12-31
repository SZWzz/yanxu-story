import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchChapters, fetchStoryPositions } from '../../services/story';
import {
  createStoryMaterialWorkflow,
  fetchStoryMaterialWorkflow,
  fetchStoryMaterialWorkflowBatch,
  listStoryMaterialWorkflows,
  updateStoryMaterialWorkflowBatch,
} from '../../services/storyMaterialWorkflows';
import {
  fetchStoryChangesetProposal,
  resolveStoryChangesetProposal,
  validateStoryChangesetProposal,
} from '../../services/storyChangesets';
import { StoryMaterialWorkflowPanel } from './StoryMaterialWorkflowPanel';

vi.mock('../../services/story', () => ({
  fetchChapters: vi.fn(),
  fetchStoryPositions: vi.fn(),
}));

vi.mock('../../services/storyMaterialWorkflows', () => ({
  createStoryMaterialWorkflow: vi.fn(),
  fetchStoryMaterialWorkflow: vi.fn(),
  fetchStoryMaterialWorkflowBatch: vi.fn(),
  listStoryMaterialWorkflows: vi.fn(),
  updateStoryMaterialWorkflowBatch: vi.fn(),
}));

vi.mock('../../services/storyChangesets', () => ({
  fetchStoryChangesetProposal: vi.fn(),
  resolveStoryChangesetProposal: vi.fn(),
  validateStoryChangesetProposal: vi.fn(),
}));

describe('StoryMaterialWorkflowPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [] });
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: [
        {
          id: 'chapter_1', project_id: 'alpha', note_path: '01.md', title: '第一章', status: 'ready',
          pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'r1',
          content_hash: 'h1', created_at: '', updated_at: '',
        },
        {
          id: 'chapter_2', project_id: 'alpha', note_path: '02.md', title: '第二章', status: 'ready',
          pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'r2',
          content_hash: 'h2', created_at: '', updated_at: '',
        },
      ],
    });
    vi.mocked(fetchStoryPositions).mockResolvedValue({ kind: 'ok', positions: [
      {
        id: 'pos_1', project_id: 'alpha', label: '灯塔初见', chapter_id: 'chapter_1', ordinal: 1,
        calendar_label: '', revision_id: 'r1', metadata: {}, created_at: '', updated_at: '',
      },
    ] });
    vi.mocked(createStoryMaterialWorkflow).mockResolvedValue({ kind: 'failed', detail: 'network' });
    vi.mocked(fetchStoryChangesetProposal).mockResolvedValue({ kind: 'failed', detail: 'not_configured' });
    vi.mocked(validateStoryChangesetProposal).mockResolvedValue({ kind: 'failed', detail: 'not_configured' });
    vi.mocked(resolveStoryChangesetProposal).mockResolvedValue({ kind: 'unknown-outcome', detail: 'not_configured' });
  });

  it('选择章节与暂不指定位置时，仍按原语义创建章节同步', async () => {
    render(<StoryMaterialWorkflowPanel projectId="alpha" onContinue={vi.fn()} />);

    const choose = async (label: string, option: string) => {
      fireEvent.click(await screen.findByRole('button', { name: new RegExp(label) }));
      fireEvent.click(await screen.findByRole('option', { name: option }));
    };
    expect(screen.getByRole('heading', { name: '核对全书资料' })).toBeTruthy();
    expect(screen.getByRole('button', { name: '开始核对' })).toBeTruthy();
    expect(screen.getByText('还没有核对记录')).toBeTruthy();
    await choose('选择要同步的章节', '第二章');
    await choose('选择生效的故事位置', '暂不指定位置');
    fireEvent.click(screen.getByRole('button', { name: /启动章节同步/ }));

    await waitFor(() => expect(createStoryMaterialWorkflow).toHaveBeenCalledWith('alpha', {
      kind: 'chapter_sync', chapter_id: 'chapter_2', effective_position_id: '',
    }));
  });

  it('继续章节候选批次时，提示 Agent 用冻结运行与批次标识暂存候选', async () => {
    const summary = {
      id: 'run_chapter_1', project_id: 'alpha', kind: 'chapter_sync' as const, status: 'active' as const,
      title: '章节资料同步 · 第一章', scope: {}, revision: 3, created_at: '', updated_at: '',
      batch_count: 5, inventory_count: 1,
      counts: { pending: 4, active: 1, awaiting_author: 0, completed: 0, skipped: 0, blocked: 0 },
    };
    const batch = {
      id: 'b4', category: '章节同步', label: '暂存修改建议，等待确认', status: 'active' as const,
      note: '', item_count: 1, phase: 'stage', instructions: '把有证据的变化交给作者审阅。',
      items: [{ record_type: 'chapter', record_id: 'chapter_1', label: '第一章 · stage', revision: 'rev_1' }],
      candidate_proposal_ids: [],
    };
    const run = {
      ...summary,
      scope: {
        chapter_id: 'chapter_1', chapter_title: '第一章', chapter_revision_id: 'rev_1',
        chapter_content_hash: 'frozen-hash', effective_position_id: '', effective_position_label: '',
      },
      batches: [batch], recent_notes: [],
    };
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [summary] });
    vi.mocked(fetchStoryMaterialWorkflow).mockResolvedValue({ kind: 'ok', value: run });
    vi.mocked(fetchStoryMaterialWorkflowBatch)
      .mockResolvedValueOnce({ kind: 'ok', value: batch });
    const onContinue = vi.fn();
    render(<StoryMaterialWorkflowPanel projectId="alpha" onContinue={onContinue} />);

    fireEvent.click(await screen.findByRole('button', { name: '交给助手继续' }));

    await waitFor(() => expect(onContinue).toHaveBeenCalledTimes(1));
    const prompt = onContinue.mock.calls[0][0];
    expect(prompt).toContain('本次核对编号 run_chapter_1，第 b4 批');
    expect(prompt).toContain('stage_story_changeset');
    expect(prompt).toContain('workflow_run_id: "run_chapter_1"');
    expect(prompt).toContain('workflow_batch_id: "b4"');
    expect(prompt).toContain('启动时正文版本：rev_1');
  });

  it('展示候选待作者采用数量，切换项目后不沿用旧项目批次或候选', async () => {
    const summary = {
      id: 'run_chapter_2', project_id: 'alpha', kind: 'chapter_sync' as const, status: 'needs_attention' as const,
      title: '章节资料同步 · 第一章', scope: {}, revision: 4, created_at: '', updated_at: '',
      batch_count: 5, inventory_count: 1,
      counts: { pending: 3, active: 0, awaiting_author: 1, completed: 1, skipped: 0, blocked: 0 },
    };
    const batch = {
      id: 'b4', category: '章节同步', label: '暂存修改建议，等待确认', status: 'awaiting_author' as const,
      note: '已暂存 2 项章节候选，等待作者决定。', item_count: 1, phase: 'stage', instructions: '',
      items: [], candidate_proposal_ids: ['scp_1', 'scp_2'],
    };
    const run = { ...summary, batches: [batch], recent_notes: [] };
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [summary] });
    vi.mocked(fetchStoryMaterialWorkflow).mockResolvedValue({ kind: 'ok', value: run });
    vi.mocked(fetchStoryMaterialWorkflowBatch).mockResolvedValue({ kind: 'ok', value: batch });
    const { rerender } = render(<StoryMaterialWorkflowPanel projectId="alpha" onContinue={vi.fn()} />);

    expect(await screen.findByText(/候选待作者采用 · 2 项/)).toBeTruthy();
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [] });
    rerender(<StoryMaterialWorkflowPanel projectId="beta" onContinue={vi.fn()} />);
    expect(fetchStoryMaterialWorkflowBatch).toHaveBeenCalledTimes(1);
    expect(fetchStoryChangesetProposal).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/候选待作者采用 · 2 项/)).toBeNull();
  });

  it('展示服务端实际回读的变化与 Story Commit', async () => {
    const summary = {
      id: 'run_chapter_3', project_id: 'alpha', kind: 'chapter_sync' as const, status: 'completed' as const,
      title: '章节资料同步 · 第一章', scope: {}, revision: 7, created_at: '', updated_at: '',
      batch_count: 5, inventory_count: 1,
      counts: { pending: 0, active: 0, awaiting_author: 0, completed: 5, skipped: 0, blocked: 0 },
    };
    const batch = {
      id: 'b5', category: '章节同步', label: '核对保存结果', status: 'completed' as const,
      note: '', item_count: 1, phase: 'verify', instructions: '', items: [], candidate_proposal_ids: [],
      readback: { status: 'verified', proposal_count: 1, action_count: 3, commit_ids: ['commit_1'] },
    };
    const run = { ...summary, batches: [batch], recent_notes: [] };
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [summary] });
    vi.mocked(fetchStoryMaterialWorkflow).mockResolvedValue({ kind: 'ok', value: run });
    vi.mocked(fetchStoryMaterialWorkflowBatch).mockResolvedValue({ kind: 'ok', value: batch });
    render(<StoryMaterialWorkflowPanel projectId="alpha" onContinue={vi.fn()} />);

    expect(await screen.findByText(/已核对保存结果 · 1 项候选 · 3 项变化 · 修改记录 commit_1/)).toBeTruthy();
  });

  it('作者明确确认没有变化时，通过专用标记完成候选阶段', async () => {
    const summary = {
      id: 'run_no_changes', project_id: 'alpha', kind: 'chapter_sync' as const, status: 'active' as const,
      title: '章节资料同步 · 第一章', scope: {}, revision: 2, created_at: '', updated_at: '',
      batch_count: 5, inventory_count: 1,
      counts: { pending: 4, active: 1, awaiting_author: 0, completed: 0, skipped: 0, blocked: 0 },
    };
    const batch = {
      id: 'b4', category: '章节同步', label: '暂存修改建议，等待确认', status: 'active' as const,
      note: '', item_count: 1, phase: 'stage', instructions: '', items: [], candidate_proposal_ids: [],
    };
    const run = { ...summary, batches: [batch], recent_notes: [] };
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [summary] });
    vi.mocked(fetchStoryMaterialWorkflow).mockResolvedValue({ kind: 'ok', value: run });
    vi.mocked(fetchStoryMaterialWorkflowBatch).mockResolvedValueOnce({ kind: 'ok', value: batch });
    const confirmedBatch = { ...batch, status: 'completed' as const, author_confirmed_no_changes: true };
    const confirmedRun = { ...run, batches: [confirmedBatch] };
    vi.mocked(updateStoryMaterialWorkflowBatch).mockResolvedValue({ kind: 'ok', value: confirmedRun });
    vi.mocked(fetchStoryMaterialWorkflowBatch).mockResolvedValue({ kind: 'ok', value: confirmedBatch });
    render(<StoryMaterialWorkflowPanel projectId="alpha" onContinue={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: '确认本章无变化' }));

    await waitFor(() => expect(updateStoryMaterialWorkflowBatch).toHaveBeenCalledWith(
      'alpha', 'run_no_changes', 'b4', expect.objectContaining({
        status: 'completed', author_confirmed_no_changes: true,
        note: '作者确认本章没有可安全补录的变化。',
      }),
    ));
    expect(await screen.findByText('已由作者确认：本章没有可安全补录的变化。')).toBeTruthy();
  });

  it('显示冻结来源与字段差异，并通过作者采用入口写入后刷新候选状态', async () => {
    const summary = {
      id: 'run_review', project_id: 'alpha', kind: 'chapter_sync' as const, status: 'needs_attention' as const,
      title: '章节资料同步 · 第一章', scope: {}, revision: 4, created_at: '', updated_at: '',
      batch_count: 5, inventory_count: 1,
      counts: { pending: 3, active: 0, awaiting_author: 1, completed: 1, skipped: 0, blocked: 0 },
    };
    const batch = {
      id: 'b4', category: '章节同步', label: '暂存修改建议，等待确认', status: 'awaiting_author' as const,
      note: '已暂存 1 项章节候选，等待作者决定。', item_count: 1, phase: 'stage', instructions: '',
      items: [], candidate_proposal_ids: ['candidate_1'],
    };
    const run = {
      ...summary,
      scope: {
        chapter_id: 'chapter_1', chapter_title: '第一章', chapter_revision_id: 'frozen-rev',
        chapter_content_hash: 'internal-source-hash', effective_position_id: '', effective_position_label: '',
      },
      batches: [batch], recent_notes: [],
    };
    const proposal = {
      id: 'candidate_1', kind: 'story_changeset' as const, status: 'pending',
      payload: {
        chapter_source: {
          chapter_id: 'chapter_1', revision_id: 'frozen-rev', content_hash: 'internal-source-hash',
        },
        actions: [{
          action_id: 'action_1', type: 'set_material_fields', entity_id: 'entity_private',
          core: { summary: '左臂受伤' },
          evidence: [{
            chapter_id: 'chapter_1', revision_id: 'frozen-rev', content_hash: 'internal-source-hash',
            source: '01.md', locator: '第 2 段', quote: '示例人物的左臂被划伤。',
          }],
        }],
      },
      before: { action_1: { core: { summary: '安然无恙' } } },
      after: { action_1: { core: { summary: '左臂受伤' } } },
    };
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [summary] });
    vi.mocked(fetchStoryMaterialWorkflow).mockResolvedValue({ kind: 'ok', value: run });
    vi.mocked(fetchStoryMaterialWorkflowBatch).mockResolvedValue({ kind: 'ok', value: batch });
    vi.mocked(fetchStoryChangesetProposal)
      .mockResolvedValueOnce({ kind: 'ok', value: proposal })
      .mockResolvedValue({ kind: 'ok', value: { ...proposal, status: 'committed' } });
    vi.mocked(validateStoryChangesetProposal).mockResolvedValue({ kind: 'ok', value: {
      proposal_id: 'candidate_1', status: 'valid', actions: [],
    } });
    vi.mocked(resolveStoryChangesetProposal).mockResolvedValue({ kind: 'ok' });
    render(<StoryMaterialWorkflowPanel projectId="alpha" onContinue={vi.fn()} />);

    expect(await screen.findByText(/来源：第一章 · 本次同步开始时的版本/)).toBeTruthy();
    // The frozen source header loads before the independently fetched candidate evidence.
    expect(await screen.findByText('示例人物的左臂被划伤。')).toBeTruthy();
    expect(screen.getByText(/安然无恙/)).toBeTruthy();
    expect(screen.getAllByText(/左臂受伤/).length).toBeGreaterThan(1);
    expect(document.body.textContent).toContain('基本资料：简介：安然无恙');
    expect(document.body.textContent).not.toMatch(/"core"|"summary"|set_material_fields/);
    expect(document.body.textContent).not.toContain('internal-source-hash');
    expect(document.body.textContent).not.toContain('entity_private');

    fireEvent.click(screen.getByRole('button', { name: '采用候选' }));

    await waitFor(() => expect(resolveStoryChangesetProposal).toHaveBeenCalledWith(
      'alpha', 'candidate_1', 'accepted',
    ));
    expect(await screen.findByText(/候选 1 · 已采用并保存/)).toBeTruthy();
    await waitFor(() => expect(screen.getByRole('button', { name: '核对保存结果并完成' })).toHaveProperty('disabled', false));
  });

  it('作者拒绝候选后保存拒绝状态并允许真实零变化回读', async () => {
    const summary = {
      id: 'run_reject', project_id: 'alpha', kind: 'chapter_sync' as const, status: 'needs_attention' as const,
      title: '章节资料同步 · 第一章', scope: {}, revision: 4, created_at: '', updated_at: '',
      batch_count: 5, inventory_count: 1,
      counts: { pending: 3, active: 0, awaiting_author: 1, completed: 1, skipped: 0, blocked: 0 },
    };
    const batch = {
      id: 'b4', category: '章节同步', label: '暂存修改建议，等待确认', status: 'awaiting_author' as const,
      note: '', item_count: 1, phase: 'stage', instructions: '', items: [], candidate_proposal_ids: ['candidate_reject'],
    };
    const run = { ...summary, scope: { chapter_title: '第一章' }, batches: [batch], recent_notes: [] };
    const proposal = {
      id: 'candidate_reject', kind: 'story_changeset' as const, status: 'pending',
      payload: { actions: [{ action_id: 'action_1', type: 'record_event', title: '渡口相遇' }] },
      before: {}, after: {},
    };
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [summary] });
    vi.mocked(fetchStoryMaterialWorkflow).mockResolvedValue({ kind: 'ok', value: run });
    vi.mocked(fetchStoryMaterialWorkflowBatch).mockResolvedValue({ kind: 'ok', value: batch });
    vi.mocked(fetchStoryChangesetProposal)
      .mockResolvedValueOnce({ kind: 'ok', value: proposal })
      .mockResolvedValue({ kind: 'ok', value: { ...proposal, status: 'rejected' } });
    vi.mocked(validateStoryChangesetProposal).mockResolvedValue({ kind: 'ok', value: {
      proposal_id: 'candidate_reject', status: 'valid', actions: [],
    } });
    vi.mocked(resolveStoryChangesetProposal).mockResolvedValue({ kind: 'ok' });
    render(<StoryMaterialWorkflowPanel projectId="alpha" onContinue={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: '拒绝候选' }));

    await waitFor(() => expect(resolveStoryChangesetProposal).toHaveBeenCalledWith(
      'alpha', 'candidate_reject', 'rejected',
    ));
    expect(await screen.findByText(/候选 1 · 已由作者拒绝/)).toBeTruthy();
    await waitFor(() => expect(screen.getByRole('button', { name: '核对保存结果并完成' })).toHaveProperty('disabled', false));
  });

  it('候选重验过期时明确阻止采用', async () => {
    const summary = {
      id: 'run_expired', project_id: 'alpha', kind: 'chapter_sync' as const, status: 'needs_attention' as const,
      title: '章节资料同步 · 第一章', scope: {}, revision: 4, created_at: '', updated_at: '',
      batch_count: 5, inventory_count: 1,
      counts: { pending: 3, active: 0, awaiting_author: 1, completed: 1, skipped: 0, blocked: 0 },
    };
    const batch = {
      id: 'b4', category: '章节同步', label: '暂存修改建议，等待确认', status: 'awaiting_author' as const,
      note: '', item_count: 1, phase: 'stage', instructions: '', items: [], candidate_proposal_ids: ['candidate_expired'],
    };
    const run = { ...summary, scope: {}, batches: [batch], recent_notes: [] };
    const proposal = {
      id: 'candidate_expired', kind: 'story_changeset' as const, status: 'pending',
      payload: { actions: [{ action_id: 'action_1', type: 'record_event', title: '渡口相遇' }] },
      before: {}, after: {},
    };
    vi.mocked(listStoryMaterialWorkflows).mockResolvedValue({ kind: 'ok', value: [summary] });
    vi.mocked(fetchStoryMaterialWorkflow).mockResolvedValue({ kind: 'ok', value: run });
    vi.mocked(fetchStoryMaterialWorkflowBatch).mockResolvedValue({ kind: 'ok', value: batch });
    vi.mocked(fetchStoryChangesetProposal).mockResolvedValue({ kind: 'ok', value: proposal });
    vi.mocked(validateStoryChangesetProposal).mockResolvedValue({ kind: 'refused', code: 'validation_expired', message: '过期' });
    render(<StoryMaterialWorkflowPanel projectId="alpha" onContinue={vi.fn()} />);

    expect(await screen.findByText('候选已过期，需要重新生成候选。')).toBeTruthy();
    expect(screen.getByRole('button', { name: '采用候选' })).toHaveProperty('disabled', true);
  });
});
