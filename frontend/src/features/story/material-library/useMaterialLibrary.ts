import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import {
  fetchMaterialHighlights,
  fetchMaterialLibrary,
  type MaterialLibraryItem,
  type MaterialLibraryPage,
  type MaterialStatusScope,
  type MaterialSort,
} from '../../../services/storyMaterials';

/**
 * 资料库列表与重点卡片的读取（AM06）。
 *
 * 三条界线：
 * - **请求身份**是 `projectId + q + typeKey + status + sort`；换身份就换 generation，
 *   迟到的旧响应（尤其是另一个项目的）一律丢掉，不覆盖当前页。
 * - 重点卡片有自己的分页游标：翻重点不影响普通列表的 `offset`，反之亦然。
 * - 这里不写任何正典/偏好：它是读面。“设为重点”走偏好接口（独立 CAS）。
 */

export interface MaterialLibraryQueryState {
  q?: string;
  typeKey?: string | null;
  status?: MaterialStatusScope;
  sort?: MaterialSort;
}

export interface MaterialLibraryState {
  items: MaterialLibraryItem[];
  itemsById: ReadonlyMap<string, MaterialLibraryItem>;
  total: number;
  typeCounts: Record<string, number>;
  /** 整页共用的显示字段标签（字段 id → 作者可读名）。 */
  displayFieldLabels: Record<string, string>;
  hasMore: boolean;
  loading: boolean;
  error: string | null;
}

export interface UseMaterialLibraryResult extends MaterialLibraryState, MaterialHighlightsState {
  loadMore: () => Promise<number | null>;
  loadMoreHighlights: () => Promise<void>;
  refresh: () => void;
}

export interface MaterialHighlightsState {
  highlights: MaterialLibraryItem[];
  highlightsHasMore: boolean;
  highlightsLoading: boolean;
  highlightsError: string | null;
  collectionRevisionId: string;
}

const PAGE_LIMIT = 50;
export const MATERIAL_HIGHLIGHT_PAGE_LIMIT = 4;

function emptyPage(): MaterialLibraryPage {
  return {
    items: [], total: 0, type_counts: {}, has_more: false, limit: PAGE_LIMIT, offset: 0,
    collection_revision_id: '', display_field_labels: {},
  };
}

function querySignature(projectId: string, query: MaterialLibraryQueryState): string {
  return [projectId, query.q ?? '', query.typeKey ?? '', query.status ?? 'unarchived', query.sort ?? 'name'].join('\u0000');
}

export function useMaterialLibrary(
  projectId: string,
  query: MaterialLibraryQueryState = {},
): UseMaterialLibraryResult {
  const { q, typeKey, status, sort } = query;
  const signature = querySignature(projectId, { q, typeKey, status, sort });
  const generation = useRef(0);
  const highlightGeneration = useRef(0);
  const [reloadToken, setReloadToken] = useState(0);

  const [page, setPage] = useState<MaterialLibraryPage>(emptyPage);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [highlights, setHighlights] = useState<MaterialLibraryItem[]>([]);
  const [highlightsHasMore, setHighlightsHasMore] = useState(false);
  const [highlightsLoading, setHighlightsLoading] = useState(true);
  const [highlightsError, setHighlightsError] = useState<string | null>(null);
  const [collectionRevisionId, setCollectionRevisionId] = useState('');

  const current = useMemo(() => ({ q, typeKey, status, sort }), [q, typeKey, status, sort]);

  const displayFieldLabels = useMemo(
    () => ({ ...page.display_field_labels }),
    [page.display_field_labels],
  );

  useEffect(() => {
    const request = ++generation.current;
    setLoading(true);
    setError(null);
    void fetchMaterialLibrary(projectId, { ...current, limit: PAGE_LIMIT, offset: 0 })
      .then((result) => {
        // 迟到的旧请求（换了项目或换了筛选）一律丢掉。
        if (request !== generation.current) return;
        setLoading(false);
        if (result.kind === 'ok') {
          setPage(result.page);
          setCollectionRevisionId(result.page.collection_revision_id);
          return;
        }
        setPage(emptyPage());
        setError(result.kind === 'failed' ? result.detail : result.kind);
      })
      .catch((reason: unknown) => {
        if (request !== generation.current) return;
        setLoading(false);
        setPage(emptyPage());
        setError(reason instanceof Error ? reason.message : 'unknown');
      });
  }, [signature, reloadToken, projectId, current]);

  useEffect(() => {
    const request = ++highlightGeneration.current;
    setHighlightsLoading(true);
    setHighlightsError(null);
    void fetchMaterialHighlights(projectId, {
      ...current, limit: MATERIAL_HIGHLIGHT_PAGE_LIMIT, offset: 0,
    })
      .then((result) => {
        if (request !== highlightGeneration.current) return;
        setHighlightsLoading(false);
        if (result.kind === 'ok') {
          setHighlights(result.page.items);
          setHighlightsHasMore(result.page.has_more);
          return;
        }
        setHighlights([]);
        setHighlightsHasMore(false);
        setHighlightsError(result.kind === 'failed' ? result.detail : result.kind);
      })
      .catch((reason: unknown) => {
        if (request !== highlightGeneration.current) return;
        setHighlightsLoading(false);
        setHighlights([]);
        setHighlightsHasMore(false);
        setHighlightsError(reason instanceof Error ? reason.message : 'unknown');
      });
  }, [signature, reloadToken, projectId, current]);

  const loadMore = useCallback(async (): Promise<number | null> => {
    const request = generation.current;
    const previousCount = page.items.length;
    const result = await fetchMaterialLibrary(projectId, {
      ...current, limit: PAGE_LIMIT, offset: previousCount,
    });
    if (request !== generation.current) return null;
    if (result.kind !== 'ok') {
      setError(result.kind === 'failed' ? result.detail : result.kind);
      return null;
    }
    const seen = new Set(page.items.map((item) => item.id));
    const appendedCount = result.page.items.filter((item) => !seen.has(item.id)).length;
    // 追加时按 id 去重：翻页期间别的写入不该让同一行出现两次。
    setPage((previous) => {
      const existingIds = new Set(previous.items.map((item) => item.id));
      const appended = result.page.items.filter((item) => !existingIds.has(item.id));
      return {
        ...result.page,
        items: [...previous.items, ...appended],
        // 标签是字段定义：翻页只多不少，合并而不是替换。
        display_field_labels: {
          ...previous.display_field_labels,
          ...result.page.display_field_labels,
        },
      };
    });
    return appendedCount > 0 ? previousCount : null;
  }, [projectId, current, page.items]);

  const loadMoreHighlights = useCallback(async () => {
    const request = highlightGeneration.current;
    const result = await fetchMaterialHighlights(projectId, {
      ...current, limit: MATERIAL_HIGHLIGHT_PAGE_LIMIT, offset: highlights.length,
    });
    if (request !== highlightGeneration.current) return;
    if (result.kind !== 'ok') {
      setHighlightsError(result.kind === 'failed' ? result.detail : result.kind);
      return;
    }
    setHighlights((previous) => {
      const seen = new Set(previous.map((item) => item.id));
      return [...previous, ...result.page.items.filter((item) => !seen.has(item.id))];
    });
    setHighlightsHasMore(result.page.has_more);
  }, [projectId, current, highlights.length]);

  const refresh = useCallback(() => setReloadToken((value) => value + 1), []);

  const itemsById = useMemo(
    () => new Map(page.items.map((item) => [item.id, item])),
    [page.items],
  );

  return {
    items: page.items,
    itemsById,
    total: page.total,
    typeCounts: page.type_counts,
    displayFieldLabels,
    hasMore: page.has_more,
    loading,
    error,
    highlights,
    highlightsHasMore,
    highlightsLoading,
    highlightsError,
    collectionRevisionId,
    loadMore,
    loadMoreHighlights,
    refresh,
  };
}
