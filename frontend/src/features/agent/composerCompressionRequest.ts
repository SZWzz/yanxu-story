import { create } from 'zustand';

// Decouples Timeline error cards from ComposerCompressionDialog without prop drilling.
export const useCompressionDialogRequest = create<{ token: number; projectId: string; sessionId: string | null }>(() => ({
  token: 0,
  projectId: '',
  sessionId: null,
}));

export function requestCompressionDialog(projectId: string, sessionId: string | null) {
  useCompressionDialogRequest.setState((state) => ({
    token: state.token + 1,
    projectId,
    sessionId,
  }));
}
