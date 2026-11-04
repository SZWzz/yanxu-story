import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { StoryEntityRow } from '../../../services/story';
import { materialGroups, MaterialLibrary } from './MaterialLibrary';

function entity(over: Partial<StoryEntityRow> = {}): StoryEntityRow {
  return {
    id: 'ent_1',
    project_id: 'alpha',
    kind: 'character',
    name: '顾宁',
    summary: '灯塔守望者',
    aliases: [],
    status: 'active',
    metadata: {},
    revision_id: 'rev_1',
    source_stamp: null,
    created_at: '',
    updated_at: '',
    ...over,
  };
}

function renderLibrary(entities: StoryEntityRow[], over: Record<string, unknown> = {}) {
  const onOpen = vi.fn();
  const onEdit = vi.fn();
  const onToggleGroup = vi.fn();
  const onLoadMore = vi.fn(async () => 0);
  const utils = render(
    <MaterialLibrary
      entities={entities}
      selectedEntityId={null}
      collapsedGroups={[]}
      onToggleGroup={onToggleGroup}
      treeRef={{ current: null }}
      onTreeKeyDown={vi.fn()}
      onTreeFocus={vi.fn()}
      tabIndexFor={() => 0}
      emptyText="还没有资料"
      start={0}
      hasMore={false}
      loading={false}
      onPageStartChange={vi.fn()}
      onLoadMore={onLoadMore}
      onOpen={onOpen}
      onEdit={onEdit}
      {...over}
    />,
  );
  return { ...utils, onOpen, onEdit, onToggleGroup, onLoadMore };
}

describe('materialGroups 展示分组', () => {
  it('把 location 并进地点组、item 并进物件组，行仍保留原 kind', () => {
    const place = entity({ id: 'ent_place', kind: 'place', name: '雾港' });
    const location = entity({ id: 'ent_loc', kind: 'location', name: '旧灯塔' });
    const object = entity({ id: 'ent_obj', kind: 'object', name: '铜钥匙' });
    const item = entity({ id: 'ent_item', kind: 'item', name: '旧钥匙' });

    const groups = materialGroups([place, location, object, item]);

    expect(groups.map((group) => group.id)).toEqual(['place', 'object']);
    expect(groups.map((group) => group.label)).toEqual(['地点', '物件']);
    expect(groups[0].rows.map((row) => [row.id, row.kind])).toEqual([
      ['ent_place', 'place'],
      ['ent_loc', 'location'],
    ]);
    expect(groups[1].rows.map((row) => [row.id, row.kind])).toEqual([
      ['ent_obj', 'object'],
      ['ent_item', 'item'],
    ]);
  });

  it('按固定顺序排列预设分组，自定义类型追加在后面', () => {
    const rows = [
      entity({ id: 'e_term', kind: 'term', name: '灵气' }),
      entity({ id: 'e_custom', kind: 'race', name: '龙族' }),
      entity({ id: 'e_char', kind: 'character', name: '顾宁' }),
      entity({ id: 'e_world', kind: 'world', name: '潮汐世界' }),
    ];

    expect(materialGroups(rows, new Map([['race', '种族']]))).toEqual([
      { id: 'character', label: '人物', rows: [rows[2]] },
      { id: 'world', label: '世界设定', rows: [rows[3]] },
      { id: 'term', label: '术语', rows: [rows[0]] },
      { id: 'race', label: '种族', rows: [rows[1]] },
    ]);
  });
});

describe('MaterialLibrary 列表', () => {
  it('常查资料可在列表直接设为重点，无需打开更多菜单', () => {
    const onToggleHighlight = vi.fn();
    renderLibrary([entity()], { onToggleHighlight, highlights: [] });
    const star = screen.getByRole('button', { name: '将顾宁设为重点' });
    expect(star.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(star);
    expect(onToggleHighlight).toHaveBeenCalledExactlyOnceWith('ent_1');
    expect(screen.queryByRole('menu')).toBeNull();
  });
  it('按展示分组渲染中文组名与条数，行带原 kind 与实体 ID', () => {
    const place = entity({ id: 'ent_place', kind: 'place', name: '雾港' });
    const location = entity({ id: 'ent_loc', kind: 'location', name: '旧灯塔' });
    renderLibrary([place, location]);

    const tree = screen.getByRole('tree', { name: '资料库列表' });
    const header = within(tree).getByRole('treeitem', { name: /地点/ });
    expect(header.textContent).toContain('2');
    expect(header.getAttribute('aria-expanded')).toBe('true');

    expect(within(tree).getByRole('treeitem', { name: '雾港' })).toBeTruthy();
    expect(within(tree).getByRole('treeitem', { name: '旧灯塔' })).toBeTruthy();

    const rows = screen.getAllByTestId('story-entity-row');
    expect(rows.map((row) => row.getAttribute('data-material-id'))).toEqual(['ent_place', 'ent_loc']);
    expect(rows.map((row) => row.getAttribute('data-material-kind'))).toEqual(['place', 'location']);
  });

  it('折叠的分组不渲染行，点分组头把该组的折叠请求交给调用方', () => {
    const { onToggleGroup } = renderLibrary([entity({ id: 'ent_1', name: '顾宁' })], { collapsedGroups: ['character'] });

    expect(screen.queryByRole('treeitem', { name: '顾宁' })).toBeNull();
    const header = screen.getByRole('treeitem', { name: /人物/ });
    expect(header.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(header);
    expect(onToggleGroup).toHaveBeenCalledWith('character');
  });

  it('沿用现有分页：还有后续时给出「加载更多设定」并回调', async () => {
    const { onLoadMore } = renderLibrary([entity({ name: '顾宁' })], { hasMore: true });

    expect(screen.getByText(/显示 1–1 条/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '加载更多设定' }));

    await waitFor(() => expect(onLoadMore).toHaveBeenCalledTimes(1));
  });

  it('没有资料时给出空态，不渲染分页', () => {
    renderLibrary([], { hasMore: false });

    expect(screen.getByText('还没有资料')).toBeTruthy();
    expect(screen.queryByRole('navigation', { name: '设定分页' })).toBeNull();
  });

  it('读取失败单独显示，不清掉已经读到的行', () => {
    renderLibrary([entity({ name: '顾宁' })], { error: '网络不可达' });

    expect(screen.getByRole('alert').textContent).toContain('网络不可达');
    expect(screen.getByRole('treeitem', { name: '顾宁' })).toBeTruthy();
  });
});

describe('MaterialLibrary 重点卡片（AM06）', () => {
  it('重点卡片画在列表上方，普通列表仍是同一份 total', () => {
    const highlight = {
      id: 'ent_h', kind: 'character', type_id: 'builtin:character', type_label: '人物',
      base_kind: 'character', name: '顾宁', summary: '守望者', aliases: [], status: 'active',
      revision_id: 'rev_h', tags: ['主线'], highlight_order: 0, display_fields: [],
      preference_revision_id: 'mpref_h', updated_at: '',
    };
    renderLibrary([entity({ id: 'ent_h', name: '顾宁' })], {
      highlights: [highlight],
      highlightedIds: new Set(['ent_h']),
      onToggleHighlight: vi.fn(),
      onLoadMoreHighlights: vi.fn(),
    });

    const cards = screen.getByTestId('material-highlights');
    const tree = screen.getByRole('tree', { name: '资料库列表' });
    // 卡片在列表之前（DOM 顺序），且普通列表里的那一行只带一个“重点”标记。
    expect(cards.compareDocumentPosition(tree) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByTestId('material-highlight-card')).toHaveLength(1);
    expect(screen.getByTestId('material-row-highlight')).toBeTruthy();
    expect(screen.getByText(/显示 1–1 条/)).toBeTruthy();
  });
});


describe('AM15 类型筛选与自定义类型分组', () => {
  const types = [
    { id: 'builtin:character', label: '人物', base_kind: 'character', active: true, revision_id: 'r1', sort_order: 1, icon: null, color_token: null, is_builtin: true },
    { id: 'mtype_race', label: '种族', base_kind: 'organization', active: true, revision_id: 'r2', sort_order: 2, icon: null, color_token: null, is_builtin: false },
    { id: 'mtype_old', label: '旧设定', base_kind: 'generic', active: false, revision_id: 'r3', sort_order: 3, icon: null, color_token: null, is_builtin: false },
  ];

  it('筛选控件列出服务端目录（含已停用标注），选中项报回调用方', () => {
    const onTypeFilterChange = vi.fn();
    const view = renderLibrary([entity()], { typeOptions: types, typeFilter: null, onTypeFilterChange });

    const select = screen.getByRole('button', { name: /按类型筛选/ });
    fireEvent.click(select);
    expect(screen.getByRole('option', { name: '全部类型' })).toBeTruthy();
    expect(screen.getByRole('option', { name: '人物' })).toBeTruthy();
    expect(screen.getByRole('option', { name: '种族' })).toBeTruthy();
    expect(screen.getByRole('option', { name: '旧设定（已停用）' })).toBeTruthy();

    fireEvent.click(screen.getByRole('option', { name: '种族' }));
    expect(onTypeFilterChange).toHaveBeenCalledWith('mtype_race');

    view.unmount();
    renderLibrary([entity()], { typeOptions: types, typeFilter: 'mtype_race', onTypeFilterChange });
    fireEvent.click(screen.getByRole('button', { name: /按类型筛选/ }));
    fireEvent.click(screen.getByRole('option', { name: '全部类型' }));
    expect(onTypeFilterChange).toHaveBeenLastCalledWith(null);
  });

  it('选了类型就只留那个类型的行；自定义条目按作者类型名单独成组', () => {
    const preset = entity({ id: 'ent_char', kind: 'character', name: '顾宁' });
    const race = entity({ id: 'ent_race', kind: 'organization', name: '雾海族' });
    const other = entity({ id: 'ent_org', kind: 'organization', name: '无类型商会' });
    const entityTypes = new Map([
      ['ent_char', { typeId: 'builtin:character', label: '人物' }],
      ['ent_race', { typeId: 'mtype_race', label: '种族' }],
      ['ent_org', { typeId: 'builtin:organization', label: '组织' }],
    ]);

    const all = renderLibrary([preset, race, other], { typeOptions: types, entityTypes });
    // 没筛选：三个都在，自定义那条落在自己的组里。
    expect(screen.getByRole('treeitem', { name: '顾宁' })).toBeTruthy();
    expect(screen.getByRole('treeitem', { name: '雾海族' })).toBeTruthy();
    const raceGroup = all.container.querySelector('[data-material-group="mtype_race"]');
    expect(raceGroup?.textContent).toContain('种族');
    expect(raceGroup?.textContent).toContain('雾海族');

    all.unmount();
    renderLibrary([preset, race, other], { typeOptions: types, entityTypes, typeFilter: 'mtype_race' });
    expect(screen.getByRole('treeitem', { name: '雾海族' })).toBeTruthy();
    expect(screen.queryByRole('treeitem', { name: '顾宁' })).toBeNull();
    expect(screen.queryByRole('treeitem', { name: '无类型商会' })).toBeNull();
  });

  it('没有类型目录就不摆筛选控件', () => {
    renderLibrary([entity()]);

    expect(screen.queryByLabelText('按类型筛选')).toBeNull();
  });
});
