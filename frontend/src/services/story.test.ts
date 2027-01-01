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
  createRelationType,
  fetchWorldRuleOwner,
  patchWorldRuleOwner,
  fetchCharacterProfile,
  patchCharacterProfile,
  fetchWorldRuleProfile,
  patchWorldRuleProfile,
  fetchEntities,
  fetchEntityTypes,
  fetchRelationTypes,
  fetchFacts,
  fetchCognitions,
  fetchChapters,
  fetchRelationships,
  fetchRelationship,
  fetchRelationshipEpisodes,
  fetchStoryEvents,
  fetchStoryEvent,
  fetchStoryGraph,
  fetchStoryPositions,
  fetchEntityTimeline,
  fetchLatestNarrativeReviewReport,
  confirmChapterReviewRevision,
  runNarrativeRun,
  retryAndRunNarrativeRun,
  fetchChapterReviewRevisionState,
  fetchDraftCandidate,
  fetchStoryChapter,
  createStoryChapter,
  stageNarrativeDraftCandidate,
  saveDraftCandidate,
  applyDraftCandidate,
  createStoryEvent,
  fetchThreadNodes,
  fetchThreads,
  createThreadNode,
  patchThreadNode,
  deleteThreadNode,
  patchFact,
  patchThread,
  patchRelationship,
  patchRelationType,
  deleteRelationType,
  patchStoryEvent,
  deleteStoryEvent,
  deleteStoryEntity,
  previewStoryContext,
  storyDocumentPath,
  updateEntity,
  invalidateChapters,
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
  // 模块级的短时去重窗口会跨测试保留，每条用例前清掉。
  invalidateChapters();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('story services', () => {
  it('retries one failed narrative run and returns the worker result', async () => {
    const responses = [
      {
        status: 200,
        body: { id: 'run_1', kind: 'outline', status: 'queued', updated_at: '2026-10-05T00:00:00Z', error: null },
      },
      {
        status: 200,
        body: {
          id: 'run_1', kind: 'outline', status: 'failed', updated_at: '2026-10-05T00:00:01Z',
          error: { code: 'invalid_model_output' },
        },
      },
    ];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({
          method: String(init?.method ?? 'GET'),
          url: String(input),
          body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
        });
        const next = responses.shift();
        if (!next) throw new Error('unexpected request');
        return new Response(JSON.stringify(next.body), {
          status: next.status,
          headers: { 'content-type': 'application/json' },
        });
      }),
    );

    const result = await retryAndRunNarrativeRun('alpha', 'run_1', 'retry-op-1');

    expect(result).toEqual({
      kind: 'ok',
      run: {
        id: 'run_1', kind: 'outline', status: 'failed', updated_at: '2026-10-05T00:00:01Z',
        error_code: 'invalid_model_output',
      },
    });
    expect(calls.map((call) => call.method)).toEqual(['POST', 'POST']);
    expect(calls.map((call) => call.url.split('?')[0])).toEqual([
      '/api/story/narrative-runs/run_1/retry',
      '/api/story/narrative-runs/run_1/run',
    ]);
    expect(calls[0].body).toEqual({ idempotency_key: 'retry-op-1' });
  });

  it('reads the original run after an ambiguous retry and never retries blindly', async () => {
    const responses = [
      { status: 503, body: { detail: 'temporary server error' } },
      {
        status: 200,
        body: {
          id: 'run_1', kind: 'outline', status: 'failed', updated_at: '2026-10-05T00:00:01Z',
          error: { code: 'provider_timeout' },
        },
      },
    ];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({
          method: String(init?.method ?? 'GET'),
          url: String(input),
          body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
        });
        const next = responses.shift();
        if (!next) throw new Error('unexpected request');
        return new Response(JSON.stringify(next.body), {
          status: next.status,
          headers: { 'content-type': 'application/json' },
        });
      }),
    );

    const result = await retryAndRunNarrativeRun('alpha', 'run_1', 'retry-op-1');

    expect(result.kind).toBe('unknown-outcome');
    expect(calls.map((call) => call.method)).toEqual(['POST', 'GET']);
    expect(calls.filter((call) => call.url.includes('/retry'))).toHaveLength(1);
  });

  it('creates planned chapters with an explicit empty document body', async () => {
    respond(200, { id: 'ch_1', title: '新章节', note_path: '章节/新章节.md' });

    const result = await createStoryChapter('alpha', {
      title: '新章节',
      note_path: '章节/新章节.md',
      operation_id: 'op_ch_1',
    });

    expect(result.kind).toBe('ok');
    expect(calls[0]).toMatchObject({
      method: 'POST',
      url: '/api/story/chapters?project_id=alpha',
      body: {
        status: 'planned',
        title: '新章节',
        note_path: '章节/新章节.md',
        operation_id: 'op_ch_1',
        content: '',
      },
    });
  });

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
    respond(200, {
      entity_types: [{
        id: 'character',
        label: '人物',
        creation_mode: 'entity',
        canonical_kind: 'character',
      }],
    });
    await fetchEntityTypes('alpha');
    respond(200, { entities: [ENTITY], options: [] });
    await fetchEntities('alpha', { kind: 'character', q: '林', status: 'active', limit: 50 });
    respond(200, { relationships: [], has_more: false, page: { limit: 50, offset: 0 } });
    await fetchRelationships('alpha', { entityId: 'ent_1' });
    respond(200, { facts: [], has_more: false, page: { limit: 50, offset: 0 } });
    await fetchFacts('alpha', {});
    respond(200, { threads: [], has_more: false, page: { limit: 50, offset: 0 } });
    await fetchThreads('alpha', { status: 'open' });

    expect(calls.map((call) => call.url)).toEqual([
      '/api/story/entity-types?project_id=alpha',
      '/api/story/entities?project_id=alpha&kind=character&q=%E6%9E%97&status=active&limit=50',
      '/api/story/relationships?project_id=alpha&entity_id=ent_1&limit=50&offset=0',
      '/api/story/facts?project_id=alpha&limit=50&offset=0',
      '/api/story/threads?project_id=alpha&status=open&limit=50&offset=0',
    ]);
    for (const call of calls) {
      expect(call.method).toBe('GET');
      expect(call.body).toBeUndefined();
    }
  });

  it('passes cancellation to the request for an obsolete entity search', async () => {
    const fetcher = vi.fn().mockResolvedValue(Response.json({entities:[]}));
    vi.stubGlobal('fetch', fetcher);
    const { signal } = new AbortController();
    await fetchEntities('alpha', {kind:'character', status:'active'}, signal);
    expect(fetcher.mock.calls[0][1].signal).toBe(signal);
  });

  it('requests the next entity page with the server-owned offset', async () => {
    respond(200, { entities: [ENTITY], options: [], has_more: true });

    const result = await fetchEntities('alpha', { kind: 'character', q: '林', status: 'active', limit: 50, offset: 50 });

    expect(calls[0].url).toBe(
      '/api/story/entities?project_id=alpha&kind=character&q=%E6%9E%97&status=active&limit=50&offset=50',
    );
    expect(result).toMatchObject({ kind: 'ok', hasMore: true });
  });

  it('reads one project- and chapter-scoped review report projection', async () => {
    const projection = {
      run: { id: 'narrative_1', status: 'succeeded', created_at: '2026-10-01T00:00:00Z', error_code: null },
      chapter: { id: 'chapter_1', title: '第一章' },
      source_path: 'chapters/01.md',
      goal_report: {
        protocol_version: 1,
        state: 'valid',
        goal_state: 'configured',
        verification: 'pending_author_review',
        chapter_id: 'chapter_1',
        chapter_revision_id: 'rev-1',
        body_hash: 'body-hash',
        goals_fingerprint: 'goals-hash',
        goals: [{ id: 'goal-1', text: '找到渡口。' }],
        results: [{
          goal_id: 'goal-1', status: 'unmet', reason: '正文没有写到渡口。',
          evidence: [{ quote: '她看见河水。', start: 0, end: 6, revision_id: 'rev-1' }],
        }],
        freshness: { state: 'fresh', reason: '' },
      },
      findings: [],
      report_fingerprint: 'a'.repeat(64),
    };
    respond(200, projection);

    const result = await fetchLatestNarrativeReviewReport('alpha', 'chapter_1');

    expect(calls[0].url).toBe('/api/story/narrative-runs/latest-review?project_id=alpha&chapter_id=chapter_1');
    expect(result).toEqual({ kind: 'ok', projection });
  });

  it('confirms an author-selected review revision with its report fingerprint and idempotency key', async () => {
    respond(200, {
      id: 'draft_run_1', status: 'queued', created_at: 't1', updated_at: 't1', error_code: null,
    });

    const result = await confirmChapterReviewRevision('alpha', 'review_run_1', {
      report_fingerprint: 'a'.repeat(64),
      selections: [{ key: 'goal:g1', note: '补充动机。' }],
      author_instruction: '保留第一人称。',
      idempotency_key: 'chapter-review:review_run_1:one',
    });

    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/story/narrative-runs/review_run_1/revise?project_id=alpha',
      body: {
        report_fingerprint: 'a'.repeat(64),
        selections: [{ key: 'goal:g1', note: '补充动机。' }],
        author_instruction: '保留第一人称。',
        idempotency_key: 'chapter-review:review_run_1:one',
      },
    });
    expect(result).toEqual({
      kind: 'ok',
      run: { id: 'draft_run_1', status: 'queued', created_at: 't1', updated_at: 't1', error_code: null },
    });
  });

  it('starts a confirmed narrative job through the project-scoped run endpoint', async () => {
    respond(200, {
      id: 'draft_run_1', kind: 'draft', status: 'succeeded', job_id: 'job_1', created_at: 't1', updated_at: 't2',
    });

    const result = await runNarrativeRun('alpha', 'draft_run_1');

    expect(calls[0]).toEqual({
      method: 'POST',
      url: '/api/story/narrative-runs/draft_run_1/run?project_id=alpha',
      body: {},
    });
    expect(result).toMatchObject({ kind: 'ok', run: { id: 'draft_run_1', status: 'succeeded' } });
  });

  it('restores revision state and stages or opens a project-scoped draft candidate', async () => {
    const state = {
      report_run_id: 'review_run_1',
      revision_run: {
        id: 'draft_run_1', status: 'succeeded', created_at: 't1', updated_at: 't2', error_code: null,
      },
      candidate: null,
    };
    respond(200, state);
    const restored = await fetchChapterReviewRevisionState('alpha', 'review_run_1');
    expect(calls[0]).toEqual({
      method: 'GET', url: '/api/story/narrative-runs/review_run_1/revision?project_id=alpha', body: undefined,
    });
    expect(restored).toEqual({ kind: 'ok', state });

    respond(200, { id: 'candidate_1', narrative_run_id: 'draft_run_1', status: 'staged' });
    const staged = await stageNarrativeDraftCandidate('alpha', 'draft_run_1');
    expect(calls[1]).toEqual({
      method: 'POST', url: '/api/story/narrative-runs/draft_run_1/stage-draft?project_id=alpha', body: {},
    });
    expect(staged).toMatchObject({ kind: 'ok', candidate: { id: 'candidate_1' } });

    respond(200, { id: 'candidate_1', content: '模型候选正文。', status: 'staged' });
    const candidate = await fetchDraftCandidate('alpha', 'candidate_1');
    expect(calls[2].url).toBe('/api/story/draft-candidates/candidate_1?project_id=alpha');
    expect(candidate).toMatchObject({ kind: 'ok', candidate: { id: 'candidate_1', content: '模型候选正文。' } });
  });

  it('loads the chapter version and saves or applies a candidate with explicit hash and revision receipts', async () => {
    respond(200, {
      id: 'chapter_1', project_id: 'alpha', note_path: '01.md', title: '第一章', status: 'drafting',
      pov_entity_id: null, participant_entity_ids: [], contract: {}, current_revision_id: 'rev_1',
      content_hash: 'body_hash', content: '原稿正文。', content_available: true, created_at: 't1', updated_at: 't2',
    });
    const chapter = await fetchStoryChapter('alpha', 'chapter_1');
    expect(calls[0].url).toBe('/api/story/chapters/chapter_1?project_id=alpha');
    expect(chapter).toMatchObject({ kind: 'ok', chapter: { current_revision_id: 'rev_1', content: '原稿正文。' } });

    respond(200, {
      id: 'candidate_1', status: 'staged', content_hash: 'mixed_hash', base_revision_id: 'rev_1',
      updated_at: 't3', has_working_copy: true, freshness: { state: 'fresh', reason: '' },
    });
    const saved = await saveDraftCandidate('alpha', 'candidate_1', {
      content: '混合正文。', expected_content_hash: 'old_hash', expected_revision_id: 'rev_1',
    });
    expect(calls[1]).toEqual({
      method: 'PATCH',
      url: '/api/story/draft-candidates/candidate_1?project_id=alpha',
      body: { content: '混合正文。', expected_content_hash: 'old_hash', expected_revision_id: 'rev_1' },
    });
    expect(saved).toMatchObject({ kind: 'ok', receipt: { content_hash: 'mixed_hash', has_working_copy: true } });

    respond(200, {
      draft: { id: 'candidate_1', status: 'applied', applied_revision_id: 'rev_2', content_hash: 'mixed_hash' },
      chapter: { id: 'chapter_1', current_revision_id: 'rev_2', content_hash: 'written_hash', updated_at: 't4' },
    });
    const applied = await applyDraftCandidate('alpha', 'candidate_1', {
      expected_revision_id: 'rev_1', expected_candidate_hash: 'mixed_hash',
    });
    expect(calls[2]).toEqual({
      method: 'POST',
      url: '/api/story/draft-candidates/candidate_1/apply?project_id=alpha',
      body: { expected_revision_id: 'rev_1', expected_candidate_hash: 'mixed_hash' },
    });
    expect(applied).toMatchObject({ kind: 'ok', receipt: { draft: { status: 'applied' }, chapter: { current_revision_id: 'rev_2' } } });
  });

  it('requests and returns a bounded relationship page using limit, offset, and has_more', async () => {
    respond(200, { relationships: [], has_more: true, page: { limit: 2, offset: 4 } });

    const result = await fetchRelationships('alpha', { entityId: 'ent_1', limit: 2, offset: 4 });

    expect(calls[0].url).toBe(
      '/api/story/relationships?project_id=alpha&entity_id=ent_1&limit=2&offset=4',
    );
    expect(result).toMatchObject({ kind: 'ok', relationships: [], hasMore: true });
  });

  it('keeps custom relation type CRUD project-scoped and revision-aware', async () => {
    const relationType = {
      id: 'custom_1', label: '盟约', aliases: ['同盟'], direction: 'symmetric',
      source_kinds: ['character'], target_kinds: ['organization'], custom: true,
      revision_id: 'rev_1',
    };
    respond(201, relationType);

    const created = await createRelationType('alpha', {
      label: '盟约', aliases: ['同盟'], direction: 'symmetric',
      source_kinds: ['character'], target_kinds: ['organization'],
    });

    expect(calls[0]).toEqual({
      method: 'POST', url: '/api/story/relation-types?project_id=alpha',
      body: {
        label: '盟约', aliases: ['同盟'], direction: 'symmetric',
        source_kinds: ['character'], target_kinds: ['organization'],
      },
    });
    expect(created).toMatchObject({ kind: 'ok', relationType: { id: 'custom_1', revision_id: 'rev_1' } });

    respond(200, { ...relationType, label: '共守盟约', revision_id: 'rev_2' });
    const updated = await patchRelationType('alpha', 'custom_1', {
      label: '共守盟约', expectedRevisionId: 'rev_1',
    });
    expect(calls[1]).toEqual({
      method: 'PATCH', url: '/api/story/relation-types/custom_1?project_id=alpha',
      body: { label: '共守盟约', expected_revision_id: 'rev_1' },
    });
    expect(updated).toMatchObject({ kind: 'ok', relationType: { revision_id: 'rev_2' } });

    respond(409, { detail: 'relation type is used' });
    const refusedDelete = await deleteRelationType('alpha', 'custom_1', 'rev_2');
    expect(calls[2]).toEqual({
      method: 'DELETE', url: '/api/story/relation-types/custom_1?project_id=alpha',
      body: { expected_revision_id: 'rev_2' },
    });
    expect(refusedDelete.kind).toBe('refused');
  });

  it('rejects a malformed relation type catalog response instead of trusting an unchecked cast', async () => {
    respond(200, { relation_types: [{ id: 4, label: false }] });

    const result = await fetchRelationTypes('alpha');

    expect(result).toMatchObject({ kind: 'failed' });
  });

  it('reads and changes a world-rule owner through the project-scoped binding endpoint', async () => {
    respond(200, {
      rule_id: 'ent_rule', owner_world_id: null, owner_world: null, revision_id: 'rev_1',
    });
    const before = await fetchWorldRuleOwner('alpha', 'ent_rule');
    expect(calls[0].url).toBe('/api/story/entities/ent_rule/world-owner?project_id=alpha');
    expect(before).toMatchObject({ kind: 'ok', owner: { owner_world_id: null, revision_id: 'rev_1' } });

    respond(200, {
      rule_id: 'ent_rule', owner_world_id: 'ent_world',
      owner_world: { id: 'ent_world', kind: 'world', name: '示例世界' },
      revision_id: 'rev_2',
      document_sync: { path: '世界.md', changed: true, operation_id: 'op_1', chapter_revision_id: null },
    });
    const after = await patchWorldRuleOwner('alpha', 'ent_rule', 'ent_world', 'rev_1');
    expect(calls[1]).toEqual({
      method: 'PATCH',
      url: '/api/story/entities/ent_rule/world-owner?project_id=alpha',
      body: { owner_world_id: 'ent_world', expected_revision_id: 'rev_1' },
    });
    expect(after).toMatchObject({ kind: 'ok', owner: { owner_world_id: 'ent_world', revision_id: 'rev_2' } });
  });

  it('reads and updates a character profile through its own project-scoped endpoint', async () => {
    respond(200, { entity_id: 'ent_1', profile: { gender: '男' }, revision_id: 'rev_1' });
    const before = await fetchCharacterProfile('alpha', 'ent_1');
    expect(calls[0].url).toBe('/api/story/entities/ent_1/profile?project_id=alpha');
    expect(before).toMatchObject({ kind: 'ok', profile: { profile: { gender: '男' }, revision_id: 'rev_1' } });

    respond(200, {
      entity_id: 'ent_1', profile: { gender: '男', appearance: '银发' }, revision_id: 'rev_2',
      document_sync: { path: '人物.md', changed: true, operation_id: 'op_1', chapter_revision_id: null },
    });
    const after = await patchCharacterProfile('alpha', 'ent_1', { gender: '男', appearance: '银发' }, 'rev_1');
    expect(calls[1]).toEqual({
      method: 'PATCH', url: '/api/story/entities/ent_1/profile?project_id=alpha',
      body: { profile: { gender: '男', appearance: '银发' }, expected_revision_id: 'rev_1' },
    });
    expect(after).toMatchObject({ kind: 'ok', profile: { revision_id: 'rev_2' } });
  });

  it('reads character voices with ordered phrase lists and rejects malformed phrases', async () => {
    const profile = { speech_traits: '冷静', catchphrases: ['慢点', '再想想'], taboo_phrases: ['走开'], dialogue_example: '吃了没？' };
    respond(200, { entity_id: 'ent_1', profile, revision_id: 'rev_1' });
    expect(await fetchCharacterProfile('alpha', 'ent_1')).toMatchObject({ kind: 'ok', profile: { profile } });
    for (const catchphrases of ['错', [42], Array(7).fill('词'), ['字'.repeat(81)]]) {
      respond(200, { entity_id: 'ent_1', profile: { catchphrases }, revision_id: 'rev_1' });
      expect(await fetchCharacterProfile('alpha', 'ent_1')).toMatchObject({ kind: 'failed' });
    }
  });

  it('does not trust malformed character profile fields', async () => {
    respond(200, { entity_id: 'ent_1', profile: { event_timeline: 'wrong domain' }, revision_id: 'rev_1' });
    expect(await fetchCharacterProfile('alpha', 'ent_1')).toMatchObject({ kind: 'failed' });
  });

  it('reads and updates structured world-rule profiles through a project-scoped endpoint', async () => {
    respond(200, { entity_id: 'ent_rule', profile: { scope: '示例世界' }, revision_id: 'rev_1' });
    const before = await fetchWorldRuleProfile('alpha', 'ent_rule');
    expect(calls[0].url).toBe('/api/story/entities/ent_rule/world-rule-profile?project_id=alpha');
    expect(before).toMatchObject({ kind: 'ok', profile: { profile: { scope: '示例世界' }, revision_id: 'rev_1' } });

    respond(200, {
      entity_id: 'ent_rule', profile: { scope: '示例世界', effect: '灵气衰减' }, revision_id: 'rev_2',
      document_sync: { path: '世界.md', changed: true, operation_id: 'op_2', chapter_revision_id: null },
    });
    const after = await patchWorldRuleProfile(
      'alpha', 'ent_rule', { scope: '示例世界', effect: '灵气衰减' }, 'rev_1',
    );
    expect(calls[1]).toEqual({
      method: 'PATCH', url: '/api/story/entities/ent_rule/world-rule-profile?project_id=alpha',
      body: { profile: { scope: '示例世界', effect: '灵气衰减' }, expected_revision_id: 'rev_1' },
    });
    expect(after).toMatchObject({ kind: 'ok', profile: { revision_id: 'rev_2' } });
  });

  it('keeps the world-rule profile revision-conflict code for editor recovery', async () => {
    respond(409, { detail: { code: 'revision_conflict', message: '资料版本已变化' } });
    await expect(patchWorldRuleProfile('alpha', 'ent_rule', { effect: '新效果' }, 'rev_old')).resolves.toEqual({
      kind: 'refused', code: 'revision_conflict', message: '资料版本已变化',
    });
  });

  it('does not trust unsupported world-rule profile fields', async () => {
    respond(200, { entity_id: 'ent_rule', profile: { character_knowledge: 'wrong domain' }, revision_id: 'rev_1' });
    expect(await fetchWorldRuleProfile('alpha', 'ent_rule')).toMatchObject({ kind: 'failed' });
  });

  it('reads a single project-scoped relationship row for conflict reconciliation', async () => {
    respond(200, {
      id: 'rel_1', project_id: 'alpha', source_entity_id: 'ent_1', target_entity_id: 'ent_2',
      relation_type: 'friend', direction: 'symmetric', status: 'ended', confidence: 'confirmed',
      source: 'author', visibility: 'public', revision_id: 'rev_2', source_stamp: null,
      evidence: [], notes: 'latest', valid_from: null, valid_to: null, metadata: {}, created_at: '', updated_at: 't2',
    });

    const result = await fetchRelationship('alpha', 'rel_1');

    expect(calls[0].url).toBe('/api/story/relationships/rel_1?project_id=alpha');
    expect(result).toMatchObject({ kind: 'ok', relationship: { id: 'rel_1', status: 'ended', revision_id: 'rev_2' } });
  });

  it('requests project-scoped cognition slices with their independent filters and page', async () => {
    respond(200, { cognitions: [], has_more: true, page: { limit: 50, offset: 50 } });

    const result = await fetchCognitions('alpha', {
      recordType: 'entity', recordId: 'ent_place', limit: 50, offset: 50,
    });

    expect(calls[0]).toMatchObject({
      method: 'GET',
      url: '/api/story/cognitions?project_id=alpha&record_type=entity&record_id=ent_place&limit=50&offset=50',
      body: undefined,
    });
    expect(result).toMatchObject({ kind: 'ok', cognitions: [], hasMore: true });
  });

  it('loads relationship phases and story positions with project-bound typed responses', async () => {
    respond(200, {
      episodes: [{
        id: 'episode_1', project_id: 'alpha', relationship_id: 'rel_1',
        start_position_id: 'pos_1', end_position_id: null, status: 'active',
        occurrence: 'occurred', origin: 'authored', overlap_accepted: false,
        notes: '仍互相信任', evidence: [], metadata: {}, revision_id: '1', created_at: '', updated_at: '',
      }], has_more: false, page: { limit: 50, offset: 0 },
    });
    const episodes = await fetchRelationshipEpisodes('alpha', 'rel_1');
    respond(200, { positions: [{
      id: 'pos_1', project_id: 'alpha', label: '灯塔初见', chapter_id: null,
      ordinal: 1, calendar_label: '', revision_id: '1', metadata: {}, created_at: '', updated_at: '',
    }], has_more: false, page: { limit: 50, offset: 0 } });
    const positions = await fetchStoryPositions('alpha');

    expect(calls.map((call) => call.url)).toEqual([
      '/api/story/relationships/rel_1/episodes?project_id=alpha&limit=50&offset=0',
      '/api/story/positions?project_id=alpha&limit=50&offset=0',
    ]);
    expect(episodes).toMatchObject({ kind: 'ok', episodes: [{ id: 'episode_1', start_position_id: 'pos_1' }] });
    expect(positions).toMatchObject({ kind: 'ok', positions: [{ id: 'pos_1', label: '灯塔初见', ordinal: 1 }] });
  });

  it('requests a project-scoped entity timeline and rejects a foreign-project response', async () => {
    respond(200, {
      entity: ENTITY,
      position: {
        id: 'pos_1', project_id: 'alpha', label: '灯塔初见', chapter_id: null,
        ordinal: 1, calendar_label: '', revision_id: '1', metadata: {}, created_at: '', updated_at: '', chapter: null,
      },
      relationships: [], unplaced_relationships: [], events: [], untimed_events: [], untimed_facts: [],
      coverage: { relationship_count: 0, unplaced_relationship_count: 0, event_count: 0, untimed_event_count: 0, fact_count: 0, truncated: {} },
    });
    const timeline = await fetchEntityTimeline('alpha', ENTITY.id, 'pos_1');
    expect(calls[0]).toMatchObject({
      method: 'GET',
      url: '/api/story/entities/ent_1/timeline?project_id=alpha&position_id=pos_1',
      body: undefined,
    });
    expect(timeline).toMatchObject({ kind: 'ok', timeline: { entity: { id: 'ent_1' }, position: { id: 'pos_1' } } });

    respond(200, {
      entity: { ...ENTITY, project_id: 'beta' },
      position: { id: 'pos_1', project_id: 'alpha' },
      relationships: [], events: [], untimed_events: [], untimed_facts: [], coverage: {},
    });
    expect(await fetchEntityTimeline('alpha', ENTITY.id, 'pos_1')).toMatchObject({ kind: 'failed' });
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

  it('derives each edge’s endpoint types from the node list, because the server does not send them', async () => {
    // 实测形状：服务端的边只有 id / source / target / type / status。
    // 之前这里照抄 edge.source_type（undefined），可见键集合里永远是 "undefined:ent_x"，
    // 于是全量图的每一条边都被筛掉，画面上只剩孤立的点 —— 这条判据钉住那个形状差。
    respond(200, {
      project_id: 'alpha',
      nodes: [
        { id: 'ent_1', type: 'entity', label: '示例人物', status: 'active', level: 0 },
        { id: 'chap_1', type: 'chapter', label: '第一章', status: 'draft', level: 1 },
      ],
      edges: [
        { id: 'rel_1', source: 'ent_1', target: 'chap_1', type: 'appears_in', status: 'active' },
      ],
    });
    const result = await fetchStoryGraph('alpha', { mode: 'full' });
    if (result.kind !== 'ok') throw new Error('expected ok');
    const [edge] = result.graph.edges;
    expect(edge.source_type).toBe('entity');
    expect(edge.target_type).toBe('chapter');
    expect(edge.family).toBe('relationship');
    expect(edge.label).toBe('');
    expect(edge.level).toBe(0);
  });

  it('reads the whole project graph unbounded, the POV graph by viewer only, and keeps the legacy focus shape', async () => {
    // 三种读法后端确实给三种形状：全量只有 nodes/edges（无 scope/page），
    // POV 带 scope+withheld（不变 page），只有焦点图带 page。客户端必须把它们归一成一种投影。
    respond(200, { nodes: [], edges: [] });
    const full = await fetchStoryGraph('alpha', { mode: 'full' });
    respond(200, {
      project_id: 'alpha', nodes: [], edges: [],
      scope: { purpose: 'pov_generation', viewer_entity_id: 'ent_1', at_position_id: null, reader_position_id: 'pos_2' },
      withheld: [{ record_type: 'entity', record_id: 'ent_9', reason: 'not_disclosed_in_scope', graph_kind: 'node' }],
    });
    const pov = await fetchStoryGraph('alpha', { mode: 'pov', viewerEntityId: 'ent_1', readerPositionId: 'pos_2' });
    respond(200, {
      project_id: 'alpha', nodes: [{ id: 'ent_1', type: 'entity', label: '林九', status: 'active', level: 0 }],
      edges: [],
      scope: { purpose: 'author_view', viewer_entity_id: 'ent_1', at_position_id: null, reader_position_id: null, filtered: false, limited: false },
      page: { depth: 1, node_limit: 100, edge_limit: 200, truncated: false, can_continue: false, continuation: null },
    });
    const legacy = await fetchStoryGraph('alpha', { focusType: 'entity', focusId: 'ent_1', viewerEntityId: 'ent_1' });

    // 上限只在焦点图生效：全量/POV 两种不带 limit 的请求，后端会拒绝 depth/limit 的非默认值。
    expect(calls.map((call) => call.url)).toEqual([
      '/api/story/graph?project_id=alpha',
      '/api/story/graph?project_id=alpha&viewer_entity_id=ent_1&reader_position_id=pos_2',
      '/api/story/graph?project_id=alpha&focus_type=entity&focus_id=ent_1&viewer_entity_id=ent_1&depth=1&node_limit=100&edge_limit=200',
    ]);
    expect(full).toMatchObject({ kind: 'ok', graph: { page: null, withheld: [], scope: { filtered: false, limited: false } } });
    // 没有 page 不是“没有上限”，是不分页；limited 只能由 withheld 推出来。
    expect(pov).toMatchObject({ kind: 'ok', graph: { page: null, scope: { filtered: true, limited: true } } });
    expect(pov).toMatchObject({ kind: 'ok', graph: { withheld: [{ record_type: 'entity', record_id: 'ent_9' }] } });
    expect(legacy).toMatchObject({ kind: 'ok', graph: { page: { depth: 1 } } });
  });

  it('loads events and storyline nodes and creates a node with scoped stable references', async () => {
    respond(200, { events: [{
      id: 'evt_1', project_id: 'alpha', title: '门外的人现身', summary: '揭晓身份',
      position_id: 'pos_1', occurrence: 'occurred', evidence: [], metadata: {}, revision_id: 'rev_evt_1',
      created_at: '', updated_at: '',
    }], has_more: false, page: { limit: 50, offset: 0 } });
    const events = await fetchStoryEvents('alpha');
    respond(200, { nodes: [{
      id: 'node_1', project_id: 'alpha', thread_id: 'thread_1', stage: 'payoff', event_id: 'evt_1',
      position_id: 'pos_1', occurrence: 'occurred', note: '门外人身份揭晓', evidence: [], metadata: {},
      revision_id: 'rev_node_1', created_at: '', updated_at: '',
    }], has_more: false, page: { limit: 50, offset: 0 } });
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
      '/api/story/events?project_id=alpha&limit=50&offset=0',
      '/api/story/threads/thread_1/nodes?project_id=alpha&limit=50&offset=0',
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

    expect(calls).toEqual([{ method: 'GET', url: '/api/story/chapters?project_id=alpha&order=manuscript', body: undefined }]);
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

  it('fetches one project-scoped event by stable ID for a linked storyline card', async () => {
    respond(200, {
      id: 'evt_51', project_id: 'alpha', title: '久远事件', summary: '不在首屏事件页',
      position_id: null, occurrence: 'occurred', evidence: [], metadata: {},
      revision_id: 'rev_evt_51', created_at: '', updated_at: '',
    });

    const event = await fetchStoryEvent('alpha', 'evt_51');

    expect(calls[0]).toMatchObject({
      method: 'GET',
      url: '/api/story/events/evt_51?project_id=alpha',
    });
    expect(event).toMatchObject({ kind: 'ok', event: { id: 'evt_51', title: '久远事件' } });
  });

  it('treats an entity or relationship create with a lost response as unknown until the author reconciles', async () => {
    respond(502, { detail: 'write result could not be read' });
    await expect(createEntity('alpha', { kind: 'character', name: '林九' })).resolves.toEqual({
      kind: 'unknown-outcome', detail: 'http_502',
    });

    respond(200, {});
    await expect(createRelationship('alpha', {
      source_entity_id: 'ent_1', target_entity_id: 'ent_2', relation_type: 'friend',
    })).resolves.toEqual({ kind: 'unknown-outcome', detail: 'malformed_success_response' });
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

  it('sends a confirmed project-scoped entity deletion with both revision tokens', async () => {
    respond(200, {
      record_type: 'entity', record_id: 'ent_1', deleted: true,
      document_sync: { changed: true, removed_blocks: 1, results: [] },
      cascaded: { relationships: 2, facts: 1, detached_threads: 0 },
    });

    const result = await deleteStoryEntity('alpha', 'ent_1', 'rev_ent_1', 'updated-at-1');

    expect(calls[0]).toEqual({
      method: 'DELETE',
      url: '/api/story/entities/ent_1?project_id=alpha',
      body: {
        confirm: true, expected_revision_id: 'rev_ent_1', expected_updated_at: 'updated-at-1',
      },
    });
    expect(result).toMatchObject({
      kind: 'ok', receipt: { record_type: 'entity', record_id: 'ent_1', deleted: true },
    });
  });

  it('keeps refusal codes and unknown entity-delete outcomes explicit', async () => {
    respond(409, { detail: { code: 'world_has_rules', message: 'world still owns rules' } });
    await expect(deleteStoryEntity('alpha', 'ent_1', 'rev_ent_1', 'updated-at-1')).resolves.toMatchObject({
      kind: 'refused', code: 'world_has_rules',
    });

    respond(503, { detail: 'write result could not be read' });
    await expect(deleteStoryEntity('alpha', 'ent_1', 'rev_ent_1', 'updated-at-1')).resolves.toEqual({
      kind: 'unknown-outcome', detail: 'http_503',
    });
  });

  it('sends relationship changes with both CAS tokens and parses its document receipt', async () => {
    respond(200, {
      id: 'rel_1', project_id: 'alpha', source_entity_id: 'ent_1', target_entity_id: 'ent_2',
      relation_type: 'friend', direction: 'symmetric', status: 'ended', confidence: 'confirmed',
      source: 'author', visibility: 'public', evidence: [], notes: '已分道扬镳', valid_from: null,
      valid_to: null, metadata: {}, revision_id: 'rev_rel_2', created_at: '', updated_at: 'later',
      document_sync: { path: '关系.md', changed: true, operation_id: 'story-sync-rel-1', chapter_revision_id: 'chapter-rev-3' },
    });

    const result = await patchRelationship(
      'alpha', 'rel_1', { status: 'ended', notes: '已分道扬镳' }, 'rev_rel_1', 'before',
    );

    expect(calls[0]).toEqual({
      method: 'PATCH',
      url: '/api/story/relationships/rel_1?project_id=alpha',
      body: {
        status: 'ended', notes: '已分道扬镳',
        expected_revision_id: 'rev_rel_1', expected_updated_at: 'before',
      },
    });
    expect(result).toMatchObject({
      kind: 'ok', row: { id: 'rel_1', status: 'ended' },
      sync: { path: '关系.md', changed: true, operationId: 'story-sync-rel-1' },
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
      ], has_more: false, page: { limit: 50, offset: 0 },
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

  it('写入回执因预算超限变成服务端未知结果时要求作者核对', async () => {
    respond(503, { detail: { code: 'outcome_unknown', message: 'refresh before retrying' } });
    await expect(
      createFact('alpha', { subject_entity_id: 'ent_1', predicate: '守着', object_value: '灯塔' }),
    ).resolves.toEqual({ kind: 'unknown-outcome', detail: 'http_503' });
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

/**
 * 2026-11-23 第三轮审计 P3：冷启动 `/api/story/chapters` 请求两次。
 *
 * `DocumentDock` / `ChapterTaskPanel` 读 `fetchChapters`，`ChapterActivityHeatmap`
 * 读 `fetchChapterActivity` —— 两个组件各读一次，打的是**同一个端点**，
 * 只是参数不同。实测冷启动 8 个 API 调用里 2 个是 14KB 的章节列表。
 *
 * 这里钉住「同一轮渲染里的重复读只发一次」，同时钉住「过了窗口仍然真的重新请求」。
 */
describe('章节读取的短时去重', () => {
  it.each([200, 503])('建章回复 %i 后重新读取章节，晚到的建章前响应不能覆盖新目录', async status => {
    const row = { id: 'c1', project_id: 'alpha', title: '潮', note_path: '章节/潮.md' };
    let deliver!: (value: Response) => void;
    const before = new Promise<Response>(resolve => { deliver = resolve; });
    const fetcher = vi.fn()
      .mockReturnValueOnce(before)
      .mockResolvedValueOnce(Response.json(row, { status }))
      .mockResolvedValueOnce(Response.json({ chapters: [row] }));
    vi.stubGlobal('fetch', fetcher);
    const oldRead = fetchChapters('alpha');
    await createStoryChapter('alpha', { title: row.title, note_path: row.note_path, operation_id: 'manual-1' });
    deliver(Response.json({ chapters: [] }));
    await oldRead;
    expect(await fetchChapters('alpha')).toEqual({ kind: 'ok', chapters: [row] });
  });

  it('写入后目录立即失效，另一作品的缓存仍可使用', async () => {
    respond(200, { chapters: [] });
    await fetchChapters('alpha');
    await fetchChapters('beta');
    const row = { id: 'c1', project_id: 'alpha', title: '潮', note_path: '章节/潮.md' };
    respond(200, row);
    await createStoryChapter('alpha', { title: row.title, note_path: row.note_path, operation_id: 'manual-1' });
    respond(200, { chapters: [row] });
    expect(await fetchChapters('alpha')).toEqual({ kind: 'ok', chapters: [row] });
    expect(await fetchChapters('beta')).toEqual({ kind: 'ok', chapters: [] });
  });

  it('错误状态附带空目录也不当成成功的空书', async () => {
    respond(503, { chapters: [] });
    expect(await fetchChapters('alpha')).toMatchObject({ kind: 'failed' });
  });

  it('紧挨着的两次 fetchChapters 只发一次请求', async () => {
    respond(200, { chapters: [] });
    await fetchChapters('alpha');
    await fetchChapters('alpha');
    expect(calls.filter((call) => call.url.includes('/chapters')).length).toBe(1);
  });

  it('不同 status 是不同的读法，不能合并', async () => {
    respond(200, { chapters: [] });
    await fetchChapters('alpha');
    await fetchChapters('alpha', 'completed');
    expect(calls.filter((call) => call.url.includes('/chapters')).length).toBe(2);
  });

  it('过了去重窗口之后仍然真的重新请求', async () => {
    respond(200, { chapters: [] });
    await fetchChapters('alpha');
    await new Promise((resolve) => setTimeout(resolve, 1200));
    await fetchChapters('alpha');
    expect(calls.filter((call) => call.url.includes('/chapters')).length).toBe(2);
  });
});
