import { StrictMode } from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchProjectArtifactPage, type AgentArtifactRow } from '../services/agent';
import { fetchWorkspaceSummary } from '../services/simulations';
import { useArtifactsStore } from '../state/artifacts';
import { DocumentStartGuide } from './DocumentStartGuide';

vi.mock('../services/agent', () => ({ fetchProjectArtifactPage: vi.fn() }));
vi.mock('../services/simulations', () => ({ fetchWorkspaceSummary: vi.fn() }));

function draft(id: string, overrides: Partial<AgentArtifactRow> = {}): AgentArtifactRow {
  return {
    project_id: 'alpha', session_id: 'session', turn_id: 'turn', artifact_id: id,
    artifact_version: 1, title: '灯塔' + id, kind: 'draft', status: 'staged',
    target_document_id: 'doc-1', incomplete: false, applicable: true, attempt_id: 'run-1',
    target_chapter_id: null, base_fingerprint: null, applied_operation_id: null,
    source_manifest: {}, content_ref: '', content_sha256: '', content_chars: 439,
    created_at: '2026-12-31T01:20:00Z', updated_at: '2026-12-31T01:20:00Z',
    ...overrides,
  };
}

const summary = (n: number, projectId = 'alpha') => ({
  kind: 'ok' as const,
  value: {
    project_id: projectId, proposals_available: true, pending_proposals_total: n,
    pending_canon_proposals_count: n, pending_blueprint_proposals_count: 0, simulation_rooms_count: 0,
  },
});
const page = (...artifacts: AgentArtifactRow[]) => ({
  kind: 'ok' as const, artifacts, nextCursor: null, hasMore: false,
});

beforeEach(() => {
  vi.resetAllMocks();
  useArtifactsStore.getState().reset();
  vi.mocked(fetchWorkspaceSummary).mockResolvedValue(summary(0));
  vi.mocked(fetchProjectArtifactPage).mockResolvedValue(page());
});

describe('右栏开始页', () => {
  it('opens the current manuscript and its chapter separately, including zero characters and uncertain save state', () => {
    const openChapter = vi.fn();
    const resume = vi.fn();
    render(<DocumentStartGuide dockSide="right" onOpenDocumentsWorkspace={resume} onOpenChapterContext={openChapter}
      manuscript={{ path: '1.md', title: '潮水', characters: 0, chapterStatus: 'drafting', saveStatus: '上次保存结果未知' }} />);
    expect(screen.getByText('0 字')).toBeTruthy();
    expect(screen.getByText('写作中')).toBeTruthy();
    expect(screen.getByText('上次保存结果未知')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '本章' }));
    expect(openChapter).toHaveBeenCalledOnce();
    expect(resume).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '文稿' }));
    expect(resume).toHaveBeenCalledOnce();
    expect(fetchWorkspaceSummary).not.toHaveBeenCalled();
  });

  it('does not display an untranslated chapter state as a writing status', () => {
    render(<DocumentStartGuide dockSide="right" manuscript={{ path: '1.md', title: '潮水', chapterStatus: 'draft' }} />);
    expect(screen.getByText('潮水')).toBeTruthy();
    expect(screen.queryByText('draft')).toBeNull();
  });

  it('distinguishes same-name manuscripts by path and excludes the current manuscript from recent places', () => {
    const open = vi.fn();
    render(<DocumentStartGuide dockSide="right" onOpenRecent={open}
      manuscript={{ path: '序.md', title: '序' }}
      recent={[
        { key: 'a', path: '序.md', label: '序' },
        { key: 'b', path: '上卷/离别.md', label: '离别' },
        { key: 'c', path: '下卷/离别.md', label: '离别' },
        { key: 'd', label: '蓝图' },
      ]} />);
    const list = within(screen.getByRole('list', { name: '最近打开' }));
    expect(list.getAllByRole('button')).toHaveLength(3);
    expect(list.queryByText('序')).toBeNull();
    fireEvent.click(list.getByRole('button', { name: /下卷\/离别.md/ }));
    expect(open).toHaveBeenCalledWith('c');
    fireEvent.click(list.getByRole('button', { name: /蓝图/ }));
    expect(open).toHaveBeenCalledWith('d');
  });

  it('shows the path for a recent manuscript with the same title as the active manuscript', () => {
    render(<DocumentStartGuide dockSide="right" onOpenRecent={vi.fn()}
      manuscript={{ path: '上卷/离别.md', title: '离别' }}
      recent={[{ key: 'b', path: '下卷/离别.md', label: '离别' }]} />);
    expect(screen.getByText('下卷/离别.md')).toBeTruthy();
  });

  it('reads each pending source once even when StrictMode replays mount effects', async () => {
    vi.mocked(fetchWorkspaceSummary).mockResolvedValue(summary(2));
    render(<StrictMode><DocumentStartGuide dockSide="right" projectId="alpha" onOpenAppLink={vi.fn()} /></StrictMode>);
    await screen.findByRole('button', { name: /2 份待审提案/ });
    expect(fetchWorkspaceSummary).toHaveBeenCalledOnce();
    expect(fetchProjectArtifactPage).toHaveBeenCalledOnce();
  });

  it('only shows actionable project drafts and review counts, and navigates only after a click', async () => {
    vi.mocked(fetchWorkspaceSummary).mockResolvedValue(summary(3));
    vi.mocked(fetchProjectArtifactPage).mockResolvedValue(page(
      draft('甲'), draft('乙', { status: 'applied' }), draft('丙', { project_id: 'beta' }),
      draft('丁', { incomplete: true }), draft('戊', { kind: 'assistant_answer' }),
      draft('己', { status: 'superseded' }), draft('庚', { status: 'discarded' }),
      draft('辛', { kind: 'passage_rewrite' }),
    ));
    const go = vi.fn();
    render(<DocumentStartGuide dockSide="right" projectId="alpha" onOpenAppLink={go} />);
    const pending = within(await screen.findByRole('region', { name: '待处理' }));
    expect(pending.getAllByRole('button')).toHaveLength(3);
    expect(go).not.toHaveBeenCalled();
    fireEvent.click(pending.getByRole('button', { name: /灯塔辛/ }));
    expect(go).toHaveBeenCalledWith({ kind: 'conversation', sessionId: 'session', turnId: 'turn', artifactId: '辛', openDraft: true });
    fireEvent.click(pending.getByRole('button', { name: /3 份待审提案/ }));
    expect(go).toHaveBeenLastCalledWith({ kind: 'version-proposals' });
    act(() => useArtifactsStore.setState({ projectId: 'alpha', sessionId: 'session', rows: [draft('甲', { status: 'applied' })] }));
    expect(pending.queryByText('灯塔甲')).toBeNull();
    expect(pending.getByText('灯塔辛')).toBeTruthy();
    act(() => useArtifactsStore.setState({ sessionId: 'other', rows: [] }));
    expect(pending.queryByText('灯塔甲')).toBeNull();
    expect(fetchProjectArtifactPage).toHaveBeenCalledOnce();
  });

  it('distinguishes writes in progress from uncertain outcomes without re-reading the project', async () => {
    useArtifactsStore.setState({
      projectId: 'alpha', sessionId: 'session', rows: [draft('甲'), draft('乙')],
      applying: '甲', pendingApply: { 甲: 'request' }, reviews: { 乙: { version: 1, appliedCandidate: '已写入的版本' } },
    });
    const go = vi.fn();
    render(<DocumentStartGuide dockSide="right" projectId="alpha" onOpenAppLink={go} />);
    await screen.findByRole('button', { name: /灯塔甲.*正在写入/ });
    expect(screen.queryByText('灯塔乙')).toBeNull();
    act(() => useArtifactsStore.setState({ applying: null }));
    expect(screen.getByRole('button', { name: /灯塔甲.*写入待核对/ })).toBeTruthy();
    expect(fetchWorkspaceSummary).toHaveBeenCalledOnce();
    expect(fetchProjectArtifactPage).toHaveBeenCalledOnce();
    expect(go).not.toHaveBeenCalled();
  });

  it('expands older summaries without timestamps and marks the recent-only scope', async () => {
    vi.mocked(fetchProjectArtifactPage).mockResolvedValue({
      ...page(draft('甲'), draft('乙', { created_at: undefined }), draft('丙', { created_at: '2026-12-31T02:00:00Z' })),
      hasMore: true, nextCursor: 'earlier',
    });
    render(<DocumentStartGuide dockSide="right" projectId="alpha" onOpenAppLink={vi.fn()} />);
    const more = await screen.findByRole('button', { name: '另有 1 份草稿' });
    expect(screen.queryByText('灯塔乙')).toBeNull();
    expect(screen.getByText(/仅显示近期成果/)).toBeTruthy();
    fireEvent.click(more);
    expect(screen.getByText('灯塔乙')).toBeTruthy();
    expect(fetchProjectArtifactPage).toHaveBeenCalledOnce();
  });

  it('has no empty panels or extra controls with no data and ignores late responses after switching projects', async () => {
    let resolveOld!: (value: ReturnType<typeof page>) => void;
    vi.mocked(fetchProjectArtifactPage).mockReturnValueOnce(new Promise(resolve => { resolveOld = resolve; }));
    vi.mocked(fetchWorkspaceSummary).mockResolvedValueOnce(summary(4)).mockResolvedValueOnce(summary(0, 'beta'));
    const go = vi.fn();
    const props = { dockSide: 'right', onOpenAppLink: go, onSearch: vi.fn(), onOpenChapterContext: vi.fn(), onOpenDockSection: vi.fn() } as const;
    const { rerender } = render(<DocumentStartGuide {...props} projectId="alpha" />);
    await screen.findByRole('region', { name: '待处理' });
    rerender(<DocumentStartGuide {...props} projectId="beta" />);
    await act(async () => resolveOld(page(draft('旧项目'))));
    expect(screen.queryByRole('region', { name: '待处理' })).toBeNull();
    expect(screen.queryByRole('list', { name: '最近打开' })).toBeNull();
    expect(screen.getAllByRole('button')).toHaveLength(10);
    expect(screen.queryByText('灯塔旧项目')).toBeNull();
    expect(go).not.toHaveBeenCalled();
  });

  it('keeps proposals usable when the draft list fails and retries only the missing source', async () => {
    vi.mocked(fetchWorkspaceSummary).mockResolvedValue(summary(1));
    vi.mocked(fetchProjectArtifactPage).mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(page(draft('复测')));
    render(<DocumentStartGuide projectId="alpha" dockSide="right" onOpenAppLink={vi.fn()} />);
    await screen.findByRole('button', { name: /1 份待审提案/ });
    fireEvent.click(await screen.findByRole('button', { name: '重新读取草稿' }));
    await waitFor(() => expect(screen.getByText('灯塔复测')).toBeTruthy());
    expect(fetchWorkspaceSummary).toHaveBeenCalledOnce();
    expect(fetchProjectArtifactPage).toHaveBeenCalledTimes(2);
  });
});
