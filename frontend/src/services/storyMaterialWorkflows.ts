export type StoryMaterialWorkflowKind = 'full_audit' | 'chapter_sync';
export type StoryMaterialWorkflowStatus = 'active' | 'needs_attention' | 'completed';
export type StoryMaterialWorkflowBatchStatus =
  | 'pending'
  | 'active'
  | 'awaiting_author'
  | 'completed'
  | 'skipped'
  | 'blocked';

export interface StoryMaterialWorkflowItem {
  record_type: string;
  record_id: string;
  label: string;
  revision: string;
}

export interface StoryMaterialWorkflowBatch {
  id: string;
  category: string;
  label: string;
  status: StoryMaterialWorkflowBatchStatus;
  note: string;
  item_count: number;
  phase?: string;
  instructions?: string;
  items?: StoryMaterialWorkflowItem[];
  candidate_proposal_ids?: string[];
  author_confirmed_no_changes?: boolean;
  readback?: {
    status: string;
    proposal_count: number;
    action_count: number;
    commit_ids: string[];
  } | null;
}

export interface StoryMaterialWorkflowSummary {
  id: string;
  project_id: string;
  kind: StoryMaterialWorkflowKind;
  status: StoryMaterialWorkflowStatus;
  title: string;
  scope: Record<string, unknown>;
  revision: number;
  created_at: string;
  updated_at: string;
  batch_count: number;
  inventory_count: number;
  counts: Record<StoryMaterialWorkflowBatchStatus, number>;
}

export interface StoryMaterialWorkflowRun extends StoryMaterialWorkflowSummary {
  batches: StoryMaterialWorkflowBatch[];
  recent_notes: Array<{
    batch_id: string;
    label: string;
    status: StoryMaterialWorkflowBatchStatus;
    note: string;
  }>;
}

type WorkflowResult<T> =
  | { kind: 'ok'; value: T }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

function endpoint(projectId: string, suffix = ''): string {
  const query = new URLSearchParams({ project_id: projectId });
  return `/api/story/material-maintenance-workflows${suffix}?${query.toString()}`;
}

async function request<T>(url: string, method = 'GET', body?: unknown): Promise<WorkflowResult<T>> {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const raw = (payload as { detail?: unknown } | null)?.detail;
    const code = typeof raw === 'string'
      ? raw
      : typeof raw === 'object' && raw !== null && 'code' in raw && typeof raw.code === 'string'
        ? raw.code
        : `http_${response.status}`;
    return { kind: 'failed', detail: code };
  }
  return { kind: 'ok', value: payload as T };
}

export async function listStoryMaterialWorkflows(projectId: string): Promise<WorkflowResult<StoryMaterialWorkflowSummary[]>> {
  const result = await request<{ workflows?: unknown }>(endpoint(projectId));
  if (result.kind !== 'ok') return result;
  if (!Array.isArray(result.value.workflows)) return { kind: 'failed', detail: 'malformed_workflow_list' };
  return { kind: 'ok', value: result.value.workflows as StoryMaterialWorkflowSummary[] };
}

export async function createStoryMaterialWorkflow(
  projectId: string,
  input: { kind: StoryMaterialWorkflowKind; chapter_id?: string; effective_position_id?: string },
): Promise<WorkflowResult<StoryMaterialWorkflowRun>> {
  const result = await request<StoryMaterialWorkflowRun>(endpoint(projectId), 'POST', input);
  if (result.kind !== 'ok') return result;
  if (typeof result.value?.id !== 'string' || !Array.isArray(result.value.batches)) {
    return { kind: 'failed', detail: 'malformed_workflow' };
  }
  return result;
}

export async function fetchStoryMaterialWorkflow(
  projectId: string,
  runId: string,
): Promise<WorkflowResult<StoryMaterialWorkflowRun>> {
  const result = await request<StoryMaterialWorkflowRun>(
    endpoint(projectId, `/${encodeURIComponent(runId)}`),
  );
  if (result.kind !== 'ok') return result;
  if (typeof result.value?.id !== 'string' || !Array.isArray(result.value.batches)) {
    return { kind: 'failed', detail: 'malformed_workflow' };
  }
  return result;
}

export async function fetchStoryMaterialWorkflowBatch(
  projectId: string,
  runId: string,
  batchId: string,
): Promise<WorkflowResult<StoryMaterialWorkflowBatch>> {
  const result = await request<StoryMaterialWorkflowBatch>(
    endpoint(projectId, `/${encodeURIComponent(runId)}/batches/${encodeURIComponent(batchId)}`),
  );
  if (result.kind !== 'ok') return result;
  if (typeof result.value?.id !== 'string' || !Array.isArray(result.value.items)) {
    return { kind: 'failed', detail: 'malformed_workflow_batch' };
  }
  return result;
}

export async function updateStoryMaterialWorkflowBatch(
  projectId: string,
  runId: string,
  batchId: string,
  input: {
    expected_revision: number;
    status: StoryMaterialWorkflowBatchStatus;
    note?: string;
    author_confirmed_no_changes?: boolean;
  },
): Promise<WorkflowResult<StoryMaterialWorkflowRun>> {
  const result = await request<StoryMaterialWorkflowRun>(
    endpoint(projectId, `/${encodeURIComponent(runId)}/batches/${encodeURIComponent(batchId)}`),
    'PATCH',
    input,
  );
  if (result.kind !== 'ok') return result;
  if (typeof result.value?.id !== 'string' || !Array.isArray(result.value.batches)) {
    return { kind: 'failed', detail: 'malformed_workflow' };
  }
  return result;
}
