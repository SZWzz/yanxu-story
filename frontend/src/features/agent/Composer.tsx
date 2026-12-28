import { Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Filter } from 'iconoir-react';
import { PromptBar } from '../../components/ui/PromptBar';
import { ComposerCompressionDialog } from './ComposerCompressionDialog';
import { useCompressionDialogRequest } from './composerCompressionRequest';
import { ComposerReferenceStrip } from './ComposerReferenceStrip';
import { ComposerFooter } from './ComposerFooter';
import { Button } from '../../components/ui/Button';
import { AuthorizationModeControl } from './AuthorizationModeControl';
import { modelSummaryOf } from './modelSummary';
import { useModelCatalogPrefetch } from './useModelCatalogPrefetch';
import { COMPOSER_TOOL_CONTROL, COMPOSER_TOOL_ICON } from './composerToolStyles';
import { KnowledgeScopePicker } from './KnowledgeScopePicker';
import { ChapterTaskPanelGate as ChapterTaskPanel } from './ChapterTaskPanelGate';
import { requestPlanDraft } from './plan/planDraftRequest';
import { selectionContext, useDocumentsStore } from '../../state/documents';
import { useTreeStore } from '../../state/tree';
import { flattenTree } from '../../domain/tree';
import { useAgentStore, type AgentContextSelection } from '../../state/agent';
import { useChatDefaultsStore } from '../../state/chatDefaults';
import { useSettingsStore } from '../../state/settings';
import type { AuthorizationMode } from '../../services/agent';
import { cn } from '../../lib/utils';
import { CreationGuidance } from '../creation-guidance/CreationGuidance';
import { CREATION_START_PROMPT } from '../creation-guidance/service';
import {
  cancelAgentContextCompression,
  confirmAgentContextCompression,
  createAgentContextCompression,
  fetchAgentContextSuggestions,
  fetchAgentContextCompression,
  fetchLatestAgentContextCompression,
  fetchAgentSkills,
  previewAgentContext,
  uploadAgentSkillArchive,
  type AgentContextCompressionOperation,
  type AgentContextCompressionResult,
  type AgentSkillDescriptor,
  type AgentSkillArchiveAttachment,
  type AgentContextSuggestion,
} from '../../services/agent';
import { fetchStoryPositions, type StoryPositionRow } from '../../services/story';
import { fetchBlueprintChapters } from '../blueprint/services';
import type { BlueprintChapterSummary } from '../blueprint/types';
import { parseSlashNamespace, type ComposerAutocompleteItem } from '../../components/ui/ComposerAutocomplete';
import { AGENT_WORKFLOW_PRESETS } from './workflowPresets';
import { projectContextUsage } from '../../domain/contextUsage';
import { DOCUMENT_IMPORT_MAX_ITEMS, DOCUMENT_IMPORT_MAX_ITEM_BYTES } from '../../services/documents';
import {
  CONTEXT_KIND_KEYWORDS, CONTEXT_KIND_LABELS, IMPORT_STATUS_LABELS, LazyModelPickerDialog,
  LazyReferenceProgressControls, MAX_SELECTED_SKILLS, NON_POV_SLASH_PREFIX, NON_SKILL_SLASH_PREFIX,
  NOOP_OPEN_DOCUMENT, NOOP_SESSION_CREATED, REFERENCE_PANEL_EDGE, REFERENCE_PANEL_GAP,
  REFERENCE_PANEL_MAX_HEIGHT, REFERENCE_PANEL_WIDTH, WORKFLOWS, contextSourceLabel,
  newContextCompressionId, nextImportBatchId, type ComposerImportFeedback, type ComposerProps,
  type ComposerTarget, type ReferencePanelPosition, type ReferencePreviewState,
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
  const draft = useAgentStore((state) => (sessionId ? state.drafts[sessionId] ?? '' : ''));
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
  const setDraft = useAgentStore((state) => state.setDraft);
  const beginOptimisticMessage = useAgentStore((state) => state.beginOptimisticMessage);
  const setOptimisticMessageStatus = useAgentStore((state) => state.setOptimisticMessageStatus);
  const clearOptimisticMessage = useAgentStore((state) => state.clearOptimisticMessage);
  const taskBinding = useAgentStore((state) => state.taskBinding);
  const setTaskBinding = useAgentStore((state) => state.setTaskBinding);
  const submit = useAgentStore((state) => state.submit);
  const refreshPendingSubmission = useAgentStore((state) => state.refreshPendingSubmission);
  const cancelPendingSubmission = useAgentStore((state) => state.cancelPendingSubmission);
  const requestCancel = useAgentStore((state) => state.requestCancel);
  const setMode = useAgentStore((state) => state.setMode);
  const status = useAgentStore((state) => state.status);
  const detail = useAgentStore((state) => state.detail);
  const pendingSubmission = useAgentStore((state) => (sessionId ? state.pending[sessionId] ?? null : null));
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
  const stopping = (runningTurnId !== null && cancelingTurnId === runningTurnId) || cancelingSubmission;
  useEffect(() => {
    if (cancelingTurnId && runningTurnId !== cancelingTurnId) setCancelingTurnId(null);
  }, [cancelingTurnId, runningTurnId]);
  useEffect(() => {
    if (!sessionId || !submissionPreparing || !pendingSubmission) return;
    let canceled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      await refreshPendingSubmission(projectId, sessionId);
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
  }, [projectId, sessionId, pendingSubmission?.requestId, refreshPendingSubmission, submissionPreparing]);
  /**
   * 任务章与浏览章不一致（B10）：任务绑定的是哪一章由服务端给出（`chapter_id`），
   * 浏览的是哪一章由蓝图作用域给出。两者不同就不静默发送 —— 先让作者明确表态。
   */
  const boundChapterId = session?.chapter_id ?? null;
  const chapterMismatch = Boolean(boundChapterId && browsedChapterId && boundChapterId !== browsedChapterId);
  const sessionForBrowsedChapter = chapterMismatch
    ? sessions.find((row) => row.chapter_id === browsedChapterId && !row.archived) ?? null
    : null;

  const activeDocumentId = useDocumentsStore((state) => state.activeDocumentId);
  const documents = useDocumentsStore((state) => state.openDocuments);
  const documentTree = useTreeStore((state) => state.tree);
  const targetDocuments = useMemo(
    () => flattenTree(documentTree?.root ?? []).filter((entry) => entry.kind === 'document' && entry.documentId),
    [documentTree],
  );
  // Recomputed whenever the open set changes, so the quoted range cannot drift away
  // from the document the author is looking at.
  const liveSelection = useMemo(
    () => (activeDocumentId ? selectionContext(activeDocumentId) : null),
    [activeDocumentId, documents],
  );
  const [lockedSelection, setLockedSelection] = useState<ReturnType<typeof selectionContext>>(null);
  const selection = lockedSelection ?? liveSelection;

  const workflow = useAgentStore((state) => state.workflow);
  const setWorkflow = useAgentStore((state) => state.setWorkflow);
  const [workflowNotice, setWorkflowNotice] = useState<string | null>(null);
  /**
   * 会话 id 落地之前打的字先寄存在这里，落地那一刻搬进这一条会话的草稿。
   * 没有这一格，`onChange` 里的 `if (sessionId)` 会把作者刚敲的字丢掉 ——
   * 框里看得见，发送键却永远灰着。
   */
  const unboundDraft = useAgentStore(state => state.homeDrafts[projectId] ?? '');
  const setUnboundDraft = (text: string) => useAgentStore.setState(state => ({ homeDrafts: { ...state.homeDrafts, [projectId]: text } }));
  const unboundSessionId = useRef<string | null>(null);
  const creatingUnboundSessionRef = useRef(false);
  const [creatingUnboundSession, setCreatingUnboundSession] = useState(false);
  useEffect(() => {
    if (!sessionId) return;
    unboundSessionId.current = null;
    if (unboundDraft !== '' && !(useAgentStore.getState().drafts[sessionId] ?? '').trim()) {
      setDraft(sessionId, unboundDraft);
      setUnboundDraft('');
    }
  }, [sessionId, unboundDraft, setDraft]);
  /**
   * 文稿侧的「讨论本章」「审阅已保存正文」只把一句话送到草稿槽（B13）：落到当前这条
   * 会话的草稿，或（还没有会话时）落到未绑定草稿等会话落地。不替作者发送。
   */
  const composerRequest = useAgentStore((state) => state.composerRequest);
  const [prefillToken, setPrefillToken] = useState(0);
  const [safePrefill, setSafePrefill] = useState<string | null>(null);
  const [safeGuideTarget, setSafeGuideTarget] = useState<string | null>(null);
  useEffect(() => { setSafePrefill(null); setSafeGuideTarget(null); }, [projectId, sessionId]);
  useEffect(() => {
    if (!composerRequest) return;
    if (
      composerRequest.targetSessionId !== undefined
      && composerRequest.targetSessionId !== sessionId
    ) {
      useAgentStore.getState().clearComposerRequest();
      return;
    }
    setSafeGuideTarget(null);
    if (composerRequest.preserveDraft) {
      const existing = sessionId ? useAgentStore.getState().drafts[sessionId] ?? '' : unboundDraft;
      if (existing.trim()) setSafePrefill(composerRequest.text);
      else if (sessionId) setDraft(sessionId, composerRequest.text);
      else setUnboundDraft(composerRequest.text);
      useAgentStore.getState().clearComposerRequest();
      return;
    }
    if (sessionId) setDraft(sessionId, composerRequest.text);
    else setUnboundDraft(composerRequest.text);
    setPrefillToken(composerRequest.token);
    useAgentStore.getState().clearComposerRequest();
  }, [composerRequest, sessionId, setDraft]);
  const [referenceOpen, setReferenceOpen] = useState(false);
  const [referencePanelAnchor, setReferencePanelAnchor] = useState<HTMLButtonElement | null>(null);
  const referencePanelRef = useRef<HTMLElement>(null);
  const [referencePanelPosition, setReferencePanelPosition] = useState<ReferencePanelPosition>({
    left: REFERENCE_PANEL_EDGE,
    top: REFERENCE_PANEL_EDGE,
    width: REFERENCE_PANEL_WIDTH,
    maxHeight: REFERENCE_PANEL_MAX_HEIGHT,
  });
  const [chapterOpen, setChapterOpen] = useState(false);
  const [targetSelection, setTargetSelection] = useState<ComposerTarget | null>(null);
  function applyGuideDraftTarget(chapterId: string) {
    setTargetSelection({ kind: 'chapter', id: chapterId, label: '所选章节' });
    useAgentStore.getState().setAuthorWorkflowSource(null);
    setWorkflow('continue_chapter');
  }
  function acceptSafePrefill(append: boolean) {
    if (!safePrefill) return;
    const before = sessionId ? useAgentStore.getState().drafts[sessionId] ?? '' : unboundDraft;
    const text = append ? before + '\n\n' + safePrefill : safePrefill;
    if (safeGuideTarget) applyGuideDraftTarget(safeGuideTarget);
    if (sessionId) setDraft(sessionId, text); else setUnboundDraft(text);
    setSafePrefill(null); setSafeGuideTarget(null); setPrefillToken(value => value + 1);
  }

  const [paletteTrigger, setPaletteTrigger] = useState<'/' | '@' | null>(null);
  const [targetChapters, setTargetChapters] = useState<BlueprintChapterSummary[]>([]);
  const [targetChaptersLoading, setTargetChaptersLoading] = useState(false);
  const [targetChaptersLoaded, setTargetChaptersLoaded] = useState(false);
  const [targetChaptersHasMore, setTargetChaptersHasMore] = useState(false);
  const targetChapterRequest = useRef(0);
  const [contextSuggestions, setContextSuggestions] = useState<AgentContextSuggestion[]>([]);
  const [contextSuggestionsHasMore, setContextSuggestionsHasMore] = useState(false);
  const [contextSuggestionsStatus, setContextSuggestionsStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [contextSuggestionsError, setContextSuggestionsError] = useState<string | undefined>();
  const [povSuggestions, setPovSuggestions] = useState<AgentContextSuggestion[]>([]);
  const [povSuggestionsStatus, setPovSuggestionsStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [povSuggestionsError, setPovSuggestionsError] = useState<string | undefined>();
  const [selectedReferences, setSelectedReferences] = useState<AgentContextSuggestion[]>([]);
  const [selectedViewer, setSelectedViewer] = useState<AgentContextSuggestion | null>(null);
  const [selectedKnowledgeMode, setSelectedKnowledgeMode] = useState<'author' | 'character' | null>(null);
  const [skillCatalog, setSkillCatalog] = useState<AgentSkillDescriptor[]>([]);
  const [skillCatalogStatus, setSkillCatalogStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [skillCatalogError, setSkillCatalogError] = useState<string | undefined>();
  const lastSkillFetchQueryRef = useRef<string | null>(null);
  const [selectedSkills, setSelectedSkills] = useState<AgentSkillDescriptor[]>([]);
  const [selectedReasoningEffort, setSelectedReasoningEffort] = useState<string | null>(null);
  const [compressionDialogOpen, setCompressionDialogOpen] = useState(false);
  const [homeAuthMode, setHomeAuthMode] = useState<AuthorizationMode>(() => useChatDefaultsStore.getState().defaultAuthorizationMode);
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
  const contextSuggestionRequest = useRef(0);
  const contextSuggestionAbort = useRef<AbortController | null>(null);
  const contextSuggestionTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const povSuggestionRequest = useRef(0);
  const povSuggestionAbort = useRef<AbortController | null>(null);
  const povSuggestionTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const skillCatalogRequest = useRef(0);
  const skillCatalogAbort = useRef<AbortController | null>(null);
  const skillCatalogTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const composerScope = useRef({ projectId, sessionId });
  const [slashQuery, setSlashQuery] = useState('');
  const [fixedSourceIds, setFixedSourceIds] = useState<string[]>([]);
  const [excludedSourceIds, setExcludedSourceIds] = useState<string[]>([]);
  const [storyPositionId, setStoryPositionId] = useState('');
  const [readerPositionId, setReaderPositionId] = useState('');
  const [storyPositions, setStoryPositions] = useState<StoryPositionRow[]>([]);
  const [positionsStatus, setPositionsStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [referencePreview, setReferencePreview] = useState<ReferencePreviewState | null>(null);
  const [referenceNotice, setReferenceNotice] = useState<string | null>(null);
  const referenceRequest = useRef(0);
  const preserveReferenceRequestForSession = useRef<{ projectId: string; sessionId: string } | null>(null);
  const latestReferenceRefresh = useRef<(() => Promise<void>) | null>(null);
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
    if (previousSessionId !== null && (previousProjectId !== projectId || previousSessionId !== sessionId)) {
      setWorkflow('');
      setWorkflowNotice(null);
    }
    setLockedSelection(null);
    setSafePrefill(null);
    if (contextSuggestionTimer.current) clearTimeout(contextSuggestionTimer.current);
    contextSuggestionAbort.current?.abort();
    contextSuggestionAbort.current = null;
    contextSuggestionRequest.current += 1;
    setContextSuggestions([]);
    setContextSuggestionsHasMore(false);
    setContextSuggestionsStatus('idle');
    setContextSuggestionsError(undefined);
    setSelectedReferences([]);
    if (povSuggestionTimer.current) clearTimeout(povSuggestionTimer.current);
    povSuggestionAbort.current?.abort();
    povSuggestionAbort.current = null;
    povSuggestionRequest.current += 1;
    setPovSuggestions([]);
    setPovSuggestionsStatus('idle');
    setPovSuggestionsError(undefined);
    setSelectedViewer(null);
    setSelectedKnowledgeMode(null);
    if (skillCatalogTimer.current) clearTimeout(skillCatalogTimer.current);
    skillCatalogAbort.current?.abort();
    skillCatalogAbort.current = null;
    skillCatalogRequest.current += 1;
    lastSkillFetchQueryRef.current = null;
    setSkillCatalog([]);
    setSkillCatalogStatus('idle');
    setSkillCatalogError(undefined);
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
    setFixedSourceIds([]);
    setExcludedSourceIds([]);
    setStoryPositionId('');
    setReaderPositionId('');
    setStoryPositions([]);
    setPositionsStatus('idle');
    setReferencePreview(null);
    setReferenceOpen(false);
    setTargetSelection(null);
    setTargetChapters([]);
    setTargetChaptersLoaded(false);
    setTargetChaptersLoading(false);
    setTargetChaptersHasMore(false);
    targetChapterRequest.current += 1;
    if (!preserveReferenceRequest) referenceRequest.current += 1;
  }, [projectId, sessionId]);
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
  useEffect(() => () => {
    if (contextSuggestionTimer.current) clearTimeout(contextSuggestionTimer.current);
    contextSuggestionAbort.current?.abort();
    contextSuggestionRequest.current += 1;
    if (povSuggestionTimer.current) clearTimeout(povSuggestionTimer.current);
    povSuggestionAbort.current?.abort();
    povSuggestionRequest.current += 1;
    if (skillCatalogTimer.current) clearTimeout(skillCatalogTimer.current);
    skillCatalogAbort.current?.abort();
    skillCatalogRequest.current += 1;
  }, []);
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
  useEffect(() => {
    setTaskBinding(null);
  }, [projectId, sessionId, setTaskBinding]);

  const contextScene: AgentContextSelection['scene'] =
    workflow === 'continuity_check' ? 'continuity_review' : 'chapter_generation';
  const contextQuery = (sessionId ? draft : unboundDraft).trim();
  const viewerEntityId = selectedViewer?.kind === 'character' && selectedViewer.sourceId.startsWith('entity:')
    ? selectedViewer.sourceId.slice('entity:'.length)
    : undefined;
  const policyChapterId = targetSelection?.kind === 'chapter'
    ? targetSelection.id
    : targetSelection?.kind === 'document'
      ? null
      : session?.chapter_id ?? browsedChapterId ?? null;
  const defaultKnowledgeMode = (
    workflow === 'continue_chapter' || workflow === 'rewrite_selection'
      ? 'inherit'
      : 'author'
  ) as 'author' | 'inherit';
  const knowledgeMode = selectedKnowledgeMode ?? defaultKnowledgeMode;
  const workScope: AgentContextSelection['workScope'] = workflow === 'canon_completion'
    ? 'project'
    : selection
      ? 'selection'
      : (targetSelection?.kind === 'chapter' || workflow) && policyChapterId
        ? 'chapter'
        : 'project';
  const contextKeyFor = useCallback((
    fixed: string[],
    excluded: string[],
    positionId = storyPositionId,
    readerPosition = readerPositionId,
  ) =>
    JSON.stringify({
      projectId,
      sessionId,
      chapterId: session?.chapter_id ?? '',
      targetSelection: targetSelection ? `${targetSelection.kind}:${targetSelection.id}` : '',
      scene: contextScene,
      query: contextQuery,
      viewerEntityId: viewerEntityId ?? '',
      knowledgeMode,
      workScope,
      storyPositionId: positionId,
      readerPositionId: readerPosition,
      selection: selection
        ? {
            documentId: selection.documentId,
            path: selection.path,
            fingerprint: selection.fingerprint,
            dirty: selection.dirty,
            start: selection.start,
            end: selection.end,
            text: selection.text,
          }
        : null,
      fixed,
      excluded,
      selectedReferences: selectedReferences.map((item) => item.sourceId),
    }), [
    projectId,
    sessionId,
    session?.chapter_id,
    targetSelection,
    contextScene,
    contextQuery,
    viewerEntityId,
    knowledgeMode,
    workScope,
    storyPositionId,
    readerPositionId,
    selection,
    selectedReferences,
  ]);
  const sourceIdsFor = useCallback((fixed: string[]) =>
    [...new Set([...fixed, ...selectedReferences.map((item) => item.sourceId)])], [selectedReferences]);
  const contextFor = useCallback((
    fixed: string[],
    excluded: string[],
    positionId = storyPositionId,
    readerPosition = readerPositionId,
  ): Record<string, unknown> => ({
    context_version: 2,
    work_scope: workScope,
    knowledge_mode: knowledgeMode,
    ...(policyChapterId ? { chapter_id: policyChapterId } : {}),
    ...(targetSelection
      ? { target_selection: { kind: targetSelection.kind, id: targetSelection.id } }
      : {}),
    ...(workflow ? { workflow } : {}),
    scene: contextScene,
    query: contextQuery,
    source_ids: sourceIdsFor(fixed),
    excluded_source_ids: excluded,
    ...(knowledgeMode === 'character' && viewerEntityId ? { viewer_entity_id: viewerEntityId } : {}),
    ...(positionId ? { story_position_id: positionId } : {}),
    ...(readerPosition ? { reader_position_id: readerPosition } : {}),
    ...(selection
      ? {
          selection: {
            document_id: selection.documentId,
            path: selection.path,
            fingerprint: selection.fingerprint,
            dirty: selection.dirty,
            start: selection.start,
            end: selection.end,
            text: selection.text,
          },
        }
      : {}),
  }), [
    workScope,
    knowledgeMode,
    policyChapterId,
    targetSelection,
    workflow,
    contextScene,
    contextQuery,
    sourceIdsFor,
    viewerEntityId,
    storyPositionId,
    readerPositionId,
    selection,
  ]);
  const referenceKey = contextKeyFor(fixedSourceIds, excludedSourceIds);
  const currentReference = referencePreview?.key === referenceKey ? referencePreview : null;
  const staleReference = referencePreview !== null && currentReference === null;
  const chapterReferenceState = staleReference
    ? 'stale'
    : currentReference?.status ?? 'idle';
  const chapterReferencePreview =
    currentReference?.status === 'ready' ? currentReference.preview ?? null : null;

  async function refreshReference(
    fixed = fixedSourceIds,
    excluded = excludedSourceIds,
    positionId = storyPositionId,
    readerPosition = readerPositionId,
  ) {
    if (!sessionId) return;
    const key = contextKeyFor(fixed, excluded, positionId, readerPosition);
    const request = ++referenceRequest.current;
    setReferencePreview({ key, status: 'preparing' });
    const result = await previewAgentContext(projectId, sessionId, contextFor(fixed, excluded, positionId, readerPosition));
    if (request !== referenceRequest.current) return;
    if (result.kind === 'ok') {
      setReferenceNotice(null);
      setReferencePreview({ key, status: 'ready', preview: result.preview });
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
      setReferencePreview({
        key,
        status,
        detail,
      });
    }
  }

  latestReferenceRefresh.current = refreshReference;
  const refreshChapterReferences = useCallback(() => {
    const refresh = latestReferenceRefresh.current;
    if (refresh) void refresh();
  }, []);

  const closeReferencePanel = useCallback((restoreFocus = false) => {
    setReferenceOpen(false);
    if (restoreFocus) referencePanelAnchor?.focus({ preventScroll: true });
    if (currentReference?.status === 'preparing') {
      referenceRequest.current += 1;
      setReferencePreview({ ...currentReference, status: 'canceled', detail: '作者取消了本次参考资料准备。' });
    }
  }, [currentReference, referencePanelAnchor]);

  function toggleReferencePanel() {
    const next = !referenceOpen;
    setReferenceOpen(next);
    if (next) void refreshReference();
    else closeReferencePanel();
  }

  function toggleFixedSource(sourceId: string) {
    const fixed = fixedSourceIds.includes(sourceId)
      ? fixedSourceIds.filter((item) => item !== sourceId)
      : [...fixedSourceIds, sourceId];
    const excluded = excludedSourceIds.filter((item) => item !== sourceId);
    setFixedSourceIds(fixed);
    setExcludedSourceIds(excluded);
    void refreshReference(fixed, excluded);
  }

  function toggleExcludedSource(sourceId: string) {
    const excluded = excludedSourceIds.includes(sourceId)
      ? excludedSourceIds.filter((item) => item !== sourceId)
      : [...excludedSourceIds, sourceId];
    const fixed = fixedSourceIds.filter((item) => item !== sourceId);
    setExcludedSourceIds(excluded);
    setFixedSourceIds(fixed);
    void refreshReference(fixed, excluded);
  }

  useLayoutEffect(() => {
    if (!referenceOpen || !referencePanelAnchor) return;
    const updatePosition = () => {
      const triggerRect = referencePanelAnchor.getBoundingClientRect();
      const viewportWidth = window.innerWidth;
      const viewportHeight = window.innerHeight;
      const width = Math.max(0, Math.min(REFERENCE_PANEL_WIDTH, viewportWidth - REFERENCE_PANEL_EDGE * 2));
      const maxHeight = Math.max(0, Math.min(REFERENCE_PANEL_MAX_HEIGHT, viewportHeight - REFERENCE_PANEL_EDGE * 2));
      const height = Math.min(referencePanelRef.current?.offsetHeight || maxHeight, maxHeight);
      const spaceAbove = triggerRect.top - REFERENCE_PANEL_EDGE;
      const spaceBelow = viewportHeight - triggerRect.bottom - REFERENCE_PANEL_EDGE;
      const openAbove = spaceAbove >= height || spaceAbove >= spaceBelow;
      const proposedTop = openAbove
        ? triggerRect.top - height - REFERENCE_PANEL_GAP
        : triggerRect.bottom + REFERENCE_PANEL_GAP;
      const next = {
        left: Math.max(
          REFERENCE_PANEL_EDGE,
          Math.min(triggerRect.left, viewportWidth - width - REFERENCE_PANEL_EDGE),
        ),
        top: Math.max(
          REFERENCE_PANEL_EDGE,
          Math.min(proposedTop, viewportHeight - height - REFERENCE_PANEL_EDGE),
        ),
        width,
        maxHeight,
      };
      setReferencePanelPosition((current) => (
        current.left === next.left && current.top === next.top &&
        current.width === next.width && current.maxHeight === next.maxHeight
          ? current
          : next
      ));
    };

    updatePosition();
    const resizeObserver = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(updatePosition);
    if (referencePanelRef.current) resizeObserver?.observe(referencePanelRef.current);
    const outside = (event: PointerEvent) => {
      const target = event.target;
      if (
        target instanceof Node &&
        !referencePanelAnchor.contains(target) &&
        !referencePanelRef.current?.contains(target)
      ) closeReferencePanel();
    };
    const keyboard = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      // Select keeps focus on its trigger until its opening animation settles.
      // That expanded trigger still owns Escape even before the listbox is focused.
      if (referencePanelRef.current?.querySelector('[data-testid^="reference-progress-"][aria-expanded="true"]')) return;
      const eventTarget = event.target instanceof Element ? event.target : null;
      const activeElement = document.activeElement instanceof Element ? document.activeElement : null;
      const nestedPopupOwnsEscape = [eventTarget, activeElement].some((element) => {
        const popup = element?.closest<HTMLElement>('[role="listbox"], [role="menu"]');
        if (!popup) return false;
        const style = window.getComputedStyle(popup);
        return popup.getClientRects().length > 0 && style.display !== 'none' && style.visibility !== 'hidden';
      });
      if (nestedPopupOwnsEscape) return;
      event.preventDefault();
      event.stopPropagation();
      closeReferencePanel(true);
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', keyboard, true);
    window.addEventListener('resize', updatePosition);
    window.addEventListener('scroll', updatePosition, true);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('keydown', keyboard, true);
      window.removeEventListener('resize', updatePosition);
      window.removeEventListener('scroll', updatePosition, true);
      resizeObserver?.disconnect();
    };
  }, [referenceOpen, referencePanelAnchor, closeReferencePanel]);

  function compressionResultMessage(result: AgentContextCompressionResult): string {
    if (result.kind === 'ok') return '';
    if (result.kind === 'unauthorized') return '需要登录后才能压缩上下文。';
    if (result.kind === 'not-found') return '找不到这次压缩记录；没有替换现有上下文。';
    if (result.kind === 'conflict') return `${result.message}；请刷新历史后重新生成预览。`;
    if (result.kind === 'unknown') return '服务器响应没有确认；请检查这次操作的状态，勿重复生成。';
    return `上下文压缩失败：${result.detail}`;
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
        contextFor(fixedSourceIds, excludedSourceIds),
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
        setCompressionError(error instanceof Error ? error.message : '压缩响应未确认；请检查这次操作的状态。');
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
      setCompressionError(error instanceof Error ? error.message : '读取压缩状态失败。');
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
        contextFor(fixedSourceIds, excludedSourceIds),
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
      setCompressionError(error instanceof Error ? error.message : '确认结果未确认；请检查这次操作的状态。');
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
      setCompressionError(error instanceof Error ? error.message : '取消结果未确认；请检查这次操作的状态。');
    } finally {
      if (compressionOperationIdRef.current === operationId) setCompressionBusy(null);
    }
  }

  useEffect(() => {
    if (!referenceOpen) return;
    let active = true;
    setPositionsStatus('loading');
    void fetchStoryPositions(projectId).then((result) => {
      if (!active) return;
      if (result.kind !== 'ok') {
        setPositionsStatus(result.kind === 'unauthorized' ? 'unauthorized' : 'failed');
        return;
      }
      const rows = result.positions;
      setStoryPositions(rows);
      setPositionsStatus('ready');
      const linked = rows.filter((row) => row.chapter_id === session?.chapter_id);
      if (!storyPositionId && linked.length === 1) {
        setStoryPositionId(linked[0].id);
        void refreshReference(fixedSourceIds, excludedSourceIds, linked[0].id, readerPositionId);
      }
    });
    return () => {
      active = false;
    };
  }, [referenceOpen, projectId, session?.chapter_id]);

  const unavailableWorkflows = useMemo(
    () => WORKFLOWS.filter((item) => item.needsSelection && !selection).map((item) => item.id),
    [selection],
  );
  useEffect(() => {
    // 引用被取消后这次任务的前提就没了：说清楚并退回普通回答，不留一个做不到的选择。
    if (!unavailableWorkflows.includes(workflow)) return;
    setWorkflow('');
    setWorkflowNotice('已退回「普通回答」：局部重写需要先选中一段文字。');
  }, [unavailableWorkflows, workflow, setWorkflow]);
  const activeWorkflow = WORKFLOWS.find((item) => item.id === workflow) ?? null;
  const workflowHint = activeWorkflow?.hint ?? '';

  const currentTargetChapterId = browsedChapterId ?? boundChapterId;
  const currentTargetChapter = targetChapters.find((chapter) => chapter.chapter_id === currentTargetChapterId);
  const currentTargetChapterLabel = currentTargetChapter?.title || session?.title || '本章';

  const contextForRef = useRef(contextFor);
  contextForRef.current = contextFor;
  const fixedSourceIdsRef = useRef(fixedSourceIds);
  fixedSourceIdsRef.current = fixedSourceIds;
  const excludedSourceIdsRef = useRef(excludedSourceIds);
  excludedSourceIdsRef.current = excludedSourceIds;

  const loadTargetChapters = useCallback(async () => {
    if (targetChaptersLoaded || targetChaptersLoading) return;
    setTargetChaptersLoading(true);
    const request = ++targetChapterRequest.current;
    const result = await fetchBlueprintChapters(projectId, { limit: 50 });
    if (request !== targetChapterRequest.current) return;
    setTargetChaptersLoading(false);
    if (result.kind === 'ok') {
      setTargetChaptersLoaded(true);
      setTargetChapters(result.value.items);
      setTargetChaptersHasMore(result.value.has_more);
    }
  }, [projectId, targetChaptersLoaded, targetChaptersLoading]);

  const onAutocompleteQueryChange = useCallback((trigger: '/' | '@' | null, query: string) => {
    setPaletteTrigger(trigger);
    setSlashQuery(trigger === '/' ? query : '');
    const parsedSlash = trigger === '/' ? parseSlashNamespace(query) : { namespace: null, arg: '' };
    const trimmedQuery = query.trim();
    const shouldFetchSkills = trigger === '/' && (
      !trimmedQuery ||
      parsedSlash.namespace === 'skill' ||
      (parsedSlash.namespace === null && !NON_SKILL_SLASH_PREFIX.test(trimmedQuery))
    );
    const shouldFetchPov = trigger === '/' && (
      !trimmedQuery ||
      parsedSlash.namespace === 'pov' ||
      (parsedSlash.namespace === null && !NON_POV_SLASH_PREFIX.test(trimmedQuery))
    );
    if (trigger === '/' && (!trimmedQuery || parsedSlash.namespace === 'target' || parsedSlash.namespace === null)) {
      void loadTargetChapters();
    }
    if (skillCatalogTimer.current) {
      clearTimeout(skillCatalogTimer.current);
      skillCatalogTimer.current = null;
    }
    skillCatalogAbort.current?.abort();
    skillCatalogAbort.current = null;
    skillCatalogRequest.current += 1;
    if (shouldFetchSkills) {
      const request = skillCatalogRequest.current;
      const controller = new AbortController();
      skillCatalogAbort.current = controller;
      const skillQuery = parsedSlash.namespace === 'skill' ? parsedSlash.arg : trimmedQuery;
      lastSkillFetchQueryRef.current = skillQuery;
      setSkillCatalog([]);
      setSkillCatalogStatus('loading');
      setSkillCatalogError(undefined);
      skillCatalogTimer.current = setTimeout(() => {
        void fetchAgentSkills(projectId, sessionId, {
          ...contextForRef.current(fixedSourceIdsRef.current, excludedSourceIdsRef.current),
        }, skillQuery, {
          signal: controller.signal,
        }).then((result) => {
          if (request !== skillCatalogRequest.current) return;
          skillCatalogAbort.current = null;
          skillCatalogTimer.current = null;
          if (result.kind === 'ok') {
            setSkillCatalog(result.items);
            setSkillCatalogStatus('ready');
          } else if (result.kind === 'unauthorized') {
            setSkillCatalogStatus('unauthorized');
            setSkillCatalogError('需要登录才能读取项目技能。');
          } else {
            setSkillCatalogStatus('failed');
            setSkillCatalogError(result.kind === 'failed' ? `项目技能读取失败：${result.detail}` : '当前任务不存在。');
          }
        }).catch((error: unknown) => {
          if (request !== skillCatalogRequest.current || controller.signal.aborted) return;
          skillCatalogAbort.current = null;
          skillCatalogTimer.current = null;
          setSkillCatalogStatus('failed');
          setSkillCatalogError(error instanceof Error ? error.message : '项目技能读取失败');
        });
      }, 120);
    } else {
      setSkillCatalogStatus((current) => current === 'loading' ? 'idle' : current);
    }
    if (povSuggestionTimer.current) {
      clearTimeout(povSuggestionTimer.current);
      povSuggestionTimer.current = null;
    }
    povSuggestionAbort.current?.abort();
    povSuggestionAbort.current = null;
    povSuggestionRequest.current += 1;
    if (shouldFetchPov) {
      const request = povSuggestionRequest.current;
      const controller = new AbortController();
      povSuggestionAbort.current = controller;
      const characterQuery = parsedSlash.namespace === 'pov' ? parsedSlash.arg : trimmedQuery;
      setPovSuggestions([]);
      setPovSuggestionsStatus('loading');
      setPovSuggestionsError(undefined);
      povSuggestionTimer.current = setTimeout(() => {
        void fetchAgentContextSuggestions(projectId, characterQuery, {
          limit: 50,
          kinds: ['character'],
          signal: controller.signal,
        }).then((result) => {
          if (request !== povSuggestionRequest.current) return;
          povSuggestionAbort.current = null;
          povSuggestionTimer.current = null;
          if (result.kind === 'ok') {
            setPovSuggestions(result.items);
            setPovSuggestionsStatus('ready');
          } else if (result.kind === 'unauthorized') {
            setPovSuggestionsStatus('unauthorized');
            setPovSuggestionsError('需要登录才能搜索叙事视角。');
          } else {
            setPovSuggestionsStatus('failed');
            setPovSuggestionsError(`叙事视角搜索失败：${result.detail}`);
          }
        }).catch((error: unknown) => {
          if (request !== povSuggestionRequest.current || controller.signal.aborted) return;
          povSuggestionAbort.current = null;
          povSuggestionTimer.current = null;
          setPovSuggestionsStatus('failed');
          setPovSuggestionsError(error instanceof Error ? error.message : '叙事视角搜索失败');
        });
      }, 120);
    } else {
      setPovSuggestionsStatus((current) => current === 'loading' ? 'idle' : current);
    }
    if (contextSuggestionTimer.current) {
      clearTimeout(contextSuggestionTimer.current);
      contextSuggestionTimer.current = null;
    }
    contextSuggestionAbort.current?.abort();
    contextSuggestionAbort.current = null;
    contextSuggestionRequest.current += 1;
    if (trigger !== '@') {
      setContextSuggestionsStatus((current) => current === 'loading' ? 'idle' : current);
      return;
    }
    setContextSuggestions([]);
    setContextSuggestionsHasMore(false);
    const request = contextSuggestionRequest.current;
    const controller = new AbortController();
    contextSuggestionAbort.current = controller;
    setContextSuggestionsStatus('loading');
    setContextSuggestionsError(undefined);
    contextSuggestionTimer.current = setTimeout(() => {
      void fetchAgentContextSuggestions(projectId, query, { limit: 50, signal: controller.signal })
        .then((result) => {
          if (request !== contextSuggestionRequest.current) return;
          contextSuggestionAbort.current = null;
          contextSuggestionTimer.current = null;
          if (result.kind === 'ok') {
            setContextSuggestions(result.items);
            setContextSuggestionsHasMore(result.hasMore);
            setContextSuggestionsStatus('ready');
            return;
          }
          if (result.kind === 'unauthorized') {
            setContextSuggestionsStatus('unauthorized');
            setContextSuggestionsError('需要登录才能搜索项目资料。');
            return;
          }
          setContextSuggestionsStatus('failed');
          setContextSuggestionsError(`项目资料搜索失败：${result.detail}`);
        })
        .catch((error: unknown) => {
          if (request !== contextSuggestionRequest.current || controller.signal.aborted) return;
          contextSuggestionAbort.current = null;
          contextSuggestionTimer.current = null;
          setContextSuggestionsStatus('failed');
          setContextSuggestionsError(error instanceof Error ? error.message : '项目资料搜索失败');
        });
    }, 120);
  }, [loadTargetChapters, projectId, sessionId]);

  const extraSlashMatch = useCallback((query: string) => {
    const trimmed = query.trim();
    if (!trimmed) return false;
    const parsed = parseSlashNamespace(trimmed);
    const docNeedle = (parsed.namespace === 'target' ? parsed.arg : trimmed).toLocaleLowerCase();
    if (docNeedle && targetDocuments.some((entry) =>
      entry.kind === 'document' && `${entry.name} ${entry.path}`.toLocaleLowerCase().includes(docNeedle),
    )) return true;
    if (docNeedle && targetChapters.some((chapter) =>
      `${chapter.title} ${chapter.note_path}`.toLocaleLowerCase().includes(docNeedle),
    )) return true;
    if (
      paletteTrigger === '/' &&
      (skillCatalogStatus === 'loading' || povSuggestionsStatus === 'loading' || targetChaptersLoading)
    ) return true;
    return false;
  }, [paletteTrigger, povSuggestionsStatus, skillCatalogStatus, targetChapters, targetChaptersLoading, targetDocuments]);

  const isBinaryThinkingMode = Boolean(
    settings?.reasoningEffortOptions.some((option) => option.value === 'enabled'),
  );
  const reasoningControlLabel = isBinaryThinkingMode ? '思考模式' : '思考强度';
  const selectedReasoningEffortLabel = selectedReasoningEffort
    ? settings?.reasoningEffortOptions.find((option) => option.value === selectedReasoningEffort)?.label
      ?? selectedReasoningEffort
    : null;

  const slashItems = useMemo<ComposerAutocompleteItem[]>(() => {
    const parsedSlash = parseSlashNamespace(slashQuery);
    const activeSkillArg = parsedSlash.namespace === 'skill' ? parsedSlash.arg : slashQuery.trim();
    const skillRowsServerMatched = Boolean(activeSkillArg) && lastSkillFetchQueryRef.current === activeSkillArg;
    const skillsAtLimit = selectedSkills.length >= MAX_SELECTED_SKILLS;
    const rows: ComposerAutocompleteItem[] = WORKFLOWS.map((item) => ({
      id: `workflow:${item.key}`,
      label: item.label,
      description: item.hint,
      keywords: item.keywords,
      commandHint: item.commandHint,
      group: '工作流',
      disabled: Boolean(item.needsSelection && !selection),
    }));
    rows.push({
      id: 'creation:guide',
      label: '新作品起步',
      description: '先梳理蓝图，再按你的选择建立资料；也可以直接试写',
      keywords: ['guide', 'start', 'new', 'onboarding'],
      commandHint: '/guide',
      group: '创作起步',
    });
    // HUP-09：这是作者**显式**选择"先拟一份执行计划"，不是普通发送触发；普通问答不受影响。
    rows.push({
      id: 'plan:draft',
      label: '拟定执行计划',
      description: '多步复杂任务先列出可审阅步骤与依赖；批准后才执行',
      keywords: ['plan'],
      commandHint: '/plan',
      group: '进阶任务编排',
    });
    rows.push(
      {
        id: 'agent:pov:author',
        label: '知识范围 · 作者',
        description: '按作者可用资料回答，不继承上一条任务的人物 POV',
        keywords: ['pov', 'perspective', 'view', 'author'],
        commandHint: '/pov',
        group: '叙事视角',
      },
    );
    povSuggestions.forEach((suggestion) => rows.push({
      id: `agent:pov:${suggestion.sourceId}`,
      label: `知识范围 · 人物 · ${suggestion.label}`,
      description: `本次请求以${suggestion.label}为叙述视角`,
      keywords: ['pov', 'perspective', 'view', 'character'],
      group: '叙事视角',
      disabled: !suggestion.selectable,
    }));
    if (povSuggestionsStatus === 'loading') {
      rows.push({
        id: 'agent:pov:loading',
        label: '正在读取角色视角…',
        group: '叙事视角',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    } else if (povSuggestionsStatus === 'failed' || povSuggestionsStatus === 'unauthorized') {
      rows.push({
        id: 'agent:pov:unavailable',
        label: povSuggestionsError || '角色视角暂不可用',
        group: '叙事视角',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    } else if (povSuggestions.some((suggestion) => suggestion.kind === 'character') && povSuggestions.length >= 50) {
      rows.push({
        id: 'agent:pov:search-more',
        label: '人物较多；可在 / 中搜索具体人物',
        description: '搜索后从知识范围菜单明确选择',
        group: '叙事视角',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    rows.push({
      id: 'goal:create',
      label: '开启目标模式',
      description: '长目标模式：为跨轮次创作设定可追踪的完成目标',
      keywords: ['goal', 'objective'],
      commandHint: '/goal',
      group: '进阶任务编排',
    });
    rows.push({
      id: 'target:none',
      label: '未指定目标',
      description: '工作流自行决定是否产生可写入成果',
      keywords: ['target', 'none'],
      commandHint: '/target',
      group: '目标',
    });
    rows.push({
      id: currentTargetChapterId ? `target:chapter:${currentTargetChapterId}` : 'target:current-chapter',
      label: '本章',
      description: currentTargetChapterId
        ? `成果目标：${currentTargetChapterLabel}；不会创建或切换任务`
        : '当前任务和视图都没有绑定章节',
      keywords: ['target', 'chapter'],
      group: '目标',
      disabled: !currentTargetChapterId,
    });
    targetChapters.forEach((chapter, index) => {
      if (chapter.chapter_id === currentTargetChapterId) return;
      rows.push({
        id: `target:chapter:${chapter.chapter_id}`,
        label: `第 ${index + 1} 章 · ${chapter.title}`,
        description: chapter.note_path,
        keywords: ['target', 'chapter'],
        group: '目标',
      });
    });
    if (targetChaptersHasMore) {
      rows.push({
        id: 'target:chapter:more',
        label: '仅显示前 50 章，请输入关键字缩小范围',
        group: '目标',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    const targetDocNeedle = (parsedSlash.namespace === 'target' ? parsedSlash.arg : slashQuery.trim()).toLocaleLowerCase();
    const matchedDocuments = targetDocNeedle
      ? targetDocuments.filter((entry) =>
          entry.kind === 'document' &&
          `${entry.name} ${entry.path}`.toLocaleLowerCase().includes(targetDocNeedle),
        )
      : targetDocuments;
    matchedDocuments.slice(0, 12).forEach((entry) => {
      if (entry.kind !== 'document' || !entry.documentId) return;
      rows.push({
        id: `target:document:${entry.documentId}`,
        label: `文档 · ${entry.name}`,
        description: entry.path,
        keywords: ['target', 'doc', 'document'],
        group: '目标',
      });
    });
    if (!targetDocNeedle && targetDocuments.length > 12) {
      rows.push({
        id: 'target:document:more',
        label: `还有 ${targetDocuments.length - 12} 份文档；输入文档名过滤`,
        group: '目标',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    rows.push({
      id: 'target:chapter-details',
      label: '本章任务详情',
      description: '查看章节目标；创建或切换任务仍需明确操作',
      keywords: ['target', 'chapter', 'task'],
      group: '目标',
    });
    rows.push({
      id: 'agent:settings',
      label: 'Agent 设置',
      description: '打开现有模型和 Agent 设置',
      keywords: ['settings', 'model', 'config', 'provider'],
      commandHint: '/settings',
      group: 'Agent',
    });
    rows.push({
      id: 'agent:compress-context',
      label: '压缩上下文',
      description: '生成对话摘要供你检查；确认后才用于后续回合',
      keywords: ['compact', 'compress', 'summarize', 'context'],
      commandHint: '/compact',
      group: 'Agent',
      disabled: sessionId === null,
    });
    const defaultReasoningValue = isBinaryThinkingMode
      ? settings?.effectiveReasoningEffort
      : settings?.reasoningEffort;
    const defaultReasoningLabel = settings?.reasoningEffortOptions.find(
      (option) => option.value === defaultReasoningValue,
    )?.label ?? defaultReasoningValue;
    const defaultReasoningDescription = defaultReasoningValue
      ? `当前模型默认：${defaultReasoningLabel}；仅影响本次请求`
      : isBinaryThinkingMode ? '使用模型设置中的默认思考模式' : '使用模型设置中的默认档位';
    rows.push({
      id: 'agent:effort:default',
      label: `${reasoningControlLabel} · 使用模型默认`,
      description: defaultReasoningDescription,
      keywords: ['effort', 'thinking', 'reasoning', 'think', 'default'],
      commandHint: '/effort',
      group: 'Agent 设置',
    });
    if (settingsStatus === 'ready' && settings) {
      settings.reasoningEffortOptions.forEach((option) => rows.push({
        id: `agent:effort:${option.value}`,
        label: `${reasoningControlLabel} · ${option.label}`,
        description: '仅影响本次请求',
        keywords: ['effort', 'thinking', 'reasoning', 'think', option.value],
        group: 'Agent 设置',
      }));
    }
    skillCatalog.forEach((skill) => {
      const alreadySelected = selectedSkills.some((item) => item.name === skill.name);
      rows.push({
        id: `agent:skill:${skill.name}`,
        label: `技能 · ${skill.name}`,
        description: skill.description,
        keywords: ['skill', 'skills', skill.name],
        serverMatched: skillRowsServerMatched,
        group: 'Agent 技能',
        disabled: skillsAtLimit && !alreadySelected,
      });
    });
    if (skillsAtLimit) {
      rows.push({
        id: 'agent:skills-limit',
        label: `单次最多选择 ${MAX_SELECTED_SKILLS} 个技能`,
        group: 'Agent 技能',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    if (skillCatalogStatus === 'loading') {
      rows.push({
        id: 'agent:skills-loading',
        label: '正在读取项目技能…',
        group: 'Agent 技能',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    } else if (skillCatalogStatus === 'failed' || skillCatalogStatus === 'unauthorized') {
      rows.push({
        id: 'agent:skills-unavailable',
        label: skillCatalogError || '项目技能暂不可用',
        group: 'Agent 技能',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    return rows;
  }, [
    currentTargetChapterId,
    currentTargetChapterLabel,
    selection,
    settings,
    settingsStatus,
    sessionId,
    selectedSkills,
    skillCatalog,
    skillCatalogError,
    skillCatalogStatus,
    povSuggestions,
    povSuggestionsError,
    povSuggestionsStatus,
    targetChapters,
    targetChaptersHasMore,
    targetDocuments,
    slashQuery,
    isBinaryThinkingMode,
    reasoningControlLabel,
  ]);
  const mentionItems = useMemo<ComposerAutocompleteItem[]>(() => {
    const rows: ComposerAutocompleteItem[] = contextSuggestions.map((suggestion) => ({
      id: `source:${suggestion.sourceId}`,
      label: suggestion.label,
      displayToken: `@${suggestion.label}`,
      description: [
        suggestion.detail,
        suggestion.requiresConfirmation ? '选择后请在预览中核对当前版本' : '',
      ].filter(Boolean).join(' · '),
      keywords: CONTEXT_KIND_KEYWORDS[suggestion.kind],
      group: CONTEXT_KIND_LABELS[suggestion.kind],
      icon: suggestion.kind,
      disabled: !suggestion.selectable,
    }));
    if (contextSuggestionsHasMore) {
      rows.push({
        id: 'source:more',
        label: '仅显示前 50 项，请输入更多关键字缩小范围',
        keepVisibleWhenFiltering: true,
        disabled: true,
      });
    }
    return rows;
  }, [contextSuggestions, contextSuggestionsHasMore]);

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
      setImportError('先选择或新建一个对话，再添加 Skill 压缩包。');
      return;
    }
    if (file.size <= 0 || file.size > 10 * 1024 * 1024) {
      setImportError(file.size <= 0 ? 'Skill 压缩包是空的。' : 'Skill 压缩包不能超过 10 MB。');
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
        setImportError('需要登录后才能添加 Skill 压缩包。');
      } else {
        setImportError(result.detail === 'network'
          ? '上传结果未确认，请重新添加这个压缩包。'
          : `Skill 压缩包上传失败：${result.detail}`);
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
    setReferenceNotice(null);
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
        setReferenceNotice(null);
      }
      return;
    }
    if (item.id === 'agent:pov:author') {
      setSelectedKnowledgeMode('author');
      setSelectedViewer(null);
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
      setWorkflow('');
      useAgentStore.getState().prefillComposer(CREATION_START_PROMPT, true);
      return;
    }
    if (item.id === 'plan:draft' || item.id === 'goal:create') {
      const isPlan = item.id === 'plan:draft';
      if (sessionId) { if (isPlan) requestPlanDraft(projectId, sessionId); else onOpenGoal?.(); }
      else if (!creatingUnboundSessionRef.current) {
        creatingUnboundSessionRef.current = true;
        setCreatingUnboundSession(true);
        void createAndOpen(projectId, isPlan ? '执行计划' : '创作目标', browsedChapterId, { authorizationMode: homeAuthMode }).then((created) => {
          if (!created) return;
          onSessionCreated?.(created);
          if (isPlan) requestPlanDraft(projectId, created);
          else onOpenGoal?.();
        }).finally(() => { creatingUnboundSessionRef.current = false; setCreatingUnboundSession(false); });
      }
      return;
    }
    if (item.id.startsWith('workflow:')) {
      const option = WORKFLOWS.find((row) => `workflow:${row.key}` === item.id);
      if (!option || unavailableWorkflows.includes(option.id)) return;
      setWorkflow(option.id);
      setWorkflowNotice(null);
      return;
    }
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

  async function send(submittedText?: string) {
    if (onBeforeSubmit?.() === false) return;
    if (uploadingSkillArchive || (sessionId === null && creatingUnboundSessionRef.current)) return;
    const creatingFirstConversation = sessionId === null;
    const submittedDraft = (submittedText ?? (sessionId ? draft : unboundDraft)).trim();
    const submissionStartedAt = Date.now();
    let targetSessionId = sessionId;
    let createdConversationActivated = false;
    let optimisticMessageId: string | null = null;
    let submittedAt: number | undefined;
    if (creatingFirstConversation) {
      creatingUnboundSessionRef.current = true;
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
      } else if (unboundDraft === '') {
        setUnboundDraft(submittedDraft);
      }
    };

    const settleOptimisticMessage = (outcome: string) => {
      if (!targetSessionId || !optimisticMessageId || outcome === 'preparing') return;
      if (outcome === 'outcome-unknown') {
        setOptimisticMessageStatus(targetSessionId, optimisticMessageId, 'checking');
        restoreSubmittedDraft();
        return;
      }
      clearOptimisticMessage(targetSessionId, optimisticMessageId);
      if (outcome !== 'accepted') restoreSubmittedDraft();
    };

    const clearOneTurnState = () => {
      setWorkflow('');
      setSelectedReferences([]);
      setSelectedSkills([]);
      setSelectedReasoningEffort(null);
      setSkillArchiveAttachment(null);
      setLockedSelection(null);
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
      if (useAgentStore.getState().pending[targetSessionId]) {
        activateCreatedConversation();
        const outcome = await submit(projectId, targetSessionId);
        if (outcome === 'accepted') clearOneTurnState();
        return;
      }

      const requestContext: Omit<AgentContextSelection, 'contextPreparationId' | 'contextFingerprint'> = {
        scene: contextScene,
        knowledgeMode,
        workScope,
        ...(policyChapterId ? { chapterId: policyChapterId } : {}),
        sourceIds: sourceIdsFor(fixedSourceIds),
        excludedSourceIds,
        ...(storyPositionId ? { storyPositionId } : {}),
        ...(readerPositionId ? { readerPositionId } : {}),
        ...(viewerEntityId ? { viewerEntityId } : {}),
        ...(targetSelection
          ? { targetSelection: { kind: targetSelection.kind, id: targetSelection.id } }
          : {}),
        ...(selectedReasoningEffort ? { reasoningEffort: selectedReasoningEffort } : {}),
        ...(selectedSkills.length
          ? { skills: selectedSkills.map(({ name, fingerprint }) => ({ name, fingerprint })) }
          : {}),
      };
      const requiresContextPreparation = Boolean(
        workflow ||
          selection ||
          knowledgeMode === 'character' ||
          referenceOpen ||
          sourceIdsFor(fixedSourceIds).length ||
          excludedSourceIds.length,
      );
      submittedAt = submissionStartedAt;
      const submittedPrompt = submittedDraft
        ? skillArchiveAttachment
          ? `${submittedDraft}\n\n附件：${skillArchiveAttachment.filename}`
          : submittedDraft
        : skillArchiveAttachment
          ? `请安装附件中的 Skill 压缩包：${skillArchiveAttachment.filename}`
          : submittedDraft;
      optimisticMessageId = beginOptimisticMessage(targetSessionId, submittedPrompt, submittedAt);
      setDraft(targetSessionId, '');
      if (creatingFirstConversation && requiresContextPreparation) {
        preserveReferenceRequestForSession.current = { projectId, sessionId: targetSessionId };
      }
      activateCreatedConversation();
      if (!requiresContextPreparation) {
        const outcome = await submit(
          projectId,
          targetSessionId,
          selection,
          requestContext,
          skillArchiveAttachment ? [skillArchiveAttachment] : undefined,
          { submittedContent: submittedDraft, submittedAt, draftSnapshot: submittedDraft },
        );
        settleOptimisticMessage(outcome);
        if (outcome === 'accepted') clearOneTurnState();
        return;
      }

      const key = contextKeyFor(fixedSourceIds, excludedSourceIds);
      const existingPreview =
        referencePreview?.key === key && referencePreview.status === 'ready' ? referencePreview.preview : undefined;
      const request = ++referenceRequest.current;
      setReferencePreview({ key, status: 'preparing' });
      const fresh = await previewAgentContext(
        projectId,
        targetSessionId,
        contextFor(fixedSourceIds, excludedSourceIds),
      );
      if (request !== referenceRequest.current) {
        settleOptimisticMessage('failed');
        return;
      }
      if (fresh.kind !== 'ok') {
        const status = fresh.kind === 'unauthorized' ? 'unauthorized' : fresh.kind === 'refused' ? 'refused' : 'failed';
        const detail =
          fresh.kind === 'failed'
            ? fresh.detail
            : fresh.kind === 'refused'
              ? fresh.message
              : fresh.kind === 'not-found'
                ? '当前项目或章节不存在'
                : undefined;
        setReferencePreview({ key, status, detail });
        settleOptimisticMessage('failed');
        return;
      }
      setReferencePreview({ key, status: 'ready', preview: fresh.preview });
      if (
        existingPreview &&
        (existingPreview.preparation_id !== fresh.preview.preparation_id ||
          existingPreview.fingerprint !== fresh.preview.fingerprint)
      ) {
        setReferenceNotice('资料有更新，请确认后再发送。');
        settleOptimisticMessage('context-stale');
        return;
      }
      const outcome = await submit(projectId, targetSessionId, selection, {
        ...requestContext,
        contextPreparationId: fresh.preview.preparation_id,
        contextFingerprint: fresh.preview.fingerprint,
      }, skillArchiveAttachment ? [skillArchiveAttachment] : undefined, {
        submittedContent: submittedDraft,
        submittedAt,
        draftSnapshot: submittedDraft,
      });
      settleOptimisticMessage(outcome);
      if (outcome === 'accepted') clearOneTurnState();
      if (outcome === 'context-stale') {
        setReferenceOpen(true);
        setReferenceNotice('资料有更新，请确认后再发送。');
        void refreshReference().then(() => {
          setReferenceNotice('资料有更新，请确认后再发送。');
        });
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : '未知错误';
      const pending = targetSessionId ? useAgentStore.getState().pending[targetSessionId] : null;
      useAgentStore.setState({
        detail: pending
          ? '提交状态未确认。输入已保留，可在对话中核对并重试原请求。'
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
        creatingUnboundSessionRef.current = false;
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
    if (!sessionId || !runningTurnId || !draft.trim() || stopping || submitting || retryPending) return;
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
        setImportError('Skill 压缩包请一次添加一个；Markdown 文档可以多选导入。');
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
      useAgentStore.setState({ detail: `取消上下文准备失败：${message}` });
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
          <span>这条任务绑定的是另一章，而你在看本章的蓝图。</span>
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
            新建本章会话
          </Button>
        </div>
      ) : null}
      {chapterOpen ? (
        <ChapterTaskPanel
          projectId={projectId}
          sessionId={sessionId}
          chapterId={targetSelection?.kind === 'chapter' ? targetSelection.id : session?.chapter_id ?? null}
          referencePreview={chapterReferencePreview}
          referenceState={chapterReferenceState}
          onRefreshReferences={refreshChapterReferences}
          onOpenDocument={onOpenDocument ?? NOOP_OPEN_DOCUMENT}
          onOpenBlueprint={onOpenBlueprint}
          onSessionCreated={onSessionCreated ?? NOOP_SESSION_CREATED}
          modelSummary={chapterModelSummary}
          showToggle={false}
        />
      ) : null}
      {targetSelection ? (
        <div role="status" aria-label="产物目标" className="flex flex-wrap items-center gap-2 rounded-control bg-accent-tint px-3 py-2 text-ui text-ink">
          <span>目标：{targetSelection.label}</span>
          <span className="text-meta text-ink-3">持续生效，直至清除</span>
          {targetSelection.kind === 'chapter' ? (
            <button
              type="button"
              aria-label="打开本章任务详情"
              className="rounded-full px-2 py-1 text-accent-ink hover:bg-hover"
              onClick={() => setChapterOpen((open) => !open)}
            >
              本章任务详情
            </button>
          ) : null}
          <button
            type="button"
            className="rounded-full px-2 py-1 text-accent-ink hover:bg-hover"
            onClick={() => setTargetSelection(null)}
          >
            清除目标
          </button>
        </div>
      ) : null}
      {taskBinding ? (
        <div role="status" aria-label="批次执行目标" className="flex flex-wrap items-center gap-2 rounded-control bg-accent-tint px-3 py-2 text-ui text-ink">
          <span>本条消息将登记到批次目标：{taskBinding.label}</span>
          <button
            type="button"
            className="rounded-full px-2 py-1 text-accent-ink hover:bg-hover"
            onClick={() => setTaskBinding(null)}
          >
            取消目标绑定
          </button>
        </div>
      ) : null}
      {selection ? (
        <div className="rounded-control border border-line bg-inset p-2.5" data-testid="composer-selection-context">
          <p className="flex flex-wrap items-center gap-2 text-meta text-ink-3">
            <span className="rounded-chip bg-surface px-2 py-0.5">
              选段：{selection.path} 第 {selection.start + 1}–{selection.end} 字
            </span>
            <span className="max-w-[46ch] truncate">
              “{selection.text.slice(0, 40)}
              {selection.text.length > 40 ? '…' : ''}”
            </span>
            {selection.dirty ? <span className="text-orange">草稿未保存</span> : null}
            <span>随消息发送；结果仍由你审阅</span>
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2" role="group" aria-label="选段操作">
            <span className="mr-1 text-meta text-ink-3">针对这段：</span>
            <button
              type="button"
              aria-pressed={lockedSelection !== null}
              disabled={submitting || retryPending}
              onClick={() => setLockedSelection((current) => current ? null : liveSelection)}
              className={cn(
                'min-h-8 rounded-full border px-3 text-ui font-medium transition-colors disabled:opacity-50',
                lockedSelection !== null
                  ? 'border-accent bg-accent-tint text-accent-ink'
                  : 'border-line bg-surface text-ink-2 hover:bg-hover',
              )}
            >
              {lockedSelection !== null ? '取消锁定' : '锁定选段'}
            </button>
            <button
              type="button"
              aria-pressed={workflow === 'rewrite_selection'}
              disabled={submitting || retryPending}
              onClick={() => {
                setWorkflow('rewrite_selection');
                setWorkflowNotice(null);
              }}
              className={cn(
                'min-h-8 rounded-full border px-3 text-ui font-medium transition-colors disabled:opacity-50',
                workflow === 'rewrite_selection'
                  ? 'border-accent bg-accent-tint text-accent-ink'
                  : 'border-line bg-surface text-ink-2 hover:bg-hover',
              )}
            >
              局部重写
            </button>
            <button
              type="button"
              aria-pressed={workflow === 'continuity_check'}
              disabled={submitting || retryPending}
              onClick={() => {
                setWorkflow('continuity_check');
                setWorkflowNotice(null);
              }}
              className={cn(
                'min-h-8 rounded-full border px-3 text-ui font-medium transition-colors disabled:opacity-50',
                workflow === 'continuity_check'
                  ? 'border-accent bg-accent-tint text-accent-ink'
                  : 'border-line bg-surface text-ink-2 hover:bg-hover',
              )}
            >
              审校并修订
            </button>
          </div>
        </div>
      ) : null}

      {referenceOpen && typeof document !== 'undefined' ? createPortal(
          <section
            ref={referencePanelRef}
            id="composer-reference-panel"
            aria-label="本次参考资料详情"
            role="dialog"
            aria-modal="false"
            data-testid="context-reference-panel"
            style={{
              position: 'fixed',
              left: `${referencePanelPosition.left}px`,
              top: `${referencePanelPosition.top}px`,
              width: `${referencePanelPosition.width}px`,
              maxHeight: `${referencePanelPosition.maxHeight}px`,
            }}
            className="composer-reference-panel z-50 flex min-w-0 flex-col overflow-hidden rounded-window bg-surface text-ui text-ink shadow-overlay outline-none"
          >
            <header className="flex shrink-0 items-center justify-between gap-3 border-b border-line-soft px-3.5 py-3">
              <div className="min-w-0">
                <h2 className="text-ui font-medium text-ink">参考资料</h2>
                <p className="mt-1 text-meta text-ink-3">这条消息会用到的资料</p>
              </div>
              <button
                type="button"
                aria-label="关闭本次参考资料详情"
                onClick={() => closeReferencePanel(true)}
                className="flex size-7 shrink-0 items-center justify-center rounded-full text-ink-3 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                ×
              </button>
            </header>
            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-3.5">
              <p className="text-ui leading-5 text-ink-2">
                这些资料会和消息一起发给 Agent，帮助它了解故事背景。
              </p>
              <Suspense fallback={<p role="status" className="text-meta text-ink-3">正在打开进度选择…</p>}>
                <LazyReferenceProgressControls
                  storyPositionId={storyPositionId}
                  readerPositionId={readerPositionId}
                  storyPositions={storyPositions}
                  disabled={retryPending || positionsStatus !== 'ready'}
                  onStoryPositionChange={(positionId) => {
                    setStoryPositionId(positionId);
                    void refreshReference(fixedSourceIds, excludedSourceIds, positionId);
                  }}
                  onReaderPositionChange={(positionId) => {
                    setReaderPositionId(positionId);
                    void refreshReference(fixedSourceIds, excludedSourceIds, storyPositionId, positionId);
                  }}
                />
              </Suspense>
              {positionsStatus === 'loading' ? <p role="status" className="text-meta text-ink-3">正在读取故事进度…</p> : null}
              {positionsStatus === 'unauthorized' ? <p role="alert" className="text-meta text-orange">登录后才能选择故事进度。</p> : null}
              {positionsStatus === 'failed' ? <p role="alert" className="text-meta text-orange">故事进度读取失败，请稍后重试。</p> : null}
              {staleReference ? (
                <p role="status" className="text-meta text-orange">资料有变化，请更新后再发送。</p>
              ) : null}
              {referenceNotice ? <p role="status" className="text-meta text-orange">{referenceNotice}</p> : null}
              {currentReference?.status === 'preparing' ? <p role="status" className="text-meta text-ink-3">正在整理资料…</p> : null}
              {currentReference?.status === 'canceled' ? <p role="status" className="text-meta text-ink-3">准备已暂停，点“更新资料”继续。</p> : null}
              {currentReference?.status === 'unauthorized' ? <p role="alert" className="text-meta text-orange">请先登录，再查看资料。</p> : null}
              {currentReference?.status === 'refused' || currentReference?.status === 'failed' ? (
                <p role="alert" className="text-meta text-orange">暂时读不到这些资料，请重试。</p>
              ) : null}
              <button
                type="button"
                disabled={retryPending || sessionId === null || currentReference?.status === 'preparing'}
                onClick={() => void refreshReference()}
                className="self-start rounded-full border border-line-soft bg-inset/60 px-3 py-1.5 text-ui text-ink transition-colors hover:border-line hover:bg-hover disabled:opacity-50"
              >
                {currentReference?.status === 'preparing' ? '正在更新…' : '更新资料'}
              </button>
              {currentReference?.status === 'ready' && currentReference.preview ? (
                <>
                  <section data-testid="reference-budget" className="rounded-control border border-line-soft bg-inset/70 px-3 py-2 text-ui text-ink-2">
                    本次会参考 {currentReference.preview.budget.selected_count} 项资料。
                    {currentReference.preview.coverage_gaps.length > 0 ? (
                      <ul aria-label="覆盖缺口" className="mt-1 list-disc space-y-1 pl-5 text-meta text-ink-2">
                        {currentReference.preview.coverage_gaps.map((gap, index) => (
                          <li key={`${gap.kind}-${index}`}>
                            <span className="font-medium">{gap.kind}</span>：{gap.detail}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </section>
                  <details className="rounded-control border border-line-soft">
                    <summary className="cursor-pointer px-2.5 py-2 text-ui text-ink-2 marker:text-ink-3">
                      查看资料清单（{currentReference.preview.budget.selected_count} 项）
                    </summary>
                    <section aria-label="会参考的资料" data-testid="reference-included" className="border-t border-line-soft p-2">
                      <ul className="space-y-1">
                        {currentReference.preview.manifest.filter((row) => row.selected).map((row) => {
                          const pinned = fixedSourceIds.includes(row.source_id);
                          const mentioned = selectedReferences.some((item) => item.sourceId === row.source_id);
                          const label = contextSourceLabel(row);
                          return (
                            <li key={row.source_id}>
                              <article data-testid="context-source-card" className="flex min-w-0 items-center gap-2 rounded-control px-2 py-1.5 hover:bg-hover">
                                <strong title={label} className="min-w-0 flex-1 truncate font-medium text-ink">{label}</strong>
                                {mentioned ? <span className="shrink-0 text-meta text-accent-ink">本条引用</span> : pinned ? <span className="shrink-0 text-meta text-ink-3">已固定</span> : null}
                                <div className="flex shrink-0 items-center gap-1">
                                  {mentioned ? null : (
                                    <button
                                      type="button"
                                      aria-label={(pinned ? '取消固定 ' : '固定 ') + label}
                                      disabled={retryPending || currentReference.status === 'preparing'}
                                      onClick={() => toggleFixedSource(row.source_id)}
                                      className="rounded-full px-2 py-1 text-meta text-ink-3 hover:bg-inset hover:text-ink disabled:opacity-50"
                                    >
                                      {pinned ? '取消固定' : '固定'}
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    aria-label={'暂不参考 ' + label}
                                    disabled={retryPending || currentReference.status === 'preparing'}
                                    onClick={() => toggleExcludedSource(row.source_id)}
                                    className="rounded-full px-2 py-1 text-meta text-ink-3 hover:bg-inset hover:text-ink disabled:opacity-50"
                                  >
                                    暂不参考
                                  </button>
                                </div>
                              </article>
                            </li>
                          );
                        })}
                      </ul>
                      {currentReference.preview.manifest.some((row) => row.selected) ? null : (
                        <p className="px-2 py-2 text-meta text-ink-3">暂时没有匹配的资料。</p>
                      )}
                    </section>
                  </details>
                  {currentReference.preview.manifest.some((row) => !row.selected) ? (
                    <details className="rounded-control border border-line-soft">
                      <summary className="cursor-pointer px-2.5 py-2 text-ui text-ink-2 marker:text-ink-3">
                        暂不参考（{currentReference.preview.manifest.filter((row) => !row.selected).length} 项）
                      </summary>
                      <section aria-label="暂不参考的资料" data-testid="reference-excluded" className="border-t border-line-soft p-2">
                        <ul className="space-y-1">
                          {currentReference.preview.manifest.filter((row) => !row.selected).map((row) => {
                            const label = contextSourceLabel(row);
                            return (
                              <li key={row.source_id} className="flex min-w-0 items-center gap-2 rounded-control px-2 py-1.5 hover:bg-hover">
                                <strong title={label} className="min-w-0 flex-1 truncate font-medium text-ink">{label}</strong>
                                <span className="shrink-0 text-meta text-ink-3">{row.omitted_reason || '未纳入'}</span>
                                <button
                                  type="button"
                                  aria-label={'重新参考 ' + label}
                                  disabled={retryPending || currentReference.status === 'preparing'}
                                  onClick={() => toggleExcludedSource(row.source_id)}
                                  className="shrink-0 rounded-full px-2 py-1 text-meta text-accent-ink hover:bg-inset disabled:opacity-50"
                                >
                                  重新加入
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                      </section>
                    </details>
                  ) : null}
                </>
              ) : null}
            </div>
          </section>,
          document.body,
        ) : null}

      {/* 工作流、目标与 Agent 设置由 slash 菜单按需选择；常驻行保留文档导入、参考范围、授权、模型、字数和发送。 */}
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

      {safePrefill ? <section aria-label="保留已有创作要求" className="flex flex-wrap items-center gap-2 py-2 text-ui text-ink-2">
        <p>输入框已有内容。如何放入新的创作请求？</p>
        <Button size="sm" className="min-h-11" onClick={() => acceptSafePrefill(true)}>追加到末尾</Button>
        <Button size="sm" variant="quiet" className="min-h-11" onClick={() => acceptSafePrefill(false)}>替换输入内容</Button>
        <Button size="sm" variant="quiet" className="min-h-11" onClick={() => { setSafePrefill(null); setSafeGuideTarget(null); }}>保留原内容</Button>
      </section> : null}
      {workflowNotice ? (
        <p role="alert" className="text-orange">
          {workflowNotice}
        </p>
      ) : null}

      <input
        ref={documentImportInput}
        type="file"
        accept=".md,text/markdown,.zip,application/zip,application/x-zip-compressed"
        multiple
        aria-label="选择文档或 Skill 压缩包"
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
          正在上传并解析 Skill 压缩包…
        </p>
      ) : null}
      {importError ? (
        <p role="alert" className="rounded-control border border-red/30 bg-red-tint/60 px-3 py-2 text-ui text-red">{importError}</p>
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

      {workflow === '' && knowledgeMode === 'author' ? <CreationGuidance
        key={projectId + ':' + (sessionId ?? '')}
        projectId={projectId} sessionId={sessionId}
        refreshKey={contextProjection?.order.map(id => contextProjection.turns[id]?.outcome ?? '').join('|') ?? ''}
        currentChapterId={targetSelection?.kind === 'chapter' ? targetSelection.id : currentTargetChapterId}
        onRequestDraft={(chapterId) => {
          const text = AGENT_WORKFLOW_PRESETS[0].prompt;
          if ((sessionId ? useAgentStore.getState().drafts[sessionId] ?? '' : unboundDraft).trim()) {
            setSafeGuideTarget(chapterId); setSafePrefill(text);
          } else {
            applyGuideDraftTarget(chapterId);
            if (sessionId) setDraft(sessionId, text); else setUnboundDraft(text);
            setPrefillToken(value => value + 1);
          }
        }}
        onOpenBlueprint={onOpenGuideBlueprint}
        onOpenMaterials={onOpenGuideMaterials}
      /> : null}
      <ComposerReferenceStrip visible={!referenceOpen && Boolean(selectedReferences.length || workflow || knowledgeMode === 'character' || selection)} status={currentReference?.status ?? 'idle'} selectedCount={currentReference?.preview?.budget.selected_count ?? 0} notice={referenceOpen ? null : (staleReference ? '资料有变化，点击核对' : referenceNotice)} onOpenDetails={toggleReferencePanel} />
      <PromptBar
        controls={
          <>
            <AuthorizationModeControl
              value={session?.authorization_mode ?? homeAuthMode}
              disabled={retryPending}
              onChange={(authorizationMode) => { if (sessionId) void setMode(projectId, sessionId, authorizationMode); else setHomeAuthMode(authorizationMode); }}
            />
            <button type="button" ref={setReferencePanelAnchor} disabled={retryPending} onClick={toggleReferencePanel} aria-label="管理自动参考范围" aria-haspopup="dialog" aria-expanded={referenceOpen} aria-controls="composer-reference-panel" title="管理自动参考范围" data-testid="reference-panel-toggle" className={cn(COMPOSER_TOOL_CONTROL, referenceOpen && 'border-line-strong bg-hover text-ink')}>
              <Filter aria-hidden className={COMPOSER_TOOL_ICON} />
              {/* 漏斗单独出现读不出"参考范围"（2026-12-14）。 */}
              <span>参考</span>
              {currentReference?.status === 'ready' && currentReference.preview?.budget.selected_count ? (
                <span className="text-meta text-ink-3 tabular-nums">
                  · {currentReference.preview.budget.selected_count}
                </span>
              ) : null}
            </button>
            <KnowledgeScopePicker
              projectId={projectId}
              mode={knowledgeMode}
              compactLabel={knowledgeScopeCompactLabel}
              fullLabel={knowledgeScopeLabel}
              selectedViewer={selectedViewer}
              onSelect={(choice) => {
                if (choice === 'inherit') {
                  setSelectedKnowledgeMode(null);
                  setSelectedViewer(null);
                  setReferenceNotice(null);
                } else if (choice === 'author') {
                  setSelectedKnowledgeMode('author');
                  setSelectedViewer(null);
                  setReferenceNotice(null);
                } else {
                  selectViewerSuggestion(choice);
                }
              }}
            />
          </>
        }
        autocompleteItems={paletteTrigger === '/' ? slashItems : mentionItems}
        mentionAutocompleteItems={mentionItems}
        slashAutocompleteItems={slashItems}
        extraSlashMatch={extraSlashMatch}
        onAttach={() => documentImportInput.current?.click()}
        onDropFiles={handleSelectedFiles}
        attachDisabled={importingDocuments || uploadingSkillArchive || submitting || retryPending || creatingUnboundSession || optimisticMessage?.status === 'running'}
        canSubmitWithoutText={skillArchiveAttachment !== null}
        onAutocompleteQueryChange={onAutocompleteQueryChange}
        onAutocompleteSelect={handleAutocompleteSelect}
      value={sessionId ? draft : unboundDraft}
        onChange={(value) => {
          if (referenceOpen) closeReferencePanel();
          if (sessionId) setDraft(sessionId, value);
          else setUnboundDraft(value);
        }}
        onSubmit={send}
        onStop={runningTurnId ? stopRunningTurn : submissionPreparing ? stopPreparingSubmission : undefined}
        onStopAndSend={runningTurnId ? stopAndSendCurrentDraft : undefined}
        stopLabel="中止"
        stopping={stopping}
        contexts={[
          ...(selection ? [{ id: selection.documentId, label: selection.path }] : []),
          ...selectedReferences.map((item) => ({
            id: item.sourceId,
            label: `${CONTEXT_KIND_LABELS[item.kind]}：${item.label}`,
          })),
          ...selectedSkills.map((item) => ({ id: `skill:${item.name}`, label: `技能 · ${item.name}` })),
          ...(selectedReasoningEffortLabel
            ? [{ id: 'reasoning-effort', label: `${reasoningControlLabel} · ${selectedReasoningEffortLabel}` }]
            : []),
          ...(skillArchiveAttachment
            ? [{ id: 'skill-archive', label: `Skill ZIP · ${skillArchiveAttachment.filename}` }]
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
          if (selection?.documentId === id) {
            if (lockedSelection) setLockedSelection(null);
            if (liveSelection?.documentId === id) {
              useDocumentsStore.getState().setSelection(activeDocumentId ?? '', null);
            }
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
        disabled={blocked !== null || uploadingSkillArchive || creatingUnboundSession || optimisticMessage?.status === 'running'}
        disabledReason={uploadingSkillArchive ? '正在上传 Skill 压缩包…' : creatingUnboundSession ? '正在开始对话…' : blocked}
        submitting={submitting || creatingUnboundSession}
        retryPending={retryPending}
        focusToken={prefillToken}
        error={blocked === null && detail !== '' ? detail : null}
        footer={<ComposerFooter projectId={projectId} sessionId={sessionId} projection={contextProjection} />} autocompleteLoading={paletteTrigger === '@' && contextSuggestionsStatus === 'loading'}
        autocompleteError={paletteTrigger === '@' ? contextSuggestionsError : undefined}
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
