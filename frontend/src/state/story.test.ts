import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createEntity,
  createRelationship,
  fetchEntities,
  fetchEntityTypes,
  fetchFacts,
  fetchRelationTypes,
  fetchRelationships,
  fetchThreads,
  patchFact,
  patchRelationship,
  patchThread,
  createFact,
  createThread,
  storyDocumentPath,
  updateEntity,
  type StoryEntityRow,
  type StoryFactRow,
  type StoryThreadRow,
} from '../services/story';
import { useStoryStore } from './story';

vi.mock('../services/story', async (importOriginal) => ({
  // `storyDocumentPath` stays real: stubbing it is what hid a wrong-argument bug that
  // only the browser case could see.
  ...(await importOriginal<Record<string, unknown>>()),
  fetchEntityTypes: vi.fn(async () => ({
    kind: 'ok',
    types: [{ id: 'character', label: '人物', creation_mode: 'entity', canonical_kind: 'character' }],
  })),
  fetchRelationTypes: vi.fn(async () => ({ kind: 'ok', types: [{ id: 'friend', label: 'Friend' }] })),
  fetchEntities: vi.fn(async () => ({ kind: 'ok', entities: [], options: [] })),
  fetchRelationships: vi.fn(async () => ({ kind: 'ok', relationships: [] })),
  fetchFacts: vi.fn(async () => ({ kind: 'ok', facts: [] })),
  fetchThreads: vi.fn(async () => ({ kind: 'ok', threads: [] })),
  createEntity: vi.fn(),
  updateEntity: vi.fn(),
  createRelationship: vi.fn(),
  patchRelationship: vi.fn(),
  createFact: vi.fn(),
  patchFact: vi.fn(),
  patchThread: vi.fn(),
  createThread: vi.fn(),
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
    revision_id: 'rev_ent_1',
    source_stamp: null,
    created_at: '',
    updated_at: '',
    ...over,
  };
}

beforeEach(() => {
  useStoryStore.getState().reset();
  vi.clearAllMocks();
  vi.mocked(fetchEntityTypes).mockResolvedValue({
    kind: 'ok',
    types: [{ id: 'character', label: '人物', creation_mode: 'entity', canonical_kind: 'character' }],
  });
  vi.mocked(fetchRelationTypes).mockResolvedValue({ kind: 'ok', types: [{ id: 'friend', label: 'Friend' }] });
  vi.mocked(fetchEntities).mockResolvedValue({ kind: 'ok', entities: [], options: [] });
  vi.mocked(fetchRelationships).mockResolvedValue({ kind: 'ok', relationships: [] });
  vi.mocked(fetchFacts).mockResolvedValue({ kind: 'ok', facts: [] });
  vi.mocked(fetchThreads).mockResolvedValue({ kind: 'ok', threads: [] });
});

function holdRelationTypes() {
  let release!: () => void;
  vi.mocked(fetchRelationTypes).mockImplementationOnce(() => new Promise((resolve) => {
    release = () => resolve({ kind: 'ok', types: [{ id: 'located_in', label: '位于' }] });
  }));
  return () => release();
}

describe('story store', () => {
  it('shows what the server listed for the project it was pointed at', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    await useStoryStore.getState().load('alpha');
    expect(useStoryStore.getState().entities.map((row) => row.id)).toEqual(['ent_1']);
    expect(vi.mocked(fetchEntities)).toHaveBeenCalledWith('alpha', {
      kind: '', status: 'active', q: '', limit: 50, offset: 0,
    });
  });

  it('keeps both type catalogs when a search finishes before the initial load', async () => {
    const release = holdRelationTypes();
    const store = useStoryStore.getState();
    const pending = store.load('alpha');
    store.setFilters({ q: '林九' });
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    await store.searchEntities('alpha');
    release();
    await pending;

    const state = useStoryStore.getState();
    expect(state.relationTypes.map((type) => type.id)).toEqual(['located_in']);
    expect(state.entityTypes.map((type) => type.id)).toEqual(['character']);
    expect(state.entities).toEqual([entity()]);
    expect(fetchEntities).toHaveBeenCalledTimes(1);
  });

  it('keeps the newer catalog when two loads of the same project finish out of order', async () => {
    const release = holdRelationTypes();
    const store = useStoryStore.getState();
    const pending = store.load('alpha');
    await store.load('alpha');
    release();
    await pending;
    expect(useStoryStore.getState().relationTypes.map((type) => type.id)).toEqual(['friend']);
    expect(fetchEntities).toHaveBeenCalledTimes(1);
  });

  it('clears the previous project’s type catalogs as soon as the project changes', async () => {
    const store = useStoryStore.getState();
    await store.load('alpha');
    const pending = store.load('beta');
    expect(useStoryStore.getState()).toMatchObject({ projectId: 'beta', entityTypes: [], relationTypes: [] });
    await pending;
  });

  it('cannot restore old catalogs by searching across projects and back', async () => {
    const store = useStoryStore.getState();
    await store.load('alpha');
    const release = holdRelationTypes();
    const pending = store.load('alpha');
    await store.searchEntities('beta');
    expect(useStoryStore.getState()).toMatchObject({ projectId: 'beta', entityTypes: [], relationTypes: [] });
    await store.searchEntities('alpha');
    release();
    await pending;
    expect(useStoryStore.getState()).toMatchObject({ projectId: 'alpha', entityTypes: [], relationTypes: [] });
  });

  it('uses the server pagination answer when a full final page has no successor', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({
      kind: 'ok',
      entities: Array.from({ length: 50 }, (_, index) => entity({ id: `ent_${index}` })),
      options: [],
      hasMore: false,
    });
    await useStoryStore.getState().load('alpha');
    expect(useStoryStore.getState().entities).toHaveLength(50);
    expect(useStoryStore.getState().entitiesHasMore).toBe(false);
  });

  it('drops one project’s rows when the author moves to another', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    await useStoryStore.getState().load('alpha');
    await useStoryStore.getState().load('beta');
    // Compared as a list: a stale row surviving would show another project's canon.
    expect(useStoryStore.getState().entities).toEqual([]);
    expect(vi.mocked(fetchEntities).mock.calls.map((call) => call[0])).toEqual(['alpha', 'beta']);
  });

  it('throws away a listing that arrives after the author left the project', async () => {
    let release: (value: { kind: 'ok'; entities: StoryEntityRow[]; options: never[] }) => void = () => {};
    vi.mocked(fetchEntities).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }),
    );
    const pending = useStoryStore.getState().load('alpha');
    // The listing has to be in flight before the author leaves: leaving first would
    // mean the store never asked, and the queue below would leak into the next test.
    await vi.waitFor(() => expect(fetchEntities).toHaveBeenCalledTimes(1));
    useStoryStore.getState().reset();
    release({ kind: 'ok', entities: [entity({ id: 'late' })], options: [] });
    await pending;
    expect(useStoryStore.getState().entities).toEqual([]);
  });

  it('does not apply an entity patch answer after the author switches projects', async () => {
    vi.mocked(fetchEntities)
      .mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] })
      .mockResolvedValueOnce({ kind: 'ok', entities: [entity({ id: 'ent_beta', project_id: 'beta', name: '乙示例' })], options: [] });
    await useStoryStore.getState().load('alpha');

    let release: (value: unknown) => void = () => {};
    vi.mocked(updateEntity).mockImplementationOnce(
      () => new Promise((resolve) => { release = resolve; }) as never,
    );
    const pending = useStoryStore.getState().patchEntity('ent_1', { summary: '迟到的修改' }, 'rev_ent_1');
    await vi.waitFor(() => expect(updateEntity).toHaveBeenCalledTimes(1));

    await useStoryStore.getState().load('beta');
    release({ kind: 'ok', row: entity({ project_id: 'alpha', summary: '迟到的修改' }), sync: null });
    await pending;

    expect(useStoryStore.getState().projectId).toBe('beta');
    expect(useStoryStore.getState().entities.map((row) => row.id)).toEqual(['ent_beta']);
    expect(useStoryStore.getState().entities[0].summary).toBe('调查者');
  });

  it('says which face it could not read, instead of calling it empty', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'failed', detail: 'network' });
    await useStoryStore.getState().load('alpha');
    expect(useStoryStore.getState().detail).toBe('连接中断，请检查网络或写作服务是否已启动');
    expect(useStoryStore.getState().entities).toEqual([]);
  });

  it('loads the face the author switched to', async () => {
    useStoryStore.getState().setFace('threads');
    await useStoryStore.getState().load('alpha');
    expect(vi.mocked(fetchThreads)).toHaveBeenCalledWith('alpha', { limit: 50, offset: 0 });
    expect(vi.mocked(fetchEntities)).not.toHaveBeenCalled();
  });

  it('keeps the document the server says holds a setting as its source', async () => {
    // 不打桩这条：真实读取 metadata.story_rule_source 的那段代码必须被走一遍。
    // （浏览器用例第一次抓到的是把 `row.metadata` 传成两层的错，桩把它整个盖住了。）
    await useStoryStore.getState().load('alpha');
    const withSource = entity({
      metadata: { story_rule_source: { module: 'entities', document_path: '人物.md', entry_key: 'entity:ent_1' } },
    });
    expect(useStoryStore.getState().sourceOf(withSource)).toBe('人物.md');
    expect(useStoryStore.getState().sourceOf(entity())).toBeNull();
    expect(storyDocumentPath(withSource)).toBe('人物.md');
  });

  it('prepends the row the server returned and names the document it wrote', async () => {
    vi.mocked(createEntity).mockResolvedValueOnce({
      kind: 'ok',
      row: entity({ id: 'ent_9' }),
      sync: { path: '人物.md', changed: true, operationId: 'story-sync-1', chapterRevisionId: null },
    });
    await useStoryStore.getState().load('alpha');
    const outcome = await useStoryStore.getState().addEntity({ kind: 'character', name: '林九' });
    expect(outcome).toBe('ok');
    // 面板上那一行是服务器给回来的那一行：客户端不重打、不改名、不补字段。
    expect(useStoryStore.getState().entities.map((row) => `${row.id}:${row.name}`)).toEqual(['ent_9:林九']);
    expect(useStoryStore.getState().notice).toContain('人物.md');
  });

  it('does not carry one face’s message into the face the author switches to', async () => {
    // 浏览器用例里两条 role="status" 同时出现就是这件事：作者已经站在「历史」面上，
    // 屏幕上还在播上一面「已写入 人物.md」的回执。
    vi.mocked(createEntity).mockResolvedValueOnce({
      kind: 'ok',
      row: entity({ id: 'ent_9' }),
      sync: { path: '人物.md', changed: true, operationId: 'story-sync-1', chapterRevisionId: null },
    });
    await useStoryStore.getState().load('alpha');
    await useStoryStore.getState().addEntity({ kind: 'character', name: '林九' });
    expect(useStoryStore.getState().notice).toContain('人物.md');

    useStoryStore.getState().setFace('threads');
    expect(useStoryStore.getState().notice).toBeNull();
    expect(useStoryStore.getState().face).toBe('threads');
  });

  it('keeps a refused create out of the list and tells the author why', async () => {
    vi.mocked(createEntity).mockResolvedValueOnce({ kind: 'refused', message: 'unsupported entity kind: dragon' });
    await useStoryStore.getState().load('alpha');
    const outcome = await useStoryStore.getState().addEntity({ kind: 'dragon', name: 'x' });
    expect(outcome).toBe('refused');
    expect(useStoryStore.getState().entities).toEqual([]);
    expect(useStoryStore.getState().notice).toContain('unsupported entity kind: dragon');
  });

  it('keeps a create with an unknown outcome out of the listing and warns against blind repetition', async () => {
    vi.mocked(createEntity).mockResolvedValueOnce({ kind: 'unknown-outcome', detail: 'network' });
    await useStoryStore.getState().load('alpha');

    const outcome = await useStoryStore.getState().addEntity({ kind: 'character', name: '林九' });

    expect(outcome).toBe('unknown-outcome');
    expect(useStoryStore.getState().entities).toEqual([]);
    expect(useStoryStore.getState().notice).toContain('结果未知');
    expect(useStoryStore.getState().notice).toContain('不要重复创建');
  });

  it('replaces a row from the server after a patch and keeps the relation pair', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    vi.mocked(updateEntity).mockResolvedValueOnce({
      kind: 'ok',
      row: entity({ summary: '改过的简介' }),
      sync: null,
    });
    await useStoryStore.getState().load('alpha');
    await useStoryStore.getState().patchEntity('ent_1', { summary: '改过的简介' });
    expect(useStoryStore.getState().entities[0].summary).toBe('改过的简介');

    vi.mocked(createRelationship).mockResolvedValueOnce({
      kind: 'ok',
      row: { id: 'rel_1' } as never,
      sync: { path: '关系.md', changed: true, operationId: 'op_rel_1', chapterRevisionId: null },
    });
    await useStoryStore.getState().addRelationship({
      source_entity_id: 'ent_1',
      target_entity_id: 'ent_2',
      relation_type: 'friend',
    });
    expect(useStoryStore.getState().relationships.map((row) => row.id)).toEqual(['rel_1']);
    expect(useStoryStore.getState().notice).toContain('关系.md');
  });

  it('does not label an unconfirmed relationship create as a success or a definite failure', async () => {
    vi.mocked(createRelationship).mockResolvedValueOnce({ kind: 'unknown-outcome', detail: 'network' });
    await useStoryStore.getState().load('alpha');

    const outcome = await useStoryStore.getState().addRelationship({
      source_entity_id: 'ent_1', target_entity_id: 'ent_2', relation_type: 'friend',
    });

    expect(outcome).toBe('unknown-outcome');
    expect(useStoryStore.getState().notice).toContain('结果未知');
    expect(useStoryStore.getState().relationships).toEqual([]);
  });

  it('patches a relationship with its displayed CAS row and reports the returned Markdown receipt', async () => {
    const original = {
      id: 'rel_1', project_id: 'alpha', source_entity_id: 'ent_1', target_entity_id: 'ent_2',
      relation_type: 'friend', direction: 'symmetric', status: 'active', confidence: 'confirmed',
      source: 'author', visibility: 'public', revision_id: 'rev_rel_1', source_stamp: null,
      evidence: [], notes: '', valid_from: null, valid_to: null, metadata: {}, created_at: '', updated_at: 't1',
    };
    const updated = { ...original, status: 'ended', revision_id: 'rev_rel_2', updated_at: 't2' };
    vi.mocked(patchRelationship).mockResolvedValueOnce({
      kind: 'ok', row: updated, sync: { path: '关系.md', changed: true, operationId: 'op-rel', chapterRevisionId: null },
    });
    await useStoryStore.getState().load('alpha');

    const result = await useStoryStore.getState().patchRelationship(original, { status: 'ended' });

    expect(result).toBe('ok');
    expect(patchRelationship).toHaveBeenCalledWith('alpha', 'rel_1', { status: 'ended' }, 'rev_rel_1', 't1');
    expect(useStoryStore.getState().relationships[0]).toMatchObject({ id: 'rel_1', status: 'ended' });
    expect(useStoryStore.getState().notice).toContain('关系.md');
  });

  it('forgets everything when the project is left', async () => {
    vi.mocked(fetchEntities).mockResolvedValueOnce({ kind: 'ok', entities: [entity()], options: [] });
    await useStoryStore.getState().load('alpha');
    useStoryStore.getState().forgetProject('beta');
    expect(useStoryStore.getState().entities.map((row) => row.id)).toEqual(['ent_1']);
    useStoryStore.getState().forgetProject('alpha');
    expect(useStoryStore.getState().entities).toEqual([]);
    expect(useStoryStore.getState().projectId).toBeNull();
  });
});

// ---- T18 补 第 2 段：事实与伏笔的写面 ----

function fact(over: Partial<StoryFactRow> = {}): StoryFactRow {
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
    revision_id: 'initial',
    source_stamp: null,
    metadata: {},
    created_at: '',
    updated_at: '',
    ...over,
  };
}

function thread(over: Partial<StoryThreadRow> = {}): StoryThreadRow {
  return {
    id: 'thread_1',
    project_id: 'alpha',
    title: '门外的人是谁',
    summary: '',
    status: 'open',
    entity_ids: [],
    chapter_ids: [],
    revision_id: 'initial',
    source_stamp: null,
    metadata: {},
    created_at: '',
    updated_at: '',
    ...over,
  };
}

describe('事实与伏笔的写面', () => {
  it('登记成功后，列表里的行是服务端那一行，并说出承载文档', async () => {
    useStoryStore.getState().setFace('facts');
    await useStoryStore.getState().load('alpha');
    vi.mocked(createFact).mockResolvedValueOnce({
      kind: 'ok',
      row: fact({ id: 'fact_new', object_value: '灯塔' }),
      sync: { path: '事实.md', changed: true, operationId: 'op-1', chapterRevisionId: null },
    });

    expect(
      await useStoryStore.getState().addFact({ subject_entity_id: 'ent_1', predicate: '守着', object_value: '灯塔' }),
    ).toBe('ok');
    const state = useStoryStore.getState();
    expect(state.facts.map((row) => row.id)).toEqual(['fact_new']);
    expect(state.notice).toContain('事实.md');
  });

  it('没有承载文档时不许把话说满', async () => {
    useStoryStore.getState().setFace('facts');
    await useStoryStore.getState().load('alpha');
    vi.mocked(createFact).mockResolvedValueOnce({ kind: 'ok', row: fact(), sync: null });

    expect(await useStoryStore.getState().addFact({ subject_entity_id: 'ent_1', predicate: '守着', object_value: 'x' })).toBe('ok');
    const state = useStoryStore.getState();
    expect(state.facts).toHaveLength(1);
    expect(state.notice).toContain('还没有');
    expect(state.notice).not.toContain('.md');
  });

  it('被服务端拒绝的登记不进列表，原因原样留着', async () => {
    useStoryStore.getState().setFace('facts');
    await useStoryStore.getState().load('alpha');
    vi.mocked(createFact).mockResolvedValueOnce({ kind: 'refused', message: 'fact requires object_entity_id or object_value' });

    expect(await useStoryStore.getState().addFact({ subject_entity_id: 'ent_1', predicate: '守着' })).toBe('refused');
    const state = useStoryStore.getState();
    expect(state.facts).toEqual([]);
    expect(state.notice).toContain('fact requires object_entity_id or object_value');
  });

  it('改状态用的是这一行自己的 revision，成功后换成服务端答回来的行', async () => {
    vi.mocked(fetchFacts).mockResolvedValueOnce({ kind: 'ok', facts: [fact({ revision_id: 'r4' })] });
    useStoryStore.getState().setFace('facts');
    await useStoryStore.getState().load('alpha');
    vi.mocked(patchFact).mockResolvedValueOnce({
      kind: 'ok',
      row: fact({ status: 'disputed', revision_id: 'r5' }),
      sync: null,
    });

    expect(await useStoryStore.getState().patchFact('fact_1', { status: 'disputed' })).toBe('ok');
    expect(patchFact).toHaveBeenCalledWith('alpha', 'fact_1', { status: 'disputed' }, 'r4');
    const state = useStoryStore.getState();
    expect(state.facts[0]).toMatchObject({ status: 'disputed', revision_id: 'r5' });
  });

  it('版本冲突时那一行保持原样，不假装已经改过', async () => {
    vi.mocked(fetchFacts).mockResolvedValueOnce({ kind: 'ok', facts: [fact({ revision_id: 'r4' })] });
    useStoryStore.getState().setFace('facts');
    await useStoryStore.getState().load('alpha');
    vi.mocked(patchFact).mockResolvedValueOnce({ kind: 'refused', message: 'revision conflict: expected r4, current r9' });

    expect(await useStoryStore.getState().patchFact('fact_1', { status: 'archived' })).toBe('refused');
    const state = useStoryStore.getState();
    expect(state.facts[0]).toMatchObject({ status: 'active', revision_id: 'r4' });
    expect(state.notice).toContain('revision conflict');
  });

  it('登记伏笔把服务端那一行放进列表，状态由服务端答', async () => {
    useStoryStore.getState().setFace('threads');
    await useStoryStore.getState().load('alpha');
    vi.mocked(createThread).mockResolvedValueOnce({
      kind: 'ok',
      row: thread({ id: 'thread_new', status: 'open' }),
      sync: { path: '故事线.md', changed: true, operationId: 'op-2', chapterRevisionId: null },
    });

    expect(await useStoryStore.getState().addThread({ title: '门外的人是谁', summary: '', entityIds: [] })).toBe('ok');
    const state = useStoryStore.getState();
    expect(state.threads.map((row) => row.id)).toEqual(['thread_new']);
    expect(state.notice).toContain('故事线.md');
  });

  it('故事线作者编辑把人物与章节稳定 ID 交给服务端并采纳已提交行', async () => {
    vi.mocked(fetchThreads).mockResolvedValueOnce({ kind: 'ok', threads: [thread({
      revision_id: 'rev_thread_4', updated_at: '2026-09-28T10:00:00',
      entity_ids: ['ent_old'], chapter_ids: ['chapter_old'],
    })] });
    useStoryStore.getState().setFace('threads');
    await useStoryStore.getState().load('alpha');
    vi.mocked(patchThread).mockResolvedValueOnce({
      kind: 'ok',
      row: thread({
        revision_id: 'rev_thread_5', updated_at: '2026-09-28T10:01:00',
        entity_ids: ['ent_old', 'ent_2'], chapter_ids: ['chapter_old', 'chapter_2'],
      }),
      storyCommit: {
        id: 'commit_links', project_id: 'alpha', message: '补齐故事线关联', author: 'author',
        parent_id: null, created_at: '2026-09-28T10:01:00',
      },
    });

    const result = await useStoryStore.getState().patchThread('thread_1', {
      title: '门外的人是谁', summary: '', status: 'open',
      entityIds: ['ent_old', 'ent_2'], chapterIds: ['chapter_old', 'chapter_2'],
    }, '补齐故事线关联');

    expect(result).toBe('ok');
    expect(patchThread).toHaveBeenCalledWith(
      'alpha', 'thread_1', {
        title: '门外的人是谁', summary: '', status: 'open',
        entityIds: ['ent_old', 'ent_2'], chapterIds: ['chapter_old', 'chapter_2'],
      }, 'rev_thread_4', '2026-09-28T10:00:00', '补齐故事线关联',
    );
    expect(useStoryStore.getState().threads[0].entity_ids).toEqual(['ent_old', 'ent_2']);
    expect(useStoryStore.getState().threads[0].chapter_ids).toEqual(['chapter_old', 'chapter_2']);
  });

  it('没有项目时一条写都不发出去', async () => {
    useStoryStore.getState().reset();
    expect(await useStoryStore.getState().addFact({ subject_entity_id: 'ent_1', predicate: '守着', object_value: 'x' })).toBe('failed');
    expect(await useStoryStore.getState().patchFact('fact_1', { status: 'archived' })).toBe('failed');
    expect(await useStoryStore.getState().addThread({ title: 'x' })).toBe('failed');
    expect(createFact).not.toHaveBeenCalled();
    expect(patchFact).not.toHaveBeenCalled();
    expect(createThread).not.toHaveBeenCalled();
  });
});
