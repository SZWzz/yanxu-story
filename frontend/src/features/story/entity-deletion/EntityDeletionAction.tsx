import { authorErrorDetail } from '../../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';
import { AlertDialog } from '@heroui/react';

import { Button } from '../../../components/ui/Button';
import { deleteStoryEntity, fetchEntity } from '../../../services/story';
import type { StoryEntityRow } from '../../../services/story';

import '../material-management-heroui.css';

type Notice = { tone: 'error' | 'info'; text: string } | null;

interface EntityDeletionProps {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
  onDeleted: () => void;
}

/** The detail menu and library use the same deletion confirmation and transport states. */
export function EntityDeletionAction(props: EntityDeletionProps) {
  const [confirmationOpen, setConfirmationOpen] = useState(false);
  const menuItemRef = useRef<HTMLButtonElement | null>(null);
  const wasConfirmationOpen = useRef(false);
  useEffect(() => {
    if (wasConfirmationOpen.current && !confirmationOpen) menuItemRef.current?.focus();
    wasConfirmationOpen.current = confirmationOpen;
  }, [confirmationOpen]);

  return <>
    <button ref={menuItemRef} type="button" role="menuitem"
      className="flex w-full items-center rounded-control px-2 py-1.5 text-left text-ui text-red hover:bg-red-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      onClick={() => setConfirmationOpen(true)}>删除资料</button>
    {confirmationOpen ? <EntityDeletionDialog {...props} onCancel={() => setConfirmationOpen(false)} /> : null}
  </>;
}

/** Owns confirmation, deletion transport outcomes, and explicit reconciliation. */
export function EntityDeletionDialog({ projectId, entity, onEntityReloaded, onDeleted, onCancel }:
  EntityDeletionProps & { onCancel: () => void }) {
  const [busy, setBusy] = useState(false);
  const [needsReconciliation, setNeedsReconciliation] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [deleteTarget, setDeleteTarget] = useState(entity);
  useEffect(() => setDeleteTarget(entity), [entity]);

  const cancel = () => {
    if (busy) return;
    onCancel();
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
      setNotice({ tone: 'error', text: `资料仍待核对：${authorErrorDetail(result.detail)}` });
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
        text: '删除结果待确认。请先刷新列表，避免重复删除。',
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
      setNotice({ tone: 'error', text: `无法删除：${result.message}` });
      return;
    }
    setNotice({ tone: 'error', text: `删除资料失败：${authorErrorDetail(result.detail)}` });
  };

  return (
      <AlertDialog.Backdrop
        isOpen
        isDismissable={false}
        isKeyboardDismissDisabled={busy}
        onOpenChange={(next) => { if (!next) cancel(); }}
        className="fixed inset-0 z-[70] bg-scrim p-4"
      >
        <AlertDialog.Container size="sm" className="w-full max-w-md">
          <AlertDialog.Dialog
            aria-labelledby="entity-delete-title"
            aria-describedby="entity-delete-description"
            className="w-full rounded-control border border-line bg-surface p-4 shadow-overlay"
          >
            <AlertDialog.Header>
              <AlertDialog.Heading id="entity-delete-title" className="text-title font-semibold text-ink">
                删除故事资料
              </AlertDialog.Heading>
            </AlertDialog.Header>
            <AlertDialog.Body>
              <p className="mt-2 text-ui text-ink-2">
                确认删除“{deleteTarget.name}”吗？此操作会删除资料本身、人物档案（如有），以及它关联的关系、事实、认知、披露、可见名单和图片挂载，并从故事线成员中移除。
              </p>
              <p id="entity-delete-description" className="mt-2 text-ui text-ink-3">
                资料设定文档块会一并清理；章节正文和图片文件会保留。仍绑定规则的世界需要先解除绑定。
              </p>
              {notice ? (
                <p role={notice.tone === 'error' ? 'alert' : 'status'} className={`mt-3 text-ui ${notice.tone === 'error' ? 'text-red' : 'text-ink-2'}`}>
                  {notice.text}
                </p>
              ) : null}
            </AlertDialog.Body>
            <AlertDialog.Footer className="mt-4 flex justify-end gap-2">
              <Button autoFocus size="sm" variant="quiet" disabled={busy} onClick={cancel}>
                取消
              </Button>
              {needsReconciliation ? (
                <Button size="sm" variant="accent" disabled={busy} onClick={() => void reconcile()}>
                  {busy ? '正在读取…' : '重新读取核对'}
                </Button>
              ) : (
                <Button size="sm" variant="danger" disabled={busy} onClick={() => void confirm()}>
                  {busy ? '正在删除…' : '确认删除'}
                </Button>
              )}
            </AlertDialog.Footer>
          </AlertDialog.Dialog>
        </AlertDialog.Container>
      </AlertDialog.Backdrop>
  );
}
