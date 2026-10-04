import { useEffect, useRef } from 'react';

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

  useEffect(() => {
    const timers = new Map<string, ReturnType<typeof setTimeout>>();

    for (const document of documents) {
      const { documentId, dirty, draft, baseFingerprint, path } = document;
      const existing = timers.get(documentId);
      if (existing) clearTimeout(existing);

      if (!dirty) {
        if (written.current.delete(`${projectId}/${documentId}`)) {
          void recoveryStore.remove(projectId, documentId);
        }
        continue;
      }
      written.current.add(`${projectId}/${documentId}`);
      timers.set(
        documentId,
        setTimeout(() => {
          void recoveryStore.save({
            kind: 'document',
            projectId,
            documentId,
            path,
            draft,
            baseFingerprint,
            savedAt: new Date().toISOString(),
          });
        }, WRITE_DEBOUNCE_MS),
      );
    }

    return () => {
      for (const timer of timers.values()) clearTimeout(timer);
    };
  }, [projectId, documents]);
}

/** Runs the retention sweep once per app start. */
export function useRecoveryCleanup() {
  useEffect(() => {
    // A blocked database already degraded recovery to this session, so there is
    // nothing to report to the author here.
    void recoveryStore.prune().catch(() => {});
  }, []);
}
