import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  MATERIAL_DRAFT_MAX_BYTES,
  MATERIAL_DRAFT_MAX_ITEMS,
  MATERIAL_DRAFT_TTL_MS,
  __resetMaterialDraftStorageForTests,
  clearEntityDrafts,
  clearProjectDrafts,
  discardDraft,
  draftKey,
  draftStorageStatus,
  loadDraft,
  saveDraft,
  sanitizeDraftPayload,
} from './materialDrafts';

beforeEach(() => {
  __resetMaterialDraftStorageForTests();
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('materialDrafts 键与作用域', () => {
  it('同一个实体在不同项目里的键不同，跨项目读不到', () => {
    expect(draftKey('alpha', 'ent1', 'profile'))
      .not.toBe(draftKey('beta', 'ent1', 'profile'));

    saveDraft('alpha', 'ent1', 'profile', { baseRevision: 'rev1', payload: { goals: '寻人' } });
    expect(loadDraft('beta', 'ent1', 'profile')).toBeNull();
    expect(loadDraft('alpha', 'ent1', 'profile')?.payload).toEqual({ goals: '寻人' });
  });

  it('草稿带上基线与时间，读回来还是同一份', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-05T00:00:00Z'));
    const saved = saveDraft('alpha', 'ent1', 'profile', {
      baseRevision: 'rev1', payload: { goals: '寻人', gender: '女' },
    });

    expect(saved.kind).toBe('saved');
    expect(loadDraft('alpha', 'ent1', 'profile')).toEqual({
      baseRevision: 'rev1',
      payload: { goals: '寻人', gender: '女' },
      updatedAt: Date.now(),
    });
  });

  it('丢弃与按实体/项目清理只动该动的那几项', () => {
    saveDraft('alpha', 'ent1', 'profile', { baseRevision: 'r', payload: { a: 1 } });
    saveDraft('alpha', 'ent1', 'summary', { baseRevision: 'r', payload: { b: 2 } });
    saveDraft('alpha', 'ent2', 'profile', { baseRevision: 'r', payload: { c: 3 } });
    saveDraft('beta', 'ent1', 'profile', { baseRevision: 'r', payload: { d: 4 } });

    discardDraft('alpha', 'ent1', 'summary');
    expect(loadDraft('alpha', 'ent1', 'summary')).toBeNull();
    expect(loadDraft('alpha', 'ent1', 'profile')).not.toBeNull();

    expect(clearEntityDrafts('alpha', 'ent1').sort()).toEqual([
      draftKey('alpha', 'ent1', 'profile'),
    ]);
    expect(loadDraft('alpha', 'ent2', 'profile')).not.toBeNull();
    expect(loadDraft('beta', 'ent1', 'profile')).not.toBeNull();

    expect(clearProjectDrafts('alpha').sort()).toEqual([draftKey('alpha', 'ent2', 'profile')]);
    expect(loadDraft('alpha', 'ent2', 'profile')).toBeNull();
    expect(loadDraft('beta', 'ent1', 'profile')).not.toBeNull();
  });
});

describe('materialDrafts 边界', () => {
  it('单项超过 256KiB 就拒绝，且不留下半份草稿', () => {
    const huge = 'x'.repeat(MATERIAL_DRAFT_MAX_BYTES);
    const result = saveDraft('alpha', 'ent1', 'profile', { baseRevision: 'r', payload: { notes: huge } });

    expect(result).toEqual({
      kind: 'too-large', limitBytes: MATERIAL_DRAFT_MAX_BYTES, bytes: expect.any(Number),
    });
    expect(loadDraft('alpha', 'ent1', 'profile')).toBeNull();
  });

  it('每个项目最多 50 项，第 51 项被拒绝而前面的草稿一个不少', () => {
    for (let index = 0; index < MATERIAL_DRAFT_MAX_ITEMS; index += 1) {
      const result = saveDraft('alpha', `ent${index}`, 'profile', {
        baseRevision: 'r', payload: { index },
      });
      expect(result.kind).toBe('saved');
    }

    expect(saveDraft('alpha', 'ent-overflow', 'profile', { baseRevision: 'r', payload: { index: 50 } }))
      .toEqual({ kind: 'too-many', limit: MATERIAL_DRAFT_MAX_ITEMS });
    expect(loadDraft('alpha', 'ent0', 'profile')?.payload).toEqual({ index: 0 });
    expect(loadDraft('alpha', 'ent-overflow', 'profile')).toBeNull();
  });

  it('超过 7 天的草稿读不到，也不再占额度', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-05T00:00:00Z'));
    saveDraft('alpha', 'ent1', 'profile', { baseRevision: 'r', payload: { a: 1 } });

    vi.setSystemTime(new Date(Date.now() + MATERIAL_DRAFT_TTL_MS + 1));

    expect(loadDraft('alpha', 'ent1', 'profile')).toBeNull();
    expect(window.localStorage.getItem(draftKey('alpha', 'ent1', 'profile'))).toBeNull();
  });

  it('provider 密钥一类的字段不落盘', () => {
    expect(sanitizeDraftPayload({
      goals: '寻人',
      api_key: 'sk-secret',
      nested: { authorization: 'Bearer abc', providerToken: 't', ok: '保留' },
      list: [{ password: 'p', keep: 1 }],
    })).toEqual({
      goals: '寻人',
      nested: { ok: '保留' },
      list: [{ keep: 1 }],
    });
  });
});

describe('materialDrafts 存储降级', () => {
  it('localStorage 不可用时降级为本次会话内存，并如实报告', () => {
    vi.stubGlobal('localStorage', {
      getItem() { throw new Error('storage disabled'); },
      setItem() { throw new Error('storage disabled'); },
      removeItem() { throw new Error('storage disabled'); },
      key() { throw new Error('storage disabled'); },
      get length(): number { throw new Error('storage disabled'); },
    });

    expect(saveDraft('alpha', 'ent1', 'profile', { baseRevision: 'r', payload: { a: 1 } }).kind).toBe('saved');
    expect(loadDraft('alpha', 'ent1', 'profile')?.payload).toEqual({ a: 1 });
    expect(draftStorageStatus().persistent).toBe(false);
    expect(draftStorageStatus().detail).toBeTruthy();
    expect(clearEntityDrafts('alpha', 'ent1')).toEqual([draftKey('alpha', 'ent1', 'profile')]);
    expect(loadDraft('alpha', 'ent1', 'profile')).toBeNull();
  });

  it('存储可用时报告持久状态', () => {
    saveDraft('alpha', 'ent1', 'profile', { baseRevision: 'r', payload: { a: 1 } });

    expect(draftStorageStatus()).toEqual({ persistent: true, detail: null });
  });
});
