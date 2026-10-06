import { useCallback, useEffect, useMemo, useState } from 'react';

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

  const load = useCallback(async () => {
    try {
      const [templatesResult, fieldsResult] = await Promise.all([
        fetchMaterialTemplates(projectId, typeKey),
        fetchMaterialFields(projectId, typeKey),
      ]);
      setTemplates(templatesResult.kind === 'ok' ? templatesResult.value : []);
      setCatalog(fieldsResult.kind === 'ok' ? fieldsResult.value : []);
    } catch {
      // 读不到模板就当没有模板：这一块不拖垮详情面板。
      setTemplates([]);
    }
  }, [projectId, typeKey, refreshToken]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!template) {
      setPreview(null);
      return;
    }
    let cancelled = false;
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
          setPreview(result.value);
        } else {
          setPreview(null);
          setError('模板预览读不到，先不要应用。');
        }
      } catch {
        if (!cancelled) {
          setPreview(null);
          setError('模板预览读不到，先不要应用。');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, entity.id, entity.revision_id, template, activeSelection]);

  const toggle = (fieldId: string) => {
    setNotice(null);
    setError(null);
    setSelected((previous) => {
      const base = previous ?? template?.field_ids ?? [];
      return base.includes(fieldId)
        ? base.filter((item) => item !== fieldId)
        : [...base, fieldId];
    });
  };

  const apply = async () => {
    if (!template || !preview) return;
    setBusy(true);
    setError(null);
    try {
      const result = await applyMaterialTemplate(projectId, entity.id, {
        templateId: template.id,
        entityRevisionId: preview.entity_revision,
        templateRevisionId: preview.template_revision,
        previewHash: preview.preview_hash,
        selectedFieldIds: activeSelection,
      });
      setBusy(false);
      if (result.kind === 'ok') {
        setNotice(
          `已补上 ${result.value.added_field_ids.length} 个字段绑定，没有写任何值。`,
        );
        await onApplied?.();
        return;
      }
      if (result.kind === 'refused') {
        setPreview(null);
        setTemplateId('');
        await load();
        await onApplied?.();
        setError('模板或资料已经变了，已重新读取；确认后再应用。');
        return;
      }
      setError('应用没有完成，字段没有改动。');
    } catch {
      setBusy(false);
      setError('应用没有完成，字段没有改动。');
    }
  };

  if (!templates.length) return null;

  return (
    <div className="mt-2 space-y-1" data-testid="material-template-preview">
      <div className="flex items-center gap-1">
        <label className="text-meta text-ink-3" htmlFor="material-template-select">
          模板
        </label>
        <select
          id="material-template-select"
          aria-label="选择模板"
          className="h-7 min-w-0 flex-1 rounded-chip border border-line bg-inset px-1.5 text-ui text-ink"
          value={templateId}
          onChange={(event) => {
            setTemplateId(event.target.value);
            setSelected(null);
            setNotice(null);
            setError(null);
          }}
        >
          <option value="">不用模板</option>
          {templates.map((row) => (
            <option key={row.id} value={row.id}>
              {row.label}
            </option>
          ))}
        </select>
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
      {template && preview ? (
        <div className="space-y-1 rounded-chip border border-line bg-inset p-2">
          <p className="text-meta text-ink-2">
            会补上 {preview.add_fields.length} 个字段绑定（已有 {preview.existing_fields.length} 个不动）；
            只补空字段，不写值、也不覆盖已填的内容。
          </p>
          <ul className="space-y-1">
            {template.field_ids.map((fieldId) => (
              <li key={fieldId} className="flex items-center gap-1 text-ui text-ink-2">
                <input
                  type="checkbox"
                  id={`template-field-${fieldId}`}
                  aria-label={`采用字段${labels.get(fieldId) ?? fieldId}`}
                  checked={activeSelection.includes(fieldId)}
                  onChange={() => toggle(fieldId)}
                />
                <label htmlFor={`template-field-${fieldId}`}>
                  {labels.get(fieldId) ?? fieldId}
                  {preview.existing_fields.includes(fieldId) ? '（已有）' : ''}
                </label>
              </li>
            ))}
          </ul>
          <div className="flex items-center gap-1">
            <Button
              size="xs"
              variant="quiet"
              disabled={busy || activeSelection.length === 0}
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
