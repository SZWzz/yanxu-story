import { useAgentStore } from '../../state/agent';
import { streamStatus } from '../../domain/agentStream';
import type { TurnView } from '../../domain/agentStream';
import { ArtifactList } from './Artifacts';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';

/**
 * The centre column's transcript (T14). One row per turn, in the order the author
 * sent them, and the *outcome* is whatever the durable events say — including the
 * ones that hurt: `provider_unavailable`, `canceled`, `unknown`. An empty answer is
 * never rendered as “the model said nothing”.
 */
export function Timeline({ projectId, sessionId }: { projectId: string; sessionId: string | null }) {
  const stream = useAgentStore((state) => (sessionId ? state.streams[sessionId] : undefined));
  const detail = useAgentStore((state) => state.detail);
  const sessions = useAgentStore((state) => state.sessions);
  const session = sessions.find((row) => row.id === sessionId) ?? null;

  if (!sessionId) {
    return (
      // flex-1 不是装饰：这一格不生长，输入区就会跟着浮上去（见 AgentWorkspace 的阅读列注释）。
      <p className="min-h-0 flex-1 text-[13px] text-ink-3">
        还没有打开任务。左侧选一个，或直接新建一个创作任务——正文、设定和回收区都不会被顺带改动。
      </p>
    );
  }
  if (!stream) {
    return <p className="min-h-0 flex-1 text-[13px] text-ink-3">读取任务记录…</p>;
  }

  const status = streamStatus(stream.projection);
  const turns = stream.projection.order.map((id) => stream.projection.turns[id]);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink-3">
        <span data-testid="stream-status" className={cn(statusTone(stream.status))}>
          {streamLabel(stream.status, status)}
        </span>
        <span>游标 #{stream.projection.lastSequence}</span>
        {stream.projection.missingFrom !== null && (
          <span role="status" className="text-orange">
            第 {stream.projection.missingFrom}–{stream.projection.missingTo} 条事件缺失，正在从持久记录补齐
          </span>
        )}
        {session?.chapter_id ? <span>章节 {session.chapter_id}</span> : null}
      </div>

      {detail ? (
        <p role="alert" className="rounded-control border border-red/40 bg-red-tint px-2 py-1 text-[12px] text-red">
          {detail}
        </p>
      ) : null}

      <ol className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto pr-1" aria-label="任务记录">
        {turns.length === 0 ? (
          <li className="text-[13px] text-ink-3">
            这个任务还没有回合。下面输入这一章想要什么；提交后所有状态都来自服务端事件。
          </li>
        ) : (
          turns.map((turn) => <TurnRow key={turn.turnId} projectId={projectId} sessionId={sessionId} turn={turn} />)
        )}
      </ol>
    </div>
  );
}

function TurnRow({ projectId, sessionId, turn }: { projectId: string; sessionId: string; turn: TurnView }) {
  const cancel = useAgentStore((state) => state.requestCancel);
  const retry = useAgentStore((state) => state.requestRetry);
  const resolve = useAgentStore((state) => state.requestInteraction);
  const inFlight = turn.outcome === 'running' || turn.outcome === 'waiting';
  const finished = !inFlight && turn.outcome !== 'none';

  return (
    <li className="flex flex-col gap-1" data-turn={turn.turnId} data-outcome={turn.outcome}>
      {turn.prompt ? (
        <p className="self-start rounded-control bg-inset px-3 py-2 text-[13px]">
          <span className="mr-2 text-[11px] uppercase text-ink-3">作者</span>
          {turn.prompt}
        </p>
      ) : null}

      {turn.assistantText ? (
        <p className="whitespace-pre-wrap px-1 py-1 text-[13px]">
          <span className="mr-2 text-[11px] uppercase text-ink-3">Agent</span>
          {turn.assistantText}
        </p>
      ) : null}

      {turn.outcome === 'waiting' ? <InteractionDetail waiting={turn.waiting} /> : null}

      <p className={cn('flex flex-wrap items-center gap-2 text-[12px]', toneOf(turn.outcome))}>
        <span>{outcomeLabel(turn.outcome)}</span>
        {turn.errorCode ? <span className="font-mono">（{turn.errorCode}）</span> : null}
        {turn.errorMessage ? <span className="min-w-0 truncate">{turn.errorMessage}</span> : null}
        {turn.attemptCount > 1 ? <span>第 {turn.attemptCount} 次尝试</span> : null}

        <span className="ml-auto flex items-center gap-1">
          {turn.outcome === 'waiting' ? (
            <>
              <Button
                size="xs"
                variant="quiet"
                onClick={() => void resolve(projectId, sessionId, turn.turnId, 'reject')}
              >
                拒绝
              </Button>
              <Button
                size="xs"
                variant="primary"
                onClick={() => void resolve(projectId, sessionId, turn.turnId, 'approve')}
              >
                批准
              </Button>
            </>
          ) : null}
          {turn.outcome === 'running' ? (
            <Button size="xs" variant="quiet" onClick={() => void cancel(projectId, sessionId, turn.turnId)}>
              取消
            </Button>
          ) : null}
          {finished && turn.outcome !== 'succeeded' ? (
            <Button size="xs" variant="quiet" onClick={() => void retry(projectId, sessionId, turn.turnId)}>
              重试
            </Button>
          ) : null}
        </span>
      </p>

      <ArtifactList projectId={projectId} sessionId={sessionId} turnId={turn.turnId} />
    </li>
  );
}

/**
 * What the author is being asked to approve. The event stream only carries the kind,
 * so this renders whatever the durable turn row supplied and says nothing about what
 * it does not have — an approval with no visible effect would be a rubber stamp.
 */
function InteractionDetail({ waiting }: { waiting: Record<string, unknown> | null }) {
  const items = Array.isArray(waiting?.items) ? (waiting.items as Record<string, unknown>[]) : [];
  const expiresAt = typeof waiting?.expires_at === 'string' ? waiting.expires_at : null;

  return (
    <ul className="flex flex-col gap-1 rounded-control bg-inset px-2 py-1.5 text-[12px]" data-testid="interaction-detail">
      <li className="text-ink-3">
        等待批准的操作{items.length ? `（${items.length} 项）` : ''}
        {expiresAt ? ` · ${expiresAt} 后过期` : ''}
      </li>
      {items.map((item, index) => {
        const args = item.args && typeof item.args === 'object' ? (item.args as Record<string, unknown>) : null;
        const text = args
          ? Object.entries(args)
              .filter(([, value]) => typeof value === 'string')
              .map(([key, value]) => `${key}: ${value}`)
              .join(' · ')
          : '';
        return (
          <li key={String(item.interaction_id ?? index)} className="flex flex-col gap-0.5">
            <span className="font-mono">{String(item.tool_name ?? item.kind ?? '未知操作')}</span>
            {text ? <span className="truncate text-ink-2">{text}</span> : null}
            {typeof item.preview === 'string' ? (
              <span className="max-h-24 overflow-hidden whitespace-pre-wrap text-ink-2">{item.preview}</span>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function outcomeLabel(outcome: TurnView['outcome']): string {
  switch (outcome) {
    case 'running':
      return '正在执行';
    case 'waiting':
      return '等待你的确认';
    case 'succeeded':
      return '已完成';
    case 'failed':
      return '失败';
    case 'canceled':
      return '已取消';
    case 'expired':
      return '确认已过期';
    case 'unknown':
      return '结果未确认（服务端没有确认这一版已落地）';
    default:
      return '排队中';
  }
}

function toneOf(outcome: TurnView['outcome']): string {
  if (outcome === 'failed' || outcome === 'expired') return 'text-red';
  if (outcome === 'unknown' || outcome === 'waiting') return 'text-orange';
  if (outcome === 'canceled') return 'text-ink-2';
  return 'text-ink-3';
}

export function streamLabel(status: string, sessionState: string): string {
  if (status === 'unauthorized') return '需要登录';
  if (status === 'failed') return '事件流读取失败';
  if (status === 'retry') return '事件流中断，正在续传';
  if (status === 'connecting') return '连接中';
  if (status === 'closed') return '未连接';
  return sessionState === 'running' ? '正在接收事件' : '已连接';
}

function statusTone(status: string): string {
  if (status === 'failed' || status === 'unauthorized') return 'text-red';
  if (status === 'retry' || status === 'connecting') return 'text-orange';
  return 'text-green';
}
