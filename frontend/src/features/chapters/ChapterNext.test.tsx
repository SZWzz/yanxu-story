import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { notifyChapterWorkflow } from '../../state/chapterWorkflowChanges';
import { ChapterActions } from './ChapterActions';
import { ArtifactList } from '../agent/Artifacts';
import { DraftReviewPanel } from '../agent/DraftReviewPanel';
import { useDraftReviewStore } from '../../state/draftReview';
import { useArtifactsStore } from '../../state/artifacts';
import { ChapterNext } from './ChapterNext';
import { PlotDraftLink } from '../plot/PlotDraftLink';
import type { AgentArtifactRow } from '../../services/agent';

afterEach(() => { useDraftReviewStore.getState().closeDraft(); vi.restoreAllMocks(); useArtifactsStore.getState().reset(); });

function setup(options: { last?: boolean; batch?: string; bad?: boolean; pending?: boolean; draftReady?: boolean } = {}) {
  const actions = { projectId: 'p', sessionId: 's', open: vi.fn(), task: vi.fn(), openBookTask: vi.fn(), workflow: vi.fn(), document: vi.fn() };
  const row: AgentArtifactRow = { project_id: 'p', session_id: 's', turn_id: 't', artifact_id: 'a', artifact_version: 1,
    attempt_id: 'attempt', title: '灯下', target_document_id: 'document', base_fingerprint: 'base', content_ref: 'body',
    content_sha256: 'hash', content_chars: 7, incomplete: false, applicable: true, applied_operation_id: null, created_at: '', updated_at: '',
    kind: 'chapter_continuation', target_chapter_id: 'c2', status: options.pending ? 'staged' : 'applied',
    content: '玉佩攥在掌心。', applied_result: { chapter_id: 'c2', path: '正文/第二章.md' },
    source_manifest: { plot_graph_id: 'g', plot_revision: options.bad ? 1 : 2, plot_confirmation_id: 'confirm' } };
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    const url = String(input);
    if (url.includes('/documents/document')) return Response.json({ document: {
      document_id: 'document', path: '正文/灯下.md', content: '改过的文件', content_fingerprint: 'current', content_truncated: false,
    } });
    if (url.includes('plot-batches')) return Response.json({ items: options.batch ? [{
      project_id: 'p', session_id: 's', status: options.batch, current_chapter_id: 'c4',
      items: [{ chapter_id: 'c2', graph_id: 'g' }, { chapter_id: 'c4', title: '灯市', graph_id: 'g4' }],
    }] : [] });
    if (url.includes('/artifacts/a')) return Response.json(row);
    if (url.includes('/workflow')) return Response.json({ project_id: 'p', chapter_id: 'c2', items: [],
      next_chapter: options.last ? null : { id: 'c3', title: '出矿' } });
    if (url.includes('/plot-graphs')) return Response.json({ items: [{ id: 'g', session_id: 's', status: options.draftReady ? 'draft_ready' : 'review', title: '矿洞', revision: 2 }] });
    return new Response(null, { status: 404 });
  });
  return { actions, row };
}

describe('章节与智能体交接', () => {
  it('写入回执可打开正文、本章回顾、按实际目录继续', async () => {
    const { actions, row } = setup();
    useArtifactsStore.setState({ projectId: 'p', sessionId: 's', rows: [row], status: 'ready' });
    render(<ChapterActions.Provider value={actions}>
      <ArtifactList projectId="p" sessionId="s" turnId="t" />
      <DraftReviewPanel projectId="p" sessionId="s" />
    </ChapterActions.Provider>);
    expect(screen.queryByText('本章回顾')).toBeNull();
    fireEvent.click(screen.getByTestId('draft-review-trigger'));
    fireEvent.click(await screen.findByRole('button', { name: '继续《出矿》' }));
    fireEvent.click(screen.getByRole('button', { name: '打开正文' }));
    fireEvent.click(screen.getByRole('button', { name: '本章回顾' }));
    await waitFor(() => expect(actions.document).toHaveBeenCalledWith('正文/灯下.md'));
    expect(actions.workflow).toHaveBeenCalledWith('c2', 'continuity');
    expect(actions.open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c3' });
    expect(actions.task).not.toHaveBeenCalled();
  });

  it('普通续章从回执切入目标章的会话，避免停在原来的任务', async () => {
    const { actions } = setup();
    const continueChapter = vi.fn();
    render(<ChapterActions.Provider value={{ ...actions, continueChapter }}>
      <ChapterNext projectId="p" chapterId="c2" receipt />
    </ChapterActions.Provider>);
    fireEvent.click(await screen.findByRole('button', { name: '继续《出矿》' }));
    expect(continueChapter).toHaveBeenCalledWith({ chapterId: 'c3', title: '出矿' });
    expect(actions.open).not.toHaveBeenCalled();
  });

  it('写作标记与回顾、设定待审分别显示，收到回顾完成事件原地更新', async () => {
    const { actions } = setup();
    let fresh = false;
    const before = globalThis.fetch;
    vi.stubGlobal('fetch', (path: string, init: RequestInit) => path.includes('/settlement?')
      ? Promise.resolve(Response.json({project_id:'p', chapter_id:'c2', effective_settlement:{
          project_id:'p', chapter_id:'c2', status:'settled', freshness:{state: fresh ? 'fresh' : 'stale'},
          canon_proposal: {status:'pending', proposal_id:'a'},
        }})) : before(path, init));
    try {
      render(<ChapterActions.Provider value={actions}><ChapterNext projectId="p" chapterId="c2" /></ChapterActions.Provider>);
      expect(await screen.findByText('回顾待更新')).toBeTruthy();
      expect(screen.queryByText('设定待审')).toBeNull();
      fresh = true;
      act(() => notifyChapterWorkflow('p', 'settlement', 'c2'));
      fireEvent.click(await screen.findByText('设定待审'));
      expect(screen.queryByText('回顾待更新')).toBeNull();
      expect(actions.workflow).toHaveBeenCalledWith('c2','continuity');
    } finally { vi.unstubAllGlobals(); }
  });

  it('正文已经写入时能看到上一版剧情图的版本，并准确回到该图', async () => {
    const { actions } = setup();
    const before = globalThis.fetch;
    vi.stubGlobal('fetch', (path: string, init: RequestInit) => path.includes('plot-graphs?')
      ? Promise.resolve(Response.json({items:[{id:'g2',session_id:'s',revision:2,status:'applied'}]})) : before(path, init));
    try {
      render(<ChapterActions.Provider value={actions}><ChapterNext projectId="p" chapterId="c2" /></ChapterActions.Provider>);
      fireEvent.click(await screen.findByRole('button', {name: '剧情图 V2 · 已写入'}));
      expect(actions.open).toHaveBeenCalledWith({kind:'plot',chapterId:'c2',graphId:'g2'});
    } finally { vi.unstubAllGlobals(); }
  });

  it('同版草稿与超时审查都有入口，联网后主动刷新审查结果', async () => {
    const { actions } = setup();
    const graph = { id: 'g', session_id: 's', revision: 2, status: 'draft_ready', audit_id: 'a', audit_status: 'timed_out' };
    const before = globalThis.fetch;
    vi.stubGlobal('fetch', (url: string, init: RequestInit) => url.includes('plot-graphs?')
      ? Promise.resolve(Response.json({ items: [graph] })) : before(url, init));
    try {
      render(<ChapterActions.Provider value={actions}><ChapterNext projectId="p" chapterId="c2" /></ChapterActions.Provider>);
      await screen.findByRole('button', { name: '审阅草稿 V2' });
      fireEvent.click(screen.getByRole('button', { name: /审查超时/ }));
      expect(actions.open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c2', graphId: 'g' });
      graph.audit_status = 'running';
      act(() => { window.dispatchEvent(new Event('online')); });
      await screen.findByRole('button', { name: /审查中/ });
      graph.status = 'applied';
      graph.audit_status = 'completed';
      act(() => { window.dispatchEvent(new Event('focus')); });
      await screen.findByRole('button', { name: '补审完成' });
      expect(screen.getByRole('button', { name: '剧情图 V2 · 已写入' })).toBeTruthy();
    } finally { vi.unstubAllGlobals(); }
  });

  it('本章任务里审阅草稿直接定位同一对话的唯一候选，不额外开图', async () => {
    const { actions, row } = setup({ pending: true, draftReady: true });
    const onDraftFocused = vi.fn();
    useArtifactsStore.setState({ projectId: 'p', sessionId: 's', rows: [row], status: 'ready' });
    render(<ChapterActions.Provider value={actions}>
      <button id="plot-draft-a">待确认的原件</button>
      <ChapterNext projectId="p" chapterId="c2" onDraftFocused={onDraftFocused} />
    </ChapterActions.Provider>);
    fireEvent.click(await screen.findByRole('button', { name: '审阅草稿 V2' }));
    expect(document.activeElement).toBe(screen.getByText('待确认的原件'));
    expect(onDraftFocused).toHaveBeenCalledOnce();
    expect(actions.open).not.toHaveBeenCalled();
  });

  it('非章节的回执不展示原目标章的操作', () => {
    const { actions, row } = setup();
    useArtifactsStore.setState({ projectId: 'p', sessionId: 's',
      rows: [{ ...row, applied_result: { chapter_id: null, path: '随笔.md' } }], status: 'ready' });
    render(<ChapterActions.Provider value={actions}>
      <ArtifactList projectId="p" sessionId="s" turnId="t" />
      <DraftReviewPanel projectId="p" sessionId="s" />
    </ChapterActions.Provider>);
    expect(screen.queryByText('本章回顾')).toBeNull();
    fireEvent.click(screen.getByTestId('draft-review-trigger'));
    expect(screen.queryByText('本章回顾')).toBeNull();
  });

  it('连写只推荐队列指定的章，暂停时不绕过队列', async () => {
    const { actions } = setup({ batch: 'active' });
    const view = render(<ChapterActions.Provider value={actions}><ChapterNext projectId="p" chapterId="c2" receipt graphId="g" /></ChapterActions.Provider>);
    fireEvent.click(await screen.findByRole('button', { name: '继续《灯市》' }));
    expect(actions.open).toHaveBeenCalledWith({ kind: 'plot', chapterId: 'c4', graphId: 'g4' });
    expect(screen.queryByText('继续《出矿》')).toBeNull();
    view.unmount();
    vi.restoreAllMocks();
    const paused = setup({ batch: 'paused' });
    render(<ChapterActions.Provider value={paused.actions}><ChapterNext projectId="p" chapterId="c2" receipt graphId="g" /></ChapterActions.Provider>);
    fireEvent.click(await screen.findByText('查看已暂停的连写'));
    expect(paused.actions.open).toHaveBeenCalledWith({kind: 'plot', chapterId: 'c4', graphId: 'g4', batch: true});
    expect(screen.queryByText(/继续《/)).toBeNull();
  });

  it('末章回顾不依赖下一章，图和只读核对都定位本章，规划另起全书任务', async () => {
    const { actions } = setup({ last: true });
    render(<ChapterActions.Provider value={actions}><ChapterNext projectId="p" chapterId="c2" title="灯下" /></ChapterActions.Provider>);
    fireEvent.click(await screen.findByRole('button', { name: '审阅剧情图 V2' }));
    fireEvent.click(screen.getByText('请助手核对'));
    fireEvent.click(screen.getByText('本章回顾'));
    fireEvent.click(screen.getByText('规划下一章'));
    expect(actions.open).toHaveBeenCalledWith({ kind: 'plot', graphId: 'g', chapterId: 'c2' });
    expect(actions.task).toHaveBeenCalledWith(expect.objectContaining({ chapterId: 'c2', title: '灯下', readOnly: true }));
    expect(actions.workflow).toHaveBeenCalledWith('c2', 'continuity');
    expect(actions.openBookTask).toHaveBeenCalledWith(expect.objectContaining({ text: expect.stringContaining('灯下'), readOnly: true }));
  });

  it('同图同版有多次起草时只定位图上记录的原回合，不误选第一张卡', () => {
    const { actions, row } = setup({ pending: true });
    useArtifactsStore.setState({ projectId: 'p', sessionId: 's', rows: [
      { ...row, turn_id: 'other', artifact_id: 'other' }, row,
    ], status: 'ready' });
    render(<ChapterActions.Provider value={actions}>
      <button id="plot-draft-other">另一份草稿</button>
      <button id="plot-draft-a">原回合草稿</button>
      <PlotDraftLink graph={{ project_id: 'p', chapter_id: 'c2', session_id: 's', turn_id: 't',
        artifact_id: 'a', revision: 2, id: 'g', status: 'draft_ready' }} />
    </ChapterActions.Provider>);
    fireEvent.click(screen.getByText('查看草稿'));
    expect(document.activeElement).toBe(screen.getByText('原回合草稿'));
  });

  it.each([true, false])('剧情图只打开原回合、原图版本的稿件，版本错误 %s', async bad => {
    const { actions } = setup({ pending: true, bad });
    render(<ChapterActions.Provider value={actions}><PlotDraftLink graph={{
      project_id: 'p', chapter_id: 'c2', session_id: 's', turn_id: 't', artifact_id: 'a', revision: 2, id: 'g', status: 'draft_ready',
    }} /></ChapterActions.Provider>);
    fireEvent.click(screen.getByText('查看草稿'));
    if (bad) {
      expect((await screen.findByRole('alert')).textContent).toContain('无法读取这版成果');
      expect(screen.queryByText('玉佩攥在掌心。')).toBeNull();
    } else {
      expect(await screen.findByText('玉佩攥在掌心。')).toBeTruthy();
      fireEvent.click(screen.getByText('打开原对话'));
      expect(actions.open).toHaveBeenCalledWith(expect.objectContaining({ kind: 'conversation', sessionId: 's', artifactId: 'a', turnId: 't' }));
    }
  });
});
