import { create } from 'zustand';

/**
 * 作者正在编辑的修稿候选工作副本（B01，Plan F01 归并项）。
 *
 * 为什么必须离开组件局部 state：`DraftCandidateReview` 原来把 `pendingContent`、
 * 段落选择、undo 栈和预览 hash 全放在自己的 `useState` 里。切任务、刷新、收起再打开
 * 都会卸载组件，作者手工合并的正文就随之消失（审查记录的「人工合并刷新丢稿」）。
 * 工作副本不是一次 fetch 的结果，也不属于某个组件的生命周期，因此由本 owner 按
 * (project, chapter, candidate) 身份持有。
 *
 * 两条不能让步的规则：
 * 1. **服务端读取只更新服务端信息**。刷新时若本地干净才用服务端基线替换；本地脏则
 *    保留作者文字，远端换了 hash 就进入「比较」而不是偷偷换掉 base hash。
 * 2. **回执只结算它发出的那一个 generation**。保存期间继续输入不会因为迟到 ack 被
 *    清掉，也不会被误判成干净。
 */

export interface CandidateReviewIdentity {
  projectId: string;
  chapterId: string;
  candidateId: string;
}

/** 服务端读取后该怎么办；纯函数，便于单独钉住语义。 */
export type CandidateRefreshDecision = 'replace-clean' | 'retain-local' | 'compare-remote';

export interface CandidateRefreshLocal {
  dirty: boolean;
  baseCandidateHash: string;
}

/**
 * `replace-clean`：本地没有未保存修改，直接采用服务端基线。
 * `retain-local`：本地脏，但服务端还是作者编辑时依据的同一个候选 hash —— 保留本地。
 * `compare-remote`：本地脏且服务端候选已经变了 —— 保留本地并要求作者比较，绝不静默 rebase。
 */
export function candidateRefreshDecision(
  local: CandidateRefreshLocal,
  remote: { content_hash: string },
): CandidateRefreshDecision {
  if (!local.dirty) return 'replace-clean';
  return local.baseCandidateHash === remote.content_hash ? 'retain-local' : 'compare-remote';
}

/** 一步编辑前的快照，用于 undo；刻意不含 generation，但含当时的预览绑定。 */
export interface CandidateEditSnapshot {
  content: string;
  acceptedIds: string[];
  manualEdit: boolean;
  previewHash: string | null;
}

export interface CandidateReviewBase {
  baseCandidateHash: string;
  baseContent: string;
  baseAcceptedIds: string[];
  baseManualEdit: boolean;
  content: string;
  acceptedIds: string[];
  manualEdit: boolean;
  previewHash: string | null;
}

export interface CandidateReviewDraft extends CandidateReviewBase {
  identity: CandidateReviewIdentity;
  undo: CandidateEditSnapshot[];
  /** 缓冲区 generation：回执只能结算它真正看到的那一代。 */
  generation: number;
  /** 服务端候选在本地脏的情况下换了 hash 时记下新 hash，供界面提示比较。 */
  remoteChangedHash: string | null;
}

export interface CandidateReviewEdit {
  content?: string;
  acceptedIds?: string[];
  manualEdit?: boolean;
  previewHash?: string | null;
  /** 记一步 undo；纯预览更新（如保存回执）不记。 */
  pushUndo?: boolean;
}

export interface CandidateSettlement {
  previewHash?: string | null;
  baseCandidateHash?: string;
  baseContent?: string;
  baseAcceptedIds?: string[];
  baseManualEdit?: boolean;
}

export function candidateIdentityKey(identity: CandidateReviewIdentity): string {
  return `${identity.projectId}\u0000${identity.chapterId}\u0000${identity.candidateId}`;
}

export function candidateDraftDirty(draft: CandidateReviewDraft): boolean {
  return draft.content !== draft.baseContent;
}

export function candidateUndoSnapshot(draft: CandidateReviewDraft): CandidateEditSnapshot {
  return {
    content: draft.content,
    acceptedIds: [...draft.acceptedIds],
    manualEdit: draft.manualEdit,
    previewHash: draft.previewHash,
  };
}

interface CandidateReviewDraftsState {
  drafts: Record<string, CandidateReviewDraft>;
  /** 读一份工作副本；没有就是 null（调用方据此决定首次 seed）。 */
  read: (identity: CandidateReviewIdentity) => CandidateReviewDraft | null;
  /**
   * 服务端读取到达时调用。没有本地副本就按 server 基线 seed；有则按
   * `candidateRefreshDecision` 决定替换、保留还是比较，并返回该决定。
   */
  receive: (
    identity: CandidateReviewIdentity,
    base: CandidateReviewBase,
    remote: { content_hash: string },
  ) => CandidateRefreshDecision;
  edit: (identity: CandidateReviewIdentity, patch: CandidateReviewEdit) => void;
  undo: (identity: CandidateReviewIdentity) => void;
  /** 回执结算：generation 不匹配就整份忽略并返回 false。 */
  settle: (identity: CandidateReviewIdentity, sentGeneration: number, patch: CandidateSettlement) => boolean;
  /** 把一份本地未保存工作副本放回 owner（recovery/比较用）；不推 undo。 */
  restore: (identity: CandidateReviewIdentity, content: string) => void;
  discard: (identity: CandidateReviewIdentity) => void;
  reset: () => void;
}

function seededDraft(identity: CandidateReviewIdentity, base: CandidateReviewBase): CandidateReviewDraft {
  return { identity, ...base, acceptedIds: [...base.acceptedIds], undo: [], generation: 0, remoteChangedHash: null };
}

export const useCandidateReviewDrafts = create<CandidateReviewDraftsState>()((set, get) => ({
  drafts: {},

  read: (identity) => get().drafts[candidateIdentityKey(identity)] ?? null,

  receive: (identity, base, remote) => {
    const key = candidateIdentityKey(identity);
    const existing = get().drafts[key];
    if (!existing) {
      set({ drafts: { ...get().drafts, [key]: seededDraft(identity, base) } });
      return 'replace-clean';
    }
    const decision = candidateRefreshDecision(
      { dirty: candidateDraftDirty(existing), baseCandidateHash: existing.baseCandidateHash },
      remote,
    );
    if (decision === 'replace-clean') {
      set({ drafts: { ...get().drafts, [key]: seededDraft(identity, base) } });
      return decision;
    }
    // 保留作者文字与 undo；不静默把 base hash 换成服务端新 hash。
    set({
      drafts: {
        ...get().drafts,
        [key]: {
          ...existing,
          remoteChangedHash: decision === 'compare-remote' ? remote.content_hash : null,
        },
      },
    });
    return decision;
  },

  edit: (identity, patch) => {
    const key = candidateIdentityKey(identity);
    const existing = get().drafts[key];
    if (!existing) return;
    const next: CandidateReviewDraft = {
      ...existing,
      ...(patch.content !== undefined ? { content: patch.content } : {}),
      ...(patch.acceptedIds !== undefined ? { acceptedIds: [...patch.acceptedIds] } : {}),
      ...(patch.manualEdit !== undefined ? { manualEdit: patch.manualEdit } : {}),
      ...(patch.previewHash !== undefined ? { previewHash: patch.previewHash } : {}),
      generation: existing.generation + 1,
    };
    if (patch.pushUndo) next.undo = [...existing.undo.slice(-49), candidateUndoSnapshot(existing)];
    set({ drafts: { ...get().drafts, [key]: next } });
  },

  undo: (identity) => {
    const key = candidateIdentityKey(identity);
    const existing = get().drafts[key];
    const previous = existing?.undo[existing.undo.length - 1];
    if (!existing || !previous) return;
    set({
      drafts: {
        ...get().drafts,
        [key]: {
          ...existing,
          content: previous.content,
          acceptedIds: [...previous.acceptedIds],
          manualEdit: previous.manualEdit,
          previewHash: previous.previewHash,
          undo: existing.undo.slice(0, -1),
          generation: existing.generation + 1,
        },
      },
    });
  },

  settle: (identity, sentGeneration, patch) => {
    const key = candidateIdentityKey(identity);
    const existing = get().drafts[key];
    if (!existing || existing.generation !== sentGeneration) return false;
    set({
      drafts: {
        ...get().drafts,
        [key]: {
          ...existing,
          ...(patch.previewHash !== undefined ? { previewHash: patch.previewHash } : {}),
          ...(patch.baseCandidateHash !== undefined ? { baseCandidateHash: patch.baseCandidateHash } : {}),
          ...(patch.baseContent !== undefined ? { baseContent: patch.baseContent } : {}),
          ...(patch.baseAcceptedIds !== undefined ? { baseAcceptedIds: [...patch.baseAcceptedIds] } : {}),
          ...(patch.baseManualEdit !== undefined ? { baseManualEdit: patch.baseManualEdit } : {}),
          remoteChangedHash: null,
        },
      },
    });
    return true;
  },

  discard: (identity) => {
    const key = candidateIdentityKey(identity);
    const next = { ...get().drafts };
    delete next[key];
    set({ drafts: next });
  },

  restore: (identity, content) => {
    const key = candidateIdentityKey(identity);
    const existing = get().drafts[key];
    if (!existing) return;
    set({
      drafts: {
        ...get().drafts,
        [key]: {
          ...existing,
          content,
          manualEdit: true,
          previewHash: null,
          generation: existing.generation + 1,
        },
      },
    });
  },

  reset: () => set({ drafts: {} }),
}));
