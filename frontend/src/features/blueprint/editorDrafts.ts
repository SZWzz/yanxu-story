import { create } from 'zustand';

import { recoveryStore } from '../../services/recovery';
import type { BlueprintContent } from './types';

/**
 * 蓝图工作副本缓冲（B07）。
 *
 * 这是「作者正在写的那一份」，不是服务端现状：它记着工作副本从哪个服务端版本 fork 出来
 * （`baseContentHash` / `baseAdoptedRevisionId`）、发送时的 generation，以及一次写入
 * 结果未知时的冻结标记。
 *
 * 三条不能让步的规则：
 *
 * 1. **读取/回执只更新服务端信息**。保存回执只结算它实际发出的那一个 generation；作者在
 *    保存期间继续写字，迟到 ack 既不能把这些字覆盖掉，也不能把 `dirty` 说成 false。
 * 2. **结果未知就冻结**。`unknown` 期间只允许核对（`operation`），不允许再发一次保存 ——
 *    重复保存是对「上一次到底写没写」的猜测。
 * 3. **键是身份**：project + scope + draftId。切项目/切章后旧 buffer 不许串到新的身份上。
 */

export interface EditorDraftIdentity {
  projectId: string;
  scopeKey: string;
  /** null = 还没有服务端草稿（第一次保存才会创建）。 */
  draftId: string | null;
}

export interface EditorDraftBuffer {
  identity: EditorDraftIdentity;
  content: BlueprintContent;
  /** 该工作副本 fork 出来的那个服务端内容（dirty 的基准）。 */
  baseContent: BlueprintContent;
  baseContentHash: string;
  baseAdoptedRevisionId: string | null;
  serverDraftId: string | null;
  serverRevision: number | null;
  serverContentHash: string | null;
  generation: number;
  dirty: boolean;
  inFlight: boolean;
  /** 最近一次发送的 operation id：结果未知时用它只读核对。 */
  pendingOperationId: string | null;
  /** 回执结果未知：只允许核对，不允许重发。 */
  unknown: boolean;
}

export interface EditorDraftSeed {
  content: BlueprintContent;
  /** 与工作副本比较的基线；本地恢复时与 content 不同。 */
  baseContent?: BlueprintContent;
  baseContentHash: string;
  baseAdoptedRevisionId: string | null;
  serverDraftId?: string | null;
  serverRevision?: number | null;
  serverContentHash?: string | null;
}

export function editorDraftKey(identity: EditorDraftIdentity): string {
  return `${identity.projectId}\u0000${identity.scopeKey}\u0000${identity.draftId ?? 'new'}`;
}

/** 工作区与编辑器必须用同一个身份，否则「作者正在写的那一份」会有两个。 */
export function blueprintEditorIdentity(projectId: string, scopeKey: string): EditorDraftIdentity {
  return { projectId, scopeKey, draftId: null };
}

/**
 * 在同一个 recovery store 里的显式对象键（`kind='blueprint'`）。
 * 它不是文件路径，也不会被 autosave 当成正文写回 vault。
 */
export function editorRecoveryDocumentId(identity: EditorDraftIdentity): string {
  return `blueprint:${identity.scopeKey}:${identity.draftId ?? 'new'}`;
}

/** 把一份脏工作副本镜像到本地恢复存储（防抖由调用方负责）。 */
export async function persistEditorDraft(
  identity: EditorDraftIdentity,
  buffer: EditorDraftBuffer,
): Promise<void> {
  if (!editorDraftDirty(buffer)) {
    await removeEditorDraft(identity);
    return;
  }
  await recoveryStore.save({
    kind: 'blueprint',
    projectId: identity.projectId,
    documentId: editorRecoveryDocumentId(identity),
    path: '',
    draft: JSON.stringify(buffer.content),
    baseFingerprint: buffer.baseContentHash,
    savedAt: new Date().toISOString(),
  });
}

export async function removeEditorDraft(identity: EditorDraftIdentity): Promise<void> {
  await recoveryStore.remove(identity.projectId, editorRecoveryDocumentId(identity));
}

/** 读取本地未保存的蓝图工作副本；读不出来（损坏/不是 blueprint）就是没有。 */
export async function loadEditorDraft(
  identity: EditorDraftIdentity,
): Promise<{ content: BlueprintContent; baseFingerprint: string | null } | null> {
  const row = await recoveryStore.load(identity.projectId, editorRecoveryDocumentId(identity));
  if (!row || row.kind !== 'blueprint') return null;
  try {
    return { content: JSON.parse(row.draft) as BlueprintContent, baseFingerprint: row.baseFingerprint };
  } catch {
    return null;
  }
}

function contentChanged(a: BlueprintContent, b: BlueprintContent): boolean {
  return JSON.stringify(a) !== JSON.stringify(b);
}

export function editorDraftDirty(buffer: EditorDraftBuffer): boolean {
  return contentChanged(buffer.content, buffer.baseContent);
}

export interface EditorDraftAck {
  draftId: string;
  revision: number;
  contentHash: string;
  baseContentHash?: string;
  adoptedRevisionId?: string | null;
}

interface EditorDraftsState {
  buffers: Record<string, EditorDraftBuffer>;
  read: (identity: EditorDraftIdentity) => EditorDraftBuffer | null;
  /** 用服务端基线开一份工作副本（本地干净时才替换）。 */
  seed: (identity: EditorDraftIdentity, seed: EditorDraftSeed, options?: { replace?: boolean }) => void;
  edit: (identity: EditorDraftIdentity, content: BlueprintContent) => void;
  markSaving: (identity: EditorDraftIdentity, operationId: string) => void;
  /** 保存被拒绝/冲突：清掉 inFlight，但保留作者文字与 dirty。 */
  clearInFlight: (identity: EditorDraftIdentity) => void;
  markUnknown: (identity: EditorDraftIdentity, operationId?: string | null) => void;
  clearUnknown: (identity: EditorDraftIdentity) => void;
  /** 只结算发送时的那一个 generation；不匹配就整份忽略并返回 false。 */
  ack: (identity: EditorDraftIdentity, sentGeneration: number, ack: EditorDraftAck) => boolean;
  /** 采用/拒绝成功后把工作副本结算成「干净 + 已服务端化」。 */
  settleAdopted: (identity: EditorDraftIdentity, ack: EditorDraftAck) => void;
  discard: (identity: EditorDraftIdentity) => void;
  forgetProject: (projectId: string) => void;
  reset: () => void;
}

function seeded(identity: EditorDraftIdentity, seed: EditorDraftSeed): EditorDraftBuffer {
  return {
    identity,
    content: seed.content,
    baseContent: seed.baseContent ?? seed.content,
    baseContentHash: seed.baseContentHash,
    baseAdoptedRevisionId: seed.baseAdoptedRevisionId,
    serverDraftId: seed.serverDraftId ?? null,
    serverRevision: seed.serverRevision ?? null,
    serverContentHash: seed.serverContentHash ?? null,
    generation: 0,
    dirty: false,
    inFlight: false,
    pendingOperationId: null,
    unknown: false,
  };
}

export const useEditorDrafts = create<EditorDraftsState>()((set, get) => ({
  buffers: {},

  read: (identity) => get().buffers[editorDraftKey(identity)] ?? null,

  seed: (identity, seed, options = {}) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    // 未保存文字、未确认操作与已保存但尚未采用的服务端草稿仍归作者所有；
    // 只有空/普通干净基线可跟随重读，显式 rebase 才能替换作者副本。
    if (
      existing
      && !options.replace
      && (editorDraftDirty(existing) || existing.inFlight || existing.unknown || existing.serverDraftId !== null)
    ) return;
    set({ buffers: { ...get().buffers, [key]: seeded(identity, seed) } });
  },

  edit: (identity, content) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    if (!existing) return;
    set({
      buffers: {
        ...get().buffers,
        [key]: { ...existing, content, generation: existing.generation + 1, dirty: contentChanged(content, existing.baseContent) },
      },
    });
  },

  markSaving: (identity, operationId) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    if (!existing) return;
    set({
      buffers: { ...get().buffers, [key]: { ...existing, inFlight: true, pendingOperationId: operationId } },
    });
  },

  markUnknown: (identity, operationId = null) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    if (!existing) return;
    set({
      buffers: {
        ...get().buffers,
        [key]: {
          ...existing,
          inFlight: false,
          unknown: true,
          pendingOperationId: operationId ?? existing.pendingOperationId,
        },
      },
    });
  },

  clearUnknown: (identity) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    if (!existing) return;
    set({ buffers: { ...get().buffers, [key]: { ...existing, unknown: false } } });
  },

  clearInFlight: (identity) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    if (!existing) return;
    set({ buffers: { ...get().buffers, [key]: { ...existing, inFlight: false } } });
  },

  ack: (identity, sentGeneration, ack) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    if (!existing || existing.generation !== sentGeneration) return false;
    set({
      buffers: {
        ...get().buffers,
        [key]: {
          ...existing,
          serverDraftId: ack.draftId,
          serverRevision: ack.revision,
          serverContentHash: ack.contentHash,
          baseContent: existing.content,
          baseContentHash: ack.baseContentHash ?? existing.baseContentHash,
          baseAdoptedRevisionId: ack.adoptedRevisionId ?? existing.baseAdoptedRevisionId,
          inFlight: false,
          unknown: false,
          dirty: false,
        },
      },
    });
    return true;
  },

  settleAdopted: (identity, ack) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    if (!existing) return;
    set({
      buffers: {
        ...get().buffers,
        [key]: {
          ...existing,
          serverDraftId: ack.draftId,
          serverRevision: ack.revision,
          serverContentHash: ack.contentHash,
          baseContent: existing.content,
          baseContentHash: ack.baseContentHash ?? ack.contentHash,
          baseAdoptedRevisionId: ack.adoptedRevisionId ?? existing.baseAdoptedRevisionId,
          inFlight: false,
          unknown: false,
          dirty: false,
        },
      },
    });
  },

  discard: (identity) => {
    const key = editorDraftKey(identity);
    const next = { ...get().buffers };
    delete next[key];
    set({ buffers: next });
  },

  forgetProject: (projectId) => {
    const next: Record<string, EditorDraftBuffer> = {};
    for (const [key, buffer] of Object.entries(get().buffers)) {
      if (buffer.identity.projectId !== projectId) next[key] = buffer;
    }
    set({ buffers: next });
  },

  reset: () => set({ buffers: {} }),
}));
