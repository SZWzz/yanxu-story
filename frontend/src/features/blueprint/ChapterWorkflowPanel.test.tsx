import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('./workflowService', async () => {
  const actual = await vi.importActual<typeof import('./workflowService')>('./workflowService');
  return { ...actual, fetchChapterWorkflow: vi.fn() };
});
vi.mock('../../services/story', async () => {
  const actual = await vi.importActual<typeof import('../../services/story')>('../../services/story');
  return { ...actual, retryAndRunNarrativeRun: vi.fn() };
});
vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return { ...actual, proposalFromSource: vi.fn() };
});

import { retryAndRunNarrativeRun } from '../../services/story';
import { proposalFromSource } from './services';
import { fetchChapterWorkflow } from './workflowService';
import { ChapterActions } from '../chapters/ChapterActions';
import { ChapterWorkflowPanel } from './ChapterWorkflowPanel';
import type { ChapterWorkflowItem, ChapterWorkflowPage, WorkflowLocator } from './types';

function item(overrides: Partial<ChapterWorkflowItem> = {}): ChapterWorkflowItem {
  return {
    key: 'run:run_1',
    kind: 'outline',
    title: '旧提纲',
    status: 'succeeded',
    updated_at: '2026-10-04T00:00:01Z',
    freshness: { state: 'fresh', reason: '' },
    base_revision_id: 'rev_1',
    source_hash: null,
    source_kind: 'outline_result',
    source_id: 'run_1',
    selection_source: null,
    locator: { kind: 'narrative_run', run_id: 'run_1' },
    error_code: null,
    ...overrides,
  };
}

function page(overrides: Partial<ChapterWorkflowPage> = {}): ChapterWorkflowPage {
  return {
    project_id: 'alpha',
    chapter_id: 'ch_1',
    chapter_revision_id: 'rev_1',
    chapter_content_hash: 'h',
    projection_fingerprint: 'fp',
    items: [item()],
    latest_attempt: item(),
    next_cursor: null,
    has_more: false,
    ...overrides,
  };
}

function renderPanel(onOpenLocator?: (locator: WorkflowLocator) => void) {
  render(<ChapterWorkflowPanel projectId="alpha" chapterId="ch_1" onOpenLocator={onOpenLocator} />);
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchChapterWorkflow).mockResolvedValue({ kind: 'ok', page: page() });
});

describe('ChapterWorkflowPanel', () => {
  it('shows the latest failed attempt next to the older success instead of replacing it', async () => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({
      kind: 'ok',
      page: page({
        items: [
          item({
            key: 'run:bad', title: '失败的重试', status: 'failed', error_code: 'provider_unavailable',
            locator: { kind: 'narrative_run', run_id: 'bad' },
          }),
          item(),
        ],
        latest_attempt: item({
          key: 'run:bad', title: '失败的重试', status: 'failed', error_code: 'provider_unavailable',
          locator: { kind: 'narrative_run', run_id: 'bad' },
        }),
      }),
    });
    renderPanel(vi.fn());

    const latest = await screen.findByTestId('chapter-workflow-latest');
    expect(latest.textContent).toContain('失败');
    expect(latest.textContent).toContain('模型服务暂不可用');
    expect(screen.getByText('旧提纲')).toBeTruthy();
    expect(screen.getByText('失败的重试')).toBeTruthy();
    expect(screen.getByText('已加载 2 项')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: '打开' })).toHaveLength(1);
  });

  it.each([
    [{ draft: '新草稿' }, '新草稿'],
    [{ markdown: '正文稿' }, '正文稿'],
    [{ goal_report: { goals: [{ text: '还玉' }], results: [{ reason: '他已把玉佩送还' }] } }, '他已把玉佩送还'],
  ])('可读原始生成内容，同时隐藏运行参数与原始响应 %j', async (output, expected) => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({ kind: 'ok', page: page() });
    const read = vi.spyOn(globalThis, 'fetch').mockResolvedValue(Response.json({
      project_id: 'alpha', chapter_id: 'ch_1', id: 'run_1', status: 'succeeded', result: { output, text: '原始响应' },
    }));
    try {
      render(<ChapterWorkflowPanel projectId="alpha" chapterId="ch_1" inspectResults />);
      fireEvent.click(await screen.findByRole('button', { name: '打开' }));
      expect((await screen.findByLabelText('原始成果')).textContent).not.toContain('原始响应');
      await waitFor(() => expect(screen.getByLabelText('原始成果').textContent).toContain(expected));
    } finally { read.mockRestore(); }
  });

  it('offers an explicit retry for a failed narrative run and refreshes its result', async () => {
    const failed = item({ status: 'failed', error_code: 'provider_timeout' });
    const succeeded = item({ status: 'succeeded', error_code: null });
    vi.mocked(fetchChapterWorkflow)
      .mockResolvedValueOnce({
        kind: 'ok',
        page: page({ items: [failed], latest_attempt: failed }),
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        page: page({ items: [succeeded], latest_attempt: succeeded }),
      });
    vi.mocked(retryAndRunNarrativeRun).mockResolvedValue({
      kind: 'ok',
      run: {
        id: 'run_1', kind: 'outline', status: 'succeeded', updated_at: '2026-10-05T00:00:02Z', error_code: null,
      },
    });
    renderPanel();

    fireEvent.click(await screen.findByRole('button', { name: '重试最近一次' }));

    expect(retryAndRunNarrativeRun).toHaveBeenCalledWith('alpha', 'run_1', expect.any(String));
    expect(await screen.findByText('重试已完成，已刷新本章成果。')).toBeTruthy();
    expect(screen.getByTestId('chapter-workflow-latest').textContent).toContain('已完成');
  });

  it('names stale and unverifiable results instead of presenting them as current', async () => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({
      kind: 'ok',
      page: page({
        items: [
          item({ key: 'run:a', freshness: { state: 'stale', reason: '正文已更新' } }),
          item({ key: 'run:b', freshness: { state: 'unverifiable', reason: '' } }),
        ],
        latest_attempt: null,
      }),
    });
    renderPanel();

    expect(await screen.findByText('基础正文已变化')).toBeTruthy();
    expect(screen.getByText('来源无法核验')).toBeTruthy();
  });

  it('keeps loading, empty and failed states readable', async () => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({ kind: 'ok', page: page({ items: [], latest_attempt: null }) });
    renderPanel();
    expect(await screen.findByText(/还没有任何方向\/提纲\/候选\/审稿成果/)).toBeTruthy();
  });

  it('re-reads the first page when the cursor went stale, without stacking pages', async () => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValueOnce({
      kind: 'ok',
      page: page({ items: [item({ key: 'run:1' })], next_cursor: 'c1', has_more: true }),
    });
    vi.mocked(fetchChapterWorkflow).mockResolvedValueOnce({ kind: 'stale' });
    vi.mocked(fetchChapterWorkflow).mockResolvedValueOnce({
      kind: 'ok',
      page: page({ items: [item({ key: 'run:1' }), item({ key: 'run:2' })] }),
    });
    renderPanel();

    fireEvent.click(await screen.findByRole('button', { name: '加载更多成果' }));

    await waitFor(() => expect(fetchChapterWorkflow).toHaveBeenCalledTimes(3));
    expect(await screen.findByText('成果列表已变化，已重新读取。')).toBeTruthy();
    expect(screen.getByText('已加载 2 项')).toBeTruthy();
  });

  it('does not draw an open button when no owner is wired, and calls back with the locator when it is', async () => {
    renderPanel();
    await screen.findByText('旧提纲');
    expect(screen.queryByRole('button', { name: '打开' })).toBeNull();
  });

  it('hands the caller the exact locator instead of a title guess', async () => {
    const onOpenLocator = vi.fn();
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({
      kind: 'ok',
      page: page({
        items: [
          item({
            key: 'candidate:cand_1', kind: 'revision', title: '修稿候选', status: 'staged',
            locator: { kind: 'draft_candidate', candidate_id: 'cand_1', run_id: 'run_1' },
          }),
        ],
        latest_attempt: null,
      }),
    });
    render(<ChapterWorkflowPanel projectId="alpha" chapterId="ch_1" onOpenLocator={onOpenLocator} />);

    fireEvent.click(await screen.findByRole('button', { name: '打开' }));

    expect(onOpenLocator).toHaveBeenCalledWith({ kind: 'draft_candidate', candidate_id: 'cand_1', run_id: 'run_1' });
  });

  it('converts a succeeded outline result into a pending chapter outline proposal', async () => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({
      kind: 'ok',
      page: page({
        items: [item({ source_hash: 'hash_1', source_id: 'run_1', source_kind: 'outline_result' })],
        latest_attempt: null,
      }),
    });
    vi.mocked(proposalFromSource).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        operation_id: 'op_1',
        scope_key: 'chapter:ch_1',
        proposal: { id: 'draft_1' },
      },
    } as never);
    const actions = { projectId: 'alpha', sessionId: null, task: vi.fn(), open: vi.fn(), workflow: vi.fn(), document: vi.fn() };
    render(
      <ChapterActions.Provider value={actions}><ChapterWorkflowPanel
        projectId="alpha"
        chapterId="ch_1"
        targetRef={{
          scope_key: 'chapter:ch_1',
          current_content_hash: 'h',
          adopted_revision_id: null,
          book_revision_id: null,
          book_hash: null,
        }}
      /></ChapterActions.Provider>,
    );

    fireEvent.click(await screen.findByRole('button', { name: '转为本章大纲提案' }));

    await waitFor(() => expect(proposalFromSource).toHaveBeenCalledWith('alpha', expect.objectContaining({
      target_ref: expect.objectContaining({ scope_key: 'chapter:ch_1' }),
      source_kind: 'outline_result',
      source_id: 'run_1',
      source_hash: 'hash_1',
      operation_id: expect.any(String),
    })));
    expect(await screen.findByText(/已生成待审提案/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '审阅本章大纲提案' }));
    expect(actions.open).toHaveBeenCalledWith({ kind: 'blueprint-chapter', chapterId: 'ch_1', tab: 'plan', reviewId: 'draft_1' });
  });
});
