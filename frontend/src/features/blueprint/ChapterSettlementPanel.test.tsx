import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ChapterSettlementPanel } from './ChapterSettlementPanel';
import * as services from './services';
import type { ChapterSettlementRecord } from './types';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    fetchChapterSettlement: vi.fn(),
    runChapterSettlement: vi.fn(),
    saveAuthorSettlement: vi.fn(),
  };
});

function makeRecord(overrides: Partial<ChapterSettlementRecord> = {}): ChapterSettlementRecord {
  return {
    id: 'settle-1',
    project_id: 'proj-1',
    chapter_id: 'ch-1',
    chapter_revision_id: 'rev-1',
    based_on_content_hash: 'hash-1',
    origin: 'auto',
    status: 'settled',
    payload: {
      actual_exit_state: {
        time_anchor: '三更',
        location: '渡口茶棚',
        pov_knowledge: ['发现账册'],
        open_threads: ['船底叩击'],
        emotional_state: '戒备',
        hook: '灯笼熄灭',
      },
      deviations: ['未前往酒肆'],
      new_facts: ['账册染血'],
      resolved_threads: [],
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

describe('ChapterSettlementPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders effective settlement and pending notice without raw enum ids', async () => {
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'proj-1',
        chapter_id: 'ch-1',
        effective_settlement: makeRecord({ freshness: { state: 'stale', reason: 'content_hash_changed' } }),
        latest_settlement: makeRecord({ id: 'settle-2', status: 'pending', payload: { actual_exit_state: {}, deviations: [], new_facts: [], resolved_threads: [] } }),
        history: [],
      },
    });

    render(<ChapterSettlementPanel projectId="proj-1" chapterId="ch-1" />);

    await waitFor(() => {
      expect(screen.getByText('已自动结算')).toBeTruthy();
    });
    expect(screen.getByText('渡口茶棚')).toBeTruthy();
    expect(screen.getByText('已过期，正文已修改')).toBeTruthy();
    expect(screen.getByTestId('settlement-latest-notice').textContent).toContain('待结算');
    expect(document.body.textContent).not.toContain('author_edited');
    expect(document.body.textContent).not.toContain('content_hash_changed');
  });

  it('surfaces explicit error when run settlement fails', async () => {
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'proj-1',
        chapter_id: 'ch-1',
        effective_settlement: null,
        latest_settlement: null,
        history: [],
      },
    });
    vi.mocked(services.runChapterSettlement).mockResolvedValue({
      kind: 'failed',
      code: 'provider_unavailable',
      message: '未配置可用模型服务。',
    });

    render(<ChapterSettlementPanel projectId="proj-1" chapterId="ch-1" />);
    await waitFor(() => {
      expect(screen.getByText('暂无有效结算')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: '生成正文结算' }));
    await waitFor(() => {
      expect(screen.getByTestId('settlement-error').textContent).toContain('模型服务暂不可用');
    });
  });

  it('allows author to edit and save settlement as author_edited', async () => {
    const onSettled = vi.fn();
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({
      kind: 'ok',
      value: {
        project_id: 'proj-1',
        chapter_id: 'ch-1',
        effective_settlement: makeRecord(),
        latest_settlement: makeRecord(),
        history: [],
      },
    });
    vi.mocked(services.saveAuthorSettlement).mockResolvedValue({
      kind: 'ok',
      settlement: makeRecord({
        id: 'settle-author',
        origin: 'author',
        status: 'author_edited',
        payload: {
          actual_exit_state: {
            time_anchor: '三更',
            location: '城南码头',
            pov_knowledge: ['发现账册'],
            open_threads: ['船底叩击'],
            emotional_state: '戒备',
            hook: '灯笼熄灭',
          },
          deviations: ['未前往酒肆'],
          new_facts: ['账册染血'],
          resolved_threads: [],
        },
      }),
    });

    render(<ChapterSettlementPanel projectId="proj-1" chapterId="ch-1" onSettled={onSettled} />);
    await waitFor(() => {
      expect(screen.getByText('渡口茶棚')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: '修正结算' }));
    const locationInput = screen.getByLabelText('实际地点');
    fireEvent.change(locationInput, { target: { value: '城南码头' } });
    fireEvent.click(screen.getByRole('button', { name: '保存作者修正结算' }));

    await waitFor(() => {
      expect(services.saveAuthorSettlement).toHaveBeenCalledWith(
        'proj-1',
        'ch-1',
        expect.objectContaining({
          actual_exit_state: expect.objectContaining({ location: '城南码头' }),
        }),
      );
    });
    expect(onSettled).toHaveBeenCalledTimes(1);
    expect(screen.getByText('作者修正结算')).toBeTruthy();
    expect(screen.getByText('城南码头')).toBeTruthy();
  });
});
