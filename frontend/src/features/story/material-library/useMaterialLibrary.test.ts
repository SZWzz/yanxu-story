import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchMaterialHighlights, fetchMaterialLibrary } from '../../../services/storyMaterials';
import {
  MATERIAL_HIGHLIGHT_PAGE_LIMIT,
  useMaterialLibrary,
  type MaterialLibraryQueryState,
} from './useMaterialLibrary';

vi.mock('../../../services/storyMaterials', () => ({
  fetchMaterialLibrary: vi.fn(),
  fetchMaterialHighlights: vi.fn(),
}));

function item(id: string, over: Record<string, unknown> = {}) {
  return {
    id,
    kind: 'character',
    type_id: 'builtin:character',
    type_label: '人物',
    base_kind: 'character',
    name: `名字${id}`,
    summary: '',
    aliases: [],
    status: 'active',
    revision_id: `rev_${id}`,
    tags: [],
    highlight_order: null,
    display_fields: [],
    preference_revision_id: 'mpref_1',
    updated_at: '',
    ...over,
  };
}

function page(items: ReturnType<typeof item>[], over: Record<string, unknown> = {}) {
  return {
    kind: 'ok' as const,
    page: {
      items,
      total: items.length,
      type_counts: { 'builtin:character': items.length },
      has_more: false,
      limit: 50,
      offset: 0,
      collection_revision_id: 'mpo_1',
      ...over,
    },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchMaterialLibrary).mockResolvedValue(page([]));
  vi.mocked(fetchMaterialHighlights).mockResolvedValue(page([]));
});

describe('useMaterialLibrary', () => {
  it('首屏一次读 50 条，重点用另一个请求、默认 4 张', async () => {
    vi.mocked(fetchMaterialLibrary).mockResolvedValue(page([item('a')], { total: 60, has_more: true }));
    vi.mocked(fetchMaterialHighlights).mockResolvedValue(page([item('b', { highlight_order: 0 })], { limit: MATERIAL_HIGHLIGHT_PAGE_LIMIT }));

    const { result } = renderHook(() => useMaterialLibrary('alpha'));

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(fetchMaterialLibrary).toHaveBeenCalledWith('alpha', expect.objectContaining({ limit: 50, offset: 0 }));
    expect(fetchMaterialHighlights).toHaveBeenCalledWith('alpha', expect.objectContaining({ limit: 4, offset: 0 }));
    expect(result.current.total).toBe(60);
    expect(result.current.hasMore).toBe(true);
    expect(result.current.typeCounts).toEqual({ 'builtin:character': 1 });
    expect(result.current.highlights.map((row) => row.id)).toEqual(['b']);
    expect(result.current.itemsById.get('a')?.name).toBe('名字a');
    expect(result.current.collectionRevisionId).toBe('mpo_1');
  });

  it('筛选同时作用在列表与重点上', async () => {
    const { result, rerender } = renderHook(
      ({ query }: { query: MaterialLibraryQueryState }) => useMaterialLibrary('alpha', query),
      { initialProps: { query: { q: '' } as MaterialLibraryQueryState } },
    );
    await waitFor(() => expect(result.current.loading).toBe(false));

    rerender({ query: { q: '灯塔', status: 'archived' } });

    await waitFor(() => expect(fetchMaterialLibrary).toHaveBeenLastCalledWith(
      'alpha',
      expect.objectContaining({ q: '灯塔', status: 'archived', offset: 0 }),
    ));
    expect(fetchMaterialHighlights).toHaveBeenLastCalledWith(
      'alpha',
      expect.objectContaining({ q: '灯塔', status: 'archived', offset: 0 }),
    );
  });

  it('迟到 projectA 的响应不覆盖当前项目 B 的页与重点', async () => {
    let resolveAlpha: (value: unknown) => void = () => {};
    let resolveBeta: (value: unknown) => void = () => {};
    vi.mocked(fetchMaterialLibrary).mockImplementation((projectId: string) => new Promise((resolve) => {
      if (projectId === 'alpha') resolveAlpha = resolve;
      else resolveBeta = resolve;
    }) as never);
    vi.mocked(fetchMaterialHighlights).mockImplementation((projectId: string) => Promise.resolve(
      page([item(projectId === 'alpha' ? 'from-alpha' : 'from-beta')]),
    ) as never);

    const { result, rerender } = renderHook(
      ({ projectId }: { projectId: string }) => useMaterialLibrary(projectId),
      { initialProps: { projectId: 'alpha' } },
    );
    rerender({ projectId: 'beta' });

    resolveBeta(page([item('beta-row')], { total: 7 }));
    await waitFor(() => expect(result.current.items.map((row) => row.id)).toEqual(['beta-row']));

    // 现在才回来的是 alpha 的响应：它必须被丢掉。
    resolveAlpha(page([item('alpha-row')], { total: 99 }));
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(result.current.items.map((row) => row.id)).toEqual(['beta-row']);
    expect(result.current.total).toBe(7);
    await waitFor(() => expect(result.current.highlights.map((row) => row.id)).toEqual(['from-beta']));
  });

  it('翻页按 items.length 取下一页，并按 id 去重', async () => {
    vi.mocked(fetchMaterialLibrary)
      .mockResolvedValueOnce(page([item('a'), item('b')], { total: 3, has_more: true }))
      .mockResolvedValueOnce(page([item('b'), item('c')], { total: 3, has_more: false, offset: 2 }));

    const { result } = renderHook(() => useMaterialLibrary('alpha'));
    await waitFor(() => expect(result.current.loading).toBe(false));

    await act(async () => { await result.current.loadMore(); });

    expect(fetchMaterialLibrary).toHaveBeenLastCalledWith('alpha', expect.objectContaining({ offset: 2 }));
    expect(result.current.items.map((row) => row.id)).toEqual(['a', 'b', 'c']);
    expect(result.current.hasMore).toBe(false);
  });

  it('重点的「更多」只动重点列表，不动普通列表的 offset', async () => {
    vi.mocked(fetchMaterialHighlights)
      .mockResolvedValueOnce(page([item('h1')], { total: 5, has_more: true, limit: 4 }))
      .mockResolvedValueOnce(page([item('h1'), item('h2')], { total: 5, has_more: false, limit: 4, offset: 4 }));

    const { result } = renderHook(() => useMaterialLibrary('alpha'));
    await waitFor(() => expect(result.current.loading).toBe(false));
    await waitFor(() => expect(result.current.highlights).toHaveLength(1));

    await act(async () => { await result.current.loadMoreHighlights(); });

    expect(fetchMaterialHighlights).toHaveBeenLastCalledWith('alpha', expect.objectContaining({ offset: 1 }));
    expect(result.current.highlights.map((row) => row.id)).toEqual(['h1', 'h2']);
    expect(result.current.highlightsHasMore).toBe(false);
    expect(fetchMaterialLibrary).toHaveBeenCalledTimes(1);
  });

  it('读取失败留下可显示的说明，并把这一页清空', async () => {
    vi.mocked(fetchMaterialLibrary).mockResolvedValue({ kind: 'failed', detail: 'boom' });
    vi.mocked(fetchMaterialHighlights).mockResolvedValue({ kind: 'failed', detail: 'no-highlights' });

    const { result } = renderHook(() => useMaterialLibrary('alpha'));

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe('boom');
    expect(result.current.items).toEqual([]);
    expect(result.current.total).toBe(0);
    expect(result.current.highlightsError).toBe('no-highlights');
    expect(result.current.highlights).toEqual([]);
  });
});
