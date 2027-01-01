import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Checkbox } from '@heroui/react';

import { Button } from '../../../components/ui/Button';
import { useChapterWorkflowChanges } from '../../../state/chapterWorkflowChanges';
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
  type MaterialWriteResult,
} from '../../../services/storyMaterials';

import {
  checkDecision, decisionKey, readDecision, sendDecision, sharedFieldNames, storeDecision,
  type CandidateDecision,
} from './candidateRecovery';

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
  const key = decisionKey(projectId, entity.id);
  const [pending, setPending] = useState(() => readDecision(key));
  const [rows, setRows] = useState<MaterialCandidateRow[]>([]);
  const [selected, setSelected] = useState<{ proposalId: string; selectedPaths: string[] } | null>(pending);
  const [resolved, setPreview] = useState<{
    projectId: string;
    selection: string[];
    value: MaterialCandidatePreview;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [listFailed, setListFailed] = useState(false);
  const [previewFailed, setPreviewFailed] = useState(false);
  const [receipt, setReceipt] = useState<string | null>(null);
  const [knownFields, setKnownFields] = useState<{ typeKey: string; names: string[] } | null>(null);
  const typeKey = materialTypeKey ?? `builtin:${entity.kind}`;

  const [proposalVersion] = useChapterWorkflowChanges(projectId, 'proposal');
  const loading = useRef<symbol | null>(null);
  const load = useCallback(async () => {
    const request = Symbol();
    loading.current = request;
    setError(null);
    setListFailed(false);
    setPreviewFailed(false);
    try {
      const result = await fetchMaterialCandidates(projectId, entity.id);
      if (request !== loading.current) return false;
      setPreview(null);
      setRows(result.kind === 'ok' ? result.value : []);
      setListFailed(result.kind !== 'ok');
      return result.kind === 'ok';
    } catch {
      if (request !== loading.current) return false;
      setPreview(null);
      setRows([]);
      setListFailed(true);
      return false;
    }
  }, [projectId, entity.id]);

  useEffect(() => {
    void load();
    return () => { loading.current = null; };
  }, [load]);

  // 新候选不能打断作者正在核对的勾选。
  const seenVersion = useRef(proposalVersion);
  useEffect(() => {
    if (seenVersion.current === proposalVersion || busy || pending) return;
    seenVersion.current = proposalVersion;
    if (!rows.length) void load();
  }, [proposalVersion, rows.length, busy, pending, load]);

  const current = rows[0] ?? null;
  const proposalId = current?.proposal_id ?? '';
  const activeSelection = useMemo(() => {
    if (!current) return [];
    if (current.proposal_id !== selected?.proposalId) return current.changed_fields;
    return selected.selectedPaths.filter((path) => current.changed_fields.includes(path));
  }, [selected, current]);
  const preview = resolved?.projectId === projectId && resolved.value.entity_id === entity.id
    && resolved.value.proposal_id === proposalId ? resolved.value : null;
  const canApply = !busy && !pending && activeSelection.length > 0 && resolved?.selection === activeSelection
    && preview?.applyable && preview.selected_paths.length === activeSelection.length
    && activeSelection.every((path) => preview.selected_paths.includes(path));

  useEffect(() => {
    if (!proposalId || pending) return;
    let cancelled = false;
    setPreviewFailed(false);
    void (async () => {
      try {
        const result = await fetchMaterialCandidatePreview(projectId, proposalId, activeSelection);
        if (cancelled) return;
        if (result.kind === 'ok' && result.value.entity_id === entity.id) {
          setPreview({ projectId, selection: activeSelection, value: result.value });
          return;
        }
      } catch { /* 读取失败时撤下旧预览。 */ }
      if (!cancelled) {
        setPreview(null);
        setPreviewFailed(true);
      }
    })();
    return () => { cancelled = true; };
  }, [projectId, entity.id, proposalId, activeSelection, pending]);

  const toggle = (path: string) => {
    if (busy || pending) return;
    setNotice(null);
    setError(null);
    setSelected({
      proposalId,
      selectedPaths: activeSelection.includes(path)
        ? activeSelection.filter((item) => item !== path) : [...activeSelection, path],
    });
  };

  const verify = async () => {
    if (busy || !pending) return;
    setBusy(true);
    setError(null);
    const result = await checkDecision(projectId, entity.id, pending);
    if (!loading.current) return;
    setBusy(false);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    storeDecision(key, null);
    setRows(result.rows);
    setPreview(null);
    setListFailed(false);
    setPending(null);
    setNotice(result.message);
    setReceipt(result.message);
    if (pending.action === '建字段' && result.names) {
      setKnownFields({ typeKey: pending.typeKey, names: result.names });
    }
    onEntityReloaded(result.entity);
    if (pending.action === '建字段' || pending.selectedPaths.some((path) => path.startsWith('new_attribute:'))) {
      void onFieldsChanged?.();
    }
  };

  const decide = async <T,>(decision: CandidateDecision, send: () => Promise<MaterialWriteResult<T>>) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    setReceipt(null);
    const result = await sendDecision(key, decision, send);
    if (!loading.current) return;
    if (result.kind === 'unknown-outcome') {
      setBusy(false);
      setPending(decision);
      return;
    }
    return result;
  };

  const apply = async () => {
    if (!current || !preview || !canApply) return;
    const decision = {
      action: '采用', proposalId, selectedPaths: activeSelection, previewHash: preview.preview_hash,
      operationId: newCandidateOperationId(proposalId),
    } as const;
    const result = await decide(decision, () => applyMaterialCandidate(projectId, proposalId, {
      ...decision, entityId: entity.id, entityRevision: preview.entity_revision,
    }));
    if (!result) return;
    if (result.kind === 'ok') {
      setNotice(result.value.replayed ? '这份候选之前已经采用过，已回到同一次资料改动。' : '已采用所选属性并保存修改记录。');
      onEntityReloaded(result.value.entity);
      if (result.value.applied_paths.some((path) => path.startsWith('new_attribute:'))) void onFieldsChanged?.();
      await load();
    } else if (result.kind === 'refused') {
      if (await load()) setError('这条候选的预览已过期，已重新读取。请确认后再采用。');
    } else {
      setError('采用请求未通过，请检查候选和当前权限。');
    }
    setBusy(false);
  };

  const reject = async () => {
    if (!current || busy || pending) return;
    const result = await decide({ action: '拒绝', proposalId, selectedPaths: activeSelection },
      () => rejectMaterialCandidate(projectId, proposalId));
    if (!result) return;
    if (result.kind === 'ok') {
      setReceipt('已拒绝这条候选；资料一个字都没动。');
      await load();
    } else {
      setError('拒绝请求未通过，请重新读取候选。');
    }
    setBusy(false);
  };

  const adoptSuggestion = async (suggestion: MaterialCandidateSuggestion) => {
    if (!preview || busy || pending) return;
    const allowed: readonly MaterialValueType[] = ['text', 'long_text', 'number', 'choice', 'reference'];
    const candidate = suggestion.kind as MaterialValueType;
    const valueType = allowed.includes(candidate) ? candidate : 'text';
    setBusy(true);
    setError(null);
    setNotice(null);
    const names = await sharedFieldNames(projectId, typeKey);
    if (!loading.current) return;
    if (names === null || names.includes(suggestion.name.trim())) {
      setBusy(false);
      if (names === null) setError('暂时读不到字段列表。请稍后核对再创建。');
      else setKnownFields({ typeKey, names });
      return;
    }
    const result = await decide({
      action: '建字段', proposalId, selectedPaths: activeSelection, typeKey,
    }, () => createMaterialField(projectId, { typeKey, label: suggestion.name, valueType }));
    if (!result) return;
    setBusy(false);
    if (result.kind === 'ok') {
      setKnownFields({ typeKey, names: [...names, result.value.label] });
      setNotice(`已按建议建了字段「${result.value.label}」，它是这个类型的字段，不含任何值。`);
      void onFieldsChanged?.();
    } else {
      setError(result.kind === 'refused' ? result.message : '建字段请求未通过。');
    }
  };

  if (pending || listFailed || !current) {
    if (!pending && !listFailed && !receipt) return null;
    return (
      <section aria-label="资料候选" data-testid="material-candidates" className="space-y-1 border-t border-line pt-3">
        {pending ? (
          <>
            <p role="alert" className="text-meta text-red">
              {error ?? `这次${pending.action}的结果未知，请先核对最新资料。`}
            </p>
            <Button size="xs" variant="quiet" disabled={busy} onClick={() => void verify()}>
              核对最新资料
            </Button>
          </>
        ) : listFailed ? (
          <>
            <p role="alert" className="text-meta text-red">候选列表暂时读不到。</p>
            <Button size="xs" variant="quiet" disabled={busy} onClick={() => void load()}>重新读取候选</Button>
          </>
        ) : <p role="status" className="text-meta text-ink-2">{receipt}</p>}
      </section>
    );
  }

  if (!preview && !previewFailed) return <p role="status" className="text-meta text-ink-2">正在读取候选预览…</p>;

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
          <Button size="xs" variant="quiet" disabled={busy} onClick={() => void load()}>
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
              isDisabled={busy}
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
            新属性不会被自动采用。勾选并采用后会一并创建字段。
          </p>
          <ul className="space-y-1">
            {preview.new_attribute_suggestions.map((item) => (
              <li key={item.name} className="flex items-center gap-1 text-meta text-ink-2">
                <span>
                  {item.name}
                  {item.note ? `：${item.note}` : ''}
                </span>
                {item.value !== undefined ? (
                  <span>字段和值已在上方列出</span>
                ) : knownFields?.typeKey === typeKey && knownFields.names.includes(item.name.trim()) ? (
                  <span>已有同名字段</span>
                ) : (
                  <Button
                    size="xs"
                    variant="quiet"
                    aria-label={`把建议${item.name}建成字段`}
                    disabled={busy}
                    onClick={() => void adoptSuggestion(item)}
                  >
                    仅建字段
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="mt-2 flex flex-wrap items-center gap-2">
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
