import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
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

  it('toggles collapse through aria-expanded and a labelled control', () => {
    const props = renderShell({ collapsed: false });
    const toggle = screen.getByRole('button', { name: '折叠任务侧栏' });
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(toggle.getAttribute('aria-controls')).toBe('sidebar-task-list');
    fireEvent.click(toggle);
    expect(props.onCollapsedChange).toHaveBeenCalledWith(true);
  });

  it('takes the hidden rail content out of the tab order when collapsed', () => {
    // F01 在真浏览器里量到的：折叠成 36px 之后，搜索框与三条任务行仍然 tabIndex>=0，
    // 键盘用户会 Tab 进一条看不见任何文字的窄栏（标题 opacity 0，只有「待处理」药丸还亮着）。
    renderShell({ collapsed: true });
    expect(document.getElementById('sidebar-task-list')?.hasAttribute('inert')).toBe(true);
    expect(document.getElementById('sidebar-search')?.closest('[inert]')).not.toBeNull();

    // 折叠时唯一必须可达的就是那个展开入口，否则这一栏是一条死路。
    const toggle = screen.getByRole('button', { name: '展开任务侧栏' });
    expect(toggle.closest('[inert]')).toBeNull();
  });

  it('keeps a wide rail fully reachable', () => {
    renderShell({ collapsed: false });
    expect(document.getElementById('sidebar-task-list')?.hasAttribute('inert')).toBe(false);
    expect(document.getElementById('sidebar-search')?.closest('[inert]')).toBeNull();
  });

  it('keeps story and delivery navigation reachable on the collapsed rail', () => {
    renderShell({ collapsed: true });
    const workspaces = screen.getByRole('navigation', { name: '创作工作区' });
    expect(workspaces.closest('[inert]')).toBeNull();
    expect(within(workspaces).getByRole('button', { name: '故事资料' })).toBeTruthy();
    expect(within(workspaces).getByRole('button', { name: '交付' })).toBeTruthy();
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
    expect(screen.getByText('还没有创作任务')).toBeTruthy();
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

  it('switches the archive filter on the server', () => {
    const onArchiveChange = vi.fn();
    renderShell({ archive: 'active', onArchiveChange });
    const group = screen.getByRole('tablist', { name: '任务归档筛选' });
    expect(group.querySelector('[aria-selected="true"]')?.textContent).toBe('进行中');

    fireEvent.click(screen.getByRole('tab', { name: '已归档' }));
    expect(onArchiveChange).toHaveBeenCalledWith('archived');
  });

  it('shows no filter control when the caller cannot answer one', () => {
    renderShell();
    expect(screen.queryByRole('tablist', { name: '任务归档筛选' })).toBeNull();
  });

  it('says which rows are archived instead of hiding that they are out of scope', () => {
    renderShell({
      tasks: [{ id: 's3', title: '废弃的开篇', updatedAtLabel: '2026-09-01 08:00', archived: true }],
    });
    const row = screen.getByRole('button', { name: /废弃的开篇/ });
    expect(row.textContent).toContain('已归档');
  });
});
