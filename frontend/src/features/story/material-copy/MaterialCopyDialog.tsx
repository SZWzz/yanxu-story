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

import '../material-management-heroui.css';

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
  const [operationId, setOperationId] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unknown, setUnknown] = useState(false);

  /** 参数一变，旧预览就作废：指纹绑的是那一版名字与勾选，不能拿来提交。 */
  const invalidate = () => {
    setPreview(null);
    setOperationId('');
    setNotice(null);
    setUnknown(false);
  };

  const toggle = (path: string) => {
    setError(null);
    invalidate();
    setPaths((previous) =>
      previous.includes(path) ? previous.filter((item) => item !== path) : [...previous, path],
    );
  };

  const openPreview = async () => {
    setError(null);
    setNotice(null);
    setUnknown(false);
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
        newName: cleanName,
        selectedPaths: paths,
        sourceRevision: source.revision_id,
      });
      setBusy(false);
      if (result.kind === 'ok') {
        setPreview(result.value);
        setOperationId(`${source.id}:${source.revision_id}:${Date.now().toString(36)}`);
        return;
      }
      setPreview(null);
      setError(result.kind === 'refused' ? result.message : '预览没有拿到，先不要复制。');
    } catch {
      setBusy(false);
      setPreview(null);
      setError('预览没有拿到，先不要复制。');
    }
  };

  const execute = async () => {
    if (!preview || !operationId) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await executeMaterialCopy(projectId, source.id, {
        newName: preview.copy_payload.new_name,
        selectedPaths: preview.selected_paths,
        sourceRevision: preview.source_revision,
        previewHash: preview.preview_hash,
        operationId,
      });
      setBusy(false);
      if (result.kind === 'ok') {
        const status = String(result.value.status ?? '');
        if (status === 'running' || status === 'outcome_unknown') {
          setUnknown(true);
          setError('还不能确定是否复制成功。请先核对复制结果，不要重复复制。');
          return;
        }
        setNotice(
          result.value.replayed
            ? `这份副本之前已经建好了${result.value.entity_id ? `（${result.value.entity_id}）` : ''}。`
            : `已复制成新资料${result.value.entity_id ? `：${result.value.entity_id}` : ''}。`,
        );
        setPreview(null);
        if (result.value.entity_id) onCopied?.(result.value.entity_id);
        return;
      }
      if (result.kind === 'unknown-outcome') {
        setUnknown(true);
        setError('结果未知：请先核对复制结果，不要重复复制。');
        return;
      }
      if (result.kind === 'refused') {
        setPreview(null);
        setError('这次复制被拒（参数可能变了），请重新预览。');
        return;
      }
      setError('复制没有完成。');
    } catch {
      setBusy(false);
      setError('复制没有完成。');
    }
  };

  const reconcile = async () => {
    if (!operationId) return;
    setError(null);
    setNotice(null);
    try {
      const result = await reconcileMaterialOperation(projectId, operationId);
      if (result.kind === 'not-found') {
        setUnknown(false);
        setError('没有查到这次复制，未新增资料。');
        return;
      }
      if (result.kind !== 'ok') {
        setError('暂时无法确认结果，请先不要重复复制。');
        return;
      }
      const { verdict, entity_id: entityId } = result.value;
      if (verdict === 'consistent') {
        setUnknown(false);
        setNotice(entityId ? `核对结果：已完成，新资料是 ${entityId}。` : '核对结果：已完成。');
        return;
      }
      if (verdict === 'pending') {
        setError('复制仍在进行，请稍后再核对，不要重复复制。');
        return;
      }
      if (verdict === 'inconsistent') {
        setError(`记录显示已复制，但目标资料${entityId ? `（${entityId}）` : ''}不在了。`);
        return;
      }
      setError('没有查到这次复制，未新增资料。');
    } catch {
      setError('暂时无法确认结果，请先不要重复复制。');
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
              onChange={(value) => {
                setError(null);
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
            <Button size="xs" variant="quiet" disabled={busy} onClick={() => void openPreview()}>
              预览复制
            </Button>
            <Button
              size="xs"
              disabled={busy || !preview}
              onClick={() => void execute()}
            >
              确认复制
            </Button>
            {unknown ? (
              <Button size="xs" variant="quiet" onClick={() => void reconcile()}>
                核对复制结果
              </Button>
            ) : null}
            <Button size="xs" variant="quiet" onClick={onClose}>
              关闭复制
            </Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
