export interface StoryProfileRecord<TProfile> {
  entity_id: string;
  profile: TProfile;
  revision_id: string;
}

export type StoryProfileReadResult<TProfile> =
  | { kind: 'ok'; profile: StoryProfileRecord<TProfile> }
  | { kind: 'not-found' }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export type StoryProfileWriteResult<TProfile> =
  | Extract<StoryProfileReadResult<TProfile>, { kind: 'ok' | 'not-found' | 'unauthorized' }>
  | { kind: 'refused'; message: string; code?: string }
  | { kind: 'unknown-outcome'; detail: string }
  | { kind: 'failed'; detail: string };

type ProfileParser<TProfile> = (payload: unknown) => StoryProfileRecord<TProfile> | null;

function profileUrl(projectId: string, entityId: string, profilePath: string): string {
  return `/api/story/entities/${encodeURIComponent(entityId)}/${profilePath}?project_id=${encodeURIComponent(projectId)}`;
}

function detailOf(payload: unknown): { message: string; code?: string } {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return { message: detail };
  if (typeof detail !== 'object' || detail === null) return { message: 'http error' };
  const typed = detail as { message?: unknown; code?: unknown };
  return {
    message: typeof typed.message === 'string' ? typed.message : 'http error',
    code: typeof typed.code === 'string' ? typed.code : undefined,
  };
}

async function request(method: 'GET' | 'PATCH', url: string, body?: unknown): Promise<Response | { transport: 'failed' }> {
  try {
    return await fetch(url, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { transport: 'failed' };
  }
}

export async function fetchStoryProfile<TProfile>(
  projectId: string,
  entityId: string,
  profilePath: string,
  parse: ProfileParser<TProfile>,
  invalidResponseDetail: string,
): Promise<StoryProfileReadResult<TProfile>> {
  const response = await request('GET', profileUrl(projectId, entityId, profilePath));
  if ('transport' in response) return { kind: 'failed', detail: 'network' };
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 404) return { kind: 'not-found' };
  if (!response.ok) return { kind: 'failed', detail: `http_${response.status}` };
  const payload: unknown = await response.json().catch(() => null);
  const profile = parse(payload);
  return profile ? { kind: 'ok', profile } : { kind: 'failed', detail: invalidResponseDetail };
}

export async function patchStoryProfile<TProfile>(
  projectId: string,
  entityId: string,
  profilePath: string,
  profile: TProfile,
  expectedRevisionId: string,
  parse: ProfileParser<TProfile>,
): Promise<StoryProfileWriteResult<TProfile>> {
  const response = await request('PATCH', profileUrl(projectId, entityId, profilePath), {
    profile,
    expected_revision_id: expectedRevisionId,
  });
  if ('transport' in response) return { kind: 'unknown-outcome', detail: 'network' };
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 404) return { kind: 'not-found' };
  const payload: unknown = await response.json().catch(() => null);
  if (response.status === 400 || response.status === 409) {
    return { kind: 'refused', ...detailOf(payload) };
  }
  if (response.status >= 500) return { kind: 'unknown-outcome', detail: `http_${response.status}` };
  if (!response.ok) return { kind: 'failed', detail: `http_${response.status}` };
  const saved = parse(payload);
  return saved ? { kind: 'ok', profile: saved } : { kind: 'unknown-outcome', detail: 'malformed_success_response' };
}
