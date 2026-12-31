import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchEntity, type StoryEntityRow } from '../../../services/story';
import { fetchTermProfile, patchTermProfile } from '../../../services/storyTermProfile';
import { TermProfileEditor } from './TermProfileEditor';

vi.mock('../../../services/storyTermProfile', () => ({
  fetchTermProfile: vi.fn(),
  patchTermProfile: vi.fn(),
}));
vi.mock('../../../services/story', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>() ),
  fetchEntity: vi.fn(),
}));

const TERM: StoryEntityRow = {
  id: 'ent_term', project_id: 'alpha', kind: 'term', name: '灵气', summary: '天地间可被修炼者吸收的能量',
  aliases: [], status: 'active', metadata: {}, revision_id: 'rev_term_1', source_stamp: null,
  created_at: '', updated_at: '',
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchTermProfile).mockResolvedValue({ kind: 'ok', profile: {
    entity_id: TERM.id,
    profile: { aliases: ['元气', '灵息'], domain: '修炼体系', usage_note: '不要与灵力混用' },
    revision_id: TERM.revision_id,
  } });
  vi.mocked(fetchEntity).mockResolvedValue({ kind: 'ok', entity: { ...TERM, revision_id: 'rev_term_2' } });
});

describe('TermProfileEditor', () => {
  it('edits aliases, domain and usage without copying the term definition into the profile', async () => {
    vi.mocked(patchTermProfile).mockResolvedValue({ kind: 'ok', profile: {
      entity_id: TERM.id,
      profile: { aliases: ['元气', '灵息', '先天之气'], domain: '修炼体系', usage_note: '不要与灵力混用' },
      revision_id: 'rev_term_2',
    } });
    const onEntityReloaded = vi.fn();
    render(<TermProfileEditor projectId="alpha" entity={TERM} onEntityReloaded={onEntityReloaded} />);

    expect(await screen.findByRole('textbox', { name: '术语别名（每行一条）' })).toHaveProperty('value', '元气\n灵息');
    expect(screen.getByRole('textbox', { name: '所属领域' })).toHaveProperty('value', '修炼体系');
    expect(screen.getByRole('textbox', { name: '用法说明 / 易混淆概念' })).toHaveProperty('value', '不要与灵力混用');
    expect(screen.queryByRole('textbox', { name: '词条释义' })).toBeNull();
    fireEvent.change(screen.getByRole('textbox', { name: '术语别名（每行一条）' }), { target: { value: '元气\n灵息\n先天之气' } });
    fireEvent.click(screen.getByRole('button', { name: '保存术语档案' }));

    await waitFor(() => expect(patchTermProfile).toHaveBeenCalledWith(
      'alpha', TERM.id,
      { aliases: ['元气', '灵息', '先天之气'], domain: '修炼体系', usage_note: '不要与灵力混用' },
      TERM.revision_id,
    ));
    await waitFor(() => expect(onEntityReloaded).toHaveBeenCalledWith(expect.objectContaining({ revision_id: 'rev_term_2' })));
  });

  it('preserves the draft and requires an explicit rebase when the term revision changes', async () => {
    const latest = {
      entity_id: TERM.id,
      profile: { aliases: ['灵息'], domain: '修炼体系', usage_note: '服务端更新' },
      revision_id: 'rev_term_2',
    };
    vi.mocked(fetchTermProfile)
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: TERM.id,
        profile: { aliases: ['元气'], domain: '修炼体系', usage_note: '不要与灵力混用' },
        revision_id: TERM.revision_id,
      } })
      .mockResolvedValueOnce({ kind: 'ok', profile: latest });
    vi.mocked(patchTermProfile).mockResolvedValueOnce({ kind: 'ok', profile: {
      entity_id: TERM.id,
      profile: { aliases: ['作者草稿'], domain: '修炼体系', usage_note: '不要与灵力混用' },
      revision_id: 'rev_term_3',
    } });
    const { rerender } = render(<TermProfileEditor projectId="alpha" entity={TERM} onEntityReloaded={vi.fn()} />);
    const aliases = screen.getByRole('textbox', { name: '术语别名（每行一条）' });
    await waitFor(() => expect(aliases).toHaveProperty('value', '元气'));
    fireEvent.change(aliases, { target: { value: '作者草稿' } });

    rerender(<TermProfileEditor projectId="alpha" entity={{ ...TERM, revision_id: 'rev_term_2' }} onEntityReloaded={vi.fn()} />);

    await screen.findByText('术语版本已变化；未保存草稿已保留，请核对最新保存的版本。');
    expect(aliases).toHaveProperty('value', '作者草稿');
    const save = screen.getByRole('button', { name: '保存术语档案' });
    expect(save).toHaveProperty('disabled', true);
    fireEvent.click(screen.getByRole('button', { name: '使用最新版并保留草稿' }));
    expect(aliases).toHaveProperty('value', '作者草稿');
    expect(save).toHaveProperty('disabled', false);
    expect(patchTermProfile).not.toHaveBeenCalled();

    fireEvent.click(save);
    await waitFor(() => expect(patchTermProfile).toHaveBeenCalledWith(
      'alpha', TERM.id,
      { aliases: ['作者草稿'], domain: '修炼体系', usage_note: '不要与灵力混用' },
      'rev_term_2',
    ));
  });

  it('does not retry an unknown write until the author confirms the latest revision', async () => {
    vi.mocked(fetchTermProfile)
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: TERM.id,
        profile: { aliases: ['元气'], domain: '修炼体系', usage_note: '不要与灵力混用' },
        revision_id: TERM.revision_id,
      } })
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: TERM.id,
        profile: { aliases: ['作者草稿'], domain: '修炼体系', usage_note: '不要与灵力混用' },
        revision_id: 'rev_term_2',
      } });
    vi.mocked(patchTermProfile)
      .mockResolvedValueOnce({ kind: 'unknown-outcome', detail: 'network' })
      .mockResolvedValueOnce({ kind: 'ok', profile: {
        entity_id: TERM.id,
        profile: { aliases: ['作者草稿'], domain: '修炼体系', usage_note: '不要与灵力混用' },
        revision_id: 'rev_term_3',
      } });
    render(<TermProfileEditor projectId="alpha" entity={TERM} onEntityReloaded={vi.fn()} />);
    const aliases = screen.getByRole('textbox', { name: '术语别名（每行一条）' });
    await waitFor(() => expect(aliases).toHaveProperty('value', '元气'));
    fireEvent.change(aliases, { target: { value: '作者草稿' } });
    fireEvent.click(screen.getByRole('button', { name: '保存术语档案' }));

    const rebase = await screen.findByRole('button', { name: '使用最新版并保留草稿' });
    expect(aliases).toHaveProperty('value', '作者草稿');
    expect(patchTermProfile).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: '保存术语档案' }));
    expect(patchTermProfile).toHaveBeenCalledTimes(1);

    fireEvent.click(rebase);
    fireEvent.click(screen.getByRole('button', { name: '保存术语档案' }));
    await waitFor(() => expect(patchTermProfile).toHaveBeenCalledTimes(2));
    expect(patchTermProfile).toHaveBeenLastCalledWith(
      'alpha', TERM.id,
      { aliases: ['作者草稿'], domain: '修炼体系', usage_note: '不要与灵力混用' },
      'rev_term_2',
    );
  });
});
