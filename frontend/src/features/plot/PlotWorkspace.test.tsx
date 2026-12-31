import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PlotWorkspace } from './PlotWorkspace';
import { contentOf } from './editor';
import { flushPlotForPrompt } from './flush';
import type { PlotGraph, PlotWorkspaceProps } from './types';
import { usePlotNavigation } from '../plotNavigation';
import { PlotReviewCard } from '../agent/PlotReviewCard';
import { ChapterActions } from '../chapters/ChapterActions';
import { applyEvent, emptyProjection, noteAcceptedTurn } from '../../domain/agentStream';
import { useAgentStore } from '../../state/agent';
import { invalidateChapterRead } from '../../state/chapterReadVersions';
import { ChapterSeamReviewPanel } from '../blueprint/ChapterSeamReviewPanel';
import * as workflow from '../blueprint/services';

vi.mock('./PlotCanvas', () => ({ PlotCanvas: ({ scenes, selected }: { scenes: PlotGraph['nodes']; selected: string[] }) =>
  <div data-testid="test-graph"><span>测试画布</span>{scenes.map(n =>
    <span key={n.id} data-selected={selected.includes(n.id)}>{n.title} {n.action} {n.outcome}</span>)}</div> }));

const graph = (): PlotGraph => ({
  id: 'g', project_id: 'p', chapter_id: 'ch', session_id: 's', workflow_id: 'g',
  title: '灯影', status: 'review', mode: 'new', content_hash: 'hash', revision: 5,
  nodes: [{ id: 'a', title: '提灯' }, { id: 'b', title: '赴约' }], edges: [],
  routes: [{ id: 'r', title: '主线', node_ids: ['a', 'b'] }], selected_route_id: 'r',
  source: { kind: 'adopted' }, issues: [], proposals: [],
});

function setup(initial = graph(), extra: Partial<PlotWorkspaceProps> = {}) {
  let latest = initial;
  const props: PlotWorkspaceProps = {
    projectId: 'p', chapterId: 'ch', sessionId: 's', onPrompt: vi.fn(), onConfirmed: vi.fn(),
    target: { graphId: 'g', nodeId: 'b', token: 1 }, ...extra,
  };
  const writes: { url: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (options.body) {
      const body = JSON.parse(String(options.body));
      writes.push({ url, body });
      if (options.method === 'PATCH') latest = { ...latest, ...body.content, revision: latest.revision + 1 };
      if (url.includes('/confirm')) latest = { ...latest, status: 'confirmed_pending', confirmation_id: 'ok' };
      if (url.includes('/resolve')) latest = { ...latest, proposals: [] };
      return Response.json(latest);
    }
    if (url.includes('/continuity?')) return Response.json({
      project_id: latest.project_id, chapter_id: latest.chapter_id, graph_id: latest.id,
      revision: latest.revision, previous: null, next: null,
    });
    if (url.includes('/plot-graphs?')) return Response.json({ items: [latest] });
    if (url.includes('/plot-graphs/g?') || url.includes('/revisions/')) return Response.json(latest);
    if (url.includes('/revisions?')) return Response.json({ items: [{ revision: 4, modified_by: 'author' }] });
    return Response.json({}, { status: 404 });
  }));
  const { rerender, unmount } = render(<PlotWorkspace {...props} />);
  return {
    writes, props, unmount,
    refresh(g: PlotGraph) {
      latest = g;
      rerender(<PlotWorkspace {...props} refreshToken={2} />);
    },
  };
}

const click = (name: string | RegExp) => fireEvent.click(screen.getByText(name, { selector: 'button, button > .sr-only' }));
afterEach(() => vi.unstubAllGlobals());

describe('剧情走向工作区', { timeout: 15_000 }, () => {
  it('同章多图先显示本会话未结束的图，首屏即可选择，明示历史图目标时保留选择', async () => {
    const canceled: PlotGraph = { ...graph(), id: 'old', title: '旧版', status: 'canceled' };
    const foreign: PlotGraph = { ...graph(), id: 'other', session_id: 'other' };
    const pending = graph();
    const items = [canceled, foreign, pending];
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      // Reading the graph itself can reconcile a turn after the list was fetched.
      if (url.includes('/plot-graphs?')) return Response.json({ items: [canceled, foreign, { ...pending, status: 'drafting' }] });
      const found = items.find(item => url.includes('/plot-graphs/' + item.id + '?'));
      return found ? Response.json(found) : Response.json({}, { status: 404 });
    }));
    const props = { projectId: 'p', chapterId: 'ch', sessionId: 's', onPrompt: vi.fn() };
    const { rerender } = render(<PlotWorkspace {...props} />);
    await screen.findByTestId('plot-reading');
    expect(screen.getByRole('button', { name: /确认 V5.*起草/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /剧情图/ }).textContent).toContain('灯影');
    expect(screen.getByRole('button', { name: /剧情图/ }).textContent).not.toContain('正在起草');
    const target = { graphId: 'old', token: 7 };
    rerender(<PlotWorkspace {...props} target={target} />);
    await screen.findByText('已取消');
    rerender(<PlotWorkspace {...props} target={target} refreshToken={1} />);
    await act(async () => {});
    expect(screen.getByRole('button', { name: /剧情图/ }).textContent).toContain('旧版');
    expect(screen.queryByRole('button', { name: /确认 V5/ })).toBeNull();
  });
  it('第二章写入后，同版图可直达回顾，对话撤下旧草稿并重读第三章来源，无需等事件流', async () => {
    const second: PlotGraph = { ...graph(), status: 'draft_ready', turn_id: 't', artifact_id: 'a' };
    const third = { ...graph(), chapter_id: 'third', id: 'third-graph', title: '第三章 出矿' };
    const actions = { projectId: 'p', sessionId: 's', workflow: vi.fn(), task: vi.fn(), open: vi.fn(), document: vi.fn() };
    const fetchGraphs = vi.fn(async (url: string) => {
      if (url.includes('/session/')) return Response.json({ items: [second, third] });
      if (url.includes('/plot-graphs?')) return Response.json({ items: [second] });
      if (url.includes('/continuity?')) return Response.json({
        project_id: 'p', chapter_id: 'ch', graph_id: 'g', previous: null, next: null, revision: 5,
      });
      return Response.json(second);
    });
    vi.stubGlobal('fetch', fetchGraphs);
    render(<ChapterActions.Provider value={actions}>
      <PlotWorkspace projectId="p" chapterId="ch" sessionId="s" onPrompt={vi.fn()} />
      <PlotReviewCard projectId="p" sessionId="s" onOpen={actions.open} />
    </ChapterActions.Provider>);
    await screen.findByRole('button', { name: '查看剧情图 V5 的草稿' });
    await screen.findByText('草稿待应用');
    second.status = 'applied';
    third.status = 'stale';
    act(() => invalidateChapterRead('p', 'ch'));
    await screen.findByText('已应用');
    expect(screen.queryByText('草稿待应用')).toBeNull();
    expect(screen.getByTestId('plot-review-card').textContent).toContain('需核对来源');
    fireEvent.click(screen.getByRole('button', { name: '本章回顾' }));
    expect(actions.workflow).toHaveBeenCalledWith('ch', 'continuity');
    expect(actions.task).not.toHaveBeenCalled();
  });
  it('从其他会话打开本章已生成的候选可查阅原件，不能再次确认', async () => {
    const candidate: PlotGraph = { ...graph(), session_id: 'old', status: 'draft_ready', turn_id: 't', artifact_id: 'a' };
    const actions = { projectId: 'p', sessionId: 's', workflow: vi.fn(), task: vi.fn(), open: vi.fn(), document: vi.fn() };
    vi.stubGlobal('fetch', vi.fn(async (url: string) => Response.json(url.includes('/plot-graphs?')
      ? { items: [candidate] } : candidate)));
    render(<ChapterActions.Provider value={actions}>
      <PlotWorkspace projectId="p" chapterId="ch" sessionId="s" onPrompt={vi.fn()} />
    </ChapterActions.Provider>);
    await screen.findByText('候选已生成');
    expect(screen.queryByRole('button', { name: /确认.*起草/ })).toBeNull();
    expect(screen.getByRole('button', { name: '查看剧情图 V5 的草稿' })).toBeTruthy();
  });
  it('相邻章正式衔接检查、忽略及正文落盘后重读同版承接，其他项目不受影响', async () => {
    const { writes } = setup();
    const reads = () => vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes('/continuity?')).length;
    await waitFor(() => expect(reads()).toBe(1));
    act(() => invalidateChapterRead('other', 'next'));
    expect(reads()).toBe(1);
    vi.spyOn(workflow, 'fetchLatestSeamReview').mockResolvedValue({ kind: 'ok', value: { seam_review: null } });
    vi.spyOn(workflow, 'runChapterSeamReview').mockResolvedValue({ kind: 'ok', seamReview: {
      chapter_id: 'next', prev_chapter_id: 'ch', findings: [{
        id: 'f1', rule_id: 'seam.time_jump', severity: 'warning', message: '时间跳变',
        waived: false, waivers: [], source: {},
      }],
    } } as never);
    vi.spyOn(workflow, 'waiveSeamFinding').mockResolvedValue({
      kind: 'ok', waiver: { id: 'w1', finding_id: 'f1', reason: '作者确认', scope: 'chapter' },
    });
    try {
      render(<ChapterSeamReviewPanel projectId="p" chapterId="next" />);
      await screen.findByText('暂无检查报告');
      fireEvent.click(screen.getByRole('button', { name: '检查章节衔接' }));
      await screen.findByText('时间跳变');
      await waitFor(() => expect(reads()).toBe(2));
      fireEvent.click(screen.getByRole('button', {name: '标记为有意跳跃'}));
      await waitFor(() => expect(reads()).toBe(3));
      act(() => invalidateChapterRead('p', 'next'));
      await waitFor(() => expect(reads()).toBe(4));
      expect(writes).toEqual([]);
    } finally {
      vi.restoreAllMocks();
    }
  });
  it('默认顺读，选中后才显示场景浮条，收起后可切关系图和确认', async () => {
    setup(graph(), { target: null });
    await screen.findByText('顺读');
    expect(screen.getByRole('button', { name: '顺读', pressed: true })).toBeTruthy();
    expect(screen.queryByLabelText('场景标题')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /第 2 场.*赴约/ }));
    expect((screen.getByLabelText('场景标题') as HTMLInputElement).value).toBe('赴约');
    fireEvent.click(screen.getByRole('button', { name: '收起场景编辑' }));
    expect(screen.queryByLabelText('场景标题')).toBeNull();
    click('关系图');
    expect(screen.getByText('测试画布')).toBeTruthy();
    expect(screen.getByRole('button', { name: /确认 V5/ })).toBeTruthy();
  });
  it('顺读收起后留在原处，屏幕阅读器能读出场景内容，全章仍显示选中的场次', async () => {
    const g = graph();
    g.nodes[1].action = '她往渡口跑去。';
    const { writes } = setup(g);
    const read = await screen.findByTestId('plot-reading');
    read.scrollTop = 320;
    fireEvent.click(within(read).getByRole('button', { name: /第 2 场.*赴约/ }));
    expect(read.scrollTop).toBe(320);
    fireEvent.click(within(read).getByRole('button', { name: /第 2 场.*赴约/, description: /她往渡口跑去/ }));
    click('全章');
    expect(screen.getByRole('button', { name: '多选场景 2', pressed: true }).textContent).toBe('02');
    expect(writes).toHaveLength(0);
  });

  it('空场旁可对照前后两场，普通相邻场次不自动变成因果', async () => {
    const g = graph();
    g.nodes.push({ id: 'gap', title: '' });
    g.routes[0].node_ids.splice(1, 0, 'gap');
    const { writes } = setup(g, { target: null });
    const read = await screen.findByTestId('plot-reading');
    fireEvent.click(within(read).getByRole('button', { name: /第 2 场.*待定场景/ }));
    expect(read.textContent).not.toMatch(/引出|导致/);
    expect(within(read).getByRole('button', { name: /上一场.*提灯/ })).toBeTruthy();
    fireEvent.click(within(read).getByRole('button', { name: /下一场.*赴约/ }));
    expect(document.activeElement).toBe(within(read).getByRole('button', { name: /第 3 场.*赴约/ }));
    expect((screen.getByLabelText('场景标题') as HTMLInputElement).value).toBe('赴约');
    expect(writes).toHaveLength(0);
  });

  it('三视图只投影当前路线的同一份剧情，切换、读因果、跳场都不触发写入', async () => {
    const g = graph();
    g.nodes[0].action = '她在窗边点起灯';
    g.nodes[0].outcome = '船夫看见了约好的信号';
    g.nodes[1].action = '船夫划船来接她';
    g.nodes[1].goal = '赶在封河前离开';
    g.nodes.push({ id: 'side', title: '另一条路' });
    g.routes.push({ id: 'r2', title: '备选', node_ids: ['a', 'side'] });
    g.edges = [
      { id: 'e', from: 'a', to: 'b', route_id: 'r', kind: 'cause', reason: '灯亮了，他才敢靠岸' },
      { id: 'f', from: 'a', to: 'side', route_id: 'r2', kind: 'echo', reason: '别的路线' },
    ];
    const { writes } = setup(g, { target: null });
    const read = await screen.findByTestId('plot-reading');
    expect(read.textContent).toContain('她在窗边点起灯');
    expect(read.textContent).toContain('船夫看见了约好的信号');
    expect(read.textContent).not.toMatch(/灯亮了|另一条路|别的路线/);
    click('全章');
    const summary = await screen.findByTestId('plot-overview');
    expect(summary.textContent).toContain('船夫看见了约好的信号');
    expect(summary.textContent).toContain('船夫划船来接她');
    expect(summary.textContent).not.toMatch(/另一条路|别的路线/);
    fireEvent.click(within(summary).getByRole('button', { name: /第 2 场.*赴约/ }));
    expect(document.activeElement).toBe(within(screen.getByTestId('plot-reading')).getByRole('button', { name: /第 2 场.*赴约/ }));
    expect(screen.getByTestId('plot-reading').textContent).toContain('赶在封河前离开');
    expect(screen.getByText('灯亮了，他才敢靠岸')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /接着第 1 场/ }));
    expect((screen.getByLabelText('场景标题') as HTMLInputElement).value).toBe('提灯');
    expect(screen.queryByText('别的路线')).toBeNull();
    click('关系图');
    expect(screen.getByTestId('test-graph').textContent).toContain('船夫看见了约好的信号');
    expect(screen.getByTestId('test-graph').textContent).not.toContain('另一条路');
    expect(writes).toHaveLength(0);
  });

  it('未保存的改写和选中项跟着视图走，撤销重做和保存仍由同一个缓冲区处理', async () => {
    const { writes } = setup();
    await screen.findByTestId('plot-reading');
    click('详情');
    fireEvent.change(screen.getByLabelText('结果'), { target: { value: '她错过了最后一班船' } });
    click('全章');
    expect(screen.getByTestId('plot-overview').textContent).toContain('她错过了最后一班船');
    click('关系图');
    expect(screen.getByTestId('test-graph').querySelector('[data-selected=true]')?.textContent).toContain('她错过了最后一班船');
    click('撤销');
    click('顺读');
    expect(screen.getByTestId('plot-reading').textContent).not.toContain('她错过了最后一班船');
    click('重做');
    expect(screen.getByTestId('plot-reading').textContent).toContain('她错过了最后一班船');
    expect(writes).toEqual([]);
    click('保存修改');
    await screen.findByText('V6');
    expect(writes).toHaveLength(1);
    expect(writes[0].body.content).toEqual({ ...contentOf(graph()), nodes: [graph().nodes[0],
      { ...graph().nodes[1], outcome: '她错过了最后一班船', modified_by: 'author' }] });
  });

  it('移出刚定位的空场后保留阅读位置，不自动展开第一场', async () => {
    const g = graph();
    g.nodes[1].title = '';
    g.issues = [{ code: 'unresolved_scene', node_id: 'b', message: '请补全未定场景。', blocking: true }];
    setup(g, { target: null });
    fireEvent.click(await screen.findByRole('button', { name: /第 2 场还没写/ }));
    click('移出本线');
    click('确认移出');
    expect(screen.queryByLabelText('场景标题')).toBeNull();
    expect(screen.queryByText(/要找的场景已不在/)).toBeNull();
    click('撤销');
    expect(screen.getByRole('button', { name: /第 2 场.*待定场景/ })).toBeTruthy();
    click('保存修改');
    await screen.findByText('V6');
  });

  it('共享场景改成当前路线专属后，顺读选中新场景，旧定位不报错', async () => {
    const g = graph();
    g.routes.push({ id: 'r2', title: '旁线', node_ids: ['b'] });
    setup(g);
    await screen.findByTestId('plot-reading');
    click('全章');
    click('顺读');
    click('复制为当前路线专属场景');
    expect(screen.queryByText(/要找的场景已不在/)).toBeNull();
    expect((screen.getByLabelText('场景标题') as HTMLInputElement).value).toBe('赴约');
    expect(screen.queryByText('共享')).toBeNull();
    click('保存修改');
    await screen.findByText('V6');
  });

  it('全章能改场次，定位空场时显示正确位置，撤销后还能找到原场次', async () => {
    const g = graph();
    g.nodes[1].title = '';
    g.issues = [{ code: 'unresolved_scene', node_id: 'b', message: '请补全未定场景。', blocking: true }];
    const { writes } = setup(g, { target: null });
    fireEvent.click(await screen.findByRole('button', { name: /第 2 场还没写/ }));
    expect((screen.getByLabelText('场景标题') as HTMLInputElement).value).toBe('');
    expect(screen.getByRole('button', { name: /确认 V5/ }).hasAttribute('disabled')).toBe(true);
    click('全章');
    fireEvent.click(screen.getByRole('button', { name: '上移第 2 场' }));
    expect(screen.getByRole('button', { name: /第 1 场.*待定场景/ })).toBeTruthy();
    click('撤销');
    expect(screen.getByRole('button', { name: /第 2 场.*待定场景/ })).toBeTruthy();
    expect(writes).toEqual([]);
    click('保存修改');
    await screen.findByText('V6');
    expect(writes[0].body.content).toEqual(contentOf(g));
  });
  it('空图页可主动请助手编排，手工与蓝图来源按需展开，点击前不发起生成', async () => {
    const onPlan = vi.fn();
    const fetch = vi.fn(async () => Response.json({ items: [] }));
    vi.stubGlobal('fetch', fetch);
    render(<PlotWorkspace projectId="p" chapterId="ch" sessionId="s" onPrompt={vi.fn()} onPlan={onPlan} />);
    await screen.findByText('请助手编排');
    expect(screen.queryByLabelText('图名')).toBeNull();
    expect(screen.queryByText('从章节蓝图建图')).toBeNull();
    expect(onPlan).not.toHaveBeenCalled();
    click('请助手编排');
    expect(onPlan).toHaveBeenCalledTimes(1);
    click('手工建图');
    expect(screen.getByText('新建空白图')).toBeTruthy();
    expect(screen.getByText('从章节蓝图建图')).toBeTruthy();
    expect(fetch).toHaveBeenCalledTimes(1);
  });
  it('首屏保留标题、局部推演和常驻确认，按需打开场景详情与更多操作', async () => {
    setup(graph(), { onPlan: vi.fn() });
    await screen.findByLabelText('场景标题');
    expect(screen.queryByText('请助手编排')).toBeNull();
    expect(screen.queryByLabelText('行动')).toBeNull();
    expect(screen.queryByText('版本历史')).toBeNull();
    expect(screen.getByText(/确认 V5.*起草/).closest('footer')?.classList.contains('sticky')).toBe(true);
    click('局部推演');
    expect(screen.getByLabelText('调整要求')).toBeTruthy();
    click('详情');
    expect(screen.getByLabelText('行动')).toBeTruthy();
    click('更多');
    expect(screen.getByText('版本历史')).toBeTruthy();
    expect(screen.getByText('新建图')).toBeTruthy();
  });
  it('起草结果未知，待审卡和工作区都需核对，不允许再次编辑或派发', async () => {
    const pending = { ...graph(), status: 'stale' as const, outcome: 'outcome_unknown' as const };
    const { writes } = setup(pending);
    expect((await screen.findByLabelText('场景标题')).hasAttribute('disabled')).toBe(true);
    expect(screen.getByText('起草结果待核对')).toBeTruthy();
    click('更多');
    expect(screen.getByText('重新绑定当前蓝图与底稿').hasAttribute('disabled')).toBe(true);
    click('已核对原回合和成果');
    expect(screen.getByText('重新绑定当前蓝图与底稿').hasAttribute('disabled')).toBe(false);
    expect(writes).toEqual([]);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ items: [pending] })));
    render(<PlotReviewCard projectId="p" sessionId="s" onOpen={vi.fn()} />);
    expect((await screen.findByTestId('plot-review-card')).textContent).toContain('起草结果待核对');
  });
  it('断网新建后关闭并重开，明确无回执后只用原始操作重试，不串项目', async () => {
    const writes: Record<string, unknown>[] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
      if (options.body) {
        writes.push(JSON.parse(String(options.body)));
        if (writes.length === 1) throw Error('离线');
        return Response.json(graph());
      }
      if (url.includes('/operations/')) return Response.json({}, { status: 404 });
      return url.includes('/plot-graphs/g?') ? Response.json(graph()) : Response.json({ items: [] });
    }));
    const props = { projectId: 'p', chapterId: 'ch', sessionId: 's', onPrompt: vi.fn() };
    const { rerender } = render(<PlotWorkspace {...props} />);
    fireEvent.change(await screen.findByLabelText('图名'), { target: { value: '山雨' } });
    click('新建空白图');
    await screen.findByText('核对新建结果');
    rerender(<PlotWorkspace {...props} projectId="p2" />);
    await screen.findByLabelText('图名');
    expect(screen.queryByText('核对新建结果')).toBeNull();
    rerender(<PlotWorkspace {...props} />);
    await screen.findByText('核对新建结果');
    click('核对新建结果');
    await screen.findByText('重试新建剧情图');
    expect(writes).toHaveLength(1);
    click('重试新建剧情图');
    await screen.findByTestId('plot-reading');
    expect(writes).toEqual([writes[0], writes[0]]);
    expect(writes[0]).toMatchObject({ title: '山雨', chapter_id: 'ch', session_id: 's' });
  });
  it('保存、关闭面板后引用携带最新版本，待审卡获刷新', async () => {
    const previous = usePlotNavigation.getState().refresh;
    const { unmount } = setup();
    const input = await screen.findByLabelText('场景标题');
    fireEvent.change(input, { target: { value: '换装' } });
    unmount();
    await waitFor(() => expect(usePlotNavigation.getState().refresh).toBeGreaterThan(previous));
    expect(await flushPlotForPrompt('p', 's', 'g', 5, ['b'])).toBe(6);
  });
  it('删除已引用节点后不能继续复用旧引用', async () => {
    setup();
    await screen.findByLabelText('场景标题');
    click('详情');
    click('移出本线');
    click('确认移出');
    await act(async () => {
      await expect(flushPlotForPrompt('p', 's', 'g', 5, ['b'])).rejects.toThrow('重新引用');
    });
  });
  it('定位稳定节点，编辑后引用到对话前保存，引用之后仍冲刷新修改', async () => {
    const { writes, props } = setup();
    const input = await screen.findByLabelText('场景标题');
    expect((input as HTMLInputElement).value).toBe('赴约');
    fireEvent.change(input, { target: { value: '拒绝赴约' } });
    click('引用到对话');
    await waitFor(() => expect(props.onPrompt).toHaveBeenCalledWith(expect.any(String), { graph_id: 'g', revision: 6, node_ids: ['b'] }));
    expect(writes[0].body.content).toMatchObject({ nodes: [{ id: 'a' }, { title: '拒绝赴约' }] });
    fireEvent.change(input, { target: { value: '烧信' } });
    await act(async () => { expect(await flushPlotForPrompt('p', 's', 'g', 6)).toBe(7); });
    expect(writes).toHaveLength(2);
  });
  it('未保存的版本不得连带确认，新版由作者单独确认', async () => {
    const { writes, props } = setup();
    fireEvent.change(await screen.findByLabelText('场景标题'), { target: { value: '夜行' } });
    expect(screen.getByRole('button', { name: /确认.*起草/ }).hasAttribute('disabled')).toBe(true);
    click('保存修改');
    await screen.findByRole('button', { name: /确认 V6.*起草/ });
    expect(writes).toHaveLength(1);
    click(/确认 V6.*起草/);
    await waitFor(() => expect(props.onConfirmed).toHaveBeenCalledTimes(1));
    expect(writes[1].body).toMatchObject({ expected_revision: 6, route_id: 'r', mode: 'new', session_id: 's' });
  });
  it('输入法合成期间不保存，列表可添加、复制、撤销与排序', async () => {
    const { writes } = setup();
    const title = await screen.findByLabelText('场景标题');
    fireEvent.compositionStart(title);
    fireEvent.change(title, { target: { value: 'deng' } });
    await expect(flushPlotForPrompt('p', 's', 'g', 5)).rejects.toThrow();
    expect(writes).toHaveLength(0);
    fireEvent.compositionEnd(title);
    click('全章');
    click('详情');
    click('前插');
    expect((screen.getByLabelText('场景标题') as HTMLInputElement).value).toBe('');
    click('撤销');
    click('复制场景');
    click('上移');
    click('保存修改');
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body.content).toMatchObject({ routes: [{ node_ids: expect.arrayContaining(['a', 'b']) }] });
  });
  it('编排回合中断时保留已保存场景，作者接管前不提交任何修改', async () => {
    const initial = noteAcceptedTurn(emptyProjection(), 'origin', '编排剧情');
    const stream = { sessionId: 's', projection: initial, status: 'live' as const, detail: null };
    useAgentStore.setState({ projectId: 'p', streams: { s: stream } });
    try {
      const { writes } = setup({ ...graph(), status: 'building', origin_turn_id: 'origin' });
      await screen.findByText('正在推演');
      const stopped = applyEvent(initial, { type: 'run_failed', turn_id: 'origin', sequence: 1 });
      act(() => useAgentStore.setState({ streams: { s: { ...stream, projection: stopped } } }));
      await screen.findByText('推演中断');
      expect(screen.getByText(/已保存 2 场/)).toBeTruthy();
      expect(screen.queryByText(/等待下一批/)).toBeNull();
      expect(writes).toEqual([]);
      click('接管编辑');
      await waitFor(() => expect(writes).toHaveLength(1));
      expect(writes[0].body).toMatchObject({ expected_revision: 5, content: contentOf(graph()) });
    } finally {
      act(() => useAgentStore.getState().reset());
    }
  });
  it('实时更新同图时保留全章视图与已选场景', async () => {
    const { refresh } = setup({ ...graph(), status: 'building' });
    await screen.findByTestId('plot-reading');
    click('全章');
    refresh({ ...graph(), revision: 6 });
    await screen.findByRole('button', { name: /确认 V6.*起草/ });
    expect(screen.queryByText('测试画布')).toBeNull();
    expect(screen.getByTestId('plot-overview')).toBeTruthy();
    expect((screen.getByLabelText('场景标题') as HTMLInputElement).value).toBe('赴约');
  });
  it('只读历史可另存，不用其他会话的确认', async () => {
    const { writes } = setup({ ...graph(), session_id: 'other' });
    expect((await screen.findByLabelText('场景标题')).hasAttribute('disabled')).toBe(true);
    expect(screen.queryByRole('button', { name: /确认.*起草/ })).toBeNull();
    click('另存为草稿');
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ session_id: 's', chapter_id: 'ch', content: contentOf(graph()) });
  });
  it('建议先显示差异，作者采用后才提交，未决建议阻止确认', async () => {
    const original = graph();
    const content = contentOf(original);
    content.nodes = [{ ...content.nodes[0], title: '放下灯' }, content.nodes[1]];
    const { writes } = setup({ ...original, proposals: [
      { id: 'prop', base_revision: 5, changed_node_ids: ['a'], content, reason: '减少偶然性' },
    ] });
    await screen.findByText('减少偶然性');
    expect(screen.getByRole('button', { name: /确认.*起草/ }).hasAttribute('disabled')).toBe(true);
    expect(writes).toHaveLength(0);
    click('采用整组');
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].url).toContain('/g/proposals/prop/resolve');
    expect(writes[0].body).toMatchObject({ expected_revision: 5, accept: true });
  });
});

it('确认后也能只读比较多线，公共场景只看一次，关闭回到原位不改确认', async () => {
  const g = graph();
  g.status = 'draft_ready';
  g.confirmation_id = 'author-confirmed';
  g.nodes.push({ id: 'x', title: '关窗' }, { id: 'meet', title: '汽笛响了' });
  g.routes[0].node_ids.push('meet');
  g.routes.push({ id: 'r2', title: '避而不见', node_ids: ['a', 'x', 'meet'] });
  const { writes } = setup(g);
  const button = await screen.findByRole('button', { name: '对照走向' });
  fireEvent.click(button);
  const comparison = within(await screen.findByTestId('plot-comparison'));
  expect(comparison.getAllByText('提灯')).toHaveLength(1);
  expect(comparison.getAllByText('汽笛响了')).toHaveLength(1);
  expect(comparison.getByText('关窗')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '结束对照' }));
  expect(screen.queryByTestId('plot-comparison')).toBeNull();
  expect(writes).toEqual([]);
  expect(g.confirmation_id).toBe('author-confirmed');
  expect(document.activeElement).toBe(button);
});

it('从场景换个走向预设下一场接回，内容只作为假设，不进入整章重写', async () => {
  const { writes } = setup(graph(), { target: { graphId: 'g', nodeId: 'a', token: 4 } });
  fireEvent.click(await screen.findByRole('button', { name: '换个走向' }));
  expect(await screen.findByText(/接回「赴约」/, { selector: 'p' })).toBeTruthy();
  expect(writes).toHaveLength(0);
});
