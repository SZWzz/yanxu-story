import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import { fetchOrganizationProfile, patchOrganizationProfile } from '../../../services/storyOrganizationProfile';
import { OrganizationProfileEditor } from './OrganizationProfileEditor';

vi.mock('../../../services/storyOrganizationProfile', () => ({
  fetchOrganizationProfile: vi.fn(),
  patchOrganizationProfile: vi.fn(),
}));
vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntity: vi.fn(),
}));

const ORGANIZATION: StoryEntityRow = {
  id: 'ent_org', project_id: 'alpha', kind: 'organization', name: '巡夜司', summary: '王城夜间治安',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_org_1', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchOrganizationProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: ORGANIZATION.id,
    profile: { purpose: '守护王城', structure: '司主统领三处' },
    revision_id: ORGANIZATION.revision_id,
  } });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...ORGANIZATION, revision_id: 'rev_org_2' } });
});

describe('OrganizationProfileEditor', () => {
  it('loads and saves organization fields without member or headquarters ID controls', async () => {
    vi.mocked(patchOrganizationProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: ORGANIZATION.id,
      profile: { purpose: '维护王城治安', structure: '司主统领三处', operations: '夜间巡查' },
      revision_id: 'rev_org_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<OrganizationProfileEditor projectId="alpha" entity={ORGANIZATION} onEntityReloaded={onEntityReloaded} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    expect(await screen.findByRole('textbox', { name: '宗旨' })).toHaveProperty('value', '守护王城');
    expect(screen.getByRole('textbox', { name: '组织结构' })).toHaveProperty('value', '司主统领三处');
    expect(screen.queryByRole('textbox', { name: /成员|总部|隶属/ })).toBeNull();
    fireEvent.change(screen.getByRole('textbox', { name: '宗旨' }), { target: { value: '维护王城治安' } });
    fireEvent.change(screen.getByRole('textbox', { name: '运作方式' }), { target: { value: '夜间巡查' } });
    fireEvent.click(screen.getByRole('button', { name: '保存组织档案' }));

    await waitFor(() => expect(patchOrganizationProfile).toHaveBeenCalledWith(
      'alpha', ORGANIZATION.id,
      { purpose: '维护王城治安', structure: '司主统领三处', operations: '夜间巡查' },
      ORGANIZATION.revision_id,
    ));
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_org_2' })));
  });
});
