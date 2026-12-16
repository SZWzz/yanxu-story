import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { StoryEntityRow } from '../../../services/story';
import { MaterialListRow } from './MaterialListRow';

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

function renderRow(over: Partial<StoryEntityRow> = {}, props: Record<string, unknown> = {}) {
  const onOpen = vi.fn();
  const onEdit = vi.fn();
  const onOpenSource = vi.fn();
  const row = entity(over);
  render(
    <MaterialListRow
      entity={row}
      typeLabel="人物"
      treeKey={`entity:${row.id}`}
      groupId="character"
      tabIndex={0}
      onOpen={onOpen}
      onEdit={onEdit}
      onOpenSource={onOpenSource}
      {...props}
    />,
  );
  return { row, onOpen, onEdit, onOpenSource };
}

describe('MaterialListRow', () => {
  it('删除菜单项仅请求父级确认，不直接写入或打开资料', () => {
    const onDelete = vi.fn();
    const { row, onOpen, onEdit } = renderRow({}, { onDelete });
    fireEvent.click(screen.getByRole('button', { name: /更多操作/ }));
    fireEvent.click(screen.getByRole('menuitem', { name: '删除资料' }));
    expect(onDelete).toHaveBeenCalledExactlyOnceWith(row);
    expect(onOpen).not.toHaveBeenCalled();
    expect(onEdit).not.toHaveBeenCalled();
    expect(screen.queryByRole('menu')).toBeNull();
  });
  it('一行显示名字与中文类型名，打开时带上稳定实体 ID', () => {
    const { row, onOpen } = renderRow({ name: '青云宗', kind: 'organization' });

    const open = screen.getByRole('treeitem', { name: '青云宗' });
    expect(open.textContent).toContain('人物');
    fireEvent.click(open);
    expect(onOpen).toHaveBeenCalledWith(row.id);
  });

  it('简介为空时不占那一行，别名为空时也不占行', () => {
    renderRow({ summary: '', aliases: [] });

    expect(screen.getByTestId('material-row-meta').textContent).toBe('人物');
    expect(screen.queryByTestId('material-row-aliases')).toBeNull();
  });

  it('分组名与类型名相同时不重复，类型名不同时仍然保留', () => {
    renderRow({}, { groupLabel: '人物' });
    expect(screen.getByTestId('material-row-meta').textContent).toBe('灯塔守望者');

    cleanup();
    renderRow({}, { groupLabel: '人物', typeLabel: '种族' });
    expect(screen.getByTestId('material-row-meta').textContent).toBe('种族 · 灯塔守望者');
  });

  it('同名的组织与地点是两行，各开各的 ID，且各自的中文类型名可辨', () => {
    const onOpen = vi.fn();
    const organization = entity({ id: 'ent_org', kind: 'organization', name: '青云宗' });
    const place = entity({ id: 'ent_place', kind: 'place', name: '青云宗' });
    render(
      <>
        <MaterialListRow entity={organization} typeLabel="组织" treeKey="entity:ent_org" groupId="organization" tabIndex={0} onOpen={onOpen} onEdit={vi.fn()} />
        <MaterialListRow entity={place} typeLabel="地点" treeKey="entity:ent_place" groupId="place" tabIndex={0} onOpen={onOpen} onEdit={vi.fn()} />
      </>,
    );

    const rows = screen.getAllByRole('treeitem', { name: '青云宗' });
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('组织');
    expect(rows[1].textContent).toContain('地点');

    fireEvent.click(rows[0]);
    fireEvent.click(rows[1]);
    expect(onOpen.mock.calls).toEqual([['ent_org'], ['ent_place']]);
  });

  it('更多菜单是真的按钮，键盘打开后编辑与来源都可达', () => {
    const { row, onEdit, onOpenSource } = renderRow({ name: '青云宗', kind: 'organization' });

    const more = screen.getByRole('button', { name: '青云宗（人物）的更多操作' });
    expect(more.getAttribute('aria-haspopup')).toBe('menu');
    expect(more.getAttribute('aria-expanded')).toBe('false');

    fireEvent.click(more);
    expect(more.getAttribute('aria-expanded')).toBe('true');
    const menu = screen.getByRole('menu', { name: '青云宗（人物）的更多操作' });

    fireEvent.click(within(menu).getByRole('menuitem', { name: '编辑资料' }));
    expect(onEdit).toHaveBeenCalledWith(row.id);

    fireEvent.click(screen.getByRole('button', { name: '青云宗（人物）的更多操作' }));
    fireEvent.click(within(screen.getByRole('menu', { name: '青云宗（人物）的更多操作' }))
      .getByRole('menuitem', { name: '打开来源文档' }));
    expect(onOpenSource).toHaveBeenCalledWith(row);
  });

  it('没给来源处理器时不摆一个点不动的菜单项', () => {
    renderRow({ name: '青云宗' }, { onOpenSource: undefined });

    fireEvent.click(screen.getByRole('button', { name: '青云宗（人物）的更多操作' }));

    expect(screen.queryByRole('menuitem', { name: '打开来源文档' })).toBeNull();
    expect(screen.getByRole('menuitem', { name: '编辑资料' })).toBeTruthy();
  });

  it('行的身份绑在 data 属性上，详情/编辑都按 ID 走而不是按名字', () => {
    const { row } = renderRow({ id: 'ent_stable', name: '青云宗' });

    const li = screen.getByTestId('story-entity-row');
    expect(li.getAttribute('data-material-id')).toBe(row.id);
    expect(li.getAttribute('data-material-kind')).toBe('character');
  });
});

describe('MaterialListRow 重点标记（AM06）', () => {
  it('更多菜单可用 Escape 关闭并返回触发按钮，操作不打开资料', () => {
    const { onOpen } = renderRow();
    const trigger = screen.getByRole('button', { name: '顾宁（人物）的更多操作' });
    fireEvent.click(trigger);
    const menu = screen.getByRole('menu');
    fireEvent.keyDown(menu, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(document.activeElement).toBe(trigger);
    expect(onOpen).not.toHaveBeenCalled();
  });

  it('是重点时只留一个标记，不是重点时不摆标记', () => {
    renderRow({ name: '顾宁' }, { highlighted: true });
    expect(screen.getByTestId('material-row-highlight').textContent).toBe('重点');

    cleanup();
    renderRow({ name: '王七' });
    expect(screen.queryByTestId('material-row-highlight')).toBeNull();
  });

  it('菜单里的「设为重点/取消重点」按当前状态给，并按实体 ID 回调', () => {
    const onToggleHighlight = vi.fn();
    const { row } = renderRow({ name: '顾宁' }, { highlighted: false, onToggleHighlight });

    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '设为重点' }));
    expect(onToggleHighlight).toHaveBeenCalledWith(row.id);

    cleanup();
    renderRow({ name: '顾宁' }, { highlighted: true, onToggleHighlight });
    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '取消重点' }));
    expect(onToggleHighlight).toHaveBeenCalledTimes(2);
  });

  it('调用方没给重点动作时菜单里不摆一个点不动的项', () => {
    renderRow({ name: '顾宁' });

    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));

    expect(screen.queryByRole('menuitem', { name: '设为重点' })).toBeNull();
  });
});

describe('MaterialListRow 标签（AM06）', () => {
  it('标签最多露三个，多出来的用 +N；没有标签不占那一行', () => {
    renderRow({ name: '顾宁' }, { tags: ['主线', '支线'] });
    expect(screen.getByTestId('material-row-tags').textContent).toBe('主线 · 支线');

    cleanup();
    renderRow({ name: '顾宁' }, { tags: ['一', '二', '三', '四', '五'] });
    expect(screen.getByTestId('material-row-tags').textContent).toBe('一 · 二 · 三 +2');

    cleanup();
    renderRow({ name: '顾宁' }, { tags: [] });
    expect(screen.queryByTestId('material-row-tags')).toBeNull();
  });

  it('编辑标签以顿号/逗号切分，去空白后交出结果', () => {
    const onEditTags = vi.fn();
    const { row } = renderRow({ name: '顾宁' }, { tags: ['主线'], onEditTags });

    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '编辑标签' }));
    fireEvent.change(screen.getByLabelText('顾宁的标签'), { target: { value: ' 主线 、支线, 主线 ' } });
    fireEvent.click(screen.getByRole('button', { name: '保存标签' }));

    expect(onEditTags).toHaveBeenCalledWith(row.id, ['主线', '支线', '主线']);
    expect(screen.queryByTestId('material-tag-editor')).toBeNull();
  });

  it('取消标签不动任何东西', () => {
    const onEditTags = vi.fn();
    renderRow({ name: '顾宁' }, { tags: ['主线'], onEditTags });

    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '编辑标签' }));
    fireEvent.click(screen.getByRole('button', { name: '取消标签' }));

    expect(onEditTags).not.toHaveBeenCalled();
    expect(screen.queryByTestId('material-tag-editor')).toBeNull();
  });
});


describe('MaterialListRow 的扩展属性显示行（AM16 收尾）', () => {
  it('按调用方给的顺序显示「标签：值」', () => {
    renderRow({}, {
      displayEntries: [
        { fieldId: 'mfield_1', label: '灵根', value: '天风雷' },
        { fieldId: 'mfield_2', label: '出身', value: '青云宗' },
      ],
    });

    expect(screen.getByTestId('material-row-display').textContent).toBe('灵根：天风雷 · 出身：青云宗');
  });

  it('一条扩展属性值都没有就不占行', () => {
    renderRow();

    expect(screen.queryByTestId('material-row-display')).toBeNull();
  });
});


describe('MaterialListRow 的复制入口（AM20）', () => {
  it('菜单里有「复制资料」，点了把这一条的 id 交出去', () => {
    const onCopy = vi.fn();
    renderRow({}, { onCopy });

    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '复制资料' }));

    expect(onCopy).toHaveBeenCalledWith('ent_1');
  });

  it('没人要复制时菜单里不出现这一项', () => {
    renderRow();

    fireEvent.click(screen.getByRole('button', { name: '顾宁（人物）的更多操作' }));

    expect(screen.queryByRole('menuitem', { name: '复制资料' })).toBeNull();
  });
});


describe('MaterialListRow 的类型图标与颜色（AM15 收尾）', () => {
  it('给了图标就画出来，并把颜色令牌挂成 data 属性', () => {
    renderRow({}, { typeIcon: 'star', typeColorToken: 'accent' });

    const icon = document.querySelector('[data-material-icon="star"]');
    expect(icon).toBeTruthy();
    expect(icon?.getAttribute('data-material-color')).toBe('accent');
  });

  it('表外的图标值不画（不猜符号）', () => {
    renderRow({}, { typeIcon: 'dragon', typeColorToken: 'ultraviolet' });

    expect(document.querySelector('[data-material-icon]')).toBeNull();
  });
});
