import { authorErrorDetail } from '../../../lib/authorLabels';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { ProjectTextAreaField } from '../../../components/forms/ProjectTextAreaField';
import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { Button } from '../../../components/ui/Button';
import { MaterialReferenceValue } from './MaterialReferenceValue';
import { focusMaterialEditor, useMaterialEditAction } from '../material-editing/materialEditActions';
import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import {
  createMaterialField,
  fetchMaterialFields,
  fetchMaterialValues,
  writeMaterialValues,
  type MaterialFieldDefinition,
  type MaterialValueType,
  fetchMaterialFieldPromotionPreview,
  promoteMaterialField,
  type MaterialFieldPromotionPreview,
} from '../../../services/storyMaterials';
import { getEntityPresentationPolicy } from '../entity-presentation-policy';
import { MaterialTemplatePreview } from '../material-templates/MaterialTemplatePreview';
import {
  useMaterialEditSection,
  type MaterialKeepOutcome,
  type MaterialSaveOutcome,
} from '../material-editing/materialEditCoordinator';
import {
  discardDraft as discardStoredDraft,
  loadDraft,
  saveDraft,
} from '../material-editing/materialDrafts';
import { changedFieldValues, draftFromValues, invalidFieldDrafts, numberDraftToValue } from './materialFieldDraft';
import {
  materialDefinitionDiff,
  materialValueDiff,
  type MaterialDefinitionChange,
  type MaterialValueChange,
} from './materialFieldDiff';
import { fieldTextPreview } from './materialFieldText';

/** 这一块在编辑区协调器里的区名（AM16 预留、本轮接上）。 */
export const MATERIAL_VALUES_SECTION_ID = 'material-values';

const VALUE_TYPE_LABELS: ReadonlyArray<{ value: MaterialValueType; label: string }> = [
  { value: 'text', label: '短文本' },
  { value: 'long_text', label: '长文本' },
  { value: 'number', label: '数字' },
];

/**
 * 扩展属性（AM16）。
 *
 * **默认收起**：作者点开才读一次值 —— 详情面本来就贵，不能为一块很少用的东西每条资料都发请求。
 * 添加属性走“作者类型目录里已有的定义”，或就地新建一个（默认短文本，填名字即可）；
 * 值仍然按实体 revision 保存（独立 CAS），字段定义的改动不在这里做。
 */
type MaterialFieldsProps = {
  projectId: string;
  entity: StoryEntityRow;
  onEntityReloaded: (entity: StoryEntityRow) => void;
  /** 条目的**作者资料类型**（来自列表投影）；缺省时按内置 kind 推。 */
  materialTypeKey?: string;
  /** 外部（比如把候选建议建成字段）改了字段目录时 +1，让这一块重读。 */
  refreshToken?: number;
  /** 资料阅读页直接展示扩展设定；独立用法可保留按需加载。 */
  defaultExpanded?: boolean;
  /** Writing view: short filled values first; detailed and empty fields stay available on demand. */
  compactRead?: boolean;
};

export function MaterialFieldsSection(props: MaterialFieldsProps) {
  return <EntityFields key={JSON.stringify([props.projectId, props.entity.id])} {...props} />;
}

function EntityFields({
  projectId,
  entity,
  onEntityReloaded,
  materialTypeKey,
  refreshToken = 0,
  defaultExpanded = false,
  compactRead = false,
}: MaterialFieldsProps) {
  const policy = getEntityPresentationPolicy(entity.kind);
  const canEdit = !policy.readOnlyCompatibility;
  const [open, setOpen] = useState(defaultExpanded);
  const [showAll, setShowAll] = useState(false);
  const editorRef = useRef<HTMLElement>(null);
  const [loading, setLoading] = useState(defaultExpanded);
  const [loaded, setLoaded] = useState(false);
  const [definitions, setDefinitions] = useState<MaterialFieldDefinition[]>([]);
  const [catalog, setCatalog] = useState<MaterialFieldDefinition[]>([]);
  /** 提升为共享的影响预览：先给作者看影响面，再决定要不要提升。 */
  const [promotion, setPromotion] = useState<
    { fieldId: string; preview: MaterialFieldPromotionPreview } | null
  >(null);
  const [promoting, setPromoting] = useState(false);
  /** 展开显示的长文本字段（只影响显示，不改值）。 */
  const [expandedText, setExpandedText] = useState<string[]>([]);
  /** 编辑期间服务端变了的清单（值 + 定义）；作者核对完点掉它。 */
  /** 服务端在价值观照里带回的**作者类型**：投影那一页没有这一条时，靠它取对字段目录。 */
  const [snapshotTypeKey, setSnapshotTypeKey] = useState<string | null>(null);
  const [conflict, setConflict] = useState<
    { definitions: MaterialDefinitionChange[]; values: MaterialValueChange[] } | null
  >(null);
  /** 进编辑态时作者看到的基线：用来算出“哪里变了”，也用来判断哪些字段被作者改过。 */
  const baseline = useRef<{
    definitions: MaterialFieldDefinition[];
    values: Record<string, unknown>;
  } | null>(null);
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [revisionId, setRevisionId] = useState('');
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState(false);
  const [adding, setAdding] = useState(false);
  const [newLabel, setNewLabel] = useState('');
  const [newType, setNewType] = useState<MaterialValueType>('text');
  const [newUnit, setNewUnit] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // 自定义类型的条目要用**作者类型**取字段目录（投影给的 type_id）；没有就退回内置投影。
  const typeKey =
    materialTypeKey ?? snapshotTypeKey ?? `builtin:${policy.canonicalKind ?? entity.kind}`;

  const readRequest = useRef(0);
  const dirty = useRef(false);
  const load = useCallback(async () => {
    const request = ++readRequest.current;
    setLoading(true);
    setError(null);
    const [valuesResult, fieldsResult] = await Promise.all([
      fetchMaterialValues(projectId, entity.id),
      fetchMaterialFields(projectId, typeKey),
    ]);
    if (request !== readRequest.current) return;
    setLoading(false);
    setLoaded(true);
    if (valuesResult.kind !== 'ok') {
      setError(valuesResult.kind === 'failed' ? authorErrorDetail(valuesResult.detail) : valuesResult.kind);
      return;
    }
    setCatalog(fieldsResult.kind === 'ok' ? fieldsResult.value : []);
    // Reloading the directory must not replace typed values or silently advance their CAS baseline.
    if (dirty.current) return;
    setDefinitions(valuesResult.value.definitions);
    setValues(valuesResult.value.values);
    setRevisionId(valuesResult.value.revision_id);
    setSnapshotTypeKey(valuesResult.value.type_key ?? null);
    baseline.current = {
      definitions: valuesResult.value.definitions,
      values: valuesResult.value.values,
    };

    // 作者上次明确“保留草稿”的那份输入回来了：基线没变就直接接着编；变了就要求显式重基线。
    const stored = loadDraft(projectId, entity.id, MATERIAL_VALUES_SECTION_ID);
    if (stored === null) {
      setDrafts(draftFromValues(valuesResult.value.values));
      return;
    }
    const restored = draftFromValues(valuesResult.value.values);
    for (const [fieldId, value] of Object.entries(stored.payload as Record<string, unknown>)) {
      if (typeof value === 'string') restored[fieldId] = value;
    }
    setDrafts(restored);
    setEditing(true);
    setNotice(
      stored.baseRevision === valuesResult.value.revision_id
        ? '已恢复上次保留的扩展属性草稿；确认后再保存。'
        : '资料版本已变化；保留的扩展属性草稿仍可编辑，保存时会检测版本冲突。',
    );
  }, [projectId, entity.id, typeKey]);

  useEffect(() => {
    if (!open) return;
    void load();
    return () => { readRequest.current += 1; };
  }, [open, load, refreshToken]);

  const boundIds = new Set(definitions.map((row) => row.id));
  const available = catalog.filter((row) => !boundIds.has(row.id) && row.active);
  const valueTypes = Object.fromEntries(definitions.map((row) => [row.id, row.value_type]));

  const save = async (): Promise<MaterialSaveOutcome> => {
    const invalid = invalidFieldDrafts(drafts, valueTypes);
    if (invalid.length) {
      setError('有数字填写不符合规则（不要用指数写法）；先改好再保存。');
      return 'failed';
    }
    const payload = changedFieldValues(drafts, draftFromValues(values), valueTypes);
    if (Object.keys(payload).length === 0) {
      setEditing(false);
      return 'saved';
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await writeMaterialValues(projectId, entity.id, payload, revisionId);
    setBusy(false);
    if (result.kind === 'ok') {
      // A pending directory refresh was issued against the pre-save revision.
      readRequest.current += 1;
      setLoading(false);
      setDefinitions(result.value.definitions);
      setValues(result.value.values);
      setRevisionId(result.value.revision_id);
      setDrafts(draftFromValues(result.value.values));
      setEditing(false);
      setConflict(null);
      setNotice(result.value.document_sync?.changed
        ? '扩展属性已保存，并同步进作者资料文档。'
        : '扩展属性已保存。');
      // 保存成功就不再需要那份草稿。
      discardStoredDraft(projectId, entity.id, MATERIAL_VALUES_SECTION_ID);
      // 值写回推进了实体 revision：把最新那一版交给面板，别的编辑区才拿得到正确基线。
      const latest = await fetchEntity(projectId, entity.id);
      if (latest.kind === 'ok') onEntityReloaded(latest.entity);
      return 'saved';
    }
    if (result.kind === 'refused') {
      // 冲突时**保留作者输入**，并把“变了什么”摆出来让作者显式比较；未编辑的字段跟随服务器新值。
      const before = baseline.current;
      const fresh = await refreshKeepingDrafts();
      const labels = new Map(fresh.definitions.map((row) => [row.id, row.label]));
      setConflict({
        definitions: before ? materialDefinitionDiff(before.definitions, fresh.definitions) : [],
        values: before ? materialValueDiff(before.values, fresh.values, labels) : [],
      });
      setError('这条资料在你编辑期间变了：下面是变化清单，你填的内容还留着，核对后再保存。');
      return 'failed';
    }
    setError(result.kind === 'failed' && result.detail === 'network'
      ? '网络不通，扩展属性没有保存。'
      : '扩展属性没有保存。');
    return result.kind === 'unknown-outcome' ? 'unknown' : 'failed';
  };

  /** 冲突时的重读：服务器的新值铺底，作者改过的字段保留作者输入。 */
  const refreshKeepingDrafts = async () => {
    const [valuesResult, fieldsResult] = await Promise.all([
      fetchMaterialValues(projectId, entity.id),
      fetchMaterialFields(projectId, typeKey),
    ]);
    if (valuesResult.kind !== 'ok') {
      setError('重新读取没有成功，先不要保存。');
      return { definitions: [] as MaterialFieldDefinition[], values: {} as Record<string, unknown> };
    }
    setDefinitions(valuesResult.value.definitions);
    setValues(valuesResult.value.values);
    setRevisionId(valuesResult.value.revision_id);
    setSnapshotTypeKey(valuesResult.value.type_key ?? null);
    setCatalog(fieldsResult.kind === 'ok' ? fieldsResult.value : []);
    const baselineValues = baseline.current?.values ?? valuesResult.value.values;
    const baselineDefinitions = baseline.current?.definitions ?? valuesResult.value.definitions;
    const baselineTypes = Object.fromEntries(
      baselineDefinitions.map((row) => [row.id, row.value_type]),
    );
    setDrafts((current) => {
      const dirty = new Set(
        Object.keys(changedFieldValues(current, draftFromValues(baselineValues), baselineTypes)),
      );
      const merged = draftFromValues(valuesResult.value.values);
      for (const fieldId of dirty) {
        if (fieldId in current) merged[fieldId] = current[fieldId];
      }
      return merged;
    });
    return valuesResult.value;
  };

  /** 作者明确“保留草稿”时把这一区的输入落盘；留不下就如实说。 */
  const keepDraftAsStored = (): MaterialKeepOutcome => {
    const result = saveDraft(projectId, entity.id, MATERIAL_VALUES_SECTION_ID, {
      baseRevision: revisionId,
      payload: { ...[...definitions, ...catalog].reduce<Record<string, string>>((acc, row) => {
        acc[row.id] = drafts[row.id] ?? '';
        return acc;
      }, {}) },
    });
    if (result.kind === 'too-large') return 'too-large';
    if (result.kind === 'too-many') return 'too-many';
    setNotice('未保存的扩展属性已保留为草稿，下次打开这条资料会恢复。');
    setEditing(false);
    return 'kept';
  };

  const sectionDirty = editing
    && Object.keys(changedFieldValues(drafts, draftFromValues(values), valueTypes)).length > 0;
  useLayoutEffect(() => {
    dirty.current = sectionDirty;
  }, [sectionDirty]);
  const section = useMaterialEditSection({
    projectId,
    entityId: entity.id,
    sectionId: MATERIAL_VALUES_SECTION_ID,
    dirty: sectionDirty,
    save: () => save(),
    keep: () => keepDraftAsStored(),
    discard: () => {
      discardStoredDraft(projectId, entity.id, MATERIAL_VALUES_SECTION_ID);
      setDrafts(draftFromValues(values));
      setEditing(false);
      setError(null);
      setNotice(null);
    },
  });

  /** 读影响预览：只读，不动字段。 */
  const openPromotion = async (fieldId: string) => {
    setError(null);
    setNotice(null);
    try {
      const result = await fetchMaterialFieldPromotionPreview(projectId, fieldId);
      if (result.kind === 'ok') {
        setPromotion({ fieldId, preview: result.value });
        return;
      }
      setError('影响预览读不到，先不要提升。');
    } catch {
      setError('影响预览读不到，先不要提升。');
    }
  };

  /** 确认提升：字段 revision + 预览指纹一起带过去；服务端说变了就重读。 */
  const confirmPromotion = async () => {
    if (!promotion) return;
    setPromoting(true);
    try {
      const result = await promoteMaterialField(projectId, promotion.fieldId, {
        expectedRevisionId: promotion.preview.field_revision_id,
        previewHash: promotion.preview.preview_hash,
      });
      setPromoting(false);
      if (result.kind === 'ok') {
        setPromotion(null);
        setNotice('已提升为本类型的共享字段；其它条目看到的是空值，已填的值没有被复制。');
        await load();
        return;
      }
      if (result.kind === 'refused') {
        setPromotion(null);
        await load();
        setError('这条字段已经变了，已重新读取；确认后再提升。');
        return;
      }
      setError('提升没有完成，字段还是私有的。');
    } catch {
      setPromoting(false);
      setError('提升没有完成，字段还是私有的。');
    }
  };

  /** 进编辑态前先过协调器：别的编辑区脏就先把作者的选择问清楚。 */
  const beginEdit = (focus = false) => {
    // 从这里开始算基线：作者看到的和之后服务端的差就是“变了什么”。
    baseline.current = { definitions, values };
    setConflict(null);
    const enter = () => {
      setOpen(true);
      setEditing(true);
      if (focus) focusMaterialEditor(editorRef.current);
    };
    const claim = section.enter();
    if (typeof claim === 'string') {
      if (claim !== 'blocked') enter();
      return;
    }
    void claim.then((resolved) => {
      if (resolved !== 'blocked') enter();
    });
  };
  useMaterialEditAction('attributes', () => beginEdit(true), !loading && open && !error && canEdit && !busy);

  const addExisting = async (fieldId: string) => {
    const definition = catalog.find((row) => row.id === fieldId);
    if (!definition) return;
    setDefinitions((current) => [...current, definition]);
    setDrafts((current) => ({ ...current, [fieldId]: current[fieldId] ?? '' }));
    setAdding(false);
    setEditing(true);
  };

  const createAndBind = async () => {
    const label = newLabel.trim();
    if (!label) return;
    setBusy(true);
    setError(null);
    const created = await createMaterialField(projectId, {
      typeKey,
      label,
      valueType: newType,
      config: newType === 'number' && newUnit.trim() ? { unit: newUnit.trim() } : {},
    });
    setBusy(false);
    if (created.kind !== 'ok') {
      setError(created.kind === 'refused' ? created.message : '字段没有建成。');
      return;
    }
    setDefinitions((current) => [...current, created.value]);
    setDrafts((current) => ({ ...current, [created.value.id]: '' }));
    setNewLabel('');
    setNewUnit('');
    setAdding(false);
    setEditing(true);
    setNotice('新字段已加入这个类型；填上值再保存就会绑定到这条资料。');
  };

  const quickDefinitions = definitions.filter((definition) => {
    const value = values[definition.id];
    return definition.value_type !== 'long_text' && value !== undefined && value !== null && value !== '';
  }).slice(0, 4);
  const previewDefinitions = quickDefinitions.length ? quickDefinitions : definitions.slice(0, 1);
  const shownDefinitions = compactRead && !editing && !showAll ? previewDefinitions : definitions;
  const hasDefinitions = !loaded || definitions.length > 0 || editing || loading || Boolean(error);

  return (
    <section ref={editorRef} aria-labelledby="material-fields-title" className="border-t border-line-soft py-4" data-testid="material-fields-section">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="material-fields-title" className="text-ui font-medium text-ink">扩展属性</h3>
        {hasDefinitions ? <div className="flex items-center gap-1">
          {/* 「编辑」只在展开后的内容里出现（2026-11-22 审计 P2-7）：它原来和「收起」
              并排，两个按钮一个说"改"一个说"收"，作者得先读一遍才知道点哪个。 */}
          <Button size="xs" variant="quiet" aria-expanded={open} aria-controls="material-fields-body" onClick={() => setOpen((value) => !value)}>
            {open ? '收起扩展属性' : '展开扩展属性'}
          </Button>
        </div> : null}
      </div>

      {!hasDefinitions ? (
        <p className="mt-1 text-meta text-ink-3">这条资料还没有扩展属性。</p>
      ) : null}

      {!open && hasDefinitions ? (
        <p className="mt-1 text-meta text-ink-3">
          只用作者自己定义的字段。
        </p>
      ) : null}

      {open ? (
        <div id="material-fields-body" className="mt-1 space-y-1">
          {canEdit && !editing ? (
            <div className="flex justify-end">
              <Button size="xs" variant="quiet" onClick={() => beginEdit()}>编辑扩展属性</Button>
            </div>
          ) : null}
          {loading ? <p role="status" className="text-meta text-ink-2">正在读取扩展属性…</p> : null}
          <ul className="space-y-1" data-testid="material-field-values">
            {shownDefinitions.map((definition) => (
              <li key={definition.id} className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-ui ${compactRead && !editing ? 'py-1' : ''}`}>
                {editing ? null : <span className={compactRead ? 'w-24 shrink-0 text-ui text-ink-2' : 'text-meta text-ink-3'}>{definition.label}</span>}
                {editing ? (
                  definition.value_type === 'long_text' ? (
                    <ProjectTextAreaField
                      label={definition.label}
                      className="w-full min-w-40"
                      rows={expandedText.includes(definition.id) ? 6 : 2}
                      value={drafts[definition.id] ?? ''}
                      onChange={(value) => {
                        setDrafts((current) => ({ ...current, [definition.id]: value }));
                        setError(null);
                      }}
                    />
                  ) : (
                    <ProjectTextField
                      label={definition.label}
                      className="w-40"
                      inputClassName="h-7 bg-inset px-1.5"
                      inputMode={definition.value_type === 'number' ? 'decimal' : undefined}
                      value={drafts[definition.id] ?? ''}
                      onChange={(value) => {
                        setDrafts((current) => ({ ...current, [definition.id]: value }));
                        setError(null);
                      }}
                    />
                  )
                ) : (
                  <span className={compactRead ? 'min-w-0 flex-1 break-words text-body leading-6' : undefined} data-testid={`material-field-value-${definition.id}`}>
                    {definition.value_type === 'reference' && typeof values[definition.id] === 'string' && values[definition.id] !== '' ? (
                      <MaterialReferenceValue projectId={projectId} entityId={values[definition.id] as string} />
                    ) : fieldTextPreview(values[definition.id], {
                      valueType: definition.value_type,
                      expanded: expandedText.includes(definition.id),
                    }).text}
                  </span>
                )}
                {fieldTextPreview(values[definition.id], {
                  valueType: definition.value_type,
                  expanded: expandedText.includes(definition.id),
                }).expandable ? (
                  <Button
                    size="xs"
                    variant="quiet"
                    aria-label={`${
                      expandedText.includes(definition.id) ? '收起' : '展开'
                    }${definition.label}`}
                    onClick={() =>
                      setExpandedText((current) =>
                        current.includes(definition.id)
                          ? current.filter((id) => id !== definition.id)
                          : [...current, definition.id],
                      )
                    }
                  >
                    {expandedText.includes(definition.id) ? '收起' : '展开'}
                  </Button>
                ) : null}
                {definition.value_type === 'number' && typeof definition.config?.unit === 'string'
                  ? <span className="text-meta text-ink-3">{definition.config.unit}</span>
                  : null}
                {definition.is_private ? <span className="text-meta text-ink-3">私有</span> : null}
                {definition.is_private && definition.owner_entity_id === entity.id && !editing ? (
                  <Button
                    size="xs"
                    variant="quiet"
                    aria-label={`提升${definition.label}为共享字段`}
                    onClick={() => void openPromotion(definition.id)}
                  >
                    提升为共享
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
          {compactRead && !editing && definitions.length > previewDefinitions.length ? (
            <Button size="xs" variant="quiet" aria-expanded={showAll} onClick={() => setShowAll((value) => !value)}>
              {showAll ? '只看常用属性' : `查看全部属性（${definitions.length}）`}
            </Button>
          ) : null}

          {conflict ? (
            <div
              className="mb-1 space-y-1 rounded-chip border border-line bg-inset p-2"
              data-testid="material-field-conflict"
            >
              <p className="text-meta text-ink-2">
                这一条在你编辑期间变了（你填的内容还留着）：
              </p>
              {conflict.definitions.map((row) => (
                <p key={`def-${row.fieldId}`} className="text-meta text-ink-3">
                  定义：{row.label} — {row.changes.join('、')}
                </p>
              ))}
              {conflict.values.map((row) => (
                <p key={`val-${row.fieldId}`} className="text-meta text-ink-3">
                  值：{row.label} — {row.before} → {row.after}
                </p>
              ))}
              <Button size="xs" variant="quiet" onClick={() => setConflict(null)}>
                知道了，继续编辑
              </Button>
            </div>
          ) : null}

          <MaterialTemplatePreview
            projectId={projectId}
            // 用这一块刚读到的 revision：保存过值之后面板上的实体行可能还是旧版，拿它去预览会被服务端判过期。
            entity={{ ...entity, revision_id: revisionId || entity.revision_id }}
            typeKey={typeKey}
            refreshToken={refreshToken}
            onApplied={load}
          />

          {promotion ? (
            <div
              className="mt-1 space-y-1 rounded-chip border border-line bg-inset p-2"
              data-testid="material-field-promotion"
            >
              <p className="text-meta text-ink-2">
                提升「{promotion.preview.label}」为共享字段后，本类型另外{' '}
                {promotion.preview.affected_entry_count} 条资料会看到这个字段；只多出一个空字段，
                已填的值不会被复制。
              </p>
              {promotion.preview.sample_entry_names.length ? (
                <p className="text-meta text-ink-3">
                  例如：{promotion.preview.sample_entry_names.join('、')}
                </p>
              ) : null}
              <div className="flex items-center gap-1">
                <Button
                  size="xs"
                  variant="quiet"
                  disabled={promoting}
                  onClick={() => void confirmPromotion()}
                >
                  确认提升
                </Button>
                <Button size="xs" variant="quiet" onClick={() => setPromotion(null)}>
                  取消
                </Button>
              </div>
            </div>
          ) : null}

          {editing ? (
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-1">
                {available.length && !adding ? (
                  <ProjectSelect
                    label="添加已有属性"
                    ariaLabel="添加已有属性"
                    labelClassName="sr-only"
                    className="w-auto"
                    triggerClassName="h-7 w-auto rounded-chip bg-inset px-1.5"
                    value={null}
                    placeholder="添加已有属性…"
                    options={available.map((row) => ({ id: row.id, label: row.label }))}
                    onChange={(fieldId) => { if (fieldId) void addExisting(fieldId); }}
                  />
                ) : null}
                {!adding ? (
                  <Button size="xs" variant="quiet" onClick={() => setAdding(true)}>新建属性</Button>
                ) : null}
              </div>
              {adding ? (
                <div className="flex flex-wrap items-end gap-1" data-testid="material-field-creator">
                  <ProjectTextField
                    label="属性名"
                    className="w-32"
                    inputClassName="h-7 bg-inset px-1.5"
                    value={newLabel}
                    onChange={setNewLabel}
                  />
                  <ProjectSelect
                    label="属性类型"
                    className="w-32"
                    triggerClassName="h-7 rounded-chip bg-inset px-1.5"
                    value={newType}
                    options={VALUE_TYPE_LABELS.map((option) => ({ id: option.value, label: option.label }))}
                    onChange={(next) => { if (next) setNewType(next as MaterialValueType); }}
                  />
                  {newType === 'number' ? (
                    <ProjectTextField
                      label="单位"
                      className="w-20"
                      inputClassName="h-7 bg-inset px-1.5"
                      value={newUnit}
                      onChange={setNewUnit}
                    />
                  ) : null}
                  <Button size="xs" disabled={busy || !newLabel.trim()} onClick={() => void createAndBind()}>
                    加入类型
                  </Button>
                  <Button size="xs" variant="quiet" onClick={() => setAdding(false)}>取消新属性</Button>
                </div>
              ) : null}
              <div className="flex items-center gap-1">
                <Button size="xs" disabled={busy} onClick={() => void save()}>
                  {busy ? '正在保存…' : '保存扩展属性'}
                </Button>
                <Button
                  size="xs"
                  variant="quiet"
                  disabled={busy}
                  onClick={() => {
                    setDrafts(draftFromValues(values));
                    setEditing(false);
                    setError(null);
                    section.leave();
                  }}
                >
                  取消编辑属性
                </Button>
              </div>
            </div>
          ) : null}

          {canEdit ? null : <p className="text-meta text-ink-3">这条资料是只读兼容记录，扩展属性只读。</p>}
          {error ? <p role="alert" className="text-meta text-red">{error}</p> : null}
          {notice ? <p role="status" className="text-meta text-green">{notice}</p> : null}
        </div>
      ) : null}
    </section>
  );
}

export { numberDraftToValue };
