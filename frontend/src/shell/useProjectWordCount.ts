import { useEffect, useRef, useState } from 'react';

import { fetchWordCount } from '../services/delivery';
import type { DocumentDraft } from '../state/documents';
import { useTreeStore } from '../state/tree';

export type ProjectWordCountState =
  | { kind: 'loading' }
  | { kind: 'ready'; words: number; target: number | null }
  | { kind: 'failed' };

/**
 * Keeps the project-wide word count live in the editor status bar.
 * Refreshes on project change, manual/autosave fingerprint updates, tree mutations,
 * and `storyide:word-count-changed` / `storyide:chapters-changed` events.
 */
export function useProjectWordCount(projectId: string, scopedDocuments: DocumentDraft[]): ProjectWordCountState {
  const [state, setState] = useState<ProjectWordCountState>({ kind: 'loading' });
  const [epoch, setEpoch] = useState(0);
  const treeMutationEpoch = useTreeStore((s) => (s.projectId === projectId ? s.mutationEpoch : 0));
  const lastFingerprintsRef = useRef<Map<string, string | null>>(new Map());
  const loadedProjectRef = useRef<string | null>(null);

  useEffect(() => {
    const bump = () => setEpoch((value) => value + 1);
    window.addEventListener('storyide:word-count-changed', bump);
    window.addEventListener('storyide:chapters-changed', bump);
    return () => {
      window.removeEventListener('storyide:word-count-changed', bump);
      window.removeEventListener('storyide:chapters-changed', bump);
    };
  }, []);

  useEffect(() => {
    const prev = lastFingerprintsRef.current;
    let changed = false;
    const next = new Map<string, string | null>();
    for (const doc of scopedDocuments) {
      const fp = doc.baseFingerprint ?? null;
      next.set(doc.documentId, fp);
      if (prev.has(doc.documentId) && prev.get(doc.documentId) !== fp) changed = true;
    }
    lastFingerprintsRef.current = next;
    if (changed) setEpoch((value) => value + 1);
  }, [scopedDocuments]);

  useEffect(() => {
    let cancelled = false;
    if (loadedProjectRef.current !== projectId) {
      loadedProjectRef.current = projectId;
      setState({ kind: 'loading' });
    }
    void fetchWordCount(projectId).then((result) => {
      if (cancelled) return;
      if (result.kind === 'ok') {
        setState({
          kind: 'ready',
          words: result.report.total.words,
          target: result.report.target?.words ?? null,
        });
      } else {
        setState({ kind: 'failed' });
      }
    });
    return () => { cancelled = true; };
  }, [projectId, epoch, treeMutationEpoch]);

  return state;
}
