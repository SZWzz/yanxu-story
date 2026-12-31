import { useEffect, useRef } from 'react';

import { streamAgentEvents } from '../../services/agent';
import { useAgentStore } from '../../state/agent';
import { noteWorkflowTool } from '../../state/chapterWorkflowChanges';
import { useArtifactsStore } from '../../state/artifacts';
import { notePlotEvent, usePlotNavigation } from '../plotNavigation';

/**
 * Owns the one connection a visible session may have (main plan §8: 每个打开的
 * Agent session 仅一个受控 stream，按 durable sequence 去重与恢复).
 *
 * The store holds the projection; this hook only starts, aborts and re-arms
 * connections. Reconnect always resumes from the sequence the projection actually
 * reached, so a reconnect can neither replay the author's screen nor skip a frame.
 */

const RECONNECT_STEPS_MS = [1_000, 2_000, 4_000, 10_000];
const reconnectHandlers = new Map<string, () => void>();

export function triggerAgentStreamReconnect(projectId: string, sessionId: string): boolean {
  const handler = reconnectHandlers.get(`${projectId}:${sessionId}`);
  if (!handler) return false;
  handler();
  return true;
}

export function useAgentStream(projectId: string, sessionId: string | null) {
  const controller = useRef<AbortController | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const attempts = useRef(0);

  useEffect(() => {
    if (!sessionId) return;
    const { generation, openSession, closeStream } = useAgentStore.getState();
    let cancelled = false;
    let streamGeneration = 0;
    let recoveryInFlight: Promise<void> | null = null;
    // A failed first snapshot must be retried before SSE can resume. Approval
    // details and the recovery cursor only exist on that snapshot.
    let needsResync = true;

    const isCurrent = () => {
      const state = useAgentStore.getState();
      return !cancelled && state.generation === generation &&
        state.projectId === projectId && state.activeSessionId === sessionId;
    };

    const clearTimer = () => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = null;
    };

    const connect = async () => {
      controller.current?.abort();
      const local = new AbortController();
      controller.current = local;
      const connectionGeneration = ++streamGeneration;
      const projection = useAgentStore.getState().streams[sessionId]?.projection;
      const after = projection?.lastSequence ?? 0;
      await streamAgentEvents(projectId, sessionId, {
        after,
        cursor: projection?.eventCursor,
        signal: local.signal,
        onEvent: (event) => {
          if (!isCurrent() || connectionGeneration !== streamGeneration) return;
          const before = useAgentStore.getState().streams[sessionId]?.projection.lastSequence ?? 0;
          const projection = useAgentStore.getState().ingestEvent(sessionId, event);
          // A gap triggers replay, but this particular event is already in the projection.
          if (event.sequence > before) {
            noteWorkflowTool(projectId, event);
            const artifacts = useArtifactsStore.getState();
            if (artifacts.projectId === projectId && (event.type !== 'artifact_applied' || event.status === 'succeeded')) {
              const id = event.payload?.artifact_id;
              artifacts.noteArtifactEvent(sessionId, event.type, typeof id === 'string' ? id : undefined);
            }
          }
          if (event.sequence > before && projection.missingFrom === null) notePlotEvent(projectId, sessionId, event);
          // A hole means the connection dropped frames: re-read the durable
          // timeline rather than letting the author read a truncated session.
          // A turn that just started waiting needs the same re-read for a different
          // reason — the approval's details live on the turn row, not the event.
          if (
            isCurrent() &&
            (
              projection.missingFrom !== null ||
              event.type === 'run_waiting' ||
              event.type === 'recovery_required' ||
              // 子任务的登记/结果/取消只存服务端事实（行、attempt、来源、额度），事件里只有投影；
              // 作者看到的面板要的是那一条真事实，所以收到 `child_result` 就重读时间线。
              event.type === 'child_result' ||
              // Terminal events omit server-computed answer capabilities and saved
              // feedback. Refresh once so the completed answer footer is actionable
              // without requiring an author-initiated page reload.
              event.type === 'run_finished' ||
              // Plan 控制变化（批准/拒绝/暂停）挂在一个 `plan-control:` 合成回合上，
              // 而时间线读模型**故意过滤掉那个回合**（它不是作者回合）。重连时增量
              // 拉取的 `after` 游标可能已经越过这条事件，于是 `PlanPanel` 永远等不到
              // 它 —— 界面停在「待你确认」，而服务端事实是「已批准」。
              // 收到就重读时间线，让 PlanPanel 从权威 DTO 拿状态。
              event.type === 'plan_changed'
            )
          ) void resync();
        },
        onStatus: (status, detail) => {
          if (!isCurrent() || connectionGeneration !== streamGeneration) return;
          const agent = useAgentStore.getState();
          if (status === 'open') {
            attempts.current = 0;
            agent.setStreamStatus(sessionId, 'live');
            return;
          }
          if (status === 'unauthorized') {
            agent.setStreamStatus(sessionId, 'unauthorized', detail ?? undefined);
            return;
          }
          if (status === 'failed') {
            // 网络断开/传输失败是**可恢复**的断线，不是终态：和 'closed' 一样按退避重连。
            // 以前的写法把 'failed' 当终态，一次断网就会让这个会话永远不再收事件。
            agent.setStreamStatus(sessionId, 'retry', detail ?? 'stream failed');
            scheduleReconnect();
            return;
          }
          if (status === 'cursor-expired') {
            agent.setStreamStatus(sessionId, 'retry', detail ?? 'event cursor expired');
            void resync();
            return;
          }
          // 'closed' or 'retry': the session is still the one on screen, so the
          // only correct behaviour is to resume from the cursor.
          agent.setStreamStatus(sessionId, 'retry', detail ?? 'stream ended');
          scheduleReconnect();
        },
      });
    };

    const scheduleReconnect = () => {
      const delay = RECONNECT_STEPS_MS[Math.min(attempts.current, RECONNECT_STEPS_MS.length - 1)];
      attempts.current += 1;
      clearTimer();
      timer.current = setTimeout(() => {
        timer.current = null;
        if (!isCurrent()) return;
        if (needsResync) {
          void resync();
          return;
        }
        void connect();
      }, delay);
    };

    const resync = async () => {
      if (recoveryInFlight) return recoveryInFlight;
      const before = useAgentStore.getState().streams[sessionId]?.projection;
      needsResync = true;
      streamGeneration += 1;
      controller.current?.abort();
      useAgentStore.getState().setStreamStatus(sessionId, 'connecting');
      recoveryInFlight = useAgentStore
        .getState()
        .refreshSession(projectId, sessionId)
        .finally(() => {
          recoveryInFlight = null;
          if (!isCurrent()) return;
          const current = useAgentStore.getState().streams[sessionId];
          if (current?.status === 'unauthorized') {
            clearTimer();
            return;
          }
          if (current?.status === 'failed') {
            useAgentStore.getState().setStreamStatus(
              sessionId,
              'retry',
              current.detail ?? 'event recovery failed',
            );
            scheduleReconnect();
            return;
          }
          needsResync = false;
          attempts.current = 0;
          // A fresh snapshot can advance past a plot update. Read the new state without replaying navigation.
          if (before?.missingFrom != null || before?.lastSequence !== current?.projection.lastSequence
            || before?.eventEpoch !== current?.projection.eventEpoch) usePlotNavigation.getState().reload();
          void connect();
        });
      return recoveryInFlight;
    };

    const reconnectNow = () => {
      if (!isCurrent()) return;
      clearTimer();
      attempts.current = 0;
      useAgentStore.getState().setStreamStatus(sessionId, 'connecting');
      if (needsResync) {
        void resync();
        return;
      }
      void connect();
    };
    const key = `${projectId}:${sessionId}`;
    reconnectHandlers.set(key, reconnectNow);

    void openSession(projectId, sessionId).then(() => {
      if (!isCurrent() || recoveryInFlight) return;
      const openStatus = useAgentStore.getState().streams[sessionId]?.status;
      if (openStatus === 'unauthorized' || openStatus === 'failed') return;
      needsResync = false;
      void connect();
    });

    return () => {
      if (reconnectHandlers.get(key) === reconnectNow) {
        reconnectHandlers.delete(key);
        if (isCurrent()) closeStream(sessionId);
      }
      cancelled = true;
      streamGeneration += 1;
      clearTimer();
      controller.current?.abort();
      controller.current = null;
      attempts.current = 0;
    };
  }, [projectId, sessionId]);

  return {
    reconnectNow: () => {
      if (sessionId) triggerAgentStreamReconnect(projectId, sessionId);
    },
  };
}
