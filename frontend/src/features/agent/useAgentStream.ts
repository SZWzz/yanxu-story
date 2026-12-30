import { useEffect, useRef } from 'react';

import { streamAgentEvents } from '../../services/agent';
import { useAgentStore } from '../../state/agent';
import { useArtifactsStore } from '../../state/artifacts';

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
  const reconnectKeyRef = useRef<string | null>(null);

  useEffect(() => {
    if (!sessionId) return;
    const store = useAgentStore.getState();
    let cancelled = false;
    let streamGeneration = 0;
    let recoveryInFlight: Promise<void> | null = null;
    let needsResync = false;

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
          if (cancelled || connectionGeneration !== streamGeneration) return;
          // 唤醒帧不是持久事件：它只说明「持久日志有新东西，去重读」。
          // 让它进 projection 会污染 `events`（`plan-authoring.spec.ts` 数的是
          // 持久 `plan_changed` 事件，唤醒帧会让计数多一条假的）。
          const projection = useAgentStore.getState().ingestEvent(sessionId, event);
          // Artifacts are read from their own endpoint: the frame says one changed, the
          // list is what is true. (The frame itself carries no body on purpose.)
          useArtifactsStore.getState().noteArtifactEvent(sessionId, event.type);
          // A hole means the connection dropped frames: re-read the durable
          // timeline rather than letting the author read a truncated session.
          // A turn that just started waiting needs the same re-read for a different
          // reason — the approval's details live on the turn row, not the event.
          if (
            !cancelled &&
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
          if (cancelled || connectionGeneration !== streamGeneration) return;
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
            needsResync = true;
            agent.setStreamStatus(sessionId, 'retry', detail ?? 'event cursor expired');
            void resync();
            return;
          }
          // 'closed' or 'retry': the session is still the one on screen, so the
          // only correct behaviour is to resume from the cursor.
          if (useAgentStore.getState().activeSessionId !== sessionId) {
            agent.setStreamStatus(sessionId, 'closed');
            return;
          }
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
        if (cancelled) return;
        if (needsResync) {
          void resync();
          return;
        }
        void connect();
      }, delay);
    };

    const resync = async () => {
      if (recoveryInFlight) return recoveryInFlight;
      streamGeneration += 1;
      controller.current?.abort();
      recoveryInFlight = useAgentStore
        .getState()
        .refreshSession(projectId, sessionId)
        .finally(() => {
          recoveryInFlight = null;
          if (cancelled || useAgentStore.getState().activeSessionId !== sessionId) return;
          const current = useAgentStore.getState().streams[sessionId];
          if (current?.status === 'unauthorized') {
            clearTimer();
            return;
          }
          if (current?.status === 'failed') {
            needsResync = true;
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
          void connect();
        });
      return recoveryInFlight;
    };

    const reconnectNow = () => {
      if (cancelled) return;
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
    reconnectKeyRef.current = key;
    reconnectHandlers.set(key, reconnectNow);

    void store.openSession(projectId, sessionId).then(() => {
      if (cancelled) return;
      const openStatus = useAgentStore.getState().streams[sessionId]?.status;
      if (openStatus === 'unauthorized' || openStatus === 'failed') return;
      void connect();
    });

    return () => {
      cancelled = true;
      if (reconnectHandlers.get(key) === reconnectNow) reconnectHandlers.delete(key);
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
