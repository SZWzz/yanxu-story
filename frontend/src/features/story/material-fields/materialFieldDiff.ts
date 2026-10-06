import type { MaterialFieldDefinition } from '../../../services/storyMaterials';

/**
 * “编辑期间服务端变了”的显式比较（AM16 收尾最后一项）。
 *
 * 只列**真的变了**的东西：没变的、没填的都不列；标签用作者看得懂的名字。
 */
export interface MaterialValueChange {
  fieldId: string;
  label: string;
  before: string;
  after: string;
}

export interface MaterialDefinitionChange {
  fieldId: string;
  label: string;
  changes: string[];
}

function asText(value: unknown): string {
  if (value === null || value === undefined) return '';
  return typeof value === 'string' ? value : String(value);
}

function shown(value: string): string {
  return value === '' ? '（空）' : value;
}

export function materialValueDiff(
  before: Record<string, unknown>,
  after: Record<string, unknown>,
  labels: ReadonlyMap<string, string>,
): MaterialValueChange[] {
  const changes: MaterialValueChange[] = [];
  const ids = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort();
  for (const fieldId of ids) {
    const left = asText(before[fieldId]);
    const right = asText(after[fieldId]);
    if (left === right) continue;
    changes.push({
      fieldId,
      label: labels.get(fieldId) ?? fieldId,
      before: shown(left),
      after: shown(right),
    });
  }
  return changes;
}

export function materialDefinitionDiff(
  before: readonly MaterialFieldDefinition[],
  after: readonly MaterialFieldDefinition[],
): MaterialDefinitionChange[] {
  const afterById = new Map(after.map((row) => [row.id, row]));
  const beforeById = new Map(before.map((row) => [row.id, row]));
  const changes: MaterialDefinitionChange[] = [];
  for (const row of before) {
    const next = afterById.get(row.id);
    if (!next) {
      changes.push({
        fieldId: row.id,
        label: row.label,
        changes: ['这个字段已经不在这条资料的目录里'],
      });
      continue;
    }
    const parts: string[] = [];
    if (next.label !== row.label) parts.push(`改名：${row.label} → ${next.label}`);
    if (next.value_type !== row.value_type) {
      parts.push(`值类型：${row.value_type} → ${next.value_type}`);
    }
    if (row.active && !next.active) parts.push('已停用');
    if (!row.active && next.active) parts.push('重新启用');
    if (JSON.stringify(next.config ?? {}) !== JSON.stringify(row.config ?? {})) {
      parts.push('配置变了');
    }
    if (parts.length) {
      changes.push({ fieldId: row.id, label: next.label, changes: parts });
    }
  }
  for (const row of after) {
    if (!beforeById.has(row.id)) {
      changes.push({
        fieldId: row.id,
        label: row.label,
        changes: ['目录里新增了这个字段'],
      });
    }
  }
  return changes;
}
