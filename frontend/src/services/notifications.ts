import { responseErrorDetail, sendJson } from './httpClient';

export type NotificationTone = 'info' | 'success' | 'warning' | 'error';

export interface NotificationTarget {
  section?: string;
  taskId?: string;
  turnId?: string;
  tab?: string;
  proposalId?: string;
  proposalKind?: string;
  [key: string]: unknown;
}

export interface NotificationItem {
  id: string;
  project_id: string;
  kind: string;
  title: string;
  body: string;
  tone: NotificationTone;
  target: NotificationTarget;
  created_at: string;
  read_at: string | null;
  read: boolean;
}

export type NotificationsResult =
  | {
      kind: 'ok';
      notifications: NotificationItem[];
      unreadCount: number;
      nextCursor: string | null;
      hasMore: boolean;
    }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

export type NotificationMutationResult =
  | { kind: 'ok' }
  | { kind: 'unauthorized' }
  | { kind: 'failed'; detail: string };

function notificationOf(value: unknown): NotificationItem | null {
  const row = value as Record<string, unknown> | null;
  if (!row || typeof row.id !== 'string' || typeof row.title !== 'string') return null;
  const target = row.target && typeof row.target === 'object' && !Array.isArray(row.target)
    ? (row.target as NotificationTarget)
    : {};
  const tone = row.tone === 'success' || row.tone === 'warning' || row.tone === 'error'
    ? row.tone
    : 'info';
  return {
    id: row.id,
    project_id: typeof row.project_id === 'string' ? row.project_id : '',
    kind: typeof row.kind === 'string' ? row.kind : '',
    title: row.title,
    body: typeof row.body === 'string' ? row.body : '',
    tone,
    target,
    created_at: typeof row.created_at === 'string' ? row.created_at : '',
    read_at: typeof row.read_at === 'string' ? row.read_at : null,
    read: row.read === true,
  };
}

function mutationResult(sent: Awaited<ReturnType<typeof sendJson>>): NotificationMutationResult {
  if ('kind' in sent) return sent;
  if (!sent.response.ok) {
    return { kind: 'failed', detail: responseErrorDetail(sent.payload, `HTTP ${sent.response.status}`) };
  }
  return { kind: 'ok' };
}

export async function fetchNotifications(
  projectId: string,
  options: { limit?: number; cursor?: string | null; unreadOnly?: boolean } = {},
): Promise<NotificationsResult> {
  const params = new URLSearchParams({ limit: String(options.limit ?? 50) });
  if (options.cursor) params.set('cursor', options.cursor);
  if (options.unreadOnly) params.set('unread_only', 'true');
  const sent = await sendJson(
    'GET',
    `/api/projects/${encodeURIComponent(projectId)}/notifications?${params.toString()}`,
  );
  if ('kind' in sent) return sent;
  if (!sent.response.ok) {
    return { kind: 'failed', detail: responseErrorDetail(sent.payload, `HTTP ${sent.response.status}`) };
  }
  const body = sent.payload as {
    notifications?: unknown;
    unread_count?: unknown;
    next_cursor?: unknown;
    has_more?: unknown;
  } | null;
  if (!Array.isArray(body?.notifications)) {
    return { kind: 'failed', detail: 'malformed notification list' };
  }
  const rows = body.notifications.map(notificationOf);
  if (rows.some(row => row === null)) {
    return { kind: 'failed', detail: 'malformed notification row' };
  }
  return {
    kind: 'ok',
    notifications: rows as NotificationItem[],
    unreadCount: typeof body.unread_count === 'number' ? body.unread_count : 0,
    nextCursor: typeof body.next_cursor === 'string' ? body.next_cursor : null,
    hasMore: body.has_more === true,
  };
}

export async function markNotificationRead(
  projectId: string,
  notificationId: string,
): Promise<NotificationMutationResult> {
  return mutationResult(await sendJson(
    'POST',
    `/api/projects/${encodeURIComponent(projectId)}/notifications/${encodeURIComponent(notificationId)}/read`,
  ));
}

export async function markAllNotificationsRead(projectId: string): Promise<NotificationMutationResult> {
  return mutationResult(await sendJson(
    'POST',
    `/api/projects/${encodeURIComponent(projectId)}/notifications/read-all`,
  ));
}

export async function dismissNotification(
  projectId: string,
  notificationId: string,
): Promise<NotificationMutationResult> {
  return mutationResult(await sendJson(
    'DELETE',
    `/api/projects/${encodeURIComponent(projectId)}/notifications/${encodeURIComponent(notificationId)}`,
  ));
}
