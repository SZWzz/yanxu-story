import { Archery, Check, EditPencil, MoreHoriz, Pause, Play, Trash } from 'iconoir-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  fetchAgentGoal,
  updateAgentGoal,
  type AgentGoalSnapshot,
  type AgentGoalStatus,
  GOAL_CHANGED_EVENT,
} from '../../services/goals';
import { ComposerHint, HintAction, HintDismiss } from './composer/ComposerHint';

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
      <ComposerHint data-goal-bar icon={Archery} tone="active" actions={<>
        <HintAction icon={Check} aria-label="保存目标" title="保存目标"
          disabled={pending || !draft.trim()} onClick={() => { void act('edit', draft.trim()); }} />
        <HintDismiss label="取消编辑" disabled={pending} onClick={() => setEditing(false)} />
      </>}>
        <textarea
          aria-label="目标内容"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          rows={2}
          className="block min-h-9 w-full resize-y rounded-control border border-line bg-transparent px-2 py-1 text-meta text-ink"
        />
        {error && <span role="alert" className="text-red">{error}</span>}
      </ComposerHint>
    );
  }

  return (
    <div data-goal-bar>
      <ComposerHint
        icon={Archery}
        tone={goal.status === 'active' ? 'active' : goal.status === 'blocked' ? 'warning' : 'neutral'}
        title={goal.status === 'blocked' ? goal.blocked_reason : undefined}
        wrapActions
        actions={<>
          <HintAction icon={MoreHoriz} aria-label="目标详情" title="目标详情" onClick={onOpenDetails} />
          <HintAction icon={EditPencil} aria-label="编辑目标" title="编辑目标" disabled={pending}
            onClick={() => { setDraft(goal.objective); setEditing(true); }} />
          <HintAction icon={Trash} aria-label="清除目标" title="清除目标" disabled={pending}
            onClick={() => setConfirmCancel(true)} />
          <HintAction icon={resume ? Play : Pause} aria-label={toggleLabel} title={toggleLabel} disabled={pending}
            onClick={() => { void act(resume ? 'resume' : 'pause'); }} />
        </>}
      >
        <div className="flex items-center gap-2">
          <span className="shrink-0 font-medium text-ink">{PHASE_LABEL[goal.status]}</span>
          <span className="min-w-0 truncate" title={goal.objective}>{goal.objective}</span>
          {goal.max_rounds > 0 && (
            <span className="shrink-0 text-ink-3 tabular-nums">{goal.rounds_started}/{goal.max_rounds}</span>
          )}
        </div>
        {error && <span role="alert" className="text-red">{error}</span>}
      </ComposerHint>
      {confirmCancel && (
        <ComposerHint role="group" aria-label="确认取消目标" tone="warning" wrapActions actions={<>
          <HintAction disabled={pending} onClick={() => setConfirmCancel(false)}>保留目标</HintAction>
          <HintAction className="font-medium text-red hover:text-red" disabled={pending}
            onClick={() => { void act('cancel'); }}>确认取消</HintAction>
        </>}>
          确定永久取消当前目标吗？取消后不会再继续推进。
        </ComposerHint>
      )}
    </div>
  );
}
