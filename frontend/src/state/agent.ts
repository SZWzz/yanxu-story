import { create } from 'zustand';

import {
  applyEvent,
  emptyProjection,
  noteAcceptedTurn,
  reduceTimeline,
  type AgentEventPayload,
  type StreamProjection,
} from '../domain/agentStream';
import {
  cancelMessageSubmission,
  cancelTurn,
  createSession as createAgentSession,
  deleteSession as deleteAgentSession,
  generateAgentSessionTitle,
  resolveInteraction,
  fetchSessionPage,
  fetchMessageSubmission,
  fetchTimeline,
  patchSession,
  retryTurn,
  retryMessageSubmission,
  regenerateTurn,
  sendMessage,
  setAuthorizationMode,
  type AgentSessionRow,
  type AgentMessageSubmission,
  type AgentMessageSubmissionSnapshot,
  type SendResult,
  type AgentSkillArchiveAttachment,
  type AgentSkillReference,
  type AgentTaskBinding,
  type AgentWorkflow,
  type ArchiveFilter,
  type AuthorizationMode,
} from '../services/agent';
import { useChatDefaultsStore } from './chatDefaults';
import type { SelectionContext } from './documents';

/**
 * The Agent workspace's own state owner (T14, main plan §8).
 *
 * It holds projections and page cursors, never transport: `streamAgentEvents` and
 * its reconnect timer live in `features/agent/useAgentStream.ts`. Two properties
 * the plan asks for are enforced here — a result from a project the author left is
 * dropped, and only one session's stream is open at a time.
 */

export interface StreamState {
  projection: StreamProjection;
  status: 'connecting' | 'live' | 'retry' | 'closed' | 'unauthorized' | 'failed';
  detail: string | null;
  sessionId: string;
  /**
   * Plan 控制变化的唤醒计数（2026-11-26）。
   *
   * 唤醒帧**不是**事件位置：它没有 sequence，也不进 `projection.events`。
   * 它只说明「持久日志有新东西，去重读」。`PlanPanel` 监听这个计数，
   * 变了就重读权威 DTO。
   *
   * 为什么不用 `projection.lastSequence`：唤醒帧若带 sequence，要么是 0
   * （`lastSequence` 不变，界面不重读），要么和刚写的 `plan_changed` 撞号
   * （`applyEvent` 的重复丢弃把**真事件**丢了）。
   */
  planWake?: number;
}

export type SubmitOutcome =
  | 'accepted'
  | 'preparing'
  | 'submission-terminal'
  | 'failed'
  | 'unauthorized'
  | 'not-found'
  | 'request-conflict'
  | 'context-stale'
  | 'outcome-unknown'
  | 'no-draft'
  /** 上一笔还在飞：这一次点击是空操作（F03 验收「请求待定不能重复提交」）。 */
  | 'in-flight';
export type ActionOutcome = 'ok' | 'failed' | 'unauthorized' | 'not-found';

export interface AgentContextSelection {
  scene: 'chapter_generation' | 'continuity_review';
  knowledgeMode?: 'author' | 'character' | 'inherit';
  workScope?: 'project' | 'chapter' | 'selection';
  chapterId?: string;
  sourceIds: string[];
  excludedSourceIds: string[];
  storyPositionId?: string;
  readerPositionId?: string;
  viewerEntityId?: string;
  contextPreparationId?: string;
  contextFingerprint?: string;
  targetSelection?: { kind: 'chapter' | 'document'; id: string };
  reasoningEffort?: string;
  skills?: AgentSkillReference[];
}

interface PendingSubmission {
  requestId: string;
  content: string;
  submittedAt?: number;
  originalDraft?: string;
  /** Exact draft text present when this immutable request was created. */
  draftSnapshot?: string;
  taskBinding: AgentTaskBinding | null;
  workflow?: AgentWorkflow;
  targetSelection?: { kind: 'chapter' | 'document'; id: string };
  reasoningEffort?: string;
  skills?: AgentSkillReference[];
  skillArchives?: AgentSkillArchiveAttachment[];
  context: Record<string, unknown>;
}

export interface OptimisticAgentMessage {
  id: string;
  prompt: string;
  submittedAt: number;
  status: 'running' | 'checking';
}

const PAGE_SIZE = 20;

function newRequestId(): string {
  const random = globalThis.crypto;
  if (random && typeof random.randomUUID === 'function') return random.randomUUID();
  return `req-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

interface AgentState {
  projectId: string | null;
  generation: number;

  status: 'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized';
  detail: string;
  sessions: AgentSessionRow[];
  nextCursor: string | null;
  hasMore: boolean;
  loadingMore: boolean;
  search: string;
  archive: ArchiveFilter;

  activeSessionId: string | null;
  streams: Record<string, StreamState>;
  drafts: Record<string, string>;
  homeDrafts: Record<string, string>;
  optimisticMessages: Record<string, OptimisticAgentMessage>;
  submittedAtByTurn: Record<string, number>;
  submissions: Record<string, AgentMessageSubmissionSnapshot>;
  /** Immutable request snapshot retained after a transport loss until idempotent retry resolves it. */
  pending: Record<string, PendingSubmission>;
  /** Network activity is separate from a retained idempotency snapshot. */
  submitting: Record<string, boolean>;
  taskBinding: AgentTaskBinding | null;
  setTaskBinding: (binding: AgentTaskBinding | null) => void;
  /**
   * 作者在蓝图里选定的来源引用（B10）：只存服务端给出的那份引用对象，原样随下一条消息发送，
   * 本地不算 hash、不改内容。发送被接受后清空；结果未知时保留（重试复用同一份 idempotency 快照）。
   */
  authorWorkflowSource: Record<string, unknown> | null;
  /**
   * 文稿侧的就近动作只**预填**一句话（B13）：写进这条请求，Composer 落到当前草稿槽
   * （有会话落会话草稿、没会话落未绑定草稿）。token 递增，所以同一句话可重复预填。
   * 这里**不是**发送通道：预填之后要不要发，由作者按发送键决定。
   */
  composerRequest: { text: string; token: number; preserveDraft?: boolean; targetSessionId?: string | null } | null;
  prefillComposer: (text: string, options?: boolean | { preserveDraft?: boolean; targetSessionId?: string | null }) => void;
  clearComposerRequest: () => void;
  setAuthorWorkflowSource: (source: Record<string, unknown> | null) => void;

  reset: () => void;
  forgetProject: (projectId: string) => void;

  loadSessions: (projectId: string, options?: { archive?: ArchiveFilter }) => Promise<void>;
  loadMore: () => Promise<void>;
  setSearch: (projectId: string, needle: string) => Promise<void>;
  setArchive: (projectId: string, archive: ArchiveFilter) => Promise<void>;

  openSession: (projectId: string, sessionId: string) => Promise<void>;
  closeStream: (sessionId: string) => void;
  setStreamStatus: (sessionId: string, status: StreamState['status'], detail?: string | null) => void;
  ingestEvent: (sessionId: string, event: AgentEventPayload) => StreamProjection;
  /** Plan 控制变化的唤醒：只 bump 计数，不碰 projection（见 `StreamState.planWake`）。 */
  notePlanWake: (sessionId: string) => void;
  refreshSession: (projectId: string, sessionId: string) => Promise<void>;

  setDraft: (sessionId: string, text: string) => void;
  beginOptimisticMessage: (sessionId: string, prompt: string, submittedAt?: number) => string;
  setOptimisticMessageStatus: (sessionId: string, id: string, status: OptimisticAgentMessage['status']) => void;
  clearOptimisticMessage: (sessionId: string, id?: string) => void;
  /** The task selected for the next message; the server applies its matching run policy. */
  workflow: AgentWorkflow;
  setWorkflow: (workflow: AgentWorkflow) => void;
  submit: (
    projectId: string,
    sessionId: string,
    selection?: SelectionContext | null,
    contextSelection?: AgentContextSelection,
    skillArchives?: AgentSkillArchiveAttachment[],
    options?: { submittedContent?: string; submittedAt?: number; draftSnapshot?: string },
  ) => Promise<SubmitOutcome>;
  refreshPendingSubmission: (projectId: string, sessionId: string) => Promise<SubmitOutcome>;
  cancelPendingSubmission: (projectId: string, sessionId: string) => Promise<ActionOutcome>;

  setMode: (projectId: string, sessionId: string, mode: AuthorizationMode) => Promise<void>;
  /** The three turn actions are per row: a button acts on the turn it sits under. */
  requestCancel: (projectId: string, sessionId: string, turnId: string) => Promise<ActionOutcome>;
  requestRetry: (projectId: string, sessionId: string, turnId: string) => Promise<ActionOutcome>;
  requestRegenerate: (projectId: string, sessionId: string, turnId: string) => Promise<ActionOutcome>;
  requestInteraction: (
    projectId: string,
    sessionId: string,
    turnId: string,
    interaction: {
      decision?: 'approve' | 'reject';
      answer?: string;
      interactionId?: string;
      toolCallId?: string;
      version?: number;
    },
  ) => Promise<ActionOutcome>;

  createAndOpen: (
    projectId: string,
    title: string,
    chapterId?: string | null,
    options?: { authorizationMode?: AuthorizationMode; context?: Record<string, unknown> },
  ) => Promise<string | null>;
  createSession: (
    projectId: string,
    title: string,
    chapterId?: string | null,
    context?: Record<string, unknown>,
  ) => Promise<string | null>;
  renameSession: (projectId: string, sessionId: string, title: string) => Promise<'ok' | 'conflict' | 'failed'>;
  setArchived: (projectId: string, sessionId: string, archived: boolean) => Promise<'ok' | 'running' | 'conflict' | 'failed'>;
  deleteSession: (projectId: string, sessionId: string) => Promise<'ok' | 'not-found' | 'not-archived' | 'running' | 'conflict' | 'failed'>;
}

/**
 * 哪些「会话 + 项目」此刻真的有一笔提交在飞。
 *
 * 这一格不能由 `pending` 兼任：`pending` 是**幂等键**，响应丢失（sendMessage 抛出）时故意留着，
 * 好让下一次点击复用同一个 request_id（服务端会答 `created: false` 而不是开第二笔回合）。
 * 所以「在飞」与「有幂等键可复用」是两件事，混成一个标记就会要么允许连点两次发两笔，
 * 要么把丢了响应的会话永久锁死。F03 实测到的是前者：连点两次，sendMessage 被调两次。
 */
const submitsInFlight = new Set<string>();
const submissionChecksInFlight = new Set<string>();
const autoTitlesInFlight = new Set<string>();
const ACTIVE_SUBMISSION_STATUSES = new Set(['waiting_predecessor', 'preparing', 'compacting']);

const base = create<AgentState>()((set, get) => {  // Every async result carries the generation it was produced under; a stale one
  // is dropped instead of painting a project the author has already left.
  const current = (projectId: string) => {
    const state = get();
    return state.projectId === projectId && state.sessions !== null;
  };

  function patchStream(sessionId: string, patch: Partial<StreamState>) {
    const streams = get().streams;
    const existing = streams[sessionId] ?? {
      sessionId,
      projection: emptyProjection(),
      status: 'connecting' as const,
      detail: null,
      planWake: 0,
    };
    set({ streams: { ...streams, [sessionId]: { ...existing, ...patch } } });
  }

  function upsertSession(row: AgentSessionRow) {
    const sessions = get().sessions;
    const index = sessions.findIndex((item) => item.id === row.id);
    if (index === -1) {
      set({ sessions: [row, ...sessions] });
      return;
    }
    const next = [...sessions];
    next[index] = row;
    set({ sessions: next });
  }

  async function createSessionRow(
    projectId: string,
    title: string,
    chapterId?: string | null,
    context?: Record<string, unknown>,
    authorizationModeOverride?: AuthorizationMode,
  ) {
    const generation = get().generation;
    const authorizationMode = authorizationModeOverride ?? useChatDefaultsStore.getState().defaultAuthorizationMode;
    const result = await createAgentSession(projectId, {
      title,
      authorizationMode,
      ...(chapterId ? { chapterId } : {}),
      ...(context && Object.keys(context).length ? { context } : {}),
    });
    const activeProjectId = get().projectId;
    if (get().generation !== generation || (activeProjectId !== null && activeProjectId !== projectId)) return null;
    if (result.kind !== 'ok') {
      set({ detail: result.kind === 'failed' ? result.detail : result.kind });
      return null;
    }
    if (activeProjectId === null) set({ projectId });
    upsertSession(result.session);
    set({ detail: '' });
    return result.session.id;
  }

  function requestAutoTitle(projectId: string, sessionId: string, expectedTitle: string) {
    const key = `${projectId} ${sessionId}`;
    if (!expectedTitle.trim() || autoTitlesInFlight.has(key)) return;
    autoTitlesInFlight.add(key);
    void generateAgentSessionTitle(projectId, sessionId)
      .then((titleResult) => {
        if (titleResult.kind !== 'ok' || get().projectId !== projectId) return;
        const currentSession = get().sessions.find((row) => row.id === sessionId);
        if (currentSession?.title.trim() === expectedTitle.trim()) upsertSession(titleResult.session);
      })
      .catch(() => undefined)
      .finally(() => autoTitlesInFlight.delete(key));
  }

  function removePendingSubmission(sessionId: string) {
    const pending = { ...get().pending };
    const submissions = { ...get().submissions };
    delete pending[sessionId];
    delete submissions[sessionId];
    set({ pending, submissions, submitting: { ...get().submitting, [sessionId]: false } });
  }

  function acceptPendingSubmission(
    projectId: string,
    sessionId: string,
    request: PendingSubmission,
    session: AgentSessionRow,
    turn: NonNullable<AgentMessageSubmissionSnapshot['turn']>,
  ): SubmitOutcome {
    if (get().pending[sessionId]?.requestId !== request.requestId) return 'accepted';
    const currentSession = get().sessions.find((row) => row.id === sessionId);
    const fallbackTitle = [...request.content.trim()].slice(0, 160).join('');
    const acceptedSession = session.title.trim()
      ? session
      : currentSession?.title.trim()
        ? currentSession
        : { ...session, title: fallbackTitle };
    if (acceptedSession.project_id === projectId) upsertSession(acceptedSession);
    const currentDraft = get().drafts[sessionId] ?? '';
    const nextDraft = request.draftSnapshot === undefined || currentDraft === request.draftSnapshot
      ? ''
      : currentDraft;
    set({ drafts: { ...get().drafts, [sessionId]: nextDraft }, authorWorkflowSource: null });
    const selectedBinding = get().taskBinding;
    if (
      request.taskBinding && selectedBinding &&
      request.taskBinding.taskId === selectedBinding.taskId &&
      request.taskBinding.batchId === selectedBinding.batchId &&
      request.taskBinding.itemId === selectedBinding.itemId
    ) set({ taskBinding: null });
    const stream = get().streams[sessionId];
    const optimisticMessage = get().optimisticMessages[sessionId];
    const submittedAt = request.submittedAt ?? optimisticMessage?.submittedAt;
    if (stream) {
      patchStream(sessionId, {
        projection: noteAcceptedTurn(stream.projection, turn.id, request.content),
      });
    }
    const optimisticMessages = { ...get().optimisticMessages };
    delete optimisticMessages[sessionId];
    set({
      optimisticMessages,
      ...(submittedAt !== undefined
        ? { submittedAtByTurn: { ...get().submittedAtByTurn, [turn.id]: submittedAt } }
        : {}),
    });
    removePendingSubmission(sessionId);
    set({ detail: '' });
    const acceptedTitle = acceptedSession.title.trim();
    if (acceptedTitle === fallbackTitle || acceptedTitle === '未命名任务') {
      requestAutoTitle(projectId, sessionId, acceptedTitle);
    }
    return 'accepted';
  }

  function storeSubmission(sessionId: string, submission: AgentMessageSubmission, turn: AgentMessageSubmissionSnapshot['turn'] = null) {
    set({
      submissions: {
        ...get().submissions,
        [sessionId]: { ...submission, turn },
      },
    });
  }

  function submissionOutcome(sessionId: string, submission: AgentMessageSubmissionSnapshot): SubmitOutcome {
    storeSubmission(sessionId, submission, submission.turn);
    if (ACTIVE_SUBMISSION_STATUSES.has(submission.status)) {
      set({ detail: '' });
      return 'preparing';
    }
    if (submission.status === 'queued') {
      const request = get().pending[sessionId];
      const session = get().sessions.find((row) => row.id === sessionId);
      if (request && session && submission.turn) {
        return acceptPendingSubmission(session.project_id, sessionId, request, session, submission.turn);
      }
      set({ detail: '请求已进入队列，但回合信息尚未同步；正在保留原请求以便核对。' });
      return 'outcome-unknown';
    }
    const optimisticMessage = get().optimisticMessages[sessionId];
    if (submission.status === 'outcome_unknown') {
      if (optimisticMessage) get().setOptimisticMessageStatus(sessionId, optimisticMessage.id, 'checking');
    } else {
      const request = get().pending[sessionId];
      const currentDraft = get().drafts[sessionId] ?? '';
      if (request?.originalDraft && currentDraft === '') {
        set({ drafts: { ...get().drafts, [sessionId]: request.originalDraft } });
      }
      get().clearOptimisticMessage(sessionId);
    }
    const message = submission.error_message || '上下文准备未完成，可核对后重试原请求。';
    set({ detail: message });
    return 'submission-terminal';
  }

  let listGeneration = 0;

  return {
    projectId: null,
    generation: 0,
    status: 'idle',
    detail: '',
    sessions: [],
    nextCursor: null,
    hasMore: false,
    loadingMore: false,
    search: '',
    archive: 'active',
    activeSessionId: null,
    streams: {},
    drafts: {},
    homeDrafts: {},
    optimisticMessages: {},
    submittedAtByTurn: {},
    submissions: {},
    pending: {},
    submitting: {},
    taskBinding: null,
    authorWorkflowSource: null,
    composerRequest: null,
    workflow: '' as AgentWorkflow,

    reset: () => {
      listGeneration += 1;
      set((state) => ({
        projectId: null,
        generation: state.generation + 1,
        status: 'idle',
        detail: '',
        sessions: [],
        nextCursor: null,
        hasMore: false,
        loadingMore: false,
        search: '',
        archive: 'active',
        activeSessionId: null,
        streams: {},
        drafts: {},
        homeDrafts: {},
        optimisticMessages: {},
        submittedAtByTurn: {},
        submissions: {},
        pending: {},
        submitting: {},
        taskBinding: null,
        authorWorkflowSource: null,
        composerRequest: null,
        workflow: '' as AgentWorkflow,
      }));
    },

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      get().reset();
    },

    loadSessions: async (projectId, options = {}) => {
      const generation = get().generation;
      const listMine = ++listGeneration;
      const archive = options.archive ?? get().archive;
      set((state) => ({
        projectId,
        generation: state.generation,
        archive,
        taskBinding: state.projectId === projectId ? state.taskBinding : null,
        status: 'loading',
        detail: '',
      }));
      const result = await fetchSessionPage(projectId, {
        limit: PAGE_SIZE,
        archive,
        search: get().search,
      });
      if (listMine !== listGeneration || get().generation !== generation || !current(projectId)) return;
      if (result.kind === 'unauthorized') {
        set({ status: 'unauthorized', detail: '' });
        return;
      }
      if (result.kind === 'failed') {
        set({ status: 'failed', detail: result.detail });
        return;
      }
      set({
        status: 'ready',
        detail: '',
        sessions: result.sessions,
        nextCursor: result.nextCursor,
        hasMore: result.hasMore,
        loadingMore: false,
      });
    },

    loadMore: async () => {
      const { projectId, nextCursor, archive, search } = get();
      if (!projectId || !nextCursor || get().loadingMore) return;
      const generation = get().generation;
      const listMine = listGeneration;
      set({ loadingMore: true });
      const result = await fetchSessionPage(projectId, { limit: PAGE_SIZE, archive, search, cursor: nextCursor });
      if (listMine !== listGeneration || get().generation !== generation || !current(projectId)) {
        set({ loadingMore: false });
        return;
      }
      if (result.kind !== 'ok') {
        set({ loadingMore: false, detail: result.kind === 'unauthorized' ? '' : result.detail });
        return;
      }
      const seen = new Set(get().sessions.map((row) => row.id));
      set({
        sessions: [...get().sessions, ...result.sessions.filter((row) => !seen.has(row.id))],
        nextCursor: result.nextCursor,
        hasMore: result.hasMore,
        loadingMore: false,
      });
    },

    setSearch: async (projectId, needle) => {
      set({ search: needle });
      await get().loadSessions(projectId);
    },

    setArchive: async (projectId, archive) => {
      await get().loadSessions(projectId, { archive });
    },

    openSession: async (projectId, sessionId) => {
      const generation = get().generation;
      // One visible session, so one live stream: anything else was a background
      // connection the author cannot see or cancel.
      for (const other of Object.keys(get().streams)) {
        if (other !== sessionId) get().closeStream(other);
      }
      set({ activeSessionId: sessionId, projectId });
      patchStream(sessionId, { status: 'connecting', detail: null });
      const result = await fetchTimeline(projectId, sessionId);
      if (get().generation !== generation || get().activeSessionId !== sessionId) return;
      if (result.kind !== 'ok') {
        patchStream(sessionId, {
          status: result.kind === 'unauthorized' ? 'unauthorized' : 'failed',
          detail: result.kind === 'failed' ? result.detail : result.kind,
        });
        return;
      }
      const currentProjection = get().streams[sessionId]?.projection ?? emptyProjection();
      const serverEpoch = result.timeline.event_epoch;
      const epochChanged = Boolean(
        currentProjection.eventEpoch && serverEpoch && currentProjection.eventEpoch !== serverEpoch,
      );
      const restoredBehindCursor = result.timeline.last_sequence < currentProjection.lastSequence;
      const baseline = epochChanged || restoredBehindCursor ? emptyProjection() : currentProjection;
      const replayedProjection = reduceTimeline(result.timeline, baseline);
      patchStream(sessionId, { projection: replayedProjection });
      const currentSession = get().sessions.find((row) => row.id === sessionId);
      const firstPrompt = replayedProjection.order
        .map((turnId) => replayedProjection.turns[turnId]?.prompt.trim())
        .find((prompt) => Boolean(prompt));
      const firstMessageFallbackTitle = firstPrompt
        ? [...firstPrompt].slice(0, 160).join('')
        : null;
      const currentTitle = currentSession?.title.trim();
      if (
        currentSession &&
        (currentTitle === '未命名任务' || currentTitle === firstMessageFallbackTitle)
      ) {
        // The first message is a display fallback. If its one-shot title request
        // failed previously, reopening the chat retries it; the server still refuses
        // to replace an author-renamed title.
        requestAutoTitle(projectId, sessionId, currentSession.title);
      }
    },

    closeStream: (sessionId) => {
      patchStream(sessionId, { status: 'closed' });
      if (get().activeSessionId === sessionId) set({ activeSessionId: null });
    },

    setStreamStatus: (sessionId, status, detail = null) => {
      patchStream(sessionId, { status, detail });
    },

    ingestEvent: (sessionId, event) => {
      const stream = get().streams[sessionId];
      // A closed or never-opened stream has no viewer: dropping its events is what
      // keeps a late frame from resurrecting a session the author left.
      if (!stream || stream.status === 'closed') return stream?.projection ?? emptyProjection();
      const projection = applyEvent(stream.projection, event);
      patchStream(sessionId, { projection });
      return projection;
    },

    notePlanWake: (sessionId) => {
      const current = get().streams[sessionId];
      if (!current) return;
      patchStream(sessionId, { planWake: (current.planWake ?? 0) + 1 });
    },

    refreshSession: async (projectId, sessionId) => {
      await get().openSession(projectId, sessionId);
    },

    setDraft: (sessionId, text) => set({ drafts: { ...get().drafts, [sessionId]: text } }),
    beginOptimisticMessage: (sessionId, prompt, submittedAt = Date.now()) => {
      const id = newRequestId();
      set({
        optimisticMessages: {
          ...get().optimisticMessages,
          [sessionId]: { id, prompt, submittedAt, status: 'running' },
        },
      });
      return id;
    },
    setOptimisticMessageStatus: (sessionId, id, status) => {
      const current = get().optimisticMessages[sessionId];
      if (!current || current.id !== id) return;
      set({
        optimisticMessages: {
          ...get().optimisticMessages,
          [sessionId]: { ...current, status },
        },
      });
    },
    clearOptimisticMessage: (sessionId, id) => {
      const current = get().optimisticMessages[sessionId];
      if (!current || (id && current.id !== id)) return;
      const optimisticMessages = { ...get().optimisticMessages };
      delete optimisticMessages[sessionId];
      set({ optimisticMessages });
    },

    prefillComposer: (text, options) => {
      if (!text.trim()) return;
      const preserveDraft = typeof options === 'boolean' ? options : options?.preserveDraft;
      const targetSessionId = typeof options === 'object' && options !== null ? options.targetSessionId : undefined;
      set({ composerRequest: { text, token: (get().composerRequest?.token ?? 0) + 1, preserveDraft, targetSessionId } });
    },
    clearComposerRequest: () => set({ composerRequest: null }),

    setTaskBinding: (taskBinding) => set({ taskBinding }),

    setAuthorWorkflowSource: (authorWorkflowSource) => set({ authorWorkflowSource }),

    setWorkflow: (workflow) => set({ workflow }),

    submit: async (projectId, sessionId, selection = null, contextSelection, skillArchives, options) => {
      const draftSnapshot = get().drafts[sessionId] ?? '';
      const draftContent = (options?.submittedContent ?? draftSnapshot).trim();
      const shouldGenerateTitle = !String(
        get().sessions.find((row) => row.id === sessionId)?.title ?? '',
      ).trim();
      const existing = get().pending[sessionId];
      const attachedArchives = existing?.skillArchives ?? skillArchives?.map((archive) => ({ ...archive })) ?? [];
      const archiveFilename = attachedArchives[0]?.filename;
      const content = draftContent || (archiveFilename ? `请安装附件中的 Skill 压缩包：${archiveFilename}` : '');
      const requestContent = draftContent && archiveFilename
        ? `${draftContent}\n\n附件：${archiveFilename}`
        : content;
      if (!content && !existing) return 'no-draft';
      const flight = `${projectId} ${sessionId}`;
      if (submitsInFlight.has(flight)) return 'in-flight';
      const workflow = get().workflow;
      const scene =
        contextSelection?.scene ??
        (workflow === 'continuity_check' ? 'continuity_review' : 'chapter_generation');
      const knowledgeMode = contextSelection?.knowledgeMode ?? (
        workflow === 'continue_chapter' || workflow === 'rewrite_selection' ? 'inherit' : 'author'
      );
      const workScope = contextSelection?.workScope ?? (
        selection
          ? 'selection'
          : (workflow === 'continue_chapter' || workflow === 'rewrite_selection') && contextSelection?.chapterId
            ? 'chapter'
            : 'project'
      );
      const context: Record<string, unknown> = {
        context_version: 2,
        work_scope: workScope,
        knowledge_mode: knowledgeMode,
        ...(contextSelection?.chapterId ? { chapter_id: contextSelection.chapterId } : {}),
        scene,
        query: requestContent,
        ...(get().authorWorkflowSource
          ? { author_workflow_source: get().authorWorkflowSource }
          : {}),
        source_ids: contextSelection?.sourceIds ?? [],
        excluded_source_ids: contextSelection?.excludedSourceIds ?? [],
        ...(contextSelection?.storyPositionId
          ? { story_position_id: contextSelection.storyPositionId }
          : {}),
        ...(contextSelection?.readerPositionId
          ? { reader_position_id: contextSelection.readerPositionId }
          : {}),
        ...(contextSelection?.viewerEntityId
          ? { viewer_entity_id: contextSelection.viewerEntityId }
          : {}),
        ...(contextSelection?.targetSelection
          ? { target_selection: { ...contextSelection.targetSelection } }
          : {}),
        ...(contextSelection?.contextPreparationId
          ? { context_preparation_id: contextSelection.contextPreparationId }
          : {}),
        ...(contextSelection?.contextFingerprint
          ? { context_fingerprint: contextSelection.contextFingerprint }
          : {}),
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
      };
      const request: PendingSubmission = existing ?? {
        requestId: newRequestId(),
        content: requestContent,
        submittedAt: options?.submittedAt ?? get().optimisticMessages[sessionId]?.submittedAt ?? Date.now(),
        originalDraft: options?.submittedContent ?? draftSnapshot,
        draftSnapshot: options?.draftSnapshot ?? draftSnapshot,
        taskBinding: get().taskBinding,
        ...(workflow ? { workflow } : {}),
        ...(contextSelection?.targetSelection ? { targetSelection: { ...contextSelection.targetSelection } } : {}),
        ...(contextSelection?.reasoningEffort
          ? { reasoningEffort: contextSelection.reasoningEffort }
          : {}),
        ...(contextSelection?.skills?.length ? { skills: contextSelection.skills.map((item) => ({ ...item })) } : {}),
        ...(attachedArchives.length ? { skillArchives: attachedArchives } : {}),
        context,
      };
      // A retry of the same text reuses the id, which is what makes a lost response
      // idempotent: the server answers `created: false` with the same turn.
      set({
        pending: { ...get().pending, [sessionId]: request },
        submitting: { ...get().submitting, [sessionId]: true },
        detail: '',
      });
      submitsInFlight.add(flight);

      const sendSavedRequest = () => sendMessage(projectId, {
        sessionId,
        requestId: request.requestId,
        content: request.content,
        taskBinding: request.taskBinding,
        // The task type and context are part of the immutable idempotency snapshot.
        ...(request.workflow ? { workflow: request.workflow } : {}),
        ...(request.targetSelection ? { targetSelection: request.targetSelection } : {}),
        ...(request.reasoningEffort ? { reasoningEffort: request.reasoningEffort } : {}),
        ...(request.skills?.length ? { skills: request.skills } : {}),
        ...(request.skillArchives?.length ? { skillArchives: request.skillArchives } : {}),
        context: request.context,
      });
      let result: SendResult;
      try {
        const knownSubmission = existing ? get().submissions[sessionId] : undefined;
        if (!knownSubmission) {
          result = await sendSavedRequest();
        } else {
          const reconciled = await fetchMessageSubmission(projectId, sessionId, request.requestId);
          if (reconciled.kind === 'ok') {
            const outcome = submissionOutcome(sessionId, reconciled.submission);
            if (outcome === 'accepted' || outcome === 'preparing' || outcome === 'outcome-unknown') return outcome;
            result = await retryMessageSubmission(projectId, sessionId, request.requestId);
          } else if (reconciled.kind === 'not-found') {
            // No durable record exists. Reposting the immutable ID is safe and lets
            // the server create it if the original request never arrived.
            result = await sendSavedRequest();
          } else if (reconciled.kind === 'unknown' || (reconciled.kind === 'failed' && reconciled.detail === 'network')) {
            set({ detail: '暂时无法核对请求状态。原始输入与请求编号已保留，请稍后重试。' });
            return 'outcome-unknown';
          } else if (reconciled.kind === 'unauthorized') {
            set({ detail: '需要登录后才能核对这条请求。' });
            return 'unauthorized';
          } else if (reconciled.kind === 'conflict') {
            set({ detail: reconciled.message });
            return 'request-conflict';
          } else {
            set({ detail: '无法核对这条请求的当前状态。' });
            return 'failed';
          }
        }
      } finally {
        // 抛出时也要放行：否则一次网络意外就把这个会话永久锁死。
        // 注意这里**不清** `pending` —— 丢了响应的那一笔正是要留着幂等键的那一格。
        submitsInFlight.delete(flight);
        if (get().pending[sessionId]?.requestId === request.requestId) {
          set({ submitting: { ...get().submitting, [sessionId]: false } });
        }
      }
      if (result.kind === 'unknown' || (result.kind === 'failed' && result.detail === 'network')) {
        set({ detail: '提交结果未知。输入已保留；点击“核对并重试原请求”将复用原请求。' });
        const optimisticMessage = get().optimisticMessages[sessionId];
        if (optimisticMessage) get().setOptimisticMessageStatus(sessionId, optimisticMessage.id, 'checking');
        return 'outcome-unknown';
      }
      if (result.kind === 'preparing') {
        storeSubmission(sessionId, result.submission);
        set({ detail: '' });
        return 'preparing';
      }
      if (result.kind === 'submission-terminal') {
        storeSubmission(sessionId, result.submission);
        set({ detail: result.submission.error_message || '上下文准备未完成，可核对后重试原请求。' });
        return 'submission-terminal';
      }
      if (result.kind === 'accepted') {
        if (shouldGenerateTitle) {
          requestAutoTitle(projectId, sessionId, result.session.title);
        }
        return acceptPendingSubmission(projectId, sessionId, request, result.session, result.turn);
      }
      if (get().pending[sessionId]?.requestId === request.requestId) {
        removePendingSubmission(sessionId);
      }
      if (result.kind === 'request-conflict') {
        set({ detail: result.message });
        return 'request-conflict';
      }
      if (result.kind === 'context-stale') {
        set({ detail: result.message });
        return 'context-stale';
      }
      set({ detail: result.kind === 'failed' ? result.detail : result.kind });
      return result.kind === 'unauthorized' ? 'unauthorized' : result.kind === 'not-found' ? 'not-found' : 'failed';
    },

    refreshPendingSubmission: async (projectId, sessionId) => {
      const request = get().pending[sessionId];
      if (!request) return 'no-draft';
      const flight = `${projectId} ${sessionId}`;
      if (submissionChecksInFlight.has(flight)) return 'in-flight';
      submissionChecksInFlight.add(flight);
      try {
        const result = await fetchMessageSubmission(projectId, sessionId, request.requestId);
        if (get().pending[sessionId]?.requestId !== request.requestId) return 'no-draft';
        if (result.kind === 'ok') return submissionOutcome(sessionId, result.submission);
        if (result.kind === 'unknown' || (result.kind === 'failed' && result.detail === 'network')) {
          set({ detail: '暂时无法核对请求状态；系统会继续保留原输入。' });
          return 'outcome-unknown';
        }
        if (result.kind === 'unauthorized') {
          set({ detail: '需要登录后才能核对这条请求。' });
          return 'unauthorized';
        }
        if (result.kind === 'not-found') {
          set({ detail: '暂时查不到这条请求；重试时会复用原请求编号核对。' });
          return 'outcome-unknown';
        }
        set({ detail: result.kind === 'conflict' ? result.message : result.detail });
        return result.kind === 'conflict' ? 'request-conflict' : 'failed';
      } finally {
        submissionChecksInFlight.delete(flight);
      }
    },

    cancelPendingSubmission: async (projectId, sessionId) => {
      const request = get().pending[sessionId];
      if (!request) return 'not-found';
      const result = await cancelMessageSubmission(projectId, sessionId, request.requestId);
      if (get().pending[sessionId]?.requestId !== request.requestId) return 'ok';
      if (result.kind === 'not-found') {
        // The server confirms it never accepted the request; leave the text editable.
        removePendingSubmission(sessionId);
        set({ detail: '' });
        return 'ok';
      }
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' || result.kind === 'unknown'
          ? result.detail
          : result.kind === 'conflict'
            ? result.message
            : result.kind });
        return result.kind === 'unauthorized' ? 'unauthorized' : 'failed';
      }
      const snapshot = result.submission;
      storeSubmission(sessionId, snapshot, snapshot.turn);
      if (snapshot.status === 'queued' && snapshot.turn) {
        const session = get().sessions.find((row) => row.id === sessionId);
        if (session) {
          acceptPendingSubmission(projectId, sessionId, request, session, snapshot.turn);
          set({ detail: '请求已进入队列，取消没有赶上；原输入已从草稿移出。' });
          return 'ok';
        }
      }
      if (snapshot.status === 'canceled') {
        removePendingSubmission(sessionId);
        set({ detail: '' });
        return 'ok';
      }
      set({ detail: snapshot.error_message || '请求尚未取消，请稍后查看状态。' });
      return 'failed';
    },

    setMode: async (projectId, sessionId, mode) => {
      const generation = get().generation;
      const before = get().sessions.find((row) => row.id === sessionId)?.authorization_mode ?? 'auto';
      const optimistic = get().sessions.map((row) => (row.id === sessionId ? { ...row, authorization_mode: mode } : row));
      set({ sessions: optimistic });
      const result = await setAuthorizationMode(projectId, sessionId, mode);
      if (get().generation !== generation || (get().projectId !== null && !current(projectId))) return;
      if (result.kind !== 'ok') {
        set({
          sessions: get().sessions.map((row) =>
            row.id === sessionId ? { ...row, authorization_mode: before } : row,
          ),
          detail: result.kind === 'failed' ? result.detail : result.kind,
        });
        return;
      }
      upsertSession({ ...result.session, authorization_mode: mode });
      set({ detail: '' });
    },

    requestCancel: async (projectId, sessionId, turnId) => {
      const result = await cancelTurn(projectId, sessionId, turnId);
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? result.detail : result.kind });
        return result.kind === 'not-found' ? 'not-found' : 'failed';
      }
      set({ detail: '' });
      return 'ok';
    },

    requestInteraction: async (projectId, sessionId, turnId, interaction) => {
      const result = await resolveInteraction(projectId, { sessionId, turnId, ...interaction });
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? result.detail : result.kind });
        return result.kind === 'not-found'
          ? 'not-found'
          : result.kind === 'unauthorized'
            ? 'unauthorized'
            : 'failed';
      }
      // The server's own event says the turn moved on; do not guess it here.
      set({ detail: '' });
      return 'ok';
    },

    requestRetry: async (projectId, sessionId, turnId) => {
      const result = await retryTurn(projectId, sessionId, turnId);
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? result.detail : result.kind });
        return result.kind === 'not-found' ? 'not-found' : 'failed';
      }
      set({ detail: '' });
      return 'ok';
    },

    requestRegenerate: async (projectId, sessionId, turnId) => {
      const result = await regenerateTurn(projectId, sessionId, turnId);
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? result.detail : result.kind });
        return result.kind === 'not-found'
          ? 'not-found'
          : result.kind === 'unauthorized'
            ? 'unauthorized'
            : 'failed';
      }
      set({ detail: '' });
      await get().refreshSession(projectId, sessionId);
      return 'ok';
    },

    createSession: (projectId, title, chapterId, context) => createSessionRow(projectId, title, chapterId, context),

    createAndOpen: async (projectId, title, chapterId, options) => {
      const generation = get().generation;
      const sessionId = await createSessionRow(projectId, title, chapterId, options?.context, options?.authorizationMode);
      if (!sessionId || get().generation !== generation || get().projectId !== projectId) return null;
      await get().openSession(projectId, sessionId);
      return get().generation === generation && get().projectId === projectId ? sessionId : null;
    },

    renameSession: async (projectId, sessionId, title) => {
      const generation = get().generation;
      const row = get().sessions.find((item) => item.id === sessionId);
      if (!row) return 'failed';
      const result = await patchSession(projectId, sessionId, { title, expectedUpdatedAt: row.updated_at });
      if (get().generation !== generation || (get().projectId !== null && !current(projectId))) return 'failed';
      if (result.kind === 'ok') {
        upsertSession(result.session);
        return 'ok';
      }
      if (result.kind === 'conflict') return 'conflict';
      return 'failed';
    },

    setArchived: async (projectId, sessionId, archived) => {
      const generation = get().generation;
      const row = get().sessions.find((item) => item.id === sessionId);
      if (!row) return 'failed';
      const result = await patchSession(projectId, sessionId, { archived, expectedUpdatedAt: row.updated_at });
      if (get().generation !== generation || (get().projectId !== null && !current(projectId))) return 'failed';
      if (result.kind === 'running') return 'running';
      if (result.kind === 'conflict') return 'conflict';
      if (result.kind !== 'ok') return 'failed';
      await get().loadSessions(projectId);
      return 'ok';
    },

    deleteSession: async (projectId, sessionId) => {
      const generation = get().generation;
      const row = get().sessions.find((item) => item.id === sessionId);
      if (!row) return 'not-found';
      if (!row.archived) return 'not-archived';

      const result = await deleteAgentSession(projectId, sessionId, row.updated_at);
      if (get().generation !== generation || (get().projectId !== null && !current(projectId))) return 'failed';
      if (result.kind === 'running') return 'running';
      if (result.kind === 'not-archived') return 'not-archived';
      if (result.kind === 'conflict') return 'conflict';
      if (result.kind !== 'ok' && result.kind !== 'not-found') return 'failed';

      if (get().activeSessionId === sessionId) get().closeStream(sessionId);
      const omitSession = <T,>(records: Record<string, T>) =>
        Object.fromEntries(Object.entries(records).filter(([id]) => id !== sessionId)) as Record<string, T>;
      set({
        sessions: get().sessions.filter((item) => item.id !== sessionId),
        streams: omitSession(get().streams),
        drafts: omitSession(get().drafts),
        submissions: omitSession(get().submissions),
        pending: omitSession(get().pending),
        submitting: omitSession(get().submitting),
        activeSessionId: get().activeSessionId === sessionId ? null : get().activeSessionId,
      });
      await get().loadSessions(projectId);
      return 'ok';
    },
  };
});

export const useAgentStore = Object.assign(base, {
  /** Non-hook accessor for the stream wiring and tests. */
  streamOf: (sessionId: string): StreamState | undefined => base.getState().streams[sessionId],
});
