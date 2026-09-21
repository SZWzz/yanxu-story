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
  fetchRelationships,
  fetchThreads,
  patchFact,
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
  created_at: '2026-09-21T00:00:00',
  updated_at: '2026-09-21T00:00:00',
};

beforeEach(() => {
  calls.length = 0;
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('story services', () => {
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

  it('treats a 400 with a string detail as an answered refusal', async () => {
    // `story_http_error` maps domain validation to 400 + plain string detail.
    respond(400, { detail: 'unsupported entity kind: dragon' });
    await expect(createEntity('alpha', { kind: 'dragon', name: 'x' })).resolves.toEqual({
      kind: 'refused',
      message: 'unsupported entity kind: dragon',
    });

    respond(404, { detail: 'entity not found' });
    await expect(updateEntity('alpha', 'gone', { summary: 'x' })).resolves.toEqual({ kind: 'not-found' });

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
    respond(400, { detail: 'revision conflict: expected initial, current r9' });
    await expect(patchFact('alpha', 'fact_1', { status: 'archived' }, 'initial')).resolves.toEqual({
      kind: 'refused',
      message: 'revision conflict: expected initial, current r9',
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
