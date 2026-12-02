import { describe, expect, it } from 'vitest';
import { reasoningOptionLabel } from './reasoningLabels';

describe('reasoning display labels', () => {
  it('翻译已知档位而不改写协议值', () => {
    const options = [{ value: 'none', label: 'none' }, { value: 'low', label: 'Low' }, { value: 'xhigh' }];
    expect(options.map(reasoningOptionLabel)).toEqual(['关闭', '低', '极高']);
    expect(options.map(option => option.value)).toEqual(['none', 'low', 'xhigh']);
  });
  it('保留服务商自定义说明和未知能力值', () => {
    expect(reasoningOptionLabel({ value: 'high', label: '深入推敲' })).toBe('深入推敲');
    expect(reasoningOptionLabel({ value: 'vendor-mode' })).toBe('vendor-mode');
  });
});
