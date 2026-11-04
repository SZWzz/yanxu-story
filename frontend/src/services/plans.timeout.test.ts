import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  PLAN_CONTROL_TIMEOUT_MS,
  PlanApiError,
  controlPlan,
  type PlanView,
} from './plans';

const plan: PlanView = {
  plan_id: 'plan-1',
  session_id: 'session-1',
  revision: 1,
  control_version: 3,
  status: 'executing',
  definition_digest: 'sha256:abc',
  active_approval_id: 'approval-1',
  title: '计划',
  goal: '目标',
  steps: [
    {
      step_id: 'draft',
      title: '写候选',
      instruction: '写',
      depends_on: [],
      acceptance: [
        { criterion_id: 'c', verifier_id: 'plan.candidate_present', verifier_version: '1' },
      ],
    },
  ],
  approvals: [],
  revocations: [],
};

describe('plan control request timeout', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('turns a request that never answers into an explicit unknown timeout', async () => {
    const fetchMock = vi.fn(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () =>
            reject(new DOMException('aborted', 'AbortError')),
          );
        }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const pending = controlPlan('alpha', plan, 'pause', { requestId: 'pause-timeout' });
    const expectation = expect(pending).rejects.toMatchObject({
      code: 'plan_control_timeout',
      status: 0,
    });
    await vi.advanceTimersByTimeAsync(PLAN_CONTROL_TIMEOUT_MS + 1);
    await expectation;
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await expect(pending).rejects.toBeInstanceOf(PlanApiError);
  });

  it('applies the real response when it arrives before the deadline', async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ plan: { ...plan, status: 'paused' } }), { status: 200 }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const updated = await controlPlan('alpha', plan, 'pause', { requestId: 'pause-ok' });
    expect(updated.status).toBe('paused');
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
