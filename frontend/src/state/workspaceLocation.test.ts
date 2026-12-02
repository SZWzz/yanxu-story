import { describe, expect, it } from 'vitest';

import {
  WORKSPACE_LOCATION_KEY,
  WORKSPACE_LOCATION_VERSION,
  parseWorkspaceLocation,
  readWorkspaceLocation,
  sessionStillPresent,
  writeWorkspaceLocation,
} from './workspaceLocation';

function memoryStorage(seed: Record<string, string> = {}) {
  const rows = new Map(Object.entries(seed));
  return {
    getItem: (key: string) => rows.get(key) ?? null,
    setItem: (key: string, value: string) => { rows.set(key, value); },
    removeItem: (key: string) => { rows.delete(key); },
    rows,
  };
}

describe('workspace location hints', () => {
  it('round-trips only ids: project, section, session and blueprint scope', () => {
    const storage = memoryStorage();
    writeWorkspaceLocation(
      { projectId: 'alpha', section: 'blueprint', sessionId: 'task_1', blueprintScopeKey: 'chapter:ch_1' },
      storage,
    );

    const raw = JSON.parse(storage.rows.get(WORKSPACE_LOCATION_KEY)!);
    expect(raw).toEqual({
      v: WORKSPACE_LOCATION_VERSION,
      projectId: 'alpha',
      section: 'blueprint',
      sessionId: 'task_1',
      blueprintScopeKey: 'chapter:ch_1',
    });
    // 提示里没有正文、hash、provider 之类的东西。
    expect(Object.keys(raw).sort()).toEqual(['blueprintScopeKey', 'projectId', 'section', 'sessionId', 'v']);
    expect(readWorkspaceLocation(storage)).toEqual(raw);
  });

  it('migrates the older taskId-only record to a v1 task location', () => {
    const storage = memoryStorage({
      [WORKSPACE_LOCATION_KEY]: JSON.stringify({ projectId: 'alpha', taskId: 'task_old' }),
    });

    expect(readWorkspaceLocation(storage)).toEqual({
      v: WORKSPACE_LOCATION_VERSION,
      projectId: 'alpha',
      section: 'task',
      sessionId: 'task_old',
      blueprintScopeKey: null,
    });
  });

  it('refuses unreadable, version-less-without-taskId, or unknown-version records instead of guessing', () => {
    expect(parseWorkspaceLocation('{not json')).toBeNull();
    expect(parseWorkspaceLocation(null)).toBeNull();
    expect(parseWorkspaceLocation({})).toBeNull();
    expect(parseWorkspaceLocation({ projectId: '' })).toBeNull();
    expect(parseWorkspaceLocation({ v: 99, projectId: 'alpha' })).toBeNull();
    expect(parseWorkspaceLocation({ projectId: 'alpha', otherId: 'x' })).toBeNull();
  });

  it('falls back to the task face and drops junk fields inside a known version', () => {
    expect(parseWorkspaceLocation({
      v: WORKSPACE_LOCATION_VERSION,
      projectId: 'alpha',
      section: 'nonsense',
      sessionId: 42,
      blueprintScopeKey: '',
    })).toEqual({
      v: WORKSPACE_LOCATION_VERSION,
      projectId: 'alpha',
      section: 'task',
      sessionId: null,
      blueprintScopeKey: null,
    });
  });

  it('only restores a session that is still present in the loaded project tasks', () => {
    const hint = parseWorkspaceLocation({
      v: WORKSPACE_LOCATION_VERSION,
      projectId: 'alpha',
      section: 'task',
      sessionId: 'task_1',
    })!;

    expect(sessionStillPresent(hint, [{ id: 'task_1' }])).toBe(true);
    expect(sessionStillPresent(hint, [{ id: 'task_1', archived: true }])).toBe(false);
    expect(sessionStillPresent(hint, [{ id: 'other' }])).toBe(false);
    expect(sessionStillPresent(hint, [])).toBe(false);
  });

  it('degrades to no hint when storage is unavailable', () => {
    const hostile = {
      getItem: () => { throw new Error('blocked'); },
      setItem: () => { throw new Error('blocked'); },
      removeItem: () => { throw new Error('blocked'); },
    };
    expect(readWorkspaceLocation(hostile)).toBeNull();
    expect(() => writeWorkspaceLocation(
      { projectId: 'alpha', section: 'blueprint', sessionId: null, blueprintScopeKey: 'book' },
      hostile,
    )).not.toThrow();
  });
});
