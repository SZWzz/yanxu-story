import type { AgentArtifactRow } from '../services/agent';
import { readDocument } from '../services/documents';
import { invalidateChapterRead } from './chapterReadVersions';
import { useDocumentsStore } from './documents';

// Explicit null denotes a non-chapter document. Only legacy receipts omit this field.
export function writtenChapterId(row?: AgentArtifactRow) {
  const id = row?.applied_result?.chapter_id;
  return id === undefined ? row?.target_chapter_id : id;
}

/** A confirmed write updates all chapter readers, including an editor kept behind chat. */
export function chapterWritten(projectId: string, chapterId: string, path?: string, documentId?: string | null) {
  invalidateChapterRead(projectId, chapterId);
  const target = useDocumentsStore.getState().openDocuments.find(doc => doc.projectId === projectId &&
    (documentId ? doc.documentId === documentId : doc.path === path));
  if (!target || target.truncated) return;
  const id = target.documentId;
  void readDocument(projectId, id).then(remote => {
    if (remote.kind !== 'ok' || remote.truncated || remote.path !== target.path) return;
    const state = useDocumentsStore.getState();
    const current = useDocumentsStore.getDraft(id);
    if (!current || current.projectId !== projectId || current.path !== target.path ||
        current.baseFingerprint !== target.baseFingerprint || current.baseFingerprint === remote.fingerprint ||
        ['saving', 'retrying', 'unknown'].includes(state.saveStates[id]?.phase ?? '')) return;
    // If the author started typing during the read, show the regular two-version comparison.
    state.noteRemoteVersion(id, remote);
  }).catch(() => { /* The write has succeeded. The remote watcher retries failed reads. */ });
}
