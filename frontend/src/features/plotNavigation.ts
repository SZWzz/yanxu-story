import { usePlotNavigation } from '../state/plotNavigation';
import type { AgentEventPayload } from '../domain/agentStream';
import { useAgentStore } from '../state/agent';
import type { PlotSummary } from './plot/types';

export { usePlotNavigation, type PlotAttachment, type PlotRef } from '../state/plotNavigation';

const opened = new Set<string>();

/** A saved batch can outlive its producer. Never infer liveness from a later turn. */
export function usePlotBuildStatus(graph?: PlotSummary & { project_id: string }) {
  const outcome = useAgentStore(state => graph?.status === 'building' && graph.origin_turn_id
    && graph.project_id === state.projectId
    ? state.streams[graph.session_id]?.projection.turns[graph.origin_turn_id]?.outcome : undefined);
  if (graph?.status !== 'building') return null;
  switch (outcome) {
    case 'running': return '正在推演';
    case 'waiting': return '等待回应';
    case 'failed': case 'expired': return '推演中断';
    case 'canceled': return '推演已取消';
    case 'unknown': return '推演结果待核对';
    default: return '已保存部分剧情';
  }
}

/** 对话卡和发送端必须指向同一份引用。显式创作来源优先。 */
export function usePlotAttachment(projectId: string, sessionId: string | null, hasAuthorSource: boolean) {
  return usePlotNavigation(({ attachment }) => !hasAuthorSource && attachment?.projectId === projectId
    && attachment.sessionId === sessionId ? attachment : null);
}

export function notePlotEvent(projectId: string, sessionId: string, event: AgentEventPayload) {
  if (['run_finished', 'run_failed', 'run_canceled', 'run_expired', 'run_unknown',
    'artifact_applied', 'artifact_revised'].includes(event.type)) {
    usePlotNavigation.getState().reload();
    return;
  }
  if (!['plot_build_started', 'plot_batch_saved', 'plot_review_required', 'plot_patch_ready'].includes(event.type)) return;
  const graphId = event.payload?.graph_id;
  const chapterId = event.payload?.chapter_id;
  if (typeof graphId !== 'string' || !graphId || typeof chapterId !== 'string' || !chapterId) return;
  const key = JSON.stringify([projectId, sessionId, graphId]);
  if (event.type === 'plot_build_started' && !opened.has(key)) {
    opened.add(key);
    if (opened.size > 512) opened.delete(opened.values().next().value!);
    usePlotNavigation.setState({ request: { projectId, sessionId, chapterId, graphId } });
  }
  usePlotNavigation.getState().reload();
}
