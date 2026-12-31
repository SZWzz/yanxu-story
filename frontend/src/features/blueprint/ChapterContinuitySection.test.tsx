import { fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { useChapterWorkflowChanges } from '../../state/chapterWorkflowChanges';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    fetchChapterSettlement: vi.fn(),
    proposeCanonFromSettlement: vi.fn(),
  };
});

import { ChapterContinuitySection } from './ChapterContinuitySection';
import * as services from './services';
import type { ChapterBlueprintContent, ChapterSettlementRecord } from './types';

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

function makeSettlement(overrides: Partial<ChapterSettlementRecord> = {}): ChapterSettlementRecord {
  return {
    id: 'settle-1',
    project_id: 'proj-1',
    chapter_id: 'ch-1',
    chapter_revision_id: 'rev-1',
    based_on_content_hash: 'hash-1',
    origin: 'auto',
    status: 'settled',
    payload: {
      actual_exit_state: {},
      deviations: [],
      new_facts: ['账册染血'],
      resolved_threads: ['渡口暗号'],
    },
    error_code: '',
    error_message: '',
    model: 'stub',
    provider: 'openai',
    created_at: '2026-12-29T10:00:00+00:00',
    updated_at: '2026-12-29T10:00:00+00:00',
    freshness: { state: 'fresh', reason: '' },
    ...overrides,
  };
}

describe('ChapterContinuitySection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });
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
          reason: '上一章的蓝图已更新，请核对本章的章首情况。',
          warnings: ['请核对上一章的章末安排。'],
        }}
        onChange={onChange}
      />,
    );

    const banner = screen.getByTestId('continuity-stale-banner');
    expect(banner.textContent).toContain('上一章的蓝图已更新');
    expect(document.body.textContent).toContain('蓝图中的章末安排');
    expect(document.body.textContent).not.toContain('predecessor_changed');
    expect(document.body.textContent).not.toContain('blueprint_exit');

    fireEvent.click(screen.getByRole('button', { name: '沿用上一章结尾' }));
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

  it('shows stale guidance instead of the canon-sync button when the settlement is stale', async () => {
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'proj-1',
        chapter_id: 'ch-1',
        effective_settlement: makeSettlement({ freshness: { state: 'stale', reason: 'content_hash_changed' } }),
        latest_settlement: makeSettlement({ freshness: { state: 'stale', reason: 'content_hash_changed' } }),
        history: [],
      },
    });
    render(
      <ChapterContinuitySection
        projectId="proj-1"
        chapterId="ch-1"
        content={baseChapter()}
        onChange={vi.fn()}
      />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('canon-sync-stale-guidance').textContent).toContain('请先重新生成章末回顾，再同步设定');
    });
    expect(screen.queryByRole('button', { name: '生成设定提案' })).toBeNull();
  });

  it('offers the canon-sync button for a fresh settlement with new facts and triggers the proposal', async () => {
    const { result } = renderHook(() => useChapterWorkflowChanges('proj-1', 'digest'));
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'proj-1',
        chapter_id: 'ch-1',
        effective_settlement: makeSettlement(),
        latest_settlement: makeSettlement(),
        history: [],
      },
    });
    vi.mocked(services.proposeCanonFromSettlement).mockResolvedValue({
      kind: 'ok',
      proposal: { proposal_id: 'proposal-1', kind: 'story_changeset', status: 'pending' },
      unmatched_items: [],
      link: 'yanxu://version/proposals?proposal=proposal-1',
      settlement_id: 'settle-1',
    });
    const onOpenProposalLink = vi.fn();
    render(
      <ChapterContinuitySection
        projectId="proj-1"
        chapterId="ch-1"
        content={baseChapter()}
        onOpenProposalLink={onOpenProposalLink}
        onChange={vi.fn()}
      />,
    );
    const button = await screen.findByRole('button', { name: '生成设定提案' });
    fireEvent.click(button);
    await waitFor(() => {
      expect(services.proposeCanonFromSettlement).toHaveBeenCalledWith('proj-1', 'ch-1', 'settle-1');
      expect(screen.getByTestId('canon-sync-notice').textContent).toContain('待作者采用');
      expect(screen.getByTestId('canon-sync-notice').textContent).toContain('设定尚未修改');
    });
    const linkButton = screen.getByTestId('canon-sync-proposal-link');
    await waitFor(() => expect(result.current[0]).toBe(1));
    fireEvent.click(linkButton);
    expect(onOpenProposalLink).toHaveBeenCalledWith('yanxu://version/proposals?proposal=proposal-1');
  });

  it('renders unmatched_items when proposal is null and translates item kinds', async () => {
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'proj-1',
        chapter_id: 'ch-1',
        effective_settlement: makeSettlement(),
        latest_settlement: makeSettlement(),
        history: [],
      },
    });
    vi.mocked(services.proposeCanonFromSettlement).mockResolvedValue({
      kind: 'ok',
      proposal: null,
      unmatched_items: [
        { kind: 'new_fact', text: '旧码头暗门已开启', message: '未找到对应实体' },
        { kind: 'resolved_thread', text: '渡口暗号', reason: '无匹配故事线' },
      ],
      message: '暂时无法判断该更新哪些设定，请核对未匹配的内容。',
      settlement_id: 'settle-1',
    });
    render(
      <ChapterContinuitySection
        projectId="proj-1"
        chapterId="ch-1"
        content={baseChapter()}
        onChange={vi.fn()}
      />,
    );
    fireEvent.click(await screen.findByRole('button', { name: '生成设定提案' }));
    const unmatched = await screen.findByTestId('canon-sync-unmatched-list');
    expect(unmatched.hasAttribute('open')).toBe(true);
    expect(unmatched.textContent).toContain('新事实');
    expect(unmatched.textContent).toContain('旧码头暗门已开启');
    expect(unmatched.textContent).toContain('已收束线索');
    expect(unmatched.textContent).toContain('渡口暗号');
    expect(unmatched.textContent).not.toContain('new_fact');
    expect(unmatched.textContent).not.toContain('resolved_thread');
    expect(screen.queryByTestId('canon-sync-proposal-link')).toBeNull();
  });

  it('translates non-pending proposal status and resets proposal state on chapter switch', async () => {
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'proj-1',
        chapter_id: 'ch-1',
        effective_settlement: makeSettlement(),
        latest_settlement: makeSettlement(),
        history: [],
      },
    });
    vi.mocked(services.proposeCanonFromSettlement).mockResolvedValue({
      kind: 'ok',
      proposal: { proposal_id: 'proposal-2', kind: 'story_changeset', status: 'committed' },
      unmatched_items: [],
      link: 'yanxu://version/proposals?proposal=proposal-2',
      settlement_id: 'settle-1',
    });
    const { rerender } = render(
      <ChapterContinuitySection
        projectId="proj-1"
        chapterId="ch-1"
        content={baseChapter()}
        onOpenProposalLink={vi.fn()}
        onChange={vi.fn()}
      />,
    );
    fireEvent.click(await screen.findByRole('button', { name: '生成设定提案' }));
    expect((await screen.findByTestId('canon-sync-notice')).textContent).toContain('已采用并更新设定');
    expect(screen.queryByTestId('canon-sync-proposal-link')).toBeNull();
    expect(screen.getByTestId('canon-sync-notice').textContent).not.toContain('尚未修改');

    rerender(
      <ChapterContinuitySection
        projectId="proj-1"
        chapterId="ch-2"
        content={baseChapter()}
        onOpenProposalLink={vi.fn()}
        onChange={vi.fn()}
      />,
    );
    await waitFor(() => {
      expect(screen.queryByTestId('canon-sync-notice')).toBeNull();
      expect(screen.queryByTestId('canon-sync-proposal-link')).toBeNull();
    });
  });
});
