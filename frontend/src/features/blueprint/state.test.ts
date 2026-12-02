import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./services', () => ({
  fetchBlueprintCurrent: vi.fn(),
  fetchBlueprintChapters: vi.fn(),
}));

import { fetchBlueprintChapters, fetchBlueprintCurrent } from './services';
import { useBlueprintStore } from './state';
import type { BlueprintAlignment, BlueprintCurrent } from './types';

function bookCurrent(
  projectId: string,
  hash: string,
  alignment: BlueprintAlignment = 'adopted',
): BlueprintCurrent {
  return {
    project_id: projectId,
    scope: { kind: 'book' },
    content: {
      kind: 'book',
      premise: '',
      themes: '',
      synopsis: '',
      structure: '',
      style_requirements: '',
      author_notes: '',
      references: [],
      thread_plans: [],
      chapter_notes: [],
    },
    adopted_revision_id: alignment === 'empty' ? null : 'rev_1',
    content_hash: hash,
    alignment,
    chapter_revision_id: null,
    chapter_updated_at: null,
    target_ref: {
      scope_key: 'book',
      current_content_hash: hash,
      adopted_revision_id: null,
      book_revision_id: null,
      book_hash: null,
    },
    draft_source: null,
    diagnostics: [],
  };
}

beforeEach(() => {
  vi.resetAllMocks();
  useBlueprintStore.getState().reset();
});

describe('blueprint workspace state', () => {
  it('keeps the current same-scope snapshot mounted while a refresh is pending', async () => {
    const oldCurrent = bookCurrent('alpha', 'old-hash');
    const nextCurrent = bookCurrent('alpha', 'new-hash');
    useBlueprintStore.setState({
      projectId: 'alpha',
      scopeKey: 'book',
      current: oldCurrent,
      currentStatus: 'ready',
    });
    let resolveRefresh: (result: unknown) => void = () => {};
    vi.mocked(fetchBlueprintCurrent).mockImplementationOnce(
      () => new Promise((resolve) => { resolveRefresh = resolve as (result: unknown) => void; }),
    );

    const refresh = useBlueprintStore.getState().loadCurrent('alpha', 'book');

    expect(useBlueprintStore.getState().current).toBe(oldCurrent);
    expect(useBlueprintStore.getState().currentStatus).toBe('loading');
    resolveRefresh({ kind: 'ok', value: nextCurrent });
    await refresh;
    expect(useBlueprintStore.getState().current).toBe(nextCurrent);
  });

  it('drops a late response from the project it was switched away from', async () => {
    let resolveAlpha: (value: unknown) => void = () => {};
    vi.mocked(fetchBlueprintCurrent).mockImplementationOnce(
      () => new Promise((resolve) => { resolveAlpha = resolve as unknown as (value: unknown) => void; }),
    );
    const store = useBlueprintStore.getState();
    const pendingAlpha = store.loadCurrent('alpha', 'book');

    vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({
      kind: 'ok',
      value: bookCurrent('beta', 'beta-hash'),
    });
    await store.loadCurrent('beta', 'book');

    resolveAlpha({ kind: 'ok', value: bookCurrent('alpha', 'alpha-hash') });
    await pendingAlpha;

    expect(useBlueprintStore.getState().projectId).toBe('beta');
    expect(useBlueprintStore.getState().current?.content_hash).toBe('beta-hash');
    expect(useBlueprintStore.getState().current?.project_id).toBe('beta');
  });

  it('keeps loading, empty, unauthorized and failed readably apart', async () => {
    const store = useBlueprintStore.getState();
    expect(useBlueprintStore.getState().currentStatus).toBe('idle');

    vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({ kind: 'ok', value: bookCurrent('alpha', 'h1', 'empty') });
    await store.loadCurrent('alpha', 'book');
    expect(useBlueprintStore.getState().currentStatus).toBe('empty');

    vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({ kind: 'unauthorized' });
    await store.loadCurrent('alpha', 'book');
    expect(useBlueprintStore.getState().currentStatus).toBe('unauthorized');

    vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await store.loadCurrent('alpha', 'book');
    expect(useBlueprintStore.getState().currentStatus).toBe('failed');
    expect(useBlueprintStore.getState().currentDetail).toBe('network');

    vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({ kind: 'not-found' });
    await store.loadCurrent('alpha', 'chapter:missing');
    expect(useBlueprintStore.getState().currentStatus).toBe('not-found');
  });

  it('clears the previous project chapter directory on a project switch', async () => {
    const store = useBlueprintStore.getState();
    vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce({
      kind: 'ok',
      value: {
        items: [{
          chapter_id: 'ch_1', title: '第一章', note_path: '章节/1.md', status: 'draft',
          current_revision_id: 'rev_1', updated_at: '', scope_key: 'chapter:ch_1',
          alignment: 'empty', adopted_revision_id: null, content_hash: 'h', diagnostics: [],
        }],
        next_cursor: null,
        has_more: false,
      },
    });
    await store.loadChapters('alpha', null);
    expect(useBlueprintStore.getState().chapters).toHaveLength(1);

    vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({ kind: 'ok', value: bookCurrent('beta', 'h', 'empty') });
    await store.loadCurrent('beta', 'book');
    expect(useBlueprintStore.getState().chapters).toEqual([]);
    expect(useBlueprintStore.getState().nextCursor).toBeNull();
  });

  it('reloads the directory from the start when the cursor went stale', async () => {
    const store = useBlueprintStore.getState();
    const row = {
      chapter_id: 'ch_1', title: '第一章', note_path: '章节/1.md', status: 'draft',
      current_revision_id: 'rev_1', updated_at: '', scope_key: 'chapter:ch_1',
      alignment: 'empty' as BlueprintAlignment, adopted_revision_id: null, content_hash: 'h', diagnostics: [],
    };
    vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce({ kind: 'stale' });
    vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce({
      kind: 'ok',
      value: { items: [row], next_cursor: null, has_more: false },
    });

    await store.loadChapters('alpha', 'stale-cursor');

    expect(useBlueprintStore.getState().chapters.map((item) => item.chapter_id)).toEqual(['ch_1']);
    expect(useBlueprintStore.getState().nextCursor).toBeNull();
  });

  it('appends a page without duplicating rows when a cursor is valid', async () => {
    const store = useBlueprintStore.getState();
    const row = (index: number) => ({
      chapter_id: `ch_${index}`, title: `第${index}章`, note_path: `章节/${index}.md`, status: 'draft',
      current_revision_id: `rev_${index}`, updated_at: '', scope_key: `chapter:ch_${index}`,
      alignment: 'empty' as BlueprintAlignment, adopted_revision_id: null, content_hash: 'h', diagnostics: [],
    });
    vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce({
      kind: 'ok',
      value: { items: [row(1)], next_cursor: 'c1', has_more: true },
    });
    await store.loadChapters('alpha', null);
    vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce({
      kind: 'ok',
      value: { items: [row(2)], next_cursor: null, has_more: false },
    });
    await store.loadChapters('alpha', 'c1');

    expect(useBlueprintStore.getState().chapters.map((item) => item.chapter_id)).toEqual(['ch_1', 'ch_2']);
    expect(useBlueprintStore.getState().nextCursor).toBeNull();
  });
});

it('离开深链作用域后清除旧草案目标，返回时不重复展开', async () => {
  vi.mocked(fetchBlueprintCurrent).mockResolvedValue({ kind: 'ok', value: bookCurrent('alpha', 'hash') });
  useBlueprintStore.setState({ projectId: 'alpha', scopeKey: 'book' });
  useBlueprintStore.getState().requestReview('alpha', 'book', 'draft1');
  await useBlueprintStore.getState().selectScope('alpha', 'chapter:chosen');
  expect(useBlueprintStore.getState().reviewRequest).toBeNull();
});
