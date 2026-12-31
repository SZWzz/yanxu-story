import { useCallback, useEffect, useRef, useState } from 'react';
import { useAgentStore, type AgentContextSelection } from '../../../state/agent';
import { usePlotNavigation } from '../../plotNavigation';
import { canUseChapterTask, type IdeaOrigin, type TaskTarget } from '../chapterTask';
import type { CreativeTeam } from '../../../state/creativeTeam';
import { useQuotedPassagesStore } from '../../../state/quotedPassages';
import type { ComposerTarget } from '../composerSupport';
import { AGENT_WORKFLOW_PRESETS } from '../workflowPresets';

type Prefill = { text: string; creativeTeam?: CreativeTeam; chapterId?: string; blueprintTarget?: ComposerTarget | null; chapterTask?: TaskTarget };

/** The home draft belongs to the project until the first session can take it. */
export function useComposerDraft(
  projectId: string,
  sessionId: string | null,
  setTargetSelection: (target: ComposerTarget | null, origin?: IdeaOrigin) => void,
  setWritePolicy: (policy: AgentContextSelection['writePolicy']) => void,
) {
  const unboundDraft = useAgentStore(state => state.homeDrafts[projectId] ?? '');
  const sessionDraft = useAgentStore(state => sessionId ? state.drafts[sessionId] ?? '' : '');
  const setDraft = useAgentStore(state => state.setDraft);
  const composerRequest = useAgentStore(state => state.composerRequest);
  const quoteFocusToken = useQuotedPassagesStore(state => state.focusToken);
  const [prefillToken, setPrefillToken] = useState(0);
  const [creativeTeam, setCreativeTeam] = useState<CreativeTeam>({ mode: 'auto' });
  const [invitedChapter, setInvitedChapter] = useState<string | null>(null);
  const applyTeam = useCallback((team?: CreativeTeam, target?: ComposerTarget | null) => {
    setCreativeTeam(team ?? { mode: 'auto' });
    setInvitedChapter(team?.independent_branches ? target?.id ?? null : null);
  }, []);
  const [pending, setPending] = useState<Prefill | null>(null);
  const [taskBlocked, setTaskBlocked] = useState(false);
  const unboundSessionId = useRef<string | null>(null);
  const creatingUnboundSessionRef = useRef(false);
  const [creatingUnboundSession, setCreating] = useState(false);

  function setCreatingUnboundSession(value: boolean) {
    creatingUnboundSessionRef.current = value;
    setCreating(value);
  }

  const setUnboundDraft = useCallback((text: string) => {
    useAgentStore.setState(state => ({ homeDrafts: { ...state.homeDrafts, [projectId]: text } }));
  }, [projectId]);

  const changeDraft = useCallback((text: string) => {
    if (sessionId) setDraft(sessionId, text);
    else setUnboundDraft(text);
  }, [sessionId, setDraft, setUnboundDraft]);

  const currentDraft = useCallback(() => {
    const state = useAgentStore.getState();
    return (sessionId ? state.drafts[sessionId] : state.homeDrafts[projectId]) ?? '';
  }, [projectId, sessionId]);

  useEffect(() => {
    setPending(null);
    setTaskBlocked(false);
    applyTeam();
    unboundSessionId.current = null;
  }, [projectId, sessionId, applyTeam]);

  useEffect(() => {
    if (!sessionId || !unboundDraft || currentDraft().trim()) return;
    if (useAgentStore.getState().composerRequest?.chapterTask) return;
    setDraft(sessionId, unboundDraft);
    setUnboundDraft('');
  }, [sessionId, unboundDraft, currentDraft, setDraft, setUnboundDraft]);

  useEffect(() => {
    if (quoteFocusToken > 0) setPrefillToken(value => value + 1);
  }, [quoteFocusToken]);

  const applyTask = useCallback((task: TaskTarget, text: string) => {
    setPending(null);
    if (!sessionId || task.projectId !== projectId || !canUseChapterTask(projectId, task.chapterId, sessionId)) {
      setTaskBlocked(true);
      return;
    }
    if (task.planPlot && task.chapterId) {
      usePlotNavigation.getState().attach({ projectId, sessionId, chapterId: task.chapterId, chapterTitle: task.title });
    }
    useAgentStore.getState().setWorkflow(task.planPlot && task.chapterId ? 'continue_chapter' : '');
    setTargetSelection(task.chapterId ? { kind: 'chapter', id: task.chapterId, label: task.title } : null, task.origin);
    if (task.readOnly) setWritePolicy('no_write');
    else if (task.candidateOnly) setWritePolicy('candidate_only');
    applyTeam();
    changeDraft(text);
    setPrefillToken(value => value + 1);
  }, [sessionId, projectId, setTargetSelection, setWritePolicy, applyTeam, changeDraft]);

  // A newer direct prefill retires any older append/replace choice. Neither
  // path submits a message or takes the author out of the current session.
  useEffect(() => {
    if (!composerRequest || useAgentStore.getState().composerRequest !== composerRequest) return;
    // The previous composer may still be mounted while the shell selects this task.
    if (composerRequest.chapterTask && composerRequest.targetSessionId !== sessionId) return;
    useAgentStore.getState().clearComposerRequest();
    setTaskBlocked(false);
    if (composerRequest.targetSessionId !== undefined && composerRequest.targetSessionId !== sessionId) return;
    if (composerRequest.chapterTask) {
      if (composerRequest.chapterTask.projectId !== projectId) return;
      if (currentDraft().trim()) setPending({ text: composerRequest.text, chapterTask: composerRequest.chapterTask });
      else applyTask(composerRequest.chapterTask, composerRequest.text);
      return;
    }
    if (composerRequest.blueprintTarget) {
      // The workspace already staged the text. Never replay it into a newer draft.
      const { projectId: origin, chapter } = composerRequest.blueprintTarget;
      if (origin !== projectId) return;
      const target: ComposerTarget | null = chapter ? { kind: 'chapter', id: chapter.id, label: chapter.title } : null;
      if (composerRequest.preserveDraft) {
        setPending({ text: composerRequest.text, blueprintTarget: target, creativeTeam: composerRequest.creativeTeam });
        return;
      }
      if (currentDraft() !== composerRequest.text) return;
      setPending(null);
      setTargetSelection(target);
      applyTeam(composerRequest.creativeTeam, target);
      setPrefillToken(value => value + 1);
      return;
    }
    if (composerRequest.preserveDraft && currentDraft().trim()) {
      setPending({ text: composerRequest.text });
      return;
    }
    setPending(null);
    applyTeam();
    changeDraft(composerRequest.text);
    if (!composerRequest.preserveDraft) setPrefillToken(value => value + 1);
  }, [composerRequest, projectId, sessionId, currentDraft, changeDraft, setTargetSelection, applyTeam, applyTask]);

  function applyPrefill({ text, chapterId, blueprintTarget, chapterTask, creativeTeam: incoming }: Prefill, append: boolean) {
    if (chapterTask) return applyTask(chapterTask, append ? currentDraft() + '\n\n' + text : text);
    applyTeam(incoming, blueprintTarget);
    if (blueprintTarget !== undefined) {
      setTargetSelection(blueprintTarget);
      append = false;
    }
    if (chapterId) {
      setTargetSelection({ kind: 'chapter', id: chapterId, label: '所选章节' });
      useAgentStore.getState().setAuthorWorkflowSource(null, projectId, sessionId);
      useAgentStore.getState().setWorkflow('continue_chapter');
    }
    changeDraft(append ? currentDraft() + '\n\n' + text : text);
    setPending(null);
    setPrefillToken(value => value + 1);
  }

  function requestGuideDraft(chapterId: string) {
    const suggestion = { chapterId, text: AGENT_WORKFLOW_PRESETS[0].prompt };
    if (currentDraft().trim()) setPending(suggestion);
    else applyPrefill(suggestion, false);
  }

  return {
    draft: sessionId ? sessionDraft : unboundDraft,
    changeDraft, setDraft, setUnboundDraft, unboundSessionId,
    creatingUnboundSession, creatingUnboundSessionRef, setCreatingUnboundSession,
    prefillToken, requestGuideDraft, creativeTeam, setCreativeTeam, invitedChapter, resetCreativeTeam: applyTeam,
    safePrefill: pending !== null,
    taskTitle: pending?.chapterTask?.title, taskBlocked,
    replacingMaterial: pending?.blueprintTarget !== undefined || (!!pending?.chapterTask && /以下是我选的素材，保留原意。/.test(sessionDraft)),
    acceptSafePrefill: (append: boolean) => { if (pending) applyPrefill(pending, append); },
    dismissSafePrefill: () => setPending(null),
  };
}
