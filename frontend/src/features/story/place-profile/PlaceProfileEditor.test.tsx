import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import { fetchPlaceProfile, patchPlaceProfile } from '../../../services/storyPlaceProfile';
import { PlaceProfileEditor } from './PlaceProfileEditor';

vi.mock('../../../services/storyPlaceProfile', () => ({
  fetchPlaceProfile: vi.fn(),
  patchPlaceProfile: vi.fn(),
}));
vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntity: vi.fn(),
}));

const LOCATION: StoryEntityRow = {
  id: 'ent_old_location', project_id: 'alpha', kind: 'location', name: '旧灯塔', summary: '港口北侧的灯塔',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_location_1', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchPlaceProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: LOCATION.id,
    profile: { place_type: '灯塔', environment: '常年海雾' },
    revision_id: LOCATION.revision_id,
  } });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...LOCATION, revision_id: 'rev_location_2' } });
});

describe('PlaceProfileEditor', () => {
  it('edits a legacy location with place-only fields and keeps world ownership in relations', async () => {
    vi.mocked(patchPlaceProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: LOCATION.id,
      profile: { place_type: '灯塔', environment: '季节性海雾', notable_features: '退潮石阶', access_limits: '守塔人通行' },
      revision_id: 'rev_location_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<PlaceProfileEditor projectId="alpha" entity={LOCATION} onEntityReloaded={onEntityReloaded} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    expect(await screen.findByRole('textbox', { name: '地点类别' })).toHaveProperty('value', '灯塔');
    expect(screen.getByRole('textbox', { name: '环境' })).toHaveProperty('value', '常年海雾');
    expect(screen.getByRole('textbox', { name: '显著特征' })).toBeTruthy();
    expect(screen.getByRole('textbox', { name: '进入限制' })).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: /所属世界|世界归属/ })).toBeNull();
    fireEvent.change(screen.getByRole('textbox', { name: '环境' }), { target: { value: '季节性海雾' } });
    fireEvent.change(screen.getByRole('textbox', { name: '显著特征' }), { target: { value: '退潮石阶' } });
    fireEvent.change(screen.getByRole('textbox', { name: '进入限制' }), { target: { value: '守塔人通行' } });
    fireEvent.click(screen.getByRole('button', { name: '保存地点档案' }));

    await waitFor(() => expect(patchPlaceProfile).toHaveBeenCalledWith(
      'alpha', LOCATION.id,
      { place_type: '灯塔', environment: '季节性海雾', notable_features: '退潮石阶', access_limits: '守塔人通行' },
      LOCATION.revision_id,
    ));
    expect(fetchPlaceProfile).toHaveBeenCalledWith('alpha', LOCATION.id);
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_location_2' })));
  });
});
