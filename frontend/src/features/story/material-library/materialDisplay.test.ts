import { describe, expect, it } from 'vitest';

import type { MaterialLibraryItem } from '../../../services/storyMaterials';
import { materialDisplayEntries } from './materialDisplay';

function item(over: Partial<MaterialLibraryItem> = {}): MaterialLibraryItem {
  return {
    id: 'ent_1', kind: 'character', type_id: 'builtin:character', type_label: '人物',
    base_kind: 'character', name: '顾宁', summary: '灯塔守望者', aliases: [], status: 'active',
    revision_id: 'rev_1', tags: [], highlight_order: null, display_fields: [],
    preference_revision_id: 'mpref_1', updated_at: '',
    ...over,
  };
}

const labels = new Map([['mfield_1', '灵根'], ['mfield_2', '出身']]);

describe('materialDisplayEntries', () => {
  it('顺序按作者勾的 display_fields，不按对象键顺序', () => {
    const entries = materialDisplayEntries(
      item({
        display_fields: ['mfield_2', 'mfield_1'],
        display_values: { mfield_1: '天风雷', mfield_2: '青云宗' },
      }),
      labels,
    );

    expect(entries.map((entry) => `${entry.label}：${entry.value}`)).toEqual([
      '出身：青云宗',
      '灵根：天风雷',
    ]);
  });

  it('没填、空串、非标量都不占一行，数字与布尔照实显示', () => {
    const entries = materialDisplayEntries(
      item({
        display_fields: ['mfield_1', 'mfield_2', 'mfield_3', 'mfield_4'],
        display_values: {
          mfield_1: '   ',
          mfield_2: null,
          mfield_3: 7,
          mfield_4: { nested: true },
        },
      }),
      labels,
    );

    expect(entries).toEqual([{ fieldId: 'mfield_3', label: 'mfield_3', value: '7' }]);
  });

  it('缺标签时退回字段 id，多值用顿号连起来', () => {
    const entries = materialDisplayEntries(
      item({ display_fields: ['mfield_9'], display_values: { mfield_9: ['甲', '乙'] } }),
      labels,
    );

    expect(entries).toEqual([{ fieldId: 'mfield_9', label: 'mfield_9', value: '甲、乙' }]);
  });

  it('没有勾选字段或没有值就是空数组', () => {
    expect(materialDisplayEntries(item(), labels)).toEqual([]);
    expect(materialDisplayEntries(item({ display_fields: ['mfield_1'] }), labels)).toEqual([]);
  });
});
