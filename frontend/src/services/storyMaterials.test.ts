import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createMaterialField,
  createMaterialType,
  executeMaterialCopy,
  fetchMaterialFieldPromotionPreview,
  reconcileMaterialOperation,
  rejectMaterialCandidate,
  promoteMaterialField,
  applyMaterialCandidate,
  fetchMaterialCandidatePreview,
  fetchMaterialCandidates,
  fetchMaterialOperation,
  fetchMaterialHighlights,
  fetchMaterialLibrary,
  materialRowEntity,
  parseMaterialLibraryPage,
  fetchMaterialTypes,
  patchMaterialPreferences,
  previewMaterialCopy,
  previewMaterialTemplate,
  writeMaterialValues,
} from './storyMaterials';

const ITEM = {
  id: 'ent_1',
  kind: 'location',
  type_id: 'builtin:place',
  type_label: '地点',
  base_kind: 'place',
  name: '旧灯塔',
  summary: '海雾',
  aliases: ['灯塔'],
  status: 'active',
  revision_id: 'rev_1',
  tags: ['主线'],
  highlight_order: 0,
  display_fields: ['environment'],
  preference_revision_id: 'mpref_1',
  updated_at: '2026-10-05T00:00:00Z',
};

const PAGE = {
  items: [ITEM],
  total: 60,
  type_counts: { 'builtin:place': 60 },
  has_more: true,
  limit: 50,
  offset: 0,
  collection_revision_id: 'mpo_1',
};

function jsonResponse(payload: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
  } as unknown as Response;
}

beforeEach(() => {
  vi.restoreAllMocks();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('storyMaterials 客户端', () => {
  it('把查询参数一个不落拼进 URL', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL) => jsonResponse(PAGE));
    vi.stubGlobal('fetch', fetchMock);

    await fetchMaterialLibrary('alpha', {
      q: '灯塔',
      type_key: 'builtin:place',
      status: 'archived',
      sort: 'updated',
      limit: 10,
      offset: 20,
    });

    const url = String(fetchMock.mock.calls[0][0]);
    expect(url.startsWith('/api/story/materials/?')).toBe(true);
    const params = new URLSearchParams(url.slice(url.indexOf('?') + 1));
    expect(Object.fromEntries(params)).toEqual({
      project_id: 'alpha',
      q: '灯塔',
      type_key: 'builtin:place',
      status: 'archived',
      sort: 'updated',
      limit: '10',
      offset: '20',
    });
    // 没给的参数不凭空补一个默认值，服务端说了算。
    expect(params.get('sort')).toBe('updated');
  });

  it('重点读取走自己的路径，不带排序参数', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL) => jsonResponse({ ...PAGE, limit: 4 }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await fetchMaterialHighlights('alpha', { limit: 4 });

    const url = String(fetchMock.mock.calls[0][0]);
    expect(url.startsWith('/api/story/materials/highlights?')).toBe(true);
    expect(url).not.toContain('sort=');
    expect(result.kind).toBe('ok');
  });

  it('解析整页；行只交出列表要用的那几格', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(PAGE)));

    const result = await fetchMaterialLibrary('alpha');

    expect(result.kind).toBe('ok');
    if (result.kind !== 'ok') return;
    expect(result.page.total).toBe(60);
    expect(result.page.has_more).toBe(true);
    expect(result.page.collection_revision_id).toBe('mpo_1');
    expect(result.page.type_counts).toEqual({ 'builtin:place': 60 });
    expect(result.page.items[0].type_label).toBe('地点');
    expect(materialRowEntity(result.page.items[0])).toEqual({
      id: 'ent_1',
      kind: 'location',
      name: '旧灯塔',
      summary: '海雾',
      aliases: ['灯塔'],
      status: 'active',
    });
  });

  it('字段缺一半的响应直接算失败，不给半个对象', () => {
    expect(parseMaterialLibraryPage({ ...PAGE, items: [{ id: 'ent_1' }] })).toBeNull();
    expect(parseMaterialLibraryPage({ ...PAGE, highlight_order: 0, items: [{ ...ITEM, tags: '主线' }] })).toBeNull();
    expect(parseMaterialLibraryPage({ ...PAGE, total: '60' })).toBeNull();
    expect(parseMaterialLibraryPage(null)).toBeNull();
  });

  it('区分未授权、找不到、服务端拒绝与网络断掉', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'nope' }, 401)));
    expect(await fetchMaterialLibrary('alpha')).toEqual({ kind: 'unauthorized' });

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'gone' }, 404)));
    expect(await fetchMaterialLibrary('alpha')).toEqual({ kind: 'not-found' });

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: { message: '限制不合法' } }, 400)));
    expect(await fetchMaterialLibrary('alpha')).toEqual({ kind: 'failed', detail: 'http 400' });

    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline'); }));
    expect(await fetchMaterialLibrary('alpha')).toEqual({ kind: 'failed', detail: 'network' });

    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => { throw new Error('bad json'); } } as unknown as Response)));
    expect(await fetchMaterialLibrary('alpha')).toEqual({ kind: 'failed', detail: 'invalid-json' });
  });

  it('取消照旧抛出去，不被吞成一个普通失败', async () => {
    const abort = new DOMException('aborted', 'AbortError');
    vi.stubGlobal('fetch', vi.fn(async () => { throw abort; }));

    await expect(fetchMaterialLibrary('alpha')).rejects.toMatchObject({ name: 'AbortError' });
  });
});

describe('storyMaterials 偏好写入口', () => {
  const PREFERENCES = {
    entity_id: 'ent_1',
    highlight_order: 0,
    display_fields: ['environment'],
    tags: ['主线'],
    revision_id: 'mpref_2',
    collection_revision_id: 'mpo_2',
  };

  it('PATCH 带上偏好 revision，改重点时再带集合 revision', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => jsonResponse(PREFERENCES));
    vi.stubGlobal('fetch', fetchMock);

    const result = await patchMaterialPreferences(
      'alpha', 'ent_1', { highlight_order: 0, tags: ['主线'] }, 'mpref_1',
      { expectedCollectionRevision: 'mpo_1' },
    );

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/api/story/materials/ent_1/preferences?project_id=alpha');
    expect(init.method).toBe('PATCH');
    expect(JSON.parse(String(init.body))).toEqual({
      highlight_order: 0,
      tags: ['主线'],
      expected_revision_id: 'mpref_1',
      expected_collection_revision: 'mpo_1',
    });
    expect(result.kind).toBe('ok');
    if (result.kind === 'ok') expect(result.preferences.collection_revision_id).toBe('mpo_2');
  });

  it('集合版本过期算显式拒绝，带服务端给的 code', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(
      { detail: { code: 'revision_conflict', message: '版本已变化' } }, 409,
    )));

    const result = await patchMaterialPreferences('alpha', 'ent_1', { highlight_order: 1 }, 'mpref_1');

    expect(result).toEqual({ kind: 'refused', message: '版本已变化', code: 'revision_conflict' });
  });

  it('结果未知与非法响应分开报，不假装已保存', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'unknown' }, 503)));
    expect(await patchMaterialPreferences('alpha', 'ent_1', { tags: [] }, 'mpref_1'))
      .toEqual({ kind: 'unknown-outcome', detail: 'outcome_unknown' });

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ entity_id: 'ent_1' })));
    expect(await patchMaterialPreferences('alpha', 'ent_1', { tags: [] }, 'mpref_1'))
      .toEqual({ kind: 'failed', detail: 'invalid-response' });
  });
});

describe('storyMaterials 类型与字段写入口', () => {
  it('类型目录读回解析；形状不对就算失败', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL) => jsonResponse({
      types: [{ id: 'builtin:place', label: '地点', base_kind: 'place', active: true, revision_id: '', sort_order: 1, icon: null, color_token: null, is_builtin: true }],
    }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await fetchMaterialTypes('alpha', { includeInactive: true });

    const url = String(fetchMock.mock.calls[0][0]);
    expect(url).toContain('/api/story/materials/types?project_id=alpha&include_inactive=true');
    expect(result.kind).toBe('ok');
    if (result.kind === 'ok') expect(result.value[0].label).toBe('地点');

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ types: [{ id: 1 }] })));
    expect(await fetchMaterialTypes('alpha')).toEqual({ kind: 'failed', detail: 'invalid-response' });
  });

  it('409 带 code、413 是too-large、503 是 unknown-outcome', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(
      { detail: { code: 'type_name_taken', message: '重名' } }, 409,
    )));
    expect(await createMaterialType('alpha', '种族')).toEqual({
      kind: 'refused', message: '重名', code: 'type_name_taken',
    });

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'too big' }, 413)));
    expect(await createMaterialField('alpha', { typeKey: 'builtin:place', label: '详述', valueType: 'long_text' }))
      .toEqual({ kind: 'too-large', detail: 'payload_too_large' });

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'unknown' }, 503)));
    expect(await writeMaterialValues('alpha', 'ent_1', { f: '1' }, 'rev_1'))
      .toEqual({ kind: 'unknown-outcome', detail: 'outcome_unknown' });
  });

  it('值写回把 document_sync 一起交出来', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({
      entity_id: 'ent_1', revision_id: 'rev_2', definitions: [], values: { f: '0' },
      document_sync: { path: '自定义资料.md', changed: true, operation_id: 'op_1' },
    })));

    const result = await writeMaterialValues('alpha', 'ent_1', { f: '0' }, 'rev_1');

    expect(result.kind).toBe('ok');
    if (result.kind === 'ok') expect(result.value.document_sync?.changed).toBe(true);
  });
});

describe('storyMaterials 模板与复制写入口', () => {
  it('模板预览与执行都带 revision 与 preview_hash', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => jsonResponse({
      preview_hash: 'sha256:abc',
      entity_id: 'ent_1',
      entity_revision: 'rev_1',
      template_id: 'mtpl_1',
      template_revision: 'mtplrev_1',
      type_key: 'builtin:place',
      selected_field_ids: ['mfield_1'],
      add_fields: ['mfield_1'],
      existing_fields: [],
      values_written: 0,
    }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await previewMaterialTemplate('alpha', 'ent_1', {
      templateId: 'mtpl_1', entityRevisionId: 'rev_1', templateRevisionId: 'mtplrev_1',
    });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/api/story/materials/ent_1/template-preview?project_id=alpha');
    expect(JSON.parse(String(init.body))).toEqual({
      template_id: 'mtpl_1',
      entity_revision_id: 'rev_1',
      template_revision_id: 'mtplrev_1',
      selected_field_ids: undefined,
    });
    expect(result.kind).toBe('ok');
    if (result.kind === 'ok') expect(result.value.add_fields).toEqual(['mfield_1']);
  });

  it('模板预览里的逐项取消就是 selected_field_ids（空列表＝一个都不采用）', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => jsonResponse({
      preview_hash: 'sha256:abc', entity_id: 'ent_1', entity_revision: 'rev_1',
      template_id: 'mtpl_1', template_revision: 'mtplrev_1', type_key: 'builtin:place',
      selected_field_ids: [], add_fields: [], existing_fields: [], values_written: 0,
    }));
    vi.stubGlobal('fetch', fetchMock);

    await previewMaterialTemplate('alpha', 'ent_1', {
      templateId: 'mtpl_1', entityRevisionId: 'rev_1', templateRevisionId: 'mtplrev_1',
      selectedFieldIds: [],
    });

    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(JSON.parse(String(init.body)).selected_field_ids).toEqual([]);
  });

  it('复制：预览 → 执行 → 回执读取，重放会带 replayed', async () => {
    const previewPayload = {
      preview_hash: 'sha256:copy',
      source_revision: 'rev_1',
      source_kind: 'character',
      selected_paths: ['summary'],
      copy_payload: {
        source_id: 'ent_1', source_kind: 'character', new_name: '顾宁副本',
        summary: '守望者', profile: null, fields: [], reference_fields: [],
      },
    };
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => jsonResponse(previewPayload));
    vi.stubGlobal('fetch', fetchMock);
    const preview = await previewMaterialCopy('alpha', 'ent_1', {
      newName: '顾宁副本', selectedPaths: ['summary'], sourceRevision: 'rev_1',
    });
    expect(preview.kind).toBe('ok');

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({
      status: 'completed', replayed: true, entity_id: 'ent_2', source_id: 'ent_1',
      new_name: '顾宁副本', selected_paths: ['summary'],
    })));
    const executed = await executeMaterialCopy('alpha', 'ent_1', {
      newName: '顾宁副本', selectedPaths: ['summary'], sourceRevision: 'rev_1',
      previewHash: 'sha256:copy', operationId: 'op-1',
    });
    expect(executed.kind).toBe('ok');
    if (executed.kind === 'ok') {
      expect(executed.value.replayed).toBe(true);
      expect(executed.value.entity_id).toBe('ent_2');
    }

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ status: 'completed', kind: 'material_copy' })));
    expect((await fetchMaterialOperation('alpha', 'op-1')).kind).toBe('ok');

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'unknown material operation' }, 404)));
    expect(await fetchMaterialOperation('alpha', 'op-missing')).toEqual({ kind: 'not-found' });
  });

  it('复制冲突（同 operation 换参数）走 refused 并带 code', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(
      { detail: { code: 'operation_conflict', message: '同一个 operation_id 换了参数' } }, 409,
    )));

    const result = await executeMaterialCopy('alpha', 'ent_1', {
      newName: '另一个名字', selectedPaths: ['summary'], sourceRevision: 'rev_1',
      previewHash: 'sha256:copy', operationId: 'op-1',
    });

    expect(result).toEqual({
      kind: 'refused', message: '同一个 operation_id 换了参数', code: 'operation_conflict',
    });
  });
});


describe('storyMaterials 显示字段值', () => {
  it('带回服务端整页读到的值；旧形状没有这个键时退化成空对象', () => {
    const withValues = parseMaterialLibraryPage({
      ...PAGE,
      items: [{ ...ITEM, display_values: { mfield_1: '天风雷' } }],
    });
    expect(withValues?.items[0].display_values).toEqual({ mfield_1: '天风雷' });

    const withoutKey = parseMaterialLibraryPage(PAGE);
    expect(withoutKey?.items[0].display_values).toEqual({});
  });
});


describe('storyMaterials 资料候选（AM22）', () => {
  it('待采用列表按条目过滤，不带隐藏值', async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({
        candidates: [
          {
            proposal_id: 'proposal_1',
            entity_id: 'ent_1',
            kind: 'material_update',
            status: 'pending',
            source_revision: 'rev_1',
            reason: '整理',
            changed_fields: ['summary'],
            new_attribute_suggestions: 1,
            applyable: true,
            created_at: '',
            updated_at: '',
          },
        ],
      }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await fetchMaterialCandidates('alpha', 'ent_1');

    const [url] = fetchMock.mock.calls[0] as unknown as [string];
    expect(url).toContain('/api/story/materials/candidates?');
    expect(url).toContain('entity_id=ent_1');
    expect(result.kind).toBe('ok');
    if (result.kind === 'ok') {
      expect(result.value[0].changed_fields).toEqual(['summary']);
      expect(result.value[0].applyable).toBe(true);
    }
  });

  it('预览带勾选字段；采用带版本与指纹', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === 'POST'
        ? jsonResponse({
            replayed: false,
            proposal_id: 'proposal_1',
            selection_proposal_id: 'proposal_2',
            story_commit_id: 'commit_1',
            entity: {
              id: 'ent_1',
              project_id: 'alpha',
              kind: 'character',
              name: '苏砚',
              summary: '候选简介',
              aliases: [],
              status: 'active',
              metadata: {},
              revision_id: 'rev_2',
              source_stamp: null,
              created_at: '',
              updated_at: '',
            },
            applied_paths: ['summary'],
            pending_suggestions: [],
            preview_hash: 'sha256:preview',
          })
        : jsonResponse({
            proposal_id: 'proposal_1',
            entity_id: 'ent_1',
            status: 'pending',
            source_revision: 'rev_1',
            entity_revision: 'rev_1',
            updated_at: '',
            preview_hash: 'sha256:preview',
            available_paths: ['name', 'summary'],
            selected_paths: ['summary'],
            fields: [{ path: 'summary', label: '简介', before: '旧简介', after: '候选简介' }],
            requested: { summary: '候选简介' },
            new_attribute_suggestions: [],
            suggestions_state: 'author_only',
            applyable: true,
            blocked_reason: null,
          }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const preview = await fetchMaterialCandidatePreview('alpha', 'proposal_1', ['summary']);
    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toContain('selected_paths=summary');
    expect(preview.kind).toBe('ok');

    const applied = await applyMaterialCandidate('alpha', 'proposal_1', {
      selectedPaths: ['summary'],
      entityRevision: 'rev_1',
      previewHash: 'sha256:preview',
      operationId: 'op-1',
    });
    const [url, init] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(url).toContain('/api/story/materials/candidates/proposal_1/apply?project_id=alpha');
    expect(JSON.parse(String(init.body))).toEqual({
      selected_paths: ['summary'],
      entity_revision: 'rev_1',
      preview_hash: 'sha256:preview',
      operation_id: 'op-1',
    });
    expect(applied.kind).toBe('ok');
  });

  it('不完整的采用成功响应按 invalid-response 拒绝', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ story_commit_id: 'commit_1' })));

    const result = await applyMaterialCandidate('alpha', 'proposal_1', {
      selectedPaths: ['summary'],
      entityRevision: 'rev_1',
      previewHash: 'sha256:preview',
      operationId: 'op-malformed',
    });

    expect(result).toEqual({ kind: 'failed', detail: 'invalid-response' });
  });

  it('预览过期按冲突返回，未知结果单列一档', async () => {
    vi.stubGlobal('fetch', vi.fn(async () =>
      jsonResponse({ detail: { code: 'candidate_stale', message: '这条候选的预览已过期' } }, 409),
    ));
    const stale = await fetchMaterialCandidatePreview('alpha', 'proposal_1');
    expect(stale).toMatchObject({ kind: 'refused', code: 'candidate_stale' });

    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'unknown' }, 503)));
    const unknown = await applyMaterialCandidate('alpha', 'proposal_1', {
      selectedPaths: ['summary'],
      entityRevision: 'rev_1',
      previewHash: 'sha256:preview',
      operationId: 'op-2',
    });
    expect(unknown.kind).toBe('unknown-outcome');
  });
});


describe('storyMaterials 列表标签（AM16 收尾）', () => {
  it('整页标签照收；旧形状没有这把键时退化成空对象', () => {
    const withLabels = parseMaterialLibraryPage({
      ...PAGE,
      display_field_labels: { mfield_1: '灵根' },
    });
    expect(withLabels?.display_field_labels).toEqual({ mfield_1: '灵根' });

    const withoutKey = parseMaterialLibraryPage(PAGE);
    expect(withoutKey?.display_field_labels).toEqual({});
  });
});


describe('storyMaterials 字段提升（AM16 收尾）', () => {
  it('预览按影响面解析；提升带上 revision 与指纹', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === 'POST'
        ? jsonResponse({ id: 'mfield_1', is_private: false })
        : jsonResponse({
            field_id: 'mfield_1', label: '灵根', type_key: 'builtin:place', status: 'private',
            owner_entity_id: 'ent_1', affected_entry_count: 2, sample_entry_names: ['旧灯塔'],
            keeps_values: true, copies_values: false, field_revision_id: 'mfrev_1',
            preview_hash: 'sha256:promo',
          }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const preview = await fetchMaterialFieldPromotionPreview('alpha', 'mfield_1');
    expect(preview.kind).toBe('ok');
    if (preview.kind === 'ok') {
      expect(preview.value.affected_entry_count).toBe(2);
      expect(preview.value.copies_values).toBe(false);
    }

    const promoted = await promoteMaterialField('alpha', 'mfield_1', {
      expectedRevisionId: 'mfrev_1',
      previewHash: 'sha256:promo',
    });
    const [url, init] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(url).toContain('/api/story/materials/fields/mfield_1/promote?project_id=alpha');
    expect(JSON.parse(String(init.body))).toEqual({
      expected_revision_id: 'mfrev_1',
      preview_hash: 'sha256:promo',
    });
    expect(promoted.kind).toBe('ok');
  });

  it('预览过期按冲突返回', async () => {
    vi.stubGlobal('fetch', vi.fn(async () =>
      jsonResponse({ detail: { code: 'preview_stale', message: '预览已过期' } }, 409),
    ));

    const result = await fetchMaterialFieldPromotionPreview('alpha', 'mfield_1');

    expect(result).toMatchObject({ kind: 'refused', code: 'preview_stale' });
  });
});


describe('storyMaterials 回执核对（AM20）', () => {
  it('核对裁决照收：一致 / 不一致 / 待核对 / 没有回执', async () => {
    const responses = [
      { operation_id: 'op-1', verdict: 'consistent', status: 'completed', entity_id: 'ent_1' },
      { operation_id: 'op-2', verdict: 'inconsistent', status: 'completed', entity_id: 'ent_gone' },
      { operation_id: 'op-3', verdict: 'pending', status: 'running', entity_id: null },
      { operation_id: 'op-4', verdict: 'unknown', status: null, entity_id: null },
    ];
    const fetchMock = vi.fn(async () => jsonResponse({ reconcile: responses.shift() }));
    vi.stubGlobal('fetch', fetchMock);

    const first = await reconcileMaterialOperation('alpha', 'op-1');
    expect(first.kind).toBe('ok');
    if (first.kind === 'ok') expect(first.value.verdict).toBe('consistent');

    const second = await reconcileMaterialOperation('alpha', 'op-2');
    if (second.kind === 'ok') expect(second.value.verdict).toBe('inconsistent');

    const third = await reconcileMaterialOperation('alpha', 'op-3');
    if (third.kind === 'ok') expect(third.value.status).toBe('running');

    const fourth = await reconcileMaterialOperation('alpha', 'op-4');
    if (fourth.kind === 'ok') expect(fourth.value.verdict).toBe('unknown');

    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toContain(
      '/api/story/materials/operations/op-1/reconcile?project_id=alpha',
    );
  });
});


describe('storyMaterials 拒绝候选（AM22）', () => {
  it('走通用审批入口，只发状态', async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ id: 'proposal_1', status: 'rejected' }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await rejectMaterialCandidate('alpha', 'proposal_1');

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toContain('/api/story/proposals/proposal_1?project_id=alpha');
    expect(init.method).toBe('PATCH');
    expect(JSON.parse(String(init.body))).toEqual({ status: 'rejected' });
    expect(result).toMatchObject({ kind: 'ok', value: { status: 'rejected' } });
  });
});
