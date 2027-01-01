import { Bell, Check, Refresh, Trash, Xmark } from 'iconoir-react';
import { useEffect, useRef } from 'react';
import { Button } from '../../components/ui/Button';
import { handleFocusTrapKey } from '../../lib/focusTrap';
import { updatedLabel } from '../../lib/time';
import { cn } from '../../lib/utils';
import { isMacDesktopShell } from '../../services/desktop';
import type { NotificationItem, NotificationTone } from '../../services/notifications';

export type NotificationFilter = 'all' | 'unread';

const TONE_DOT: Record<NotificationTone, string> = {
  info: 'bg-accent',
  success: 'bg-green',
  warning: 'bg-orange',
  error: 'bg-red',
};

export function NotificationCenter({
  notifications,
  unreadCount,
  loading,
  error,
  filter,
  onFilterChange,
  onClose,
  onRefresh,
  onMarkAllRead,
  onMarkRead,
  onDismiss,
  onOpenNotification,
  side = 'left',
}: {
  notifications: readonly NotificationItem[];
  unreadCount: number;
  loading: boolean;
  error: string | null;
  filter: NotificationFilter;
  onFilterChange: (filter: NotificationFilter) => void;
  onClose: () => void;
  onRefresh: () => void;
  onMarkAllRead: () => void;
  onMarkRead: (notificationId: string) => void;
  onDismiss: (notificationId: string) => void;
  onOpenNotification: (notification: NotificationItem) => void;
  /** Match the navigation/sidebar side: the bell lives in the left rail. */
  side?: 'left' | 'right';
}) {
  const visible = filter === 'unread' ? notifications.filter(item => !item.read) : notifications;
  const macDesktop = isMacDesktopShell();
  const dialog = useRef<HTMLElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const opener = document.activeElement;
    closeButton.current?.focus();
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected && document.activeElement === document.body) {
        opener.focus();
      }
    };
  }, []);
  // An action can disappear after marking a notification read or removing it.
  useEffect(() => {
    if (document.activeElement === document.body) closeButton.current?.focus();
  }, [notifications, filter]);
  return (
    <div
      role="presentation"
      className={cn(
        'fixed z-50 flex bg-scrim animate-[fade-in_150ms_var(--ease-out-strong)]',
        macDesktop ? 'inset-x-0 bottom-0 top-9' : 'inset-0',
        side === 'left' ? 'justify-start' : 'justify-end',
      )}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <aside
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-label="通知"
        onKeyDown={event => {
          if (event.defaultPrevented || event.nativeEvent.isComposing) return;
          if (event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            onClose();
          } else if (handleFocusTrapKey(event, dialog.current)) event.preventDefault();
        }}
        data-side={side}
        className={cn(
          'flex h-full w-full max-w-[440px] flex-col border-line bg-surface text-ink shadow-overlay',
          macDesktop && 'border-t',
          side === 'left' ? 'border-r' : 'border-l',
        )}
      >
        <header className="flex shrink-0 items-center gap-2 border-b border-line-soft px-4 py-3">
          <Bell className="size-4 shrink-0 text-ink-2" aria-hidden />
          <h2 className="text-title font-semibold">通知</h2>
          <span className="text-meta text-ink-3">{unreadCount} 条未读</span>
          <button
            ref={closeButton}
            type="button"
            aria-label="关闭通知"
            onClick={onClose}
            className="ml-auto grid size-8 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Xmark className="size-4" aria-hidden />
          </button>
        </header>

        <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line-soft px-4 py-2">
          <div role="tablist" aria-label="通知筛选" className="flex items-center gap-1 rounded-control bg-inset p-0.5">
            {(['all', 'unread'] as const).map((value) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={filter === value}
                onClick={() => onFilterChange(value)}
                className={cn(
                  'h-7 rounded-chip px-2.5 text-ui transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  filter === value ? 'bg-surface text-ink shadow-btn' : 'text-ink-2 hover:bg-hover hover:text-ink',
                )}
              >
                {value === 'all' ? '全部' : '未读'}
              </button>
            ))}
          </div>
          <Button size="xs" variant="quiet" onClick={onRefresh} aria-label="刷新通知">
            <Refresh className="size-3.5" aria-hidden />
            刷新
          </Button>
          <Button
            size="xs"
            variant="quiet"
            className="ml-auto"
            disabled={unreadCount === 0}
            onClick={onMarkAllRead}
          >
            全部标为已读
          </Button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {error ? (
            <div role="alert" className="mb-3 flex flex-wrap items-center gap-2 rounded-control bg-red-tint px-3 py-2 text-meta text-red">
              <span className="min-w-0 flex-1">通知读取失败：{error}</span>
              <Button size="xs" variant="quiet" onClick={onRefresh}>重试</Button>
            </div>
          ) : null}
          {loading && notifications.length === 0 ? (
            <div role="status" aria-label="正在读取通知" className="flex flex-col gap-2 py-1">
              <span className="sr-only">正在读取通知…</span>
              {[0, 1, 2].map((i) => (
                <div key={i} aria-hidden className="animate-pulse rounded-card border border-line-soft bg-page p-3">
                  <div className="h-4 w-2/5 rounded-chip bg-inset" />
                  <div className="mt-2 h-3 w-4/5 rounded-chip bg-inset" />
                  <div className="mt-2 h-3 w-1/4 rounded-chip bg-inset" />
                </div>
              ))}
            </div>
          ) : null}
          {!loading && !error && visible.length === 0 ? (
            <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
              <span className="grid size-10 place-items-center rounded-full bg-inset text-ink-3">
                <Bell className="size-5" aria-hidden />
              </span>
              <p className="text-ui font-medium text-ink-2">
                {filter === 'unread' ? '没有未读通知' : '还没有通知'}
              </p>
              <p className="max-w-[280px] text-meta text-ink-3">
                任务需要你处理、任务完成，或提案等待审阅时，会出现在这里。
              </p>
            </div>
          ) : null}
          {visible.length > 0 ? (
            <ul aria-label="通知列表" className="flex flex-col gap-2">
              {visible.map((item) => (
                <li
                  key={item.id}
                  className={cn(
                    'rounded-card border p-3 transition-colors',
                    item.read
                      ? 'border-line bg-surface hover:bg-hover/60'
                      : 'border-accent-ring bg-accent-tint/40 hover:bg-accent-tint/60',
                  )}
                >
                  <div className="flex items-start gap-2">
                    <span
                      aria-hidden
                      className={cn(
                        'mt-1 size-2 shrink-0 rounded-full',
                        item.read ? 'bg-line-strong' : TONE_DOT[item.tone],
                      )}
                    />
                    <button
                      type="button"
                      onClick={() => onOpenNotification(item)}
                      className="min-w-0 flex-1 rounded-control text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      <span className="block text-ui font-medium text-ink">{item.title}</span>
                      {item.body ? (
                        <span className="mt-1 block whitespace-pre-wrap text-meta text-ink-2">{item.body}</span>
                      ) : null}
                      <span className="mt-1 block text-meta text-ink-3">{updatedLabel(item.created_at)}</span>
                    </button>
                    <div className="flex shrink-0 items-center gap-1">
                      {!item.read ? (
                        <button
                          type="button"
                          aria-label={`将“${item.title}”标为已读`}
                          title="标为已读"
                          onClick={() => onMarkRead(item.id)}
                          className="grid size-7 place-items-center rounded-control text-ink-3 hover:bg-hover hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        >
                          <Check className="size-3.5" aria-hidden />
                        </button>
                      ) : null}
                      <button
                        type="button"
                        aria-label={`移除通知“${item.title}”`}
                        title="移除通知"
                        onClick={() => onDismiss(item.id)}
                        className="grid size-7 place-items-center rounded-control text-ink-3 transition-colors hover:bg-red-tint hover:text-red focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                      >
                        <Trash className="size-3.5" aria-hidden />
                      </button>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </aside>
    </div>
  );
}
