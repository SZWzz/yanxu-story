import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';

import { ChapterTaskPanel } from './ChapterTaskPanel';
import { useAgentStore } from '../../state/agent';
import { useChapterReadVersions } from '../../state/chapterReadVersions';
import { useDocumentsStore } from '../../state/documents';
import type { AgentSessionRow, AgentContextPreview } from '../../services/agent';
import type { StoryChapterRow, StoryEntityRow } from '../../services/story';
import { createSession, fetchTimeline } from '../../services/agent';
import { fetchChapters, fetchEntity, fetchStoryChapter } from '../../services/story';

vi.mock('../../services/story', () => ({
  fetchChapters: vi.fn(),
  fetchEntity: vi.fn(),
  fetchStoryChapter: vi.fn(),
}));

vi.mock('../../services/agent', async () => {
  const actual = await vi.importActual<typeof import('../../services/agent')>('../../services/agent');
  return { ...actual, createSession: vi.fn(), fetchTimeline: vi.fn() };
});

const chapter = (id: string, overrides: Partial<StoryChapterRow> = {}): StoryChapterRow => ({
  id,
  project_id: 'alpha',
  note_path: `章节/${id}.md`,
  title: `章节 ${id}`,
  status: 'draft',
  pov_entity_id: null,
  participant_entity_ids: [],
  contract: {},
  current_revision_id: `rev-${id}`,
  content_hash: `hash-${id}`,
  content_available: true,
  created_at: '',
  updated_at: '',
  ...overrides,
});

const session = (id: string, chapterId: string | null): AgentSessionRow => ({
  id,
  project_id: 'alpha',
  agent_id: 'story',
  chapter_id: chapterId,
  title: `任务 ${id}`,
  context: {},
  authorization_mode: 'ask',
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-01T00:00:00Z',
  archived: false,
});

const entity = (id: string, name: string): StoryEntityRow => ({
  id,
  project_id: 'alpha',
  kind: 'character',
  name,
  summary: '',
  aliases: [],
  status: 'active',
  metadata: {},
  revision_id: `rev-${id}`,
  source_stamp: null,
  created_at: '',
  updated_at: '',
});

const preview = (sourceId: string, label: string): AgentContextPreview => ({
  project_id: 'alpha',
  session_id: 's1',
  chapter_id: 'ch-1',
  scene: 'chapter_generation',
  scope: 'pov',
  fingerprint: `fp-${sourceId}`,
  preparation_id: `prep-${sourceId}`,
  viewer_filter_applied: true,
  purpose_applied: 'pov_generation',
  manifest: [{
    source_id: sourceId,
    type: 'event',
    label,
    selected: true,
    omitted_reason: '',
  }],
  coverage_gaps: [],
  budget: { selected_count: 1, used_chars: 10, max_chars: 1000 },
  pins: { resolved: [], refused: [] },
});

const baseProps = {
  projectId: 'alpha',
  sessionId: null,
  chapterId: null,
  referencePreview: null,
  referenceState: 'idle' as const,
  onRefreshReferences: vi.fn(),
  onOpenDocument: vi.fn(),
  onSessionCreated: vi.fn(),
  modelSummary: { label: '未配置模型', tone: 'warn' as const },
};

function detailFor(row: StoryChapterRow, content = '') {
  return { kind: 'ok' as const, chapter: { ...row, content } };
}

beforeEach(() => {
  vi.clearAllMocks();
  useAgentStore.getState().reset();
  useChapterReadVersions.getState().reset();
  useDocumentsStore.getState().reset();
  vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [] });
  vi.mocked(fetchEntity).mockImplementation(async (_projectId, entityId) => ({
    kind: 'ok', entity: entity(entityId, entityId),
  }));
  vi.mocked(fetchStoryChapter).mockResolvedValue({ kind: 'not-found' });
  vi.mocked(fetchTimeline).mockImplementation(async (_projectId, sessionId) => ({
    kind: 'ok', timeline: { session: session(sessionId, null), turns: [], events: [], last_sequence: 0, has_more: false },
  }));
});

describe('ChapterTaskPanel', () => {
  it('从指令打开详情也能直接收起，不用再输入指令', async () => {
    const close = vi.fn();
    render(<ChapterTaskPanel {...baseProps} showToggle={false} onClose={close} />);
    fireEvent.click(await screen.findByRole('button', { name: '关闭章节面板' }));
    expect(close).toHaveBeenCalledOnce();
  });
  it('starts collapsed and does not fetch chapter records until opened', () => {
    render(<ChapterTaskPanel {...baseProps} />);

    expect(screen.getByRole('button', { name: '本章任务' }).getAttribute('aria-expanded')).toBe('false');
    expect(fetchChapters).not.toHaveBeenCalled();
    expect(screen.queryByText('章节目标')).toBeNull();
  });

  it('shows an explicit no-chapter state and loads the project chapter list on demand', async () => {
    render(<ChapterTaskPanel {...baseProps} sessionId="s1" />);
    vi.mocked(fetchChapters).mockResolvedValueOnce({ kind: 'ok', chapters: [chapter('ch-1')] });

    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));

    expect(await screen.findByText('当前任务尚未选择章节。')).toBeTruthy();
    expect(fetchChapters).toHaveBeenCalledWith('alpha');
    expect(screen.getByRole('combobox', { name: '选择章节' })).toBeTruthy();
  });

  it('keeps a chapter with no goals or body writable and creates a session bound to it', async () => {
    const first = chapter('ch-1', { title: '无蓝图章节', status: 'planned' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first] });
    vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(first, ''));
    vi.mocked(createSession).mockResolvedValue({ kind: 'ok', session: session('new-task', 'ch-1') });
    vi.mocked(fetchTimeline).mockResolvedValue({
      kind: 'ok', timeline: { session: session('new-task', 'ch-1'), turns: [], events: [], last_sequence: 0, has_more: false },
    });
    render(<ChapterTaskPanel {...baseProps} />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));

    await screen.findByRole('option', { name: '无蓝图章节' });
    fireEvent.change(screen.getByRole('combobox', { name: '选择章节' }), { target: { value: 'ch-1' } });

    await screen.findByText(/未设置章节目标/);
    expect(screen.getByLabelText('章节状态').textContent).toBe('待写作');
    expect(screen.getByText('尚无正文')).toBeTruthy();
    expect(screen.getByRole('button', { name: '打开章节文稿' }).hasAttribute('disabled')).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: '为此章新建任务' }));

    await waitFor(() => expect(createSession).toHaveBeenCalledWith('alpha', {
      title: '写作：无蓝图章节', chapterId: 'ch-1', authorizationMode: 'auto',
    }));
    expect(baseProps.onSessionCreated).toHaveBeenCalledWith('new-task');
  });

  it('shows persisted goals and people, the local dirty draft, and selected sources from the current preview', async () => {
    const first = chapter('ch-1', {
      title: '灯塔初见',
      note_path: '章节/灯塔.md',
      pov_entity_id: 'person-1',
      participant_entity_ids: ['person-2'],
      contract: { goals: [{ id: 'goal-1', text: '主角发现灯塔并留下信物' }] },
    });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first] });
    vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(first, '保存正文'));
    vi.mocked(fetchEntity).mockImplementation(async (_projectId, entityId) => ({
      kind: 'ok', entity: entity(entityId, entityId === 'person-1' ? '林澄' : '守塔人'),
    }));
    useDocumentsStore.getState().openDocument({
      documentId: 'doc-1', path: '章节/灯塔.md', content: '保存正文', fingerprint: 'fp-doc',
    });
    useDocumentsStore.getState().updateDraft('doc-1', '作者尚未保存的新段落');

    render(<ChapterTaskPanel
      {...baseProps}
      sessionId="s1"
      chapterId="ch-1"
      referencePreview={preview('event:evt-1', '守塔人敲门')}
      referenceState="ready"
    />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));

    expect(await screen.findByText('主角发现灯塔并留下信物')).toBeTruthy();
    expect(await screen.findByText('视角人物：林澄')).toBeTruthy();
    expect(await screen.findByText('参与人物：守塔人')).toBeTruthy();
    expect(screen.getByText('正文有未保存修改')).toBeTruthy();
    expect(screen.getByText('守塔人敲门')).toBeTruthy();
    expect(screen.getByText(/模型：未配置模型/)).toBeTruthy();
    act(() => screen.getByRole('button', { name: '打开章节文稿' }).click());
    expect(baseProps.onOpenDocument).toHaveBeenCalledWith('章节/灯塔.md');
    expect(fetchStoryChapter).toHaveBeenCalledWith('alpha', 'ch-1');
  });

  it('switches chapters by creating a new bound session and preserves the old task draft', async () => {
    const first = chapter('ch-1', { title: '第一章' });
    const second = chapter('ch-2', { title: '第二章' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first, second] });
    vi.mocked(fetchStoryChapter).mockImplementation(async (_projectId, id) => detailFor(id === 'ch-1' ? first : second, '正文'));
    vi.mocked(createSession).mockResolvedValue({ kind: 'ok', session: session('task-ch-2', 'ch-2') });
    vi.mocked(fetchTimeline).mockResolvedValue({
      kind: 'ok', timeline: { session: session('task-ch-2', 'ch-2'), turns: [], events: [], last_sequence: 0, has_more: false },
    });
    useAgentStore.setState({ sessions: [session('task-ch-1', 'ch-1')], drafts: { 'task-ch-1': '旧章节未发送草稿' } });

    render(<ChapterTaskPanel {...baseProps} sessionId="task-ch-1" chapterId="ch-1" />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));
    await screen.findByRole('heading', { name: '第一章' });
    fireEvent.change(screen.getByRole('combobox', { name: '选择章节' }), { target: { value: 'ch-2' } });
    await screen.findByRole('heading', { name: '第二章' });
    fireEvent.click(screen.getByRole('button', { name: '切换到此章任务' }));

    await waitFor(() => expect(createSession).toHaveBeenCalledWith('alpha', {
      title: '写作：第二章', chapterId: 'ch-2', authorizationMode: 'auto',
    }));
    expect(useAgentStore.getState().drafts['task-ch-1']).toBe('旧章节未发送草稿');
    expect(useAgentStore.getState().sessions.find((row) => row.id === 'task-ch-1')?.chapter_id).toBe('ch-1');
    expect(baseProps.onSessionCreated).toHaveBeenCalledWith('task-ch-2');
  });

  it('replaces displayed sources when Composer supplies an updated preview', async () => {
    const first = chapter('ch-1', { title: '第一章' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first] });
    vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(first, '正文'));
    const { rerender } = render(<ChapterTaskPanel
      {...baseProps} chapterId="ch-1" referencePreview={preview('event:old', '旧资料')} referenceState="ready"
    />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));
    expect(await screen.findByText('旧资料')).toBeTruthy();
    rerender(<ChapterTaskPanel
      {...baseProps} chapterId="ch-1" referencePreview={preview('event:new', '更新后的资料')} referenceState="ready"
    />);
    expect(await screen.findByText('更新后的资料')).toBeTruthy();
    expect(screen.queryByText('旧资料')).toBeNull();
  });

  it('reports unavailable and stale reference state without disabling manual document access', async () => {
    const first = chapter('ch-1', { title: '第一章' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first] });
    vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(first, '正文'));
    render(<ChapterTaskPanel
      {...baseProps}
      chapterId="ch-1"
      referenceState="unauthorized"
      referencePreview={null}
    />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));

    expect(await screen.findByText('需要登录才能读取本次参考资料。')).toBeTruthy();
    expect(screen.getByRole('button', { name: '打开章节文稿' }).hasAttribute('disabled')).toBe(false);
    act(() => fireEvent.click(screen.getByRole('button', { name: '打开章节文稿' })));
    expect(baseProps.onOpenDocument).toHaveBeenCalledWith(first.note_path);
  });

  it('reports a canceled reference preparation explicitly', async () => {
    const first = chapter('ch-1', { title: '第一章' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first] });
    vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(first, '正文'));
    render(<ChapterTaskPanel
      {...baseProps}
      chapterId="ch-1"
      referenceState="canceled"
    />);

    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));

    expect(await screen.findByText('参考资料准备已取消；可以重新准备。')).toBeTruthy();
  });

  it('never displays an old preview as current after the context goes stale', async () => {
    const first = chapter('ch-1', { title: '第一章' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first] });
    vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(first, '正文'));
    render(<ChapterTaskPanel
      {...baseProps}
      chapterId="ch-1"
      referencePreview={null}
      referenceState="stale"
    />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));

    expect(await screen.findByText('章节或相关资料有变化，请刷新参考资料后再确认来源。')).toBeTruthy();
    expect(screen.getByRole('button', { name: '打开章节文稿' }).hasAttribute('disabled')).toBe(false);
  });

  it('re-reads the chapter body after a proven save invalidates its document path', async () => {
    const first = chapter('ch-1', { title: '第一章', note_path: '章节/1.md' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first] });
    vi.mocked(fetchStoryChapter).mockResolvedValueOnce(detailFor(first, ''));
    render(<ChapterTaskPanel {...baseProps} chapterId="ch-1" />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));

    expect(await screen.findByText('尚无正文')).toBeTruthy();

    vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(first, '刚保存的正文'));
    act(() => { useChapterReadVersions.getState().invalidateByPath('alpha', '章节/1.md'); });

    expect(await screen.findByText('正文已有保存版本')).toBeTruthy();
    expect(vi.mocked(fetchStoryChapter).mock.calls.length).toBe(2);
  });

  it('jumps to this chapter\u2019s blueprint only when the shell wired the action', async () => {
    const first = chapter('ch-1', { title: '第一章', note_path: '章节/1.md' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first] });
    vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(first, '正文'));
    const onOpenBlueprint = vi.fn();

    render(<ChapterTaskPanel {...baseProps} chapterId="ch-1" onOpenBlueprint={onOpenBlueprint} />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));
    fireEvent.click(await screen.findByRole('button', { name: '打开本章蓝图' }));

    // 只负责跳转，带的是真实 chapter id；编辑/采用都留在蓝图面。
    expect(onOpenBlueprint).toHaveBeenCalledWith('ch-1');
  });

  it('shows both identities and refuses to call the bound task preview valid for the browsed chapter', async () => {
    const bound = chapter('ch-1', { title: '第一章' });
    const browsed = chapter('ch-2', { title: '第二章' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [bound, browsed] });
    vi.mocked(fetchStoryChapter).mockImplementation(async (_projectId, id) =>
      detailFor(id === 'ch-1' ? bound : browsed, '正文'));
    render(<ChapterTaskPanel
      {...baseProps}
      sessionId="task-ch-1"
      chapterId="ch-1"
      referencePreview={preview('event:evt-1', '属于第一章的资料')}
      referenceState="ready"
    />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));
    await screen.findByRole('heading', { name: '第一章' });

    fireEvent.change(screen.getByRole('combobox', { name: '选择章节' }), { target: { value: 'ch-2' } });
    await screen.findByRole('heading', { name: '第二章' });

    expect(screen.getByText(/你正在查看「第二章」。下方资料对应的是任务所选的「第一章」/)).toBeTruthy();
    expect(screen.getByText(/无法用于当前章节/)).toBeTruthy();
    expect(screen.queryByText('本次参考资料预览当前有效。')).toBeNull();
  });

  it('reuses the most recent unarchived session for the selected chapter before creating a duplicate (W2D-T5)', async () => {
    const first = chapter('ch-1', { title: '第一章' });
    const second = chapter('ch-2', { title: '第二章' });
    vi.mocked(fetchChapters).mockResolvedValue({ kind: 'ok', chapters: [first, second] });
    vi.mocked(fetchStoryChapter).mockImplementation(async (_projectId, id) => detailFor(id === 'ch-1' ? first : second, '正文'));
    vi.mocked(createSession).mockClear();
    vi.mocked(fetchTimeline).mockResolvedValue({
      kind: 'ok', timeline: { session: session('existing-ch-2', 'ch-2'), turns: [], events: [], last_sequence: 0, has_more: false },
    });
    useAgentStore.setState({
      sessions: [
        session('task-ch-1', 'ch-1'),
        { ...session('existing-ch-2', 'ch-2'), updated_at: '2026-12-20T12:00:00Z' },
        { ...session('archived-ch-2', 'ch-2'), archived: true, updated_at: '2026-12-21T12:00:00Z' },
      ],
    });

    render(<ChapterTaskPanel {...baseProps} sessionId="task-ch-1" chapterId="ch-1" />);
    fireEvent.click(screen.getByRole('button', { name: '本章任务' }));
    await screen.findByRole('heading', { name: '第一章' });
    fireEvent.change(screen.getByRole('combobox', { name: '选择章节' }), { target: { value: 'ch-2' } });
    await screen.findByRole('heading', { name: '第二章' });
    fireEvent.click(screen.getByRole('button', { name: '切换到此章任务' }));

    await waitFor(() => expect(baseProps.onSessionCreated).toHaveBeenCalledWith('existing-ch-2'));
    expect(createSession).not.toHaveBeenCalled();

    // Secondary action explicitly creates a new session
    vi.mocked(createSession).mockResolvedValue({ kind: 'ok', session: session('fresh-ch-2', 'ch-2') });
    fireEvent.click(screen.getByRole('button', { name: '新建本章对话' }));
    await waitFor(() => expect(createSession).toHaveBeenCalledWith('alpha', {
      title: '写作：第二章', chapterId: 'ch-2', authorizationMode: 'auto',
    }));
  });
});

it.each([['review', '待审阅'], ['archived', '已归档'], ['completed', '已完成']])('绑定章节 %s 的写作状态与正文保存情况可同时查看', async (status, label) => {
  const current = chapter('ch-2', { title:'第二章', status });
  vi.mocked(fetchChapters).mockResolvedValue({kind:'ok',chapters:[current]});
  vi.mocked(fetchStoryChapter).mockResolvedValue(detailFor(current, '保存的文字'));
  render(<ChapterTaskPanel {...baseProps} modelSummary={{ tone: 'ok', label: '已连接' }}
    sessionId="s2" chapterId="ch-2" showToggle={false} />);
  expect(await screen.findByText('正文已有保存版本')).toBeTruthy();
  expect(screen.getByLabelText('章节状态').textContent).toBe(label);
  expect(screen.getByLabelText('章节正文状态').textContent).toContain('5 字');
  expect(screen.queryByText(/你可以继续写作/)).toBeNull();
  expect(screen.queryByRole('button', {name:'当前任务已关联本章'})).toBeNull();
  expect(screen.getByRole('heading', {name:'第二章'})).toBeTruthy();
});
