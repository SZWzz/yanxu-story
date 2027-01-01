import type {
  ActionOutcome, AgentContextSelection, ComposerPrefillOptions, OptimisticAgentMessage, PendingSubmission, SubmitOutcome,
} from './agentSubmission';
import type { AgentEventPayload, StreamProjection } from '../domain/agentStream';
import type { DraftTarget } from '../features/agent/chapterTask';
import type {
  AgentMessageSubmissionSnapshot, AgentSessionRow, AgentSkillArchiveAttachment, AgentWorkflow,
  ArchiveFilter, AuthorizationMode,
} from '../services/agent';
import type { SourceSelection } from './authorWorkflowSources';
import type { SelectionContext } from './documents';
import type { QuotedPassage } from './quotedPassages';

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

export interface AgentState extends SourceSelection {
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
