import { describe, expect, it } from 'vitest';

import { memoryScopeNotice } from './eventProjection';

const memoryEvent = (payload: Record<string, unknown>) => ({
  type: 'memory_scope',
  sequence: 1,
  status: 'withheld',
  payload,
}) as never;

describe('memory scope notice', () => {
  it('counts withheld and unjudged memories', () => {
    const notice = memoryScopeNotice([
      memoryEvent({ withheld: [{ reason: '视角范围' }], unjudged_prose: 2 }),
    ]);

    expect(notice).toEqual({ withheld: 1, unjudged: 2, reason: '视角范围' });
  });

  it('returns null when nothing was withheld', () => {
    expect(memoryScopeNotice([memoryEvent({ withheld: [], unjudged_prose: 0 })])).toBeNull();
  });

  it('returns null when there is no memory event', () => {
    expect(memoryScopeNotice([])).toBeNull();
  });
});
