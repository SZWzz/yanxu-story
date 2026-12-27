import { beforeEach, describe, expect, it } from 'vitest';
import { ChangeSet } from '@codemirror/state';

import { textOf } from '../domain/markerInsertions';
import { selectionContext, useDocumentsStore, type DocumentEdit } from '../state/documents';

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
    expect(useDocumentsStore.getState().conflictsById.d1).toBeUndefined();
  });

  it('tracks conflicts per document so resolving one does not clear another (W2A-T6)', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: 'a.md', content: 'A', fingerprint: 'f1' });
    store.openDocument({ documentId: 'd2', path: 'b.md', content: 'B', fingerprint: 'f1' });
    store.updateDraft('d1', 'A 本地');
    store.updateDraft('d2', 'B 本地');

    store.noteRemoteVersion('d1', { content: 'A 远端', fingerprint: 'f2' });
    store.noteRemoteVersion('d2', { content: 'B 远端', fingerprint: 'f3' });

    expect(useDocumentsStore.getState().conflictsById.d1?.path).toBe('a.md');
    expect(useDocumentsStore.getState().conflictsById.d2?.path).toBe('b.md');

    store.acceptRemoteVersion('d1');
    expect(useDocumentsStore.getState().conflictsById.d1).toBeUndefined();
    expect(useDocumentsStore.getState().conflictsById.d2?.remote.content).toBe('B 远端');
    expect(mustDraft('d2').draft).toBe('B 本地');

    store.keepLocalVersion('d2');
    expect(useDocumentsStore.getState().conflictsById.d2).toBeUndefined();
    expect(mustDraft('d2').baseFingerprint).toBeNull();
  });

  it('syncs renamed files and folder prefixes into open tabs and marks trashed docs blocked (W2A-T5)', () => {
    const store = useDocumentsStore.getState();
    store.openDocument({ documentId: 'd1', path: '草稿/第一章.md', content: '一', fingerprint: 'f1' });
    store.openDocument({ documentId: 'd2', path: '草稿/附录/说明.md', content: '二', fingerprint: 'f2' });
    store.openDocument({ documentId: 'd3', path: '草稿2/无关.md', content: '三', fingerprint: 'f3' });

    store.syncPathChange('草稿', '正文');
    expect(mustDraft('d1').path).toBe('正文/第一章.md');
    expect(mustDraft('d2').path).toBe('正文/附录/说明.md');
    expect(mustDraft('d3').path).toBe('草稿2/无关.md');

    store.syncPathChange('正文/第一章.md', '正文/楔子.md');
    expect(mustDraft('d1').path).toBe('正文/楔子.md');

    store.markRemoteDeleted('正文/楔子.md');
    expect(useDocumentsStore.getState().saveStates.d1).toMatchObject({
      phase: 'blocked',
      detail: 'remote-trashed',
    });
    expect(useDocumentsStore.getState().saveStates.d2).toBeUndefined();
  });

  it('supports requestOpenPath with a line target (W2A-T7)', () => {
    useDocumentsStore.getState().requestOpenPath('章节/第一章.md', { line: 17 });
    expect(useDocumentsStore.getState().openRequest).toMatchObject({
      path: '章节/第一章.md',
      line: 17,
    });
  });

  it('inserts text into the active writable document draft without saving (W2D-T2)', () => {
    const store = useDocumentsStore.getState();
    expect(store.insertTextIntoActiveDocument('新段落')).toEqual({ kind: 'no-document' });

    store.openDocument({ documentId: 'd-ro', path: '大文件.md', content: '原文', fingerprint: 'fp-ro', truncated: true });
    expect(store.insertTextIntoActiveDocument('新段落')).toEqual({ kind: 'read-only' });
    expect(mustDraft('d-ro').draft).toBe('原文');

    store.openDocument({ documentId: 'd1', path: '第一章.md', content: '开头。', fingerprint: 'fp-1' });
    expect(store.insertTextIntoActiveDocument('AI 建议段落')).toEqual({ kind: 'inserted', path: '第一章.md' });
    expect(mustDraft('d1').draft).toBe('开头。\n\nAI 建议段落');
    expect(mustDraft('d1').dirty).toBe(true);
    expect(mustDraft('d1').baseContent).toBe('开头。');

    store.setSelection('d1', { start: 0, end: 2 });
    expect(store.insertTextIntoActiveDocument('新起')).toEqual({ kind: 'inserted', path: '第一章.md' });
    expect(mustDraft('d1').draft).toBe('新起。\n\nAI 建议段落');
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

/**
 * Plan B Task 5 Step 3：**可靠的本地编辑链**。
 *
 * 保存回执要合并回"作者已经继续写过的"缓冲区，唯一的依据是编辑器真实报告的
 * CodeMirror transaction（`update.changes` + before/after 文本）。这条链必须能证明
 * "发送快照 → 当前草稿"，否则合并就只能靠文本相似度猜 —— 而猜错会丢掉 marker 插入
 * 或覆盖作者刚写的一段。所以这里钉两件事：
 * 1. 有真实事务时链要能复合，且 `apply(sent) === draft`；
 * 2. 没有真实事务（程序化整篇替换、before 对不上、被别的调用方直接塞进一段文本）时，
 *    链必须变成 `null`，明确"不可自动合并"。
 */
describe('local edit chain', () => {
  const BASE = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n';

  function openBase() {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: '人物.md',
      content: BASE,
      fingerprint: 'f1',
    });
  }

  /** One real editor transaction: the ChangeSet plus the text on both sides of it. */
  function editAt(before: string, from: number, to: number, insert: string): DocumentEdit {
    const changes = ChangeSet.of({ from, to, insert }, before.length);
    return {
      changes,
      beforeText: before,
      afterText: changes.apply(textOf(before)).toString(),
      programmatic: false,
    };
  }

  it('composes real editor transactions into one chain from the sent snapshot', () => {
    openBase();
    const heading = BASE.indexOf('### 甲');
    const first = editAt(BASE, heading, heading, '序\n');
    useDocumentsStore.getState().updateDraft('d1', first.afterText, first);
    const second = editAt(first.afterText, first.afterText.length, first.afterText.length, '\n尾注\n');
    useDocumentsStore.getState().updateDraft('d1', second.afterText, second);

    const draft = mustDraft('d1');
    expect(draft.localChanges).not.toBeNull();
    // The chain is the *only* thing the merge may trust, so it has to reproduce the
    // buffer exactly — not approximately.
    expect(draft.localChanges!.apply(textOf(BASE)).toString()).toBe(draft.draft);
    expect(draft.draft).toBe(second.afterText);
  });

  it('marks a programmatic whole-document replacement as not auto-mergeable', () => {
    openBase();
    const heading = BASE.indexOf('### 甲');
    const edit = editAt(BASE, heading, heading, '序\n');
    useDocumentsStore.getState().updateDraft('d1', edit.afterText, edit);
    expect(mustDraft('d1').localChanges).not.toBeNull();

    const replacement = editAt(edit.afterText, 0, edit.afterText.length, '完全不同的正文');
    useDocumentsStore
      .getState()
      .updateDraft('d1', replacement.afterText, { ...replacement, programmatic: true });

    expect(mustDraft('d1').draft).toBe('完全不同的正文');
    expect(mustDraft('d1').localChanges).toBeNull();
  });

  it('drops the chain when the reported before-text is not what the store holds', () => {
    openBase();
    useDocumentsStore.getState().updateDraft('d1', '别的正文');
    // A transaction that claims to start from the *original* text, arriving after the
    // buffer already moved on: the mapping it implies is not one we can prove.
    const stale = editAt(BASE, 0, 0, 'X');
    useDocumentsStore.getState().updateDraft('d1', '别的正文X', stale);

    expect(mustDraft('d1').localChanges).toBeNull();
  });

  it('records the sent snapshot generation and rebases the chain on it', () => {
    openBase();
    const first = editAt(BASE, BASE.indexOf('### 甲'), BASE.indexOf('### 甲'), '序\n');
    useDocumentsStore.getState().updateDraft('d1', first.afterText, first);

    const captured = useDocumentsStore.getState().captureSentSnapshot('d1', first.afterText);

    expect(captured).not.toBeNull();
    const sent = mustDraft('d1');
    expect(sent.sentSnapshot).toEqual({ content: first.afterText, revision: captured!.revision });
    // Rebased: the chain now runs from what was sent, so applying it changes nothing.
    expect(sent.localChanges!.apply(textOf(first.afterText)).toString()).toBe(first.afterText);

    const later = editAt(first.afterText, 0, 0, '又\n');
    useDocumentsStore.getState().updateDraft('d1', later.afterText, later);
    const after = mustDraft('d1');
    expect(after.revision).toBeGreaterThan(captured!.revision);
    expect(after.localChanges!.apply(textOf(first.afterText)).toString()).toBe(later.afterText);
  });

  it('refuses to capture a snapshot the buffer no longer holds', () => {
    openBase();
    expect(useDocumentsStore.getState().captureSentSnapshot('d1', '不是当前正文')).toBeNull();
    expect(mustDraft('d1').sentSnapshot).toBeNull();
  });
});

/**
 * Plan B Task 5 Step 5：**一次 set** 原子结算。
 *
 * 保存回执的结算要同时改五样东西：baseContent、draft、baseFingerprint、给编辑器的
 * 最小变更请求、以及回执去重状态。分两次 set 就会留下"值已改、请求还没发"的窗口，
 * 整篇替换的 effect 会抢在最小变更前面执行。所以这里既断言内容，也断言**只通知一次**。
 */
describe('atomic promotion settlement', () => {
  const SENT = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n';
  const PROMOTED = SENT.replace('### 甲', '<!-- storyide:entity:ent_a -->\n### 甲');
  const MERGED = `${PROMOTED}\n尾注\n`;

  function openSent() {
    useDocumentsStore.getState().openDocument({
      documentId: 'd1',
      path: '人物.md',
      content: SENT,
      fingerprint: 'fp_sent',
    });
    useDocumentsStore.getState().captureSentSnapshot('d1', SENT);
  }

  const editorChanges = ChangeSet.of(
    { from: SENT.indexOf('### 甲'), insert: '<!-- storyide:entity:ent_a -->\n' },
    SENT.length,
  );

  it('writes base, draft, fingerprint, editor request and dedup state in one notification', () => {
    openSent();
    const notifications: string[] = [];
    const unsubscribe = useDocumentsStore.subscribe((state) => {
      const document = state.openDocuments.find((item) => item.documentId === 'd1');
      notifications.push(document?.baseContent ?? 'gone');
    });

    useDocumentsStore.getState().applySyncSettlement('d1', {
      sentContent: SENT,
      promotedContent: PROMOTED,
      draft: PROMOTED,
      fingerprint: 'fp_promoted',
      promotionId: 'story-marker:p1',
      editorChanges,
    });
    unsubscribe();

    // One store write: "set the value, then fire the request" would notify twice and let
    // the whole-document effect win the race against the minimal change.
    expect(notifications).toEqual([PROMOTED]);

    const draft = mustDraft('d1');
    expect(draft.baseContent).toBe(PROMOTED);
    expect(draft.draft).toBe(PROMOTED);
    expect(draft.baseFingerprint).toBe('fp_promoted');
    expect(draft.dirty).toBe(false);
    expect(useDocumentsStore.getState().appliedPromotionIds.d1).toEqual(['story-marker:p1']);

    const request = useDocumentsStore.getState().editorEditRequests.d1;
    expect(request?.documentId).toBe('d1');
    expect(request?.beforeText).toBe(SENT);
    expect(request?.afterText).toBe(PROMOTED);
    expect(request?.changes).toBe(editorChanges);
  });

  it('never promotes the newest draft into the base: baseContent is what the server saved', () => {
    openSent();
    const after = ChangeSet.of({ from: SENT.length, insert: '\n尾注\n' }, SENT.length);
    useDocumentsStore.getState().updateDraft('d1', MERGED, {
      changes: after,
      beforeText: SENT,
      afterText: MERGED,
      programmatic: false,
    });

    useDocumentsStore.getState().applySyncSettlement('d1', {
      sentContent: SENT,
      promotedContent: PROMOTED,
      draft: MERGED,
      fingerprint: 'fp_promoted',
      promotionId: 'story-marker:p1',
      editorChanges,
    });

    const draft = mustDraft('d1');
    // The author's newer typing is in the buffer, but the *base* is the promoted text the
    // server actually saved. Anything else would let the next save claim a version that
    // does not exist yet.
    expect(draft.draft).toBe(MERGED);
    expect(draft.baseContent).toBe(PROMOTED);
    expect(draft.baseFingerprint).toBe('fp_promoted');
    expect(draft.dirty).toBe(true);
  });

  it('records a receipt hold without pretending anything was applied or saved', () => {
    openSent();
    useDocumentsStore.getState().updateDraft('d1', `${SENT}续写`);

    useDocumentsStore.getState().applySyncHold('d1', {
      promotionId: 'story-marker:p1',
      codes: ['cas_conflict'],
    });

    const state = useDocumentsStore.getState();
    expect(state.syncHolds.d1).toEqual({ promotionId: 'story-marker:p1', codes: ['cas_conflict'] });
    // A hold is not a settlement: this promotion id was never applied, so re-delivering
    // its receipt must still be judged on its merits.
    expect(state.appliedPromotionIds.d1).toBeUndefined();
    expect(state.saveStates.d1.phase).toBe('blocked');
    expect(mustDraft('d1').dirty).toBe(true);
    expect(mustDraft('d1').baseContent).toBe(SENT);
  });

  it('forgets settlement and hold state when the document closes or the project resets', () => {
    openSent();
    useDocumentsStore.getState().applySyncSettlement('d1', {
      sentContent: SENT,
      promotedContent: PROMOTED,
      draft: PROMOTED,
      fingerprint: 'fp_promoted',
      promotionId: 'story-marker:p1',
      editorChanges: null,
    });
    useDocumentsStore.getState().requestClose('d1');

    const state = useDocumentsStore.getState();
    expect(state.appliedPromotionIds.d1).toBeUndefined();
    expect(state.editorEditRequests.d1).toBeUndefined();
    expect(state.syncHolds.d1).toBeUndefined();

    useDocumentsStore.getState().reset();
    expect(useDocumentsStore.getState().appliedPromotionIds).toEqual({});
    expect(useDocumentsStore.getState().editorEditRequests).toEqual({});
    expect(useDocumentsStore.getState().syncHolds).toEqual({});
  });

  it('records truncated=true when opening an oversized document', () => {
    useDocumentsStore.getState().openDocument({
      documentId: 'd-big',
      path: 'big.md',
      content: '截断内容',
      fingerprint: 'fp_big',
      truncated: true,
    });
    expect(mustDraft('d-big').truncated).toBe(true);
  });
});
