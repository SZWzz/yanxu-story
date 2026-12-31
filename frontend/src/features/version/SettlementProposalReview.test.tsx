import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChapterActions } from '../chapters/ChapterActions';
import { noteWorkflowTool, useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { ProposalsTab } from './ProposalsTab';

vi.mock('../../services/story', () => ({
  fetchChapters: vi.fn(async () => ({ kind: 'ok', chapters: [{ id: 'ch1', title: '第一章 夜航' }] })),
  fetchEntities: vi.fn(async () => ({ kind: 'ok', entities: [] })),
}));

const actions = [
  ...Array.from({ length: 15 }, (_, index) => ({
    action_id: 'fact_' + index, type: 'record_fact', subject_entity_id: 'ent-1',
    predicate: 'settlement_fact', object_value: (index === 14 ? '潮声。'.repeat(40) : '') + '余安找到航图第' + (index + 1) + '页',
  })),
  { action_id: 'thread', type: 'update_thread_status', thread_id: 't-1', status: 'resolved' },
];
const preview = {
  status: 'valid', proposal_id: 'candidate', source_fingerprint: 'fp',
  settlement_review: { chapter_id: 'ch1', settlement_id: 's1', chapter_title: '第一章 夜航',
    targets: Object.fromEntries(actions.map(a => [a.action_id, a.type === 'record_fact' ? '余安' : '渡口暗号'])) },
  actions: actions.map(a => ({ action_id: a.action_id, type: a.type,
    before: a.type === 'record_fact' ? null : { status: 'open' }, after: a })),
};

function show({ validation = Response.json(preview), unknown = '', changed = false, project = 'alpha' } = {}) {
  const workflow = vi.fn();
  const writes = vi.fn();
  const proposal = { id: 'candidate', status: 'pending', project_id: 'alpha', kind: 'story_changeset',
    operation_id: 'continuity:settlement_resync:ch1:s1:r2', actor: 'continuity:settlement_resync',
    payload: { scope: { project_id: 'alpha' }, actions, source_fingerprint: 'fp' },
  };
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    if (url.includes('/blueprints/')) return Response.json({ project_id: 'alpha', items: [] });
    if (url.includes('/proposals?')) return Response.json({ proposals: proposal.status === 'pending' ? [proposal] : [] });
    if (url.includes('/validate?')) return validation.clone();
    if (url === '/api/story/proposals/candidate?project_id=alpha') {
      if (init.method === 'PATCH') {
        writes(JSON.parse(String(init.body)));
        if (changed) return Response.json({ detail: { code: 'validation_expired' } }, { status: 409 });
        proposal.status = writes.mock.lastCall?.[0].status === 'accepted' ? 'committed' : 'rejected';
        if (unknown === 'server') return Response.json({ detail: 'outcome_unknown: interrupted' }, { status: 400 });
        if (unknown) return Response.json({ unrelated: true });
        if (proposal.status === 'committed') return Response.json({ proposal, commit: { id: 'commit-1' } });
      }
      return Response.json(proposal);
    }
    return new Response(null, { status: 404 });
  }));
  render(<ChapterActions.Provider value={{ projectId: project, sessionId: null, task: vi.fn(), workflow,
    document: vi.fn(), open: vi.fn() }}>
    <ProposalsTab projectId="alpha" targetProposalId="candidate" />
  </ChapterActions.Provider>);
  return { writes, workflow, proposal };
}

afterEach(() => { vi.unstubAllGlobals(); });

describe('章末回顾生成的设定提案', () => {
  it('对话里已经驳回的提案不会继续留在待审列表', async () => {
    const { proposal, writes } = show();
    await screen.findByRole('button', { name: '采用并写入设定' });
    proposal.status = 'rejected';
    act(() => noteWorkflowTool('alpha', { type: 'tool_finished', sequence: 1, status: 'succeeded',
      payload: { tool_name: 'reject_story_proposals', result: { project_id: 'alpha' } },
    }));
    await waitFor(() => expect(screen.queryByTestId('version-canon-proposal-row')).toBeNull());
    expect(screen.queryByRole('button', { name: '采用并写入设定' })).toBeNull();
    expect(writes).not.toHaveBeenCalled();
  });
  it('逐条展示全部变更和来源章节，只有作者采用后才通知本项目', async () => {
    const digest = renderHook(() => useChapterWorkflowChanges('alpha', 'digest'));
    const reports = renderHook(() => [
      useChapterWorkflowChanges('alpha', 'seam', 'ch2')[0],
      useChapterWorkflowChanges('alpha', 'blind', 'ch2')[0],
      useChapterWorkflowChanges('beta', 'blind', 'ch2')[0],
    ]);
    const other = renderHook(() => useChapterWorkflowChanges('beta', 'digest'));
    const { writes, workflow } = show();
    const accept = await screen.findByRole('button', { name: '采用并写入设定' });
    await waitFor(() => expect(accept.hasAttribute('disabled')).toBe(false));
    const panel = screen.getByTestId('version-canon-proposal-detail');
    for (const text of ['第一章 夜航', '余安找到航图第15页', '渡口暗号', '进行中', '已解决']) {
      expect(panel.textContent).toContain(text);
    }
    expect(panel.textContent).not.toContain('resync');
    expect(screen.queryByText('在对话里确认')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '查看章末回顾' }));
    expect(workflow).toHaveBeenCalledWith('ch1', 'continuity');
    expect(writes).not.toHaveBeenCalled();
    fireEvent.click(accept);
    fireEvent.click(accept);
    await screen.findByText(/已采用设定提案/);
    expect(writes).toHaveBeenCalledExactlyOnceWith({ status: 'accepted' });
    expect(screen.queryByTestId('version-canon-proposal-row')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '返回本章' }));
    expect(workflow).toHaveBeenCalledTimes(2);
    expect(workflow).toHaveBeenLastCalledWith('ch1', 'continuity');
    expect(digest.result.current[0]).toBe(1);
    expect(reports.result.current).toEqual([1, 1, 0]);
    expect(other.result.current[0]).toBe(0);
  });

  it('过期回顾仍可驳回，不跳到别的项目', async () => {
    const { writes } = show({ project: 'beta',
      validation: Response.json({ detail: { code: 'validation_expired' } }, { status: 409 }) });
    await screen.findByText(/提案依据已变化/);
    expect(screen.queryByRole('button', { name: '查看章末回顾' })).toBeNull();
    expect(screen.queryByRole('button', { name: '采用并写入设定' })?.hasAttribute('disabled') ?? true).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '驳回提案' }));
    await screen.findByText(/已驳回设定提案/);
    expect(screen.queryByRole('button', { name: '返回本章' })).toBeNull();
    expect(writes).toHaveBeenCalledExactlyOnceWith({ status: 'rejected' });
  });

  it('验证结果缺少任意一条变更时禁止采用', async () => {
    show({ validation: Response.json({ ...preview, actions: preview.actions.slice(0, 15) }) });
    await screen.findByText(/无法完整核对/);
    expect(screen.queryByRole('button', { name: '采用并写入设定' })?.hasAttribute('disabled') ?? true).toBe(true);
  });

  it('预览后来源变动时保留冲突状态，等待作者重新读取', async () => {
    const { writes } = show({ changed: true });
    fireEvent.click(await screen.findByRole('button', { name: '采用并写入设定' }));
    await screen.findByText(/提案依据已变化/);
    expect(screen.queryByRole('button', { name: '采用并写入设定' })).toBeNull();
    expect(writes).toHaveBeenCalledTimes(1);
  });

  it.each(['server', 'malformed'])('无法确认回执时只读核对结果，不重复提交 %s', async unknown => {
    const { writes } = show({ unknown });
    const accept = await screen.findByRole('button', { name: '采用并写入设定' });
    await waitFor(() => expect(accept.hasAttribute('disabled')).toBe(false));
    fireEvent.click(accept);
    const verify = await screen.findByRole('button', { name: '核对结果' });
    expect(screen.queryByText(/已采用设定提案/)).toBeNull();
    fireEvent.click(verify);
    await screen.findByText(/已采用设定提案/);
    expect(writes).toHaveBeenCalledTimes(1);
  });
});
