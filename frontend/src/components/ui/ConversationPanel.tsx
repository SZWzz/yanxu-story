import { useEffect, useRef, useState } from 'react';
import {
  ArrowDown,
  Check,
  EditPencil,
  Filter,
  Group,
  NavArrowDown,
  NavArrowUp,
  Plus,
  Search,
  SidebarCollapse,
  Xmark,
} from 'iconoir-react';
import { Button } from './Button';
import { StatusPill } from './StatusPill';
import { GlideMenu } from './GlideMenu';
import { ConversationActions, type SidebarSessionActionResult } from './ConversationActions';
import type { SidebarTask } from './SidebarNav';
import type { ArchiveFilter, SessionAttention } from '../../services/agent';
import {
  SIMULATIONS_CHANGED_EVENT,
  fetchCustomAgents,
  fetchSimulationRooms,
  type CustomAgent,
  type SimulationRoleKind,
  type SimulationRoom,
} from '../../services/simulations';
import { CustomAgentDialog } from '../../features/simulation/CustomAgentDialog';
import { groupChatRoomIdFromTab } from '../../domain/groupChat';
import {
  CHAT_DEFAULTS_CHANGED_EVENT,
  getDefaultNewChatAgent,
  setDefaultNewChatAgent,
} from '../../state/chatDefaults';

const AGENT_ROLE_LABELS: Record<SimulationRoleKind, string> = {
  director: '导演',
  character: '角色',
  analyst: '审校分析',
  critic: '节奏编辑',
};

function formatRelativeAge(unixSeconds?: number): string {
  if (typeof unixSeconds !== 'number' || !Number.isFinite(unixSeconds) || unixSeconds <= 0) return '';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - unixSeconds));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}分`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}小时`;
  return `${Math.floor(diffSec / 86400)}天`;
}
import { cn } from '../../lib/utils';

const ATTENTION_LABEL: Record<SessionAttention, string> = {
  waiting: '等你的确认',
  running: '正在执行',
  unknown: '结果未确认',
  failed: '失败了',
};

const ATTENTION_DOT: Record<SessionAttention, string> = {
  waiting: 'bg-orange',
  running: 'bg-ink-3',
  unknown: 'bg-orange',
  failed: 'bg-red',
};

const ARCHIVE_LABELS: Record<ArchiveFilter, string> = {
  active: '进行中',
  archived: '已归档',
  all: '全部',
};

const AVATAR_TONES = [
  'bg-accent text-accent-foreground',
  'bg-hover-2 text-ink',
  'bg-orange-tint text-orange',
  'bg-green-tint text-green',
];

export interface NewTaskAgentTarget {
  agentId: string;
  name: string;
  roleKind?: SimulationRoleKind;
}

export interface ConversationPanelProps {
  projectId: string;
  projectName: string;
  tasks: readonly SidebarTask[];
  taskCount?: number;
  selectedTaskId: string | null;
  searchValue: string;
  onSearchChange: (value: string) => void;
  archive?: ArchiveFilter;
  onArchiveChange?: (value: ArchiveFilter) => void;
  onSetTaskArchived?: (taskId: string, archived: boolean) => Promise<SidebarSessionActionResult>;
  onDeleteTask?: (taskId: string) => Promise<SidebarSessionActionResult>;
  onSelectTask: (taskId: string) => void;
  onNewTask: (targetAgent?: NewTaskAgentTarget | null) => void;
  onOpenStage: (groupId?: string) => void;
  /** Hermes-style ordinary group chat surface; its rooms are separate from simulation theatre. */
  onOpenGroupChat?: (groupId?: string, create?: boolean) => void;
  newTaskPending?: boolean;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
}

/**
 * Second-column conversation panel shown exclusively on the `对话` workspace.
 * Displays real `群聊` simulation rooms (`fetchSimulationRooms`) and real
 * single-agent sessions grouped under `主执笔 Agent` — zero mock items.
 */
export function ConversationPanel({
  projectId,
  projectName,
  tasks,
  taskCount,
  selectedTaskId,
  searchValue,
  onSearchChange,
  archive = 'active',
  onArchiveChange,
  onSetTaskArchived,
  onDeleteTask,
  onSelectTask,
  onNewTask,
  onOpenStage,
  onOpenGroupChat,
  newTaskPending = false,
  loading = false,
  error = null,
  onRetry,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
}: ConversationPanelProps) {
  const conversations = Math.max(taskCount ?? 0, tasks.length);
  const [groupsExpanded, setGroupsExpanded] = useState(true);
  const [agentsExpanded, setAgentsExpanded] = useState(true);
  const [writerCardExpanded, setWriterCardExpanded] = useState(true);
  const [filterOpen, setFilterOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(Boolean(searchValue.trim()));
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [roomsState, setRoomsState] = useState<
    { kind: 'loading' } | { kind: 'ready'; rooms: SimulationRoom[] } | { kind: 'failed' }
  >({ kind: 'loading' });
  const [defaultAgentMeta, setDefaultAgentMeta] = useState<{ name: string; color: string }>({
    name: '主执笔 Agent',
    color: 'accent',
  });
  const [agents, setAgents] = useState<CustomAgent[]>([]);
  const [agentDialog, setAgentDialog] = useState<{ open: boolean; agent: CustomAgent | null }>({
    open: false,
    agent: null,
  });
  const [newMenuOpen, setNewMenuOpen] = useState(false);
  const [selectedNewAgentId, setSelectedNewAgentId] = useState<string | null>(() => getDefaultNewChatAgent(projectId));
  const [expandedAgentIds, setExpandedAgentIds] = useState<Record<string, boolean>>({});

  const searchInputRef = useRef<HTMLInputElement>(null);
  const searchTriggerRef = useRef<HTMLButtonElement>(null);
  const searchWasOpen = useRef(false);
  const newMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setSelectedNewAgentId(getDefaultNewChatAgent(projectId));
    const onDefaults = () => setSelectedNewAgentId(getDefaultNewChatAgent(projectId));
    window.addEventListener(CHAT_DEFAULTS_CHANGED_EVENT, onDefaults);
    return () => window.removeEventListener(CHAT_DEFAULTS_CHANGED_EVENT, onDefaults);
  }, [projectId]);

  useEffect(() => {
    if (!newMenuOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (newMenuRef.current && !newMenuRef.current.contains(event.target as Node)) {
        setNewMenuOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setNewMenuOpen(false);
    };
    window.addEventListener('mousedown', onPointerDown);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('mousedown', onPointerDown);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [newMenuOpen]);

  const activeNewAgent = selectedNewAgentId
    ? agents.find((item) => item.agent_id === selectedNewAgentId) ?? null
    : null;
  const activeTargetName = activeNewAgent?.name ?? defaultAgentMeta.name;
  const activeTargetIndex = activeNewAgent
    ? agents.findIndex((item) => item.agent_id === activeNewAgent.agent_id)
    : -1;

  const chooseNewAgentTarget = (agent: CustomAgent | null, createImmediately: boolean) => {
    const nextId = agent?.agent_id ?? null;
    setSelectedNewAgentId(nextId);
    setDefaultNewChatAgent(projectId, nextId);
    setNewMenuOpen(false);
    if (createImmediately) {
      if (agent) {
        setExpandedAgentIds((prev) => ({ ...prev, [agent.agent_id]: true }));
        onNewTask({ agentId: agent.agent_id, name: agent.name, roleKind: agent.role_kind });
      } else {
        setWriterCardExpanded(true);
        onNewTask(null);
      }
    }
  };

  const agentIdSet = new Set(agents.map((item) => item.agent_id));
  const writerTasks = tasks.filter((task) => !task.customAgentId || !agentIdSet.has(task.customAgentId));
  const tasksByAgentId = new Map<string, SidebarTask[]>();
  for (const task of tasks) {
    if (!task.customAgentId || !agentIdSet.has(task.customAgentId)) continue;
    const list = tasksByAgentId.get(task.customAgentId) ?? [];
    list.push(task);
    tasksByAgentId.set(task.customAgentId, list);
  }
  const groupRooms =
    roomsState.kind === 'ready'
      ? roomsState.rooms.filter(room => room.room_mode === 'group_chat' || room.room_mode === 'collaboration')
      : [];
  const activeGroupRoomId = selectedTaskId ? groupChatRoomIdFromTab(selectedTaskId) : null;

  useEffect(() => {
    let live = true;
    const refresh = () => {
      void Promise.all([
        fetchSimulationRooms(projectId),
        fetchCustomAgents(projectId),
      ]).then(([roomRes, agentRes]) => {
        if (!live) return;
        if (roomRes.kind === 'ok') setRoomsState({ kind: 'ready', rooms: roomRes.value.rooms });
        else setRoomsState({ kind: 'failed' });
        if (agentRes.kind === 'ok') {
          setAgents(agentRes.value.agents);
          if (agentRes.value.default_agent) {
            setDefaultAgentMeta({
              name: agentRes.value.default_agent.name || '主执笔 Agent',
              color: agentRes.value.default_agent.avatar_color || 'accent',
            });
          }
        } else {
          setAgents([]);
        }
      });
    };
    setRoomsState({ kind: 'loading' });
    refresh();
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, refresh);
    return () => {
      live = false;
      window.removeEventListener(SIMULATIONS_CHANGED_EVENT, refresh);
    };
  }, [projectId]);

  useEffect(() => {
    if (searchOpen) searchInputRef.current?.focus();
    else if (searchWasOpen.current) searchTriggerRef.current?.focus();
    searchWasOpen.current = searchOpen;
  }, [searchOpen]);

  useEffect(() => {
    if (searchValue.trim()) setSearchOpen(true);
  }, [searchValue]);

  return (
    <aside
      data-testid="conversation-panel"
      aria-label="项目与创作任务"
      className="flex h-full w-full flex-col gap-2 overflow-y-auto border-r border-line bg-page p-3 text-ink"
    >
      {/* Header */}
      <div className="relative flex h-9 shrink-0 items-center gap-1 px-1">
        <h2 className="text-title font-semibold tracking-tight text-ink">对话</h2>
        <span
          data-testid="conversation-count"
          className="mr-auto inline-flex min-w-5 items-center justify-center rounded-chip bg-hover px-1 font-mono text-meta text-ink-3 numeric"
        >
          {conversations}
        </span>
        {onArchiveChange ? (
          <button
            type="button"
            onClick={() => setFilterOpen((open) => !open)}
            aria-expanded={filterOpen}
            aria-label="筛选对话状态"
            title="筛选对话状态"
            className={cn(
              'grid size-7 shrink-0 place-items-center rounded-control text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              (filterOpen || archive !== 'active') && 'bg-accent-tint text-accent-ink',
            )}
          >
            <Filter className="size-4" aria-hidden />
          </button>
        ) : null}
        <button
          ref={searchTriggerRef}
          type="button"
          onClick={() => setSearchOpen(true)}
          aria-label={searchValue ? '展开搜索对话，当前筛选已生效' : '搜索对话'}
          aria-expanded={searchOpen}
          aria-controls="sidebar-search-control"
          aria-hidden={searchOpen}
          tabIndex={searchOpen ? -1 : 0}
          className={cn(
            'relative grid size-7 shrink-0 place-items-center rounded-control text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
            searchValue && 'text-accent-ink',
          )}
        >
          <Search className="size-4" aria-hidden />
          {searchValue ? <span aria-hidden className="absolute top-1 right-1 size-1.5 rounded-full bg-accent" /> : null}
        </button>

        {/* Expandable Search Bar */}
        <div
          id="sidebar-search-control"
          aria-hidden={!searchOpen}
          className={cn(
            'absolute inset-x-0 top-0 z-20 flex h-9 items-center overflow-hidden rounded-control bg-field px-2 text-ink-3 shadow-hairline transition-opacity duration-150 focus-within:text-ink-2 focus-within:ring-2 focus-within:ring-accent',
            searchOpen ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0',
          )}
        >
          <Search className="size-4 shrink-0" aria-hidden />
          <input
            ref={searchInputRef}
            id="sidebar-search"
            type="search"
            value={searchValue}
            onChange={(event) => onSearchChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') {
                event.preventDefault();
                setSearchOpen(false);
              }
            }}
            tabIndex={searchOpen ? 0 : -1}
            placeholder="搜索对话"
            aria-label="搜索对话"
            className="ml-2 min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3"
          />
          {searchValue ? (
            <button
              type="button"
              onClick={() => onSearchChange('')}
              aria-label="清除搜索"
              tabIndex={searchOpen ? 0 : -1}
              className="grid size-6 shrink-0 place-items-center rounded-control text-ink-3 hover:bg-hover hover:text-ink"
            >
              <Xmark className="size-3" aria-hidden />
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => setSearchOpen(false)}
            aria-label="收起搜索"
            tabIndex={searchOpen ? 0 : -1}
            className="grid size-7 shrink-0 place-items-center rounded-control text-ink-3 hover:bg-hover hover:text-ink"
          >
            <SidebarCollapse className="size-3" aria-hidden />
          </button>
        </div>
      </div>

      {/* Optional archive filter row */}
      {filterOpen && onArchiveChange ? (
        <div className="sidebar-filter-row flex h-8 shrink-0 items-center justify-between rounded-control bg-inset px-2">
          <span className="text-meta text-ink-3">状态</span>
          <div className="relative w-24 shrink-0">
            <select
              aria-label="任务归档筛选"
              value={archive}
              onChange={(event) => onArchiveChange(event.target.value as ArchiveFilter)}
              className="h-6 w-full appearance-none rounded-chip bg-surface pr-5 pl-2 text-meta font-medium text-ink shadow-hairline outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {(['active', 'archived', 'all'] as const).map((option) => (
                <option key={option} value={option}>
                  {ARCHIVE_LABELS[option]}
                </option>
              ))}
            </select>
            <ArrowDown
              className="pointer-events-none absolute top-1/2 right-1 size-3 -translate-y-1/2 text-ink-3"
              aria-hidden
            />
          </div>
        </div>
      ) : null}

      {/* New Chat Split Button (Hermes-style target agent picker) */}
      <div ref={newMenuRef} className="relative flex shrink-0 items-center gap-1">
        <button
          type="button"
          onClick={() => chooseNewAgentTarget(activeNewAgent, true)}
          disabled={newTaskPending}
          aria-label={newTaskPending ? '正在创建对话' : '新建对话'}
          aria-busy={newTaskPending || undefined}
          title={`新建位于 ${activeTargetName}`}
          className="flex h-9 min-w-0 flex-1 items-center gap-2 rounded-control border border-line bg-inset px-3 text-ui font-medium text-ink transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-wait disabled:opacity-50"
        >
          <Plus className="size-4 shrink-0 text-ink-2" aria-hidden />
          <span className="min-w-0 flex-1 truncate text-left">
            {newTaskPending ? '正在创建…' : '新建对话'}
          </span>
          <kbd className="hidden rounded-chip border border-line bg-surface px-1 font-mono text-meta text-ink-3 sm:inline-block">
            ⌘N
          </kbd>
        </button>

        <button
          type="button"
          disabled={newTaskPending}
          aria-haspopup="menu"
          aria-expanded={newMenuOpen}
          aria-label={`新建位于 ${activeTargetName}，选择智能体`}
          title={`新建位于 ${activeTargetName}`}
          onClick={() => setNewMenuOpen((open) => !open)}
          className={cn(
            'flex h-9 shrink-0 items-center gap-1 rounded-control border border-line bg-inset px-2 transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-wait disabled:opacity-50',
            newMenuOpen && 'border-accent-ring bg-accent-tint',
          )}
        >
          <span
            aria-hidden
            className={cn(
              'grid size-5 shrink-0 place-items-center rounded-full text-meta font-semibold',
              activeNewAgent
                ? AVATAR_TONES[(activeTargetIndex + 1) % AVATAR_TONES.length]
                : AVATAR_TONES[0],
            )}
          >
            {activeNewAgent ? ([...activeNewAgent.name.trim()][0] ?? '·') : '执'}
          </span>
          <NavArrowDown className="size-3 shrink-0 text-ink-3" aria-hidden />
        </button>

        {newMenuOpen ? (
          <div
            role="menu"
            aria-label="选择新建对话所属智能体"
            className="absolute top-full right-0 left-0 z-30 mt-1 flex flex-col gap-1 rounded-card border border-line bg-surface p-1 shadow-overlay"
          >
            <div className="px-2 py-1 text-meta font-medium text-ink-3">新建位于</div>

            <button
              type="button"
              role="menuitemradio"
              aria-checked={!activeNewAgent}
              onClick={() => chooseNewAgentTarget(null, true)}
              className={cn(
                'flex items-center gap-2 rounded-control px-2 py-2 text-left transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                !activeNewAgent && 'bg-accent-tint text-accent-ink',
              )}
            >
              <span
                aria-hidden
                className="grid size-6 shrink-0 place-items-center rounded-full bg-accent text-meta font-semibold text-accent-foreground"
              >
                {[...defaultAgentMeta.name.trim()][0] ?? '执'}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-ui font-medium text-ink">{defaultAgentMeta.name}</span>
                <span className="block truncate text-meta text-ink-3">默认执笔助手</span>
              </span>
              {!activeNewAgent ? <Check className="size-4 shrink-0 text-accent" aria-hidden /> : null}
            </button>

            {agents.length > 0 ? (
              <div className="my-1 border-t border-line-soft" />
            ) : null}

            {agents.map((agent, idx) => {
              const isSelected = activeNewAgent?.agent_id === agent.agent_id;
              return (
                <button
                  key={agent.agent_id}
                  type="button"
                  role="menuitemradio"
                  aria-checked={isSelected}
                  onClick={() => chooseNewAgentTarget(agent, true)}
                  className={cn(
                    'flex items-center gap-2 rounded-control px-2 py-2 text-left transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    isSelected && 'bg-accent-tint text-accent-ink',
                  )}
                >
                  <span
                    aria-hidden
                    className={cn(
                      'grid size-6 shrink-0 place-items-center rounded-full text-meta font-semibold',
                      AVATAR_TONES[(idx + 1) % AVATAR_TONES.length],
                    )}
                  >
                    {[...agent.name.trim()][0] ?? '·'}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-ui font-medium text-ink">{agent.name}</span>
                    <span className="block truncate text-meta text-ink-3">
                      {AGENT_ROLE_LABELS[agent.role_kind] ?? agent.role_kind}
                    </span>
                  </span>
                  {isSelected ? <Check className="size-4 shrink-0 text-accent" aria-hidden /> : null}
                </button>
              );
            })}

            <div className="my-1 border-t border-line-soft" />
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setNewMenuOpen(false);
                setAgentDialog({ open: true, agent: null });
              }}
              className="flex items-center gap-2 rounded-control px-2 py-1 text-left text-meta font-medium text-ink-2 transition-colors hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <Plus className="size-3 shrink-0" aria-hidden />
              <span>新建自定义智能体…</span>
            </button>
          </div>
        ) : null}
      </div>

      {/* Group Chats — the same author group rooms as an ordinary conversation tab. */}
      <section aria-label="群聊" className="flex shrink-0 flex-col gap-1 pt-2">
        <div className="flex h-6 items-center gap-1 px-1">
          <button
            type="button"
            aria-expanded={groupsExpanded}
            onClick={() => setGroupsExpanded((v) => !v)}
            className="flex items-center gap-1 text-meta font-semibold text-ink-3 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <span>群聊</span>
            {groupsExpanded ? (
              <NavArrowDown className="size-3" aria-hidden />
            ) : (
              <NavArrowUp className="size-3" aria-hidden />
            )}
          </button>
          <button
            type="button"
            onClick={() => (onOpenGroupChat ? onOpenGroupChat(undefined, true) : onOpenStage())}
            aria-label={onOpenGroupChat ? '新建作者群聊' : '进入推演剧场'}
            title={onOpenGroupChat ? '作者群聊：多视角协作讨论与头脑风暴' : '角色演绎剧场：多智能体扮演对话演练'}
            className="ml-auto grid size-6 place-items-center rounded-control text-ink-3 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Plus className="size-4" aria-hidden />
          </button>
        </div>

        {groupsExpanded ? (
          roomsState.kind === 'loading' ? (
            <div role="status" className="flex items-center gap-2 px-2 py-2 text-meta text-ink-3">
              <span aria-hidden className="size-7 shrink-0 animate-pulse rounded-control bg-hover motion-reduce:animate-none" />
              <span aria-hidden className="min-w-0 flex-1 space-y-1">
                <span className="block h-3 w-2/3 animate-pulse rounded-chip bg-hover motion-reduce:animate-none" />
                <span className="block h-2.5 w-1/2 animate-pulse rounded-chip bg-hover motion-reduce:animate-none" />
              </span>
              <span className="sr-only">正在读取群聊…</span>
            </div>
          ) : roomsState.kind === 'failed' ? (
            <p className="px-2 py-1 text-meta text-ink-3">暂无法读取群聊</p>
          ) : groupRooms.length === 0 ? (
            onOpenGroupChat ? (
              <button
                type="button"
                onClick={() => onOpenGroupChat(undefined, true)}
                className="flex items-center gap-2 rounded-control px-2 py-2 text-left text-meta text-ink-3 transition-colors hover:bg-hover hover:text-ink"
              >
                <span className="grid size-7 shrink-0 place-items-center rounded-control border border-line bg-surface">
                  <Group className="size-4" aria-hidden />
                </span>
                <span className="min-w-0 truncate">发起作者群聊</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={() => onOpenStage()}
                className="flex items-center gap-2 rounded-control px-2 py-2 text-left text-meta text-ink-3 transition-colors hover:bg-hover hover:text-ink"
              >
                <span className="grid size-7 shrink-0 place-items-center rounded-control border border-line bg-surface">
                  <Group className="size-4" aria-hidden />
                </span>
                <span className="min-w-0 truncate">发起多角色推演室</span>
              </button>
            )
          ) : (
            <ul className="flex flex-col gap-1" aria-label="作者群聊">
              {groupRooms.map((room) => {
                const selected = activeGroupRoomId === room.group_id;
                const age = formatRelativeAge(room.updated_at);
                return (
                  <li key={`chat:${room.group_id}`} className="group rounded-control transition-colors hover:bg-hover">
                    <button
                      type="button"
                      onClick={() => (onOpenGroupChat ? onOpenGroupChat(room.group_id) : onOpenStage(room.group_id))}
                      aria-current={selected ? 'true' : undefined}
                      className={cn(
                        'flex w-full min-w-0 items-center gap-2 rounded-control px-2 py-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                        selected ? 'bg-accent-tint text-accent-ink' : 'text-ink',
                      )}
                    >
                      <span className="flex shrink-0 -space-x-1">
                        {(room.cast.length > 0 ? room.cast.slice(0, 3) : [{ actor_id: 'room', name: room.title, role_kind: 'analyst' }]).map((member, idx) => (
                          <span
                            key={`${room.group_id}:${member.actor_id}`}
                            aria-hidden
                            className={cn(
                              'grid size-6 place-items-center rounded-full border border-surface text-meta font-semibold leading-none',
                              AVATAR_TONES[(idx + 1) % AVATAR_TONES.length],
                            )}
                          >
                            {[...member.name.trim()][0] ?? '·'}
                          </span>
                        ))}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-ui font-medium">{room.title}</span>
                        <span className="mt-1 block text-meta text-ink-3">
                          {room.cast.length} 个智能体{room.status === 'failed' ? ' · 需重试' : ''}
                        </span>
                      </span>
                      {age ? <span className="shrink-0 whitespace-nowrap text-meta text-ink-3">{age}</span> : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          )
        ) : null}
      </section>

      {/* Agents Section (Single Writer Agent backed by real sessions) */}
      <section aria-label="对话" className="flex min-h-0 flex-1 flex-col gap-1 pt-2">
        <div className="flex h-6 shrink-0 items-center gap-1 px-1">
          <button
            type="button"
            aria-expanded={agentsExpanded}
            aria-controls="sidebar-conversation-content"
            onClick={() => setAgentsExpanded((v) => !v)}
            className="flex items-center gap-1 text-meta font-semibold text-ink-3 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <span>智能体</span>
          </button>
          <span
            data-testid="agent-count"
            className="ml-auto inline-flex min-w-5 items-center justify-center rounded-chip bg-hover px-1 font-mono text-meta text-ink-3 numeric"
          >
            {agents.length + 1}
          </span>
          <button
            type="button"
            aria-label="新建智能体"
            title="新建自定义智能体"
            onClick={() => setAgentDialog({ open: true, agent: null })}
            className="grid size-6 shrink-0 place-items-center rounded-control text-ink-3 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Plus className="size-4" aria-hidden />
          </button>
        </div>

        <div
          id="sidebar-conversation-content"
          hidden={!agentsExpanded}
          className="flex min-h-0 flex-1 flex-col gap-2"
        >
          <div className="flex h-7 shrink-0 items-center gap-2 border-b border-line-soft px-1 text-meta text-ink-2">
            <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-green" />
            <span className="min-w-0 flex-1 truncate font-medium text-ink">{projectName}</span>
            <span className="shrink-0 font-semibold text-green">本地</span>
          </div>

          {actionNotice ? (
            <p role="status" className="px-1 text-meta text-ink-2">
              {actionNotice}
            </p>
          ) : null}

          <div
            className={cn(
              'flex flex-col border-b border-line-soft pb-2',
              writerCardExpanded && (writerTasks.length > 0 || agents.length === 0)
                ? 'min-h-0 flex-1'
                : 'shrink-0',
            )}
          >
            <button
              type="button"
              aria-expanded={writerCardExpanded}
              onClick={() => setWriterCardExpanded((v) => !v)}
              className="flex shrink-0 items-center gap-2 rounded-control px-1 py-1 text-left hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <span
                aria-hidden
                className="grid size-6 shrink-0 place-items-center rounded-full bg-accent text-meta font-semibold text-accent-foreground"
              >
                {[...defaultAgentMeta.name.trim()][0] ?? '执'}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-ui font-semibold text-ink">{defaultAgentMeta.name}</span>
                <span className="block text-meta text-ink-3 numeric">{writerTasks.length} 个对话</span>
              </span>
              {writerCardExpanded ? (
                <NavArrowDown className="size-3 shrink-0 text-ink-3" aria-hidden />
              ) : (
                <NavArrowUp className="size-3 shrink-0 text-ink-3" aria-hidden />
              )}
            </button>

            {writerCardExpanded ? (
              <nav
                id="sidebar-task-list"
                aria-label="当前项目的创作任务"
                className={cn(
                  'mt-1 overflow-y-auto',
                  writerTasks.length > 0 || agents.length === 0 ? 'min-h-12 flex-1' : 'shrink-0',
                )}
              >
                {error ? (
                  <div className="px-1 py-2">
                    <p role="alert" className="text-meta text-red">{error}</p>
                    {onRetry ? (
                      <Button size="xs" variant="quiet" className="mt-1" disabled={loading} onClick={onRetry}>
                        重新读取对话
                      </Button>
                    ) : null}
                  </div>
                ) : loading ? (
                  <div role="status" className="flex flex-col gap-1 px-2 py-2">
                    <span aria-hidden className="h-3 w-2/3 animate-pulse rounded-chip bg-hover motion-reduce:animate-none" />
                    <span aria-hidden className="h-2.5 w-1/2 animate-pulse rounded-chip bg-hover motion-reduce:animate-none" />
                    <span className="sr-only">正在载入任务…</span>
                  </div>
                ) : writerTasks.length === 0 ? (
                  <p className="px-2 py-2 text-meta text-ink-3">
                    {searchValue ? `没有匹配「${searchValue}」的任务` : '还没有对话'}
                  </p>
                ) : (
                  <GlideMenu className="flex flex-col gap-1">
                    <ul className="flex flex-col gap-1">
                      {writerTasks.map((task) => {
                        const selected = task.id === selectedTaskId;
                        return (
                          <li key={task.id} data-menu-row className="group/task relative">
                            <button
                              type="button"
                              data-testid="sidebar-task-select"
                              aria-current={selected ? 'true' : undefined}
                              onClick={() => onSelectTask(task.id)}
                              className={cn(
                                'relative z-10 flex w-full items-center gap-2 rounded-control py-2 pr-2.5 pl-2.5 text-left transition-[padding,background-color,color] duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent group-hover/task:pr-9 group-focus-within/task:pr-9 group-has-[button[aria-expanded=true]]/task:pr-9 [@media(hover:none)]:pr-9',
                                selected
                                  ? 'bg-accent-tint text-accent-ink'
                                  : 'text-ink-2 hover:bg-hover hover:text-ink',
                              )}
                            >
                              <span className="flex min-w-0 flex-1 flex-col gap-1">
                                <span
                                  title={task.title}
                                  className={cn('block truncate text-ui leading-snug', selected && 'font-medium')}
                                >
                                  {task.title}
                                </span>
                                <span
                                  data-testid="sidebar-task-meta"
                                  className="flex min-w-0 items-center gap-1 text-meta leading-none text-ink-3 tabular-nums"
                                >
                                  {task.attention ? (
                                    <>
                                      <span
                                        aria-hidden
                                        className={cn('size-1.5 shrink-0 rounded-full', ATTENTION_DOT[task.attention])}
                                      />
                                      <span className="shrink-0">{ATTENTION_LABEL[task.attention]}</span>
                                      <span aria-hidden>·</span>
                                    </>
                                  ) : null}
                                  <span className="truncate">{task.updatedAtLabel}</span>
                                </span>
                              </span>
                              {task.archived ? (
                                <StatusPill dot={false} className="shrink-0 text-meta">
                                  已归档
                                </StatusPill>
                              ) : null}
                            </button>
                            {onSetTaskArchived || onDeleteTask ? (
                              <ConversationActions
                                task={task}
                                onSetArchived={onSetTaskArchived}
                                onDelete={onDeleteTask}
                                onNotice={setActionNotice}
                              />
                            ) : null}
                          </li>
                        );
                      })}
                      {hasMore && onLoadMore ? (
                        <li>
                          <Button
                            variant="quiet"
                            size="xs"
                            className="w-full"
                            onClick={onLoadMore}
                            disabled={loadingMore}
                            aria-busy={loadingMore || undefined}
                          >
                            加载更多
                            <ArrowDown className="size-3" aria-hidden />
                          </Button>
                        </li>
                      ) : null}
                    </ul>
                  </GlideMenu>
                )}
              </nav>
            ) : null}
          </div>

          {agents.length > 0 ? (
            <div className="flex shrink-0 flex-col gap-1">
              {agents.map((agent, idx) => {
                const agentTasks = tasksByAgentId.get(agent.agent_id) ?? [];
                const isExpanded = expandedAgentIds[agent.agent_id] ?? agentTasks.length > 0;
                return (
                  <div
                    key={agent.agent_id}
                    className={cn(
                      'flex flex-col pb-2 last:border-b-0 last:pb-0',
                      activeNewAgent?.agent_id === agent.agent_id
                        ? 'border-b-2 border-accent'
                        : 'border-b border-line-soft',
                    )}
                  >
                    <div className="group flex items-center gap-1">
                      <button
                        type="button"
                        aria-expanded={agentTasks.length > 0 ? isExpanded : undefined}
                        onClick={() => {
                          if (agentTasks.length > 0) {
                            setExpandedAgentIds((prev) => ({ ...prev, [agent.agent_id]: !isExpanded }));
                          } else {
                            chooseNewAgentTarget(agent, true);
                          }
                        }}
                        className="flex min-w-0 flex-1 items-center gap-2 rounded-control px-1 py-1 text-left transition-colors hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        <span
                          aria-hidden
                          className={cn(
                            'grid size-6 shrink-0 place-items-center rounded-full text-meta font-semibold',
                            AVATAR_TONES[(idx + 1) % AVATAR_TONES.length],
                          )}
                        >
                          {[...agent.name.trim()][0] ?? '·'}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-ui font-medium text-ink">{agent.name}</span>
                          <span className="block text-meta text-ink-3 numeric">
                            {AGENT_ROLE_LABELS[agent.role_kind] ?? agent.role_kind} · {agentTasks.length} 个对话
                          </span>
                        </span>
                      </button>
                      <button
                        type="button"
                        aria-label={`在 ${agent.name} 中新建对话`}
                        title={`新建位于 ${agent.name}`}
                        onClick={() => chooseNewAgentTarget(agent, true)}
                        className="grid size-6 shrink-0 place-items-center rounded-control text-ink-3 opacity-0 transition-opacity hover:bg-hover-2 hover:text-ink focus-visible:opacity-100 group-hover:opacity-100"
                      >
                        <Plus className="size-3" aria-hidden />
                      </button>
                      <button
                        type="button"
                        aria-label={`编辑智能体 ${agent.name}`}
                        title="编辑或删除智能体"
                        onClick={() => setAgentDialog({ open: true, agent })}
                        className="grid size-6 shrink-0 place-items-center rounded-control text-ink-3 opacity-0 transition-opacity hover:bg-hover-2 hover:text-ink focus-visible:opacity-100 group-hover:opacity-100"
                      >
                        <EditPencil className="size-3" aria-hidden />
                      </button>
                      {agentTasks.length > 0 ? (
                        <button
                          type="button"
                          aria-label={isExpanded ? `收起 ${agent.name} 对话` : `展开 ${agent.name} 对话`}
                          onClick={() => setExpandedAgentIds((prev) => ({ ...prev, [agent.agent_id]: !isExpanded }))}
                          className="grid size-6 shrink-0 place-items-center rounded-control text-ink-3 hover:bg-hover-2 hover:text-ink"
                        >
                          {isExpanded ? (
                            <NavArrowDown className="size-3" aria-hidden />
                          ) : (
                            <NavArrowUp className="size-3" aria-hidden />
                          )}
                        </button>
                      ) : null}
                    </div>
                    {isExpanded && agentTasks.length > 0 ? (
                      <ul className="mt-1 flex flex-col gap-1">
                        {agentTasks.map((task) => {
                          const selected = task.id === selectedTaskId;
                          return (
                            <li key={task.id} className="group/task relative">
                              <button
                                type="button"
                                data-testid="sidebar-task-select"
                                aria-current={selected ? 'true' : undefined}
                                onClick={() => onSelectTask(task.id)}
                                className={cn(
                                  'relative z-10 flex w-full items-center gap-2 rounded-control py-2 pr-2.5 pl-2.5 text-left transition-[padding,background-color,color] duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent group-hover/task:pr-9 group-focus-within/task:pr-9 group-has-[button[aria-expanded=true]]/task:pr-9 [@media(hover:none)]:pr-9',
                                  selected
                                    ? 'bg-accent-tint text-accent-ink'
                                    : 'text-ink-2 hover:bg-hover hover:text-ink',
                                )}
                              >
                                <span className="flex min-w-0 flex-1 flex-col gap-1">
                                  <span
                                    title={task.title}
                                    className={cn('block truncate text-ui leading-snug', selected && 'font-medium')}
                                  >
                                    {task.title}
                                  </span>
                                  <span
                                    data-testid="sidebar-task-meta"
                                    className="flex min-w-0 items-center gap-1 text-meta leading-none text-ink-3 tabular-nums"
                                  >
                                    {task.attention ? (
                                      <>
                                        <span
                                          aria-hidden
                                          className={cn('size-1.5 shrink-0 rounded-full', ATTENTION_DOT[task.attention])}
                                        />
                                        <span className="shrink-0">{ATTENTION_LABEL[task.attention]}</span>
                                        <span aria-hidden>·</span>
                                      </>
                                    ) : null}
                                    <span className="truncate">{task.updatedAtLabel}</span>
                                  </span>
                                </span>
                              </button>
                              {onSetTaskArchived || onDeleteTask ? (
                                <ConversationActions
                                  task={task}
                                  onSetArchived={onSetTaskArchived}
                                  onDelete={onDeleteTask}
                                  onNotice={setActionNotice}
                                />
                              ) : null}
                            </li>
                          );
                        })}
                      </ul>
                    ) : null}
                  </div>
                );
              })}
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setAgentDialog({ open: true, agent: null })}
              className="flex shrink-0 items-center justify-center gap-1 rounded-control px-2 py-2 text-meta text-ink-3 transition-colors hover:bg-hover hover:text-ink"
            >
              <Plus className="size-3" aria-hidden />
              <span>新建自定义智能体</span>
            </button>
          )}
        </div>
      </section>
      {agentDialog.open ? (
        <CustomAgentDialog
          projectId={projectId}
          agent={agentDialog.agent}
          onClose={() => setAgentDialog({ open: false, agent: null })}
        />
      ) : null}
    </aside>
  );
}
