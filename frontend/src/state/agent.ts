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
  cancelTurn,
  createSession,
  deleteSession as deleteAgentSession,
  generateAgentSessionTitle,
  resolveInteraction,
  fetchSessionPage,
  fetchTimeline,
  patchSession,
  retryTurn,
  sendMessage,
  setAuthorizationMode,
  type AgentSessionRow,
  type AgentSkillReference,
  type AgentTaskBinding,
  type AgentWorkflow,
  type ArchiveFilter,
  type AuthorizationMode,
} from '../services/agent';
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
}

export type SubmitOutcome =
  | 'accepted'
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
  taskBinding: AgentTaskBinding | null;
  workflow?: AgentWorkflow;
  targetSelection?: { kind: 'chapter' | 'document'; id: string };
  reasoningEffort?: string;
  skills?: AgentSkillReference[];
  context: Record<string, unknown>;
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
  composerRequest: { text: string; token: number } | null;
  prefillComposer: (text: string) => void;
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
  refreshSession: (projectId: string, sessionId: string) => Promise<void>;

  setDraft: (sessionId: string, text: string) => void;
  /**
   * Which of the three novel tasks the next message is. It is the author saying what the
   * text is for, and the server shapes the reviewable artifact from it, so the choice has
   * to be visible before sending rather than discovered afterwards.
   */
  workflow: AgentWorkflow;
  setWorkflow: (workflow: AgentWorkflow) => void;
  submit: (
    projectId: string,
    sessionId: string,
    selection?: SelectionContext | null,
    contextSelection?: AgentContextSelection,
  ) => Promise<SubmitOutcome>;

  setMode: (projectId: string, sessionId: string, mode: AuthorizationMode) => Promise<void>;
  /** The three turn actions are per row: a button acts on the turn it sits under. */
  requestCancel: (projectId: string, sessionId: string, turnId: string) => Promise<ActionOutcome>;
  requestRetry: (projectId: string, sessionId: string, turnId: string) => Promise<ActionOutcome>;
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

  createAndOpen: (projectId: string, title: string, chapterId?: string | null) => Promise<string | null>;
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
const autoTitlesInFlight = new Set<string>();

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
    };
    set({ streams: { ...streams, [sessionId]: { ...existing, ...patch } } });
  }

  function upsertSession(row: AgentSessionRow) {
    const sessions = get().sessions;
    const index = sessions.findIndex((item) => item.id === row.id);
    if (index === -1) {
      set({ sessions: [...sessions, row] });
      return;
    }
    const next = [...sessions];
    next[index] = row;
    set({ sessions: next });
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
    pending: {},
    submitting: {},
    taskBinding: null,
    authorWorkflowSource: null,
    composerRequest: null,
    workflow: '' as AgentWorkflow,

    reset: () =>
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
        pending: {},
        submitting: {},
        taskBinding: null,
        authorWorkflowSource: null,
        composerRequest: null,
        workflow: '' as AgentWorkflow,
      })),

    forgetProject: (projectId) => {
      if (get().projectId !== projectId) return;
      get().reset();
    },

    loadSessions: async (projectId, options = {}) => {
      const generation = get().generation;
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
      if (get().generation !== generation || !current(projectId)) return;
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
      set({ loadingMore: true });
      const result = await fetchSessionPage(projectId, { limit: PAGE_SIZE, archive, search, cursor: nextCursor });
      if (get().generation !== generation) {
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
      patchStream(sessionId, {
        projection: reduceTimeline(result.timeline, baseline),
      });
      const currentSession = get().sessions.find((row) => row.id === sessionId);
      if (currentSession?.title.trim() === '未命名任务') {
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

    refreshSession: async (projectId, sessionId) => {
      await get().openSession(projectId, sessionId);
    },

    setDraft: (sessionId, text) => set({ drafts: { ...get().drafts, [sessionId]: text } }),

    prefillComposer: (text) =>
      set({ composerRequest: { text, token: (get().composerRequest?.token ?? 0) + 1 } }),

    setTaskBinding: (taskBinding) => set({ taskBinding }),

    setAuthorWorkflowSource: (authorWorkflowSource) => set({ authorWorkflowSource }),

    setWorkflow: (workflow) => set({ workflow }),

    submit: async (projectId, sessionId, selection = null, contextSelection) => {
      const content = (get().drafts[sessionId] ?? '').trim();
      const shouldGenerateTitle = !String(
        get().sessions.find((row) => row.id === sessionId)?.title ?? '',
      ).trim();
      const existing = get().pending[sessionId];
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
        query: content,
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
        content,
        taskBinding: get().taskBinding,
        ...(workflow ? { workflow } : {}),
        ...(contextSelection?.targetSelection ? { targetSelection: { ...contextSelection.targetSelection } } : {}),
        ...(contextSelection?.reasoningEffort
          ? { reasoningEffort: contextSelection.reasoningEffort }
          : {}),
        ...(contextSelection?.skills?.length ? { skills: contextSelection.skills.map((item) => ({ ...item })) } : {}),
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

      let result;
      try {
        result = await sendMessage(projectId, {
          sessionId,
          requestId: request.requestId,
          content: request.content,
          taskBinding: request.taskBinding,
          // The task type and context are part of the immutable idempotency snapshot.
          ...(request.workflow ? { workflow: request.workflow } : {}),
          ...(request.targetSelection ? { targetSelection: request.targetSelection } : {}),
          ...(request.reasoningEffort ? { reasoningEffort: request.reasoningEffort } : {}),
          ...(request.skills?.length ? { skills: request.skills } : {}),
          context: request.context,
        });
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
        return 'outcome-unknown';
      }
      if (get().pending[sessionId]?.requestId === request.requestId) {
        const pending = { ...get().pending };
        delete pending[sessionId];
        set({ pending, submitting: { ...get().submitting, [sessionId]: false } });
      }
      if (result.kind === 'accepted') {
        if (result.session.project_id === projectId) upsertSession(result.session);
        set({ drafts: { ...get().drafts, [sessionId]: '' }, authorWorkflowSource: null });
        const selectedBinding = get().taskBinding;
        if (
          request.taskBinding && selectedBinding &&
          request.taskBinding.taskId === selectedBinding.taskId &&
          request.taskBinding.batchId === selectedBinding.batchId &&
          request.taskBinding.itemId === selectedBinding.itemId
        ) set({ taskBinding: null });
        const stream = get().streams[sessionId];
        if (stream) {
          patchStream(sessionId, {
            projection: noteAcceptedTurn(stream.projection, result.turn.id, content),
          });
        }
        if (shouldGenerateTitle) {
          requestAutoTitle(projectId, sessionId, result.session.title);
        }
        return 'accepted';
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

    setMode: async (projectId, sessionId, mode) => {
      const before = get().sessions.find((row) => row.id === sessionId)?.authorization_mode ?? 'ask';
      const optimistic = get().sessions.map((row) => (row.id === sessionId ? { ...row, authorization_mode: mode } : row));
      set({ sessions: optimistic });
      const result = await setAuthorizationMode(projectId, sessionId, mode);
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

    createAndOpen: async (projectId, title, chapterId) => {
      const result = await createSession(projectId, { title, ...(chapterId ? { chapterId } : {}) });
      if (result.kind !== 'ok') {
        set({ detail: result.kind === 'failed' ? result.detail : result.kind });
        return null;
      }
      upsertSession(result.session);
      await get().openSession(projectId, result.session.id);
      return result.session.id;
    },

    renameSession: async (projectId, sessionId, title) => {
      const row = get().sessions.find((item) => item.id === sessionId);
      if (!row) return 'failed';
      const result = await patchSession(projectId, sessionId, { title, expectedUpdatedAt: row.updated_at });
      if (result.kind === 'ok') {
        upsertSession(result.session);
        return 'ok';
      }
      if (result.kind === 'conflict') return 'conflict';
      return 'failed';
    },

    setArchived: async (projectId, sessionId, archived) => {
      const row = get().sessions.find((item) => item.id === sessionId);
      if (!row) return 'failed';
      const result = await patchSession(projectId, sessionId, { archived, expectedUpdatedAt: row.updated_at });
      if (result.kind === 'running') return 'running';
      if (result.kind === 'conflict') return 'conflict';
      if (result.kind !== 'ok') return 'failed';
      await get().loadSessions(projectId);
      return 'ok';
    },

    deleteSession: async (projectId, sessionId) => {
      const row = get().sessions.find((item) => item.id === sessionId);
      if (!row) return 'not-found';
      if (!row.archived) return 'not-archived';

      const result = await deleteAgentSession(projectId, sessionId, row.updated_at);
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
