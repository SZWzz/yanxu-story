/**
 * Query and action state for the document tree.
 *
 * Deliberately separate from `state/documents.ts`: that store owns *editing* (one
 * draft per open document), this one owns *listing* — what exists on disk, what is
 * selected, and what the last operation said. Splitting them is what lets a refresh
 * redraw the tree without ever touching an unsaved draft, and lets the tree lose a
 * row to the trash while the document stays open in the tab strip.
 */

import { create } from 'zustand';

import { buildTree, filterTree, type DocumentTree, type TreeEntry } from '../domain/tree';
import {
  createFolder,
  createNote,
  exportBatch,
  fetchDocumentTree,
  fetchTrash,
  importBatch,
  moveFolder,
  movePath,
  restoreTrash,
  searchNotes,
  trashPath,
  type DeleteImpact,
  type ExportItem,
  type ImportItemResult,
  type ImportResult,
  type TrashEntry,
} from '../services/documents';
import { invalidateChapters } from '../services/story';
import { useDocumentsStore } from './documents';

export type TreeStatus = 'idle' | 'loading' | 'ready' | 'unauthorized' | 'failed';

export interface SearchHit {
  path: string;
  name: string;
  /** A line of context from the server. Rendered as text: the backend marks the hit
   * with `<mark>` HTML, and injecting it would hand a note an XSS vector. */
  context: string;
  plainSnippet?: string;
  highlights?: Array<[number, number]>;
  line: number;
}

export interface SearchState {
  status: 'idle' | 'loading' | 'ready' | 'failed';
  query: string;
  hits: SearchHit[];
  detail: string;
}

export interface PendingConfirmation {
  path: string;
  operationId: string;
  impact: DeleteImpact | null;
}

interface TreeState {
  status: TreeStatus;
  detail: string;
  projectId: string | null;
  tree: DocumentTree | null;
  filter: string;
  expanded: string[];
  selectedPath: string | null;
  trash: TrashEntry[];
  confirmation: PendingConfirmation | null;
  lastError: string;
  imported: ImportItemResult[];
  exported: ExportItem[];
  search: SearchState;
  /** Incremented whenever rename/move/trash alters paths so chapter metadata refreshes. */
  mutationEpoch: number;

  load: (projectId: string) => Promise<void>;
  setFilter: (needle: string) => void;
  toggle: (folderId: string) => void;
  expand: (folderId: string) => void;
  select: (path: string | null) => void;
  visibleEntries: () => TreeEntry[];
  findEntry: (path: string) => TreeEntry | null;

  requestTrash: (
    path: string,
    operationId: string,
  ) => Promise<'applied' | 'needs-confirmation' | 'failed'>;
  confirmTrash: () => Promise<'applied' | 'failed'>;
  dismissConfirmation: () => void;
  restore: (trashId: string, operationId: string) => Promise<'applied' | 'conflict' | 'failed'>;
  rename: (from: string, to: string, operationId: string) => Promise<boolean>;
  move: (from: string, to: string, operationId: string) => Promise<boolean>;
  addFolder: (path: string) => Promise<boolean>;
  /** 建一份新文稿并把它选中；`path` 由界面算好（含唯一化）。 */
  createNote: (path: string, content: string) => Promise<boolean>;
  runImport: (projectId: string, batchId: string, items: Array<{ path: string; content: string }>) => Promise<ImportResult>;
  runExport: (selector: { documentIds?: string[]; paths?: string[] }) => Promise<ExportItem[]>;
  runSearch: (needle: string) => Promise<void>;
  clearSearch: () => void;
  forget: (projectId: string) => void;
}

/** Selection is restored by path, which survives a refresh; `documentId` does not
 * change, but a rename is exactly the case where the path the author was looking at
 * stops existing, and then nothing should be selected rather than something wrong. */
function restoreSelection(entries: TreeEntry[], selectedPath: string | null): string | null {
  if (!selectedPath) return null;
  const walk = (list: TreeEntry[]): boolean =>
    list.some((entry) => entry.path === selectedPath || (entry.kind === 'folder' && walk(entry.children)));
  return walk(entries) ? selectedPath : null;
}

/** Every action union ends in one of these three non-success shapes; the author only
 * needs one line of text, and "unauthorized" must not render as `undefined`. */
function reason(result: { kind: string } & Record<string, unknown>): string {
  if (result.kind === 'unauthorized') return '需要登录后才能修改文档';
  if (result.kind === 'unknown') return '结果未知，请刷新后确认位置';
  return typeof result.detail === 'string' ? result.detail : '操作未完成';
}

export const useTreeStore = create<TreeState>()((set, get) => {
  let loadGeneration = 0;
  let searchGeneration = 0;

  return {
    status: 'idle',
  detail: '',
  projectId: null,
  tree: null,
  filter: '',
  expanded: [],
  selectedPath: null,
  trash: [],
  confirmation: null,
  lastError: '',
  imported: [],
  exported: [],
  search: { status: 'idle', query: '', hits: [], detail: '' },
  mutationEpoch: 0,

  load: async (projectId) => {
    const mine = ++loadGeneration;
    set({ status: 'loading', projectId, detail: '' });
    const result = await fetchDocumentTree(projectId);
    if (mine !== loadGeneration || get().projectId !== projectId) return;
    if (result.kind === 'unauthorized') {
      set({ status: 'unauthorized' });
      return;
    }
    if (result.kind === 'failed') {
      set({ status: 'failed', detail: result.detail });
      return;
    }
    const tree = buildTree(result.notes, result.documents);
    set({
      status: 'ready',
      tree,
      // A refresh must not silently move the caret elsewhere.
      selectedPath: restoreSelection(tree.root, get().selectedPath),
    });
    const trash = await fetchTrash(projectId);
    if (mine !== loadGeneration || get().projectId !== projectId) return;
    if (trash.kind === 'ok') set({ trash: trash.entries });
  },

  setFilter: (needle) => set({ filter: needle }),

  toggle: (folderId) => {
    const expanded = get().expanded;
    set({
      expanded: expanded.includes(folderId)
        ? expanded.filter((id) => id !== folderId)
        : [...expanded, folderId],
    });
  },

  expand: (folderId) => {
    if (get().expanded.includes(folderId)) return;
    set({ expanded: [...get().expanded, folderId] });
  },

  select: (path) => set({ selectedPath: path }),

  visibleEntries: () => {
    const tree = get().tree;
    if (!tree) return [];
    return filterTree(tree.root, get().filter);
  },

  findEntry: (path) => {
    const tree = get().tree;
    if (!tree) return null;
    const walk = (entries: TreeEntry[]): TreeEntry | null => {
      for (const entry of entries) {
        if (entry.path === path) return entry;
        if (entry.kind === 'folder') {
          const nested = walk(entry.children);
          if (nested) return nested;
        }
      }
      return null;
    };
    return walk(tree.root);
  },

  requestTrash: async (path, operationId) => {
    const projectId = get().projectId;
    if (!projectId) return 'failed';
    const result = await trashPath(projectId, path, operationId);
    if (result.kind === 'needs-confirmation') {
      set({ confirmation: { path, operationId, impact: result.impact } });
      return 'needs-confirmation';
    }
    if (result.kind === 'applied') {
      useDocumentsStore.getState().markRemoteDeleted(path);
      invalidateChapters();
      set((state) => ({ lastError: '', mutationEpoch: state.mutationEpoch + 1 }));
      await get().load(projectId);
      return 'applied';
    }
    set({ lastError: reason(result) });
    return 'failed';
  },

  confirmTrash: async () => {
    const pending = get().confirmation;
    const projectId = get().projectId;
    if (!pending || !projectId) return 'failed';
    const result = await trashPath(projectId, pending.path, pending.operationId, { confirmChildren: true });
    set({ confirmation: null });
    if (result.kind !== 'applied') {
      set({ lastError: reason(result) });
      return 'failed';
    }
    useDocumentsStore.getState().markRemoteDeleted(pending.path);
    invalidateChapters();
    set((state) => ({ mutationEpoch: state.mutationEpoch + 1 }));
    await get().load(projectId);
    return 'applied';
  },

  dismissConfirmation: () => set({ confirmation: null }),

  restore: async (trashId, operationId) => {
    const projectId = get().projectId;
    if (!projectId) return 'failed';
    const result = await restoreTrash(projectId, trashId, operationId);
    if (result.kind === 'applied') {
      invalidateChapters();
      if (get().projectId !== projectId) return 'applied';
      set((state) => ({ mutationEpoch: state.mutationEpoch + 1 }));
      await get().load(projectId);
      return 'applied';
    }
    if (result.kind === 'target-exists') {
      // The author may have written something new under that name; say so instead of
      // offering to overwrite it.
      set({ lastError: '原位置已有同名文件，恢复已取消' });
      return 'conflict';
    }
    set({ lastError: reason(result) });
    return 'failed';
  },

  rename: async (from, to, operationId) => {
    const projectId = get().projectId;
    if (!projectId || from === to) return false;
    const isFolder = get().findEntry(from)?.kind === 'folder';
    const result = isFolder
      ? await moveFolder(projectId, from, to, operationId)
      : await movePath(projectId, from, to, operationId);
    if (result.kind !== 'applied') {
      set({ lastError: result.kind === 'target-exists' ? '目标名称已被占用' : reason(result) });
      return false;
    }
    // Keep the caret on the thing that moved, not on the name that no longer exists.
    useDocumentsStore.getState().syncPathChange(from, result.path);
    invalidateChapters();
    set((state) => ({ selectedPath: null, mutationEpoch: state.mutationEpoch + 1 }));
    await get().load(projectId);
    set({ selectedPath: result.path });
    return true;
  },

  move: async (from, targetFolder, operationId) => {
    const projectId = get().projectId;
    if (!projectId) return false;
    const name = from.split('/').pop() ?? from;
    const to = targetFolder ? `${targetFolder}/${name}` : name;
    if (to === from) return false;
    return get().rename(from, to, operationId);
  },

  createNote: async (path, content) => {
    const projectId = get().projectId;
    if (!projectId) return false;
    const result = await createNote(projectId, path, content, `note-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);
    if (result.kind === 'target-exists') {
      set({ lastError: '同名文稿已经存在' });
      return false;
    }
    if (result.kind !== 'ok') {
      set({ lastError: reason(result) });
      return false;
    }
    await get().load(projectId);
    set({ selectedPath: path });
    return true;
  },

  addFolder: async (path) => {
    const projectId = get().projectId;
    if (!projectId) return false;
    const result = await createFolder(projectId, path);
    if (result.kind !== 'ok') {
      set({ lastError: reason(result) });
      return false;
    }
    await get().load(projectId);
    return true;
  },

  runImport: async (projectId, batchId, items) => {
    const result = await importBatch(projectId, batchId, items);
    if (result.kind !== 'ok') {
      if (get().projectId === projectId) set({ lastError: reason(result) });
      return result;
    }
    // Per-item outcomes stay visible: "3 of 5" is not an answer the author can act on.
    // The explicit project id also lets the Composer avoid registering an import in
    // whichever tree happened to be active after a quick project switch.
    if (get().projectId === projectId) {
      set({ imported: result.items });
      await get().load(projectId);
    }
    return result;
  },

  runExport: async (selector) => {
    const projectId = get().projectId;
    if (!projectId) return [];
    const result = await exportBatch(projectId, selector);
    if (result.kind !== 'ok') {
      set({ lastError: reason(result) });
      return [];
    }
    set({ exported: result.items });
    if (result.truncated) set({ lastError: '导出内容超过单次上限，已按项标注' });
    return result.items;
  },

  runSearch: async (needle) => {
    const mine = ++searchGeneration;
    const projectId = get().projectId;
    const query = needle.trim();
    if (!projectId || !query) {
      set({ search: { status: 'idle', query: '', hits: [], detail: '' } });
      return;
    }
    set({ search: { status: 'loading', query, hits: [], detail: '' } });
    const result = await searchNotes(projectId, query);
    if (mine !== searchGeneration || get().projectId !== projectId) return;
    if (result.kind !== 'ok') {
      set({
        search: {
          status: 'failed',
          query,
          hits: [],
          detail: result.kind === 'unauthorized' ? '需要登录' : result.detail,
        },
      });
      return;
    }
    // One line per hit, the way the endpoint groups them.
    set({
      search: {
        status: 'ready',
        query,
        hits: result.hits.flatMap((hit) =>
          hit.matches.map((match) => ({
            path: hit.path,
            name: hit.name,
            context: match.context,
            plainSnippet: match.plain_snippet,
            highlights: match.highlights,
            line: match.line_number,
          })),
        ),
        detail: '',
      },
    });
  },

  clearSearch: () => set({ search: { status: 'idle', query: '', hits: [], detail: '' } }),

  forget: (projectId) => {
    // Switching projects must not leave the previous project's tree on screen, even
    // briefly: its paths mean nothing here.
    if (get().projectId !== projectId) return;
    loadGeneration += 1;
    searchGeneration += 1;
    set({
      status: 'idle',
      tree: null,
      trash: [],
      selectedPath: null,
      expanded: [],
      filter: '',
      confirmation: null,
      imported: [],
      exported: [],
      search: { status: 'idle', query: '', hits: [], detail: '' },
      projectId: null,
    });
  },
};
});
