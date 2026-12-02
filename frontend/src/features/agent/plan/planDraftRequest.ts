import { create } from 'zustand';

// A command can create its first session before that session's panel mounts.
// Keep only the navigation intent, scoped to the target project and session.
export const usePlanDraftRequest = create<{
  target: { projectId: string; sessionId: string } | null;
}>(() => ({ target: null }));

export function requestPlanDraft(projectId: string, sessionId: string) {
  usePlanDraftRequest.setState({ target: { projectId, sessionId } });
}
