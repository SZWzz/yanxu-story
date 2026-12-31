import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { PromptBar } from '../../components/ui/PromptBar';
import { usePlotAttachment, usePlotNavigation, type PlotRef } from '../plotNavigation';
import { flushPlotForPrompt } from '../plot/flush';
import { focusPlotDraft } from './plotDraftFocus';
import { ComposerCompressionDialog } from './ComposerCompressionDialog';
import { useCompressionDialogRequest } from './composerCompressionRequest';
import { QuotedPassagesBar } from './QuotedPassagesBar';
import { ComposerFooter } from './ComposerFooter';
import { CreativeTeamPicker, useTeamInvitation } from './CreativeTeamPicker';
import { hasCreativeTeamIntent } from '../../state/creativeTeam';
import { Button } from '../../components/ui/Button';
import { InlineNotice } from '../../components/ui/InlineNotice';
import { AuthorizationModeControl } from './AuthorizationModeControl';
import { modelSummaryOf } from './modelSummary';
import { useModelCatalogPrefetch } from './useModelCatalogPrefetch';
import { KnowledgeScopePicker } from './KnowledgeScopePicker';
import { ChapterTaskPanelGate as ChapterTaskPanel } from './ChapterTaskPanelGate';
import { requestPlanDraft } from './plan/planDraftRequest';
import type { SelectionContext } from '../../state/documents';
import { passageContext, useQuotedPassagesStore } from '../../state/quotedPassages';
import { useTreeStore } from '../../state/tree';
import { messageWritePolicy, useAgentStore, type AgentContextSelection, type SubmitOutcome } from '../../state/agent';
import { sourceWorkflow, workflowSourceFor } from '../../state/authorWorkflowSources';
import { useChatDefaultsStore } from '../../state/chatDefaults';
import { useSettingsStore } from '../../state/settings';
import type { AuthorizationMode } from '../../services/agent';
import { cn } from '../../lib/utils';
import { CreationGuidance } from '../creation-guidance/CreationGuidance';
import { IdeaReturn } from '../creation-guidance/IdeaStarter';
import { CREATION_START_PROMPT } from '../creation-guidance/service';
import {
  cancelAgentContextCompression,
  confirmAgentContextCompression,
  createAgentContextCompression,
  fetchAgentContextCompression,
  fetchLatestAgentContextCompression,
  previewAgentContext,
  uploadAgentSkillArchive,
  type AgentContextCompressionOperation,
  type AgentContextCompressionResult,
  type AgentSkillDescriptor,
  type AgentSkillArchiveAttachment,
  type AgentContextSuggestion,
} from '../../services/agent';
import type { ComposerAutocompleteItem } from '../../components/ui/ComposerAutocomplete';
import { useComposerAutocomplete } from './composer/useComposerAutocomplete';
import { useComposerDraft } from './composer/useComposerDraft';
import { useComposerTarget } from './chapterTask';
import { projectContextUsage } from '../../domain/contextUsage';
import { DOCUMENT_IMPORT_MAX_ITEMS, DOCUMENT_IMPORT_MAX_ITEM_BYTES } from '../../services/documents';
import {
  CONTEXT_KIND_LABELS, IMPORT_STATUS_LABELS, LazyModelPickerDialog,
  MAX_SELECTED_SKILLS,
  NOOP_OPEN_DOCUMENT, NOOP_SESSION_CREATED, WORKFLOWS,
  newContextCompressionId, nextImportBatchId, type ComposerImportFeedback, type ComposerProps,
  type ReferencePreviewState,
} from './composerSupport';

export function Composer({
  projectId,
  sessionId,
  onOpenSettings,
  onOpenDocument,
  onOpenBlueprint,
  onOpenGuideBlueprint,
  onOpenGuideMaterials,
  onSessionCreated,
  browsedChapterId = null,
  onSelectTask,
  onBeforeSubmit,
  onOpenGoal,
}: ComposerProps) {
  const settingsStatus = useSettingsStore((state) => state.status);
  const settings = useSettingsStore((state) => state.settings);
  const saveModelSettingsPatch = useSettingsStore((state) => state.save);
  const modelSettingsSaving = useSettingsStore((state) => state.saving);
  const chapterModelSummary = useMemo(() => modelSummaryOf(settingsStatus, settings), [settingsStatus, settings]);
  const contextProjection = useAgentStore((state) =>
    sessionId ? state.streams[sessionId]?.projection : undefined,
  );
  const [modelPickerAnchor, setModelPickerAnchor] = useState<HTMLButtonElement | null>(null);
  const modelPickerOpen = modelPickerAnchor !== null;
  const modelPickerAvailable = settingsStatus === 'ready'
    && settings !== null
    && settings.status !== 'offline'
    && settings.model.trim() !== '';
  useModelCatalogPrefetch(projectId, settingsStatus, settings);
  const openModelPicker = useCallback((trigger: HTMLButtonElement) => {
    if (!modelPickerAvailable) {
      onOpenSettings();
      return;
    }
    setModelPickerAnchor(trigger);
  }, [modelPickerAvailable, onOpenSettings]);
  const closeModelPicker = useCallback(() => setModelPickerAnchor(null), []);
  const applyModelSelection = useCallback(async (model: string, reasoningEffort?: string) => {
    const outcome = await saveModelSettingsPatch({
      model,
      ...(reasoningEffort === undefined ? {} : { reasoningEffort }),
    });
    if (outcome === 'ok') return { ok: true as const };
    return {
      ok: false as const,
      message: useSettingsStore.getState().notice || '模型设置没有保存，当前配置仍然有效。',
    };
  }, [saveModelSettingsPatch]);
  const beginOptimisticMessage = useAgentStore((state) => state.beginOptimisticMessage);
  const setOptimisticMessageStatus = useAgentStore((state) => state.setOptimisticMessageStatus);
  const clearOptimisticMessage = useAgentStore((state) => state.clearOptimisticMessage);
  const submit = useAgentStore((state) => state.submit);
  const refreshPendingSubmission = useAgentStore((state) => state.refreshPendingSubmission);
  const cancelPendingSubmission = useAgentStore((state) => state.cancelPendingSubmission);
  const requestCancel = useAgentStore((state) => state.requestCancel);
  const setMode = useAgentStore((state) => state.setMode);
  const status = useAgentStore((state) => state.status);
  const detail = useAgentStore((state) => state.detail);
  const pendingSubmission = useAgentStore(state =>
    sessionId && state.pending[sessionId]?.projectId === projectId ? state.pending[sessionId] : null);
  const optimisticMessage = useAgentStore((state) => (sessionId ? state.optimisticMessages[sessionId] ?? null : null));
  const submissionStatus = useAgentStore((state) => (sessionId ? state.submissions[sessionId]?.status ?? null : null));
  const submissionPreparing = submissionStatus === 'waiting_predecessor' || submissionStatus === 'preparing' || submissionStatus === 'compacting';
  const submitting = useAgentStore((state) => (sessionId ? state.submitting[sessionId] ?? false : false));
  const retryPending = pendingSubmission !== null && !submitting && !submissionPreparing;
  const session = useAgentStore((state) => state.sessions.find((row) => row.id === sessionId) ?? null);
  const sessions = useAgentStore((state) => state.sessions);
  const createAndOpen = useAgentStore((state) => state.createAndOpen);
  const runningTurnId = useAgentStore((state) => {
    if (!sessionId) return null;
    const projection = state.streams[sessionId]?.projection;
    if (!projection) return null;
    for (let index = projection.order.length - 1; index >= 0; index -= 1) {
      const turn = projection.turns[projection.order[index]];
      if (turn?.outcome === 'running') return turn.turnId;
    }
    return null;
  });
  const [cancelingTurnId, setCancelingTurnId] = useState<string | null>(null);
  const [cancelingSubmission, setCancelingSubmission] = useState(false);
  const [showDraftHint, setShowDraftHint] = useState(false);
  const revealDraft = useCallback((ref?: PlotRef) => {
    const current = useAgentStore.getState();
    if (!ref || !sessionId || current.projectId !== projectId || current.activeSessionId !== sessionId) return;
    setShowDraftHint(!focusPlotDraft(projectId, sessionId, ref.graph_id, ref.revision));
  }, [projectId, sessionId]);
  const stopping = (runningTurnId !== null && cancelingTurnId === runningTurnId) || cancelingSubmission;
  useEffect(() => {
    if (cancelingTurnId && runningTurnId !== cancelingTurnId) setCancelingTurnId(null);
  }, [cancelingTurnId, runningTurnId]);
  useEffect(() => {
    if (!sessionId || !submissionPreparing || !pendingSubmission?.requestId) return;
    let canceled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      const outcome = await refreshPendingSubmission(projectId, sessionId);
      if (outcome === 'plot-draft-ready') revealDraft(pendingSubmission.context.plot_ref);
      if (canceled) return;
      const latest = useAgentStore.getState().submissions[sessionId]?.status;
      if (latest === 'waiting_predecessor' || latest === 'preparing' || latest === 'compacting') {
        timer = setTimeout(poll, 1200);
      }
    };
    timer = setTimeout(poll, 800);
    return () => {
      canceled = true;
      if (timer) clearTimeout(timer);
    };
  }, [projectId, sessionId, pendingSubmission, refreshPendingSubmission, submissionPreparing, revealDraft]);
  /**
   * 任务章与浏览章不一致（B10）：任务绑定的是哪一章由服务端给出（`chapter_id`），
   * 浏览的是哪一章由蓝图作用域给出。两者不同就不静默发送 —— 先让作者明确表态。
   */
  const boundChapterId = session?.chapter_id ?? null;
  const chapterMismatch = Boolean(boundChapterId && browsedChapterId && boundChapterId !== browsedChapterId);
  const sessionForBrowsedChapter = chapterMismatch
    ? sessions.find((row) => row.chapter_id === browsedChapterId && !row.archived) ?? null
    : null;

  const quotedPassages = useQuotedPassagesStore((state) => state.passages);
  const pendingQuoteWorkflow = useQuotedPassagesStore((state) => state.pendingWorkflow);
  const removeQuotedPassage = useQuotedPassagesStore((state) => state.removePassage);
  const clearQuotedPassages = useQuotedPassagesStore((state) => state.clearPassages);
  const restoreQuotedPassages = useQuotedPassagesStore((state) => state.restorePassages);
  const consumePendingQuoteWorkflow = useQuotedPassagesStore((state) => state.consumePendingWorkflow);
  const optimisticQuotedCount = useAgentStore((state) =>
    sessionId ? state.optimisticMessages[sessionId]?.quotedPassages?.length ?? 0 : 0,
  );

  const authorSource = useAgentStore(state => workflowSourceFor(state, projectId, sessionId));
  const workflow = useAgentStore(state => sourceWorkflow(authorSource, state.workflow));
  const setWorkflow = useAgentStore((state) => state.setWorkflow);
  const clearAuthorSource = useCallback(() => {
    if (!authorSource) return;
    useAgentStore.getState().setAuthorWorkflowSource(null, projectId, sessionId);
    setWorkflow('');
  }, [authorSource, projectId, sessionId, setWorkflow]);
  const [workflowNotice, setWorkflowNotice] = useState<string | null>(null);
  useEffect(() => {
    if (pendingQuoteWorkflow === 'rewrite_selection') {
      clearAuthorSource();
      setWorkflow('rewrite_selection');
      setWorkflowNotice(null);
      consumePendingQuoteWorkflow();
    }
  }, [pendingQuoteWorkflow, clearAuthorSource, setWorkflow, consumePendingQuoteWorkflow]);
  const [chapterOpen, setChapterOpen] = useState(false);
  useEffect(() => { if (workflow === 'continue_chapter') setChapterOpen(false); }, [workflow]);
  const { targetSelection, setTargetSelection, writePolicy, setWritePolicy,
    selectedReferences, setSelectedReferences, origin } = useComposerTarget(projectId, sessionId);
  const plot = usePlotAttachment(projectId, sessionId, !!authorSource);
  const linkedChapterId = typeof authorSource?.chapter_id === 'string' ? authorSource.chapter_id : plot?.chapterId;
  const effectiveTarget = useMemo(() => linkedChapterId
    ? { kind: 'chapter' as const, id: linkedChapterId }
    : targetSelection, [linkedChapterId, targetSelection]);
  const composerScope = useRef({ projectId, sessionId });
  // Reset the previous task first. The incoming chapter prefill may select a new workflow.
  useEffect(() => {
    const previous = composerScope.current;
    if (previous.sessionId !== null && (previous.projectId !== projectId || previous.sessionId !== sessionId)) {
      setWorkflow('');
      setWorkflowNotice(null);
    }
  }, [projectId, sessionId, setWorkflow]);
  const {
    draft, changeDraft, setDraft, setUnboundDraft, unboundSessionId,
    creatingUnboundSession, creatingUnboundSessionRef, setCreatingUnboundSession,
    creativeTeam, setCreativeTeam, invitedChapter, resetCreativeTeam,
    prefillToken, requestGuideDraft, safePrefill, replacingMaterial, acceptSafePrefill, dismissSafePrefill,
    taskTitle, taskBlocked,
  } = useComposerDraft(projectId, sessionId, setTargetSelection, setWritePolicy);

  const [selectedViewer, setSelectedViewer] = useState<AgentContextSuggestion | null>(null);
  const [selectedKnowledgeMode, setSelectedKnowledgeMode] = useState<'author' | 'character' | null>(null);
  const [selectedSkills, setSelectedSkills] = useState<AgentSkillDescriptor[]>([]);
  const [selectedReasoningEffort, setSelectedReasoningEffort] = useState<string | null>(null);
  const [compressionDialogOpen, setCompressionDialogOpen] = useState(false);
  const [homeAuthMode, setHomeAuthMode] = useState<AuthorizationMode>(() => useChatDefaultsStore.getState().defaultAuthorizationMode);
  const activePolicy = messageWritePolicy(pendingSubmission?.context?.write_policy) ?? writePolicy;
  const compressionRequest = useCompressionDialogRequest();
  useEffect(() => {
    if (compressionRequest.token > 0 && compressionRequest.projectId === projectId && compressionRequest.sessionId === sessionId) setCompressionDialogOpen(true);
  }, [compressionRequest, projectId, sessionId]);
  const [compressionOperationId, setCompressionOperationId] = useState<string | null>(null);
  const [compressionOperation, setCompressionOperation] = useState<AgentContextCompressionOperation | null>(null);
  const [contextUsageInvalidatedAtRevision, setContextUsageInvalidatedAtRevision] = useState<number | null>(null);
  const [compressionUnknown, setCompressionUnknown] = useState(false);
  const [compressionBusy, setCompressionBusy] = useState<'generate' | 'check' | 'confirm' | 'cancel' | null>(null);
  const [compressionError, setCompressionError] = useState<string | null>(null);
  const compressionDialogRef = useRef<HTMLDivElement>(null);
  const compressionOperationIdRef = useRef<string | null>(null);
  const compressionRecoveryRequest = useRef(0);
  const contextState = contextProjection?.contextState ?? null;
  const contextStateIsCurrent = contextState !== null && (
    contextUsageInvalidatedAtRevision === null ||
    contextState.revision > contextUsageInvalidatedAtRevision
  );
  const contextStateMatchesModel = contextState !== null && (
    settingsStatus !== 'ready' || settings === null || (
      contextState.provider === settings.provider && contextState.model === settings.model
    )
  );
  const contextUsage = contextStateIsCurrent && contextStateMatchesModel
    ? projectContextUsage(contextProjection, contextState)
    : contextStateIsCurrent && settingsStatus === 'ready' && settings !== null
      ? { usedTokens: null, contextWindow: settings.contextWindow, state: 'unknown' as const }
      : null;
  const [importingDocuments, setImportingDocuments] = useState(false);
  const [uploadingSkillArchive, setUploadingSkillArchive] = useState(false);
  const [skillArchiveAttachment, setSkillArchiveAttachment] = useState<AgentSkillArchiveAttachment | null>(null);
  const [importResults, setImportResults] = useState<ComposerImportFeedback[]>([]);
  const [importError, setImportError] = useState<string | null>(null);
  const documentImportInput = useRef<HTMLInputElement>(null);
  const activeImportScope = useRef({ projectId, sessionId });
  activeImportScope.current = { projectId, sessionId };
  const [storyPositionId, setStoryPositionId] = useState('');
  const [chapterReference, setChapterReference] = useState<Omit<ReferencePreviewState, 'key'> | null>(null);
  const referenceRequest = useRef(0);
  const preserveReferenceRequestForSession = useRef<{ projectId: string; sessionId: string } | null>(null);
  useEffect(() => {
    const previousProjectId = composerScope.current.projectId;
    const previousSessionId = composerScope.current.sessionId;
    const changed = previousProjectId !== projectId || previousSessionId !== sessionId;
    const preservedReferenceScope = preserveReferenceRequestForSession.current;
    const preserveReferenceRequest =
      preservedReferenceScope !== null &&
      preservedReferenceScope.projectId === projectId &&
      preservedReferenceScope.sessionId === sessionId &&
      previousProjectId === projectId &&
      previousSessionId === null;
    if (preserveReferenceRequest) preserveReferenceRequestForSession.current = null;
    composerScope.current = { projectId, sessionId };
    if (!changed) return;
    setShowDraftHint(false);
    if (previousProjectId !== projectId) clearQuotedPassages();
    setSelectedViewer(null);
    setSelectedKnowledgeMode(null);
    setSelectedSkills([]);
    setSelectedReasoningEffort(null);
    setCompressionDialogOpen(false);
    setCompressionOperationId(null);
    compressionOperationIdRef.current = null;
    setCompressionOperation(null);
    setContextUsageInvalidatedAtRevision(null);
    setCompressionUnknown(false);
    setCompressionBusy(null);
    setCompressionError(null);
    compressionRecoveryRequest.current += 1;
    setImportResults([]);
    setImportError(null);
    setImportingDocuments(false);
    setUploadingSkillArchive(false);
    setSkillArchiveAttachment(null);
    setStoryPositionId('');
    setChapterReference(null);
    if (!preserveReferenceRequest) referenceRequest.current += 1;
  }, [projectId, sessionId, clearQuotedPassages]);
  useEffect(() => {
    if (!sessionId) return;
    const requestId = ++compressionRecoveryRequest.current;
    const activeProject = projectId;
    const activeSession = sessionId;
    let active = true;
    void fetchLatestAgentContextCompression(activeProject, activeSession).then((result) => {
      if (
        !active || compressionRecoveryRequest.current !== requestId ||
        compressionOperationIdRef.current !== null ||
        composerScope.current.projectId !== activeProject || composerScope.current.sessionId !== activeSession
      ) return;
      if (result.kind !== 'ok' || !['running', 'preview_ready', 'failed', 'outcome_unknown'].includes(result.operation.status)) return;
      const operation = result.operation;
      compressionOperationIdRef.current = operation.operation_id;
      setCompressionOperationId(operation.operation_id);
      setCompressionOperation(operation);
      setCompressionUnknown(operation.status === 'outcome_unknown');
      setCompressionBusy(null);
      setCompressionError(null);
      setCompressionDialogOpen(true);
    }).catch(() => {
      // Recovery is read-only. A transient lookup failure should not interrupt typing.
    });
    return () => {
      active = false;
    };
  }, [projectId, sessionId]);
  useEffect(() => {
    if (!compressionDialogOpen) return;
    const opener = document.querySelector<HTMLElement>('[data-testid="composer"] textarea');
    compressionDialogRef.current?.focus();
    const onDialogKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setCompressionDialogOpen(false);
        return;
      }
      if (event.key !== 'Tab') return;
      const dialog = compressionDialogRef.current;
      if (!dialog) return;
      const focusable = [...dialog.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [href], input:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      )];
      if (!focusable.length) {
        event.preventDefault();
        dialog.focus();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onDialogKeyDown);
    return () => {
      document.removeEventListener('keydown', onDialogKeyDown);
      if (opener?.isConnected) opener.focus();
    };
  }, [compressionDialogOpen]);

  const contextScene: AgentContextSelection['scene'] =
    workflow === 'continuity_check' ? 'continuity_review' : 'chapter_generation';
  const contextQuery = draft.trim();
  const viewerEntityId = selectedViewer?.kind === 'character' && selectedViewer.sourceId.startsWith('entity:')
    ? selectedViewer.sourceId.slice('entity:'.length)
    : undefined;
  const policyChapterId = effectiveTarget?.kind === 'chapter'
    ? effectiveTarget.id
    : effectiveTarget?.kind === 'document'
      ? null
      : session?.chapter_id ?? browsedChapterId ?? null;
  const defaultKnowledgeMode = (
    workflow === 'continue_chapter' || workflow === 'rewrite_selection'
      ? 'inherit'
      : 'author'
  ) as 'author' | 'inherit';
  const knowledgeMode = selectedKnowledgeMode ?? defaultKnowledgeMode;
  const rewriteSelection = useMemo<SelectionContext | null>(() => {
    if (workflow !== 'rewrite_selection' || quotedPassages.length === 0) return null;
    const latest = quotedPassages[quotedPassages.length - 1];
    return {
      documentId: latest.documentId,
      path: latest.path,
      fingerprint: latest.fingerprint,
      dirty: latest.dirty,
      start: latest.start,
      end: latest.end,
      text: latest.text,
      words: latest.characters,
      characters: latest.characters,
    };
  }, [workflow, quotedPassages]);
  const workScope: AgentContextSelection['workScope'] = workflow === 'canon_completion'
    ? 'project'
    : rewriteSelection
      ? 'selection'
      : (effectiveTarget?.kind === 'chapter' || workflow) && policyChapterId
        ? 'chapter'
        : 'project';
  const contextFor = useCallback((
    queryOverride = contextQuery,
    passagesOverride = quotedPassages,
  ): Record<string, unknown> => ({
    context_version: 2,
    work_scope: workScope,
    knowledge_mode: knowledgeMode,
    ...(policyChapterId ? { chapter_id: policyChapterId } : {}),
    ...(authorSource ? { author_workflow_source: authorSource } : {}),
    ...(effectiveTarget
      ? { target_selection: { kind: effectiveTarget.kind, id: effectiveTarget.id } }
      : {}),
    ...(workflow ? { workflow } : {}),
    scene: contextScene,
    query: queryOverride,
    source_ids: selectedReferences.map((item) => item.sourceId),
    excluded_source_ids: [],
    ...(selectedReferences.length
      ? {
          mentioned_references: selectedReferences.map((item) => ({
            source_id: item.sourceId,
            kind: item.kind,
            label: item.label,
            ...(item.detail ? { detail: item.detail } : {}),
          })),
        }
      : {}),
    ...(knowledgeMode === 'character' && viewerEntityId ? { viewer_entity_id: viewerEntityId } : {}),
    ...(knowledgeMode === 'character' && storyPositionId ? { story_position_id: storyPositionId } : {}),
    ...passageContext(rewriteSelection, workflow !== 'rewrite_selection' ? passagesOverride : undefined),
  }), [
    workScope,
    knowledgeMode,
    policyChapterId,
    authorSource,
    effectiveTarget,
    workflow,
    contextScene,
    contextQuery,
    selectedReferences,
    viewerEntityId,
    storyPositionId,
    rewriteSelection,
    quotedPassages,
  ]);
  const contextForRef = useRef(contextFor);
  contextForRef.current = contextFor;
  const readContext = useCallback(() => contextForRef.current(), []);
  const chapterReferenceState = chapterReference?.status ?? 'idle';
  const chapterReferencePreview =
    chapterReference?.status === 'ready' ? chapterReference.preview ?? null : null;

  const refreshChapterReferences = useCallback(() => {
    if (!sessionId) return;
    const request = ++referenceRequest.current;
    setChapterReference({ status: 'preparing' });
    void previewAgentContext(projectId, sessionId, readContext()).then((result) => {
      if (request !== referenceRequest.current) return;
      if (result.kind === 'ok') {
        setChapterReference({ status: 'ready', preview: result.preview });
      } else {
        const status = result.kind === 'unauthorized' ? 'unauthorized' : result.kind === 'refused' ? 'refused' : 'failed';
        const detail =
          result.kind === 'failed'
            ? result.detail
            : result.kind === 'refused'
              ? result.message
              : result.kind === 'not-found'
                ? '当前项目或章节不存在'
                : undefined;
        setChapterReference({ status, detail });
      }
    });
  }, [projectId, sessionId, readContext]);

  function compressionResultMessage(result: AgentContextCompressionResult): string {
    if (result.kind === 'ok') return '';
    if (result.kind === 'unauthorized') return '需要登录后才能整理对话。';
    if (result.kind === 'not-found') return '找不到这次整理记录，原有摘要没有改变。';
    if (result.kind === 'conflict') return `${result.message}；请刷新历史后重新生成预览。`;
    if (result.kind === 'unknown') return '还不确定摘要是否生成，请先检查进度，避免重复生成。';
    return `整理对话失败：${result.detail}`;
  }

  async function beginContextCompression(retryOfOperationId?: string) {
    if (!sessionId) return;
    const existingStatus = compressionOperation?.status;
    if (retryOfOperationId && existingStatus !== 'outcome_unknown') return;
    if (!retryOfOperationId &&
      compressionOperationIdRef.current &&
      (compressionUnknown || compressionBusy !== null || existingStatus === 'running' || existingStatus === 'preview_ready')
    ) {
      setCompressionDialogOpen(true);
      return;
    }
    const operationId = newContextCompressionId();
    const activeProject = projectId;
    const activeSession = sessionId;
    compressionOperationIdRef.current = operationId;
    setCompressionOperationId(operationId);
    setCompressionOperation(null);
    setCompressionUnknown(false);
    setCompressionError(null);
    setCompressionBusy('generate');
    setCompressionDialogOpen(true);
    try {
      const result = await createAgentContextCompression(
        activeProject,
        activeSession,
        operationId,
        contextFor(),
        retryOfOperationId ? { retryOfOperationId } : {},
      );
      if (
        composerScope.current.projectId !== activeProject ||
        composerScope.current.sessionId !== activeSession ||
        compressionOperationIdRef.current !== operationId
      ) return;
      if (result.kind === 'ok') {
        setCompressionOperation(result.operation);
      } else {
        setCompressionError(compressionResultMessage(result));
        setCompressionUnknown(result.kind === 'unknown');
      }
    } catch (error) {
      if (compressionOperationIdRef.current === operationId) {
        setCompressionUnknown(true);
        setCompressionError(error instanceof Error ? error.message : '还不确定摘要是否生成，请检查进度。');
      }
    } finally {
      if (compressionOperationIdRef.current === operationId) setCompressionBusy(null);
    }
  }

  async function checkContextCompression() {
    if (!sessionId || !compressionOperationId) return;
    const operationId = compressionOperationId;
    const activeProject = projectId;
    const activeSession = sessionId;
    setCompressionBusy('check');
    setCompressionError(null);
    try {
      const result = await fetchAgentContextCompression(activeProject, activeSession, operationId);
      if (
        composerScope.current.projectId !== activeProject ||
        composerScope.current.sessionId !== activeSession ||
        compressionOperationIdRef.current !== operationId
      ) return;
      if (result.kind === 'ok') {
        setCompressionOperation(result.operation);
        setCompressionUnknown(false);
        if (result.operation.status === 'confirmed') {
          setContextUsageInvalidatedAtRevision(contextProjection?.contextState?.revision ?? 0);
        }
      } else {
        setCompressionError(compressionResultMessage(result));
        if (result.kind !== 'not-found') setCompressionUnknown(result.kind === 'unknown');
      }
    } catch (error) {
      setCompressionError(error instanceof Error ? error.message : '读取摘要进度失败。');
    } finally {
      if (compressionOperationIdRef.current === operationId) setCompressionBusy(null);
    }
  }

  async function confirmContextCompression() {
    if (!sessionId || !compressionOperation || compressionOperation.status !== 'preview_ready') return;
    const operationId = compressionOperation.operation_id;
    const activeProject = projectId;
    const activeSession = sessionId;
    setCompressionBusy('confirm');
    setCompressionError(null);
    try {
      const result = await confirmAgentContextCompression(
        activeProject,
        activeSession,
        operationId,
        compressionOperation.expected_checkpoint_version,
        contextFor(),
      );
      if (
        composerScope.current.projectId !== activeProject ||
        composerScope.current.sessionId !== activeSession ||
        compressionOperationIdRef.current !== operationId
      ) return;
      if (result.kind === 'ok') {
        setCompressionOperation(result.operation);
        setCompressionUnknown(false);
        if (result.operation.status === 'confirmed') {
          setContextUsageInvalidatedAtRevision(contextProjection?.contextState?.revision ?? 0);
        }
      } else {
        setCompressionError(compressionResultMessage(result));
        setCompressionUnknown(result.kind === 'unknown');
      }
    } catch (error) {
      setCompressionUnknown(true);
      setCompressionError(error instanceof Error ? error.message : '还不确定摘要是否生效，请检查进度。');
    } finally {
      if (compressionOperationIdRef.current === operationId) setCompressionBusy(null);
    }
  }

  async function cancelContextCompression() {
    if (!sessionId || !compressionOperationId) return;
    const operationId = compressionOperationId;
    const activeProject = projectId;
    const activeSession = sessionId;
    setCompressionBusy('cancel');
    setCompressionError(null);
    try {
      const result = await cancelAgentContextCompression(activeProject, activeSession, operationId);
      if (
        composerScope.current.projectId !== activeProject ||
        composerScope.current.sessionId !== activeSession ||
        compressionOperationIdRef.current !== operationId
      ) return;
      if (result.kind === 'ok') {
        setCompressionOperation(result.operation);
        setCompressionUnknown(false);
      } else {
        setCompressionError(compressionResultMessage(result));
        setCompressionUnknown(result.kind === 'unknown');
      }
    } catch (error) {
      setCompressionUnknown(true);
      setCompressionError(error instanceof Error ? error.message : '还不确定是否已取消，请检查进度。');
    } finally {
      if (compressionOperationIdRef.current === operationId) setCompressionBusy(null);
    }
  }

  const unavailableWorkflows = useMemo(
    () => WORKFLOWS.filter((item) => item.needsSelection && quotedPassages.length === 0).map((item) => item.id),
    [quotedPassages.length],
  );
  useEffect(() => {
    // 引用被取消后这次任务的前提就没了：说清楚并退回普通回答，不留一个做不到的选择。
    // 发送期间引用已快照到乐观消息里，不能误判为作者取消了引用。
    if (!unavailableWorkflows.includes(workflow) || optimisticQuotedCount > 0 || creatingUnboundSessionRef.current) return;
    setWorkflow('');
    setWorkflowNotice('已退回「普通回答」：局部重写需要先引用一段文字。');
  }, [unavailableWorkflows, workflow, optimisticQuotedCount, creatingUnboundSessionRef, setWorkflow]);
  const activeWorkflow = WORKFLOWS.find((item) => item.id === workflow) ?? null;
  const workflowHint = activeWorkflow?.hint ?? '';

  const currentTargetChapterId = browsedChapterId ?? boundChapterId;
  const {
    targetDocuments, targetChapters, currentTargetChapterLabel,
    contextSuggestions, povSuggestions, skillCatalog,
    reasoningControlLabel, selectedReasoningEffortLabel, autocomplete,
  } = useComposerAutocomplete({
    projectId, sessionId, sessionTitle: session?.title, currentTargetChapterId,
    settings, settingsStatus, selectedReasoningEffort, selectedSkills,
    quotedCount: quotedPassages.length, contextFor: readContext,
  });

  async function importDocuments(files: File[]) {
    if (!files.length) return;
    const requestScope = { projectId, sessionId };
    const isCurrentScope = () =>
      activeImportScope.current.projectId === requestScope.projectId &&
      activeImportScope.current.sessionId === requestScope.sessionId;
    setImportingDocuments(true);
    setImportResults([]);
    setImportError(null);

    const rows: Array<ComposerImportFeedback | undefined> = new Array(files.length);
    const pending: Array<{ index: number; path: string; content: string }> = [];
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      const path = file.webkitRelativePath || file.name;
      if (index >= DOCUMENT_IMPORT_MAX_ITEMS) {
        rows[index] = { path, status: 'rejected', error_code: 'too_many_items' };
        continue;
      }
      if (!path.toLowerCase().endsWith('.md')) {
        rows[index] = { path, status: 'rejected', error_code: 'unsupported_type' };
        continue;
      }
      if (file.size > DOCUMENT_IMPORT_MAX_ITEM_BYTES) {
        rows[index] = { path, status: 'rejected', error_code: 'too_large' };
        continue;
      }
      try {
        const content = await file.text();
        if (new TextEncoder().encode(content).byteLength > DOCUMENT_IMPORT_MAX_ITEM_BYTES) {
          rows[index] = { path, status: 'rejected', error_code: 'too_large' };
          continue;
        }
        pending.push({ index, path, content });
      } catch {
        rows[index] = { path, status: 'rejected', error_code: 'read_failed' };
      }
      if (!isCurrentScope()) return;
    }

    if (pending.length) {
      try {
        const result = await useTreeStore.getState().runImport(
          requestScope.projectId,
          nextImportBatchId(),
          pending.map(({ path, content }) => ({ path, content })),
        );
        if (!isCurrentScope()) return;
        if (result.kind !== 'ok') {
          const uncertain = result.kind === 'failed' && result.detail === 'network';
          pending.forEach((item) => {
            rows[item.index] = uncertain
              ? { path: item.path, status: 'unknown', error_code: 'outcome_unknown' }
              : { path: item.path, status: 'rejected', error_code: result.kind === 'unauthorized' ? 'unauthorized' : 'import_failed' };
          });
          setImportError(uncertain
            ? '无法确认导入结果，请刷新项目文档并核对文件；原草稿已保留。'
            : result.kind === 'unauthorized' ? '需要登录后才能导入文档。' : `文档导入失败：${result.detail}`);
        } else {
          result.items.forEach((item, index) => {
            const input = pending[index];
            if (!input) return;
            rows[input.index] = item;
            if (item.status !== 'imported' || !item.document_id) return;
            const sourceId = `document:${item.document_id}`;
            const label = input.path.split('/').pop()?.replace(/\.md$/i, '') || input.path;
            const reference: AgentContextSuggestion = {
              sourceId,
              kind: 'document',
              label,
              detail: input.path,
              selectable: true,
            };
            setSelectedReferences((current) =>
              current.some((row) => row.sourceId === sourceId) ? current : [...current, reference],
            );
          });
        }
      } catch {
        if (isCurrentScope()) setImportError('文档导入失败，草稿仍已保留。');
      }
    }
    if (!isCurrentScope()) return;
    setImportResults(rows.filter((item): item is ComposerImportFeedback => item !== undefined));
    setImportingDocuments(false);
  }

  async function attachSkillArchive(file: File) {
    if (!sessionId) {
      setImportError('先选择或新建一个对话，再添加技能包。');
      return;
    }
    if (file.size <= 0 || file.size > 10 * 1024 * 1024) {
      setImportError(file.size <= 0 ? '技能包是空的。' : '技能包不能超过 10 MB。');
      return;
    }
    const requestScope = { projectId, sessionId };
    const isCurrentScope = () =>
      activeImportScope.current.projectId === requestScope.projectId &&
      activeImportScope.current.sessionId === requestScope.sessionId;
    setUploadingSkillArchive(true);
    setImportError(null);
    setImportResults([]);
    try {
      const result = await uploadAgentSkillArchive(requestScope.projectId, requestScope.sessionId, file);
      if (!isCurrentScope()) return;
      if (result.kind === 'ok') {
        setSkillArchiveAttachment(result.attachment);
      } else if (result.kind === 'unauthorized') {
        setImportError('需要登录后才能添加技能包。');
      } else {
        setImportError(result.detail === 'network'
          ? '上传结果未确认，请重新添加这个压缩包。'
          : `技能包上传失败：${result.detail}`);
      }
    } finally {
      if (isCurrentScope()) setUploadingSkillArchive(false);
    }
  }

  function selectViewerSuggestion(suggestion: AgentContextSuggestion | undefined) {
    if (
      !suggestion || !suggestion.selectable || suggestion.kind !== 'character' ||
      !suggestion.sourceId.startsWith('entity:')
    ) return;
    setSelectedViewer(suggestion);
    setSelectedKnowledgeMode('character');
  }

  function handleAutocompleteSelect(trigger: '/' | '@', item: ComposerAutocompleteItem) {
    if (trigger === '@') {
      if (item.id.startsWith('source:')) {
        const sourceId = item.id.slice('source:'.length);
        const suggestion = contextSuggestions.find((row) => row.sourceId === sourceId);
        if (!suggestion?.selectable) return;
        setSelectedReferences((current) =>
          current.some((row) => row.sourceId === sourceId) ? current : [...current, suggestion],
        );
      }
      return;
    }
    if (item.id === 'agent:pov:author') {
      setSelectedKnowledgeMode('author');
      setSelectedViewer(null);
      setStoryPositionId('');
      return;
    }
    if (item.id.startsWith('agent:pov:')) {
      const sourceId = item.id.slice('agent:pov:'.length);
      selectViewerSuggestion(
        povSuggestions.find((row) => row.sourceId === sourceId) ??
        contextSuggestions.find((row) => row.sourceId === sourceId) ??
        selectedReferences.find((row) => row.sourceId === sourceId),
      );
      return;
    }
    if (item.id === 'creation:guide') {
      clearAuthorSource();
      setWorkflow('');
      useAgentStore.getState().prefillComposer(CREATION_START_PROMPT, true);
      return;
    }
    if (item.id === 'plan:draft' || item.id === 'goal:create') {
      const isPlan = item.id === 'plan:draft';
      if (sessionId) { if (isPlan) requestPlanDraft(projectId, sessionId); else onOpenGoal?.(); }
      else if (!creatingUnboundSessionRef.current) {
        setCreatingUnboundSession(true);
        void createAndOpen(projectId, isPlan ? '执行计划' : '创作目标', browsedChapterId, { authorizationMode: homeAuthMode }).then((created) => {
          if (!created) return;
          onSessionCreated?.(created);
          if (isPlan) requestPlanDraft(projectId, created);
          else onOpenGoal?.();
        }).finally(() => { setCreatingUnboundSession(false); });
      }
      return;
    }
    if (item.id.startsWith('workflow:')) {
      const option = WORKFLOWS.find((row) => `workflow:${row.key}` === item.id);
      if (!option || unavailableWorkflows.includes(option.id)) return;
      if (option.id !== workflow) clearAuthorSource();
      setWorkflow(option.id);
      setWorkflowNotice(null);
      return;
    }
    if (item.id.startsWith('target:') && item.id !== 'target:chapter-details') clearAuthorSource();
    if (item.id === 'target:none') {
      setTargetSelection(null);
      return;
    }
    if (item.id.startsWith('target:chapter:')) {
      const chapterId = item.id.slice('target:chapter:'.length);
      const chapter = targetChapters.find((row) => row.chapter_id === chapterId);
      setTargetSelection({
        kind: 'chapter',
        id: chapterId,
        label: chapterId === currentTargetChapterId ? currentTargetChapterLabel : chapter?.title || item.label,
      });
      setChapterOpen(false);
      return;
    }
    if (item.id === 'target:current-chapter' && currentTargetChapterId) {
      setTargetSelection({ kind: 'chapter', id: currentTargetChapterId, label: currentTargetChapterLabel });
      setChapterOpen(false);
      return;
    }
    if (item.id.startsWith('target:document:')) {
      const documentId = item.id.slice('target:document:'.length);
      const entry = targetDocuments.find((row) => row.kind === 'document' && row.documentId === documentId);
      if (entry?.kind === 'document') setTargetSelection({ kind: 'document', id: documentId, label: entry.path });
      return;
    }
    if (item.id === 'target:chapter-details') {
      setChapterOpen((open) => !open);
      return;
    }
    if (item.id === 'agent:settings') {
      onOpenSettings();
      return;
    }
    if (item.id === 'agent:compress-context') {
      void beginContextCompression();
      return;
    }
    if (item.id.startsWith('agent:effort:')) {
      const value = item.id.slice('agent:effort:'.length);
      setSelectedReasoningEffort(value === 'default' ? null : value);
      return;
    }
    if (item.id.startsWith('agent:skill:')) {
      const name = item.id.slice('agent:skill:'.length);
      const skill = skillCatalog.find((row) => row.name === name);
      if (!skill) return;
      setSelectedSkills((current) =>
        current.some((row) => row.name === name) || current.length >= MAX_SELECTED_SKILLS
          ? current
          : [...current, skill],
      );
      return;
    }
  }

  const blocked =
    status === 'unauthorized'
      ? '需要登录后才能提交。'
      : status === 'loading'
        ? '任务列表读取中…'
        : status === 'failed'
          ? '任务列表读取失败，重试后才能提交。'
          : null;

  const knowledgeScopeLabel = knowledgeMode === 'character'
    ? `人物 · ${selectedViewer?.label ?? '人物不可用'}`
    : knowledgeMode === 'inherit'
      ? '跟随任务默认视角'
      : '作者';
  const knowledgeScopeCompactLabel = knowledgeMode === 'character'
    ? selectedViewer?.label ?? '人物不可用'
    : knowledgeMode === 'inherit'
      ? '任务默认'
      : '作者';

  const canInvite = !authorSource && !plot && workflow === '' && knowledgeMode === 'author' && !skillArchiveAttachment;
  const showTeamOptions = canInvite && !safePrefill && !pendingSubmission;
  const teamLabel = !showTeamOptions ? '' : creativeTeam.independent_branches ? '独立推演'
    : creativeTeam.mode === 'selected' ? '指定协作' : creativeTeam.mode === 'solo' ? '仅主执笔'
      : creativeTeam.exclude_agent_ids?.length ? '已排除' : '';
  const invitation = useTeamInvitation(creativeTeam, setCreativeTeam,
    effectiveTarget?.kind === 'document' ? 'document:' + effectiveTarget.id : policyChapterId, canInvite);
  const invitationWarning = pendingSubmission ? null : creativeTeam.independent_branches
    && (!canInvite || (invitedChapter && policyChapterId !== invitedChapter))
    ? '独立推演需要回到原章的作者视角。' : invitation.warning;

  async function send(submittedText?: string) {
    if (invitationWarning) return;
    if (onBeforeSubmit?.() === false) return;
    if (uploadingSkillArchive || (sessionId === null && creatingUnboundSessionRef.current)) return;
    setShowDraftHint(false);
    const creatingFirstConversation = sessionId === null;
    const submittedDraft = (submittedText ?? draft).trim();
    const submittedPassages = quotedPassages.length > 0 ? quotedPassages.map((item) => ({ ...item })) : [];
    const submissionStartedAt = Date.now();
    let targetSessionId = sessionId;
    let createdConversationActivated = false;
    let optimisticMessageId: string | null = null;
    let submittedAt: number | undefined;
    if (creatingFirstConversation) {
      setCreatingUnboundSession(true);
    }

    const activateCreatedConversation = () => {
      if (!creatingFirstConversation || !targetSessionId || createdConversationActivated) return;
      createdConversationActivated = true;
      setUnboundDraft('');
      unboundSessionId.current = null;
      onSessionCreated?.(targetSessionId);
    };

    const restoreSubmittedDraft = () => {
      if (!submittedDraft) return;
      if (targetSessionId) {
        if ((useAgentStore.getState().drafts[targetSessionId] ?? '') === '') {
          setDraft(targetSessionId, submittedDraft);
        }
      } else if (!useAgentStore.getState().homeDrafts[projectId]) {
        setUnboundDraft(submittedDraft);
      }
    };

    const restoreSubmittedPassages = () => {
      if (submittedPassages.length === 0) return;
      restoreQuotedPassages(submittedPassages, projectId, targetSessionId);
    };

    const settleOptimisticMessage = (outcome: SubmitOutcome, ref?: PlotRef) => {
      if (outcome === 'plot-draft-ready') return revealDraft(ref);
      if (outcome === 'preparing' && composerScope.current.sessionId === targetSessionId) {
        setWritePolicy(undefined);
        resetCreativeTeam();
      }
      if (!targetSessionId || !optimisticMessageId || outcome === 'preparing') return;
      if (outcome === 'outcome-unknown') {
        setOptimisticMessageStatus(targetSessionId, optimisticMessageId, 'checking');
        restoreSubmittedDraft();
        return;
      }
      if (outcome !== 'accepted') {
        restoreSubmittedDraft();
        restoreSubmittedPassages();
      }
      clearOptimisticMessage(targetSessionId, optimisticMessageId);
    };

    const clearOneTurnState = () => {
      if (composerScope.current.projectId !== projectId ||
          (composerScope.current.sessionId !== targetSessionId && !creatingFirstConversation)) return;
      const current = workflowSourceFor(useAgentStore.getState(), projectId, targetSessionId);
      if (current && current !== authorSource) return;
      if (plot && usePlotNavigation.getState().attachment === plot) usePlotNavigation.getState().attach(null);
      if (composerScope.current.sessionId === targetSessionId) {
        setWritePolicy(undefined);
        resetCreativeTeam();
      }
      setWorkflow('');
      setSelectedReferences([]);
      setSelectedSkills([]);
      setSelectedReasoningEffort(null);
      setSkillArchiveAttachment(null);
      clearQuotedPassages();
    };

    try {
      if (!targetSessionId) {
        targetSessionId = unboundSessionId.current;
        if (!targetSessionId) {
          targetSessionId = await createAndOpen(projectId, '', browsedChapterId, {
            authorizationMode: homeAuthMode,
            context: { knowledge_mode: knowledgeMode, ...(viewerEntityId ? { viewer_entity_id: viewerEntityId } : {}) },
          });
          if (!targetSessionId) return;
          unboundSessionId.current = targetSessionId;
        }
        // The home composer keeps its own draft until a session exists. Copy the exact
        // submitted value into that session before submit() reads the store snapshot.
        setDraft(targetSessionId, submittedDraft);
      } else if (submittedText !== undefined && !useAgentStore.getState().pending[targetSessionId]) {
        setDraft(targetSessionId, submittedDraft);
      }

      // A transport failure leaves the immutable request snapshot for idempotent retry.
      // Do not rebuild its context from the current UI: the first request may have landed.
      const pending = useAgentStore.getState().pending[targetSessionId];
      if (pending) {
        activateCreatedConversation();
        const outcome = await submit(projectId, targetSessionId);
        if (outcome === 'plot-draft-ready') revealDraft(pending.context.plot_ref);
        if (outcome === 'preparing' && composerScope.current.sessionId === targetSessionId) setWritePolicy(undefined);
        if (outcome === 'accepted') clearOneTurnState();
        return;
      }

      const plotRef = plot?.ref ? { ...plot.ref, revision: await flushPlotForPrompt(
        projectId, plot.sessionId, plot.ref.graph_id, plot.ref.revision, plot.ref.node_ids,
      ) } : undefined;
      if (plot && (usePlotNavigation.getState().attachment !== plot ||
          composerScope.current.sessionId !== targetSessionId || composerScope.current.projectId !== projectId)) return;
      const requiresContextPreparation = Boolean(authorSource || workflow || knowledgeMode === 'character');
      const mentionedReferences = selectedReferences.map((item) => ({
        sourceId: item.sourceId,
        kind: item.kind,
        label: item.label,
        ...(item.detail ? { detail: item.detail } : {}),
      }));
      const requestContext: Omit<AgentContextSelection, 'contextPreparationId' | 'contextFingerprint'> = {
        authorWorkflowSource: authorSource,
        ...(canInvite && hasCreativeTeamIntent(submittedDraft, creativeTeam, mentionedReferences) ? { creativeTeam } : {}),
        scene: contextScene,
        writePolicy,
        knowledgeMode,
        workScope,
        ...(policyChapterId ? { chapterId: policyChapterId } : {}),
        sourceIds: requiresContextPreparation ? selectedReferences.map((item) => item.sourceId) : [],
        excludedSourceIds: [],
        ...(mentionedReferences.length ? { mentionedReferences } : {}),
        ...(knowledgeMode === 'character' && storyPositionId ? { storyPositionId } : {}),
        ...(viewerEntityId ? { viewerEntityId } : {}),
        ...(plotRef ? { plotRef } : {}),
        ...(effectiveTarget
          ? { targetSelection: { kind: effectiveTarget.kind, id: effectiveTarget.id } }
          : {}),
        ...(selectedReasoningEffort ? { reasoningEffort: selectedReasoningEffort } : {}),
        ...(selectedSkills.length
          ? { skills: selectedSkills.map(({ name, fingerprint }) => ({ name, fingerprint })) }
          : {}),
        ...(workflow !== 'rewrite_selection' && quotedPassages.length > 0
          ? { quotedPassages }
          : {}),
      };
      submittedAt = submissionStartedAt;
      const submittedPrompt = submittedDraft
        ? skillArchiveAttachment
          ? `${submittedDraft}\n\n附件：${skillArchiveAttachment.filename}`
          : submittedDraft
        : skillArchiveAttachment
          ? `请安装附件中的 Skill 压缩包：${skillArchiveAttachment.filename}`
          : submittedDraft;
      optimisticMessageId = beginOptimisticMessage(targetSessionId, submittedPrompt, submittedAt, submittedPassages);
      setDraft(targetSessionId, '');
      if (submittedPassages.length > 0) clearQuotedPassages();
      if (creatingFirstConversation && requiresContextPreparation) {
        preserveReferenceRequestForSession.current = { projectId, sessionId: targetSessionId };
      }
      activateCreatedConversation();
      if (!requiresContextPreparation) {
        const outcome = await submit(
          projectId,
          targetSessionId,
          rewriteSelection,
          requestContext,
          skillArchiveAttachment ? [skillArchiveAttachment] : undefined,
          { submittedContent: submittedDraft, submittedAt, draftSnapshot: submittedDraft },
        );
        settleOptimisticMessage(outcome, plotRef);
        if (outcome === 'accepted') clearOneTurnState();
        return;
      }

      const request = ++referenceRequest.current;
      useAgentStore.setState({ detail: '' });
      const fresh = await previewAgentContext(
        projectId,
        targetSessionId,
        {
          ...contextFor(submittedDraft, submittedPassages),
          ...(plotRef ? { plot_ref: plotRef } : {}),
        },
      );
      if (request !== referenceRequest.current) {
        settleOptimisticMessage('failed');
        return;
      }
      if (fresh.kind !== 'ok') {
        const detail = fresh.kind === 'failed' ? fresh.detail : fresh.kind === 'refused' ? fresh.message : fresh.kind === 'not-found' ? '当前项目或章节不存在' : undefined;
        const errorMessage = fresh.kind === 'unauthorized'
          ? '请先登录，再发送选中的段落。'
          : fresh.kind === 'not-found'
            ? '当前项目或章节不存在，无法整理选段参考资料。'
            : fresh.kind === 'failed' && fresh.detail === 'network'
              ? '整理选中段落的参考资料超时或网络失败，输入已保留，请重试。'
              : detail ? `准备参考资料失败：${detail}` : '暂时无法整理选中段落的参考资料，请重试。';
        useAgentStore.setState({ detail: errorMessage });
        settleOptimisticMessage('failed');
        return;
      }
      const outcome = await submit(projectId, targetSessionId, rewriteSelection, {
        ...requestContext,
        contextPreparationId: fresh.preview.preparation_id,
        contextFingerprint: fresh.preview.fingerprint,
      }, skillArchiveAttachment ? [skillArchiveAttachment] : undefined, {
        submittedContent: submittedDraft,
        submittedAt,
        draftSnapshot: submittedDraft,
      });
      settleOptimisticMessage(outcome, plotRef);
      if (outcome === 'accepted') clearOneTurnState();
      if (outcome === 'context-stale') {
        useAgentStore.setState({ detail: '参考资料刚有变化，请直接再点一次发送。' });
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : '未知错误';
      const pending = targetSessionId ? useAgentStore.getState().pending[targetSessionId] : null;
      useAgentStore.setState({
        detail: pending
          ? '还不确定消息是否送达。已保留你的输入，请在对话中核对后重试。'
          : `发送失败：${message}`,
      });
      if (pending) {
        if (optimisticMessageId) setOptimisticMessageStatus(targetSessionId!, optimisticMessageId, 'checking');
        activateCreatedConversation();
      } else {
        settleOptimisticMessage('failed');
      }
    } finally {
      const preservedReferenceScope = preserveReferenceRequestForSession.current;
      if (preservedReferenceScope?.sessionId === targetSessionId) {
        preserveReferenceRequestForSession.current = null;
      }
      if (creatingFirstConversation) {
        setCreatingUnboundSession(false);
      }
    }
  }

  async function stopRunningTurn() {
    if (!sessionId || !runningTurnId || cancelingTurnId) return false;
    const turnId = runningTurnId;
    setCancelingTurnId(turnId);
    try {
      const outcome = await requestCancel(projectId, sessionId, turnId);
      if (outcome !== 'ok') {
        setCancelingTurnId((current) => current === turnId ? null : current);
        return false;
      }
      return true;
    } catch (error) {
      const message = error instanceof Error ? error.message : '未知错误';
      useAgentStore.setState({ detail: `中止请求失败：${message}` });
      setCancelingTurnId((current) => current === turnId ? null : current);
      return false;
    }
  }

  async function stopAndSendCurrentDraft() {
    if (!sessionId || !runningTurnId || !draft.trim() || stopping || submitting || retryPending || invitationWarning) return;
    const stopped = await stopRunningTurn();
    if (stopped) {
      await send();
    }
  }

  function handleSelectedFiles(files: File[]) {
    if (!files.length) return;
    const archives = files.filter((file) => file.name.toLowerCase().endsWith('.zip'));
    if (archives.length) {
      if (files.length !== 1 || archives.length !== 1) {
        setImportError('技能包请一次添加一个；Markdown 文档可以多选导入。');
        return;
      }
      void attachSkillArchive(archives[0]);
      return;
    }
    void importDocuments(files);
  }

  async function stopPreparingSubmission() {
    if (!sessionId || cancelingSubmission) return;
    setCancelingSubmission(true);
    try {
      await cancelPendingSubmission(projectId, sessionId);
    } catch (error) {
      const message = error instanceof Error ? error.message : '未知错误';
      useAgentStore.setState({ detail: `未能停止整理参考资料：${message}` });
    } finally {
      setCancelingSubmission(false);
    }
  }

  return (
    <div className="flex shrink-0 flex-col gap-2">
      {chapterMismatch ? (
        <div
          role="status"
          data-testid="chapter-mismatch-notice"
          className="flex flex-wrap items-center gap-2 rounded-control bg-inset px-3 py-2 text-ui text-ink-2"
        >
          <span>这条任务对应的章节和当前蓝图不同。</span>
          {sessionForBrowsedChapter ? (
            <Button
              size="xs"
              variant="quiet"
              onClick={() => onSelectTask?.(sessionForBrowsedChapter.id)}
            >
              切到本章任务
            </Button>
          ) : null}
          <Button
            size="xs"
            variant="quiet"
            onClick={() => {
              if (!browsedChapterId) return;
              void createAndOpen(projectId, '未命名任务', browsedChapterId).then((created) => {
                if (created) onSessionCreated?.(created);
              });
            }}
          >
            新建本章对话
          </Button>
        </div>
      ) : null}
      {origin && sessionId && draft.includes(origin.text.trim()) &&
        <IdeaReturn origin={origin} projectId={projectId} sessionId={sessionId} />}
      {chapterOpen ? (
        <ChapterTaskPanel
          projectId={projectId}
          sessionId={sessionId}
          chapterId={effectiveTarget?.kind === 'chapter' ? effectiveTarget.id : session?.chapter_id ?? null}
          referencePreview={chapterReferencePreview}
          referenceState={chapterReferenceState}
          onRefreshReferences={refreshChapterReferences}
          onOpenDocument={onOpenDocument ?? NOOP_OPEN_DOCUMENT}
          onOpenBlueprint={onOpenBlueprint}
          onSessionCreated={onSessionCreated ?? NOOP_SESSION_CREATED}
          modelSummary={chapterModelSummary}
          showToggle={false}
          onClose={() => setChapterOpen(false)}
        />
      ) : null}
      {authorSource ? (
        <div role="status" aria-label="本次来源" className="flex items-center gap-2 text-meta text-ink-2">
          <span className="min-w-0 truncate">
            {authorSource.kind === 'candidate_review' ? '修稿候选' : authorSource.kind === 'blueprint_draft' ? '采用蓝图' : '提纲'}
            {' '}{String(authorSource.candidate_id ?? authorSource.blueprint_revision_id ?? authorSource.run_id ?? '')}
          </span>
          <button type="button" className="shrink-0 text-accent" onClick={clearAuthorSource}>移除来源</button>
        </div>
      ) : !plot && targetSelection ? (
        <div role="status" aria-label="成果目标" className="flex min-w-0 items-center gap-1 rounded-control bg-accent-tint px-2 py-1 text-ui text-ink">
          <span className="min-w-0 flex-1 truncate" title={targetSelection.label + ' · 持续生效，直至清除'}>目标：{targetSelection.label}</span>
          <span className="sr-only">持续生效，直至清除</span>
          {targetSelection.kind === 'chapter' ? (
            <button
              type="button"
              aria-label={chapterOpen ? '收起本章任务详情' : '打开本章任务详情'}
              aria-expanded={chapterOpen}
              aria-controls={chapterOpen ? 'chapter-task-panel' : undefined}
              className="shrink-0 rounded-control px-2 py-1 text-accent-ink hover:bg-hover"
              onClick={() => setChapterOpen((open) => !open)}
            >
              {chapterOpen ? '收起详情' : '本章详情'}
            </button>
          ) : null}
          <button
            type="button"
            className="shrink-0 rounded-control px-2 py-1 text-accent-ink hover:bg-hover"
            onClick={() => setTargetSelection(null)}
          >
            清除目标
          </button>
        </div>
      ) : null}
      {/* 工作流、目标与 Agent 设置由 slash 菜单按需选择；常驻行保留文档导入、知识范围、授权、模型、字数和发送。 */}
      {workflow !== '' && activeWorkflow ? (
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex max-w-full items-center gap-2 rounded-control border border-line-soft bg-inset/70 py-1 pr-1.5 pl-2.5 text-meta">
            <span className="shrink-0 font-medium text-accent-ink">{activeWorkflow.label}</span>
            <span data-testid="workflow-hint" className="min-w-0 truncate text-ink-3" title={workflowHint}>
              {workflowHint}
            </span>
            <button
              type="button"
              aria-label="退出当前写作模式"
              title="切换回普通回答"
              onClick={() => {
                clearAuthorSource();
                setWorkflow('');
                setWorkflowNotice('');
              }}
              className="inline-flex size-4 shrink-0 items-center justify-center rounded-full text-ink-3 transition-colors hover:bg-hover-2 hover:text-ink pointer-coarse:min-h-11 pointer-coarse:min-w-11"
            >
              ×
            </button>
          </div>
        </div>
      ) : null}

      {taskBlocked && <p role="alert" className="text-ui text-ink-2">任务目标或引用已变更，原输入已保留。请重新发起。</p>}
      {safePrefill ? <section aria-label="保留已有创作要求" className="flex flex-wrap items-center gap-2 rounded-control border border-line bg-inset px-3 py-2 text-ui text-ink-2">
        <p className="min-w-0 flex-1">{taskTitle ? `输入框已有内容。要放入「${taskTitle}」的新请求吗？` : replacingMaterial ? '输入框里已有一段蓝图素材。要改用这次请求吗？' : '输入框已有内容。如何放入新的创作请求？'}</p>
        <div className="flex flex-wrap items-center gap-2">
          {!replacingMaterial && <Button size="xs" variant="secondary" className="pointer-coarse:min-h-11" onClick={() => acceptSafePrefill(true)}>追加到末尾</Button>}
          <Button size="xs" variant="quiet" className="pointer-coarse:min-h-11" onClick={() => acceptSafePrefill(false)}>替换输入内容</Button>
          <Button size="xs" variant="quiet" className="pointer-coarse:min-h-11" onClick={dismissSafePrefill}>保留原内容</Button>
        </div>
      </section> : null}
      {workflowNotice ? (
        <InlineNotice tone="warning" role="alert" compact onDismiss={() => setWorkflowNotice(null)} dismissLabel="关闭模式提示">
          {workflowNotice}
        </InlineNotice>
      ) : null}
      {showDraftHint ? (
        <InlineNotice tone="info" role="status" compact onDismiss={() => setShowDraftHint(false)}>
          草稿已生成。请从这次对话打开右栏的「正文对照」，核对内容后再确认写入。
        </InlineNotice>
      ) : null}

      <input
        ref={documentImportInput}
        type="file"
        accept=".md,text/markdown,.zip,application/zip,application/x-zip-compressed"
        multiple
        aria-label="选择文档或技能包"
        data-testid="composer-document-import"
        className="hidden"
        onChange={(event) => {
          const input = event.currentTarget;
          const files = [...(input.files ?? [])];
          input.value = '';
          handleSelectedFiles(files);
        }}
      />
      {importingDocuments ? (
        <p role="status" className="flex items-center gap-2 rounded-control border border-line-soft bg-inset/70 px-3 py-2 text-ui text-ink-2">
          <span aria-hidden className="size-2 shrink-0 rounded-full bg-accent animate-pulse" />
          正在导入文档到资料库…
        </p>
      ) : null}
      {uploadingSkillArchive ? (
        <p role="status" className="flex items-center gap-2 rounded-control border border-line-soft bg-inset/70 px-3 py-2 text-ui text-ink-2">
          <span aria-hidden className="size-2 shrink-0 rounded-full bg-accent animate-pulse" />
          正在上传并解析技能包…
        </p>
      ) : null}
      {importError ? (
        <InlineNotice tone="error" role="alert" compact onDismiss={() => setImportError(null)} dismissLabel="关闭导入错误">
          {importError}
        </InlineNotice>
      ) : null}
      {importResults.length ? (
        <div className="rounded-card border border-line bg-surface p-2.5 text-ui shadow-hairline">
          <div className="mb-1 flex items-center justify-between gap-2 px-1">
            <span className="text-meta font-medium text-ink-2">导入反馈（{importResults.length} 项）</span>
            <button
              type="button"
              aria-label="关闭导入结果"
              onClick={() => setImportResults([])}
              className="inline-flex size-6 items-center justify-center rounded-full text-ink-3 hover:bg-hover hover:text-ink pointer-coarse:min-h-11 pointer-coarse:min-w-11"
            >
              ×
            </button>
          </div>
          <ul aria-label="文档导入结果" className="max-h-28 space-y-1 overflow-auto">
            {importResults.map((item, index) => (
              <li key={`${index}:${item.path}`} className="flex items-center justify-between gap-2 rounded-control px-1.5 py-1 hover:bg-hover">
                <span className="min-w-0 truncate text-ink" title={item.path}>{item.path}</span>
                <span className={cn(
                  'shrink-0 rounded-chip px-2 py-0.5 text-meta font-medium',
                  item.status === 'imported' ? 'bg-green-tint text-green'
                    : item.status === 'skipped' ? 'bg-inset text-ink-3'
                      : item.status === 'conflict' ? 'bg-orange-tint text-orange' : 'bg-red-tint text-red',
                )}>
                  {item.status === 'unknown' ? '结果未确认' : IMPORT_STATUS_LABELS[item.status]}
                  {item.error_code ? `（${item.error_code}）` : ''}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {invitationWarning ? (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-meta text-ink-2">
          {invitationWarning}
          <Button variant="quiet" size="sm" onClick={() => resetCreativeTeam()}>取消邀请</Button>
        </div>
      ) : null}
      {!authorSource && !plot && workflow === '' && knowledgeMode === 'author' ? <CreationGuidance
        key={projectId + ':' + (sessionId ?? '')}
        projectId={projectId} sessionId={sessionId}
        refreshKey={contextProjection?.order.map(id => contextProjection.turns[id]?.outcome ?? '').join('|') ?? ''}
        currentChapterId={targetSelection?.kind === 'chapter' ? targetSelection.id : currentTargetChapterId}
        onRequestDraft={requestGuideDraft}
        onOpenBlueprint={onOpenGuideBlueprint}
        onOpenMaterials={onOpenGuideMaterials}
      /> : null}
      <QuotedPassagesBar
        passages={quotedPassages}
        disabled={submitting || retryPending}
        onRemove={removeQuotedPassage}
        onClear={clearQuotedPassages}
      />
      <PromptBar
        controls={
          <>
            <AuthorizationModeControl
              value={session?.authorization_mode ?? homeAuthMode}
              disabled={retryPending || submitting || submissionPreparing}
              writePolicy={activePolicy}
              onWritePolicy={setWritePolicy}
              onChange={(authorizationMode) => { if (sessionId) void setMode(projectId, sessionId, authorizationMode); else setHomeAuthMode(authorizationMode); }}
            />
            <KnowledgeScopePicker
              projectId={projectId}
              mode={knowledgeMode}
              compactLabel={teamLabel ? knowledgeScopeCompactLabel + ' · ' + teamLabel : knowledgeScopeCompactLabel}
              fullLabel={teamLabel ? knowledgeScopeLabel + ' · ' + teamLabel : knowledgeScopeLabel}
              collaboration={showTeamOptions && (
                <CreativeTeamPicker key={JSON.stringify([projectId, sessionId])}
                  projectId={projectId} sessionId={sessionId} sessionContext={session?.context} value={creativeTeam}
                  {...invitation.picker} mainModel={settings?.model} />
              )}
              selectedViewer={selectedViewer}
              storyPositionId={storyPositionId}
              onStoryPositionChange={setStoryPositionId}
              onSelect={(choice) => {
                if (choice === 'inherit') {
                  setSelectedKnowledgeMode(null);
                  setSelectedViewer(null);
                  setStoryPositionId('');
                } else if (choice === 'author') {
                  setSelectedKnowledgeMode('author');
                  setSelectedViewer(null);
                  setStoryPositionId('');
                } else {
                  selectViewerSuggestion(choice);
                }
              }}
            />
          </>
        }
        onAttach={() => documentImportInput.current?.click()}
        onDropFiles={handleSelectedFiles}
        attachDisabled={importingDocuments || uploadingSkillArchive || submitting || retryPending || creatingUnboundSession || optimisticMessage?.status === 'running'}
        canSubmitWithoutText={skillArchiveAttachment !== null}
        {...autocomplete}
        onAutocompleteSelect={handleAutocompleteSelect}
        value={draft}
        onChange={changeDraft}
        onSubmit={send}
        onStop={runningTurnId ? stopRunningTurn : submissionPreparing ? stopPreparingSubmission : undefined}
        onStopAndSend={runningTurnId ? stopAndSendCurrentDraft : undefined}
        stopLabel="中止"
        stopping={stopping}
        contexts={[
          ...selectedReferences.map((item) => ({
            id: item.sourceId,
            label: `${CONTEXT_KIND_LABELS[item.kind]}：${item.label}`,
          })),
          ...selectedSkills.map((item) => ({ id: `skill:${item.name}`, label: `技能 · ${item.name}` })),
          ...(selectedReasoningEffortLabel
            ? [{ id: 'reasoning-effort', label: `${reasoningControlLabel} · ${selectedReasoningEffortLabel}` }]
            : []),
          ...(skillArchiveAttachment
            ? [{ id: 'skill-archive', label: `技能包 · ${skillArchiveAttachment.filename}` }]
            : []),
        ]}
        onRemoveContext={(id) => {
          if (id === 'reasoning-effort') {
            setSelectedReasoningEffort(null);
            return;
          }
          if (id === 'skill-archive') {
            setSkillArchiveAttachment(null);
            return;
          }
          if (id.startsWith('skill:')) {
            const name = id.slice('skill:'.length);
            setSelectedSkills((current) => current.filter((item) => item.name !== name));
            return;
          }
          setSelectedReferences((current) => current.filter((item) => item.sourceId !== id));
        }}
        modelSummary={modelSummaryOf(settingsStatus, settings)}
        contextUsage={contextUsage}
        onOpenCompression={() => setCompressionDialogOpen(true)}
        onOpenSettings={onOpenSettings}
        onOpenModelPicker={modelPickerAvailable ? openModelPicker : undefined}
        onCloseModelPicker={closeModelPicker}
        modelPickerContent={modelPickerOpen && settings ? (
          <LazyModelPickerDialog
            projectId={projectId}
            settings={settings}
            saving={modelSettingsSaving}
            anchor={modelPickerAnchor}
            onClose={closeModelPicker}
            onApply={applyModelSelection}
            onEditModels={onOpenSettings}
          />
        ) : null}
        modelPickerOpen={modelPickerOpen}
        disabled={blocked !== null || !!invitationWarning || uploadingSkillArchive || creatingUnboundSession || optimisticMessage?.status === 'running'}
        disabledReason={uploadingSkillArchive ? '正在上传技能包…' : creatingUnboundSession ? '正在开始对话…' : blocked}
        submitting={submitting || creatingUnboundSession}
        retryPending={retryPending}
        focusToken={prefillToken}
        placeholder={quotedPassages.length > 0 ? '输入对引用段落的修改意见或问题' : undefined}
        error={blocked === null && detail !== '' ? detail : null}
        footer={<ComposerFooter projectId={projectId} sessionId={sessionId} projection={contextProjection} />}
      />
      <ComposerCompressionDialog
        open={compressionDialogOpen}
        dialogRef={compressionDialogRef}
        onClose={() => setCompressionDialogOpen(false)}
        compressionBusy={compressionBusy}
        compressionUnknown={compressionUnknown}
        compressionOperation={compressionOperation}
        compressionOperationId={compressionOperationId}
        compressionError={compressionError}
        onCheck={checkContextCompression}
        onCancel={cancelContextCompression}
        onConfirm={confirmContextCompression}
        onBegin={beginContextCompression}
      />
    </div>
  );
}
