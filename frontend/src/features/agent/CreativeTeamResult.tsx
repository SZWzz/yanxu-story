import type { TurnView } from '../../domain/agentStream';
import type { AppLinkTarget } from '../../domain/appLinks';
import { openCreativeHandoff } from '../../state/creativeHandoff';
import { ChildCall, childDisplayStatus, type ChildDisplayStatus } from './ChildRuns';
import { childThreads } from './childThreads';

const memberStatus: Record<string, string> = {
  succeeded: '已回复', cancelled: '已取消', timed_out: '已超时', outcome_unknown: '结果未知',
  unavailable: '暂不可用', failed: '未完成', invalid_output: '未收到有效意见',
};

export function creativeMemberStatus(status: string): ChildDisplayStatus {
  const tone = status === 'succeeded' ? 'success' : status === 'cancelled' ? 'cancelled' : 'error';
  return { label: memberStatus[status] ?? '结果未知', tone };
}

export function creativeReport(turn: TurnView) {
  const result = turn.context?.creative_team_result as Record<string, unknown> | undefined;
  if (!result || result.status === 'solo' || !Array.isArray(result.members)) return null;
  // A rejected invitation has no contributions to show. Its original error is
  // on the failed attempt and must not follow a subsequent successful retry.
  if (result.status === 'failed' && !result.members.length) return null;
  const members = result.members.filter((row): row is Record<string, string> =>
    row && typeof row.child_run_id === 'string' && typeof row.role === 'string');
  return { result, members };
}

export function CreativeTeamResult({ projectId, sessionId, turn, onOpenAppLink }: {
  projectId: string;
  sessionId: string;
  turn: TurnView;
  onOpenAppLink?: (target: AppLinkTarget) => void;
}) {
  const report = creativeReport(turn);
  if (!report) return null;
  const { result, members } = report;
  const chapterId = typeof result.chapter_id === 'string' ? result.chapter_id : '';
  const sandboxId = typeof result.sandbox_id === 'string' ? result.sandbox_id : '';
  const completed = result.status === 'complete' || result.status === 'partial';
  const threads = childThreads(turn.childRuns);
  return (
    <section aria-label="本轮协作结果" data-testid="child-runs" className="flex min-w-0 flex-col items-start text-meta text-ink-2">
      {members.map(member => {
        const id = member.child_run_id;
        const thread = threads.find(({ root }) => root.child_run_id === id);
        const latest = thread?.child;
        const status = latest?.author_followup ? childDisplayStatus(latest) : creativeMemberStatus(member.status);
        if (!latest && member.status !== 'succeeded') {
          return <span key={id} className="max-w-full truncate px-1 py-1">{member.role} · {status.label}</span>;
        }
        return <ChildCall key={id} projectId={projectId} sessionId={sessionId} turnId={turn.turnId}
          childRunId={latest?.child_run_id ?? id} runs={turn.childRuns} name={thread?.name ?? member.role} status={status} />;
      })}
      {result.status === 'outcome_unknown' && <span>协作结果未知，请先核对记录。</span>}
      {result.status === 'failed' && <span>本次协作未完成</span>}
      {completed && chapterId && sandboxId && onOpenAppLink ? (
        <button type="button" className="min-h-8 rounded-control px-1 text-accent-ink hover:bg-hover pointer-coarse:min-h-11"
          onClick={() => openCreativeHandoff({ kind: 'comparison', projectId, chapterId, sandboxId }, onOpenAppLink)}>
          对比走向 <span aria-hidden>→</span>
        </button>
      ) : null}
    </section>
  );
}
