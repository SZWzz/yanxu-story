import { describe, expect, it } from 'vitest';

import {
  RECOVERY_RETENTION_DAYS,
  draftRecoveryDecision,
  isExpired,
  memoryRecoveryStore,
  type RecoveryRecord,
} from './recovery';

function record(overrides: Partial<RecoveryRecord> = {}): RecoveryRecord {
  return {
    projectId: 'p1',
    documentId: 'doc_1',
    path: '章节/第一章.md',
    draft: '本地未保存的正文',
    baseFingerprint: 'fp_base',
    savedAt: '2026-09-20T10:00:00.000Z',
    ...overrides,
  };
}

describe('isExpired', () => {
  const day = 24 * 60 * 60 * 1000;
  const now = Date.parse('2026-09-20T12:00:00.000Z');

  it('keeps a draft saved inside the retention window', () => {
    expect(isExpired(now - (RECOVERY_RETENTION_DAYS - 1) * day, now)).toBe(false);
  });

  it('expires a draft older than the retention window', () => {
    expect(isExpired(now - (RECOVERY_RETENTION_DAYS + 1) * day, now)).toBe(true);
  });

  it('treats an unreadable timestamp as expired so it never blocks the cleanup sweep', () => {
    expect(isExpired('not-a-date', now)).toBe(true);
  });
});

describe('draftRecoveryDecision', () => {
  it('restores the local draft when the server still has the version it was written against', () => {
    expect(draftRecoveryDecision(record(), { content: '旧内容', fingerprint: 'fp_base' })).toEqual({
      kind: 'restore',
    });
  });

  it('never silently overwrites a server version the draft was not based on', () => {
    expect(
      draftRecoveryDecision(record(), { content: '作者刚在别处改过', fingerprint: 'fp_new' }),
    ).toEqual({ kind: 'ask' });
  });

  it('discards a recovery record that no longer differs from the server', () => {
    expect(
      draftRecoveryDecision(record({ draft: '已同步内容' }), {
        content: '已同步内容',
        fingerprint: 'fp_base',
      }),
    ).toEqual({ kind: 'discard' });
  });

  it('has nothing to do when there is no local record', () => {
    expect(draftRecoveryDecision(null, { content: '正文', fingerprint: 'fp_base' })).toEqual({
      kind: 'none',
    });
  });
});

describe('memoryRecoveryStore', () => {
  it('round-trips one record per project and document', async () => {
    const store = memoryRecoveryStore();
    await store.save(record());
    await store.save(record({ documentId: 'doc_2' }));
    await store.save(record({ projectId: 'p2' }));

    expect((await store.load('p1', 'doc_1'))?.draft).toBe('本地未保存的正文');
    expect((await store.list('p1')).map((item) => item.documentId)).toEqual(['doc_1', 'doc_2']);
    expect((await store.list('p2')).map((item) => item.documentId)).toEqual(['doc_1']);
  });

  it('saves on a per-document basis rather than appending a history', async () => {
    const store = memoryRecoveryStore();
    await store.save(record({ draft: '第一次' }));
    await store.save(record({ draft: '第二次' }));
    const stored = await store.list('p1');
    expect(stored).toHaveLength(1);
    expect(stored[0].draft).toBe('第二次');
  });

  it('removes a record once the draft is no longer unsaved', async () => {
    const store = memoryRecoveryStore();
    await store.save(record());
    await store.remove('p1', 'doc_1');
    expect(await store.load('p1', 'doc_1')).toBeNull();
  });

  it('prunes only what is past the retention window and reports the count', async () => {
    const store = memoryRecoveryStore();
    const day = 24 * 60 * 60 * 1000;
    const now = Date.parse('2026-09-20T12:00:00.000Z');
    await store.save(record({ documentId: 'fresh', savedAt: new Date(now - day).toISOString() }));
    await store.save(
      record({ documentId: 'stale', savedAt: new Date(now - 90 * day).toISOString() }),
    );

    expect(await store.prune(now)).toBe(1);
    expect((await store.list('p1')).map((item) => item.documentId)).toEqual(['fresh']);
  });

  it('isolates records by project so a project switch cannot show another project’s draft', async () => {
    const store = memoryRecoveryStore();
    await store.save(record({ projectId: 'pA', draft: 'A 的草稿' }));
    expect(await store.load('pB', 'doc_1')).toBeNull();
  });
});
