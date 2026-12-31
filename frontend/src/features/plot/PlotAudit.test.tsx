import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChapterActions } from '../chapters/ChapterActions';
import { PlotReviewCard } from '../agent/PlotReviewCard';
import { useAgentStore } from '../../state/agent';
import { usePlotNavigation } from '../plotNavigation';
import { PlotWorkspace } from './PlotWorkspace';
import type { PlotAudit, PlotGraph } from './types';

vi.mock('./PlotCanvas', () => ({ PlotCanvas: () => <div>画布</div> }));

const first: PlotGraph = {
  id: 'graph', project_id: 'p', chapter_id: 'ch', session_id: 's', workflow_id: 'graph',
  title: '渡口', status: 'review', mode: 'new', content_hash: 'hash', revision: 5,
  nodes: [{ id: 'a', title: '提灯', locked: true }, { id: 'b', title: '赴约', action: '登船' }], edges: [],
  routes: [{ id: 'r', title: '主线', node_ids: ['a', 'b'] }], selected_route_id: 'r',
  source: { kind: 'adopted' }, issues: [], proposals: [],
};

const report: PlotAudit = {
  id: 'audit', graph_id: 'graph', revision: 5, round: 0, total: 3, completed: 3, message: '', status: 'completed',
  issues: [
    { node_id: 'a', role: 'pacing', severity: 'low', message: '开场缺少压力', suggestion: '引入追兵', patch: { action: '逃离' } },
    { node_id: 'b', role: 'logic', severity: 'high', message: '缺失过河动机', suggestion: '赶去救人', patch: { action: '乘船救人' } },
  ],
};
const running: PlotAudit = { ...report, status: 'running', completed: 1, issues: [] };

function workspace(audit: PlotAudit, overrides: Partial<PlotGraph> = {}) {
  const graph = { ...first, audit_status: audit.status, audit_id: audit.id, ...overrides };
  const state = { graph, audit, writes: [] as { url: string; body: Record<string, unknown> }[] };
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (options.body) {
      const body = JSON.parse(String(options.body));
      state.writes.push({ url, body });
      if (url.includes('/audit/cancel')) state.audit = { ...running, status: 'canceled' };
      else if (url.includes('/audit')) state.audit = running;
      if (options.method === 'PATCH') state.graph = { ...state.graph, ...body.content, revision: state.graph.revision + 1 };
    }
    if (url.includes('/audit')) return Response.json(state.audit);
    if (url.includes('/graph?')) return Response.json(state.graph);
    return Response.json({ items: [state.graph] });
  }));
  const view = <PlotWorkspace projectId="p" chapterId="ch" sessionId="s" onPrompt={vi.fn()} />;
  const actions = { projectId: 'p', sessionId: 's', open: vi.fn(), task: vi.fn(), workflow: vi.fn(), document: vi.fn() };
  render(graph.status === 'draft_ready' || graph.status === 'applied' ? <ChapterActions.Provider value={actions}>{view}</ChapterActions.Provider> : view);
  return state;
}

const button = (name: RegExp | string) => screen.getByRole('button', { name });
const click = (name: RegExp | string) => fireEvent.click(button(name));
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('剧情图审查', () => {
  it('按故事顺序展示批注，旧报告用场景名和中文解释，改写前先让作者查看原文', async () => {
    const state = workspace({ ...report, issues: [
      { ...report.issues[1], node_id: 'n2', message: 'n2 的 knowledge_delta 写着她知道船名，可她刚到渡口。',
        suggestion: '把 n1 中看票根的动作挪到她开口前。' },
      { ...report.issues[0], node_id: 'n1' },
    ] }, {
      nodes: [{ ...first.nodes[0], id: 'n1' }, { ...first.nodes[1], id: 'n2' }],
      routes: [{ id: 'r', title: '主线', node_ids: ['n1', 'n2'] }],
    });
    fireEvent.click(await screen.findByRole('button', { name: '2 条建议' }));
    const panel = screen.getByRole('region', { name: '剧情审查' });
    expect(panel.textContent).not.toMatch(/n1|n2|knowledge_delta/);
    expect(panel.textContent).toContain('「提灯」中看票根');
    expect(panel.textContent!.indexOf('开场缺少压力')).toBeLessThan(panel.textContent!.indexOf('她知道船名'));
    expect(within(panel).getByRole('button', { name: /第 2 场.*赴约/ })).toBeTruthy();
    expect(screen.queryByText('乘船救人')).toBeNull();
    click('查看改动');
    expect(within(panel).getByText('登船')).toBeTruthy();
    expect(screen.getByText('乘船救人')).toBeTruthy();
    expect(state.writes).toHaveLength(0);
  });

  it('同一处空场只提示一次，使用实际场次，不暴露编号或建议作者改字段', async () => {
    const id = 'd14470c0-a95f-44d8-9c0a-e9475c818b91';
    const state = workspace({ ...report, issues: report.issues.map(i => ({
      ...i, node_id: id, message: 'position=2 的节点 d14470c0 无 title、action、goal，locked=false',
      suggestion: '补上此节点的 beat 或删除', patch: undefined,
    })) }, {
      nodes: [first.nodes[0], { id, title: '' }],
      routes: [{ id: 'r', title: '主线', node_ids: ['a', id] }],
    });
    fireEvent.click(await screen.findByRole('button', { name: '1 条建议' }));
    expect(button(/第 2 场.*未命名/)).toBeTruthy();
    expect(screen.getByRole('region', { name: '剧情审查' }).textContent).not.toMatch(/position|d14470c0|locked|beat|节点/);
    expect(within(screen.getByRole('region', { name: '剧情审查' })).getByText(/还没写/)).toBeTruthy();
    expect(state.writes).toHaveLength(0);
  });

  it('审查中继续允许编辑，禁止确认和重复派发，取消绑定当前审查', async () => {
    const state = workspace(running);
    await screen.findByText('审查中 1/3');
    expect(button(/确认 V5/).hasAttribute('disabled')).toBe(true);
    click('全章');
    click(/赴约/);
    expect(screen.getByLabelText('场景标题').hasAttribute('disabled')).toBe(false);
    expect(state.writes).toHaveLength(0);
    click(/审查中/);
    click('取消审查');
    await screen.findByText('审查已取消');
    expect(button(/确认 V5/).hasAttribute('disabled')).toBe(false);
    expect(state.writes).toEqual([{
      url: '/api/story/plot-graphs/graph/audit/cancel?project_id=p',
      body: { expected_revision: 5, operation_id: expect.any(String), session_id: 's', audit_id: 'audit' },
    }]);
  });

  it('手工图支持发起审查，仅传当前会话与版本，不提交模型或权限', async () => {
    const state = workspace({ ...report, id: '', status: 'idle', issues: [] }, { status: 'editing', session_id: '' });
    fireEvent.click(await screen.findByRole('button', { name: '审查剧情' }));
    await screen.findByText('审查中 1/3');
    expect(state.writes).toEqual([{
      url: '/api/story/plot-graphs/graph/audit?project_id=p',
      body: { expected_revision: 5, operation_id: expect.any(String), session_id: 's' },
    }]);
  });

  it('建议按节点折叠，可检查差异，采纳只改当前场景且沿用保存和撤销', async () => {
    const state = workspace(report);
    await screen.findByText('2 条建议');
    expect(screen.queryByText('缺失过河动机')).toBeNull();
    click(/赴约/);
    expect(screen.queryByText('缺失过河动机')).toBeNull();
    click('第 2 场的 1 条建议');
    expect(screen.getByText('缺失过河动机')).toBeTruthy();
    expect(screen.getByText('赶去救人')).toBeTruthy();
    click('查看改动');
    expect(screen.getByText(/乘船救人/)).toBeTruthy();
    expect(state.writes).toHaveLength(0);
    click('采纳建议');
    expect(screen.queryByText('2 条建议')).toBeNull();
    click('保存修改');
    await screen.findByText('V6');
    expect(state.writes[0].body).toMatchObject({
      expected_revision: 5, content: { nodes: [first.nodes[0], { id: 'b', action: '乘船救人', modified_by: 'author' }] },
    });
    click('撤销');
    click('详情');
    expect((screen.getByLabelText('行动') as HTMLTextAreaElement).value).toBe('登船');
    click('保存修改');
    await screen.findByText('V7');
  });

  it('锁定节点可查看审查意见，但不能直接修改', async () => {
    const state = workspace(report);
    await screen.findByText('2 条建议');
    click('全章');
    click('第 1 场的 1 条建议');
    expect(screen.getByText('开场缺少压力')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '采纳建议' })?.hasAttribute('disabled') ?? true).toBe(true);
    expect(state.writes).toHaveLength(0);
  });

  it('真实审查部分超时时保留完成计数，不能把审查当成全部完成', async () => {
    workspace({ ...report, status: 'timed_out', completed: 1, issues: [], message: '审查超时。' });
    await screen.findByText('审查超时 1/3');
    click('审查超时 1/3');
    expect(screen.getByText('审查超时。')).toBeTruthy();
    expect(screen.queryByText('本次没有新的建议。')).toBeNull();
  });

  const timeout: PlotAudit = {
    ...report, total: 2, completed: 1, status: 'timed_out', timed_out_roles: ['continuity'],
    issues: [report.issues[1]], message: '已完成的审查仍可查看。',
  };

  it.each(['review', 'draft_ready'] as const)('%s 超时保留有效意见，指明超时角色，仅重试对应的审查', async status => {
    const state = workspace(timeout, { status });
    fireEvent.click(await screen.findByRole('button', { name: '审查超时 1/2' }));
    expect(screen.getByText(/超时角色.*人物与设定/)).toBeTruthy();
    expect(screen.getByText(/补审只用已有材料/)).toBeTruthy();
    expect(screen.getByText('缺失过河动机')).toBeTruthy();
    expect(screen.queryByText('查看改动')).toBeNull();
    if (status === 'draft_ready') {
      expect(screen.getByText('查看草稿')).toBeTruthy();
      expect(screen.getByText(/不会修改已生成的草稿/)).toBeTruthy();
    }
    click('重试超时审查');
    await screen.findByText('审查中 1/3');
    expect(state.writes).toEqual([{
      url: '/api/story/plot-graphs/graph/audit?project_id=p',
      body: { expected_revision: 5, operation_id: expect.any(String), session_id: 's', retry_audit_id: 'audit' },
    }]);
    expect(screen.queryByText('缺失过河动机')).toBeNull();
  });

  it.each(['failed', 'unavailable', 'canceled', 'invalid_output'] as const)('已写入图补审 %s 可重试原补审，绑定最新报告', async status => {
    const state = workspace({ ...running, completed: 0, status, id: 'retry' }, { status: 'applied' });
    const names = { failed: '审查失败', unavailable: '审查不可用', canceled: '审查已取消', invalid_output: '审查输出无效' };
    fireEvent.click(await screen.findByRole('button', { name: names[status] }));
    await waitFor(() => expect(button('重试补审').hasAttribute('disabled')).toBe(false));
    click('重试补审');
    await screen.findByText('审查中 1/3');
    expect(state.writes[0].body).toMatchObject({ expected_revision: 5, retry_audit_id: 'retry' });
  });

  it('已写入图补审结果不确定时保留核对入口，不允许普通重试', async () => {
    const state = workspace({ ...running, status: 'outcome_unknown' }, { status: 'applied' });
    fireEvent.click(await screen.findByRole('button', { name: '审查结果待核对' }));
    click('重新核对');
    expect(screen.queryByText(/重新审查|重试补审/)).toBeNull();
    expect(state.writes).toHaveLength(0);
  });

  it('已写入的同一版保留原审查超时入口、本章回顾和只读重试', async () => {
    const state = workspace(timeout, { status: 'applied' });
    fireEvent.click(await screen.findByRole('button', { name: '审查超时 1/2' }));
    expect(screen.getByText('已应用')).toBeTruthy();
    expect(screen.getByText('本章回顾')).toBeTruthy();
    expect(screen.getByText('按写入前的剧情图和原稿审查，不会修改当前正文。')).toBeTruthy();
    expect(screen.queryByText('采纳建议')).toBeNull();
    const panel = screen.getByRole('region', { name: '剧情审查' });
    expect(panel.textContent!.indexOf('重试超时审查')).toBeLessThan(panel.textContent!.indexOf('缺失过河动机'));
    click('重试超时审查');
    await screen.findByText('审查中 1/3');
    expect(state.writes[0].body).toMatchObject({ expected_revision: 5, retry_audit_id: 'audit' });
  });

  it.each([{ session_id: 'other' }, { audit_status: 'stale' as const }, { audit_id: '' }])(
    '历史图不能在其他会话、来源已过期或无审查时补审 %o', async overrides => {
      const state = workspace(timeout, { status: 'applied', ...overrides });
      await screen.findByText('已应用');
      expect(screen.queryByText(/审查超时|重新审查|重试超时审查|审查剧情/)).toBeNull();
      expect(state.writes).toHaveLength(0);
    });

  it('起草后来源过期只允许重新审查全组，不复用超时任务或执行业务写入', async () => {
    const state = workspace({ ...report, status: 'stale', issues: [] }, { status: 'draft_ready' });
    fireEvent.click(await screen.findByRole('button', { name: '审查已过期' }));
    click('重新审查');
    await screen.findByText('审查中 1/3');
    expect(state.writes[0].body).toEqual({ expected_revision: 5, operation_id: expect.any(String), session_id: 's' });
  });

  it('切换到同图同版的新审查时不显示旧版意见，不接受迟到结果', async () => {
    const state = workspace(report);
    fireEvent.click(await screen.findByRole('button', { name: '2 条建议' }));
    expect(screen.getByText('缺失过河动机')).toBeTruthy();
    state.graph = { ...state.graph, audit_id: 'new', audit_status: 'running' };
    const read = globalThis.fetch;
    let finish!: () => void;
    vi.stubGlobal('fetch', (url: string, options: RequestInit) => url.includes('/audit')
      ? new Promise(resolve => { finish = () => resolve(Response.json({ ...running, id: 'new' })); })
      : read(url, options));
    act(() => { window.dispatchEvent(new Event('focus')); });
    await waitFor(() => expect(finish).toBeDefined());
    expect(screen.queryByText('缺失过河动机')).toBeNull();
    expect(button(/确认 V5/).hasAttribute('disabled')).toBe(true);
    finish();
    await screen.findByText('审查中 1/3');
  });

  it('起草后的完成报告可读且无法采纳、再次审查或重复起草', async () => {
    const state = workspace(report, { status: 'draft_ready' });
    fireEvent.click(await screen.findByRole('button', { name: '2 条建议' }));
    expect(screen.getByText('缺失过河动机')).toBeTruthy();
    expect(screen.queryByText(/查看改动|采纳建议|重新审查|确认 V5/)).toBeNull();
    expect(state.writes).toHaveLength(0);
  });

  it('重试提交断线后按最新报告恢复，不再次 POST 或把新报告当旧超时', async () => {
    const state = workspace(timeout);
    fireEvent.click(await screen.findByRole('button', { name: '审查超时 1/2' }));
    const submit = vi.fn(async (_url: string, options: RequestInit) => {
      if (options.body) {
        state.audit = { ...running, id: 'recovered' };
        throw new TypeError('已发送但未收到回包');
      }
      return Response.json(state.audit);
    });
    vi.stubGlobal('fetch', submit);
    click('重试超时审查');
    await screen.findByText('审查中 1/3');
    expect(screen.queryByText('核对审查')).toBeNull();
    expect(submit.mock.calls.filter(([, options]) => options.body)).toHaveLength(1);
  });

  it('页面重新联网时只补读报告，恢复同图同版的新审查', async () => {
    const state = workspace(timeout);
    await screen.findByText('审查超时 1/2');
    state.audit = { ...report, id: 'restored' };
    act(() => { window.dispatchEvent(new Event('online')); });
    await screen.findByText('2 条建议');
    expect(state.writes).toHaveLength(0);
  });

  it('部分审查按节点只读展示有效意见，作者可主动重新审查', async () => {
    const message = '人物与设定审查输出无效。';
    const state = workspace({ ...report, status: 'invalid_output', completed: 2, message });
    await screen.findByText('部分审查 2/3');
    click('第 2 场的 1 条建议');
    expect(screen.getByText(message)).toBeTruthy();
    expect(screen.getByText('缺失过河动机')).toBeTruthy();
    expect(screen.getByText('赶去救人')).toBeTruthy();
    expect(screen.queryByText('开场缺少压力')).toBeNull();
    click('查看全部');
    expect(screen.getByText('开场缺少压力')).toBeTruthy();
    expect(screen.queryByText(/乘船救人/)).toBeNull();
    expect(screen.queryByText('采纳建议')).toBeNull();
    expect(state.writes).toHaveLength(0);
    click('重新审查');
    await screen.findByText('审查中 1/3');
    expect(state.writes).toHaveLength(1);
    expect(screen.queryByText('缺失过河动机')).toBeNull();
  });

  it.each([[2, '部分审查 2/3'], [0, '审查输出无效']] as const)('输出无效且 %i 位返回空报告时不宣称通过', async (completed, label) => {
    workspace({ ...report, status: 'invalid_output', completed, issues: [] });
    fireEvent.click(await screen.findByRole('button', { name: label }));
    expect(button('重新审查')).toBeTruthy();
    expect(screen.queryByText('本次没有新的建议。')).toBeNull();
  });

  it('只在当前版本展示建议，过期回包不允许采纳', async () => {
    workspace({ ...report, revision: 4 });
    await screen.findByText('审查已过期');
    click(/审查已过期/);
    expect(screen.queryByText('缺失过河动机')).toBeNull();
    expect(screen.queryByText('采纳建议')).toBeNull();
    expect(button('重新审查')).toBeTruthy();
  });

  it('跟踪后台自动修正产生的新版本，点击确认前不发写入请求', async () => {
    const state = workspace(running);
    await screen.findByText('审查中 1/3');
    state.audit = { ...report, revision: 6, round: 1 };
    state.graph = { ...state.graph, revision: 6, audit_status: 'completed' };
    await waitFor(() => expect(button(/确认 V6/).hasAttribute('disabled')).toBe(false), { timeout: 4500 });
    expect(state.writes).toHaveLength(0);
  });

  it('审查结束即通知同版对话卡片刷新', async () => {
    const state = workspace(running);
    await screen.findByText('审查中 1/3');
    const token = usePlotNavigation.getState().refresh;
    state.audit = report;
    await screen.findByText('2 条建议', {}, { timeout: 4000 });
    expect(usePlotNavigation.getState().refresh).toBeGreaterThan(token);
  });

  it('后台结果未决时不宣称成功或自动重试', async () => {
    const state = workspace({ ...running, status: 'outcome_unknown' });
    await screen.findByText('审查结果待核对');
    click(/审查结果待核对/);
    expect(screen.queryByText('重新审查')).toBeNull();
    expect(state.writes).toHaveLength(0);
  });

  it('手动发起审查被拒绝时保留原因，重新核对不会重复提交', async () => {
    const state = workspace({ ...report, id: '', status: 'idle', issues: [] });
    await screen.findByText('审查剧情');
    const submit = vi.fn(async (_url: string, options: RequestInit) => options.body
      ? Response.json({ detail: { message: '子任务预算不足' } }, { status: 409 }) : Response.json(state.audit));
    vi.stubGlobal('fetch', submit);
    click('审查剧情');
    await screen.findByText('核对审查');
    click('核对审查');
    expect(screen.getByText('子任务预算不足')).toBeTruthy();
    click('重新核对');
    await screen.findByText('审查剧情');
    expect(submit.mock.calls.filter(([, options]) => options.body)).toHaveLength(1);
  });

  it('会话卡片不会在审查中催促作者确认，结束时同步一次子代理结果', async () => {
    const refresh = vi.spyOn(useAgentStore.getState(), 'refreshSession').mockResolvedValue();
    const status = { ...first, audit_status: 'running' };
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({ items: [status] })));
    render(<PlotReviewCard projectId="p" sessionId="s" onOpen={vi.fn()} />);
    const card = await screen.findByTestId('plot-review-card');
    expect(card.textContent).toContain('审查中');
    expect(card.textContent).not.toContain('待你确认');
    status.audit_status = 'completed';
    await waitFor(() => expect(card.textContent).toContain('待你确认'), { timeout: 4500 });
    expect(refresh).toHaveBeenCalledExactlyOnceWith('p', 's');
    refresh.mockRestore();
  });
});
