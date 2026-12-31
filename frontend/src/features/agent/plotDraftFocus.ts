import { useArtifactsStore } from '../../state/artifacts';
import { useDraftReviewStore } from '../../state/draftReview';
import type { AgentArtifactRow } from '../../services/agent';

export function isPlotDraft(row: AgentArtifactRow) {
  return row.kind === 'chapter_continuation' && !!row.source_manifest.plot_confirmation_id &&
    !!row.target_chapter_id && !row.incomplete;
}

type PlotOrigin = { chapter_id: string; turn_id?: string; artifact_id?: string };

export function pendingPlotDraft(
  rows: AgentArtifactRow[], projectId: string, sessionId: string, graphId: string, revision: number, origin?: PlotOrigin,
) {
  const candidates = rows.filter(row => row.project_id === projectId && row.session_id === sessionId && isPlotDraft(row)
    && (!origin || (row.target_chapter_id === origin.chapter_id && row.turn_id === origin.turn_id && row.artifact_id === origin.artifact_id))
    && row.status === 'staged' && row.source_manifest.plot_graph_id === graphId
    && row.source_manifest.plot_revision === revision);
  // A retry can leave more than one candidate at the same revision.
  return candidates.length === 1 ? candidates[0] : undefined;
}

/** Navigation only. In particular, a chat acknowledgement is never an apply. */
export function focusPlotDraft(projectId: string, sessionId: string, graphId: string, revision: number, origin?: PlotOrigin): boolean {
  const row = pendingPlotDraft(useArtifactsStore.getState().rows, projectId, sessionId, graphId, revision, origin);
  const card = row && document.getElementById('plot-draft-' + row.artifact_id);
  if (!row || !card) return false;
  card.focus({ preventScroll: true });
  useDraftReviewStore.getState().openDraft({ projectId, sessionId, turnId: row.turn_id, artifactId: row.artifact_id });
  if (document.activeElement !== card) return true;
  const turn = card.closest('[data-turn]');
  const timeline = turn?.parentElement;
  const reveal = () => {
    // The heading identifies the version and replacement target. Keep it visible on short screens.
    const tall = timeline && card.getBoundingClientRect().height > timeline.getBoundingClientRect().height;
    card.scrollIntoView?.({ block: tall ? 'start' : 'center' });
  };
  reveal();

  // A long answer can finish rendering above the card after the initial jump.
  // Keep it in view only until the author scrolls or moves focus elsewhere.
  if (!turn || !timeline || typeof ResizeObserver === 'undefined') return true;
  let position = timeline.scrollTop;
  const observer = new ResizeObserver(() => {
    if (document.activeElement !== card || timeline.scrollTop !== position) {
      observer.disconnect();
      return;
    }
    const viewport = timeline.getBoundingClientRect();
    const bounds = card.getBoundingClientRect();
    if (bounds.top >= viewport.bottom || bounds.bottom <= viewport.top) {
      reveal();
      position = timeline.scrollTop;
    }
  });
  observer.observe(turn);
  card.addEventListener('blur', () => observer.disconnect(), { once: true });
  return true;
}
