import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ReactFlowProps } from '@xyflow/react';
import { PlotWorkspace } from './PlotWorkspace';
import { boundaryLabel, NeighborCard, type Boundaries } from './PlotContinuity';
import { emptyProjection, noteAcceptedTurn } from '../../domain/agentStream';
import { useAgentStore } from '../../state/agent';
import type { PlotGraph, PlotNeighbor } from './types';
import { plotApi } from './services';

const flow = vi.hoisted(() => ({ current: {} as ReactFlowProps }));
vi.mock('@xyflow/react', async importOriginal => ({
  ...await importOriginal<typeof import('@xyflow/react')>(),
  Handle: () => null,
  ReactFlow: (props: ReactFlowProps) => {
    flow.current = props;
    return <>
      {props.nodes?.map(node => {
        const Card = props.nodeTypes?.[node.type!];
        return Card && <Card key={node.id} {...node} type={node.type!} isConnectable={false}
          selected={false} dragging={false} draggable={false} deletable={false} selectable={false}
          zIndex={1} positionAbsoluteX={0} positionAbsoluteY={0} />;
      })}
      {props.edges?.map(edge => <button key={edge.id} onClick={event => props.onEdgeClick?.(event, edge)}>{edge.label}</button>)}
    </>;
  },
}));

const previous: PlotNeighbor = {
  chapter_id: 'a', title: '夜雨', graph_id: 'ga', revision: 2, source: 'settlement', summary: '受伤后躲进车站',
  state: 'review', rows: [{ label: '地点', before: '旧车站', after: '码头' }],
  warnings: ['地点有变化'], can_plan: false, blocked_reason: '',
  scenes: [{ id: 'a1', title: '脱逃', summary: '转过小巷' }, { id: 'a2', title: '车站', summary: '躲进车厢' }],
};
const next: PlotNeighbor = {
  chapter_id: 'c', title: '归航', graph_id: null, revision: null, source: 'none', summary: '',
  state: 'unknown', rows: [], warnings: [], can_plan: true, blocked_reason: '', scenes: [],
};
function setup(opts: { locked?: boolean; stale?: boolean; applied?: boolean; first?: PlotNeighbor; second?: PlotNeighbor | null } = {}) {
  let graph: PlotGraph = {
    id: 'gb', project_id: 'p8', chapter_id: 'b', session_id: 's', workflow_id: 'gb',
    title: '离岸', status: opts.applied ? 'applied' : opts.stale ? 'stale' : 'review', mode: 'new', content_hash: 'hash', revision: 5,
    nodes: [{ id: 'b1', title: '启程', locked: opts.locked }, { id: 'b2', title: '起锚' }], edges: [],
    routes: [{ id: 'r', title: '主线', node_ids: ['b1', 'b2'] }], selected_route_id: 'r',
    source: { kind: 'proposal', blueprint_draft_id: 'draft' }, issues: [], proposals: [],
  };
  const onPrompt = vi.fn();
  const onNavigate = vi.fn();
  const onOpenDocuments = vi.fn();
  const writes: Record<string, unknown>[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (options.method === 'PATCH') {
      const body = JSON.parse(String(options.body));
      writes.push(body);
      graph = { ...graph, ...body.content, status: 'review', revision: graph.revision + 1 };
    }
    if (url.includes('/plot-graphs?')) return Response.json({ items: [graph] });
    if (url.includes('/plot-graphs/gb?')) return Response.json(graph);
    if (url.includes('/seam-review/latest?')) return Response.json({ seam_review: null });
    if (url.includes('/settlement?')) return Response.json({ effective_settlement: null, latest_settlement: null });
    if (url.includes('/gb/continuity?')) return Response.json({
      project_id: 'p8', chapter_id: 'b', graph_id: 'gb', revision: graph.revision,
      previous: opts.first ?? { ...previous, state: graph.status === 'stale' || opts.stale ? 'stale' : graph.nodes[0].intentional_jump ? 'intentional' : 'review' },
      next: opts.second === undefined ? next : opts.second,
    });
    return Response.json({}, { status: 404 });
  }));
  render(<PlotWorkspace projectId="p8" chapterId="b" sessionId="s" onPrompt={onPrompt} onNavigate={onNavigate}
    onOpenDocuments={onOpenDocuments} />);
  return { onPrompt, onNavigate, onOpenDocuments, writes };
}

afterEach(() => vi.unstubAllGlobals());

describe('顺读章界', () => {
  function boundaries(): Boundaries {
    return { previous, next, dirty: false, open: vi.fn(), navigate: vi.fn(), allowPlan: true };
  }

  it('保留上章末句和下章首句，隐藏重复的章名和长篇余文', () => {
    const neighbor = boundaries();
    const last = '他终于说出了那个名字。';
    const first = '她听见了。';
    neighbor.previous = { ...previous, source: 'candidate', summary: '远处的钟声。' + '先前的事。'.repeat(30) + last };
    neighbor.next = { ...next, title: '第三章　归航', source: 'document',
      summary: '# 第三章 归航 ' + first + '码头。'.repeat(32) + '下章尾声。' };
    render(<>
      <NeighborCard reading side="previous" boundaries={neighbor} expanded={false} toggle={vi.fn()} />
      <NeighborCard reading side="next" boundaries={neighbor} expanded={false} toggle={vi.fn()} />
    </>);
    const before = screen.getByTestId('plot-boundary-previous');
    const after = screen.getByTestId('plot-boundary-next');
    expect(before.textContent).toContain('上章结尾');
    expect(before.textContent).toContain('临时待审稿');
    expect(before.textContent).toContain(last);
    expect(before.textContent).not.toContain('远处');
    expect(within(before).getByRole('button', { name: '查看上章承接',
      description: /临时待审稿.*他终于说出了那个名字/ })).toBeTruthy();
    expect(after.textContent).toContain('下章开头');
    expect(after.textContent).toContain('正文');
    expect(after.textContent).toContain(first);
    expect(after.textContent?.match(/归航/g)).toHaveLength(1);
    expect(after.textContent).not.toMatch(/#|下章尾声/);
    fireEvent.click(within(before).getByLabelText('查看上章承接'));
    expect(neighbor.open).toHaveBeenCalledWith('previous');
    fireEvent.click(within(after).getByText('编排下一章'));
    expect(neighbor.navigate).toHaveBeenCalledWith({ chapterId: 'c', graphId: '', plan: true, title: neighbor.next.title });
  });

  it('全章和关系图里的下章预览也只显示一次章名', () => {
    const neighbor = boundaries();
    neighbor.next = { ...next, title: '第三章 归航', source: 'document', summary: '# 第三章 归航 灯灭了。' };
    for (const list of [true, false]) {
      const { container, unmount } = render(<NeighborCard list={list} side="next" boundaries={neighbor} expanded={false} toggle={vi.fn()} />);
      expect(container.textContent).not.toContain('#');
      expect(container.textContent?.match(/归航/g)).toHaveLength(1);
      expect(container.textContent).toContain('灯灭了。');
      unmount();
    }
  });

  it('区分结算悬念和下章剧情预览，展开后仍可跳至场景', () => {
    const neighbor = boundaries();
    neighbor.next = { ...next, source: 'plot', graph_id: 'gc', summary: '掀开帘子',
      scenes: [{ id: 'c1', title: '掀开帘子', summary: '她认出了失踪的船夫。' }] };
    render(<>
      <NeighborCard reading side="previous" boundaries={neighbor} expanded={false} toggle={vi.fn()} />
      <NeighborCard reading side="next" boundaries={neighbor} expanded toggle={vi.fn()} />
    </>);
    const before = screen.getByTestId('plot-boundary-previous');
    expect(before.textContent).toContain('章末回顾');
    expect(before.textContent).toContain('受伤后躲进车站');
    expect(before.textContent).not.toContain('躲进车厢');
    const after = screen.getByTestId('plot-boundary-next');
    expect(after.textContent).toContain('剧情图');
    fireEvent.click(within(after).getByRole('button', { name: '打开下章' }));
    expect(neighbor.navigate).toHaveBeenCalledWith({ chapterId: 'c', graphId: 'gc' });
    expect(within(after).getByLabelText('查看下章承接').textContent).toContain('她认出了失踪的船夫。');
    const list = screen.getByLabelText('下章场景');
    expect(list.id).toBeTruthy();
    expect(screen.getByLabelText('收起下章场景').getAttribute('aria-controls')).toBe(list.id);
    fireEvent.click(within(list).getByRole('button'));
    expect(neighbor.navigate).toHaveBeenCalledWith({ chapterId: 'c', graphId: 'gc', nodeId: 'c1' });
  });

  it('只有标题时不猜正文，无来源时不借用其他场景，未保存时不宣称已对齐', () => {
    const neighbor = boundaries();
    neighbor.previous = { ...previous, source: 'none', summary: '', state: 'aligned' };
    neighbor.next = { ...next, source: 'document', summary: '归航' };
    neighbor.dirty = true;
    render(<>
      <NeighborCard reading side="previous" boundaries={neighbor} expanded={false} toggle={vi.fn()} />
      <NeighborCard reading side="next" boundaries={neighbor} expanded={false} toggle={vi.fn()} />
    </>);
    const before = screen.getByTestId('plot-boundary-previous');
    expect(before.textContent).toContain('保存后核对');
    expect(before.textContent).not.toMatch(/车站|承接正常/);
    expect(screen.getByTestId('plot-boundary-next').textContent?.match(/归航/g)).toHaveLength(1);
  });
});

describe('画布跨章承接', () => {
  it('上章承接已过期、下章有重句时，两端仍分别显示本轮对话已核对，不冒充正式通过', async () => {
    const reviewed: Partial<PlotNeighbor> = {
      chat_review: { status: 'current', session_id: 's', turn_id: 't' },
      seam_review: { status: 'unchecked', count: 0, available: true },
    };
    const { writes, onPrompt } = setup({
      first: { ...previous, ...reviewed, state: 'stale' },
      second: { ...next, ...reviewed, state: 'review', source: 'document',
        auto_check: { before: 'document', after: 'document', checked: ['repetition'], flagged: ['repetition'] } },
    });
    await screen.findByTestId('plot-boundary-previous');
    for (const view of ['顺读', '全章', '关系图']) {
      fireEvent.click(screen.getByRole('button', { name: view }));
      expect(screen.getByText('承接已过期')).toBeTruthy();
      expect(screen.getAllByText('对话已核对')).toHaveLength(2);
      expect(screen.getByText(/自动核对.*两句相似/)).toBeTruthy();
      expect(screen.queryByText(/待核对|衔接检查通过/)).toBeNull();
      const upper = within(screen.getByTestId('plot-boundary-previous'));
      fireEvent.click(upper.getByRole('button', { name: '查看核对意见' }));
      const detail = within(screen.getByLabelText('跨章承接'));
      expect(detail.getByRole('tab', { name: '对话意见' }).getAttribute('aria-selected')).toBe('true');
      expect(detail.getByText('承接已过期')).toBeTruthy();
      fireEvent.click(detail.getByLabelText('收起跨章承接'));
    }
    expect(writes).toEqual([]);
    expect(onPrompt).not.toHaveBeenCalled();
  });

  it('正式检查有提醒、上章承接过期、对话已核对可以同时存在，各自打开对应详情', async () => {
    setup({ first: { ...previous, state: 'stale',
      chat_review: { status: 'current', session_id: 's', turn_id: 't' },
      seam_review: { status: 'issues', count: 2, available: true },
    } });
    const upper = within(await screen.findByTestId('plot-boundary-previous'));
    expect(upper.getByText('承接已过期')).toBeTruthy();
    expect(upper.getByText('对话已核对')).toBeTruthy();
    fireEvent.click(upper.getByRole('button', { name: '2 条衔接提醒' }));
    expect(screen.getByRole('tab', { name: '衔接检查' }).getAttribute('aria-selected')).toBe('true');
    await screen.findByText('暂无检查报告');
  });

  it('打开图便可核对两端，点提醒直接对照原句，邻章保存后原图就地重算', async () => {
    const first: PlotNeighbor = { ...previous, state: 'review',
      auto_check: { before: 'settlement', after: 'plot', checked: ['time', 'location'], flagged: ['location'] } };
    const second: PlotNeighbor = { ...next, state: 'review', source: 'document',
      rows: [
        { label: '相似句', before: '窗前的灯亮着，她没有再开口。', after: '窗前的灯还亮着，她没有再开口。' },
        { label: '衔接', before: '她关上门。窗前的灯亮着，她没有再开口。', after: '# 归航 窗前的灯还亮着，她没有再开口。夜深了。' },
      ],
      auto_check: { before: 'document', after: 'document', checked: ['repetition'], flagged: ['repetition'] },
      chat_review: { status: 'current', session_id: 's', turn_id: 't' } };
    const { writes, onPrompt } = setup({ first, second });
    const upper = within(await screen.findByTestId('plot-boundary-previous'));
    const lower = within(screen.getByTestId('plot-boundary-next'));
    expect(upper.getByText(/自动核对.*地点有变化/)).toBeTruthy();
    expect(lower.getByText('对话已核对')).toBeTruthy();
    expect(lower.queryByText('衔接检查通过')).toBeNull();
    fireEvent.click(lower.getByRole('button', { name: /自动核对.*两句相似/ }));
    const detail = within(screen.getByLabelText('跨章承接'));
    expect(detail.getByText('窗前的灯亮着，她没有再开口。')).toBeTruthy();
    expect(detail.getByText('窗前的灯还亮着，她没有再开口。')).toBeTruthy();
    const context = detail.getByText('查看前后文').closest('details')!;
    expect(context.open).toBe(false);
    fireEvent.click(detail.getByText('查看前后文'));
    expect(context.open).toBe(true);
    expect(context.textContent).toContain('夜深了。');
    expect(context.textContent).not.toContain('# 归航');
    expect(detail.getByText(/本章正文.*下章正文/)).toBeTruthy();
    expect(detail.getByRole('tab', { name: '承接对照' }).getAttribute('aria-selected')).toBe('true');
    fireEvent.click(detail.getByLabelText('收起跨章承接'));
    for (const mode of ['全章', '关系图', '顺读']) {
      fireEvent.click(screen.getByRole('button', { name: mode }));
      expect(screen.getAllByText(/自动核对.*两句相似/)).toHaveLength(1);
    }
    second.rows = [];
    second.auto_check!.flagged = [];
    fireEvent.focus(window);
    await screen.findByText(/自动核对.*未见重句/);
    expect(screen.queryByText(/两句相似/)).toBeNull();
    expect(vi.mocked(fetch).mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true);
    expect(onPrompt).not.toHaveBeenCalled();
    expect(writes).toEqual([]);
  });

  it('下章仅采用了蓝图时，明示自动核对的依据且保留编排入口', async () => {
    setup({ second: { ...next, source: 'blueprint', summary: '渡船',
      auto_check: { before: 'plot', after: 'blueprint', checked: ['location'], flagged: ['location'] } } });
    const card = within(await screen.findByTestId('plot-boundary-next'));
    expect(card.getByRole('button', { name: '编排下一章' })).toBeTruthy();
    fireEvent.click(card.getByRole('button', { name: /自动核对.*地点有变化/ }));
    expect(within(screen.getByLabelText('跨章承接')).getByText(/本章剧情图.*下章蓝图计划/)).toBeTruthy();
  });

  it('未保存图和有意跳跃都不挂自动核对，单独核对时间不声称正文通过', () => {
    const item: PlotNeighbor = { ...previous, state: 'unknown',
      auto_check: { before: 'plot', after: 'plot', checked: ['time'], flagged: [] } };
    expect(boundaryLabel(item, false).title).toMatch(/自动核对.*时间一致/);
    expect(boundaryLabel(item, true).title).toBe('保存后核对');
    expect(boundaryLabel({ ...item, state: 'intentional' }, false).title).toBe('有意跳跃');
    expect(boundaryLabel({ ...item, state: 'stale' }, false).title).toBe('承接已过期');
  });
  it('两处核对指向同一份对话意见，回顾和衔接检查分别定位到章对的前章和后章', async () => {
    const projection = noteAcceptedTurn(emptyProjection(), 't', '核对第二章的上章结尾和下章开头');
    Object.assign(projection.turns.t, { outcome: 'succeeded', assistantText: '**灯光**前后不一致。', answerFinal: true });
    useAgentStore.setState({ projectId: 'p8', streams: { s: { sessionId: 's', projection, status: 'live', detail: null } } });
    const reviewed: Partial<PlotNeighbor> = {
      source: 'document', state: 'review', settlement_stale: true, plan_issue_count: 0,
      warnings: [],
      chat_review: { session_id: 's', turn_id: 't', status: 'current' },
      seam_review: { status: 'unchecked', count: 0, available: true },
    };
    try {
      const { writes, onPrompt } = setup({ applied: true,
        first: { ...previous, ...reviewed },
        second: { ...next, ...reviewed },
      });
      for (const [side, label, before, after] of [['previous', '上章', 'a', 'b'], ['next', '本章', 'b', 'c']]) {
        const card = within(await screen.findByTestId('plot-boundary-' + side));
        expect(card.getByText('对话已核对').closest('button')).toBe(card.getByRole('button', { name: '查看核对意见' }));
        expect(card.queryByText(/待核对|核对通过/)).toBeNull();
        fireEvent.click(card.getByRole('button', { name: '查看核对意见' }));
        const panel = within(screen.getByLabelText('跨章承接'));
        expect(panel.getByText('灯光').tagName).toBe('STRONG');
        fireEvent.click(panel.getByRole('tab', { name: '衔接检查' }));
        await panel.findByText('暂无检查报告');
        expect(fetch).toHaveBeenCalledWith('/api/story/chapters/' + after + '/seam-review/latest?project_id=p8&prev_chapter_id=' + before, expect.anything());
        fireEvent.click(panel.getByLabelText('收起跨章承接'));
        fireEvent.click(card.getByRole('button', { name: label + '回顾待更新' }));
        await screen.findByText('尚无可用的章末回顾');
        expect(fetch).toHaveBeenCalledWith('/api/story/chapters/' + before + '/settlement?project_id=p8', expect.anything());
        fireEvent.click(screen.getByRole('tab', { name: '承接对照' }));
        expect(screen.queryByText(/上章结算已过期/)).toBeNull();
        fireEvent.click(screen.getByLabelText('收起跨章承接'));
      }
      for (const view of ['全章', '关系图']) {
        fireEvent.click(screen.getByRole('button', { name: view }));
        expect(screen.getAllByText('对话已核对')).toHaveLength(2);
        fireEvent.click(screen.getAllByText('对话已核对')[1]);
        expect(within(screen.getByLabelText('跨章承接')).getByRole('tab', { name: '对话意见' })
          .getAttribute('aria-selected')).toBe('true');
        fireEvent.click(screen.getByLabelText('收起跨章承接'));
      }
      expect(writes).toHaveLength(0);
      expect(onPrompt).not.toHaveBeenCalled();
      expect(vi.mocked(fetch).mock.calls.every(([, init]) => init?.method === 'GET')).toBe(true);
    } finally {
      act(() => useAgentStore.getState().reset());
    }
  });

  it('正式结果和正文变化各自有明确提示，不遮住版本过期、剧情过渡和有意跳跃', () => {
    const chat = { session_id: 's', turn_id: 't', status: 'current' as const };
    const checked: PlotNeighbor = { ...previous, state: 'unknown', plan_issue_count: 0, chat_review: chat,
      seam_review: { status: 'passed', count: 0, available: true } };
    expect(boundaryLabel(checked, false).title).toBe('衔接检查通过');
    expect(boundaryLabel({ ...checked, state: 'review', settlement_stale: true }, false).title).toBe('衔接检查通过');
    expect(boundaryLabel({ ...checked, state: 'review', plan_issue_count: 1 }, false).title).toBe('剧情过渡待确认');
    expect(boundaryLabel({ ...checked, state: 'stale' }, false).title).toBe('承接已过期');
    expect(boundaryLabel({ ...checked, state: 'intentional' }, false).title).toBe('有意跳跃');
    expect(boundaryLabel(checked, true).title).toBe('保存后核对');
    expect(boundaryLabel({ ...checked, seam_review: { status: 'issues', count: 2, available: true } }, false).title).toBe('2 条衔接提醒');
    expect(boundaryLabel({ ...checked, seam_review: { status: 'waived', count: 0, available: true } }, false).title).toBe('提醒已忽略');
    expect(boundaryLabel({ ...checked, chat_review: undefined, seam_review: { status: 'stale', count: 0, available: true } }, false).title).toBe('需重新核对');
    expect(boundaryLabel({ ...checked, seam_review: undefined, chat_review: { ...chat, status: 'stale' } }, false).title).toBe('需重新核对');
  });
  it('顺读默认显示上章结算和下章正文，切换视图后仍能核对同两章', async () => {
    const { writes } = setup({ second: { ...next, source: 'document', summary: '# 归航 她踏上了岸。' } });
    const previousCard = await screen.findByTestId('plot-boundary-previous');
    expect(previousCard.textContent).toContain('上章结尾');
    expect(previousCard.textContent).toContain('章末回顾');
    const nextCard = screen.getByTestId('plot-boundary-next');
    expect(nextCard.textContent).toContain('下章开头');
    expect(nextCard.textContent).toContain('她踏上了岸。');
    expect(nextCard.textContent).not.toContain('#');
    for (const mode of ['全章', '关系图', '顺读']) {
      fireEvent.click(screen.getByRole('button', { name: mode }));
      expect(screen.getByTestId('plot-boundary-previous').textContent).toContain('夜雨');
      expect(screen.getByTestId('plot-boundary-next').textContent).toContain('归航');
    }
    expect(writes).toHaveLength(0);
  });

  it('承接与上下章均为只读投影，可点边核对、折叠浏览并定位到场景', async () => {
    const { onNavigate, writes } = setup();
    fireEvent.click(await screen.findByRole('button', { name: '关系图' }));
    const boundary = await screen.findByTestId('plot-boundary-previous');
    expect(within(boundary).getByText('受伤后躲进车站')).toBeTruthy();
    expect(screen.queryByLabelText('跨章承接')).toBeNull();
    expect(screen.queryByText('脱逃')).toBeNull();
    expect(flow.current.nodes?.filter(n => n.draggable === false && n.connectable === false)).toHaveLength(2);
    fireEvent.click(screen.getByText('待核对'));
    const panel = screen.getByLabelText('跨章承接');
    expect(within(panel).getByText('地点有变化')).toBeTruthy();
    expect(within(panel).getByText('旧车站')).toBeTruthy();
    expect(within(panel).getByText('码头')).toBeTruthy();
    fireEvent.keyDown(panel, { key: 'Escape' });
    expect(screen.queryByLabelText('跨章承接')).toBeNull();
    fireEvent.click(screen.getByLabelText('展开上章场景'));
    fireEvent.click(screen.getByText('脱逃'));
    await waitFor(() => expect(onNavigate).toHaveBeenCalledWith({ chapterId: 'a', graphId: 'ga', nodeId: 'a1' }));
    expect(writes).toHaveLength(0);
    fireEvent.click(screen.getByLabelText('收起上章场景'));
    expect(screen.queryByText('脱逃')).toBeNull();
  });

  it('只对本章首场局部重推，标记和撤销跳跃走原版本缓冲区', async () => {
    const { onPrompt, writes } = setup();
    fireEvent.click(await screen.findByLabelText('查看上章承接'));
    fireEvent.click(screen.getByText('重推首场'));
    await waitFor(() => expect(onPrompt).toHaveBeenCalledWith(expect.stringContaining('承接'), {
      graph_id: 'gb', revision: 5, node_ids: ['b1'],
    }));
    fireEvent.click(screen.getByLabelText('查看上章承接'));
    fireEvent.click(screen.getByText('标记有意跳跃'));
    await screen.findByText('有意跳跃');
    expect(writes).toHaveLength(1);
    expect(writes[0]).toMatchObject({ expected_revision: 5, content: {
      nodes: [{ id: 'b1', intentional_jump: true }, { id: 'b2' }], edges: [],
    } });
    fireEvent.click(screen.getByLabelText('查看上章承接'));
    fireEvent.click(screen.getByText('撤销有意跳跃'));
    await waitFor(() => expect(writes).toHaveLength(2));
    expect((writes[1].content as PlotGraph).nodes[0]).not.toHaveProperty('intentional_jump');
  });

  it('过期须先重新绑定原提案，锁定首场不能跳过或重推', async () => {
    const { writes } = setup({ stale: true, locked: true, second: null });
    fireEvent.click(await screen.findByLabelText('查看上章承接'));
    expect(screen.queryByTestId('plot-boundary-next')).toBeNull();
    expect(screen.queryByText('新建下一章')).toBeNull();
    expect(screen.getByText('重推首场').closest('button')?.disabled).toBe(true);
    expect(screen.getByText('标记有意跳跃').closest('button')?.disabled).toBe(true);
    fireEvent.click(screen.getByText('重新绑定来源'));
    await waitFor(() => expect(writes[0]).toMatchObject({ rebind: true, expected_revision: 5, blueprint_draft_id: 'draft' }));
    expect((writes[0].content as PlotGraph).nodes).toHaveLength(2);
  });

  it('无图的下一章可以预填编排', async () => {
    const { onNavigate, writes } = setup();
    fireEvent.click(await screen.findByText('编排下一章'));
    await waitFor(() => expect(onNavigate).toHaveBeenCalledWith({ chapterId: 'c', graphId: '', plan: true, title: '归航' }));
    expect(writes).toHaveLength(0);
  });

  it('末章已应用可打开文稿创建下一章，不写入章节或调用助手', async () => {
    const { onOpenDocuments, onPrompt, writes } = setup({ second: null, applied: true });
    fireEvent.click(await screen.findByText('新建下一章'));
    expect(onOpenDocuments).toHaveBeenCalledOnce();
    expect(onPrompt).not.toHaveBeenCalled();
    expect(writes).toHaveLength(0);
  });

  it('从其他窗口返回后重读承接，前章已改时立即阻止旧版确认', async () => {
    const opts = { stale: false };
    setup(opts);
    await screen.findByTestId('plot-boundary-previous');
    opts.stale = true;
    fireEvent.focus(window);
    await screen.findByText('承接已过期');
    expect(screen.getByText('确认 V5 并起草').closest('button')?.disabled).toBe(true);
  });

  it('展示连写阻断理由，全章模式仍可访问', async () => {
    setup({ second: { ...next, can_plan: false, blocked_reason: '等待上一章应用' } });
    await screen.findByTestId('plot-boundary-next');
    fireEvent.click(screen.getByLabelText('查看下章承接'));
    expect(screen.getByText('等待上一章应用')).toBeTruthy();
    expect(screen.queryByText('编排下一章')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '全章' }));
    expect(screen.queryByLabelText('跨章承接')).toBeNull();
    fireEvent.click(screen.getByLabelText('查看上章承接'));
    expect(screen.getByLabelText('跨章承接')).toBeTruthy();
  });

  it.each([{ project_id: 'other' }, { chapter_id: 'other' }, { graph_id: 'other' }, { revision: 4 },
    { next: { ...next, auto_check: { before: 'document', after: 'plot', checked: ['time'], flagged: ['location'] } } },
    { previous: { ...previous, auto_check: { before: 'document', after: 'document', checked: ['model'], flagged: [] } } },
    { previous: { ...previous, chat_review: { session_id: 'other', turn_id: 't', status: 'current' } } },
    { next: { ...next, seam_review: { status: 'passed', count: -1, available: true } } },
    { next: { ...next, settlement_stale: 'false' } },
    { previous: { ...previous, rows: [{ label: '时间', before: {}, after: '次日' }] } }])(
    '拒绝越界、过期或错误结构 %o', async patch => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({
        project_id: 'p', chapter_id: 'b', graph_id: 'gb', revision: 5, previous, next, ...patch,
      })));
      await expect(plotApi('p', 'b').continuity('gb', 5)).rejects.toMatchObject({ kind: 'refused' });
    });

  it('核对待审稿时绑定浏览会话，未选择会话时明确传入空值', async () => {
    const fetch = vi.fn(async () => Response.json({ project_id: 'p', chapter_id: 'b', graph_id: 'gb', revision: 5, previous, next }));
    vi.stubGlobal('fetch', fetch);
    await plotApi('p', 'b').continuity('gb', 5, 's / b');
    await plotApi('p', 'b').continuity('gb', 5, null);
    expect(fetch).toHaveBeenNthCalledWith(1, '/api/story/plot-graphs/gb/continuity?project_id=p&session_id=s+%2F+b', expect.anything());
    expect(fetch).toHaveBeenNthCalledWith(2, '/api/story/plot-graphs/gb/continuity?project_id=p&session_id=', expect.anything());
  });
});
