import { openCreativeHandoff } from '../../state/creativeHandoff';
import type { AppLinkTarget } from '../../domain/appLinks';
import { authorErrorDetail, beatKindLabel, runStatusLabel } from '../../lib/authorLabels';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Lock, Play, Plus, Refresh, Trash, WarningTriangle } from 'iconoir-react';
import { Button } from '../../components/ui/Button';
import { cn } from '../../lib/utils';
import {
  SIMULATIONS_CHANGED_EVENT,
  cancelSimulationRoom,
  convergeSimulationRoom,
  createSimulationPreset,
  createSimulationRoom,
  deleteSimulationPreset,
  deleteSimulationRoom,
  fetchCustomAgents,
  fetchSimulationEvents,
  fetchSimulationPresets,
  fetchSimulationRoom,
  fetchSimulationRooms,
  interjectSimulationRoom,
  notifySimulationsChanged,
  pauseSimulationActor,
  proposeBlueprintFromConvergence,
  resetSimulationPresets,
  resumeSimulationActor,
  rewindSimulationRoom,
  runSimulationRoomStream,
  stepSimulationRoom,
  type CustomAgent,
  type SimulationCastMember,
  type SimulationConvergenceResponse,
  type SimulationPreset,
  type SimulationRoom,
  type SimulationStageEvent,
  type SimulationTopologyKind,
} from '../../services/simulations';
import { fetchChapters, fetchEntities, type StoryChapterRow, type StoryEntityRow } from '../../services/story';
import { CustomAgentDialog } from './CustomAgentDialog';
import { StageCreateRoomForm, makeEmptyCastRow } from './StageCreateRoomForm';

const ROLE_LABELS: Record<string, string> = {
  director: '导演',
  character: '角色',
  analyst: '审校分析',
  critic: '节奏编辑',
};

const TOPOLOGY_LABELS: Record<SimulationTopologyKind, string> = {
  router: '由导演安排发言',
  round_robin: '轮流博弈',
  fanout_gather: '各自回应后汇总',
  handoff: '轮流指定下一位',
};

const VISIBILITY_LABELS: Record<string, string> = {
  public: '公开舞台',
  private: '角色私有',
  coordinator_only: '仅导演可见',
};

export function SimulationStageWorkspace({
  projectId,
  initialGroupId = null,
  onSendToWriter,
  onOpenAppLink,
  docked = false,
}: {
  projectId: string;
  initialGroupId?: string | null;
  onSendToWriter?: (prompt: string) => void;
  onOpenAppLink?: (target: AppLinkTarget) => void;
  /** 停靠在右侧 Dock 时隐藏页面自己的标题，避免与 Dock 标签重复。 */
  docked?: boolean;
}) {
  const [presets, setPresets] = useState<SimulationPreset[]>([]);
  const [customAgents, setCustomAgents] = useState<CustomAgent[]>([]);
  const [entities, setEntities] = useState<StoryEntityRow[]>([]);
  const [chapters, setChapters] = useState<StoryChapterRow[]>([]);
  const [rooms, setRooms] = useState<SimulationRoom[]>([]);
  const [activeGroupId, setActiveGroupId] = useState<string | null>(null);
  const [activeRoom, setActiveRoom] = useState<SimulationRoom | null>(null);
  const [events, setEvents] = useState<SimulationStageEvent[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [proposalId, setProposalId] = useState('');
  const [includePrivate, setIncludePrivate] = useState(false);
  const [selectedActorId, setSelectedActorId] = useState<string | null>(null);
  const [pausedActors, setPausedActors] = useState<Record<string, boolean>>({});
  const [interjectText, setInterjectText] = useState('');
  const [convergence, setConvergence] = useState<SimulationConvergenceResponse | null>(null);
  const [inspectorTab, setInspectorTab] = useState<'draft' | 'blackboard' | 'notes'>('draft');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [confirmDeleteRoom, setConfirmDeleteRoom] = useState(false);
  const [confirmDeletePresetId, setConfirmDeletePresetId] = useState<string | null>(null);
  const [confirmDeleteSelectedPreset, setConfirmDeleteSelectedPreset] = useState(false);
  const [agentDialogOpen, setAgentDialogOpen] = useState(false);
  const appliedInitialGroupIdRef = useRef<string | null>(null);
  const roomsSeqRef = useRef(0);
  const activeSeqRef = useRef(0);

  const [newTitle, setNewTitle] = useState('新场次推演');
  const [newGoal, setNewGoal] = useState('');
  const [newTopology, setNewTopology] = useState<SimulationTopologyKind>('router');
  const [newMaxRounds, setNewMaxRounds] = useState(4);
  const [newPresetId, setNewPresetId] = useState('');
  const [newChapterId, setNewChapterId] = useState('');
  const [proposingBlueprint, setProposingBlueprint] = useState(false);
  const streamAbortRef = useRef<AbortController | null>(null);
  const [draftCast, setDraftCast] = useState<SimulationCastMember[]>([
    { actor_id: 'director', role_kind: 'director', name: '导演裁判', entity_id: '', persona_prompt: '', max_requests: 8 },
  ]);

  const loadPresetIntoDraft = useCallback((preset: SimulationPreset) => {
    setNewPresetId(preset.preset_id);
    setNewTitle(preset.title);
    setNewTopology(preset.topology_kind);
    setNewMaxRounds(preset.max_rounds);
    setDraftCast(
      preset.recommended_roles.map((role) => ({
        ...role,
        entity_id: role.entity_id ?? '',
        persona_prompt: role.persona_prompt ?? '',
        max_requests: role.max_requests ?? 8,
      })),
    );
  }, []);

  const refreshRooms = useCallback(async () => {
    const seq = ++roomsSeqRef.current;
    const [presetRes, roomRes, agentRes, entityRes, chapterRes] = await Promise.all([
      fetchSimulationPresets(projectId),
      fetchSimulationRooms(projectId),
      fetchCustomAgents(projectId),
      fetchEntities(projectId, { kind: 'character', limit: 100 }),
      fetchChapters(projectId),
    ]);
    if (seq !== roomsSeqRef.current) return;
    const failures: string[] = [];
    if (presetRes.kind === 'ok') setPresets(presetRes.value.presets);
    else failures.push(`预设（${authorErrorDetail(presetRes.detail)}）`);
    if (agentRes.kind === 'ok') setCustomAgents(agentRes.value.agents);
    else failures.push(`智能体（${authorErrorDetail(agentRes.detail)}）`);
    if (entityRes.kind === 'ok') setEntities(entityRes.entities);
    else failures.push(`资料（${entityRes.kind === 'unauthorized' ? '登录已失效' : (entityRes.detail || '未知错误')}）`);
    if (chapterRes.kind === 'ok') setChapters(chapterRes.chapters);
    if (roomRes.kind === 'ok') {
      // The theatre owns automatic simulation rooms only. Author-driven
      // group_chat/collaboration rooms live in the existing conversation page.
      const nextRooms = roomRes.value.rooms.filter(
        (room) => (room.room_mode ?? 'simulation') === 'simulation',
      );
      setRooms(nextRooms);
      setActiveGroupId((prev) => {
        if (
          initialGroupId
          && appliedInitialGroupIdRef.current !== initialGroupId
          && nextRooms.some((r) => r.group_id === initialGroupId)
        ) {
          appliedInitialGroupIdRef.current = initialGroupId;
          return initialGroupId;
        }
        if (prev && nextRooms.some((r) => r.group_id === prev)) return prev;
        return nextRooms[0]?.group_id ?? null;
      });
    } else {
      failures.push(`推演室列表（${authorErrorDetail(roomRes.detail)}）`);
    }
    if (failures.length > 0) {
      setNotice(`部分数据读取失败：${failures.join('、')}`);
    }
  }, [initialGroupId, projectId]);

  useEffect(() => {
    const onChanged = () => { void refreshRooms(); };
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(SIMULATIONS_CHANGED_EVENT, onChanged);
  }, [refreshRooms]);

  useEffect(() => {
    if (
      initialGroupId
      && appliedInitialGroupIdRef.current !== initialGroupId
      && rooms.some((r) => r.group_id === initialGroupId)
    ) {
      appliedInitialGroupIdRef.current = initialGroupId;
      setActiveGroupId(initialGroupId);
      setConvergence(null);
    }
  }, [initialGroupId, rooms]);

  // Keep a late room response, old selection or prior convergence out of
  // the next room, including identical actor and turn ids across projects.
  const roomKey = JSON.stringify([projectId, activeGroupId]);
  const roomRef = useRef(roomKey);
  useEffect(() => {
    roomRef.current = roomKey;
    setPicked([]);
    setProposalId('');
    setActiveRoom(null);
    setEvents([]);
    setConvergence(null);
    return () => { roomRef.current = ''; };
  }, [roomKey]);

  const refreshActive = useCallback(async () => {
    if (roomKey !== roomRef.current) return;
    const seq = ++activeSeqRef.current;
    if (!activeGroupId) {
      setActiveRoom(null);
      setEvents([]);
      return;
    }
    const [roomRes, eventRes] = await Promise.all([
      fetchSimulationRoom(projectId, activeGroupId),
      fetchSimulationEvents(projectId, activeGroupId, includePrivate),
    ]);
    if (seq !== activeSeqRef.current || roomKey !== roomRef.current) return;
    if (
      roomRes.kind === 'ok' && roomRes.value.project_id === projectId && roomRes.value.group_id === activeGroupId
      && (roomRes.value.room_mode ?? 'simulation') === 'simulation'
    ) {
      setActiveRoom(roomRes.value);
      const nextPaused: Record<string, boolean> = {};
      for (const actorId of roomRes.value.paused_actors ?? []) {
        nextPaused[actorId] = true;
      }
      setPausedActors(nextPaused);
      if (eventRes.kind === 'ok' && eventRes.value.project_id === projectId && eventRes.value.group_id === activeGroupId) {
        setEvents(eventRes.value.events);
      } else {
        setEvents([]);
        setNotice(eventRes.kind === 'ok' ? '无法核对推演记录，请重新打开。' : '读取推演记录失败。' + authorErrorDetail(eventRes.detail));
      }
    } else if (roomRes.kind === 'ok') {
      setActiveRoom(null);
      setEvents([]);
    } else {
      setNotice(`读取推演室失败：${authorErrorDetail(roomRes.detail)}`);
    }
  }, [activeGroupId, includePrivate, projectId, roomKey]);

  useEffect(() => {
    appliedInitialGroupIdRef.current = null;
    setActiveGroupId(null);
    setConvergence(null);
    setPausedActors({});
    setConfirmDeleteRoom(false);
    setConfirmDeleteSelectedPreset(false);
    void refreshRooms();
  }, [projectId, refreshRooms]);

  useEffect(() => {
    void refreshActive();
  }, [refreshActive]);

  const updateCastRow = (index: number, patch: Partial<SimulationCastMember>) => {
    setDraftCast((prev) => prev.map((row, idx) => (idx === index ? { ...row, ...patch } : row)));
  };

  const addCustomAgentToCast = (agent: CustomAgent) => {
    setDraftCast((prev) => {
      if (prev.some((row) => row.actor_id === agent.agent_id)) return prev;
      return [
        ...prev,
        {
          actor_id: agent.agent_id,
          role_kind: agent.role_kind,
          name: agent.name,
          entity_id: agent.entity_id,
          persona_prompt: agent.persona_prompt,
          model: agent.model,
          max_requests: agent.max_requests,
        },
      ];
    });
  };

  const handleCreate = async () => {
    if (draftCast.length === 0) {
      setNotice('至少需要添加 1 名成员才能创建推演室。');
      return;
    }
    const unboundCharacter = draftCast.find((role) => role.role_kind === 'character' && !role.entity_id?.trim());
    if (unboundCharacter) {
      setNotice(`角色成员「${unboundCharacter.name}」必须绑定真实人物设定后才能创建推演室，请先在下方选择人物设定。`);
      return;
    }
    const cast: SimulationCastMember[] = draftCast.map((role, idx) => {
      const safeId = (role.actor_id || `actor_${idx}`).replace(/[^a-zA-Z0-9_.-]/g, '_');
      return { ...role, actor_id: safeId, entity_id: role.entity_id?.trim() ?? '' };
    });
    setBusy(true);
    setNotice(null);
    const res = await createSimulationRoom(projectId, {
      title: newTitle.trim() || '新场次推演',
      room_mode: 'simulation',
      ...(newChapterId ? { chapter_id: newChapterId } : {}),
      scene_goal: newGoal.trim(),
      topology_kind: newTopology,
      max_rounds: newMaxRounds,
      preset_id: newPresetId,
      cast,
    });
    setBusy(false);
    if (res.kind !== 'ok') {
      setNotice(`创建推演室失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    setCreateOpen(false);
    setActiveGroupId(res.value.group_id);
    setConvergence(null);
    notifySimulationsChanged();
    await refreshRooms();
  };

  const handleSaveAsPreset = async () => {
    if (!newTitle.trim() || draftCast.length === 0) {
      setNotice('保存预设前请填写标题并至少保留 1 名成员。');
      return;
    }
    setBusy(true);
    setNotice(null);
    const res = await createSimulationPreset(projectId, {
      title: newTitle.trim(),
      description: newGoal.trim() || `自定义 ${TOPOLOGY_LABELS[newTopology]} 团队`,
      topology_kind: newTopology,
      max_rounds: newMaxRounds,
      recommended_roles: draftCast,
    });
    setBusy(false);
    if (res.kind !== 'ok') {
      setNotice(`保存预设失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    setNewPresetId(res.value.preset_id);
    setNotice(`已保存预设「${res.value.title}」。`);
    notifySimulationsChanged();
    await refreshRooms();
  };

  const handleDeletePreset = async (presetId: string) => {
    setBusy(true);
    const res = await deleteSimulationPreset(projectId, presetId);
    setBusy(false);
    setConfirmDeletePresetId(null);
    setConfirmDeleteSelectedPreset(false);
    if (res.kind !== 'ok') {
      setNotice(`删除预设失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    if (newPresetId === presetId) setNewPresetId('');
    notifySimulationsChanged();
    await refreshRooms();
  };

  const handleResetPresets = async () => {
    setBusy(true);
    const res = await resetSimulationPresets(projectId);
    setBusy(false);
    if (res.kind === 'ok') {
      setPresets(res.value.presets);
      setNotice('已恢复默认预设模板。');
      notifySimulationsChanged();
    } else {
      setNotice(`恢复失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleDeleteRoom = async () => {
    if (!activeGroupId || busy) return;
    setBusy(true);
    const res = await deleteSimulationRoom(projectId, activeGroupId);
    setBusy(false);
    setConfirmDeleteRoom(false);
    if (res.kind !== 'ok') {
      setNotice(`删除推演室失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    setActiveGroupId(null);
    setActiveRoom(null);
    setEvents([]);
    setConvergence(null);
    setNotice('已删除推演室。');
    notifySimulationsChanged();
    await refreshRooms();
  };

  const handleStep = async () => {
    if (!activeGroupId || busy) return;
    setBusy(true);
    setNotice(null);
    const res = await stepSimulationRoom(projectId, activeGroupId);
    setBusy(false);
    if (res.kind !== 'ok') {
      setNotice(`推进回合失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    if (res.value.status === 'failed') {
      setNotice(`推演失败：${res.value.error || '未知错误'}`);
    } else if (res.value.breaker_tripped) {
      setNotice('已达到本轮限制，推演暂停。请查看进展后决定是否继续。');
    } else if (res.value.resource_warnings.length > 0) {
      setNotice(`资源与连续性提醒：${res.value.resource_warnings.join('；')}`);
    }
    await refreshActive();
  };

  const handleInterject = async () => {
    if (!activeGroupId || !interjectText.trim() || busy) return;
    setBusy(true);
    const res = await interjectSimulationRoom(projectId, activeGroupId, interjectText.trim());
    setBusy(false);
    if (res.kind !== 'ok') {
      setNotice(`导演干预失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    setInterjectText('');
    await refreshActive();
  };

  const handleCancel = async () => {
    streamAbortRef.current?.abort();
    if (!activeGroupId) return;
    const res = await cancelSimulationRoom(projectId, activeGroupId);
    if (res.kind === 'ok' && res.value.cancelled > 0) {
      setNotice('已发送停止指令。');
    }
  };

  const handleRunAll = async () => {
    if (!activeGroupId || busy) return;
    setBusy(true);
    setNotice('正在启动连续推演…');
    const controller = new AbortController();
    streamAbortRef.current = controller;
    const res = await runSimulationRoomStream(projectId, activeGroupId, {
      signal: controller.signal,
      onStep: (step) => {
        setNotice(`已完成第 ${step.step} / ${step.limit} 步…`);
        void refreshActive();
      },
    });
    streamAbortRef.current = null;
    setBusy(false);
    if (res.kind !== 'ok') {
      setNotice(`连续推演失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    if (res.value.status === 'failed') {
      setNotice(`推演失败：${res.value.error || '未知错误'}`);
    } else if (res.value.breaker_tripped) {
      setNotice('已达到本轮限制，连续推演已暂停。');
    } else if (res.value.status === 'cancelled') {
      setNotice('连续推演已取消。');
    } else if (res.value.status === 'incomplete') {
      setNotice('已到本段推演的步数上限，暂时没有结论。请查看进展后再继续。');
    } else {
      setNotice(`连续推演已完成（共执行 ${res.value.steps_executed} 步）。`);
    }
    await refreshActive();
  };

  const handleProposeBlueprint = async () => {
    if (!activeGroupId || !activeRoom?.chapter_id || proposingBlueprint) return;
    setProposalId('');
    setProposingBlueprint(true);
    setNotice(null);
    const res = await proposeBlueprintFromConvergence(projectId, activeGroupId, {
      chapter_id: activeRoom.chapter_id,
    });
    setProposingBlueprint(false);
    if (roomRef.current !== roomKey) return;
    if (res.kind !== 'ok') {
      setNotice(`保存蓝图提案失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    const { chapter_id, proposal, group_id } = res.value;
    if (group_id !== activeGroupId || chapter_id !== activeRoom.chapter_id
      || proposal?.scope_key !== 'chapter:' + chapter_id || !proposal.id || proposal.status !== 'proposed') {
      setNotice('建议结果待核对，请在版本管理中查看。');
      return;
    }
    setProposalId(proposal.id);
    setNotice('已将 ' + res.value.scene_beats_added + ' 个节拍存为本章建议，尚未采用。');
  };

  const handleTogglePause = async (actorId: string) => {
    if (!activeGroupId) return;
    const isPaused = Boolean(pausedActors[actorId]);
    const res = isPaused
      ? await resumeSimulationActor(projectId, activeGroupId, actorId)
      : await pauseSimulationActor(projectId, activeGroupId, actorId);
    if (res.kind === 'ok') {
      setPausedActors((prev) => ({ ...prev, [actorId]: !isPaused }));
    } else {
      setNotice(`操作失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleRewind = async (targetTurnSeq: number) => {
    if (!activeGroupId) return;
    const res = await rewindSimulationRoom(projectId, activeGroupId, targetTurnSeq);
    if (res.kind === 'ok') {
      setNotice(`已回退到回合 #${res.value.turn_seq}（新分支编号 ${res.value.branch_epoch}）。`);
      await refreshActive();
    } else {
      setNotice(`回退失败：${authorErrorDetail(res.detail)}`);
    }
  };

  const handleConverge = async () => {
    if (!activeGroupId || busy) return;
    setBusy(true);
    const res = await convergeSimulationRoom(projectId, activeGroupId);
    setBusy(false);
    if (res.kind !== 'ok') {
      setNotice(`整理节拍失败：${authorErrorDetail(res.detail)}`);
      return;
    }
    if (roomRef.current !== roomKey || res.value.draft.group_id !== activeGroupId) return;
    setConvergence(res.value);
  };

  const canBring = Boolean(onOpenAppLink && activeRoom?.chapter_id && activeRoom.project_id === projectId
    && activeRoom.group_id === activeGroupId);
  const pickKey = (event: SimulationStageEvent) => JSON.stringify([
    roomKey, activeRoom?.chapter_id, event.key, event.revision, event.value.name, event.value.public_text,
  ]);
  const isPublicLine = (event: SimulationStageEvent) =>
    event.visibility === 'public' && (!event.value.visibility || event.value.visibility === 'public')
    && Boolean(event.value.public_text?.trim());
  const chosen = events.filter(event => isPublicLine(event) && picked.includes(pickKey(event)));
  const bringBack = () => {
    if (!canBring || !activeRoom || !chosen.length || busy) return;
    const text = chosen.map(event => {
      const name = event.value.name || activeRoom.cast.find(actor => actor.actor_id === event.actor_id)?.name;
      return (name ? name + '：' : '') + event.value.public_text;
    }).join('\n');
    openCreativeHandoff({ kind:'stage', projectId, chapterId:activeRoom.chapter_id, text, source:activeRoom.title }, onOpenAppLink);
  };

  const selectedActor = activeRoom?.cast.find((m) => m.actor_id === selectedActorId) ?? null;
  const blackboardEvents = events.filter((event) => event.visibility === 'public');
  const privateEvents = events.filter((event) => event.visibility !== 'public');

  return (
    <section
      aria-label="推演剧场"
      data-testid="simulation-stage-workspace"
      className="flex h-full min-h-0 min-w-0 flex-col bg-surface"
    >
      <header className={cn('flex min-h-14 shrink-0 flex-wrap items-center gap-3 border-b border-line-soft bg-surface py-2', docked ? 'px-3' : 'px-5')}>
        {!docked ? (
          <div className="min-w-0">
            <h1 className="text-display font-semibold tracking-tight text-ink">推演剧场</h1>
            <p className="text-meta text-ink-3">角色演绎剧场 · 多智能体扮演对话演练</p>
          </div>
        ) : null}
        <span className="rounded-chip border border-line-soft bg-inset px-2 py-1 text-meta font-medium text-ink-2">
          {activeRoom ? '剧情推演' : '仅供推演'}
        </span>
        <select
          aria-label="选择推演室"
          value={activeGroupId ?? ''}
          onChange={(event) => {
            setActiveGroupId(event.target.value || null);
            setConvergence(null);
            setConfirmDeleteRoom(false);
          }}
          className="h-8 max-w-64 rounded-control border border-line bg-inset px-2 text-ui text-ink outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {rooms.length === 0 ? <option value="">暂无推演室</option> : null}
          {rooms.map((room) => (
            <option key={room.group_id} value={room.group_id}>
              {room.title}（{TOPOLOGY_LABELS[room.topology_kind] ?? room.topology_kind}）
            </option>
          ))}
        </select>

        {activeRoom ? (
          confirmDeleteRoom ? (
            <div className="flex items-center gap-1">
              <Button size="xs" variant="danger" disabled={busy} onClick={() => void handleDeleteRoom()}>
                确认删除
              </Button>
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => setConfirmDeleteRoom(false)}>
                取消
              </Button>
            </div>
          ) : (
            <Button
              size="xs"
              variant="quiet"
              className="text-red hover:bg-red-tint"
              aria-label="删除当前推演室"
              onClick={() => setConfirmDeleteRoom(true)}
            >
              <Trash className="size-3" aria-hidden />
              删除
            </Button>
          )
        ) : null}

        <div className="ml-auto flex flex-wrap items-center gap-2">
          <details className="relative">
            <summary className="flex h-8 cursor-pointer list-none items-center gap-1 rounded-control px-2 text-ui text-ink-2 hover:bg-hover [&::-webkit-details-marker]:hidden">
              更多
            </summary>
            <div className="absolute right-0 top-full z-30 mt-1 w-64 space-y-2 rounded-control border border-line bg-surface p-3 shadow-overlay">
              <p className="flex items-start gap-1 text-meta text-ink-3">
                <Lock className="mt-1 size-3 shrink-0" aria-hidden />
                角色只看到自己知道的信息。
              </p>
              <label className="flex cursor-pointer items-center gap-2 rounded-control px-1 py-1 text-ui text-ink-2 hover:bg-hover">
                <input
                  type="checkbox"
                  checked={includePrivate}
                  onChange={(event) => setIncludePrivate(event.target.checked)}
                />
                显示私有/导演视角
              </label>
              <Button size="sm" variant="quiet" className="w-full justify-start" onClick={() => setAgentDialogOpen(true)}>
                <Plus className="size-3" aria-hidden />
                新建智能体
              </Button>
            </div>
          </details>
          <Button size="sm" variant="accent" onClick={() => setCreateOpen((open) => !open)}>
            {createOpen ? '取消新建' : '新建推演室'}
          </Button>
        </div>
      </header>

      <div className={cn('flex min-h-0 flex-1 flex-col gap-3', docked ? 'p-3' : 'p-4')}>
        {notice ? (
          <p role="status" className="shrink-0 rounded-control bg-orange-tint px-3 py-1 text-meta text-orange">
            {notice}
          </p>
        ) : null}

        {createOpen ? (
          <StageCreateRoomForm
            projectId={projectId}
            newTitle={newTitle}
            newGoal={newGoal}
            newTopology={newTopology}
            newMaxRounds={newMaxRounds}
            newPresetId={newPresetId}
            newChapterId={newChapterId}
            presets={presets}
            chapters={chapters}
            entities={entities}
            customAgents={customAgents}
            draftCast={draftCast}
            busy={busy}
            confirmDeleteSelectedPreset={confirmDeleteSelectedPreset}
            onTitleChange={setNewTitle}
            onGoalChange={setNewGoal}
            onTopologyChange={setNewTopology}
            onMaxRoundsChange={setNewMaxRounds}
            onPresetChange={(id) => {
              setNewPresetId(id);
              setConfirmDeleteSelectedPreset(false);
              const preset = presets.find((p) => p.preset_id === id);
              if (preset) loadPresetIntoDraft(preset);
            }}
            onChapterChange={setNewChapterId}
            onToggleDeleteSelectedPreset={setConfirmDeleteSelectedPreset}
            onDeletePreset={(id) => { void handleDeletePreset(id); }}
            onSaveAsPreset={() => { void handleSaveAsPreset(); }}
            onCreate={() => { void handleCreate(); }}
            onAddCustomAgent={addCustomAgentToCast}
            onAddEmptyMember={() => setDraftCast((prev) => [...prev, makeEmptyCastRow(prev.length)])}
            onUpdateCastRow={updateCastRow}
            onRemoveCastRow={(index) => setDraftCast((prev) => prev.filter((_, idx) => idx !== index))}
          />
        ) : null}

        {!activeRoom ? (
          <div className="grid flex-1 place-content-center gap-3 text-center text-ink-2">
            <p className="text-title font-medium text-ink">选择现有阵容，或自己安排角色，开始推演</p>
            <p className="mx-auto max-w-[60ch] text-balance text-ui text-ink-3">
              每个角色只看到自己知道的事和自己的笔记。智能体会保存在本项目中，可随时增删。
            </p>
            {presets.length === 0 ? (
              <div className="flex items-center justify-center gap-2">
                <Button size="sm" variant="accent" onClick={() => setCreateOpen(true)}>
                  自定义创建推演室
                </Button>
                <Button size="sm" variant="quiet" disabled={busy} onClick={() => void handleResetPresets()}>
                  <Refresh className="size-3" aria-hidden />
                  恢复默认预设
                </Button>
              </div>
            ) : (
              <>
                <div className="mx-auto grid max-w-[760px] gap-2 sm:grid-cols-2">
                  {presets.map((preset) => (
                    <div
                      key={preset.preset_id}
                      className="group relative flex flex-col rounded-card border border-line bg-surface p-3.5 text-left transition-colors hover:border-line-strong hover:bg-hover"
                    >
                      <button
                        type="button"
                        onClick={() => {
                          loadPresetIntoDraft(preset);
                          setCreateOpen(true);
                        }}
                        className="flex-1 text-left"
                      >
                        <div className="flex items-center gap-2 pr-14">
                          <span className="text-ui font-medium text-ink">{preset.title}</span>
                          {!preset.is_builtin ? (
                            <span className="rounded-chip bg-accent-tint px-1 text-meta text-accent-ink">自定义</span>
                          ) : null}
                        </div>
                        <div className="mt-1 text-meta text-ink-2">{preset.description}</div>
                      </button>
                      {confirmDeletePresetId === preset.preset_id ? (
                        <div className="absolute top-2 right-2 flex items-center gap-1 rounded-control bg-surface p-1 shadow-hairline">
                          <Button size="xs" variant="danger" disabled={busy} onClick={() => void handleDeletePreset(preset.preset_id)}>
                            删除
                          </Button>
                          <Button size="xs" variant="quiet" onClick={() => setConfirmDeletePresetId(null)}>
                            取消
                          </Button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          aria-label={`删除预设 ${preset.title}`}
                          title="删除该预设"
                          onClick={() => setConfirmDeletePresetId(preset.preset_id)}
                          className="absolute top-2 right-2 grid size-6 place-items-center rounded-control text-ink-3 opacity-0 transition-opacity hover:bg-red-tint hover:text-red focus-visible:opacity-100 group-hover:opacity-100"
                        >
                          <Trash className="size-3" aria-hidden />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
                <div>
                  <Button size="sm" variant="quiet" className="text-ink-3" disabled={busy} onClick={() => void handleResetPresets()}>
                    <Refresh className="size-3" aria-hidden />
                    恢复缺失的默认预设
                  </Button>
                </div>
              </>
            )}
          </div>
        ) : (
          <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_320px]">
            <div className="flex min-h-0 min-w-0 flex-col gap-2">
              {/* Cast Bar */}
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                {activeRoom.cast.map((member) => {
                  const paused = Boolean(pausedActors[member.actor_id]);
                  const selected = selectedActorId === member.actor_id;
                  const initial = [...member.name.trim()][0] ?? '·';
                  return (
                    <div
                      key={member.actor_id}
                      className={cn(
                        'inline-flex items-center gap-2 rounded-full border px-2 py-1 text-meta transition-colors',
                        selected
                          ? 'border-accent-ring bg-accent-tint text-accent-ink'
                          : 'border-line bg-surface text-ink',
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => setSelectedActorId(selected ? null : member.actor_id)}
                        className="inline-flex items-center gap-1 font-medium"
                      >
                        <span
                          aria-hidden
                          className={cn(
                            'grid size-5 shrink-0 place-items-center rounded-full text-meta font-semibold',
                            member.role_kind === 'director'
                              ? 'bg-accent text-accent-foreground'
                              : 'bg-hover-2 text-ink',
                          )}
                        >
                          {initial}
                        </span>
                        <span>{member.name}</span>
                        <span className="rounded-chip bg-inset px-1 text-meta text-ink-3">
                          {ROLE_LABELS[member.role_kind] ?? member.role_kind}
                        </span>
                        <span className="font-mono text-meta text-ink-3">
                          {member.max_requests ?? 8}
                        </span>
                      </button>
                      {member.role_kind !== 'director' ? (
                        <button
                          type="button"
                          onClick={() => void handleTogglePause(member.actor_id)}
                          className={cn(
                            'rounded-full px-2 py-1 text-meta transition-colors hover:bg-hover',
                            paused ? 'bg-orange-tint text-orange' : 'text-ink-2',
                          )}
                          title={paused ? '恢复该角色' : '暂停该角色'}
                        >
                          {paused ? '已暂停' : '暂停'}
                        </button>
                      ) : null}
                    </div>
                  );
                })}
                <span className="ml-auto font-mono text-meta text-ink-3">
                  第 {activeRoom.turn_seq ?? 0} 回合 · {runStatusLabel(activeRoom.group_status ?? activeRoom.status)}
                </span>
              </div>

              {selectedActor ? (
                <div className="shrink-0 rounded-control border border-line bg-accent-tint/40 px-3 py-2 text-meta text-ink-2">
                  <strong className="text-ink">{selectedActor.name} 视角概览</strong>
                  <span className="ml-2">人物：{selectedActor.entity_id ? entities.find((entity) => entity.id === selectedActor.entity_id)?.name ?? selectedActor.name : '未指定人物'}</span>
                  <span className="ml-2">最多可请求模型 {selectedActor.max_requests ?? 8} 次</span>
                  {selectedActor.persona_prompt ? (
                    <p className="mt-1 text-ink-3">{selectedActor.persona_prompt}</p>
                  ) : null}
                </div>
              ) : null}

              {/* Stage Feed */}
              <div className="min-h-0 flex-1 space-y-2 overflow-y-auto rounded-card border border-line bg-page p-3">
                {events.length === 0 ? (
                  <p className="text-ui text-ink-3">点击「推进下一回合」开始推演，也可以先写一句导演指令。</p>
                ) : (
                  events.map((event) => {
                    const text = event.value.public_text || event.value.monologue || (event.value.warnings ?? []).join('；');
                    if (!text.trim()) return null;
                    const roundIndex = typeof event.value.round_index === 'number' ? event.value.round_index : null;
                    return (
                      <article
                        key={`${event.key}:${event.revision}`}
                        className={cn(
                          'rounded-control border p-3 text-ui',
                          event.visibility === 'public'
                            ? 'border-line bg-surface'
                            : event.visibility === 'private'
                              ? 'border-orange/40 bg-orange-tint/40'
                              : 'border-accent/40 bg-accent-tint/40',
                        )}
                      >
                        <div className="mb-1 flex items-center gap-2 text-meta text-ink-3">
                          <span className="font-medium text-ink">{event.value.name || activeRoom.cast.find((member) => member.actor_id === event.actor_id)?.name || '推演成员'}</span>
                          <span className="rounded-chip bg-hover px-1">
                            {VISIBILITY_LABELS[event.visibility] ?? event.visibility}
                          </span>
                          {roundIndex !== null ? <span>回合 #{roundIndex}</span> : null}
                          {event.key.startsWith('turn:') && roundIndex !== null ? (
                            <button
                              type="button"
                              onClick={() => void handleRewind(roundIndex)}
                              className="ml-auto rounded-chip px-2 py-1 text-ink-2 hover:bg-hover"
                            >
                              回退到此
                            </button>
                          ) : null}
                        </div>
                        <p className="whitespace-pre-wrap text-ink">{text}</p>
                        {canBring && isPublicLine(event) && (
                          <label className="mt-2 inline-flex cursor-pointer items-center gap-2 text-meta text-ink-2">
                            <input type="checkbox" checked={picked.includes(pickKey(event))}
                              aria-label={'选入备选 · ' + (event.value.name || '推演成员') + ' · ' + text.slice(0, 24)}
                              onChange={e => {
                                const key = pickKey(event);
                                const checked = e.currentTarget.checked;
                                setPicked(prev => checked ? [...prev, key] : prev.filter(item => item !== key));
                              }}/>
                            选入备选
                          </label>
                        )}
                        {(event.value.resource_warnings ?? []).length > 0 ? (
                          <p className="mt-1 text-meta text-orange">
                            风险提醒：{(event.value.resource_warnings ?? []).join('；')}
                          </p>
                        ) : null}
                      </article>
                    );
                  })
                )}
              </div>

              {canBring && events.some(isPublicLine) && (
                <div className="flex flex-wrap items-center gap-2 pt-2">
                  <Button size="sm" variant="secondary" disabled={busy || !chosen.length} onClick={bringBack}>作为备选带回</Button>
                  <span className="text-meta text-ink-2" role="status">
                    只带回勾选的 {chosen.length} 段公开演绎，作为本章的假设。
                  </span>
                </div>
              )}
              {/* Director Interjection Bar */}
              <div className="flex shrink-0 flex-wrap items-center gap-2 pt-1">
                <div className="composer-pill-ring min-w-0 flex-1 rounded-full">
                  <div className="flex min-h-10 items-center gap-2 rounded-full bg-surface pr-2 pl-4">
                    <input
                      aria-label="导演干预指令"
                      placeholder="随时插话改变变量（如：此时门外突然响起警报）…"
                      value={interjectText}
                      onChange={(e) => setInterjectText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey) {
                          e.preventDefault();
                          void handleInterject();
                        }
                      }}
                      className="h-9 min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3"
                    />
                    <Button
                      size="xs"
                      variant="quiet"
                      className="rounded-full"
                      disabled={busy || !interjectText.trim()}
                      onClick={() => void handleInterject()}
                    >
                      发送指令
                    </Button>
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="accent"
                  className="h-10 rounded-full px-4"
                  disabled={busy}
                  onClick={() => void handleStep()}
                >
                  <Play className="size-3" aria-hidden />
                  推进下一回合
                </Button>
                {busy ? (
                  <Button
                    size="sm"
                    variant="quiet"
                    className="h-10 rounded-full px-4"
                    onClick={() => void handleCancel()}
                  >
                    取消
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    variant="secondary"
                    className="h-10 rounded-full px-4"
                    onClick={() => void handleRunAll()}
                  >
                    连续推演
                  </Button>
                )}
              </div>
            </div>

            {/* Right Settlement Inspector */}
            <aside className="flex min-h-0 flex-col gap-3 rounded-card border border-line bg-page p-3">
              <div
                role="tablist"
                aria-label="推演检查栏"
                className="flex shrink-0 items-center gap-1 rounded-control border border-line-soft bg-inset p-1"
              >
                {([
                  ['draft', '节拍草案'],
                  ['blackboard', '共享黑板'],
                  ['notes', '私有笔记'],
                ] as const).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    aria-selected={inspectorTab === id}
                    onClick={() => setInspectorTab(id)}
                    className={cn(
                      'flex-1 rounded-chip px-2 py-1 text-meta font-medium transition-colors',
                      inspectorTab === id
                        ? 'bg-surface text-ink shadow-hairline'
                        : 'text-ink-2 hover:text-ink',
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {inspectorTab === 'draft' ? (
                <>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-meta text-ink-3">仅生成只读草案，不直接修改设定。</span>
                    <Button size="xs" variant="accent" disabled={busy} onClick={() => void handleConverge()}>
                      提炼节拍
                    </Button>
                  </div>
                  <p className="flex items-center gap-1 rounded-control bg-orange-tint p-2 text-meta text-orange">
                    <WarningTriangle className="size-3 shrink-0" aria-hidden />
                    <span>回到之前的回合只会改变这场对话，已经执行的其他操作不会撤销。</span>
                  </p>
                  {!convergence ? (
                    <p className="text-meta text-ink-3">
                      点击「提炼节拍」，把对话中的冲突和转折整理成草案。故事设定不会改变。
                    </p>
                  ) : (
                    <div className="min-h-0 flex-1 space-y-3 overflow-y-auto text-meta">
                      <div>
                        <h3 className="mb-1 font-medium text-ink">微节拍草案（{convergence.draft.scene_beats.length}）</h3>
                        <ul className="space-y-2">
                          {convergence.draft.scene_beats.map((beat) => (
                            <li key={beat.beat_id} className="rounded-control border border-line bg-surface p-2">
                              <div className="font-medium text-ink">
                                【{beatKindLabel(beat.beat_kind)}】{beat.title}
                              </div>
                              {beat.subtext ? <p className="mt-1 text-ink-3">{beat.subtext}</p> : null}
                            </li>
                          ))}
                        </ul>
                      </div>
                      {convergence.draft.resource_warnings.length > 0 ? (
                        <div className="rounded-control bg-orange-tint p-2 text-orange">
                          {convergence.draft.resource_warnings.join('；')}
                        </div>
                      ) : null}
                      {activeRoom.chapter_id ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          className="w-full"
                          disabled={proposingBlueprint || busy}
                          onClick={() => void handleProposeBlueprint()}
                        >
                          {proposingBlueprint ? '正在保存提案…' : '保存为本章蓝图提案'}
                        </Button>
                      ) : null}
                      {canBring && proposalId && (
                        <Button variant="secondary" size="sm" className="w-full" onClick={() => onOpenAppLink?.({
                          kind:'blueprint-chapter', chapterId:activeRoom.chapter_id, tab:'plan', reviewId:proposalId,
                        })}>核对本章建议</Button>
                      )}
                      {onSendToWriter ? (
                        <Button
                          size="sm"
                          variant="accent"
                          className="w-full"
                          onClick={() => onSendToWriter(convergence.prose_prompt)}
                        >
                          交给主执笔起草
                        </Button>
                      ) : null}
                    </div>
                  )}
                </>
              ) : inspectorTab === 'blackboard' ? (
                <div className="min-h-0 flex-1 space-y-2 overflow-y-auto text-meta">
                  {blackboardEvents.length === 0 ? (
                    <p className="text-ink-3">共享黑板暂无公开记录。</p>
                  ) : (
                    blackboardEvents.map((event) => {
                      const text = event.value.public_text || (event.value.warnings ?? []).join('；');
                      if (!text.trim()) return null;
                      return (
                        <div key={`bb:${event.key}:${event.revision}`} className="rounded-control border border-line bg-surface p-2">
                          <div className="mb-1 flex items-center gap-2 text-ink-3">
                            <span className="font-medium text-ink">{event.value.name || activeRoom.cast.find((member) => member.actor_id === event.actor_id)?.name || '推演成员'}</span>
                            <span className="font-mono">r{event.revision}</span>
                          </div>
                          <p className="whitespace-pre-wrap text-ink-2">{text}</p>
                        </div>
                      );
                    })
                  )}
                </div>
              ) : (
                <div className="min-h-0 flex-1 space-y-2 overflow-y-auto text-meta">
                  {!includePrivate ? (
                    <p className="text-ink-3">开启「更多」里的「显示私有/导演视角」后可查看隔离的角色独白与导演指令。</p>
                  ) : privateEvents.length === 0 ? (
                    <p className="text-ink-3">暂无角色笔记或系统提醒。</p>
                  ) : (
                    privateEvents.map((event) => {
                      const text = event.value.monologue || event.value.public_text || (event.value.warnings ?? []).join('；');
                      if (!text.trim()) return null;
                      return (
                        <div key={`pn:${event.key}:${event.revision}`} className="rounded-control border border-line bg-surface p-2">
                          <div className="mb-1 flex items-center gap-2 text-ink-3">
                            <span className="font-medium text-ink">{event.value.name || activeRoom.cast.find((member) => member.actor_id === event.actor_id)?.name || '推演成员'}</span>
                            <span className="rounded-chip bg-accent-tint px-1 text-accent-ink">
                              {VISIBILITY_LABELS[event.visibility] ?? event.visibility}
                            </span>
                          </div>
                          <p className="whitespace-pre-wrap text-ink-2">{text}</p>
                        </div>
                      );
                    })
                  )}
                </div>
              )}
            </aside>
          </div>
        )}
      </div>

      {agentDialogOpen ? (
        <CustomAgentDialog
          projectId={projectId}
          onClose={() => setAgentDialogOpen(false)}
          onSaved={(saved) => {
            if (saved && createOpen) addCustomAgentToCast(saved);
          }}
        />
      ) : null}
    </section>
  );
}
