export type CreateBackupResult =
  | { kind: 'ok'; path: string; projectId: string }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export interface ProjectBackupItem {
  filename: string;
  path: string;
  sizeBytes: number;
  createdAt: string;
  projectMatch: boolean;
}

export type ListBackupsResult =
  | { kind: 'ok'; backups: ProjectBackupItem[] }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export type RestoreBackupResult =
  | {
      kind: 'ok';
      targetPath: string;
      restoredProjectId: string;
      name: string;
      path: string;
    }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

function detailFrom(payload: unknown, fallback: string): string {
  const raw = (payload as { detail?: unknown } | null)?.detail;
  if (typeof raw === 'string' && raw.trim()) return raw;
  if (raw && typeof raw === 'object' && typeof (raw as { message?: unknown }).message === 'string') {
    return (raw as { message: string }).message;
  }
  return fallback;
}

export function buildBackupFilename(projectId: string, now = new Date()): string {
  const safeId = projectId.replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'project';
  const pad = (n: number) => String(n).padStart(2, '0');
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  return `${safeId}-${stamp}.zip`;
}

export async function createProjectBackup(
  projectId: string,
  destinationPath?: string | null,
): Promise<CreateBackupResult> {
  const query = `?project_id=${encodeURIComponent(projectId)}`;
  let response: Response;
  try {
    response = await fetch(`/api/story/backups${query}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ path: destinationPath ?? null }),
    });
  } catch {
    return { kind: 'failed', detail: '网络不可用，无法创建备份。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    return { kind: 'failed', detail: detailFrom(payload, '创建备份失败。') };
  }
  const body = payload as { path?: unknown; project_id?: unknown } | null;
  if (!body || typeof body.path !== 'string') {
    return { kind: 'failed', detail: '备份响应格式不正确。' };
  }
  return {
    kind: 'ok',
    path: body.path,
    projectId: typeof body.project_id === 'string' ? body.project_id : projectId,
  };
}

export async function fetchProjectBackups(projectId: string): Promise<ListBackupsResult> {
  const query = `?project_id=${encodeURIComponent(projectId)}`;
  let response: Response;
  try {
    response = await fetch(`/api/story/backups${query}`, {
      method: 'GET',
      credentials: 'same-origin',
    });
  } catch {
    return { kind: 'failed', detail: '网络不可用，无法读取备份列表。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    return { kind: 'failed', detail: detailFrom(payload, '读取备份列表失败。') };
  }
  const raw = (payload as { backups?: unknown } | null)?.backups;
  if (!Array.isArray(raw)) return { kind: 'ok', backups: [] };
  const backups: ProjectBackupItem[] = raw.flatMap((entry) => {
    if (!entry || typeof entry !== 'object') return [];
    const item = entry as Record<string, unknown>;
    if (typeof item.path !== 'string' || typeof item.filename !== 'string') return [];
    return [{
      filename: item.filename,
      path: item.path,
      sizeBytes: typeof item.size_bytes === 'number' ? item.size_bytes : 0,
      createdAt: typeof item.created_at === 'string' ? item.created_at : '',
      projectMatch: item.project_match !== false,
    }];
  });
  return { kind: 'ok', backups };
}

export async function restoreProjectBackup(
  projectId: string,
  path: string,
  targetName: string,
): Promise<RestoreBackupResult> {
  const query = `?project_id=${encodeURIComponent(projectId)}`;
  let response: Response;
  try {
    response = await fetch(`/api/story/backups/restore${query}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ path, target_name: targetName }),
    });
  } catch {
    return { kind: 'failed', detail: '网络不可用，无法恢复备份。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    return { kind: 'failed', detail: detailFrom(payload, '恢复备份失败。') };
  }
  const body = payload as {
    target?: unknown;
    path?: unknown;
    restored_path?: unknown;
    restored_project_id?: unknown;
    project_id?: unknown;
    name?: unknown;
  } | null;
  const targetPath = typeof body?.restored_path === 'string'
    ? body.restored_path
    : typeof body?.path === 'string'
      ? body.path
      : typeof body?.target === 'string'
        ? body.target
        : targetName;
  const restoredProjectId = typeof body?.restored_project_id === 'string'
    ? body.restored_project_id
    : typeof body?.project_id === 'string'
      ? body.project_id
      : '';
  const name = typeof body?.name === 'string' && body.name.trim() ? body.name.trim() : targetName;
  return { kind: 'ok', targetPath, restoredProjectId, name, path: targetPath };
}

export function backupDownloadUrl(projectId: string, filename: string): string {
  const params = new URLSearchParams({ project_id: projectId, filename });
  return `/api/projects/backups/download?${params.toString()}`;
}

export async function importProjectBackup(
  projectId: string,
  file: File,
  targetName?: string,
): Promise<RestoreBackupResult> {
  const params = new URLSearchParams({ project_id: projectId });
  const form = new FormData();
  form.append('file', file);
  if (targetName && targetName.trim()) form.append('target_name', targetName.trim());
  let response: Response;
  try {
    response = await fetch(`/api/projects/backups/import?${params.toString()}`, {
      method: 'POST',
      credentials: 'same-origin',
      body: form,
    });
  } catch {
    return { kind: 'failed', detail: '网络不可用，无法导入备份。' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    return { kind: 'failed', detail: detailFrom(payload, '导入备份失败。') };
  }
  const body = payload as {
    path?: unknown;
    target_path?: unknown;
    restored_project_id?: unknown;
    project_id?: unknown;
    name?: unknown;
  } | null;
  const path = typeof body?.path === 'string'
    ? body.path
    : typeof body?.target_path === 'string'
      ? body.target_path
      : '';
  const restoredProjectId = typeof body?.restored_project_id === 'string'
    ? body.restored_project_id
    : typeof body?.project_id === 'string'
      ? body.project_id
      : '';
  const name = typeof body?.name === 'string' && body.name.trim() ? body.name.trim() : file.name.replace(/\.zip$/i, '');
  return { kind: 'ok', targetPath: path, restoredProjectId, name, path };
}
