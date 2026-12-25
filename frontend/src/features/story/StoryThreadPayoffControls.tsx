import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { ProjectSelect } from '../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../components/forms/ProjectTextField';
import { cn } from '../../lib/utils';
import {
  fetchThreadPayoffStatus,
  type StoryThreadPayoffItem,
  type StoryThreadPayoffStatus,
  type StoryThreadRow,
} from '../../services/story';

export const PAYOFF_PRIORITIES = [
  { id: 'high', label: '高优先级' },
  { id: 'normal', label: '常规' },
  { id: 'low', label: '低优先级' },
] as const;

export function payoffBadgeText(
  item: StoryThreadPayoffItem | undefined,
  row: StoryThreadRow,
): string | null {
  const minCh = item?.payoff_min_chapter ?? row.payoff_min_chapter ?? null;
  const maxCh = item?.payoff_max_chapter ?? row.payoff_max_chapter ?? null;
  const target = maxCh ?? minCh;
  if (!item) {
    if (minCh !== null && maxCh !== null) return `预计第 ${minCh}~${maxCh} 章兑现`;
    if (target !== null) return `预计第 ${target} 章兑现`;
    return null;
  }
  if (item.urgency_status === 'overdue') {
    return target !== null ? `超期未兑现 · 预期第 ${target} 章` : '超期未兑现';
  }
  if (item.urgency_status === 'approaching') {
    if (minCh !== null && maxCh !== null) return `临近兑现 · 预计第 ${minCh}~${maxCh} 章`;
    return target !== null ? `临近兑现 · 预计第 ${target} 章` : '临近兑现';
  }
  if (item.urgency_status === 'settled' && target !== null) {
    return `已兑现 · 原定第 ${target} 章`;
  }
  if (item.urgency_status === 'on_track' && target !== null) {
    return minCh !== null && maxCh !== null ? `第 ${minCh}~${maxCh} 章兑现` : `第 ${target} 章兑现`;
  }
  return null;
}

export function useThreadPayoffStatus(projectId: string, active: boolean, threadCount: number) {
  const [payoffStatus, setPayoffStatus] = useState<StoryThreadPayoffStatus | null>(null);
  const requestRef = useRef(0);

  const reload = useCallback(() => {
    let loader: typeof fetchThreadPayoffStatus | undefined;
    try {
      loader = fetchThreadPayoffStatus;
    } catch {
      loader = undefined;
    }
    if (typeof loader !== 'function') return;
    const reqId = ++requestRef.current;
    void loader(projectId)
      .then((result) => {
        if (requestRef.current !== reqId) return;
        setPayoffStatus(result.kind === 'ok' ? result.status : null);
      })
      .catch(() => {
        if (requestRef.current !== reqId) return;
        setPayoffStatus(null);
      });
  }, [projectId]);

  useEffect(() => {
    setPayoffStatus(null);
    if (!active) return () => { requestRef.current += 1; };
    reload();
    return () => { requestRef.current += 1; };
  }, [active, projectId, threadCount, reload]);

  const byThreadId = useMemo(
    () => new Map((payoffStatus?.items ?? []).map((item) => [item.thread_id, item])),
    [payoffStatus],
  );

  return { payoffStatus, byThreadId, reload };
}

export function ThreadPayoffSummaryPill({ status }: { status: StoryThreadPayoffStatus | null }) {
  if (!status || (status.approaching_count <= 0 && status.overdue_count <= 0)) return null;
  return (
    <span
      data-testid="thread-payoff-summary"
      className={cn(
        'ml-auto inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-meta font-medium numeric',
        status.overdue_count > 0
          ? 'border-red/25 bg-red-tint text-red'
          : 'border-orange/25 bg-orange-tint text-orange',
      )}
    >
      {status.approaching_count} 条临期 · {status.overdue_count} 条超期
    </span>
  );
}

export function ThreadPayoffBadge({
  item,
  row,
}: {
  item: StoryThreadPayoffItem | undefined;
  row: StoryThreadRow;
}) {
  const badge = payoffBadgeText(item, row);
  if (!badge) return null;
  const urgency = item?.urgency_status;
  return (
    <span
      data-testid={`thread-payoff-badge-${row.id}`}
      className={cn(
        'shrink-0 rounded-full border px-2 py-0.5 text-meta numeric',
        urgency === 'overdue'
          ? 'border-red/25 bg-red-tint font-medium text-red'
          : urgency === 'approaching'
            ? 'border-orange/25 bg-orange-tint font-medium text-orange'
            : urgency === 'settled'
              ? 'border-green/25 bg-green-tint text-green'
              : urgency === 'on_track'
                ? 'border-accent-ring bg-accent-tint text-accent-ink'
                : 'border-line bg-inset text-ink-3',
      )}
    >
      {badge}
    </span>
  );
}

export interface ThreadEditFormState {
  title: string;
  summary: string;
  status: string;
  message: string;
  entityIds: string[];
  chapterIds: string[];
  payoffMinChapter: string;
  payoffMaxChapter: string;
  payoffPriority: string;
}

export function emptyThreadEditForm(row?: StoryThreadRow): ThreadEditFormState {
  return {
    title: row?.title ?? '',
    summary: row?.summary ?? '',
    status: row?.status ?? 'open',
    message: '',
    entityIds: row ? [...row.entity_ids] : [],
    chapterIds: row ? [...row.chapter_ids] : [],
    payoffMinChapter: row?.payoff_min_chapter != null ? String(row.payoff_min_chapter) : '',
    payoffMaxChapter: row?.payoff_max_chapter != null ? String(row.payoff_max_chapter) : '',
    payoffPriority: row?.payoff_priority ?? 'normal',
  };
}

export function buildThreadPatchPayload(form: ThreadEditFormState, currentRow?: StoryThreadRow) {
  const pMin = form.payoffMinChapter.trim() ? Number.parseInt(form.payoffMinChapter.trim(), 10) : null;
  const pMax = form.payoffMaxChapter.trim() ? Number.parseInt(form.payoffMaxChapter.trim(), 10) : null;
  const nextMin = Number.isNaN(pMin as number) ? null : pMin;
  const nextMax = Number.isNaN(pMax as number) ? null : pMax;
  return {
    title: form.title.trim(),
    summary: form.summary.trim(),
    status: form.status,
    entityIds: form.entityIds,
    chapterIds: form.chapterIds,
    ...(nextMin !== (currentRow?.payoff_min_chapter ?? null) ? { payoffMinChapter: nextMin } : {}),
    ...(nextMax !== (currentRow?.payoff_max_chapter ?? null) ? { payoffMaxChapter: nextMax } : {}),
    ...(form.payoffPriority !== (currentRow?.payoff_priority ?? 'normal') ? { payoffPriority: form.payoffPriority } : {}),
  };
}

export function ThreadPayoffEditFields({
  payoffMinChapter,
  payoffMaxChapter,
  payoffPriority,
  onChange,
}: {
  payoffMinChapter: string;
  payoffMaxChapter: string;
  payoffPriority: string;
  onChange: (patch: {
    payoffMinChapter?: string;
    payoffMaxChapter?: string;
    payoffPriority?: string;
  }) => void;
}) {
  return (
    <>
      <ProjectTextField
        label="预期最早兑现章（选填）"
        ariaLabel="预期最早兑现章"
        value={payoffMinChapter}
        placeholder="例如 6"
        onChange={(value) => onChange({ payoffMinChapter: value })}
      />
      <ProjectTextField
        label="预期最晚兑现章（选填）"
        ariaLabel="预期最晚兑现章"
        value={payoffMaxChapter}
        placeholder="例如 8"
        onChange={(value) => onChange({ payoffMaxChapter: value })}
      />
      <ProjectSelect
        label="伏笔兑现优先级"
        ariaLabel="伏笔兑现优先级"
        value={payoffPriority}
        options={PAYOFF_PRIORITIES.map((item) => ({ id: item.id, label: item.label }))}
        onChange={(value) => onChange({ payoffPriority: value ?? payoffPriority })}
      />
    </>
  );
}
