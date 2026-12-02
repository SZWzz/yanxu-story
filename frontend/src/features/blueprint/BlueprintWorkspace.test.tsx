import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('./services', () => ({
  fetchBlueprintCurrent: vi.fn(),
  fetchBlueprintChapters: vi.fn(),
  fetchBlueprintHistory: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', scope_key: 'book', items: [], next_cursor: null, has_more: false } })),
  fetchBlueprintDrafts: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', scope_key: 'book', items: [], next_cursor: null, has_more: false } })),
  fetchBlueprintDraft: vi.fn(),
  rejectBlueprintProposal: vi.fn(),
  saveBlueprintDraft: vi.fn(),
  adoptBlueprintDraft: vi.fn(),
  restoreBlueprintRevision: vi.fn(),
  fetchBlueprintRevision: vi.fn(),
  fetchBlueprintOperation: vi.fn(),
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

import { fetchBlueprintChapters, fetchBlueprintCurrent, fetchBlueprintDrafts } from './services';
import {
  createStoryChapter,
  fetchEntity,
  fetchLatestNarrativeReviewReport,
  fetchChapterReviewRevisionState,
} from '../../services/story';
import { fetchDocumentOperation } from '../../services/documents';
import { BlueprintWorkspace } from './BlueprintWorkspace';
import { useBlueprintStore } from './state';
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

  it('状态条展示真实提案数量，读取失败不冒充零条', async () => {
    vi.mocked(fetchBlueprintDrafts).mockResolvedValue({ kind: 'failed', detail: 'offline' });
    renderWorkspace();
    const strip = await screen.findByTestId('blueprint-version-strip');
    const disclosure = within(strip).getByRole('button', { name: '版本与提案' });
    expect(disclosure.getAttribute('aria-expanded')).toBe('false');
    await waitFor(() => expect(strip.textContent).toContain('提案读取失败'));
    expect(strip.textContent).not.toContain('0 条待处理提案');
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

    // 同一个 body：testid 与旧对话入口一模一样，取数也走同一个 owner。
    expect(await screen.findByTestId('chapter-review-report')).toBeTruthy();
    expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledWith('alpha', 'ch_1');
  });
});

/**
 * 2026-11-24 作者反馈：蓝图采用之后，左侧章节列表仍显示旧状态，要刷新网页才对。
 *
 * 根因：`onRefresh` 只重读 `current`（内容面），**没有重读章节列表** ——
 * 列表里的 `alignment` 是上一次 `loadChapters` 的快照。
 */
describe('蓝图采用后列表跟着更新', () => {
  it('采用成功后重读章节列表，不只重读内容面', async () => {
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: bookCurrent('alpha', 'hash_1', 'adopted'),
    });
    vi.mocked(fetchBlueprintChapters)
      .mockResolvedValueOnce({
        kind: 'ok',
        value: {
          items: [chapterRow({ alignment: 'legacy', adopted_revision_id: null })],
          next_cursor: null,
          has_more: false,
        },
      })
      // 采用之后服务端会回 adopted；列表必须重新拉一次才看得到。
      .mockResolvedValue({
        kind: 'ok',
        value: {
          items: [chapterRow({ alignment: 'adopted', adopted_revision_id: 'rev_2' })],
          next_cursor: null,
          has_more: false,
        },
      });

    renderWorkspace();
    await waitFor(() => expect(document.querySelector('[data-blueprint-chapter]')).toBeTruthy());

    const callsBefore = vi.mocked(fetchBlueprintChapters).mock.calls.length;
    // 版本与提案区默认收起；展开后才有「采用历史」的刷新入口。
    fireEvent.click(screen.getByRole('button', { name: '版本与提案' }));
    const refreshButtons = await screen.findAllByRole('button', { name: /重新读取|刷新/ });
    expect(refreshButtons.length).toBeGreaterThan(0);
    fireEvent.click(refreshButtons[0]!);

    await waitFor(() => {
      expect(vi.mocked(fetchBlueprintChapters).mock.calls.length).toBeGreaterThan(callsBefore);
    });
  });
});
