import { act, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createCommit, fetchCommitDiff, fetchCommitPage, restoreCommit } from '../../services/history';
import {
  adoptBlueprintDraft,
  fetchBlueprintChapters,
  fetchBlueprintCurrent,
  fetchBlueprintDraft,
  fetchBlueprintHistory,
  fetchBlueprintRevision,
  rejectBlueprintProposal,
  restoreBlueprintRevision,
} from '../blueprint/services';
import { useBlueprintStore } from '../blueprint/state';
import { fetchPendingCanonProposals, fetchPendingProposals } from '../../services/version';
import { fetchChapters, fetchEntity } from '../../services/story';
import { useAgentStore } from '../../state/agent';
import { fetchChapterRevision, fetchChapterRevisions } from '../../services/version';
import { fetchDocumentTree, readDocument, saveDocument } from '../../services/documents';
import { useDocumentsStore } from '../../state/documents';
import { useChapterReadVersions } from '../../state/chapterReadVersions';
import { useStoryStore } from '../../state/story';
import { recoveryStore } from '../../services/recovery';
import { useEditorDrafts, blueprintEditorIdentity } from '../blueprint/editorDrafts';
import { VersionWorkspace } from './VersionWorkspace';

vi.mock('../../services/history', () => ({
  fetchCommitPage: vi.fn(),
  fetchCommitDiff: vi.fn(),
  createCommit: vi.fn(),
  restoreCommit: vi.fn(),
  createCommitTag: vi.fn(),
  deleteCommitTag: vi.fn(),
}));

vi.mock('../../services/story', () => ({
  fetchChapters: vi.fn(async () => ({ kind: 'ok', chapters: [] })),
  fetchStoryPositions: vi.fn(async () => ({ kind: 'ok', positions: [], hasMore: false })),
  fetchEntities: vi.fn(async () => ({
    kind: 'ok',
    entities: [
      { id: 'ent_31b2f41419984561915436e15298a18d', name: '顾宁' },
      { id: 'ent_6e5fed27d0c34a6ab78488ff78f71d66', name: '玉佩' },
    ],
    options: [],
  })),
  fetchEntity: vi.fn(async () => ({ kind: 'not-found' })),
}));

vi.mock('../../services/storyMaterialWorkflows', () => ({
  listStoryMaterialWorkflows: vi.fn(async () => ({ kind: 'ok', value: [] })),
  fetchStoryMaterialWorkflow: vi.fn(),
  fetchStoryMaterialWorkflowBatch: vi.fn(),
  createStoryMaterialWorkflow: vi.fn(),
  updateStoryMaterialWorkflowBatch: vi.fn(),
}));

vi.mock('../../services/version', () => ({
  fetchChapterRevisions: vi.fn(async () => ({ kind: 'ok', revisions: [] })),
  fetchChapterRevision: vi.fn(async () => ({ kind: 'not-found' })),
  fetchPendingProposals: vi.fn(async () => ({ kind: 'ok', proposals: [] })),
  fetchPendingCanonProposals: vi.fn(async () => ({ kind: 'ok', proposals: [] })),
}));

vi.mock('../../services/documents', () => ({
  fetchDocumentTree: vi.fn(async () => ({ kind: 'ok', notes: {}, documents: [] })),
  readDocument: vi.fn(async () => ({ kind: 'failed', detail: 'not used' })),
  saveDocument: vi.fn(async () => ({ kind: 'failed', detail: 'not used' })),
}));

vi.mock('../blueprint/services', () => ({
  fetchBlueprintChapters: vi.fn(async () => ({ kind: 'ok', value: { items: [], next_cursor: null, has_more: false } })),
  fetchBlueprintCurrent: vi.fn(async () => ({ kind: 'not-found' })),
  fetchBlueprintHistory: vi.fn(async () => ({ kind: 'ok', value: { items: [], next_cursor: null, has_more: false } })),
  fetchBlueprintRevision: vi.fn(async () => ({ kind: 'not-found' })),
  restoreBlueprintRevision: vi.fn(async () => ({ kind: 'unknown', detail: 'not used' })),
  fetchBlueprintDraft: vi.fn(async () => ({ kind: 'ok', value: { content: {} } })),
  adoptBlueprintDraft: vi.fn(async () => ({ kind: 'ok', value: {} })),
  rejectBlueprintProposal: vi.fn(async () => ({ kind: 'ok', value: {} })),
}));

const commit = {
  id: 'commit_aaaaaaaaaaaa',
  project_id: 'alpha',
  message: '玉佩线进度同步至第十章',
  author: '作者',
  parent_id: null,
  created_at: '2026-12-11T09:12:00+00:00',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchCommitPage).mockResolvedValue({
    kind: 'ok',
    page: { commits: [commit], nextCursor: null, hasMore: false, tags: [] },
  } as never);
  vi.mocked(fetchCommitDiff).mockResolvedValue({
    kind: 'ok',
    diff: {
      baseCommitId: commit.id,
      targetCommitId: null,
      projectChanged: false,
      collections: [
        {
          name: 'entities',
          added: 1,
          removed: 0,
          changed: 0,
          sample: ['entity_1'],
          items: { added: [{ id: 'entity_1', name: '小满' }], removed: [], changed: [] },
        },
      ],
    },
  } as never);
});

describe('version workspace', () => {
  it('shows an actionable empty state when there are no canon commits', async () => {
    vi.mocked(fetchCommitPage).mockResolvedValueOnce({
      kind: 'ok',
      page: { commits: [], nextCursor: null, hasMore: false, tags: [] },
    } as never);
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
    expect(await screen.findByRole('region', { name: '设定版本说明' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: '还没有保存过设定版本' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '保存第一个版本' }));
    expect(document.activeElement).toBe(screen.getByRole('textbox', { name: '本版说明' }));
  });

  it('shows the three tabs and the commit timeline', async () => {
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    expect(screen.getByTestId('version-tab-canon')).toBeTruthy();
    expect(screen.getByTestId('version-tab-prose')).toBeTruthy();
    expect(screen.getByTestId('version-tab-blueprint')).toBeTruthy();

    await waitFor(() => expect(screen.getByTestId('version-commit-row')).toBeTruthy());
    expect(screen.getAllByText('玉佩线进度同步至第十章').length).toBeGreaterThan(0);
  });

  it('renders the diff items, not just counts', async () => {
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    await waitFor(() => expect(screen.getByTestId('version-collection-entities')).toBeTruthy());
    expect(screen.getByText('小满')).toBeTruthy();
    expect(screen.getByText('1 新增 · 0 删除 · 0 修改')).toBeTruthy();
  });

  it('shows the sentence the author wrote, not the agent-operation id', async () => {
    vi.mocked(fetchCommitPage).mockResolvedValueOnce({
      kind: 'ok',
      page: {
        commits: [{
          ...commit,
          message:
            '第5条收尾：坑口不再掏出玉佩，改为隔着衣襟按实 '
            + '[agent-operation:agent_session_8396be71694f46cfbb819a6fa6590ec9:agent_turn_6ceb6e365f96447a89e7fe3343dc1b45]',
        }],
        nextCursor: null,
        hasMore: false,
        tags: [],
      },
    } as never);

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    const row = await screen.findByTestId('version-commit-row');
    expect(row.textContent).toContain('第5条收尾');
    expect(row.textContent).not.toContain('agent-operation');
    // 提交短号不再挂在每条下面：那一行只回答"谁、什么时候"。
    expect(row.textContent).not.toContain('aaaaaaaa');
    expect(screen.queryByText(/agent-operation/)).toBeNull();
  });
});

describe('controlled app link targeting', () => {
  const pending = (id: string, label: string) => ({
    id,
    scope_key: 'book',
    scope_kind: 'book' as const,
    scope_label: label,
    chapter_id: null,
    revision: 1,
    origin: 'ai',
    status: 'proposed',
    content_hash: 'h1',
    base_content_hash: 'h0',
    base_adopted_revision_id: null,
    source: { kind: 'agent_tool_call', id: 'call_1' },
    freshness: { state: 'fresh' },
    created_at: '2026-12-21T09:43:00+00:00',
    updated_at: '2026-12-21T09:43:00+00:00',
  });

  beforeEach(async () => {
    useAgentStore.setState({ sessions: [] });
    useBlueprintStore.getState().reset();
    useEditorDrafts.getState().reset();
    for (const row of await recoveryStore.list('alpha')) await recoveryStore.remove('alpha', row.documentId);
    vi.mocked(fetchPendingProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [pending('bp-1', '第一版全书蓝图'), pending('bp-2', '第二版全书蓝图')],
    } as never);
    vi.mocked(fetchBlueprintDraft).mockImplementation(async (_project, id) => ({
      kind: 'ok',
      value: {
        ...pending(id, id), base_book_revision_id: null,
        content: { kind: 'book', premise: id === 'bp-1' ? '新前提' : '另一种前提' },
      },
    } as never));
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha', scope: { kind: 'book' }, target_ref: { scope_key: 'book', book_revision_id: null },
        content: { kind: 'book', premise: '旧前提' },
        content_hash: 'h0',
        adopted_revision_id: null,
      },
    } as never);
  });

  it('blocks proposal adoption from version management while this scope has unsaved author text', async () => {
    const identity = blueprintEditorIdentity('alpha', 'book');
    useEditorDrafts.getState().seed(identity, {
      content: { kind:'book', premise:'手写稿' } as never, baseContent:{kind:'book',premise:''} as never,
      baseAdoptedRevisionId:null, baseContentHash:'h0',
    });
    vi.mocked(adoptBlueprintDraft).mockResolvedValue({kind:'unknown',detail:'network'});
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onClose={vi.fn()} />);
    await screen.findByTestId('version-proposal-diff');
    fireEvent.click(screen.getByRole('button', { name: '采用这一版' }));
    expect(await screen.findByText(/先保存.*手稿/)).toBeTruthy();
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('never copies or decides on the previous proposal while the next detail is loading', async () => {
    const open = vi.fn();
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onOpenBlueprint={open} onClose={vi.fn()} />);
    expect((await screen.findByTestId('version-proposal-diff')).textContent).toContain('新前提');
    let finish!: () => void;
    vi.mocked(fetchBlueprintDraft).mockImplementationOnce(async () => new Promise(resolve => {
      finish = () => resolve({ kind: 'ok', value: {
        ...pending('bp-2', '第二版'), base_book_revision_id: null,
        content: { kind: 'book', premise: '另一种前提' },
      } } as never);
    }));
    fireEvent.click(screen.getAllByTestId('version-proposal-row')[1]);
    expect(screen.queryByTestId('version-proposal-diff')).toBeNull();
    for (const name of ['以此提案编辑', '采用这一版', '驳回']) {
      const button = screen.getByRole('button', { name }) as HTMLButtonElement;
      expect(button.disabled).toBe(true);
      fireEvent.click(button);
    }
    expect(open).not.toHaveBeenCalled();
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
    expect(rejectBlueprintProposal).not.toHaveBeenCalled();
    await act(async () => finish());
    expect((await screen.findByTestId('version-proposal-diff')).textContent).toContain('另一种前提');
    fireEvent.click(screen.getByRole('button', { name: '以此提案编辑' }));
    expect(useBlueprintStore.getState().copyRequest).toMatchObject({
      projectId: 'alpha', scopeKey: 'book', content: { premise: '另一种前提' },
      basis: { baseContentHash: 'h0', baseAdoptedRevisionId: null, baseBookRevisionId: null },
    });
  });

  it('提案收到正确的采用回执才让剧情图重读承接', async () => {
    const { result } = renderHook(() => useChapterWorkflowChanges('alpha', 'plot'));
    vi.mocked(adoptBlueprintDraft).mockImplementationOnce(async (project_id, { operation_id, draft_id }) => ({
      kind: 'ok', value: {
        project_id, operation_id, scope_key: 'book', revision_id: 'next', content_hash: 'h1',
        adopted_from_draft_id: draft_id,
      },
    }));
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onClose={vi.fn()} />);
    await screen.findByTestId('version-proposal-diff');
    fireEvent.click(screen.getByRole('button', { name: '采用这一版' }));
    await screen.findByText(/已采用这一版蓝图/);
    await waitFor(() => expect(result.current[0]).toBe(1));
  });

  it('does not report success for a receipt that refers to a different proposal', async () => {
    const { result } = renderHook(() => useChapterWorkflowChanges('alpha', 'plot'));
    vi.mocked(adoptBlueprintDraft).mockImplementationOnce(async (project_id, { operation_id }) => ({
      kind: 'ok', value: {
        project_id, operation_id, scope_key: 'book', revision_id: 'next', content_hash: 'h1',
        adopted_from_draft_id: 'bp-2',
      },
    }));
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onClose={vi.fn()} />);
    await screen.findByTestId('version-proposal-diff');
    fireEvent.click(screen.getByRole('button', { name: '采用这一版' }));
    expect(await screen.findByText(/结果待核对/)).toBeTruthy();
    expect(screen.queryByText(/已采用这一版蓝图/)).toBeNull();
    expect(result.current[0]).toBe(0);
    fireEvent.click(screen.getByRole('button', { name: '采用这一版' }));
    expect(adoptBlueprintDraft).toHaveBeenCalledTimes(1);
  });

  it('isolates a late list and a mismatched proposal detail on project switch', async () => {
    let finish!: () => void;
    vi.mocked(fetchPendingProposals).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ kind: 'ok', proposals: [pending('bp-1', '旧作品')] });
    }));
    const open = vi.fn();
    const view = render(<VersionWorkspace projectId="old" initialTab="proposals" onOpenBlueprint={open} onClose={vi.fn()} />);
    vi.mocked(fetchBlueprintDraft).mockResolvedValueOnce({ kind: 'ok', value: {
      ...pending('wrong', '另一篇'), content: { kind: 'book', premise: '不应显示' },
    } } as never);
    view.rerender(<VersionWorkspace projectId="alpha" initialTab="proposals" onOpenBlueprint={open} onClose={vi.fn()} />);
    await screen.findByText(/提案已变化|无法核对这份提案/);
    await act(async () => finish());
    expect(screen.queryByText('旧作品')).toBeNull();
    expect(screen.queryByTestId('version-proposal-diff')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '以此提案编辑' }));
    expect(open).not.toHaveBeenCalled();
  });

  it('will not use a current version returned for another project even with the same proposal id', async () => {
    vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({ kind: 'ok', value: {
      project_id: 'foreign', scope: { kind: 'book' }, target_ref: { scope_key: 'book', book_revision_id: null },
      content: { kind: 'book', premise: '其他项目' }, content_hash: 'h0', adopted_revision_id: null,
    } } as never);
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onOpenBlueprint={vi.fn()} onClose={vi.fn()} />);
    await screen.findByText(/提案已变化|无法核对这份提案/);
    expect(screen.queryByTestId('version-proposal-diff')).toBeNull();
    expect((screen.getByRole('button', { name: '采用这一版' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('adopts against the exact baseline the author compared, never a newer unread version', async () => {
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onClose={vi.fn()} />);
    await screen.findByTestId('version-proposal-diff');
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({ kind: 'ok', value: {
      project_id: 'alpha', content_hash: 'unread', adopted_revision_id: 'new',
    } } as never);
    vi.mocked(adoptBlueprintDraft).mockResolvedValueOnce({ kind: 'conflict', code: 'blueprint_stale', message: '请核对新版。' });
    fireEvent.click(screen.getByRole('button', { name: '采用这一版' }));
    await screen.findByText('请核对新版。');
    expect(adoptBlueprintDraft).toHaveBeenCalledWith('alpha', expect.objectContaining({
      draft_id: 'bp-1', expected_draft_revision: 1, expected_current_hash: 'h0', expected_adopted_revision_id: null,
    }));
  });

  it('can copy a stale proposal for review but cannot adopt it directly', async () => {
    vi.mocked(fetchBlueprintDraft).mockResolvedValueOnce({ kind: 'ok', value: {
      ...pending('bp-1', '第一版'), base_book_revision_id: null, freshness: { state: 'stale' },
      content: { kind: 'book', premise: '旧方案' },
    } } as never);
    const open = vi.fn();
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onOpenBlueprint={open} onClose={vi.fn()} />);
    await screen.findByTestId('version-proposal-diff');
    expect((screen.getByRole('button', { name: '采用这一版' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '以此提案编辑' }));
    expect(open).toHaveBeenCalledWith('book');
    expect(useBlueprintStore.getState().copyRequest?.basis?.reviewRequired).toBe(true);
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('selects the requested proposal and switches tabs when navigationToken changes', async () => {
    const { rerender } = render(
      <VersionWorkspace
        projectId="alpha"
        initialTab="canon"
        initialProposalId="bp-2"
        navigationToken={1}
        onClose={() => {}}
      />,
    );
    rerender(
      <VersionWorkspace
        projectId="alpha"
        initialTab="proposals"
        initialProposalId="bp-2"
        navigationToken={2}
        onClose={() => {}}
      />,
    );
    await waitFor(() => {
      const rows = screen.getAllByTestId('version-proposal-row');
      expect(rows[1].getAttribute('aria-selected')).toBe('true');
    });
    expect(screen.getByTestId('version-tab-proposals').getAttribute('aria-selected')).toBe('true');
  });

  it('shows a gentle notice and falls back when the requested proposal is gone', async () => {
    render(
      <VersionWorkspace
        projectId="alpha"
        initialTab="proposals"
        initialProposalId="bp-gone"
        navigationToken={1}
        onClose={() => {}}
      />,
    );
    expect((await screen.findByTestId('proposal-target-notice')).textContent).toContain(
      '该提案已采用、已驳回或不存在于当前项目。',
    );
    const rows = screen.getAllByTestId('version-proposal-row');
    expect(rows[0].getAttribute('aria-selected')).toBe('true');
  });

  it('selects and highlights a targeted canon proposal with readable details', async () => {
    vi.mocked(fetchPendingCanonProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [{
        id: 'prop_canon_target',
        kind: 'entity_create',
        status: 'pending',
        source_revision: 'r1',
        created_at: '2026-12-20T00:00:00Z',
        updated_at: '2026-12-20T00:00:00Z',
        operation_id: 'sess_canon_op:turn:call',
        commit_message: '新增关键配角沈照',
        affected: { entity_name: '沈照', entity_kind: 'character' },
        after: { name: '沈照', summary: '擅长易容的医者' },
        risks: [{ code: 'timeline_check', message: '需确认首次出场章节' }],
        payload: { action: 'create' },
      }],
    } as never);
    useAgentStore.setState({ sessions: [{ id: 'sess_canon_op', title: '梳理配角' } as never] });
    render(
      <VersionWorkspace
        projectId="alpha"
        initialTab="proposals"
        initialProposalId="prop_canon_target"
        navigationToken={3}
        onClose={() => {}}
        onSelectTask={vi.fn()}
      />,
    );
    await waitFor(() => {
      const canonRow = screen.getByTestId('version-canon-proposal-row');
      expect(canonRow.getAttribute('aria-selected')).toBe('true');
      expect(canonRow.getAttribute('data-proposal-id')).toBe('prop_canon_target');
    });
    expect(screen.queryByTestId('proposal-target-notice')).toBeNull();
    const detail = await screen.findByTestId('version-canon-proposal-detail');
    expect(detail.textContent).toContain('新建设定');
    expect(detail.textContent).toContain('沈照');
    expect(detail.textContent).toContain('新增关键配角沈照');
    expect(detail.textContent).toContain('擅长易容的医者');
    expect(detail.textContent).toContain('需确认首次出场章节');
    expect(detail.textContent).toContain('前往对应对话确认');
  });

  it('switches from workflows sub-tab back to proposals when initialProposalId arrives', async () => {
    const { rerender } = render(
      <VersionWorkspace
        projectId="alpha"
        initialTab="proposals"
        onClose={() => {}}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '核对资料' }));
    expect(screen.queryByTestId('version-proposals')).toBeNull();

    rerender(
      <VersionWorkspace
        projectId="alpha"
        initialTab="proposals"
        initialProposalId="bp-2"
        navigationToken={9}
        onClose={() => {}}
      />,
    );
    await waitFor(() => {
      const rows = screen.getAllByTestId('version-proposal-row');
      expect(rows[1].getAttribute('aria-selected')).toBe('true');
    });
  });

  it('resolves a canon proposal owner from operation_id and hides the jump when the session is absent', async () => {
    vi.mocked(fetchPendingCanonProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [{
        id: 'prop_canon_op',
        kind: 'story_changeset',
        status: 'pending',
        source_revision: 'r1',
        created_at: '2026-12-20T00:00:00Z',
        updated_at: '2026-12-20T00:00:00Z',
        operation_id: 'sess_canon_op:turn:call',
        payload: {},
      }],
    } as never);
    useAgentStore.setState({ sessions: [{ id: 'sess_canon_op', title: '整理人物关系' } as never] });
    const { unmount } = render(
      <VersionWorkspace projectId="alpha" initialTab="proposals" onClose={() => {}} onSelectTask={vi.fn()} />,
    );
    expect(await screen.findByRole('button', { name: /前往对应对话确认/ })).toBeTruthy();
    unmount();

    useAgentStore.setState({ sessions: [] });
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onClose={() => {}} onSelectTask={vi.fn()} />);
    expect(await screen.findByText('在对话里确认')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /前往对应对话确认/ })).toBeNull();
  });

  it('hides the full-screen return button while docked', () => {
    render(<VersionWorkspace projectId="alpha" docked onClose={() => {}} />);
    expect(screen.queryByRole('button', { name: '返回工作区' })).toBeNull();
  });

  it('右栏保留读屏标题，四个版本标签单行排列且键盘焦点随选择移动', () => {
    render(<VersionWorkspace projectId="alpha" docked onClose={() => {}} />);
    expect(screen.getByRole('heading', { name: '版本管理' }).classList.contains('sr-only')).toBe(true);
    const list = screen.getByRole('tablist', { name: '版本管理视图' });
    expect(list.classList.contains('w-full')).toBe(true);
    const tabs = within(list).getAllByRole('tab');
    expect(tabs.map(tab => tab.textContent)).toEqual(['设定版本', '正文版本', '蓝图版本', '提案与盘点']);
    for (const tab of tabs) {
      expect(tab.classList.contains('whitespace-nowrap')).toBe(true);
      expect(tab.classList.contains('focus-visible:inset-ring-2')).toBe(true);
      expect(tab.querySelector('svg')?.classList.contains('hidden')).toBe(true);
    }
    tabs[0].focus();
    fireEvent.keyDown(tabs[0], { key: 'ArrowLeft' });
    expect(document.activeElement).toBe(tabs[3]);
    expect(tabs[3].getAttribute('aria-selected')).toBe('true');
    fireEvent.keyDown(tabs[3], { key: 'Home' });
    expect(document.activeElement).toBe(tabs[0]);
    expect(tabs.map(tab => tab.tabIndex)).toEqual([0, -1, -1, -1]);
  });
});

describe('blueprint tab', () => {
  it('asks the directory for at most 50 scopes', async () => {
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    fireEvent.click(screen.getByTestId('version-tab-blueprint'));

    await waitFor(() => expect(fetchBlueprintChapters).toHaveBeenCalled());
    const [, options] = vi.mocked(fetchBlueprintChapters).mock.calls[0];
    // 服务端把 limit 卡在 1..50；传 100 会被 422 拒掉，面板只会显示一句"读取失败"。
    expect(options?.limit).toBeLessThanOrEqual(50);
  });
});

describe('proposals tab', () => {
  it('renders a chapter blueprint proposal as readable fields and lists, not raw JSON', async () => {
    const before = {
      kind: 'chapter' as const,
      title: '第十章 借来的路',
      purpose: '旧目的',
      goals: [
        { id: 'g1', text: '旧目标' },
        { id: 'g2', text: '保留目标' },
      ],
      direction: '旧走向',
      outline: [{ id: 'o1', text: '旧提纲' }],
      conflict_and_emotion: '旧冲突',
      author_notes: '旧备注',
      pov_entity_id: 'ent_31b2f41419984561915436e15298a18d',
      participant_entity_ids: [],
      references: [],
      thread_plans: [{ thread_id: 'thread_a3178ca7bcb24a10901c84fd64ab275e', note: '旧故事线说明' }],
    };
    const after = {
      ...before,
      purpose: '新目的',
      goals: [
        { id: 'g1', text: '新目标' },
        { id: 'g2', text: '保留目标' },
      ],
      direction: '新走向',
      outline: [{ id: 'o1', text: '新提纲' }],
      conflict_and_emotion: '新冲突',
      author_notes: '新备注',
      pov_entity_id: null,
      thread_plans: [{ thread_id: 'thread_a3178ca7bcb24a10901c84fd64ab275e', note: '新故事线说明' }],
    };
    vi.mocked(fetchPendingProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [{
        id: 'draft_chapter',
        scope_key: 'chapter:c1',
        scope_kind: 'chapter',
        scope_label: '第十章 借来的路',
        chapter_id: 'c1',
        revision: 1,
        origin: 'ai',
        status: 'proposed',
        content_hash: 'h2',
        base_content_hash: 'h0',
        base_adopted_revision_id: null,
        source: { kind: 'agent_tool_call', id: 'call_2' },
        freshness: { state: 'fresh' },
        created_at: '2026-12-21T09:43:00+00:00',
        updated_at: '2026-12-21T09:43:00+00:00',
      }],
    } as never);
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        scope: { kind: 'chapter', chapter_id: 'c1' },
        content: before,
        adopted_revision_id: null,
        content_hash: 'h0',
        alignment: 'empty',
        chapter_revision_id: null,
        chapter_updated_at: null,
        target_ref: {
          chapter_id: 'c1',
          current_content_hash: 'h0',
          adopted_revision_id: null,
          book_revision_id: null,
          book_hash: '',
        },
        draft_source: null,
        diagnostics: [],
      },
    } as never);
    vi.mocked(fetchBlueprintDraft).mockResolvedValue({
      kind: 'ok',
      value: { id: 'draft_chapter', scope_key: 'chapter:c1', revision: 1, status: 'proposed', content_hash: 'h2', content: after },
    } as never);

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
    fireEvent.click(screen.getByTestId('version-tab-proposals'));
    await waitFor(() => expect(screen.getByTestId('version-proposal-diff')).toBeTruthy());
    const block = screen.getByTestId('version-proposal-diff');

    expect(block.textContent).toContain('本章目的');
    expect(block.textContent).toContain('本章目标');
    expect(block.textContent).toContain('本章大纲');
    expect(block.textContent).toContain('冲突与情绪要求');
    expect(block.textContent).toContain('作者备注');
    expect(block.textContent).toContain('视角人物');
    expect(block.textContent).toContain('故事线安排');
    expect(block.textContent).toContain('顾宁');
    expect(block.textContent).toContain('未指定');
    expect(block.textContent).toContain('旧目标');
    expect(block.textContent).toContain('新目标');
    expect(block.textContent).toContain('旧提纲');
    expect(block.textContent).toContain('新提纲');
    expect(block.textContent).toContain('旧故事线说明');
    expect(block.textContent).toContain('新故事线说明');
    expect(block.textContent).not.toContain('"goals"');
    expect(block.textContent).not.toContain('"outline"');
    expect(block.textContent).not.toContain('"thread_plans"');
    expect(block.textContent).not.toContain('ent_31b2f41419984561915436e15298a18d');
    expect(block.textContent).not.toContain('thread_a3178ca7bcb24a10901c84fd64ab275e');
  });

  it('lists pending proposals across scopes', async () => {
    vi.mocked(fetchPendingProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [
        {
          id: 'draft_book',
          scope_key: 'book',
          scope_kind: 'book',
          scope_label: '全书蓝图',
          chapter_id: null,
          revision: 1,
          origin: 'ai',
          status: 'proposed',
          content_hash: 'h1',
          base_content_hash: 'h0',
          base_adopted_revision_id: null,
          source: { kind: 'agent_tool_call', id: 'call_1' },
          freshness: { state: 'fresh' },
          created_at: '2026-12-11T06:35:41+00:00',
          updated_at: '2026-12-11T06:35:41+00:00',
        },
        {
          id: 'draft_chapter',
          scope_key: 'chapter:c1',
          scope_kind: 'chapter',
          scope_label: '第一章',
          chapter_id: 'c1',
          revision: 1,
          origin: 'ai',
          status: 'proposed',
          content_hash: 'h2',
          base_content_hash: 'h0',
          base_adopted_revision_id: null,
          source: { kind: 'agent_tool_call', id: 'call_2' },
          freshness: { state: 'fresh' },
          created_at: '2026-12-11T06:39:20+00:00',
          updated_at: '2026-12-11T06:39:20+00:00',
        },
      ],
    } as never);

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
    fireEvent.click(screen.getByTestId('version-tab-proposals'));

    await waitFor(() => expect(screen.getAllByTestId('version-proposal-row')).toHaveLength(2));
    expect(screen.getAllByText('全书蓝图').length).toBeGreaterThan(0);
    expect(screen.getAllByText('第一章').length).toBeGreaterThan(0);
  });
});

describe('copy proposal to edit', () => {
  it('hands the proposal content to the blueprint workspace instead of seeding it here', async () => {
    const onOpenBlueprint = vi.fn();
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        scope: { kind: 'book' },
        content: { kind: 'book', premise: '当前前提' },
        adopted_revision_id: null,
        content_hash: 'h0',
        alignment: 'empty',
        chapter_revision_id: null,
        chapter_updated_at: null,
        target_ref: { chapter_id: null, current_content_hash: 'h0', adopted_revision_id: null, book_revision_id: null, book_hash: '' },
        draft_source: null,
        diagnostics: [],
      },
    } as never);
    vi.mocked(fetchBlueprintDraft).mockResolvedValue({
      kind: 'ok',
      value: { id: 'draft_book', scope_key: 'book', revision: 1, status: 'proposed', content_hash: 'h1',
        content: { kind: 'book', premise: '提案前提' } },
    } as never);
    vi.mocked(fetchPendingProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [
        {
          id: 'draft_book',
          scope_key: 'book',
          scope_kind: 'book',
          scope_label: '全书蓝图',
          chapter_id: null,
          revision: 1,
          origin: 'ai',
          status: 'proposed',
          content_hash: 'h1',
          base_content_hash: 'h0',
          base_adopted_revision_id: null,
          source: null,
          freshness: { state: 'fresh' },
          created_at: '2026-12-11T06:35:41+00:00',
          updated_at: '2026-12-11T06:35:41+00:00',
        },
      ],
    } as never);

    render(
      <VersionWorkspace projectId="alpha" onClose={() => {}} onOpenBlueprint={onOpenBlueprint} />,
    );
    fireEvent.click(screen.getByTestId('version-tab-proposals'));
    await waitFor(() => expect(screen.getByTestId('version-proposal-row')).toBeTruthy());
    fireEvent.click(screen.getByTestId('version-proposal-row'));
    await waitFor(() => expect(screen.getByRole('button', { name: '以此提案编辑' })).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: '以此提案编辑' }));

    expect(onOpenBlueprint).toHaveBeenCalledWith('book');
    const request = useBlueprintStore.getState().copyRequest;
    expect(request?.scopeKey).toBe('book');
    expect((request?.content as { premise?: string }).premise).toBe('提案前提');
  });
});

describe('canon diff labels', () => {
  it('names the blueprint scope instead of printing a revision id', async () => {
    vi.mocked(fetchCommitDiff).mockResolvedValue({
      kind: 'ok',
      diff: {
        baseCommitId: 'commit_aaaaaaaaaaaa',
        targetCommitId: null,
        projectChanged: false,
        collections: [
          {
            name: 'blueprint_heads',
            added: 1,
            removed: 0,
            changed: 0,
            sample: ['blueprint_rev_33b72d44be0641b08bc351b049ff5aa5'],
            items: {
              added: [
                {
                  id: 'blueprint_rev_33b72d44be0641b08bc351b049ff5aa5',
                  scope_key: 'book',
                  chapter_id: null,
                  current_revision_id: 'blueprint_rev_33b72d44be0641b08bc351b049ff5aa5',
                },
              ],
              removed: [],
              changed: [],
            },
          },
        ],
      },
    } as never);

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    await waitFor(() => expect(screen.getByTestId('version-collection-blueprint_heads')).toBeTruthy());
    const block = screen.getByTestId('version-collection-blueprint_heads');
    expect(block.textContent).toContain('全书蓝图');
    expect(block.textContent).not.toContain('blueprint_rev_33b72d44be0641b08bc351b049ff5aa5');
  });
});

describe('canon diff words', () => {
  beforeEach(() => {
    vi.mocked(fetchCommitDiff).mockResolvedValue({
      kind: 'ok',
      diff: {
        baseCommitId: 'commit_aaaaaaaaaaaa',
        targetCommitId: null,
        projectChanged: false,
        collections: [
          {
            name: 'facts',
            added: 1,
            removed: 0,
            changed: 0,
            sample: ['fact_1'],
            items: {
              added: [
                {
                  id: 'fact_59a8ca10d8064167b66f648b73b0df45',
                  subject_entity_id: 'ent_31b2f41419984561915436e15298a18d',
                  predicate: '持有',
                  object_entity_id: 'ent_6e5fed27d0c34a6ab78488ff78f71d66',
                  status: 'active',
                },
              ],
              removed: [],
              changed: [],
            },
          },
          {
            name: 'job_events',
            added: 1,
            removed: 0,
            changed: 0,
            sample: ['event_1'],
            items: {
              added: [
                {
                  id: 'job_4b0c4e201e954421ac8b87e7cf73f984_evt_1',
                  job_id: 'job_4b0c4e201e954421ac8b87e7cf73f984',
                  event_type: 'queued',
                  seq: 1,
                },
              ],
              removed: [],
              changed: [],
            },
          },
        ],
      },
    } as never);
  });

  it('names the entity and predicate instead of the fact id', async () => {
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    await waitFor(() => expect(screen.getByTestId('version-collection-facts')).toBeTruthy());
    const block = screen.getByTestId('version-collection-facts');
    expect(block.textContent).toContain('顾宁');
    expect(block.textContent).toContain('持有');
    expect(block.textContent).toContain('玉佩');
    expect(block.textContent).not.toContain('ent_31b2f41419984561915436e15298a18d');
  });

  it('names the job event by its type, not by an id', async () => {
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    await waitFor(() => expect(screen.getByTestId('version-collection-job_events')).toBeTruthy());
    const block = screen.getByTestId('version-collection-job_events');
    expect(block.textContent).toContain('任务进度');
    expect(block.textContent).toContain('排队');
    expect(block.textContent).not.toContain('job_4b0c4e201e954421ac8b87e7cf73f984');
  });
});

describe('canon diff stays readable', () => {
  const chapterId = 'chapter_c13e4d1ca29742dfab26a589c4a9cfe9';
  const contractBefore = {
    goals: [
      { id: 'g1', text: '让「无名」变成一道规矩门槛。' },
      { id: 'g4', text: '白疤线再靠近一格。' },
    ],
    blueprint: {
      schema_version: 1,
      purpose: '接第五章末那句「有人在给他算日子」，先把矿坑这口的账改一遍。',
      direction: '第三人称限知，视角锁死顾宁。',
      outline: [{ id: 'o1', text: '重造役籍。' }],
      adopted_revision_id: 'blueprint_rev_e0c50cb9117c4162b486f8e7afd7adfe',
    },
    thread_plans: [{ note: '玉佩线本章不推进线索。', thread_id: 'thread_a3178ca7bcb24a10901c84fd64ab275e' }],
  };
  const contractAfter = {
    ...contractBefore,
    goals: [
      { id: 'g1', text: '让「无名」变成一道规矩门槛。' },
      { id: 'g4', text: '白疙线再靠近一格。' },
    ],
    blueprint: {
      ...contractBefore.blueprint,
      adopted_revision_id: 'blueprint_rev_33b72d44be0641b08bc351b049ff5aa5',
      thread_plans: [{ note: '【挂线修正】改挂白疙线。', thread_id: 'thread_7c312b8abfba410e824b6cd95472ddf1' }],
    },
  };

  beforeEach(() => {
    vi.mocked(fetchCommitDiff).mockResolvedValue({
      kind: 'ok',
      diff: {
        baseCommitId: 'commit_aaaaaaaaaaaa',
        targetCommitId: null,
        projectChanged: false,
        collections: [
          {
            name: 'chapters',
            added: 0,
            removed: 0,
            changed: 1,
            sample: [chapterId],
            items: {
              added: [],
              removed: [],
              changed: [
                {
                  id: chapterId,
                  before: {
                    id: chapterId,
                    title: '第六章 册上无名',
                    updated_at: '2026-12-11T04:46:05.669704+00:00',
                    contract: contractBefore,
                  },
                  after: {
                    id: chapterId,
                    title: '第六章 册上无名',
                    updated_at: '2026-12-11T09:12:52.416178+00:00',
                    contract: contractAfter,
                  },
                },
              ],
            },
          },
        ],
      },
    } as never);
  });

  it('never dumps a structured field as raw json', async () => {
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    await waitFor(() => expect(screen.getByTestId('version-collection-chapters')).toBeTruthy());
    const block = screen.getByTestId('version-collection-chapters');
    expect(block.textContent).not.toContain('"goals"');
    expect(block.textContent).not.toContain('schema_version');
  });

  it('formats timestamps instead of printing iso strings', async () => {
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    await waitFor(() => expect(screen.getByTestId('version-collection-chapters')).toBeTruthy());
    const block = screen.getByTestId('version-collection-chapters');
    expect(block.textContent).toContain('2026-12-11');
    expect(block.textContent).not.toContain('T04:46:05.669704');
  });
});

describe('canon diff deep changes', () => {
  it('says which goal was rewritten instead of printing the whole contract', async () => {
    const chapterId = 'chapter_c13e4d1ca29742dfab26a589c4a9cfe9';
    const beforeContract = {
      goals: [{ id: 'g4', text: '白疤线再靠近一格。' }],
      blueprint: { adopted_revision_id: 'blueprint_rev_e0c50cb9117c4162b486f8e7afd7adfe' },
    };
    const afterContract = {
      goals: [{ id: 'g4', text: '白疱线再靠近一格。' }],
      blueprint: { adopted_revision_id: 'blueprint_rev_33b72d44be0641b08bc351b049ff5aa5' },
    };
    vi.mocked(fetchCommitDiff).mockResolvedValue({
      kind: 'ok',
      diff: {
        baseCommitId: 'commit_aaaaaaaaaaaa',
        targetCommitId: null,
        projectChanged: false,
        collections: [
          {
            name: 'chapters',
            added: 0,
            removed: 0,
            changed: 1,
            sample: [chapterId],
            items: {
              added: [],
              removed: [],
              changed: [
                { id: chapterId, before: { id: chapterId, contract: beforeContract }, after: { id: chapterId, contract: afterContract } },
              ],
            },
          },
        ],
      },
    } as never);

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    await waitFor(() => expect(screen.getByTestId('version-collection-chapters')).toBeTruthy());
    const block = screen.getByTestId('version-collection-chapters');
    expect(block.textContent).toContain('白疤线再靠近一格');
    expect(block.textContent).toContain('白疱线再靠近一格');
    expect(block.textContent).toContain('采用版本');
    expect(block.textContent).not.toContain('{"goals"');
  });

  it('refuses prose restore when the open document has unsaved dirty edits', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: [
        {
          id: 'ch1',
          chapter_number: 1,
          title: '第一章',
          note_path: 'chapters/ch1.md',
          current_revision_id: 'rev_2',
        } as never,
      ],
    });
    vi.mocked(fetchChapterRevisions).mockResolvedValue({
      kind: 'ok',
      revisions: [{ id: 'rev_1', revision_number: 1, created_at: '2026-12-11T09:00:00+00:00', note: '旧版' } as never],
    });
    vi.mocked(fetchChapterRevision).mockResolvedValue({
      kind: 'ok',
      revision: { id: 'rev_1', revision_number: 1, created_at: '2026-12-11T09:00:00+00:00', content: '旧版正文' } as never,
    });
    useDocumentsStore.setState({
      openDocuments: [{ documentId: 'doc_1', path: 'chapters/ch1.md', dirty: true } as never],
      saveStates: {},
      syncHolds: {},
    });

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
    fireEvent.click(screen.getByTestId('version-tab-prose'));
    await waitFor(() =>
      expect((screen.getByRole('button', { name: '恢复整章正文' }) as HTMLButtonElement).disabled).toBe(false),
    );
    fireEvent.click(screen.getByRole('button', { name: '恢复整章正文' }));

    await waitFor(() => expect(screen.getByText(/未保存的修改/)).toBeTruthy());
    expect(saveDocument).not.toHaveBeenCalled();
    useDocumentsStore.setState({ openDocuments: [] });
  });

  it('copies only the selected, verified history revision for comparison without applying it', async () => {
    useBlueprintStore.getState().reset();
    const open = vi.fn();
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok', value: { items: [], next_cursor: null, has_more: false },
    });
    const revisions = ['bp_rev_1', 'bp_rev_2'].map(id => ({
      id, scope_key:'book',content_hash:'hash-' + id, adopted_at:'2026-12-11T09:00:00Z',
    }));
    vi.mocked(fetchBlueprintHistory).mockResolvedValue({
      kind:'ok',value:{project_id:'alpha',scope_key:'book',items:revisions,next_cursor:null,has_more:false},
    } as never);
    vi.mocked(fetchBlueprintRevision).mockResolvedValueOnce({
      kind:'ok',value:{...revisions[0],content:{kind:'book',premise:'最早的想法'}},
    } as never);
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind:'ok',value:{project_id:'alpha',scope:{kind:'book'},content_hash:'now',adopted_revision_id:'latest',
        target_ref:{scope_key:'book',book_revision_id:'latest'},content:{kind:'book',premise:'当前想法'}},
    } as never);

    render(<VersionWorkspace projectId="alpha" initialTab="blueprint" onOpenBlueprint={open} onClose={vi.fn()} />);
    await screen.findByText('最早的想法');
    fireEvent.click(screen.getByRole('button', { name:'从这版另起草稿' }));
    await screen.findByRole('dialog');
    expect(document.activeElement?.textContent).toBe('取消');
    fireEvent.click(screen.getByRole('button',{name:'取消'}));
    expect(open).not.toHaveBeenCalled();
    expect(useBlueprintStore.getState().copyRequest).toBeNull();

    let finish!: () => void;
    vi.mocked(fetchBlueprintRevision).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({kind:'ok', value:{...revisions[1],content:{kind:'book',premise:'想留的原句'}}} as never);
    }));
    fireEvent.click(within(screen.getByTestId('version-blueprint-revisions')).getAllByRole('option')[1]);
    expect(screen.queryByText('最早的想法')).toBeNull();
    expect((screen.getByRole('button',{name:'从这版另起草稿'}) as HTMLButtonElement).disabled).toBe(true);
    await act(async () => finish());
    fireEvent.click(screen.getByRole('button',{name:'从这版另起草稿'}));
    fireEvent.click(await screen.findByRole('button',{name:'复制到手稿'}));
    expect(open).toHaveBeenCalledWith('book');
    expect(useBlueprintStore.getState().copyRequest).toMatchObject({
      projectId:'alpha',scopeKey:'book',content:{kind:'book',premise:'想留的原句'},
      basis:{baseContentHash:'now',baseAdoptedRevisionId:'latest',source:'history'},
    });
    expect(restoreBlueprintRevision).not.toHaveBeenCalled();
    expect(adoptBlueprintDraft).not.toHaveBeenCalled();
  });

  it('requires confirmation before canon rollback, cancels cleanly, and refreshes stores + event on confirm', async () => {
    vi.mocked(restoreCommit).mockResolvedValue({
      kind: 'ok',
      commit: { ...commit, id: 'commit_restored', message: '回退到 玉佩线进度同步至第十章' },
    } as never);
    const storyLoadSpy = vi.spyOn(useStoryStore.getState(), 'load').mockResolvedValue();
    const bpLoadCurrentSpy = vi.spyOn(useBlueprintStore.getState(), 'loadCurrent').mockResolvedValue();
    const bpLoadChaptersSpy = vi.spyOn(useBlueprintStore.getState(), 'loadChapters').mockResolvedValue([]);
    useStoryStore.setState({ projectId: 'alpha' });
    useBlueprintStore.setState({ projectId: 'alpha', scopeKey: 'book' });
    const eventSpy = vi.fn();
    window.addEventListener('storyide:story-changed', eventSpy);

    try {
      render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
      await waitFor(() => expect(screen.getByRole('button', { name: '确认恢复设定' })).toBeTruthy());

      fireEvent.click(screen.getByRole('button', { name: '确认恢复设定' }));
      await screen.findByRole('dialog');
      expect(screen.getByRole('dialog').textContent).toContain('章节标题、状态、视角和出场人物');
      expect(screen.getByRole('dialog').textContent).toContain('正文不会改变');
      expect(document.activeElement?.textContent).toBe('取消');
      fireEvent.click(screen.getByRole('button', { name: '取消' }));
      expect(restoreCommit).not.toHaveBeenCalled();

      fireEvent.click(screen.getByRole('button', { name: '确认恢复设定' }));
      await screen.findByRole('dialog');
      fireEvent.click(screen.getByRole('button', { name: '确认恢复' }));
      await waitFor(() => expect(restoreCommit).toHaveBeenCalledWith('alpha', commit.id));
      await waitFor(() => expect(storyLoadSpy).toHaveBeenCalledWith('alpha'));
      expect(bpLoadChaptersSpy).toHaveBeenCalledWith('alpha', null);
      expect(bpLoadCurrentSpy).toHaveBeenCalledWith('alpha', 'book');
      expect(eventSpy).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener('storyide:story-changed', eventSpy);
      storyLoadSpy.mockRestore();
      bpLoadCurrentSpy.mockRestore();
      bpLoadChaptersSpy.mockRestore();
    }
  });

  it('requires confirmation before prose restore and reloads clean open doc + invalidates chapterReadVersions', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: [
        {
          id: 'ch1',
          chapter_number: 1,
          title: '第一章',
          note_path: 'chapters/ch1.md',
          current_revision_id: 'rev_2',
        } as never,
      ],
    });
    vi.mocked(fetchChapterRevisions).mockResolvedValue({
      kind: 'ok',
      revisions: [{ id: 'rev_1', revision_number: 1, created_at: '2026-12-11T09:00:00+00:00', note: '旧版' } as never],
    });
    vi.mocked(fetchChapterRevision).mockResolvedValue({
      kind: 'ok',
      revision: { id: 'rev_1', revision_number: 1, created_at: '2026-12-11T09:00:00+00:00', content: '旧版正文' } as never,
    });
    vi.mocked(fetchDocumentTree).mockResolvedValue({
      kind: 'ok',
      notes: {},
      documents: [{ document_id: 'doc_1', path: 'chapters/ch1.md' }],
    } as never);
    vi.mocked(readDocument).mockResolvedValue({
      kind: 'ok',
      content: '当前正文',
      fingerprint: 'fp_old',
    } as never);
    vi.mocked(saveDocument).mockResolvedValue({
      kind: 'ok',
      fingerprint: 'fp_new',
    } as never);
    useDocumentsStore.setState({
      openDocuments: [{
        documentId: 'doc_1',
        path: 'chapters/ch1.md',
        title: 'ch1.md',
        content: '当前正文',
        draft: '当前正文',
        baseContent: '当前正文',
        baseFingerprint: 'fp_old',
        dirty: false,
        revision: 1,
        localChanges: { base: '当前正文', ops: [] },
      } as never],
      saveStates: {},
      syncHolds: {},
    });
    useChapterReadVersions.getState().reset();
    const epochBefore = useChapterReadVersions.getState().epochFor({ projectId: 'alpha', chapterId: 'ch1' });

    try {
      render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
      fireEvent.click(screen.getByTestId('version-tab-prose'));
      await waitFor(() =>
        expect((screen.getByRole('button', { name: '恢复整章正文' }) as HTMLButtonElement).disabled).toBe(false),
      );

      fireEvent.click(screen.getByRole('button', { name: '恢复整章正文' }));
      await screen.findByRole('dialog');
      expect(document.activeElement?.textContent).toBe('取消');
      fireEvent.click(screen.getByRole('button', { name: '取消' }));
      expect(saveDocument).not.toHaveBeenCalled();

      fireEvent.click(screen.getByRole('button', { name: '恢复整章正文' }));
      await screen.findByRole('dialog');
      fireEvent.click(screen.getByRole('button', { name: '确认恢复正文' }));
      await waitFor(() => expect(screen.getByText('已恢复这一版正文，并新增一条修订记录。')).toBeTruthy());

      const reloaded = useDocumentsStore.getState().openDocuments.find((row) => row.documentId === 'doc_1');
      expect(reloaded?.content).toBe('旧版正文');
      expect(reloaded?.baseFingerprint).toBe('fp_new');
      expect(useChapterReadVersions.getState().epochFor({ projectId: 'alpha', chapterId: 'ch1' })).toBeGreaterThan(epochBefore);
    } finally {
      useDocumentsStore.setState({ openDocuments: [] });
    }
  });

  it('supports ArrowRight keyboard navigation across tabs', async () => {
    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
    const canonTab = screen.getByTestId('version-tab-canon');
    canonTab.focus();
    fireEvent.keyDown(canonTab, { key: 'ArrowRight' });

    await waitFor(() => expect(screen.getByTestId('version-prose')).toBeTruthy());
    expect(screen.getByTestId('version-tab-prose').getAttribute('aria-selected')).toBe('true');
  });

  it('allows creating a manual canon checkpoint directly in CanonTab', async () => {
    vi.mocked(createCommit).mockResolvedValue({
      kind: 'ok',
      row: {
        id: 'commit_manual_1',
        project_id: 'alpha',
        message: '定稿前手工快照',
        author: '作者',
        parent_id: commit.id,
        created_at: '2026-12-22T09:00:00+00:00',
      },
    });

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);

    const input = await screen.findByLabelText('本版说明');
    fireEvent.change(input, { target: { value: '定稿前手工快照' } });
    fireEvent.click(screen.getByRole('button', { name: '存为新版本' }));

    await waitFor(() => expect(createCommit).toHaveBeenCalledWith('alpha', '定稿前手工快照'));
  });

  it('exposes material inventory workflows inside ProposalsTab', async () => {
    render(<VersionWorkspace projectId="alpha" initialTab="proposals" onClose={() => {}} />);

    const workflowToggle = await screen.findByRole('button', { name: '核对资料' });
    fireEvent.click(workflowToggle);

    expect(await screen.findByRole('region', { name: '资料核对与同步' })).toBeTruthy();
  });

  it('filters displayed canon commits when searching commit messages (W2C-T4)', async () => {
    vi.mocked(fetchCommitPage).mockResolvedValue({
      kind: 'ok',
      page: {
        commits: [
          commit,
          { ...commit, id: 'commit_bbbbbbbbbbbb', message: '北海风波定稿' },
        ],
        nextCursor: null,
        hasMore: false,
        tags: [],
      },
    } as never);

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
    await screen.findAllByText('玉佩线进度同步至第十章');
    expect(screen.getAllByTestId('version-commit-row')).toHaveLength(2);

    fireEvent.change(screen.getByLabelText('搜索修改说明'), { target: { value: '北海' } });
    expect(screen.getAllByTestId('version-commit-row')).toHaveLength(1);
    expect(screen.getByTestId('version-commit-row').textContent).toContain('北海风波定稿');
  });

  it('shows line diff in ProseTab comparing current vs selected revision (W2C-T4)', async () => {
    vi.mocked(fetchChapters).mockResolvedValue({
      kind: 'ok',
      chapters: [
        {
          id: 'ch_1',
          project_id: 'alpha',
          title: '第一章 起风',
          note_path: 'chapters/01.md',
          status: 'draft',
          order_index: 1,
          current_revision_id: 'rev_2',
        } as never,
      ],
    });
    vi.mocked(fetchChapterRevisions).mockResolvedValue({
      kind: 'ok',
      revisions: [
        { id: 'rev_1', author: '作者', content_length: 6, created_at: '2026-12-20T00:00:00Z' } as never,
        { id: 'rev_2', author: '作者', content_length: 6, created_at: '2026-12-21T00:00:00Z' } as never,
      ],
    });
    vi.mocked(fetchChapterRevision).mockImplementation(async (_projectId, _chapterId, revId) => ({
      kind: 'ok',
      revision: {
        id: revId,
        content: revId === 'rev_2' ? '第一行不变\n新版结尾' : '第一行不变\n旧版结尾',
        created_at: '2026-12-20T00:00:00Z',
        author: '作者',
      } as never,
    }));

    render(<VersionWorkspace projectId="alpha" initialTab="prose" onClose={() => {}} />);
    const revList = await screen.findByTestId('version-revision-list');
    await waitFor(() => expect(revList.querySelectorAll('[role="option"]').length).toBeGreaterThanOrEqual(2));
    const options = Array.from(revList.querySelectorAll<HTMLElement>('[role="option"]'));
    const oldRevOption = options.find((el) => !el.textContent?.includes('当前'));
    expect(oldRevOption).toBeTruthy();
    fireEvent.click(oldRevOption!);

    const diffView = await screen.findByTestId('version-diff-view');
    expect(diffView.textContent).toContain('新版结尾');
    expect(diffView.textContent).toContain('旧版结尾');
  });

  it('paginates BlueprintTab chapters past 50 and renders Chinese labels without raw JSON (W2C-T4)', async () => {
    vi.mocked(fetchBlueprintChapters)
      .mockResolvedValueOnce({
        kind: 'ok',
        value: {
          project_id: 'alpha',
          items: Array.from({ length: 50 }, (_, idx) => ({
            chapter_id: `ch_${idx + 1}`,
            scope_key: `chapter:ch_${idx + 1}`,
            title: `第 ${idx + 1} 章`,
            note_path: `chapters/${idx + 1}.md`,
            status: 'draft',
            alignment: 'adopted',
            adopted_revision_id: `rev_${idx + 1}`,
          })),
          next_cursor: 'cur_50',
          has_more: true,
        } as never,
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        value: {
          project_id: 'alpha',
          items: [
            {
              chapter_id: 'ch_51',
              scope_key: 'chapter:ch_51',
              title: '第 51 章 终局',
              note_path: 'chapters/51.md',
              status: 'draft',
              alignment: 'adopted',
              adopted_revision_id: 'rev_51',
            },
          ],
          next_cursor: null,
          has_more: false,
        } as never,
      });
    vi.mocked(fetchBlueprintHistory).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        scope_key: 'book',
        items: [{ id: 'bp_rev_1', scope_key:'book', content_hash:'rev_hash', created_at: '2026-12-20T00:00:00Z', adopted_at: '2026-12-20T00:00:00Z', source: { kind: 'manual' } }],
        next_cursor: null,
        has_more: false,
      } as never,
    });
    vi.mocked(fetchBlueprintRevision).mockResolvedValue({
      kind: 'ok',
      value: {
        id: 'bp_rev_1', scope_key:'book', content_hash:'rev_hash',
        created_at: '2026-12-20T00:00:00Z',
        adopted_at: '2026-12-20T00:00:00Z',
        content: {
          kind: 'book',
          premise: '少年守城',
          goals: [{ id: 'g1', text: '立住主线' }],
        },
      } as never,
    });

    render(<VersionWorkspace projectId="alpha" initialTab="blueprint" onClose={() => {}} />);

    expect(await screen.findByText('第 51 章 终局')).toBeTruthy();
    expect(await screen.findByText(/创作前提/)).toBeTruthy();
    expect(screen.queryByText(/"id":"g1"/)).toBeNull();
    expect(screen.getByText(/立住主线/)).toBeTruthy();
  });

  it('makes pending canon proposals clickable to jump to owning conversation (W2C-T4)', async () => {
    const onSelectTask = vi.fn();
    useAgentStore.setState({
      sessions: [
        { id: 'sess_canon_1', title: '整理第十章人物关系' } as never,
      ],
    });
    vi.mocked(fetchPendingCanonProposals).mockResolvedValue({
      kind: 'ok',
      proposals: [
        {
          id: 'prop_canon_1',
          kind: 'story_changeset',
          status: 'pending',
          source_revision: 'r1',
          created_at: '2026-12-20T00:00:00Z',
          updated_at: '2026-12-20T00:00:00Z',
          payload: { session_id: 'sess_canon_1' },
        },
      ],
    });

    render(
      <VersionWorkspace
        projectId="alpha"
        initialTab="proposals"
        onClose={() => {}}
        onSelectTask={onSelectTask}
      />,
    );

    const jumpBtn = await screen.findByRole('button', { name: /前往对应对话确认/ });
    expect(screen.getByText(/整理第十章人物关系/)).toBeTruthy();
    fireEvent.click(jumpBtn);
    expect(onSelectTask).toHaveBeenCalledWith('sess_canon_1');
  });

  it('resolves missing entity names beyond the first 200 in CanonTab diff (W2C-T4)', async () => {
    vi.mocked(fetchEntity).mockResolvedValue({
      kind: 'ok',
      entity: { id: 'ent_far_999', name: '云游老道' } as never,
    });
    vi.mocked(fetchCommitDiff).mockResolvedValue({
      kind: 'ok',
      diff: {
        baseCommitId: commit.id,
        targetCommitId: null,
        projectChanged: false,
        collections: [
          {
            name: 'facts',
            added: 1,
            removed: 0,
            changed: 0,
            sample: ['fact_1'],
            items: {
              added: [{ id: 'fact_1', subject_entity_id: 'ent_far_999', predicate: '云游', object_value: '东海' }],
              removed: [],
              changed: [],
            },
          },
        ],
      },
    } as never);

    render(<VersionWorkspace projectId="alpha" onClose={() => {}} />);
    await screen.findByTestId('version-collection-facts');
    await waitFor(() => expect(fetchEntity).toHaveBeenCalledWith('alpha', 'ent_far_999'));
    expect(screen.getByTestId('version-collection-facts').textContent).toContain('云游老道');
  });
});
