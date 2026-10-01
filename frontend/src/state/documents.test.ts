import { beforeEach, describe, expect, it } from 'vitest';
import { selectionContext, useDocumentsStore } from '../state/documents';

beforeEach(() => {
  useDocumentsStore.getState().reset();
});

/** Reads a draft that the test expects to exist, without `!` sprinkled everywhere. */
function mustDraft(documentId: string) {
  const found = useDocumentsStore.getDraft(documentId);
  if (!found) throw new Error(`expected an open draft for ${documentId}`);
  return found;
}

describe('document state owner', () => {
  it('has no active document until one is opened', () => {
    expect(useDocumentsStore.getState().activeDocumentId).toBeNull();
    expect(useDocumentsStore.getState().openDocuments).toEqual([]);
  });

  it('tracks a draft as dirty against the server fingerprint', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: '章节/第一章.md', content: '正文', fingerprint: 'f1' });

    expect(mustDraft('d1').dirty).toBe(false);
    useDocumentsStore.getState().updateDraft('d1', '正文，改了一处');
    const draft = mustDraft('d1');
    expect(draft.dirty).toBe(true);
    expect(draft.draft).toBe('正文，改了一处');
    expect(draft.baseFingerprint).toBe('f1');
  });

  it('keeps each document draft separate when switching', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.openDocument({ documentId: 'd2', path: 'b.md', content: 'B', fingerprint: 'f2' });
    store.updateDraft('d1', 'A edited');
    store.updateDraft('d2', 'B edited');
    store.setActive('d2');

    expect(useDocumentsStore.getState().activeDocumentId).toBe('d2');
    expect(mustDraft('d1').draft).toBe('A edited');
    expect(mustDraft('d2').draft).toBe('B edited');
  });

  it('reopening an open document focuses it without discarding the draft', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.updateDraft('d1', 'unsaved work');
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });

    expect(mustDraft('d1').draft).toBe('unsaved work');
    expect(useDocumentsStore.getState().openDocuments).toHaveLength(1);
  });

  it('refuses to silently close a dirty document', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.updateDraft('d1', 'unsaved');

    expect(useDocumentsStore.getState().requestClose('d1')).toBe('needs-confirmation');
    expect(useDocumentsStore.getDraft('d1')).toBeTruthy();

    expect(useDocumentsStore.getState().requestClose('d1', { discard: true })).toBe('closed');
    expect(useDocumentsStore.getDraft('d1')).toBeUndefined();
  });

  it('closes a clean document immediately', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    expect(useDocumentsStore.getState().requestClose('d1')).toBe('closed');
  });

  it('moves the active document when the last one closes', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.openDocument({ documentId: 'd2', path: 'b.md', content: 'B', fingerprint: 'f2' });
    store.setActive('d2');
    useDocumentsStore.getState().requestClose('d2');

    expect(useDocumentsStore.getState().activeDocumentId).toBe('d1');
  });

  it('records selection and scroll so a collapse is not a close (§3.2)', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.setSelection('d1', { start: 2, end: 5 });
    store.setScrollTop('d1', 240);

    const draft = mustDraft('d1');
    expect(draft.selection).toEqual({ start: 2, end: 5 });
    expect(draft.scrollTop).toBe(240);
  });

  it('carries a quoted evidence range through the single open-path request', () => {
    const evidence = { start: 3, end: 8, quote: '密信内容' };
    useDocumentsStore.getState().requestOpenPath('章节/第一章.md', evidence);

    expect(useDocumentsStore.getState().openRequest).toEqual({
      path: '章节/第一章.md',
      token: 1,
      selection: evidence,
    });
    useDocumentsStore.getState().requestOpenPath('章节/第一章.md', evidence);
    expect(useDocumentsStore.getState().openRequest?.token).toBe(2);
    useDocumentsStore.getState().clearOpenRequest(2);
    useDocumentsStore.getState().requestOpenPath('章节/第一章.md', evidence);
    expect(useDocumentsStore.getState().openRequest?.token).toBe(3);
  });

  it('adopts a newer server version only when the draft is clean', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });

    expect(useDocumentsStore.getState().applyServerVersion('d1', 'A from agent', 'f2')).toBe('applied');
    expect(mustDraft('d1').draft).toBe('A from agent');
    expect(mustDraft('d1').baseFingerprint).toBe('f2');

    store.updateDraft('d1', 'local edit');
    expect(useDocumentsStore.getState().applyServerVersion('d1', 'A again', 'f3')).toBe('conflict');
    expect(mustDraft('d1').draft).toBe('local edit');
    expect(mustDraft('d1').baseFingerprint).toBe('f2');
  });

  it('marks a saved draft clean and rebases its fingerprint', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.updateDraft('d1', 'A edited');
    store.markSaved('d1', 'f9');

    const draft = mustDraft('d1');
    expect(draft.dirty).toBe(false);
    expect(draft.baseFingerprint).toBe('f9');
  });
});

describe('local draft recovery', () => {
  it('restores a saved-locally draft into the open document and marks it dirty', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.recoverDraft('d1', 'A 的本地未保存版本');

    const draft = mustDraft('d1');
    expect(draft.draft).toBe('A 的本地未保存版本');
    expect(draft.dirty).toBe(true);
    // The server version stays the rebase point, so saving still carries its fingerprint.
    expect(draft.baseFingerprint).toBe('f1');
    expect(useDocumentsStore.getState().recoveryPrompt).toBeNull();
  });

  it('queues a prompt instead of touching the draft when the server moved on', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f2' });
    store.proposeRecovery('d1', '旧本地草稿', '2026-09-20T09:00:00.000Z');

    expect(mustDraft('d1').draft).toBe('A');
    expect(mustDraft('d1').dirty).toBe(false);
    expect(useDocumentsStore.getState().recoveryPrompt).toEqual({
      documentId: 'd1',
      draft: '旧本地草稿',
      savedAt: '2026-09-20T09:00:00.000Z',
    });
  });

  it('applies a queued recovery only when the author accepts it', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f2' });
    store.proposeRecovery('d1', '旧本地草稿', '2026-09-20T09:00:00.000Z');
    store.acceptRecovery();

    expect(mustDraft('d1').draft).toBe('旧本地草稿');
    expect(mustDraft('d1').dirty).toBe(true);
    expect(useDocumentsStore.getState().recoveryPrompt).toBeNull();
  });

  it('keeps the server version when the author dismisses the prompt', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f2' });
    store.proposeRecovery('d1', '旧本地草稿', '2026-09-20T09:00:00.000Z');
    store.dismissRecovery();

    expect(mustDraft('d1').draft).toBe('A');
    expect(useDocumentsStore.getState().recoveryPrompt).toBeNull();
  });

  it('drops a prompt that belongs to a document the author closed', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.proposeRecovery('d1', '旧本地草稿', '2026-09-20T09:00:00.000Z');
    store.requestClose('d1', { discard: true });

    expect(useDocumentsStore.getState().recoveryPrompt).toBeNull();
  });

  it('ignores recovery for a document that is not open', () => {
    const store = useDocumentsStore.getState();
    store.recoverDraft('ghost', 'X');
    store.proposeRecovery('ghost', 'X', '2026-09-20T09:00:00.000Z');
    expect(useDocumentsStore.getState().recoveryPrompt).toBeNull();
    expect(useDocumentsStore.getState().openDocuments).toEqual([]);
  });
});

describe('selection context for the composer', () => {
  it('carries the selected text with the document identity and its version', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({
      documentId: 'd1',
      path: '章节/第一章.md',
      content: '第一段。第二段。',
      fingerprint: 'f1',
    });
    store.updateDraft('d1', '第一段。第二段。第三段。');
    store.setSelection('d1', { start: 4, end: 8 });

    expect(selectionContext('d1')).toEqual({
      documentId: 'd1',
      path: '章节/第一章.md',
      // The version the author is looking at, not the saved one: a stale selection
      // must be detectable by T14 rather than quietly re-read from disk.
      fingerprint: 'f1',
      dirty: true,
      start: 4,
      end: 8,
      text: '第二段。',
      words: 3,
      characters: 4,
    });
  });

  it('is absent when nothing is selected, so the composer does not quote an empty range', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd2', path: 'b.md', content: '正文', fingerprint: 'f2' });
    expect(selectionContext('d2')).toBeNull();
    store.setSelection('d2', { start: 1, end: 1 });
    expect(selectionContext('d2')).toBeNull();
  });
});

describe('server version re-check (T12)', () => {
  it('adopts a newer server version into a clean document without losing its viewport', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.setScrollTop('d1', 320);

    expect(store.noteRemoteVersion('d1', { content: 'A 被 Agent 改写', fingerprint: 'f2' })).toBe('applied');

    const draft = mustDraft('d1');
    expect(draft.draft).toBe('A 被 Agent 改写');
    expect(draft.baseFingerprint).toBe('f2');
    expect(draft.scrollTop).toBe(320);
    expect(useDocumentsStore.getState().remoteVersions.d1).toBeNull();
  });

  it('keeps the local draft and parks the server text for comparison when dirty', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.updateDraft('d1', '作者写到一半');

    expect(store.noteRemoteVersion('d1', { content: 'A 被 Agent 改写', fingerprint: 'f2' })).toBe('conflict');

    expect(mustDraft('d1').draft).toBe('作者写到一半');
    expect(useDocumentsStore.getState().remoteVersions.d1).toEqual({
      content: 'A 被 Agent 改写',
      fingerprint: 'f2',
    });
    expect(useDocumentsStore.getState().conflictFor).toBe('d1');
  });

  it('takes the server version when the author chooses to, which rebases the draft', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.updateDraft('d1', '作者写到一半');
    store.noteRemoteVersion('d1', { content: 'A 被 Agent 改写', fingerprint: 'f2' });

    store.acceptRemoteVersion();

    const draft = mustDraft('d1');
    expect(draft.draft).toBe('A 被 Agent 改写');
    expect(draft.dirty).toBe(false);
    expect(draft.baseFingerprint).toBe('f2');
    expect(useDocumentsStore.getState().conflictFor).toBeNull();
  });

  it('keeping the local copy clears the comparison but leaves no version to write against', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.updateDraft('d1', '作者写到一半');
    store.noteRemoteVersion('d1', { content: 'A 被 Agent 改写', fingerprint: 'f2' });

    store.keepLocalVersion();

    expect(mustDraft('d1').draft).toBe('作者写到一半');
    expect(useDocumentsStore.getState().conflictFor).toBeNull();
    // §5.1: without a version to compare against, no save may go out blindly.
    expect(mustDraft('d1').baseFingerprint).toBeNull();
  });

  it('records what the save machine knows, per document', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.setSaveState('d1', { phase: 'saving' });
    expect(useDocumentsStore.getState().saveStates.d1).toMatchObject({ phase: 'saving' });

    store.setSaveState('d1', { phase: 'retrying', detail: 'network', attempt: 3 });
    expect(useDocumentsStore.getState().saveStates.d1).toEqual({
      phase: 'retrying',
      detail: 'network',
      attempt: 3,
      savedAt: null,
    });

    store.markSaved('d1', 'f2');
    expect(useDocumentsStore.getState().saveStates.d1.phase).toBe('idle');
    expect(useDocumentsStore.getState().saveStates.d1.savedAt).toMatch(/^\d{4}-/);
  });

  it('forgets save state and parked server text with the document', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.updateDraft('d1', '脏');
    store.noteRemoteVersion('d1', { content: '远', fingerprint: 'f2' });
    store.setSaveState('d1', { phase: 'saving' });

    store.requestClose('d1', { discard: true });

    expect(useDocumentsStore.getState().saveStates.d1).toBeUndefined();
    expect(useDocumentsStore.getState().remoteVersions.d1).toBeUndefined();
    expect(useDocumentsStore.getState().conflictFor).toBeNull();
  });
});

describe('version rebase after our own write', () => {
  it('moves the fork point without touching the author’s text or dirty flag', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.updateDraft('d1', 'A 改一版');
    store.rebaseVersion('d1', 'f_disk');

    const draft = mustDraft('d1');
    expect(draft.baseFingerprint).toBe('f_disk');
    expect(draft.draft).toBe('A 改一版');
    expect(draft.dirty).toBe(true);
  });

  it('refuses to invent a rebase for a document that is not open', () => {
    useDocumentsStore.getState().rebaseVersion('ghost', 'f_x');
    expect(useDocumentsStore.getState().openDocuments).toEqual([]);
  });
});
