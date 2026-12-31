import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { noteWorkflowTool } from '../../state/chapterWorkflowChanges';

import { ChapterSettlementPanel } from './ChapterSettlementPanel';
import { ChapterActions } from '../chapters/ChapterActions';
import { ChapterWorkflowDigestBar } from './ChapterWorkflowDigestBar';
import * as services from './services';
import type { ChapterSettlementRecord } from './types';

vi.mock('./services', async () => {
  const actual = await vi.importActual<typeof import('./services')>('./services');
  return {
    ...actual,
    fetchChapterSettlement: vi.fn(),
    runChapterSettlement: vi.fn(),
    saveAuthorSettlement: vi.fn(),
    proposeCanonFromSettlement: vi.fn(),
    fetchObservationDigest: vi.fn(),
    runObservationDigestSettlements: vi.fn(),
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
  afterEach(() => { vi.unstubAllGlobals(); });
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('智能体暂存后在回顾里直接核对，作者明确采用后回显，刷新不会要求重做', async () => {
    const current = makeRecord();
    const action = { action_id: 'resync_fact_1', type: 'record_fact', predicate: 'settlement_fact',
      subject_entity_id: 'book', object_value: '账册染血' };
    const row = { id: 'prop-1', project_id: 'proj-1', kind: 'story_changeset',
      actor: 'continuity:settlement_resync', operation_id: 'continuity:settlement_resync:ch-1:settle-1',
      payload: { actions: [action], source_fingerprint: 'fp', scope: { project_id: 'proj-1' } } };
    const writes = vi.fn();
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      if (url.includes('/validate?')) return Response.json({
        status: 'valid', proposal_id: row.id, source_fingerprint: 'fp',
        settlement_review: { chapter_id: 'ch-1', settlement_id: current.id, chapter_title: '第二章',
          targets: { resync_fact_1: '账册' } },
        actions: [{ action_id: action.action_id, type: action.type, after: action }],
      });
      if (url !== '/api/story/proposals/prop-1?project_id=proj-1') return new Response(null, {status:404});
      if (init.method === 'PATCH') {
        writes(JSON.parse(String(init.body)));
        current.canon_proposal = { proposal_id: row.id, status: 'committed', remaining_count: 0 };
        return Response.json({ proposal: { ...row, status: 'committed' }, commit: { id: 'saved' } });
      }
      return Response.json({ ...row, status: 'pending' });
    }));
    vi.mocked(services.fetchChapterSettlement).mockImplementation(async () => ({ kind: 'ok', value: {
      project_id: 'proj-1', chapter_id: 'ch-1', effective_settlement: { ...current }, latest_settlement: current, history: [],
    } }));
    render(<ChapterSettlementPanel projectId="proj-1" chapterId="ch-1" />);
    await screen.findByRole('button', { name: '生成设定提案' });
    current.canon_proposal = { proposal_id: row.id, status: 'pending', remaining_count: 1 };
    act(() => noteWorkflowTool('proj-1', { type: 'tool_finished', sequence: 2, status: 'succeeded',
      payload: { tool_name: 'propose_canon_from_settlement', result: { project_id: 'proj-1', chapter_id: 'ch-1', status: 'staged' } },
    }));
    fireEvent.click(await screen.findByRole('button', { name: '就地审阅' }));
    const accept = await screen.findByRole('button', { name: '采用并写入设定' });
    expect(screen.getByTestId('version-canon-proposal-detail').textContent).toContain('账册染血');
    expect(writes).not.toHaveBeenCalled();
    fireEvent.click(accept);
    await screen.findByText('已采用并更新设定。');
    fireEvent.click(screen.getByRole('button', { name: '刷新回顾' }));
    await screen.findByText('已采用并更新设定。');
    expect(writes).toHaveBeenCalledExactlyOnceWith({ status: 'accepted' });
    expect(services.proposeCanonFromSettlement).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: '生成设定提案' })).toBeNull();
  });

  it('部分采用、驳回后仍能整理剩余变更，失效或串章提案不能采用', async () => {
    const current = makeRecord({ canon_proposal: { proposal_id: 'prop-1', status: 'committed', remaining_count: 1 } });
    vi.mocked(services.fetchChapterSettlement).mockImplementation(async () => ({ kind: 'ok', value: {
      project_id: 'proj-1', chapter_id: 'ch-1', effective_settlement: { ...current }, latest_settlement: current, history: [],
    } }));
    vi.stubGlobal('fetch', vi.fn(async () => Response.json({
      id: 'prop-3', project_id: 'proj-1', kind: 'story_changeset', status: 'pending', payload: {},
      actor: 'continuity:settlement_resync', operation_id: 'continuity:settlement_resync:other:settle-1',
    })));
    render(<ChapterSettlementPanel projectId="proj-1" chapterId="ch-1" />);
    await screen.findByText(/仍有 1 项/);
    expect(screen.getByRole('button', { name: '生成设定提案' })).toBeTruthy();
    current.canon_proposal = { proposal_id: 'prop-2', status: 'rejected', remaining_count: 1 };
    fireEvent.click(screen.getByRole('button', { name: '刷新回顾' }));
    await screen.findByText(/已驳回/);
    expect(screen.getByRole('button', { name: '生成设定提案' })).toBeTruthy();
    current.canon_proposal = { proposal_id: 'prop-3', status: 'pending', remaining_count: 1 };
    fireEvent.click(screen.getByRole('button', { name: '刷新回顾' }));
    fireEvent.click(await screen.findByRole('button', { name: '就地审阅' }));
    await screen.findByText(/无法核对这份设定提案/);
    expect(screen.queryByRole('button', { name: '采用并写入设定' })).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('只对当前展示的有效回顾提案，支持查看未匹配项并直达审阅', async () => {
    const current = makeRecord();
    const open = vi.fn();
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({ kind: 'ok', value: {
      project_id: 'proj-1', chapter_id: 'ch-1', effective_settlement: current, latest_settlement: current, history: [],
    } });
    vi.mocked(services.proposeCanonFromSettlement).mockResolvedValue({
      kind: 'ok', proposal: { proposal_id: 'prop-2', kind: 'story_changeset', status: 'pending' },
      settlement_id: current.id, unmatched_items: [{ kind: 'new_fact', text: '余安抵达渡口' }],
    });
    render(<ChapterActions.Provider value={{ projectId: 'proj-1', sessionId: null, open,
      task: vi.fn(), workflow: vi.fn(), document: vi.fn() }}>
      <ChapterSettlementPanel projectId="proj-1" chapterId="ch-1" />
    </ChapterActions.Provider>);
    fireEvent.click(await screen.findByRole('button', { name: '生成设定提案' }));
    expect(services.proposeCanonFromSettlement).toHaveBeenCalledWith('proj-1', 'ch-1', current.id);
    await screen.findByText('余安抵达渡口');
    expect(open).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('canon-sync-proposal-link'));
    expect(open).toHaveBeenCalledWith({ kind: 'version-proposals', proposalId: 'prop-2' });
    fireEvent.click(screen.getByRole('button', { name: '修订回顾' }));
    expect(screen.queryByText('生成设定提案')).toBeNull();
    expect(screen.queryByTestId('canon-sync-proposal-link')).toBeNull();
  });

  it('作者回顾仍生效时，重新生成后不能把自动回顾当作提案来源', async () => {
    const author = makeRecord({ id: 'author-1', status: 'author_edited', origin: 'author' });
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({ kind: 'ok', value: {
      project_id: 'proj-1', chapter_id: 'ch-1', effective_settlement: author, latest_settlement: author, history: [],
    } });
    vi.mocked(services.runChapterSettlement).mockResolvedValue({ kind: 'ok', settlement: makeRecord() });
    vi.mocked(services.proposeCanonFromSettlement).mockResolvedValue({
      kind: 'ok', proposal: null, unmatched_items: [], settlement_id: author.id,
    });
    render(<ChapterSettlementPanel projectId="proj-1" chapterId="ch-1" />);
    await screen.findByText('渡口茶棚');
    fireEvent.click(screen.getByRole('button', { name: '生成章末回顾' }));
    await waitFor(() => expect(services.fetchChapterSettlement).toHaveBeenCalledTimes(2));
    fireEvent.click(await screen.findByRole('button', { name: '生成设定提案' }));
    expect(services.proposeCanonFromSettlement).toHaveBeenCalledWith('proj-1', 'ch-1', author.id);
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

    await screen.findByText('正文已修改，回顾待更新');
    expect(screen.queryByText('已生成章末回顾')).toBeNull();
    expect(screen.queryByTestId('settlement-latest-notice')).toBeNull();
    expect(screen.queryByText('生成设定提案')).toBeNull();
    const history = screen.getByText('渡口茶棚').closest('details');
    expect(history?.open).toBe(false);
    fireEvent.click(screen.getByText('查看旧版回顾'));
    expect(history?.open).toBe(true);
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
      expect(screen.getByText('尚无可用的章末回顾')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: '生成章末回顾' }));
    await waitFor(() => {
      expect(screen.getByTestId('settlement-error').textContent).toContain('模型服务暂不可用');
    });
  });

  it('其他入口生成、修订和批量回顾时同步重读，保留正在输入的回顾', async () => {
    const current = makeRecord();
    vi.mocked(services.fetchChapterSettlement).mockResolvedValue({ kind:'ok', value: {
      project_id:'proj-1', chapter_id:'ch-1', effective_settlement:current, latest_settlement:current, history:[],
    }});
    vi.mocked(services.runChapterSettlement).mockResolvedValue({kind:'ok', settlement:current});
    vi.mocked(services.saveAuthorSettlement).mockResolvedValue({kind:'ok', settlement:current});
    vi.mocked(services.fetchObservationDigest).mockResolvedValue({ kind:'ok', value:{
      project_id:'proj-1', pending_settlement_chapter_ids:['ch-1'], pending_settlement_chapter_count:1,
      pending_canon_proposal_count:0, unwaived_observation_count:0, unwaived_observation_counts:{seam:0, style:0, blind_reader:0},
      actions:['run_settlements_batch'], drafting_cadence_mode:'continuous_draft', blocking_review_prompt:false,
    } });
    vi.mocked(services.runObservationDigestSettlements).mockResolvedValue({ kind:'ok',
      value:{items:[], total_settled:1, total_failed:0, total_skipped:0, limit:1},
    });
    render(<>
      <ChapterSettlementPanel projectId="proj-1" chapterId="ch-1" />
      <ChapterWorkflowDigestBar projectId="proj-1" />
    </>);
    await screen.findByText('渡口茶棚');
    fireEvent.click(screen.getByRole('button',{name:/生成章末回顾/}));
    await waitFor(() => expect(services.fetchObservationDigest).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole('button',{name:'修订回顾'}));
    fireEvent.change(screen.getByLabelText('实际地点'), {target:{value:'作者未保存的修订'}});
    fireEvent.click(screen.getByRole('button',{name:'补齐章末回顾'}));
    await waitFor(() => expect(services.fetchChapterSettlement).toHaveBeenCalledTimes(2));
    expect((screen.getByLabelText('实际地点') as HTMLInputElement).value).toBe('作者未保存的修订');
    fireEvent.click(screen.getByRole('button',{name:'保存修订后的回顾'}));
    await waitFor(() => expect(services.fetchObservationDigest).toHaveBeenCalledTimes(4));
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

    fireEvent.click(screen.getByRole('button', { name: '修订回顾' }));
    const locationInput = screen.getByLabelText('实际地点');
    fireEvent.change(locationInput, { target: { value: '城南码头' } });
    fireEvent.click(screen.getByRole('button', { name: '保存修订后的回顾' }));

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
    expect(screen.getByText('作者修订的章末回顾')).toBeTruthy();
    expect(screen.getByText('城南码头')).toBeTruthy();
  });
});
