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

    const beatsDisclosure = screen.getByTestId('chapter-beats-disclosure') as HTMLDetailsElement;
    expect(beatsDisclosure.open).toBe(false);
    fireEvent.click(beatsDisclosure.querySelector('summary')!);
    fireEvent.click(screen.getByRole('button', { name: '+ 添加场景' }));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        scene_beats: [
          expect.objectContaining({
            beat_kind: 'scene',
          }),
        ],
      }),
    );
  });

  it('排满 16 场时仍能调整顺序，避免继续添加后保存失败', () => {
    const chapter = sampleChapter();
    chapter.scene_beats = Array.from({ length: 16 }, (_, index) => ({
      id: 's' + index, beat_kind: 'scene', title: '雨夜', subtext: '',
    }));
    const onChange = vi.fn();
    render(<ChapterBlueprintFields content={chapter} onChange={onChange} />);
    fireEvent.click(screen.getByTestId('chapter-beats-disclosure').querySelector('summary')!);
    expect((screen.getByRole('button', { name: '+ 添加场景' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/本章已有 16 场/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '上移第 16 场' }));
    expect(onChange.mock.calls[0][0].scene_beats[14].id).toBe('s15');
  });

  it('同一场的原文和情绪在蓝图里可继续编辑，也能改写类型', () => {
    const chapter = sampleChapter();
    const scene = {
      id: 'dinner', beat_kind: '余韵', title: '饭后', action: '父亲坐了下来。', outcome: '女儿把包挂上椅背。',
      emotion: '松了口气', subtext: '不着急了',
    };
    chapter.scene_beats = [scene];
    const onChange = vi.fn();
    render(<ChapterBlueprintFields content={chapter} onChange={onChange} />);
    fireEvent.click(screen.getByTestId('chapter-beats-disclosure').querySelector('summary')!);
    expect(screen.getByDisplayValue(scene.outcome)).toBeTruthy();
    expect(screen.getByDisplayValue(scene.action)).toBeTruthy();
    expect(screen.getByDisplayValue(scene.emotion)).toBeTruthy();
    fireEvent.change(screen.getByDisplayValue('余韵'), { target: { value: '转场' } });
    expect(onChange).toHaveBeenCalledWith({ ...chapter, scene_beats: [{ ...scene, beat_kind: '转场' }] });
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

    const beatsDisclosure = screen.getByTestId('chapter-beats-disclosure') as HTMLDetailsElement;
    fireEvent.click(beatsDisclosure.querySelector('summary')!);
    expect(screen.getByLabelText('第 1 场的主要人物')).toBeTruthy();
  });

  it('drops the jump bar, collapses secondary disclosures when clean, and keeps Chinese labels', () => {
    const chapter = sampleChapter();
    chapter.mentioned_entity_ids = ['ent_master'];
    render(
      <ChapterBlueprintFields
        projectId="alpha"
        chapterId="ch_8"
        content={chapter}
        actors={[{ id: 'ent_shen', name: '沈青' }, { id: 'ent_lu', name: '陆远' }]}
        onChange={vi.fn()}
      />,
    );

    expect(screen.queryByRole('navigation', { name: '章节蓝图分段跳转' })).toBeNull();
    expect(screen.getByRole('textbox', { name: '本章目的' })).toBeTruthy();

    const beatsDisclosure = screen.getByTestId('chapter-beats-disclosure') as HTMLDetailsElement;
    const continuityDisclosure = screen.getByTestId('chapter-continuity-disclosure') as HTMLDetailsElement;
    const notesDisclosure = screen.getByTestId('chapter-notes-disclosure') as HTMLDetailsElement;
    expect(beatsDisclosure.open).toBe(false);
    expect(continuityDisclosure.open).toBe(false);
    expect(notesDisclosure.open).toBe(false);
    expect(document.body.textContent).not.toContain('Scene Beats');
    expect(document.body.textContent).not.toContain('仅提及 1 人');
    expect(document.body.textContent).toContain('仅提及：');
  });

  it('auto-opens the continuity disclosure when continuity status is stale', () => {
    render(
      <ChapterBlueprintFields
        projectId="alpha"
        chapterId="ch_8"
        content={sampleChapter()}
        continuityStatus={{
          state: 'predecessor_changed',
          reason: '上一章出口已变化，请重新核对入场状态。',
          warnings: [],
        }}
        onChange={vi.fn()}
      />,
    );

    const continuityDisclosure = screen.getByTestId('chapter-continuity-disclosure') as HTMLDetailsElement;
    expect(continuityDisclosure.open).toBe(true);
    expect(continuityDisclosure.querySelector('summary')?.textContent).toContain('需重新核对');
  });
});

it('章节的插入点随作品和章号恢复，不按标题匹配', () => {
  const chapter = { ...sampleChapter(), direction:'父亲把碗推过去。', pov_entity_id:'', participant_entity_ids:[] };
  const show = (id: string) => render(<ChapterBlueprintFields projectId="writing" chapterId={id} content={chapter} onChange={vi.fn()} />);
  const area = () => screen.getByLabelText('这一章会发生什么') as HTMLTextAreaElement;
  const first = show('one');
  area().setSelectionRange(3, 3);
  fireEvent.select(area());
  first.unmount();
  const other = show('two');
  expect(area().selectionEnd).not.toBe(3);
  other.unmount();
  show('one');
  expect(area().selectionEnd).toBe(3);
});
