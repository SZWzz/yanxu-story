import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject, type SetStateAction } from 'react';
import type { AgentContextSuggestion } from '../../services/agent';
import { useAgentStore, type AgentContextSelection } from '../../state/agent';
import { workflowSourceFor } from '../../state/authorWorkflowSources';
import { useDocumentsStore } from '../../state/documents';
import { useQuotedPassagesStore } from '../../state/quotedPassages';
import { usePlotNavigation } from '../plotNavigation';
import type { ComposerTarget } from './composerSupport';

export type IdeaOrigin = { text: string } & ({ kind: 'idea' | 'home' } | { kind: 'answer'; sessionId: string });
export const BOOK_SECTION_LABELS = {
  premise: '创作前提', synopsis: '故事梗概', themes: '主题', notes: '作者备注',
  structure: '整体结构', style: '文风', reference: '参考作品',
} as const;
export type BookSelection = {
  sections: readonly string[];
  character_ids: readonly string[];
  base_revision_id: string | null;
};
export interface TaskMetadata {
  origin?: IdeaOrigin;
  bookSelection?: BookSelection;
  voiceTarget?: string;
  /** Display only. The request binds the stable character ID. */
  voiceName?: string;
}
type TaskRequest = TaskMetadata & {
  planPlot?: boolean; title: string; text: string; readOnly?: boolean; candidateOnly?: boolean; replaceOnly?: boolean;
};
export type TaskTarget = Omit<TaskRequest, 'text'> & { projectId: string; chapterId: string | null };
export interface DraftTarget extends TaskMetadata {
  projectId: string;
  target?: ComposerTarget | null;
  writePolicy?: AgentContextSelection['writePolicy'];
  references?: AgentContextSuggestion[];
}
const noReferences: AgentContextSuggestion[] = [];

function useQuoteScope(projectId: string, sessionId: string | null) {
  useLayoutEffect(() => {
    useQuotedPassagesStore.getState().selectScope(projectId, sessionId);
  }, [projectId, sessionId]);
}
export type OpenChapterTask = (request: TaskRequest & { chapterId: string }) => void;
export type ContinueChapter = (chapter: { chapterId: string; title: string }) => void;
export type OpenBookTask = (request: TaskRequest) => void;

/** Keep the target and the one-message limit with the draft through task switches. */
export function useComposerTarget(projectId: string, sessionId: string | null) {
  useQuoteScope(projectId, sessionId);
  const key = sessionId ?? 'home:' + projectId;
  const entry = useAgentStore(state => state.composerTargets[key]);
  const scope = entry?.projectId === projectId ? entry : null;
  const update = useCallback((patch: Partial<DraftTarget>) => {
    useAgentStore.setState(state => {
      const previous = state.composerTargets[key];
      const value = { ...(previous?.projectId === projectId ? previous : { projectId }), ...patch };
      return { composerTargets: { ...state.composerTargets, [key]: value } };
    });
  }, [key, projectId]);
  const setTargetSelection = useCallback((target: ComposerTarget | null, task?: TaskMetadata) => {
    const { origin, bookSelection, voiceTarget, voiceName } = task ?? {};
    const previous = useAgentStore.getState().composerTargets[key];
    const prior = previous?.projectId === projectId ? previous : undefined;
    // If the scoped prompt stays in the editor after a target change, it may only be discussed.
    update({ target, origin, bookSelection, voiceTarget, voiceName,
      ...(bookSelection || voiceTarget ? { writePolicy: prior?.writePolicy === 'no_write' || prior?.writePolicy === 'no_candidate'
        ? 'no_write' : 'candidate_only' } : prior?.bookSelection || prior?.voiceTarget ? { writePolicy: 'no_write' } : {}),
    });
  }, [key, projectId, update]);
  const setWritePolicy = useCallback((writePolicy: AgentContextSelection['writePolicy']) => update({ writePolicy }), [update]);
  const setSelectedReferences = useCallback((value: SetStateAction<AgentContextSuggestion[]>) => {
    const current = useAgentStore.getState().composerTargets[key];
    const before = current?.projectId === projectId ? current.references : undefined;
    update({ references: typeof value === 'function' ? value(before ?? []) : value });
  }, [key, projectId, update]);
  return { targetSelection: scope?.target ?? null, setTargetSelection, bookSelection: scope?.bookSelection,
    voiceTarget: scope?.voiceTarget, voiceName: scope?.voiceName,
    writePolicy: scope?.writePolicy, setWritePolicy,
    selectedReferences: scope?.references ?? noReferences, setSelectedReferences, origin: scope?.origin } as const;
}

/** A saved source or a pending submission owns its session, including when hidden. */
export function canUseChapterTask(projectId: string, chapterId: string | null, sessionId: string, resume = false) {
  const agent = useAgentStore.getState();
  const session = agent.sessions.find(row => row.id === sessionId);
  const plot = usePlotNavigation.getState().attachment;
  const entry = agent.composerTargets[sessionId];
  const target = entry?.projectId === projectId ? entry.target : null;
  if (agent.projectId !== projectId || session?.project_id !== projectId || session.archived ||
      session.chapter_id !== chapterId || (target && (target.kind !== 'chapter' || target.id !== chapterId))) return false;
  const attachment = plot?.projectId === projectId && plot.sessionId === sessionId ? plot : null;
  const source = workflowSourceFor(agent, projectId, sessionId);
  const pending = agent.pending[sessionId];
  // Viewing the target task does not consume the request it already owns.
  if (resume) return (!pending || (pending.projectId === projectId && pending.context.chapter_id === chapterId))
    && (!source || source.chapter_id === chapterId) && (!attachment || attachment.chapterId === chapterId);
  return !pending && !agent.submitting[sessionId] && !agent.optimisticMessages[sessionId] && !source && !attachment
    && !(entry?.projectId === projectId && entry.references?.length)
    && !useQuotedPassagesStore.getState().hasQuotes(projectId, sessionId);
}

export function useOpenChapterTask({
  projectId, activeTabId, navigationEpoch, requireProject, withMaterialGuard, selectSessionTab, enterWorkspace, openInDock,
}: {
  projectId: string; activeTabId: string | null; navigationEpoch: RefObject<number>;
  requireProject: () => boolean;
  withMaterialGuard: (reason: 'switch-workspace', action: () => void) => void;
  selectSessionTab: (id: string) => void;
  enterWorkspace: (section: 'task') => void;
  openInDock: (view: 'plot') => void;
}) {
  // A maximized manuscript can attach quotes while the composer is unmounted.
  useQuoteScope(projectId, activeTabId);
  const [notice, setNotice] = useState<string | null>(null);
  const creating = useRef<{ key: string; result: Promise<string | null> } | null>(null);
  const current = useRef<symbol | null>(null);
  useEffect(() => {
    setNotice(null);
    return () => { current.current = null; creating.current = null; };
  }, [projectId, activeTabId]);

  const openTask = useCallback(({ text, ...target }: TaskRequest & { chapterId: string | null }, resume = false) => {
    if (!requireProject()) return;
    // Snapshot before either the material guard or session creation can yield.
    if (target.bookSelection) {
      const { sections, character_ids, base_revision_id } = target.bookSelection;
      target.bookSelection = { sections: [...sections], character_ids: [...character_ids], base_revision_id };
    }
    withMaterialGuard('switch-workspace', async () => {
      const agent = useAgentStore.getState();
      if (agent.projectId && agent.projectId !== projectId) return;
      const { chapterId, title } = target;
      const epoch = navigationEpoch.current;
      const token = current.current = Symbol();
      const documentId = useDocumentsStore.getState().activeDocumentId;
      setNotice(null);
      const eligible = (id: string) => canUseChapterTask(projectId, chapterId, id, resume);
      let id = activeTabId && eligible(activeTabId) ? activeTabId
        : chapterId ? agent.sessions.find(row => row.chapter_id === chapterId && eligible(row.id))?.id : undefined;
      if (!id) {
        const key = JSON.stringify([projectId, chapterId]);
        if (creating.current?.key !== key) {
          creating.current = { key, result: agent.createSession(projectId, chapterId ? (resume ? '创作《' : '讨论《') + title + '》' : title, chapterId) };
        }
        const pending = creating.current;
        id = await pending.result.catch(() => null) ?? undefined;
        if (creating.current === pending) creating.current = null;
        if (current.current !== token || navigationEpoch.current !== epoch ||
            useAgentStore.getState().generation !== agent.generation ||
            useDocumentsStore.getState().activeDocumentId !== documentId) return;
      }
      if (!id || !eligible(id)) {
        setNotice('未能打开《' + title + '》的任务。原输入已保留，请稍后重试。');
        return;
      }
      if (resume && chapterId) {
        // Resume never stages a prompt or replaces a draft, even on a double click.
        const sessionId = id;
        useAgentStore.setState(state => {
          const entry = state.composerTargets[sessionId];
          const draft = entry?.projectId === projectId ? entry : undefined;
          return { composerTargets: { ...state.composerTargets, [sessionId]: {
            ...draft, projectId, target: { kind: 'chapter', id: chapterId, label: title },
          } } };
        });
        usePlotNavigation.getState().focus({ projectId, sessionId, chapterId, graphId: '' });
      } else {
        agent.prefillComposer(text, { targetSessionId: id, chapterTask: { projectId, ...target } });
      }
      selectSessionTab(id);
      enterWorkspace('task');
      if (resume) openInDock('plot');
    });
  }, [projectId, activeTabId, navigationEpoch, requireProject, withMaterialGuard, selectSessionTab, enterWorkspace, openInDock]);
  const continueChapter = useCallback<ContinueChapter>(chapter => openTask({ ...chapter, text: '' }, true), [openTask]);
  const openBookTask = useCallback<OpenBookTask>(request => openTask({ ...request, chapterId: null }), [openTask]);
  const openChapterTask: OpenChapterTask = openTask;
  return { openChapterTask, openBookTask, continueChapter, chapterTaskNotice: notice, dismissChapterTaskNotice: () => setNotice(null) };
}
