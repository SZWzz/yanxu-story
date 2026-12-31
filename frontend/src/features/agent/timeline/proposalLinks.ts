import { formatAppLink, parseAppLink } from '../../../domain/appLinks';
import { canonProposalKindLabel } from '../../../lib/authorLabels';
import type { ExecutionCall } from './eventProjection';
import { recordValue } from './eventProjection';

/**
 * 统一抽取本轮已完成的提案工具受控链接（蓝图 + 正典/资料）。
 * 所有链接均经过 `parseAppLink` 严格校验，绝不接受包含 `project_id` 或非法字符的 ID。
 */
export const PROPOSAL_STAGE_TOOLS = new Set<string>([
  'stage_blueprint_proposal',
  'stage_style_profile',
  'stage_story_changeset',
  'stage_entity_change',
  'stage_relationship_change',
  'stage_fact_change',
  'stage_thread_change',
  'stage_material_change',
  'stage_chapter_change',
  'stage_semantic_refactor',
  'stage_story_change',
]);

export interface ProposalLinkItem {
  proposalId: string;
  href: string;
  target: { kind: 'version-proposals'; proposalId: string };
  label: string;
  category: 'blueprint' | 'canon';
  scopeKey?: string;
}

function nonEmptyString(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function buildProposalLabel(toolName: string, result: Record<string, unknown>): string {
  const proposal = recordValue(result.proposal);
  const affected = recordValue(result.affected);

  switch (toolName) {
    case 'stage_blueprint_proposal': {
      const scopeLabel = nonEmptyString(proposal.scope_label) ?? nonEmptyString(result.scope_label);
      if (scopeLabel) return scopeLabel;
      const scopeKey = nonEmptyString(proposal.scope_key) ?? nonEmptyString(result.scope_key);
      if (scopeKey === 'book') return '全书蓝图提案';
      if (scopeKey?.startsWith('chapter:')) return '章节蓝图提案';
      return '蓝图提案';
    }
    case 'stage_style_profile':
      return '文风蓝图提案';
    case 'stage_story_changeset':
      return canonProposalKindLabel('story_changeset');
    case 'stage_entity_change': {
      const name = nonEmptyString(affected.entity_name) ?? nonEmptyString(result.entity_name);
      return name ? `人物/设定提案：${name}` : '设定提案';
    }
    case 'stage_relationship_change':
      return '关系提案';
    case 'stage_fact_change':
      return '事实提案';
    case 'stage_thread_change':
      return '故事线提案';
    case 'stage_material_change':
      return '资料变更提案';
    case 'stage_chapter_change':
      return canonProposalKindLabel('chapter_update');
    case 'stage_semantic_refactor':
      return canonProposalKindLabel('semantic_refactor');
    case 'stage_story_change':
    default:
      return '设定修改提案';
  }
}

export function extractProposalLinkFromResult(
  toolName: string,
  result: unknown,
): ProposalLinkItem | null {
  if (!PROPOSAL_STAGE_TOOLS.has(toolName)) return null;
  const obj = recordValue(result);
  const category: 'blueprint' | 'canon' =
    toolName === 'stage_blueprint_proposal' || toolName === 'stage_style_profile'
      ? 'blueprint'
      : 'canon';

  let parsed = typeof obj.link === 'string' ? parseAppLink(obj.link) : null;
  if (!parsed || parsed.kind !== 'version-proposals' || !parsed.proposalId) {
    const proposal = recordValue(obj.proposal);
    const candidateId = nonEmptyString(proposal.id) ?? nonEmptyString(obj.proposal_id);
    if (!candidateId) return null;
    parsed = parseAppLink(`yanxu://version/proposals?proposal=${candidateId}`);
  }
  if (!parsed || parsed.kind !== 'version-proposals' || !parsed.proposalId) return null;

  const target = { kind: 'version-proposals' as const, proposalId: parsed.proposalId };
  const href = formatAppLink(target);
  if (!href) return null;

  return {
    proposalId: parsed.proposalId,
    href,
    target,
    label: buildProposalLabel(toolName, obj),
    ...(category === 'blueprint' ? {
      scopeKey: nonEmptyString(recordValue(obj.proposal).scope_key) ?? nonEmptyString(obj.scope_key) ?? undefined,
    } : {}),
    category,
  };
}

export function extractTurnProposalLinks(calls: readonly ExecutionCall[], projectId?: string): ProposalLinkItem[] {
  const seen = new Set<string>();
  const items: ProposalLinkItem[] = [];
  for (const call of calls) {
    if (call.status !== '已完成') continue;
    if (!PROPOSAL_STAGE_TOOLS.has(call.toolName)) continue;
    const result = recordValue(call.result);
    if (projectId && [result.project_id, recordValue(result.proposal).project_id]
      .some(id => id !== undefined && id !== projectId)) continue;
    const item = extractProposalLinkFromResult(call.toolName, call.result);
    if (!item || seen.has(item.proposalId)) continue;
    seen.add(item.proposalId);
    items.push(item);
  }
  return items;
}
