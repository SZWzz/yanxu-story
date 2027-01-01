import { create } from 'zustand';

import { fetchBlueprintChapters, fetchBlueprintCurrent } from './services';
import type { EditorDraftSeed } from './editorDrafts';
import type { BlueprintChapterSummary, BlueprintContent, BlueprintCurrent } from './types';

/**
 * 蓝图工作区的状态（B06）。
 *
 * 规则都是为了「切项目/切章时旧响应不许落地」：
 *
 * 1. **每条读取流各领一个 epoch**（当前蓝图 / 章节目录），外加一个项目 epoch。合并成一个
 *    计数器会出真事故：目录和当前蓝图是并发发的，后发的那条会把先发的那条判成迟到 —— 实测
 *    就是界面永远停在「正在读取蓝图…」。
 * 2. **取消也分开**：一条读取不该取消另一条（不是同一个请求，取消它只会把状态卡在 loading）。
 * 3. **项目切换先清空**。另一个项目的目录、当前蓝图和游标都不能留在界面上。
 * 4. **状态分开**：loading / ready / empty / not-found / unauthorized / failed 各是一条作者
 *    能读的话；把失败画成空目录是最容易骗过自己的一种。
 */

export type BlueprintStatus =
  | 'idle'
  | 'loading'
  | 'ready'
  | 'empty'
  | 'not-found'
  | 'unauthorized'
  | 'failed';

type ReviewedBasis = Pick<EditorDraftSeed, 'baseContentHash' | 'baseAdoptedRevisionId' | 'baseBookRevisionId' | 'reviewRequired'> & { source?: 'history' };

type ChapterStage = import('../chapters/ChapterActions').ChapterStage;

interface BlueprintWorkspaceState {
  /** Keep just the highlighted text across a mobile dock remount. Consent to attach it stays local to the panel. */
  bookQuote: { draftKey: string; label: string; text: string } | null;
  reviewRequest: { projectId: string; scopeKey: string; draftId?: string; token: number } | null;
  requestReview: (projectId: string, scopeKey: string, draftId?: string) => void;
  navigationRequest: {
    projectId: string;
    scopeKey: string;
    tab: 'plan' | 'workflow';
    stage?: ChapterStage;
    token: number;
  } | null;
  requestNavigation: (projectId: string, scopeKey: string, tab?: 'plan' | 'workflow', stage?: ChapterStage) => void;
  clearNavigationRequest: () => void;
  /**
   * 「以此提案编辑」：版本管理页把提案内容交给蓝图工作区，等工作区读完 current 再
   * 种进编辑器。直接在版本页 seed 会被编辑器挂载时的基线 seed 覆盖掉。
   */
  copyRequest: {
    projectId: string;
    scopeKey: string;
    content: BlueprintContent;
    basis?: ReviewedBasis;
    token: number;
  } | null;
  requestCopyToEdit: (projectId: string, scopeKey: string, content: BlueprintContent, basis?: ReviewedBasis) => void;
  clearCopyRequest: () => void;
  projectId: string | null;
  scopeKey: string;
  /** 项目 epoch：切项目/遗忘/重置时 +1，两条读取流都据此作废。 */
  generation: number;
  currentEpoch: number;
  chaptersEpoch: number;
  current: BlueprintCurrent | null;
  currentStatus: BlueprintStatus;
  currentDetail: string;
  chapters: BlueprintChapterSummary[];
  chaptersStatus: BlueprintStatus;
  chaptersDetail: string;
  nextCursor: string | null;
  loadCurrent: (projectId: string, scopeKey: string) => Promise<void>;
  /** 返回**这次读到的目录行**：调用方不必等 store 落地再猜（并发读取会跳过迟到的 set）。 */
  loadChapters: (projectId: string, cursor?: string | null) => Promise<BlueprintChapterSummary[]>;
  selectScope: (projectId: string, scopeKey: string) => Promise<void>;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

let currentInFlight: AbortController | null = null;
let chaptersInFlight: AbortController | null = null;

let reviewToken = 0;
let copyToken = 0;
let navigationToken = 0;
const EMPTY = {
  bookQuote: null,
  reviewRequest: null as BlueprintWorkspaceState['reviewRequest'],
  navigationRequest: null as BlueprintWorkspaceState['navigationRequest'],
  copyRequest: null as BlueprintWorkspaceState['copyRequest'],
  projectId: null as string | null,
  scopeKey: 'book',
  generation: 0,
  currentEpoch: 0,
  chaptersEpoch: 0,
  current: null as BlueprintCurrent | null,
  currentStatus: 'idle' as BlueprintStatus,
  currentDetail: '',
  chapters: [] as BlueprintChapterSummary[],
  chaptersStatus: 'idle' as BlueprintStatus,
  chaptersDetail: '',
  nextCursor: null as string | null,
};

function statusFor(value: BlueprintCurrent): BlueprintStatus {
  return value.alignment === 'empty' ? 'empty' : 'ready';
}

export const useBlueprintStore = create<BlueprintWorkspaceState>()((set, get) => ({
  ...EMPTY,

  loadCurrent: async (projectId, scopeKey) => {
    const epoch = get().currentEpoch + 1;
    const switched = get().projectId !== projectId;
    const sameScope = !switched && get().scopeKey === scopeKey;
    currentInFlight?.abort();
    const controller = new AbortController();
    currentInFlight = controller;
    set({
      generation: switched ? get().generation + 1 : get().generation,
      projectId,
      scopeKey,
      ...(!sameScope ? { reviewRequest: null, bookQuote: null } : {}),
      currentEpoch: epoch,
      current: sameScope ? get().current : null,
      currentStatus: 'loading',
      currentDetail: '',
      ...(switched
        ? {
          chapters: [],
          chaptersStatus: 'idle' as BlueprintStatus,
          chaptersDetail: '',
          nextCursor: null,
          chaptersEpoch: get().chaptersEpoch + 1,
        }
        : {}),
    });
    let result;
    try {
      result = await fetchBlueprintCurrent(projectId, scopeKey, controller.signal);
    } catch {
      return; // 被更新的同一条读取取消
    }
    if (get().currentEpoch !== epoch || get().projectId !== projectId) return;
    if (result.kind === 'ok') {
      set({ current: result.value, currentStatus: statusFor(result.value), currentDetail: '' });
      return;
    }
    if (result.kind === 'not-found') {
      set({ current: null, currentStatus: 'not-found', currentDetail: '这个蓝图目标不存在或不可见。' });
      return;
    }
    if (result.kind === 'unauthorized') {
      set({ current: null, currentStatus: 'unauthorized', currentDetail: '需要登录才能读取蓝图。' });
      return;
    }
    set({
      current: null,
      currentStatus: 'failed',
      currentDetail: result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? result.detail
          : '未知读取结果。',
    });
  },

  loadChapters: async (projectId, cursor = null) => {
    const epoch = get().chaptersEpoch + 1;
    const switched = get().projectId !== projectId && cursor === null;
    set({
      generation: switched ? get().generation + 1 : get().generation,
      projectId,
      chaptersEpoch: epoch,
      chaptersStatus: cursor ? get().chaptersStatus : 'loading',
      ...(cursor ? {} : { chapters: [], nextCursor: null }),
    });
    if (!cursor) chaptersInFlight?.abort();
    const controller = new AbortController();
    chaptersInFlight = controller;
    let result;
    try {
      result = await fetchBlueprintChapters(projectId, { cursor }, controller.signal);
    } catch {
      return [];
    }
    if (get().chaptersEpoch !== epoch || get().projectId !== projectId) return [];
    if (result.kind === 'stale') {
      // 目录在游标之后变了：明确说清并从头加载，不拼接两页。
      set({ chaptersStatus: 'loading', chaptersDetail: '章节目录已变化，正在重新读取…', nextCursor: null });
      return get().loadChapters(projectId, null);
    }
    if (result.kind === 'ok') {
      const items = cursor ? [...get().chapters, ...result.value.items] : result.value.items;
      set({
        chapters: items,
        chaptersStatus: items.length ? 'ready' : 'empty',
        chaptersDetail: '',
        nextCursor: result.value.next_cursor,
      });
      return items;
    }
    if (result.kind === 'unauthorized') {
      set({ chaptersStatus: 'unauthorized', chaptersDetail: '需要登录才能读取章节列表。' });
      return [];
    }
    if (result.kind === 'not-found') {
      set({ chaptersStatus: 'not-found', chaptersDetail: '章节目录目标不存在或不可见。' });
      return [];
    }
    set({
      chaptersStatus: 'failed',
      chaptersDetail: result.kind === 'refused'
        ? result.message
        : result.kind === 'failed'
          ? result.detail
          : '未知读取结果。',
      nextCursor: null,
    });
    return [];
  },

  requestReview: (projectId, scopeKey, draftId) => {
    set({ reviewRequest: { projectId, scopeKey, draftId, token: ++reviewToken } });
  },

  requestNavigation: (projectId, scopeKey, tab = 'plan', stage) => {
    set({ navigationRequest: { projectId, scopeKey, tab, stage, token: ++navigationToken } });
  },

  clearNavigationRequest: () => set({ navigationRequest: null }),

  requestCopyToEdit: (projectId, scopeKey, content, basis) => {
    set({ copyRequest: { projectId, scopeKey, content, basis, token: ++copyToken } });
  },

  clearCopyRequest: () => set({ copyRequest: null }),

  selectScope: async (projectId, scopeKey) => {
    // 只换当前作用域；目录由工作区在项目切换时读，不在每次选章时重置。
    await get().loadCurrent(projectId, scopeKey);
  },

  forgetProject: (projectId) => {
    if (get().projectId !== projectId) return;
    currentInFlight?.abort();
    chaptersInFlight?.abort();
    set({ ...EMPTY, generation: get().generation + 1, currentEpoch: get().currentEpoch + 1, chaptersEpoch: get().chaptersEpoch + 1 });
  },

  reset: () => {
    currentInFlight?.abort();
    chaptersInFlight?.abort();
    currentInFlight = null;
    chaptersInFlight = null;
    set({ ...EMPTY, generation: get().generation + 1, currentEpoch: get().currentEpoch + 1, chaptersEpoch: get().chaptersEpoch + 1 });
  },
}));

/** 当前项目的蓝图是否已经读过一次（用于「刷新位置」判断，不用猜）。 */
export function hasLoadedBlueprint(projectId: string): boolean {
  const state = useBlueprintStore.getState();
  return state.projectId === projectId && state.currentStatus === 'ready';
}
