import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useAutosave } from './useAutosave';
import { useDocumentsStore, type DocumentDescriptor } from '../state/documents';
import type { SaveResult } from '../services/documents';
import {
  fetchDocumentOperation,
  fetchDocumentVersion,
  newOperationId,
  saveDocument,
} from '../services/documents';

vi.mock('../services/documents', () => ({
  saveDocument: vi.fn(),
  fetchDocumentOperation: vi.fn(),
  fetchDocumentVersion: vi.fn(),
  newOperationId: vi.fn(() => 'op-fixed'),
}));

const DELAY = 1_000;

function Harness({ enabled = true }: { enabled?: boolean }) {
  useAutosave({ projectId: 'alpha', delayMs: DELAY, enabled });
  return null;
}

function open(overrides: Partial<DocumentDescriptor> = {}) {
  useDocumentsStore.getState().openDocument({
    documentId: 'd1',
    path: 'a.md',
    content: '服务器版本',
    fingerprint: 'fp_1',
    ...overrides,
  });
}

function saved() {
  return vi.mocked(saveDocument).mock.calls.map(([, args]) => ({ ...args }));
}

beforeEach(() => {
  vi.useFakeTimers();
  // resetAllMocks, not clear: `mockResolvedValueOnce` queues survive a clear and
  // leak a previous case's conflict into the next one.
  vi.resetAllMocks();
  vi.mocked(newOperationId).mockImplementation(() => 'op-fixed');
  useDocumentsStore.getState().reset();
  vi.mocked(saveDocument).mockResolvedValue({
    kind: 'ok',
    fingerprint: 'fp_2',
    path: 'a.md',
    replayed: false,
  });
});
afterEach(() => {
  vi.useRealTimers();
});

describe('autosave executor', () => {
  it('waits out the debounce and sends one conditional write', async () => {
    open();
    render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', '新内容'));

    await vi.advanceTimersByTimeAsync(DELAY - 1);
    expect(saveDocument).not.toHaveBeenCalled();

    await vi.advanceTimersByTimeAsync(2);
    expect(saved()).toEqual([
      {
        documentId: 'd1',
        content: '新内容',
        expectedFingerprint: 'fp_1',
        operationId: 'op-fixed',
      },
    ]);
    expect(useDocumentsStore.getDraft('d1')?.dirty).toBe(false);
    expect(useDocumentsStore.getDraft('d1')?.baseFingerprint).toBe('fp_2');
  });

  it('never runs two writes for one document, and the follow-up carries the newest text', async () => {
    open();
    let resolveFirst: (value: SaveResult) => void = () => {};
    vi.mocked(saveDocument).mockImplementationOnce(
      () => new Promise<SaveResult>((resolve) => (resolveFirst = resolve)),
    );
    render(<Harness />);

    act(() => useDocumentsStore.getState().updateDraft('d1', '第一版'));
    await vi.advanceTimersByTimeAsync(DELAY + 1);
    expect(saveDocument).toHaveBeenCalledTimes(1);

    // The author keeps typing while the first write is still on the wire.
    act(() => useDocumentsStore.getState().updateDraft('d1', '第一版第二版'));
    await vi.advanceTimersByTimeAsync(DELAY + 1);
    expect(saveDocument).toHaveBeenCalledTimes(1);

    resolveFirst({ kind: 'ok', fingerprint: 'fp_2', path: 'a.md', replayed: false });
    await vi.advanceTimersByTimeAsync(0);
    expect(saved()[1]).toMatchObject({ content: '第一版第二版', expectedFingerprint: 'fp_2' });
  });

  it('a late response for older text does not mark the newer input saved', async () => {
    open();
    let resolveFirst: (value: SaveResult) => void = () => {};
    vi.mocked(saveDocument).mockImplementationOnce(
      () => new Promise<SaveResult>((resolve) => (resolveFirst = resolve)),
    );
    render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', '第一版'));
    await vi.advanceTimersByTimeAsync(DELAY + 1);

    act(() => useDocumentsStore.getState().updateDraft('d1', '第一版后面又写了'));
    resolveFirst({ kind: 'ok', fingerprint: 'fp_2', path: 'a.md', replayed: false });
    await vi.advanceTimersByTimeAsync(DELAY + 5);

    const draft = useDocumentsStore.getDraft('d1')!;
    expect(draft.draft).toBe('第一版后面又写了');
    // The queued write went out against the version the author now has, and only
    // that one is allowed to clear dirty.
    expect(saved()).toHaveLength(2);
    expect(saved()[1]).toMatchObject({ content: '第一版后面又写了', expectedFingerprint: 'fp_2' });
    expect(useDocumentsStore.getState().saveStates.d1.phase).toBe('idle');
    expect(draft.dirty).toBe(false);
  });

  it('stops on a fingerprint conflict and says so instead of retrying', async () => {
    open();
    vi.mocked(saveDocument).mockResolvedValueOnce({ kind: 'conflict', message: '服务器上有新版本' });
    render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', '本地'));
    await vi.advanceTimersByTimeAsync(DELAY + 1);

    expect(useDocumentsStore.getState().saveStates.d1).toMatchObject({
      phase: 'conflict',
      detail: 'conflict',
    });
    expect(useDocumentsStore.getDraft('d1')?.dirty).toBe(true);

    await vi.advanceTimersByTimeAsync(60_000);
    expect(saveDocument).toHaveBeenCalledTimes(1);
  });

  it('retries a dropped connection with the same operation id, after the backoff', async () => {
    open();
    vi.mocked(saveDocument).mockRejectedValueOnce(new TypeError('offline'));
    render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', '本地'));
    await vi.advanceTimersByTimeAsync(DELAY + 1);

    expect(useDocumentsStore.getState().saveStates.d1).toMatchObject({ phase: 'retrying', attempt: 1 });
    await vi.advanceTimersByTimeAsync(900);
    expect(saveDocument).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(200);
    expect(saved()[1]).toMatchObject({ content: '本地', operationId: 'op-fixed' });
  });

  it('reconciles an unknown outcome through the journal before touching it again', async () => {
    open();
    vi.mocked(saveDocument).mockResolvedValueOnce({
      kind: 'outcome-unknown',
      operationId: 'op-fixed',
      message: '结果未知',
    });
    vi.mocked(fetchDocumentOperation).mockResolvedValueOnce({
      kind: 'ok',
      status: 'applied',
      errorCode: null,
    });
    vi.mocked(fetchDocumentVersion).mockResolvedValueOnce({
      kind: 'ok',
      exists: true,
      trashed: false,
      escaped: false,
      fingerprint: 'fp_disk',
      size: 12,
    });
    render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', '本地'));
    await vi.advanceTimersByTimeAsync(DELAY + 5);

    expect(fetchDocumentOperation).toHaveBeenCalledWith('alpha', 'op-fixed');
    expect(useDocumentsStore.getDraft('d1')?.baseFingerprint).toBe('fp_disk');
    expect(useDocumentsStore.getDraft('d1')?.dirty).toBe(false);
    expect(saveDocument).toHaveBeenCalledTimes(1);
  });

  it('holds when the journal is still unsure instead of firing a second write', async () => {
    open();
    vi.mocked(saveDocument).mockResolvedValueOnce({
      kind: 'outcome-unknown',
      operationId: 'op-fixed',
      message: '结果未知',
    });
    // Not `mockResolvedValueOnce`: every backoff asks the journal again, and a lookup
    // that ran out of queued answers would answer `undefined` instead of "still
    // running", which is a different — and much louder — failure.
    const asks: number[] = [];
    vi.mocked(fetchDocumentOperation).mockImplementation(async () => {
      asks.push(Date.now());
      return { kind: 'ok', status: 'running', errorCode: null };
    });
    render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', '本地'));
    await vi.advanceTimersByTimeAsync(DELAY + 5);

    expect(useDocumentsStore.getState().saveStates.d1.phase).toBe('unknown');
    await vi.advanceTimersByTimeAsync(60_000);
    // A hold that is re-checked is not a second write.
    expect(saveDocument).toHaveBeenCalledTimes(1);
    expect(useDocumentsStore.getState().saveStates.d1.phase).toBe('unknown');
    // And the re-checks follow the backoff ladder: an unanswered journal must not
    // turn into a hot loop against the local API.
    expect(asks.length).toBeGreaterThan(2);
    const gaps = asks.slice(1).map((at, i) => at - asks[i]);
    expect(gaps.slice(0, 4)).toEqual([1_000, 2_000, 4_000, 15_000]);
    expect(Math.min(...gaps)).toBeGreaterThanOrEqual(1_000);
  });

  it('keeps the write unknown when the journal lookup itself cannot be reached', async () => {
    open();
    vi.mocked(saveDocument).mockResolvedValueOnce({
      kind: 'outcome-unknown',
      operationId: 'op-fixed',
      message: '结果未知',
    });
    vi.mocked(fetchDocumentOperation).mockRejectedValue(new TypeError('Failed to fetch'));
    render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', '本地'));
    await vi.advanceTimersByTimeAsync(DELAY + 5);

    // A lost lookup says nothing about whether the write landed, so the phase must
    // stay 'unknown' — never 'saved', and never a second write.
    expect(useDocumentsStore.getState().saveStates.d1.phase).toBe('unknown');
    await vi.advanceTimersByTimeAsync(60_000);
    expect(saveDocument).toHaveBeenCalledTimes(1);
    expect(fetchDocumentOperation).toHaveBeenCalled();
  });

  it('will not write at all without a version to compare against', async () => {
    open();
    useDocumentsStore.getState().updateDraft('d1', '本地');
    useDocumentsStore.setState((state) => ({
      openDocuments: state.openDocuments.map((document) => ({ ...document, baseFingerprint: null })),
    }));
    render(<Harness />);
    await vi.advanceTimersByTimeAsync(DELAY + 5);

    expect(saveDocument).not.toHaveBeenCalled();
    expect(useDocumentsStore.getState().saveStates.d1).toMatchObject({
      phase: 'blocked',
      detail: 'no-version',
    });
  });

  it('saves each dirty document on its own track', async () => {
    open();
    useDocumentsStore.getState().openDocument({
      documentId: 'd2',
      path: 'b.md',
      content: 'B',
      fingerprint: 'fp_b',
    });
    useDocumentsStore.getState().updateDraft('d2', 'B 改');
    render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', 'A 改'));
    await vi.advanceTimersByTimeAsync(DELAY + 5);

    expect(saved().map((call) => call.documentId).sort()).toEqual(['d1', 'd2']);
  });

  it('cancels a debounce that was already running when the pause arrived', async () => {
    open();
    const { rerender } = render(<Harness />);
    act(() => useDocumentsStore.getState().updateDraft('d1', '本地'));
    await vi.advanceTimersByTimeAsync(DELAY - 100);
    expect(saveDocument).not.toHaveBeenCalled();

    // The conflict shows up inside the still-running debounce window.
    rerender(<Harness enabled={false} />);
    await vi.advanceTimersByTimeAsync(DELAY + 200);
    expect(saveDocument).not.toHaveBeenCalled();

    rerender(<Harness enabled />);
    await vi.advanceTimersByTimeAsync(DELAY + 5);
    expect(saved()[0]).toMatchObject({ content: '本地' });
  });
});
