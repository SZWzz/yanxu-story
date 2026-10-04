import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { StoryEntityRow } from '../../../services/story';
import { fetchWorldRules } from '../../../services/storyWorldRules';
import { WorldRuleOwnershipSummary } from './WorldRuleOwnershipSummary';

vi.mock('../../../services/storyWorldRules', () => ({ fetchWorldRules: vi.fn() }));

const WORLD: StoryEntityRow = {
  id: 'world_alpha', project_id: 'alpha', kind: 'world', name: '示例世界', summary: '', aliases: [],
  status: 'active', metadata: {}, revision_id: 'rev_world_1', source_stamp: null, created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchWorldRules).mockResolvedValue({ kind: 'ok', worldId: WORLD.id, hasMore: false, rules: [
    { id: 'rule_spirit', name: '灵气规则', summary: '灵气会逐年衰减' },
  ] });
});

describe('WorldRuleOwnershipSummary', () => {
  it('shows the rules bound to this world and opens the selected rule record', async () => {
    const onOpenEntity = vi.fn();
    render(<WorldRuleOwnershipSummary projectId="alpha" world={WORLD} onOpenEntity={onOpenEntity} />);

    const rule = await screen.findByRole('button', { name: '灵气规则' });
    expect(screen.getByText('灵气会逐年衰减')).toBeTruthy();
    expect(fetchWorldRules).toHaveBeenCalledWith('alpha', WORLD.id, { limit: 20, offset: 0 });
    fireEvent.click(rule);
    expect(onOpenEntity).toHaveBeenCalledWith('rule_spirit');
  });
});
