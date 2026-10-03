import { create } from 'zustand';

import type { ReceiptPhase } from '../domain/storySyncReceipt';

/**
 * 作者可见的规则同步状态（Plan B Task 5 Step 6 / Task 7 Step 4）。
 *
 * 三条形状上的决定：
 *
 * 1. **按 project + document 键，一份文稿最多一条**。回执可能重复到达，但通知的规模必须
 *    由"打开过几份文稿"决定，而不是由"收到过几份回执"决定 —— 否则一个长会话就能把内存
 *    和界面一起淹掉。
 * 2. **不合并进资料加载状态**（`state/story.ts`）：同步待处理不是"资料还没加载完"，两者
 *    的生命周期、清理时机和失败语义都不一样。
 * 3. **只读**：这里只记录服务端说过什么，不做任何修复动作。作者能做的只有"打开文稿"和
 *    "重新查询"，没有点选配对，也没有自动修复。
 */
export interface StorySyncNoticeEntry {
  projectId: string;
  documentId: string;
  path: string;
  /** The author operation whose receipt this is; the requery key. */
  operationId: string;
  promotionId: string | null;
  phase: ReceiptPhase;
  status: string;
  needsDecision: string[];
  warnings: string[];
  blockedDependency: string | null;
  promotionStatus: string | null;
  /** The body write itself landed; only the sync half is unresolved. */
  savedOk: boolean;
  updatedAt: string;
}

interface StorySyncNoticeState {
  notices: StorySyncNoticeEntry[];
  noteStorySync: (entry: Omit<StorySyncNoticeEntry, 'updatedAt'>) => void;
  dismissStorySync: (projectId: string, documentId: string) => void;
  /** Drop every notice that does not belong to `projectId` (project switch). */
  retainProject: (projectId: string) => void;
  reset: () => void;
}

export const useStorySyncNoticeStore = create<StorySyncNoticeState>()((set, get) => ({
  notices: [],

  noteStorySync: (entry) => {
    const others = get().notices.filter(
      (notice) => !(notice.projectId === entry.projectId && notice.documentId === entry.documentId),
    );
    set({ notices: [...others, { ...entry, updatedAt: new Date().toISOString() }] });
  },

  dismissStorySync: (projectId, documentId) =>
    set({
      notices: get().notices.filter(
        (notice) => !(notice.projectId === projectId && notice.documentId === documentId),
      ),
    }),

  retainProject: (projectId) =>
    set({ notices: get().notices.filter((notice) => notice.projectId === projectId) }),

  reset: () => set({ notices: [] }),
}));

/** The one notice for a project + document, if any. */
export function storySyncNoticeFor(
  projectId: string,
  documentId: string | null,
): StorySyncNoticeEntry | null {
  if (!documentId) return null;
  return (
    useStorySyncNoticeStore
      .getState()
      .notices.find((notice) => notice.projectId === projectId && notice.documentId === documentId)
    ?? null
  );
}
