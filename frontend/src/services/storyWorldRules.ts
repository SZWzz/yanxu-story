import type { Failure, NotFound, Unauthorized } from './story';

export interface StoryWorldRuleSummaryRow {
  id: string;
  name: string;
  summary: string;
}

export type StoryWorldRulesResult =
  | { kind: 'ok'; worldId: string; rules: StoryWorldRuleSummaryRow[]; hasMore: boolean }
  | NotFound
  | Unauthorized
  | Failure;

export async function fetchWorldRules(
  projectId: string,
  worldId: string,
  args: { limit?: number; offset?: number } = {},
): Promise<StoryWorldRulesResult> {
  const params = new URLSearchParams({
    project_id: projectId,
    limit: String(args.limit ?? 50),
    offset: String(args.offset ?? 0),
  });
  let response: Response;
  try {
    response = await fetch(`/api/story/worlds/${encodeURIComponent(worldId)}/rules?${params.toString()}`, {
      method: 'GET', credentials: 'same-origin',
    });
  } catch {
    return { kind: 'failed', detail: 'network' };
  }
  if (response.status === 401 || response.status === 403) return { kind: 'unauthorized' };
  if (response.status === 404) return { kind: 'not-found' };
  if (!response.ok) return { kind: 'failed', detail: `http_${response.status}` };
  const payload: unknown = await response.json().catch(() => null);
  const value = payload as Partial<{ world_id: unknown; rules: unknown; has_more: unknown }> | null;
  if (
    value?.world_id !== worldId
    || typeof value.has_more !== 'boolean'
    || !Array.isArray(value.rules)
    || value.rules.some((row) => {
      const rule = row as Partial<StoryWorldRuleSummaryRow> | null;
      return !rule || typeof rule.id !== 'string' || typeof rule.name !== 'string' || typeof rule.summary !== 'string'
        || Object.keys(rule).some((key) => !['id', 'name', 'summary'].includes(key));
    })
  ) return { kind: 'failed', detail: 'world rules 响应格式无效' };
  return { kind: 'ok', worldId, rules: value.rules as StoryWorldRuleSummaryRow[], hasMore: value.has_more };
}
