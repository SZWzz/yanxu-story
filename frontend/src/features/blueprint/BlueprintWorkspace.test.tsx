import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('./services', () => ({
  fetchBlueprintCurrent: vi.fn(),
  fetchBlueprintChapters: vi.fn(),
  fetchBlueprintOutline: vi.fn(),
  fetchBlueprintHistory: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', scope_key: 'book', items: [], next_cursor: null, has_more: false } })),
  fetchBlueprintDrafts: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', scope_key: 'book', items: [], next_cursor: null, has_more: false } })),
  fetchBlueprintDraft: vi.fn(),
  fetchChapterSettlement: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', chapter_id: 'ch_1', effective_settlement: null, latest_settlement: null, history: [] } })),
  runChapterSettlement: vi.fn(),
  saveAuthorSettlement: vi.fn(),
  fetchLatestSeamReview: vi.fn(async () => ({ kind: 'ok', value: { seam_review: null } })),
  runChapterSeamReview: vi.fn(),
  waiveSeamFinding: vi.fn(),
  fetchLatestBlindReader: vi.fn(async () => ({ kind: 'ok', value: { blind_reader: null } })),
  runChapterBlindReader: vi.fn(),
  fetchObservationDigest: vi.fn(async () => ({
    kind: 'ok',
    value: {
      project_id: 'alpha',
      drafting_cadence_mode: 'single_polish',
      pending_settlement_chapter_count: 0,
      pending_settlement_chapter_ids: [],
      unwaived_observation_count: 0,
      unwaived_observation_counts: { seam: 0, style: 0, blind_reader: 0 },
      pending_canon_proposal_count: 0,
      blocking_review_prompt: true,
      actions: ['run_settlements_batch'],
    },
  })),
  runObservationDigestSettlements: vi.fn(),
  rejectBlueprintProposal: vi.fn(),
  saveBlueprintDraft: vi.fn(),
  adoptBlueprintDraft: vi.fn(),
  restoreBlueprintRevision: vi.fn(),
  fetchBlueprintRevision: vi.fn(),
  fetchBlueprintOperation: vi.fn(),
  proposalFromSource: vi.fn(),
}));

vi.mock('../../services/documents', async () => ({
  ...(await vi.importActual<typeof import('../../services/documents')>('../../services/documents')),
  fetchDocumentOperation: vi.fn(),
}));

vi.mock('../../services/story', async () => ({
  ...(await vi.importActual<typeof import('../../services/story')>('../../services/story')),
  createStoryChapter: vi.fn(),
  fetchEntity: vi.fn(),
  fetchStoryThread: vi.fn(),
  fetchLatestNarrativeReviewReport: vi.fn(),
  fetchChapterReviewRevisionState: vi.fn(),
  fetchDraftCandidate: vi.fn(),
}));

import {
  fetchBlueprintChapters,
  fetchBlueprintCurrent,
  fetchBlueprintOutline,
  fetchChapterSettlement,
  fetchObservationDigest,
  runChapterBlindReader,
} from './services';
import {
  createStoryChapter,
  fetchEntity,
  fetchLatestNarrativeReviewReport,
  fetchChapterReviewRevisionState,
} from '../../services/story';
import { fetchDocumentOperation } from '../../services/documents';
import { BlueprintWorkspace } from './BlueprintWorkspace';
import { useBlueprintStore } from './state';
import { useAgentStore } from '../../state/agent';
import { chapterNotePath } from './chapterPreparation';
import type { BlueprintAlignment, BlueprintChapterSummary, BlueprintCurrent, BookBlueprintContent } from './types';

function bookCurrent(projectId: string, hash: string, alignment: BlueprintAlignment): BlueprintCurrent {
  return {
    project_id: projectId,
    scope: { kind: 'book' },
    content: {
      kind: 'book',
      premise: alignment === 'empty' ? '' : '一座会移动的灯塔',
      themes: '',
      synopsis: '',
      structure: '',
      style_requirements: '',
      author_notes: '',
      references: [],
      thread_plans: [],
      chapter_notes: [],
    },
    adopted_revision_id: alignment === 'empty' ? null : 'rev_1',
    content_hash: hash,
    alignment,
    chapter_revision_id: null,
    chapter_updated_at: null,
    target_ref: {
      scope_key: 'book',
      current_content_hash: hash,
      adopted_revision_id: null,
      book_revision_id: null,
      book_hash: null,
    },
    draft_source: null,
    diagnostics: [],
  };
}

function chapterRow(overrides: Partial<BlueprintChapterSummary> = {}): BlueprintChapterSummary {
  return {
    chapter_id: 'ch_1',
    title: '第一章',
    note_path: '章节/1.md',
    status: 'draft',
    current_revision_id: 'rev_1',
    updated_at: '',
    scope_key: 'chapter:ch_1',
    alignment: 'empty',
    adopted_revision_id: null,
    content_hash: 'h',
    diagnostics: [],
    ...overrides,
  };
}

function emptyPage() {
  return { kind: 'ok' as const, value: { items: [], next_cursor: null, has_more: false } };
}

function renderWorkspace(onOpenDocument = vi.fn()) {
  return render(<BlueprintWorkspace projectId="alpha" onOpenDocument={onOpenDocument} />);
}

beforeEach(() => {
  vi.resetAllMocks();
  useBlueprintStore.getState().reset();
  vi.mocked(fetchBlueprintCurrent).mockResolvedValue({ kind: 'ok', value: bookCurrent('alpha', 'hash_empty', 'empty') });
  vi.mocked(fetchBlueprintChapters).mockResolvedValue(emptyPage());
  // 未知结果会先查回执；默认「查不到」＝回落到只读重读目录那条老实路。
  vi.mocked(fetchDocumentOperation).mockResolvedValue({ kind: 'failed', detail: 'network' });
  // 本章面会挂共享审稿 body：没给报告的用例让它落在「没有报告」这一支，而不是抛异常。
  vi.mocked(fetchLatestNarrativeReviewReport).mockResolvedValue({ kind: 'not-found' } as never);
  vi.mocked(fetchChapterReviewRevisionState).mockResolvedValue({ kind: 'failed', detail: 'not mocked' } as never);
});

describe('BlueprintWorkspace', () => {
  it('gives the blueprint view tabs a horizontal-scroll hint', async () => {
    renderWorkspace();
    const tabs = await screen.findByRole('tablist', { name: '蓝图视图' });
    expect(tabs.getAttribute('aria-description')).toContain('横向滚动');
    expect(screen.getByTestId('blueprint-tab-scroll-hint').querySelector('svg')).toBeTruthy();
  });

  it('opens the book outline view and jumps from a chapter outline to its blueprint', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok', value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    vi.mocked(fetchBlueprintOutline).mockResolvedValue({
      kind: 'ok',
      value: {
        items: [{
          chapter_id: 'ch_1',
          title: '第一章',
          note_path: '章节/1.md',
          status: 'draft',
          scope_key: 'chapter:ch_1',
          alignment: 'adopted',
          adopted_revision_id: 'rev_1',
          content_hash: 'h',
          purpose: '看见灯塔',
          outline: [{ id: 'beat-1', text: '雾里先听见钟声' }],
          diagnostics: [],
        }],
        next_cursor: null,
        has_more: false,
      },
    });
    renderWorkspace();

    fireEvent.click(await screen.findByRole('button', { name: '全书大纲' }));

    expect(await screen.findByTestId('book-outline-view')).toBeTruthy();
    expect(await screen.findByText(/看见灯塔/)).toBeTruthy();
    fireEvent.click(within(screen.getByTestId('book-outline-view')).getByRole('button', { name: '第一章' }));
    await waitFor(() => expect(fetchBlueprintCurrent).toHaveBeenCalledWith(
      'alpha', 'chapter:ch_1', expect.anything(),
    ));
    expect(screen.queryByTestId('book-outline-view')).toBeNull();
  });

  it('章节行三点菜单可打开正文，删除先确认且取消不发写入', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({ kind: 'ok', value: { items: [chapterRow()], next_cursor: null, has_more: false } });
    const onOpen = vi.fn();
    renderWorkspace(onOpen);
    const more = await screen.findByRole('button', { name: '第一章的更多操作' });
    fireEvent.click(more);
    fireEvent.click(screen.getByRole('menuitem', { name: '打开正文' }));
    expect(onOpen).toHaveBeenCalledWith('章节/1.md');
    fireEvent.click(more);
    fireEvent.click(screen.getByRole('menuitem', { name: '删除章节' }));
    expect(screen.getByRole('alertdialog', { name: '删除章节？' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(more).toBe(document.activeElement);
  });

  it('uses the HeroUI scope selector while keeping the selected chapter scope ID', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok', value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    renderWorkspace();

    const scope = await screen.findByRole('button', { name: /选择蓝图/ });
    expect(scope.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(scope);
    fireEvent.click(await screen.findByRole('option', { name: '第一章' }));

    await waitFor(() => expect(fetchBlueprintCurrent).toHaveBeenCalledWith('alpha', 'chapter:ch_1', expect.anything()));
    expect(useBlueprintStore.getState().scopeKey).toBe('chapter:ch_1');
  });

  it('目录可搜索并返回全书，内容按立意、故事、执行分组且保存入口按编辑状态出现', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok', value: { items: [chapterRow(), chapterRow({ chapter_id: 'ch_2', scope_key: 'chapter:ch_2', title: '潮线' })], next_cursor: null, has_more: false },
    });
    renderWorkspace();
    const directory = await screen.findByRole('region', { name: '章节目录' });
    await within(directory).findByRole('button', { name: '潮线' });
    const search = within(directory).getByRole('searchbox', { name: '搜索章节' });
    fireEvent.change(search, { target: { value: '潮线' } });
    expect(within(directory).queryByRole('button', { name: '第一章' })).toBeNull();
    expect(within(directory).getByRole('button', { name: '潮线' })).toBeTruthy();
    fireEvent.click(within(directory).getByRole('button', { name: '清空章节搜索' }));
    expect((search as HTMLInputElement).value).toBe('');
    expect(within(directory).getByRole('button', { name: '第一章' })).toBeTruthy();
    fireEvent.click(within(directory).getByRole('button', { name: '全书蓝图' }));
    await waitFor(() => expect(fetchBlueprintCurrent).toHaveBeenCalledWith('alpha', 'book', expect.anything()));
    for (const name of ['立意', '故事', '执行']) expect(screen.getByRole('region', { name })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '保存工作副本' })).toBeNull();
    expect(screen.getByText('0 / 6 已填写')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '编辑蓝图' }));
    expect(screen.getByRole('button', { name: '保存工作副本' })).toBeTruthy();
    expect(screen.queryByTestId('book-blueprint-fields')).toBeNull();
  });

  it('shows the book blueprint for a project that never wrote one, without inventing an error', async () => {
    renderWorkspace();

    expect(await screen.findByRole('heading', { name: '全书蓝图' })).toBeTruthy();
    expect(await screen.findByText(/还没有写过全书蓝图/)).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(fetchBlueprintCurrent).toHaveBeenCalledWith('alpha', 'book', expect.anything());
  });

  it('shows loading and failure as different states, and the retry really re-reads', async () => {
    let resolveFirst: (value: unknown) => void = () => {};
    vi.mocked(fetchBlueprintCurrent).mockImplementationOnce(
      () => new Promise((resolve) => { resolveFirst = resolve as unknown as (value: unknown) => void; }),
    );
    renderWorkspace();

    expect(screen.getByText('正在读取蓝图…')).toBeTruthy();
    resolveFirst({ kind: 'failed', detail: 'network' });
    expect(await screen.findByText(/蓝图读取失败：network/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '重新读取蓝图' }));
    await waitFor(() => expect(fetchBlueprintCurrent).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('heading', { name: '全书蓝图' })).toBeTruthy();
  });

  it('says the session is not authorized instead of showing an empty blueprint', async () => {
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({ kind: 'unauthorized' });
    renderWorkspace();

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect((await screen.findByRole('alert')).textContent).toContain('需要登录才能读取蓝图。');
    expect(screen.queryByText(/还没有写过全书蓝图/)).toBeNull();
  });

  it('lists chapters in server order with their alignment and opens the real document', async () => {
    const onOpenDocument = vi.fn();
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: {
        items: [
          chapterRow({ chapter_id: 'ch_1', title: '第一章', note_path: '章节/1.md', alignment: 'adopted' }),
          chapterRow({
            chapter_id: 'ch_2', title: '第二章', note_path: '章节/2.md',
            scope_key: 'chapter:ch_2', alignment: 'external-change',
          }),
        ],
        next_cursor: null,
        has_more: false,
      },
    });
    renderWorkspace(onOpenDocument);

    expect(await screen.findByRole('button', { name: '第一章' })).toBeTruthy();
    expect(screen.getByText('已采用')).toBeTruthy();
    expect(screen.getByText('其他入口已改动，采用关系需重新比较')).toBeTruthy();
    const attention = screen.getByRole('button', { name: '第二章' });
    expect(within(attention).getByText('需比较').classList.contains('sr-only')).toBe(false);
    expect(attention.getAttribute('title')).toContain('打开本章蓝图核对');

    fireEvent.click(screen.getByRole('button', { name: '第二章' }));
    fireEvent.click(await screen.findByRole('button', { name: '打开正文' }));
    expect(onOpenDocument).toHaveBeenCalledWith('章节/2.md');
  });

  it('switches to a chapter scope and reports the chapter heading from the server', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({ kind: 'ok', value: bookCurrent('alpha', 'h', 'empty') });
    renderWorkspace();

    fireEvent.click(await screen.findByRole('button', { name: '第一章' }));

    await waitFor(() => expect(fetchBlueprintCurrent).toHaveBeenCalledWith('alpha', 'chapter:ch_1', expect.anything()));
    expect(useBlueprintStore.getState().scopeKey).toBe('chapter:ch_1');
  });

  it('keeps a chapter scope set from another face instead of snapping back to the book blueprint', async () => {
    // B13：从任务面板深链进来时，作用域已经定了 —— 挂载不能把它盖回全书。
    useBlueprintStore.setState({ projectId: 'alpha', scopeKey: 'chapter:ch_9' });

    renderWorkspace();

    await waitFor(() => expect(fetchBlueprintCurrent).toHaveBeenCalledWith('alpha', 'chapter:ch_9', expect.anything()));
    expect(vi.mocked(fetchBlueprintCurrent).mock.calls.some(([project, scope]) => project === 'alpha' && scope === 'book'))
      .toBe(false);
  });

  it('shows chapter diagnostics instead of dropping legacy data silently', async () => {
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        ...bookCurrent('alpha', 'h', 'legacy'),
        scope: { kind: 'chapter', chapter_id: 'ch_1' },
        content: {
          kind: 'chapter',
          title: '第一章',
          purpose: '',
          goals: [{ id: 'legacy-goal-1', text: '旧目标' }],
          direction: '',
          outline: [],
          conflict_and_emotion: '',
          author_notes: '',
          pov_entity_id: null,
          participant_entity_ids: [],
          references: [],
          thread_plans: [],
        },
        diagnostics: [{ code: 'goal_without_id', index: 0, detail: '旧目标缺少稳定 ID' }],
      },
    });
    renderWorkspace();

    const diagnostics = await screen.findByLabelText('蓝图诊断');
    expect(diagnostics.textContent).toContain('旧目标缺少稳定 ID');
    // 2026-11-24 作者反馈：这一档有内容，文案要说「有内容，尚未采用」而不是「未采用」。
    expect(screen.getByText('有内容，尚未采用')).toBeTruthy();
    expect(screen.getByText('旧目标')).toBeTruthy();
  });

  it('creates a real chapter once and opens its blueprint, with a safe path and an operation id', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: {
        items: [chapterRow({ chapter_id: 'ch_1', title: '第一章', note_path: '章节/第一章.md' })],
        next_cursor: null,
        has_more: false,
      },
    });
    vi.mocked(createStoryChapter).mockResolvedValue({
      kind: 'ok',
      chapter: {
        ...({
          id: 'ch_new', project_id: 'alpha', note_path: '章节/第二章.md', title: '第二章', status: 'planned',
          pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_new',
          content_hash: '', content_available: true, created_at: '', updated_at: '',
        }),
      },
    });
    renderWorkspace();

    fireEvent.change(await screen.findByLabelText('新建章节标题'), { target: { value: '第二章/序' } });
    fireEvent.click(screen.getByRole('button', { name: '新建章节并打开蓝图' }));

    await waitFor(() => expect(createStoryChapter).toHaveBeenCalledTimes(1));
    const [, request] = vi.mocked(createStoryChapter).mock.calls[0]!;
    expect(request.title).toBe('第二章/序');
    // 路径安全：斜杠不会变成目录，且与已有章不冲突。
    expect(request.note_path).toBe(chapterNotePath('第二章/序', ['章节/第一章.md']));
    expect(request.note_path.startsWith('章节/')).toBe(true);
    expect(typeof request.operation_id).toBe('string');
    expect(request.operation_id.length).toBeGreaterThan(8);

    // 一次就拿到真实 id 并打开它的蓝图。
    await waitFor(() => expect(fetchBlueprintCurrent).toHaveBeenCalledWith('alpha', 'chapter:ch_new', expect.anything()));
    expect(useBlueprintStore.getState().scopeKey).toBe('chapter:ch_new');
    expect(await screen.findByText(/已新建章节/)).toBeTruthy();
  });

  it('re-reads the directory on an unknown create outcome instead of posting a second chapter', async () => {
    vi.mocked(createStoryChapter).mockResolvedValue({ kind: 'unknown-outcome', detail: 'network' });
    renderWorkspace();

    fireEvent.change(await screen.findByLabelText('新建章节标题'), { target: { value: '未知结果的章' } });
    fireEvent.click(screen.getByRole('button', { name: '新建章节并打开蓝图' }));

    expect(await screen.findByText(/不要重复创建/)).toBeTruthy();
    expect(createStoryChapter).toHaveBeenCalledTimes(1);
    // 只读核对：目录被重新读了一次。
    expect(vi.mocked(fetchBlueprintChapters).mock.calls.length).toBeGreaterThan(1);
  });
  it('核对引用而不是数个数：被删掉的引用显示缺失，不按名字顶替', async () => {
    const base = bookCurrent('alpha', 'hash_ref', 'adopted');
    const book = base.content as BookBlueprintContent;
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        ...base,
        content: {
          ...book,
          references: [{ kind: 'entity' as const, id: 'ent-gone' }],
          chapter_notes: [{ chapter_id: 'chapter-gone', note: '删掉的那一章的备注' }],
        },
      },
    });
    vi.mocked(fetchEntity).mockResolvedValue({ kind: 'not-found' });

    renderWorkspace();

    expect(await screen.findByText(/已删除（缺失）：ent-gone/)).toBeTruthy();
    expect(await screen.findByText(/已删除（缺失）：chapter-gone/)).toBeTruthy();
  });
  it('未知结果先查原 operation 回执：回执说建好了就直接打开那一章，不再 POST', async () => {
    vi.mocked(createStoryChapter).mockResolvedValue({ kind: 'unknown-outcome', detail: 'network' });
    vi.mocked(fetchDocumentOperation).mockResolvedValue({ kind: 'ok', status: 'applied', errorCode: null });
    // 挂载时这一章还不存在（否则路径会避让成 -2），建完之后目录里才有它。
    vi.mocked(fetchBlueprintChapters)
      .mockResolvedValueOnce(emptyPage())
      .mockResolvedValue({
        kind: 'ok',
        value: {
          items: [
            chapterRow({ chapter_id: 'ch_new', title: '回执章', note_path: '章节/回执章.md', scope_key: 'chapter:ch_new' }),
          ],
          next_cursor: null,
          has_more: false,
        },
      });
    renderWorkspace();

    fireEvent.change(await screen.findByLabelText('新建章节标题'), { target: { value: '回执章' } });
    fireEvent.click(screen.getByRole('button', { name: '新建章节并打开蓝图' }));

    await waitFor(() => expect(fetchDocumentOperation).toHaveBeenCalledWith('alpha', expect.any(String)));
    expect(createStoryChapter).toHaveBeenCalledTimes(1);
    // 必须是「认回了那一章」那条，不是「回执说建好但目录里还没读到」那条。
    expect(await screen.findByText(/新建回执显示已经建好.*已打开它的蓝图/)).toBeTruthy();
    await waitFor(() =>
      expect(fetchBlueprintCurrent).toHaveBeenCalledWith('alpha', 'chapter:ch_new', expect.anything()),
    );
  });

  it('回执说这次新建没成功，就如实说没建、允许换路径重试', async () => {
    vi.mocked(createStoryChapter).mockResolvedValue({ kind: 'unknown-outcome', detail: 'network' });
    vi.mocked(fetchDocumentOperation).mockResolvedValue({ kind: 'ok', status: 'failed', errorCode: 'io_error' });
    renderWorkspace();

    fireEvent.change(await screen.findByLabelText('新建章节标题'), { target: { value: '没建成的章' } });
    fireEvent.click(screen.getByRole('button', { name: '新建章节并打开蓝图' }));

    expect(await screen.findByText(/没有建成功/)).toBeTruthy();
    expect(createStoryChapter).toHaveBeenCalledTimes(1);
    expect((screen.getByRole('button', { name: '新建章节并打开蓝图' }) as HTMLButtonElement).disabled).toBe(false);
  });
  it('蓝图里的本章面直接读同一份审稿 body，不另写一套', async () => {
    vi.mocked(fetchLatestNarrativeReviewReport).mockResolvedValue({
      kind: 'ok',
      projection: {
        run: { id: 'run_1', status: 'succeeded', created_at: '2026-10-01T01:00:00Z', error_code: null },
        chapter: { id: 'ch_1', title: '第一章' },
        source_path: '章节/1.md',
        goal_report: {
          protocol_version: 3,
          state: 'valid',
          goal_state: 'configured',
          verification: 'pending_author_review',
          chapter_id: 'ch_1',
          chapter_revision_id: 'revision_1',
          body_hash: 'body_1',
          goals_fingerprint: 'goals_1',
          goals: [{ id: 'g1', text: '密信内容必须出现' }],
          results: [{ goal_id: 'g1', status: 'completed', reason: '正文出现了密信。', evidence: [] }],
          freshness: { state: 'fresh', reason: 'chapter_revision_current' },
        },
        findings: [],
        report_fingerprint: 'a'.repeat(64),
      },
    } as never);
    vi.mocked(fetchChapterReviewRevisionState).mockResolvedValue({
      kind: 'ok',
      state: { report_run_id: 'run_1', revision_run: null, candidate: null },
    } as never);
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    useBlueprintStore.setState({ projectId: 'alpha', scopeKey: 'chapter:ch_1' });

    renderWorkspace();

    const workflowTab = await screen.findByRole('tab', { name: '工作流与审稿' });
    fireEvent.click(workflowTab);
    // 同一个 body：testid 与旧对话入口一模一样，取数也走同一个 owner。
    expect(await screen.findByTestId('chapter-review-report')).toBeTruthy();
    expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledWith('alpha', 'ch_1');
  });
});

/**
 * 2026-12-11：「以此提案编辑」由版本管理页发起，工作区等 current 读完再种进编辑器。
 * 先种会被编辑器挂载时按服务端基线的 seed 覆盖掉。
 */
describe('提案复制成工作副本', () => {
  it('把版本页交来的提案内容种进编辑器，点「编辑蓝图」就能看到', async () => {
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: bookCurrent('alpha', 'hash_1', 'adopted'),
    });
    useBlueprintStore.setState({
      copyRequest: {
        projectId: 'alpha',
        scopeKey: 'book',
        content: {
          kind: 'book',
          premise: '提案里的前提',
          themes: '',
          synopsis: '',
          structure: '',
          style_requirements: '',
          author_notes: '',
          references: [],
          thread_plans: [],
          chapter_notes: [],
        } as never,
        token: 1,
      },
    });

    renderWorkspace();

    await waitFor(() => expect(useBlueprintStore.getState().copyRequest).toBeNull());
    fireEvent.click(await screen.findByRole('button', { name: '编辑蓝图' }));
    await waitFor(() =>
      expect(
        (screen.getByRole('textbox', { name: '创作前提' }) as HTMLTextAreaElement).value,
      ).toContain('提案里的前提'),
    );
  });
});

describe('受控短链的蓝图定位', () => {
  it('requestNavigation 选中目标章节并切到工作流与审稿页签', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    vi.mocked(fetchBlueprintCurrent).mockImplementation(async (_projectId, scopeKey) => {
      if (scopeKey !== 'chapter:ch_1') {
        return { kind: 'ok', value: bookCurrent('alpha', 'hash_book', 'adopted') };
      }
      return {
        kind: 'ok',
        value: {
          ...bookCurrent('alpha', 'hash_ch', 'adopted'),
          scope: { kind: 'chapter', chapter_id: 'ch_1' },
          content: {
            kind: 'chapter',
            title: '第一章 起雾',
            purpose: '开场',
            goals: [],
            direction: '',
            outline: [],
            scene_beats: [],
            pov_entity_id: null,
            participant_entity_ids: [],
            thread_plans: [],
            references: [],
            author_notes: '',
          },
        } as unknown as BlueprintCurrent,
      };
    });
    useBlueprintStore.getState().requestNavigation('alpha', 'chapter:ch_1', 'workflow');

    renderWorkspace();

    await waitFor(() => expect(useBlueprintStore.getState().scopeKey).toBe('chapter:ch_1'));
    expect(
      (await screen.findByRole('tab', { name: '工作流与审稿' })).getAttribute('aria-selected'),
    ).toBe('true');
    expect(useBlueprintStore.getState().navigationRequest).toBeNull();
  });
});

describe('BlueprintWorkspace prefill feedback & workflow locators (W2C-T3)', () => {
  it('prefills draft and navigates to task when not docked', async () => {
    const onOpenStory = vi.fn();
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: bookCurrent('alpha', 'hash_1', 'adopted'),
    });
    useAgentStore.setState({ drafts: { sess_1: '' } });

    render(
      <BlueprintWorkspace
        projectId="alpha"
        sessionId="sess_1"
        onOpenDocument={() => {}}
        onOpenStory={onOpenStory}
      />,
    );

    const btn = await screen.findByRole('button', { name: '拟定全书蓝图提案' });
    fireEvent.click(btn);

    expect(useAgentStore.getState().drafts.sess_1).toContain('全书蓝图提案');
    expect(onOpenStory).toHaveBeenCalledWith('task');
  });

  it('keeps docked view open with an explicit toast when prefilling', async () => {
    const onOpenStory = vi.fn();
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: bookCurrent('alpha', 'hash_1', 'adopted'),
    });
    useAgentStore.setState({ drafts: { sess_1: '' } });

    render(
      <BlueprintWorkspace
        projectId="alpha"
        sessionId="sess_1"
        docked
        onOpenDocument={() => {}}
        onOpenStory={onOpenStory}
      />,
    );

    fireEvent.click(await screen.findByRole('button', { name: '让助手配文风' }));

    expect(onOpenStory).not.toHaveBeenCalled();
    expect(await screen.findByText(/已带入对话输入框/)).toBeTruthy();
  });

  it('wires onOpenLocator into ChapterWorkflowPanel so workflow items navigate', async () => {
    const onOpenDocument = vi.fn();
    const onOpenStory = vi.fn();
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: {
        items: [
          {
            chapter_id: 'ch_1',
            scope_key: 'chapter:ch_1',
            title: '第一章 起雾',
            note_path: 'chapters/01.md',
            status: 'draft',
            alignment: 'adopted',
            adopted_revision_id: 'rev_1',
            current_revision_id: 'rev_1',
            updated_at: '2026-12-20T00:00:00Z',
            content_hash: 'hash_ch',
            diagnostics: [],
          },
        ],
        next_cursor: null,
        has_more: false,
      },
    });
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        ...bookCurrent('alpha', 'hash_ch', 'adopted'),
        scope_key: 'chapter:ch_1',
        chapter_id: 'ch_1',
        content: {
          kind: 'chapter',
          title: '第一章 起雾',
          purpose: '开场',
          goals: [],
          direction: '',
          outline: [],
          scene_beats: [],
          pov_entity_id: null,
          participant_entity_ids: [],
          thread_plans: [],
          references: [],
          author_notes: '',
        },
      } as unknown as BlueprintCurrent,
    });
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/workflow')) {
        return new Response(
          JSON.stringify({
            project_id: 'alpha',
            chapter_id: 'ch_1',
            latest_attempt: null,
            next_cursor: null,
            items: [
              {
                key: 'item_draft_1',
                kind: 'draft',
                title: '第一章初稿',
                status: 'completed',
                updated_at: '2026-12-20T00:00:00Z',
                freshness: { state: 'fresh' },
                base_revision_id: 'rev_1',
                source_hash: 'h1',
                source_kind: 'draft_candidate',
                source_id: 'cand_1',
                selection_source: null,
                locator: { kind: 'draft_candidate', candidate_id: 'cand_1', run_id: 'run_1' },
                error_code: null,
              },
              {
                key: 'item_art_1',
                kind: 'outline',
                title: '对话提纲',
                status: 'completed',
                updated_at: '2026-12-20T00:00:00Z',
                freshness: { state: 'fresh' },
                base_revision_id: 'rev_1',
                source_hash: 'h2',
                source_kind: 'agent_artifact',
                source_id: 'art_1',
                selection_source: null,
                locator: { kind: 'agent_artifact', session_id: 'sess_9', turn_id: 't1', artifact_id: 'art_1' },
                error_code: null,
              },
            ],
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response(JSON.stringify({ items: [], next_cursor: null, has_more: false }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });

    try {
      useBlueprintStore.setState({ projectId: 'alpha', scopeKey: 'chapter:ch_1' });
      render(
        <BlueprintWorkspace
          projectId="alpha"
          sessionId="sess_1"
          onOpenDocument={onOpenDocument}
          onOpenStory={onOpenStory}
        />,
      );
      fireEvent.click(await screen.findByRole('tab', { name: '工作流与审稿' }));

      const openButtons = await screen.findAllByRole('button', { name: '打开' });
      expect(openButtons.length).toBeGreaterThanOrEqual(2);
      fireEvent.click(openButtons[0]);
      expect(onOpenDocument).toHaveBeenCalledWith('chapters/01.md');
      fireEvent.click(openButtons[1]);
      expect(onOpenStory).toHaveBeenCalledWith('task');
    } finally {
      fetchMock.mockRestore();
    }
  });

  it('refreshes digest bar and settlement panel when a sibling workflow panel changes audit state', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        ...bookCurrent('alpha', 'hash_ch', 'adopted'),
        scope: { kind: 'chapter', chapter_id: 'ch_1' },
        content: {
          kind: 'chapter',
          title: '第一章 起雾',
          purpose: '开场',
          goals: [],
          direction: '',
          outline: [],
          scene_beats: [],
          pov_entity_id: null,
          participant_entity_ids: [],
          thread_plans: [],
          references: [],
          author_notes: '',
        },
      } as unknown as BlueprintCurrent,
    });
    vi.mocked(runChapterBlindReader).mockResolvedValue({
      kind: 'ok',
      blindReader: {
        audit_id: 'audit-b-1',
        chapter_id: 'ch_1',
        chapter_revision_id: 'rev-1',
        persona: 'general_first_reader',
        persona_label: '普通首读读者',
        window_chapter_ids: ['ch_1'],
        model: 'stub',
        provider: 'openai',
        summary: '同步测试摘要',
        channels: {
          transportation: [],
          aesthetic: [],
          social_simulation: [],
          curiosity_prediction: [],
          flow: [],
        },
        findings: [],
        freshness: { state: 'fresh', reason: '' },
      },
    });
    vi.mocked(fetchObservationDigest)
      .mockResolvedValueOnce({
        kind: 'ok',
        value: {
          project_id: 'alpha',
          drafting_cadence_mode: 'single_polish',
          pending_settlement_chapter_count: 1,
          pending_settlement_chapter_ids: ['ch_1'],
          unwaived_observation_count: 0,
          unwaived_observation_counts: { seam: 0, style: 0, blind_reader: 0 },
          pending_canon_proposal_count: 0,
          blocking_review_prompt: true,
          actions: ['run_settlements_batch'],
        },
      })
      .mockResolvedValue({
        kind: 'ok',
        value: {
          project_id: 'alpha',
          drafting_cadence_mode: 'single_polish',
          pending_settlement_chapter_count: 1,
          pending_settlement_chapter_ids: ['ch_1'],
          unwaived_observation_count: 2,
          unwaived_observation_counts: { seam: 0, style: 0, blind_reader: 2 },
          pending_canon_proposal_count: 0,
          blocking_review_prompt: true,
          actions: ['run_settlements_batch'],
        },
      });
    useBlueprintStore.setState({ projectId: 'alpha', scopeKey: 'chapter:ch_1' });

    renderWorkspace();
    fireEvent.click(await screen.findByRole('tab', { name: '工作流与审稿' }));
    await waitFor(() => expect(screen.getByTestId('digest-unwaived-observations').textContent).toBe('0'));
    const initialSettlementCalls = vi.mocked(fetchChapterSettlement).mock.calls.length;

    fireEvent.click(screen.getByRole('button', { name: '运行盲读审稿' }));
    await waitFor(() => {
      expect(screen.getByTestId('digest-unwaived-observations').textContent).toBe('2');
      expect(vi.mocked(fetchChapterSettlement).mock.calls.length).toBeGreaterThan(initialSettlementCalls);
    });
  });
});
