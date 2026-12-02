/**
 * The account-service state as the local engine reports it.
 *
 * The engine is the only process that talks to the NAS, so this is a same-origin call.
 * `offline` must stay distinguishable from `unauthorized`: one means "keep writing,
 * we'll reconnect", the other means "your session is gone, sign in again".
 */

export type IdentityStatus =
  | 'ok'
  | 'offline'
  | 'unauthorized'
  | 'signed_out'
  | 'not_configured';

export interface IdentityUser {
  user_id: string;
  email: string;
  display_name: string;
  status: string;
}

export interface IdentitySnapshot {
  status: IdentityStatus;
  user: IdentityUser | null;
}

export type IdentityProbe =
  | { kind: 'ok'; snapshot: IdentitySnapshot }
  | { kind: 'unauthorized' }
  | { kind: 'unreachable'; detail: string };

/** Never fabricates a session: every failure branch stays distinct. */
export async function fetchIdentityStatus(signal?: AbortSignal): Promise<IdentityProbe> {
  let response: Response;
  try {
    response = await fetch('/api/auth/identity/status', {
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
      signal,
    });
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') throw error;
    return { kind: 'unreachable', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (!response.ok) return { kind: 'unreachable', detail: `http ${response.status}` };
  const body: unknown = await response.json().catch(() => null);
  if (!isSnapshot(body)) return { kind: 'unreachable', detail: 'malformed identity payload' };
  return { kind: 'ok', snapshot: body };
}

function isSnapshot(value: unknown): value is IdentitySnapshot {
  if (typeof value !== 'object' || value === null) return false;
  const candidate = value as Partial<IdentitySnapshot>;
  return (
    typeof candidate.status === 'string' &&
    ['ok', 'offline', 'unauthorized', 'signed_out', 'not_configured'].includes(candidate.status)
  );
}
