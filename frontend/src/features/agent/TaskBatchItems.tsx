import type { AgentTaskBatchItemRow } from '../../services/agent';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';

type AttemptLabel = { attempt_no: number; status: string };

export interface TaskBatchItemPresentation {
  batchItem: Pick<AgentTaskBatchItemRow, 'batch_item_id' | 'item_id' | 'ordinal' | 'status'> & {
    attempts?: readonly AttemptLabel[];
  };
  label: string;
  canSelect: boolean;
}

const STATUS_LABEL: Record<string, string> = {
  pending: '待执行',
  queued: '排队',
  running: '执行中',
  waiting_user: '等待确认',
  succeeded: '已完成',
  failed: '失败',
  canceled: '已取消',
  outcome_unknown: '结果未知',
  unknown: '状态未知',
};

function statusTone(status: string): string {
  if (status === 'succeeded') return 'bg-green-tint text-green';
  if (status === 'failed') return 'bg-red-tint text-red';
  if (status === 'waiting_user' || status === 'outcome_unknown' || status === 'unknown') return 'bg-orange-tint text-orange';
  if (status === 'running') return 'bg-accent-tint text-accent-ink';
  return 'bg-hover-2 text-ink-2';
}

function StatusMark({ status, ordinal }: { status: string; ordinal: number }) {
  if (status === 'succeeded') {
    return <span aria-hidden className="grid size-5 shrink-0 place-items-center rounded-full bg-green text-meta font-semibold text-white">✓</span>;
  }
  if (status === 'failed') {
    return <span aria-hidden className="grid size-5 shrink-0 place-items-center rounded-full bg-red text-meta font-semibold text-white">×</span>;
  }
  if (status === 'outcome_unknown' || status === 'unknown') {
    return <span aria-hidden className="grid size-5 shrink-0 place-items-center rounded-full bg-orange-tint text-meta font-semibold text-orange">?</span>;
  }
  return (
    <span
      aria-hidden
      className={cn(
        'grid size-5 shrink-0 place-items-center rounded-full border text-meta font-semibold tabular-nums',
        status === 'running' ? 'animate-spin border-accent text-accent' : 'border-line-strong text-ink-3',
      )}
      style={status === 'running' ? { borderTopColor: 'transparent' } : undefined}
    >
      <span className={status === 'running' ? 'sr-only' : undefined}>{ordinal}</span>
    </span>
  );
}

function attemptsLabel(attempts: readonly AttemptLabel[]): string {
  return attempts
    .map((attempt) => `第 ${attempt.attempt_no} 次 ${STATUS_LABEL[attempt.status] ?? '状态未知'}`)
    .join('；');
}

/** Real batch rows, using beautiful-ui's compact task-row status pattern. */
export function TaskBatchItems({
  rows,
  onSelect,
}: {
  rows: readonly TaskBatchItemPresentation[];
  onSelect: (itemId: string) => void;
}) {
  return (
    <ol className="mt-2 flex flex-col gap-2" aria-label="批次目标进度">
      {rows.map(({ batchItem, label, canSelect }) => (
        <li
          key={batchItem.batch_item_id}
          data-testid="task-batch-item"
          data-status={batchItem.status}
          className="rounded-card border border-line bg-surface px-2.5 py-2 shadow-hairline"
        >
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <StatusMark status={batchItem.status} ordinal={batchItem.ordinal + 1} />
            <span className="min-w-0 flex-1 truncate text-ui font-medium text-ink">
              {batchItem.ordinal + 1}. {label || batchItem.item_id}
            </span>
            <span className={cn('inline-flex min-h-5 items-center rounded-full px-2 text-meta font-medium', statusTone(batchItem.status))}>
              {STATUS_LABEL[batchItem.status] ?? '状态未知'}
            </span>
            {canSelect ? (
              <Button variant="quiet" size="xs" onClick={() => onSelect(batchItem.item_id)}>
                选择此项到输入区
                <span className="sr-only">：{label || batchItem.item_id}</span>
              </Button>
            ) : null}
          </div>
          {batchItem.attempts && batchItem.attempts.length > 1 ? (
            <p className="mt-1 pl-7 text-meta text-ink-3" data-testid="task-batch-attempts">
              {attemptsLabel(batchItem.attempts)}
            </p>
          ) : null}
        </li>
      ))}
    </ol>
  );
}
