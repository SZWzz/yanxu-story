import { useState } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../services/story', async () => {
  const actual = await vi.importActual<typeof import('../../services/story')>('../../services/story');
  return {
    ...actual,
    fetchEntities: vi.fn(),
    fetchEntity: vi.fn(),
  };
});

import { fetchEntities, fetchEntity, type StoryEntityRow } from '../../services/story';
import { BookCharacterVoiceCardsSection } from './BookCharacterVoiceCardsSection';
import type { BlueprintCharacterVoiceCard, BookBlueprintContent } from './types';

function makeBook(cards: BlueprintCharacterVoiceCard[] = []): BookBlueprintContent {
  return {
    kind: 'book',
    premise: '',
    themes: '',
    synopsis: '',
    structure: '',
    style_requirements: '',
    author_notes: '',
    references: [],
    thread_plans: [],
    chapter_notes: [],
    character_voice_cards: cards,
  };
}

function makeEntityRow(id: string, name: string): StoryEntityRow {
  return {
    id,
    project_id: 'alpha',
    kind: 'character',
    name,
    aliases: [],
    status: 'active',
    summary: '',
    metadata: {},
    revision_id: `rev_${id}`,
    source_stamp: 'stamp_1',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  };
}

const SAMPLE_ACTORS = [
  { id: 'ent_lin', name: '林舟' },
  { id: 'ent_shen', name: '沈照' },
  { id: 'ent_gu', name: '顾衡' },
];

function StatefulVoiceCards({
  initial = [],
  actors = SAMPLE_ACTORS,
  projectId = 'alpha',
  disabled = false,
  onEmit,
}: {
  initial?: BlueprintCharacterVoiceCard[];
  actors?: ReadonlyArray<{ id: string; name: string }>;
  projectId?: string;
  disabled?: boolean;
  onEmit?: (next: BookBlueprintContent) => void;
}) {
  const [content, setContent] = useState<BookBlueprintContent>(() => makeBook(initial));
  return (
    <BookCharacterVoiceCardsSection
      projectId={projectId}
      content={content}
      actors={actors}
      disabled={disabled}
      onChange={(next) => {
        setContent(next);
        onEmit?.(next);
      }}
    />
  );
}

describe('BookCharacterVoiceCardsSection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows empty guidance and adds a character voice card from available actors', () => {
    const onEmit = vi.fn();
    render(<StatefulVoiceCards onEmit={onEmit} />);

    expect(screen.getByText('0 / 12')).toBeTruthy();
    expect(screen.getByText(/尚未添加角色声音卡/)).toBeTruthy();

    const addButton = screen.getByRole('button', { name: '添加声音卡' });
    expect((addButton as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(screen.getByLabelText('选择角色'), { target: { value: 'ent_lin' } });
    expect((addButton as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(addButton);

    expect(screen.getByText('1 / 12')).toBeTruthy();
    expect(screen.getByRole('listitem', { name: '林舟的声音卡' })).toBeTruthy();
    expect(onEmit).toHaveBeenLastCalledWith(
      expect.objectContaining({
        character_voice_cards: [
          {
            entity_id: 'ent_lin',
            speech_traits: '',
            catchphrases: [],
            taboo_phrases: [],
          },
        ],
      }),
    );
  });

  it('prevents duplicate character cards and enforces the 12-card cap', () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <BookCharacterVoiceCardsSection
        projectId="alpha"
        content={makeBook([{ entity_id: 'ent_lin', speech_traits: '', catchphrases: [], taboo_phrases: [] }])}
        actors={SAMPLE_ACTORS}
        onChange={onChange}
      />,
    );

    const select = screen.getByLabelText('选择角色') as HTMLSelectElement;
    const optionValues = Array.from(select.options).map((opt) => opt.value);
    expect(optionValues).not.toContain('ent_lin');
    expect(optionValues).toContain('ent_shen');

    // Attempt to force duplicate value programmatically — button remains disabled / no-op.
    fireEvent.change(select, { target: { value: 'ent_lin' } });
    fireEvent.click(screen.getByRole('button', { name: '添加声音卡' }));
    expect(onChange).not.toHaveBeenCalled();

    const twelveCards = Array.from({ length: 12 }, (_, idx) => ({
      entity_id: `ent_${idx}`,
      speech_traits: '',
      catchphrases: [],
      taboo_phrases: [],
    }));
    const twelveActors = twelveCards.map((card, idx) => ({ id: card.entity_id, name: `角色${idx}` }));
    rerender(
      <BookCharacterVoiceCardsSection
        projectId="alpha"
        content={makeBook(twelveCards)}
        actors={[...twelveActors, { id: 'ent_extra', name: '第十三人' }]}
        onChange={onChange}
      />,
    );

    expect(screen.getByText('12 / 12')).toBeTruthy();
    expect((screen.getByLabelText('选择角色') as HTMLSelectElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '添加声音卡' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('edits speech_traits with live counter and clamps input at 200 characters', () => {
    const onEmit = vi.fn();
    render(
      <StatefulVoiceCards
        initial={[{ entity_id: 'ent_lin', speech_traits: '', catchphrases: [], taboo_phrases: [] }]}
        onEmit={onEmit}
      />,
    );

    const textarea = screen.getByLabelText('说话特征') as HTMLTextAreaElement;
    expect(textarea.maxLength).toBe(200);
    expect(screen.getByText('0 / 200')).toBeTruthy();

    const overLimit = '甲'.repeat(230);
    fireEvent.change(textarea, { target: { value: overLimit } });

    expect(textarea.value.length).toBe(200);
    expect(screen.getByText('200 / 200')).toBeTruthy();
    expect(onEmit).toHaveBeenLastCalledWith(
      expect.objectContaining({
        character_voice_cards: [
          expect.objectContaining({
            entity_id: 'ent_lin',
            speech_traits: '甲'.repeat(200),
          }),
        ],
      }),
    );
  });

  it('adds and removes catchphrases and taboo_phrases with Enter key, deduplication, and 6-item cap', () => {
    const onEmit = vi.fn();
    render(
      <StatefulVoiceCards
        initial={[{ entity_id: 'ent_lin', speech_traits: '冷淡', catchphrases: [], taboo_phrases: [] }]}
        onEmit={onEmit}
      />,
    );

    const card = screen.getByRole('listitem', { name: '林舟的声音卡' });
    const catchInput = within(card).getByLabelText('常用口头禅（最多 6 项）') as HTMLInputElement;
    const catchSection = catchInput.closest('div.grid') as HTMLElement;
    const catchAdd = within(catchSection).getByRole('button', { name: '添加' });

    fireEvent.change(catchInput, { target: { value: '慢着' } });
    fireEvent.click(catchAdd);
    // Duplicate ignored
    fireEvent.change(catchInput, { target: { value: '慢着' } });
    fireEvent.keyDown(catchInput, { key: 'Enter' });

    // Fill up to 6 items using Enter key
    for (const phrase of ['我算过了', '别回头', '先看脚下', '账还没清', '走吧', '第七句']) {
      fireEvent.change(catchInput, { target: { value: phrase } });
      fireEvent.keyDown(catchInput, { key: 'Enter' });
    }
    expect(within(catchSection).getByText('6 / 6')).toBeTruthy();
    expect(catchInput.disabled).toBe(true);
    expect(within(catchSection).queryByRole('button', { name: '移除口头禅 第七句' })).toBeNull();

    // Remove one catchphrase
    fireEvent.click(within(catchSection).getByRole('button', { name: '移除口头禅 慢着' }));
    expect(within(catchSection).getByText('5 / 6')).toBeTruthy();
    expect(catchInput.disabled).toBe(false);

    // Taboo phrases
    const tabooInput = within(card).getByLabelText('禁用表达（最多 6 项）') as HTMLInputElement;
    const tabooSection = tabooInput.closest('div.grid') as HTMLElement;
    const tabooAdd = within(tabooSection).getByRole('button', { name: '添加' });
    for (const phrase of ['热词一', '热词二', '热词三', '热词四', '热词五', '热词六']) {
      fireEvent.change(tabooInput, { target: { value: phrase } });
      fireEvent.click(tabooAdd);
    }
    expect(within(tabooSection).getByText('6 / 6')).toBeTruthy();
    expect(tabooInput.disabled).toBe(true);

    fireEvent.click(within(tabooSection).getByRole('button', { name: '移除禁用表达 热词一' }));
    expect(within(tabooSection).getByText('5 / 6')).toBeTruthy();
  });

  it('removes a card and emits an empty array when the last card is deleted', () => {
    const onEmit = vi.fn();
    render(
      <StatefulVoiceCards
        initial={[{ entity_id: 'ent_lin', speech_traits: '短句', catchphrases: ['嗯'], taboo_phrases: [] }]}
        onEmit={onEmit}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '移除声音卡' }));
    expect(screen.getByText('0 / 12')).toBeTruthy();
    expect(onEmit).toHaveBeenLastCalledWith(
      expect.objectContaining({
        character_voice_cards: [],
      }),
    );
  });

  it('disables all interactive controls when disabled is true', () => {
    render(
      <StatefulVoiceCards
        disabled
        initial={[{ entity_id: 'ent_lin', speech_traits: '简练', catchphrases: ['慢着'], taboo_phrases: ['绝绝子'] }]}
      />,
    );

    expect((screen.getByLabelText('检索角色') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '搜索角色' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByLabelText('选择角色') as HTMLSelectElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '添加声音卡' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '移除声音卡' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByLabelText('说话特征') as HTMLTextAreaElement).disabled).toBe(true);
    expect((screen.getByLabelText('常用口头禅（最多 6 项）') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText('禁用表达（最多 6 项）') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '移除口头禅 慢着' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '移除禁用表达 绝绝子' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('searches characters via fetchEntities and resolves missing linked character names via fetchEntity', async () => {
    vi.mocked(fetchEntity).mockResolvedValue({
      kind: 'ok',
      entity: makeEntityRow('ent_remote', '陆远'),
    });
    vi.mocked(fetchEntities).mockResolvedValue({
      kind: 'ok',
      entities: [makeEntityRow('ent_new', '白榆')],
      options: [],
      hasMore: false,
    });

    render(
      <StatefulVoiceCards
        actors={[]}
        initial={[{ entity_id: 'ent_remote', speech_traits: '', catchphrases: [], taboo_phrases: [] }]}
      />,
    );

    expect(await screen.findByText('陆远')).toBeTruthy();
    expect(fetchEntity).toHaveBeenCalledWith('alpha', 'ent_remote');

    fireEvent.change(screen.getByLabelText('检索角色'), { target: { value: '白' } });
    fireEvent.click(screen.getByRole('button', { name: '搜索角色' }));

    await waitFor(() => {
      expect(fetchEntities).toHaveBeenCalledWith('alpha', {
        kind: 'character',
        q: '白',
        limit: 60,
      });
    });

    expect((screen.getByLabelText('选择角色') as HTMLSelectElement).value).toBe('ent_new');
    fireEvent.click(screen.getByRole('button', { name: '添加声音卡' }));
    expect(screen.getByRole('listitem', { name: '白榆的声音卡' })).toBeTruthy();
  });
});
