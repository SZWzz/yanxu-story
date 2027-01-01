import type { McpToolBinding, McpVerification, ProjectMcpGrant } from './mcpSettings';

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function named(value: unknown): value is string {
  return typeof value === 'string' && !!value.trim();
}

function verification(value: unknown): value is McpVerification {
  if (!record(value) || !named(value.remote_name) || !record(value.arguments) || !record(value.applied_when)) return false;
  const when = value.applied_when;
  if (('equals' in when) === ('at_least' in when) || ('field' in when && !named(when.field))) return false;
  if ('at_least' in when && !Number.isFinite(when.at_least)) return false;
  return Object.entries(value.arguments).every(([key, arg]) =>
    named(key) && record(arg) && Object.keys(arg).length === 1
      && (named(arg.from_argument) || 'literal' in arg));
}

function binding(value: unknown): value is McpToolBinding {
  if (!record(value) || !named(value.remote_name) || !named(value.policy_revision)) return false;
  const effects = value.effects;
  return (value.execution_mode === 'parallel' || value.execution_mode === 'sequential')
    && Array.isArray(effects) && effects.length > 0 && new Set(effects).size === effects.length
    && effects.every(effect => effect === 'read' || effect === 'write' || effect === 'propose')
    && (value.verification === undefined || (verification(value.verification)
      && value.verification.remote_name !== value.remote_name
      && (effects.includes('write') || effects.includes('propose'))));
}

function grant(value: unknown): value is ProjectMcpGrant {
  return record(value) && named(value.server_id) && named(value.policy_revision)
    && typeof value.revision === 'number' && Number.isSafeInteger(value.revision) && value.revision > 0
    && typeof value.enabled === 'boolean' && typeof value.updated_at === 'string'
    && Array.isArray(value.bindings) && value.bindings.every(binding)
    && new Set(value.bindings.map(item => item.remote_name)).size === value.bindings.length;
}

export function projectGrants(body: unknown, projectId: string): ProjectMcpGrant[] | null {
  if (!record(body) || body.project_id !== projectId || !Array.isArray(body.servers)) return null;
  const items: unknown[] = body.servers;
  if (!items.every(grant) || new Set(items.map(item => item.server_id)).size !== items.length) return null;
  return items;
}

// The service stores $key as { from_argument: 'key' } and constants as { literal: ... }.
function comparable(binding: McpToolBinding) {
  const rule = binding.verification;
  const args = Object.entries(rule?.arguments ?? {}).map(([key, value]) => [
    key, record(value) ? value : typeof value === 'string' && value.startsWith('$')
      ? { from_argument: value.slice(1) } : { literal: value },
  ]);
  return {
    name: binding.remote_name,
    effects: [...binding.effects].sort(),
    mode: binding.execution_mode,
    revision: binding.policy_revision,
    rule: rule && { remote: rule.remote_name, args: Object.fromEntries(args), when: rule.applied_when },
  };
}

function stable(value: unknown): string {
  return JSON.stringify(value, (_, item) => record(item)
    ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]]))
    : item);
}

export function matchingBindings(saved: McpToolBinding[], requested: McpToolBinding[]): boolean {
  const byName = new Map(saved.map(item => [item.remote_name, item]));
  return saved.length === requested.length && requested.every(item => {
    const written = byName.get(item.remote_name);
    return !!written && stable(comparable(written)) === stable(comparable(item));
  });
}
