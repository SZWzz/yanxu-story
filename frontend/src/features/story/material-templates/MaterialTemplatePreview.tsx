import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Checkbox } from '@heroui/react';

import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { Button } from '../../../components/ui/Button';
import type { StoryEntityRow } from '../../../services/story';
import {
  applyMaterialTemplate,
  fetchMaterialFields,
  fetchMaterialTemplates,
  previewMaterialTemplate,
  type MaterialFieldDefinition,
  type MaterialTemplate,
  type MaterialTemplatePreview as TemplatePreview,
} from '../../../services/storyMaterials';

import { sameMaterialSelection } from '../materialSelection';

import '../material-management-heroui.css';

/**
 * 模板应用（AM18）：模板只补**字段绑定**，不写任何值，也不覆盖旧值。
 *
 * 预览与执行用同一个 `preview_hash` 配对（含实体 revision、模板 revision 与**确切的选择集合**），
 * 所以“作者看到的”和“执行的”是同一件事；逐项取消会重新取一次预览，指纹跟着选的那一版走。
 */
export function MaterialTemplatePreview({
  projectId,
  entity,
  typeKey,
  onApplied,
  refreshToken = 0,
}: {
  projectId: string;
  entity: StoryEntityRow;
  typeKey: string;
  onApplied?: () => void | Promise<void>;
  /** 外部（改名/新建模板/重读目录）改了模板或字段时 +1，让这里重读一次。 */
  refreshToken?: number;
}) {
  const [templates, setTemplates] = useState<MaterialTemplate[]>([]);
  const [catalog, setCatalog] = useState<MaterialFieldDefinition[]>([]);
  const [templateId, setTemplateId] = useState('');
  const [selected, setSelected] = useState<string[] | null>(null);
  const [preview, setPreview] = useState<TemplatePreview | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [checking, setChecking] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const [catalogFailed, setCatalogFailed] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const template = useMemo(
    () => templates.find((row) => row.id === templateId) ?? null,
    [templates, templateId],
  );
  const activeSelection = useMemo(
    () => selected ?? template?.field_ids ?? [],
    [selected, template],
  );
  const labels = useMemo(
    () => new Map(catalog.map((row) => [row.id, row.label])),
    [catalog],
  );

  const catalogRequest = useRef(0);
  const load = useCallback(async () => {
    const request = ++catalogRequest.current;
    setRefreshing(true);
    try {
      const [available, fields] = await Promise.all([
        fetchMaterialTemplates(projectId, typeKey),
        fetchMaterialFields(projectId, typeKey),
      ]);
      if (request !== catalogRequest.current) return false;
      if (available.kind === 'ok' && fields.kind === 'ok') {
        setTemplates(available.value);
        setCatalog(fields.value);
        setCatalogFailed(false);
        return true;
      }
    } catch { /* Show a scoped retry below. */ }
    finally { if (request === catalogRequest.current) setRefreshing(false); }
    if (request === catalogRequest.current) setCatalogFailed(true);
    return false;
  }, [projectId, typeKey]);

  useEffect(() => {
    void load();
    return () => { catalogRequest.current += 1; };
  }, [load, refreshToken]);

  useEffect(() => {
    if (!template) {
      setPreview(null);
      return;
    }
    let cancelled = false;
    setChecking(true);
    void (async () => {
      try {
        const result = await previewMaterialTemplate(projectId, entity.id, {
          templateId: template.id,
          entityRevisionId: entity.revision_id,
          templateRevisionId: template.revision_id,
          selectedFieldIds: activeSelection,
        });
        if (cancelled) return;
        if (result.kind === 'ok') {
          const next = result.value;
          if (next.entity_id === entity.id && next.entity_revision === entity.revision_id
            && next.template_id === template.id && next.template_revision === template.revision_id
            && next.type_key === typeKey && next.preview_hash && next.values_written === 0
            && sameMaterialSelection(next.selected_field_ids, activeSelection)
            && sameMaterialSelection([...next.add_fields, ...next.existing_fields], activeSelection)) {
            setPreview(next);
            return;
          }
        }
      } catch { /* Stale, incomplete and missing previews all block application. */ }
      finally { if (!cancelled) setChecking(false); }
      if (!cancelled) {
        setPreview(null);
        setError('模板预览无法确认，请重新读取模板。');
      }
    })();
    return () => { cancelled = true; };
  }, [projectId, entity.id, entity.revision_id, typeKey, template, activeSelection]);

  const toggle = (fieldId: string) => {
    if (busy || unknown) return;
    setNotice(null);
    setError(null);
    setSelected((previous) => {
      const base = previous ?? template?.field_ids ?? [];
      return base.includes(fieldId)
        ? base.filter((item) => item !== fieldId)
        : [...base, fieldId];
    });
  };

  const refreshFields = async () => {
    setBusy(true);
    try {
      const [loaded] = await Promise.all([load(), onApplied?.()]);
      if (loaded) {
        setUnknown(false);
        setError(null);
        setNotice('已重读模板，请在扩展属性中核对字段。');
      }
    } catch {
      setError('暂时无法核对，请稍后再试。');
    } finally {
      setBusy(false);
    }
  };

  const canApply = !busy && !checking && !unknown && !refreshing && !catalogFailed
    && !!template && !!preview && activeSelection.length > 0
    && entity.project_id === projectId && preview.entity_id === entity.id
    && preview.entity_revision === entity.revision_id && preview.template_id === template.id
    && preview.template_revision === template.revision_id && preview.type_key === typeKey
    && activeSelection.every((id) => template.field_ids.includes(id) && labels.has(id))
    && sameMaterialSelection(preview.selected_field_ids, activeSelection);

  const apply = async () => {
    if (!template || !preview || !canApply) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    let result: Awaited<ReturnType<typeof applyMaterialTemplate>>;
    try {
      result = await applyMaterialTemplate(projectId, entity.id, {
        templateId: template.id,
        entityRevisionId: preview.entity_revision,
        templateRevisionId: preview.template_revision,
        previewHash: preview.preview_hash,
        selectedFieldIds: activeSelection,
      });
    } catch {
      result = { kind: 'unknown-outcome', detail: 'interrupted' };
    }
    setPreview(null);
    setTemplateId('');
    setSelected(null);
    try {
      if (result.kind === 'refused') {
        const [loaded] = await Promise.all([load(), onApplied?.()]);
        if (loaded) setError('模板或资料已经变了，已重新读取。请确认后再应用。');
      } else if (result.kind === 'ok' && result.value.entity_id === entity.id
        && result.value.template_id === template.id && result.value.values_written === 0
        && sameMaterialSelection(result.value.added_field_ids, preview.add_fields)
        && sameMaterialSelection(result.value.existing_field_ids, preview.existing_fields)) {
        setNotice(`已补上 ${result.value.added_field_ids.length} 个字段绑定，没有写任何值。`);
        await onApplied?.();
      } else if (result.kind === 'ok' || result.kind === 'unknown-outcome'
        || (result.kind === 'failed' && result.detail === 'invalid-response')) {
        setUnknown(true);
        setError('应用结果未知，请先核对字段。');
      } else {
        setError('应用请求未通过，请重新选择模板。');
      }
    } catch {
      setError('最新属性暂时读不到，请核对字段。');
      setUnknown(true);
    } finally {
      setBusy(false);
    }
  };

  if (unknown || catalogFailed) {
    return (
      <div className="mt-2 flex flex-wrap items-center gap-1" data-testid="material-template-preview">
        <span role="alert" className="text-meta text-red">{error ?? '模板目录暂时读不到。'}</span>
        <Button size="xs" variant="quiet" disabled={busy || refreshing}
          onClick={() => unknown ? void refreshFields() : void load()}>
          {unknown ? '核对字段' : '重新读取模板'}
        </Button>
      </div>
    );
  }
  if (!templates.length) return null;

  return (
    <div className="mt-2 space-y-1" data-testid="material-template-preview">
      <div className="flex items-center gap-1">
        <ProjectSelect
          label="模板"
          ariaLabel="选择模板"
          className="min-w-0 flex-1"
          triggerClassName="h-7 rounded-chip bg-inset px-1.5"
          value={templateId || null}
          disabled={busy || refreshing}
          placeholder="不用模板"
          options={templates.map((row) => ({ id: row.id, label: row.label }))}
          onChange={(next) => {
            setPreview(null);
            setTemplateId(next ?? '');
            setSelected(null);
            setNotice(null);
            setError(null);
          }}
        />
      </div>
      {notice || error ? (
        <div className="flex items-center gap-1">
          {notice ? (
            <span role="status" className="text-meta text-ink-2">
              {notice}
            </span>
          ) : null}
          {error ? (
            <span role="alert" className="text-meta text-red">
              {error}
            </span>
          ) : null}
        </div>
      ) : null}
      {template && !preview && error ? (
        <Button size="xs" variant="quiet" disabled={refreshing} onClick={() => void refreshFields()}>
          重新读取模板
        </Button>
      ) : null}
      {template && preview ? (
        <div className="space-y-1 rounded-chip border border-line bg-inset p-2">
          <p className="text-meta text-ink-2">
            会补上 {preview.add_fields.length} 个字段绑定（已有 {preview.existing_fields.length} 个不动）；
            只补空字段，不写值、也不覆盖已填的内容。
          </p>
          <ul className="space-y-1">
            {template.field_ids.map((fieldId) => (
              <li key={fieldId} className="text-ui text-ink-2">
                <Checkbox
                  isSelected={activeSelection.includes(fieldId)}
                  isDisabled={busy}
                  onChange={() => toggle(fieldId)}
                >
                  <Checkbox.Content className="items-center gap-1">
                    <Checkbox.Control className="size-4 rounded-chip">
                      <Checkbox.Indicator />
                    </Checkbox.Control>
                    {labels.get(fieldId) ?? fieldId}
                    {preview.existing_fields.includes(fieldId) ? '（已有）' : ''}
                  </Checkbox.Content>
                </Checkbox>
              </li>
            ))}
          </ul>
          <div className="flex items-center gap-1">
            <Button
              size="xs"
              variant="quiet"
              disabled={!canApply}
              onClick={() => void apply()}
            >
              应用模板
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
