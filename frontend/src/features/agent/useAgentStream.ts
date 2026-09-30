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

export function useAgentStream(projectId: string, sessionId: string | null) {
  const controller = useRef<AbortController | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const attempts = useRef(0);

  useEffect(() => {
    if (!sessionId) return;
    const store = useAgentStore.getState();
    let cancelled = false;
    let streamGeneration = 0;
    let recoveryInFlight: Promise<void> | null = null;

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
              event.type === 'recovery_required'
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
            agent.setStreamStatus(sessionId, 'failed', detail ?? undefined);
            return;
          }
          if (status === 'cursor-expired') {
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
          const delay = RECONNECT_STEPS_MS[Math.min(attempts.current, RECONNECT_STEPS_MS.length - 1)];
          attempts.current += 1;
          clearTimer();
          timer.current = setTimeout(() => {
            timer.current = null;
            if (!cancelled) void connect();
          }, delay);
        },
      });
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
          if (!cancelled && useAgentStore.getState().activeSessionId === sessionId) void connect();
        });
      return recoveryInFlight;
    };

    void store.openSession(projectId, sessionId).then(() => {
      if (!cancelled) void connect();
    });

    return () => {
      cancelled = true;
      streamGeneration += 1;
      clearTimer();
      controller.current?.abort();
      controller.current = null;
      attempts.current = 0;
    };
  }, [projectId, sessionId]);
}
