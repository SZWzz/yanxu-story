import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

import { cancelTurnChildRuns } from '../../services/agent';
import type { AgentChildRunView } from '../../domain/agentStream';
import {
  CHILD_WAIT_NOTE,
  ChildRuns,
  childRunIsActive,
  childRunStatusLabel,
  waitingHeading,
} from './ChildRuns';

vi.mock('../../services/agent', () => ({
  cancelTurnChildRuns: vi.fn(),
}));

const cancelMock = vi.mocked(cancelTurnChildRuns);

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
    expect(screen.getByText(/额度 1 \/ 2 次请求/)).toBeTruthy();
    // 终态的孩子不给取消按钮：那会是一个点了也不会发生的事。
    expect(screen.queryByRole('button', { name: '取消子任务' })).toBeNull();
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
    fireEvent.click(screen.getByRole('button', { name: '取消子任务' }));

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
    fireEvent.click(screen.getByRole('button', { name: '取消子任务' }));

    await waitFor(() => expect(screen.getByText('取消失败：服务端拒绝了这一笔。')).toBeTruthy());
    expect(onChanged).not.toHaveBeenCalled();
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
