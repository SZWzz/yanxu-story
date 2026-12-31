import { createContext, useContext } from 'react';

import type { AppLinkTarget } from '../../domain/appLinks';
import type { ContinueChapter, OpenBookTask, OpenChapterTask } from '../agent/chapterTask';

export type ChapterStage = 'drafting' | 'continuity' | 'review';

export interface ChapterNavigation {
  projectId: string;
  sessionId: string | null;
  task: OpenChapterTask;
  continueChapter?: ContinueChapter;
  home?: () => void;
  openBookTask?: OpenBookTask;
  open: (target: AppLinkTarget) => void;
  workflow: (chapterId: string, stage: ChapterStage) => void;
  document: (path: string) => void;
}

// The shell owns navigation and unsent input. Results in any dock use the same actions.
export const ChapterActions = createContext<ChapterNavigation | null>(null);

export function useChapterActions() {
  return useContext(ChapterActions);
}
