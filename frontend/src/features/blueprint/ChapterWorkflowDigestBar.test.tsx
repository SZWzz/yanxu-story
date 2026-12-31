import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    fetchObservationDigest: vi.fn(),
    runObservationDigestSettlements: vi.fn(),
  };
});
vi.mock('../../services/retrieval', async () => {
  const actual = await vi.importActual<typeof import('../../services/retrieval')>('../../services/retrieval');
  return {
    ...actual,
    saveStoryProject: vi.fn(),
  };
});

import { ChapterActions } from '../chapters/ChapterActions';
import { ChapterWorkflowDigestBar } from './ChapterWorkflowDigestBar';
import * as services from './services';
import { saveStoryProject } from '../../services/retrieval';
import type { ObservationDigest } from './types';

function makeDigest(overrides: Partial<ObservationDigest> = {}): ObservationDigest {
  return {
    project_id: 'proj-1',
    drafting_cadence_mode: 'continuous_draft',
    pending_settlement_chapter_count: 2,
    pending_settlement_chapter_ids: ['ch-1', 'ch-2'],
    unwaived_observation_count: 3,
    unwaived_observation_counts: { seam: 1, style: 1, blind_reader: 1 },
    pending_canon_proposal_count: 1,
    blocking_review_prompt: false,
    actions: ['run_settlements_batch'],
    generated_at: '2026-12-30T00:00:00+00:00',
    ...overrides,
  };
}

describe('ChapterWorkflowDigestBar', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('把待回顾、原提醒、待审设定分别送到对应的章和提案', async () => {
    const actions = { projectId: 'proj-1', sessionId: null, task: vi.fn(), workflow: vi.fn(), open: vi.fn(), document: vi.fn() };
    vi.mocked(services.fetchObservationDigest).mockResolvedValue({ kind: 'ok', value: makeDigest({
      chapter_titles: { 'ch-1': '雾', 'ch-2': '船' },
      observations: [{ kind: 'blind_reader', chapter_id: 'ch-2', audit_id: 'au', finding_id: 'fi', message: '过渡太快' }],
      pending_canon_proposal_ids: ['original'],
    }) });
    render(<ChapterActions.Provider value={actions}><ChapterWorkflowDigestBar projectId="proj-1" /></ChapterActions.Provider>);
    fireEvent.click(await screen.findByRole('button', { name: '回顾《雾》' }));
    fireEvent.click(screen.getByRole('button', { name: '盲读《船》' }));
    fireEvent.click(screen.getByRole('button', { name: '审阅设定提案' }));
    expect(actions.workflow.mock.calls).toEqual([['ch-1', 'continuity'], ['ch-2', 'review']]);
    expect(actions.open).toHaveBeenCalledWith({ kind: 'version-proposals', proposalId: 'original' });
  });

  it('renders aggregated counts and triggers batch settlements', async () => {
    vi.mocked(services.fetchObservationDigest).mockResolvedValue({ kind: 'ok', value: makeDigest() });
    vi.mocked(services.runObservationDigestSettlements).mockResolvedValue({
      kind: 'ok',
      value: { items: [], total_settled: 2, total_skipped: 0, total_failed: 0, limit: 6 },
    });
    const onSettled = vi.fn();
    render(<ChapterWorkflowDigestBar projectId="proj-1" onSettled={onSettled} />);
    await waitFor(() => {
      expect(screen.getByTestId('digest-pending-settlements').textContent).toBe('2');
    });
    expect(screen.getByTestId('digest-unwaived-observations').textContent).toBe('3');
    expect(screen.getByTestId('digest-pending-proposals').textContent).toBe('1');
    expect(screen.getByTestId('digest-observation-breakdown').textContent).toContain('盲读 1');
    expect(screen.getByTestId('digest-cadence-mode-badge').textContent).toContain('连续草稿模式');

    fireEvent.click(screen.getByRole('button', { name: '补齐章末回顾' }));
    await waitFor(() => {
      expect(services.runObservationDigestSettlements).toHaveBeenCalledWith('proj-1');
      expect(screen.getByRole('status').textContent).toContain('成功 2 章');
      expect(onSettled).toHaveBeenCalledTimes(1);
    });
  });

  it('switches the drafting cadence mode and reports the new mode', async () => {
    vi.mocked(services.fetchObservationDigest).mockResolvedValue({
      kind: 'ok',
      value: makeDigest({ drafting_cadence_mode: 'single_polish', blocking_review_prompt: true }),
    });
    vi.mocked(saveStoryProject).mockResolvedValue({
      kind: 'ok',
      settings: {
        id: 'proj-1',
        name: '测试',
        description: '',
        isImplicit: false,
        draftingCadenceMode: 'continuous_draft',
      },
    });
    const onModeChanged = vi.fn();
    render(<ChapterWorkflowDigestBar projectId="proj-1" onModeChanged={onModeChanged} />);
    await waitFor(() => {
      expect(screen.getByTestId('digest-cadence-mode-badge').textContent).toContain('逐章精修模式');
    });
    fireEvent.click(screen.getByRole('button', { name: '切换到连续草稿模式' }));
    await waitFor(() => {
      expect(saveStoryProject).toHaveBeenCalledWith('proj-1', { draftingCadenceMode: 'continuous_draft' });
      expect(onModeChanged).toHaveBeenCalledWith('continuous_draft');
      expect(screen.getByTestId('digest-cadence-mode-badge').textContent).toContain('连续草稿模式');
    });
  });

  it('refetches when refreshToken increments and clears stale digest on projectId change', async () => {
    vi.mocked(services.fetchObservationDigest)
      .mockResolvedValueOnce({ kind: 'ok', value: makeDigest({ pending_settlement_chapter_count: 2 }) })
      .mockResolvedValueOnce({ kind: 'ok', value: makeDigest({ pending_settlement_chapter_count: 0 }) })
      .mockImplementationOnce(() => new Promise(() => {}));
    const { rerender } = render(<ChapterWorkflowDigestBar projectId="proj-1" refreshToken={0} />);
    await waitFor(() => {
      expect(screen.getByTestId('digest-pending-settlements').textContent).toBe('2');
    });

    rerender(<ChapterWorkflowDigestBar projectId="proj-1" refreshToken={1} />);
    await waitFor(() => {
      expect(screen.getByTestId('digest-pending-settlements').textContent).toBe('0');
    });

    rerender(<ChapterWorkflowDigestBar projectId="proj-2" refreshToken={1} />);
    await waitFor(() => {
      expect(screen.queryByTestId('digest-counts')).toBeNull();
    });
  });
});
