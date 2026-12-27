import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import { cancelChildRun, cancelTurnChildRuns, readChildResult } from '../../services/agent';
import type { AgentChildRunView } from '../../domain/agentStream';
import {
  CHILD_WAIT_NOTE,
  ChildRuns,
  childRunErrorLabel,
  childRunIsActive,
  childRunStatusLabel,
  waitingHeading,
} from './ChildRuns';

vi.mock('../../services/agent', () => ({
  cancelTurnChildRuns: vi.fn(),
  cancelChildRun: vi.fn(),
  readChildResult: vi.fn(),
}));

const cancelMock = vi.mocked(cancelTurnChildRuns);
const cancelOneMock = vi.mocked(cancelChildRun);
const readResultMock = vi.mocked(readChildResult);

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

beforeEach(() => {
  cancelMock.mockReset();
  cancelOneMock.mockReset();
  readResultMock.mockReset();
});

describe('<ChildRuns />', () => {
  it('renders nothing when the turn has no children', () => {
    const { container } = render(
      <ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={[]} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it('keeps the block collapsed until the author opens it, then shows status result and budget', () => {
    render(<ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={[child()]} />);

    const toggle = screen.getByRole('button', { name: /只读子任务/ });
    expect(toggle.textContent).toContain('1 个');
    expect(screen.queryByText('整理这两条资料的冲突点')).toBeNull();

    fireEvent.click(toggle);
    expect(screen.getByText('整理这两条资料的冲突点')).toBeTruthy();
    expect(screen.getByText('已完成')).toBeTruthy();
    expect(screen.getByText(/结论|两条资料的冲突在时间线。/)).toBeTruthy();
    expect(screen.getByText('来源：entity-1')).toBeTruthy();
    expect(screen.getByText('版本：entity-1@rev-3')).toBeTruthy();
    expect(screen.getByText('已用 1 次请求')).toBeTruthy();
    // 终态的孩子不给取消按钮：那会是一个点了也不会发生的事。
    expect(screen.queryByRole('button', { name: '取消全部子任务' })).toBeNull();
  });

  it('cancels an active child and tells the caller to reload', async () => {
    cancelMock.mockResolvedValue({ cancelled: 1 });
    const onChanged = vi.fn();
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[child({ status: 'running', result: null, result_version: {} })]}
        onChanged={onChanged}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /只读子任务/ }));
    expect(screen.getByText('正在分析')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '取消全部子任务' }));

    await waitFor(() => expect(cancelMock).toHaveBeenCalledWith('alpha', 's1', 't1'));
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  });

  it('surfaces a failed cancellation instead of silently doing nothing', async () => {
    cancelMock.mockResolvedValue({ kind: 'failed', detail: '取消失败：服务端拒绝了这一笔。' });
    const onChanged = vi.fn();
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[child({ status: 'planned', result: null })]}
        onChanged={onChanged}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /只读子任务/ }));
    fireEvent.click(screen.getByRole('button', { name: '取消全部子任务' }));

    await waitFor(() => expect(screen.getByText('取消失败：服务端拒绝了这一笔。')).toBeTruthy());
    expect(onChanged).not.toHaveBeenCalled();
  });

  it('cancels exactly one child without touching the others', async () => {
    cancelOneMock.mockResolvedValue({ child: null, changed: true });
    const onChanged = vi.fn();
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({ child_run_id: 'child-a', status: 'running', result: null, result_version: {} }),
          child({ child_run_id: 'child-b', status: 'running', result: null, result_version: {} }),
        ]}
        onChanged={onChanged}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /只读子任务/ }));
    const oneButtons = screen.getAllByRole('button', { name: /取消这一个只读子任务/ });
    expect(oneButtons).toHaveLength(2);
    fireEvent.click(oneButtons[0]);

    await waitFor(() =>
      expect(cancelOneMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-a'),
    );
    expect(cancelOneMock).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  });

  it('reads a long result in full on demand and shows the content digest', async () => {
    readResultMock.mockResolvedValue({
      text: '完整结论：' + '守塔人的日志逐日记录了灯座的磨损。'.repeat(20),
      complete: true,
      next_offset: null,
      sha256: 'deadbeef',
      char_length: 9000,
    });
    render(
      <ChildRuns
        projectId="alpha"
        sessionId="s1"
        turnId="t1"
        children={[
          child({
            result: {
              findings: '前半段结论',
              sources: ['entity-1'],
              truncated: true,
              result_ref: 'sha256:deadbeef',
              result_sha256: 'deadbeef',
              result_chars: 9000,
            },
          }),
        ]}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /只读子任务/ }));
    expect(screen.getByText(/结论较长/)).toBeTruthy();
    const readFull = screen.getByRole('button', { name: '读取全文' });
    expect(readFull.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(readFull);

    await waitFor(() => expect(readResultMock).toHaveBeenCalledWith('alpha', 's1', 't1', 'child-1'));
    await waitFor(() => expect(screen.getByTestId('child-run-full-text').textContent).toContain('完整结论'));
    expect(screen.getByTestId('child-run-full-hash').textContent).toContain('sha256:deadbeef');

    // 点击「收起全文」只在本地收起，不再重复请求服务端。
    const collapse = screen.getByRole('button', { name: '收起全文' });
    expect(collapse.getAttribute('aria-expanded')).toBe('true');
    fireEvent.click(collapse);
    expect(screen.queryByTestId('child-run-full-text')).toBeNull();
    expect(readResultMock).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: '读取全文' }).getAttribute('aria-expanded')).toBe('false');
  });

  it('tells the author what a failure means instead of printing the internal code', () => {
    expect(childRunErrorLabel('child_scope_unprovable')).toContain('范围无法核验');
    expect(childRunErrorLabel('parent_cancelled')).toContain('被取消');
    // P1-b：失联重跑被判「额度用尽」时，作者看到的是额度这件事，不是内部码。
    expect(childRunErrorLabel('child-budget-exhausted')).toContain('额度');
    expect(childRunErrorLabel('weird_internal_code')).not.toContain('weird_internal_code');
  });

  it('labels the states the server can report, and only planned/running are cancellable', () => {
    expect(childRunStatusLabel('planned')).toBe('已登记，等待执行');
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
    expect(waitingHeading('child_wait', 'delegate_readonly_analysis')).toBe('等待只读子任务');
    expect(waitingHeading('question', 'ask_user_question')).toBe('等待作者回答');
    expect(waitingHeading('question', 'some_tool')).toBe('等待作者回答');
    expect(waitingHeading('approval', 'write_chapter')).toBe('等待批准的操作');
    expect(CHILD_WAIT_NOTE).toContain('只读子任务');
  });
});

it('shows the recorded provider rejection and used requests after a failed reservation is released', () => {
  render(<ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={[
    child({ status: 'failed', budget_reserved: 0, budget_used: 1, error_code: 'provider_bad_request' }),
  ]} />);
  fireEvent.click(screen.getByRole('button', { name: /只读子任务/ }));
  expect(screen.getByText(/模型服务拒绝了请求/)).toBeTruthy();
  expect(screen.getByText('已用 1 次请求')).toBeTruthy();
  expect(screen.queryByText(/1 \/ 0/)).toBeNull();
  expect(screen.queryByText(/原因未记录/)).toBeNull();
});

describe('RB04：完成度、预算与缺项（与执行终态分开显示）', () => {
  function opened(overrides: Partial<AgentChildRunView> = {}) {
    render(<ChildRuns projectId="alpha" sessionId="s1" turnId="t1" children={[child(overrides)]} />);
    fireEvent.click(screen.getByRole('button', { name: /只读子任务/ }));
  }

  it('shows requested / granted / charged apart, including a strategy cap', () => {
    opened({
      status: 'succeeded',
      budget_used: 4,
      budget_reserved: 0,
      budget: {
        unit: 'model_requests',
        requested: 8,
        granted: 4,
        charged: 4,
        remaining: 0,
        limited_by_cap: true,
        finalization_used: true,
      },
    });
    expect(screen.getByTestId('child-run-budget').textContent).toContain('已用 4 / 获批 4 次请求');
    expect(screen.getByTestId('child-run-budget').textContent).toContain('申请 8，按上限批准');
  });

  it('shows a partial result with its gaps and stop reason, and never calls it complete', () => {
    opened({
      status: 'failed',
      error_code: 'usage_limit_exceeded',
      completion: 'partial',
      stop_reason: 'child_request_budget_exhausted',
      unverified: ['人物来源未读：ent-2', '额度内最后一次请求已用于收尾；未覆盖的部分未核'],
      checked: [{ kind: 'tool_result', tool: 'get_story_rules', call_id: 'c1' }],
      budget: {
        unit: 'model_requests',
        requested: 3,
        granted: 3,
        charged: 3,
        remaining: 0,
        limited_by_cap: false,
        finalization_used: true,
      },
      result: { findings: '部分结论：世界规则里写十三岁入铺。', sources: [], truncated: false },
    });
    expect(screen.getByTestId('child-run-completion').textContent).toContain('部分结论');
    expect(screen.getByTestId('child-run-completion').textContent).toContain('请求次数用完');
    expect(screen.getByTestId('child-run-unverified').textContent).toContain('人物来源未读：ent-2');
    expect(screen.getByTestId('child-run-checked').textContent).toContain('get_story_rules');
    // 触限不许被说成服务商冷却或“等一会儿”。
    expect(screen.queryByText(/冷却|限频|稍后再试|等一会儿/)).toBeNull();
  });

  it('reads an old record without a completion field as unknown, not as complete', () => {
    opened({ status: 'succeeded', completion: undefined, result: { findings: '旧记录的结论', sources: [], truncated: false } });
    expect(screen.getByTestId('child-run-completion').textContent).toContain('完成度未知');
  });

  it('shows no conclusion at all as none, and a cancelled child as cancelled', () => {
    opened({
      status: 'cancelled',
      completion: 'none',
      stop_reason: 'parent_cancelled',
      result: { findings: '', sources: [], truncated: false },
    });
    expect(screen.getByTestId('child-run-completion').textContent).toContain('没有结论');
    expect(screen.getByTestId('child-run-completion').textContent).toContain('所属任务被取消');
    expect(screen.queryByText(/冷却|限频/)).toBeNull();
  });

  it('keeps a provider failure distinguishable from a budget stop', () => {
    opened({
      status: 'failed',
      completion: 'none',
      stop_reason: 'provider_failure',
      error_code: 'provider_timeout',
      result: { findings: '', sources: [], truncated: false },
    });
    expect(screen.getByText(/模型服务响应超时/)).toBeTruthy();
    expect(screen.getByTestId('child-run-completion').textContent).toContain('模型服务未完成响应');
    expect(screen.getByTestId('child-run-completion').textContent).not.toContain('请求次数用完');
  });
});
