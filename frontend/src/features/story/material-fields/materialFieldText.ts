/** 长文本在列表里怎么显示（AM16 收尾）：只给一行预览，作者点了才展开。 */

export const LONG_TEXT_PREVIEW_CHARS = 60;

export function fieldTextOf(value: unknown): string {
  if (value === null || value === undefined) return '';
  return typeof value === 'string' ? value : String(value);
}

export function fieldTextPreview(
  value: unknown,
  options: { valueType: string; expanded: boolean; previewChars?: number },
): { text: string; expandable: boolean } {
  const raw = fieldTextOf(value);
  if (raw.trim() === '') return { text: '（空）', expandable: false };
  // 只有长文本给预览/展开；别的类型原样显示（数字与单位由调用方另画）。
  if (options.valueType !== 'long_text') return { text: raw, expandable: false };
  const limit = options.previewChars ?? LONG_TEXT_PREVIEW_CHARS;
  if (options.expanded || raw.length <= limit) {
    return { text: raw, expandable: raw.length > limit };
  }
  return { text: `${raw.slice(0, limit)}…`, expandable: true };
}
