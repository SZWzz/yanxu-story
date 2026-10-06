/**
 * 扩展属性编辑的草稿规则（AM16）。
 *
 * 三条与后端同源的判断，放在纯函数里，让表单和测试用同一份规则：
 * **空与零不同**（`''` 是空、`'0'` 是值）、**数字规则由服务端说了算但先在本地挡住明显非法**
 * （指数写法直接算非法）、**字段身份是 ID**（草稿按 field_id 存，不按名字）。
 */

export type NumberDraft =
  | { kind: 'valid'; value: string }
  | { kind: 'empty' }
  | { kind: 'invalid'; detail: string };

const EXPONENT = /[eE]/;
const DECIMAL = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/;

export function numberDraftToValue(text: string): NumberDraft {
  const clean = String(text ?? '').trim();
  if (clean === '') return { kind: 'empty' };
  if (EXPONENT.test(clean)) return { kind: 'invalid', detail: '不要用指数写法' };
  if (!DECIMAL.test(clean)) return { kind: 'invalid', detail: '这不是一个十进制数字' };
  return { kind: 'valid', value: clean };
}

export type FieldValueDraft = string;

export interface FieldValuePayload {
  field_id: string;
  value: string | null;
}

/** 文本类：空串 = 清除值（绑定保留）。 */
export function textDraftToValue(text: FieldValueDraft): string | null {
  const clean = String(text ?? '').trim();
  return clean === '' ? null : clean;
}

/** 数值类：走 `numberDraftToValue`；非法与空分别有明确结果。 */
export function valueForField(valueType: string, draft: FieldValueDraft): FieldValuePayload['value'] | NumberDraft {
  if (valueType === 'number') return numberDraftToValue(draft);
  return textDraftToValue(draft);
}

/** 只提交**改过的**字段：缺键在后端表示“保留原值”。 */
export function changedFieldValues(
  drafts: Readonly<Record<string, FieldValueDraft>>,
  baseline: Readonly<Record<string, FieldValueDraft>>,
  valueTypes: Readonly<Record<string, string>>,
): Record<string, string | null> {
  const payload: Record<string, string | null> = {};
  for (const [fieldId, draft] of Object.entries(drafts)) {
    if ((baseline[fieldId] ?? '') === draft) continue;
    const resolved = valueForField(valueTypes[fieldId] ?? 'text', draft);
    // 注意 `typeof null === 'object'`：文本清空返回的就是 null，不能走这一支。
    if (resolved !== null && typeof resolved === 'object') {
      if (resolved.kind === 'valid') payload[fieldId] = resolved.value;
      else if (resolved.kind === 'empty') payload[fieldId] = null;
      continue; // invalid 由调用方拦下，不进 payload
    }
    payload[fieldId] = resolved;
  }
  return payload;
}

export function invalidFieldDrafts(
  drafts: Readonly<Record<string, FieldValueDraft>>,
  valueTypes: Readonly<Record<string, string>>,
): string[] {
  const invalid: string[] = [];
  for (const [fieldId, draft] of Object.entries(drafts)) {
    if ((valueTypes[fieldId] ?? 'text') !== 'number') continue;
    const resolved = numberDraftToValue(draft);
    if (resolved.kind === 'invalid') invalid.push(fieldId);
  }
  return invalid;
}

/** 后端返回的值 → 草稿文本（读进来就能编辑）。 */
export function draftFromValues(values: Readonly<Record<string, unknown>>): Record<string, FieldValueDraft> {
  return Object.fromEntries(
    Object.entries(values).map(([fieldId, value]) => [
      fieldId,
      value === null || value === undefined ? '' : String(value),
    ]),
  );
}
