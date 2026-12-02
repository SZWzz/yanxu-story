export interface ProjectReadiness {
  project_id: string;
  scope: string;
  exists: boolean;
  is_implicit: boolean;
  name: string;
  eligible: boolean;
  saved_chapter_path: string | null;
  saved_chapter_id?: string | null;
}

export async function fetchReadiness(projectId: string, signal?: AbortSignal): Promise<ProjectReadiness> {
  const response = await fetch(`/api/story/projects/${encodeURIComponent(projectId)}/onboarding`, { credentials: 'same-origin', signal });
  if (!response.ok) throw new Error(response.status === 401 || response.status === 403 ? '需要登录后读取作品状态。' : '作品状态暂时无法读取，请重试。');
  const body = await response.json() as ProjectReadiness;
  if (body.project_id !== projectId || typeof body.scope !== 'string' || !body.scope
    || typeof body.eligible !== 'boolean' || typeof body.exists !== 'boolean'
    || typeof body.is_implicit !== 'boolean' || typeof body.name !== 'string'
    || !(body.saved_chapter_path === null || typeof body.saved_chapter_path === 'string')) throw new Error('作品状态暂时无法确认，请重试。');
  return body;
}
