type Unconfirmed = { kind: 'unconfirmed'; detail: string };

export type CreateBackupResult =
  | Unconfirmed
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
  | Unconfirmed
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

function unconfirmed(action: '备份' | '恢复' | '导入'): Unconfirmed {
  const where = action === '备份' ? '备份列表' : '项目列表';
  return { kind: 'unconfirmed', detail: `无法确认${action}结果。请先刷新${where}核对，避免重复操作。` };
}

function archiveName(path: unknown): string {
  if (typeof path !== 'string') return '';
  const name = path.split(/[\\/]/).pop() ?? '';
  return /^.+\.zip$/i.test(name) ? name : '';
}

export async function createProjectBackup(projectId: string): Promise<CreateBackupResult> {
  let response: Response;
  try {
    response = await fetch(`/api/story/backups?project_id=${encodeURIComponent(projectId)}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'content-type': 'application/json' },
      // Let the server allocate a distinct snapshot in its own workspace.
      body: JSON.stringify({ path: null }),
    });
  } catch {
    return unconfirmed('备份');
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status >= 500) return unconfirmed('备份');
  const body = await response.json().catch(() => null);
  if (!response.ok) return { kind: 'failed', detail: detailFrom(body, '创建备份失败。') };
  if (body?.project_id !== projectId || !archiveName(body.path)) return unconfirmed('备份');
  return { kind: 'ok', path: body.path, projectId };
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
  const body = payload as { project_id?: unknown; backups?: unknown } | null;
  const invalid = { kind: 'failed', detail: '无法核对工作区的备份列表，请刷新列表。' } as const;
  if (body?.project_id !== projectId || !Array.isArray(body.backups)) return invalid;
  const backups: ProjectBackupItem[] = [];
  for (const item of body.backups) {
    if (!item?.filename || archiveName(item.path) !== item.filename
        || typeof item.project_match !== 'boolean' || !Number.isSafeInteger(item.size_bytes)
        || item.size_bytes < 0 || typeof item.created_at !== 'string'
        || !Number.isFinite(Date.parse(item.created_at))) return invalid;
    backups.push({
      filename: item.filename,
      path: item.path,
      sizeBytes: item.size_bytes,
      createdAt: item.created_at,
      projectMatch: item.project_match,
    });
  }
  return { kind: 'ok', backups };
}

async function writeCopy(
  projectId: string,
  action: '导入' | '恢复',
  endpoint: string,
  body: FormData | string,
): Promise<RestoreBackupResult> {
  let response: Response;
  try {
    response = await fetch(`${endpoint}?project_id=${encodeURIComponent(projectId)}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: typeof body === 'string' ? { 'content-type': 'application/json' } : undefined,
      body,
    });
  } catch {
    return unconfirmed(action);
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status >= 500) return unconfirmed(action);
  const receipt = await response.json().catch(() => null);
  if (!response.ok) return { kind: 'failed', detail: detailFrom(receipt, `${action}备份失败。`) };
  const id = receipt?.restored_project_id;
  const path = receipt?.path ?? receipt?.target_path;
  const name = receipt?.name;
  if (typeof id !== 'string' || !id.trim() || id !== id.trim() || id === projectId
      || receipt.project_id !== id || typeof path !== 'string' || !path.trim()
      || (receipt.target_path !== undefined && receipt.target_path !== path)
      || typeof name !== 'string' || !name.trim()) return unconfirmed(action);
  return { kind: 'ok', restoredProjectId: id, name: name.trim(), path, targetPath: path };
}

export function restoreProjectBackup(projectId: string, path: string, targetName: string) {
  return writeCopy(projectId, '恢复', '/api/story/backups/restore', JSON.stringify({ path, target_name: targetName }));
}

export function backupDownloadUrl(projectId: string, filename: string): string {
  const params = new URLSearchParams({ project_id: projectId, filename });
  return `/api/projects/backups/download?${params.toString()}`;
}

export function importProjectBackup(projectId: string, file: File, targetName?: string) {
  const form = new FormData();
  form.append('file', file);
  if (targetName?.trim()) form.append('target_name', targetName.trim());
  return writeCopy(projectId, '导入', '/api/projects/backups/import', form);
}
