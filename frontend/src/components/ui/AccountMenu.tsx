import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Book, LogIn, LogOut, RefreshDouble, Repeat, Settings } from 'iconoir-react';

import { AccountDialog } from './AccountDialog';
import { cn } from '../../lib/utils';

/**
 * The author's account entry at the bottom of the project rail.
 *
 * It answers three questions the rest of the UI never did: who am I, is the account
 * service reachable right now, and how do I sign out. The status is always written out
 * (`离线`, `登录已失效`) — the coloured dot is an accent, never the only signal.
 */

export type AccountStatus = 'online' | 'offline' | 'revoked' | 'local';

export interface AccountView {
  mode: 'identity' | 'password';
  displayName: string;
  email: string;
  status: AccountStatus;
}

const STATUS_LABEL: Record<AccountStatus, string> = {
  online: '在线',
  offline: '离线',
  revoked: '登录已失效',
  local: '',
};

const STATUS_HINT: Record<AccountStatus, string> = {
  online: '在线',
  offline: '离线 · 作品仍保存在本机',
  revoked: '登录已失效',
  local: '未连接账号服务',
};

const DOT_CLASS: Record<AccountStatus, string> = {
  online: 'bg-green',
  offline: 'bg-orange',
  revoked: 'bg-red',
  local: 'bg-ink-3',
};

function initialOf(account: AccountView): string {
  const source = account.displayName.trim() || account.email.trim();
  return source ? Array.from(source)[0].toUpperCase() : '·';
}

function rowMeta(account: AccountView): string {
  if (account.status === 'local') return STATUS_HINT.local;
  const label = STATUS_LABEL[account.status];
  return account.email ? `${label} · ${account.email}` : label;
}

function Avatar({ account, size }: { account: AccountView; size: 'row' | 'avatar' }) {
  const box = size === 'row' ? 'size-7' : 'size-7';
  if (account.status === 'local') {
    return (
      <span aria-hidden className={cn('grid flex-none place-items-center rounded-full bg-inset text-ink-3', box)}>
        <Book className="size-4" />
      </span>
    );
  }
  return (
    <span
      aria-hidden
      className={cn('grid flex-none place-items-center rounded-full bg-accent-tint text-accent-ink text-ui font-semibold', box)}
    >
      {initialOf(account)}
    </span>
  );
}

function MenuItem({
  icon,
  label,
  danger = false,
  onClick,
}: {
  icon: React.ReactNode;
  label: string;
  danger?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      role="menuitem"
      onClick={onClick}
      className={cn(
        'flex h-8 w-full items-center gap-2 rounded-control px-2 text-left text-ui hover:bg-hover focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
        danger ? 'text-red' : 'text-ink-2 hover:text-ink',
      )}
    >
      {icon}
      <span className="min-w-0 flex-1 truncate">{label}</span>
    </button>
  );
}

export interface AccountMenuProps {
  account: AccountView;
  variant: 'row' | 'avatar';
  onLogout: () => void;
  /** Only meaningful while the account service is configured. */
  onRelogin?: () => void;
  onRecheck?: () => void;
  /** Sign out and land on /login: the same action, phrased for a different intent. */
  onSwitchAccount?: () => void;
}

export function AccountMenu({
  account,
  variant,
  onLogout,
  onRelogin,
  onRecheck,
  onSwitchAccount,
}: AccountMenuProps) {
  const [open, setOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [position, setPosition] = useState({ left: 0, top: 0 });
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const close = useCallback(() => {
    setOpen(false);
    buttonRef.current?.focus();
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    const button = buttonRef.current;
    const menu = menuRef.current;
    if (!button) return;
    const rect = button.getBoundingClientRect();
    const width = menu?.offsetWidth || 248;
    const height = menu?.offsetHeight || 176;
    const gap = 6;
    const left = variant === 'row' ? rect.left : rect.right + gap;
    const top = Math.max(8, rect.top - height - gap);
    setPosition({
      left: Math.min(Math.max(8, left), Math.max(8, window.innerWidth - width - 8)),
      top,
    });
  }, [open, variant]);

  useEffect(() => {
    if (!open) return;
    const first = menuRef.current?.querySelector<HTMLButtonElement>('[role="menuitem"]');
    first?.focus();
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (menuRef.current?.contains(target) || buttonRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open, close]);

  const relogin = () => {
    setOpen(false);
    onRelogin?.();
  };
  const recheck = () => {
    setOpen(false);
    onRecheck?.();
  };
  const switchAccount = () => {
    setOpen(false);
    (onSwitchAccount ?? onLogout)();
  };
  const logout = () => {
    setOpen(false);
    onLogout();
  };

  const showRecheck = account.mode === 'identity' && account.status === 'offline' && Boolean(onRecheck);
  const showRelogin = account.mode === 'identity' && account.status === 'revoked' && Boolean(onRelogin);
  const showSwitch = account.mode === 'identity' && account.status === 'online';
  const showRecheckForRevoked = account.mode === 'identity' && account.status === 'revoked' && Boolean(onRecheck);

  const button =
    variant === 'row' ? (
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`账号菜单：${account.displayName}`}
        title={[account.displayName, account.email].filter(Boolean).join(' · ')}
        onClick={() => setOpen((value) => !value)}
        className={cn(
          'sidebar-row relative flex h-11 w-full items-center gap-2 rounded-control px-2 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
          open ? 'bg-hover' : 'hover:bg-hover',
        )}
      >
        <Avatar account={account} size="row" />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="truncate text-ui text-ink">{account.displayName}</span>
          <span className="flex min-w-0 items-center gap-1 text-meta text-ink-3">
            {account.status !== 'local' && (
              <span aria-hidden className={cn('size-1.5 flex-none rounded-full', DOT_CLASS[account.status])} />
            )}
            <span className="truncate">{rowMeta(account)}</span>
          </span>
        </span>
        <span aria-hidden className="text-ui text-ink-3">⋯</span>
      </button>
    ) : (
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`账号菜单：${account.displayName}`}
        title={account.email ? `${account.displayName} · ${account.email}` : account.displayName}
        onClick={() => setOpen((value) => !value)}
        className={cn(
          'relative grid size-11 place-items-center rounded-control focus-visible:outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-accent',
          open ? 'bg-hover-2' : 'hover:bg-hover',
        )}
      >
        <Avatar account={account} size="avatar" />
        {account.status !== 'local' && (
          <span
            aria-hidden
            className={cn(
              'absolute right-2 bottom-2 size-2 rounded-full ring-2 ring-page',
              DOT_CLASS[account.status],
            )}
          />
        )}
      </button>
    );

  return (
    <>
      {button}
      {open &&
        createPortal(
          <div
            ref={menuRef}
            role="menu"
            aria-label="账号菜单"
            style={{ left: position.left, top: position.top }}
            className="fixed z-50 w-[248px] rounded-card bg-surface p-1 shadow-overlay"
          >
            <div className="flex items-center gap-2 px-2 py-2">
              <Avatar account={account} size="row" />
              <div className="grid min-w-0 gap-1">
                <b className="truncate text-ui font-semibold text-ink">{account.displayName}</b>
                {account.email ? (
                  <span className="truncate text-meta text-ink-3">{account.email}</span>
                ) : null}
                <span className="flex items-center gap-1 text-meta text-ink-3">
                  {account.status !== 'local' && (
                    <span aria-hidden className={cn('size-1.5 rounded-full', DOT_CLASS[account.status])} />
                  )}
                  {STATUS_HINT[account.status]}
                </span>
              </div>
            </div>
            <div className="my-1 h-px bg-line-soft" />
            {account.status !== 'local' ? (
              <MenuItem
                icon={<Settings className="size-4" aria-hidden />}
                label="账号信息与设置"
                onClick={() => {
                  setOpen(false);
                  setAccountOpen(true);
                }}
              />
            ) : null}
            {showRecheck || showRecheckForRevoked ? (
              <MenuItem icon={<RefreshDouble className="size-4" aria-hidden />} label="重新检查连接" onClick={recheck} />
            ) : null}
            {showRelogin ? (
              <MenuItem icon={<LogIn className="size-4" aria-hidden />} label="重新登录" onClick={relogin} />
            ) : null}
            {showSwitch ? (
              <MenuItem icon={<Repeat className="size-4" aria-hidden />} label="切换账号" onClick={switchAccount} />
            ) : null}
            <MenuItem icon={<LogOut className="size-4" aria-hidden />} label="退出登录" danger onClick={logout} />
          </div>,
          document.body,
        )}
      <AccountDialog
        open={accountOpen}
        onClose={() => setAccountOpen(false)}
        account={account}
        onLogout={logout}
      />
    </>
  );
}
