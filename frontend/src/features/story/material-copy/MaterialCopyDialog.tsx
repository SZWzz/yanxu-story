import { useMemo, useState } from 'react';
import { Checkbox, Modal } from '@heroui/react';

import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { Button } from '../../../components/ui/Button';
import type { StoryEntityRow } from '../../../services/story';
import {
  executeMaterialCopy,
  previewMaterialCopy,
  reconcileMaterialOperation,
  type MaterialCopyPreview,
} from '../../../services/storyMaterials';

import { sameMaterialSelection } from '../materialSelection';

import '../material-management-heroui.css';

const CHECK_COPY = '复制结果未知，请先核对复制结果。';
const CHECK_FAILED = '暂时无法确认结果，请稍后再核对。';
const fallback = new Map<string, string>();
function readCopyOperation(key: string): string {
  try { return sessionStorage.getItem('storyide.material-copy.v1:' + key) ?? fallback.get(key) ?? ''; }
  catch { return fallback.get(key) ?? ''; }
}
function rememberCopyOperation(key: string, operation: string) {
  fallback.delete(key);
  const storageKey = 'storyide.material-copy.v1:' + key;
  try {
    if (operation) sessionStorage.setItem(storageKey, operation);
    else sessionStorage.removeItem(storageKey);
  } catch {
    if (operation) fallback.set(key, operation);
  }
}

/** 可复制的四类内容；引用属性默认**不**勾（它把副本指向别的资料，要先问过作者）。 */
export const COPY_PATH_LABELS: ReadonlyArray<{ path: string; label: string; defaultOn?: boolean }> = [
  { path: 'summary', label: '简介' },
  { path: 'profile', label: '专属档案' },
  { path: 'fields', label: '扩展属性值' },
  { path: 'reference_fields', label: '引用属性（指向别的资料）', defaultOn: false },
];

/**
 * 资料复制（AM20）：只复制作者**明确勾选**的内容，新名字由作者确认。
 *
 * 预览与执行用同一个 `preview_hash` + `operation_id` 配对；结果未知时只提示“先读回执核对”，
 * 不重发、不谎报成功。关系/认知/披露/来源/历史/重点/标签/附件一律不带。
 */
export function MaterialCopyDialog({
  projectId,
  source,
  onClose,
  onCopied,
}: {
  projectId: string;
  source: StoryEntityRow;
  onClose: () => void;
  onCopied?: (entityId: string) => void;
}) {
  const defaultPaths = useMemo(
    () => COPY_PATH_LABELS.filter((row) => row.defaultOn !== false).map((row) => row.path),
    [],
  );
  const [newName, setNewName] = useState(`${source.name}副本`);
  const [paths, setPaths] = useState<string[]>(defaultPaths);
  const [preview, setPreview] = useState<MaterialCopyPreview | null>(null);
  const key = JSON.stringify([projectId, source.id]);
  const [operationId, setOperationId] = useState(() => readCopyOperation(key));
  const [unknown, setUnknown] = useState(Boolean(operationId));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(unknown ? CHECK_COPY : null);
  const locked = busy || unknown;

  const invalidate = () => {
    setPreview(null);
    setOperationId('');
    setNotice(null);
    setError(null);
  };

  const toggle = (path: string) => {
    if (locked) return;
    invalidate();
    setPaths((previous) =>
      previous.includes(path) ? previous.filter((item) => item !== path) : [...previous, path],
    );
  };

  const openPreview = async () => {
    if (locked) return;
    invalidate();
    const cleanName = newName.trim();
    if (!cleanName) {
      setError('新资料要有名字。');
      return;
    }
    if (!paths.length) {
      setError('至少要勾一项要复制的内容。');
      return;
    }
    setBusy(true);
    try {
      const result = await previewMaterialCopy(projectId, source.id, {
        newName: cleanName, selectedPaths: paths, sourceRevision: source.revision_id,
      });
      if (result.kind === 'ok') {
        const value = result.value;
        const copy = value.copy_payload;
        if (source.project_id !== projectId || value.source_revision !== source.revision_id
          || copy.source_id !== source.id || copy.new_name !== cleanName || !value.preview_hash
          || !sameMaterialSelection(value.selected_paths, paths)
          || (copy.summary && !paths.includes('summary')) || (copy.profile && !paths.includes('profile'))
          || (copy.fields.length && !paths.includes('fields'))
          || (copy.reference_fields.length && !paths.includes('reference_fields'))) {
          setError('预览和当前选择不一致，请重新预览。');
          return;
        }
        setPreview(value);
        setOperationId(`${source.id}:${source.revision_id}:${Date.now().toString(36)}`);
        return;
      }
      setError(result.kind === 'refused' ? result.message : '暂时无法加载复制预览。');
    } catch {
      setError('暂时无法加载复制预览。');
    } finally {
      setBusy(false);
    }
  };

  function requireCheck() {
    setUnknown(true);
    setError(CHECK_COPY);
  }

  function clearOperation() {
    rememberCopyOperation(key, '');
    setUnknown(false);
    invalidate();
  }

  const execute = async () => {
    if (locked || !preview || !operationId || preview.source_revision !== source.revision_id) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    rememberCopyOperation(key, operationId);
    const args = {
      newName: preview.copy_payload.new_name, selectedPaths: preview.selected_paths,
      sourceRevision: preview.source_revision, previewHash: preview.preview_hash, operationId,
    };
    let result: Awaited<ReturnType<typeof executeMaterialCopy>>;
    try {
      result = await executeMaterialCopy(projectId, source.id, args);
    } catch {
      requireCheck();
      return;
    } finally {
      setBusy(false);
    }
    if (result.kind === 'ok') {
      const copy = result.value;
      if (copy.status !== 'completed' || !copy.entity_id || copy.entity_id === source.id
        || copy.source_id !== source.id || copy.new_name !== args.newName
        || !sameMaterialSelection(copy.selected_paths, args.selectedPaths)) {
        requireCheck();
        return;
      }
      clearOperation();
      setNotice(copy.replayed ? '已找到之前创建的副本。' : '已复制成新资料。');
      onCopied?.(copy.entity_id);
      return;
    }
    if (result.kind === 'unknown-outcome' || (result.kind === 'failed' && result.detail === 'invalid-response')) {
      requireCheck();
      return;
    }
    clearOperation();
    setError(result.kind === 'refused' ? '这次复制被拒，请重新预览。' : '复制请求未通过。');
  };

  const reconcile = async () => {
    if (busy || !unknown || !operationId) return;
    setBusy(true);
    setError(null);
    let result: Awaited<ReturnType<typeof reconcileMaterialOperation>>;
    try {
      result = await reconcileMaterialOperation(projectId, operationId, source.id);
    } catch {
      setError(CHECK_FAILED);
      return;
    } finally {
      setBusy(false);
    }
    if (result.kind === 'not-found') {
      clearOperation();
      setError('还没有查到这次复制的记录，请先查看资料库。');
      return;
    }
    if (result.kind !== 'ok' || result.value.operation_id !== operationId) {
      setError(CHECK_FAILED);
      return;
    }
    const { verdict, status, entity_id: entityId } = result.value;
    if (verdict === 'consistent' && status === 'completed' && entityId && entityId !== source.id) {
      clearOperation();
      setNotice(`已核对，副本编号为 ${entityId}。`);
      onCopied?.(entityId);
    } else if (verdict === 'pending') {
      setError('复制仍在进行，请稍后再核对。');
    } else if (verdict === 'inconsistent') {
      clearOperation();
      setError('记录显示已复制，目标资料已不存在。');
    } else if (verdict === 'unknown' && status === null) {
      clearOperation();
      setError('还没有查到这次复制的记录，请先查看资料库。');
    } else {
      setError(CHECK_FAILED);
    }
  };

  const payload = preview?.copy_payload;

  return (
    <Modal.Backdrop
      isOpen
      isDismissable={!busy}
      isKeyboardDismissDisabled={busy}
      onOpenChange={(next) => { if (!next) onClose(); }}
      className="fixed inset-0 z-50 bg-scrim p-4"
    >
      <Modal.Container size="sm" scroll="inside" className="w-full max-w-md">
        <Modal.Dialog aria-label="复制资料" className="flex max-h-[min(88vh,680px)] w-full flex-col rounded-window bg-surface shadow-card">
          <Modal.Header className="px-3 pt-3">
            <h3 className="text-ui font-semibold text-ink">复制「{source.name}」</h3>
          </Modal.Header>
          <Modal.Body className="min-h-0 space-y-2 overflow-y-auto px-3 py-2">
            <ProjectTextField
              label="新名字"
              ariaLabel="新资料名称"
              className="w-full"
              inputClassName="h-7 rounded-chip border border-line bg-inset px-1.5 text-ui"
              value={newName}
              disabled={locked}
              onChange={(value) => {
                if (locked) return;
                invalidate();
                setNewName(value);
              }}
            />
            <ul className="space-y-1">
              {COPY_PATH_LABELS.map((row) => (
                <li key={row.path}>
                  <Checkbox
                    aria-label={`复制${row.label}`}
                    isSelected={paths.includes(row.path)}
                    isDisabled={locked}
                    onChange={() => toggle(row.path)}
                    className="text-ui text-ink-2"
                  >
                    <Checkbox.Content className="items-center gap-1">
                      <Checkbox.Control className="size-4 rounded-chip">
                        <Checkbox.Indicator />
                      </Checkbox.Control>
                      {row.label}
                    </Checkbox.Content>
                  </Checkbox>
                </li>
              ))}
            </ul>
            <p className="text-meta text-ink-3">
              关系、认知、披露、来源、历史、重点与附件都不会复制。
            </p>

            {payload ? (
              <div className="space-y-1 rounded-chip border border-line bg-inset p-2" data-testid="material-copy-preview">
                <p className="text-meta text-ink-2">
                  会复制成「{payload.new_name}」：
                  {[
                    payload.summary ? '简介' : null,
                    payload.profile ? '专属档案' : null,
                    payload.fields.length ? `扩展属性 ${payload.fields.length} 项` : null,
                    payload.reference_fields.length
                      ? `引用属性 ${payload.reference_fields.length} 项`
                      : null,
                  ]
                    .filter(Boolean)
                    .join('、') || '（没有勾选任何内容）'}
                </p>
              </div>
            ) : null}
            {notice ? (
              <p role="status" className="text-meta text-ink-2" data-testid="material-copy-notice">
                {notice}
              </p>
            ) : null}
            {error ? (
              <p role="alert" className="text-meta text-red">
                {error}
              </p>
            ) : null}
          </Modal.Body>

          <Modal.Footer className="flex flex-wrap items-center gap-1 px-3 pb-3 pt-1">
            <Button size="xs" variant="quiet" disabled={locked} onClick={() => void openPreview()}>
              预览复制
            </Button>
            <Button
              size="xs"
              disabled={locked || !preview || preview.source_revision !== source.revision_id}
              onClick={() => void execute()}
            >
              确认复制
            </Button>
            {unknown ? (
              <Button size="xs" variant="quiet" disabled={busy} onClick={() => void reconcile()}>
                核对复制结果
              </Button>
            ) : null}
            <Button size="xs" variant="quiet" disabled={busy} onClick={onClose}>
              关闭复制
            </Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
