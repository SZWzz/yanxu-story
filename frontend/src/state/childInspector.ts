import { create } from 'zustand';

export interface SelectedChildRunTarget {
  projectId: string;
  sessionId: string;
  turnId: string;
  childRunId: string;
}

interface ChildInspectorState {
  selected: SelectedChildRunTarget | null;
  openChild: (target: SelectedChildRunTarget) => void;
  closeChild: () => void;
  toggleChild: (target: SelectedChildRunTarget) => void;
}

export const useChildInspectorStore = create<ChildInspectorState>((set) => ({
  selected: null,
  openChild: (target) => set({ selected: target }),
  closeChild: () => set({ selected: null }),
  toggleChild: (target) =>
    set((state) => {
      const current = state.selected;
      if (
        current
        && current.projectId === target.projectId
        && current.sessionId === target.sessionId
        && current.childRunId === target.childRunId
      ) {
        return { selected: null };
      }
      return { selected: target };
    }),
}));
