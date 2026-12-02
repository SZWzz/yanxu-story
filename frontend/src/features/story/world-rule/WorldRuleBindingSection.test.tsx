import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchEntities,
  fetchEntity,
  fetchWorldRuleOwner,
  patchWorldRuleOwner,
  type StoryEntityRow,
} from '../../../services/story';
import { WorldRuleBindingSection } from './WorldRuleBindingSection';

vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntities: vi.fn(),
  fetchEntity: vi.fn(),
  fetchWorldRuleOwner: vi.fn(),
  patchWorldRuleOwner: vi.fn(),
}));

const RULE: StoryEntityRow = {
  id: 'ent_rule', project_id: 'alpha', kind: 'world_rule', name: '灵气规则', summary: '示例世界灵气循环',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_rule_1', source_stamp: null,
  created_at: '', updated_at: '',
};
const WORLD: StoryEntityRow = {
  ...RULE, id: 'ent_world', kind: 'world', name: '示例世界', summary: '', revision_id: 'rev_world_1',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchWorldRuleOwner).mockResolvedValue({ kind: 'ok', owner: {
    rule_id: RULE.id, owner_world_id: null, owner_world: null, revision_id: RULE.revision_id,
  } });
  vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [WORLD], options: [], hasMore: false });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...RULE, revision_id: 'rev_rule_2' } });
});

describe('WorldRuleBindingSection', () => {
  it('loads project worlds, binds a rule, and refreshes the entity revision', async () => {
    vi.mocked(patchWorldRuleOwner).mockResolvedValue({ kind: 'ok', owner: {
      rule_id: RULE.id, owner_world_id: WORLD.id, owner_world: { id: WORLD.id, kind: 'world', name: WORLD.name },
      revision_id: 'rev_rule_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<WorldRuleBindingSection projectId="alpha" entity={RULE} onEntityReloaded={onEntityReloaded} />);

    const ownerSelect = await screen.findByRole('button', { name: /绑定的世界/ });
    expect(ownerSelect.tagName).toBe('BUTTON');
    fireEvent.click(ownerSelect);
    fireEvent.click(await screen.findByRole('option', { name: WORLD.name }));
    fireEvent.click(screen.getByRole('button', { name: '保存所属世界' }));

    await waitFor(() => expect(patchWorldRuleOwner).toHaveBeenCalledWith(
      'alpha', RULE.id, WORLD.id, RULE.revision_id,
    ));
    expect(fetchEntity).toHaveBeenCalledWith('alpha', RULE.id);
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_rule_2' })));
    expect(screen.getByRole('status').textContent).toContain('已绑定');
  });

  it('keeps the selected world visible and reports a CAS conflict', async () => {
    vi.mocked(patchWorldRuleOwner).mockResolvedValue({
      kind: 'refused', message: '版本已变化，请重新读取。', code: 'revision_conflict',
    });
    render(<WorldRuleBindingSection projectId="alpha" entity={RULE} onEntityReloaded={vi.fn()} />);

    const ownerSelect = await screen.findByRole('button', { name: /绑定的世界/ });
    expect(ownerSelect.tagName).toBe('BUTTON');
    fireEvent.click(ownerSelect);
    fireEvent.click(await screen.findByRole('option', { name: WORLD.name }));
    fireEvent.click(screen.getByRole('button', { name: '保存所属世界' }));

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByRole('button', { name: /绑定的世界/ }).textContent).toContain(WORLD.name);
    expect(screen.getByRole('alert').textContent).toContain('版本已变化');
  });
});
