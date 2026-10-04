import { create } from 'zustand';

/**
 * 作者对一份审稿报告的选择与改写意见（B01，Plan F01 归并项）。
 *
 * 原来 `items`（逐项纳入 + 意见）和 `instructions`（补充要求）只活在
 * `ChapterReviewReport` 的组件 state 里：刷新报告、切换章节或收起面板就丢。选择与意见是
 * **作者写作输入**，不是服务端读取结果，因此按 (project, chapter, run) 身份由本 owner
 * 持有。服务端读取只更新报告本体，不碰作者已经写下的意见；清空选择只把 `included`
 * 归零，意见和补充要求保留。
 */

export interface ReviewDraftItem {
  included: boolean;
  note: string;
}

export interface ReviewDraft {
  runId: string;
  items: Record<string, ReviewDraftItem>;
  instructions: string;
}

/** 一份报告的作者草稿键；run 缺失时调用方不应写入。 */
export function reviewDraftKey(projectId: string, chapterId: string, runId: string): string {
  return `${projectId}\u0000${chapterId}\u0000${runId}`;
}

export function emptyReviewDraft(runId: string): ReviewDraft {
  return { runId, items: {}, instructions: '' };
}

interface ReviewDraftsState {
  drafts: Record<string, ReviewDraft>;
  read: (projectId: string, chapterId: string, runId: string) => ReviewDraft | null;
  updateItem: (
    projectId: string,
    chapterId: string,
    runId: string,
    key: string,
    change: Partial<ReviewDraftItem>,
  ) => void;
  setInstructions: (projectId: string, chapterId: string, runId: string, instructions: string) => void;
  /** 只清 `included`；意见与补充要求按设计保留。 */
  clearSelection: (projectId: string, chapterId: string, runId: string) => void;
  discard: (projectId: string, chapterId: string, runId: string) => void;
  reset: () => void;
}

export const useReviewDrafts = create<ReviewDraftsState>()((set, get) => {
  function write(
    projectId: string,
    chapterId: string,
    runId: string,
    change: (draft: ReviewDraft) => ReviewDraft,
  ) {
    if (!runId) return;
    const key = reviewDraftKey(projectId, chapterId, runId);
    const current = get().drafts[key] ?? emptyReviewDraft(runId);
    set({ drafts: { ...get().drafts, [key]: change(current) } });
  }

  return {
    drafts: {},

    read: (projectId, chapterId, runId) =>
      runId ? get().drafts[reviewDraftKey(projectId, chapterId, runId)] ?? null : null,

    updateItem: (projectId, chapterId, runId, key, change) =>
      write(projectId, chapterId, runId, (draft) => {
        const item = draft.items[key] ?? { included: false, note: '' };
        return { ...draft, items: { ...draft.items, [key]: { ...item, ...change } } };
      }),

    setInstructions: (projectId, chapterId, runId, instructions) =>
      write(projectId, chapterId, runId, (draft) => ({ ...draft, instructions })),

    clearSelection: (projectId, chapterId, runId) =>
      write(projectId, chapterId, runId, (draft) => ({
        ...draft,
        items: Object.fromEntries(
          Object.entries(draft.items).map(([key, item]) => [key, { ...item, included: false }]),
        ),
      })),

    discard: (projectId, chapterId, runId) => {
      const key = reviewDraftKey(projectId, chapterId, runId);
      const next = { ...get().drafts };
      delete next[key];
      set({ drafts: next });
    },

    reset: () => set({ drafts: {} }),
  };
});
