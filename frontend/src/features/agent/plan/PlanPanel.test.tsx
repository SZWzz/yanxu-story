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
it('批准前可以只读展开具体步骤说明和验收，不需要进入编辑', async () => {
  render(<PlanPanel projectId="alpha" sessionId="session1" />);
  fireEvent.click(await screen.findByText('步骤说明与验收'));
  expect(screen.getByText('只读取旧港灯塔，不改正文也不补充事实。')).toBeTruthy();
  expect(screen.getByText('已生成待审产物')).toBeTruthy();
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
