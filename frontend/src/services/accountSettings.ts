/**
 * The account's settings, as the local engine reports and stores them.
 *
 * Two rules shape this module:
 *
 * 1. **No key ever travels.** The engine only accepts an explicit allow-list of
 *    non-secret fields, and this client builds the payload from that same list — a stray
 *    property in the form state cannot become part of the request.
 * 2. **Sync state is explicit.** `synced` / `pending` / `conflict` / `unsupported` are
 *    different answers; the UI must not render "saved" for a change that never left the
 *    machine.
 */

export type AccountSettingsState =
  | 'synced'
  | 'pending'
  | 'conflict'
  | 'unsupported'
  | 'local_only'
  | 'signed_out';

/** Form-shaped values; numbers stay strings while the author is editing. */
export interface AccountSettingsValues {
  provider: string;
  baseUrl: string;
  model: string;
  timeoutSeconds: string;
  contextWindow: string;
  maxOutputTokens: string;
  reasoningEffort: string;
}

export interface AccountSettingsSnapshot {
  state: AccountSettingsState;
  account: string;
  revision: number;
  pending: boolean;
  detail: string;
  values: AccountSettingsValues;
}

export interface VaultOwnerSnapshot {
  bound: boolean;
  userId: string;
  boundAt: string;
  source: string;
}

export type AccountSettingsResult =
  | { kind: 'ok'; snapshot: AccountSettingsSnapshot }
  | { kind: 'unauthorized' }
  | { kind: 'refused'; code: string }
  | { kind: 'unreachable'; detail: string };

const STATES: AccountSettingsState[] = [
  'synced',
  'pending',
  'conflict',
  'unsupported',
  'local_only',
  'signed_out',
];

export const EMPTY_ACCOUNT_SETTINGS: AccountSettingsValues = {
  provider: '',
  baseUrl: '',
  model: '',
  timeoutSeconds: '',
  contextWindow: '',
  maxOutputTokens: '',
  reasoningEffort: '',
};

const WIRE_KEYS = {
  provider: 'model.provider',
  baseUrl: 'model.base_url',
  model: 'model.model',
  timeoutSeconds: 'model.timeout_seconds',
  contextWindow: 'model.context_window',
  maxOutputTokens: 'model.max_output_tokens',
  reasoningEffort: 'model.reasoning_effort',
} as const;

/** Convert a form draft into the only payload the engine will ever accept. */
export function toWire(values: Partial<AccountSettingsValues>): Record<string, string | number> {
  const wire: Record<string, string | number> = {};
  for (const field of Object.keys(WIRE_KEYS) as (keyof typeof WIRE_KEYS)[]) {
    const raw = values[field];
    if (raw === undefined) continue;
    const key = WIRE_KEYS[field];
    if (field === 'timeoutSeconds' || field === 'contextWindow' || field === 'maxOutputTokens') {
      const text = String(raw).trim();
      if (!text) continue;
      const number = Number(text);
      if (!Number.isFinite(number) || number < 0) continue;
      wire[key] = Math.round(number);
      continue;
    }
    const text = String(raw).trim();
    if (text) wire[key] = text;
  }
  return wire;
}

function fromWire(settings: Record<string, unknown>): AccountSettingsValues {
  const text = (key: string): string => {
    const value = settings[key];
    return typeof value === 'string' ? value : typeof value === 'number' ? String(value) : '';
  };
  return {
    provider: text(WIRE_KEYS.provider),
    baseUrl: text(WIRE_KEYS.baseUrl),
    model: text(WIRE_KEYS.model),
    timeoutSeconds: text(WIRE_KEYS.timeoutSeconds),
    contextWindow: text(WIRE_KEYS.contextWindow),
    maxOutputTokens: text(WIRE_KEYS.maxOutputTokens),
    reasoningEffort: text(WIRE_KEYS.reasoningEffort),
  };
}

function parseSnapshot(body: unknown): AccountSettingsSnapshot | null {
  if (!body || typeof body !== 'object') return null;
  const payload = body as Record<string, unknown>;
  const state = typeof payload.state === 'string' ? payload.state : '';
  if (!STATES.includes(state as AccountSettingsState)) return null;
  const settings =
    payload.settings && typeof payload.settings === 'object'
      ? (payload.settings as Record<string, unknown>)
      : {};
  return {
    state: state as AccountSettingsState,
    account: typeof payload.account === 'string' ? payload.account : '',
    revision: typeof payload.revision === 'number' ? payload.revision : 0,
    pending: payload.pending === true,
    detail: typeof payload.detail === 'string' ? payload.detail : '',
    values: fromWire(settings),
  };
}

async function request(
  method: 'GET' | 'PUT' | 'POST',
  path: string,
  body?: unknown,
): Promise<AccountSettingsResult> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? { accept: 'application/json' } : { accept: 'application/json', 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    return { kind: 'unreachable', detail: (error as Error)?.message || 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  const payload: unknown = await response.json().catch(() => null);
  if (response.status === 422) {
    const code =
      (payload as { detail?: { code?: string } })?.detail?.code ?? 'invalid_account_setting';
    return { kind: 'refused', code };
  }
  if (!response.ok) return { kind: 'unreachable', detail: `http ${response.status}` };
  const snapshot = parseSnapshot(payload);
  if (!snapshot) return { kind: 'unreachable', detail: 'malformed settings payload' };
  return { kind: 'ok', snapshot };
}

export function fetchAccountSettings(): Promise<AccountSettingsResult> {
  return request('GET', '/api/auth/identity/settings');
}

export function saveAccountSettings(values: Partial<AccountSettingsValues>): Promise<AccountSettingsResult> {
  return request('PUT', '/api/auth/identity/settings', { settings: toWire(values) });
}

export function syncAccountSettings(): Promise<AccountSettingsResult> {
  return request('POST', '/api/auth/identity/settings/sync', {});
}

export function resolveSettingsConflict(choice: 'local' | 'remote'): Promise<AccountSettingsResult> {
  return request('POST', '/api/auth/identity/settings/resolve', { choice });
}

/** Which account owns this workspace. Readable only; rebinding stays a local CLI step. */
export async function fetchVaultOwner(): Promise<VaultOwnerSnapshot | null> {
  try {
    const response = await fetch('/api/auth/identity/vault', {
      credentials: 'same-origin',
      headers: { accept: 'application/json' },
    });
    if (!response.ok) return null;
    const payload: unknown = await response.json().catch(() => null);
    if (!payload || typeof payload !== 'object') return null;
    const body = payload as Record<string, unknown>;
    return {
      bound: body.bound === true,
      userId: typeof body.user_id === 'string' ? body.user_id : '',
      boundAt: typeof body.bound_at === 'string' ? body.bound_at : '',
      source: typeof body.source === 'string' ? body.source : '',
    };
  } catch {
    return null;
  }
}
