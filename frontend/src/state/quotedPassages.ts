import { create } from 'zustand';
import type { SelectionContext } from './documents';

export const MAX_QUOTED_PASSAGES = 12;

export interface QuotedPassage {
  id: string;
  documentId: string;
  path: string;
  fingerprint: string | null;
  dirty: boolean;
  start: number;
  end: number;
  text: string;
  characters: number;
}

/** Keep the context preview and the submitted request bound to the same passages. */
export function passageContext(selection: SelectionContext | null, passages?: readonly QuotedPassage[]) {
  return {
    ...(selection ? { selection: {
      document_id: selection.documentId,
      path: selection.path,
      fingerprint: selection.fingerprint,
      dirty: selection.dirty,
      start: selection.start,
      end: selection.end,
      text: selection.text,
    } } : {}),
    ...(passages?.length ? { quoted_passages: passages.map((item) => ({
      document_id: item.documentId,
      path: item.path,
      ...(item.fingerprint ? { fingerprint: item.fingerprint } : {}),
      start: item.start,
      end: item.end,
      text: item.text,
    })) } : {}),
  };
}

export type AddQuotedPassageResult =
  | { added: true; passage: QuotedPassage }
  | { added: false; reason: 'empty' | 'duplicate' | 'limit' };

interface QuotedPassagesState {
  owner: { projectId: string; sessionId: string | null } | null;
  parked: Record<string, QuotedPassage[]>;
  selectScope: (projectId: string, sessionId: string | null) => void;
  bindHomeQuotes: (projectId: string, sessionId: string) => void;
  hasQuotes: (projectId: string, sessionId: string) => boolean;
  passages: QuotedPassage[];
  focusToken: number;
  pendingWorkflow: 'rewrite_selection' | null;
  addPassage: (input: Omit<QuotedPassage, 'id'>) => AddQuotedPassageResult;
  quoteForRewrite: (input: Omit<QuotedPassage, 'id'>) => QuotedPassage | null;
  removePassage: (id: string) => void;
  clearPassages: () => void;
  restorePassages: (items: readonly QuotedPassage[], projectId?: string, sessionId?: string | null) => void;
  consumePendingWorkflow: () => 'rewrite_selection' | null;
  reset: () => void;
}

let quoteSequence = 0;

function makePassage(input: Omit<QuotedPassage, 'id'>): QuotedPassage {
  quoteSequence += 1;
  return {
    id: `quote-${quoteSequence}`,
    documentId: input.documentId,
    path: input.path,
    fingerprint: input.fingerprint,
    dirty: input.dirty,
    start: input.start,
    end: input.end,
    text: input.text,
    characters: input.characters,
  };
}

export const useQuotedPassagesStore = create<QuotedPassagesState>()((set, get) => ({
  owner: null,
  parked: {},
  // Only an explicit new conversation can take a passage selected before the first task.
  bindHomeQuotes: (projectId, sessionId) => set(state => {
    if (state.owner?.projectId !== projectId || state.owner.sessionId !== null ||
        !state.passages.length || !sessionId || state.parked[sessionId]?.length) return state;
    return { owner: { projectId, sessionId } };
  }),
  selectScope: (projectId, sessionId) => set(state => {
    const owner = { projectId, sessionId };
    if (!state.owner) return { owner };
    if (state.owner.projectId !== projectId) return { owner, parked: {}, passages: [], pendingWorkflow: null, focusToken: 0 };
    if (state.owner.sessionId === sessionId) return state;
    const parked = { ...state.parked };
    if (state.passages.length) parked[state.owner.sessionId ?? ''] = state.passages;
    const passages = parked[sessionId ?? ''] ?? [];
    delete parked[sessionId ?? ''];
    return { owner, parked, passages, pendingWorkflow: null, focusToken: 0 };
  }),
  hasQuotes: (projectId, sessionId) => {
    const { owner, passages, parked } = get();
    return owner?.projectId === projectId && !!(sessionId === owner.sessionId ? passages : parked[sessionId])?.length;
  },
  passages: [],
  focusToken: 0,
  pendingWorkflow: null,

  addPassage: (input) => {
    if (!input.text.trim()) return { added: false, reason: 'empty' };
    const state = get();
    const duplicate = state.passages.some(
      (item) =>
        item.documentId === input.documentId &&
        item.start === input.start &&
        item.end === input.end &&
        item.text === input.text,
    );
    if (duplicate) {
      set({ focusToken: state.focusToken + 1 });
      return { added: false, reason: 'duplicate' };
    }
    if (state.passages.length >= MAX_QUOTED_PASSAGES) {
      return { added: false, reason: 'limit' };
    }
    const passage = makePassage(input);
    set({
      passages: [...state.passages, passage],
      focusToken: state.focusToken + 1,
    });
    return { added: true, passage };
  },

  quoteForRewrite: (input) => {
    if (!input.text.trim()) return null;
    const passage = makePassage(input);
    set((state) => ({
      passages: [passage],
      pendingWorkflow: 'rewrite_selection',
      focusToken: state.focusToken + 1,
    }));
    return passage;
  },

  removePassage: (id) =>
    set((state) => ({
      passages: state.passages.filter((item) => item.id !== id),
    })),

  clearPassages: () =>
    set((state) => (state.passages.length === 0 && state.pendingWorkflow === null ? state : {
      passages: [],
      pendingWorkflow: null,
    })),

  restorePassages: (items, projectId, sessionId) => {
    if (items.length === 0) return;
    set((state) => {
      if (projectId && state.owner && projectId !== state.owner.projectId) return state;
      if (state.owner && sessionId !== undefined && state.owner.sessionId !== sessionId) {
        const key = sessionId ?? '';
        return state.parked[key]?.length ? state : { parked: { ...state.parked, [key]: items.slice(0, MAX_QUOTED_PASSAGES) } };
      }
      if (state.passages.length > 0) return state;
      return {
        passages: items.slice(0, MAX_QUOTED_PASSAGES).map((item) => ({ ...item })),
      };
    });
  },

  consumePendingWorkflow: () => {
    const workflow = get().pendingWorkflow;
    if (workflow !== null) set({ pendingWorkflow: null });
    return workflow;
  },

  reset: () => set({ owner: null, parked: {}, passages: [], focusToken: 0, pendingWorkflow: null }),
}));
