import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';

import {
  editorDraftDirty,
  editorRecoveryDocumentId,
  loadEditorDraft,
  persistEditorDraft,
  removeEditorDraft,
  useEditorDrafts,
  type EditorDraftIdentity,
} from './editorDrafts';
import { recoveryStore } from '../../services/recovery';
import type { BookBlueprintContent, ChapterBlueprintContent } from './types';

const identity: EditorDraftIdentity = { projectId: 'alpha', scopeKey: 'chapter:ch_1', draftId: null };

function chapter(purpose: string): ChapterBlueprintContent {
  return {
    kind: 'chapter',
    title: '第一章',
    purpose,
    goals: [],
    direction: '',
    outline: [],
    conflict_and_emotion: '',
    author_notes: '',
    pov_entity_id: null,
    participant_entity_ids: [],
    references: [],
    thread_plans: [],
  };
}

function book(premise: string): BookBlueprintContent {
  return {
    kind: 'book',
    premise,
    themes: '',
    synopsis: '',
    structure: '',
    style_requirements: '',
    author_notes: '',
    references: [],
    thread_plans: [],
    chapter_notes: [],
  };
}

function store() {
  return useEditorDrafts.getState();
}

beforeEach(() => {
  store().reset();
});

describe('blueprint editor drafts', () => {
  it('seeds from the server baseline and starts clean', () => {
    store().seed(identity, { content: chapter('服务端目的'), baseContentHash: 'h1', baseAdoptedRevisionId: null });

    const buffer = store().read(identity)!;
    expect(buffer.content).toEqual(chapter('服务端目的'));
    expect(buffer.dirty).toBe(false);
    expect(buffer.generation).toBe(0);
  });

  it('does not overwrite author input when the server baseline is re-read', () => {
    store().seed(identity, { content: chapter('服务端目的'), baseContentHash: 'h1', baseAdoptedRevisionId: null });
    store().edit(identity, chapter('作者写的'));

    store().seed(identity, { content: chapter('服务端新目的'), baseContentHash: 'h2', baseAdoptedRevisionId: 'rev_2' });

    expect(store().read(identity)!.content).toEqual(chapter('作者写的'));
    expect(store().read(identity)!.dirty).toBe(true);

    // 明确要求替换时才换基线（例如作者选了「基于当前版本另存副本」）。
    store().seed(
      identity,
      { content: chapter('服务端新目的'), baseContentHash: 'h2', baseAdoptedRevisionId: 'rev_2' },
      { replace: true },
    );
    expect(store().read(identity)!.content).toEqual(chapter('服务端新目的'));
    expect(store().read(identity)!.dirty).toBe(false);
  });

  it('never lets a late acknowledgement clobber input typed after the save was sent', () => {
    store().seed(identity, { content: chapter('基线'), baseContentHash: 'h1', baseAdoptedRevisionId: null });
    store().edit(identity, chapter('第一次编辑'));
    const sentGeneration = store().read(identity)!.generation;
    store().edit(identity, chapter('保存期间继续输入'));

    const applied = store().ack(identity, sentGeneration, {
      draftId: 'draft_1', revision: 1, contentHash: 'h_first',
    });

    expect(applied).toBe(false);
    const buffer = store().read(identity)!;
    expect(buffer.content).toEqual(chapter('保存期间继续输入'));
    expect(buffer.dirty).toBe(true);
    expect(buffer.serverDraftId).toBeNull();
  });

  it('settles the acknowledgement it saw and becomes clean against the saved content', () => {
    store().seed(identity, { content: chapter('基线'), baseContentHash: 'h1', baseAdoptedRevisionId: null });
    store().edit(identity, chapter('保存的内容'));
    const sentGeneration = store().read(identity)!.generation;
    store().markSaving(identity, 'op_1');

    const applied = store().ack(identity, sentGeneration, {
      draftId: 'draft_1', revision: 1, contentHash: 'h_saved', baseContentHash: 'h_saved',
    });

    expect(applied).toBe(true);
    const buffer = store().read(identity)!;
    expect(buffer.serverDraftId).toBe('draft_1');
    expect(buffer.serverRevision).toBe(1);
    expect(buffer.baseContentHash).toBe('h_saved');
    expect(editorDraftDirty(buffer)).toBe(false);
    expect(buffer.inFlight).toBe(false);
  });

  it('keeps an acknowledged server draft when the adopted baseline is re-read', () => {
    store().seed(identity, { content: chapter('基线'), baseContentHash: 'h1', baseAdoptedRevisionId: null });
    store().edit(identity, chapter('保存到服务端的工作副本'));
    const sentGeneration = store().read(identity)!.generation;
    store().markSaving(identity, 'op_1');
    store().ack(identity, sentGeneration, {
      draftId: 'draft_1', revision: 1, contentHash: 'h_draft', baseContentHash: 'h1',
    });

    // 切范围返回或 current 重读时，采用基线变化不能抹掉作者已保存但尚未采用的草稿。
    store().seed(identity, {
      content: chapter('其他入口采用的新基线'),
      baseContentHash: 'h2',
      baseAdoptedRevisionId: 'rev_2',
    });

    const buffer = store().read(identity)!;
    expect(buffer.content).toEqual(chapter('保存到服务端的工作副本'));
    expect(buffer.serverDraftId).toBe('draft_1');
    expect(buffer.baseContentHash).toBe('h1');
    expect(editorDraftDirty(buffer)).toBe(false);
  });

  it('freezes on an unknown outcome until the author reconciles, instead of resending', () => {
    store().seed(identity, { content: chapter('基线'), baseContentHash: 'h1', baseAdoptedRevisionId: null });
    store().edit(identity, chapter('要保存的'));
    store().markSaving(identity, 'op_1');

    store().markUnknown(identity, 'op_1');

    const frozen = store().read(identity)!;
    expect(frozen.unknown).toBe(true);
    expect(frozen.inFlight).toBe(false);
    expect(frozen.pendingOperationId).toBe('op_1');
    expect(frozen.content).toEqual(chapter('要保存的'));

    store().clearUnknown(identity);
    expect(store().read(identity)!.unknown).toBe(false);
  });

  it('keys buffers by project, scope and draft so they cannot leak into each other', () => {
    const otherScope: EditorDraftIdentity = { projectId: 'alpha', scopeKey: 'book', draftId: null };
    const otherProject: EditorDraftIdentity = { projectId: 'beta', scopeKey: 'chapter:ch_1', draftId: null };
    store().seed(identity, { content: chapter('章'), baseContentHash: 'h1', baseAdoptedRevisionId: null });
    store().seed(otherScope, { content: book('全书'), baseContentHash: 'h2', baseAdoptedRevisionId: null });

    expect(store().read(identity)!.content).toEqual(chapter('章'));
    expect(store().read(otherScope)!.content).toEqual(book('全书'));
    expect(store().read(otherProject)).toBeNull();

    store().forgetProject('alpha');
    expect(store().read(identity)).toBeNull();
    expect(store().read(otherScope)).toBeNull();
  });

  it('discards one working copy without touching its neighbours', () => {
    const other: EditorDraftIdentity = { projectId: 'beta', scopeKey: 'book', draftId: null };
    store().seed(identity, { content: chapter('章'), baseContentHash: 'h1', baseAdoptedRevisionId: null });
    store().seed(other, { content: book('全书'), baseContentHash: 'h2', baseAdoptedRevisionId: null });

    store().discard(identity);

    expect(store().read(identity)).toBeNull();
    expect(store().read(other)!.content).toEqual(book('全书'));
  });

  it('mirrors a dirty working copy into local recovery and clears it once clean', async () => {
    store().seed(identity, { content: chapter('基线'), baseContentHash: 'h1', baseAdoptedRevisionId: null });
    store().edit(identity, chapter('没保存的字'));

    await persistEditorDraft(identity, store().read(identity)!);

    const key = editorRecoveryDocumentId(identity);
    expect(key.startsWith('blueprint:')).toBe(true);
    const row = await recoveryStore.load('alpha', key);
    expect(row?.kind).toBe('blueprint');
    expect(row?.path).toBe('');
    expect(JSON.parse(row!.draft).purpose).toBe('没保存的字');
    expect(row?.baseFingerprint).toBe('h1');

    const restored = await loadEditorDraft(identity);
    expect(restored?.baseFingerprint).toBe('h1');
    expect((restored?.content as ChapterBlueprintContent).purpose).toBe('没保存的字');

    // 干净了就不该留着旧副本。
    store().edit(identity, chapter('基线'));
    await persistEditorDraft(identity, store().read(identity)!);
    expect(await recoveryStore.load('alpha', key)).toBeNull();
  });

  it('ignores a recovery record that is not a blueprint working copy', async () => {
    const key = editorRecoveryDocumentId(identity);
    await recoveryStore.save({
      kind: 'document',
      projectId: 'alpha',
      documentId: key,
      path: '章节/1.md',
      draft: '正文草稿',
      baseFingerprint: 'fp',
      savedAt: new Date().toISOString(),
    });

    expect(await loadEditorDraft(identity)).toBeNull();
  });

  it('returns null for a corrupted blueprint recovery payload instead of throwing', async () => {
    const key = editorRecoveryDocumentId(identity);
    await recoveryStore.save({
      kind: 'blueprint',
      projectId: 'alpha',
      documentId: key,
      path: '',
      draft: '{not json',
      baseFingerprint: 'h1',
      savedAt: new Date().toISOString(),
    });

    expect(await loadEditorDraft(identity)).toBeNull();
    await removeEditorDraft(identity);
    expect(await recoveryStore.load('alpha', key)).toBeNull();
  });
});

describe('blueprint revisions after recovery or adoption', () => {
  it('orders a slow local write before clearing a successfully saved draft', async () => {
    store().seed(identity, { content: chapter('之前'), baseContentHash: 'a', baseAdoptedRevisionId: null });
    store().edit(identity, chapter('别在保存成功后再恢复'));
    const originalSave = recoveryStore.save.bind(recoveryStore);
    let finish!: () => void;
    const delayed = vi.spyOn(recoveryStore, 'save').mockImplementationOnce(async record => {
      await new Promise<void>(resolve => { finish = resolve; });
      await originalSave(record);
    });
    try {
      const local = persistEditorDraft(identity, store().read(identity)!);
      const clear = removeEditorDraft(identity);
      finish();
      await Promise.all([local, clear]);
      expect(await loadEditorDraft(identity)).toBeNull();
    } finally {
      delayed.mockRestore();
      await removeEditorDraft(identity);
    }
  });

  it('preserves the exact full-book and chapter revision when a local edit is recovered', async () => {
    const draft = chapter('旧稿');
    store().seed(identity, {
      content: draft, baseContentHash: 'same-hash', baseAdoptedRevisionId: 'rev_work',
      baseBookRevisionId: 'rev_book', serverDraftId: 'draft', serverRevision: 4,
    });
    store().edit(identity, chapter('改了一句'));
    await persistEditorDraft(identity, store().read(identity)!);
    expect(await loadEditorDraft(identity)).toMatchObject({
      content: { purpose: '改了一句' }, baseFingerprint: 'same-hash',
      baseAdoptedRevisionId: 'rev_work', baseBookRevisionId: 'rev_book',
    });
    await removeEditorDraft(identity);
  });

  it('detaches the adopted revision so the next edit saves a new draft', () => {
    const {result} = renderHook(() => [
      useChapterWorkflowChanges('alpha', 'plot')[0], useChapterWorkflowChanges('other', 'plot')[0],
    ]);
    store().seed(identity, {
      content: chapter('旧稿'), baseContentHash: 'a', baseAdoptedRevisionId: null,
      serverDraftId: 'draft', serverRevision: 4,
    });
    expect(result.current).toEqual([0,0]);
    act(() => store().settleAdopted(identity, { draftId: 'draft', revision: 4, contentHash: 'b', adoptedRevisionId: 'rev_1' }));
    expect(result.current).toEqual([1,0]);
    expect(store().read(identity)).toMatchObject({
      serverDraftId: null, serverRevision: null, baseContentHash: 'b', baseAdoptedRevisionId: 'rev_1',
    });
    store().edit(identity, chapter('改了一句'));
    expect(store().read(identity)?.dirty).toBe(true);
    expect(result.current).toEqual([1,0]);
  });
});

it('restores the last edited manual revision for a guarded update after reloading', async () => {
  const manual = { content: chapter('手稿'), baseContentHash:'initial', baseAdoptedRevisionId:'r1',
    serverDraftId:'other', serverContentHash:'other-v5', serverRevision:5 };
  store().seed(identity, manual);
  store().edit(identity, chapter('改手稿'));
  await persistEditorDraft(identity, store().read(identity)!);
  expect(await loadEditorDraft(identity)).toMatchObject({
    content: chapter('改手稿'), baseContent: manual.content, serverDraftId:'other', serverRevision:5, serverContentHash:'other-v5',
  });
  await removeEditorDraft(identity);
});

it('本地恢复、历史版本复制和再编辑都不复用旧蓝图声音卡，原始记录保持可读', () => {
  const target = { projectId: 'alpha', scopeKey: 'book', draftId: null };
  const legacy = { ...book('原稿'), character_voice_cards: [{ entity_id: 'id_1', speech_traits: '慢', catchphrases: [], taboo_phrases: [] }] };
  store().seed(target, { content: legacy, baseContent: book('原稿'), baseContentHash: 'h', baseAdoptedRevisionId: null }, { replace: true });
  expect(store().read(target)?.content).toEqual(book('原稿'));
  expect(store().read(target)?.dirty).toBe(false);
  store().edit(target, { ...legacy, premise: '更新' });
  expect(store().read(target)?.content).toEqual(book('更新'));
  expect(store().read(target)?.dirty).toBe(true);
  expect(legacy.character_voice_cards[0].speech_traits).toBe('慢');
});

it('保留旧本地草稿中未采用的声音卡，仅作只读恢复，不能带入新草稿或其他项目', async () => {
  const target = { projectId: 'alpha', scopeKey: 'book', draftId: null };
  const cards = [{ entity_id: 'id_1', speech_traits: '慢' }];
  await recoveryStore.save({ kind: 'blueprint', projectId: 'alpha', documentId: editorRecoveryDocumentId(target),
    path: '', draft: JSON.stringify({ ...book('旧草稿'), character_voice_cards: cards }), baseFingerprint: null,
    savedAt: new Date().toISOString() });
  expect((await loadEditorDraft(target))?.content).toEqual(book('旧草稿'));
  await removeEditorDraft(target);
  const { loadLocalVoiceArchive } = await import('./editorDrafts');
  expect(await loadLocalVoiceArchive('alpha')).toEqual(cards);
  expect(await loadLocalVoiceArchive('beta')).toEqual([]);
});
