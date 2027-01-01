import { authorErrorDetail } from '../lib/authorLabels';
import { create } from 'zustand';

import {
  createCommit,
  fetchCommitDiff,
  fetchCommits,
  restoreCommit,
  type CommitDiff,
  type CommitRow,
} from '../services/history';

/**
 * The story-history face (T18「历史的工作面」).
 *
 * Two properties this store owns:
 * 1. **The rows are the server's.** A commit list or diff is never assembled locally —
 *    the counts the author confirms a restore on come from `diff_commit`, the same code
 *    that will perform it.
 * 2. **A restore is a write to the canon.** Nothing happens until the author confirms,
 *    the panel says what a restore does *not* undo (Markdown files), and a refusal keeps
 *    the server's reason instead of quietly leaving the list as it was.
 */

export type HistoryOutcome = 'ok' | 'refused' | 'not-found' | 'unauthorized' | 'failed' | 'unknown';

interface HistoryState {
  projectId: string | null;
  generation: number;
  commits: CommitRow[];
  loading: boolean;
  detail: string;
  /** The diff currently open, plus the commit it belongs to. */
  openDiffFor: string | null;
  diff: CommitDiff | null;
  diffLoading: boolean;
  diffDetail: string;
  restoring: string | null;
  notice: string | null;
  load: (projectId: string) => Promise<void>;
  openDiff: (projectId: string, commitId: string) => Promise<void>;
  closeDiff: () => void;
  create: (message: string) => Promise<HistoryOutcome>;
  restore: (commitId: string) => Promise<HistoryOutcome>;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

const empty = {
  projectId: null as string | null,
  generation: 0,
  commits: [] as CommitRow[],
  loading: false,
  detail: '',
  openDiffFor: null as string | null,
  diff: null as CommitDiff | null,
  diffLoading: false,
  diffDetail: '',
  restoring: null as string | null,
  notice: null as string | null,
};

export const useHistoryStore = create<HistoryState>()((set, get) => {
  const mine = (projectId: string, generation: number) =>
    get().projectId === projectId && get().generation === generation;

  return {
    ...empty,

    load: async (projectId) => {
      const generation = get().generation + 1;
      set({ projectId, generation, loading: true, detail: '' });
      const result = await fetchCommits(projectId);
      if (!mine(projectId, generation)) return;
      if (result.kind === 'ok') {
        set({ commits: result.commits, loading: false });
        return;
      }
      // A list we could not read is not an empty history: the panel must keep saying so.
      set({
        commits: [],
        loading: false,
        detail:
          result.kind === 'unauthorized'
            ? '需要登录后才能读取故事历史。'
            : `读不到故事历史：${authorErrorDetail(result.detail)}`,
      });
    },

    openDiff: async (projectId, commitId) => {
      const generation = get().generation;
      set({ openDiffFor: commitId, diff: null, diffLoading: true, diffDetail: '' });
      const result = await fetchCommitDiff(projectId, commitId);
      if (!mine(projectId, generation) || get().openDiffFor !== commitId) return;
      if (result.kind === 'ok') {
        set({ diff: result.diff, diffLoading: false });
        return;
      }
      set({
        diff: null,
        diffLoading: false,
        diffDetail:
          result.kind === 'refused' || result.kind === 'not-found'
            ? `${result.kind === 'not-found' ? '找不到这一条提交。' : '无法查看版本差异：'}${result.message}`
            : '读不到差异，先不要恢复。',
      });
    },

    closeDiff: () => set({ openDiffFor: null, diff: null, diffDetail: '', diffLoading: false }),

    create: async (message) => {
      const projectId = get().projectId;
      if (!projectId) return 'failed';
      const generation = get().generation;
      const result = await createCommit(projectId, message);
      if (!mine(projectId, generation)) return 'failed';
      if (result.kind !== 'ok') {
        set({
          notice:
            result.kind === 'refused'
              ? `这一条版本没有被记下：${result.message}`
              : result.kind === 'unauthorized'
                ? '登录状态已失效，这一条版本没有送达。'
                : '版本保存结果未确认，请先核对版本记录。',
        });
        return result.kind;
      }
      // Newest first, the way the listing itself would answer it: and the row is the server's.
      set((state) => ({
        commits: [result.row, ...state.commits.filter((item) => item.id !== result.row.id)],
        notice: `已记下「${result.row.message}」。`,
      }));
      return 'ok';
    },

    restore: async (commitId) => {
      const projectId = get().projectId;
      if (!projectId) return 'failed';
      const generation = get().generation;
      const label = get().commits.find((item) => item.id === commitId)?.message ?? commitId;
      set({ restoring: commitId, notice: null });
      const result = await restoreCommit(projectId, commitId);
      const outcome = result.kind;
      if (!mine(projectId, generation)) return outcome;
      set({ restoring: null });
      if (outcome !== 'ok') {
        set({
          notice:
            result.kind === 'refused' || result.kind === 'not-found'
              ? `没有被执行：${result.message}`
              : '恢复没有回话，先重新读取列表再决定。',
        });
        return outcome;
      }
      // The server published two rows (a checkpoint and the restore commit): re-read
      // rather than splice a guess into the list.
      await get().load(projectId);
      set({
        notice: `已回到「${label}」那一版的故事结构。正文文件没有被改动，Markdown 仍是现在的内容。`,
      });
      return 'ok';
    },

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      set({ ...empty, projectId: null, generation: get().generation + 1 });
    },

    reset: () => set({ ...empty, generation: get().generation + 1 }),
  };
});
