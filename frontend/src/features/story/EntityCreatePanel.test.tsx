import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import type { EntityTypeOption } from '../../services/story';
import { EntityCreatePanel } from './EntityDetailPanel';

const entityTypes = [
  { id: 'world', label: '世界', creation_mode: 'entity', canonical_kind: 'world' },
  { id: 'character', label: '人物', creation_mode: 'entity', canonical_kind: 'character' },
  { id: 'organization', label: '组织', creation_mode: 'entity', canonical_kind: 'organization' },
  { id: 'faction', label: '势力', creation_mode: 'entity', canonical_kind: 'faction' },
  { id: 'place', label: '地点', creation_mode: 'entity', canonical_kind: 'place' },
  { id: 'location', label: '地点', creation_mode: 'legacy_alias', canonical_kind: 'place' },
  { id: 'term', label: '术语', creation_mode: 'entity', canonical_kind: 'term' },
  { id: 'world_rule', label: '世界规则', creation_mode: 'entity', canonical_kind: 'world_rule' },
  { id: 'object', label: '物件', creation_mode: 'entity', canonical_kind: 'object' },
  { id: 'item', label: '物件', creation_mode: 'legacy_alias', canonical_kind: 'object' },
  { id: 'event', label: '事件', creation_mode: 'specialized', canonical_kind: null },
  { id: 'thread', label: '故事线', creation_mode: 'specialized', canonical_kind: null },
  { id: 'fact', label: '事实', creation_mode: 'specialized', canonical_kind: null },
] satisfies EntityTypeOption[];

it('shows only canonical entity kinds in the generic create form', () => {
  const onKindChange = vi.fn();
  render(
    <EntityCreatePanel
      entityTypes={entityTypes}
      kind="character"
      name=""
      summary=""
      busy={false}
      onKindChange={onKindChange}
      onNameChange={() => {}}
      onSummaryChange={() => {}}
      onCreate={() => {}}
      onBack={() => {}}
    />,
  );

  fireEvent.click(screen.getByRole('button', { name: /资料类型/ }));
  expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
    '世界设定', '人物', '组织', '势力', '地点', '术语', '世界规则', '物件',
  ]);
  fireEvent.click(screen.getByRole('option', { name: '世界规则' }));
  expect(onKindChange).toHaveBeenCalledWith('world_rule');
});
