import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../../services/story', async () => {
  const actual = await vi.importActual<typeof import('../../../services/story')>('../../../services/story');
  return {
    ...actual,
    fetchChapters: vi.fn(),
    fetchEntityResources: vi.fn(),
    recordEntityResourceDelta: vi.fn(),
    acceptStoryChangesetProposal: vi.fn(),
    rejectStoryChangesetProposal: vi.fn(),
  };
});

import {
  acceptStoryChangesetProposal,
  fetchChapters,
  fetchEntityResources,
  recordEntityResourceDelta,
} from '../../../services/story';
import { EntityResourceLedger } from './EntityResourceLedger';

describe('EntityResourceLedger', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
  });

  it('renders resource projection table and confirms pending story_changeset proposal', async () => {
    vi.mocked(fetchEntityResources)
      .mockResolvedValueOnce({
        kind: 'ok',
        ledger: {
          project_id: 'alpha',
          entity_id: 'ent_shen',
          up_to_chapter_id: null,
          cutoff_chapter_order: 7,
          items: [
            {
              resource_id: 'res_1',
              name: '通行火漆令',
              category: 'consumable',
              category_label: '消耗品 / 凭据',
              unit: '枚',
              value_after: '剩余 0 枚',
              quantity_after: 0,
              status_badge: 'depleted',
              status_label: '已耗尽',
              latest_chapter_id: 'ch_7',
              latest_chapter_title: '第 7 章',
              latest_evidence_paragraph: null,
              latest_note: '已交予守卫',
            },
          ],
          pending_proposals: [
            {
              proposal_id: 'prop_res_1',
              created_at: '2026-12-20T00:00:00Z',
              actions: [
                {
                  name: '半枚青铜印信',
                  category: 'item',
                  value_after: '已抵押给漕帮二当家',
                  status_badge: 'limited',
                  evidence_paragraph: 29,
                  note: '第 8 章典当',
                  chapter_id: 'ch_8',
                },
              ],
            },
          ],
        },
      })
      .mockResolvedValueOnce({
        kind: 'ok',
        ledger: {
          project_id: 'alpha',
          entity_id: 'ent_shen',
          up_to_chapter_id: null,
          cutoff_chapter_order: 8,
          items: [],
          pending_proposals: [],
        },
      });
    vi.mocked(acceptStoryChangesetProposal).mockResolvedValue({ kind: 'ok' });

    render(<EntityResourceLedger projectId="alpha" entityId="ent_shen" entityName="沈青" />);

    expect(await screen.findByText('通行火漆令')).toBeTruthy();
    expect(screen.getByText('已耗尽')).toBeTruthy();
    const proposalBox = screen.getByTestId('resource-pending-proposals');
    expect(proposalBox.textContent).toContain('半枚青铜印信');
    expect(proposalBox.textContent).not.toContain('story_changeset');
    expect(proposalBox.textContent).toContain('正典变更提案');

    fireEvent.click(screen.getByRole('button', { name: '确认入账并生成 Commit' }));

    await waitFor(() => {
      expect(acceptStoryChangesetProposal).toHaveBeenCalledWith('alpha', 'prop_res_1');
    });
    expect(recordEntityResourceDelta).not.toHaveBeenCalled();
  });

  it('surfaces fetch errors visibly with a retry button instead of swallowing them', async () => {
    vi.mocked(fetchEntityResources)
      .mockResolvedValueOnce({ kind: 'failed', detail: '数据库连接中断' })
      .mockResolvedValueOnce({
        kind: 'ok',
        ledger: {
          project_id: 'alpha',
          entity_id: 'ent_shen',
          up_to_chapter_id: null,
          cutoff_chapter_order: 1,
          items: [],
          pending_proposals: [],
        },
      });

    render(<EntityResourceLedger projectId="alpha" entityId="ent_shen" entityName="沈青" />);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('数据库连接中断');
    fireEvent.click(within(alert).getByRole('button', { name: '重新读取' }));
    await waitFor(() => expect(fetchEntityResources).toHaveBeenCalledTimes(2));
    expect(await screen.findByText('尚未登记随身物品、伤病或消耗品状态。')).toBeTruthy();
  });
});
