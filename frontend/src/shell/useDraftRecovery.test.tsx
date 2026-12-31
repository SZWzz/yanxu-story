import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, renderHook, waitFor } from '@testing-library/react';
import { ChangeSet } from '@codemirror/state';

import { useDraftRecovery, useRecoverableDrafts } from './useDraftRecovery';
import { recoveryStore } from '../services/recovery';
import type { DocumentDraft } from '../state/documents';

/**
 * jsdom has no IndexedDB, so `services/recovery` falls back to the memory store
 * and this file can read the same records the hook writes.
 */

function draft(overrides: Partial<DocumentDraft> = {}): DocumentDraft {
  return {
    documentId: 'd1',
    path: '章节/第一章.md',
    content: '已保存版本',
    fingerprint: 'f1',
    draft: '已保存版本',
    baseContent: '已保存版本',
    baseFingerprint: 'f1',
    dirty: false,
    selection: null,
    scrollTop: 0,
    revision: 0,
    localChanges: ChangeSet.empty('已保存版本'.length),
    sentSnapshot: null,
    ...overrides,
  };
}

function Harness({ documents }: { documents: DocumentDraft[] }) {
  useDraftRecovery('alpha', documents);
  return null;
}

const DAY = 24 * 60 * 60 * 1000;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('draft recovery mirror', () => {
  it('only routes manuscript recovery records to the document dock', async () => {
    vi.useRealTimers();
    for (const kind of ['document', 'plot', 'candidate', 'blueprint'] as const) {
      await recoveryStore.save({
        kind, projectId: 'separate', documentId: kind, path: kind === 'document' ? '第一章.md' : '',
        draft: '草稿', savedAt: new Date().toISOString(), baseFingerprint: null,
      });
    }
    const { result } = renderHook(() => useRecoverableDrafts('separate', new Set<string>()));
    await waitFor(() => expect(result.current.records.map(r => r.kind)).toEqual(['document']));
  });
  it('writes the draft after the debounce, not on every keystroke', async () => {
    render(<Harness documents={[draft({ draft: '写到一半', dirty: true })]} />);
    expect(await recoveryStore.load('alpha', 'd1')).toBeNull();

    vi.advanceTimersByTime(700);
    const record = await recoveryStore.load('alpha', 'd1');
    expect(record?.draft).toBe('写到一半');
    expect(record?.baseFingerprint).toBe('f1');
  });

  it('drops the record once the draft is clean again, so a save cannot come back as a recovery', async () => {
    const { rerender } = render(<Harness documents={[draft({ draft: '写到一半', dirty: true })]} />);
    vi.advanceTimersByTime(700);
    expect((await recoveryStore.load('alpha', 'd1'))?.draft).toBe('写到一半');

    // The same dock instance seeing the draft become clean is the real path; a
    // fresh mount would have no record of its own to forget.
    rerender(<Harness documents={[draft({ draft: '写到一半', dirty: false })]} />);
    expect(await recoveryStore.load('alpha', 'd1')).toBeNull();
  });

  it('does not open a delete write for a document that was never dirty', async () => {
    const remove = vi.spyOn(recoveryStore, 'remove');
    render(<Harness documents={[draft(), draft({ documentId: 'd2', dirty: false })]} />);
    vi.advanceTimersByTime(DAY);
    expect(remove).not.toHaveBeenCalled();
  });

  it('keeps the newest text when the author keeps typing', async () => {
    const { rerender } = render(<Harness documents={[draft({ draft: '半句', dirty: true })]} />);
    vi.advanceTimersByTime(300);
    rerender(<Harness documents={[draft({ draft: '半句又半句', dirty: true })]} />);
    vi.advanceTimersByTime(700);
    const record = await recoveryStore.load('alpha', 'd1');
    expect(record?.draft).toBe('半句又半句');
  });

  it('does not reset the debounce timer when selection or scroll changes without text edits', async () => {
    const { rerender } = render(<Harness documents={[draft({ draft: '已改动文本', dirty: true, scrollTop: 0 })]} />);
    vi.advanceTimersByTime(450);
    rerender(<Harness documents={[draft({ draft: '已改动文本', dirty: true, scrollTop: 120, selection: { start: 2, end: 2 } })]} />);
    vi.advanceTimersByTime(200);
    const record = await recoveryStore.load('alpha', 'd1');
    expect(record?.draft).toBe('已改动文本');
  });

  it('clears cached IndexedDB open promise after failure so a later call retries (W2A-T6)', async () => {
    vi.useRealTimers();
    const originalIndexedDB = globalThis.indexedDB;
    let calls = 0;
    const fakeOpen = () => {
      calls += 1;
      const req = {
        result: {
          objectStoreNames: { contains: () => true },
          transaction: () => ({
            objectStore: () => ({
              index: () => ({
                getAll: () => {
                  const r = { result: [], onsuccess: null as null | (() => void), onerror: null as null | (() => void) };
                  queueMicrotask(() => r.onsuccess?.());
                  return r;
                },
              }),
            }),
          }),
        },
        error: new Error('blocked'),
        onsuccess: null as null | (() => void),
        onerror: null as null | (() => void),
        onupgradeneeded: null as null | (() => void),
        onblocked: null as null | (() => void),
      };
      queueMicrotask(() => {
        if (calls === 1) req.onerror?.();
        else req.onsuccess?.();
      });
      return req;
    };
    Object.defineProperty(globalThis, 'indexedDB', {
      configurable: true,
      value: { open: fakeOpen },
    });
    try {
      vi.resetModules();
      const mod = await import('../services/recovery');
      await expect(mod.recoveryStore.list('alpha')).rejects.toThrow('blocked');
      const retryResult = await mod.recoveryStore.list('alpha');
      expect(retryResult).toEqual([]);
      expect(calls).toBe(2);
    } finally {
      Object.defineProperty(globalThis, 'indexedDB', { configurable: true, value: originalIndexedDB });
    }
  });
});
