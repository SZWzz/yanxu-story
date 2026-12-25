import type { SimulationStageEvent } from '../services/simulations';

/**
 * A group room lives as a tab beside ordinary agent sessions in the existing
 * conversation workspace. It has its own prefix so session IDs can never be
 * confused with a room ID in the tab strip or its sessionStorage list.
 */
export const GROUP_CHAT_TAB_PREFIX = 'group_chat:';

export function groupChatTabId(roomId: string): string {
  return `${GROUP_CHAT_TAB_PREFIX}${roomId}`;
}

export function groupChatRoomIdFromTab(tabId: string): string | null {
  if (!tabId.startsWith(GROUP_CHAT_TAB_PREFIX)) return null;
  const id = tabId.slice(GROUP_CHAT_TAB_PREFIX.length).trim();
  return id || null;
}

/** Resolve @handles against only the room roster, longest handles first. */
export function actorMentionIds(text: string, cast: readonly { actor_id: string; name: string }[]): string[] {
  const candidates = cast
    .flatMap(member => [member.name.trim(), member.actor_id]
      .filter(Boolean)
      .map(token => ({ token, actorId: member.actor_id })))
    .sort((a, b) => b.token.length - a.token.length);
  const found: string[] = [];
  for (let cursor = 0; cursor < text.length;) {
    if (text[cursor] !== '@') {
      cursor += 1;
      continue;
    }
    const hit = candidates.find(item => text.slice(cursor + 1).startsWith(item.token));
    if (hit) {
      if (!found.includes(hit.actorId)) found.push(hit.actorId);
      cursor += hit.token.length + 1;
    } else {
      cursor += 1;
    }
  }
  return found;
}

/** Public durable messages only; retry control rows are notices, not speech. */
export function visibleGroupMessages(events: readonly SimulationStageEvent[]): SimulationStageEvent[] {
  const noticeTypes = new Set([
    'run_started', 'run_completed', 'room_renamed', 'room_updated',
    'member_retry', 'member_skipped', 'member_failed', 'blackboard_note',
  ]);
  return events.filter(event => {
    const type = String(event.value.event_type ?? '');
    if (noticeTypes.has(type)) return false;
    if (type === 'run_failed' || type === 'run_cancelled') return true;
    return Boolean(event.value.public_text?.trim());
  });
}

const READ_SCOPE_LABELS: Record<string, string> = {
  read_chapters: '章节',
  read_story_entities: '故事资料',
  read_blueprint: '蓝图',
  check_continuity: '连续性',
};

const DEFAULT_READ_SCOPES = ['read_chapters', 'read_story_entities', 'read_blueprint', 'check_continuity'] as const;

/** Format readable scopes matching backend Decision 1A for unconfigured default writer agent. */
export function formatAgentReadScopes(agent: { is_default?: boolean; actor_id?: string; allowed_tools?: readonly string[] }): string {
  const raw = agent.allowed_tools ?? [];
  const effective = raw.length > 0
    ? raw
    : (agent.is_default || agent.actor_id === 'default')
      ? DEFAULT_READ_SCOPES
      : [];
  const labels = (Object.keys(READ_SCOPE_LABELS) as string[])
    .filter((tool) => effective.includes(tool))
    .map((tool) => READ_SCOPE_LABELS[tool]);
  return labels.length > 0 ? `可读：${labels.join('、')}` : '可读：仅公开消息';
}

const PROPOSAL_SCOPE_LABELS: Record<string, string> = {
  propose_story_changes: '资料提案',
  propose_blueprint_changes: '蓝图提案',
};

/** Format explicitly granted staged-proposal permissions (never implied for default agent). */
export function formatAgentProposalScopes(agent: { allowed_tools?: readonly string[] }): string {
  const raw = agent.allowed_tools ?? [];
  const labels = (Object.keys(PROPOSAL_SCOPE_LABELS) as string[])
    .filter((tool) => raw.includes(tool))
    .map((tool) => PROPOSAL_SCOPE_LABELS[tool]);
  return labels.length > 0 ? `可提案：${labels.join('、')}` : '';
}

/** Extract a concise one-line specialty summary from SOUL mission or persona prompt. */
export function agentSpecialtySummary(agent: {
  soul_sections?: { mission?: string };
  persona_prompt?: string;
}): string {
  const source = (agent.soul_sections?.mission || agent.persona_prompt || '').trim();
  const firstLine = source
    .split(/\r?\n/)
    .map((line) => line.replace(/^[#>*\-\d.\s]+/, '').trim())
    .find(Boolean);
  return firstLine ? firstLine.slice(0, 60) : '';
}
