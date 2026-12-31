/**
 * Local draft recovery (T11, main plan §5.1): an unsaved draft must survive a
 * reload, a network drop and a closed panel, and must never overwrite a server
 * version it was not written against.
 *
 * This module owns the *rules*; `services/recovery.ts` owns the IndexedDB
 * binding so the decision stays testable without a browser database.
 */

export const RECOVERY_RETENTION_DAYS = 30;

/** 一份恢复记录属于哪种工作副本；顺序即规范化时的白名单。 */
export type RecoveryKind = 'document' | 'candidate' | 'blueprint' | 'plot';

export const RECOVERY_KINDS: readonly RecoveryKind[] = ['document', 'candidate', 'blueprint', 'plot'];

export interface RecoveryRecord {
  /**
   * 记录属于哪种工作副本。旧记录（写入 `kind` 之前）一律视为 `document`。
   */
  kind: RecoveryKind;
  projectId: string;
  /**
   * 存储里的稳定对象键。文档就是 documentId；候选/蓝图用显式命名空间键
   * （`candidate:<chapterId>:<candidateId>`），**不得**冒充文件路径 ——
   * autosave 只认识 documentId，不会拿它去写 vault。
   */
  documentId: string;
  /** 文档的真实文件路径；非文档副本为空串。 */
  path: string;
  draft: string;
  /** Fingerprint the draft was edited from: what makes restoring it safe or unsafe.
   * Null means the browser never knew a version, which always resolves to `ask`. */
  baseFingerprint: string | null;
  /** ISO timestamp of the last local write. */
  savedAt: string;
  chapterId?: string;
  candidateId?: string;
}

/** 候选工作副本在同一个 recovery store 里的显式对象键。 */
export function candidateRecoveryDocumentId(chapterId: string, candidateId: string): string {
  return `candidate:${chapterId}:${candidateId}`;
}

/**
 * 存储边界的唯一规范化：坏记录返回 null，缺 `kind` 的旧记录归 `document`。
 * 不在这里猜测版本、不改 draft。
 */
export function normalizeRecoveryRecord(raw: unknown): RecoveryRecord | null {
  if (!raw || typeof raw !== 'object') return null;
  const row = raw as Record<string, unknown>;
  const projectId = typeof row.projectId === 'string' ? row.projectId : '';
  const documentId = typeof row.documentId === 'string' ? row.documentId : '';
  if (!projectId || !documentId) return null;
  const kind = typeof row.kind === 'string' && (RECOVERY_KINDS as readonly string[]).includes(row.kind)
    ? (row.kind as RecoveryKind)
    : 'document';
  return {
    kind,
    projectId,
    documentId,
    path: typeof row.path === 'string' ? row.path : '',
    draft: typeof row.draft === 'string' ? row.draft : '',
    baseFingerprint: typeof row.baseFingerprint === 'string' ? row.baseFingerprint : null,
    savedAt: typeof row.savedAt === 'string' ? row.savedAt : '',
    ...(typeof row.chapterId === 'string' ? { chapterId: row.chapterId } : {}),
    ...(typeof row.candidateId === 'string' ? { candidateId: row.candidateId } : {}),
  };
}

export interface RecoveryStore {
  load(projectId: string, documentId: string): Promise<RecoveryRecord | null>;
  save(record: RecoveryRecord): Promise<void>;
  remove(projectId: string, documentId: string): Promise<void>;
  list(projectId: string): Promise<RecoveryRecord[]>;
  /** Drop records past the retention window; returns how many went away. */
  prune(nowMs?: number): Promise<number>;
}

export function isExpired(
  savedAt: string | number,
  nowMs: number,
  retentionDays = RECOVERY_RETENTION_DAYS,
): boolean {
  const saved = typeof savedAt === 'number' ? savedAt : Date.parse(savedAt);
  if (!Number.isFinite(saved)) return true;
  return nowMs - saved > retentionDays * 24 * 60 * 60 * 1000;
}

export type RecoveryDecision = { kind: 'none' } | { kind: 'restore' } | { kind: 'discard' } | { kind: 'ask' };

/**
 * `restore` is the only outcome that may write the draft without asking, and it
 * is gated on the server still holding the exact version the draft forked from.
 */
export function draftRecoveryDecision(
  local: RecoveryRecord | null,
  server: { content: string; fingerprint: string },
): RecoveryDecision {
  if (!local) return { kind: 'none' };
  if (local.draft === server.content) return { kind: 'discard' };
  if (local.baseFingerprint !== server.fingerprint) return { kind: 'ask' };
  return { kind: 'restore' };
}

export function memoryRecoveryStore(): RecoveryStore {
  // `${projectId}\u0000${documentId}` — one record per document, overwriting.
  const rows = new Map<string, RecoveryRecord>();
  const key = (projectId: string, documentId: string) => `${projectId}\u0000${documentId}`;

  return {
    async load(projectId, documentId) {
      const row = rows.get(key(projectId, documentId));
      return row ? normalizeRecoveryRecord(row) : null;
    },
    async save(record) {
      const normalized = normalizeRecoveryRecord(record);
      if (!normalized) return;
      rows.set(key(normalized.projectId, normalized.documentId), normalized);
    },
    async remove(projectId, documentId) {
      rows.delete(key(projectId, documentId));
    },
    async list(projectId) {
      return [...rows.values()]
        .filter((record) => record.projectId === projectId)
        .map((record) => normalizeRecoveryRecord(record))
        .filter((record): record is RecoveryRecord => record !== null);
    },
    async prune(nowMs = Date.now()) {
      let removed = 0;
      for (const [rowKey, record] of [...rows]) {
        if (isExpired(record.savedAt, nowMs)) {
          rows.delete(rowKey);
          removed += 1;
        }
      }
      return removed;
    },
  };
}
