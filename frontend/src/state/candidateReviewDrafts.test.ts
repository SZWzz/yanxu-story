import { beforeEach, describe, expect, it } from 'vitest';

import {
  candidateDraftDirty,
  candidateRefreshDecision,
  useCandidateReviewDrafts,
  type CandidateReviewBase,
} from './candidateReviewDrafts';

const identity = { projectId: 'alpha', chapterId: 'chapter_1', candidateId: 'candidate_1' };
const other = { projectId: 'beta', chapterId: 'chapter_1', candidateId: 'candidate_1' };

function base(overrides: Partial<CandidateReviewBase> = {}): CandidateReviewBase {
  return {
    baseCandidateHash: 'h1',
    baseContent: '原稿。',
    baseAcceptedIds: [],
    baseManualEdit: false,
    content: '原稿。',
    acceptedIds: [],
    manualEdit: false,
    previewHash: null,
    ...overrides,
  };
}

function store() {
  return useCandidateReviewDrafts.getState();
}

describe('candidateRefreshDecision', () => {
  it('replaces a clean local copy and retains a dirty one for the same server hash', () => {
    expect(candidateRefreshDecision({ dirty: false, baseCandidateHash: 'h1' }, { content_hash: 'h1' }))
      .toBe('replace-clean');
    expect(candidateRefreshDecision({ dirty: true, baseCandidateHash: 'h1' }, { content_hash: 'h1' }))
      .toBe('retain-local');
  });

  it('asks for comparison instead of rebasing when the server candidate changed under a dirty copy', () => {
    expect(candidateRefreshDecision({ dirty: true, baseCandidateHash: 'h1' }, { content_hash: 'h2' }))
      .toBe('compare-remote');
  });
});

describe('candidate review drafts owner', () => {
  beforeEach(() => {
    store().reset();
  });

  it('seeds from the server baseline once and then keeps the author copy on the same hash', () => {
    expect(store().receive(identity, base(), { content_hash: 'h1' })).toBe('replace-clean');
    store().edit(identity, { content: '作者本地稿。', pushUndo: true });

    expect(store().receive(identity, base(), { content_hash: 'h1' })).toBe('retain-local');
    const draft = store().read(identity);
    expect(draft?.content).toBe('作者本地稿。');
    expect(draft?.undo).toHaveLength(1);
    expect(draft?.remoteChangedHash).toBeNull();
  });

  it('keeps the local copy and does not silently rebase the base hash when the server changed', () => {
    store().receive(identity, base(), { content_hash: 'h1' });
    store().edit(identity, { content: '本地未保存稿。', pushUndo: true });

    const decision = store().receive(
      identity,
      base({ baseCandidateHash: 'h2', baseContent: '服务端新稿。', content: '服务端新稿。' }),
      { content_hash: 'h2' },
    );

    expect(decision).toBe('compare-remote');
    const draft = store().read(identity);
    expect(draft?.content).toBe('本地未保存稿。');
    expect(draft?.baseCandidateHash).toBe('h1');
    expect(draft?.remoteChangedHash).toBe('h2');
  });

  it('replaces the working copy when it is clean', () => {
    store().receive(identity, base(), { content_hash: 'h1' });

    const decision = store().receive(
      identity,
      base({ baseCandidateHash: 'h2', baseContent: '服务端新稿。', content: '服务端新稿。' }),
      { content_hash: 'h2' },
    );

    expect(decision).toBe('replace-clean');
    expect(store().read(identity)?.content).toBe('服务端新稿。');
  });

  it('does not settle a late acknowledgement onto input typed after the save was sent', () => {
    store().receive(identity, base(), { content_hash: 'h1' });
    store().edit(identity, { content: '第一次编辑。' });
    const sentGeneration = store().read(identity)!.generation;
    store().edit(identity, { content: '保存期间继续输入。' });

    const settled = store().settle(identity, sentGeneration, {
      previewHash: 'saved_hash',
      baseContent: '第一次编辑。',
      baseCandidateHash: 'saved_hash',
    });

    expect(settled).toBe(false);
    const draft = store().read(identity)!;
    expect(draft.content).toBe('保存期间继续输入。');
    expect(draft.previewHash).toBeNull();
    expect(candidateDraftDirty(draft)).toBe(true);
  });

  it('settles the generation it saw and clears dirty for an unchanged buffer', () => {
    store().receive(identity, base(), { content_hash: 'h1' });
    store().edit(identity, { content: '保存的内容。' });
    const sentGeneration = store().read(identity)!.generation;

    expect(store().settle(identity, sentGeneration, {
      previewHash: 'saved_hash',
      baseContent: '保存的内容。',
      baseCandidateHash: 'saved_hash',
    })).toBe(true);

    const draft = store().read(identity)!;
    expect(candidateDraftDirty(draft)).toBe(false);
    expect(draft.previewHash).toBe('saved_hash');
    expect(draft.baseCandidateHash).toBe('saved_hash');
  });

  it('restores content, paragraph selection, manual flag and preview binding on undo', () => {
    store().receive(identity, base({ content: '原稿。', previewHash: 'h1' }), { content_hash: 'h1' });
    store().edit(identity, { acceptedIds: ['c1'], content: '接受后的稿。', previewHash: null, pushUndo: true });
    store().edit(identity, { content: '手工再改。', manualEdit: true, pushUndo: true });

    store().undo(identity);
    let draft = store().read(identity)!;
    expect(draft.content).toBe('接受后的稿。');
    expect(draft.acceptedIds).toEqual(['c1']);
    expect(draft.manualEdit).toBe(false);

    store().undo(identity);
    draft = store().read(identity)!;
    expect(draft.content).toBe('原稿。');
    expect(draft.acceptedIds).toEqual([]);
    expect(draft.previewHash).toBe('h1');
    expect(draft.undo).toHaveLength(0);
  });

  it('keys working copies by project, chapter and candidate so another project cannot read them', () => {
    store().receive(identity, base(), { content_hash: 'h1' });
    store().edit(identity, { content: 'alpha 的稿。' });

    expect(store().read(other)).toBeNull();
    store().discard(identity);
    expect(store().read(identity)).toBeNull();
  });
});
