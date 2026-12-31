import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useState } from 'react';
import { Trash, Xmark } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { agentSpecialtySummary, formatAgentProposalScopes, formatAgentReadScopes } from '../../domain/groupChat';
import { cn } from '../../lib/utils';
import {
  createSimulationRoom,
  deleteSimulationRoom,
  fetchCustomAgents,
  notifySimulationsChanged,
  updateSimulationRoom,
  type CustomAgent,
  type SimulationCastMember,
  type SimulationRoom,
} from '../../services/simulations';

export const GROUP_CHAT_ROLE_LABELS: Record<string, string> = {
  director: '主持',
  character: '角色',
  analyst: '审校',
  critic: '节奏编辑',
};

const AVATAR_TONES = [
  'bg-accent text-accent-foreground',
  'bg-hover-2 text-ink',
  'bg-green-tint text-green',
  'bg-orange-tint text-orange',
];

export function GroupAvatar({ name, index = 0, role }: { name: string; index?: number; role?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        'grid size-7 shrink-0 place-items-center rounded-full text-meta font-semibold',
        role === 'director' ? 'bg-accent text-accent-foreground' : AVATAR_TONES[index % AVATAR_TONES.length],
      )}
    >
      {[...name.trim()][0] ?? '·'}
    </span>
  );
}

/** New-group dialog triggered from the existing conversation sidebar's 群聊 + button. */
export function GroupChatCreateDialog({
  projectId,
  onClose,
  onCreated,
}: {
  projectId: string;
  onClose: () => void;
  onCreated: (roomId: string) => void;
}) {
  const [agents, setAgents] = useState<CustomAgent[]>([]);
  const [agentsState, setAgentsState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [createTitle, setCreateTitle] = useState('');
  const [createGoal, setCreateGoal] = useState('');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    let live = true;
    void fetchCustomAgents(projectId).then((result) => {
      if (!live) return;
      if (result.kind === 'ok') {
        const defaultAgent = result.value.default_agent;
        const candidates: CustomAgent[] = [
          ...(defaultAgent && defaultAgent.enabled !== false ? [defaultAgent] : []),
          ...result.value.agents.filter(
            (agent) => agent.enabled !== false && agent.agent_id !== defaultAgent?.agent_id,
          ),
        ];
        setAgents(candidates);
        setAgentsState('ready');
      } else {
        setAgentsState('failed');
      }
    });
    return () => { live = false; };
  }, [projectId]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !creating) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [creating, onClose]);

  const toggleMember = (id: string) => {
    setSelectedIds((previous) => {
      if (previous.includes(id)) return previous.filter(item => item !== id);
      if (previous.length >= 6) return previous;
      return [...previous, id];
    });
  };

  const createRoom = async () => {
    const title = createTitle.trim();
    if (!title || selectedIds.length < 2 || creating) return;
    setCreating(true);
    setCreateError(null);
    const cast: SimulationCastMember[] = selectedIds.map((id) => {
      const agent = agents.find(item => item.agent_id === id);
      const roleKind = agent?.role_kind ?? 'analyst';
      const rawEntityId = agent?.entity_id?.trim() ?? '';
      return {
        actor_id: id,
        name: agent?.name ?? id,
        role_kind: roleKind,
        entity_id: roleKind === 'character' && !rawEntityId ? `ent_${id}` : rawEntityId,
        persona_prompt: agent?.persona_prompt ?? '',
        model: agent?.model ?? '',
        allowed_tools: agent?.allowed_tools ?? [],
        max_requests: agent?.max_requests,
      };
    });
    const result = await createSimulationRoom(projectId, {
      title,
      room_mode: 'group_chat',
      scene_goal: createGoal.trim(),
      cast,
      topology_kind: 'router',
      max_rounds: 3,
    });
    setCreating(false);
    if (result.kind !== 'ok') {
      setCreateError(`创建失败：${authorErrorDetail(result.detail)}。内容已保留。`);
      return;
    }
    notifySimulationsChanged();
    onCreated(result.value.group_id);
  };

  return (
    <div
      role="presentation"
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget && !creating) onClose();
      }}
    >
      <div role="dialog" aria-modal="true" aria-label="新建群聊" className="flex max-h-[90vh] w-full max-w-[560px] flex-col gap-3 overflow-y-auto rounded-window border border-line bg-surface p-5 text-ink shadow-overlay">
        <header className="flex shrink-0 items-center gap-2 border-b border-line-soft pb-3">
          <h2 className="mr-auto text-title font-semibold">新建群聊</h2>
          <button type="button" onClick={onClose} disabled={creating} aria-label="关闭新建群聊" className="grid size-7 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink">
            <Xmark className="size-4" aria-hidden />
          </button>
        </header>
        <label className="flex flex-col gap-1 text-meta font-medium text-ink-2">
          群聊名称
          <input
            aria-label="群聊名称" autoFocus maxLength={160} value={createTitle}
            onChange={event => setCreateTitle(event.target.value)} placeholder="如：第三章节奏会诊"
            className="h-9 rounded-control border border-line bg-field px-3 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
        </label>
        <label className="flex flex-col gap-1 text-meta font-medium text-ink-2">
          这次想一起解决什么？（可选）
          <textarea
            aria-label="群聊目标" rows={2} value={createGoal} onChange={event => setCreateGoal(event.target.value)}
            placeholder="给成员一个共同目标；它们只回应你发出的消息。"
            className="resize-none rounded-control border border-line bg-field px-3 py-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
        </label>
        <section aria-label="选择群聊成员" className="flex flex-col gap-2">
          <div className="flex items-center gap-2">
            <h3 className="text-ui font-medium text-ink">选择成员</h3>
            <span className="text-meta text-ink-3">已选 {selectedIds.length} / 6，至少 2 名</span>
          </div>
          {agentsState === 'loading' ? (
            <p role="status" className="rounded-control bg-inset p-2 text-meta text-ink-3">正在读取智能体…</p>
          ) : agentsState === 'failed' ? (
            <p role="status" className="rounded-control bg-orange-tint p-2 text-meta text-orange">暂时无法读取智能体。</p>
          ) : agents.length === 0 ? (
            <p role="status" className="rounded-control bg-inset p-2 text-meta text-ink-3">先到「智能体」创建至少两名可用智能体，再来开群聊。</p>
          ) : (
            <>
              <div className="grid gap-2 sm:grid-cols-2">
                {agents.map((agent, index) => {
                  const checked = selectedIds.includes(agent.agent_id);
                  const atLimit = selectedIds.length >= 6 && !checked;
                  const roleLabel = GROUP_CHAT_ROLE_LABELS[agent.role_kind] ?? agent.role_kind;
                  const readScopes = formatAgentReadScopes(agent);
                  const proposalScopes = formatAgentProposalScopes(agent);
                  const specialty = agentSpecialtySummary(agent);
                  return (
                    <label key={agent.agent_id} className={cn(
                      'flex cursor-pointer items-center gap-2 rounded-control border px-2 py-2 text-ui',
                      checked ? 'border-accent-ring bg-accent-tint' : 'border-line bg-inset',
                      atLimit && 'cursor-not-allowed opacity-50',
                    )}>
                      <input type="checkbox" checked={checked} disabled={atLimit} onChange={() => toggleMember(agent.agent_id)} aria-label={`选择 ${agent.name}`} className="accent-accent" />
                      <GroupAvatar name={agent.name} index={index} role={agent.role_kind} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{agent.name}</span>
                        <span className="block truncate text-meta text-ink-3">
                          {agent.is_default ? `主执笔 · ${roleLabel}` : roleLabel} · {readScopes}{proposalScopes ? ` · ${proposalScopes}` : ''}
                        </span>
                        {specialty ? (
                          <span className="block truncate text-meta text-ink-3" title={specialty}>{specialty}</span>
                        ) : null}
                      </span>
                    </label>
                  );
                })}
              </div>
              {agents.length < 2 ? (
                <p role="status" className="rounded-control bg-inset p-2 text-meta text-ink-3">当前仅有 1 名可用智能体，先到「智能体」再创建至少 1 名，即可开群聊。</p>
              ) : null}
            </>
          )}
        </section>
        {createError ? <p role="alert" className="rounded-control bg-red-tint px-3 py-2 text-meta text-red">{createError}</p> : null}
        <footer className="flex shrink-0 items-center gap-2 border-t border-line-soft pt-3">
          <p className="mr-auto text-meta text-ink-3">房间和记录只属于当前项目。</p>
          <Button size="sm" variant="quiet" disabled={creating} onClick={onClose}>取消</Button>
          <Button size="sm" variant="accent" disabled={creating || selectedIds.length < 2 || selectedIds.length > 6 || !createTitle.trim()} onClick={() => void createRoom()}>
            {creating ? '创建中…' : '创建群聊'}
          </Button>
        </footer>
      </div>
    </div>
  );
}

export function GroupChatSettingsDialog({
  projectId,
  room,
  onClose,
  onSaved,
  onDeleted,
}: {
  projectId: string;
  room: SimulationRoom;
  onClose: () => void;
  onSaved: (room: SimulationRoom) => void;
  onDeleted: (groupId: string) => void;
}) {
  const [renameTitle, setRenameTitle] = useState(room.title);
  const [renameGoal, setRenameGoal] = useState(room.scene_goal);
  const [confirmDisband, setConfirmDisband] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);
  const [disbanding, setDisbanding] = useState(false);
  const [settingsError, setSettingsError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !savingSettings && !disbanding) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [disbanding, onClose, savingSettings]);

  const save = async () => {
    if (!renameTitle.trim() || savingSettings) return;
    setSavingSettings(true);
    setSettingsError(null);
    const res = await updateSimulationRoom(projectId, room.group_id, { title: renameTitle.trim(), scene_goal: renameGoal.trim() });
    setSavingSettings(false);
    if (res.kind !== 'ok') {
      setSettingsError(`保存失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    notifySimulationsChanged();
    onSaved(res.value);
    onClose();
  };

  const disband = async () => {
    if (disbanding) return;
    setDisbanding(true);
    setSettingsError(null);
    const res = await deleteSimulationRoom(projectId, room.group_id);
    setDisbanding(false);
    if (res.kind !== 'ok') {
      setSettingsError(`解散失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    notifySimulationsChanged();
    onDeleted(room.group_id);
    onClose();
  };

  return (
    <div
      role="presentation"
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget && !savingSettings && !disbanding) onClose();
      }}
    >
      <div role="dialog" aria-modal="true" aria-label="群聊设置" className="flex w-full max-w-[440px] flex-col gap-3 rounded-window border border-line bg-surface p-5 text-ink shadow-overlay">
        <header className="flex items-center gap-2 border-b border-line-soft pb-3">
          <h2 className="mr-auto text-title font-semibold">群聊设置</h2>
          <button type="button" onClick={onClose} disabled={savingSettings || disbanding} aria-label="关闭群聊设置" className="grid size-7 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink">
            <Xmark className="size-4" aria-hidden />
          </button>
        </header>
        <label className="flex flex-col gap-1 text-meta text-ink-2">群聊名称
          <input aria-label="群聊名称" value={renameTitle} onChange={event => setRenameTitle(event.target.value)} className="h-9 rounded-control border border-line bg-field px-3 text-ui text-ink" />
        </label>
        <label className="flex flex-col gap-1 text-meta text-ink-2">群聊目标
          <textarea aria-label="群聊目标" rows={2} value={renameGoal} onChange={event => setRenameGoal(event.target.value)} className="resize-none rounded-control border border-line bg-field px-3 py-2 text-ui text-ink" />
        </label>
        <p className="text-meta text-ink-3">改名只改变标题，不丢弃任何历史。成员阵容可在推演剧场或重新建群调整。</p>
        {settingsError ? <p role="alert" className="rounded-control bg-red-tint px-3 py-2 text-meta text-red">{settingsError}</p> : null}
        <div className="flex items-center gap-2 border-t border-line-soft pt-3">
          {confirmDisband ? (
            <>
              <Button size="sm" variant="danger" disabled={disbanding} onClick={() => void disband()}>{disbanding ? '解散中…' : '确认解散'}</Button>
              <Button size="sm" variant="quiet" onClick={() => setConfirmDisband(false)}>取消</Button>
            </>
          ) : (
            <Button size="sm" variant="quiet" className="text-red hover:bg-red-tint" onClick={() => setConfirmDisband(true)}>
              <Trash className="size-3" aria-hidden />
              解散群聊
            </Button>
          )}
          <Button size="sm" variant="accent" className="ml-auto" disabled={savingSettings || disbanding || !renameTitle.trim()} onClick={() => void save()}>
            {savingSettings ? '保存中…' : '保存设置'}
          </Button>
        </div>
      </div>
    </div>
  );
}
