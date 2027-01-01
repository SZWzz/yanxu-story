import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  fetchCharacterProfile,
  fetchEntity,
  patchCharacterProfile,
  type StoryEntityRow,
} from '../../../services/story';
import { ChapterActions } from '../../chapters/ChapterActions';
import { discardDraft, saveDraft } from '../material-editing/materialDrafts';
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
    entity_id: PERSON.id, profile: { personality: '克制', goals: '登顶' }, voice_available: true, revision_id: PERSON.revision_id,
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

  it('人物声音随设定版本保存，清空短语不影响其他字段', async () => {
    vi.mocked(fetchCharacterProfile).mockResolvedValueOnce({ kind: 'ok', profile: {
      entity_id: PERSON.id, profile: { personality: '克制', catchphrases: ['别急', '慢点'], taboo_phrases: ['走开'] },
      revision_id: PERSON.revision_id,
    } });
    vi.mocked(patchCharacterProfile).mockResolvedValue({ kind: 'refused', message: '版本已变化' });
    render(<CharacterProfileEditor projectId="alpha" entity={PERSON} onEntityReloaded={vi.fn()} />);
    await screen.findByRole('heading', { name: '说话方式' });
    expect(screen.getByTestId('profile-read-catchphrases').textContent).toBe('别急\n慢点');
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    const change = (name: string, value: string) => fireEvent.change(screen.getByRole('textbox', { name }), { target: { value } });
    change('说话习惯', '用问句代替道谢');
    change('典型对白', '吃了没？');
    change('口头禅', ' 你看 \n\n再想想');
    change('禁用表达', '');
    fireEvent.click(screen.getByRole('button', { name: '保存人物设定' }));
    await screen.findByText('版本已变化');
    expect(patchCharacterProfile).toHaveBeenCalledWith('alpha', PERSON.id, {
      personality: '克制', catchphrases: ['你看', '再想想'], speech_traits: '用问句代替道谢', dialogue_example: '吃了没？',
    }, PERSON.revision_id);
    expect(screen.getByRole('textbox', { name: '口头禅' })).toHaveProperty('value', ' 你看 \n\n再想想');
  });

  it('不截断超出限制的短语，阻止无效提交', async () => {
    render(<CharacterProfileEditor projectId="alpha" entity={PERSON} onEntityReloaded={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    const input = screen.getByRole('textbox', { name: '禁用表达' });
    for (const value of ['一\n二\n三\n四\n五\n六\n七', '字'.repeat(81)]) {
      fireEvent.change(input, { target: { value } });
      expect(input).toHaveProperty('value', value);
      expect(screen.getByRole('alert').textContent).toContain('禁用表达');
      expect(screen.getByRole('button', { name: '保存人物设定' })).toHaveProperty('disabled', true);
    }
    expect(patchCharacterProfile).not.toHaveBeenCalled();
  });

  it('仅针对选定人物预填待审资料提案，不保存、不带入本地草稿', async () => {
    const openBookTask = vi.fn();
    const navigation = { projectId: 'alpha', sessionId: null, task: vi.fn(), openBookTask, open: vi.fn(), document: vi.fn(), workflow: vi.fn() };
    render(<ChapterActions.Provider value={navigation}>
      <CharacterProfileEditor projectId="alpha" entity={PERSON} onEntityReloaded={vi.fn()} />
    </ChapterActions.Provider>);
    fireEvent.click(await screen.findByRole('button', { name: '为该角色拟声音卡' }));
    expect(openBookTask).toHaveBeenCalledWith(expect.objectContaining({
      text: expect.stringContaining('请为「示例人物」拟一份待审的人物资料提案，只修改声音卡。'),
      candidateOnly: true, replaceOnly: true, voiceTarget: PERSON.id, voiceName: PERSON.name,
    }));
    expect(openBookTask.mock.calls[0][0]).not.toHaveProperty('bookSelection');
    expect(patchCharacterProfile).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    expect(screen.queryByRole('button', { name: '为该角色拟声音卡' })).toBeNull();
  });

  it('停用和不可对助手公开的人物可以手动维护，不提供预填入口', async () => {
    const navigation = { projectId: 'alpha', sessionId: null, task: vi.fn(), openBookTask: vi.fn(), open: vi.fn(), document: vi.fn(), workflow: vi.fn() };
    const show = async (status: string, available: boolean) => {
      vi.mocked(fetchCharacterProfile).mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: PERSON.id, profile: { personality: '克制' }, voice_available: available, revision_id: PERSON.revision_id,
      } });
      const view = render(<ChapterActions.Provider value={navigation}>
        <CharacterProfileEditor projectId="alpha" entity={{...PERSON, status}} onEntityReloaded={vi.fn()} />
      </ChapterActions.Provider>);
      await screen.findByText('克制');
      expect(screen.queryByRole('button', { name: '为该角色拟声音卡' })).toBeNull();
      expect(screen.getByRole('button', { name: '编辑' })).toBeTruthy();
      view.unmount();
    };
    await show('archived', true);
    await show('active', false);
  });

  it('恢复旧人物草稿时保留已迁移的声音卡，新草稿可以明确清空短语', async () => {
    vi.mocked(fetchCharacterProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: PERSON.id, profile: { speech_traits: '冷静', catchphrases: ['慢点', '等等'] },
      revision_id: PERSON.revision_id,
    } });
    try {
      for (const clear of [false, true]) {
        saveDraft('alpha', PERSON.id, 'profile', {
          baseRevision: PERSON.revision_id, payload: { personality: '克制', ...(clear ? { catchphrases: '' } : {}) },
        });
        const view = render(<CharacterProfileEditor projectId="alpha" entity={PERSON} onEntityReloaded={vi.fn()} />);
        expect(await screen.findByRole('textbox', { name: '说话习惯' })).toHaveProperty('value', '冷静');
        expect(screen.getByRole('textbox', { name: '口头禅' })).toHaveProperty('value', clear ? '' : '慢点\n等等');
        view.unmount();
      }
    } finally {
      discardDraft('alpha', PERSON.id, 'profile');
    }
  });

  it('旧版同名短语不妨碍其他编辑，新修改的口头禅不能同时列作禁用表达', async () => {
    vi.mocked(fetchCharacterProfile).mockResolvedValueOnce({ kind: 'ok', profile: {
      entity_id: PERSON.id, profile: { catchphrases: ['慢点'], taboo_phrases: ['慢点'] }, revision_id: PERSON.revision_id,
    } });
    render(<CharacterProfileEditor projectId="alpha" entity={PERSON} onEntityReloaded={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: '编辑' }));
    fireEvent.change(screen.getByRole('textbox', { name: '性格' }), { target: { value: '更新' } });
    expect(screen.getByRole('button', { name: '保存人物设定' })).toHaveProperty('disabled', false);
    fireEvent.change(screen.getByRole('textbox', { name: '口头禅' }), { target: { value: '慢点\n再想想' } });
    expect(screen.getByRole('alert').textContent).toContain('口头禅和禁用表达不能重复');
    expect(screen.getByRole('button', { name: '保存人物设定' })).toHaveProperty('disabled', true);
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
