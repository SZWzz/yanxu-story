import { describe, expect, it } from 'vitest';

import {
  MATERIAL_READ_EXPAND_LIMIT,
  detailSections,
  presentFilledFields,
  profileTextNeedsExpansion,
} from './materialPresentation';

describe('material presentation', () => {
  it('投影只保留真的填过的字段（AM01：空字段隐藏）', () => {
    expect(presentFilledFields(
      [{ id: 'environment', label: '环境' }],
      { environment: '', features: '石桥' },
    )).toEqual([]);
  });

  it('按定义顺序给出稳定 ID、标签与完整值', () => {
    const fields = [
      { id: 'environment', label: '环境' },
      { id: 'access_limits', label: '进入限制' },
      { id: 'notable_features', label: '显著特征' },
    ];

    expect(presentFilledFields(fields, {
      notable_features: '  退潮石阶  ',
      environment: '常年海雾',
      access_limits: '',
    })).toEqual([
      { id: 'environment', label: '环境', text: '常年海雾' },
      { id: 'notable_features', label: '显著特征', text: '退潮石阶' },
    ]);
  });

  it('忽略非字符串、纯空白与缺失的资料', () => {
    expect(presentFilledFields([{ id: 'x', label: 'X' }], { x: '   ' })).toEqual([]);
    expect(presentFilledFields([{ id: 'x', label: 'X' }], { x: 7 })).toEqual([]);
    expect(presentFilledFields([{ id: 'x', label: 'X' }], null)).toEqual([]);
    expect(presentFilledFields([{ id: 'x', label: 'X' }], undefined)).toEqual([]);
  });

  it('只有超过阅读态阈值的长文本才需要展开', () => {
    expect(profileTextNeedsExpansion('短')).toBe(false);
    expect(profileTextNeedsExpansion('长'.repeat(MATERIAL_READ_EXPAND_LIMIT))).toBe(false);
    expect(profileTextNeedsExpansion('长'.repeat(MATERIAL_READ_EXPAND_LIMIT + 1))).toBe(true);
  });

  it('详情分区复用现有展示策略，而不是另写一份 kind 表', () => {
    expect(detailSections('world_rule').cognitions).toBe(false);
    expect(detailSections('place').cognitions).toBe(true);
    expect(detailSections('location')).toEqual(detailSections('place'));
    expect(detailSections('item')).toEqual(detailSections('object'));
    expect(detailSections('not-a-kind')).toEqual(detailSections('fact'));
  });
});
