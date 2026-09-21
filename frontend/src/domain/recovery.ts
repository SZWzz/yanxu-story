/**
 * Local draft recovery (T11, main plan §5.1): an unsaved draft must survive a
 * reload, a network drop and a closed panel, and must never overwrite a server
 * version it was not written against.
 *
 * This module owns the *rules*; `services/recovery.ts` owns the IndexedDB
 * binding so the decision stays testable without a browser database.
 */

export const RECOVERY_RETENTION_DAYS = 30;

export interface RecoveryRecord {
  projectId: string;
  documentId: string;
  path: string;
  draft: string;
  /** Fingerprint the draft was edited from: what makes restoring it safe or unsafe.
   * Null means the browser never knew a version, which always resolves to `ask`. */
  baseFingerprint: string | null;
  /** ISO timestamp of the last local write. */
  savedAt: string;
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
      return rows.get(key(projectId, documentId)) ?? null;
    },
    async save(record) {
      rows.set(key(record.projectId, record.documentId), { ...record });
    },
    async remove(projectId, documentId) {
      rows.delete(key(projectId, documentId));
    },
    async list(projectId) {
      return [...rows.values()].filter((record) => record.projectId === projectId);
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
