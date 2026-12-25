import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { WorkspaceTabBar } from './WorkspaceTabBar';

afterEach(() => {
  cleanup();
});

describe('WorkspaceTabBar', () => {
  it('shows 主页 without a close button when all conversation tabs are closed', () => {
    const onNewTab = vi.fn();
    render(
      <WorkspaceTabBar
        tabs={[]}
        activeTabId={null}
        onSelectTab={vi.fn()}
        onCloseTab={vi.fn()}
        onShowHome={vi.fn()}
        onNewTab={onNewTab}
      />,
    );

    expect(screen.queryByRole('heading', { name: '主页' })).toBeNull();
    expect(screen.getByRole('tab', { name: '主页' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByRole('button', { name: /关闭对话/ })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '新建对话标签' }));
    expect(onNewTab).toHaveBeenCalledTimes(1);
  });

  it('renders multiple open tabs, switches tabs, and closes via button or middle-click', () => {
    const onSelectTab = vi.fn();
    const onCloseTab = vi.fn();
    render(
      <WorkspaceTabBar
        tabs={[
          { id: 't1', title: '第一章重写' },
          { id: 't2', title: '设定核查' },
        ]}
        activeTabId="t2"
        onSelectTab={onSelectTab}
        onCloseTab={onCloseTab}
        onShowHome={vi.fn()}
        onNewTab={vi.fn()}
      />,
    );

    expect(screen.queryByRole('heading', { name: '设定核查' })).toBeNull();
    expect(screen.getByRole('tab', { name: '设定核查' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tab', { name: '设定核查' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tab', { name: '第一章重写' }).getAttribute('aria-selected')).toBe('false');

    fireEvent.click(screen.getByRole('tab', { name: '第一章重写' }));
    expect(onSelectTab).toHaveBeenCalledWith('t1');

    fireEvent.click(screen.getByRole('button', { name: '关闭对话 设定核查' }));
    expect(onCloseTab).toHaveBeenCalledWith('t2');

    fireEvent(
      screen.getByTestId('workspace-tab-t1'),
      new MouseEvent('auxclick', { bubbles: true, cancelable: true, button: 1 }),
    );
    expect(onCloseTab).toHaveBeenCalledWith('t1');
  });
});
