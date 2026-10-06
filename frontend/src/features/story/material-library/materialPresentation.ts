import { getEntityPresentationPolicy, type EntityDetailSections } from '../entity-presentation-policy';

/** 阅读态里一段已填文本的折叠阈值：超过就只显示开头，作者点“展开”再看全文。 */
export const MATERIAL_READ_EXPAND_LIMIT = 200;

/** 只要求字段定义里真的存在 label/id —— 六类共用定义和人物定义都能传进来。 */
export interface PresentableField {
  id: string;
  label: string;
}

/** 阅读态要显示的一行：字段 ID（不是下标）、作者可读标签、完整值。 */
export interface PresentedField {
  id: string;
  label: string;
  text: string;
}

export function presentFilledFields(
  fields: readonly PresentableField[],
  profile: object | null | undefined,
): PresentedField[] {
  const values = (profile ?? {}) as Record<string, unknown>;
  const presented: PresentedField[] = [];
  for (const field of fields) {
    const raw = values[field.id];
    if (typeof raw !== 'string') continue;
    const text = raw.trim();
    if (text === '') continue;
    presented.push({ id: field.id, label: field.label, text });
  }
  return presented;
}

export function profileTextNeedsExpansion(text: string): boolean {
  return text.length > MATERIAL_READ_EXPAND_LIMIT;
}

export function detailSections(kind: string): EntityDetailSections {
  return getEntityPresentationPolicy(kind).sections;
}
