import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

vi.mock('./workflowService', async () => {
  const actual = await vi.importActual<typeof import('./workflowService')>('./workflowService');
  return { ...actual, fetchChapterWorkflow: vi.fn() };
});

import { fetchChapterWorkflow } from './workflowService';
import { WorkflowSourceSelection } from './WorkflowSourceSelection';
import type { AuthorWorkflowSource, ChapterWorkflowItem, ChapterWorkflowPage } from './types';

const OUTLINE_RESULT_HASH = 'a'.repeat(64);
const OUTLINE_SOURCE: AuthorWorkflowSource = {
  kind: 'outline_draft', chapter_id: 'ch_1', run_id: 'run_o1',
  result_hash: OUTLINE_RESULT_HASH, base_revision_id: 'rev_1',
};
const CANDIDATE_SOURCE: AuthorWorkflowSource = {
  kind: 'candidate_review', chapter_id: 'ch_1', candidate_id: 'cand_1',
  candidate_hash: 'b'.repeat(64), base_revision_id: 'rev_1',
};

function item(overrides: Partial<ChapterWorkflowItem> = {}): ChapterWorkflowItem {
  return {
    key: 'run:run_o1',
    kind: 'outline',
    title: '第一版提纲',
    status: 'succeeded',
    updated_at: '2026-10-04T00:00:01Z',
    freshness: { state: 'fresh', reason: '' },
    base_revision_id: 'rev_1',
    source_hash: OUTLINE_RESULT_HASH,
    source_kind: 'outline_result',
    source_id: 'run_o1',
    selection_source: OUTLINE_SOURCE,
    locator: { kind: 'narrative_run', run_id: 'run_o1' },
    error_code: null,
    ...overrides,
  };
}

function page(items: ChapterWorkflowItem[]): ChapterWorkflowPage {
  return {
    project_id: 'alpha', chapter_id: 'ch_1', chapter_revision_id: 'rev_1',
    chapter_content_hash: 'h', projection_fingerprint: 'fp', items,
    latest_attempt: null, next_cursor: null, has_more: false,
  };
}

function renderSelection(overrides: Partial<Parameters<typeof WorkflowSourceSelection>[0]> = {}) {
  const onSelect = vi.fn();
  const onPrefill = vi.fn();
  render(
    <WorkflowSourceSelection
      projectId="alpha"
      chapterId="ch_1"
      adoptedRevisionId="rev_bp_1"
      blueprintHash={"c".repeat(64)}
      bookRevisionId={null}
      bookHash={null}
      baseRevisionId="rev_1"
      currentDraft=""
      selectedKey={null}
      onSelect={onSelect}
      onPrefill={onPrefill}
      {...overrides}
    />,
  );
  return { onSelect, onPrefill };
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchChapterWorkflow).mockResolvedValue({ kind: 'ok', page: page([item()]) });
});

describe('WorkflowSourceSelection', () => {
  it('identifies the chosen text by its title and the active plan by the author’s own words', async () => {
    renderSelection({ selectedKey: 'outline_draft:run_o1', blueprintPreview: '父亲把碗放回桌上。' });
    await screen.findByText('第一版提纲');
    const text = screen.getByRole('region', { name: '起草来源' }).textContent;
    expect(text).toContain('父亲把碗放回桌上。');
    expect(text).toContain('已选定：第一版提纲');
    expect(text).not.toMatch(/run_o1|rev_bp_1|cccccccccccc|outline_draft/);
  });
  it('offers only server-provided sources and hands the exact reference back', async () => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({
      kind: 'ok',
      page: page([
        item(),
        item({
          key: 'candidate:cand_1', kind: 'revision', title: '修稿候选', status: 'staged',
          selection_source: CANDIDATE_SOURCE,
          locator: { kind: 'draft_candidate', candidate_id: 'cand_1', run_id: 'run_1' },
        }),
      ]),
    });
    const { onSelect, onPrefill } = renderSelection();

    fireEvent.click(await screen.findByRole('button', { name: '按这份提纲起草：第一版提纲' }));

    // 交回的就是服务端给的那份引用：没有本地拼 hash。
    expect(onSelect).toHaveBeenCalledWith(OUTLINE_SOURCE, 'outline_draft:run_o1');
    const text = onPrefill.mock.calls[0]![0] as string;
    expect(text).toContain('不要改用其他提纲');
    expect(text).not.toMatch(/stage_blueprint_proposal|read_blueprint|provider/i);

    fireEvent.click(screen.getByRole('button', { name: '审阅这个候选：修稿候选' }));
    expect(onSelect).toHaveBeenLastCalledWith(CANDIDATE_SOURCE, 'candidate_review:cand_1');
    expect((onPrefill.mock.calls[1]![0] as string)).toContain('不要改动正文章体');
  });

  it('never offers a result the server did not mark as a usable source', async () => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({
      kind: 'ok',
      page: page([
        item({ key: 'run:stale', title: '过期提纲', freshness: { state: 'stale', reason: '' }, selection_source: null }),
        item({ key: 'run:failed', title: '失败提纲', status: 'failed', selection_source: null }),
      ]),
    });
    renderSelection();

    expect(await screen.findByText(/没有仍基于当前正文的提纲或待审候选/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /过期提纲/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /失败提纲/ })).toBeNull();
  });

  it('uses the adopted version for the blueprint action', async () => {
    const { onSelect } = renderSelection();

    fireEvent.click(await screen.findByRole('button', { name: '按采用蓝图起草' }));

    expect(onSelect).toHaveBeenCalledWith({
      kind: 'blueprint_draft',
      chapter_id: 'ch_1',
      blueprint_revision_id: 'rev_bp_1',
      blueprint_hash: 'c'.repeat(64),
      base_revision_id: 'rev_1',
      book_revision_id: null,
      book_hash: null,
    }, 'blueprint_draft:rev_bp_1');
  });

  it('offers no blueprint action when nothing is adopted, and says why', async () => {
    renderSelection({ adoptedRevisionId: null, blueprintHash: null });

    expect(screen.queryByRole('button', { name: '按采用蓝图起草' })).toBeNull();
    expect(screen.getByText(/请先采用一版蓝图，再按它起草正文/)).toBeTruthy();
  });

  it('appends to existing input instead of replacing it', async () => {
    const { onPrefill } = renderSelection({ currentDraft: '作者正在写的另一件事' });

    fireEvent.click(await screen.findByRole('button', { name: '按这份提纲起草：第一版提纲' }));

    const merged = onPrefill.mock.calls[0]![0] as string;
    expect(merged.startsWith('作者正在写的另一件事')).toBe(true);
    expect(merged).toContain('选定的这份提纲');
  });

  it('reports a failed source read instead of showing invented options', async () => {
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({ kind: 'failed', detail: 'network' });
    renderSelection();

    expect(await screen.findByText(/暂时读不到可选资料/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /按这份提纲起草/ })).toBeNull();
  });

  it('can clear an existing selection', async () => {
    const { onSelect } = renderSelection({ selectedKey: 'outline_draft:run_o1' });

    fireEvent.click(await screen.findByRole('button', { name: '不指定来源' }));

    expect(onSelect).toHaveBeenCalledWith(null, null);
  });
  it('says a selected source is no longer fresh instead of letting the author send it blindly', async () => {
    // 选定的那份提纲已经不在「仍基于当前正文」的列表里了。
    vi.mocked(fetchChapterWorkflow).mockResolvedValue({ kind: 'ok', page: page([]) });
    renderSelection({ selectedKey: 'outline_draft:run_o1' });

    const notice = await screen.findByTestId('workflow-source-stale');
    expect(notice.textContent).toContain('重新选');
    // 这里只管来源：作者写的要求由 Composer 保管，不因为这个警告被清掉。
    expect(screen.getByRole('button', { name: '不指定来源' })).toBeTruthy();
  });
});
