import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchCharacterProfile,
  fetchEntity,
  patchCharacterProfile,
  type StoryEntityRow,
} from '../../../services/story';
import { CharacterProfileEditor } from './CharacterProfileEditor';

vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchCharacterProfile: vi.fn(),
  fetchEntity: vi.fn(),
  patchCharacterProfile: vi.fn(),
}));

const PERSON: StoryEntityRow = {
  id: 'ent_person', project_id: 'alpha', kind: 'character', name: '示例人物', summary: '总体简介',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_person_1', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchCharacterProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: PERSON.id, profile: { personality: '克制', goals: '登顶' }, revision_id: PERSON.revision_id,
  } });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...PERSON, revision_id: 'rev_person_2' } });
});

describe('CharacterProfileEditor', () => {
  it('把性格和目标放在前面，长设定可以分段编辑', async () => {
    render(<CharacterProfileEditor projectId="alpha" entity={PERSON} onEntityReloaded={vi.fn()} />);
    await screen.findByText('克制');
    expect(screen.getAllByRole('term').map((node) => node.textContent)).toEqual(['性格', '目标']);
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    expect(screen.getByRole('textbox', { name: '性格' }).tagName).toBe('TEXTAREA');
    expect(screen.getByRole('textbox', { name: '经历' }).tagName).toBe('TEXTAREA');
    expect(screen.getByRole('textbox', { name: '性别' }).tagName).toBe('INPUT');
  });

  it('loads, saves structured fields, and refreshes the entity revision', async () => {
    vi.mocked(patchCharacterProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: PERSON.id, profile: { appearance: '银发', personality: '克制', goals: '登顶' }, revision_id: 'rev_person_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<CharacterProfileEditor projectId="alpha" entity={PERSON} onEntityReloaded={onEntityReloaded} />);

    expect(await screen.findByRole('heading', { name: '人物设定' })).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    expect(await screen.findByRole('textbox', { name: '性格' })).toHaveProperty('value', '克制');
    fireEvent.change(screen.getByRole('textbox', { name: '外貌' }), { target: { value: '银发' } });
    fireEvent.click(screen.getByRole('button', { name: '保存人物设定' }));

    await waitFor(() => expect(patchCharacterProfile).toHaveBeenCalledWith(
      'alpha', PERSON.id, { appearance: '银发', personality: '克制', goals: '登顶' }, PERSON.revision_id,
    ));
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_person_2' })));
    expect((await screen.findByRole('status')).textContent).toContain('人物设定已保存');
  });

  it('keeps the draft and reports a rejected profile save', async () => {
    vi.mocked(patchCharacterProfile).mockResolvedValue({ kind: 'refused', message: '版本已变化，请重新读取。' });
    render(<CharacterProfileEditor projectId="alpha" entity={PERSON} onEntityReloaded={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    const appearance = await screen.findByRole('textbox', { name: '外貌' });
    fireEvent.change(appearance, { target: { value: '银发' } });
    fireEvent.click(screen.getByRole('button', { name: '保存人物设定' }));

    expect((await screen.findByRole('alert')).textContent).toContain('版本已变化');
    expect(appearance).toHaveProperty('value', '银发');
  });
});
