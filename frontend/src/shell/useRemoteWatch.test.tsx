import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useRemoteWatch } from './useRemoteWatch';
import { useDocumentsStore } from '../state/documents';
import { fetchDocumentVersion, readDocument } from '../services/documents';

vi.mock('../services/documents', () => ({
  fetchDocumentVersion: vi.fn(),
  readDocument: vi.fn(),
}));

function version(overrides: Record<string, unknown> = {}) {
  return {
    kind: 'ok',
    exists: true,
    trashed: false,
    escaped: false,
    fingerprint: 'fp_1',
    size: 4,
    ...overrides,
  };
}

function openDocument(overrides: Record<string, unknown> = {}) {
  useDocumentsStore.getState().openDocument({
    documentId: 'd1',
    path: 'a.md',
    content: '服务器版本',
    fingerprint: 'fp_1',
    ...overrides,
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  useDocumentsStore.getState().reset();
  vi.mocked(fetchDocumentVersion).mockResolvedValue(version() as never);
  vi.mocked(readDocument).mockResolvedValue({
    kind: 'ok',
    path: 'a.md',
    content: '外部改过的正文',
    fingerprint: 'fp_disk',
    truncated: false,
  } as never);
});
afterEach(() => {
  vi.restoreAllMocks();
});

/** The hook returns its check-all function; the test reaches it through a spy harness. */
function mount(): { rerun: () => Promise<void> } {
  let captured: (() => Promise<void>) | undefined;
  function Probe() {
    captured = useRemoteWatch({ projectId: 'alpha' });
    return null;
  }
  render(<Probe />);
  if (!captured) throw new Error('the watch hook did not expose its checker');
  return { rerun: async () => act(async () => captured?.()) };
}

describe('external change watch', () => {
  it('never reads another project retained buffer through the current project', async () => {
    openDocument({ projectId: 'beta' });
    const { rerun } = mount();
    await act(async () => { await rerun(); });
    expect(fetchDocumentVersion).not.toHaveBeenCalled();
    expect(readDocument).not.toHaveBeenCalled();
  });

  it('adopts a newer version into a clean document and keeps the buffer honest', async () => {
    openDocument();
    vi.mocked(fetchDocumentVersion).mockResolvedValue(version({ fingerprint: 'fp_disk' }) as never);
    const { rerun } = mount();

    await rerun();

    expect(readDocument).toHaveBeenCalledWith('alpha', 'd1');
    const draft = useDocumentsStore.getDraft('d1')!;
    expect(draft.draft).toBe('外部改过的正文');
    expect(draft.baseFingerprint).toBe('fp_disk');
    expect(draft.dirty).toBe(false);
    expect(useDocumentsStore.getState().conflictFor).toBeNull();
  });

  it('keeps a dirty draft and parks the server text for comparison', async () => {
    openDocument();
    useDocumentsStore.getState().updateDraft('d1', '我写到一半');
    vi.mocked(fetchDocumentVersion).mockResolvedValue(version({ fingerprint: 'fp_disk' }) as never);
    const { rerun } = mount();

    await rerun();

    expect(useDocumentsStore.getDraft('d1')!.draft).toBe('我写到一半');
    expect(useDocumentsStore.getState().conflictFor).toBe('d1');
    expect(useDocumentsStore.getState().remoteVersions.d1).toEqual({
      content: '外部改过的正文',
      fingerprint: 'fp_disk',
    });
  });

  it('reads nothing when the version still matches', async () => {
    openDocument();
    const { rerun } = mount();

    await rerun();

    expect(fetchDocumentVersion).toHaveBeenCalledWith('alpha', 'd1');
    expect(readDocument).not.toHaveBeenCalled();
  });

  it('leaves a document with a write in flight to the autosave machine', async () => {
    openDocument();
    useDocumentsStore.getState().setSaveState('d1', { phase: 'saving' });
    const { rerun } = mount();

    await rerun();

    expect(fetchDocumentVersion).not.toHaveBeenCalled();
  });

  it('re-points a kept-local draft at the current version without prompting again', async () => {
    openDocument();
    useDocumentsStore.getState().updateDraft('d1', '本地保留版');
    useDocumentsStore.getState().noteRemoteVersion('d1', {
      content: '外部改过的正文',
      fingerprint: 'fp_disk',
    });
    useDocumentsStore.getState().keepLocalVersion();
    vi.mocked(fetchDocumentVersion).mockResolvedValue(version({ fingerprint: 'fp_disk' }) as never);
    vi.mocked(readDocument).mockClear();
    const { rerun } = mount();

    await rerun();

    expect(useDocumentsStore.getDraft('d1')!.baseFingerprint).toBe('fp_disk');
    expect(useDocumentsStore.getDraft('d1')!.draft).toBe('本地保留版');
    expect(useDocumentsStore.getState().conflictFor).toBeNull();
    expect(readDocument).not.toHaveBeenCalled();
  });

  it('names each way the file can stop being there', async () => {
    const cases: Array<[Record<string, unknown>, string]> = [
      [{ exists: false, fingerprint: null }, 'remote-missing'],
      [{ exists: false, trashed: true, fingerprint: null }, 'remote-trashed'],
      [{ exists: false, escaped: true, fingerprint: null }, 'remote-escaped'],
    ];
    for (const [payload, detail] of cases) {
      useDocumentsStore.getState().reset();
      openDocument();
      vi.mocked(fetchDocumentVersion).mockResolvedValue(version(payload) as never);
      const { rerun } = mount();
      await rerun();
      expect(useDocumentsStore.getState().saveStates.d1).toMatchObject({
        phase: 'blocked',
        detail,
      });
    }
  });

  it('reports a vanished identity separately from a vanished file', async () => {
    openDocument();
    vi.mocked(fetchDocumentVersion).mockResolvedValue({ kind: 'not-found' } as never);
    const { rerun } = mount();

    await rerun();

    expect(useDocumentsStore.getState().saveStates.d1).toMatchObject({
      phase: 'blocked',
      detail: 'identity-gone',
    });
  });

  it('treats an unreachable server as “no answer”, not as “nothing changed”', async () => {
    openDocument();
    vi.mocked(fetchDocumentVersion).mockResolvedValue({ kind: 'failed', detail: 'network' } as never);
    const { rerun } = mount();

    await rerun();

    expect(useDocumentsStore.getState().saveStates.d1).toBeUndefined();
    expect(readDocument).not.toHaveBeenCalled();
  });

  it('clears a stale “file is gone” notice once the file comes back', async () => {
    openDocument();
    useDocumentsStore.getState().setSaveState('d1', { phase: 'blocked', detail: 'remote-missing' });
    const { rerun } = mount();

    await rerun();

    expect(useDocumentsStore.getState().saveStates.d1).toMatchObject({ phase: 'idle' });
  });

  it('re-checks when the window comes back to the foreground', async () => {
    vi.useFakeTimers();
    openDocument();
    mount();
    vi.mocked(fetchDocumentVersion).mockClear();

    await act(async () => {
      window.dispatchEvent(new Event('focus'));
    });

    expect(fetchDocumentVersion).toHaveBeenCalled();
    vi.useRealTimers();
  });
});
