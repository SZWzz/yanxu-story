import type { AppLinkTarget } from '../../domain/appLinks';
import { fetchPendingProposals } from '../../services/version';
import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useMemo, useRef, useState } from 'react';
import { EditPencil, WarningTriangle } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { PromptBar, type ComposerContext } from '../../components/ui/PromptBar';
import type { ComposerAutocompleteItem } from '../../components/ui/ComposerAutocomplete';
import { GroupAvatar, GroupChatSettingsDialog, GROUP_CHAT_ROLE_LABELS } from './GroupChatDialogs';
import {
  sendGroupChatMessage,
  stopGroupChat,
  retryGroupChatMessage,
  type SimulationStageEvent,
  notifySimulationsChanged,
} from '../../services/simulations';
import type { SimulationRoom } from '../../services/simulations';
import { useSettingsStore } from '../../state/settings';
import { modelSummaryOf } from '../agent/modelSummary';
import { AnswerBody } from '../agent/timeline/AnswerCard';
import { actorMentionIds, agentSpecialtySummary, formatAgentProposalScopes, formatAgentReadScopes, visibleGroupMessages } from '../../domain/groupChat';

const NO_CONTEXTS: ComposerContext[] = [];
const NO_DROP = () => undefined;

function extractPartialPublicText(raw: string): string {
  const trimmed = raw.trimStart();
  if (!trimmed) return '';
  if (!trimmed.startsWith('{') && !trimmed.startsWith('```')) return raw;
  const match = /"public_text"\s*:\s*"((?:\\.|[^"\\])*)/.exec(trimmed);
  if (!match) return '';
  try {
    return JSON.parse(`"${match[1]}"`) as string;
  } catch {
    return match[1].replace(/\\n/g, '\n').replace(/\\"/g, '"').replace(/\\\\/g, '\\');
  }
}

function newClientMessageId(): string {
  try {
    if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  } catch {
    // fall through for restricted contexts
  }
  return `ui_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * The body of an author group chat, rendered in the SAME reading column as
 * ordinary Agent sessions. Header and tab strip belong to AgentWorkspace, and
 * only this transcript/composer body changes for a room.
 */
export function GroupChatView({
  projectId,
  room,
  events,
  readState = 'ready',
  loadError = null,
  onRoomChange,
  onRefresh,
  onDeleted,
  onOpenVersion,
  onOpenAppLink,
  onOpenDocument,
}: {
  projectId: string;
  room: SimulationRoom | null;
  events: SimulationStageEvent[];
  readState?: 'loading' | 'ready' | 'failed';
  loadError?: string | null;
  onRoomChange?: (room: SimulationRoom) => void;
  onRefresh?: () => void;
  onDeleted?: (roomId: string) => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
  onOpenVersion?: (tab?: 'proposals' | 'canon' | 'prose' | 'blueprint') => void;
  onOpenDocument?: (path: string) => void;
}) {
  const [draft, setDraft] = useState('');
  const [future, setFuture] = useState<SimulationStageEvent[]>([]);
  const [sending, setSending] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [nowSec, setNowSec] = useState(() => Date.now() / 1000);
  const [sendStartedAt, setSendStartedAt] = useState<number | null>(null);
  const roomId = room?.group_id ?? null;
  const liveProgress = room?.live_progress ?? null;
  const alive = useRef(true);
  const submittingRef = useRef(false);
  const pendingClientMessageId = useRef<string | null>(null);
  const pendingOriginalText = useRef<string | null>(null);
  const pollTimerRef = useRef<number | null>(null);
  const stickToBottomRef = useRef(true);
  const roomGeneration = useRef(0);
  const suggestionLookup = useRef(0);
  const draftRef = useRef('');
  draftRef.current = draft;
  const timelineRef = useRef<HTMLDivElement>(null);
  const settings = useSettingsStore((state) => state.settings);
  const settingsStatus = useSettingsStore((state) => state.status);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (pollTimerRef.current !== null) {
        window.clearTimeout(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, []);
  useEffect(() => {
    roomGeneration.current += 1;
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    stickToBottomRef.current = true;
    draftRef.current = '';
    setDraft('');
    setFuture([]);
    setNotice(null);
    setSending(false);
    setStopping(false);
    setRetrying(false);
    setSettingsOpen(false);
    setSendStartedAt(null);
    submittingRef.current = false;
    pendingClientMessageId.current = null;
    pendingOriginalText.current = null;
  }, [roomId, projectId]);

  const openSuggestion = async (id: string | undefined, blueprint: boolean) => {
    if (!room || room.project_id !== projectId) return;
    const token = ++suggestionLookup.current;
    const generation = roomGeneration.current;
    if (!onOpenAppLink) {
      onOpenVersion?.('proposals');
      return;
    }
    if (!blueprint || !id) {
      onOpenAppLink({kind:'version-proposals', proposalId:id});
      return;
    }
    // Legacy group receipts carry only a label and an id. Labels can be
    // translated or stale, so resolve the scope in this project's inbox.
    setNotice(null);
    const result = await fetchPendingProposals(projectId, {draftId:id}).catch(() => null);
    if (!alive.current || generation !== roomGeneration.current || token !== suggestionLookup.current) return;
    if (result?.kind !== 'ok') {
      setNotice('暂时无法核对这条建议，请稍后再试。');
      return;
    }
    const proposal = result.proposals.find(item => item.id === id && item.status === 'proposed');
    if (proposal?.scope_key === 'book' && proposal.scope_kind === 'book') {
      onOpenAppLink({kind:'blueprint-book', reviewId:id});
    } else if (proposal?.scope_kind === 'chapter' && proposal.chapter_id && proposal.scope_key === 'chapter:' + proposal.chapter_id) {
      onOpenAppLink({kind:'blueprint-chapter',chapterId:proposal.chapter_id,tab:'plan',reviewId:id});
    } else {
      setNotice('这条建议已处理或不属于当前作品。');
    }
  };

  const updateDraft = (value: string) => {
    draftRef.current = value;
    setDraft(value);
  };
  useEffect(() => {
    if (!liveProgress && !sending && !retrying) return;
    setNowSec(Date.now() / 1000);
    const timer = window.setInterval(() => setNowSec(Date.now() / 1000), 1000);
    return () => window.clearInterval(timer);
  }, [liveProgress, retrying, sending]);
  useEffect(() => {
    if (timelineRef.current && stickToBottomRef.current) {
      timelineRef.current.scrollTop = timelineRef.current.scrollHeight;
    }
  }, [events.length, future.length, liveProgress?.partial_text, roomId]);

  const messages = useMemo(() => {
    const seenKeys = new Set(events.map(event => `${event.key}:${event.revision}`));
    const seenClientIds = new Set(
      events
        .map(event => event.value.client_message_id)
        .filter((id): id is string => Boolean(id)),
    );
    return [
      ...visibleGroupMessages(events),
      ...visibleGroupMessages(future).filter(event => {
        if (seenKeys.has(`${event.key}:${event.revision}`)) return false;
        const clientId = event.value.client_message_id;
        if (clientId && seenClientIds.has(clientId)) return false;
        return true;
      }),
    ];
  }, [events, future]);
  const busy = sending || stopping || retrying;
  const failed = room?.status === 'failed';
  const members = useMemo(() => room?.cast ?? [], [room?.cast]);
  const rosterCount = members.length;
  const failedActors = useMemo(() => {
    const failures = events.filter(event => event.value.event_type === 'run_failed');
    const latest = failures[failures.length - 1];
    if (latest?.value.pending_actor_ids?.length) {
      return Array.from(new Set(
        latest.value.pending_actor_ids
          .map(id => members.find(member => member.actor_id === id)?.name || id)
          .filter(Boolean),
      ));
    }
    return Array.from(new Set(
      failures
        .map(event => event.value.name || event.value.actor_id)
        .filter((value): value is string => Boolean(value)),
    ));
  }, [events, members]);
  const displayMessages = useMemo(() => {
    const collapsed: Array<{ event: SimulationStageEvent; repeatCount: number }> = [];
    for (const event of messages) {
      const prev = collapsed[collapsed.length - 1];
      if (
        prev
        && event.value.event_type === 'run_failed'
        && prev.event.value.event_type === 'run_failed'
        && prev.event.value.run_id === event.value.run_id
        && prev.event.value.actor_id === event.value.actor_id
        && prev.event.value.error === event.value.error
      ) {
        prev.repeatCount += 1;
      } else {
        collapsed.push({ event, repeatCount: 1 });
      }
    }
    return collapsed;
  }, [messages]);

  const mentionItems = useMemo<ComposerAutocompleteItem[]>(() => (
    members.map(member => {
      const role = GROUP_CHAT_ROLE_LABELS[member.role_kind] ?? member.role_kind;
      const specialty = agentSpecialtySummary(member);
      const scopes = formatAgentReadScopes(member);
      const propScopes = formatAgentProposalScopes(member);
      return {
        id: `room-member:${member.actor_id}`,
        label: member.name,
        displayToken: `@${member.name}`,
        description: [role, scopes, propScopes, specialty].filter(Boolean).join(' · '),
        group: '群聊成员',
      };
    })
  ), [members]);
  const slashItems = useMemo<ComposerAutocompleteItem[]>(() => [], []);
  const submitMessage = async (submitted?: string) => {
    const text = (submitted ?? draft).trim();
    if (!room || busy || submittingRef.current || !text) return;
    const generation = roomGeneration.current;
    const roomIdAtSubmit = room.group_id;
    submittingRef.current = true;
    stickToBottomRef.current = true;
    setSending(true);
    setSendStartedAt(Date.now() / 1000);
    setNotice(null);
    if (pollTimerRef.current !== null) window.clearTimeout(pollTimerRef.current);
    const pollTimer = window.setTimeout(() => {
      pollTimerRef.current = null;
      if (alive.current && generation === roomGeneration.current) onRefresh?.();
    }, 400);
    pollTimerRef.current = pollTimer;
    const pendingRun = `ui-pending-${newClientMessageId()}`;
    // Retry identity belongs to the exact trimmed body that is sent and restored on failure.
    // Changed text gets a fresh request identity; an explicit retry of the original text reuses it.
    const clientMessageId = (
      pendingClientMessageId.current && pendingOriginalText.current === text
    ) ? pendingClientMessageId.current : newClientMessageId();
    pendingClientMessageId.current = clientMessageId;
    pendingOriginalText.current = text;
    const pendingAuthor: SimulationStageEvent = {
      key: `pending:${pendingRun}`,
      revision: 1,
      actor_id: 'author',
      visibility: 'public',
      created_at: Math.floor(Date.now() / 1000),
      value: {
        event_type: 'author_message',
        author_kind: 'author',
        run_id: pendingRun,
        client_message_id: clientMessageId,
        actor_id: 'author',
        name: '作者',
        public_text: text,
      },
    };
    setFuture(current => [...current, pendingAuthor]);
    draftRef.current = '';
    setDraft('');
    const res = await sendGroupChatMessage(projectId, room.group_id, {
      text,
      mention_actor_ids: actorMentionIds(text, members),
      client_message_id: clientMessageId,
    });
    window.clearTimeout(pollTimer);
    if (pollTimerRef.current === pollTimer) pollTimerRef.current = null;
    if (!alive.current || generation !== roomGeneration.current || room.group_id !== roomIdAtSubmit) return;
    submittingRef.current = false;
    setSending(false);
    setSendStartedAt(null);
    setStopping(false);
    setFuture(current => current.filter(event => event.value.run_id !== pendingRun));
    if (res.kind !== 'ok') {
      // Never clobber newer typing: only restore the sent text if the author
      // has not changed the draft after submit. The client id remains bound
      // to this exact original body for an explicit retry of the same text.
      if (!draftRef.current.trim()) updateDraft(text);
      setFuture(current => current.filter(event => event.key !== pendingAuthor.key));
      setNotice(`发送失败：${authorErrorDetail(res.detail)}。${draftRef.current === text ? '草稿已保留，可以重试。' : '原消息失败，已保留当前草稿。'}`);
      return;
    }
    pendingClientMessageId.current = null;
    pendingOriginalText.current = null;
    // The real server has persisted the author row (and replies); don't leave
    // the local pending bubble in place after the POST itself resolves. The
    // room reader will refresh from the authoritative transcript next.
    setFuture(current => current.filter(event => event.value.run_id !== pendingRun));
    if (res.value.status === 'failed') {
      setNotice(`发言中断：${res.value.error || '未知错误'}。可重试未完成成员，不会重做已完成发言。`);
    } else if (res.value.status === 'cancelled') {
      setNotice('本轮已停止，已完成的发言仍保留在记录中。');
    } else if (res.value.quiet) {
      setNotice('本轮全员没有新的补充，讨论已安静下来。');
    }
    notifySimulationsChanged();
    onRefresh?.();
  };
  const stop = async () => {
    if (!room || stopping) return;
    const generation = roomGeneration.current;
    const roomIdAtSubmit = room.group_id;
    setStopping(true);
    const res = await stopGroupChat(projectId, room.group_id);
    if (!alive.current || generation !== roomGeneration.current || room.group_id !== roomIdAtSubmit) return;
    if (res.kind !== 'ok') {
      setStopping(false);
      setNotice(`停止失败：${authorErrorDetail(res.detail)}。请确认当前回复是否仍在继续。`);
      return;
    }
    // Show the immediate acknowledgement while the in-flight send resolves.
    // Do not clear sending here: the send request remains authoritative about
    // its own final status (completed/cancelled/failed).
    setNotice(res.value.cancelled > 0 ? '已请求停止，等待当前成员结束。' : null);
    if (res.value.cancelled === 0) {
      setStopping(false);
      setNotice('当前没有进行中的回复。');
    }
  };
  const retry = async () => {
    if (!room || retrying) return;
    const generation = roomGeneration.current;
    const roomIdAtSubmit = room.group_id;
    setRetrying(true);
    setNotice(null);
    const res = await retryGroupChatMessage(projectId, room.group_id);
    if (!alive.current || generation !== roomGeneration.current || room.group_id !== roomIdAtSubmit) return;
    setRetrying(false);
    if (res.kind !== 'ok') setNotice(`重试失败：${authorErrorDetail(res.detail)}`);
    else if (res.value.status === 'failed') setNotice(`仍未完成：${res.value.error || '未知错误'}`);
    else if (res.value.status === 'cancelled') setNotice('重试已停止，已完成的发言仍保留。');
    onRefresh?.();
  };

  if (!room) {
    return (
      <div data-testid="group-chat-body" className="flex min-h-0 min-w-0 flex-1 flex-col items-center justify-center gap-2 px-4 text-center">
        {readState === 'failed' ? (
          <>
            <p role="status" className="text-ui text-ink-2">无法读取这个群聊。</p>
            {onRefresh ? <Button size="xs" variant="quiet" onClick={onRefresh}>重新读取</Button> : null}
          </>
        ) : <p role="status" className="text-ui text-ink-3">正在读取群聊记录…</p>}
      </div>
    );
  }

  const modelSummary = modelSummaryOf(settingsStatus, settings);
  const statusNotice = notice ?? (
    retrying ? '正在重试未完成的成员…' : stopping ? '已请求停止，等待当前成员结束。' : sending && events[events.length - 1]?.value.event_type === 'author_message'
      ? '成员正在思考…'
      : null
  );
  return (
    <div data-testid="group-chat-body" className="flex min-h-0 min-w-0 flex-1 flex-col">
      <header className="mx-auto flex w-full max-w-[var(--reading-max)] shrink-0 flex-wrap items-center gap-2 px-4 pb-2">
        <div className="flex min-w-0 items-center gap-2">
          {members.slice(0, 3).map((member, index) => <GroupAvatar key={member.actor_id} name={member.name} index={index} role={member.role_kind} />)}
          <h2 className="truncate text-body font-semibold text-ink">{room.title}</h2>
        </div>
        <span className="text-meta text-ink-3">{rosterCount} 个智能体</span>
        <Button
          size="xs"
          variant="quiet"
          className="ml-auto size-7 rounded-control p-0"
          aria-label="群聊设置" title="群聊设置"
          onClick={() => setSettingsOpen(true)}
        >
          <EditPencil className="size-3.5" aria-hidden />
        </Button>
        {room.scene_goal ? <p className="w-full truncate text-meta text-ink-3">{room.scene_goal}</p> : null}
      </header>
      {readState === 'failed' ? (
        <p role="status" className="mx-auto mt-1 w-full max-w-[var(--reading-max)] rounded-control bg-orange-tint px-3 py-2 text-meta text-orange">
          暂时无法刷新记录，当前显示上次已读取的内容。
          {onRefresh ? <Button size="xs" variant="quiet" onClick={onRefresh}>重新读取</Button> : null}
        </p>
      ) : null}
      {failed ? (
        <p className="mx-auto mt-1 flex w-full max-w-[var(--reading-max)] items-start gap-1 rounded-control bg-orange-tint px-3 py-2 text-meta text-orange">
          <WarningTriangle className="mt-1 size-3 shrink-0" aria-hidden />
          <span>{room.last_error || '未知错误'}{failedActors.length ? `：${failedActors.join('、')}` : ''}。已完成发言仍在，只重试未完成成员。</span>
        </p>
      ) : null}
      <div
        ref={timelineRef}
        onScroll={(event) => {
          const el = event.currentTarget;
          stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 120;
        }}
        className="mx-auto flex w-full max-w-[var(--reading-max)] min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 pb-2"
      >
        {messages.length === 0 && !liveProgress && !sending && !retrying ? (
          <div className="my-auto grid place-content-center gap-1 py-8 text-center">
            <p className="text-ui text-ink-2">这间群聊还没有消息。</p>
            <p className="text-meta text-ink-3">在下面发消息，@成员定向发言；无 @ 时由全体成员回应。最多 3 轮 / 10 次。</p>
          </div>
        ) : (
          <ol aria-label="群聊消息记录" className="flex flex-col gap-3">
            {displayMessages.map(({ event, repeatCount }) => {
              const value = event.value;
              const type = String(value.event_type ?? 'simulation_event');
              const author = value.author_kind === 'author' || type === 'author_message';
              if (type === 'run_failed') {
                return (
                  <li key={`${event.key}:${event.revision}`} role="status" className="max-w-[var(--answer-max)] rounded-control border border-orange/40 bg-orange-tint px-3 py-2 text-meta text-orange">
                    成员 {value.name || value.actor_id} 的发言失败：{value.error || '未知错误'}
                    {repeatCount > 1 ? `（已失败 ${repeatCount} 次）` : ''}
                  </li>
                );
              }
              if (type === 'run_cancelled') {
                return (
                  <li key={`${event.key}:${event.revision}`} role="status" className="max-w-[var(--answer-max)] rounded-control border border-line bg-inset px-3 py-2 text-meta text-ink-3">
                    {value.name || '作者'} 停止了本轮回复。
                  </li>
                );
              }
              if (author) {
                return (
                  <li key={`${event.key}:${event.revision}`} data-group-message="author" className="flex flex-col items-end gap-1">
                    <p className="max-w-[var(--answer-max)] self-end whitespace-pre-wrap break-words rounded-card bg-accent-tint px-4 py-3 text-body text-ink">{value.public_text}</p>
                  </li>
                );
              }
              const member = members.find(item => item.actor_id === value.actor_id);
              const roleLabel = GROUP_CHAT_ROLE_LABELS[member?.role_kind ?? ''] ?? member?.role_kind;
              const handoffNames = (value.handoff_to ?? [])
                .map(id => members.find(item => item.actor_id === id)?.name || id)
                .filter(Boolean);
              return (
                <li key={`${event.key}:${event.revision}`} data-group-message="member" className="flex w-full min-w-0 gap-2">
                  <GroupAvatar name={value.name || value.actor_id || '成员'} index={Math.max(0, members.findIndex(member => member.actor_id === value.actor_id))} role={value.role_kind} />
                  <div className="min-w-0 flex-1">
                    <div className="mb-1 flex flex-wrap items-center gap-2 text-meta text-ink-3">
                      <span className="font-medium text-ink-2">{value.name || value.actor_id}</span>
                      {roleLabel ? <span>{roleLabel}</span> : null}
                      {typeof value.round_index === 'number' ? <span>第 {value.round_index + 1} 轮</span> : null}
                      {value.handoff_from ? <span>由 {value.handoff_from} 接力</span> : null}
                    </div>
                    <AnswerBody projectId={projectId} text={value.public_text ?? ''} onOpenDocument={onOpenDocument} />
                    {value.staged_proposals && value.staged_proposals.length > 0 ? (
                      <div className="mt-2 flex max-w-[var(--answer-max)] flex-col gap-2 rounded-control border border-line-soft bg-inset px-3 py-2 text-meta" data-testid="group-chat-proposals">
                        <ul className="space-y-1 text-ink-2">
                          {value.staged_proposals.map((prop, index) => (
                            <li key={`${prop.proposal_id || prop.label || index}`} className="flex flex-wrap items-center gap-2">
                              <span className={
                                prop.status === 'staged'
                                  ? 'font-medium text-green'
                                  : prop.status === 'denied'
                                    ? 'font-medium text-orange'
                                    : 'font-medium text-red'
                              }>
                                {prop.status === 'staged' ? '[已暂存]' : prop.status === 'denied' ? '[未授权]' : '[失败]'}
                              </span>
                              <span>{prop.label || prop.type}</span>
                              {prop.reason ? <span className="text-ink-3">（{prop.reason}）</span> : null}
                              {prop.status === 'staged' && (onOpenAppLink || onOpenVersion) && (
                                <button type="button" onClick={() => void openSuggestion(prop.proposal_id, prop.target === 'blueprint')}
                                  className="rounded-control border border-line bg-surface px-2 py-1 text-meta text-ink-2 hover:bg-hover hover:text-ink">
                                  {prop.target === 'blueprint' ? '查看蓝图提案' : '前往版本管理采用'}
                                </button>
                              )}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                    {handoffNames.length > 0 ? (
                      <p className="mt-1 max-w-[var(--answer-max)] text-meta text-ink-3">
                        → 接力给 {handoffNames.map(n => `@${n}`).join(' ')}
                        {value.handoff_task ? `：${value.handoff_task}` : ''}
                      </p>
                    ) : null}
                  </div>
                </li>
              );
            })}
            {liveProgress || sending || retrying ? (
              <li data-testid="group-chat-live-progress" role="status" className="flex w-full min-w-0 gap-2">
                <GroupAvatar
                  name={liveProgress?.name || '成员'}
                  index={Math.max(0, members.findIndex(member => member.actor_id === liveProgress?.actor_id))}
                  role={liveProgress?.role_kind}
                />
                <div className="min-w-0 flex-1">
                  {(() => {
                    const started = liveProgress?.started_at ?? sendStartedAt ?? nowSec;
                    const elapsed = Math.max(0, Math.round(nowSec - started));
                    const stageLabel = liveProgress
                      ? liveProgress.stage === 'writing'
                        ? `正在输出…（已用 ${elapsed}s）`
                        : `正在思考…（已用 ${elapsed}s）`
                      : `正在等待成员开始思考…（已用 ${elapsed}s）`;
                    const previewText = liveProgress?.partial_text
                      ? extractPartialPublicText(liveProgress.partial_text)
                      : '';
                    return (
                      <>
                        <div className="mb-1 flex flex-wrap items-center gap-2 text-meta text-ink-3">
                          <span className="font-medium text-ink-2">{liveProgress?.name || '群聊成员'}</span>
                          {liveProgress ? (
                            <span>{GROUP_CHAT_ROLE_LABELS[liveProgress.role_kind] ?? liveProgress.role_kind}</span>
                          ) : null}
                          {liveProgress && typeof liveProgress.round_index === 'number' ? (
                            <span>第 {liveProgress.round_index + 1} 轮</span>
                          ) : null}
                          <span>{stageLabel}</span>
                        </div>
                        {previewText ? (
                          <AnswerBody projectId={projectId} text={previewText} streaming onOpenDocument={onOpenDocument} />
                        ) : liveProgress?.stage === 'writing' ? (
                          <p className="text-meta text-ink-3">正在整理回复内容…</p>
                        ) : null}
                      </>
                    );
                  })()}
                </div>
              </li>
            ) : null}
          </ol>
        )}
      </div>
      {statusNotice ? <p role="status" className="mx-auto w-full max-w-[var(--reading-max)] px-4 pb-1 text-meta text-orange">{statusNotice}</p> : null}
      <div className="mx-auto w-full max-w-[var(--reading-max)] shrink-0 pb-3">
        <PromptBar
          value={draft}
          onChange={updateDraft}
          onSubmit={(value) => { void submitMessage(value); }}
          onStop={sending || stopping ? () => { void stop(); } : undefined}
          stopLabel="停止本轮回复"
          stopping={stopping}
          contexts={NO_CONTEXTS}
          onRemoveContext={() => undefined}
          autocompleteItems={mentionItems}
          mentionAutocompleteItems={mentionItems}
          slashAutocompleteItems={slashItems}
          onDropFiles={NO_DROP}
          attachDisabled
          modelSummary={modelSummary}
          onOpenSettings={() => setSettingsOpen(true)}
          disabled={retrying}
          disabledReason={retrying ? '正在重试未完成的成员…' : null}
          submitting={sending || stopping}
          placeholder="发消息给群组 — @提及以指派"
          controls={(
            <>
              {failed ? (
                <Button size="xs" variant="secondary" className="h-7 rounded-full px-2.5" disabled={busy} onClick={() => void retry()}>
                  {retrying ? '重试中…' : '重试未完成成员'}
                </Button>
              ) : null}
              <span className="whitespace-nowrap text-meta text-ink-3">仅你发消息后回复 · 最多 3 轮</span>
            </>
          )}
        />
      </div>
      {settingsOpen ? (
        <GroupChatSettingsDialog
          projectId={projectId}
          room={room}
          onClose={() => setSettingsOpen(false)}
          onSaved={(updated) => { onRoomChange?.(updated); setNotice(null); }}
          onDeleted={(id) => { onDeleted?.(id); }}
        />
      ) : null}
      {loadError ? <p role="alert" className="sr-only">{loadError}</p> : null}
      {busy ? <span className="sr-only" aria-live="polite">{stopping ? '正在停止本轮回复' : retrying ? '正在重试未完成成员' : '成员思考中'}</span> : null}
    </div>
  );
}
