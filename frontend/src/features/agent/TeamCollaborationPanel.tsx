import { useCallback, useEffect, useMemo, useRef, useState, type Ref } from 'react';

import { NavArrowRight } from 'iconoir-react';
import { childThreads } from './childThreads';
import { CapabilityNotice } from '../../components/licensing/CapabilityNotice';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  cancelChildRun,
  cancelTurnChildRuns,
  fetchTeamCollaboration,
  updateTeamCollaboration,
  type TeamCollaborationSnapshot,
} from '../../services/agent';
import { useAgentStore } from '../../state/agent';
import { useChildInspectorStore } from '../../state/childInspector';
import {
  childRunIsActive,
  childRunStatusLabel,
  childTaskText,
  formatChildProgressActivity,
  isPartialWithFindings,
  isBlockedNeedsInput,
} from './ChildRuns';

interface TeamCollaborationPanelProps {
  id?: string;
  projectId: string;
  sessionId: string;
  onClose: () => void;
  onSnapshot?: (snapshot: TeamCollaborationSnapshot) => void;
}

export interface TeamCollaborationHeaderState {
  sessionId: string;
  enabled: boolean;
  source: 'none' | 'author' | 'agent';
  activeIds: string[];
}

/** Header button reflecting live session collaboration & active child run count. */
export function TeamCollaborationButton({
  sessionId,
  open,
  controlsId,
  triggerRef,
  override,
  onToggle,
}: {
  sessionId: string;
  open: boolean;
  controlsId?: string;
  triggerRef?: Ref<HTMLButtonElement>;
  override: TeamCollaborationHeaderState | null;
  onToggle: () => void;
}) {
  const storeEnabled = useAgentStore((state) => {
    const row = state.sessions.find((item) => item.id === sessionId);
    return Boolean(row?.team_collaboration_enabled);
  });
  const storeSource = useAgentStore((state) => {
    const row = state.sessions.find((item) => item.id === sessionId);
    return row?.team_collaboration_source ?? 'none';
  });
  const matched = override?.sessionId === sessionId ? override : null;
  const activeCount = useAgentStore((state) => {
    // A snapshot can include work outside the current timeline page. A live
    // terminal event retires only its own entry even after the picker closes.
    const active = new Set(matched?.activeIds);
    for (const turn of Object.values(state.streams[sessionId]?.projection.turns ?? {})) {
      for (const child of turn.childRuns ?? []) {
        if (childRunIsActive(child.status)) active.add(child.child_run_id);
        else active.delete(child.child_run_id);
      }
    }
    return active.size;
  });
  const enabled = matched ? matched.enabled : storeEnabled;
  const source = matched ? matched.source : storeSource;
  const label = activeCount > 0
    ? `智能体团队协作（${activeCount} 个运行中）`
    : enabled
      ? source === 'agent'
        ? '智能体团队协作（智能体已自动开启）'
        : '智能体团队协作（已开启）'
      : '智能体团队协作（按需待命）';
  return (
    <Button
      ref={triggerRef}
      variant="quiet"
      size="xs"
      className={cn(
        'relative size-7 shrink-0 rounded-control p-0',
        (open || enabled || activeCount > 0) && 'bg-accent-tint text-accent-ink',
      )}
      aria-label={open ? `收起${label}` : label}
      title={`${label}：点击查看协作状态与额度`}
      aria-expanded={open}
      aria-haspopup="dialog"
      aria-controls={open ? controlsId : undefined}
      onClick={onToggle}
    >
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <circle cx="12" cy="5.5" r="2.5" />
        <circle cx="6" cy="17.5" r="2.5" />
        <circle cx="18" cy="17.5" r="2.5" />
        <path d="M10.8 7.7 7.2 15.3M13.2 7.7l3.6 7.6M8.5 17.5h7" />
      </svg>
      {activeCount > 0 ? (
        <span
          data-testid="team-collab-header-badge"
          className="absolute -top-0.5 -right-0.5 inline-flex min-w-4 items-center justify-center rounded-full bg-orange px-1 font-mono text-meta leading-none font-semibold text-white tabular-nums"
        >
          {activeCount}
        </span>
      ) : null}
    </Button>
  );
}

/**
 * Compact header popover showing session-scoped Agent Team Collaboration state,
 * dual-trigger toggle (manual author switch + automatic agent activation),
 * inline quota/concurrency strip, and active/recent read-only child runs.
 */
export function TeamCollaborationPanel({
  id,
  projectId,
  sessionId,
  onClose,
  onSnapshot,
}: TeamCollaborationPanelProps) {
  const [snapshot, setSnapshot] = useState<TeamCollaborationSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestRef = useRef(0);
  const onSnapshotRef = useRef(onSnapshot);
  onSnapshotRef.current = onSnapshot;

  // Watch timeline child-run statuses so the panel refreshes automatically on lifecycle
  // transitions without triggering HTTP storms on ephemeral step/tool progress ticks.
  const streamTurns = useAgentStore((state) => state.streams[sessionId]?.projection.turns);
  const childRunsSignature = useMemo(() => {
    const parts: string[] = [];
    for (const turn of Object.values(streamTurns ?? {})) {
      for (const child of turn.childRuns ?? []) {
        parts.push(`${child.child_run_id}:${child.status}`);
      }
    }
    return parts.join('|');
  }, [streamTurns]);
  const liveChildById = useMemo(() => {
    const map = new Map<string, TeamCollaborationSnapshot['child_runs'][number]>();
    for (const turn of Object.values(streamTurns ?? {})) {
      for (const child of turn.childRuns ?? []) {
        map.set(child.child_run_id, child);
      }
    }
    return map;
  }, [streamTurns]);
  const displayedChildRuns = useMemo(() => {
    if (!snapshot) return [];
    return snapshot.child_runs.map((child) => {
      const live = liveChildById.get(child.child_run_id);
      if (!live) return child;
      const snapshotActive = childRunIsActive(child.status);
      if (!snapshotActive) return child;
      const liveActive = childRunIsActive(live.status);
      const nextProgress = liveActive ? (live.progress ?? child.progress ?? null) : null;
      return {
        ...child,
        ...(child.role ? {} : live.role ? { role: live.role } : {}),
        ...(child.model_tier ? {} : live.model_tier ? { model_tier: live.model_tier } : {}),
        ...(child.execution_mode ? {} : live.execution_mode ? { execution_mode: live.execution_mode } : {}),
        ...(child.target_scope ? {} : live.target_scope ? { target_scope: live.target_scope } : {}),
        ...(child.continued_from_child_run_id
          ? {}
          : live.continued_from_child_run_id
            ? { continued_from_child_run_id: live.continued_from_child_run_id }
            : {}),
        budget_used: liveActive ? Math.max(child.budget_used, live.budget_used) : child.budget_used,
        ...(liveActive && live.budget ? { budget: live.budget } : {}),
        progress: nextProgress,
      };
    });
  }, [liveChildById, snapshot]);
  const threads = useMemo(() => childThreads(displayedChildRuns), [displayedChildRuns]);
  const refreshSession = useAgentStore((state) => state.refreshSession);
  const openChildInspector = useChildInspectorStore((state) => state.openChild);

  const childTurnById = useMemo(() => {
    const map = new Map<string, string>();
    for (const [turnId, turn] of Object.entries(streamTurns ?? {})) {
      for (const child of turn.childRuns ?? []) {
        map.set(child.child_run_id, turnId);
      }
    }
    return map;
  }, [streamTurns]);

  function inspectChild(childRunId: string) {
    const turnId = childTurnById.get(childRunId) ?? snapshot?.active_turn_id;
    if (!turnId) return;
    openChildInspector({
      projectId,
      sessionId,
      turnId,
      childRunId,
    }, displayedChildRuns);
    onClose();
  }

  const load = useCallback(async (silent = false) => {
    const ticket = ++requestRef.current;
    if (!silent) setLoading(true);
    const result = await fetchTeamCollaboration(projectId, sessionId);
    if (ticket !== requestRef.current) return;
    setLoading(false);
    if (result.kind === 'ok') {
      setSnapshot(result.collaboration);
      setError(null);
      onSnapshotRef.current?.(result.collaboration);
    } else if (result.kind === 'not-found') {
      setSnapshot(null);
      setError('未找到当前对话。');
    } else if (result.kind === 'unauthorized') {
      setError('需要登录后才能查看协作状态。');
    } else {
      setError(result.detail || '读取团队协作状态失败。');
    }
  }, [projectId, sessionId]);

  const initialLoadRef = useRef<string | null>(null);
  useEffect(() => {
    const sessionKey = `${projectId}:${sessionId}`;
    const isNewSession = initialLoadRef.current !== sessionKey;
    initialLoadRef.current = sessionKey;
    if (isNewSession) {
      setSnapshot(null);
      void load(false);
    } else {
      void load(true);
    }
  }, [load, projectId, sessionId, childRunsSignature]);

  async function toggleEnabled() {
    if (!snapshot || !snapshot.licensed || busy) return;
    const nextEnabled = !snapshot.enabled;
    setBusy(true);
    setError(null);
    const result = await updateTeamCollaboration(projectId, sessionId, nextEnabled);
    setBusy(false);
    if (result.kind === 'ok') {
      setSnapshot(result.collaboration);
      onSnapshotRef.current?.(result.collaboration);
      void refreshSession(projectId, sessionId);
    } else if (result.kind === 'unauthorized') {
      setError('需要登录后才能调整协作开关。');
    } else if (result.kind === 'not-found') {
      setError('未找到当前对话。');
    } else {
      setError(result.detail || '更新团队协作状态失败。');
    }
  }

  async function cancelOne(childRunId: string) {
    const turnId = snapshot?.active_turn_id;
    if (!turnId || busy) return;
    setBusy(true);
    setError(null);
    const result = await cancelChildRun(projectId, sessionId, turnId, childRunId);
    setBusy(false);
    if ('kind' in result) {
      setError(result.detail || '未能取消这项协作任务。');
      return;
    }
    await load();
    void refreshSession(projectId, sessionId);
  }

  async function cancelAll() {
    const turnId = snapshot?.active_turn_id;
    if (!turnId || busy) return;
    setBusy(true);
    setError(null);
    const result = await cancelTurnChildRuns(projectId, sessionId, turnId);
    setBusy(false);
    if ('kind' in result) {
      setError(result.detail || '未能取消全部协作任务。');
      return;
    }
    await load();
    void refreshSession(projectId, sessionId);
  }

  const enabled = snapshot?.enabled ?? false;
  const source = snapshot?.source ?? 'none';
  const licensed = snapshot?.licensed ?? true;
  const activeCount = snapshot?.counts.active ?? 0;
  const totalCount = snapshot?.child_runs.filter(run => !run.continued_from_child_run_id).length ?? 0;
  const rootLimit = snapshot?.budget.root_limit ?? 0;
  const rootUsed = snapshot?.budget.root_used ?? 0;
  const childReserved = snapshot?.budget.child_reserved ?? 0;
  const childUsed = snapshot?.budget.child_used ?? 0;
  const looseBudgetMode = rootLimit >= 500;
  const usedPercent = rootLimit > 0 ? Math.min(100, Math.round((rootUsed / rootLimit) * 100)) : 0;
  const reservedPercent =
    rootLimit > 0 ? Math.min(100 - usedPercent, Math.round((childReserved / rootLimit) * 100)) : 0;

  const badgeLabel = activeCount > 0
    ? `运行中 ${activeCount}`
    : enabled
      ? source === 'agent'
        ? '自动开启'
        : '已开启'
      : '按需';

  const badgeClass = activeCount > 0
    ? 'bg-orange-tint text-orange'
    : enabled
      ? 'bg-accent-tint text-accent-ink'
      : 'bg-inset text-ink-3';

  return (
    <div
      id={id}
      role="dialog"
      aria-label="智能体团队协作"
      data-testid="team-collaboration-panel"
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.preventDefault();
          event.stopPropagation();
          onClose();
        }
      }}
      className="absolute top-8 right-0 z-30 w-80 max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-3 shadow-overlay max-sm:fixed max-sm:inset-x-4 max-sm:top-12 max-sm:w-auto"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="shrink-0 text-ui font-semibold text-ink">智能体团队协作</h2>
          {snapshot ? (
            <span
              data-testid="team-collaboration-badge"
              className={cn('shrink-0 rounded-chip px-1.5 py-0.5 text-meta font-medium', badgeClass)}
            >
              {badgeLabel}
            </span>
          ) : null}
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={enabled}
          aria-label="开启主动团队协作"
          disabled={busy || loading || !snapshot || !licensed}
          onClick={() => void toggleEnabled()}
          className={cn(
            'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50',
            enabled ? 'bg-accent' : 'bg-line-strong',
          )}
        >
          <span
            className={cn(
              'inline-block size-3.5 rounded-full bg-surface shadow-hairline transition-transform',
              enabled ? 'translate-x-4' : 'translate-x-0.5',
            )}
          />
        </button>
      </div>

      <p className="mt-1 text-meta text-ink-3">智能体也可以根据对话需要邀请协作助手</p>

      {loading && !snapshot ? <p className="mt-2 text-meta text-ink-3">正在读取…</p> : null}
      {error ? <p role="alert" className="mt-2 text-meta text-red">{error}</p> : null}
      {!loading && snapshot && !licensed ? (
        <div className="mt-2">
          <CapabilityNotice feature="agent.child_runs" />
        </div>
      ) : null}

      {snapshot ? (
        <>
          <div className="mt-2 flex items-center justify-between gap-2 text-meta text-ink-2 tabular-nums">
            <span className="inline-flex items-center gap-1 whitespace-nowrap">
              <span className="text-ink-3">同时进行</span>
              <span className="font-mono text-ink" data-testid="team-collab-concurrency">
                {activeCount}/{snapshot.policy.max_concurrency}
              </span>
            </span>
            <span className="inline-flex items-center gap-1 whitespace-nowrap">
              <span className="text-ink-3">协作助手</span>
              <span className="font-mono text-ink" data-testid="team-collab-quota">
                {totalCount}/{snapshot.policy.max_children_per_parent}
              </span>
            </span>
            <span className="inline-flex items-center gap-1 whitespace-nowrap">
              <span className="text-ink-3">额度</span>
              <span
                className="font-mono text-ink"
                data-testid="team-collab-budget"
                title={`协作助手预留 ${childReserved} · 已用 ${childUsed}`}
              >
                {looseBudgetMode ? `已用 ${rootUsed} 次` : `${rootUsed}/${rootLimit}`}
              </span>
            </span>
          </div>

          {looseBudgetMode ? null : (
            <div
              className="mt-1 h-1 w-full overflow-hidden rounded-full bg-inset"
              role="progressbar"
              aria-label="本次任务已用额度"
              aria-valuemin={0}
              aria-valuemax={rootLimit || 1}
              aria-valuenow={rootUsed}
            >
              <div className="flex h-full w-full">
                <div className="h-full bg-accent transition-all" style={{ width: `${usedPercent}%` }} />
                <div className="h-full bg-orange transition-all" style={{ width: `${reservedPercent}%` }} />
              </div>
            </div>
          )}

          {displayedChildRuns.length > 0 ? (
            <div className="mt-2 border-t border-line-soft pt-2">
              <div className="mb-1 flex items-center justify-between gap-2">
                <h3 className="text-meta font-medium text-ink-2">协作助手</h3>
                {activeCount > 0 ? (
                  <Button size="xs" variant="quiet" disabled={busy} onClick={() => void cancelAll()}>
                    全部取消
                  </Button>
                ) : null}
              </div>
              <ul className="max-h-[40dvh] space-y-1 overflow-y-auto" data-testid="team-collab-child-list">
                {threads.map(({ child, root }) => {
                  const taskText = childTaskText(root);
                  const isActive = childRunIsActive(child.status);
                  const partial = isPartialWithFindings(child);
                  const blocked = isBlockedNeedsInput(child);
                  const status = blocked ? '待澄清' : partial ? '部分完成' : childRunStatusLabel(child);
                  const activityText = isActive ? formatChildProgressActivity(child.progress) : '';
                  const liveCharged = isActive && typeof child.progress?.charged === 'number'
                    ? child.progress.charged
                    : undefined;
                  const liveGranted = isActive && typeof child.progress?.granted === 'number'
                    ? child.progress.granted
                    : undefined;
                  const budgetText = child.budget
                    ? `${liveCharged ?? child.budget.charged}/${liveGranted ?? child.budget.granted}`
                    : liveCharged !== undefined && liveGranted !== undefined
                      ? `${liveCharged}/${liveGranted}`
                      : `${liveCharged ?? child.budget_used}`;
                  const dotClass = child.status === 'succeeded'
                    ? 'bg-green'
                    : isActive || partial || blocked
                      ? 'bg-orange'
                      : child.status === 'cancelled'
                        ? 'bg-ink-3'
                        : 'bg-red';
                  return (
                    <li
                      key={child.child_run_id}
                      className="flex min-w-0 items-center rounded-control text-meta transition-colors hover:bg-hover"
                      title={status}
                    >
                      <button
                        type="button"
                        aria-label={`打开协作助手对话 · ${child.role || ''} ${taskText} · ${status}`}
                        title={taskText}
                        onClick={() => inspectChild(child.child_run_id)}
                        className="min-w-0 flex-1 rounded-control px-1.5 py-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
                      >
                        <span className="flex items-center gap-2">
                          <span className={cn('size-1.5 shrink-0 rounded-full', dotClass)} aria-hidden />
                          <span className="min-w-0 flex-1 truncate font-medium text-ink">
                            {taskText}
                          </span>
                          <span className="shrink-0 text-ink-2">{status}</span>
                          <NavArrowRight className="size-3.5 shrink-0 text-ink-3" aria-hidden />
                        </span>
                        <span className="mt-1 flex min-w-0 flex-wrap items-center gap-1 pl-3 text-ink-2">
                          {child.profile === 'staged-collaboration' ? (
                            <span className="shrink-0 rounded-chip bg-accent-tint px-1 py-0.5 text-meta leading-none font-medium text-accent-ink">
                              草案
                            </span>
                          ) : null}
                          {child.role?.trim() ? (
                            <span
                              data-testid="team-collab-child-role"
                              className="max-w-20 shrink-0 truncate rounded-chip bg-inset px-1 py-0.5 text-meta leading-none text-ink-2"
                            >
                              {child.role}
                            </span>
                          ) : null}
                          {child.model_tier === 'fast' ? (
                            <span
                              data-testid="team-collab-child-model-tier"
                              className="shrink-0 rounded-chip bg-inset px-1 py-0.5 text-meta leading-none text-ink-2"
                            >
                              快速
                            </span>
                          ) : null}
                          {child.execution_mode === 'background' ? (
                            <span
                              data-testid="team-collab-child-background"
                              title="在后台处理，完成后主对话会自动继续"
                              className="shrink-0 rounded-chip bg-inset px-1 py-0.5 text-meta leading-none text-ink-2"
                            >
                              后台
                            </span>
                          ) : null}
                          {!child.author_followup && child.continued_from_child_run_id?.trim() ? (
                            <span
                              data-testid="team-collab-child-continued"
                              className="shrink-0 rounded-chip bg-inset px-1 py-0.5 text-meta leading-none text-ink-2"
                            >
                              接续
                            </span>
                          ) : null}
                          {activityText ? (
                            <span
                              data-testid="team-collab-child-progress"
                              className="min-w-0 flex-1 truncate"
                              title={activityText}
                            >
                              {activityText}
                            </span>
                          ) : null}
                          <span className="ml-auto shrink-0 font-mono tabular-nums">{budgetText} 次请求</span>
                        </span>
                      </button>
                      {isActive ? (
                        <Button
                          size="xs"
                          variant="quiet"
                          disabled={busy}
                          aria-label={`取消协作助手：${childTaskText(child).slice(0, 24)}`}
                          onClick={() => void cancelOne(child.child_run_id)}
                        >
                          取消
                        </Button>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
