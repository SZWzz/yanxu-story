import { describe, expect, it } from 'vitest';

import type { MaterialLibraryItem } from '../../../services/storyMaterials';
import { materialProjectionRows } from './materialProjection';

function item(over: Partial<MaterialLibraryItem> = {}): MaterialLibraryItem {
  return {
    id: 'ent_race', kind: 'generic', type_id: 'mtype_race', type_label: '种族',
    base_kind: 'generic', name: '雾海族', summary: '海上人家', aliases: ['海族'],
    status: 'active', revision_id: 'rev_1', tags: [], highlight_order: null,
    display_fields: [], preference_revision_id: '', updated_at: '2026-10-05T00:00:00Z',
    ...over,
  };
}

describe('materialProjectionRows', () => {
  it('把投影行换成正典行：带别名与简介，缺的字段给空值', () => {
    const [row] = materialProjectionRows([item()], 'alpha');

    expect(row).toEqual({
      id: 'ent_race',
      project_id: 'alpha',
      kind: 'generic',
      name: '雾海族',
      summary: '海上人家',
      aliases: ['海族'],
      status: 'active',
      metadata: {},
      revision_id: 'rev_1',
      source_stamp: null,
      created_at: '',
      updated_at: '2026-10-05T00:00:00Z',
    });
  });

  it('保持服务端给的顺序，不自己重排', () => {
    const rows = materialProjectionRows(
      [item({ id: 'ent_b', name: '乙' }), item({ id: 'ent_a', name: '甲' })],
      'alpha',
    );

    expect(rows.map((row) => row.id)).toEqual(['ent_b', 'ent_a']);
  });
});
