import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('./services', () => ({
  fetchBlueprintDrafts: vi.fn(),
  fetchBlueprintDraft: vi.fn(),
  adoptBlueprintDraft: vi.fn(),
  rejectBlueprintProposal: vi.fn(),
}));

import { adoptBlueprintDraft, fetchBlueprintDraft, fetchBlueprintDrafts, rejectBlueprintProposal } from './services';
import { BlueprintProposalReview } from './BlueprintProposalReview';
import type { BlueprintContent, BlueprintCurrent, BlueprintDraftSummary } from './types';

const current: BlueprintCurrent = {
  project_id: 'alpha',
  scope: { kind: 'book' },
  content: {
    kind: 'book', premise: '', themes: '', synopsis: '', structure: '', style_requirements: '',
    author_notes: '', references: [], thread_plans: [], chapter_notes: [],
  },
  adopted_revision_id: 'rev_1',
  content_hash: 'hash_1',
  alignment: 'adopted',
  chapter_revision_id: null,
  chapter_updated_at: null,
  target_ref: {
    scope_key: 'book', current_content_hash: 'hash_1', adopted_revision_id: 'rev_1',
    book_revision_id: null, book_hash: null,
  },
  draft_source: null,
  diagnostics: [],
};

function proposal(overrides: Partial<BlueprintDraftSummary> = {}): BlueprintDraftSummary {
  return {
    id: 'draft_ai_1',
    scope_key: 'book',
    revision: 1,
    origin: 'ai',
    status: 'proposed',
    content_hash: 'h_ai',
    base_content_hash: 'hash_1',
    base_adopted_revision_id: 'rev_1',
    base_book_revision_id: null,
    source: { kind: 'agent_tool_call', id: 'call_1', hash: 'h', session_id: 's1' },
    freshness: { state: 'fresh' },
    created_at: '',
    updated_at: '2026-10-04T00:00:00Z',
    ...overrides,
  };
}

function renderReview(
  onCopyToEdit: (content: BlueprintContent) => Promise<string | null> = vi.fn(async () => null),
) {
  render(
    <BlueprintProposalReview
      projectId="alpha"
      scopeKey="book"
      current={current}
      onCopyToEdit={onCopyToEdit}
      onRefresh={vi.fn()}
    />,
  );
  return vi.mocked(onCopyToEdit);
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(fetchBlueprintDrafts).mockResolvedValue({
    kind: 'ok',
    value: { project_id: 'alpha', scope_key: 'book', items: [proposal()], next_cursor: null, has_more: false },
  });
  vi.mocked(fetchBlueprintDraft).mockResolvedValue({
    kind: 'ok',
    value: {
      ...proposal(),
      content: { ...current.content, premise: 'AI 提议的前提' } as BlueprintCurrent['content'],
      dependency: {},
    },
  });
});

describe('BlueprintProposalReview', () => {
  it('状态摘要只计待处理提案，分页未读完保留 hasMore', async () => {
    vi.mocked(fetchBlueprintDrafts).mockResolvedValue({ kind: 'ok', value: {
      project_id: 'alpha', scope_key: 'book', items: [proposal(), proposal({ id: 'manual', origin: 'manual', status: 'editing' })],
      next_cursor: 'next', has_more: true,
    } });
    const onSummary = vi.fn();
    render(<BlueprintProposalReview projectId="alpha" scopeKey="book" current={current} onCopyToEdit={vi.fn()} onRefresh={vi.fn()} onSummary={onSummary} />);
    expect(onSummary).toHaveBeenCalledWith({ status: 'loading' });
    await waitFor(() => expect(onSummary).toHaveBeenLastCalledWith({ status: 'ready', count: 1, hasMore: true }));
  });

  it('lists editing proposals only, with their source and base freshness', async () => {
    vi.mocked(fetchBlueprintDrafts).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        scope_key: 'book',
        items: [proposal(), proposal({ id: 'draft_manual', origin: 'manual', status: 'editing' })],
        next_cursor: null,
        has_more: false,
      },
    });
    renderReview();

    expect(await screen.findByText(/draft_ai_1/)).toBeTruthy();
    expect(screen.queryByText(/draft_manual/)).toBeNull();
    expect(screen.getByText('基于当前版本')).toBeTruthy();
    expect(screen.getByText(/agent_tool_call/)).toBeTruthy();
  });

  it('copies a proposal into a manual working copy instead of adopting it', async () => {
    const onCopyToEdit = renderReview();

    fireEvent.click(await screen.findByRole('button', { name: '以此提案编辑' }));

    await waitFor(() => expect(onCopyToEdit).toHaveBeenCalledTimes(1));
    expect(vi.mocked(fetchBlueprintDraft).mock.calls[0]![1]).toBe('draft_ai_1');
    expect((onCopyToEdit.mock.calls[0]![0] as unknown as { premise: string }).premise).toBe('AI 提议的前提');
    expect(await screen.findByText(/提案本身不变/)).toBeTruthy();
    // 复制不是采用：这条路径根本不调用 adopt。
    expect(rejectBlueprintProposal).not.toHaveBeenCalled();
  });

  it('adopts a proposal directly from the proposal list using current-version CAS', async () => {
    vi.mocked(adoptBlueprintDraft).mockResolvedValue({
      kind: 'ok', value: {
        project_id: 'alpha', operation_id: 'op_test', scope_key: 'book', revision_id: 'rev_2',
        content_hash: 'h_ai', adopted_from_draft_id: 'draft_ai_1',
      },
    });
    const onRefresh = vi.fn();
    render(
      <BlueprintProposalReview
        projectId="alpha"
        scopeKey="book"
        current={current}
        onCopyToEdit={vi.fn(async () => null)}
        onRefresh={onRefresh}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: '采用提案' }));

    await waitFor(() => expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1));
    expect(vi.mocked(adoptBlueprintDraft).mock.calls[0]![0]).toBe('alpha');
    expect(vi.mocked(adoptBlueprintDraft).mock.calls[0]![1]).toMatchObject({
      draft_id: 'draft_ai_1',
      expected_draft_revision: 1,
      expected_current_hash: 'hash_1',
      expected_adopted_revision_id: 'rev_1',
    });
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('提案已采用；当前蓝图已更新。')).toBeTruthy();
  });

  it('keeps a failed compare-and-swap visible without treating the proposal as adopted', async () => {
    vi.mocked(adoptBlueprintDraft).mockResolvedValue({
      kind: 'conflict', code: 'blueprint_stale', message: '当前蓝图已变化；请刷新后重新比较再采用。',
    });
    const onRefresh = vi.fn();
    render(
      <BlueprintProposalReview
        projectId="alpha"
        scopeKey="book"
        current={current}
        onCopyToEdit={vi.fn(async () => null)}
        onRefresh={onRefresh}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: '采用提案' }));

    expect(await screen.findByText(/采用未完成：当前蓝图已变化/)).toBeTruthy();
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  it('blocks repeating an adoption with unknown outcome until the author refreshes', async () => {
    vi.mocked(adoptBlueprintDraft).mockResolvedValue({ kind: 'unknown', detail: 'network' });
    renderReview();

    fireEvent.click(await screen.findByRole('button', { name: '采用提案' }));

    const blocked = await screen.findByRole('button', { name: '先核对结果' });
    expect(blocked).toHaveProperty('disabled', true);
    expect(await screen.findByText(/采用结果未知/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '刷新' }));

    expect(await screen.findByRole('button', { name: '采用提案' })).toBeTruthy();
    expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1);
  });

  it('refuses to copy while the author has unsaved local edits', async () => {
    const onCopyToEdit = vi.fn(async () => '本地还有未保存的蓝图修改；先保存或放弃，再把提案复制成手工副本。');
    renderReview(onCopyToEdit);

    fireEvent.click(await screen.findByRole('button', { name: '以此提案编辑' }));

    expect(await screen.findByText(/本地还有未保存的蓝图修改/)).toBeTruthy();
  });

  it('rejects a proposal with its revision and keeps the current untouched', async () => {
    vi.mocked(rejectBlueprintProposal).mockResolvedValue({
      kind: 'ok', value: { draft_id: 'draft_ai_1', status: 'rejected', revision: 2 },
    });
    renderReview();

    fireEvent.click(await screen.findByRole('button', { name: '拒绝提案' }));

    await waitFor(() => expect(rejectBlueprintProposal).toHaveBeenCalledTimes(1));
    expect(vi.mocked(rejectBlueprintProposal).mock.calls[0]![2]).toMatchObject({
      expected_draft_revision: 1,
    });
    expect(await screen.findByText(/提案已拒绝/)).toBeTruthy();
  });

  it('names stale proposals instead of presenting them as current', async () => {
    vi.mocked(fetchBlueprintDrafts).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        scope_key: 'book',
        items: [proposal({ freshness: { state: 'stale', reason: '基础版本已变化' } })],
        next_cursor: null,
        has_more: false,
      },
    });
    renderReview();

    expect(await screen.findByText('基础版本已变化')).toBeTruthy();
  });
});

it('聊天深链读取指定草案内容，打开不产生采用请求', async () => {
  vi.mocked(fetchBlueprintDraft).mockResolvedValue({
    kind: 'ok', value: { ...proposal(), content: { ...current.content, kind: 'book', premise: '旧物里的最后一句话' } as BlueprintCurrent['content'], dependency: {} },
  });
  render(<BlueprintProposalReview projectId="alpha" scopeKey="book" current={current}
    targetDraftId="draft_ai_1" onCopyToEdit={vi.fn(async () => null)} onRefresh={vi.fn()} />);
  expect(await screen.findByText('旧物里的最后一句话')).toBeTruthy();
  expect(adoptBlueprintDraft).not.toHaveBeenCalled();
});

it('指定草案来自其他作用域时拒绝显示，不按列表第一份代替', async () => {
  vi.mocked(fetchBlueprintDraft).mockResolvedValue({
    kind: 'ok', value: { ...proposal(), scope_key: 'chapter:other', content: current.content, dependency: {} },
  });
  render(<BlueprintProposalReview projectId="alpha" scopeKey="book" current={current}
    targetDraftId="draft_ai_1" onCopyToEdit={vi.fn(async () => null)} onRefresh={vi.fn()} />);
  expect(await screen.findByText(/无法定位所选蓝图草案/)).toBeTruthy();
  expect(adoptBlueprintDraft).not.toHaveBeenCalled();
});

it('作者采用指定草案后重新核对预览，不继续显示尚未采用', async () => {
  const detail = { ...proposal(), content: current.content, dependency: {} };
  vi.mocked(fetchBlueprintDraft).mockResolvedValueOnce({ kind: 'ok', value: detail })
    .mockResolvedValue({ kind: 'ok', value: { ...detail, status: 'adopted' } });
  const view = render(<BlueprintProposalReview projectId="alpha" scopeKey="book" current={current}
    targetDraftId="draft_ai_1" onCopyToEdit={vi.fn(async () => null)} onRefresh={vi.fn()} />);
  await screen.findByText('以下是所选草案，尚未采用。');
  view.rerender(<BlueprintProposalReview projectId="alpha" scopeKey="book"
    current={{ ...current, adopted_revision_id: 'new-revision' }} targetDraftId="draft_ai_1"
    onCopyToEdit={vi.fn(async () => null)} onRefresh={vi.fn()} />);
  expect(await screen.findByText('这份草案已处理，请核对当前采用版本。')).toBeTruthy();
});

it('显式草案深链将焦点交给实际预览，方便键盘继续审阅', async () => {
  vi.mocked(fetchBlueprintDraft).mockResolvedValue({
    kind: 'ok', value: { ...proposal(), content: current.content, dependency: {} },
  });
  render(<BlueprintProposalReview projectId="alpha" scopeKey="book" current={current}
    targetDraftId="draft_ai_1" onCopyToEdit={vi.fn(async () => null)} onRefresh={vi.fn()} />);
  await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('selected-blueprint-proposal')));
});

it('草案详情迟到时不打断作者已经开始的编辑', async () => {
  let resolve!: (value: Awaited<ReturnType<typeof fetchBlueprintDraft>>) => void;
  vi.mocked(fetchBlueprintDraft).mockImplementation(() => new Promise(r => { resolve = r; }));
  render(<><input aria-label="作者正在编辑" /><BlueprintProposalReview projectId="alpha" scopeKey="book" current={current}
    targetDraftId="draft_ai_1" onCopyToEdit={vi.fn(async () => null)} onRefresh={vi.fn()} /></>);
  const input = screen.getByRole('textbox', { name: '作者正在编辑' });
  input.focus();
  fireEvent.input(input, { target: { value: '这句话还没写完' } });
  resolve({ kind: 'ok', value: { ...proposal(), content: current.content, dependency: {} } });
  await screen.findByTestId('selected-blueprint-proposal');
  expect(document.activeElement).toBe(input);
});
