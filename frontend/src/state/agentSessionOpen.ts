import {
  applyEvents,
  emptyProjection,
  mergeReplayEvents,
  reduceTimeline,
  type StreamProjection,
  type TimelineBody,
} from '../domain/agentStream';
import {
  fetchTimeline,
  replayTimelineEvents,
  type AgentSessionRow,
} from '../services/agent';
import { noteWorkflowTool } from './chapterWorkflowChanges';
import { useArtifactsStore } from './artifacts';

/**
 * Coordinates two-phase session opening, warm incremental switching, request
 * cancellation, and background historical event replay for `useAgentStore`.
 */

export interface SessionOpenHost {
  getGeneration: () => number;
  getActiveSessionId: () => string | null;
  getStreamProjection: (sessionId: string) => StreamProjection | undefined;
  getStreamKeys: () => string[];
  getSessions: () => AgentSessionRow[];
  setActiveSession: (projectId: string, sessionId: string) => void;
  closeStream: (sessionId: string) => void;
  patchStream: (
    sessionId: string,
    patch: {
      projection?: StreamProjection;
      status?: 'connecting' | 'live' | 'retry' | 'closed' | 'unauthorized' | 'failed';
      detail?: string | null;
    },
  ) => void;
  requestAutoTitle: (projectId: string, sessionId: string, expectedTitle: string) => void;
}

export interface SessionOpenCoordinator {
  open: (projectId: string, sessionId: string, options?: { force?: boolean }) => Promise<void>;
  abort: (sessionId: string) => void;
  abortAll: () => void;
}

// A snapshot can advance the cursor past a completed tool before SSE reconnects.
// Compare actual frames, not lastSequence (the snapshot watermark includes holes).
function noteWorkflowReplay(projectId: string, sessionId: string, previous: StreamProjection | null, page: TimelineBody['events']) {
  const updates = page?.filter(event => event.type === 'tool_finished' || event.type === 'artifact_applied');
  if (!updates?.length) return;
  const seen = new Set(previous?.events.map(event => event.sequence));
  for (const event of updates) {
    if (seen.has(event.sequence)) continue;
    seen.add(event.sequence);
    if (event.type === 'tool_finished') {
      noteWorkflowTool(projectId, event);
      continue;
    }
    // Reconcile an outstanding card, without loading every historic manuscript.
    const state = useArtifactsStore.getState();
    const id = event.payload?.artifact_id;
    if (event.status === 'succeeded' && state.projectId === projectId && state.sessionId === sessionId &&
        typeof id === 'string' && state.rows.some(row => row.artifact_id === id && row.status === 'staged')) {
      state.noteArtifactEvent(sessionId, event.type, id);
    }
  }
}

function maybeAutoTitle(host: SessionOpenHost, projectId: string, sessionId: string, projection: StreamProjection) {
  const currentSession = host.getSessions().find((row) => row.id === sessionId);
  const firstPrompt = projection.order
    .map((turnId) => projection.turns[turnId]?.prompt.trim())
    .find((prompt) => Boolean(prompt));
  const firstMessageFallbackTitle = firstPrompt ? [...firstPrompt].slice(0, 160).join('') : null;
  const currentTitle = currentSession?.title.trim();
  if (currentSession && (currentTitle === '未命名任务' || currentTitle === firstMessageFallbackTitle)) {
    // The first message is a display fallback. If its one-shot title request
    // failed previously, reopening the chat retries it; the server still refuses
    // to replace an author-renamed title.
    host.requestAutoTitle(projectId, sessionId, currentSession.title);
  }
}

export function createSessionOpenCoordinator(host: SessionOpenHost): SessionOpenCoordinator {
  let openSequence = 0;
  const openControllers = new Map<string, AbortController>();
  const openTokens = new Map<string, number>();
  const pendingReplayBySession = new Map<string, { after: number; watermark: number }>();

  const abort = (sessionId: string) => {
    const controller = openControllers.get(sessionId);
    if (controller) {
      controller.abort();
      openControllers.delete(sessionId);
    }
    openTokens.delete(sessionId);
  };

  const abortAll = () => {
    for (const controller of openControllers.values()) {
      controller.abort();
    }
    openControllers.clear();
    openTokens.clear();
    pendingReplayBySession.clear();
  };

  const isCurrent = (sessionId: string, generation: number, token: number, controller: AbortController) =>
    !controller.signal.aborted &&
    host.getGeneration() === generation &&
    host.getActiveSessionId() === sessionId &&
    openTokens.get(sessionId) === token;

  const startBackgroundReplay = (
    projectId: string,
    sessionId: string,
    generation: number,
    token: number,
    controller: AbortController,
    fromSequence: number,
    watermark: number,
  ) => {
    if (typeof replayTimelineEvents !== 'function' || fromSequence >= watermark) {
      pendingReplayBySession.delete(sessionId);
      return;
    }
    pendingReplayBySession.set(sessionId, { after: fromSequence, watermark });
    void replayTimelineEvents(projectId, sessionId, {
      fromSequence,
      watermark,
      signal: controller.signal,
      onPage: (pageEvents) => {
        if (!isCurrent(sessionId, generation, token, controller)) return;
        const latest = host.getStreamProjection(sessionId) ?? emptyProjection();
        const merged = mergeReplayEvents(latest, pageEvents);
        if (merged !== latest) {
          host.patchStream(sessionId, { projection: merged });
          noteWorkflowReplay(projectId, sessionId, latest, pageEvents);
        }
        const lastPageSeq = pageEvents[pageEvents.length - 1]?.sequence;
        if (typeof lastPageSeq === 'number' && Number.isFinite(lastPageSeq)) {
          pendingReplayBySession.set(sessionId, { after: lastPageSeq, watermark });
        }
      },
    })
      .then((replayResult) => {
        if (openTokens.get(sessionId) !== token) return;
        if (replayResult.kind === 'aborted') {
          if (replayResult.lastSequence < watermark) {
            pendingReplayBySession.set(sessionId, { after: replayResult.lastSequence, watermark });
          } else {
            pendingReplayBySession.delete(sessionId);
          }
          return;
        }
        pendingReplayBySession.delete(sessionId);
        if (!isCurrent(sessionId, generation, token, controller)) return;
        if (replayResult.historyTruncated) {
          const latest = host.getStreamProjection(sessionId);
          if (latest && !latest.historyTruncated) {
            host.patchStream(sessionId, { projection: { ...latest, historyTruncated: true } });
          }
        }
      })
      .catch(() => {
        // Keep pendingReplay cursor so a later revisit can retry the remaining pages.
      });
  };

  const open = async (projectId: string, sessionId: string, options: { force?: boolean } = {}) => {
    const generation = host.getGeneration();
    const token = ++openSequence;
    // One visible session, so one live stream and one active recovery chain.
    for (const other of host.getStreamKeys()) {
      if (other !== sessionId) host.closeStream(other);
    }
    for (const other of [...openControllers.keys()]) {
      if (other !== sessionId) abort(other);
    }
    abort(sessionId);
    const controller = new AbortController();
    openControllers.set(sessionId, controller);
    openTokens.set(sessionId, token);

    const existingProjection = host.getStreamProjection(sessionId);
    const canIncremental = Boolean(
      !options.force &&
        existingProjection &&
        existingProjection.lastSequence > 0 &&
        existingProjection.missingFrom === null,
    );
    const incrementalAfter = canIncremental ? existingProjection!.lastSequence : undefined;
    const previousPendingReplay = pendingReplayBySession.get(sessionId);

    // A forced snapshot can run alongside an open SSE connection. The stream
    // owner changes liveness itself if it also needs to reconnect.
    if (!options.force) {
      host.setActiveSession(projectId, sessionId);
      host.patchStream(sessionId, { status: 'connecting', detail: null });
    }

    let snapshotApplied = false;
    const applyAuthoritativeTimeline = (
      timeline: TimelineBody & { last_sequence: number; has_more: boolean },
    ) => {
      if (!isCurrent(sessionId, generation, token, controller)) return;
      const currentProjection = host.getStreamProjection(sessionId) ?? emptyProjection();
      const serverEpoch = timeline.event_epoch;
      const epochChanged = Boolean(
        currentProjection.eventEpoch && serverEpoch && currentProjection.eventEpoch !== serverEpoch,
      );
      // Only a watermark behind the cursor at request start implies a restore.
      // SSE may have advanced while this same-epoch snapshot was in flight.
      const startSequence = existingProjection?.lastSequence ?? 0;
      const restoredBehindCursor = timeline.last_sequence < startSequence;
      let replayedProjection: StreamProjection;
      if (epochChanged || restoredBehindCursor) {
        replayedProjection = reduceTimeline(timeline);
      } else if (timeline.last_sequence < currentProjection.lastSequence) {
        const incoming = currentProjection.events.filter((event) => event.sequence > startSequence);
        const throughSnapshot = applyEvents(
          existingProjection ?? emptyProjection(),
          incoming.filter((event) => event.sequence <= timeline.last_sequence),
        );
        replayedProjection = applyEvents(
          reduceTimeline(timeline, throughSnapshot),
          incoming.filter((event) => event.sequence > timeline.last_sequence),
        );
      } else {
        replayedProjection = reduceTimeline(timeline, currentProjection);
      }
      host.patchStream(sessionId, { projection: replayedProjection });
      noteWorkflowReplay(projectId, sessionId, epochChanged || restoredBehindCursor ? null : currentProjection, timeline.events);
      maybeAutoTitle(host, projectId, sessionId, replayedProjection);

      const watermark = timeline.event_watermark;
      if (
        typeof watermark === 'number' &&
        Array.isArray(timeline.events) &&
        timeline.events.length === 0
      ) {
        const earliestSequence = Math.max(1, Number(timeline.earliest_replayable_sequence ?? 1));
        const fullFrom = Math.max(0, Number(timeline.replay_from_sequence ?? earliestSequence - 1));
        const canContinueReplay = Boolean(
          !epochChanged &&
            !restoredBehindCursor &&
            currentProjection.missingFrom === null &&
            !previousPendingReplay &&
            currentProjection.events.length > 0 &&
            currentProjection.events[0].sequence <= earliestSequence,
        );
        const fromSequence = canContinueReplay ? currentProjection.lastSequence : fullFrom;
        if (fromSequence < watermark) {
          startBackgroundReplay(projectId, sessionId, generation, token, controller, fromSequence, watermark);
        } else {
          pendingReplayBySession.delete(sessionId);
        }
      }
      snapshotApplied = true;
    };

    const result = await fetchTimeline(
      projectId,
      sessionId,
      incrementalAfter,
      controller.signal,
      canIncremental
        ? undefined
        : {
            deferReplay: true,
            onSnapshot: applyAuthoritativeTimeline,
          },
    );
    if (!isCurrent(sessionId, generation, token, controller)) return;
    if (result.kind !== 'ok') {
      if (openControllers.get(sessionId) === controller) openControllers.delete(sessionId);
      host.patchStream(sessionId, {
        status: result.kind === 'unauthorized' ? 'unauthorized' : 'failed',
        detail: result.kind === 'failed' ? result.detail : result.kind,
      });
      return;
    }

    if (canIncremental) {
      const currentProjection = host.getStreamProjection(sessionId) ?? emptyProjection();
      const replayedProjection = reduceTimeline(result.timeline, currentProjection);
      host.patchStream(sessionId, { projection: replayedProjection });
      noteWorkflowReplay(projectId, sessionId, currentProjection, result.timeline.events);
      maybeAutoTitle(host, projectId, sessionId, replayedProjection);
      if (previousPendingReplay && previousPendingReplay.after < previousPendingReplay.watermark) {
        startBackgroundReplay(
          projectId,
          sessionId,
          generation,
          token,
          controller,
          previousPendingReplay.after,
          previousPendingReplay.watermark,
        );
      } else if (openControllers.get(sessionId) === controller) {
        openControllers.delete(sessionId);
      }
      return;
    }

    if (!snapshotApplied) {
      applyAuthoritativeTimeline(result.timeline);
    }
    if (!pendingReplayBySession.has(sessionId) && openControllers.get(sessionId) === controller) {
      openControllers.delete(sessionId);
    }
  };

  return { open, abort, abortAll };
}
