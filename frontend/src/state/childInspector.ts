import { create } from 'zustand';
import type { AgentChildRunView } from '../domain/agentStream';

export interface SelectedChildRunTarget {
  projectId: string;
  sessionId: string;
  turnId: string;
  childRunId: string;
}

interface ChildDraft {
  text: string;
  requestId?: string;
  sending?: boolean;
  error?: string;
}

export function childTargetKey(target: SelectedChildRunTarget) {
  return JSON.stringify([target.projectId, target.sessionId, target.turnId, target.childRunId]);
}

interface ChildInspectorState {
  active: boolean;
  selected: SelectedChildRunTarget | null;
  snapshot: AgentChildRunView[];
  drafts: Record<string, ChildDraft>;
  setDraft: (key: string, draft: ChildDraft | null) => void;
  openChild: (target: SelectedChildRunTarget, snapshot?: AgentChildRunView[]) => void;
  closeChild: () => void;
  toggleChild: (target: SelectedChildRunTarget) => void;
}

export const useChildInspectorStore = create<ChildInspectorState>((set) => ({
  active: false,
  selected: null,
  snapshot: [],
  drafts: {},
  setDraft: (key, draft) => set((state) => {
    const drafts = { ...state.drafts };
    delete drafts[key];
    if (draft?.text) drafts[key] = draft;
    return { drafts: Object.fromEntries(Object.entries(drafts).slice(-36)) };
  }),
  openChild: (target, snapshot = []) => set({ active: true, selected: target, snapshot }),
  closeChild: () => set({ active: false, selected: null, snapshot: [] }),
  toggleChild: (target) =>
    set((state) => {
      const current = state.selected;
      if (
        state.active && current
        && childTargetKey(current) === childTargetKey(target)
      ) {
        return { active: false, selected: null, snapshot: [] };
      }
      return { active: true, selected: target, snapshot: [] };
    }),
}));
