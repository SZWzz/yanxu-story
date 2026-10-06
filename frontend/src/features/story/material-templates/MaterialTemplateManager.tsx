import { useCallback, useEffect, useState } from 'react';

import { Button } from '../../../components/ui/Button';
import {
  createMaterialTemplate,
  fetchMaterialFields,
  fetchMaterialTemplates,
  fetchMaterialTypes,
  patchMaterialTemplate,
  type MaterialFieldDefinition,
  type MaterialTemplate,
  type MaterialType,
} from '../../../services/storyMaterials';

/**
 * 模板管理（AM18）：模板是**类型的**填写起点，不是值。
 *
 * 建模板只挑这个类型已有的字段；改名/停用只动模板行（CAS 用模板自己的 revision），
 * 不碰任何条目的绑定与值。停用的模板仍列在这里（可再启用），但条目上不再出现。
 */
export function MaterialTemplateManager({
  projectId,
  onChanged,
  onClose,
}: {
  projectId: string;
  onChanged?: () => void;
  onClose?: () => void;
}) {
  const [templates, setTemplates] = useState<MaterialTemplate[]>([]);
  const [types, setTypes] = useState<MaterialType[]>([]);
  const [typeKey, setTypeKey] = useState('');
  const [fields, setFields] = useState<MaterialFieldDefinition[]>([]);
  const [label, setLabel] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [renaming, setRenaming] = useState<{ id: string; draft: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [templatesResult, typesResult] = await Promise.all([
        fetchMaterialTemplates(projectId),
        fetchMaterialTypes(projectId, { includeInactive: true }),
      ]);
      setTemplates(templatesResult.kind === 'ok' ? templatesResult.value : []);
      setTypes(typesResult.kind === 'ok' ? typesResult.value : []);
    } catch {
      setTemplates([]);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!typeKey) {
      setFields([]);
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const result = await fetchMaterialFields(projectId, typeKey);
        if (!cancelled) setFields(result.kind === 'ok' ? result.value : []);
      } catch {
        if (!cancelled) setFields([]);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, typeKey]);

  const toggleField = (fieldId: string) => {
    setError(null);
    setSelected((previous) =>
      previous.includes(fieldId)
        ? previous.filter((item) => item !== fieldId)
        : [...previous, fieldId],
    );
  };

  const save = async () => {
    setError(null);
    setNotice(null);
    if (!typeKey || !label.trim() || !selected.length) {
      setError('模板要有类型、名字和至少一个字段。');
      return;
    }
    setBusy(true);
    try {
      const result = await createMaterialTemplate(projectId, {
        typeKey,
        label: label.trim(),
        fieldIds: selected,
      });
      setBusy(false);
      if (result.kind === 'ok') {
        setNotice(`已建模板「${result.value.label}」（只定义字段，不含任何值）。`);
        setLabel('');
        setSelected([]);
        await load();
        onChanged?.();
        return;
      }
      setError(result.kind === 'refused' ? result.message : '模板没有建好。');
    } catch {
      setBusy(false);
      setError('模板没有建好。');
    }
  };

  const rename = async (row: MaterialTemplate) => {
    if (!renaming || renaming.id !== row.id) return;
    setError(null);
    setNotice(null);
    try {
      const result = await patchMaterialTemplate(
        projectId,
        row.id,
        { label: renaming.draft.trim() },
        row.revision_id,
      );
      if (result.kind === 'ok') {
        setRenaming(null);
        setNotice('模板已改名；条目上的绑定与值都没有动。');
        await load();
        onChanged?.();
        return;
      }
      setError(result.kind === 'refused' ? result.message : '改名没有完成。');
    } catch {
      setError('改名没有完成。');
    }
  };

  const toggleActive = async (row: MaterialTemplate) => {
    setError(null);
    setNotice(null);
    try {
      const result = await patchMaterialTemplate(
        projectId,
        row.id,
        { active: !row.active },
        row.revision_id,
      );
      if (result.kind === 'ok') {
        setNotice(row.active ? '模板已停用：条目上不再出现，已填的值不受影响。' : '模板已重新启用。');
        await load();
        onChanged?.();
        return;
      }
      setError(result.kind === 'refused' ? result.message : '没有改成。');
    } catch {
      setError('没有改成。');
    }
  };

  const typeLabel = (key: string) => types.find((row) => row.id === key)?.label ?? key;

  return (
    <section aria-label="模板管理" data-testid="material-template-manager" className="space-y-2">
      <div className="flex items-center justify-between gap-1">
        <h3 className="text-ui font-medium text-ink-2">资料模板</h3>
        {onClose ? (
          <Button size="xs" variant="quiet" onClick={onClose}>
            收起模板管理
          </Button>
        ) : null}
      </div>

      <div className="space-y-1 rounded-chip border border-line p-2">
        <div className="flex flex-wrap items-center gap-1">
          <select
            aria-label="模板类型"
            className="h-7 rounded-chip border border-line bg-inset px-1.5 text-ui text-ink"
            value={typeKey}
            onChange={(event) => {
              setTypeKey(event.target.value);
              setSelected([]);
            }}
          >
            <option value="">选择类型</option>
            {types.filter((row) => row.active).map((row) => (
              <option key={row.id} value={row.id}>
                {row.label}
              </option>
            ))}
          </select>
          <input
            aria-label="模板名称"
            className="h-7 min-w-0 flex-1 rounded-chip border border-line bg-inset px-1.5 text-ui text-ink"
            value={label}
            onChange={(event) => setLabel(event.target.value)}
          />
          <Button size="xs" disabled={busy} onClick={() => void save()}>
            新建模板
          </Button>
        </div>
        {typeKey ? (
          fields.length ? (
            <ul className="flex flex-wrap gap-x-2 gap-y-1" data-testid="material-template-field-picker">
              {fields.map((field) => (
                <li key={field.id} className="flex items-center gap-1 text-ui text-ink-2">
                  <input
                    type="checkbox"
                    id={`template-pick-${field.id}`}
                    aria-label={`模板字段${field.label}`}
                    checked={selected.includes(field.id)}
                    onChange={() => toggleField(field.id)}
                  />
                  <label htmlFor={`template-pick-${field.id}`}>{field.label}</label>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-meta text-ink-3">这个类型还没有字段，先去详情里加字段。</p>
          )
        ) : null}
      </div>

      {notice ? (
        <p role="status" className="text-meta text-ink-2" data-testid="material-template-notice">
          {notice}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-meta text-red">
          {error}
        </p>
      ) : null}

      <ul className="space-y-1" data-testid="material-template-list">
        {templates.map((row) => (
          <li key={row.id} className="flex flex-wrap items-center gap-1 text-ui">
            {renaming && renaming.id === row.id ? (
              <>
                <input
                  aria-label={`改名${row.label}`}
                  className="h-7 w-32 rounded-chip border border-line bg-inset px-1.5 text-ui text-ink"
                  value={renaming.draft}
                  onChange={(event) =>
                    setRenaming({ id: row.id, draft: event.target.value })
                  }
                />
                <Button size="xs" variant="quiet" onClick={() => void rename(row)}>
                  保存名字
                </Button>
                <Button size="xs" variant="quiet" onClick={() => setRenaming(null)}>
                  取消改名
                </Button>
              </>
            ) : (
              <>
                <span className="text-ink">{row.label}</span>
                <span className="text-meta text-ink-3">
                  {typeLabel(row.type_key)} · {row.field_ids.length} 个字段
                  {row.active ? '' : ' · 已停用'}
                </span>
                <Button
                  size="xs"
                  variant="quiet"
                  aria-label={`改模板名${row.label}`}
                  onClick={() => setRenaming({ id: row.id, draft: row.label })}
                >
                  改名
                </Button>
                <Button
                  size="xs"
                  variant="quiet"
                  aria-label={`${row.active ? '停用' : '启用'}模板${row.label}`}
                  onClick={() => void toggleActive(row)}
                >
                  {row.active ? '停用' : '启用'}
                </Button>
              </>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
