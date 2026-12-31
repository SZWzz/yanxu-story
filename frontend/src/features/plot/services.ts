import { isTransportFailure, responseMessage, sendJson } from '../../services/httpClient';
import { auditFields, auditStatuses, type PlotAudit, type PlotContent, type PlotGraph, type PlotMode, type PlotRevision, type PlotSummary } from './types';
import type { PlotContinuity, PlotNeighbor, PlotNode } from './types';
import type { BlueprintSceneBeat } from '../blueprint/types';

export interface ForkRange { graph_id: string; revision: number; route_id: string; node_ids: string[] }
export interface AlternativeRequest {
  sandbox_id: string;
  branch_ids: string[];
  session_id: string;
  graph_ref: ForkRange | null;
  keep_ids: string[];
}
export interface AlternativePreview {
  preview_hash: string;
  original: PlotNode[];
  routes: { id: string; title: string; scenes: PlotNode[] }[];
  join: PlotNode | null;
  copy: boolean;
  new_graph: boolean;
  preserved: string[];
}
export interface ChapterProjection {
  mode: 'append' | 'replace';
  route_id: string;
  expected_revision: number;
}
export interface ChapterPreview {
  before: BlueprintSceneBeat[];
  after: BlueprintSceneBeat[];
  preview_hash: string;
}

export class PlotError extends Error {
  constructor(readonly kind: 'refused' | 'unknown' | 'conflict' | 'missing', message: string) {
    super(message);
  }
}

export interface BlueprintSelection {
  content_hash: string;
  adopted_revision_id: string | null;
  book_revision_id: string | null;
  draft_revision: number | null;
}

export type PlotCommand =
  | { kind: 'save'; content: PlotContent; rebind?: boolean; blueprint_draft_id?: string; expected_blueprint?: BlueprintSelection }
  | { kind: 'confirm'; route_id: string; session_id: string; mode: PlotMode }
  | { kind: 'resolve'; proposal_id: string; accept: boolean; node_ids?: string[] }
  | { kind: 'cancel' };
export interface CreatePlot {
  session_id: string;
  title: string;
  mode?: PlotMode;
  blueprint_draft_id?: string;
  expected_blueprint?: BlueprintSelection;
  content?: PlotContent;
}

const path = encodeURIComponent;

function validNeighbor(item: PlotNeighbor | null, chapterId: string, sessionId: string | null) {
  if (item === null) return true;
  const auto = item?.auto_check;
  const review = item?.seam_review;
  const chat = item?.chat_review;
  return item && typeof item.chapter_id === 'string' && item.chapter_id && item.chapter_id !== chapterId
    && (item.graph_id === null || (typeof item.graph_id === 'string' && item.graph_id))
    && (item.revision === null || Number.isInteger(item.revision))
    && ['settlement', 'document', 'blueprint', 'candidate', 'plot', 'none'].includes(item.source)
    && ['aligned', 'review', 'stale', 'intentional', 'unknown'].includes(item.state)
    && (auto == null || (item.source !== 'candidate' && item.state !== 'intentional'
      && ['document', 'settlement', 'plot', 'blueprint'].includes(auto.before)
      && ['document', 'plot', 'blueprint'].includes(auto.after)
      && Array.isArray(auto.checked) && auto.checked.length > 0 && new Set(auto.checked).size === auto.checked.length
      && auto.checked.every(key => ['time', 'location', 'repetition'].includes(key))
      && Array.isArray(auto.flagged) && new Set(auto.flagged).size === auto.flagged.length
      && auto.flagged.every(key => auto.checked.includes(key))))
    && (item.settlement_stale === undefined || typeof item.settlement_stale === 'boolean')
    && (item.plan_issue_count === undefined || (Number.isInteger(item.plan_issue_count) && item.plan_issue_count >= 0))
    && (review === undefined || (review && typeof review.available === 'boolean'
      && ['unchecked', 'stale', 'issues', 'passed', 'waived'].includes(review.status)
      && Number.isInteger(review.count) && review.count >= 0))
    && (chat == null || (sessionId && chat.session_id === sessionId && typeof chat.turn_id === 'string'
      && chat.turn_id.trim() && ['current', 'stale'].includes(chat.status)))
    && typeof item.title === 'string' && typeof item.summary === 'string'
    && typeof item.can_plan === 'boolean' && typeof item.blocked_reason === 'string'
    && Array.isArray(item.scenes) && item.scenes.every(n => n && typeof n.id === 'string'
      && typeof n.title === 'string' && typeof n.summary === 'string')
    && Array.isArray(item.rows) && item.rows.every(r => r && typeof r.label === 'string'
      && typeof r.before === 'string' && typeof r.after === 'string')
    && Array.isArray(item.warnings) && item.warnings.every(w => typeof w === 'string');
}

export function isContent(raw: unknown): raw is PlotContent {
  const doc = raw as PlotContent | null;
  return !!doc && typeof doc.selected_route_id === 'string'
    && Array.isArray(doc.nodes) && doc.nodes.every(n => n && typeof n.id === 'string' && typeof n.title === 'string')
    && Array.isArray(doc.edges) && doc.edges.every(e => e && typeof e.id === 'string')
    && Array.isArray(doc.routes) && doc.routes.every(r => r && typeof r.id === 'string' && Array.isArray(r.node_ids));
}

export function plotApi(projectId: string, chapterId: string) {
  const invalid = (write = false) => new PlotError(write ? 'unknown' : 'refused', '操作记录与当前剧情图不符，请刷新核对。');

  async function request(endpoint: string, method = 'GET', body?: object, signal?: AbortSignal, sessionId?: string) {
    const query = new URLSearchParams({ project_id: projectId });
    if (!endpoint && method === 'GET') query.set('chapter_id', chapterId);
    if (sessionId !== undefined) query.set('session_id', sessionId);
    const url = '/api/story/plot-graphs' + endpoint + '?' + query;
    const result = await sendJson(method, url, body, signal);
    const write = method !== 'GET' && !endpoint.endsWith('preview');
    if (isTransportFailure(result)) {
      if (result.kind === 'unauthorized') throw new PlotError('refused', '请检查登录状态和编辑权限。');
      throw new PlotError(write ? 'unknown' : 'refused', '网络中断，无法核对剧情图。');
    }
    const { response, payload } = result;
    if (!response.ok) {
      const status = response.status;
      const message = responseMessage(payload);
      const kind = status === 409 ? 'conflict' : status === 404 ? 'missing'
        : write && (status >= 500 || status === 408) ? 'unknown' : 'refused';
      throw new PlotError(kind, message === 'http error' ? '剧情图请求未完成，请稍后核对。' : message);
    }
    if (!payload || typeof payload !== 'object') throw invalid(write);
    return payload as Record<string, unknown>;
  }

  function checked(payload: unknown, id?: string, write = false): PlotGraph {
    const g = payload as PlotGraph;
    if (g.project_id !== projectId || g.chapter_id !== chapterId || !g.id || (id && g.id !== id)
        || !Number.isInteger(g.revision) || !isContent(g) || !g.source
        || !Array.isArray(g.issues) || !Array.isArray(g.proposals)) throw invalid(write);
    return g;
  }

  function checkedAudit(payload: Record<string, unknown>, id: string, write = false) {
    const data = payload as unknown as PlotAudit;
    if (data.graph_id !== id || (payload.project_id && payload.project_id !== projectId)
        || (payload.chapter_id && payload.chapter_id !== chapterId)
        || typeof data.id !== 'string' || !auditStatuses.includes(data.status)
        || ![data.revision, data.round, data.total, data.completed].every(n => Number.isInteger(n) && n >= 0)
        || (data.timed_out_roles !== undefined && (!Array.isArray(data.timed_out_roles)
          || data.timed_out_roles.length > (data.status === 'timed_out' ? data.total - data.completed : 0)
          || new Set(data.timed_out_roles).size !== data.timed_out_roles.length
          || data.timed_out_roles.some(role => !['logic', 'continuity', 'pacing'].includes(role))))
        || data.completed > data.total || typeof data.message !== 'string' || !Array.isArray(data.issues)
        || data.issues.some(issue => !issue || typeof issue.node_id !== 'string'
          || !['logic', 'continuity', 'pacing'].includes(issue.role) || !['high', 'medium', 'low'].includes(issue.severity)
          || typeof issue.message !== 'string' || typeof issue.suggestion !== 'string'
          || (issue.patch != null && (typeof issue.patch !== 'object' || Array.isArray(issue.patch)
            || Object.entries(issue.patch).some(([key, value]) => !auditFields.some(k => k === key)
              || typeof value !== 'string' || value.length > 4096))))) throw invalid(write);
    return data;
  }

  return {
    async previewAlternatives(input: AlternativeRequest) {
      const data = await request('/alternatives/preview', 'POST', { ...input, chapter_id: chapterId });
      if (data.project_id !== projectId || data.chapter_id !== chapterId || !data.preview_hash
        || !Array.isArray(data.original) || !Array.isArray(data.routes) || data.routes.length !== input.branch_ids.length
        || data.routes.some(row => !row?.id || !Array.isArray(row.scenes))) throw invalid();
      return data as unknown as AlternativePreview;
    },
    async importAlternatives(input: AlternativeRequest, preview: AlternativePreview, operationId: string) {
      const graph = checked(await request('/alternatives', 'POST', {
        ...input, chapter_id: chapterId, preview_hash: preview.preview_hash, operation_id: operationId,
      }), preview.copy ? undefined : input.graph_ref?.graph_id, true);
      if (graph.revision !== (preview.copy ? 1 : (input.graph_ref?.revision ?? 0) + 1)
        || (preview.copy && graph.id === input.graph_ref?.graph_id)
        || (input.graph_ref && graph.selected_route_id !== input.graph_ref.route_id)
        || preview.routes.some(row => !graph.routes.some(r => r.id === row.id))) throw invalid(true);
      return graph;
    },
    async previewChapter(graphId: string, input: ChapterProjection) {
      const data = await request('/' + path(graphId) + '/chapter-preview', 'POST', { ...input, chapter_id: chapterId });
      if (data.project_id !== projectId || data.chapter_id !== chapterId || data.graph_id !== graphId
        || data.route_id !== input.route_id || data.revision !== input.expected_revision || data.mode !== input.mode
        || !data.preview_hash || !Array.isArray(data.before) || !Array.isArray(data.after)) throw invalid();
      return data as unknown as ChapterPreview;
    },
    async returnChapter(graphId: string, input: ChapterProjection, previewHash: string, operationId: string) {
      const data = await request('/' + path(graphId) + '/chapter-draft', 'POST', {
        ...input, chapter_id: chapterId, preview_hash: previewHash, operation_id: operationId,
      });
      if (data.project_id !== projectId || data.scope_key !== 'chapter:' + chapterId || data.status !== 'editing'
        || !data.draft_id || data.operation_id !== operationId || data.revision !== 1) throw invalid(true);
      return data;
    },
    async list(signal?: AbortSignal): Promise<PlotSummary[]> {
      const { items } = await request('', 'GET', undefined, signal);
      if (!Array.isArray(items) || items.some(row => !row?.id
        || (row.project_id && row.project_id !== projectId)
        || (row.chapter_id && row.chapter_id !== chapterId))) throw invalid();
      return items;
    },
    async read(id: string, signal?: AbortSignal) {
      return checked(await request('/' + path(id), 'GET', undefined, signal), id);
    },
    async audit(id: string, signal?: AbortSignal) {
      return checkedAudit(await request('/' + path(id) + '/audit', 'GET', undefined, signal), id);
    },
    async continuity(id: string, revision: number, sessionId: string | null = null, signal?: AbortSignal) {
      const data = await request('/' + path(id) + '/continuity', 'GET', undefined, signal, sessionId ?? '') as unknown as PlotContinuity;
      if (data.project_id !== projectId || data.chapter_id !== chapterId || data.graph_id !== id
          || data.revision !== revision || !validNeighbor(data.previous, chapterId, sessionId)
          || !validNeighbor(data.next, chapterId, sessionId)) throw invalid();
      return data;
    },
    async submitAudit(graph: PlotGraph, sessionId: string, operationId: string, action?: { cancelId: string } | { retryId: string }) {
      const cancelId = action && 'cancelId' in action ? action.cancelId : undefined;
      const endpoint = '/' + path(graph.id) + '/audit' + (cancelId ? '/cancel' : '');
      const data = await request(endpoint, 'POST', {
        session_id: sessionId, expected_revision: graph.revision, operation_id: operationId,
        ...(cancelId && { audit_id: cancelId }),
        ...(action && 'retryId' in action && { retry_audit_id: action.retryId }),
      });
      return checkedAudit(data, graph.id, true);
    },
    async history(id: string, signal?: AbortSignal): Promise<PlotRevision[]> {
      const { items } = await request('/' + path(id) + '/revisions', 'GET', undefined, signal);
      if (!Array.isArray(items)) throw invalid();
      return items;
    },
    async revision(id: string, rev: number, signal?: AbortSignal): Promise<PlotContent> {
      const result = await request('/' + path(id) + '/revisions/' + rev, 'GET', undefined, signal);
      if (!isContent(result) || (result.id && result.id !== id) || (result.revision && result.revision !== rev)
        || (result.project_id && result.project_id !== projectId)
        || (result.chapter_id && result.chapter_id !== chapterId)) throw invalid();
      return result;
    },
    async operation(operationId: string) {
      const receipt = await request('/operations/' + path(operationId));
      if (receipt.operation_id !== operationId || receipt.status !== 'succeeded'
        || typeof receipt.graph_id !== 'string' || typeof receipt.revision !== 'number') throw invalid();
      return { graphId: receipt.graph_id, revision: receipt.revision, kind: receipt.kind };
    },
    async create(operationId: string, input: CreatePlot) {
      const data = await request('', 'POST', { ...input, chapter_id: chapterId, operation_id: operationId });
      return checked(data, undefined, true);
    },
    async write(graph: PlotGraph, operationId: string, command: PlotCommand) {
      const { kind, ...values } = command;
      let endpoint = '/' + path(graph.id);
      if (kind === 'confirm' || kind === 'cancel') {
        endpoint += '/workflows/' + path(graph.workflow_id) + '/' + kind;
      } else if (kind === 'resolve' && 'proposal_id' in values) {
        endpoint += '/proposals/' + path(values.proposal_id) + '/resolve';
        Reflect.deleteProperty(values, 'proposal_id');
      }
      const data = await request(endpoint, kind === 'save' ? 'PATCH' : 'POST', {
        ...values, expected_revision: graph.revision, operation_id: operationId,
      });
      const next = checked(data, graph.id, true);
      if (next.revision < graph.revision || (kind === 'confirm' && !next.confirmation_id)) throw invalid(true);
      return next;
    },
  };
}

export type PlotApi = ReturnType<typeof plotApi>;
