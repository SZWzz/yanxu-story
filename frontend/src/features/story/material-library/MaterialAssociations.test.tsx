import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { MaterialAssociations, relationshipHeading } from './MaterialAssociations';

describe('MaterialAssociations', () => {
  it('没有时点就说“已登记关系”，有时点才说“此时的关系”', () => {
    expect(relationshipHeading(null)).toBe('已登记关系');
    expect(relationshipHeading(undefined)).toBe('已登记关系');
    expect(relationshipHeading('pos1')).toBe('此时的关系');
  });

  it('同名对端按稳定 ID 打开，不按名字认领', () => {
    const onOpenEntity = vi.fn();
    const namesById = new Map([['ent_org', '青云宗'], ['ent_place', '青云宗']]);
    render(
      <MaterialAssociations
        relationships={[
          { id: 'rel_1', counterpartId: 'ent_org', label: '宗主' },
          { id: 'rel_2', counterpartId: 'ent_place', label: '所在地' },
        ]}
        namesById={namesById}
        onOpenEntity={onOpenEntity}
      />,
    );

    // 两行同名，但各自带自己的 ID。
    const rows = screen.getAllByTestId('material-association-row');
    expect(rows).toHaveLength(2);
    fireEvent.click(screen.getAllByRole('button', { name: '打开青云宗' })[1]);
    expect(onOpenEntity).toHaveBeenCalledWith('ent_place');
  });

  it('对端名字读不到就照实说，不编一个名字出来', () => {
    render(
      <MaterialAssociations
        relationships={[{ id: 'rel_1', counterpartId: 'ent_ghost', label: '成员' }]}
        namesById={new Map()}
        onOpenEntity={vi.fn()}
      />,
    );

    expect(screen.getByRole('button', { name: '打开ent_ghost' })).toBeTruthy();
    expect(screen.getByRole('status').textContent).toContain('1 条关联的对端暂时读不到名字');
  });

  it('空关联说清楚按 ID 维护；世界那一面才出现归属规则', () => {
    render(
      <MaterialAssociations
        relationships={[]}
        namesById={new Map()}
        onOpenEntity={vi.fn()}
        onManageRelationships={vi.fn()}
      />,
    );
    expect(screen.getByText(/还没有登记关联/)).toBeTruthy();
    expect(screen.queryByTestId('material-world-rules')).toBeNull();
    expect(screen.getByRole('button', { name: '打开关系管理器' })).toBeTruthy();
  });

  it('世界的规则只从世界归属那一面列出来', () => {
    const onOpenEntity = vi.fn();
    render(
      <MaterialAssociations
        relationships={[]}
        namesById={new Map()}
        worldRules={{ ownerWorldId: 'ent_world', rules: [{ id: 'ent_rule', name: '灵气衰减' }] }}
        onOpenEntity={onOpenEntity}
      />,
    );

    expect(screen.getByTestId('material-world-rules').textContent).toContain('规则归属由世界侧维护');
    fireEvent.click(screen.getByRole('button', { name: '打开灵气衰减' }));
    expect(onOpenEntity).toHaveBeenCalledWith('ent_rule');
    // 没有上级/面包屑这类推导出来的结构。
    expect(screen.queryByText(/上级|面包屑|ancestor/)).toBeNull();
  });
});
