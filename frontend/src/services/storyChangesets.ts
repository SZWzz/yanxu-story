export interface StoryChangesetAction {
  action_id: string;
  type: string;
  evidence?: unknown[];
  [key: string]: unknown;
}

export interface StoryChangesetProposal {
  id: string;
  kind: 'story_changeset';
  status: string;
  payload: {
    actions?: StoryChangesetAction[];
    chapter_source?: {
      chapter_id: string;
      revision_id: string;
      content_hash: string;
    };
    [key: string]: unknown;
  };
  before?: Record<string, unknown>;
  after?: Record<string, unknown>;
}

export interface StoryChangesetValidation {
  proposal_id: string;
  status: string;
  actions?: Array<{
    action_id?: string;
    type?: string;
    before?: unknown;
    after?: unknown;
    [key: string]: unknown;
  }>;
  diagnostics?: Array<{ code?: string; message?: string }>;
}

export type StoryChangesetReadResult<T> =
  | { kind: 'ok'; value: T }
  | { kind: 'unauthorized' }
  | { kind: 'not-found' }
  | { kind: 'refused'; code: string; message: string }
  | { kind: 'failed'; detail: string };

export type StoryChangesetWriteResult =
  | { kind: 'ok' }
  | { kind: 'unauthorized' }
  | { kind: 'not-found' }
  | { kind: 'refused'; code: string; message: string }
  | { kind: 'unknown-outcome'; detail: string };

function object(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function detailOf(payload: unknown): { code: string; message: string } {
  const body = object(payload);
  const detail = object(body?.detail);
  if (detail) {
    return {
      code: typeof detail.code === 'string' ? detail.code : 'request_refused',
      message: typeof detail.message === 'string' ? detail.message : '服务端拒绝了这项操作。',
    };
  }
  return {
    code: 'request_refused',
    message: typeof body?.detail === 'string' ? body.detail : '服务端拒绝了这项操作。',
  };
}

async function send(
  projectId: string,
  proposalId: string,
  method: 'GET' | 'POST' | 'PATCH',
  body?: unknown,
): Promise<{ response: Response; payload: unknown } | { kind: 'network' }> {
  const query = new URLSearchParams({ project_id: projectId });
  const suffix = method === 'POST' ? '/validate' : '';
  let response: Response;
  try {
    response = await fetch(
      `/api/story/proposals/${encodeURIComponent(proposalId)}${suffix}?${query.toString()}`,
      {
        method,
        credentials: 'same-origin',
        ...(body === undefined ? {} : {
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        }),
      },
    );
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'network' };
  }
  const payload = await response.json().catch(() => null);
  return { response, payload };
}

function readFailure(
  result: { response: Response; payload: unknown } | { kind: 'network' },
): StoryChangesetReadResult<never> | null {
  if ('kind' in result) return { kind: 'failed', detail: 'network' };
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.status === 404) return { kind: 'not-found' };
  if (!result.response.ok) {
    const detail = detailOf(result.payload);
    return { kind: 'refused', ...detail };
  }
  return null;
}

export async function fetchStoryChangesetProposal(
  projectId: string,
  proposalId: string,
): Promise<StoryChangesetReadResult<StoryChangesetProposal>> {
  const result = await send(projectId, proposalId, 'GET');
  const failure = readFailure(result);
  if (failure) return failure;
  if ('kind' in result) return { kind: 'failed', detail: 'network' };
  const proposal = object(result.payload);
  const payload = object(proposal?.payload);
  if (
    proposal?.id !== proposalId || proposal.kind !== 'story_changeset' ||
    typeof proposal.status !== 'string' || !payload
  ) {
    return { kind: 'failed', detail: 'malformed_story_changeset_proposal' };
  }
  return { kind: 'ok', value: proposal as unknown as StoryChangesetProposal };
}

export async function validateStoryChangesetProposal(
  projectId: string,
  proposalId: string,
): Promise<StoryChangesetReadResult<StoryChangesetValidation>> {
  const result = await send(projectId, proposalId, 'POST');
  const failure = readFailure(result);
  if (failure) return failure;
  if ('kind' in result) return { kind: 'failed', detail: 'network' };
  const validation = object(result.payload);
  if (
    validation?.proposal_id !== proposalId || typeof validation.status !== 'string' ||
    (validation.actions !== undefined && !Array.isArray(validation.actions))
  ) {
    return { kind: 'failed', detail: 'malformed_story_changeset_validation' };
  }
  return { kind: 'ok', value: validation as unknown as StoryChangesetValidation };
}

export async function resolveStoryChangesetProposal(
  projectId: string,
  proposalId: string,
  status: 'accepted' | 'rejected',
): Promise<StoryChangesetWriteResult> {
  const result = await send(projectId, proposalId, 'PATCH', { status });
  if ('kind' in result) return { kind: 'unknown-outcome', detail: 'network' };
  if (result.response.status === 401 || result.response.status === 403) return { kind: 'unauthorized' };
  if (result.response.status === 404) return { kind: 'not-found' };
  if (result.response.status >= 500) return { kind: 'unknown-outcome', detail: `http_${result.response.status}` };
  if (!result.response.ok) return { kind: 'refused', ...detailOf(result.payload) };
  return { kind: 'ok' };
}
