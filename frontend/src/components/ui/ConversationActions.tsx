import { useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { MoreHoriz } from 'iconoir-react';

import { cn } from '../../lib/utils';
import type { SidebarTask } from './SidebarNav';

export type SidebarSessionActionResult =
  | 'ok'
  | 'not-found'
  | 'not-archived'
  | 'running'
  | 'conflict'
  | 'failed';

export function ConversationActions({
  task,
  onSetArchived,
  onDelete,
  onNotice,
}: {
  task: SidebarTask;
  onSetArchived?: (taskId: string, archived: boolean) => Promise<SidebarSessionActionResult>;
  onDelete?: (taskId: string) => Promise<SidebarSessionActionResult>;
  onNotice: (message: string | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteMessage, setDeleteMessage] = useState<string | null>(null);
  const [position, setPosition] = useState({ left: 0, top: 0 });
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const menuId = useId();
  const titleId = useId();
  const descriptionId = useId();

  const closeMenu = (returnFocus = false) => {
    setOpen(false);
    if (returnFocus) trigger.current?.focus();
  };

  useLayoutEffect(() => {
    if (!open || !trigger.current) return;
    const rect = trigger.current.getBoundingClientRect();
    const menuHeight = task.archived && onDelete ? 84 : 44;
    const below = rect.bottom + menuHeight + 8 <= window.innerHeight;
    setPosition({
      left: Math.max(8, Math.min(rect.right - 184, window.innerWidth - 192)),
      top: below ? rect.bottom + 4 : Math.max(8, rect.top - menuHeight - 4),
    });
    menu.current?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus();

    const outside = (event: PointerEvent) => {
      if (!trigger.current?.contains(event.target as Node) && !menu.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const dismiss = () => setOpen(false);
    document.addEventListener('pointerdown', outside);
    window.addEventListener('scroll', dismiss, true);
    window.addEventListener('resize', dismiss);
    return () => {
      document.removeEventListener('pointerdown', outside);
      window.removeEventListener('scroll', dismiss, true);
      window.removeEventListener('resize', dismiss);
    };
  }, [open, task.archived, onDelete]);

  useLayoutEffect(() => {
    if (!deleteOpen) return;
    const node = dialog.current;
    if (node && !node.open) {
      if (typeof node.showModal === 'function') node.showModal();
      else node.setAttribute('open', '');
    }
    node?.querySelector<HTMLButtonElement>('[data-dialog-cancel]')?.focus();
    return () => {
      if (node?.open) {
        if (typeof node.close === 'function') node.close();
        else node.removeAttribute('open');
      }
    };
  }, [deleteOpen]);

  const resultMessage = (result: SidebarSessionActionResult, action: 'archive' | 'restore' | 'delete') => {
    if (result === 'ok' || (action === 'delete' && result === 'not-found')) return null;
    if (result === 'running') return '对话正在执行，请结束后再操作。';
    if (result === 'not-archived') return '请先归档这条对话，再永久删除。';
    if (result === 'conflict') return '对话已在其他窗口更新，请刷新列表后重试。';
    if (result === 'not-found') return '这条对话已不存在，请刷新列表。';
    return action === 'archive' ? '归档未完成，请稍后重试。' : action === 'restore' ? '移出归档未完成，请稍后重试。' : '删除未完成，请稍后重试。';
  };

  const setArchived = async (archived: boolean) => {
    if (!onSetArchived) return;
    onNotice(null);
    closeMenu(true);
    const result = await onSetArchived(task.id, archived);
    const message = resultMessage(result, archived ? 'archive' : 'restore');
    onNotice(message ?? (archived ? '对话已归档。' : '对话已移出归档。'));
  };

  const confirmDelete = async () => {
    if (!onDelete || deleting) return;
    setDeleting(true);
    setDeleteMessage(null);
    const result = await onDelete(task.id);
    const message = resultMessage(result, 'delete');
    if (message) {
      setDeleteMessage(message);
      setDeleting(false);
      return;
    }
    setDeleteOpen(false);
    setDeleting(false);
    onNotice('对话已永久删除。');
  };

  return (
    <>
      <button
        ref={trigger}
        type="button"
        aria-label="更多对话操作"
        aria-description={`当前对话：${task.title}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        title={`对话操作：${task.title}`}
        className={cn(
          'absolute top-1/2 right-1.5 z-20 grid size-6 -translate-y-1/2 place-items-center rounded-chip text-ink-3 opacity-0 transition-opacity duration-150 hover:bg-hover-2 hover:text-ink focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent group-hover/task:opacity-100 group-focus-within/task:opacity-100 [@media(hover:none)]:opacity-100',
          open && 'bg-hover-2 text-ink opacity-100',
        )}
        onClick={(event) => {
          event.stopPropagation();
          setOpen((value) => !value);
        }}
      >
        <MoreHoriz aria-hidden className="size-4" />
      </button>
      {open && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={menu}
              id={menuId}
              role="menu"
              aria-label={`${task.title}的更多操作`}
              style={position}
              className="fixed z-50 w-44 rounded-control border border-line bg-surface p-1 shadow-overlay"
              onKeyDown={(event) => {
                if (event.key === 'Escape') {
                  event.preventDefault();
                  closeMenu(true);
                  return;
                }
                if (event.key === 'Tab') {
                  closeMenu();
                  return;
                }
                const controls = Array.from(menu.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? []);
                const index = controls.indexOf(document.activeElement as HTMLButtonElement);
                if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) && controls.length) {
                  event.preventDefault();
                  const next = event.key === 'Home'
                    ? 0
                    : event.key === 'End'
                      ? controls.length - 1
                      : (index + (event.key === 'ArrowDown' ? 1 : -1) + controls.length) % controls.length;
                  controls[next]?.focus();
                }
              }}
            >
              {onSetArchived ? (
                <button
                  type="button"
                  role="menuitem"
                  className="flex h-9 w-full items-center rounded-control px-2 text-left text-ui text-ink-2 hover:bg-hover focus:bg-hover focus:outline-none"
                  onClick={() => void setArchived(!task.archived)}
                >
                  {task.archived ? '移出归档' : '归档对话'}
                </button>
              ) : null}
              {task.archived && onDelete ? (
                <button
                  type="button"
                  role="menuitem"
                  className="flex h-9 w-full items-center rounded-control px-2 text-left text-ui text-red hover:bg-red-tint focus:bg-red-tint focus:outline-none"
                  onClick={() => {
                    closeMenu(true);
                    setDeleteMessage(null);
                    setDeleteOpen(true);
                  }}
                >
                  删除对话
                </button>
              ) : null}
            </div>,
            document.body,
          )
        : null}

      {deleteOpen && typeof document !== 'undefined'
        ? createPortal(
            <dialog
              ref={dialog}
              role="alertdialog"
              aria-labelledby={titleId}
              aria-describedby={descriptionId}
              aria-modal="true"
              className="fixed inset-0 z-50 m-auto w-[calc(100%_-_32px)] max-w-sm rounded-card border border-line bg-surface p-4 text-ink shadow-overlay backdrop:bg-scrim"
              onCancel={(event) => {
                event.preventDefault();
                if (!deleting) setDeleteOpen(false);
              }}
            >
              <h2 id={titleId} className="text-title font-semibold">删除对话？</h2>
              <p id={descriptionId} className="mt-3 break-words text-ui text-ink-2">
                将永久删除「{task.title}」的消息、执行记录、候选内容和任务关联。此操作无法撤销。
              </p>
              {deleteMessage ? <p role="alert" className="mt-3 text-ui text-red">{deleteMessage}</p> : null}
              <div className="mt-5 flex justify-end gap-2">
                <button
                  type="button"
                  data-dialog-cancel
                  disabled={deleting}
                  className="h-9 rounded-control px-3 text-ui text-ink-2 hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
                  onClick={() => setDeleteOpen(false)}
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={deleting}
                  className="h-9 rounded-control bg-red px-3 text-ui font-medium text-white hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red disabled:opacity-50"
                  onClick={() => void confirmDelete()}
                >
                  {deleting ? '正在删除…' : '永久删除对话'}
                </button>
              </div>
            </dialog>,
            document.body,
          )
        : null}
    </>
  );
}
