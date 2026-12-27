import { useEffect, useState } from 'react';

import { fetchChapters } from '../services/story';
import { useChapterReadVersions } from '../state/chapterReadVersions';
import { useTreeStore } from '../state/tree';

export interface ChapterByPathEntry {
  id: string;
  title: string;
  status: string;
  savedRevisionId: string | null;
  contract: Record<string, unknown>;
  path: string;
  orderIndex?: number;
}

/**
 * 订阅服务端章节表及 `chapterReadVersions` 失效信号（W1-T5）。
 *
 * 自动保存落盘后会调用 `invalidateChapterReadByPath(projectId, path)`；
 * 这里同时完成两件事：
 * 1. 拉到章节表时登记 `projectId + path → chapterId` 映射；
 * 2. 监听该项目的失效计数与外部 `epoch`（文稿树/章节状态变更），自动刷新
 *    `savedRevisionId`，避免保存摘要或审阅时拿着过期版本吃到 409。
 */
export function useChapterByPath({
  projectId,
  enabled,
  epoch = 0,
}: {
  projectId: string;
  enabled: boolean;
  epoch?: number;
}) {
  const [chapterByPath, setChapterByPath] = useState<Record<string, ChapterByPathEntry>>({});
  const readVersionEpoch = useChapterReadVersions((state) => {
    const prefix = `${projectId}\u0000`;
    let total = 0;
    for (const [key, value] of Object.entries(state.epochs)) {
      if (key.startsWith(prefix)) total += value;
    }
    return total;
  });

  const treeMutationEpoch = useTreeStore((state) =>
    state.projectId === projectId ? state.mutationEpoch : 0,
  );

  useEffect(() => {
    if (!enabled) return;
    let mounted = true;
    void fetchChapters(projectId)
      .then((result) => {
        if (!mounted || result.kind !== 'ok') return;
        useChapterReadVersions.getState().registerChapterPaths(
          projectId,
          result.chapters.map((row) => ({ chapterId: row.id, path: row.note_path })),
        );
        setChapterByPath(
          Object.fromEntries(
            result.chapters.map((row, index) => {
              const rawOrder = (row as { order_index?: unknown }).order_index;
              const orderIndex = typeof rawOrder === 'number' && Number.isFinite(rawOrder) ? rawOrder : index;
              return [
                row.note_path,
                {
                  id: row.id,
                  title: row.title || row.note_path,
                  status: row.status ?? 'planned',
                  savedRevisionId: row.current_revision_id ?? null,
                  contract: row.contract ?? {},
                  path: row.note_path,
                  orderIndex,
                },
              ];
            }),
          ),
        );
      })
      .catch(() => {});
    return () => {
      mounted = false;
    };
  }, [enabled, projectId, epoch, readVersionEpoch, treeMutationEpoch]);

  return { chapterByPath, setChapterByPath };
}
