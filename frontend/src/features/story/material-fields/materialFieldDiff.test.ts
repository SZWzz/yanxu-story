import { describe, expect, it } from 'vitest';

import type { MaterialFieldDefinition } from '../../../services/storyMaterials';
import { materialDefinitionDiff, materialValueDiff } from './materialFieldDiff';

function definition(over: Partial<MaterialFieldDefinition> = {}): MaterialFieldDefinition {
  return {
    id: 'mfield_1', type_key: 'builtin:place', owner_entity_id: null, label: '交通',
    value_type: 'text', config: {}, active: true, sort_order: 1, revision_id: 'frev_1',
    is_private: false, ...over,
  } as MaterialFieldDefinition;
}

describe('materialValueDiff', () => {
  it('只列真的变了的字段，标签用作者看得懂的名字', () => {
    const changes = materialValueDiff(
      { mfield_1: '渡船', mfield_2: '旧', mfield_3: '没动' },
      { mfield_1: '渡口', mfield_2: '新', mfield_3: '没动' },
      new Map([['mfield_1', '交通'], ['mfield_2', '气候']]),
    );

    expect(changes).toEqual([
      { fieldId: 'mfield_1', label: '交通', before: '渡船', after: '渡口' },
      { fieldId: 'mfield_2', label: '气候', before: '旧', after: '新' },
    ]);
  });

  it('空值与 0 分得清，缺标签时退回字段 id', () => {
    const changes = materialValueDiff(
      { mfield_1: null, mfield_2: 0 },
      { mfield_1: '天风雷', mfield_2: '0' },
      new Map(),
    );

    expect(changes).toEqual([
      { fieldId: 'mfield_1', label: 'mfield_1', before: '（空）', after: '天风雷' },
    ]);
  });
});

describe('materialDefinitionDiff', () => {
  it('改名/改类型/停用/新增/移除各说一句', () => {
    const changes = materialDefinitionDiff(
      [definition(), definition({ id: 'mfield_2', label: '气候' }), definition({ id: 'mfield_3', label: '旧字段' })],
      [
        definition({ label: '交通（新）', revision_id: 'frev_2' }),
        definition({ id: 'mfield_2', label: '气候', value_type: 'number' }),
        definition({ id: 'mfield_4', label: '新字段' }),
      ],
    );

    expect(changes).toEqual([
      { fieldId: 'mfield_1', label: '交通（新）', changes: ['改名：交通 → 交通（新）'] },
      { fieldId: 'mfield_2', label: '气候', changes: ['值类型：text → number'] },
      { fieldId: 'mfield_3', label: '旧字段', changes: ['这个字段已经不在这条资料的目录里'] },
      { fieldId: 'mfield_4', label: '新字段', changes: ['目录里新增了这个字段'] },
    ]);
  });

  it('停用与配置变化也列出来', () => {
    const changes = materialDefinitionDiff(
      [definition({ config: { unit: '公里' } })],
      [definition({ active: false, config: { unit: '里' }, revision_id: 'frev_2' })],
    );

    expect(changes[0]?.changes).toEqual(['已停用', '配置变了']);
  });
});
