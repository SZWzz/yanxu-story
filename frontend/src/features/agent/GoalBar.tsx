import { Check, EditPencil, Pause, Play, Trash, Xmark } from 'iconoir-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  fetchAgentGoal,
  updateAgentGoal,
  type AgentGoalSnapshot,
  type AgentGoalStatus,
  GOAL_CHANGED_EVENT,
} from '../../services/goals';

const PHASE_LABEL: Record<AgentGoalStatus, string> = {
  active: '进行中的目标',
  paused: '已暂停的目标',
  blocked: '受阻的目标',
  completed: '已完成的目标',
  cancelled: '已取消的目标',
};

interface GoalBarProps {
  projectId: string;
  sessionId: string;
  onOpenDetails: () => void;
}

/**
 * DSH-style docked goal strip above the composer: glyph, phase label, truncated
 * objective and the same action order — edit, clear, pause/resume. Creation stays
 * on the `/goal` command; evidence and completion live in the detail panel.
 */
export function GoalBar({ projectId, sessionId, onOpenDetails }: GoalBarProps) {
  const [snapshot, setSnapshot] = useState<AgentGoalSnapshot | null | undefined>(undefined);
  const [editing, setEditing] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [draft, setDraft] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pendingRef = useRef(false);

  const load = useCallback(async () => {
    const result = await fetchAgentGoal(projectId, sessionId);
    if (result.kind === 'ok') setSnapshot(result.goal);
    else if (result.kind === 'not-found') setSnapshot(null);
  }, [projectId, sessionId]);

  useEffect(() => {
    setEditing(false);
    setConfirmCancel(false);
    setError(null);
    void load();
  }, [load]);

  useEffect(() => {
    const reload = () => { void load(); };
    window.addEventListener(GOAL_CHANGED_EVENT, reload);
    return () => window.removeEventListener(GOAL_CHANGED_EVENT, reload);
  }, [load]);

  async function act(action: 'pause' | 'resume' | 'cancel' | 'edit', objective?: string) {
    if (!snapshot || pendingRef.current) return;
    pendingRef.current = true;
    setPending(true);
    setError(null);
    const result = await updateAgentGoal(projectId, sessionId, action, {
      expected_version: snapshot.goal.control_version,
      ...(objective === undefined ? {} : { objective }),
    });
    pendingRef.current = false;
    setPending(false);
    if (result.kind === 'ok') {
      const next = result.goal;
      if (action === 'cancel') {
        setSnapshot(null);
        setConfirmCancel(false);
      } else if (next) setSnapshot(next);
      if (action === 'edit') setEditing(false);
      window.dispatchEvent(new Event(GOAL_CHANGED_EVENT));
    } else if (result.kind === 'failed') {
      setError(result.detail);
    } else {
      setError('需要登录后才能修改目标。');
    }
  }

  const goal = snapshot?.goal;
  if (!goal || !['active', 'paused', 'blocked'].includes(goal.status)) return null;
  const resume = goal.status !== 'active';
  const toggleLabel = resume ? '恢复目标' : '暂停目标';

  if (editing) {
    return (
      <div className="mx-auto w-full max-w-[var(--reading-max)] shrink-0 px-2" data-goal-bar>
        <div className="mx-auto flex max-w-[var(--reading-max)] items-end gap-2 rounded-card bg-surface px-3 py-2 shadow-card">
          <textarea
            aria-label="目标内容"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={2}
            className="min-h-9 flex-1 resize-y rounded-control border border-line bg-inset px-2 py-1.5 text-ui text-ink"
          />
          <div className="flex flex-none items-center gap-1">
            <button
              type="button"
              aria-label="保存目标"
              className="inline-flex size-7 items-center justify-center rounded-full text-ink-3 hover:bg-hover hover:text-ink disabled:opacity-40"
              disabled={pending || !draft.trim()}
              onClick={() => { void act('edit', draft.trim()); }}
            >
              <Check className="size-3.5" aria-hidden />
            </button>
            <button
              type="button"
              aria-label="取消编辑"
              className="inline-flex size-7 items-center justify-center rounded-full text-ink-3 hover:bg-hover hover:text-ink"
              disabled={pending}
              onClick={() => setEditing(false)}
            >
              <Xmark className="size-3.5" aria-hidden />
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-[var(--reading-max)] shrink-0 px-2" data-goal-bar>
      <div
        className="mx-auto flex h-9 max-w-[var(--reading-max)] items-center gap-2 rounded-card bg-surface px-3 shadow-card"
        title={goal.status === 'blocked' ? goal.blocked_reason : undefined}
      >
        <span
          className={`inline-flex flex-none ${
            goal.status === 'active'
              ? 'text-accent-ink'
              : goal.status === 'blocked'
                ? 'text-orange'
                : 'text-ink-3'
          }`}
          aria-hidden
        >
          <svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.5">
            <circle cx="10" cy="10" r="7" />
            <circle cx="10" cy="10" r="2.5" />
          </svg>
        </span>
        <span className="flex-none text-ui font-medium leading-6 text-ink">{PHASE_LABEL[goal.status]}</span>
        <span className="min-w-0 flex-1 truncate text-ui leading-5 text-ink-2">{goal.objective}</span>
        {goal.max_rounds > 0 ? (
          <span className="shrink-0 rounded-chip bg-inset px-2 py-0.5 font-mono text-meta text-ink-3 tabular-nums">
            {goal.rounds_started}/{goal.max_rounds}
          </span>
        ) : null}
        {error ? <span role="alert" className="min-w-0 flex-1 truncate text-meta text-red">{error}</span> : null}
        <div className="flex flex-none items-center gap-1">
          <button
            type="button"
            aria-label="目标详情"
            className="inline-flex size-7 items-center justify-center rounded-full text-ink-3 hover:bg-hover hover:text-ink"
            onClick={onOpenDetails}
          >
            <span className="text-meta leading-none" aria-hidden>···</span>
          </button>
          <button
            type="button"
            aria-label="编辑目标"
            className="inline-flex size-7 items-center justify-center rounded-full text-ink-3 hover:bg-hover hover:text-ink disabled:opacity-40"
            disabled={pending}
            onClick={() => { setDraft(goal.objective); setEditing(true); }}
          >
            <EditPencil className="size-3.5" aria-hidden />
          </button>
          <button
            type="button"
            aria-label="清除目标"
            className="inline-flex size-7 items-center justify-center rounded-full text-ink-3 hover:bg-hover hover:text-ink disabled:opacity-40"
            disabled={pending}
            onClick={() => setConfirmCancel(true)}
          >
            <Trash className="size-3.5" aria-hidden />
          </button>
          <button
            type="button"
            aria-label={toggleLabel}
            className="inline-flex size-7 items-center justify-center rounded-full text-ink-3 hover:bg-hover hover:text-ink disabled:opacity-40"
            disabled={pending}
            onClick={() => { void act(resume ? 'resume' : 'pause'); }}
          >
            {resume ? <Play className="size-3.5" aria-hidden /> : <Pause className="size-3.5" aria-hidden />}
          </button>
        </div>
      </div>
      {confirmCancel ? (
        <div role="group" aria-label="确认取消目标" className="mt-1 flex flex-wrap items-center justify-between gap-2 rounded-control border border-red/30 bg-surface px-3 py-1.5 text-meta text-ink shadow-card">
          <span>确定永久取消当前目标吗？取消后不会再继续推进。</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              className="rounded-chip px-2 py-0.5 text-meta text-ink-2 hover:bg-hover"
              disabled={pending}
              onClick={() => setConfirmCancel(false)}
            >
              保留目标
            </button>
            <button
              type="button"
              className="rounded-chip bg-red px-2 py-0.5 text-meta font-medium text-canvas disabled:opacity-40"
              disabled={pending}
              onClick={() => { void act('cancel'); }}
            >
              确认取消
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
