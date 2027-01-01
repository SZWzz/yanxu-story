import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../../services/version', async () => ({
  ...(await vi.importActual<typeof import('../../services/version')>('../../services/version')),
  fetchPendingProposals: vi.fn(async () => ({ kind: 'ok', proposals: [] })),
}));

vi.mock('./services', () => ({
  fetchBlueprintCurrent: vi.fn(),
  fetchBlueprintChapters: vi.fn(),
  fetchChapterCognitionGaps: vi.fn(async () => ({ kind: 'ok', value: { gap_count: 0, items: [] } })),
  fetchBlueprintOutline: vi.fn(),
  fetchBlueprintHistory: vi.fn(async () => ({ kind: 'ok', value: { project_id: 'alpha', scope_key: 'book', items: [], next_cursor: null, has_more: false } })),
  fetchBlueprintDrafts: vi.fn(async (project: string, scope: string) => ({ kind: 'ok', value: { project_id: project, scope_key: scope, items: [], next_cursor: null, has_more: false } })),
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
  fetchEntities: vi.fn(async () => ({ kind: 'ok', entities: [], options: [], hasMore: false })),
  createStoryChapter: vi.fn(),
  fetchStoryChapter: vi.fn(),
  fetchEntity: vi.fn(),
  fetchThreads: vi.fn(async () => ({ kind: 'ok', threads: [], hasMore: false })),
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
  fetchLatestSeamReview,
  fetchLatestBlindReader,
  fetchObservationDigest,
  runChapterBlindReader,
} from './services';
import {
  createStoryChapter,
  fetchDraftCandidate,
  fetchStoryChapter,
  fetchThreads,
  fetchEntity,
  fetchLatestNarrativeReviewReport,
  fetchChapterReviewRevisionState,
} from '../../services/story';
import { fetchDocumentOperation } from '../../services/documents';
import { BlueprintWorkspace } from './BlueprintWorkspace';
import { ChapterActions } from '../chapters/ChapterActions';
import { useBlueprintStore } from './state';
import { useEditorDrafts, removeEditorDraft, blueprintEditorIdentity } from './editorDrafts';
import { usePlotNavigation } from '../plotNavigation';
import { useAgentStore } from '../../state/agent';
import { invalidateChapterRead } from '../../state/chapterReadVersions';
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

beforeEach(async () => {
  vi.resetAllMocks();
  localStorage.removeItem('storyide:blueprint-position:alpha');
  vi.mocked(fetchBlueprintOutline).mockResolvedValue(emptyPage());
  await removeEditorDraft(blueprintEditorIdentity('alpha', 'book'));
  useEditorDrafts.getState().reset();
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
  async function settings(available?: boolean, alignment: BlueprintAlignment = 'adopted') {
    const row = bookCurrent('alpha', 'baseline', alignment);
    row.target_ref.adopted_revision_id = row.target_ref.book_revision_id = row.adopted_revision_id;
    row.content.author_notes = 'PRIVATE_NOTE';
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({ kind: 'ok', value: { ...row, book_settings_available: available } });
    const openBookTask = vi.fn();
    const navigation = { projectId: 'alpha', sessionId: 's', openBookTask,
      task: vi.fn(), open: vi.fn(), document: vi.fn(), workflow: vi.fn() };
    render(<ChapterActions.Provider value={navigation}>
      <BlueprintWorkspace projectId="alpha" sessionId="s" onOpenDocument={vi.fn()} />
    </ChapterActions.Provider>);
    const toggle = await screen.findByRole('button', { name: '全书设定' });
    fireEvent.click(toggle);
    await waitFor(() => expect((screen.getByRole('textbox',{name:'创作前提'}) as HTMLTextAreaElement).disabled).toBe(false));
    return openBookTask;
  }

  it('只预填选定栏目并单独确认本地选段，未选择的文字和备注留在原稿中', async () => {
    const open = await settings(true);
    const area = screen.getByRole('textbox',{name:'创作前提'}) as HTMLTextAreaElement;
    fireEvent.change(area, { target: { value: '钟声响起。PRIVATE_SCENE' } });
    area.focus();
    area.setSelectionRange(0, 5);
    fireEvent.select(area);
    const panel = within(screen.getByRole('group', { name: '选择全书设定' }));
    fireEvent.click(panel.getByRole('checkbox', { name: '主题' }));
    fireEvent.click(panel.getByRole('checkbox', { name: '创作前提' }));
    const propose = panel.getByRole('button', { name: '只拟这几项' }) as HTMLButtonElement;
    expect(propose.disabled).toBe(true);
    fireEvent.click(panel.getByLabelText('以已采用版为基础另拟'));
    expect(open).not.toHaveBeenCalled();
    fireEvent.click(panel.getByRole('button', { name: '和助手讨论' }));
    expect(open).toHaveBeenCalledWith(expect.objectContaining({ readOnly: true, replaceOnly: true, text: expect.stringContaining('创作前提、主题') }));
    expect(open.mock.calls[0][0].text).not.toMatch(/PRIVATE|钟声|素材/);
    fireEvent.click(panel.getByRole('checkbox', { name: /创作前提.*未采用/ }));
    fireEvent.click(propose);
    expect(open).toHaveBeenLastCalledWith(expect.objectContaining({
      candidateOnly: true, bookSelection: { sections: ['premise', 'themes'], character_ids: [], base_revision_id: 'rev_1' },
    }));
    const text = open.mock.calls[1][0].text;
    expect(text).toMatch(/以下是我选的素材，保留原意。.*创作前提.*未采用.*钟声响起。/s);
    expect(text).not.toContain('PRIVATE');
    expect(area.value).toBe('钟声响起。PRIVATE_SCENE');
    expect(useAgentStore.getState().composerRequest).toBeNull();
  });

  it('旧服务可讨论，蓝图在别处变动时不开放定向预填', async () => {
    const open = await settings();
    const panel = within(screen.getByRole('group', { name: '选择全书设定' }));
    expect(panel.queryByRole('button', { name: '只拟这几项' })).toBeNull();
    fireEvent.click(panel.getByRole('checkbox', { name: '文风' }));
    fireEvent.click(panel.getByRole('button', { name: '和助手讨论' }));
    expect(open).toHaveBeenCalledWith(expect.objectContaining({ readOnly: true, text: expect.stringContaining('文风') }));
    const stale = { ...bookCurrent('alpha', 'next', 'external-change'), book_settings_available: true };
    act(() => useBlueprintStore.setState({ current: stale }));
    expect(screen.queryByRole('button', { name: '只拟这几项' })).toBeNull();
    expect(screen.getByText(/请先核对当前全书版本/)).toBeTruthy();
  });

  it('全书设定不再选择人物声音，保留独立的只读资料入口', async () => {
    const open = await settings(true, 'empty');
    const panel = within(screen.getByRole('group', { name:'选择全书设定' }));
    expect(panel.queryByRole('checkbox', { name: '角色声音卡' })).toBeNull();
    expect(screen.getByText('角色声音总览')).toBeTruthy();
    expect(open).not.toHaveBeenCalled();
  });

  it('从对话返回同一份手稿仍能核对选区，换稿后不沿用勾选', async () => {
    await settings(true);
    const field = screen.getByRole('textbox',{name:'大纲原文'}) as HTMLTextAreaElement;
    fireEvent.change(field,{target:{value:'选中这句。未选的原句。'}});
    field.focus();
    field.setSelectionRange(0, 5);
    fireEvent.select(field);
    const quote = () => screen.getByRole('checkbox',{name:/整体结构.*未采用选段/}) as HTMLInputElement;
    fireEvent.click(quote());
    cleanup();
    await settings(true);
    expect(quote().checked).toBe(false);
    expect(quote().closest('label')?.textContent).not.toContain('未选的原句');
    fireEvent.click(quote());
    fireEvent.change(screen.getByRole('textbox',{name:'大纲原文'}),{target:{value:'原句已删'}});
    expect(screen.queryByRole('checkbox',{name:/整体结构.*未采用选段/})).toBeNull();
    expect((screen.getByRole('checkbox',{name:/整体结构.*未采用/}) as HTMLInputElement).checked).toBe(false);
  });

  it('已有定向草稿时拟全书大纲不拼接、不改写本轮目标', async () => {
    await settings(true);
    const bookSelection = {sections:['themes'], character_ids:[], base_revision_id:'rev_1'};
    act(() => useAgentStore.setState({
      drafts:{s:'已有设定'}, composerTargets:{s:{projectId:'alpha',bookSelection}},
    }));
    fireEvent.click(screen.getByText('帮我构思'));
    fireEvent.click(screen.getByRole('button',{name:'拟定全书大纲'}));
    const state = useAgentStore.getState();
    expect(state.drafts.s).toBe('已有设定');
    expect(state.composerTargets.s.bookSelection).toEqual(bookSelection);
    expect(state.composerRequest).toMatchObject({preserveDraft:true,targetSessionId:'s'});
    expect(state.composerRequest?.text).not.toContain('已有设定');
    act(() => useAgentStore.getState().reset());
  });

  it('停靠面板再次显示时重读采用版，声音总览不参与选项', async () => {
    const row = bookCurrent('alpha','h0','empty');
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({kind:'ok',value:{...row,book_settings_available:true}});
    const view = (visible: boolean) => <ChapterActions.Provider value={{projectId:'alpha',sessionId:'s',
      openBookTask:vi.fn(), task:vi.fn(), open:vi.fn(), document:vi.fn(), workflow:vi.fn()}}>
      <BlueprintWorkspace projectId="alpha" sessionId="s" docked visible={visible} onOpenDocument={vi.fn()}/>
    </ChapterActions.Provider>;
    const { rerender } = render(view(true));
    fireEvent.click(await screen.findByRole('button',{name:'全书设定'}));
    await screen.findByText('角色声音总览');
    rerender(view(false));
    vi.mocked(fetchBlueprintCurrent).mockClear();
    rerender(view(true));
    await waitFor(() => expect(fetchBlueprintCurrent).toHaveBeenCalled());
    expect(screen.queryByRole('checkbox', { name: '角色声音卡' })).toBeNull();
  });

  it('omits the top tab bar and puts secondary tools under the 更多 menu', async () => {
    const onOpenStory = vi.fn();
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    render(<BlueprintWorkspace projectId="alpha" onOpenDocument={vi.fn()} onOpenStory={onOpenStory} />);

    expect(await screen.findByRole('heading', { name: '全书大纲' })).toBeTruthy();
    expect(screen.queryByRole('tablist', { name: '蓝图视图' })).toBeNull();
    expect(screen.queryByRole('button', { name: '进入角色演绎剧场' })).toBeNull();

    // Book scope shows only the stage link inside 更多
    fireEvent.click(screen.getByRole('button', { name: '更多' }));
    expect(screen.queryByRole('button', { name: '起草与审稿' })).toBeNull();
    expect(screen.queryByRole('button', { name: '换个走向' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '角色演绎剧场' }));
    expect(onOpenStory).toHaveBeenCalledWith('stage');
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
    fireEvent.click(await screen.findByRole('button', {name:'通读已建章节'}));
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

  it('目录可搜索并返回同一份全书大纲，设定可展开，修改后可保存', async () => {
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
    fireEvent.click(within(directory).getByRole('button', { name: '全书大纲' }));
    const draft = await screen.findByLabelText('大纲原文');
    expect(screen.queryByRole('button', { name: '保存草稿' })).toBeNull();
    expect(screen.queryByText('0 / 6 已填写')).toBeNull();
    fireEvent.change(draft, { target: { value: '晚饭' } });
    expect(screen.getByRole('button', { name: '保存草稿' })).toBeTruthy();
    fireEvent.click(screen.getByText('全书设定'));
    expect(screen.getByLabelText('创作前提')).toBeTruthy();
    expect(screen.queryByLabelText('整体结构')).toBeNull();
  });

  it('shows the book blueprint for a project that never wrote one, without inventing an error', async () => {
    renderWorkspace();

    expect(await screen.findByRole('heading', { name: '全书大纲' })).toBeTruthy();
    expect(await screen.findByText(/还没有全书蓝图/)).toBeTruthy();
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
    expect(await screen.findByRole('heading', { name: '全书大纲' })).toBeTruthy();
  });

  it('says the session is not authorized instead of showing an empty blueprint', async () => {
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({ kind: 'unauthorized' });
    renderWorkspace();

    expect(await screen.findByRole('alert')).toBeTruthy();
    expect((await screen.findByRole('alert')).textContent).toContain('需要登录才能读取蓝图。');
    expect(screen.queryByText(/还没有全书蓝图/)).toBeNull();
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

    const firstChapter = await screen.findByRole('button', { name: '第一章' });
    expect(firstChapter).toBeTruthy();
    expect(within(firstChapter.closest('li')!).getByText('已采用')).toBeTruthy();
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
        target_ref: { ...bookCurrent('alpha', 'h', 'empty').target_ref, scope_key: 'chapter:ch_1' },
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
    fireEvent.click(await screen.findByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('button', { name: '返回阅读' }));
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

    expect(screen.queryByRole('textbox', { name: '新建章节标题' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: '新建章节' }));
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

    expect(screen.queryByRole('textbox', { name: '新建章节标题' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: '新建章节' }));
    fireEvent.change(await screen.findByLabelText('新建章节标题'), { target: { value: '未知结果的章' } });
    fireEvent.click(screen.getByRole('button', { name: '新建章节并打开蓝图' }));

    expect(await screen.findByText(/避免重复创建/)).toBeTruthy();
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

    fireEvent.click(await screen.findByText('全书设定'));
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

    expect(screen.queryByRole('textbox', { name: '新建章节标题' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: '新建章节' }));
    fireEvent.change(await screen.findByLabelText('新建章节标题'), { target: { value: '回执章' } });
    fireEvent.click(screen.getByRole('button', { name: '新建章节并打开蓝图' }));

    await waitFor(() => expect(fetchDocumentOperation).toHaveBeenCalledWith('alpha', expect.any(String)));
    expect(createStoryChapter).toHaveBeenCalledTimes(1);
    // 必须是「认回了那一章」那条，不是「回执说建好但目录里还没读到」那条。
    expect(await screen.findByText(/已确认章节创建成功.*已打开它的蓝图/)).toBeTruthy();
    await waitFor(() =>
      expect(fetchBlueprintCurrent).toHaveBeenCalledWith('alpha', 'chapter:ch_new', expect.anything()),
    );
  });

  it('回执说这次新建没成功，就如实说没建、允许换路径重试', async () => {
    vi.mocked(createStoryChapter).mockResolvedValue({ kind: 'unknown-outcome', detail: 'network' });
    vi.mocked(fetchDocumentOperation).mockResolvedValue({ kind: 'ok', status: 'failed', errorCode: 'io_error' });
    renderWorkspace();

    expect(screen.queryByRole('textbox', { name: '新建章节标题' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: '新建章节' }));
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

    fireEvent.click(await screen.findByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('button', { name: '起草与审稿' }));
    fireEvent.click(await screen.findByRole('tab', { name: '盲读与审稿' }));
    // 同一个 body：testid 与旧对话入口一模一样，取数也走同一个 owner。
    expect(await screen.findByTestId('chapter-review-report')).toBeTruthy();
    expect(fetchLatestNarrativeReviewReport).toHaveBeenCalledWith('alpha', 'ch_1');
  });

  it('keeps the chapter directory minimal without filter chips or adopted progress badge', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: {
        items: [
          chapterRow({ chapter_id: 'ch_1', title: '第一章', scope_key: 'chapter:ch_1', alignment: 'adopted' }),
          chapterRow({ chapter_id: 'ch_2', title: '第二章', scope_key: 'chapter:ch_2', alignment: 'legacy' }),
        ],
        next_cursor: null,
        has_more: false,
      },
    });
    renderWorkspace();

    const directory = await screen.findByRole('region', { name: '章节目录' });
    await within(directory).findByRole('button', { name: '第一章' });
    expect(within(directory).queryByRole('group', { name: '章节状态筛选' })).toBeNull();
    expect(within(directory).queryByTestId('directory-adopted-progress')).toBeNull();
    expect(within(directory).getByRole('button', { name: '第二章' })).toBeTruthy();
  });

  it('opens sandbox and workflow from 更多 on a chapter and returns to the script cleanly', async () => {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        ...bookCurrent('alpha', 'hash_ch', 'adopted'),
        scope: { kind: 'chapter', chapter_id: 'ch_1' },
        target_ref: { ...bookCurrent('alpha', 'h', 'empty').target_ref, scope_key: 'chapter:ch_1' },
        content: {
          kind: 'chapter',
          title: '第一章',
          purpose: '看见灯塔',
          goals: [],
          direction: '',
          outline: [],
          conflict_and_emotion: '',
          author_notes: '',
          pov_entity_id: null,
          participant_entity_ids: [],
          references: [],
          thread_plans: [],
        },
      },
    });
    useBlueprintStore.setState({ projectId: 'alpha', scopeKey: 'chapter:ch_1' });
    renderWorkspace();

    fireEvent.click(await screen.findByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('button', { name: '换个走向' }));
    expect(await screen.findByRole('button', { name: '返回蓝图' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: /其他走向/ })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '返回蓝图' }));
    expect(await screen.findByTestId('blueprint-editor')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '返回蓝图' })).toBeNull();
  });
});

/**
 * 2026-12-11：「以此提案编辑」由版本管理页发起，工作区等 current 读完再种进编辑器。
 * 先种会被编辑器挂载时按服务端基线的 seed 覆盖掉。
 */
describe('提案复制成工作副本', () => {
  it('把版本页交来的提案内容种进编辑器，展开全书设定就能看到', async () => {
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
    fireEvent.click(await screen.findByText('全书设定'));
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
        target_ref: { ...bookCurrent('alpha', 'h', 'empty').target_ref, scope_key: 'chapter:ch_1' },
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
    expect(await screen.findByTestId('chapter-workflow-workspace')).toBeTruthy();
    expect(screen.getByRole('button', { name: '返回蓝图' })).toBeTruthy();
    expect(useBlueprintStore.getState().navigationRequest).toBeNull();
    act(() => useBlueprintStore.getState().requestNavigation('alpha', 'chapter:ch_1', 'workflow', 'continuity'));
    expect(await screen.findByTestId('workflow-stage-continuity')).toBeTruthy();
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

    fireEvent.click(await screen.findByText('帮我构思'));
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

    fireEvent.click(await screen.findByText('帮我构思'));
    fireEvent.click(await screen.findByRole('button', { name: '拟定全书蓝图提案' }));

    expect(onOpenStory).not.toHaveBeenCalled();
    expect(await screen.findByText(/已带入对话输入框/)).toBeTruthy();
  });

  it('本章成果打开指定候选、原回合和指定版本提纲，不回退到普通文稿或最近一轮', async () => {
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
        scope: {kind:'chapter', chapter_id:'ch_1'},
        target_ref: { ...bookCurrent('alpha', 'hash_ch', 'adopted').target_ref, scope_key: 'chapter:ch_1' },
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
      if (url.includes('/narrative-runs/exact-run')) {
        return Response.json({ project_id: 'alpha', chapter_id: 'ch_1', id: 'exact-run', status: 'succeeded',
          result: { output: { outline: '渡船离岸，她才想起那封信。' } } });
      }
      if (url.includes('/sessions/sess_9/artifacts/art_1')) {
        return Response.json({ artifact_version: 1, artifact_id: 'art_1', session_id: 'sess_9', turn_id: 't1', project_id: 'alpha',
          target_chapter_id: 'ch_1', title: '对话提纲', content_sha256: 'h2', content: '原回合留下的提纲' });
      }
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
              { key: 'run:exact-run', kind: 'outline', title: '原提纲', status: 'succeeded',
                freshness: { state: 'fresh' }, locator: { kind: 'narrative_run', run_id: 'exact-run' } },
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
      fireEvent.click(await screen.findByRole('button', { name: '更多' }));
      fireEvent.click(screen.getByRole('button', { name: '起草与审稿' }));

      const openButtons = await screen.findAllByRole('button', { name: '打开' });
      expect(openButtons.length).toBe(3);
      vi.mocked(fetchStoryChapter).mockResolvedValueOnce({ kind: 'ok', chapter: {id: 'ch_1', project_id: 'alpha', content: '原稿'} } as never);
      vi.mocked(fetchDraftCandidate).mockResolvedValueOnce({ kind: 'ok', candidate: {id: 'cand_1', chapter_id: 'ch_2', narrative_run_id: 'run_1', content: '别章候选'} } as never);
      fireEvent.click(openButtons[0]);
      expect(await screen.findByRole('button', { name: '刷新候选和章节' })).toBeTruthy();
      expect(await screen.findByText(/候选稿与本章记录不符/)).toBeTruthy();
      expect(fetchDraftCandidate).toHaveBeenCalledWith('alpha', 'cand_1');
      fireEvent.click(openButtons[1]);
      expect(await screen.findByText('原回合留下的提纲')).toBeTruthy();
      fireEvent.click(openButtons[2]);
      expect(await screen.findByText('渡船离岸，她才想起那封信。')).toBeTruthy();
      expect(onOpenDocument).not.toHaveBeenCalled();
      expect(onOpenStory).not.toHaveBeenCalled();
    } finally {
      fetchMock.mockRestore();
    }
  });

  function prepareWorkflowChapter() {
    vi.mocked(fetchBlueprintChapters).mockResolvedValue({
      kind: 'ok',
      value: { items: [chapterRow()], next_cursor: null, has_more: false },
    });
    vi.mocked(fetchBlueprintCurrent).mockResolvedValue({
      kind: 'ok',
      value: {
        ...bookCurrent('alpha', 'hash_ch', 'adopted'),
        scope: { kind: 'chapter', chapter_id: 'ch_1' },
        target_ref: { ...bookCurrent('alpha', 'h', 'empty').target_ref, scope_key: 'chapter:ch_1' },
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
    useBlueprintStore.setState({ projectId: 'alpha', scopeKey: 'chapter:ch_1' });
  }

  it('正文落盘或采用后，仅同一项目的已打开工作流重读各项依据和报告', async () => {
    prepareWorkflowChapter();
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('button', { name: '起草与审稿' }));
    fireEvent.click(await screen.findByRole('tab', { name: '全部面板' }));
    await screen.findByText('暂无检查报告');
    const reads = [fetchBlueprintCurrent, fetchChapterSettlement, fetchLatestSeamReview,
      fetchLatestBlindReader, fetchObservationDigest, fetchLatestNarrativeReviewReport];
    const counts = () => reads.map(fn => vi.mocked(fn).mock.calls.length);
    const before = counts();
    act(() => invalidateChapterRead('elsewhere', 'ch_1'));
    expect(counts()).toEqual(before);
    act(() => invalidateChapterRead('alpha', 'ch_1'));
    await waitFor(() => expect(counts()).toEqual(before.map(n => n + 1)));
    expect(screen.getByRole('tab', { name: '全部面板', selected: true })).toBeTruthy();
  });

  it('refreshes digest bar and settlement panel when a sibling workflow panel changes audit state', async () => {
    prepareWorkflowChapter();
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
    fireEvent.click(await screen.findByRole('button', { name: '更多' }));
    fireEvent.click(screen.getByRole('button', { name: '起草与审稿' }));
    fireEvent.click(await screen.findByRole('tab', { name: '全部面板' }));
    await waitFor(() => expect(screen.getByTestId('digest-unwaived-observations').textContent).toBe('0'));
    const initialSettlementCalls = vi.mocked(fetchChapterSettlement).mock.calls.length;

    fireEvent.click(screen.getByRole('button', { name: '运行盲读审稿' }));
    await waitFor(() => {
      expect(screen.getByTestId('digest-unwaived-observations').textContent).toBe('2');
      expect(vi.mocked(fetchChapterSettlement).mock.calls.length).toBeGreaterThan(initialSettlementCalls);
    });
  });
});

describe('在同一份构思上写全书、试写和分章', () => {
  beforeEach(() => {
    useEditorDrafts.getState().reset();
    vi.mocked(fetchBlueprintOutline).mockResolvedValue(emptyPage());
  });
  it('不要求先填表，选段试写保留输入，不沿用整章起草模式，前后共享草稿', async () => {
    const onOpen = vi.fn();
    useAgentStore.getState().setDraft('trial', '先别改稿');
    useAgentStore.getState().setWorkflow('continue_chapter');
    usePlotNavigation.getState().attach({ projectId: 'alpha', sessionId: 'trial', chapterId: 'ch_old' });
    render(<BlueprintWorkspace projectId="alpha" sessionId="trial" onOpenDocument={vi.fn()} onOpenStory={onOpen} />);
    fireEvent.click(await screen.findByText('帮我构思'));
    const field = await screen.findByRole('textbox', { name: '大纲原文' });
    fireEvent.change(field, { target: { value: '坐一会儿。' } });
    fireEvent.click(screen.getByRole('button', { name: '试写这一场' }));
    expect(useAgentStore.getState().drafts.trial).toContain('坐一会儿。');
    expect(useAgentStore.getState().drafts.trial).toMatch(/^先别改稿/);
    expect(useAgentStore.getState().workflow).toBe('');
    expect(usePlotNavigation.getState().attachment).toBeNull();
    expect(onOpen).toHaveBeenCalledWith('task');
    fireEvent.click(await screen.findByText('全书设定'));
    expect((await screen.findByLabelText('大纲原文') as HTMLTextAreaElement).value).toBe('坐一会儿。');
    expect(screen.getByLabelText('主题').closest('details')?.open).toBe(false);
    expect(createStoryChapter).not.toHaveBeenCalled();
  });

  it('还没有对话也能带着选段去输入框，保留本项目已有输入和其他项目草稿', async () => {
    useAgentStore.setState({homeDrafts:{alpha:'留住沉默。',beta:'另一本书'},composerRequest:null});
    const open = vi.fn();
    render(<BlueprintWorkspace projectId="alpha" onOpenStory={open} onOpenDocument={vi.fn()} />);
    const field = await screen.findByRole('textbox',{name:'大纲原文'}) as HTMLTextAreaElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    fireEvent.change(field,{target:{value:'她走了。她又回来。'}});
    field.setSelectionRange(4,9);
    fireEvent.select(field);
    fireEvent.click(screen.getByRole('button',{name:'试写这一场'}));
    const state = useAgentStore.getState();
    expect(state.homeDrafts.alpha).toMatch(/^留住沉默。/);
    expect(state.homeDrafts.alpha).toContain('她又回来。');
    expect(state.homeDrafts.alpha).not.toContain('她走了。');
    expect(state.homeDrafts.beta).toBe('另一本书');
    expect(state.composerRequest).toMatchObject({targetSessionId:null,blueprintTarget:{projectId:'alpha',chapter:null}});
    expect(open).toHaveBeenCalledWith('task');
  });

  it('提案带入正在编辑的文字，清除整章编排，不向群聊带入原文', async () => {
    const props = {projectId:'alpha',onOpenStory:vi.fn(),onOpenDocument:vi.fn()};
    useAgentStore.getState().setWorkflow('continue_chapter');
    useAgentStore.getState().setDraft('design','保留对话');
    const {rerender} = render(<BlueprintWorkspace {...props} sessionId="design" />);
    fireEvent.click(await screen.findByText('全书设定'));
    const field = await screen.findByRole('textbox',{name:'创作前提'}) as HTMLTextAreaElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    fireEvent.change(field,{target:{value:'他每天带两双筷子。'}});
    fireEvent.click(await screen.findByText('帮我构思'));
    fireEvent.click(screen.getByRole('button',{name:'拟定全书蓝图提案'}));
    const state = useAgentStore.getState();
    expect(state.drafts.design).toMatch(/^保留对话/);
    expect(state.drafts.design).toContain('他每天带两双筷子。');
    expect(state.workflow).toBe('');
    rerender(<BlueprintWorkspace {...props} groupChatActive />);
    expect(screen.queryByTestId('blueprint-agent-actions')).toBeNull();
  });

  it('可以从空白或当前大纲向智能体要整份大纲提案，在作者点发送前不写入', async () => {
    const open = vi.fn();
    useAgentStore.getState().setDraft('outline','再细想一遍。');
    render(<BlueprintWorkspace projectId="alpha" sessionId="outline" onOpenStory={open} onOpenDocument={vi.fn()} />);
    const field = await screen.findByRole('textbox',{name:'大纲原文'}) as HTMLTextAreaElement;
    fireEvent.click(await screen.findByText('帮我构思'));
    const ask = await screen.findByRole('button',{name:'拟定全书大纲'}) as HTMLButtonElement;
    await waitFor(() => expect(ask.disabled).toBe(false));
    fireEvent.change(field,{target:{value:'女儿放下包。#回家'}});
    fireEvent.click(ask);
    const text = useAgentStore.getState().drafts.outline;
    expect(text).toMatch(/^再细想一遍。/);
    expect(text).toContain('只拟定全书大纲');
    expect(text).toContain('全书蓝图提案');
    expect(text).toContain('女儿放下包。#回家');
    expect(text).toContain('不要直接采用');
    fireEvent.click(screen.getByRole('button',{name:'试写这一场'}));
    expect(useAgentStore.getState().drafts.outline).toBe(text);
    expect(useAgentStore.getState().composerRequest).toMatchObject({preserveDraft:true, targetSessionId:'outline'});
    expect(useAgentStore.getState().composerRequest?.text).toContain('只试写这一场');
    expect(useAgentStore.getState().composerRequest?.text).not.toContain('只拟定全书大纲');
    expect(createStoryChapter).not.toHaveBeenCalled();
    expect(field.value).toBe('女儿放下包。#回家');
    expect(open).toHaveBeenCalledWith('task');
  });

  it('只读核对建章期间保持锁定，确认成功后同样带入选段，始终只发一次建章请求', async () => {
    const current = bookCurrent('alpha','h0','empty');
    const target: BlueprintCurrent = {
      ...current, scope:{kind:'chapter', chapter_id:'new'}, target_ref: {...current.target_ref, scope_key:'chapter:new'},
      content:{kind:'chapter',title:'晚饭',direction:'',purpose:'',outline:[],goals:[],author_notes:'',pov_entity_id:null,
        conflict_and_emotion:'',participant_entity_ids:[],references:[],thread_plans:[]},
    };
    vi.mocked(fetchBlueprintCurrent).mockImplementation(async (_,key) => ({kind:'ok',value:key === 'book' ? current : target}));
    vi.mocked(fetchBlueprintChapters).mockResolvedValueOnce(emptyPage()).mockResolvedValue({
      kind: 'ok', value: {items:[chapterRow({chapter_id:'new', title:'晚饭', note_path:'章节/晚饭.md', scope_key:'chapter:new'})],has_more:false,next_cursor:null},
    });
    vi.mocked(createStoryChapter).mockResolvedValue({kind:'unknown-outcome',detail:'offline'});
    let done!: () => void;
    vi.mocked(fetchDocumentOperation).mockImplementation(() => new Promise(resolve => {
      done = () => resolve({kind:'ok',status:'applied',errorCode:null});
    }));
    renderWorkspace();
    const field = await screen.findByRole('textbox', {name:'大纲原文'}) as HTMLTextAreaElement;
    await waitFor(() => expect(field.disabled).toBe(false));
    fireEvent.change(field, {target:{value:'晚饭\n谁也没动。'}});
    field.setSelectionRange(0,field.value.length);
    fireEvent.select(field);
    fireEvent.click(screen.getByRole('button', {name:'用选段建章'}));
    const button = screen.getByRole('button', {name:'创建空章并带入章纲'}) as HTMLButtonElement;
    fireEvent.click(button);
    await waitFor(() => expect(fetchDocumentOperation).toHaveBeenCalled());
    expect(button.disabled).toBe(true);
    fireEvent.click(button);
    await act(async () => done());
    expect(await screen.findByText(/已带入本章草稿/)).toBeTruthy();
    expect(createStoryChapter).toHaveBeenCalledTimes(1);
    expect(useEditorDrafts.getState().read(blueprintEditorIdentity('alpha','chapter:new'))?.content)
      .toMatchObject({direction:field.value});
  });

  it('在新章回执到达前已打开另一页时，不会把作者拉回来', async () => {
    let done!: () => void;
    vi.mocked(createStoryChapter).mockImplementation(() => new Promise(resolve => {
      done = () => resolve({kind:'ok',chapter:{id:'new',title:'相遇',project_id:'alpha',note_path:'章节/相遇.md'}} as never);
    }));
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button',{name:'新建章节'}));
    fireEvent.change(screen.getByLabelText('新建章节标题'), {target:{value:'相遇'}});
    fireEvent.click(screen.getByRole('button',{name:'新建章节并打开蓝图'}));
    fireEvent.click(screen.getByRole('button',{name:'全书大纲'}));
    await screen.findByRole('textbox',{name:'大纲原文'});
    await act(async () => done());
    expect(useBlueprintStore.getState().scopeKey).toBe('book');
    expect(screen.getByRole('textbox',{name:'大纲原文'})).toBeTruthy();
  });

  it('建章前可取消，确认后保留原文，仅将选段带进新章手稿', async () => {
    const target: BlueprintCurrent = {
      ...bookCurrent('alpha', 'ch_hash', 'empty'), scope: {kind: 'chapter', chapter_id:'ch_new'},
      target_ref: { ...bookCurrent('alpha', 'ch_hash', 'empty').target_ref, scope_key:'chapter:ch_new' },
      content: {kind:'chapter', title:'晚饭', purpose:'', direction:'', outline:[], goals:[], conflict_and_emotion:'',
        author_notes:'', pov_entity_id:null, participant_entity_ids:[], references:[], thread_plans:[]},
    };
    vi.mocked(fetchBlueprintCurrent).mockImplementation(async (_, scope) => ({
      kind:'ok', value: scope === 'book' ? bookCurrent('alpha', 'book_hash', 'empty') : target,
    }));
    vi.mocked(createStoryChapter).mockResolvedValue({
      kind:'ok', chapter: {id:'ch_new', title:'晚饭', note_path:'章节/晚饭.md', project_id:'alpha', status:'planned',
        pov_entity_id:null, participant_entity_ids:[], contract:{}, current_revision_id:'rev_new', content_hash:'',
        content_available:true, created_at:'', updated_at:''},
    });
    renderWorkspace();
    fireEvent.click(await screen.findByRole('button', { name: '全书大纲' }));
    const field = await screen.findByRole('textbox', { name: '大纲原文' }) as HTMLTextAreaElement;
    fireEvent.change(field, {target:{value:'## 晚饭\n两人都没走。'}});
    field.setSelectionRange(0,field.value.length);
    fireEvent.select(field);
    fireEvent.click(screen.getByRole('button', {name:'用选段建章'}));
    expect(createStoryChapter).not.toHaveBeenCalled();
    expect(screen.getByRole('textbox',{name:'新章标题'})).toBe(document.activeElement);
    fireEvent.click(screen.getByRole('button',{name:'取消建章'}));
    expect(screen.getByRole('textbox', { name: '大纲原文' })).toBe(field);
    fireEvent.click(screen.getByRole('button', {name:'用选段建章'}));
    fireEvent.click(screen.getByRole('button', {name:'创建空章并带入章纲'}));
    await waitFor(()=>expect(createStoryChapter).toHaveBeenCalledTimes(1));
    const request = vi.mocked(createStoryChapter).mock.calls[0][1];
    expect(request.title).toBe('晚饭');
    expect(request).not.toHaveProperty('content');
    expect(await screen.findByText(/已带入本章草稿/)).toBeTruthy();
    expect((await screen.findByLabelText('这一章会发生什么') as HTMLTextAreaElement).value).toContain('两人都没走。');
    expect(screen.getByText('添加条目').closest('details')?.open).toBe(false);
    const calls = vi.mocked(fetchThreads).mock.calls.length;
    const direction = screen.getByLabelText('这一章会发生什么');
    fireEvent.change(direction, {target:{value:'窗外'}});
    fireEvent.change(direction, {target:{value:'窗外下雨了'}});
    expect(vi.mocked(fetchThreads).mock.calls.length).toBe(calls);
    expect(screen.queryByText('未指定人物')).toBeNull();
    expect(screen.queryByText('未关联故事线')).toBeNull();
    expect(useEditorDrafts.getState().read({projectId:'alpha',scopeKey:'book',draftId:null})?.content).toMatchObject({structure:field.value});
  });
});

it('新书直接写大纲，只有一个全书入口，讨论和设定按需展开', async () => {
  renderWorkspace();
  const input = await screen.findByPlaceholderText('先记下最想写的那一幕');
  expect(screen.queryByRole('button', { name: '全书蓝图' })).toBeNull();
  expect(screen.getByRole('button', { name: /灵感/ })).toBeTruthy();
  expect(screen.getByText('全书设定')).toBeTruthy();
  fireEvent.change(input, { target: { value: '她没再看表。\n\n　汽笛响了。' } });
  expect((input as HTMLTextAreaElement).value).toBe('她没再看表。\n\n　汽笛响了。');
  expect(createStoryChapter).not.toHaveBeenCalled();
});

it('灵感只筛选原文，加入后可撤销且不创建章节', async () => {
  vi.mocked(fetchBlueprintOutline).mockResolvedValue(emptyPage() as never);
  renderWorkspace();
  const input = await screen.findByLabelText('大纲原文');
  const original = '第一章\n\n　收碗。';
  fireEvent.change(input, { target: { value: original } });
  fireEvent.click(screen.getByRole('button', { name: /灵感/ }));
  fireEvent.change(screen.getByLabelText('随手记'), { target: { value: '没再看表。' } });
  fireEvent.click(screen.getByRole('button', { name: '记下灵感' }));
  expect(await screen.findByText('没再看表。')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '撤销上次整理' }));
  fireEvent.click(screen.getByRole('button', { name: '全书大纲' }));
  expect((await screen.findByLabelText('大纲原文') as HTMLTextAreaElement).value).toBe(original);
  expect(createStoryChapter).not.toHaveBeenCalled();
});

it('本章没有自由走向时仍可读到旧章纲，选句后只把所选内容交给助手', async () => {
  const value = bookCurrent('alpha', 'h', 'adopted');
  vi.mocked(fetchBlueprintCurrent).mockResolvedValue({kind:'ok', value: {
    ...value, scope: {kind:'chapter', chapter_id:'dinner'}, target_ref:{ ...value.target_ref, scope_key:'chapter:dinner'},
    content: {kind:'chapter', title:'晚饭', purpose:'不要泄露信的来历', direction:'', goals:[], outline:[{id:'item',text:'他替女儿添饭。'}],
      author_notes:'', pov_entity_id:null, participant_entity_ids:[], conflict_and_emotion:'', references:[], thread_plans:[]},
  }});
  useBlueprintStore.setState({projectId:'alpha',scopeKey:'chapter:dinner'});
  vi.mocked(fetchBlueprintChapters).mockResolvedValue({ kind: 'ok', value: {
    items: [chapterRow({title:'渡口',note_path:'上卷/渡口.md'}),
      chapterRow({title:'渡口',note_path:'下卷/渡口.md',chapter_id:'ch_2',scope_key:'chapter:ch_2'})],
    next_cursor: 'more', has_more: true,
  } });
  vi.mocked(fetchStoryChapter).mockResolvedValue({ kind:'ok', chapter:{project_id:'alpha', id:'dinner', note_path:'尾声/晚饭.md'} } as never);
  useAgentStore.getState().setDraft('evening', '');
  render(<BlueprintWorkspace projectId="alpha" sessionId="evening" onOpenDocument={vi.fn()} />);
  const area = await screen.findByLabelText('这一章会发生什么') as HTMLTextAreaElement;
  expect(screen.getByText('他替女儿添饭。').closest('details')).toBeNull();
  expect(screen.queryByText(/未识别的当前值/)).toBeNull();
  expect(screen.getByRole('button', { name: /渡口.*上卷/ })).toBeTruthy();
  expect(screen.getByRole('button', { name: /渡口.*下卷/ })).toBeTruthy();
  expect(fetchStoryChapter).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole('button',{name:'打开正文'}));
  await waitFor(() => expect(fetchStoryChapter).toHaveBeenCalledWith('alpha','dinner'));
  fireEvent.change(area, {target:{value:'她走过来，坐下。'}});
  area.setSelectionRange(5,8);
  fireEvent.select(area);
  fireEvent.click(screen.getByRole('button', {name:'试写这一场'}));
  expect(useAgentStore.getState().drafts.evening).toContain('坐下。');
  expect(useAgentStore.getState().drafts.evening).not.toMatch(/她走过来|泄露|添饭/);
});

it('重新打开时最近的章节已删除，回到全书大纲', async () => {
  useBlueprintStore.setState({projectId:'alpha',scopeKey:'chapter:gone'});
  vi.mocked(fetchBlueprintCurrent).mockResolvedValueOnce({kind:'not-found'});
  renderWorkspace();
  expect(await screen.findByLabelText('大纲原文')).toBeTruthy();
  expect(useBlueprintStore.getState().scopeKey).toBe('book');
});
