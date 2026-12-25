import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ConversationPanel } from './ConversationPanel';

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe('ConversationPanel split new-chat agent picker', () => {
  it('shows a skeleton while the task list is loading', () => {
    render(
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
        loading
      />,
    );
    const loadingText = screen.getByText('正在载入任务…');
    const status = loadingText.closest('[role="status"]');
    expect(status).toBeTruthy();
    expect(status!.querySelector('.animate-pulse')).toBeTruthy();
  });

  it('opens dropdown next to 新建对话, creates a chat in chosen custom agent, and groups its sessions', async () => {
    const onNewTask = vi.fn();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith('/simulations/agents')) {
          return new Response(
            JSON.stringify({
              project_id: 'proj-1',
              agents: [
                {
                  agent_id: 'ag_editor',
                  project_id: 'proj-1',
                  name: '节奏编辑小严',
                  role_kind: 'critic',
                  entity_id: '',
                  persona_prompt: '专注爽点与钩子节奏',
                  model: '',
                  provider_route: '',
                  max_requests: 8,
                  created_at: 1,
                  updated_at: 1,
                },
              ],
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify({ project_id: 'proj-1', rooms: [] }), { status: 200 });
      }),
    );

    render(
      <ConversationPanel
        projectId="proj-1"
        projectName="长安夜雪"
        tasks={[
          { id: 's_writer', title: '第一章正文', updatedAtLabel: '刚刚' },
          {
            id: 's_editor',
            title: '核查前三章钩子',
            updatedAtLabel: '5分',
            customAgentId: 'ag_editor',
            customAgentName: '节奏编辑小严',
          },
        ]}
        selectedTaskId="s_writer"
        searchValue=""
        onSearchChange={vi.fn()}
        onSelectTask={vi.fn()}
        onNewTask={onNewTask}
        onOpenStage={vi.fn()}
      />,
    );

    // Wait for custom agent to load and verify its session is grouped under it
    await waitFor(() => expect(screen.getByText('核查前三章钩子')).toBeTruthy());
    expect(screen.getByText('第一章正文')).toBeTruthy();

    // Open target agent dropdown next to 新建对话
    const trigger = screen.getByRole('button', { name: '新建位于 主执笔 Agent，选择智能体' });
    fireEvent.click(trigger);

    const menu = screen.getByRole('menu', { name: '选择新建对话所属智能体' });
    expect(menu).toBeTruthy();
    expect(screen.getByText('新建位于')).toBeTruthy();

    // Choose custom agent -> creates conversation immediately under that agent & remembers target
    fireEvent.click(screen.getByRole('menuitemradio', { name: /节奏编辑小严/ }));
    expect(onNewTask).toHaveBeenCalledWith({
      agentId: 'ag_editor',
      name: '节奏编辑小严',
      roleKind: 'critic',
    });

    // Clicking the main 新建对话 button now creates inside the remembered target agent
    fireEvent.click(screen.getByRole('button', { name: '新建对话' }));
    expect(onNewTask).toHaveBeenLastCalledWith({
      agentId: 'ag_editor',
      name: '节奏编辑小严',
      roleKind: 'critic',
    });
  });
});
