import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ChapterContinuitySection } from './ChapterContinuitySection';
import type { ChapterBlueprintContent } from './types';

function baseChapter(): ChapterBlueprintContent {
  return {
    kind: 'chapter',
    title: '第2章',
    purpose: '',
    goals: [],
    direction: '',
    outline: [],
    conflict_and_emotion: '',
    author_notes: '',
    pov_entity_id: null,
    participant_entity_ids: [],
    references: [],
    thread_plans: [],
  };
}

describe('ChapterContinuitySection', () => {
  it('renders stale-handoff warning banner and syncs predecessor exit state into entry state', () => {
    const onChange = vi.fn();
    render(
      <ChapterContinuitySection
        content={baseChapter()}
        predecessorHandoff={{
          available: true,
          source_kind: 'blueprint_exit',
          chapter_id: 'ch_1',
          chapter_title: '第1章',
          blueprint_revision_id: 'bp_v2',
          settlement_id: null,
          exit_state: {
            time_anchor: '三更',
            location: '渡口茶棚',
            pov_knowledge: ['账册被调包'],
            open_threads: ['黑衣人去向'],
            emotional_state: '戒备',
            hook: '门外脚步停住',
          },
        }}
        continuityStatus={{
          state: 'predecessor_changed',
          reason: '上游章节蓝图已改版，当前承接引用可能已过期。',
          warnings: ['建议核对上游出口。'],
        }}
        onChange={onChange}
      />,
    );

    const banner = screen.getByTestId('continuity-stale-banner');
    expect(banner.textContent).toContain('上游章节蓝图已改版');
    expect(document.body.textContent).toContain('蓝图计划出口');
    expect(document.body.textContent).not.toContain('predecessor_changed');
    expect(document.body.textContent).not.toContain('blueprint_exit');

    fireEvent.click(screen.getByRole('button', { name: '同步上一章出口到入场' }));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        continuity: expect.objectContaining({
          transition_mode: 'direct',
          inherits_from: {
            chapter_id: 'ch_1',
            blueprint_revision_id: 'bp_v2',
            settlement_id: null,
          },
          entry_state: {
            time_anchor: '三更',
            location: '渡口茶棚',
            pov_knowledge: ['账册被调包'],
            open_threads: ['黑衣人去向'],
            emotional_state: '戒备',
          },
        }),
      }),
    );
  });
});
