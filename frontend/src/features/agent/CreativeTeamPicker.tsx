import { useEffect, useState } from 'react';
import { NavArrowDown } from 'iconoir-react';
import { skillTitle } from '../../lib/expertSkillLabels';
import { fetchAgentSkills, type AgentSkillsResult } from '../../services/agent';
import { fetchCustomAgents, type CustomAgent } from '../../services/simulations';
import type { CreativeTeam } from '../../state/creativeTeam';

const modes = { solo: '仅主执笔', auto: '按需', selected: '指定协作' } as const;
const toggle = (list: string[], key: string) => list.includes(key)
  ? list.filter(item => item !== key) : [...list, key];

const reviewers = [
  { id: 'expert_deai', hint: '找出套话、机械重复和多余的解释' },
  { id: 'expert_style_consistency', hint: '对照样章或前文，核对叙述和人物口吻' },
].map(row => ({ ...row, title: skillTitle({ name: row.id.replaceAll('_', '-'), source: 'builtin' }) }));
const reviewerTitle = (id: string) => reviewers.find(row => row.id === id)?.title;
const namedCount = (team: CreativeTeam) => (team.custom_agent_ids?.length ?? 0) + (team.subagent_types?.length ?? 0);

// Keep validation with the exact one-turn choice, including when the author closes the menu.
export function useTeamInvitation(team: CreativeTeam, setTeam: (value: CreativeTeam) => void,
  target: string | null, canInvite: boolean) {
  const [manual, setManual] = useState<{ team: CreativeTeam; target: string | null } | null>(null);
  const [unavailable, setUnavailable] = useState<CreativeTeam | null>(null);
  const [disabledReviewer, setDisabledReviewer] = useState<CreativeTeam | null>(null);
  const change = (next: CreativeTeam) => {
    // An empty selected request would allocate two people. Removing the last name
    // restores on-demand selection, including any invitation written in the draft.
    const clear = next.mode === 'selected' && !next.count && !next.independent_branches
      && namedCount(team) > 0 && !namedCount(next);
    // Adding a colleague does not move an existing review to the newly visible document.
    const reviewTarget = manual?.team === team ? manual.target ?? target : target;
    setManual(next.subagent_types?.some(reviewerTitle) ? { team: next, target: reviewTarget } : null);
    setTeam(clear ? { mode: 'auto' } : next);
  };
  const warning = team === disabledReviewer || team === unavailable
    ? '有点名的助手已不可用，请在「本轮协作」中重新选择。'
    : manual?.team === team && (!canInvite || (manual.target && manual.target !== target))
      ? '审读目标或模式已变化，请回到原目标的作者对话，或重新点名。' : null;
  return { warning, picker: { onChange: change, onUnavailable: setUnavailable, onDisabledReviewer: setDisabledReviewer } };
}

function ProseReviewers({ projectId, sessionId, team, full, onToggle, onDisabledReviewer }: {
  projectId: string;
  sessionId: string | null;
  team: CreativeTeam;
  full: boolean;
  onToggle: (id: string) => void;
  onDisabledReviewer?: (team: CreativeTeam | null) => void;
}) {
  const [catalog, setCatalog] = useState<AgentSkillsResult | null>(null);
  useEffect(() => {
    let alive = true;
    void fetchAgentSkills(projectId, sessionId, {}, 'expert-').then(result => {
      if (alive) setCatalog(result);
    });
    return () => { alive = false; };
  }, [projectId, sessionId]);

  useEffect(() => {
    if (catalog?.kind !== 'ok') return;
    const disabled = team.subagent_types?.some(id => reviewerTitle(id) && !catalog.proseReviewers?.includes(id));
    onDisabledReviewer?.(disabled ? team : null);
  }, [catalog, team, onDisabledReviewer]);

  const roles = team.subagent_types ?? [];
  if (!catalog) return <span role="status">正在读取正文审读专家…</span>;
  const enabled = catalog.kind === 'ok' ? catalog.proseReviewers ?? [] : [];
  const choices = reviewers.filter(row => enabled.includes(row.id) || roles.includes(row.id));
  return (
    <>
      {catalog.kind !== 'ok' ? <span role="alert">正文审读名单暂时无法读取，请收起后重试。</span> : null}
      {choices.length ? (
        <fieldset className="min-w-0 border-b border-line-soft pb-1">
          <legend className="font-medium text-ink">正文审读</legend>
          {choices.map(({ id, title, hint }) => (
            <label key={id} className="flex min-h-11 items-center gap-2">
              <input type="checkbox" checked={roles.includes(id)} disabled={!roles.includes(id) && full}
                onChange={() => onToggle(id)} />
              <span className="min-w-0 break-words">
                {title}
                <span className="block text-ink-3">{enabled.includes(id) ? hint
                  : catalog.kind === 'ok' ? '已不可用，请取消点名' : '暂时无法核实，可取消点名'}</span>
              </span>
            </label>
          ))}
        </fieldset>
      ) : null}
    </>
  );
}

export function CreativeTeamPicker({ projectId, sessionId, sessionContext, value, onChange, mainModel,
  onUnavailable, onDisabledReviewer }: {
  projectId: string;
  sessionId: string | null;
  sessionContext?: Record<string, unknown>;
  value: CreativeTeam;
  onChange: (team: CreativeTeam) => void;
  onUnavailable?: (team: CreativeTeam | null) => void;
  onDisabledReviewer?: (team: CreativeTeam | null) => void;
  mainModel?: string;
}) {
  const [open, setOpen] = useState(value.mode !== 'auto' || Boolean(value.exclude_agent_ids?.length));
  const [agents, setAgents] = useState<CustomAgent[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!open) return;
    let alive = true;
    void fetchCustomAgents(projectId).then(result => {
      if (!alive) return;
      const ok = result.kind === 'ok' && result.value?.project_id === projectId;
      setFailed(!ok);
      setAgents(ok ? result.value.agents ?? [] : []);
    });
    return () => { alive = false; };
  }, [open, projectId]);

  const definitions = sessionContext?.subagent_definitions;
  const sessionRoles = definitions && typeof definitions === 'object'
    ? Object.entries(definitions).filter(([id, row]) => row?.profile === 'readonly-analysis' && !reviewerTitle(id)) : [];
  const main = agents?.find(agent => agent.agent_id === sessionContext?.custom_agent_id);
  const available = agents?.filter(agent => agent.enabled !== false && !agent.is_default && agent.agent_id !== 'default'
    && agent.agent_id !== main?.agent_id && !agent.entity_id && !['character', 'actor'].includes(agent.role_kind)) ?? [];
  const invited = value.custom_agent_ids ?? [];
  const roles = value.subagent_types ?? [];
  const excluded = value.exclude_agent_ids ?? [];
  const independent = value.independent_branches;
  const named = namedCount(value);
  const count = value.count ?? Math.max(named, independent || !named ? 2 : 1);
  const selected = value.mode === 'selected';
  const full = named >= (independent ? 3 : 12);
  const label = modes[value.mode];
  const model = main?.model || mainModel || '当前模型';
  const missingAgents = invited.filter(id => !available.some(row => row.agent_id === id));
  const missingRoles = roles.filter(id => !reviewerTitle(id) && !sessionRoles.some(([key]) => key === id));
  const unavailable = !!missingRoles.length || (!!missingAgents.length && !!agents && !failed);
  useEffect(() => {
    if (open && selected && (unavailable || !invited.length || (agents && !failed))) {
      onUnavailable?.(unavailable ? value : null);
    }
  }, [agents, failed, invited.length, onUnavailable, open, selected, unavailable, value]);
  const selectedNames = [...invited.map(id => agents?.find(row => row.agent_id === id)?.name ?? '已点名的项目助手'),
    ...roles.map(id => reviewerTitle(id) ?? id)];
  return (
    <div className="min-w-0 border-b border-line-soft py-1 text-meta text-ink-2">
      <button type="button" aria-label={'本轮协作，' + label} aria-expanded={open}
        className="flex min-h-9 w-full items-center gap-2 rounded-control px-1 text-left hover:bg-hover pointer-coarse:min-h-11"
        onClick={() => setOpen(!open)}>
        <span className="shrink-0 font-medium">本轮协作</span>
        <span className="ml-auto truncate text-ink-3">{selectedNames.join('、') || (independent ? '独立推演' : label)}</span>
        <NavArrowDown aria-hidden className={open ? 'size-4 shrink-0 rotate-180' : 'size-4 shrink-0'} />
      </button>
      {open ? (
        <section aria-label="选择本轮协作" className="mb-2 flex max-h-64 flex-col gap-2 overflow-y-auto px-1">
          {selected && <span>{count} 位助手共最多 {count * 3} 次模型请求</span>}
          <div className="flex flex-wrap gap-1">
            {(Object.keys(modes) as CreativeTeam['mode'][]).map(mode => (
              <button key={mode} type="button" aria-pressed={mode === value.mode}
                className="min-h-8 rounded-control px-2 hover:bg-hover aria-pressed:bg-inset aria-pressed:text-ink pointer-coarse:min-h-11"
                onClick={() => { if (mode !== value.mode) onChange({ mode }); }}>
                {modes[mode]}
              </button>
            ))}
          </div>
          <p className="break-words text-ink-3">
            {value.mode === 'solo'
              ? '这次只请主执笔回复。正式剧情图仍按原有设置审查。'
              : selected ? `主执笔用${model}汇总。没点名的位置由系统按专长安排，临时助手沿用主执笔模型。`
                : '简单问题由主执笔回答。需要不同意见时，优先邀请擅长该领域的助手。'}
          </p>
          {selected ? (
            <>
              {independent ? <p>每位助手独立构思一条走向，保留原路线和正文。</p> : (
                <ProseReviewers key={JSON.stringify([projectId, sessionId, sessionContext?.custom_agent_id])}
                  projectId={projectId} sessionId={sessionId} team={value} full={full} onDisabledReviewer={onDisabledReviewer}
                  onToggle={id => onChange({ ...value, subagent_types: toggle(roles, id) })} />
              )}
              {agents === null ? <span>正在读取项目助手…</span> : null}
              {failed ? <span role="alert">助手名单暂时无法读取，请收起后重试。</span> : null}
              {agents && missingAgents.map((id, index) => (
                <label key={id} className="flex min-h-11 items-center gap-2">
                  <input type="checkbox" checked
                    onChange={() => onChange({ ...value, custom_agent_ids: toggle(invited, id) })} />
                  {agents.find(row => row.agent_id === id)?.name ?? `项目助手 ${index + 1}`}
                  {failed ? ' · 暂时无法核实，可取消点名' : ' · 已不可用，请取消点名'}
                </label>
              ))}
              {missingRoles.map(id => (
                <label key={id} className="flex min-h-11 items-center gap-2">
                  <input type="checkbox" checked onChange={() => onChange({ ...value, subagent_types: toggle(roles, id) })} />
                  {id} · 已不可用，请取消点名
                </label>
              ))}
              {available.map(agent => (
                <label key={agent.agent_id} className="flex min-h-11 items-center gap-2">
                  <input type="checkbox" checked={invited.includes(agent.agent_id)}
                    disabled={!invited.includes(agent.agent_id) && full}
                    onChange={() => onChange({ ...value, custom_agent_ids: toggle(invited, agent.agent_id) })} />
                  <span className="min-w-0 break-words">
                    {agent.name}{agent.specialties?.length ? ' · ' + agent.specialties.join('、') : ''}
                    <span className="block text-ink-3">
                      {agent.provider_route || agent.model
                        ? [agent.provider_route, agent.model || '服务默认模型'].filter(Boolean).join(' / ')
                        : '沿用主执笔模型'}
                      {agent.auto_participate === false ? ' · 仅点名时参与' : ''}
                    </span>
                  </span>
                </label>
              ))}
              {sessionRoles.map(([name, role]) => (
                <label key={name} className="flex min-h-11 items-center gap-2">
                  <input type="checkbox" checked={roles.includes(name)} disabled={!roles.includes(name) && full}
                    onChange={() => onChange({ ...value, subagent_types: toggle(roles, name) })} />
                  <span className="break-words">{name} · {role.model_tier === 'fast' ? '轻量模型' : '沿用主执笔模型'}</span>
                </label>
              ))}
              {independent && named === 1 ? <p>还会按专长补一位助手。</p> : null}
            </>
          ) : value.mode === 'auto' ? (
            <div>
              {available.filter(agent => agent.auto_participate !== false).map(agent => (
                <label key={agent.agent_id} className="flex min-h-10 items-center gap-2 pointer-coarse:min-h-11">
                  <input type="checkbox" checked={excluded.includes(agent.agent_id)}
                    onChange={() => onChange({ mode: 'auto', exclude_agent_ids: toggle(excluded, agent.agent_id) })} />
                  本轮不邀请{agent.name}
                </label>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
