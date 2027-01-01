import { create } from 'zustand';

import { recoveryStore } from '../../services/recovery';
import { notifyChapterWorkflow } from '../../state/chapterWorkflowChanges';
import type { BlueprintCharacterVoiceCard, BlueprintContent } from './types';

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
  baseBookRevisionId?: string | null;
  reviewRequired?: boolean;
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
  baseBookRevisionId?: string | null;
  reviewRequired?: boolean;
  serverDraftId?: string | null;
  serverRevision?: number | null;
  serverContentHash?: string | null;
  pendingOperationId?: string | null;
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

// The editor can unmount while an earlier IndexedDB write is still pending.
// Keep writes and clears ordered for that one draft, without blocking other scopes.
const pendingRecovery = new Map<string, Promise<void>>();

function writeRecovery(identity: EditorDraftIdentity, write: () => Promise<void>): Promise<void> {
  const key = editorDraftKey(identity);
  const previous = pendingRecovery.get(key);
  const next = previous ? previous.then(write, write) : write();
  pendingRecovery.set(key, next);
  const release = () => { if (pendingRecovery.get(key) === next) pendingRecovery.delete(key); };
  void next.then(release, release);
  return next;
}

interface PendingOperation {
  operationId: string;
  draftId: string | null;
  revision: number | null;
  contentHash: string | null;
  adopting: boolean;
}

/** A pending adoption is already saved, but its receipt still needs checking after reload. */
export function needsEditorRecovery(buffer: EditorDraftBuffer): boolean {
  return buffer.dirty || buffer.unknown || buffer.inFlight;
}

/** 本机只保留未保存的文字和待核对的操作。 */
export async function persistEditorDraft(
  identity: EditorDraftIdentity,
  buffer: EditorDraftBuffer,
): Promise<void> {
  if (!needsEditorRecovery(buffer)) {
    await removeEditorDraft(identity);
    return;
  }
  const pending: PendingOperation | undefined = (buffer.inFlight || buffer.unknown) && buffer.pendingOperationId
    ? {
      operationId: buffer.pendingOperationId,
      draftId: buffer.serverDraftId,
      revision: buffer.serverRevision,
      contentHash: buffer.serverContentHash,
      adopting: !buffer.dirty,
    }
    : undefined;
  await writeRecovery(identity, () => recoveryStore.save({
    kind: 'blueprint',
    projectId: identity.projectId,
    documentId: editorRecoveryDocumentId(identity),
    path: '',
    draft: JSON.stringify({
      ...buffer.content,
      __basis: {
        baseAdoptedRevisionId: buffer.baseAdoptedRevisionId,
        baseBookRevisionId: buffer.baseBookRevisionId,
        reviewRequired: buffer.reviewRequired,
        // The active hand-written copy can differ from the adopted baseline.
        // Preserve its original guard so that the next save cannot patch a newer edit.
        manual: buffer.serverDraftId ? {
          id: buffer.serverDraftId, revision: buffer.serverRevision, hash: buffer.serverContentHash,
          base: buffer.baseContent,
        } : undefined,
        pending,
      },
    }),
    baseFingerprint: buffer.baseContentHash,
    savedAt: new Date().toISOString(),
  }));
}

export async function removeEditorDraft(identity: EditorDraftIdentity): Promise<void> {
  await writeRecovery(identity, () => recoveryStore.remove(identity.projectId, editorRecoveryDocumentId(identity)));
}

const LOCAL_VOICE_ARCHIVE = 'blueprint:legacy-character-voices';

export async function loadLocalVoiceArchive(projectId: string): Promise<BlueprintCharacterVoiceCard[]> {
  const row = await recoveryStore.load(projectId, LOCAL_VOICE_ARCHIVE);
  if (!row || row.kind !== 'blueprint' || row.projectId !== projectId || row.documentId !== LOCAL_VOICE_ARCHIVE) return [];
  const cards = JSON.parse(row.draft);
  return Array.isArray(cards) ? cards.filter(card =>
    typeof card?.entity_id === 'string' && typeof card.speech_traits === 'string' &&
    [card.catchphrases, card.taboo_phrases].every(values => values === undefined ||
      (Array.isArray(values) && values.every(value => typeof value === 'string')))) : [];
}

function editableContent(content: BlueprintContent): BlueprintContent {
  if (content.kind !== 'book' || !('character_voice_cards' in content)) return content;
  const copy = { ...content };
  delete copy.character_voice_cards;
  return copy;
}

/** 读取本地未保存的蓝图工作副本；读不出来（损坏/不是 blueprint）就是没有。 */
export async function loadEditorDraft(
  identity: EditorDraftIdentity,
): Promise<{
  content: BlueprintContent;
  baseFingerprint: string | null;
  baseAdoptedRevisionId?: string | null;
  baseBookRevisionId?: string | null;
  reviewRequired?: boolean;
  pending?: PendingOperation;
  baseContent?: BlueprintContent;
  serverDraftId?: string;
  serverRevision?: number;
  serverContentHash?: string;
} | null> {
  const pending = pendingRecovery.get(editorDraftKey(identity));
  if (pending) await pending;
  const row = await recoveryStore.load(identity.projectId, editorRecoveryDocumentId(identity));
  if (!row || row.kind !== 'blueprint' || row.projectId !== identity.projectId
    || row.documentId !== editorRecoveryDocumentId(identity)) return null;
  let decoded;
  try {
    decoded = JSON.parse(row.draft);
  } catch {
    return null;
  }
  if (!decoded || typeof decoded !== 'object') return null;
  // Preserve old unsent cards locally before recovery rewrites the editable draft.
  // A failed archive write must leave the original recovery record intact.
  const { __basis, ...content } = decoded;
  if (content.kind !== (identity.scopeKey === 'book' ? 'book' : 'chapter')) return null;
  if (content.kind === 'book' && Array.isArray(content.character_voice_cards) && content.character_voice_cards.length) {
    await recoveryStore.save({ ...row, documentId: LOCAL_VOICE_ARCHIVE, draft: JSON.stringify(content.character_voice_cards) });
  }
  const manual = __basis?.manual;
  const validManual = manual?.base?.kind === content.kind && typeof manual.id === 'string'
    && Number.isSafeInteger(manual.revision) && manual.revision > 0 && typeof manual.hash === 'string';
  return {
    ...(validManual ? {
      baseContent: editableContent(manual.base), serverDraftId: manual.id,
      serverRevision: manual.revision, serverContentHash: manual.hash,
    } : {}),
    content: editableContent(content as BlueprintContent),
    baseFingerprint: row.baseFingerprint,
    baseAdoptedRevisionId: __basis?.baseAdoptedRevisionId,
    baseBookRevisionId: __basis?.baseBookRevisionId,
    reviewRequired: __basis?.reviewRequired,
    pending: typeof __basis?.pending?.operationId === 'string' && __basis.pending.operationId
      ? __basis.pending : undefined,
  };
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
  const content = editableContent(seed.content);
  const baseContent = seed.baseContent ? editableContent(seed.baseContent) : content;
  return {
    identity,
    content,
    baseContent,
    baseContentHash: seed.baseContentHash,
    baseAdoptedRevisionId: seed.baseAdoptedRevisionId,
    baseBookRevisionId: seed.baseBookRevisionId,
    reviewRequired: seed.reviewRequired,
    serverDraftId: seed.serverDraftId ?? null,
    serverRevision: seed.serverRevision ?? null,
    serverContentHash: seed.serverContentHash ?? null,
    generation: 0,
    dirty: contentChanged(content, baseContent),
    inFlight: false,
    pendingOperationId: seed.pendingOperationId ?? null,
    unknown: Boolean(seed.pendingOperationId),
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

  edit: (identity, next) => {
    const content = editableContent(next);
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
    set({ buffers: { ...get().buffers, [key]: { ...existing, unknown: false, pendingOperationId: null } } });
  },

  clearInFlight: (identity) => {
    const key = editorDraftKey(identity);
    const existing = get().buffers[key];
    if (!existing) return;
    set({ buffers: { ...get().buffers, [key]: { ...existing, inFlight: false, pendingOperationId: null } } });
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
          pendingOperationId: null,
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
          // A draft is immutable once adopted. The next save must create a new one.
          serverDraftId: null,
          serverRevision: null,
          serverContentHash: null,
          pendingOperationId: null,
          baseContent: existing.content,
          baseContentHash: ack.baseContentHash ?? ack.contentHash,
          baseAdoptedRevisionId: ack.adoptedRevisionId ?? existing.baseAdoptedRevisionId,
          inFlight: false,
          unknown: false,
          dirty: false,
        },
      },
    });
    notifyChapterWorkflow(identity.projectId, 'adoption');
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
