import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { AccountMenu, type AccountView } from './AccountMenu';

const online: AccountView = {
  mode: 'identity',
  displayName: '沈知微',
  email: 'shen@example.com',
  status: 'online',
};

function renderMenu(account: AccountView, overrides: Partial<Parameters<typeof AccountMenu>[0]> = {}) {
  const props = {
    account,
    variant: 'row' as const,
    onLogout: vi.fn(),
    onRelogin: vi.fn(),
    onRecheck: vi.fn(),
    onSwitchAccount: vi.fn(),
    ...overrides,
  };
  render(<AccountMenu {...props} />);
  return props;
}

describe('AccountMenu', () => {
  it('shows who is signed in and whether the account service is reachable', () => {
    renderMenu(online);
    expect(screen.getByText('沈知微')).toBeTruthy();
    expect(screen.getByText(/在线 · shen@example\.com/)).toBeTruthy();
  });

  it('opens the menu and signs out from it', () => {
    const props = renderMenu(online);
    const button = screen.getByRole('button', { name: '账号菜单：沈知微' });

    fireEvent.click(button);

    const menu = screen.getByRole('menu', { name: '账号菜单' });
    expect(menu).toBeTruthy();
    expect(screen.getByRole('menuitem', { name: /切换账号/ })).toBeTruthy();
    fireEvent.click(screen.getByRole('menuitem', { name: /退出登录/ }));

    expect(props.onLogout).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('offers a recheck when the account service is offline', () => {
    const props = renderMenu({ ...online, status: 'offline' });
    fireEvent.click(screen.getByRole('button', { name: '账号菜单：沈知微' }));

    expect(screen.getByText(/离线 · 作品仍保存在本机/)).toBeTruthy();
    fireEvent.click(screen.getByRole('menuitem', { name: /重新检查连接/ }));

    expect(props.onRecheck).toHaveBeenCalledTimes(1);
  });

  it('asks for a new sign-in when the session was revoked', () => {
    const props = renderMenu({ ...online, status: 'revoked' });
    fireEvent.click(screen.getByRole('button', { name: '账号菜单：沈知微' }));

    expect(screen.getByText('登录已失效')).toBeTruthy();
    fireEvent.click(screen.getByRole('menuitem', { name: /重新登录/ }));
    expect(props.onRelogin).toHaveBeenCalledTimes(1);
  });

  it('describes a password-only workspace without inventing an account', () => {
    renderMenu({ mode: 'password', displayName: '本地工作区', email: '', status: 'local' });
    expect(screen.getByText('本地工作区')).toBeTruthy();
    expect(screen.getByText('未连接账号服务')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '账号菜单：本地工作区' }));
    expect(screen.queryByRole('menuitem', { name: /切换账号/ })).toBeNull();
    expect(screen.getByRole('menuitem', { name: /退出登录/ })).toBeTruthy();
  });

  it('closes on Escape and gives focus back to the trigger', () => {
    renderMenu(online);
    const button = screen.getByRole('button', { name: '账号菜单：沈知微' });
    fireEvent.click(button);
    expect(screen.getByRole('menu')).toBeTruthy();

    fireEvent.keyDown(document, { key: 'Escape' });

    expect(screen.queryByRole('menu')).toBeNull();
    expect(document.activeElement).toBe(button);
  });

  it('keeps the collapsed trigger labelled and reachable', () => {
    renderMenu(online, { variant: 'avatar' });
    const button = screen.getByRole('button', { name: '账号菜单：沈知微' });
    expect(button.getAttribute('aria-haspopup')).toBe('menu');

    fireEvent.click(button);
    expect(screen.getByRole('menu')).toBeTruthy();
  });
});

afterEach(cleanup);
