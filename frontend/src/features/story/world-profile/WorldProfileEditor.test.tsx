import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import { fetchWorldProfile, patchWorldProfile } from '../../../services/storyWorldProfile';
import { WorldProfileEditor } from './WorldProfileEditor';

vi.mock('../../../services/storyWorldProfile', () => ({
  fetchWorldProfile: vi.fn(),
  patchWorldProfile: vi.fn(),
}));
vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntity: vi.fn(),
}));

const WORLD: StoryEntityRow = {
  id: 'ent_world', project_id: 'alpha', kind: 'world', name: '示例世界', summary: '仙门与王朝并立',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_world_1', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchWorldProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: WORLD.id,
    profile: { era_context: '灵气衰退时期', geography: '九州' },
    revision_id: WORLD.revision_id,
  } });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...WORLD, revision_id: 'rev_world_2' } });
});

describe('WorldProfileEditor', () => {
  it('loads and saves world-only fields, then refreshes the world revision', async () => {
    vi.mocked(patchWorldProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: WORLD.id,
      profile: { era_context: '灵气衰退时期', geography: '九州与海外群岛', society: '宗门并立' },
      revision_id: 'rev_world_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<WorldProfileEditor projectId="alpha" entity={WORLD} onEntityReloaded={onEntityReloaded} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    expect(await screen.findByRole('textbox', { name: '时代背景' })).toHaveProperty('value', '灵气衰退时期');
    expect(screen.getByRole('textbox', { name: '地理格局' })).toHaveProperty('value', '九州');
    expect(screen.queryByRole('textbox', { name: '规则效果' })).toBeNull();
    fireEvent.change(screen.getByRole('textbox', { name: '文明与社会' }), { target: { value: '宗门并立' } });
    fireEvent.click(screen.getByRole('button', { name: '保存世界资料' }));

    await waitFor(() => expect(patchWorldProfile).toHaveBeenCalledWith(
      'alpha', WORLD.id,
      { era_context: '灵气衰退时期', geography: '九州', society: '宗门并立' },
      WORLD.revision_id,
    ));
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_world_2' })));
    expect((await screen.findByRole('status')).textContent).toContain('世界资料已保存');
  });

  it('reconciles an unknown write while retaining the author draft', async () => {
    vi.mocked(patchWorldProfile).mockResolvedValue({ kind: 'unknown-outcome', detail: 'response_lost' });
    vi.mocked(fetchWorldProfile)
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: WORLD.id, profile: { era_context: '灵气衰退时期' }, revision_id: 'rev_world_1',
      } })
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: WORLD.id, profile: { era_context: '灵气复苏时期' }, revision_id: 'rev_world_2',
      } });
    render(<WorldProfileEditor projectId="alpha" entity={WORLD} onEntityReloaded={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    const geography = await screen.findByRole('textbox', { name: '地理格局' });
    fireEvent.change(geography, { target: { value: '九州与海外群岛' } });
    fireEvent.click(screen.getByRole('button', { name: '保存世界资料' }));

    expect(await screen.findByText('已读取服务器最新版本；你的草稿仍保留，请核对后再保存。')).toBeTruthy();
    expect(geography).toHaveProperty('value', '九州与海外群岛');
  });
});
