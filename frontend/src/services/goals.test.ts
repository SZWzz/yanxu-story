import { afterEach, describe, expect, it, vi } from 'vitest';

import { createAgentGoal, fetchAgentGoal, updateAgentGoal } from './goals';

function respond(status: number, body: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })));
}

afterEach(() => vi.unstubAllGlobals());

describe('agent goal client', () => {
  it('reads a standing goal', async () => {
    respond(200, { goal: { goal: { id: 'g1', objective: '完成第一卷' } } });
    const result = await fetchAgentGoal('p', 's');
    expect(result.kind).toBe('ok');
    if (result.kind === 'ok') expect(result.goal?.goal.objective).toBe('完成第一卷');
    expect(fetch).toHaveBeenCalledWith(
      '/api/agent/sessions/s/goal?project_id=p',
      expect.objectContaining({ credentials: 'same-origin' }),
    );
  });

  it('creates and controls a goal', async () => {
    respond(200, { goal: { id: 'g1', objective: '完成第一卷' } });
    await createAgentGoal('p', 's', '完成第一卷', 5);
    expect(vi.mocked(fetch).mock.calls.at(-1)?.[1]?.body).toBe(
      JSON.stringify({ objective: '完成第一卷', max_rounds: 5 }),
    );
    await updateAgentGoal('p', 's', 'pause');
    expect(vi.mocked(fetch).mock.calls.at(-1)?.[0]).toBe('/api/agent/sessions/s/goal/action?project_id=p');
  });

  it('distinguishes a missing goal from a failure', async () => {
    respond(404, { detail: { code: 'goal_not_found' } });
    await expect(fetchAgentGoal('p', 's')).resolves.toEqual({ kind: 'not-found' });
  });
});
