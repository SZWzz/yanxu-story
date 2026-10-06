import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import { fetchObjectProfile, patchObjectProfile } from '../../../services/storyObjectProfile';
import { ObjectProfileEditor } from './ObjectProfileEditor';

vi.mock('../../../services/storyObjectProfile', () => ({
  fetchObjectProfile: vi.fn(),
  patchObjectProfile: vi.fn(),
}));
vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntity: vi.fn(),
}));

const ITEM: StoryEntityRow = {
  id: 'ent_old_item', project_id: 'alpha', kind: 'item', name: '铜钥匙', summary: '开启仓库的钥匙',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_item_1', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchObjectProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: ITEM.id,
    profile: { category: '钥匙', appearance_material: '旧铜', function: '开仓库门' },
    revision_id: ITEM.revision_id,
  } });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...ITEM, revision_id: 'rev_item_2' } });
});

describe('ObjectProfileEditor', () => {
  it('edits a legacy item using object-specific fields without duplicating ownership', async () => {
    vi.mocked(patchObjectProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: ITEM.id,
      profile: { category: '钥匙', appearance_material: '氧化黄铜', function: '开仓库门', limits_cost: '使用后会留下痕迹' },
      revision_id: 'rev_item_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<ObjectProfileEditor projectId="alpha" entity={ITEM} onEntityReloaded={onEntityReloaded} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    expect(await screen.findByRole('textbox', { name: '物件类别' })).toHaveProperty('value', '钥匙');
    expect(screen.getByRole('textbox', { name: '外观与材质' })).toHaveProperty('value', '旧铜');
    expect(screen.getByRole('textbox', { name: '作用' })).toHaveProperty('value', '开仓库门');
    expect(screen.getByRole('textbox', { name: '限制与代价' })).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: /持有者|所属人物|当前位置/ })).toBeNull();
    fireEvent.change(screen.getByRole('textbox', { name: '外观与材质' }), { target: { value: '氧化黄铜' } });
    fireEvent.change(screen.getByRole('textbox', { name: '限制与代价' }), { target: { value: '使用后会留下痕迹' } });
    fireEvent.click(screen.getByRole('button', { name: '保存物件档案' }));

    await waitFor(() => expect(patchObjectProfile).toHaveBeenCalledWith(
      'alpha', ITEM.id,
      { category: '钥匙', appearance_material: '氧化黄铜', function: '开仓库门', limits_cost: '使用后会留下痕迹' },
      ITEM.revision_id,
    ));
    expect(fetchObjectProfile).toHaveBeenCalledWith('alpha', ITEM.id);
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_item_2' })));
  });
});
