import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../services/story', () => ({
  fetchEntities: vi.fn(async () => ({ kind: 'ok', entities: [] })),
  fetchEntity: vi.fn(async () => ({ kind: 'not-found' })),
  fetchThreads: vi.fn(async () => ({ kind: 'ok', threads: [], hasMore: false })),
}));

import { fetchEntity } from '../../services/story';
import { ChapterCastAndThreadsFields } from './ChapterCastAndThreadsFields';
import type { ChapterBlueprintContent } from './types';

function makeChapter(overrides: Partial<ChapterBlueprintContent> = {}): ChapterBlueprintContent {
  return {
    kind: 'chapter',
    title: '第3章',
    purpose: '',
    goals: [],
    direction: '',
    outline: [],
    conflict_and_emotion: '',
    author_notes: '',
    pov_entity_id: 'ent_shen',
    participant_entity_ids: ['ent_gu'],
    references: [],
    thread_plans: [],
    ...overrides,
  };
}

const ACTORS = [
  { id: 'ent_shen', name: '沈青' },
  { id: 'ent_gu', name: '顾遥' },
  { id: 'ent_lu', name: '陆远' },
];

describe('ChapterCastAndThreadsFields', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('keeps cast and thread pickers collapsed by default and opens them on demand', () => {
    render(
      <ChapterCastAndThreadsFields
        projectId="alpha"
        content={makeChapter()}
        actors={ACTORS}
        onChange={vi.fn()}
      />,
    );

    const castToggle = screen.getByRole('button', { name: '+ 管理人物' });
    const threadToggle = screen.getByRole('button', { name: '+ 关联故事线' });
    expect(castToggle.getAttribute('aria-expanded')).toBe('false');
    expect(threadToggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByLabelText('搜索人物')).toBeNull();
    expect(screen.queryByLabelText('选择故事线')).toBeNull();

    fireEvent.click(castToggle);
    expect(screen.getByRole('button', { name: '收起人物管理' }).getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByLabelText('搜索人物')).toBeTruthy();
    expect(document.getElementById(castToggle.getAttribute('aria-controls')!)).toBeTruthy();

    fireEvent.click(threadToggle);
    expect(screen.getByRole('button', { name: '收起故事线' }).getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByLabelText('选择故事线')).toBeTruthy();
    expect(document.getElementById(threadToggle.getAttribute('aria-controls')!)).toBeTruthy();
  });

  it('moves an onstage character to mentioned-only without duplicating them', () => {
    const onChange = vi.fn();
    render(
      <ChapterCastAndThreadsFields
        projectId="alpha"
        content={makeChapter({ participant_entity_ids: ['ent_gu'] })}
        actors={ACTORS}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '+ 管理人物' }));
    expect(screen.getByText('只在对话或回忆里提到，不会误报为已故人物出场')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '标记仅提及人物：顾遥' }));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        participant_entity_ids: [],
        mentioned_entity_ids: ['ent_gu'],
      }),
    );
  });

  it('moves a mentioned-only character to onstage and clears empty mentioned_entity_ids', () => {
    const onChange = vi.fn();
    render(
      <ChapterCastAndThreadsFields
        projectId="alpha"
        content={makeChapter({
          participant_entity_ids: [],
          mentioned_entity_ids: ['ent_lu'],
        })}
        actors={ACTORS}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '+ 管理人物' }));
    expect(screen.getByRole('button', { name: '标记仅提及人物：陆远' }).hasAttribute('disabled')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '加入出场人物：陆远' }));

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        participant_entity_ids: ['ent_lu'],
        mentioned_entity_ids: undefined,
      }),
    );
  });

  it('removes a mentioned-only chip cleanly and clears the field when empty', () => {
    const onChange = vi.fn();
    render(
      <ChapterCastAndThreadsFields
        projectId="alpha"
        content={makeChapter({
          mentioned_entity_ids: ['ent_lu'],
        })}
        actors={ACTORS}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '移除仅提及人物：陆远' }));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        mentioned_entity_ids: undefined,
      }),
    );
  });

  it('resolves mentioned-only actor names outside the initial actor list', async () => {
    vi.mocked(fetchEntity).mockResolvedValue({
      kind: 'ok',
      entity: { id: 'ent_ghost_61', name: '故去的师父', kind: 'character', status: 'deceased' } as never,
    });

    render(
      <ChapterCastAndThreadsFields
        projectId="alpha"
        content={makeChapter({
          mentioned_entity_ids: ['ent_ghost_61'],
        })}
        actors={ACTORS}
        onChange={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(fetchEntity).toHaveBeenCalledWith('alpha', 'ent_ghost_61');
    });
    expect(await screen.findByText(/仅提及：故去的师父/)).toBeTruthy();
  });
});
