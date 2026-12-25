import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ConversationPanel } from './ConversationPanel';
import type { SimulationRoom } from '../../services/simulations';

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

function room(overrides: Partial<SimulationRoom>): SimulationRoom {
  return {
    project_id: 'proj-1',
    group_id: 'r1',
    title: '第三章节奏会诊',
    room_mode: 'group_chat',
    chapter_id: '',
    topology_kind: 'router',
    max_rounds: 3,
    scene_goal: '',
    director_rules: '',
    preset_id: '',
    cast: [
      { actor_id: 'a', role_kind: 'analyst', name: '连续性审校' },
      { actor_id: 'b', role_kind: 'critic', name: '节奏编辑' },
    ],
    status: 'active',
    last_error: '',
    updated_at: Math.floor(Date.now() / 1000) - 10,
    ...overrides,
  };
}

function renderPanel(overrides: Partial<Parameters<typeof ConversationPanel>[0]> = {}) {
  return render(
    <ConversationPanel
      projectId="proj-1"
      projectName="长安夜雪"
      tasks={[]}
      selectedTaskId={null}
      searchValue=""
      onSearchChange={vi.fn()}
      onSelectTask={vi.fn()}
      onNewTask={vi.fn()}
      onOpenStage={vi.fn()}
      {...overrides}
    />,
  );
}

describe('ConversationPanel ordinary group chats', () => {
  it('puts only author group rooms under 群聊 and leaves simulation rooms to the theatre', async () => {
    const onOpenGroupChat = vi.fn();
    const onOpenStage = vi.fn();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/simulations/agents')) return new Response(JSON.stringify({ project_id: 'proj-1', agents: [] }));
        return new Response(JSON.stringify({
          project_id: 'proj-1',
          rooms: [
            room({ group_id: 'chat-1', title: '第三章节奏会诊' }),
            room({ group_id: 'collab-1', title: '旧协作群聊', room_mode: 'collaboration' }),
            room({ group_id: 'sim-1', title: '码头对峙推演', room_mode: 'simulation' }),
          ],
        }));
      }),
    );
    renderPanel({ onOpenGroupChat, onOpenStage });

    const chat = await screen.findByRole('button', { name: /第三章节奏会诊/ });
    fireEvent.click(chat);
    expect(onOpenGroupChat).toHaveBeenCalledWith('chat-1');
    expect(onOpenStage).not.toHaveBeenCalled();
    const legacyCollaboration = screen.getByRole('button', { name: /旧协作群聊/ });
    fireEvent.click(legacyCollaboration);
    expect(onOpenGroupChat).toHaveBeenLastCalledWith('collab-1');
    // Old simulation rounds stay accessible only through the stage, and are
    // no longer ordinary-chat entries in the author-facing group list.
    expect(screen.queryByRole('button', { name: /^码头对峙推演/ })).toBeNull();
    expect(screen.queryByText('推演场次')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '新建作者群聊' }));
    expect(onOpenGroupChat).toHaveBeenLastCalledWith(undefined, true);
  });

  it('shows the author group chat label and starts a group chat, not a simulation, when empty', async () => {
    const onOpenGroupChat = vi.fn();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input).endsWith('/simulations/agents')) return new Response(JSON.stringify({ project_id: 'proj-1', agents: [] }));
        return new Response(JSON.stringify({ project_id: 'proj-1', rooms: [] }));
      }),
    );
    renderPanel({ onOpenGroupChat });
    await waitFor(() => expect(screen.queryByText('正在读取推演室…')).toBeNull());
    fireEvent.click(screen.getByRole('button', { name: /发起作者群聊/ }));
    expect(onOpenGroupChat).toHaveBeenCalledWith(undefined, true);
  });
});
