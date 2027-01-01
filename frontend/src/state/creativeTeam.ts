import type { TurnView } from '../domain/agentStream';
import { useAgentStore } from './agent';

export interface CreativeGraphRef {
  graph_id: string;
  revision: number;
  route_id: string;
  node_ids: string[];
}

export interface CreativeTeam {
  mode: 'solo' | 'auto' | 'selected';
  custom_agent_ids?: string[];
  subagent_types?: string[];
  exclude_agent_ids?: string[];
  independent_branches?: boolean;
  count?: number;
  graph_ref?: CreativeGraphRef;
}

type MaterialLabel = { label: string };

// Only the routing copy loses material mentions. The author's message and the
// stable IDs still travel together, including when a real assistant is invited.
function withoutMaterialMentions(text: string, references: readonly MaterialLabel[]) {
  const labels = references.map(ref => ref.label.trim()).filter(Boolean).sort((a, b) => b.length - a.length);
  if (!labels.length) return text;
  const alternatives = labels.map(label => label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
  return text.replace(new RegExp('[@＠](?:' + alternatives + ')(?=$|[\\s，,、。！？!?：:；;@＠])', 'gu'), '，');
}

/** Ordinary conversation keeps its existing session / background delegation policy.
 * This only decides whether to attach preferences. The host resolves names,
 * eligibility and permissions from its own copy of the author's instruction. */
export function hasCreativeTeamIntent(text: string, preference: CreativeTeam, references: readonly MaterialLabel[] = []): boolean {
  if (preference.mode !== 'auto' || preference.exclude_agent_ids?.length || preference.custom_agent_ids?.length
      || preference.subagent_types?.length || preference.count || preference.independent_branches) return true;
  const request = withoutMaterialMentions(text.split(/(?:^|\n)以下是我选的素材，保留原意。\r?\n「/, 1)[0], references)
    .replace(/```[\s\S]*?```|`[^`]+`|^\s*>.*$/gm, '，')
    .replace(/“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|《[^》]*》|"[^"]*"/gu, '，');
  return /蓝图|大纲|章纲|卷纲|构思|走向|试写|推演|只讨论两种可能|跨章|多章|全书/.test(request)
    || /[@＠]|主执笔|你自己|只(?:要|用|让)?你|(?:别|不要|不用|禁止)(?:再)?(?:分工|协作|委派|派发|找其他|请其他|邀请)/.test(request)
    || /助手|专家|智能体|顾问|编辑|独立意见|多视角|多角度|分头(?:想|看|分析)/.test(request)
    || /(?:请|邀请|叫|让)\s*[^\s，,。；;！？!?：:]{1,80}(?:来|帮|参与|看|分析|检查|核对|一起|分别|\s)/.test(request);
}

/** Explain the old empty failure only when no other invitation was present. */
export function isMaterialMentionFailure(turn: TurnView): boolean {
  if (turn.outcome !== 'failed' || turn.errorCode !== 'creative_team_unavailable' || turn.childRuns.length) return false;
  const team = turn.context?.creative_team as CreativeTeam | undefined;
  const result = turn.context?.creative_team_result as { status?: string; note?: string; members?: unknown[] } | undefined;
  const refs = turn.context?.mentioned_references;
  if (team?.mode !== 'auto' || result?.status !== 'failed' || result.members?.length !== 0
      || result.note !== '找不到点名的助手，请核对名称或选择其他人。' || !Array.isArray(refs)) return false;
  const materials = refs.filter(item => item?.source_id && typeof item.label === 'string');
  return /[@＠]/.test(turn.prompt) && !hasCreativeTeamIntent(turn.prompt, team, materials);
}

/** Attach to the incoming text, never to a draft awaiting the author's replace/keep decision. */
export function inviteBranchTeam(
  projectId: string, sessionId: string | null, chapterId: string, graphRef?: CreativeGraphRef,
): boolean {
  const request = useAgentStore.getState().composerRequest;
  if (!request || request.targetSessionId !== sessionId
      || request.blueprintTarget?.projectId !== projectId
      || request.blueprintTarget.chapter?.id !== chapterId) return false;
  useAgentStore.setState({
    composerRequest: {
      ...request,
      creativeTeam: {
        mode: 'selected',
        independent_branches: true,
        ...(graphRef ? { graph_ref: { ...graphRef, node_ids: [...graphRef.node_ids] } } : {}),
      },
    },
  });
  return true;
}
