import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { NotificationCenter } from './NotificationCenter';
import type { DesktopBridge } from '../../services/desktop';
import type { NotificationItem } from '../../services/notifications';

afterEach(() => {
  cleanup();
  delete window.yanxuDesktop;
});

function item(overrides: Partial<NotificationItem> = {}): NotificationItem {
  return {
    id: 'ntf-1',
    project_id: 'alpha',
    kind: 'proposal_pending',
    title: '设定提案等待审阅',
    body: '查看「故事事实」提案，再决定是否采用。',
    tone: 'info',
    target: { section: 'version', tab: 'proposals', proposalId: 'proposal-1' },
    created_at: new Date().toISOString(),
    read_at: null,
    read: false,
    ...overrides,
  };
}

function renderCenter(overrides: Partial<Parameters<typeof NotificationCenter>[0]> = {}) {
  const props = {
    notifications: [item()],
    unreadCount: 1,
    loading: false,
    error: null,
    filter: 'all' as const,
    onFilterChange: vi.fn(),
    onClose: vi.fn(),
    onRefresh: vi.fn(),
    onMarkAllRead: vi.fn(),
    onMarkRead: vi.fn(),
    onDismiss: vi.fn(),
    onOpenNotification: vi.fn(),
    ...overrides,
  };
  render(<NotificationCenter {...props} />);
  return props;
}

describe('NotificationCenter', () => {
  it('keeps focus in the drawer and returns to the bell after Escape', () => {
    const bell = document.createElement('button');
    document.body.append(bell);
    bell.focus();
    const props = renderCenter();
    const close = screen.getByRole('button', { name: '关闭通知' });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(screen.getByRole('button', { name: /移除通知/ }));
    fireEvent.keyDown(document.activeElement!, { key: 'Tab' });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close, { key: 'Escape' });
    expect(props.onClose).toHaveBeenCalledTimes(1);
    cleanup();
    expect(document.activeElement).toBe(bell);
    bell.remove();
  });

  it('shows unread state, opens a notification, and exposes mark-read and dismiss actions', () => {
    const props = renderCenter();
    const dialog = screen.getByRole('dialog', { name: '通知' });
    expect(dialog.getAttribute('data-side')).toBe('left');
    expect(dialog.className).toContain('border-r');
    expect(dialog.parentElement?.className).toContain('justify-start');
    expect(within(dialog).getByText('1 条未读')).toBeTruthy();
    expect(within(dialog).getByText('设定提案等待审阅')).toBeTruthy();
    expect(within(dialog).getByText('查看「故事事实」提案，再决定是否采用。')).toBeTruthy();

    fireEvent.click(within(dialog).getByText('设定提案等待审阅').closest('button')!);
    expect(props.onOpenNotification).toHaveBeenCalledWith(expect.objectContaining({ id: 'ntf-1' }));

    fireEvent.click(within(dialog).getByRole('button', { name: '将“设定提案等待审阅”标为已读' }));
    expect(props.onMarkRead).toHaveBeenCalledWith('ntf-1');

    fireEvent.click(within(dialog).getByRole('button', { name: '移除通知“设定提案等待审阅”' }));
    expect(props.onDismiss).toHaveBeenCalledWith('ntf-1');

    fireEvent.click(within(dialog).getByRole('button', { name: '全部标为已读' }));
    expect(props.onMarkAllRead).toHaveBeenCalledTimes(1);
    fireEvent.click(within(dialog).getByRole('button', { name: '刷新通知' }));
    expect(props.onRefresh).toHaveBeenCalledTimes(1);
  });

  it('filters unread rows and explains empty and failed states', () => {
    const props = renderCenter({
      notifications: [item({ id: 'read', read: true, read_at: new Date().toISOString() })],
      unreadCount: 0,
      filter: 'unread',
    });
    const dialog = screen.getByRole('dialog', { name: '通知' });
    expect(within(dialog).getByText('没有未读通知')).toBeTruthy();
    expect(within(dialog).queryByText('设定提案等待审阅')).toBeNull();
    fireEvent.click(within(dialog).getByRole('tab', { name: '全部' }));
    expect(props.onFilterChange).toHaveBeenCalledWith('all');
    expect((within(dialog).getByRole('button', { name: '全部标为已读' }) as HTMLButtonElement).disabled).toBe(true);

    cleanup();
    renderCenter({ notifications: [], unreadCount: 0, error: 'HTTP 503' });
    expect(screen.getByRole('alert').textContent).toContain('HTTP 503');
    expect(screen.queryByText('还没有通知')).toBeNull();
  });

  it('starts below the macOS desktop titlebar strip so traffic lights stay uncovered', () => {
    renderCenter();
    const browserOverlay = screen.getByRole('dialog', { name: '通知' }).parentElement!;
    expect(browserOverlay.className).toContain('inset-0');
    expect(browserOverlay.className).not.toContain('top-9');

    cleanup();
    window.yanxuDesktop = {
      isDesktop: true,
      platform: 'win32',
      getStatus: async () => ({ phase: 'ready', platform: 'win32' }),
      onStatus: () => () => {},
    } as unknown as DesktopBridge;
    renderCenter();
    const winOverlay = screen.getByRole('dialog', { name: '通知' }).parentElement!;
    expect(winOverlay.className).toContain('inset-0');
    expect(winOverlay.className).not.toContain('top-9');

    cleanup();
    window.yanxuDesktop = {
      isDesktop: true,
      platform: 'darwin',
      getStatus: async () => ({ phase: 'ready', platform: 'darwin' }),
      onStatus: () => () => {},
    } as unknown as DesktopBridge;
    renderCenter();
    const macDialog = screen.getByRole('dialog', { name: '通知' });
    const macOverlay = macDialog.parentElement!;
    expect(macOverlay.className).toContain('top-9');
    expect(macOverlay.className).not.toContain('inset-0');
    expect(macDialog.className).toContain('border-t');
  });
});
