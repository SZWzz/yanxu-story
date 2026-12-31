import { useCallback, useEffect, useRef, useState } from 'react';

import type { RecoveryRecord } from '../domain/recovery';
import { recoveryStore } from '../services/recovery';
import type { DocumentDraft } from '../state/documents';

/**
 * Mirrors dirty drafts into IndexedDB so a reload, a crash or a dropped network
 * cannot cost an author their typing (main plan §5.1).
 *
 * Debounced rather than per keystroke: the write is a durable recovery record,
 * not an autosave, and a 100k-character draft must not be serialised on every
 * input event. A draft that becomes clean again is removed, so a stale copy can
 * never come back to shadow the server version.
 */
const WRITE_DEBOUNCE_MS = 600;

export function useDraftRecovery(projectId: string, documents: DocumentDraft[]) {
  // Only ids this session actually wrote, so becoming clean does not open a
  // delete transaction per document per keystroke.
  const written = useRef(new Set<string>());
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const scheduled = useRef(new Map<string, string>());

  useEffect(() => {
    const clearDocTimer = (key: string) => {
      const existing = timers.current.get(key);
      if (existing) clearTimeout(existing);
      timers.current.delete(key);
      scheduled.current.delete(key);
    };

    const currentKeys = new Set<string>();
    for (const document of documents) {
      const { documentId, dirty, draft, baseFingerprint, path } = document;
      const docKey = `${projectId}/${documentId}`;
      currentKeys.add(docKey);

      if (!dirty) {
        clearDocTimer(docKey);
        if (written.current.delete(docKey)) {
          void recoveryStore.remove(projectId, documentId).catch(() => {});
        }
        continue;
      }

      if (scheduled.current.get(docKey) === draft && timers.current.has(docKey)) {
        // 光标移动或同项目其他文稿更新不得重置已就绪的恢复定时器。
        continue;
      }

      clearDocTimer(docKey);
      written.current.add(docKey);
      scheduled.current.set(docKey, draft);
      timers.current.set(
        docKey,
        setTimeout(() => {
          timers.current.delete(docKey);
          void recoveryStore
            .save({
              kind: 'document',
              projectId,
              documentId,
              path,
              draft,
              baseFingerprint,
              savedAt: new Date().toISOString(),
            })
            .catch(() => {});
        }, WRITE_DEBOUNCE_MS),
      );
    }

    for (const key of [...timers.current.keys()]) {
      if (!currentKeys.has(key)) clearDocTimer(key);
    }
  }, [projectId, documents]);

  useEffect(() => {
    const activeTimers = timers.current;
    const activeScheduled = scheduled.current;
    return () => {
      for (const timer of activeTimers.values()) clearTimeout(timer);
      activeTimers.clear();
      activeScheduled.clear();
    };
  }, []);
}

/** Runs the retention sweep once per app start. */
export function useRecoveryCleanup() {
  useEffect(() => {
    // A blocked database already degraded recovery to this session, so there is
    // nothing to report to the author here.
    void recoveryStore.prune().catch(() => {});
  }, []);
}

/**
 * 挂载时扫描当前项目下尚未恢复的本机草稿，并显式暴露 IndexedDB 不可用态（W2A-T6）。
 */
export function useRecoverableDrafts(projectId: string, openDocumentIds: ReadonlySet<string>) {
  const [records, setRecords] = useState<RecoveryRecord[]>([]);
  const [unavailable, setUnavailable] = useState(false);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    let active = true;
    setDismissed(false);
    void recoveryStore
      .list(projectId)
      .then((list) => {
        if (!active) return;
        setUnavailable(false);
        setRecords(list);
      })
      .catch(() => {
        if (!active) return;
        setUnavailable(true);
        setRecords([]);
      });
    return () => {
      active = false;
    };
  }, [projectId]);

  const removeRecord = useCallback((documentId: string) => {
    setRecords((current) => current.filter((item) => item.documentId !== documentId));
  }, []);

  const dismissAll = useCallback(() => setDismissed(true), []);

  const visibleRecords = dismissed
    ? []
    : records.filter((item) => item.kind === 'document' && item.projectId === projectId && !openDocumentIds.has(item.documentId));

  return { records: visibleRecords, unavailable, removeRecord, dismissAll };
}
