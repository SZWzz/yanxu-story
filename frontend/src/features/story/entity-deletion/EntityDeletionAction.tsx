import { type KeyboardEvent, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import { Button } from '../../../components/ui/Button';
import { deleteStoryEntity, fetchEntity } from '../../../services/story';
import type { StoryEntityRow } from '../../../services/story';

type Notice = { tone: 'error' | 'info'; text: string } | null;

/** Owns confirmation, deletion transport outcomes, and explicit reconciliation. */
export function EntityDeletionAction({
  projectId,
  entity,
  onEntityReloaded,
  onDeleted,
}: {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
  onDeleted: () => void;
}) {
  const [confirmationOpen, setConfirmationOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [needsReconciliation, setNeedsReconciliation] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [deleteTarget, setDeleteTarget] = useState(entity);
  const menuItemRef = useRef<HTMLButtonElement | null>(null);
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const dialogRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (confirmationOpen) cancelRef.current?.focus();
  }, [confirmationOpen]);

  useEffect(() => setDeleteTarget(entity), [entity]);

  const cancel = () => {
    if (busy) return;
    setConfirmationOpen(false);
    setNotice(null);
    setNeedsReconciliation(false);
    menuItemRef.current?.focus();
  };

  const reconcile = async () => {
    setBusy(true);
    setNotice(null);
    const result = await fetchEntity(projectId, entity.id);
    setBusy(false);
    if (result.kind === 'ok') {
      setDeleteTarget(result.entity);
      onEntityReloaded(result.entity);
      setNeedsReconciliation(false);
      setNotice({ tone: 'info', text: '资料仍然存在，已读取到最新版本。请再次确认是否删除。' });
    } else if (result.kind === 'not-found') {
      onDeleted();
    } else if (result.kind === 'unauthorized') {
      setNotice({ tone: 'error', text: '登录状态已失效，无法核对资料。' });
    } else {
      setNotice({ tone: 'error', text: `资料仍待核对：${result.detail}` });
    }
  };

  const confirm = async () => {
    if (busy || needsReconciliation) return;
    setBusy(true);
    setNotice(null);
    const result = await deleteStoryEntity(
      projectId,
      deleteTarget.id,
      deleteTarget.revision_id,
      deleteTarget.updated_at,
    );
    setBusy(false);
    if (result.kind === 'ok' || result.kind === 'not-found') {
      onDeleted();
      return;
    }
    if (result.kind === 'unauthorized') {
      setNotice({ tone: 'error', text: '登录状态已失效，无法删除资料。' });
      return;
    }
    if (result.kind === 'unknown-outcome') {
      setNeedsReconciliation(true);
      setNotice({
        tone: 'error',
        text: '服务器没有明确返回删除结果。为避免重复操作，请先重新读取核对。',
      });
      return;
    }
    if (result.kind === 'refused' && result.code === 'world_has_rules') {
      setNotice({ tone: 'error', text: '这个世界仍绑定着世界规则，请先解除或处理规则后再删除。' });
      return;
    }
    if (result.kind === 'refused' && result.code === 'revision_conflict') {
      setNeedsReconciliation(true);
      setNotice({ tone: 'error', text: '资料版本已变化，请先重新读取核对，再决定是否删除。' });
      return;
    }
    if (result.kind === 'refused') {
      setNotice({ tone: 'error', text: `服务器拒绝删除：${result.message}` });
      return;
    }
    setNotice({ tone: 'error', text: `删除资料失败：${result.detail}` });
  };

  const onDialogKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === 'Escape' && !busy) {
      event.preventDefault();
      cancel();
      return;
    }
    if (event.key !== 'Tab') return;
    const controls = Array.from(
      dialogRef.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? [],
    );
    if (controls.length < 2) return;
    const first = controls[0];
    const last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  return (
    <>
      <button
        ref={menuItemRef}
        type="button"
        role="menuitem"
        className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-[12px] text-red hover:bg-red-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        onClick={() => {
          setNotice(null);
          setNeedsReconciliation(false);
          setConfirmationOpen(true);
        }}
      >
        删除资料
      </button>
      {confirmationOpen && typeof document !== 'undefined' ? createPortal(
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/35 p-4">
          <section
            ref={dialogRef}
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="entity-delete-title"
            aria-describedby="entity-delete-description"
            tabIndex={-1}
            onKeyDown={onDialogKeyDown}
            className="w-full max-w-md rounded-lg border border-line bg-surface p-4 shadow-overlay"
          >
            <h2 id="entity-delete-title" className="text-[15px] font-semibold text-ink">删除故事资料</h2>
            <p className="mt-2 text-[13px] text-ink-2">
              确认删除“{deleteTarget.name}”吗？此操作会删除资料本身、人物档案（如有），以及它关联的关系、事实、认知、披露、可见名单和图片挂载，并从故事线成员中移除。
            </p>
            <p id="entity-delete-description" className="mt-2 text-[12px] text-ink-3">
              资料设定文档块会一并清理；章节正文和图片文件会保留。仍绑定规则的世界需要先解除绑定。
            </p>
            {notice ? (
              <p role={notice.tone === 'error' ? 'alert' : 'status'} className={`mt-3 text-[12px] ${notice.tone === 'error' ? 'text-red' : 'text-ink-2'}`}>
                {notice.text}
              </p>
            ) : null}
            <div className="mt-4 flex justify-end gap-2">
              <button
                ref={cancelRef}
                type="button"
                disabled={busy}
                onClick={cancel}
                className="h-[27px] rounded-full bg-surface px-3 text-[13px] text-ink shadow-btn hover:bg-inset focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50"
              >
                取消
              </button>
              {needsReconciliation ? (
                <Button size="sm" variant="accent" disabled={busy} onClick={() => void reconcile()}>
                  {busy ? '正在读取…' : '重新读取核对'}
                </Button>
              ) : (
                <Button size="sm" variant="danger" disabled={busy} onClick={() => void confirm()}>
                  {busy ? '正在删除…' : '确认删除'}
                </Button>
              )}
            </div>
          </section>
        </div>,
        document.body,
      ) : null}
    </>
  );
}
