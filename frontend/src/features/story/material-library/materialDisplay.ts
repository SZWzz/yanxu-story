import type { MaterialLibraryItem } from '../../../services/storyMaterials';

/**
 * 列表行里那一条扩展属性值（AM16 界面收尾）。
 *
 * 顺序取作者自己勾的 `display_fields`（不是对象键顺序）；标签取整页共用的
 * `display_field_labels`，缺标签时退回字段 id —— 宁可显示 id，也不假装没有这一项。
 */
export interface MaterialDisplayEntry {
  fieldId: string;
  label: string;
  value: string;
}

function readableValue(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === 'string') return value.trim() === '' ? null : value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) {
    const parts = value.map((item) => readableValue(item)).filter((part): part is string => part !== null);
    return parts.length ? parts.join('、') : null;
  }
  return null;
}

export function materialDisplayEntries(
  item: Pick<MaterialLibraryItem, 'display_fields' | 'display_values'>,
  labels: ReadonlyMap<string, string>,
): MaterialDisplayEntry[] {
  const values = item.display_values ?? {};
  const entries: MaterialDisplayEntry[] = [];
  for (const fieldId of item.display_fields) {
    const value = readableValue(values[fieldId]);
    if (value === null) continue;
    entries.push({ fieldId, label: labels.get(fieldId) ?? fieldId, value });
  }
  return entries;
}
