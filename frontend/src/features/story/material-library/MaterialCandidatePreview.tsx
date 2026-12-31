import { useCallback, useEffect, useMemo, useState } from 'react';
import { Checkbox } from '@heroui/react';

import { Button } from '../../../components/ui/Button';
import type { StoryEntityRow } from '../../../services/story';
import {
  applyMaterialCandidate,
  createMaterialField,
  rejectMaterialCandidate,
  fetchMaterialCandidatePreview,
  fetchMaterialCandidates,
  type MaterialCandidatePreview,
  type MaterialCandidateRow,
  type MaterialCandidateSuggestion,
  type MaterialValueType,
} from '../../../services/storyMaterials';

import '../material-management-heroui.css';

let operationCounter = 0;

/** 一次点击一个 id：重试靠重新预览 + 新 id，服务端回执仍挡得住重复应用。 */
export function newCandidateOperationId(proposalId: string): string {
  operationCounter += 1;
  return `${proposalId}:${Date.now().toString(36)}-${operationCounter.toString(36)}`;
}

function displayCandidateValue(value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => String(item)).join('、');
  if (value === null || value === undefined || value === '') return '（空）';
  return String(value);
}

/**
 * 资料候选（AM22）：Agent 只暂存候选，**采用与否是作者的选择**。
 *
 * 这里只读作者接口：预览给 before/after 与这一版选择的指纹；采用时把指纹带回服务端做
 * CAS。字段勾选变化会重新取一次预览（指纹跟着变），所以“界面显示的”和“提交的”始终是同一版。
 */
export function MaterialCandidatePreview({
  projectId,
  entity,
  onEntityReloaded,
  materialTypeKey,
  onFieldsChanged,
}: {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
  /** 条目的作者资料类型（建议建字段时落到这个类型上）；缺省按内置 kind 推。 */
  materialTypeKey?: string;
  /** 建了字段之后让扩展属性块重读目录。 */
  onFieldsChanged?: () => void | Promise<void>;
}) {
  const [rows, setRows] = useState<MaterialCandidateRow[]>([]);
  const [selected, setSelected] = useState<string[] | null>(null);
  const [resolved, setPreview] = useState<{
    projectId: string;
    selection: string[];
    value: MaterialCandidatePreview;
  } | null>(null);
  const preview = resolved?.value;
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** 拒绝之后这条块会消失，留一句话说明结果（不然作者只看到“没了”）。 */
  const [rejectedNotice, setRejectedNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    // 请求层万一抛出也不能把详情面板带下去：候选只是附加块，读不到就当没有候选。
    try {
      const result = await fetchMaterialCandidates(projectId, entity.id);
      if (result.kind !== 'ok') {
        setRows([]);
        setPreview(null);
        return;
      }
      setRows(result.value);
    } catch {
      setRows([]);
    }
    setSelected(null);
    setPreview(null);
  }, [projectId, entity.id]);

  useEffect(() => {
    void load();
  }, [load]);

  const current = rows[0] ?? null;
  const proposalId = current?.proposal_id ?? '';
  const activeSelection = useMemo(
    () => selected ?? current?.changed_fields ?? [],
    [selected, current],
  );
  // Keep the checkboxes visible during a refresh. Only the matching response can authorize its selection.
  const canApply = !busy && activeSelection.length > 0
    && resolved?.projectId === projectId && resolved.selection === activeSelection
    && preview?.applyable && preview.proposal_id === proposalId && preview.entity_id === entity.id
    && preview.selected_paths.length === activeSelection.length
    && activeSelection.every((path) => preview.selected_paths.includes(path));

  useEffect(() => {
    if (!proposalId) {
      setPreview(null);
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const result = await fetchMaterialCandidatePreview(projectId, proposalId, activeSelection);
        if (cancelled) return;
        if (result.kind === 'ok') {
          setPreview({ projectId, selection: activeSelection, value: result.value });
        } else {
          setPreview(null);
          setError('候选预览读取失败，暂时不要采用。');
        }
      } catch {
        if (!cancelled) {
          setPreview(null);
          setError('候选预览读取失败，暂时不要采用。');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, proposalId, activeSelection]);

  const toggle = (path: string) => {
    setNotice(null);
    setError(null);
    setSelected((previous) => {
      const base = previous ?? current?.changed_fields ?? [];
      return base.includes(path) ? base.filter((item) => item !== path) : [...base, path];
    });
  };

  const apply = async () => {
    if (!current || !preview || !canApply) return;
    setBusy(true);
    setError(null);
    let result: Awaited<ReturnType<typeof applyMaterialCandidate>>;
    try {
      result = await applyMaterialCandidate(projectId, current.proposal_id, {
        // 界面上的勾选就是提交边界：只发作者勾中的字段。
        selectedPaths: activeSelection,
        entityRevision: preview.entity_revision,
        previewHash: preview.preview_hash,
        operationId: newCandidateOperationId(current.proposal_id),
      });
    } catch {
      setBusy(false);
      setError('采用没有完成，资料没有改动。');
      return;
    }
    setBusy(false);
    if (result.kind === 'ok') {
      setNotice(
        result.value.replayed
          ? '这份候选之前已经采用过，已回到同一次资料改动。'
          : '已采用所选属性并保存修改记录。',
      );
      onEntityReloaded(result.value.entity);
      if (result.value.applied_paths.some((path) => path.startsWith('new_attribute:'))) {
        await onFieldsChanged?.();
      }
      await load();
      return;
    }
    if (result.kind === 'unknown-outcome') {
      setError('这次采用的结果未知；先刷新核对，不要盲目重发。');
      return;
    }
    if (result.kind === 'refused') {
      await load();
      setError('这条候选的预览已过期，已重新读取；确认后再采用。');
      return;
    }
    setError('采用没有完成，资料没有改动。');
  };

  /** 拒绝这条候选：只改状态，资料不动。 */
  const reject = async () => {
    if (!current) return;
    setBusy(true);
    setError(null);
    try {
      const result = await rejectMaterialCandidate(projectId, current.proposal_id);
      setBusy(false);
      if (result.kind === 'ok') {
        setRejectedNotice('已拒绝这条候选；资料一个字都没动。');
        await load();
        return;
      }
      setError('拒绝没有生效。');
    } catch {
      setBusy(false);
      setError('拒绝没有生效。');
    }
  };

  /** 把一条建议建成**这个类型的字段**（定义而已，不含任何值）。 */
  const adoptSuggestion = async (suggestion: MaterialCandidateSuggestion) => {
    const allowed: readonly MaterialValueType[] = ['text', 'long_text', 'number', 'choice', 'reference'];
    const candidate = suggestion.kind as MaterialValueType;
    const valueType: MaterialValueType = allowed.includes(candidate) ? candidate : 'text';
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await createMaterialField(projectId, {
        typeKey: materialTypeKey ?? `builtin:${entity.kind}`,
        label: suggestion.name,
        valueType,
      });
      setBusy(false);
      if (result.kind === 'ok') {
        setNotice(`已按建议建了字段「${result.value.label}」；它是这个类型的字段，不含任何值。`);
        await onFieldsChanged?.();
        return;
      }
      setError(result.kind === 'refused' ? result.message : '建字段没有成功。');
    } catch {
      setBusy(false);
      setError('建字段没有成功。');
    }
  };

  if (!current) {
    return rejectedNotice ? (
      <section
        aria-label="资料候选"
        data-testid="material-candidates"
        className="border-t border-line pt-3"
      >
        <p role="status" className="text-meta text-ink-2">
          {rejectedNotice}
        </p>
      </section>
    ) : null;
  }

  if (!preview) {
    // 有候选但预览读不到：明确说出来（不许静默成“没有候选”），并留一条“拒绝”的出路。
    return (
      <section
        aria-label="资料候选"
        data-testid="material-candidates"
        className="border-t border-line pt-3"
      >
        <p role="alert" className="text-meta text-red">
          {error ?? '候选预览读不到，暂时不要采用。'}
        </p>
        <div className="mt-1 flex items-center gap-1">
          <Button size="xs" variant="quiet" disabled={busy} onClick={() => void reject()}>
            拒绝这条候选
          </Button>
          <Button size="xs" variant="quiet" onClick={() => void load()}>
            重新读取
          </Button>
        </div>
      </section>
    );
  }

  return (
    <section aria-label="资料候选" data-testid="material-candidates" className="border-t border-line pt-3">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="text-ui font-medium text-ink-2">助手建议的资料修改（尚未采用）</h3>
        {rows.length > 1 ? (
          <span className="text-meta text-ink-2">另有 {rows.length - 1} 条待处理</span>
        ) : null}
      </div>
      <ul className="mt-2 space-y-1">
        {preview.fields.map((field) => (
          <li key={field.path} className="text-ui text-ink">
            <Checkbox
              aria-label={`采用${field.label}`}
              isSelected={activeSelection.includes(field.path)}
              onChange={() => toggle(field.path)}
              className="w-full"
            >
              <Checkbox.Content className="items-start gap-2">
                <Checkbox.Control className="mt-1 size-4 rounded-chip">
                  <Checkbox.Indicator />
                </Checkbox.Control>
                <span>
                  <span className="text-ink-2">{field.label}</span>
                  <span className="ml-2 text-ink-2 line-through">{displayCandidateValue(field.before)}</span>
                  <span className="ml-2">{displayCandidateValue(field.after)}</span>
                </span>
              </Checkbox.Content>
            </Checkbox>
          </li>
        ))}
      </ul>
      {preview.new_attribute_suggestions.length ? (
        <div className="mt-2 space-y-1" data-testid="material-candidate-suggestions">
          <p className="text-meta text-ink-2">
            新属性不会被自动采用；勾选并采用后会一并创建字段：
          </p>
          <ul className="space-y-1">
            {preview.new_attribute_suggestions.map((item) => (
              <li key={item.name} className="flex items-center gap-1 text-meta text-ink-2">
                <span>
                  {item.name}
                  {item.note ? `：${item.note}` : ''}
                </span>
                {item.value === undefined ? (
                  <Button
                    size="xs"
                    variant="quiet"
                    aria-label={`把建议${item.name}建成字段`}
                    disabled={busy}
                    onClick={() => void adoptSuggestion(item)}
                  >
                    仅建字段
                  </Button>
                ) : (
                  <span>字段和值已在上方列出</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="mt-2 flex items-center gap-2">
        <Button
          size="xs"
          variant="quiet"
          disabled={!canApply}
          onClick={() => void apply()}
        >
          采用所选
        </Button>
        <Button size="xs" variant="quiet" disabled={busy} onClick={() => void reject()}>
          拒绝这条候选
        </Button>
        {notice ? <span role="status" className="text-meta text-ink-2">{notice}</span> : null}
        {error ? <span role="alert" className="text-meta text-red">{error}</span> : null}
      </div>
      {!preview.applyable ? (
        <p className="mt-1 text-meta text-ink-2">
          这条候选当前不可采用（{preview.blocked_reason ?? '已处理'}）。
        </p>
      ) : null}
    </section>
  );
}
