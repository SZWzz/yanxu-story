import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import type { AgentChildRunView } from '../../domain/agentStream';
import {
  CHILD_WAIT_NOTE,
  ChildRuns,
  childCompletionLabel,
  childRunErrorLabel,
  childRunIsActive,
  childRunStatusLabel,
  childStopReasonLabel,
  childFindingsText,
  formatChildProgressActivity,
  isExpert,
  waitingHeading,
} from './ChildRuns';
import { useChildInspectorStore } from '../../state/childInspector';

function child(overrides: Partial<AgentChildRunView> = {}): AgentChildRunView {
  return {
    child_run_id: 'child-1',
    status: 'succeeded',
    profile: 'readonly-analysis',
    instruction: '整理这两条资料的冲突点',
    tools: ['get_material_detail'],
    material_refs: ['entity-1'],
    budget_unit: 'model_requests',
    budget_reserved: 2,
    budget_used: 1,
    result: {
      findings: '两条资料的冲突在时间线。',
      sources: ['entity-1'],
      truncated: false,
    },
    result_version: { 'entity-1': 'rev-3' },
    ...overrides,
  };
}

beforeEach(() => useChildInspectorStore.getState().closeChild());

const view = (runs: AgentChildRunView[]) => (
  <ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={runs} />
);

describe('<ChildRuns />', () => {
  it('主对话只有调用行，点击直接选中右栏的助手和同轮记录', () => {
    const runs = [
      child({ role: '人物心理专家', expert_kind: 'builtin', status: 'running', result: null,
        progress: { activity: '正在查看车票的来历' } }),
      child({ child_run_id: 'child-2', role: '林老师', profile: 'staged-collaboration' }),
    ];
    render(view(runs));
    const first = screen.getByRole('button', { name: /调用.*人物心理专家.*运行中/ });
    const second = screen.getByRole('button', { name: /调用.*林老师.*已完成/ });
    expect(screen.getAllByRole('button')).toHaveLength(2);
    expect(first.hasAttribute('aria-expanded')).toBe(false);
    fireEvent.click(first);
    expect(useChildInspectorStore.getState()).toMatchObject({
      active: true, snapshot: runs,
      selected: { projectId: 'alpha', sessionId: 's1', turnId: 't1', childRunId: 'child-1' },
    });
    expect(first.getAttribute('aria-current')).toBe('true');
    fireEvent.click(second);
    expect(useChildInspectorStore.getState().selected?.childRunId).toBe('child-2');
    expect(first.getAttribute('aria-current')).not.toBe('true');
    expect(second.getAttribute('aria-current')).toBe('true');
    fireEvent.click(second);
    expect(useChildInspectorStore.getState().active).toBe(true);
    expect(screen.getByTestId('child-runs').textContent)
      .not.toMatch(/展开|收起|取消|协作任务|草案|正在查看|整理这两条|冲突在时间线|次请求|entity-1/);
  });

  it('多次同名调用可区分，追问仍打开对应线程的最后一轮', () => {
    const runs = [
      child({ role: '核查员' }),
      child({ role: '核查员', child_run_id: 'other' }),
      child({ role: '核查员', child_run_id: 'follow', continued_from_child_run_id: 'child-1',
        instruction: '复核第四章', author_followup: true }),
    ];
    render(view(runs));
    const buttons = screen.getAllByRole('button', { name: /调用.*核查员/ });
    expect(buttons).toHaveLength(2);
    expect(buttons[0].textContent).not.toEqual(buttons[1].textContent);
    fireEvent.click(buttons[0]);
    expect(useChildInspectorStore.getState().selected?.childRunId).toBe('follow');
    expect(useChildInspectorStore.getState().snapshot).toEqual(runs);
    expect(screen.queryByText(/复核第四章/)).toBeNull();
  });

  it('当前行的选中态只属于对应项目、会话和回合', () => {
    useChildInspectorStore.getState().openChild({ projectId: 'alpha', sessionId: 's1', turnId: 'other', childRunId: 'child-1' });
    render(view([child()]));
    expect(screen.getByRole('button').getAttribute('aria-current')).not.toBe('true');
  });

  it('空回合没有调用占位', () => {
    render(view([]));
    expect(screen.queryByTestId('child-runs')).toBeNull();
  });

  it.each<[Partial<AgentChildRunView>, string]>([
    [{ status: 'planned' }, '排队中'],
    [{ status: 'failed' }, '失败'],
    [{ status: 'cancelled' }, '已取消'],
    [{ status: 'outcome_unknown' }, '结果未知'],
    [{ status: 'failed', delivery_state: 'partial_with_evidence' }, '部分完成'],
    [{ status: 'failed', completion: 'partial' }, '部分完成'],
    [{ status: 'failed', clarification: { question: '需要读取哪章？' } }, '待澄清'],
    [{ completion: 'blocked' }, '待澄清'],
    [{ child_run_id: 'child_plot_review_test', status: 'failed', error_code: 'provider_timeout' }, '审查超时'],
    [{ child_run_id: 'child_creative_slow', status: 'failed', error_code: 'child_deadline_exceeded' }, '已超时'],
    [{ child_run_id: 'child_creative_busy', status: 'cancelled', error_code: 'child_deadline_exceeded' }, '已超时'],
    [{ child_run_id: 'child_creative_early', status: 'failed', error_code: 'child-deadline-exceeded' }, '已超时'],
    [{ child_run_id: 'child_creative_remote', status: 'failed', error_code: 'provider_timeout' }, '已超时'],
    [{ child_run_id: 'child_creative_stop', status: 'cancelled', error_code: 'author_cancelled' }, '已取消'],
    [{ expert_kind: 'project', result: null }, '待核对'],
    [{ child_run_id: 'child_creative_unsettled' }, '待核对'],
  ])('调用行准确显示状态 %j', (data, label) => {
    render(view([child(data)]));
    const button = screen.getByRole('button');
    expect(button.textContent).toContain(label);
    expect(button.textContent).not.toMatch(/已完成|需要读取哪章|provider_timeout/);
  });

  it('同名角色不等于专家，未指定角色时使用类型或助手名称', () => {
    const normal = child({ subagent_type: 'expert_character', role: '人物心理专家' });
    expect(isExpert(normal)).toBe(false);
    render(view([child({ subagent_type: '资料员' }), child({ child_run_id: 'two', profile: 'staged-collaboration' })]));
    expect(screen.getByRole('button', { name: /调用.*资料员/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /调用.*写作助手/ })).toBeTruthy();
  });

  it('审查意见只展示文字，普通任务保留原文', () => {
    const findings = JSON.stringify({ issues: [{
      node_id: 'n5', severity: 'medium', message: '阿云为什么认得船夫？', suggestion: '让阿云先看一眼旧照。',
      patch: { action: '仅供画布核对的替换' },
    }] });
    const review = child({ child_run_id: 'child_plot_review_demo' });
    expect(childFindingsText(review, findings)).toBe('阿云为什么认得船夫？\n让阿云先看一眼旧照。');
    expect(childFindingsText(review, findings, true)).toBe('审查意见还没读完。');
    expect(childFindingsText(child(), findings)).toBe(findings);
  });

  it('保留右栏用到的进度和结论说明', () => {
    expect(formatChildProgressActivity({ current_tool: 'read_chapter' })).toContain('读取');
    expect(formatChildProgressActivity({ activity: '正在分析' })).toBe('正在分析');
    expect(childCompletionLabel('partial')).toBe('部分结论');
    expect(childCompletionLabel(undefined)).toBe('完成度未知');
    expect(childCompletionLabel('none')).toBe('没有结论');
    expect(childRunErrorLabel('output_incomplete')).toContain('已保留部分结论');
    expect(childRunErrorLabel('child_partial_budget_exhausted')).toContain('部分结论');
    expect(childRunErrorLabel('child_partial_output_truncated')).toContain('部分结论');
    expect(childRunErrorLabel('child_partial_completion')).toContain('部分结论');
    expect(childRunErrorLabel('child_request_budget_exhausted')).toContain('请求次数');
  });

  it('tells the author what a failure means instead of printing the internal code', () => {
    expect(childRunErrorLabel('child_scope_unprovable')).toContain('无法确认可用的资料范围');
    expect(childRunErrorLabel('child-scope-unprovable')).toContain('无法确认可用的资料范围');
    expect(childRunErrorLabel('child-expert-skill-unavailable')).toContain('专家技能未安装或无法读取，任务尚未开始');
    expect(childRunErrorLabel('parent_cancelled')).toContain('被取消');
    // P1-b：失联重跑被判「额度用尽」时，作者看到的是额度这件事，不是内部码。
    expect(childRunErrorLabel('child-budget-exhausted')).toContain('额度');
    expect(childRunErrorLabel('weird_internal_code')).not.toContain('weird_internal_code');
  });

  it('labels the states the server can report, and only planned/running are cancellable', () => {
    expect(childRunStatusLabel('planned')).toBe('排队中');
    expect(childRunStatusLabel('running')).toBe('运行中');
    expect(childRunStatusLabel('outcome_unknown')).toBe('结果未知');
    expect(childRunStatusLabel('something-new')).toBe('状态未知');
    expect(childRunIsActive('planned')).toBe(true);
    expect(childRunIsActive('running')).toBe(true);
    for (const status of ['succeeded', 'failed', 'cancelled', 'outcome_unknown']) {
      expect(childRunIsActive(status)).toBe(false);
    }
  });
});

describe('挂起卡片的措辞', () => {
  it('separates a waiting child from an author question or an approval', () => {
    expect(waitingHeading('child_wait', 'delegate_readonly_analysis')).toBe('等待协作任务');
    expect(waitingHeading('child_wait', 'delegate_staged_task')).toBe('等待协作任务');
    expect(waitingHeading('question', 'ask_user_question')).toBe('等待作者回答');
    expect(waitingHeading('question', 'some_tool')).toBe('等待作者回答');
    expect(waitingHeading('approval', 'write_chapter')).toBe('等待批准的操作');
    expect(CHILD_WAIT_NOTE).toContain('协作任务');
  });
});

it('临近时限提早收尾与次数用尽分别解释', () => {
  expect(childStopReasonLabel('child_deadline_near')).toContain('接近时限');
  expect(childRunErrorLabel('child_deadline_near')).toContain('收尾');
  expect(childRunErrorLabel('child_deadline_exceeded')).toContain('时限');
  expect(childStopReasonLabel('child_request_budget_exhausted')).toBe('请求次数用完');
});
