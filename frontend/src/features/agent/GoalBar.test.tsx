import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { GoalBar } from './GoalBar';
import * as goals from '../../services/goals';

afterEach(() => vi.restoreAllMocks());

const goal = {
  id: 'g1', objective: '把第一卷改到可以提交', status: 'active' as const, control_version: 2,
  rounds_started: 1, max_rounds: 8, blocked_reason: '', summary: '',
  open_run_id: null, last_run_id: 'r1', created_at: 1, updated_at: 2,
};
const snapshot = { goal, rounds: [], events: [] };

describe('GoalBar (DSH-style composer dock)', () => {
  it('shows the phase/objective and pauses the goal', async () => {
    vi.spyOn(goals, 'fetchAgentGoal').mockResolvedValue({ kind: 'ok', goal: snapshot });
    const update = vi.spyOn(goals, 'updateAgentGoal').mockResolvedValue({
      kind: 'ok', goal: { ...snapshot, goal: { ...goal, status: 'paused', control_version: 3 } },
    });
    render(<GoalBar projectId="p" sessionId="s" onOpenDetails={() => undefined} />);
    expect(await screen.findByText('进行中的目标')).toBeTruthy();
    expect(screen.getByText('把第一卷改到可以提交')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '暂停目标' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('p', 's', 'pause', { expected_version: 2 }));
  });

  it('edits the objective inline', async () => {
    vi.spyOn(goals, 'fetchAgentGoal').mockResolvedValue({ kind: 'ok', goal: snapshot });
    const update = vi.spyOn(goals, 'updateAgentGoal').mockResolvedValue({
      kind: 'ok', goal: { ...snapshot, goal: { ...goal, objective: '新目标', control_version: 3 } },
    });
    render(<GoalBar projectId="p" sessionId="s" onOpenDetails={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: '编辑目标' }));
    fireEvent.change(screen.getByLabelText('目标内容'), { target: { value: '新目标' } });
    fireEvent.click(screen.getByRole('button', { name: '保存目标' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('p', 's', 'edit', {
      expected_version: 2, objective: '新目标',
    }));
  });

  it('opens the detail panel and requires inline confirmation before clearing via cancel', async () => {
    vi.spyOn(goals, 'fetchAgentGoal').mockResolvedValue({ kind: 'ok', goal: snapshot });
    const update = vi.spyOn(goals, 'updateAgentGoal').mockResolvedValue({ kind: 'ok', goal: null });
    const open = vi.fn();
    render(<GoalBar projectId="p" sessionId="s" onOpenDetails={open} />);
    fireEvent.click(await screen.findByRole('button', { name: '目标详情' }));
    expect(open).toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '清除目标' }));
    expect(update).not.toHaveBeenCalled();
    expect(screen.getByText(/确定永久取消当前目标吗/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '保留目标' }));
    expect(update).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '清除目标' }));
    fireEvent.click(screen.getByRole('button', { name: '确认取消' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('p', 's', 'cancel', { expected_version: 2 }));
  });
});
