import { describe, expect, it } from 'vitest';

import type { StoryRelationTypeOption } from '../../../services/story';
import { availableRelationTypes } from './relationTypeAvailability';

const TYPES: StoryRelationTypeOption[] = [
  { id: 'friend', label: '朋友', direction: 'symmetric' },
  {
    id: 'custom_1', label: '师承', direction: 'directed', custom: true,
    source_kinds: ['character'], target_kinds: ['organization'], active: true,
  },
  {
    id: 'custom_2', label: '旧约', direction: 'symmetric', custom: true,
    source_kinds: ['world'], target_kinds: ['world_rule'], active: false,
  },
];

describe('availableRelationTypes', () => {
  it('filters directed endpoint constraints and hides inactive types', () => {
    expect(availableRelationTypes(TYPES, 'character', 'organization').map(({ id }) => id))
      .toEqual(['friend', 'custom_1']);
    expect(availableRelationTypes(TYPES, 'place', 'organization').map(({ id }) => id))
      .toEqual(['friend']);
  });

  it('allows symmetric endpoint constraints in either orientation', () => {
    const pairType = TYPES[2];
    expect(availableRelationTypes([pairType], 'world_rule', 'world')).toEqual([]);
    expect(availableRelationTypes([{ ...pairType, active: true }], 'world_rule', 'world'))
      .toHaveLength(1);
  });

  it('retains a candidate when one endpoint has not been selected yet', () => {
    expect(availableRelationTypes(TYPES, 'character').map(({ id }) => id))
      .toEqual(['friend', 'custom_1']);
  });
});
