import type { McpServerDraft, McpServerSummary } from './mcpSettings';

function textList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === 'string');
}

function dictionary(value: unknown, type: 'string' | 'boolean' | 'number') {
  return !!value && typeof value === 'object' && !Array.isArray(value)
    && Object.values(value).every(item => typeof item === type);
}

function revision(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0;
}

// These fields are edited as a whole. Inferring defaults from an incomplete read could erase real settings.
export function serverOf(raw: unknown): McpServerSummary | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const {
    server_id, display_name, transport, protocol, enabled, revision: version, store_revision,
    command, args, cwd, env, secret_env, inherit_default_environment,
    url, secret_headers, allow_loopback_http, limits, secret_present,
  } = raw as Partial<McpServerSummary>;

  if (typeof server_id !== 'string' || !server_id.trim() || typeof display_name !== 'string' || !display_name.trim()
    || typeof protocol !== 'string' || !protocol.trim() || typeof enabled !== 'boolean'
    || !revision(version) || !revision(store_revision)
    || (transport !== 'streamable_http' && transport !== 'stdio')
    || (command !== null && typeof command !== 'string') || (cwd !== null && typeof cwd !== 'string')
    || (url !== null && typeof url !== 'string')
    || (transport === 'stdio' ? !command?.trim() : !url?.trim())
    || !textList(args) || !textList(secret_env) || !textList(secret_headers)
    || typeof inherit_default_environment !== 'boolean' || typeof allow_loopback_http !== 'boolean'
    || !env || !dictionary(env, 'string') || !limits || !dictionary(limits, 'number')
    || !secret_present || !dictionary(secret_present, 'boolean')) return null;
  return {
    server_id, display_name, transport, protocol, enabled, revision: version, store_revision,
    command, args, cwd, env, secret_env, inherit_default_environment,
    url, secret_headers, allow_loopback_http, limits, secret_present,
  };
}

function sameList(first: string[], second?: string[]) {
  return second === undefined || (first.length === second.length && first.every((value, i) => value === second[i]));
}

export function matchesServer(saved: McpServerSummary, draft: McpServerDraft) {
  if (saved.server_id !== draft.server_id.trim() || saved.transport !== draft.transport
    || saved.display_name !== (draft.display_name.trim() || draft.server_id.trim())
    || saved.enabled !== draft.enabled || saved.protocol !== draft.protocol) return false;
  if (draft.transport === 'streamable_http') {
    return saved.url === draft.url?.trim() && sameList(saved.secret_headers, draft.secret_headers)
      && (draft.allow_loopback_http === undefined || draft.allow_loopback_http === saved.allow_loopback_http);
  }
  return saved.command === draft.command?.trim() && sameList(saved.args, draft.args)
    && (draft.cwd === undefined || saved.cwd === (draft.cwd?.trim() || null))
    && sameList(saved.secret_env, draft.secret_env)
    && (draft.inherit_default_environment === undefined || draft.inherit_default_environment === saved.inherit_default_environment)
    && (!draft.env || (Object.keys(draft.env).length === Object.keys(saved.env).length
      && Object.entries(draft.env).every(([name, value]) => saved.env[name] === value)));
}
