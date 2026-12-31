import { create } from 'zustand';
import type { AppLinkTarget } from '../domain/appLinks';

export type CreativeHandoff = { projectId: string } & (
  | { kind: 'idea'; text: string; sessionId: string; locateOnly?: boolean }
  | { kind: 'chapterIdea'; chapterId: string; text: string }
  | { kind: 'stage'; chapterId: string; text: string; source: string }
  | { kind: 'comparison'; chapterId: string; sandboxId: string }
);

// Only the selected words travel between surfaces. No draft, graph or message is written here.
export const useCreativeHandoff = create<{ pending: CreativeHandoff | null }>(() => ({ pending: null }));

export function openCreativeHandoff(request: CreativeHandoff, navigate?: (target: AppLinkTarget) => void) {
  useCreativeHandoff.setState({ pending: request });
  navigate?.(request.kind === 'idea' ? { kind: 'blueprint-book' }
    : { kind: 'blueprint-chapter', chapterId: request.chapterId, tab: 'plan' });
}

export function clearCreativeHandoff(request: CreativeHandoff) {
  if (useCreativeHandoff.getState().pending === request) useCreativeHandoff.setState({ pending: null });
}
