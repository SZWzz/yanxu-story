import { useMemo, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import type { StoryEntityRow } from '../../../services/story';
import {
  executeMaterialCopy,
  previewMaterialCopy,
  reconcileMaterialOperation,
  type MaterialCopyPreview,
} from '../../../services/storyMaterials';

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
          setError('这次复制的结果还没确定：先读回执核对，不要重发。');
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
        setError('结果未知：先读回执核对，不要重发。');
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
        setError('回执里没有这次操作：它没有写入任何新资料。');
        return;
      }
      if (result.kind !== 'ok') {
        setError('回执读不到，先别重发。');
        return;
      }
      const { verdict, entity_id: entityId } = result.value;
      if (verdict === 'consistent') {
        setUnknown(false);
        setNotice(entityId ? `核对结果：已完成，新资料是 ${entityId}。` : '核对结果：已完成。');
        return;
      }
      if (verdict === 'pending') {
        setError('回执还没终态：稍后再核对，先不要重发。');
        return;
      }
      if (verdict === 'inconsistent') {
        setError(`核对结果不一致：回执说已完成，但目标${entityId ? `（${entityId}）` : ''}不在了。`);
        return;
      }
      setError('回执里没有这次操作：它没有写入任何新资料。');
    } catch {
      setError('回执读不到，先别重发。');
    }
  };

  const payload = preview?.copy_payload;

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-ink/30 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="复制资料"
        className="w-full max-w-md space-y-2 rounded-window bg-surface p-3 shadow-card"
      >
        <h3 className="text-ui font-semibold text-ink">复制「{source.name}」</h3>
        <div className="flex items-center gap-1">
          <label className="text-meta text-ink-3" htmlFor="material-copy-name">
            新名字
          </label>
          <input
            id="material-copy-name"
            aria-label="新资料名称"
            className="h-7 min-w-0 flex-1 rounded-chip border border-line bg-inset px-1.5 text-ui text-ink"
            value={newName}
            onChange={(event) => {
              setError(null);
              invalidate();
              setNewName(event.target.value);
            }}
          />
        </div>
        <ul className="space-y-1">
          {COPY_PATH_LABELS.map((row) => (
            <li key={row.path} className="flex items-center gap-1 text-ui text-ink-2">
              <input
                type="checkbox"
                id={`copy-path-${row.path}`}
                aria-label={`复制${row.label}`}
                checked={paths.includes(row.path)}
                onChange={() => toggle(row.path)}
              />
              <label htmlFor={`copy-path-${row.path}`}>{row.label}</label>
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

        <div className="flex flex-wrap items-center gap-1">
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
              核对回执
            </Button>
          ) : null}
          <Button size="xs" variant="quiet" onClick={onClose}>
            关闭复制
          </Button>
        </div>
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
      </div>
    </div>
  );
}
