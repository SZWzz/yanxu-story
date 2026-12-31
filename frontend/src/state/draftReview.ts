import { create } from 'zustand';

export interface DraftTarget {
  projectId: string;
  sessionId: string;
  turnId: string;
  artifactId: string;
  onOpenCandidate?: (candidateId: string) => void;
}

interface DraftReviewState {
  selected: DraftTarget | null;
  active: boolean;
  openDraft: (target: DraftTarget) => void;
  closeDraft: () => void;
}

/** The dock follows the artifact through revisions. A receipt never opens it by itself. */
export const useDraftReviewStore = create<DraftReviewState>((set) => ({
  selected: null,
  active: false,
  openDraft: (target) => set({ selected: { ...target }, active: true }),
  closeDraft: () => set({ selected: null, active: false }),
}));
