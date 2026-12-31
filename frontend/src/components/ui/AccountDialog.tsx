import { useCallback, useEffect, useState } from 'react';
import { Modal } from '@heroui/react';
import { Book, Xmark } from 'iconoir-react';

import { cn } from '../../lib/utils';
import {
  fetchAccountSettings,
  fetchVaultOwner,
  resolveSettingsConflict,
  syncAccountSettings,
  type AccountSettingsSnapshot,
  type AccountSettingsState,
  type VaultOwnerSnapshot,
} from '../../services/accountSettings';
import { Button } from './Button';
import type { AccountView } from './AccountMenu';

/**
 * 账号信息弹窗。
 *
 * 展示账号、工作区和设置同步状态。模型连接信息统一在「设置 → 模型服务」中编辑。
 *
 * 视觉沿用产品里其它模态（`ProjectSetupDialog`、`QuickOpenDialog` 的同一套 `Modal` 约定）：
 * 圆角窗口 + `shadow-overlay`、标题栏与页脚用 `border-line` 分隔、正文 15px、说明 11px。
 */

const STATE_TEXT: Record<AccountSettingsState, string> = {
  synced: '已同步到账号',
  pending: '未同步 · 本机已保存',
  conflict: '冲突 · 另一台机器改过',
  unsupported: '账号服务未提供设置同步',
  local_only: '仅保存在本机',
  signed_out: '未登录',
};

const STATE_DOT: Record<AccountSettingsState, string> = {
  synced: 'bg-green',
  pending: 'bg-orange',
  conflict: 'bg-orange',
  unsupported: 'bg-ink-3',
  local_only: 'bg-ink-3',
  signed_out: 'bg-ink-3',
};

const STATUS_TEXT: Record<AccountView['status'], string> = {
  online: '在线',
  offline: '离线 · 作品仍保存在本机',
  revoked: '登录已失效',
  local: '未连接账号服务',
};

const STATUS_DOT: Record<AccountView['status'], string> = {
  online: 'bg-green',
  offline: 'bg-orange',
  revoked: 'bg-red',
  local: 'bg-ink-3',
};

function initialOf(account: AccountView): string {
  const source = account.displayName.trim() || account.email.trim();
  return source ? Array.from(source)[0].toUpperCase() : '·';
}

export interface AccountDialogProps {
  open: boolean;
  onClose: () => void;
  account: AccountView;
  onLogout?: () => void;
}

export function AccountDialog({ open, onClose, account, onLogout }: AccountDialogProps) {
  const [snapshot, setSnapshot] = useState<AccountSettingsSnapshot | null>(null);
  const [owner, setOwner] = useState<VaultOwnerSnapshot | null>(null);
  const [notice, setNotice] = useState('');
  const [syncing, setSyncing] = useState(false);

  const handleSync = async () => {
    setSyncing(true);
    const result = await syncAccountSettings();
    setSyncing(false);
    if (result.kind === 'ok') {
      setSnapshot(result.snapshot);
      setNotice('已重新同步账号设置。');
      return;
    }
    setNotice(result.kind === 'unauthorized' ? '登录已失效，请重新登录。' : '同步暂时不可用，请稍后再试。');
  };

  const handleResolve = async (choice: 'local' | 'remote') => {
    setSyncing(true);
    const result = await resolveSettingsConflict(choice);
    setSyncing(false);
    if (result.kind === 'ok') {
      setSnapshot(result.snapshot);
      setNotice(choice === 'local' ? '已保留本机设置并同步。' : '已使用云端设置。');
      return;
    }
    setNotice(result.kind === 'unauthorized' ? '登录已失效，请重新登录。' : '处理冲突失败，请稍后再试。');
  };

  const load = useCallback(async () => {
    const [settings, vault] = await Promise.all([fetchAccountSettings(), fetchVaultOwner()]);
    setOwner(vault);
    if (settings.kind === 'ok') {
      setSnapshot(settings.snapshot);
      setNotice('');
      return;
    }
    setSnapshot(null);
    setNotice(
      settings.kind === 'unauthorized'
        ? '登录已失效，请重新登录。'
        : settings.kind === 'unreachable'
          ? '读不到账号设置状态；账号信息仍可查看。'
          : '账号设置状态暂时不可用。',
    );
  }, []);

  useEffect(() => {
    if (!open) return;
    void load();
  }, [open, load]);

  const workspace = owner
    ? owner.bound
      ? owner.userId === snapshot?.account
        ? '属于当前账号'
        : `属于 ${owner.userId}`
      : '尚未绑定账号'
    : '读不到工作区归属';

  return (
    <Modal.Backdrop
      isOpen={open}
      isDismissable
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim p-4 max-sm:p-0"
    >
      <Modal.Container
        placement="center"
        scroll="inside"
        size="sm"
        className="flex w-full max-w-[420px] flex-col p-0 max-sm:max-w-none"
      >
        <Modal.Dialog
          aria-label="账号信息"
          data-testid="account-dialog"
          className="flex max-h-[88dvh] w-full flex-col overflow-hidden rounded-window bg-surface text-ink shadow-overlay outline-none max-sm:h-dvh max-sm:max-h-dvh max-sm:rounded-none"
        >
          <Modal.Header className="shrink-0 border-b border-line px-5 pb-4 pt-5 max-sm:px-4">
            <div className="flex w-full min-w-0 items-start gap-3">
              <span
                aria-hidden
                className={cn(
                  'grid size-10 shrink-0 place-items-center rounded-full text-ui font-semibold',
                  account.status === 'local'
                    ? 'bg-inset text-ink-3'
                    : 'bg-accent-tint text-accent-ink',
                )}
              >
                {account.status === 'local' ? <Book className="size-5" /> : initialOf(account)}
              </span>
              <div className="min-w-0 flex-1">
                <Modal.Heading className="truncate text-title font-semibold">
                  {account.displayName}
                </Modal.Heading>
                <p className="mt-1 flex min-w-0 items-center gap-1 text-ui text-ink-2">
                  <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', STATUS_DOT[account.status])} />
                  <span className="truncate">{STATUS_TEXT[account.status]}</span>
                </p>
              </div>
              <Button
                size="sm"
                variant="quiet"
                aria-label="关闭账号信息"
                className="size-11 shrink-0 p-0 sm:size-8"
                onClick={onClose}
              >
                <Xmark aria-hidden className="size-4" />
              </Button>
            </div>
          </Modal.Header>

          <Modal.Body className="min-h-0 flex-1 overflow-y-auto px-5 py-4 max-sm:px-4">
            <dl className="grid gap-3">
              <div className="grid gap-1">
                <dt className="text-meta text-ink-3">邮箱</dt>
                <dd className="truncate text-ui text-ink">{account.email || '未提供'}</dd>
              </div>
              <div className="grid gap-1">
                <dt className="text-meta text-ink-3">账号编号</dt>
                <dd className="truncate font-mono text-ui text-ink">{snapshot?.account || '未提供'}</dd>
              </div>
              <div className="grid gap-1">
                <dt className="text-meta text-ink-3">工作区</dt>
                <dd className="text-ui text-ink">{workspace}</dd>
              </div>
            </dl>

            <div className="mt-4 flex flex-wrap items-center gap-2 rounded-control bg-field px-3 py-2">
              <span
                aria-hidden
                className={cn(
                  'size-1.5 shrink-0 rounded-full',
                  snapshot ? STATE_DOT[snapshot.state] : 'bg-ink-3',
                )}
              />
              <span className="text-meta text-ink-3">账号设置</span>
              <span data-testid="account-settings-state" className="ml-auto text-ui text-ink-2">
                {snapshot ? STATE_TEXT[snapshot.state] : '读取中…'}
              </span>
            </div>

            {snapshot?.state === 'pending' ? (
              <div className="mt-2 flex items-center justify-end gap-2">
                <Button size="sm" variant="secondary" disabled={syncing} onClick={() => void handleSync()}>
                  {syncing ? '同步中…' : '重试同步'}
                </Button>
              </div>
            ) : null}

            {snapshot?.state === 'conflict' ? (
              <div className="mt-2 flex flex-wrap items-center justify-end gap-2">
                <Button size="sm" variant="secondary" disabled={syncing} onClick={() => void handleResolve('local')}>
                  保留本机
                </Button>
                <Button size="sm" variant="quiet" disabled={syncing} onClick={() => void handleResolve('remote')}>
                  使用云端
                </Button>
              </div>
            ) : null}

            {notice ? (
              <p role="status" className="mt-3 text-ui text-ink-2">
                {notice}
              </p>
            ) : null}

            <p className="mt-4 text-ui leading-relaxed text-ink-3">
              {snapshot && ['synced', 'pending', 'conflict'].includes(snapshot.state)
                ? '默认模型和远程服务地址可随账号同步。'
                : null}
              API 密钥和本机服务地址不会同步，换设备后请在「设置 → 模型服务」中重新填写。
            </p>
          </Modal.Body>

          <Modal.Footer className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-line px-5 py-4 max-sm:px-4">
            {onLogout ? (
              <Button size="sm" variant="quiet" className="min-h-11 sm:min-h-8" onClick={onLogout}>
                退出登录
              </Button>
            ) : (
              <span />
            )}
            <Button size="sm" variant="secondary" className="min-h-11 sm:min-h-8" onClick={onClose}>
              关闭
            </Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
