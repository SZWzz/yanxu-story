import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import * as plans from '../../../services/plans';
import { PlanPanel } from './PlanPanel';
import { requestPlanDraft, usePlanDraftRequest } from './planDraftRequest';

vi.mock('../../../services/plans', async (original) => ({
  ...await original<typeof import('../../../services/plans')>(),
  getPlanCapability: vi.fn(), listPlans: vi.fn(), readPlan: vi.fn(), readPlanSteps: vi.fn(), readPlanBudget: vi.fn(),
}));
beforeEach(() => {
  vi.clearAllMocks();
  usePlanDraftRequest.setState({ target: null });
  vi.mocked(plans.getPlanCapability).mockResolvedValue({ available: true, config_enabled: true } as never);
  vi.mocked(plans.listPlans).mockResolvedValue([{ plan_id: 'plan1' }] as never);
  vi.mocked(plans.readPlan).mockResolvedValue({
    plan_id: 'plan1', title: '核对灯塔', goal: '给出待审摘要', revision: 1, status: 'reviewing', approvals: [],
    steps: [{ step_id: 's1', title: '读灯塔资料', instruction: '只读取旧港灯塔，不改正文也不补充事实。', depends_on: [],
      acceptance: [{ criterion_id: 'has-candidate', verifier_id: 'plan.candidate_present', verifier_version: '1' }] }],
  } as never);
  vi.mocked(plans.readPlanSteps).mockResolvedValue([{ step_id: 's1', title: '读灯塔资料', depends_on: [], state: 'ready', material_decisions: [] }] as never);
  vi.mocked(plans.readPlanBudget).mockResolvedValue([]);
});
it('计划入口按项目和会话匹配，首次会话挂载也能接住命令', async () => {
  vi.mocked(plans.listPlans).mockResolvedValue([]);
  requestPlanDraft('beta', 'new-session');
  const view = render(<PlanPanel projectId="alpha" sessionId="session1" />);
  await waitFor(() => expect(plans.listPlans).toHaveBeenCalled());
  expect(screen.queryByRole('dialog')).toBeNull();
  view.rerender(<PlanPanel projectId="beta" sessionId="new-session" />);
  await screen.findByRole('dialog', { name: '拟定执行计划' });
  expect(usePlanDraftRequest.getState().target).toBeNull();
  view.rerender(<PlanPanel projectId="alpha" sessionId="session1" />);
  await waitFor(() => expect(plans.getPlanCapability).toHaveBeenCalledTimes(3));
  expect(screen.queryByRole('dialog')).toBeNull();
});
it('计划步骤挂起等待批准时显示确认提示，区别于结果未知', async () => {
  vi.mocked(plans.readPlanSteps).mockResolvedValue([
    { step_id: 's1', title: '写文件', depends_on: [], state: 'claimed', run_status: 'suspended', material_decisions: [] },
  ] as never);
  render(<PlanPanel projectId="alpha" sessionId="session1" />);
  const steps = await screen.findByRole('list', { name: '计划步骤' });
  expect(steps.textContent).toContain('等待作者批准');
  expect(steps.textContent).not.toMatch(/状态待核对|suspended/);
});
it('按标题说明需要先完成哪些步骤', async () => {
  vi.mocked(plans.readPlanSteps).mockResolvedValue([
    { step_id: 'step_abc', title: '读灯塔资料', depends_on: [], state: 'ready', material_decisions: [] },
    { step_id: 'step_xyz', title: '整理线索', depends_on: ['step_abc'], state: 'pending', material_decisions: [] },
  ] as never);
  render(<PlanPanel projectId="alpha" sessionId="session1" />);
  const steps = await screen.findByRole('list', { name: '计划步骤' });
  expect(steps.textContent).toContain('先完成「读灯塔资料」');
  expect(steps.textContent).not.toContain('step_abc');
});
it('批准前可以只读展开具体步骤说明和验收，不需要进入编辑', async () => {
  render(<PlanPanel projectId="alpha" sessionId="session1" />);
  fireEvent.click(await screen.findByText('步骤说明与完成标准'));
  expect(screen.getByText('只读取旧港灯塔，不改正文也不补充事实。')).toBeTruthy();
  expect(screen.getByText('已生成待审成果')).toBeTruthy();
  expect(screen.getByRole('button', { name: '批准并执行此版本' })).toBeTruthy();
});
it('部署未开放计划时不用配置键污染普通对话', async () => {
  vi.mocked(plans.getPlanCapability).mockResolvedValue({ available: false, config_enabled: false,
    reason: 'disabled', detail: 'config.storage.agent_plans_enabled 未开启' } as never);
  render(<PlanPanel projectId="alpha" sessionId="session1" />);
  await waitFor(() => expect(plans.getPlanCapability).toHaveBeenCalled());
  expect(screen.queryByTestId('plan-panel')).toBeNull();
  fireEvent(window, new CustomEvent('yanxu:plan-draft'));
  await screen.findByTestId('plan-panel');
  expect(screen.queryByText(/config\.storage/)).toBeNull();
  expect(screen.queryByRole('button', { name: '刷新' })).toBeNull();
  expect(screen.queryByText('执行计划（未启用）')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '关闭计划入口' }));
  expect(screen.queryByTestId('plan-panel')).toBeNull();
});
it('已启用但没有计划时也保持普通对话整洁，显式命令才打开拟定', async () => {
  vi.mocked(plans.listPlans).mockResolvedValue([]);
  render(<PlanPanel projectId="alpha" sessionId="session1" />);
  await waitFor(() => expect(plans.listPlans).toHaveBeenCalled());
  expect(screen.queryByTestId('plan-panel')).toBeNull();
  fireEvent(window, new CustomEvent('yanxu:plan-draft'));
  await screen.findByRole('dialog', { name: '拟定执行计划' });
  fireEvent.click(screen.getByRole('button', { name: '取消' }));
  expect(screen.queryByTestId('plan-panel')).toBeNull();
});

it('ArtifactViewer 展开后点击收起产物不重发请求，且请求携带同源凭证', async () => {
  vi.mocked(plans.readPlanSteps).mockResolvedValue([
    { step_id: 's1', title: '读灯塔资料', depends_on: [], state: 'accepted', artifact_id: 'art_1', material_decisions: [] },
  ] as never);
  const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
    new Response(JSON.stringify({ content: '待审摘要正文' }), { status: 200, headers: { 'Content-Type': 'application/json' } }),
  );
  render(<PlanPanel projectId="alpha" sessionId="session1" />);
  const viewBtn = await screen.findByRole('button', { name: '查看待审成果' });
  fireEvent.click(viewBtn);
  expect(await screen.findByText('待审摘要正文')).toBeTruthy();
  expect(fetchSpy).toHaveBeenCalledTimes(1);
  expect(fetchSpy.mock.calls[0]?.[1]?.credentials).toBe('same-origin');

  fireEvent.click(screen.getByRole('button', { name: '收起成果' }));
  expect(screen.queryByText('待审摘要正文')).toBeNull();
  expect(fetchSpy).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('button', { name: '查看待审成果' })).toBeTruthy();
  fetchSpy.mockRestore();
});

it('默认折叠已完成、已取消和失败的历史计划，仅保持进行中或最新计划展开', async () => {
  vi.mocked(plans.listPlans).mockResolvedValue([
    { plan_id: 'plan-active' },
    { plan_id: 'plan-done' },
  ] as never);
  vi.mocked(plans.readPlan).mockImplementation(async (_p, id) => (id === 'plan-active'
    ? {
      plan_id: 'plan-active', title: '当前计划', goal: '继续推进', revision: 1, status: 'executing', approvals: [],
      steps: [{ step_id: 's1', title: '活跃步骤', instruction: 'do it', depends_on: [], acceptance: [] }],
    }
    : {
      plan_id: 'plan-done', title: '历史已完成计划', goal: '旧目标', revision: 1, status: 'completed', approvals: [],
      steps: [{ step_id: 's2', title: '旧步骤', instruction: 'done', depends_on: [], acceptance: [] }],
    }) as never);
  vi.mocked(plans.readPlanSteps).mockImplementation(async (_p, id) => (id === 'plan-active'
    ? [{ step_id: 's1', title: '活跃步骤', depends_on: [], state: 'ready', material_decisions: [] }]
    : [{ step_id: 's2', title: '旧步骤', depends_on: [], state: 'accepted', material_decisions: [] }]) as never);

  render(<PlanPanel projectId="alpha" sessionId="session1" />);
  expect(await screen.findByText('当前计划')).toBeTruthy();
  expect(screen.getByText('1. 活跃步骤')).toBeTruthy();
  expect(screen.getByText('历史已完成计划')).toBeTruthy();
  expect(screen.queryByText('1. 旧步骤')).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: /展开.*历史已完成计划/ }));
  expect(await screen.findByText('1. 旧步骤')).toBeTruthy();
});
