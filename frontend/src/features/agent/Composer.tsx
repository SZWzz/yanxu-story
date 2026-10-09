import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { PromptBar, type ModelSummary } from '../../components/ui/PromptBar';
import { Button } from '../../components/ui/Button';
import { ModelPickerDialog } from './ModelPickerDialog';
import { AUTHORIZATION_MODE_OPTIONS, AuthorizationModeControl } from './AuthorizationModeControl';
import { ChapterTaskPanel } from './ChapterTaskPanel';
import { selectionContext, useDocumentsStore } from '../../state/documents';
import { useTreeStore } from '../../state/tree';
import { flattenTree } from '../../domain/tree';
import { useAgentStore, type AgentContextSelection } from '../../state/agent';
import { useSettingsStore } from '../../state/settings';
import { cn } from '../../lib/utils';
import {
  cancelAgentContextCompression,
  confirmAgentContextCompression,
  createAgentContextCompression,
  fetchAgentContextSuggestions,
  fetchAgentContextCompression,
  fetchLatestAgentContextCompression,
  fetchAgentSkills,
  previewAgentContext,
  type AgentContextCompressionOperation,
  type AgentContextCompressionResult,
  type AgentSkillDescriptor,
  type AgentContextSuggestion,
  type AgentContextSuggestionKind,
  type AgentContextPreview,
  type AgentWorkflow,
} from '../../services/agent';
import {
  fetchStoryPositions,
  type StoryPositionRow,
} from '../../services/story';
import type { ModelSettings, SettingsStatus } from '../../state/settings';
import { fetchBlueprintChapters } from '../blueprint/services';
import type { BlueprintChapterSummary } from '../blueprint/types';
import type { ComposerAutocompleteItem } from '../../components/ui/ComposerAutocomplete';
import {
  DOCUMENT_IMPORT_MAX_ITEMS,
  DOCUMENT_IMPORT_MAX_ITEM_BYTES,
  type ImportItemResult,
} from '../../services/documents';

type ReferencePreviewState = {
  key: string;
  status: 'preparing' | 'ready' | 'failed' | 'canceled' | 'unauthorized' | 'refused';
  preview?: AgentContextPreview;
  detail?: string;
};

/**
 * 「读到了但没配」「还没读到」「读失败了」「要登录」是四件不同的事，必须说四句话。
 *
 * 这一格原本是 `models={[]}` 一个字面量 —— 于是无论服务端配没配，界面都写「未配置模型」。
 * F01 实测到最坏的一种：桩 provider 已经写进服务端配置且写入成功，屏幕上仍然是那句假话。
 * 判据按服务端真形状来（空 vault 实测 `status:"offline"`、`model:""`），不靠"有没有数组"。
 */
export function modelSummaryOf(status: SettingsStatus, settings: ModelSettings | null): ModelSummary {
  if (status === 'unauthorized') return { label: '需要登录才能读取模型配置', tone: 'warn' };
  if (status === 'failed') return { label: '读取模型配置失败，可在设置里重试', tone: 'error' };
  if (status !== 'ready' || settings === null) return { label: '模型配置读取中…', tone: 'neutral' };
  if (settings.status === 'offline' || settings.model.trim() === '') return { label: '未配置模型', tone: 'warn' };
  return { label: settings.model, tone: 'ok' };
}

const NOOP_OPEN_DOCUMENT = (_path: string) => {};
const NOOP_SESSION_CREATED = (_sessionId: string) => {};
let importBatchSequence = 0;
function nextImportBatchId() {
  importBatchSequence += 1;
  return `import-${Date.now().toString(36)}-${importBatchSequence.toString(36)}`;
}

function newContextCompressionId() {
  const random = globalThis.crypto;
  return `compress-${random && typeof random.randomUUID === 'function'
    ? random.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`}`;
}

const IMPORT_STATUS_LABELS: Record<ImportItemResult['status'], string> = {
  imported: '已导入',
  skipped: '已跳过',
  conflict: '名称冲突',
  rejected: '未导入',
};

type ComposerImportFeedback = ImportItemResult | {
  path: string;
  status: 'unknown';
  error_code?: string;
};

const CONTEXT_KIND_LABELS: Record<AgentContextSuggestionKind, string> = {
  document: '文档',
  chapter: '章节',
  character: '角色',
  world: '世界',
  world_rule: '世界规则',
  place: '地点',
  entity: '项目资料',
  blueprint: '蓝图',
};

type ComposerTarget = {
  kind: 'chapter' | 'document';
  id: string;
  label: string;
};

/**
 * The three tasks this version delivers, plus the plain answer they displaces
 * (main plan §「本版交付三类真实任务」). Choosing one is not cosmetics: it decides what
 * kind of artifact the run produces and therefore where the author may apply it, so the
 * hint text is the promise the composer makes before sending.
 */
const WORKFLOWS: ReadonlyArray<{
  id: AgentWorkflow;
  label: string;
  hint: string;
  needsSelection?: boolean;
}> = [
  { id: '', label: '普通回答', hint: '不绑定目标；成果可以读、精修，或改绑到一份文档后整篇写入' },
  {
    id: 'continue_chapter',
    label: '续写本章',
    hint: '接着任务绑定的章节往后写；应用只追加，不替换已有正文',
  },
  {
    id: 'rewrite_selection',
    label: '局部重写',
    hint: '只替换你引用的那一段；先在文稿里选中一段',
    needsSelection: true,
  },
  {
    id: 'continuity_check',
    label: '连续性检查',
    hint: '对照设定、事实与伏笔列出冲突条目和建议；报告不能「应用」到文件上',
  },
];

export function Composer({
  projectId,
  sessionId,
  onOpenSettings,
  onOpenDocument,
  onOpenBlueprint,
  onSessionCreated,
  browsedChapterId = null,
  onSelectTask,
}: {
  projectId: string;
  sessionId: string | null;
  /** 未配置模型时打开连接设置；已配置时可从当前服务商清单中选择模型。 */
  onOpenSettings: () => void;
  onOpenDocument?: (path: string) => void;
  /** 打开本章蓝图（B13）：由 shell 切到蓝图面并带上这一章的作用域。 */
  onOpenBlueprint?: (chapterId: string) => void;
  onSessionCreated?: (sessionId: string) => void;
  /**
   * 作者此刻在蓝图面看的那一章（B10）：与这条任务绑定的章不同时，先把选择摆出来，
   * 不把要求惄惄发给另一章。
   */
  browsedChapterId?: string | null;
  /** 切到另一条任务（不一致时「切到本章任务」用的就是它）。 */
  onSelectTask?: (sessionId: string) => void;
}) {
  const draft = useAgentStore((state) => (sessionId ? state.drafts[sessionId] ?? '' : ''));
  const settingsStatus = useSettingsStore((state) => state.status);
  const settings = useSettingsStore((state) => state.settings);
  const saveModelSettingsPatch = useSettingsStore((state) => state.save);
  const modelSettingsSaving = useSettingsStore((state) => state.saving);
  const chapterModelSummary = useMemo(() => modelSummaryOf(settingsStatus, settings), [settingsStatus, settings]);
  const contextInputTokens = useAgentStore((state) => {
    const projection = sessionId ? state.streams[sessionId]?.projection : undefined;
    if (!projection) return null;
    for (let turnIndex = projection.order.length - 1; turnIndex >= 0; turnIndex -= 1) {
      const turn = projection.turns[projection.order[turnIndex]];
      if (!turn) continue;
      const attempts = [...turn.attempts].sort((left, right) => right.attempt_no - left.attempt_no);
      for (const attempt of attempts) {
        const usage = attempt.usage;
        if (!usage) continue;
        if (typeof usage.max_input_tokens === 'number' && Number.isFinite(usage.max_input_tokens)) {
          return Math.max(0, usage.max_input_tokens);
        }
        // Older stored attempts only have a sum. It is exact context size when
        // the Agent made one provider request; multi-request sums are not.
        if (usage.requests === 1 && typeof usage.input_tokens === 'number' && Number.isFinite(usage.input_tokens)) {
          return Math.max(0, usage.input_tokens);
        }
        return null;
      }
    }
    return null;
  });
  const contextUsage = contextInputTokens !== null && settings?.contextWindow && settings.contextWindow > 0
    ? { usedTokens: contextInputTokens, contextWindow: settings.contextWindow }
    : null;
  const [modelPickerAnchor, setModelPickerAnchor] = useState<HTMLButtonElement | null>(null);
  const modelPickerOpen = modelPickerAnchor !== null;
  const modelPickerAvailable = settingsStatus === 'ready'
    && settings !== null
    && settings.status !== 'offline'
    && settings.model.trim() !== '';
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
  const taskBinding = useAgentStore((state) => state.taskBinding);
  const setTaskBinding = useAgentStore((state) => state.setTaskBinding);
  const submit = useAgentStore((state) => state.submit);
  const setMode = useAgentStore((state) => state.setMode);
  const status = useAgentStore((state) => state.status);
  const detail = useAgentStore((state) => state.detail);
  const pendingSubmission = useAgentStore((state) => (sessionId ? state.pending[sessionId] ?? null : null));
  const submitting = useAgentStore((state) => (sessionId ? state.submitting[sessionId] ?? false : false));
  const retryPending = pendingSubmission !== null && !submitting;
  const session = useAgentStore((state) => state.sessions.find((row) => row.id === sessionId) ?? null);
  const sessions = useAgentStore((state) => state.sessions);
  const createAndOpen = useAgentStore((state) => state.createAndOpen);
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
  const selection = useMemo(
    () => (activeDocumentId ? selectionContext(activeDocumentId) : null),
    [activeDocumentId, documents],
  );

  const workflow = useAgentStore((state) => state.workflow);
  const setWorkflow = useAgentStore((state) => state.setWorkflow);
  const [workflowNotice, setWorkflowNotice] = useState<string | null>(null);
  /**
   * 会话 id 落地之前打的字先寄存在这里，落地那一刻搬进这一条会话的草稿。
   * 没有这一格，`onChange` 里的 `if (sessionId)` 会把作者刚敲的字丢掉 ——
   * 框里看得见，发送键却永远灰着。
   */
  const [unboundDraft, setUnboundDraft] = useState('');
  useEffect(() => {
    if (!sessionId || unboundDraft === '') return;
    setDraft(sessionId, unboundDraft);
    setUnboundDraft('');
  }, [sessionId, unboundDraft, setDraft]);
  /**
   * 文稿侧的「讨论本章」「审阅已保存正文」只把一句话送到草稿槽（B13）：落到当前这条
   * 会话的草稿，或（还没有会话时）落到未绑定草稿等会话落地。不替作者发送。
   */
  const composerRequest = useAgentStore((state) => state.composerRequest);
  const [prefillToken, setPrefillToken] = useState(0);
  useEffect(() => {
    if (!composerRequest) return;
    if (sessionId) setDraft(sessionId, composerRequest.text);
    else setUnboundDraft(composerRequest.text);
    setPrefillToken(composerRequest.token);
  }, [composerRequest, sessionId, setDraft]);
  const [referenceOpen, setReferenceOpen] = useState(false);
  const [chapterOpen, setChapterOpen] = useState(false);
  const [targetSelection, setTargetSelection] = useState<ComposerTarget | null>(null);
  const [paletteTrigger, setPaletteTrigger] = useState<'/' | '@' | null>(null);
  const [targetChapters, setTargetChapters] = useState<BlueprintChapterSummary[]>([]);
  const [targetChaptersLoading, setTargetChaptersLoading] = useState(false);
  const [targetChaptersLoaded, setTargetChaptersLoaded] = useState(false);
  const targetChapterRequest = useRef(0);
  const [contextSuggestions, setContextSuggestions] = useState<AgentContextSuggestion[]>([]);
  const [contextSuggestionsStatus, setContextSuggestionsStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [contextSuggestionsError, setContextSuggestionsError] = useState<string | undefined>();
  const [povSuggestions, setPovSuggestions] = useState<AgentContextSuggestion[]>([]);
  const [povSuggestionsStatus, setPovSuggestionsStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [povSuggestionsError, setPovSuggestionsError] = useState<string | undefined>();
  const [selectedReferences, setSelectedReferences] = useState<AgentContextSuggestion[]>([]);
  const [selectedViewer, setSelectedViewer] = useState<AgentContextSuggestion | null>(null);
  const [selectedKnowledgeMode, setSelectedKnowledgeMode] = useState<'author' | 'character' | 'inherit' | null>(null);
  const [skillCatalog, setSkillCatalog] = useState<AgentSkillDescriptor[]>([]);
  const [skillCatalogStatus, setSkillCatalogStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [skillCatalogError, setSkillCatalogError] = useState<string | undefined>();
  const [selectedSkills, setSelectedSkills] = useState<AgentSkillDescriptor[]>([]);
  const [selectedReasoningEffort, setSelectedReasoningEffort] = useState<string | null>(null);
  const [compressionDialogOpen, setCompressionDialogOpen] = useState(false);
  const [compressionOperationId, setCompressionOperationId] = useState<string | null>(null);
  const [compressionOperation, setCompressionOperation] = useState<AgentContextCompressionOperation | null>(null);
  const [compressionUnknown, setCompressionUnknown] = useState(false);
  const [compressionBusy, setCompressionBusy] = useState<'generate' | 'check' | 'confirm' | 'cancel' | null>(null);
  const [compressionError, setCompressionError] = useState<string | null>(null);
  const compressionDialogRef = useRef<HTMLDivElement>(null);
  const compressionOperationIdRef = useRef<string | null>(null);
  const compressionRecoveryRequest = useRef(0);
  const [importingDocuments, setImportingDocuments] = useState(false);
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
  const [fixedSourceIds, setFixedSourceIds] = useState<string[]>([]);
  const [excludedSourceIds, setExcludedSourceIds] = useState<string[]>([]);
  const [storyPositionId, setStoryPositionId] = useState('');
  const [readerPositionId, setReaderPositionId] = useState('');
  const [storyPositions, setStoryPositions] = useState<StoryPositionRow[]>([]);
  const [positionsStatus, setPositionsStatus] = useState<'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized'>('idle');
  const [referencePreview, setReferencePreview] = useState<ReferencePreviewState | null>(null);
  const [referenceNotice, setReferenceNotice] = useState<string | null>(null);
  const referenceRequest = useRef(0);
  const latestReferenceRefresh = useRef<(() => Promise<void>) | null>(null);
  useEffect(() => {
    const changed = composerScope.current.projectId !== projectId || composerScope.current.sessionId !== sessionId;
    composerScope.current = { projectId, sessionId };
    if (!changed) return;
    if (contextSuggestionTimer.current) clearTimeout(contextSuggestionTimer.current);
    contextSuggestionAbort.current?.abort();
    contextSuggestionAbort.current = null;
    contextSuggestionRequest.current += 1;
    setContextSuggestions([]);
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
    setSkillCatalog([]);
    setSkillCatalogStatus('idle');
    setSkillCatalogError(undefined);
    setSelectedSkills([]);
    setSelectedReasoningEffort(null);
    setCompressionDialogOpen(false);
    setCompressionOperationId(null);
    compressionOperationIdRef.current = null;
    setCompressionOperation(null);
    setCompressionUnknown(false);
    setCompressionBusy(null);
    setCompressionError(null);
    compressionRecoveryRequest.current += 1;
    setImportResults([]);
    setImportError(null);
    setImportingDocuments(false);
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
    targetChapterRequest.current += 1;
    referenceRequest.current += 1;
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
      if (result.kind !== 'ok' || !['running', 'preview_ready', 'outcome_unknown'].includes(result.operation.status)) return;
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
  const workScope: AgentContextSelection['workScope'] = selection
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

  function toggleReferencePanel() {
    const next = !referenceOpen;
    setReferenceOpen(next);
    if (next) void refreshReference();
    else {
      referenceRequest.current += 1;
      if (currentReference?.status === 'preparing') {
        setReferencePreview({ ...currentReference, status: 'canceled', detail: '作者取消了本次参考资料准备。' });
      }
    }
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

  function compressionResultMessage(result: AgentContextCompressionResult): string {
    if (result.kind === 'ok') return '';
    if (result.kind === 'unauthorized') return '需要登录后才能压缩上下文。';
    if (result.kind === 'not-found') return '找不到这次压缩记录；没有替换现有上下文。';
    if (result.kind === 'conflict') return `${result.message}；请刷新历史后重新生成预览。`;
    if (result.kind === 'unknown') return '服务器响应没有确认；请检查这次操作的状态，勿重复生成。';
    return `上下文压缩失败：${result.detail}`;
  }

  async function beginContextCompression() {
    if (!sessionId) return;
    const existingStatus = compressionOperation?.status;
    if (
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
  const workflowHint = WORKFLOWS.find((item) => item.id === workflow)?.hint ?? '';

  const currentTargetChapterId = browsedChapterId ?? boundChapterId;
  const currentTargetChapter = targetChapters.find((chapter) => chapter.chapter_id === currentTargetChapterId);
  const currentTargetChapterLabel = currentTargetChapter?.title || session?.title || '本章';

  const loadTargetChapters = useCallback(async () => {
    if (targetChaptersLoaded || targetChaptersLoading) return;
    setTargetChaptersLoading(true);
    const request = ++targetChapterRequest.current;
    const result = await fetchBlueprintChapters(projectId, { limit: 50 });
    if (request !== targetChapterRequest.current) return;
    setTargetChaptersLoading(false);
    setTargetChaptersLoaded(true);
    if (result.kind === 'ok') setTargetChapters(result.value.items);
  }, [projectId, targetChaptersLoaded, targetChaptersLoading]);

  const onAutocompleteQueryChange = useCallback((trigger: '/' | '@' | null, query: string) => {
    setPaletteTrigger(trigger);
    if (trigger === '/') void loadTargetChapters();
    if (skillCatalogTimer.current) {
      clearTimeout(skillCatalogTimer.current);
      skillCatalogTimer.current = null;
    }
    skillCatalogAbort.current?.abort();
    skillCatalogAbort.current = null;
    skillCatalogRequest.current += 1;
    if (trigger === '/' && sessionId) {
      const request = skillCatalogRequest.current;
      const controller = new AbortController();
      skillCatalogAbort.current = controller;
      setSkillCatalog([]);
      setSkillCatalogStatus('loading');
      setSkillCatalogError(undefined);
      skillCatalogTimer.current = setTimeout(() => {
        void fetchAgentSkills(projectId, sessionId, {
          ...contextFor(fixedSourceIds, excludedSourceIds),
        }, query, {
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
    } else if (trigger !== '/') {
      setSkillCatalogStatus((current) => current === 'loading' ? 'idle' : current);
    }
    if (povSuggestionTimer.current) {
      clearTimeout(povSuggestionTimer.current);
      povSuggestionTimer.current = null;
    }
    povSuggestionAbort.current?.abort();
    povSuggestionAbort.current = null;
    povSuggestionRequest.current += 1;
    if (trigger === '/') {
      const request = povSuggestionRequest.current;
      const controller = new AbortController();
      povSuggestionAbort.current = controller;
      const characterQuery = query.replace(/^(?:本次)?(?:视角|pov)\s*/iu, '').trim();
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
  }, [contextFor, loadTargetChapters, projectId, sessionId]);

  const slashItems = useMemo<ComposerAutocompleteItem[]>(() => {
    const rows: ComposerAutocompleteItem[] = WORKFLOWS.map((item) => ({
      id: `workflow:${item.id || 'plain'}`,
      label: item.label,
      description: item.hint,
      group: '工作流',
      disabled: Boolean(item.needsSelection && !selection),
    }));
    rows.push(
      {
        id: 'agent:pov:author',
        label: '知识范围 · 作者',
        description: '按作者可用资料回答，不继承上一条任务的人物 POV',
        group: '叙事视角',
      },
      {
        id: 'agent:pov:inherit',
        label: '知识范围 · 继承目标 POV',
        description: '使用当前目标人物视角；目标未设置人物时按作者范围处理',
        group: '叙事视角',
      },
    );
    povSuggestions.forEach((suggestion) => rows.push({
      id: `agent:pov:${suggestion.sourceId}`,
      label: `知识范围 · 人物 · ${suggestion.label}`,
      description: `本次请求以${suggestion.label}为叙述视角`,
      group: '叙事视角',
      disabled: !suggestion.selectable,
    }));
    if (povSuggestionsStatus === 'loading') {
      rows.push({ id: 'agent:pov:loading', label: '正在读取角色视角…', group: '叙事视角', disabled: true });
    } else if (povSuggestionsStatus === 'failed' || povSuggestionsStatus === 'unauthorized') {
      rows.push({
        id: 'agent:pov:unavailable',
        label: povSuggestionsError || '角色视角暂不可用',
        group: '叙事视角',
        disabled: true,
      });
    } else if (povSuggestions.some((suggestion) => suggestion.kind === 'character') && povSuggestions.length >= 50) {
      rows.push({
        id: 'agent:pov:search-more',
      label: '人物较多；可在 / 中搜索具体人物',
      description: '搜索后从知识范围菜单明确选择',
        group: '叙事视角',
        disabled: true,
      });
    }
    rows.push({ id: 'target:none', label: '未指定目标', description: '工作流自行决定是否产生可写入成果', group: '目标' });
    rows.push({
      id: currentTargetChapterId ? `target:chapter:${currentTargetChapterId}` : 'target:current-chapter',
      label: '本章',
      description: currentTargetChapterId
        ? `成果目标：${currentTargetChapterLabel}；不会创建或切换任务`
        : '当前任务和视图都没有绑定章节',
      group: '目标',
      disabled: !currentTargetChapterId,
    });
    targetChapters.forEach((chapter, index) => {
      if (chapter.chapter_id === currentTargetChapterId) return;
      rows.push({
        id: `target:chapter:${chapter.chapter_id}`,
        label: `第 ${index + 1} 章 · ${chapter.title}`,
        description: chapter.note_path,
        group: '目标',
      });
    });
    targetDocuments.forEach((entry) => {
      if (entry.kind !== 'document' || !entry.documentId) return;
      rows.push({
        id: `target:document:${entry.documentId}`,
        label: `文档 · ${entry.name}`,
        description: entry.path,
        group: '目标',
      });
    });
    rows.push({
      id: 'target:chapter-details',
      label: '本章任务详情',
      description: '查看章节目标；创建或切换任务仍需明确操作',
      group: '目标',
    });
    rows.push({ id: 'agent:settings', label: 'Agent 设置', description: '打开现有模型和 Agent 设置', group: 'Agent' });
    rows.push({
      id: 'agent:compress-context',
      label: '压缩上下文',
      description: '生成对话摘要供你检查；确认后才用于后续回合',
      group: 'Agent',
      disabled: sessionId === null,
    });
    const isBinaryThinkingMode = Boolean(
      settings?.reasoningEffortOptions.some((option) => option.value === 'enabled'),
    );
    const reasoningControlLabel = isBinaryThinkingMode ? '思考模式' : '思考强度';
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
      group: 'Agent 设置',
    });
    if (settingsStatus === 'ready' && settings) {
      settings.reasoningEffortOptions.forEach((option) => rows.push({
        id: `agent:effort:${option.value}`,
        label: `${reasoningControlLabel} · ${option.label}`,
        description: '仅影响本次请求',
        group: 'Agent 设置',
      }));
    }
    skillCatalog.forEach((skill) => rows.push({
      id: `agent:skill:${skill.name}`,
      label: `技能 · ${skill.name}`,
      description: skill.description,
      group: 'Agent 技能',
    }));
    if (skillCatalogStatus === 'loading') {
      rows.push({ id: 'agent:skills-loading', label: '正在读取项目技能…', group: 'Agent 技能', disabled: true });
    } else if (skillCatalogStatus === 'failed' || skillCatalogStatus === 'unauthorized') {
      rows.push({
        id: 'agent:skills-unavailable',
        label: skillCatalogError || '项目技能暂不可用',
        group: 'Agent 技能',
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
    skillCatalog,
    skillCatalogError,
    skillCatalogStatus,
    povSuggestions,
    povSuggestionsError,
    povSuggestionsStatus,
    targetChapters,
    targetDocuments,
  ]);
  const mentionItems = useMemo<ComposerAutocompleteItem[]>(() => [
    ...contextSuggestions.map((suggestion) => ({
        id: `source:${suggestion.sourceId}`,
        label: suggestion.label,
        description: [
          suggestion.detail,
          suggestion.requiresConfirmation ? '选择后请在预览中核对当前版本' : '',
        ].filter(Boolean).join(' · '),
        group: CONTEXT_KIND_LABELS[suggestion.kind],
        disabled: !suggestion.selectable,
      })),
    {
      id: 'reference:manage',
      label: '管理自动参考范围',
      description: '固定或排除来源，设置故事时点并预览本次材料',
      group: '高级参考范围',
    },
  ], [contextSuggestions]);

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
      if (item.id === 'reference:manage') toggleReferencePanel();
      else if (item.id.startsWith('source:')) {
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
    if (item.id === 'agent:pov:inherit') {
      setSelectedKnowledgeMode('inherit');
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
    if (item.id.startsWith('workflow:')) {
      const next = item.id === 'workflow:plain' ? '' : item.id.slice('workflow:'.length) as AgentWorkflow;
      if (unavailableWorkflows.includes(next)) return;
      setWorkflow(next);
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
        current.some((row) => row.name === name) ? current : [...current, skill],
      );
      return;
    }
  }

  const blocked =
    sessionId === null
      ? '先选择或新建一个任务，再提交。'
      : status === 'unauthorized'
        ? '需要登录后才能提交。'
        : status === 'loading'
          ? '任务列表读取中…'
          : status === 'failed'
            ? '任务列表读取失败，重试后才能提交。'
            : null;

  const hint = AUTHORIZATION_MODE_OPTIONS.find((option) => option.id === (session?.authorization_mode ?? 'ask'))?.hint ?? '';
  const mode = session?.authorization_mode ?? 'ask';

  async function send() {
    if (!sessionId) return;
    // A transport failure leaves the immutable request snapshot for idempotent retry.
    // Do not rebuild its context from the current UI: the first request may have landed.
    if (useAgentStore.getState().pending[sessionId]) {
      const outcome = await submit(projectId, sessionId);
      if (outcome === 'accepted') {
        setSelectedSkills([]);
        setSelectedReasoningEffort(null);
      }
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
    if (!requiresContextPreparation) {
      const outcome = await submit(projectId, sessionId, selection, requestContext);
      if (outcome === 'accepted') {
        setSelectedSkills([]);
        setSelectedReasoningEffort(null);
      }
      return;
    }

    const key = contextKeyFor(fixedSourceIds, excludedSourceIds);
    const existingPreview =
      referencePreview?.key === key && referencePreview.status === 'ready' ? referencePreview.preview : undefined;
    const request = ++referenceRequest.current;
    setReferenceOpen(true);
    setReferencePreview({ key, status: 'preparing' });
    const fresh = await previewAgentContext(
      projectId,
      sessionId,
      contextFor(fixedSourceIds, excludedSourceIds),
    );
    if (request !== referenceRequest.current) return;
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
      return;
    }
    setReferencePreview({ key, status: 'ready', preview: fresh.preview });
    if (
      existingPreview &&
      (existingPreview.preparation_id !== fresh.preview.preparation_id ||
        existingPreview.fingerprint !== fresh.preview.fingerprint)
    ) {
      setReferenceNotice('参考资料在预览后发生了变化；请检查更新后的清单，再次发送。');
      return;
    }
    const outcome = await submit(projectId, sessionId, selection, {
      ...requestContext,
      contextPreparationId: fresh.preview.preparation_id,
      contextFingerprint: fresh.preview.fingerprint,
    });
    if (outcome === 'accepted') {
      setSelectedSkills([]);
      setSelectedReasoningEffort(null);
    }
    if (outcome === 'context-stale') {
      setReferenceOpen(true);
      setReferenceNotice('参考资料在发送校验时发生了变化；已刷新预览，请检查后再次发送。');
      void refreshReference().then(() => {
        setReferenceNotice('参考资料在发送校验时发生了变化；已刷新预览，请检查后再次发送。');
      });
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
          <span>这条任务绑定的是另一章，而你在看本章的蓝图：选一条再发，别把要求交给错的章。</span>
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
              连续性检查
            </button>
          </div>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-col gap-1">
        {/* 入口在下面控制行的「＋」里；面板开着的时候就画在输入卡片上方。 */}
        {referenceOpen ? (
          <section
            id="composer-reference-panel"
            aria-label="本次参考资料详情"
            data-testid="context-reference-panel"
            className="flex max-h-56 min-w-0 flex-col gap-2 overflow-y-auto rounded-control border border-line bg-surface p-2 text-ui"
          >
            <p className="text-ink-3">
              预览、发送和模型实际读取使用同一份材料版本。发送前若来源发生变化，会先更新清单并要求重新发送。
            </p>
            <label className="flex flex-wrap items-center gap-2 text-ink-2">
              故事时点（关系阶段与事件范围）
              <select
                aria-label="故事时点"
                value={storyPositionId}
                disabled={retryPending || positionsStatus !== 'ready'}
                onChange={(event) => {
                  const positionId = event.target.value;
                  setStoryPositionId(positionId);
                  void refreshReference(fixedSourceIds, excludedSourceIds, positionId);
                }}
                className="min-w-0 max-w-full rounded-chip border border-line bg-inset px-2 py-1 text-ink disabled:opacity-50"
              >
                <option value="">未指定（不按故事时点筛阶段）</option>
                {storyPositions.map((position) => (
                  <option key={position.id} value={position.id}>
                    {position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`}
                  </option>
                ))}
              </select>
            </label>
            {positionsStatus === 'loading' ? <p role="status">正在读取故事时点…</p> : null}
            {positionsStatus === 'unauthorized' ? <p role="alert">需要登录才能读取故事时点。</p> : null}
            {positionsStatus === 'failed' ? <p role="alert">故事时点读取失败；可关闭并重新打开本面板重试。</p> : null}
            <label className="flex flex-wrap items-center gap-2 text-ink-2">
              读者披露位置（与故事发生时点分开）
              <select
                aria-label="读者披露位置"
                value={readerPositionId}
                disabled={retryPending || positionsStatus !== 'ready'}
                onChange={(event) => {
                  const positionId = event.target.value;
                  setReaderPositionId(positionId);
                  void refreshReference(fixedSourceIds, excludedSourceIds, storyPositionId, positionId);
                }}
                className="min-w-0 max-w-full rounded-chip border border-line bg-inset px-2 py-1 text-ink disabled:opacity-50"
              >
                <option value="">未指定（沿用故事时点）</option>
                {storyPositions.map((position) => (
                  <option key={position.id} value={position.id}>
                    {position.ordinal === null ? position.label : `${position.ordinal} · ${position.label}`}
                  </option>
                ))}
              </select>
            </label>
            {staleReference ? (
              <p role="status" className="text-orange">任务要求、章节或选段已变化；旧预览已隐藏，请刷新查看当前范围。</p>
            ) : null}
            {referenceNotice ? <p role="status" className="text-orange">{referenceNotice}</p> : null}
            {currentReference?.status === 'preparing' ? <p role="status">正在准备参考资料…</p> : null}
            {currentReference?.status === 'canceled' ? <p role="status">参考资料准备已取消；可以重新准备。</p> : null}
            {currentReference?.status === 'unauthorized' ? <p role="alert">需要登录才能查看参考资料。</p> : null}
            {currentReference?.status === 'refused' || currentReference?.status === 'failed' ? (
              <p role="alert">参考资料读取失败：{currentReference.detail || '请重试'}</p>
            ) : null}
            <button
              type="button"
              disabled={retryPending || sessionId === null || currentReference?.status === 'preparing'}
              onClick={() => void refreshReference()}
              className="self-start rounded-full border border-line px-2.5 py-1 text-ink hover:bg-hover disabled:opacity-50"
            >
              {currentReference?.status === 'preparing' ? '准备中…' : '刷新预览'}
            </button>
            {currentReference?.status === 'ready' && currentReference.preview ? (
              <>
                <p data-testid="context-policy" className="rounded-control bg-inset px-2 py-1 text-ink-2">
                  本次知识范围：{currentReference.preview.knowledge_mode === 'character'
                    ? `人物视角${currentReference.preview.viewer_entity_id ? ` · ${currentReference.preview.viewer_entity_id}` : ''}`
                    : currentReference.preview.knowledge_mode === 'inherit'
                      ? '继承目标 POV'
                      : '作者范围'}
                  {' · '}目标：{currentReference.preview.work_scope || workScope}
                  {currentReference.preview.chapter_id ? ` · 章节 ${currentReference.preview.chapter_id}` : ''}
                  {' · '}资料读取规则与写入授权（{mode}）分别生效。
                </p>
                {/* 三段照 Figma 217 排：会进入的 / 被排除的 / 预算。
                    排除项只带类型、id 与理由 —— 判定理由不能写成内容摘要，
                    所以被排除那一栏**不画 excerpt**。 */}
                <section aria-label="会进入的" data-testid="reference-included">
                  <h4 className="font-medium text-ink-2">
                    会进入的 · {currentReference.preview.budget.selected_count} 条 ·{' '}
                    {currentReference.preview.budget.used_chars} 字
                  </h4>
                  <ul className="mt-1 space-y-1">
                    {currentReference.preview.manifest.filter((row) => row.selected).map((row) => {
                      const pinned = fixedSourceIds.includes(row.source_id);
                      const mentioned = selectedReferences.some((item) => item.sourceId === row.source_id);
                      const excluded = excludedSourceIds.includes(row.source_id);
                      const label = row.label || row.source_id;
                      return (
                        <li key={row.source_id}>
                          <article
                            data-testid="context-source-card"
                            className="overflow-hidden rounded-card border border-line bg-surface shadow-hairline"
                          >
                            <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 px-3 py-2">
                              <strong className="min-w-0 flex-1 break-words font-medium text-ink">{label}</strong>
                              <span className="rounded-chip bg-inset px-2 py-0.5 text-meta text-ink-2">{row.type}</span>
                              {typeof row.included_chars === 'number' ? (
                                <span className="text-meta tabular-nums text-ink-3">{row.included_chars} 字</span>
                              ) : null}
                              {mentioned ? <span className="rounded-chip bg-accent-tint px-2 py-0.5 text-meta text-accent-ink">本次 @ 引用</span> : pinned ? <span className="rounded-chip bg-accent-tint px-2 py-0.5 text-meta text-accent-ink">已固定</span> : null}
                            </div>
                            {row.excerpt ? (
                              <p className="border-t border-line px-3 py-2 whitespace-pre-wrap break-words text-ui leading-5 text-ink-2">{row.excerpt}</p>
                            ) : null}
                            {row.path ? <p className="border-t border-line bg-inset px-3 py-1.5 break-all text-meta text-ink-3">{row.path}</p> : null}
                            <div className="flex flex-wrap gap-2 border-t border-line bg-inset px-3 py-1.5">
                            {mentioned ? null : (
                              <button
                                type="button"
                                aria-label={`${pinned ? '取消固定来源' : '固定来源'} ${label}`}
                                disabled={retryPending || currentReference.status === 'preparing'}
                                onClick={() => toggleFixedSource(row.source_id)}
                                className="rounded-full border border-line px-2 py-0.5 text-ink-2 hover:bg-hover disabled:opacity-50"
                              >
                                {pinned ? '取消固定' : '固定来源'}
                              </button>
                            )}
                            <button
                              type="button"
                              aria-label={`${excluded ? '取消排除来源' : '排除来源'} ${label}`}
                              disabled={retryPending || currentReference.status === 'preparing'}
                              onClick={() => toggleExcludedSource(row.source_id)}
                              className="rounded-full border border-line px-2 py-0.5 text-ink-2 hover:bg-hover disabled:opacity-50"
                            >
                              {excluded ? '取消排除' : '排除来源'}
                            </button>
                            </div>
                          </article>
                        </li>
                      );
                    })}
                  </ul>
                  {currentReference.preview.manifest.some((row) => row.selected) ? null : (
                    <p className="mt-1 text-ink-3">这一次没有被纳入的材料。</p>
                  )}
                </section>

                <section aria-label="被排除的" data-testid="reference-excluded">
                  <h4 className="font-medium text-ink-2">
                    被排除的 · {currentReference.preview.manifest.filter((row) => !row.selected).length} 条
                  </h4>
                  <ul className="mt-1 space-y-1">
                    {currentReference.preview.manifest.filter((row) => !row.selected).map((row) => (
                      <li key={row.source_id}>
                        <article className="flex min-w-0 flex-col gap-1 rounded-control border border-line bg-inset px-3 py-2">
                          <span className="flex min-w-0 flex-wrap items-center gap-x-2">
                            <strong className="max-w-full break-words font-medium text-ink">{row.label || row.source_id}</strong>
                            <span className="rounded-chip bg-surface px-2 py-0.5 text-meta text-ink-3">{row.type}</span>
                          </span>
                          <code className="break-all text-meta text-ink-3">{row.source_id}</code>
                          <span className="break-words text-orange">{row.omitted_reason || '未纳入'}</span>
                        </article>
                      </li>
                    ))}
                  </ul>
                  {currentReference.preview.manifest.some((row) => !row.selected) ? null : (
                    <p className="mt-1 text-ink-3">没有材料被排除。</p>
                  )}
                  <p className="mt-1 text-meta text-ink-3">排除项只带类型、id 与理由，不带正文。</p>
                </section>

                <section aria-label="预算" data-testid="reference-budget">
                  <h4 className="font-medium text-ink-2">预算</h4>
                <p className="mt-1 text-ink-2">
                    {currentReference.preview.budget.used_chars} / {currentReference.preview.budget.max_chars} 字 ·{' '}
                    缺口 {currentReference.preview.coverage_gaps.length} 处 · 拒绝引用{' '}
                    {currentReference.preview.pins.refused.length} 条
                  </p>
                  {currentReference.preview.budget_breakdown ? (
                    <div className="mt-1 grid grid-cols-1 gap-x-3 gap-y-1 text-meta text-ink-3 sm:grid-cols-2">
                      <p>
                        {currentReference.preview.budget_breakdown.mode === 'conservative_default'
                          ? '保守默认预算'
                          : `模型上下文 ${currentReference.preview.budget_breakdown.provider_context_window ?? '未知'} tokens`}
                        {' · '}来源 {currentReference.preview.budget_breakdown.context_window_source}
                      </p>
                      <p>历史估算 {currentReference.preview.budget_breakdown.history_tokens} · 摘要估算 {currentReference.preview.budget_breakdown.summary_tokens} tokens</p>
                      <p>已激活记忆预算 {currentReference.preview.budget_breakdown.active_memory_tokens} tokens</p>
                      <p>
                        检索 {currentReference.preview.budget_breakdown.retrieval_tokens} /{' '}
                        {currentReference.preview.budget_breakdown.retrieval_budget_tokens} tokens
                      </p>
                      <p>系统与工具预留 {currentReference.preview.budget_breakdown.system_tools_reserve_tokens} tokens</p>
                      <p>
                        本次输入 {currentReference.preview.budget_breakdown.user_prompt_tokens} · 输出预留{' '}
                        {currentReference.preview.budget_breakdown.output_reserve_tokens} tokens
                      </p>
                    </div>
                  ) : null}
                  {currentReference.preview.coverage_gaps.length ? (
                    <ul className="mt-1 list-disc space-y-1 pl-5 text-ink-2">
                      {currentReference.preview.coverage_gaps.map((gap, index) => (
                        <li key={`${gap.kind}-${index}`}>
                          <span className="font-medium">{gap.kind}</span>：{gap.detail}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-ink-3">后端没有报告覆盖缺口。</p>
                  )}
                  {currentReference.preview.pins.refused.length > 0 ? (
                    <p role="status" className="mt-1 text-orange">
                      {currentReference.preview.pins.refused.length} 条固定来源未被接受：
                      {currentReference.preview.pins.refused.map((item) => `${item.source_id}（${item.reason}）`).join('、')}
                    </p>
                  ) : null}
                </section>
              </>
            ) : null}
          </section>
        ) : null}
      </div>

      {/* 工作流、目标与 Agent 设置由 slash 菜单按需选择；常驻行保留文档导入、授权、模型、字数和发送。 */}
      <div className="flex flex-wrap items-center gap-2">
        {workflow !== '' ? (
          <span data-testid="workflow-hint" className="text-meta text-ink-3">
            {workflowHint}
          </span>
        ) : null}
        {mode !== 'ask' ? (
          <span data-testid="mode-hint" className={cn('text-meta', mode === 'full' ? 'text-orange' : 'text-ink-3')}>
            {hint}
          </span>
        ) : null}
      </div>

      {workflowNotice ? (
        <p role="alert" className="text-orange">
          {workflowNotice}
        </p>
      ) : null}

      <input
        ref={documentImportInput}
        type="file"
        accept=".md,text/markdown"
        multiple
        aria-label="选择 Markdown 文档"
        data-testid="composer-document-import"
        className="hidden"
        onChange={(event) => {
          const input = event.currentTarget;
          const files = [...(input.files ?? [])];
          input.value = '';
          void importDocuments(files);
        }}
      />
      {importingDocuments ? (
        <p role="status" className="text-ui text-ink-3">正在导入文档…</p>
      ) : null}
      {importError ? (
        <p role="alert" className="text-ui text-red">{importError}</p>
      ) : null}
      {importResults.length ? (
        <ul aria-label="文档导入结果" className="max-h-24 overflow-auto rounded-chip border border-line px-2 py-1 text-ui">
          {importResults.map((item, index) => (
            <li key={`${index}:${item.path}`} className="flex justify-between gap-2">
              <span className="truncate">{item.path}</span>
              <span className={item.status === 'imported' ? 'text-ink-2' : 'text-red'}>
                {item.status === 'unknown' ? '结果未确认' : IMPORT_STATUS_LABELS[item.status]}
                {item.error_code ? `（${item.error_code}）` : ''}
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 text-meta text-ink-3">
        <span data-testid="pov-status">
          本次知识范围：{knowledgeMode === 'character'
            ? `人物 · ${selectedViewer?.label ?? '人物不可用'}`
            : knowledgeMode === 'inherit'
              ? '继承目标 POV（未设置时按作者范围）'
              : '作者'}
        </span>
      </div>

      <PromptBar
        controls={
          <AuthorizationModeControl
            value={session?.authorization_mode ?? 'ask'}
            disabled={retryPending || session === null}
            onChange={(authorizationMode) => {
              if (sessionId) void setMode(projectId, sessionId, authorizationMode);
            }}
          />
        }
        autocompleteItems={paletteTrigger === '/' ? slashItems : mentionItems}
        mentionAutocompleteItems={mentionItems}
        slashAutocompleteItems={slashItems}
        onAttach={() => documentImportInput.current?.click()}
        attachDisabled={importingDocuments || submitting || retryPending}
        onAutocompleteQueryChange={onAutocompleteQueryChange}
        onAutocompleteSelect={handleAutocompleteSelect}
        value={sessionId ? draft : unboundDraft}
        onChange={(value) => {
          if (sessionId) setDraft(sessionId, value);
          else setUnboundDraft(value);
        }}
        onSubmit={send}
        contexts={[
          ...(selection ? [{ id: selection.documentId, label: selection.path }] : []),
          ...selectedReferences.map((item) => ({
            id: item.sourceId,
            label: `${CONTEXT_KIND_LABELS[item.kind]}：${item.label}`,
          })),
          ...selectedSkills.map((item) => ({ id: `skill:${item.name}`, label: `技能 · ${item.name}` })),
        ]}
        onRemoveContext={(id) => {
          if (id.startsWith('skill:')) {
            const name = id.slice('skill:'.length);
            setSelectedSkills((current) => current.filter((item) => item.name !== name));
            return;
          }
          if (selection?.documentId === id) {
            useDocumentsStore.getState().setSelection(activeDocumentId ?? '', null);
            return;
          }
          setSelectedReferences((current) => current.filter((item) => item.sourceId !== id));
        }}
        modelSummary={modelSummaryOf(settingsStatus, settings)}
        contextUsage={contextUsage}
        onOpenSettings={onOpenSettings}
        onOpenModelPicker={modelPickerAvailable ? openModelPicker : undefined}
        modelPickerOpen={modelPickerOpen}
        disabled={blocked !== null}
        disabledReason={blocked}
        submitting={submitting}
        retryPending={retryPending}
        focusToken={prefillToken}
        error={blocked === null && detail !== '' ? detail : null}
        autocompleteLoading={paletteTrigger === '@' && contextSuggestionsStatus === 'loading'}
        autocompleteError={paletteTrigger === '@' ? contextSuggestionsError : undefined}
      />
      {modelPickerOpen && settings ? (
        <ModelPickerDialog
          projectId={projectId}
          settings={settings}
          saving={modelSettingsSaving}
          anchor={modelPickerAnchor}
          onClose={closeModelPicker}
          onApply={applyModelSelection}
          onEditModels={onOpenSettings}
        />
      ) : null}
      {compressionDialogOpen ? (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-canvas/80 p-4">
          <div
            ref={compressionDialogRef}
            tabIndex={-1}
            role="dialog"
            aria-modal="true"
            aria-labelledby="context-compression-title"
            className="flex max-h-[88vh] w-[min(42rem,100%)] flex-col overflow-hidden rounded-window border border-line bg-surface shadow-overlay outline-none focus-visible:ring-2 focus-visible:ring-accent"
            data-testid="context-compression-dialog"
          >
            <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
              <div className="min-w-0">
                <h2 id="context-compression-title" className="text-title font-semibold text-ink">
                  压缩上下文预览
                </h2>
                <p className="mt-1 text-ui text-ink-3">
                  摘要须由你确认后才会成为后续回合的上下文检查点。
                </p>
              </div>
              <Button
                size="xs"
                variant="quiet"
                aria-label="关闭压缩预览"
                onClick={() => setCompressionDialogOpen(false)}
              >
                关闭
              </Button>
            </header>

            <div className="min-h-0 space-y-3 overflow-y-auto px-4 py-3">
              <p role="status" aria-live="polite" className="text-ui text-ink-2">
                {compressionBusy === 'generate' ? '正在生成摘要预览…'
                  : compressionBusy === 'check' ? '正在读取压缩操作状态…'
                    : compressionBusy === 'confirm' ? '正在确认上下文检查点…'
                      : compressionBusy === 'cancel' ? '正在取消压缩操作…'
                        : compressionUnknown || compressionOperation?.status === 'outcome_unknown'
                          ? '结果未确认；现有上下文检查点没有改变。'
                          : compressionOperation?.status === 'running' ? '摘要正在生成…'
                            : compressionOperation?.status === 'preview_ready' ? '摘要已生成，等待你确认。'
                              : compressionOperation?.status === 'confirmed'
                                ? `后续回合将使用第 ${compressionOperation.expected_checkpoint_version + 1} 版压缩上下文。`
                                : compressionOperation?.status === 'canceled' ? '本次预览已取消；现有检查点没有改变。'
                                  : compressionOperation?.status === 'failed' ? '摘要生成失败；现有检查点没有改变。'
                                    : '准备生成摘要预览…'}
              </p>

              {compressionOperation && ['preview_ready', 'confirmed'].includes(compressionOperation.status) ? (
                <section aria-label="摘要内容" className="rounded-control border border-line bg-inset p-3">
                  <h3 className="text-ui font-medium text-ink-2">摘要草案</h3>
                  <div className="mt-2 max-h-[48vh] overflow-auto whitespace-pre-wrap break-words text-ui leading-relaxed text-ink">
                    {compressionOperation.summary}
                  </div>
                </section>
              ) : null}

              {compressionOperation?.status === 'preview_ready' ? (
                <div className="space-y-1 text-ui text-ink-2">
                  <p>这份摘要覆盖 {compressionOperation.covered_message_count} 条历史消息；基于检查点版本 {compressionOperation.expected_checkpoint_version}。</p>
                  <p>确认后，后续模型请求会用摘要替代这段已覆盖上下文，并接上新的对话。</p>
                  <p>完整对话历史仍保留，可继续在时间线中查看。</p>
                </div>
              ) : compressionOperation?.status === 'confirmed' ? (
                <p className="text-ui text-ink-2">完整对话历史仍保留；这次只更新后续模型读取的检查点。</p>
              ) : null}

              {compressionOperation?.status === 'failed' && compressionOperation.error_message ? (
                <p role="alert" className="text-ui text-red">{compressionOperation.error_message}</p>
              ) : null}
              {compressionError ? <p role="alert" className="text-ui text-red">{compressionError}</p> : null}

              <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-3">
                {(compressionUnknown || compressionOperation?.status === 'outcome_unknown' ||
                  compressionOperation?.status === 'running' ||
                  (!compressionOperation && compressionOperationId)) ? (
                  <Button size="sm" variant="quiet" disabled={compressionBusy !== null} onClick={() => void checkContextCompression()}>
                    {compressionBusy === 'check' ? '检查中…' : '检查压缩状态'}
                  </Button>
                ) : null}
                {compressionOperation?.status === 'preview_ready' ? (
                  <>
                    <Button
                      size="sm"
                      variant="quiet"
                      disabled={compressionBusy === 'cancel' || compressionBusy === 'confirm'}
                      onClick={() => void cancelContextCompression()}
                    >
                      放弃这份预览
                    </Button>
                    <Button
                      size="sm"
                      variant="accent"
                      disabled={compressionBusy !== null}
                      onClick={() => void confirmContextCompression()}
                    >
                      确认压缩后续上下文
                    </Button>
                  </>
                ) : null}
                {(compressionOperation?.status === 'running' || compressionUnknown) && compressionOperationId ? (
                  <Button
                    size="sm"
                    variant="quiet"
                    disabled={compressionBusy !== null}
                    onClick={() => void cancelContextCompression()}
                  >
                    取消压缩
                  </Button>
                ) : null}
                {(compressionOperation?.status === 'failed' || compressionOperation?.status === 'canceled') ? (
                  <Button size="sm" variant="quiet" disabled={compressionBusy !== null} onClick={() => void beginContextCompression()}>
                    重新生成预览
                  </Button>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
