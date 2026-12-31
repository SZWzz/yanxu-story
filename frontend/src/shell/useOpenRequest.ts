import { useEffect, useRef, useState } from 'react';

import { useDocumentsStore, type OpenPathRequest } from '../state/documents';
import { useTreeStore } from '../state/tree';

/**
 * Consumes "open this path" requests from other panels.
 *
 * The dock keeps ownership of what opening a document means (read, recovery prompt,
 * draft cache); this hook only turns a path into the listing entry the dock already
 * knows how to open. A path the current listing does not contain gets exactly one
 * refresh-and-retry — a document the server just created is real, the tree is simply
 * stale — and if it is still missing the caller reports it, because a click that does
 * nothing silently is worse than a refusal.
 */
export function useOpenPathRequest({
  projectId,
  resolve,
  onOpen,
  onMissing,
}: {
  projectId: string;
  resolve: (path: string) => { documentId: string; path: string } | null;
  onOpen: (entry: { documentId: string; path: string }, request: OpenPathRequest) => void | Promise<void>;
  onMissing: (path: string) => void;
}) {
  const latest = useRef({ resolve, onOpen, onMissing });
  latest.current = { resolve, onOpen, onMissing };
  const [reading, setReading] = useState<{ projectId: string } | null>(null);
  const request = useDocumentsStore((state) => state.openRequest);

  useEffect(() => {
    if (!request || useDocumentsStore.getState().openRequest !== request) return;
    const consume = () => useDocumentsStore.getState().clearOpenRequest(request.token);
    if (request.projectId !== undefined && request.projectId !== projectId) {
      consume();
      return;
    }
    // Keep the latest intent in the store while the reader finishes opening and recovering a draft.
    if (reading?.projectId === projectId) return;
    let live = true;
    const current = () => live && useDocumentsStore.getState().openRequest === request;
    const find = () => {
      const tree = useTreeStore.getState();
      if (tree.projectId && (tree.projectId !== projectId || tree.status !== 'ready')) return null;
      return latest.current.resolve(request.path);
    };
    // Until the listing resolves, a newer click or a remounted dock can take over.
    void Promise.resolve().then(async () => {
      if (!current()) return;
      let entry = find();
      if (!entry) {
        await useTreeStore.getState().load(projectId);
        if (!current()) return;
        entry = find();
      }
      consume();
      if (!entry) return latest.current.onMissing(request.path);
      const owner = { projectId };
      setReading(owner);
      try {
        await latest.current.onOpen(entry, request);
      } finally {
        setReading(active => active === owner ? null : active);
      }
    });
    return () => { live = false; };
  }, [projectId, request, reading]);
}
