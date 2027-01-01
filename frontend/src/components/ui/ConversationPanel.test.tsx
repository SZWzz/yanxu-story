import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ConversationPanel } from './ConversationPanel';

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('ConversationPanel split new-chat agent picker', () => {
  beforeEach(() => {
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
  });

  it('shows the archive badge in a custom agent group under the all filter', async () => {
    const onSelectTask = vi.fn();
    render(
      <ConversationPanel
        projectId="proj-1"
        projectName="长安夜雪"
        archive="all"
        tasks={[
          { id: 'active', title: '第一章正文', updatedAtLabel: '刚刚' },
          { id: 'old', title: '旧稿审校', updatedAtLabel: '5分', archived: true, customAgentId: 'ag_editor' },
        ]}
        selectedTaskId="old"
        searchValue=""
        onSearchChange={vi.fn()}
        onSelectTask={onSelectTask}
        onNewTask={vi.fn()}
        onOpenStage={vi.fn()}
      />,
    );

    // Before the agent list arrives all tasks temporarily render in the writer group.
    await screen.findByRole('button', { name: '收起 节奏编辑小严 对话' });
    const archived = screen.getByRole('button', { name: /旧稿审校/ });
    expect(archived.textContent).toContain('已归档');
    expect(archived.getAttribute('aria-current')).toBe('true');
    expect(screen.getByRole('button', { name: /第一章正文/ }).textContent).not.toContain('已归档');
    fireEvent.click(archived);
    expect(onSelectTask).toHaveBeenCalledWith('old');
  });

  it('首批对话全部属于自定义智能体时仍可继续加载', async () => {
    const onLoadMore = vi.fn();
    render(
      <ConversationPanel
        projectId="proj-1" projectName="长安夜雪"
        tasks={[{ id: 'first', title: '审阅第二章', updatedAtLabel: '刚刚', customAgentId: 'ag_editor' }]}
        selectedTaskId="first" searchValue="" onSearchChange={vi.fn()}
        onSelectTask={vi.fn()} onNewTask={vi.fn()} onOpenStage={vi.fn()}
        hasMore onLoadMore={onLoadMore}
      />,
    );
    await screen.findByRole('button', { name: '收起 节奏编辑小严 对话' });
    expect(screen.getByRole('button', { name: /审阅第二章/ })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '加载更多' }));
    expect(onLoadMore).toHaveBeenCalledOnce();
    expect(screen.queryByText('还没有对话')).toBeNull();
  });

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
    const trigger = screen.getByRole('button', { name: '新建位于 主执笔，选择智能体' });
    fireEvent.click(trigger);

    const menu = screen.getByRole('menu', { name: '选择新建对话所属智能体' });
    expect(menu).toBeTruthy();
    expect(screen.getByText('新建位于')).toBeTruthy();
    expect(screen.getByRole('menuitem', { name: /新建自定义智能体/ })).toBeTruthy();
    const writer = screen.getByRole('menuitemradio', { name: /主执笔/ });
    const editor = screen.getByRole('menuitemradio', { name: /节奏编辑小严/ });
    expect(document.activeElement).toBe(writer);
    fireEvent.keyDown(writer, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(editor);
    fireEvent.keyDown(editor, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(document.activeElement).toBe(trigger);
    fireEvent.click(trigger);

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

  it('shows conversation count next to 对话 and real agent count next to 智能体', async () => {
    render(
      <ConversationPanel
        projectId="proj-1"
        projectName="雾港纪事"
        tasks={[]}
        taskCount={0}
        selectedTaskId={null}
        searchValue=""
        onSearchChange={vi.fn()}
        onSelectTask={vi.fn()}
        onNewTask={vi.fn()}
        onOpenStage={vi.fn()}
      />,
    );

    const heading = screen.getByRole('heading', { name: '对话' });
    expect(heading.className).toContain('text-title');
    expect(heading.parentElement?.querySelector('[data-testid="conversation-count"]')?.textContent).toBe('0');

    await waitFor(() => {
      expect(screen.getByTestId('agent-count').textContent).toBe('2');
    });
    expect(screen.getByTestId('conversation-panel').innerHTML).not.toContain('border-b-2 border-accent');
  });
});
