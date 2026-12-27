import { useCallback, useEffect, useMemo, useState } from 'react';

import type { StoryEntityRow } from '../../services/story';
import type { MaterialStatusScope } from '../../services/storyMaterials';
import { materialProjectionRows } from './material-library/materialProjection';
import { useMaterialLibrary } from './material-library/useMaterialLibrary';

/**
 * 将故事资料面的 status 筛选值映射为 `/material-library` 投影查询接受的范围。
 */
export function mapMaterialStatusScope(status?: string): MaterialStatusScope {
  if (status === 'archived') return 'archived';
  if (status === 'active') return 'unarchived';
  return 'all';
}

/**
 * 管理类型筛选态（服务端投影 `materialLibrary`）与默认实体列表的双数据源同步：
 * - 透传 `status` 到 `useMaterialLibrary`；
 * - 为类型筛选态维护独立可翻页的 `typedPageStart`（修复 101+ 条目死锁）；
 * - 允许 `MaterialCopyDialog` 等操作同时从 `entities` 和 `materialTypedRows` 解析源条目。
 */
export function useMaterialListSync({
  projectId,
  q,
  status,
  materialTypeFilter,
  entities,
  copySourceId,
}: {
  projectId: string;
  q: string;
  status?: string;
  materialTypeFilter: string | null;
  entities: readonly StoryEntityRow[];
  copySourceId: string | null;
}) {
  const statusScope = mapMaterialStatusScope(status);
  const materialLibrary = useMaterialLibrary(projectId, {
    q,
    typeKey: materialTypeFilter,
    status: statusScope,
  });

  const [typedPageStart, setTypedPageStart] = useState(0);

  useEffect(() => {
    setTypedPageStart(0);
  }, [projectId, materialTypeFilter, q, statusScope]);

  const materialTypedRows = useMemo(
    () => (materialTypeFilter ? materialProjectionRows(materialLibrary.items, projectId) : null),
    [materialTypeFilter, materialLibrary.items, projectId],
  );

  const loadMoreTyped = useCallback(async () => materialLibrary.loadMore(), [materialLibrary]);

  const copySource = useMemo(() => {
    if (!copySourceId) return null;
    return (
      entities.find((row) => row.id === copySourceId)
      ?? materialTypedRows?.find((row) => row.id === copySourceId)
      ?? null
    );
  }, [copySourceId, entities, materialTypedRows]);

  return {
    materialLibrary,
    materialTypedRows,
    typedPageStart,
    setTypedPageStart,
    loadMoreTyped,
    copySource,
  };
}
