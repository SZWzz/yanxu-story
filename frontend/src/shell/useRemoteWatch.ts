import { useCallback, useEffect, useRef } from 'react';

import { fetchDocumentVersion, readDocument } from '../services/documents';
import { useDocumentsStore } from '../state/documents';

/**
 * Notices that the file changed without us (T12, main plan §5 外部变化): an
 * external editor, an Agent write, another browser tab.
 *
 * Only fingerprints are polled — one small hash per *open* document — and the text
 * is read back only once a version has actually moved. A document with a write in
 * flight is skipped, so this never races the autosave machine.
 */

const POLL_INTERVAL_MS = 20_000;

export interface RemoteWatchOptions {
  projectId: string;
  intervalMs?: number;
}

export function useRemoteWatch({ projectId, intervalMs = POLL_INTERVAL_MS }: RemoteWatchOptions) {
  const checking = useRef(new Set<string>());
  const documents = useDocumentsStore((state) => state.openDocuments);
  const saveStates = useDocumentsStore((state) => state.saveStates);
  const latest = useRef({ documents, saveStates });
  latest.current = { documents, saveStates };

  const checkOne = useCallback(
    async (documentId: string) => {
      const owned = useDocumentsStore.getDraft(documentId);
      if (!owned || (owned.projectId && owned.projectId !== projectId)) return;
      if (checking.current.has(documentId)) return;
      checking.current.add(documentId);
      try {
        const version = await fetchDocumentVersion(projectId, documentId);
        const draft = useDocumentsStore.getDraft(documentId);
        if (!draft) return;
        if (version.kind === 'not-found') {
          useDocumentsStore.getState().setSaveState(documentId, {
            phase: 'blocked',
            detail: 'identity-gone',
          });
          return;
        }
        if (version.kind !== 'ok') {
          // Unauthorized or offline is not a version answer; say nothing and re-check.
          return;
        }
        if (!version.exists) {
          useDocumentsStore.getState().setSaveState(documentId, {
            phase: 'blocked',
            detail: version.trashed ? 'remote-trashed' : version.escaped ? 'remote-escaped' : 'remote-missing',
          });
          return;
        }
        if (draft.baseFingerprint === null && version.fingerprint) {
          // The author kept a local copy over a newer server version: there is now a
          // version to write against again, so the autosave may resume unprompted.
          useDocumentsStore.getState().rebaseVersion(documentId, version.fingerprint);
          return;
        }
        if (version.fingerprint === draft.baseFingerprint) {
          // Nothing moved: clear a stale "file is gone" notice from an earlier tick.
          if (useDocumentsStore.getState().saveStates[documentId]?.phase === 'blocked') {
            useDocumentsStore.getState().setSaveState(documentId, { phase: 'idle' });
          }
          return;
        }

        const remote = await readDocument(projectId, documentId);
        if (remote.kind !== 'ok') return;
        useDocumentsStore
          .getState()
          .noteRemoteVersion(documentId, { content: remote.content, fingerprint: version.fingerprint ?? '' });
      } finally {
        checking.current.delete(documentId);
      }
    },
    [projectId],
  );

  const checkAll = useCallback(async () => {
    for (const draft of [...latest.current.documents]) {
      const documentId = draft.documentId;
      // A write in flight for this document owns its version bookkeeping.
      if (latest.current.saveStates[documentId]?.phase === 'saving') continue;
      await checkOne(documentId);
    }
  }, [checkOne]);

  useEffect(() => {
    const onFocus = () => void checkAll();
    window.addEventListener('focus', onFocus);
    document.addEventListener('visibilitychange', onFocus);
    const timer = setInterval(() => void checkAll(), intervalMs);
    return () => {
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('visibilitychange', onFocus);
      clearInterval(timer);
    };
  }, [checkAll, intervalMs]);

  return checkAll;
}
