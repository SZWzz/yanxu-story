import type {
  ActionOutcome, AgentContextSelection, ComposerPrefillOptions, OptimisticAgentMessage, PendingSubmission, SubmitOutcome,
} from './agentSubmission';
export { messageWritePolicy, type ActionOutcome, type AgentContextSelection, type OptimisticAgentMessage, type SubmitOutcome } from './agentSubmission';
import { create } from 'zustand';

import {
  applyEvent,
  emptyProjection,
  noteAcceptedTurn,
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
  patchSession,
  retryTurn,
  retryMessageSubmission,
  regenerateTurn,
  sendMessage,
  setAuthorizationMode,
  type AgentSessionRow,
  type SessionAttention,
  type AgentMessageSubmission,
  type AgentMessageSubmissionSnapshot,
  type SendResult,
  type TurnResult,
  type AgentSkillArchiveAttachment,
  type AgentWorkflow,
  type ArchiveFilter,
  type AuthorizationMode,
} from '../services/agent';
import { useChatDefaultsStore } from './chatDefaults';
import type { SelectionContext } from './documents';
import { passageContext, type QuotedPassage } from './quotedPassages';
import { usePlotNavigation } from './plotNavigation';
import type { DraftTarget } from '../features/agent/chapterTask';
import { createSessionOpenCoordinator } from './agentSessionOpen';
import { selectWorkflowSource, sourceWorkflow, workflowSourceFor, type SourceSelection } from './authorWorkflowSources';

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

const PAGE_SIZE = 20;

export function newRequestId(): string {
  const random = globalThis.crypto;
  if (random && typeof random.randomUUID === 'function') return random.randomUUID();
  return `req-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

interface AgentState extends SourceSelection {
  generation: number;

  status: 'idle' | 'loading' | 'ready' | 'failed' | 'unauthorized';
  detail: string;
  sessions: AgentSessionRow[];
  nextCursor: string | null;
  hasMore: boolean;
  loadingMore: boolean;
  search: string;
  archive: ArchiveFilter;

  streams: Record<string, StreamState>;
  drafts: Record<string, string>;
  composerTargets: Record<string, DraftTarget>;
  homeDrafts: Record<string, string>;
  optimisticMessages: Record<string, OptimisticAgentMessage>;
  submittedAtByTurn: Record<string, number>;
  submissions: Record<string, AgentMessageSubmissionSnapshot>;
  /** Immutable request snapshot retained after a transport loss until idempotent retry resolves it. */
  pending: Record<string, PendingSubmission>;
  /** Network activity is separate from a retained idempotency snapshot. */
  submitting: Record<string, boolean>;
  /**
   * 文稿侧的就近动作只**预填**一句话（B13）：写进这条请求，Composer 落到当前草稿槽
   * （有会话落会话草稿、没会话落未绑定草稿）。token 递增，所以同一句话可重复预填。
   * 这里**不是**发送通道：预填之后要不要发，由作者按发送键决定。
   */
  composerRequest: ({ text: string; token: number } & ComposerPrefillOptions) | null;
  prefillComposer: (text: string, options?: boolean | ComposerPrefillOptions) => void;
  clearComposerRequest: () => void;
  setAuthorWorkflowSource: (source: Record<string, unknown> | null, projectId?: string, sessionId?: string | null) => void;

  reset: () => void;
  forgetProject: (projectId: string) => void;

  loadSessions: (projectId: string, options?: { archive?: ArchiveFilter }) => Promise<void>;
  refreshBackgroundAttention: (projectId: string, signal: AbortSignal) => Promise<void>;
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
  beginOptimisticMessage: (
    sessionId: string,
    prompt: string,
    submittedAt?: number,
    quotedPassages?: readonly QuotedPassage[],
  ) => string;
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

function projectedAttention(projection: StreamProjection): SessionAttention | null | undefined {
  if (projection.missingFrom !== null) return undefined;
  const last = projection.order.at(-1);
  const turn = last ? projection.turns[last] : undefined;
  if (!turn || turn.outcome === 'none') return undefined;
  if (turn.outcome === 'running') return turn.queued ? 'queued' : 'running';
  if (turn.outcome === 'waiting' || turn.outcome === 'unknown' || turn.outcome === 'failed') return turn.outcome;
  return null;
}

export function isBackgroundRun(row: AgentSessionRow, activeSessionId: string | null) {
  return row.id !== activeSessionId && (row.attention === 'running' || row.attention === 'queued');
}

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
    const attention = patch.projection && projectedAttention(patch.projection);
    let sessions = get().sessions;
    if (attention !== undefined && attention !== projectedAttention(existing.projection)) {
      sessions = sessions.map(row => row.id === sessionId && row.project_id === get().projectId
        ? { ...row, attention } : row);
    }
    set({ streams: { ...streams, [sessionId]: { ...existing, ...patch } }, sessions });
  }

  function upsertSession(row: AgentSessionRow) {
    const sessions = get().sessions;
    const index = sessions.findIndex((item) => item.id === row.id);
    if (index === -1) {
      set({ sessions: [row, ...sessions] });
      return;
    }
    const next = [...sessions];
    // Title and settings responses can omit the list-only attention field.
    next[index] = row.attention === undefined && sessions[index].attention !== undefined
      ? { ...row, attention: sessions[index].attention } : row;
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
    // A durable request can be accepted by the polling path, without returning
    // to the send handler. Consume only the exact one-turn selection it carried.
    const plot = usePlotNavigation.getState();
    const consumed = request.plotAttachment && request.plotAttachment === plot.attachment;
    if (consumed) plot.attach(null);
    const currentDraft = get().drafts[sessionId] ?? '';
    const nextDraft = request.draftSnapshot === undefined || currentDraft === request.draftSnapshot
      ? ''
      : currentDraft;
    set(state => ({
      drafts: { ...state.drafts, [sessionId]: nextDraft },
      ...(isActiveSession(projectId, sessionId) && request.workflow && state.workflow === request.workflow
        && (!request.plotAttachment || consumed) && !nextDraft && !workflowSourceFor(state, projectId, sessionId)
        ? { workflow: '' as const } : {}),
      ...(request.context.author_workflow_source &&
        request.context.author_workflow_source === workflowSourceFor(state, projectId, sessionId)
        ? selectWorkflowSource(state, null, projectId, sessionId) : {}),
    }));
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
    const request = get().pending[sessionId];
    const ref = request?.context.plot_ref;
    if (ref && request.requestId === submission.request_id && submission.session_id === sessionId
        && submission.status === 'failed' && submission.error_code === 'plot_draft_ready' && !submission.turn && !submission.turn_id) {
      // The server resolved this request to an existing draft. No turn or retry is owed.
      removePendingSubmission(sessionId);
      get().clearOptimisticMessage(sessionId);
      if (get().drafts[sessionId] === request.draftSnapshot) get().setDraft(sessionId, '');
      if (isActiveSession(request.projectId, sessionId)) set({ detail: '' });
      return 'plot-draft-ready';
    }
    storeSubmission(sessionId, submission, submission.turn);
    if (ACTIVE_SUBMISSION_STATUSES.has(submission.status)) {
      set({ detail: '' });
      return 'preparing';
    }
    if (submission.status === 'queued') {
      const session = get().sessions.find((row) => row.id === sessionId);
      if (request && session && submission.turn) {
        return acceptPendingSubmission(session.project_id, sessionId, request, session, submission.turn);
      }
      set({ detail: '消息已排队，正在核对对话进度。' });
      return 'outcome-unknown';
    }
    const optimisticMessage = get().optimisticMessages[sessionId];
    if (submission.status === 'outcome_unknown') {
      if (optimisticMessage) get().setOptimisticMessageStatus(sessionId, optimisticMessage.id, 'checking');
    } else {
      const currentDraft = get().drafts[sessionId] ?? '';
      if (request?.originalDraft && currentDraft === '') {
        set({ drafts: { ...get().drafts, [sessionId]: request.originalDraft } });
      }
      get().clearOptimisticMessage(sessionId);
    }
    const message = submission.error_message || '所需资料尚未准备好，请核对后重试。';
    set({ detail: message });
    return 'submission-terminal';
  }

  const isActiveSession = (projectId: string, sessionId: string) =>
    current(projectId) && get().activeSessionId === sessionId;

  async function performTurnAction(
    projectId: string,
    sessionId: string,
    action: () => Promise<TurnResult>,
    refreshAfterSuccess = false,
  ): Promise<ActionOutcome> {
    const generation = get().generation;
    const result = await action();
    if (get().generation !== generation) return 'failed';
    // A late result belongs to its caller. Only the visible session owns the
    // composer notice and can request a fresh snapshot.
    if (isActiveSession(projectId, sessionId)) {
      set({ detail: result.kind === 'ok' ? '' : result.kind === 'failed' ? result.detail : result.kind });
      if (refreshAfterSuccess && result.kind === 'ok') await get().refreshSession(projectId, sessionId);
    }
    return result.kind;
  }

  let listGeneration = 0;
  const sessionOpen = createSessionOpenCoordinator({
    getGeneration: () => get().generation,
    getActiveSessionId: () => get().activeSessionId,
    getStreamProjection: (sessionId) => get().streams[sessionId]?.projection,
    getStreamKeys: () => Object.keys(get().streams),
    getSessions: () => get().sessions,
    setActiveSession: (projectId, sessionId) => set(state => ({
      activeSessionId: sessionId, projectId, authorWorkflowSource: workflowSourceFor(state, projectId, sessionId),
    })),
    closeStream: (sessionId) => get().closeStream(sessionId),
    patchStream,
    requestAutoTitle,
  });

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
    composerTargets: {},
    homeDrafts: {},
    optimisticMessages: {},
    submittedAtByTurn: {},
    submissions: {},
    pending: {},
    submitting: {},
    authorWorkflowSource: null,
    authorWorkflowSources: {},
    composerRequest: null,
    workflow: '' as AgentWorkflow,

    reset: () => {
      listGeneration += 1;
      sessionOpen.abortAll();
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
        composerTargets: {},
        homeDrafts: {},
        optimisticMessages: {},
        submittedAtByTurn: {},
        submissions: {},
        pending: {},
        submitting: {},
        authorWorkflowSource: null,
        authorWorkflowSources: {},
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
        authorWorkflowSource: workflowSourceFor(state, projectId, state.activeSessionId),
        generation: state.generation,
        archive,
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

    // The active conversation owns the only event stream. Check the list for
    // outstanding background turns without changing selection, cursors or filters.
    refreshBackgroundAttention: async (projectId, signal) => {
      const { sessions, activeSessionId, generation, archive, search } = get();
      const watched = sessions.filter(row => row.project_id === projectId && isBackgroundRun(row, activeSessionId));
      if (!watched.length || !current(projectId)) return;
      const pending = new Set(watched.map(row => row.id));
      const updates = new Map<string, SessionAttention | null>();
      let cursor: string | null = null;
      const limit = Math.min(200, Math.max(PAGE_SIZE, sessions.length));
      for (let offset = 0; offset < sessions.length && pending.size; offset += limit) {
        const result = await fetchSessionPage(projectId, { limit, cursor, archive, search }, signal);
        if (signal.aborted || !current(projectId) || get().generation !== generation ||
            get().archive !== archive || get().search !== search || result.kind !== 'ok') return;
        for (const row of result.sessions) {
          if (row.project_id === projectId && pending.delete(row.id) && row.attention !== undefined) {
            updates.set(row.id, row.attention);
          }
        }
        if (!result.hasMore || !result.nextCursor) break;
        cursor = result.nextCursor;
      }
      const latest = get();
      let changed = false;
      const rows = latest.sessions.map(row => {
        const attention = updates.get(row.id);
        if (attention === undefined || attention === row.attention || !watched.includes(row) ||
            row.id === latest.activeSessionId) return row;
        changed = true;
        return { ...row, attention };
      });
      if (changed) set({ sessions: rows });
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
      await sessionOpen.open(projectId, sessionId);
    },

    closeStream: (sessionId) => {
      sessionOpen.abort(sessionId);
      patchStream(sessionId, { status: 'closed' });
      if (get().activeSessionId === sessionId) set({ activeSessionId: null, authorWorkflowSource: null });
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
      // A regeneration or child-run action can finish after navigation. Only
      // openSession may select a conversation and close the previous stream.
      if (!isActiveSession(projectId, sessionId)) return;
      await sessionOpen.open(projectId, sessionId, { force: true });
    },

    setDraft: (sessionId, text) => set({ drafts: { ...get().drafts, [sessionId]: text } }),
    beginOptimisticMessage: (sessionId, prompt, submittedAt = Date.now(), quotedPassages) => {
      const id = newRequestId();
      set({
        optimisticMessages: {
          ...get().optimisticMessages,
          [sessionId]: {
            id,
            prompt,
            submittedAt,
            status: 'running',
            ...(quotedPassages?.length ? { quotedPassages: quotedPassages.map((item) => ({ ...item })) } : {}),
          },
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
      const settings = typeof options === 'boolean' ? { preserveDraft: options } : options;
      set({ composerRequest: { text, token: (get().composerRequest?.token ?? 0) + 1, ...settings } });
    },
    clearComposerRequest: () => set({ composerRequest: null }),

    setAuthorWorkflowSource: (source, projectId, sessionId) =>
      set(state => selectWorkflowSource(state, source, projectId, sessionId)),

    setWorkflow: (workflow) => set({ workflow }),

    submit: async (projectId, sessionId, selection = null, contextSelection, skillArchives, options) => {
      const generation = get().generation;
      const draftSnapshot = get().drafts[sessionId] ?? '';
      const draftContent = (options?.submittedContent ?? draftSnapshot).trim();
      const shouldGenerateTitle = !String(
        get().sessions.find((row) => row.id === sessionId)?.title ?? '',
      ).trim();
      const existing = get().pending[sessionId];
      if (existing && existing.projectId !== projectId) return 'context-stale';
      const attachedArchives = existing?.skillArchives ?? skillArchives?.map((archive) => ({ ...archive })) ?? [];
      const archiveFilename = attachedArchives[0]?.filename;
      const content = draftContent || (archiveFilename ? `请安装附件中的 Skill 压缩包：${archiveFilename}` : '');
      const requestContent = draftContent && archiveFilename
        ? `${draftContent}\n\n附件：${archiveFilename}`
        : content;
      if (!content && !existing) return 'no-draft';
      const flight = `${projectId} ${sessionId}`;
      if (submitsInFlight.has(flight)) return 'in-flight';
      const source = workflowSourceFor(get(), projectId, sessionId);
      if (!existing && contextSelection?.authorWorkflowSource !== undefined &&
          contextSelection.authorWorkflowSource !== source) return 'context-stale';
      const workflow = sourceWorkflow(source, get().workflow);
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
        ...(contextSelection?.creativeTeam && !workflow && knowledgeMode === 'author' && !source && !contextSelection.plotRef
          ? { creative_team: contextSelection.creativeTeam } : {}),
        ...(contextSelection?.writePolicy ? { write_policy: contextSelection.writePolicy } : {}),
        work_scope: workScope,
        knowledge_mode: knowledgeMode,
        ...(contextSelection?.chapterId ? { chapter_id: contextSelection.chapterId } : {}),
        scene,
        query: requestContent,
        ...(contextSelection?.plotRef ? { plot_ref: contextSelection.plotRef } : {}),
        ...(source ? { author_workflow_source: source } : {}),
        source_ids: contextSelection?.sourceIds ?? [],
        excluded_source_ids: contextSelection?.excludedSourceIds ?? [],
        ...(contextSelection?.mentionedReferences?.length
          ? {
              mentioned_references: contextSelection.mentionedReferences.map((item) => ({
                source_id: item.sourceId,
                kind: item.kind,
                label: item.label,
                ...(item.detail ? { detail: item.detail } : {}),
              })),
            }
          : {}),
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
        ...passageContext(selection, contextSelection?.quotedPassages),
      };
      const plot = usePlotNavigation.getState().attachment;
      const linkedPlot = plot?.projectId === projectId && plot.sessionId === sessionId &&
        plot.chapterId === contextSelection?.chapterId && !source &&
        (plot.ref ? plot.ref.graph_id === contextSelection.plotRef?.graph_id : workflow === 'continue_chapter');
      const request: PendingSubmission = existing ?? {
        ...(linkedPlot ? { plotAttachment: plot } : {}),
        projectId,
        requestId: newRequestId(),
        content: requestContent,
        submittedAt: options?.submittedAt ?? get().optimisticMessages[sessionId]?.submittedAt ?? Date.now(),
        originalDraft: options?.submittedContent ?? draftSnapshot,
        draftSnapshot: options?.draftSnapshot ?? draftSnapshot,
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
          if (get().generation !== generation) return 'failed';
          if (reconciled.kind === 'ok') {
            const outcome = submissionOutcome(sessionId, reconciled.submission);
            if (outcome !== 'submission-terminal') return outcome;
            result = await retryMessageSubmission(projectId, sessionId, request.requestId);
          } else if (reconciled.kind === 'not-found') {
            // No durable record exists. Reposting the immutable ID is safe and lets
            // the server create it if the original request never arrived.
            result = await sendSavedRequest();
          } else if (reconciled.kind === 'unknown' || (reconciled.kind === 'failed' && reconciled.detail === 'network')) {
            if (get().generation !== generation) return 'outcome-unknown';
            set({ detail: '暂时无法核对请求状态。原始输入与请求编号已保留，请稍后重试。' });
            return 'outcome-unknown';
          } else if (reconciled.kind === 'unauthorized') {
            if (get().generation !== generation) return 'unauthorized';
            set({ detail: '需要登录后才能核对这条请求。' });
            return 'unauthorized';
          } else if (reconciled.kind === 'conflict') {
            if (get().generation !== generation) return 'request-conflict';
            set({ detail: reconciled.message });
            return 'request-conflict';
          } else {
            if (get().generation !== generation) return 'failed';
            set({ detail: '无法核对这条请求的当前状态。' });
            return 'failed';
          }
        }
      } finally {
        // 抛出时也要放行：否则一次网络意外就把这个会话永久锁死。
        // 注意这里**不清** `pending` —— 丢了响应的那一笔正是要留着幂等键的那一格。
        submitsInFlight.delete(flight);
        if (get().generation === generation && get().pending[sessionId]?.requestId === request.requestId) {
          set({ submitting: { ...get().submitting, [sessionId]: false } });
        }
      }
      if (get().generation !== generation) return 'failed';
      if (result.kind === 'unknown' || (result.kind === 'failed' && result.detail === 'network')) {
        set({ detail: '发送结果待核对，已保留你的输入。点击「核对后重试」可检查发送结果，避免重复发送。' });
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
        return submissionOutcome(sessionId, { ...result.submission, turn: null });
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
      if (request?.projectId !== projectId) return 'no-draft';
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
          set({ detail: '暂时查不到发送记录。重试时会先核对，避免重复发送。' });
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
      if (request?.projectId !== projectId) return 'not-found';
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

    requestCancel: (projectId, sessionId, turnId) =>
      performTurnAction(projectId, sessionId, () => cancelTurn(projectId, sessionId, turnId)),

    requestInteraction: (projectId, sessionId, turnId, interaction) =>
      performTurnAction(projectId, sessionId, () => resolveInteraction(projectId, { sessionId, turnId, ...interaction })),

    requestRetry: (projectId, sessionId, turnId) =>
      performTurnAction(projectId, sessionId, () => retryTurn(projectId, sessionId, turnId)),

    requestRegenerate: (projectId, sessionId, turnId) =>
      performTurnAction(projectId, sessionId, () => regenerateTurn(projectId, sessionId, turnId), true),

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
        composerTargets: omitSession(get().composerTargets),
        submissions: omitSession(get().submissions),
        pending: omitSession(get().pending),
        submitting: omitSession(get().submitting),
        activeSessionId: get().activeSessionId === sessionId ? null : get().activeSessionId,
        ...selectWorkflowSource(get(), null, projectId, sessionId),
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
