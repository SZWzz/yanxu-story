import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    fetchChapterCognitionGaps: vi.fn(),
  };
});

import { fetchChapterCognitionGaps } from './services';
import { ChapterBlueprintFields } from './ChapterBlueprintFields';
import type { ChapterBlueprintContent } from './types';

function sampleChapter(): ChapterBlueprintContent {
  return {
    kind: 'chapter',
    title: '第8章',
    purpose: '',
    goals: [],
    direction: '',
    outline: [],
    conflict_and_emotion: '',
    author_notes: '',
    pov_entity_id: 'ent_shen',
    participant_entity_ids: ['ent_gu', 'ent_lu'],
    references: [],
    thread_plans: [],
  };
}

describe('ChapterBlueprintFields scene beats and cognition gaps', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('loads cognition gaps for onstage characters and allows adding scene beats', async () => {
    const onChange = vi.fn();
    vi.mocked(fetchChapterCognitionGaps).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'alpha',
        chapter_id: 'ch_8',
        onstage_entity_ids: ['ent_shen', 'ent_lu'],
        gap_count: 1,
        items: [
          {
            record_type: 'thread',
            record_id: 'th_1',
            record_label: '青铜印信',
            has_gap: true,
            reader_disclosed: false,
            hints: [
              {
                entity_id: 'ent_lu',
                entity_name: '陆远',
                stance: 'unaware',
                stance_label: '明确不知情',
                content: '对白中不可说破',
              },
            ],
          },
        ],
        prompt_block: '<onstage-cognition-gaps>...</onstage-cognition-gaps>',
      },
    });

    render(
      <ChapterBlueprintFields
        projectId="alpha"
        chapterId="ch_8"
        content={sampleChapter()}
        onChange={onChange}
      />,
    );

    await waitFor(() => {
      expect(fetchChapterCognitionGaps).toHaveBeenCalledWith(
        'alpha',
        expect.objectContaining({ chapterId: 'ch_8' }),
        expect.any(AbortSignal),
      );
    });
    const gapBox = await screen.findByTestId('chapter-cognition-gaps');
    expect(gapBox.textContent).toContain('陆远');
    expect(gapBox.textContent).toContain('青铜印信');
    expect(gapBox.textContent).toContain('明确不知情');

    fireEvent.click(screen.getByRole('button', { name: '+ 添加节拍' }));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        scene_beats: [
          expect.objectContaining({
            beat_kind: 'conflict',
          }),
        ],
      }),
    );
  });

  it('passes actors to scene beats so authors can assign active character per beat', () => {
    const chapter = sampleChapter();
    chapter.scene_beats = [
      {
        id: 'beat_1',
        beat_kind: 'conflict',
        title: '对峙',
        subtext: '',
        active_entity_id: null,
      },
    ];
    render(
      <ChapterBlueprintFields
        projectId="alpha"
        chapterId="ch_8"
        content={chapter}
        actors={[{ id: 'ent_shen', name: '沈青' }, { id: 'ent_lu', name: '陆远' }]}
        onChange={vi.fn()}
      />,
    );

    expect(screen.getByText('节拍 1 主导角色')).toBeTruthy();
  });
});
