import { describe, expect, it } from 'vitest';

import { LONG_TEXT_PREVIEW_CHARS, fieldTextOf, fieldTextPreview } from './materialFieldText';

const long = '一'.repeat(LONG_TEXT_PREVIEW_CHARS + 20);

describe('materialFieldText', () => {
  it('空值说“（空）”，不是空字符串', () => {
    expect(fieldTextPreview(null, { valueType: 'text', expanded: false }).text).toBe('（空）');
    expect(fieldTextPreview('   ', { valueType: 'text', expanded: false }).text).toBe('（空）');
  });

  it('普通字段原样显示，不给展开', () => {
    const preview = fieldTextPreview('渡船', { valueType: 'text', expanded: false });

    expect(preview).toEqual({ text: '渡船', expandable: false });
  });

  it('长文本默认截断成一行预览，并说明可以展开', () => {
    const preview = fieldTextPreview(long, { valueType: 'long_text', expanded: false });

    expect(preview.text).toBe(`${'一'.repeat(LONG_TEXT_PREVIEW_CHARS)}…`);
    expect(preview.expandable).toBe(true);
  });

  it('展开后原文全给，还能再收起', () => {
    const preview = fieldTextPreview(long, { valueType: 'long_text', expanded: true });

    expect(preview.text).toBe(long);
    expect(preview.expandable).toBe(true);
  });

  it('短的长文本既不全截也不摆展开按钮', () => {
    expect(fieldTextPreview('很短', { valueType: 'long_text', expanded: false })).toEqual({
      text: '很短',
      expandable: false,
    });
  });

  it('数字与布尔也照实显示', () => {
    expect(fieldTextOf(0)).toBe('0');
    expect(fieldTextOf(false)).toBe('false');
  });
});
