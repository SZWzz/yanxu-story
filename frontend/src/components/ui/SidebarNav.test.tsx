import { describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { SidebarNav, type SidebarTask } from './SidebarNav';

const tasks: SidebarTask[] = [
  { id: 's1', title: '续写第八章', updatedAtLabel: '2026-09-20 11:00' },
  { id: 's2', title: '清理人物线', updatedAtLabel: '2026-09-19 09:00', attention: 'waiting' },
];

function renderShell(overrides: Partial<Parameters<typeof SidebarNav>[0]> = {}) {
  const props = {
    projectName: '长夜与灯火',
    tasks,
    selectedTaskId: 's1',
    collapsed: false,
    workspaceSection: 'task' as const,
    onWorkspaceSelect: vi.fn(),
    onCollapsedChange: vi.fn(),
    onSelectTask: vi.fn(),
    onNewTask: vi.fn(),
    onOpenDocuments: vi.fn(),
    onOpenSettings: vi.fn(),
    searchValue: '',
    onSearchChange: vi.fn(),
    ...overrides,
  };
  render(<SidebarNav {...props} />);
  return props;
}

describe('SidebarNav', () => {
  it('renders only the project name it was given', () => {
    renderShell();
    expect(screen.getByText('长夜与灯火')).toBeTruthy();
    expect(screen.queryByText(/Upgrade|升级|Pro/)).toBeNull();
  });

  it('marks the selected task without colour alone', () => {
    renderShell();
    const selected = screen.getByRole('button', { name: /续写第八章/ });
    expect(selected.getAttribute('aria-current')).toBe('true');
    expect(
      screen.getByRole('button', { name: /清理人物线/ }).getAttribute('aria-current'),
    ).toBeNull();
  });

  it('names each real state instead of one blanket 待处理', () => {
    renderShell();
    expect(screen.getByText('等你的确认')).toBeTruthy();
    expect(screen.queryByText('待处理')).toBeNull();
  });

  it('puts the blueprint entry above delivery, and keeps it reachable when collapsed', () => {
    renderShell();
    const nav = screen.getByRole('navigation', { name: '项目内容' });
    const labels = within(nav).getAllByRole('button').map((button) => button.textContent?.trim() ?? '');
    const blueprint = labels.findIndex((label) => label.includes('蓝图'));
    const delivery = labels.findIndex((label) => label.includes('交付'));
    expect(blueprint).toBeGreaterThanOrEqual(0);
    expect(blueprint).toBeLessThan(delivery);

    cleanup();
    const props = renderShell({ collapsed: true });
    fireEvent.click(screen.getByRole('button', { name: '蓝图' }));
    expect(props.onWorkspaceSelect).toHaveBeenCalledWith('blueprint');
  });

  it('toggles collapse through aria-expanded and a labelled control', () => {
    const props = renderShell({ collapsed: false });
    const toggle = screen.getByRole('button', { name: '折叠任务侧栏' });
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(toggle.getAttribute('aria-controls')).toBe('sidebar-task-list');
    fireEvent.click(toggle);
    expect(props.onCollapsedChange).toHaveBeenCalledWith(true);
  });

  it('collapses only the conversation section and keeps its header actions available', () => {
    const props = renderShell();
    const disclosure = screen.getByRole('button', { name: '折叠对话列表' });
    expect(disclosure.getAttribute('aria-expanded')).toBe('true');
    expect(disclosure.getAttribute('aria-controls')).toBe('sidebar-conversation-content');

    fireEvent.click(disclosure);
    expect(screen.getByRole('button', { name: '展开对话列表' }).getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByPlaceholderText('搜索对话').closest('[aria-hidden="true"]')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '新建对话' }));
    expect(props.onNewTask).toHaveBeenCalledOnce();
    expect(screen.getByRole('button', { name: '展开对话列表' }).getAttribute('aria-expanded')).toBe('false');
  });

  it('offers archive and restore actions on a conversation, with permanent deletion for archived rows', async () => {
    const onSetTaskArchived = vi.fn(async () => 'ok' as const);
    const onDeleteTask = vi.fn(async () => 'ok' as const);
    renderShell({ onSetTaskArchived, onDeleteTask });

    const activeRow = screen.getByRole('button', { name: /续写第八章/ }).closest('li');
    expect(activeRow).not.toBeNull();
    const moreBtn = within(activeRow as HTMLElement).getByRole('button', { name: '更多对话操作' });
    expect(moreBtn.className).toContain('opacity-0');
    expect(moreBtn.className).not.toContain('pointer-events-none');
    expect(moreBtn.className).toContain('group-hover/task:opacity-100');
    expect(moreBtn.className).toContain('group-focus-within/task:opacity-100');
    fireEvent.click(moreBtn);
    expect(moreBtn.className).toContain('opacity-100');
    fireEvent.click(screen.getByRole('menuitem', { name: '归档对话' }));
    expect(onSetTaskArchived).toHaveBeenCalledWith('s1', true);

    cleanup();
    renderShell({
      tasks: [{ id: 's3', title: '归档对话示例', updatedAtLabel: '2026-09-01', archived: true }],
      onSetTaskArchived,
      onDeleteTask,
    });
    const archivedRow = screen.getByRole('button', { name: /归档对话示例/ }).closest('li');
    expect(archivedRow).not.toBeNull();
    fireEvent.click(within(archivedRow as HTMLElement).getByRole('button', { name: '更多对话操作' }));
    expect(screen.getByRole('menuitem', { name: '移出归档' })).toBeTruthy();
    fireEvent.click(screen.getByRole('menuitem', { name: '移出归档' }));
    expect(onSetTaskArchived).toHaveBeenLastCalledWith('s3', false);
    fireEvent.click(within(archivedRow as HTMLElement).getByRole('button', { name: '更多对话操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '删除对话' }));
    expect(screen.getByRole('alertdialog', { name: '删除对话？' })).toBeTruthy();
    expect(screen.getByText(/消息、执行记录、候选内容/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(onDeleteTask).not.toHaveBeenCalled();
    fireEvent.click(within(archivedRow as HTMLElement).getByRole('button', { name: '更多对话操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '删除对话' }));
    fireEvent.click(screen.getByRole('button', { name: '永久删除对话' }));
    expect(onDeleteTask).toHaveBeenCalledWith('s3');
  });

  it('renders a dedicated collapsed rail instead of hiding text in place', () => {
    // F01 在真浏览器里量到的：折叠成 36px 之后，搜索框与三条任务行仍然 tabIndex>=0，
    // 键盘作者会 Tab 进一条看不见任何文字的窄栏。Figma 201 的答案是**换一套摆法**：
    // 折叠轨道里就只有标记/展开/首页/四个目的地/设置 —— 搜索与列表根本不在 DOM 里。
    renderShell({ collapsed: true });
    expect(screen.queryByLabelText('搜索对话')).toBeNull();
    expect(document.getElementById('sidebar-task-list')).toBeNull();
    expect(screen.queryByRole('list')).toBeNull();

    const toggle = screen.getByRole('button', { name: '展开任务侧栏' });
    expect(toggle.closest('[inert]')).toBeNull();
    for (const label of ['切换项目', '首页', '文稿', '故事资料', '图谱', '交付', '设置']) {
      expect(screen.getByRole('button', { name: label })).toBeTruthy();
    }
  });

  it('keeps a wide rail fully reachable', () => {
    renderShell({ collapsed: false });
    expect(document.getElementById('sidebar-task-list')?.hasAttribute('inert')).toBe(false);
    expect(document.getElementById('sidebar-search')?.closest('[inert]')).toBeNull();
  });

  it('keeps every destination reachable on the collapsed rail', () => {
    renderShell({ collapsed: true });
    const workspaces = screen.getByRole('navigation', { name: '项目内容' });
    expect(workspaces.closest('[inert]')).toBeNull();
    for (const label of ['文稿', '故事资料', '图谱', '交付']) {
      expect(within(workspaces).getByRole('button', { name: label })).toBeTruthy();
    }
  });

  it('offers 图谱 as a destination and marks the active one', () => {
    const props = renderShell({ workspaceSection: 'graph' });
    const workspaces = screen.getByRole('navigation', { name: '项目内容' });
    const graph = within(workspaces).getByRole('button', { name: '图谱' });
    // 目的地既要能选，也要说得出当前选中的是哪一个。
    expect(graph.getAttribute('aria-pressed')).toBe('true');
    expect(within(workspaces).getByRole('button', { name: '故事资料' }).getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(within(workspaces).getByRole('button', { name: '故事资料' }));
    expect(props.onWorkspaceSelect).toHaveBeenCalledWith('story');
  });

  it('keeps only 文稿 active when it is the only visible workspace, in either rail layout', () => {
    for (const collapsed of [false, true]) {
      cleanup();
      renderShell({
        collapsed,
        workspaceSection: 'graph',
        documentsOpen: true,
        documentsOnlyPane: true,
      });
      const nav = screen.getByRole('navigation', { name: '项目内容' });
      expect(within(nav).getByRole('button', { name: '文稿' }).getAttribute('aria-pressed')).toBe('true');
      for (const label of ['故事资料', '图谱', '蓝图', '交付']) {
        expect(within(nav).getByRole('button', { name: label }).getAttribute('aria-pressed')).toBe('false');
      }
    }
  });

  it('marks 设置 as active while the settings surface is open', () => {
    // 设置是弹层，不是第四栏；但它同样要有“现在在哪”的真话，否则它看起来就是没被打开。
    renderShell({ settingsOpen: true });
    expect(screen.getByRole('button', { name: '设置' }).getAttribute('aria-pressed')).toBe('true');
  });

  it.each([false, true])('does not mark a workspace hidden by settings as current (collapsed=%s)', (collapsed) => {
    renderShell({ collapsed, workspaceSection: 'delivery', settingsOpen: true, documentsOpen: true });
    const nav = screen.getByRole('navigation', { name: '项目内容' });
    expect(within(nav).getByRole('button', { name: '文稿' }).getAttribute('aria-pressed')).toBe('true');
    expect(within(nav).getByRole('button', { name: '交付' }).getAttribute('aria-pressed')).toBe('false');
    expect(screen.getByRole('button', { name: '设置' }).getAttribute('aria-pressed')).toBe('true');
  });

  it.each([false, true])('does not mark home or workspace as active when version view is open (collapsed=%s)', (collapsed) => {
    renderShell({
      collapsed,
      selectedTaskId: null,
      workspaceSection: 'story',
      versionOpen: true,
      onOpenVersion: vi.fn(),
    });
    const home = screen.getByRole('button', { name: '首页' });
    if (collapsed) expect(home.getAttribute('aria-pressed')).toBe('false');
    else expect(home.getAttribute('aria-current')).toBeNull();
    const nav = screen.getByRole('navigation', { name: '项目内容' });
    expect(within(nav).getByRole('button', { name: '故事资料' }).getAttribute('aria-pressed')).toBe('false');
    expect(screen.getByRole('button', { name: '版本管理' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('offers exactly one sidebar toggle in either state', () => {
    const { unmount } = render(
      <SidebarNav
        projectName="长夜与灯火"
        tasks={tasks}
        selectedTaskId="s1"
        collapsed
        workspaceSection="task"
        onWorkspaceSelect={vi.fn()}
        onCollapsedChange={vi.fn()}
        onSelectTask={vi.fn()}
        onNewTask={vi.fn()}
        onOpenDocuments={vi.fn()}
        onOpenSettings={vi.fn()}
        searchValue=""
        onSearchChange={vi.fn()}
      />,
    );
    expect(screen.getAllByRole('button', { name: /任务侧栏/ })).toHaveLength(1);
    expect(screen.getByRole('button', { name: '展开任务侧栏' }).getAttribute('aria-expanded')).toBe(
      'false',
    );
    unmount();

    renderShell({ collapsed: true });
    expect(screen.getAllByRole('button', { name: /任务侧栏/ })).toHaveLength(1);
  });

  it('shows an empty state instead of invented recent items', () => {
    renderShell({ tasks: [] });
    expect(screen.getByText('还没有对话')).toBeTruthy();
    expect(screen.queryByText(/第一章|第二章|第三章/)).toBeNull();
  });

  it('distinguishes "no matches" from "no tasks"', () => {
    renderShell({ tasks: [], searchValue: '伏笔' });
    expect(screen.getByText(/没有匹配「伏笔」的任务/)).toBeTruthy();
  });

  it('renders a failed list as an alert, not as empty', () => {
    renderShell({ error: '任务列表读取失败：network' });
    expect(screen.getByRole('alert').textContent).toContain('任务列表读取失败');
  });

  it('lets the author clear the search without touching the list', () => {
    const props = renderShell({ searchValue: '伏笔' });
    fireEvent.click(screen.getByRole('button', { name: '清除搜索' }));
    expect(props.onSearchChange).toHaveBeenCalledWith('');
  });

  it('asks for more items only when the caller says more exist', () => {
    const onLoadMore = vi.fn();
    renderShell({ hasMore: true, onLoadMore });
    fireEvent.click(screen.getByRole('button', { name: '加载更多' }));
    expect(onLoadMore).toHaveBeenCalledOnce();
  });

  it('never fires a second page while the first one is still coming back', () => {
    const onLoadMore = vi.fn();
    renderShell({ hasMore: true, loadingMore: true, onLoadMore });
    const more = screen.getByRole('button', { name: /加载更多/ });
    fireEvent.click(more);
    fireEvent.click(more);
    expect(onLoadMore).not.toHaveBeenCalled();
    expect(more.getAttribute('aria-busy')).toBe('true');
  });

  it('keeps the archive filter as the baseline native select and switches it on the server', () => {
    const onArchiveChange = vi.fn();
    renderShell({ archive: 'active', onArchiveChange });
    const control = screen.getByRole('combobox', { name: '任务归档筛选' });
    expect(control.tagName).toBe('SELECT');
    expect(within(control).getByRole('option', { name: '进行中' })).toBeTruthy();
    expect(within(control).getByRole('option', { name: '已归档' })).toBeTruthy();
    expect(within(control).getByRole('option', { name: '全部' })).toBeTruthy();
    fireEvent.change(control, { target: { value: 'archived' } });
    expect(onArchiveChange).toHaveBeenCalledWith('archived');
  });

  it('shows no filter control when the caller cannot answer one', () => {
    renderShell();
    expect(screen.queryByRole('combobox', { name: '任务归档筛选' })).toBeNull();
  });

  it('says which rows are archived instead of hiding that they are out of scope', () => {
    renderShell({
      tasks: [{ id: 's3', title: '废弃的开篇', updatedAtLabel: '2026-09-01 08:00', archived: true }],
    });
    const row = screen.getByRole('button', { name: /废弃的开篇/ });
    expect(row.textContent).toContain('已归档');
  });

  it('omits 叙事工作台 and focuses the five core project workspaces', () => {
    const onWorkspaceSelect = vi.fn();
    render(
      <SidebarNav
        projectName="长夜与灯火"
        tasks={tasks}
        selectedTaskId="s1"
        collapsed={false}
        searchValue=""
        onSearchChange={vi.fn()}
        workspaceSection="blueprint"
        onWorkspaceSelect={onWorkspaceSelect}
        onCollapsedChange={vi.fn()}
        onSelectTask={vi.fn()}
        onNewTask={vi.fn()}
        onOpenDocuments={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );
    const nav = screen.getByRole('navigation', { name: '项目内容' });
    expect(within(nav).queryByRole('button', { name: '叙事工作台' })).toBeNull();
    expect(within(nav).queryByLabelText('叙事工作台快捷入口')).toBeNull();
    expect(within(nav).getByRole('button', { name: '蓝图' }).getAttribute('aria-pressed')).toBe('true');

    cleanup();
    const onCollapsedSelect = vi.fn();
    render(
      <SidebarNav
        projectName="长夜与灯火"
        tasks={tasks}
        selectedTaskId="s1"
        collapsed
        searchValue=""
        onSearchChange={vi.fn()}
        workspaceSection="task"
        onWorkspaceSelect={onCollapsedSelect}
        onCollapsedChange={vi.fn()}
        onSelectTask={vi.fn()}
        onNewTask={vi.fn()}
        onOpenDocuments={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );
    expect(screen.queryByRole('button', { name: '叙事工作台' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '蓝图' }));
    expect(onCollapsedSelect).toHaveBeenCalledWith('blueprint');
  });
});
