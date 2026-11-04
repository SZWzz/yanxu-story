import { useState } from 'react';

import { ProjectSelect } from '../../../components/forms/ProjectSelect';
import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { Button } from '../../../components/ui/Button';
import {
  MATERIAL_TYPE_COLOR_TOKENS,
  MATERIAL_TYPE_ICONS,
} from './materialTypeVisuals';

const NO_ICON = '__no_icon__';
const DEFAULT_COLOR = '__default_color__';

/**
 * 新建/改名一个作者类型（AM15）。
 *
 * 默认路径**只要求一个名字**：不选“基于预设”就是普通资料（`generic`），
 * 也不需要先配置任何字段 —— 作者可以先建类型、以后再补属性。
 * 高级选项要显式展开才会出现，避免把“派生自人物/地点”当成默认。
 */
export function MaterialTypeEditor({
  baseKindOptions,
  initialLabel = '',
  initialBaseKind = 'generic',
  lockBaseKind = false,
  saveLabel = '保存类型',
  showVisuals = false,
  initialIcon = null,
  initialColorToken = null,
  onSave,
  onCancel,
}: {
  baseKindOptions: ReadonlyArray<{ value: string; label: string }>;
  initialLabel?: string;
  initialBaseKind?: string;
  lockBaseKind?: boolean;
  saveLabel?: string;
  /** 编辑已有类型时才摆图标/颜色（新建时由服务端给 null，之后再挑）。 */
  showVisuals?: boolean;
  initialIcon?: string | null;
  initialColorToken?: string | null;
  onSave: (
    label: string,
    baseKind: string,
    visuals: { icon: string | null; color_token: string | null },
  ) => Promise<string | null | undefined>;
  onCancel: () => void;
}) {
  const [label, setLabel] = useState(initialLabel);
  const [baseKind, setBaseKind] = useState(initialBaseKind);
  const [advanced, setAdvanced] = useState(initialBaseKind !== 'generic');
  const [icon, setIcon] = useState<string>(initialIcon ?? '');
  const [colorToken, setColorToken] = useState<string>(initialColorToken ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    const clean = label.trim();
    if (!clean || saving) return;
    setSaving(true);
    setError(null);
    const failure = await onSave(clean, baseKind, {
      icon: icon || null,
      color_token: colorToken || null,
    });
    setSaving(false);
    if (failure) setError(failure);
  };

  return (
    <div className="space-y-2 rounded-chip border border-line bg-inset px-2 py-2" data-testid="material-type-editor">
      <ProjectTextField
        label="类型名称"
        ariaLabel="类型名称"
        autoFocus
        maxLength={40}
        className="w-full"
        inputClassName="h-7 rounded-chip border border-line bg-surface px-1.5 text-ui"
        value={label}
        onChange={(value) => {
          setLabel(value);
          setError(null);
        }}
      />

      {lockBaseKind ? (
        <p className="text-meta text-ink-3">
          基础类型建好之后不能改（这决定它用哪套档案与关系端点）。
        </p>
      ) : (
        <>
          <button
            type="button"
            aria-expanded={advanced}
            className="text-meta text-ink-3 underline decoration-dotted"
            onClick={() => setAdvanced((value) => !value)}
          >
            {advanced ? '收起高级选项' : '高级：基于某个预设'}
          </button>
          {advanced ? (
            <ProjectSelect
              label="基础类型"
              ariaLabel="基础类型"
              className="w-full"
              triggerClassName="h-7 rounded-chip bg-surface px-1.5"
              value={baseKind}
              options={baseKindOptions.map((option) => ({ id: option.value, label: option.label }))}
              onChange={(next) => { if (next !== null) setBaseKind(next); }}
            />
          ) : null}
        </>
      )}

      <div className="flex items-center gap-1">
        {showVisuals ? (
        <div className="flex flex-wrap items-end gap-2">
          <ProjectSelect
            label="类型图标"
            ariaLabel="类型图标"
            className="w-auto"
            triggerClassName="h-7 rounded-chip bg-surface px-1.5"
            value={icon || NO_ICON}
            options={[
              { id: NO_ICON, label: '不设图标' },
              ...MATERIAL_TYPE_ICONS.map((option) => ({ id: option.value, label: option.label })),
            ]}
            onChange={(next) => setIcon(!next || next === NO_ICON ? '' : next)}
          />
          <ProjectSelect
            label="类型颜色"
            ariaLabel="类型颜色"
            className="w-auto"
            triggerClassName="h-7 rounded-chip bg-surface px-1.5"
            value={colorToken || DEFAULT_COLOR}
            options={[
              { id: DEFAULT_COLOR, label: '默认颜色' },
              ...MATERIAL_TYPE_COLOR_TOKENS.map((option) => ({ id: option.value, label: option.label })),
            ]}
            onChange={(next) => setColorToken(!next || next === DEFAULT_COLOR ? '' : next)}
          />
        </div>
      ) : null}
      <Button size="xs" disabled={saving || !label.trim()} onClick={() => void save()}>
          {saving ? '正在保存…' : saveLabel}
        </Button>
        <Button size="xs" variant="quiet" disabled={saving} onClick={onCancel}>取消类型</Button>
      </div>
      {error ? <p role="alert" className="text-meta text-red">{error}</p> : null}
    </div>
  );
}
