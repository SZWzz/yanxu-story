/**
 * T18 第 2 步：故事工作面的 typed client。
 *
 * 守的不是"能不能发请求"，而是三条范围事实：
 * 1. 每个请求都带 project_id（服务端按它挑库，客户端不猜）；
 * 2. 成果与设定的**来源可定位** —— `document_sync` / `metadata.story_rule_source`
 *    里的文档路径要能被界面拿去打开，缺了它界面只能说"存在某处"；
 * 3. 后端把校验失败映射成 400 + 字符串 detail（`story_http_error`），界面必须把它
 *    当"被回答了"处理，而不是网络故障。
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  FACT_STATUSES,
  THREAD_STATUSES,
  createEntity,
  createFact,
  createThread,
  createRelationship,
  fetchEntities,
  fetchEntityTypes,
  fetchFacts,
  fetchChapters,
  fetchRelationships,
  fetchRelationshipEpisodes,
  fetchStoryEvents,
  fetchStoryGraph,
  fetchStoryPositions,
  createStoryEvent,
  fetchThreadNodes,
  fetchThreads,
  createThreadNode,
  patchThreadNode,
  deleteThreadNode,
  patchFact,
  patchThread,
  patchStoryEvent,
  deleteStoryEvent,
  previewStoryContext,
  storyDocumentPath,
  updateEntity,
} from './story';

type Call = { method: string; url: string; body: unknown };
const calls: Call[] = [];

function respond(status = 200, body: unknown = {}) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({
        method: String(init?.method ?? 'GET'),
        url: String(input),
        body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
      });
      return new Response(JSON.stringify(body), {
        status,
        headers: { 'content-type': 'application/json' },
      });
    }),
  );
}

const ENTITY = {
  id: 'ent_1',
  project_id: 'alpha',
  kind: 'character',
  name: '林九',
  summary: '调查者',
  aliases: ['小九'],
  status: 'active',
  metadata: { story_rule_source: { module: 'entities', document_path: '人物.md', entry_key: 'entity:ent_1' } },
  revision_id: 'rev_ent_1',
  source_stamp: null,
  created_at: '2026-09-21T00:00:00',
  updated_at: '2026-09-21T00:00:00',
};

const THREAD_PATCH_FIXTURE = {
  id: 'thread_1',
  project_id: 'alpha',
  title: '灯塔的钥匙',
  summary: '钥匙尚未找到',
  status: 'open',
  entity_ids: [],
  chapter_ids: [],
  revision_id: 'rev_thread_1',
  source_stamp: null,
  metadata: {},
  created_at: '2026-09-21T00:00:00',
  updated_at: '2026-09-21T00:00:00',
};

const STORY_COMMIT = {
  id: 'commit_1',
  project_id: 'alpha',
  message: '收束灯塔钥匙伏笔',
  author: 'author',
  parent_id: null,
  created_at: '2026-09-21T00:01:00',
};

beforeEach(() => {
  calls.length = 0;
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('story services', () => {
  it('previews the server-filtered context with bounded source pin and exclude requests', async () => {
    respond(200, {
      project_id: 'alpha', scene: 'chapter_generation', chapter_id: 'ch_1', scope: 'pov',
      fingerprint: 'ctx-fp', viewer_filter_applied: true, purpose_applied: 'pov_generation',
      manifest: [{
        source_id: 'event:evt_1', type: 'event', label: '门外人现身', path: '', excerpt: '',
        selected: false, omitted_reason: '作者排除来源', omitted_code: 'excluded_by_author',
      }],
      coverage_gaps: [{ kind: 'story_position_unknown', detail: '没有故事时点' }],
      budget: { selected_count: 0, used_chars: 0, max_chars: 12000 },
      pins: { resolved: ['event:evt_1'], refused: [] },
    });

    const result = await previewStoryContext('alpha', {
      scene: 'chapter_generation', chapterId: 'ch_1', query: '门外的人', scope: 'pov',
      storyPositionId: 'pos_1',
      readerPositionId: 'reader_20',
      sourceIds: ['event:evt_1'], excludedSourceIds: ['event:evt_1'],
      editorSelection: { text: '门外的人放下账簿' },
    });

    expect(calls).toEqual([{
      method: 'POST', url: '/api/story/context/preview?project_id=alpha',
      body: {
        scene: 'chapter_generation', chapter_id: 'ch_1', query: '门外的人', scope: 'pov',
        story_position_id: 'pos_1',
        reader_position_id: 'reader_20',
        source_ids: ['event:evt_1'], excluded_source_ids: ['event:evt_1'],
        editor_selection: { text: '门外的人放下账簿' },
      },
    }]);
    expect(result).toMatchObject({
      kind: 'ok',
      preview: {
        fingerprint: 'ctx-fp', viewer_filter_applied: true,
        manifest: [{ source_id: 'event:evt_1', selected: false }],
        coverage_gaps: [{ kind: 'story_position_unknown' }],
      },
    });
  });

  it('asks the four listings for exactly the project they were pointed at', async () => {
    respond(200, { entity_types: [{ id: 'character', label: 'Character' }] });
    await fetchEntityTypes('alpha');
    respond(200, { entities: [ENTITY], options: [] });
    await fetchEntities('alpha', { kind: 'character', q: '林', status: 'active', limit: 50 });
    respond(200, { relationships: [] });
    await fetchRelationships('alpha', { entityId: 'ent_1' });
    respond(200, { facts: [] });
    await fetchFacts('alpha', {});
    respond(200, { threads: [] });
    await fetchThreads('alpha', { status: 'open' });

    expect(calls.map((call) => call.url)).toEqual([
      '/api/story/entity-types?project_id=alpha',
      '/api/story/entities?project_id=alpha&kind=character&q=%E6%9E%97&status=active&limit=50',
      '/api/story/relationships?project_id=alpha&entity_id=ent_1',
      '/api/story/facts?project_id=alpha',
      '/api/story/threads?project_id=alpha&status=open',
    ]);
    for (const call of calls) {
      expect(call.method).toBe('GET');
      expect(call.body).toBeUndefined();
    }
  });

  it('requests the next entity page with the server-owned offset', async () => {
    respond(200, { entities: [ENTITY], options: [], has_more: true });

    const result = await fetchEntities('alpha', { kind: 'character', q: '林', status: 'active', limit: 50, offset: 50 });

    expect(calls[0].url).toBe(
      '/api/story/entities?project_id=alpha&kind=character&q=%E6%9E%97&status=active&limit=50&offset=50',
    );
    expect(result).toMatchObject({ kind: 'ok', hasMore: true });
  });

  it('loads relationship phases and story positions with project-bound typed responses', async () => {
    respond(200, {
      episodes: [{
        id: 'episode_1', project_id: 'alpha', relationship_id: 'rel_1',
        start_position_id: 'pos_1', end_position_id: null, status: 'active',
        occurrence: 'occurred', origin: 'authored', overlap_accepted: false,
        notes: '仍互相信任', evidence: [], metadata: {}, revision_id: '1', created_at: '', updated_at: '',
      }],
    });
    const episodes = await fetchRelationshipEpisodes('alpha', 'rel_1');
    respond(200, { positions: [{
      id: 'pos_1', project_id: 'alpha', label: '灯塔初见', chapter_id: null,
      ordinal: 1, calendar_label: '', revision_id: '1', metadata: {}, created_at: '', updated_at: '',
    }] });
    const positions = await fetchStoryPositions('alpha');

    expect(calls.map((call) => call.url)).toEqual([
      '/api/story/relationships/rel_1/episodes?project_id=alpha',
      '/api/story/positions?project_id=alpha',
    ]);
    expect(episodes).toMatchObject({ kind: 'ok', episodes: [{ id: 'episode_1', start_position_id: 'pos_1' }] });
    expect(positions).toMatchObject({ kind: 'ok', positions: [{ id: 'pos_1', label: '灯塔初见', ordinal: 1 }] });
  });

  it('requests a bounded project-scoped neighborhood with time and POV filters', async () => {
    respond(200, {
      project_id: 'alpha', nodes: [{ id: 'ent_1', type: 'entity', label: '林九', status: 'active', level: 0 }],
      edges: [],
      scope: { purpose: 'pov_generation', viewer_entity_id: 'ent_1', at_position_id: 'pos_1', reader_position_id: 'pos_2', filtered: true, limited: false },
      page: { depth: 2, node_limit: 10, edge_limit: 20, truncated: false, can_continue: false, continuation: null },
    });

    const result = await fetchStoryGraph('alpha', {
      focusType: 'entity', focusId: 'ent_1', relationshipType: 'friend',
      atPositionId: 'pos_1', readerPositionId: 'pos_2', viewerEntityId: 'ent_1',
      depth: 2, nodeLimit: 10, edgeLimit: 20,
    });

    expect(calls[0].url).toBe(
      '/api/story/graph?project_id=alpha&focus_type=entity&focus_id=ent_1&relationship_type=friend&at_position_id=pos_1&reader_position_id=pos_2&viewer_entity_id=ent_1&depth=2&node_limit=10&edge_limit=20',
    );
    expect(result).toMatchObject({ kind: 'ok', graph: { scope: { filtered: true }, page: { depth: 2 } } });
  });

  it('loads events and storyline nodes and creates a node with scoped stable references', async () => {
    respond(200, { events: [{
      id: 'evt_1', project_id: 'alpha', title: '门外的人现身', summary: '揭晓身份',
      position_id: 'pos_1', occurrence: 'occurred', evidence: [], metadata: {}, revision_id: 'rev_evt_1',
      created_at: '', updated_at: '',
    }] });
    const events = await fetchStoryEvents('alpha');
    respond(200, { nodes: [{
      id: 'node_1', project_id: 'alpha', thread_id: 'thread_1', stage: 'payoff', event_id: 'evt_1',
      position_id: 'pos_1', occurrence: 'occurred', note: '门外人身份揭晓', evidence: [], metadata: {},
      revision_id: 'rev_node_1', created_at: '', updated_at: '',
    }] });
    const nodes = await fetchThreadNodes('alpha', 'thread_1');
    respond(200, {
      id: 'node_2', project_id: 'alpha', thread_id: 'thread_1', stage: 'payoff', event_id: 'evt_1',
      position_id: 'pos_1', occurrence: 'occurred', note: '门外人身份揭晓', evidence: [], metadata: {},
      revision_id: 'rev_node_2', created_at: '', updated_at: '',
      story_commit: {
        id: 'commit_node_2', project_id: 'alpha', message: '登记节点', author: 'author',
        parent_id: null, created_at: '',
      },
    });
    const created = await createThreadNode('alpha', 'thread_1', {
      stage: 'payoff', eventId: 'evt_1', positionId: 'pos_1', note: '门外人身份揭晓', message: '登记节点',
    });

    expect(calls.map((call) => call.url)).toEqual([
      '/api/story/events?project_id=alpha',
      '/api/story/threads/thread_1/nodes?project_id=alpha',
      '/api/story/threads/thread_1/nodes?project_id=alpha',
    ]);
    expect(calls[2]).toEqual({
      method: 'POST',
      url: '/api/story/threads/thread_1/nodes?project_id=alpha',
      body: {
        stage: 'payoff', event_id: 'evt_1', position_id: 'pos_1', note: '门外人身份揭晓',
        confirm: true, message: '登记节点',
      },
    });
    expect(events).toMatchObject({ kind: 'ok', events: [{ id: 'evt_1', occurrence: 'occurred' }] });
    expect(nodes).toMatchObject({ kind: 'ok', nodes: [{ id: 'node_1', event_id: 'evt_1' }] });
    expect(created).toMatchObject({ kind: 'ok', row: { id: 'node_2', stage: 'payoff' } });
  });

  it('edits and removes a storyline node with current CAS and a restorable Story Commit', async () => {
    const row = {
      id: 'node_1', project_id: 'alpha', thread_id: 'thread_1', stage: 'progress' as const,
      event_id: 'evt_1', position_id: 'pos_1', occurrence: 'planned' as const,
      note: '账簿在渡口出现过', evidence: [], metadata: {}, revision_id: 'rev_node_2',
      created_at: '2026-09-28T10:00:00', updated_at: '2026-09-28T10:02:00',
    };
    const commit = {
      id: 'commit_node', project_id: 'alpha', message: '线索推进到盘问', author: 'author',
      parent_id: null, created_at: '2026-09-28T10:02:00',
    };
    respond(200, { ...row, story_commit: commit });
    const updated = await patchThreadNode('alpha', 'node_1', {
      stage: 'progress', event_id: 'evt_1', position_id: 'pos_1', note: '账簿在渡口出现过',
    }, 'rev_node_1', '2026-09-28T10:00:00', '线索推进到盘问');
    respond(200, { ...row, story_commit: commit });
    const deleted = await deleteThreadNode('alpha', row, '移除重复线索');

    expect(calls).toEqual([
      {
        method: 'PATCH',
        url: '/api/story/thread-nodes/node_1?project_id=alpha',
        body: {
          stage: 'progress', event_id: 'evt_1', position_id: 'pos_1', note: '账簿在渡口出现过',
          confirm: true, expected_revision_id: 'rev_node_1', expected_updated_at: '2026-09-28T10:00:00',
          message: '线索推进到盘问',
        },
      },
      {
        method: 'DELETE',
        url: '/api/story/thread-nodes/node_1?project_id=alpha',
        body: {
          confirm: true, expected_revision_id: 'rev_node_2', expected_updated_at: '2026-09-28T10:02:00',
          message: '移除重复线索',
        },
      },
    ]);
    expect(updated).toMatchObject({ kind: 'ok', row: { id: 'node_1', revision_id: 'rev_node_2' }, storyCommit: commit });
    expect(deleted).toMatchObject({ kind: 'ok', row: { id: 'node_1' }, storyCommit: commit });
  });

  it('creates an author-confirmed event with its Story Commit in the project scope', async () => {
    respond(200, {
      id: 'evt_new', project_id: 'alpha', title: '门外人现身', summary: '她放下账簿',
      position_id: 'pos_8', occurrence: 'planned', evidence: [], metadata: {}, revision_id: 'rev_evt_1',
      created_at: '2026-09-28T10:00:00', updated_at: '2026-09-28T10:00:00',
      story_commit: {
        id: 'commit_evt', project_id: 'alpha', message: '登记门外人现身', author: 'author',
        parent_id: null, created_at: '2026-09-28T10:00:00',
      },
    });

    const result = await createStoryEvent('alpha', {
      title: '门外人现身', summary: '她放下账簿', positionId: 'pos_8', occurrence: 'planned',
    }, '登记门外人现身');

    expect(calls).toEqual([{
      method: 'POST',
      url: '/api/story/events?project_id=alpha',
      body: {
        title: '门外人现身', summary: '她放下账簿', position_id: 'pos_8', occurrence: 'planned',
        confirm: true, message: '登记门外人现身',
      },
    }]);
    expect(result).toMatchObject({
      kind: 'ok', row: { id: 'evt_new', occurrence: 'planned' },
      storyCommit: { id: 'commit_evt', message: '登记门外人现身' },
    });
  });

  it('treats an unreadable event-create response as unknown until the caller reloads', async () => {
    respond(200, {});

    const result = await createStoryEvent('alpha', { title: '门外人现身' }, '登记门外人现身');

    expect(result).toEqual({ kind: 'unknown-outcome', detail: 'malformed_success_response' });
  });

  it('updates an event with its current revision and a committed snapshot', async () => {
    respond(200, {
      id: 'evt_1', project_id: 'alpha', title: '门外人现身', summary: '', position_id: null,
      occurrence: 'occurred', evidence: [], metadata: {}, revision_id: 'rev_evt_2',
      created_at: '', updated_at: '2026-09-28T10:02:00',
      story_commit: {
        id: 'commit_evt_2', project_id: 'alpha', message: '揭晓身份', author: 'author',
        parent_id: null, created_at: '2026-09-28T10:02:00',
      },
    });

    const result = await patchStoryEvent(
      'alpha', 'evt_1', { title: '门外人现身', occurrence: 'occurred' },
      'rev_evt_1', '2026-09-28T10:00:00', '揭晓身份',
    );

    expect(calls).toEqual([{
      method: 'PATCH', url: '/api/story/events/evt_1?project_id=alpha',
      body: {
        title: '门外人现身', occurrence: 'occurred', confirm: true, message: '揭晓身份',
        expected_revision_id: 'rev_evt_1', expected_updated_at: '2026-09-28T10:00:00',
      },
    }]);
    expect(result).toMatchObject({ kind: 'ok', row: { revision_id: 'rev_evt_2' }, storyCommit: { id: 'commit_evt_2' } });
  });

  it('deletes an event with its revision and explicit commit note', async () => {
    respond(200, {
      id: 'evt_1', project_id: 'alpha', title: '误记事件', summary: '', position_id: null,
      occurrence: 'planned', evidence: [], metadata: {}, revision_id: 'rev_evt_1',
      created_at: '', updated_at: '2026-09-28T10:00:00',
      story_commit: {
        id: 'commit_evt_remove', project_id: 'alpha', message: '移除误记', author: 'author',
        parent_id: null, created_at: '2026-09-28T10:03:00',
      },
    });

    const result = await deleteStoryEvent('alpha', 'evt_1', 'rev_evt_1', '2026-09-28T10:00:00', '移除误记');

    expect(calls).toEqual([{
      method: 'DELETE', url: '/api/story/events/evt_1?project_id=alpha',
      body: {
        confirm: true, message: '移除误记', expected_revision_id: 'rev_evt_1',
        expected_updated_at: '2026-09-28T10:00:00',
      },
    }]);
    expect(result).toMatchObject({ kind: 'ok', row: { id: 'evt_1' }, storyCommit: { id: 'commit_evt_remove' } });
  });

  it('treats lost event edit and delete responses as unknown', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('connection lost'); }));

    const updated = await patchStoryEvent('alpha', 'evt_1', { occurrence: 'occurred' }, 'rev_evt_1', '', '揭晓');
    const deleted = await deleteStoryEvent('alpha', 'evt_1', 'rev_evt_1', '', '移除');

    expect(updated).toEqual({ kind: 'unknown-outcome', detail: 'network' });
    expect(deleted).toEqual({ kind: 'unknown-outcome', detail: 'network' });
  });

  it('loads chapter association choices from the selected project only', async () => {
    respond(200, { chapters: [{
      id: 'chapter_2', project_id: 'alpha', note_path: '第2章.md', title: '第二章', status: 'drafting',
      pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_ch_2',
      content_hash: 'hash', created_at: '', updated_at: '',
    }] });

    const result = await fetchChapters('alpha');

    expect(calls).toEqual([{ method: 'GET', url: '/api/story/chapters?project_id=alpha', body: undefined }]);
    expect(result).toMatchObject({ kind: 'ok', chapters: [{ id: 'chapter_2', title: '第二章', note_path: '第2章.md' }] });
  });

  it('keeps lost author-write responses explicitly unknown until the caller reconciles', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('connection lost'); }));

    const node = await createThreadNode('alpha', 'thread_1', { stage: 'plant', message: '登记节点' });
    const thread = await patchThread(
      'alpha', 'thread_1', { status: 'resolved' }, 'rev_thread_1', THREAD_PATCH_FIXTURE.updated_at, '揭晓',
    );

    expect(node).toEqual({ kind: 'unknown-outcome', detail: 'network' });
    expect(thread).toEqual({ kind: 'unknown-outcome', detail: 'network' });
  });

  it('reads the entity listing as rows plus the source locator the server recorded', async () => {
    respond(200, { entities: [ENTITY], options: [] });
    const result = await fetchEntities('alpha', {});
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.entities.map((row) => row.id)).toEqual(['ent_1']);
    // 来源可定位：界面拿这个路径去开文档，而不是自己猜一个文件名。
    expect(storyDocumentPath(ENTITY)).toBe('人物.md');
    expect(storyDocumentPath({ ...ENTITY, metadata: {} })).toBeNull();
  });

  it('sends a create with the fields the author typed and reports where it landed', async () => {
    respond(201, { ...ENTITY, document_sync: { path: '人物.md', changed: true, operation_id: 'story-sync-1' } });
    const created = await createEntity('alpha', { kind: 'character', name: '林九', summary: '调查者', aliases: ['小九'] });
    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/story/entities?project_id=alpha',
      body: { kind: 'character', name: '林九', summary: '调查者', aliases: ['小九'] },
    });
    expect(created.kind).toBe('ok');
    if (created.kind !== 'ok') return;
    expect(created.sync?.path).toBe('人物.md');
    expect(created.sync?.operationId).toBe('story-sync-1');
  });

  it('sends the entity row version as the PATCH compare-and-swap token', async () => {
    respond(200, { ...ENTITY, summary: '新版定义', revision_id: 'rev_ent_2' });
    await updateEntity('alpha', 'ent_1', { summary: '新版定义' }, 'rev_ent_1');
    expect(calls[0]).toEqual({
      method: 'PATCH',
      url: '/api/story/entities/ent_1?project_id=alpha',
      body: { summary: '新版定义', expected_revision_id: 'rev_ent_1' },
    });
  });

  it('sends an author-confirmed thread patch with its version and reads back its Story Commit', async () => {
    respond(200, {
      ...THREAD_PATCH_FIXTURE,
      summary: '在旧港找到钥匙',
      status: 'resolved',
      entity_ids: ['ent_1'],
      chapter_ids: ['ch_1'],
      source_stamp: 'author:2',
      revision_id: 'rev_thread_2',
      story_commit: STORY_COMMIT,
    });
    const result = await patchThread(
      'alpha',
      THREAD_PATCH_FIXTURE.id,
      {
        summary: '在旧港找到钥匙',
        status: 'resolved',
        entityIds: ['ent_1'],
        chapterIds: ['ch_1'],
        sourceStamp: 'author:2',
      },
      THREAD_PATCH_FIXTURE.revision_id,
      THREAD_PATCH_FIXTURE.updated_at,
      '收束灯塔钥匙伏笔',
    );

    expect(calls[0]).toEqual({
      method: 'PATCH',
      url: '/api/story/threads/thread_1?project_id=alpha',
      body: {
        summary: '在旧港找到钥匙',
        status: 'resolved',
        entity_ids: ['ent_1'],
        chapter_ids: ['ch_1'],
        source_stamp: 'author:2',
        confirm: true,
        expected_revision_id: 'rev_thread_1',
        expected_updated_at: THREAD_PATCH_FIXTURE.updated_at,
        message: '收束灯塔钥匙伏笔',
      },
    });
    expect(result).toEqual({
      kind: 'ok',
      row: {
        ...THREAD_PATCH_FIXTURE,
        summary: '在旧港找到钥匙',
        status: 'resolved',
        entity_ids: ['ent_1'],
        chapter_ids: ['ch_1'],
        source_stamp: 'author:2',
        revision_id: 'rev_thread_2',
      },
      storyCommit: STORY_COMMIT,
    });

    respond(409, { detail: { code: 'revision_conflict', message: '线程版本已更新' } });
    await expect(
      patchThread(
        'alpha',
        THREAD_PATCH_FIXTURE.id,
        { status: 'resolved' },
        THREAD_PATCH_FIXTURE.revision_id,
        THREAD_PATCH_FIXTURE.updated_at,
        '过期写入',
      ),
    ).resolves.toEqual({ kind: 'refused', message: '线程版本已更新' });
  });

  it('treats a 400 with a string detail as an answered refusal', async () => {
    // `story_http_error` maps domain validation to 400 + plain string detail.
    respond(400, { detail: 'unsupported entity kind: dragon' });
    await expect(createEntity('alpha', { kind: 'dragon', name: 'x' })).resolves.toEqual({
      kind: 'refused',
      message: 'unsupported entity kind: dragon',
    });

    respond(404, { detail: 'entity not found' });
    await expect(updateEntity('alpha', 'gone', { summary: 'x' }, 'rev_gone')).resolves.toEqual({ kind: 'not-found' });

    respond(401, {});
    await expect(createEntity('alpha', { kind: 'character', name: 'x' })).resolves.toEqual({
      kind: 'unauthorized',
    });
  });

  it('keeps a malformed listing from being read as an empty one', async () => {
    respond(200, { entities: 'not-a-list' });
    await expect(fetchEntities('alpha', {})).resolves.toMatchObject({
      kind: 'failed',
      detail: 'entities 不是一行列表',
    });

    respond(200, {});
    await expect(fetchThreads('alpha', {})).resolves.toMatchObject({ kind: 'failed' });
  });

  it('carries the relationship pair through so the panel can name both ends', async () => {
    respond(200, {
      relationships: [
        {
          id: 'rel_1',
          source_entity_id: 'ent_1',
          target_entity_id: 'ent_2',
          relation_type: 'friend',
          direction: 'symmetric',
          status: 'active',
          confidence: 'confirmed',
          source: 'author',
          visibility: 'public',
          revision_id: 'r1',
          evidence: [],
          metadata: {},
          notes: '',
          valid_from: null,
          valid_to: null,
          project_id: 'alpha',
          created_at: '',
          updated_at: '',
        },
      ],
    });
    const result = await fetchRelationships('alpha', {});
    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.relationships[0]).toMatchObject({ id: 'rel_1', source_entity_id: 'ent_1', target_entity_id: 'ent_2' });

    respond(201, { id: 'rel_2' });
    await createRelationship('alpha', { source_entity_id: 'ent_1', target_entity_id: 'ent_2', relation_type: 'friend' });
    expect(calls[1].body).toEqual({ source_entity_id: 'ent_1', target_entity_id: 'ent_2', relation_type: 'friend' });
  });
});

// ---- T18 补 第 2 段：事实与伏笔的写面（交接表第 81 行要求这两面的工作面，此前界面只读）----

const FACT = {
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
  metadata: {},
  created_at: '2026-09-21T00:00:00',
  updated_at: '2026-09-21T00:00:00',
};

const THREAD = {
  id: 'thread_1',
  project_id: 'alpha',
  title: '门外的人是谁',
  summary: '第一条伏笔',
  status: 'open',
  entity_ids: ['ent_1'],
  chapter_ids: [],
  revision_id: 'initial',
  metadata: {},
  created_at: '2026-09-21T00:00:00',
  updated_at: '2026-09-21T00:00:00',
};

describe('事实与伏笔的写入口', () => {
  it('登记一条事实，并把服务端说出的承载文档带回来', async () => {
    respond(200, {
      ...FACT,
      document_sync: { path: '事实.md', changed: true, operation_id: 'op-f1', chapter_revision_id: null },
    });
    const created = await createFact('alpha', {
      subject_entity_id: 'ent_1',
      predicate: '守着',
      object_value: '灯塔',
    });
    expect(calls[0].method).toBe('POST');
    expect(calls[0].url).toBe('/api/story/facts?project_id=alpha');
    expect(created.kind).toBe('ok');
    if (created.kind !== 'ok') return;
    expect(created.row.id).toBe('fact_1');
    // 「来源可定位」是这一面的验收条件：路径由服务端答，界面不猜。
    expect(created.sync?.path).toBe('事实.md');
  });

  it('作者留空的字段不发出去，显式选择的对象才发', async () => {
    respond(200, FACT);
    await createFact('alpha', { subject_entity_id: 'ent_1', predicate: '守着', object_value: '灯塔' });
    const body = calls[0].body as Record<string, unknown>;
    expect('object_entity_id' in body).toBe(false);
    expect(body.object_value).toBe('灯塔');
    // 状态由服务端默认（active），界面不替作者发明一个"未指定"值。
    expect('status' in body).toBe(false);

    respond(200, { ...FACT, object_entity_id: 'ent_2', object_value: null });
    await createFact('alpha', { subject_entity_id: 'ent_1', predicate: '认识', object_entity_id: 'ent_2' });
    expect(calls[1].body).toMatchObject({ object_entity_id: 'ent_2' });
    expect('object_value' in (calls[1].body as Record<string, unknown>)).toBe(false);
  });

  it('改一条事实的状态时带上该行自己的 revision', async () => {
    respond(200, { ...FACT, status: 'disputed', revision_id: 'r2' });
    const patched = await patchFact('alpha', 'fact_1', { status: 'disputed' }, 'initial');
    expect(calls[0].method).toBe('PATCH');
    expect(calls[0].url).toBe('/api/story/facts/fact_1?project_id=alpha');
    expect(calls[0].body).toEqual({ status: 'disputed', expected_revision_id: 'initial' });
    expect(patched).toMatchObject({ kind: 'ok', row: { status: 'disputed', revision_id: 'r2' } });
  });

  it('版本冲突是被回答了，原因原样带回去', async () => {
    respond(409, { detail: { code: 'revision_conflict', message: '版本冲突：当前版本是 r9' } });
    await expect(patchFact('alpha', 'fact_1', { status: 'archived' }, 'initial')).resolves.toEqual({
      kind: 'refused',
      message: '版本冲突：当前版本是 r9',
    });

    respond(404, { detail: 'fact not found' });
    await expect(patchFact('alpha', 'gone', { status: 'archived' }, 'r1')).resolves.toEqual({
      kind: 'not-found',
    });
  });

  it('登记伏笔只发作者填过的字段，状态用服务端答回来的', async () => {
    respond(200, { ...THREAD, document_sync: { path: '故事线.md', changed: true, operation_id: 'op-t1', chapter_revision_id: null } });
    const created = await createThread('alpha', { title: '门外的人是谁', summary: '第一条伏笔', entityIds: ['ent_1'] });
    expect(calls[0].url).toBe('/api/story/threads?project_id=alpha');
    expect(calls[0].body).toEqual({ title: '门外的人是谁', summary: '第一条伏笔', entity_ids: ['ent_1'] });
    expect(created).toMatchObject({ kind: 'ok', row: { id: 'thread_1', status: 'open' } });
    if (created.kind !== 'ok') return;
    expect(created.sync?.path).toBe('故事线.md');
  });

  it('不接受界面自己编出来的状态值', async () => {
    respond(400, { detail: 'unsupported fact status: pending' });
    await expect(
      createFact('alpha', { subject_entity_id: 'ent_1', predicate: '守着', object_value: '灯塔', status: 'pending' }),
    ).resolves.toMatchObject({ kind: 'refused', message: 'unsupported fact status: pending' });
  });

  it('可选项清单非空、不重复，且是服务端接受的那几个（清单本身由 python 门禁比）', () => {
    expect(new Set(FACT_STATUSES).size).toBe(FACT_STATUSES.length);
    expect(FACT_STATUSES.length).toBeGreaterThan(1);
    expect(new Set(THREAD_STATUSES).size).toBe(THREAD_STATUSES.length);
    expect(THREAD_STATUSES.length).toBeGreaterThan(1);
  });
});
