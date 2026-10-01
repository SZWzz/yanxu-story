import { useCallback, useEffect, useRef } from 'react';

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
  const inFlight = useRef(false);
  const request = useDocumentsStore((state) => state.openRequest);

  const run = useCallback(async (request: OpenPathRequest) => {
    const { resolve: find, onOpen: open, onMissing: missing } = latest.current;
    let entry = find(request.path);
    if (!entry) {
      await useTreeStore.getState().load(projectId);
      entry = find(request.path);
    }
    if (entry) await open(entry, request);
    else missing(request.path);
  }, [projectId]);

  useEffect(() => {
    if (!request || inFlight.current) return;
    const token = request.token;
    // Consume first: the author asking twice is one open, and a path we cannot find
    // must not turn into a refresh loop.
    useDocumentsStore.getState().clearOpenRequest(token);
    inFlight.current = true;
    void run(request).finally(() => {
      inFlight.current = false;
    });
  }, [request, run]);
}
