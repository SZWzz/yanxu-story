import { create } from 'zustand';
import { notifyChapterWorkflow } from './chapterWorkflowChanges';

/**
 * 章节读取失效 epoch（B01，Plan F03 归并项）。
 *
 * 章节面板读的是服务端正文与 revision。保存成功、候选采用、章节目标更新之后，面板必须
 * 重读，否则「保存后正文状态陈旧」会一直存在。但它**不是**第二份 revision：这里只保存
 * 一次自增的失效信号，正文版本永远以服务端返回的 `current_revision_id` / `content_hash`
 * 为准。用 epoch 而不是比较 revision，是因为一次保存完全可能不改变正文 revision
 * （metadata/目标更新），按 revision 比较会漏掉真正变化。
 *
 * 正文保存发生在 documents owner 里，那里只知道文稿路径；章节身份由章节列表 owner 提供，
 * 因此这里额外维护一份 project+path → chapterId 的注册表：面板读到章节列表时登记，保存
 * 结算时按路径失效。没登记过就是 no-op —— 没有面板在读，也就没有要重读的东西。
 */

export interface ChapterIdentity {
  projectId: string;
  chapterId: string;
}

export interface ChapterPathEntry {
  chapterId: string;
  path: string;
}

function chapterKey(identity: ChapterIdentity): string {
  return `${identity.projectId}\u0000${identity.chapterId}`;
}

function pathKey(projectId: string, path: string): string {
  return `${projectId}\u0000${path}`;
}

interface ChapterReadVersionsState {
  epochs: Record<string, number>;
  paths: Record<string, string>;
  /** 标记某章的服务端读取已经过期；订阅方据此重读。 */
  invalidate: (identity: ChapterIdentity) => void;
  /** 章节列表 owner 读到路径后登记，供保存结算按路径失效。 */
  registerChapterPaths: (projectId: string, entries: ChapterPathEntry[]) => void;
  /** 正文保存结算时用；返回是否解析到了章节身份。 */
  invalidateByPath: (projectId: string, path: string) => boolean;
  epochFor: (identity: ChapterIdentity | null | undefined) => number;
  reset: () => void;
}

export const useChapterReadVersions = create<ChapterReadVersionsState>()((set, get) => ({
  epochs: {},
  paths: {},

  invalidate: (identity) => {
    set((state) => ({
      epochs: { ...state.epochs, [chapterKey(identity)]: (state.epochs[chapterKey(identity)] ?? 0) + 1 },
    }));
    notifyChapterWorkflow(identity.projectId, 'prose', identity.chapterId);
  },

  registerChapterPaths: (projectId, entries) => {
    if (!entries.length) return;
    const paths = { ...get().paths };
    const incoming = new Set(entries.filter(row => row.chapterId && row.path).map(row => row.chapterId));
    for (const [key, id] of Object.entries(paths)) {
      if (key.startsWith(projectId + '\u0000') && incoming.has(id)) delete paths[key];
    }
    for (const entry of entries) {
      if (entry.chapterId && entry.path) paths[pathKey(projectId, entry.path)] = entry.chapterId;
    }
    set({ paths });
  },

  invalidateByPath: (projectId, path) => {
    const chapterId = get().paths[pathKey(projectId, path)];
    if (!chapterId) return false;
    get().invalidate({ projectId, chapterId });
    return true;
  },

  epochFor: (identity) => (identity ? get().epochs[chapterKey(identity)] ?? 0 : 0),

  reset: () => set({ epochs: {}, paths: {} }),
}));

/** 一次成功的正文写入/采用后让对应章失效，只影响这一章。 */
export function invalidateChapterRead(projectId: string, chapterId: string): void {
  useChapterReadVersions.getState().invalidate({ projectId, chapterId });
}

/** 正文保存结算入口：按文稿路径解析章节。未登记时明确 no-op。 */
export function invalidateChapterReadByPath(projectId: string, path: string): boolean {
  return useChapterReadVersions.getState().invalidateByPath(projectId, path);
}
