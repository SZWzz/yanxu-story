import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createEntity,
  createFact,
  createThread,
  fetchEntities,
  fetchEntityTypes,
  fetchFacts,
  fetchThreads,
  patchFact,
  storyDocumentPath,
} from '../../services/story';
import { useDocumentsStore } from '../../state/documents';
import { useLayoutStore } from '../../state/layout';
import { useStoryStore } from '../../state/story';
import { StoryPanel } from './StoryPanel';
import type { StoryEntityRow, StoryFactRow, StoryThreadRow } from '../../services/story';

vi.mock('../../services/story', async (importOriginal) => ({
  // 两份状态清单不打桩：面板下拉里的候选必须由真实清单驱动，
  // 否则桩替被测代码答了题（W1b 变异就是这样活下来的）。
  ...(await importOriginal<Record<string, unknown>>()),
  fetchEntityTypes: vi.fn(async () => ({ kind: 'ok', types: [{ id: 'character', label: 'Character' }] })),
  fetchRelationTypes: vi.fn(async () => ({ kind: 'ok', types: [{ id: 'friend', label: 'Friend' }] })),
  fetchEntities: vi.fn(async () => ({ kind: 'ok', entities: [], options: [] })),
  fetchRelationships: vi.fn(async () => ({ kind: 'ok', relationships: [] })),
  fetchFacts: vi.fn(async () => ({ kind: 'ok', facts: [] })),
  fetchThreads: vi.fn(async () => ({ kind: 'ok', threads: [] })),
  createEntity: vi.fn(),
  updateEntity: vi.fn(),
  createRelationship: vi.fn(),
  createFact: vi.fn(),
  patchFact: vi.fn(),
  createThread: vi.fn(),
  storyDocumentPath: vi.fn(() => null),
}));

function entity(over: Partial<StoryEntityRow> = {}): StoryEntityRow {
  return {
    id: 'ent_1',
    project_id: 'alpha',
    kind: 'character',
    name: '林九',
    summary: '调查者',
    aliases: [],
    status: 'active',
    metadata: {},
    created_at: '',
    updated_at: '',
    ...over,
  };
}

async function mount() {
  render(<StoryPanel projectId="alpha" />);
  await waitFor(() => expect(fetchEntities).toHaveBeenCalled());
  await act(async () => {});
}

beforeEach(() => {
  useStoryStore.getState().reset();
  useDocumentsStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchEntityTypes).mockResolvedValue({ kind: 'ok', types: [{ id: 'character', label: 'Character' }] });
  vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [] });
  vi.mocked(storyDocumentPath).mockReturnValue(null);
});

describe('story panel', () => {
  it('shows the rows the server listed and names the document it read them from', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(storyDocumentPath).mockReturnValue('人物.md');
    await mount();

    const row = screen.getByTestId('story-entity-row');
    expect(row.textContent).toContain('林九');
    expect(row.textContent).toContain('调查者');
    // The path is the server's, so the button cannot promise a file the record is not in.
    expect(screen.getByRole('button', { name: '打开 人物.md' })).toBeTruthy();
  });

  it('asks the document workspace to open the source path instead of opening it here', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(storyDocumentPath).mockReturnValue('人物.md');
    await mount();

    fireEvent.click(screen.getByRole('button', { name: '打开 人物.md' }));

    expect(useDocumentsStore.getState().openRequest?.path).toBe('人物.md');
    expect(useLayoutStore.getState().dockOpen).toBe(true);
  });

  it('sends a row filter to the server instead of filtering what it already has', async () => {
    // 上一批是「甲」，换筛选后服务端答的是「乙」：界面必须整批换掉。
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity({ id: 'a', name: '甲' })], options: [] });
    await mount();
    await waitFor(() => expect(screen.getByTestId('story-entity-row').textContent).toContain('甲'));

    const select = screen.getAllByText('类型')[0].parentElement?.querySelector('select');
    expect(select).toBeTruthy();
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity({ id: 'b', name: '乙' })], options: [] });
    fireEvent.change(select as HTMLSelectElement, { target: { value: 'character' } });

    await waitFor(() => expect(screen.getAllByTestId('story-entity-row')).toHaveLength(1));
    expect(fetchEntities).toHaveBeenLastCalledWith('alpha', { kind: 'character', status: 'active', q: '' });
    expect(screen.getByTestId('story-entity-row').textContent).toContain('乙');
  });

  it('says which face it could not read instead of calling it empty', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await mount();

    expect(screen.getByText('读不到这一面：network')).toBeTruthy();
    expect(screen.queryByText('这一面还没有条目。')).toBeNull();
  });

  it('keeps a refused create off the list and tells the author why', async () => {
    await mount();
    vi.mocked(createEntity).mockResolvedValueOnce({ kind: 'refused', message: 'name is required' });

    fireEvent.change(screen.getByLabelText('新设定名称'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: '加入设定' }));
    const notice = await screen.findByRole('status');
    expect(notice.textContent).toContain('name is required');
    // 被拒的写在 store 里就不进列表，界面不自己回滚。
    expect(screen.queryAllByTestId('story-entity-row')).toHaveLength(0);
  });

  it('adds the row the server returned after an accepted create', async () => {
    await mount();
    vi.mocked(createEntity).mockResolvedValueOnce({
      kind: 'ok',
      row: entity({ id: 'ent_new', name: '沈二' }),
      sync: { path: '人物.md', changed: true, operationId: 'op-1', chapterRevisionId: null },
    });

    fireEvent.change(screen.getByLabelText('新设定名称'), { target: { value: '沈二' } });
    fireEvent.click(screen.getByRole('button', { name: '加入设定' }));

    await waitFor(() => expect(screen.getByText('沈二')).toBeTruthy());
    expect(screen.getByRole('status').textContent).toContain('人物.md');
  });
});

// ---- T18 补 第 2 段：事实与伏笔的写面（此前这两面只有读）----

function factRow(over: Partial<StoryFactRow> = {}): StoryFactRow {
  return {
    id: 'fact_1',
    project_id: 'alpha',
    subject_entity_id: 'ent_1',
    predicate: '守着',
    object_entity_id: null,
    object_value: '灯塔',
    status: 'active',
    confidence: 'confirmed',
    source: 'author',
    evidence: [],
    notes: '',
    revision_id: 'r4',
    metadata: {},
    created_at: '',
    updated_at: '',
    ...over,
  };
}

function threadRow(over: Partial<StoryThreadRow> = {}): StoryThreadRow {
  return {
    id: 'thread_1',
    project_id: 'alpha',
    title: '门外的人是谁',
    summary: '第一条伏笔',
    status: 'open',
    entity_ids: [],
    chapter_ids: [],
    revision_id: 'initial',
    metadata: {},
    created_at: '',
    updated_at: '',
    ...over,
  };
}

async function openFace(label: string) {
  await mount();
  fireEvent.click(screen.getByRole('tab', { name: new RegExp(`^${label}$`) }));
  await act(async () => {});
}

describe('事实与伏笔的写面', () => {
  it('事实那一面能登记：主体只给服务端读到的设定，行是服务端答回来的', async () => {
    vi.mocked(fetchEntities).mockResolvedValue({
      kind: 'ok',
      entities: [entity({ id: 'ent_1', name: '林九' })],
      options: [],
    });
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [] });
    await openFace('事实');

    const subject = screen.getByLabelText('事实主体') as HTMLSelectElement;
    // 主体候选来自服务端读到的设定，且带名字 —— 作者不该在一串 id 里挑。
    expect(Array.from(subject.options).map((option) => option.textContent)).toEqual(['选择主体', '林九']);
    fireEvent.change(subject, { target: { value: 'ent_1' } });
    fireEvent.change(screen.getByLabelText('事实谓语'), { target: { value: '守着' } });
    fireEvent.change(screen.getByLabelText('事实对象'), { target: { value: '灯塔' } });
    expect((screen.getByRole('button', { name: '登记事实' }) as HTMLButtonElement).disabled).toBe(false);

    vi.mocked(createFact).mockResolvedValueOnce({
      kind: 'ok',
      row: factRow(),
      sync: { path: '事实.md', changed: true, operationId: 'op-1', chapterRevisionId: null },
    });
    fireEvent.click(screen.getByRole('button', { name: '登记事实' }));

    await waitFor(() => expect(createFact).toHaveBeenCalledTimes(1));
    expect(createFact).toHaveBeenCalledWith('alpha', {
      subject_entity_id: 'ent_1',
      predicate: '守着',
      object_value: '灯塔',
    });
    await waitFor(() => expect(screen.getByTestId('story-fact-row').textContent).toContain('灯塔'));
    expect(screen.getByRole('status').textContent).toContain('事实.md');
  });

  it('被拒的登记不进列表，原因留在屏幕上', async () => {
    vi.mocked(fetchEntities).mockResolvedValue({
      kind: 'ok',
      entities: [entity({ id: 'ent_1', name: '林九' })],
      options: [],
    });
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [] });
    await openFace('事实');
    vi.mocked(createFact).mockResolvedValueOnce({
      kind: 'refused',
      message: 'fact requires object_entity_id or object_value',
    });

    fireEvent.change(screen.getByLabelText('事实主体'), { target: { value: 'ent_1' } });
    fireEvent.change(screen.getByLabelText('事实谓语'), { target: { value: '守着' } });
    fireEvent.click(screen.getByRole('button', { name: '登记事实' }));

    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('没有被收下'));
    expect(screen.queryAllByTestId('story-fact-row')).toHaveLength(0);
  });

  it('没有读到主体时不摆表单，并说清要先去哪儿', async () => {
    // 一个面的表单不许靠"顺手再读一次别的面"来填候选：一面一次列表是 store 的既有不变量，
    // 而对着空下拉猜 id 的作者只会写出服务端不收的主体。
    vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [] });
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [] });
    await openFace('事实');

    expect(screen.getByText(/登记事实要先有主体/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '登记事实' })).toBeNull();
  });

  it('改一条事实的状态时，带的是这一行自己的 revision', async () => {
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [factRow({ revision_id: 'r4' })] });
    await openFace('事实');

    const row = screen.getByTestId('story-fact-row');
    const select = row.querySelector('select') as HTMLSelectElement;
    expect(Array.from(select.options).map((option) => option.value)).toEqual([
      'active',
      'superseded',
      'disputed',
      'archived',
    ]);
    vi.mocked(patchFact).mockResolvedValueOnce({
      kind: 'ok',
      row: factRow({ status: 'disputed', revision_id: 'r5' }),
      sync: null,
    });
    fireEvent.change(select, { target: { value: 'disputed' } });

    await waitFor(() =>
      expect(patchFact).toHaveBeenCalledWith('alpha', 'fact_1', { status: 'disputed' }, 'r4'),
    );
    await waitFor(() => expect(screen.getByTestId('story-fact-row').textContent).toContain('disputed'));
  });

  it('一次改动的答复回来之前，同一行不许多改一次', async () => {
    vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [factRow()] });
    await openFace('事实');
    let release: (value: unknown) => void = () => {};
    vi.mocked(patchFact).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }) as never,
    );

    const select = screen.getByTestId('story-fact-row').querySelector('select') as HTMLSelectElement;
    fireEvent.change(select, { target: { value: 'disputed' } });
    await waitFor(() => expect(patchFact).toHaveBeenCalledTimes(1));
    expect(select.disabled).toBe(true);
    release({ kind: 'ok', row: factRow({ status: 'disputed' }), sync: null });
    await waitFor(() => expect(screen.getByTestId('story-fact-row').querySelector('select')?.disabled).toBe(false));
  });

  it('伏笔那一面登记一条，行与状态都来自服务端', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [] });
    await openFace('伏笔');
    vi.mocked(createThread).mockResolvedValueOnce({
      kind: 'ok',
      row: threadRow({ id: 'thread_new' }),
      sync: { path: '故事线.md', changed: true, operationId: 'op-2', chapterRevisionId: null },
    });

    fireEvent.change(screen.getByLabelText('伏笔标题'), { target: { value: '门外的人是谁' } });
    fireEvent.change(screen.getByLabelText('伏笔简介'), { target: { value: '第一条伏笔' } });
    fireEvent.click(screen.getByRole('button', { name: '登记伏笔' }));

    await waitFor(() =>
      expect(createThread).toHaveBeenCalledWith('alpha', {
        title: '门外的人是谁',
        summary: '第一条伏笔',
        entityIds: [],
      }),
    );
    await waitFor(() => expect(screen.getByTestId('story-thread-row').textContent).toContain('门外的人是谁'));
    expect(screen.getByRole('status').textContent).toContain('故事线.md');
  });

  it('标题没填就不发登记请求', async () => {
    vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [] });
    await openFace('伏笔');
    expect((screen.getByRole('button', { name: '登记伏笔' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: '登记伏笔' }));
    expect(createThread).not.toHaveBeenCalled();
  });
});
