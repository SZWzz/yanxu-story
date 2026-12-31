import { useCallback, useEffect, useRef, useState } from 'react';

import { blueprintEditorIdentity, needsEditorRecovery, persistEditorDraft, removeEditorDraft, useEditorDrafts, type EditorDraftBuffer } from './editorDrafts';

/** Keep the recovery copy local. Switching projects may unmount this editor between keystrokes. */
export function useBlueprintDraftRecovery(projectId: string, scopeKey: string, buffer: EditorDraftBuffer | null) {
  const composing = useRef(false);
  const mirrored = useRef<EditorDraftBuffer | null>(null);
  const hadRecovery = useRef(false);
  const [report, setReport] = useState<{ buffer: EditorDraftBuffer; ok: boolean }>();
  const persist = useCallback((latest: EditorDraftBuffer) => {
    if (useEditorDrafts.getState().read(latest.identity) !== latest || mirrored.current === latest) return;
    void persistEditorDraft(latest.identity, latest).then(() => {
      mirrored.current = latest;
      setReport({ buffer: latest, ok: true });
    }).catch(() => setReport({ buffer: latest, ok: false }));
  }, []);

  useEffect(() => {
    if (!buffer || !needsEditorRecovery(buffer)) {
      // Undo back to the original can be followed immediately by navigation.
      // Never clear an unread recovery just because the editor opened clean.
      if (hadRecovery.current && buffer) {
        void removeEditorDraft(buffer.identity).catch(() => {});
      }
      hadRecovery.current = false;
      return;
    }
    hadRecovery.current = true;
    if (buffer.unknown || buffer.inFlight) {
      persist(buffer);
      return;
    }
    const timer = setTimeout(() => persist(buffer), 600);
    return () => clearTimeout(timer);
  }, [buffer, persist]);

  useEffect(() => {
    const identity = blueprintEditorIdentity(projectId, scopeKey);
    const flush = () => {
      // A completed save may already have cleared this draft since the last React render.
      const latest = useEditorDrafts.getState().read(identity);
      if (latest && needsEditorRecovery(latest) && latest !== mirrored.current) {
        persist(latest);
      }
    };
    const beforeUnload = (event: BeforeUnloadEvent) => {
      const latest = useEditorDrafts.getState().read(identity);
      const atRisk = latest?.dirty && (latest !== mirrored.current || typeof indexedDB === 'undefined');
      if (!atRisk && !latest?.inFlight && !latest?.unknown && !composing.current) return;
      flush();
      // IME text not yet sent as an input event belongs to the OS. Give the author
      // a chance to finish it, without guessing the intended characters.
      event.preventDefault();
      event.returnValue = '';
    };
    const onVisibility = () => { if (document.visibilityState === 'hidden') flush(); };
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('beforeunload', beforeUnload);
    window.addEventListener('pagehide', flush);
    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('beforeunload', beforeUnload);
      window.removeEventListener('pagehide', flush);
      flush();
    };
  }, [projectId, scopeKey, persist]);

  return {
    status: report?.buffer !== buffer ? 'pending' : report.ok ? 'saved' : 'failed',
    retry: () => { if (buffer && needsEditorRecovery(buffer)) persist(buffer); },
    composition: {
      onCompositionStartCapture: () => { composing.current = true; },
      onCompositionEndCapture: () => { composing.current = false; },
    },
  };
}
