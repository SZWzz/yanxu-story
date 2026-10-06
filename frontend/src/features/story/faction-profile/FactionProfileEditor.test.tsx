import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import { fetchFactionProfile, patchFactionProfile } from '../../../services/storyFactionProfile';
import { FactionProfileEditor } from './FactionProfileEditor';

vi.mock('../../../services/storyFactionProfile', () => ({
  fetchFactionProfile: vi.fn(),
  patchFactionProfile: vi.fn(),
}));
vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntity: vi.fn(),
}));

const FACTION: StoryEntityRow = {
  id: 'ent_faction', project_id: 'alpha', kind: 'faction', name: '逐日盟', summary: '反对王朝垄断灵脉',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_faction_1', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchFactionProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: FACTION.id,
    profile: { stance: '反对灵脉垄断', goals: '开放九州灵脉' },
    revision_id: FACTION.revision_id,
  } });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...FACTION, revision_id: 'rev_faction_2' } });
});

describe('FactionProfileEditor', () => {
  it('edits faction fields without organization structure or member controls', async () => {
    vi.mocked(patchFactionProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: FACTION.id,
      profile: { stance: '反对世家垄断', goals: '开放九州灵脉', influence: '西境', methods: '联络门派' },
      revision_id: 'rev_faction_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<FactionProfileEditor projectId="alpha" entity={FACTION} onEntityReloaded={onEntityReloaded} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    expect(await screen.findByRole('textbox', { name: '立场与主张' })).toHaveProperty('value', '反对灵脉垄断');
    expect(screen.queryByRole('textbox', { name: '组织结构' })).toBeNull();
    expect(screen.queryByRole('textbox', { name: /成员|盟友/ })).toBeNull();
    fireEvent.change(screen.getByRole('textbox', { name: '立场与主张' }), { target: { value: '反对世家垄断' } });
    fireEvent.change(screen.getByRole('textbox', { name: '影响范围' }), { target: { value: '西境' } });
    fireEvent.change(screen.getByRole('textbox', { name: '行动方式' }), { target: { value: '联络门派' } });
    fireEvent.click(screen.getByRole('button', { name: '保存势力档案' }));

    await waitFor(() => expect(patchFactionProfile).toHaveBeenCalledWith(
      'alpha', FACTION.id,
      { stance: '反对世家垄断', goals: '开放九州灵脉', influence: '西境', methods: '联络门派' },
      FACTION.revision_id,
    ));
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_faction_2' })));
  });
});
