import { fetchProjectCatalog, invalidateProjectCatalog, type ProjectSummary } from '../../services/projects';

/** After a lost acknowledgement, read from the server without repeating the write. */
export async function checkProjectWrite(
  projectId: string,
  name: string,
  description: string,
  workspaceRoot?: string | null,
): Promise<{ kind: 'found'; project: ProjectSummary } | { kind: 'missing' | 'unknown'; detail: string }> {
  invalidateProjectCatalog();
  const result = await fetchProjectCatalog().catch(() => null);
  if (result?.kind !== 'ok' || (workspaceRoot && result.catalog.workspaceRoot !== workspaceRoot)) {
    return { kind: 'unknown', detail: '暂时无法核对当前工作区的作品列表，请重试。' };
  }
  const saved = result.catalog.projects.find(row => row.id === projectId && !row.isImplicit);
  if (!saved) return { kind: 'missing', detail: '尚未找到刚才的作品。填写的内容已保留，请核对后再保存。' };
  if (saved.name !== name.trim() || saved.description !== description.trim()) {
    return { kind: 'unknown', detail: '该作品的名称或简介与刚才填写的不同，请在项目列表中核对。' };
  }
  return { kind: 'found', project: saved };
}
