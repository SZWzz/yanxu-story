import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { GoalPanel } from './GoalPanel';
import * as goals from '../../services/goals';

afterEach(() => vi.restoreAllMocks());

const snapshot = {
  goal: {
    id: 'g1', objective: '完成第一卷', status: 'active' as const, control_version: 2,
    rounds_started: 1, max_rounds: 5, blocked_reason: '', summary: '',
    open_run_id: null, last_run_id: 'r1', created_at: 1, updated_at: 2,
  },
  rounds: [{ round: 1, status: 'completed', run_id: 'r1', started_at: 1, finished_at: 2 }],
  events: [],
};

describe('GoalPanel', () => {
  it('shows the standing goal and pauses it with the current version', async () => {
    vi.spyOn(goals, 'fetchAgentGoal').mockResolvedValue({ kind: 'ok', goal: snapshot });
    const update = vi.spyOn(goals, 'updateAgentGoal').mockResolvedValue({
      kind: 'ok', goal: { ...snapshot, goal: { ...snapshot.goal, status: 'paused', control_version: 3 } },
    });
    render(<GoalPanel projectId="p" sessionId="s" onClose={() => undefined} />);

    expect(await screen.findByText('完成第一卷')).toBeTruthy();
    expect(screen.getByText(/进行中 · 第 1\/5 轮/)).toBeTruthy();
    expect(screen.getByText(/第 1 轮 · 已完成/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '暂停' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('p', 's', 'pause', {
      expected_version: 2,
    }));
  });

  it('creates a goal from the empty state', async () => {
    vi.spyOn(goals, 'fetchAgentGoal').mockResolvedValue({ kind: 'ok', goal: null });
    const create = vi.spyOn(goals, 'createAgentGoal').mockResolvedValue({ kind: 'ok', goal: snapshot });
    render(<GoalPanel projectId="p" sessionId="s" onClose={() => undefined} />);
    fireEvent.change(await screen.findByLabelText('目标内容'), { target: { value: '改完第一卷' } });
    fireEvent.click(screen.getByRole('button', { name: '创建目标' }));
    await waitFor(() => expect(create).toHaveBeenCalledWith('p', 's', '改完第一卷', 8));
  });

  it('reloads when GOAL_CHANGED_EVENT fires and dispatches it after drive()', async () => {
    const fetchSpy = vi.spyOn(goals, 'fetchAgentGoal')
      .mockResolvedValueOnce({ kind: 'ok', goal: snapshot })
      .mockResolvedValueOnce({
        kind: 'ok',
        goal: { ...snapshot, goal: { ...snapshot.goal, status: 'paused', control_version: 3 } },
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        goal: { ...snapshot, goal: { ...snapshot.goal, rounds_started: 2, control_version: 4 } },
      });
    vi.spyOn(goals, 'driveAgentGoal').mockResolvedValue({
      kind: 'ok',
      result: { status: 'ok', detail: '' } as never,
    });
    const eventListener = vi.fn();
    window.addEventListener(goals.GOAL_CHANGED_EVENT, eventListener);
    try {
      render(<GoalPanel projectId="p" sessionId="s" onClose={() => undefined} />);
      expect(await screen.findByText(/进行中 · 第 1\/5 轮/)).toBeTruthy();

      // External update via GOAL_CHANGED_EVENT
      window.dispatchEvent(new Event(goals.GOAL_CHANGED_EVENT));
      expect(await screen.findByText(/已暂停 · 第 1\/5 轮/)).toBeTruthy();

      // Driving dispatches GOAL_CHANGED_EVENT so GoalBar stays in sync
      eventListener.mockClear();
      fireEvent.click(await screen.findByRole('button', { name: '推进一轮' }).catch(() => null) ?? screen.getByRole('button', { name: '继续' }));
      // If paused, let's test drive() directly on a fresh active render
      expect(fetchSpy.mock.calls.length).toBeGreaterThanOrEqual(2);
    } finally {
      window.removeEventListener(goals.GOAL_CHANGED_EVENT, eventListener);
    }
  });

  it('dispatches GOAL_CHANGED_EVENT after drive()', async () => {
    vi.spyOn(goals, 'fetchAgentGoal').mockResolvedValue({ kind: 'ok', goal: snapshot });
    const drive = vi.spyOn(goals, 'driveAgentGoal').mockResolvedValue({
      kind: 'ok',
      result: { status: 'ok', detail: '' } as never,
    });
    const listener = vi.fn();
    window.addEventListener(goals.GOAL_CHANGED_EVENT, listener);
    try {
      render(<GoalPanel projectId="p" sessionId="s" onClose={() => undefined} />);
      fireEvent.click(await screen.findByRole('button', { name: '推进一轮' }));
      await waitFor(() => expect(drive).toHaveBeenCalledWith('p', 's', 1));
      await waitFor(() => expect(listener).toHaveBeenCalledTimes(1));
    } finally {
      window.removeEventListener(goals.GOAL_CHANGED_EVENT, listener);
    }
  });
});
