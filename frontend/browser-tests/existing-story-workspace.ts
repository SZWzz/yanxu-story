import { expect, type APIRequestContext } from '@playwright/test';

/** Existing-workspace regressions must not race first-run initialization in their temporary vault. */
export async function ensureExistingStoryWorkspace(request: APIRequestContext): Promise<void> {
  const project = (await (await request.get('/api/config')).json()).story.projectId;
  const catalog = await (await request.get('/api/story/projects')).json();
  if (catalog.projects.some((row: { id: string }) => row.id === project)) return;
  const implicit = catalog.unclaimed_projects.some((row: { id: string }) => row.id === project);
  const response = await request.post(implicit ? `/api/story/projects/${project}/claim` : '/api/story/projects', {
    data: { project_id: project, name: '故事档案界面验证' },
  });
  expect(response.ok()).toBe(true);
}
