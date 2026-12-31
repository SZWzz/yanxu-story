import { describe, expect, it } from 'vitest';

import type { AgentEventPayload } from '../../../domain/agentStream';
import { PlanApiError } from '../../../services/plans';
import { planControlFailure, planRefreshCursor } from './planRefresh';

function event(sequence: number, type = 'plan_changed'): AgentEventPayload {
  return { sequence, type, status: 'succeeded', payload: {} } as AgentEventPayload;
}

describe('planRefreshCursor', () => {
  it('re-reads once for a newer plan_changed notification', () => {
    expect(planRefreshCursor([event(4)], 3)).toEqual({ cursor: 4, changed: true });
  });

  it('ignores a duplicate sequence instead of refreshing twice', () => {
    expect(planRefreshCursor([event(4)], 4)).toEqual({ cursor: 4, changed: false });
    expect(planRefreshCursor([event(4), event(4)], 3)).toEqual({ cursor: 4, changed: true });
  });

  it('ignores non-plan events and behind-cursor replays', () => {
    expect(planRefreshCursor([event(2, 'run_finished')], 1)).toEqual({
      cursor: 2,
      changed: false,
    });
    expect(planRefreshCursor([event(1)], 5)).toEqual({ cursor: 5, changed: false });
  });

  it('walks a bounded window and keeps the highest sequence', () => {
    expect(planRefreshCursor([event(7), event(5, 'heartbeat'), event(9)], 4)).toEqual({
      cursor: 9,
      changed: true,
    });
  });
});

describe('planControlFailure', () => {
  it('treats a control timeout as unknown and requires a refresh', () => {
    const outcome = planControlFailure(
      new PlanApiError('超时', 'plan_control_timeout', 0),
    );
    expect(outcome).toEqual({
      notice: '等待超时，操作结果仍不确定。已刷新进度，请先核对。',
      error: null,
      refresh: true,
    });
  });

  it('keeps ordinary failures as errors without pretending to know the state', () => {
    const outcome = planControlFailure(new PlanApiError('冲突', 'plan_control_conflict', 409));
    expect(outcome.notice).toBeNull();
    expect(outcome.error).toBe('冲突');
    expect(outcome.refresh).toBe(false);
  });
});
