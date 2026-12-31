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
    try {
      const [templatesResult, fieldsResult] = await Promise.all([
        fetchMaterialTemplates(projectId, typeKey),
        fetchMaterialFields(projectId, typeKey),
      ]);
      if (request !== catalogRequest.current) return;
      setTemplates(templatesResult.kind === 'ok' ? templatesResult.value : []);
      setCatalog(fieldsResult.kind === 'ok' ? fieldsResult.value : []);
    } catch {
      // 读不到模板就当没有模板：这一块不拖垮详情面板。
      if (request === catalogRequest.current) setTemplates([]);
    }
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
        <ProjectSelect
          label="模板"
          ariaLabel="选择模板"
          className="min-w-0 flex-1"
          triggerClassName="h-7 rounded-chip bg-inset px-1.5"
          value={templateId || null}
          placeholder="不用模板"
          options={templates.map((row) => ({ id: row.id, label: row.label }))}
          onChange={(next) => {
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
