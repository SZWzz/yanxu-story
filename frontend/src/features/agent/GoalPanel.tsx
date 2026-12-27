import { useCallback, useEffect, useRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import {
  createAgentGoal,
  driveAgentGoal,
  GOAL_CHANGED_EVENT,
  fetchAgentGoal,
  updateAgentGoal,
  type AgentGoalSnapshot,
} from '../../services/goals';

const GOAL_STATUS_LABELS: Record<string, string> = {
  active: '进行中',
  paused: '已暂停',
  blocked: '已受阻',
  completed: '已完成',
  cancelled: '已取消',
};

const ROUND_STATUS_LABELS: Record<string, string> = {
  running: '进行中',
  waiting: '等待确认',
  completed: '已完成',
  succeeded: '已完成',
  failed: '失败',
  canceled: '已取消',
  cancelled: '已取消',
};

const EVIDENCE_KIND_LABELS: Record<string, string> = {
  goal_update: '目标进展',
  round: '轮次记录',
  review: '审阅核对',
  tool: '工具验证',
};

interface GoalPanelProps {
  projectId: string;
  sessionId: string;
  onClose: () => void;
}

/**
 * One persisted goal for this Agent session. The panel is deliberately explicit:
 * the author creates, pauses and completes it; the model may only update it
 * through the goal tools, and completion never implies evidence was checked.
 */
export function GoalPanel({ projectId, sessionId, onClose }: GoalPanelProps) {
  const [snapshot, setSnapshot] = useState<AgentGoalSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [objective, setObjective] = useState('');
  const [maxRounds, setMaxRounds] = useState('8');
  const request = useRef(0);

  const load = useCallback(async () => {
    const ticket = ++request.current;
    setLoading(true);
    const result = await fetchAgentGoal(projectId, sessionId);
    if (ticket !== request.current) return;
    setLoading(false);
    if (result.kind === 'ok') {
      setSnapshot(result.goal);
      setError(null);
    } else if (result.kind === 'not-found') {
      setSnapshot(null);
    } else if (result.kind === 'failed') {
      setError(result.detail);
    } else {
      setError('需要登录后才能读取目标。');
    }
  }, [projectId, sessionId]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    const reload = () => { void load(); };
    window.addEventListener(GOAL_CHANGED_EVENT, reload);
    return () => window.removeEventListener(GOAL_CHANGED_EVENT, reload);
  }, [load]);

  async function act(action: 'pause' | 'resume' | 'complete' | 'cancel') {
    if (!snapshot) return;
    setBusy(true);
    const result = await updateAgentGoal(projectId, sessionId, action, {
      expected_version: snapshot.goal.control_version,
      ...(action === 'complete' ? { summary: '作者在目标面板完成', confirm: true } : {}),
    });
    setBusy(false);
    if (result.kind === 'ok') {
      setSnapshot(result.goal);
      window.dispatchEvent(new Event(GOAL_CHANGED_EVENT));
    } else if (result.kind === 'failed') setError(result.detail);
    else setError('目标操作未完成。');
  }

  async function drive() {
    if (!snapshot) return;
    setBusy(true);
    const result = await driveAgentGoal(projectId, sessionId, 1);
    setBusy(false);
    if (result.kind === 'ok') {
      setError(result.result.detail || null);
      await load();
      window.dispatchEvent(new Event(GOAL_CHANGED_EVENT));
    } else if (result.kind === 'failed') setError(result.detail);
    else setError('需要登录后才能推进目标。');
  }

  async function create() {
    const text = objective.trim();
    if (!text) return;
    setBusy(true);
    const result = await createAgentGoal(projectId, sessionId, text, Number(maxRounds) || undefined);
    setBusy(false);
    if (result.kind === 'ok') {
      setSnapshot(result.goal);
      setObjective('');
      window.dispatchEvent(new Event(GOAL_CHANGED_EVENT));
    } else if (result.kind === 'failed') setError(result.detail);
    else setError('目标创建未完成。');
  }

  const goal = snapshot?.goal ?? null;
  return (
    <section aria-label="会话目标" className="mx-auto w-full max-w-[var(--reading-max)] shrink-0 rounded-card border border-line bg-surface p-3 shadow-hairline">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-ui font-semibold text-ink">目标模式</h2>
        <Button size="xs" variant="quiet" onClick={onClose}>收起</Button>
      </div>
      {loading ? <p className="mt-2 text-meta text-ink-3">正在读取目标…</p> : null}
      {error ? <p role="alert" className="mt-2 text-meta text-red">{error}</p> : null}
      {!loading && !goal ? (
        <div className="mt-2 space-y-2">
          <label className="block text-meta text-ink-2">
            目标
            <textarea
              aria-label="目标内容"
              value={objective}
              onChange={(event) => setObjective(event.target.value)}
              rows={2}
              className="mt-1 w-full rounded-control border border-line bg-inset px-2 py-1.5 text-ui text-ink"
              placeholder="例如：把第一卷改到可以提交的状态"
            />
          </label>
          <label className="flex items-center gap-2 text-meta text-ink-2">
            最多轮次
            <input
              aria-label="最多轮次"
              type="number"
              min={1}
              max={64}
              value={maxRounds}
              onChange={(event) => setMaxRounds(event.target.value)}
              className="w-20 rounded-control border border-line bg-inset px-2 py-1 text-ui text-ink"
            />
          </label>
          <Button size="sm" onClick={() => void create()} disabled={busy || !objective.trim()}>
            创建目标
          </Button>
        </div>
      ) : null}
      {goal ? (
        <div className="mt-2 space-y-2">
          <p className="text-ui font-medium text-ink">{goal.objective}</p>
          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-2">
              <span
                aria-hidden="true"
                className={`size-2 shrink-0 rounded-full ${
                  goal.status === 'active'
                    ? 'bg-accent'
                    : goal.status === 'blocked'
                      ? 'bg-orange'
                      : goal.status === 'completed'
                        ? 'bg-green'
                        : 'bg-ink-3'
                }`}
              />
              <p className="text-meta text-ink-3 tabular-nums">
                {GOAL_STATUS_LABELS[goal.status] ?? goal.status} · 第 {goal.rounds_started}/{goal.max_rounds} 轮
                {goal.blocked_reason ? ` · ${goal.blocked_reason}` : ''}
              </p>
            </div>
            {goal.max_rounds > 0 ? (
              <div className="h-1 w-full overflow-hidden rounded-full bg-inset" aria-hidden="true">
                <div
                  className="h-full rounded-full bg-accent transition-[width] duration-300"
                  style={{ width: `${Math.min(100, Math.round((goal.rounds_started / goal.max_rounds) * 100))}%` }}
                />
              </div>
            ) : null}
          </div>
          {goal.summary ? <p className="text-meta text-ink-2">{goal.summary}</p> : null}
          <div className="flex flex-wrap gap-2">
            {goal.status === 'active' ? (
              <>
                <Button size="xs" disabled={busy} onClick={() => void drive()}>推进一轮</Button>
                <Button size="xs" variant="quiet" disabled={busy} onClick={() => void act('pause')}>暂停</Button>
              </>
            ) : null}
            {goal.status === 'paused' || goal.status === 'blocked' ? (
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => void act('resume')}>继续</Button>
            ) : null}
            {goal.status === 'active' || goal.status === 'paused' || goal.status === 'blocked' ? (
              <>
                <Button size="xs" variant="quiet" disabled={busy} onClick={() => void act('complete')}>完成</Button>
                <Button size="xs" variant="quiet" disabled={busy} onClick={() => void act('cancel')}>取消目标</Button>
              </>
            ) : null}
          </div>
          {snapshot?.evidence?.length ? (
            <ul aria-label="目标证据" className="space-y-1 border-t border-line pt-2 text-meta text-ink-2">
              {snapshot.evidence.map((row) => (
                <li key={row.id}>{EVIDENCE_KIND_LABELS[row.kind] ?? row.kind} · {row.summary}</li>
              ))}
            </ul>
          ) : null}
          {snapshot?.rounds.length ? (
            <ol aria-label="目标轮次" className="space-y-1 border-t border-line pt-2 text-meta text-ink-3">
              {snapshot.rounds.map((round) => (
                <li key={`${round.run_id}-${round.round}`}>第 {round.round} 轮 · {ROUND_STATUS_LABELS[round.status] ?? round.status}</li>
              ))}
            </ol>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
