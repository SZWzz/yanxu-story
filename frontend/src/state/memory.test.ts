import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  activateLongTerm,
  fetchMemoryFace,
  forgetLongTerm,
  proposeLongTerm,
  replaceShortTerm,
} from '../services/memory';
import type { MemoryRow } from '../services/memory';
import { useMemoryStore } from './memory';

vi.mock('../services/memory', () => ({
  fetchMemoryFace: vi.fn(async () => ({ kind: 'ok', face: { projectId: 'alpha', profile: null, shortTerm: null, active: [], candidates: [] } })),
  proposeLongTerm: vi.fn(),
  activateLongTerm: vi.fn(),
  forgetLongTerm: vi.fn(),
  replaceShortTerm: vi.fn(),
}));

function row(over: Partial<MemoryRow> = {}): MemoryRow {
  return {
    id: 'm1',
    kind: 'preference',
    title: '',
    summary: '',
    content: '喜欢短句',
    status: 'candidate',
    confidence: 0.5,
    revision: 1,
    updated_at: '',
    ...over,
  };
}

const face = (over: Record<string, unknown> = {}) => ({
  kind: 'ok' as const,
  face: { projectId: 'alpha', profile: null, shortTerm: null, active: [], candidates: [], ...over },
});

beforeEach(() => {
  useMemoryStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchMemoryFace).mockResolvedValue(face() as never);
});

describe('memory store', () => {
  it('keeps candidates and adopted memories in separate piles', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce(
      face({ active: [row({ id: 'a1', status: 'active' })], candidates: [row({ id: 'c1' })] }) as never,
    );
    await useMemoryStore.getState().load('alpha');
    const state = useMemoryStore.getState();
    expect(state.active.map((item) => item.id)).toEqual(['a1']);
    expect(state.candidates.map((item) => item.id)).toEqual(['c1']);
  });

  it('a new proposal lands in the candidate pile with the status the server gave', async () => {
    await useMemoryStore.getState().load('alpha');
    vi.mocked(proposeLongTerm).mockResolvedValueOnce({ kind: 'ok', row: row({ id: 'c9', status: 'candidate' }) });

    expect(await useMemoryStore.getState().propose({ kind: 'preference', content: '喜欢短句' })).toBe('ok');
    const state = useMemoryStore.getState();
    expect(state.candidates.map((item) => item.id)).toEqual(['c9']);
    expect(state.active).toEqual([]);
    expect(state.notice).toContain('采用');
  });

  it('activating carries the revision the panel rendered and moves the row', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce(face({ candidates: [row({ id: 'c1', revision: 4 })] }) as never);
    await useMemoryStore.getState().load('alpha');
    vi.mocked(activateLongTerm).mockResolvedValueOnce({
      kind: 'ok',
      row: row({ id: 'c1', status: 'active', revision: 5 }),
    });

    expect(await useMemoryStore.getState().activate('c1')).toBe('ok');
    expect(activateLongTerm).toHaveBeenCalledWith('alpha', 'c1', 4);
    const state = useMemoryStore.getState();
    expect(state.active.map((item) => item.id)).toEqual(['c1']);
    expect(state.candidates).toEqual([]);
  });

  it('a revision conflict is said in the author’s terms and changes nothing', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce(face({ candidates: [row({ id: 'c1', revision: 4 })] }) as never);
    await useMemoryStore.getState().load('alpha');
    vi.mocked(activateLongTerm).mockResolvedValueOnce({
      kind: 'refused',
      code: 'revision_conflict',
      message: 'memory revision moved',
    });

    expect(await useMemoryStore.getState().activate('c1')).toBe('refused');
    const state = useMemoryStore.getState();
    expect(state.notice).toContain('记忆已有改动');
    // 被拒的采用不得把行"顺手"挪到已采用那一堆。
    expect(state.active).toEqual([]);
    expect(state.candidates.map((item) => item.id)).toEqual(['c1']);
  });

  it('a vanished row is a not-found, and the stale row leaves the list', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce(face({ candidates: [row({ id: 'c1' })] }) as never);
    await useMemoryStore.getState().load('alpha');
    vi.mocked(activateLongTerm).mockResolvedValueOnce({ kind: 'not-found' });

    expect(await useMemoryStore.getState().activate('c1')).toBe('not-found');
    expect(useMemoryStore.getState().candidates).toEqual([]);
  });

  it('forgetting uses the row’s own revision and drops it from both piles', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce(
      face({ active: [row({ id: 'a1', status: 'active', revision: 2 })] }) as never,
    );
    await useMemoryStore.getState().load('alpha');
    vi.mocked(forgetLongTerm).mockResolvedValueOnce({ kind: 'ok', row: row({ id: 'a1', status: 'forgotten' }) });

    expect(await useMemoryStore.getState().forget('a1')).toBe('ok');
    expect(forgetLongTerm).toHaveBeenCalledWith('alpha', 'a1', 2);
    expect(useMemoryStore.getState().active).toEqual([]);
  });

  it('the first short-term write sends no revision at all', async () => {
    await useMemoryStore.getState().load('alpha');
    vi.mocked(replaceShortTerm).mockResolvedValueOnce({
      kind: 'ok',
      row: row({ id: 'short', content: '本轮记要', revision: 1 }),
    });

    expect(await useMemoryStore.getState().writeShortTerm('本轮记要')).toBe('ok');
    expect(replaceShortTerm).toHaveBeenCalledWith('alpha', '本轮记要', null);
    expect(useMemoryStore.getState().shortTerm).toEqual({ content: '本轮记要', revision: 1 });
  });

  it('drops the whole face when the project is left, and keeps a late answer out', async () => {
    vi.mocked(fetchMemoryFace).mockResolvedValueOnce(
      face({ active: [row({ id: 'a1', status: 'active' })] }) as never,
    );
    await useMemoryStore.getState().load('alpha');
    expect(useMemoryStore.getState().active).toHaveLength(1);

    let release: (value: unknown) => void = () => {};
    vi.mocked(fetchMemoryFace).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }) as never,
    );
    const pending = useMemoryStore.getState().load('alpha');
    await vi.waitFor(() => expect(fetchMemoryFace).toHaveBeenCalledTimes(2));
    useMemoryStore.getState().reset();
    release(face({ active: [row({ id: 'late', status: 'active' })] }));
    await pending;
    expect(useMemoryStore.getState().active).toEqual([]);
  });
});
