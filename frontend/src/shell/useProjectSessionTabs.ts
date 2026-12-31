import { useCallback, useEffect, useRef, useState } from 'react';
import type { SidebarSessionActionResult } from '../components/ui/ConversationActions';
import type { SidebarTask } from '../components/ui/SidebarNav';
import { groupChatTabId, groupChatRoomIdFromTab } from '../domain/groupChat';
import {
  SIMULATIONS_CHANGED_EVENT,
  fetchSimulationRoom,
  fetchSimulationEvents,
  type SimulationRoom,
  type SimulationStageEvent,
} from '../services/simulations';

interface SessionTabsOptions {
  projectId: string;
  tasks: readonly SidebarTask[];
  selectedTaskId: string | null;
  onSelectTask: (id: string | null) => void;
  onHome?: () => void;
  onDeleteTask?: (id: string) => Promise<SidebarSessionActionResult>;
}

function readOpenTabs(projectId: string): string[] {
  try {
    const raw = window.sessionStorage.getItem(`storyide.openTabs.${projectId}`);
    const parsed: unknown = raw && JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === 'string' && id.length > 0) : [];
  } catch {
    return [];
  }
}

function saveOpenTabs(projectId: string, ids: string[]) {
  try {
    const key = `storyide.openTabs.${projectId}`;
    if (ids.length) window.sessionStorage.setItem(key, JSON.stringify(ids));
    else window.sessionStorage.removeItem(key);
  } catch {
    // Storage can be restricted. The current window still owns the open tabs.
  }
}

interface RoomState {
  room?: SimulationRoom;
  events?: SimulationStageEvent[];
  status: 'loading' | 'ready' | 'failed';
}

/** A room and its transcript are read together. Opening a tab never starts a run. */
function useGroupRooms(projectId: string, selectedRoomId: string | null) {
  const [rooms, setRooms] = useState<Record<string, RoomState>>({});
  const request = useRef(0);
  const selected = selectedRoomId ? rooms[selectedRoomId] : undefined;
  const isActive = Boolean(selected?.room?.live_progress);

  useEffect(() => { setRooms({}); }, [projectId]);

  const refresh = useCallback(async () => {
    if (!selectedRoomId) return;
    const roomId = selectedRoomId;
    const seq = ++request.current;
    const [detail, transcript] = await Promise.all([
      fetchSimulationRoom(projectId, roomId),
      fetchSimulationEvents(projectId, roomId),
    ]);
    if (seq !== request.current) return;
    if (detail.kind !== 'ok' || detail.value.project_id !== projectId || detail.value.group_id !== roomId ||
        (detail.value.room_mode !== 'group_chat' && detail.value.room_mode !== 'collaboration')) {
      setRooms(previous => ({ ...previous, [roomId]: { ...previous[roomId], status: 'failed' } }));
      return;
    }
    const events = transcript.kind === 'ok' && transcript.value.project_id === projectId && transcript.value.group_id === roomId
      ? transcript.value.events : undefined;
    setRooms(previous => ({
      ...previous,
      [roomId]: {
        room: detail.value,
        events: events ?? previous[roomId]?.events,
        status: events ? 'ready' : 'failed',
      },
    }));
  }, [projectId, selectedRoomId]);

  useEffect(() => {
    if (!selectedRoomId) return;
    const refreshVisible = () => {
      if (document.visibilityState !== 'hidden') void refresh();
    };
    void refresh();
    const timer = window.setInterval(refreshVisible, isActive ? 1200 : 20000);
    window.addEventListener(SIMULATIONS_CHANGED_EVENT, refreshVisible);
    return () => {
      request.current += 1;
      window.clearInterval(timer);
      window.removeEventListener(SIMULATIONS_CHANGED_EVENT, refreshVisible);
    };
  }, [isActive, refresh, selectedRoomId]);

  function updateRoom(room: SimulationRoom) {
    if (room.project_id !== projectId) return;
    setRooms(previous => ({
      ...previous,
      [room.group_id]: { ...(previous[room.group_id] ?? { status: 'loading' }), room },
    }));
  }

  function forgetRoom(roomId: string) {
    if (selectedRoomId === roomId) request.current += 1;
    setRooms(previous => {
      const next = { ...previous };
      delete next[roomId];
      return next;
    });
  }

  return { selected, rooms, refresh, updateRoom, forgetRoom };
}

export function useProjectSessionTabs({
  projectId, tasks, selectedTaskId, onSelectTask, onHome, onDeleteTask,
}: SessionTabsOptions) {
  const [owner, setOwner] = useState(projectId);
  const [openTabIds, setOpenTabIds] = useState(() => readOpenTabs(projectId));
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [groupTabId, setGroupTabId] = useState<string | null>(null);
  // The shell persists across projects. Never poll or persist an old selection
  // during the render before the new project's tabs are restored.
  const activeTabId = owner === projectId ? groupTabId ?? selectedTaskId : null;
  const selectedGroupRoomId = groupChatRoomIdFromTab(activeTabId ?? '');
  const selectedSessionId = selectedGroupRoomId ? null : activeTabId;
  const group = useGroupRooms(projectId, selectedGroupRoomId);

  useEffect(() => {
    if (owner === projectId) return;
    setOwner(projectId);
    setGroupTabId(null);
    setOpenTabIds(readOpenTabs(projectId));
    setTitles({});
  }, [owner, projectId]);

  useEffect(() => {
    if (!activeTabId) return;
    setOpenTabIds(ids => ids.includes(activeTabId) ? ids : [...ids, activeTabId]);
  }, [activeTabId]);

  useEffect(() => {
    if (owner === projectId) saveOpenTabs(projectId, openTabIds);
  }, [owner, openTabIds, projectId]);

  useEffect(() => {
    if (owner !== projectId || tasks.length === 0) return;
    setTitles(previous => {
      if (tasks.every(task => previous[task.id] === task.title)) return previous;
      const next = { ...previous };
      for (const task of tasks) next[task.id] = task.title;
      return next;
    });
  }, [owner, projectId, tasks]);

  const selectSessionTab = useCallback((id: string) => {
    if (groupChatRoomIdFromTab(id)) {
      setGroupTabId(id);
      if (selectedTaskId !== null) onSelectTask(null);
    } else {
      setGroupTabId(null);
      onSelectTask(id);
    }
  }, [onSelectTask, selectedTaskId]);

  const closeSessionTab = useCallback((id: string) => {
    const index = openTabIds.indexOf(id);
    if (index < 0) return;
    const next = openTabIds.filter(tab => tab !== id);
    setOpenTabIds(next);
    if (id !== activeTabId) return;
    if (next.length) selectSessionTab(next[Math.min(index, next.length - 1)]);
    else {
      setGroupTabId(null);
      onHome?.();
    }
  }, [activeTabId, onHome, openTabIds, selectSessionTab]);

  const latest = useRef({ projectId, closeSessionTab });
  latest.current = { projectId, closeSessionTab };
  const handleDeleteTask = useCallback(async (id: string): Promise<SidebarSessionActionResult> => {
    if (!onDeleteTask) return 'failed';
    const result = await onDeleteTask(id);
    if (result === 'ok' && latest.current.projectId === projectId) latest.current.closeSessionTab(id);
    return result;
  }, [onDeleteTask, projectId]);

  function onGroupChatDeleted(roomId: string) {
    if (latest.current.projectId !== projectId) return;
    const tabId = groupChatTabId(roomId);
    group.forgetRoom(roomId);
    setOpenTabIds(previous => previous.filter(id => id !== tabId));
    if (activeTabId === tabId) {
      setGroupTabId(null);
      if (selectedTaskId !== null) onSelectTask(null);
      onHome?.();
    }
  }

  const openTabs = owner !== projectId ? [] : openTabIds.map(id => {
    const roomId = groupChatRoomIdFromTab(id);
    const title = roomId
      ? group.rooms[roomId]?.room?.title ?? '群聊'
      : tasks.find(task => task.id === id)?.title ?? titles[id] ?? '未命名任务';
    return { id, title };
  });

  return {
    activeTabId, selectedSessionId, selectedGroupRoomId, openTabs,
    activeTitle: group.selected?.room?.title ?? tasks.find(task => task.id === selectedSessionId)?.title ?? null,
    setGroupTabId, selectSessionTab, closeSessionTab, handleDeleteTask,
    selectedGroupRoom: group.selected?.room ?? null,
    groupChatEvents: group.selected?.events ?? [],
    groupChatReadState: group.selected?.status ?? (selectedGroupRoomId ? 'loading' as const : 'ready' as const),
    refreshSelectedGroupChat: group.refresh,
    onGroupChatRoomChange: group.updateRoom,
    onGroupChatDeleted,
  };
}
