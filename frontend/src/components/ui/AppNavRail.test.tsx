import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppNavRail } from './AppNavRail';

afterEach(() => cleanup());

describe('AppNavRail conversation and simulation workspaces', () => {
  it.each([false, true])('主工作面与插件都能一步进入，不折叠工具 (compact=%s)', compact => {
    const select = vi.fn();
    render(<AppNavRail brandName="砚叙" projectName="夜航" compact={compact}
      workspaceSection="plot" settingsOpen={false} versionOpen={false} documentsOpen={false}
      documentsOnlyPane={false} onOpenDocuments={vi.fn()} onOpenSettings={vi.fn()}
      onWorkspaceSelect={select} pluginPages={[{ section: 'plugin:notes:page', title: '创作便签' }]} />);
    const nav = within(screen.getByRole('navigation', { name: '项目内容' }));
    expect(nav.queryByRole('button', { name: '更多工具' })).toBeNull();
    expect(nav.getAllByRole('button').map(button => button.getAttribute('aria-label')))
      .toEqual(['对话', '智能体', '推演剧场', '故事资料', '图谱', '蓝图', '剧情图', '交付', '文稿', '创作便签']);
    expect(nav.getByRole('button', { name: '剧情图' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(nav.getByRole('button', { name: '创作便签' }));
    expect(select).toHaveBeenCalledExactlyOnceWith('plugin:notes:page');
  });

  it('lets a long project name wrap instead of truncating it', () => {
    const longName = '灯塔手稿 评审二 my1lxy7u 很长很长的项目名称';
    render(
      <AppNavRail
        brandName="砚叙"
        projectName={longName}
        compact={false}
        workspaceSection="task"
        settingsOpen={false}
        versionOpen={false}
        documentsOpen={false}
        documentsOnlyPane={false}
        onWorkspaceSelect={vi.fn()}
        onOpenDocuments={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );
    const switcher = screen.getByRole('button', { name: '切换项目' });
    const name = within(switcher).getByText(longName);
    expect(name.className).not.toMatch(/truncate/);
    expect(name.className).toMatch(/line-clamp-3|whitespace-normal/);
  });

  it('keeps group chat in the existing 对话 workspace, not as a separate navigation page', () => {
    const onWorkspaceSelect = vi.fn();
    render(
      <AppNavRail
        brandName="砚叙"
        projectName="长安夜雪"
        compact={false}
        workspaceSection="task"
        settingsOpen={false}
        versionOpen={false}
        documentsOpen={false}
        documentsOnlyPane={false}
        onWorkspaceSelect={onWorkspaceSelect}
        onOpenDocuments={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );
    const conversation = screen.getByRole('button', { name: '对话' });
    expect(screen.queryByRole('button', { name: '群聊' })).toBeNull();
    expect(conversation.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('button', { name: '推演剧场' }).getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(screen.getByRole('button', { name: '推演剧场' }));
    expect(onWorkspaceSelect).toHaveBeenLastCalledWith('stage');
    fireEvent.click(conversation);
    expect(onWorkspaceSelect).toHaveBeenLastCalledWith('task');
  });

  it('opens the real notification inbox from the bell even when there are no unread items', () => {
    const onOpenNotifications = vi.fn();
    render(
      <AppNavRail
        brandName="砚叙"
        projectName="长安夜雪"
        compact={false}
        workspaceSection="task"
        settingsOpen={false}
        versionOpen={false}
        documentsOpen={false}
        documentsOnlyPane={false}
        notificationUnreadCount={0}
        notificationsOpen={false}
        onOpenNotifications={onOpenNotifications}
        onWorkspaceSelect={vi.fn()}
        onOpenDocuments={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );
    const bell = screen.getByRole('button', { name: '通知' });
    expect(bell.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(bell);
    expect(onOpenNotifications).toHaveBeenCalledTimes(1);
  });

  it('does not leave 文稿 highlighted while 设置 or 版本管理 is open', () => {
    const { rerender } = render(
      <AppNavRail
        brandName="Yanxu Story"
        projectName="长安夜雪"
        compact={false}
        workspaceSection="task"
        settingsOpen={true}
        versionOpen={false}
        documentsOpen={true}
        documentsOnlyPane={false}
        onWorkspaceSelect={vi.fn()}
        onOpenDocuments={vi.fn()}
        onOpenSettings={vi.fn()}
        onQuickOpen={vi.fn()}
      />,
    );
    expect(screen.getByRole('button', { name: '设置' }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('button', { name: '文稿' }).getAttribute('aria-pressed')).toBe('false');
    // 搜索入口展开态下应显示可读文案，且不挤占品牌行宽度
    expect(screen.getByRole('button', { name: '搜索与跳转' }).textContent?.trim()).toBe('搜索');

    rerender(
      <AppNavRail
        brandName="Yanxu Story"
        projectName="长安夜雪"
        compact={false}
        workspaceSection="task"
        settingsOpen={false}
        versionOpen={true}
        documentsOpen={true}
        documentsOnlyPane={false}
        onWorkspaceSelect={vi.fn()}
        onOpenDocuments={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );
    expect(screen.getByRole('button', { name: '文稿' }).getAttribute('aria-pressed')).toBe('false');
  });
});
