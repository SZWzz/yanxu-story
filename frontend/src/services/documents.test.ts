import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import {
  createFolder,
  exportBatch,
  fetchDocumentTree,
  fetchDocumentVersion,
  fetchStoryReceipt,
  importBatch,
  movePath,
  newOperationId,
  readDocument,
  restoreTrash,
  saveDocument,
  trashPath,
} from './documents';

type Call = { method: string; url: string; body: unknown };

const realFetch = globalThis.fetch;
let calls: Call[] = [];
let queue: Array<{ status: number; body: unknown }> = [];

function respond(status = 200, body: unknown = {}) {
  queue.push({ status, body });
}

beforeEach(() => {
  calls = [];
  queue = [];
  globalThis.fetch = (async (url: string, init: RequestInit = {}) => {
    calls.push({
      method: String(init.method ?? 'GET'),
      url: String(url),
      body: init.body ? JSON.parse(String(init.body)) : undefined,
    });
    const next = queue.shift() ?? { status: 200, body: {} };
    return new Response(JSON.stringify(next.body), {
      status: next.status,
      headers: { 'content-type': 'application/json' },
    });
  }) as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = realFetch;
});

const notesPayload = {
  project_id: 'alpha',
  project_root: { id: 'alpha', path: '' },
  notes: [{ name: '第一章', path: '章节/第一章.md', folder: '章节', modified: 'x', size: 4, type: 'note' }],
  folders: ['章节'],
};
const documentsPayload = {
  project_id: 'alpha',
  documents: [{ document_id: 'doc_1', path: '章节/第一章.md', needs_reassociation: false, trashed_at: null }],
  total: 1,
  has_more: false,
};

describe('fetchDocumentTree', () => {
  it('scans first, then reads structure and identity, all scoped to one project', async () => {
    respond(200, { registered: 1 });
    respond(200, notesPayload);
    respond(200, documentsPayload);

    const result = await fetchDocumentTree('alpha');

    expect(result.kind).toBe('ok');
    expect(calls.map((call) => `${call.method} ${call.url.split('?')[0]}`)).toEqual([
      'POST /api/documents/scan',
      'GET /api/notes',
      'GET /api/documents',
    ]);
    expect(calls.every((call) => call.url.includes('project_id=alpha'))).toBe(true);
    if (result.kind !== 'ok') return;
    expect(result.documents[0].document_id).toBe('doc_1');
  });

  it('reports the identity page limit rather than drawing a partial tree', async () => {
    respond(200, {});
    respond(200, notesPayload);
    respond(200, { ...documentsPayload, has_more: true });

    const result = await fetchDocumentTree('alpha');

    // A truncated identity list would render real files as unregistered, which is a
    // wrong answer rather than a partial one.
    expect(result).toEqual({ kind: 'failed', detail: 'too many documents for one page' });
  });

  it('turns a 401 into an explicit unauthorized result', async () => {
    respond(401, {});
    expect(await fetchDocumentTree('alpha')).toEqual({ kind: 'unauthorized' });
  });

  it('refuses to invent a shape it was not given', async () => {
    respond(200, {});
    respond(200, { notes: 'nope', folders: [] });
    expect(await fetchDocumentTree('alpha')).toEqual({ kind: 'failed', detail: 'malformed notes listing' });
  });
});

describe('readDocument', () => {
  it('asks for the content and returns the fingerprint the save needs', async () => {
    respond(200, {
      project_id: 'alpha',
      document: {
        document_id: 'doc_1',
        path: '章节/第一章.md',
        content: '# 第一章\n',
        content_fingerprint: 'ab12',
        content_truncated: false,
      },
    });

    const result = await readDocument('alpha', 'doc_1');

    expect(calls[0].url).toContain('/api/documents/doc_1?');
    expect(calls[0].url).toContain('include=content');
    expect(result).toEqual({ kind: 'ok', path: '章节/第一章.md', content: '# 第一章\n', fingerprint: 'ab12', truncated: false });
  });
});

describe('trashPath', () => {
  it('删除的网络断开、服务端超时和损坏回执都保留为结果未知', async () => {
    globalThis.fetch = async () => { throw new Error('offline'); };
    expect(await trashPath('alpha', 'a.md', 'op-network')).toMatchObject({ kind: 'unknown' });
  });
  for (const status of [408, 500, 503, 200]) {
    it(`删除 HTTP ${status} 的非回执不能算失败或已应用`, async () => {
      respond(status, {});
      expect(await trashPath('alpha', 'a.md', `op-${status}`)).toMatchObject({ kind: 'unknown' });
    });
  }

  it('applies a leaf delete and reports the chapters it touched', async () => {
    respond(200, { trash_id: 'op-1', trashed_documents: 1, affected_chapters: ['ch_1'] });

    const result = await trashPath('alpha', 'a.md', 'op-1');

    expect(calls[0].body).toEqual({ path: 'a.md', operation_id: 'op-1', confirm_children: false });
    expect(result).toEqual({ kind: 'applied', trashId: 'op-1', trashedDocuments: 1, affectedChapters: ['ch_1'] });
  });

  it('hands the backend impact to the caller when confirmation is required', async () => {
    respond(409, {
      detail: {
        code: 'confirmation_required',
        message: 'not empty',
        impact: { path: '章节', kind: 'folder', documents: 3, chapters: 1, chapter_ids: ['ch_1'], entries: 4 },
      },
    });

    const result = await trashPath('alpha', '章节', 'op-2');

    expect(result).toMatchObject({ kind: 'needs-confirmation', impact: { documents: 3, chapters: 1 } });
  });

  it('keeps an unknown outcome separate from a failure', async () => {
    respond(409, { detail: { code: 'outcome_unknown', message: 'still running' } });
    expect(await trashPath('alpha', 'a.md', 'op-3')).toEqual({ kind: 'unknown', detail: 'still running' });
  });
});

describe('restoreTrash', () => {
  it('refuses loudly when the path is occupied again', async () => {
    respond(409, { detail: { code: 'restore_target_exists', message: 'restore target exists: a.md' } });
    expect(await restoreTrash('alpha', 'op-1', 'op-2')).toEqual({
      kind: 'target-exists',
      detail: 'restore target exists: a.md',
    });
  });

  it('sends the trash id and an operation id', async () => {
    respond(200, { restored_documents: 2 });
    expect(await restoreTrash('alpha', 'trash-9', 'op-9')).toEqual({ kind: 'applied', restoredDocuments: 2 });
    expect(calls[0].body).toEqual({ trash_id: 'trash-9', operation_id: 'op-9' });
  });
});

describe('movePath', () => {
  it('uses the legacy camelCase contract the backend answers', async () => {
    respond(200, { document_id: 'doc_1', newPath: '章节/新.md', moved_chapters: 1 });
    const result = await movePath('alpha', '章节/旧.md', '章节/新.md', 'op-4');
    expect(calls[0].body).toEqual({ oldPath: '章节/旧.md', newPath: '章节/新.md', operation_id: 'op-4' });
    expect(result).toMatchObject({ kind: 'applied', documentId: 'doc_1', movedChapters: 1 });
  });

  it('maps the target-exists conflict onto its own outcome', async () => {
    respond(409, { detail: { code: 'already_exists', message: 'target already exists' } });
    expect(await movePath('alpha', 'a.md', 'b.md', 'op-5')).toEqual({
      kind: 'target-exists',
      detail: 'target already exists',
    });
  });
});

describe('bulk import and export', () => {
  it('reports every item, including the ones that failed', async () => {
    respond(200, {
      imported: 1,
      skipped: 0,
      conflicts: 1,
      rejected: 0,
      items: [
        { path: 'a.md', status: 'imported', document_id: 'doc_1' },
        { path: 'b.md', status: 'conflict', error_code: 'already_exists' },
      ],
    });

    const result = await importBatch('alpha', 'batch-1', [{ path: 'a.md', content: '# A\n' }]);

    expect(calls[0].body).toEqual({ batch_id: 'batch-1', items: [{ path: 'a.md', content: '# A\n' }], conflict: 'error' });
    expect(result.kind === 'ok' && result.items.map((item) => item.status)).toEqual(['imported', 'conflict']);
  });

  it('returns the exported text and the truncation flag together', async () => {
    respond(200, {
      items: [{ path: 'a.md', document_id: 'doc_1', status: 'exported', content: '# A\n' }],
      total_bytes: 4,
      truncated: true,
    });

    const result = await exportBatch('alpha', { documentIds: ['doc_1'] });

    expect(result).toEqual({
      kind: 'ok',
      items: [{ path: 'a.md', document_id: 'doc_1', status: 'exported', content: '# A\n' }],
      totalBytes: 4,
      truncated: true,
    });
  });
});

describe('createFolder', () => {
  it('posts the path the tree needs and treats any error as a failure', async () => {
    respond(200, { success: true });
    expect(await createFolder('alpha', '新目录')).toEqual({ kind: 'ok' });
    expect(calls[0].body).toEqual({ path: '新目录' });
  });
});

describe('saveDocument', () => {
  const args = {
    documentId: 'doc_1',
    content: '新正文',
    expectedFingerprint: 'fp_old',
    operationId: 'op_1',
  };

  it('sends the fingerprint precondition and the stable operation id', async () => {
    respond(200, { status: 'applied', path: '章节/第一章.md', content_fingerprint: 'fp_new' });

    const result = await saveDocument('alpha', args);
    // A plain document carries no story receipt: the author's own fingerprint stands
    // alone and the client has nothing to merge (§1.2 "没有 promotion 时两者相同").
    expect(result).toEqual({
      kind: 'ok',
      fingerprint: 'fp_new',
      authorFingerprint: 'fp_new',
      path: '章节/第一章.md',
      replayed: false,
      storySync: null,
      receiptPhase: 'none',
    });
    expect(calls).toEqual([
      {
        method: 'PUT',
        url: '/api/documents/doc_1/content?project_id=alpha',
        body: {
          content: '新正文',
          expected_fingerprint: 'fp_old',
          operation_id: 'op_1',
        },
      },
    ]);
  });

  it('reports a replay separately so the caller knows nothing new was written', async () => {
    respond(200, { status: 'applied', replayed: true, path: 'a.md', content_fingerprint: 'fp_new' });
    expect(await saveDocument('alpha', args)).toMatchObject({ kind: 'ok', replayed: true });
  });

  it('names a fingerprint conflict as its own outcome, not a generic failure', async () => {
    respond(409, { detail: { code: 'conflict_fingerprint', message: 'fingerprint conflict' } });
    expect(await saveDocument('alpha', args)).toEqual({
      kind: 'conflict',
      message: 'fingerprint conflict',
    });
  });

  it('keeps an unknown outcome distinguishable so the caller queries the journal first', async () => {
    respond(409, { detail: { code: 'outcome_unknown', message: 'a write with this id is still in doubt' } });
    expect(await saveDocument('alpha', args)).toEqual({
      kind: 'outcome-unknown',
      operationId: 'op_1',
      message: 'a write with this id is still in doubt',
    });
  });

  it('treats a chapter refusal as a failure with the server message', async () => {
    respond(409, {
      detail: { code: 'chapter_write_requires_revision', message: 'registered chapter' },
    });
    expect(await saveDocument('alpha', args)).toEqual({ kind: 'failed', detail: 'registered chapter' });
  });

  it('maps a 401 to unauthorized and a dropped connection to a network failure', async () => {
    respond(401, {});
    expect(await saveDocument('alpha', args)).toEqual({ kind: 'unauthorized' });

    globalThis.fetch = (async () => {
      throw new TypeError('fetch failed');
    }) as typeof fetch;
    expect(await saveDocument('alpha', args)).toEqual({ kind: 'failed', detail: 'network' });
  });

  it('mints a fresh operation id per call so a retry is never a replay', () => {
    const first = newOperationId();
    const second = newOperationId();
    expect(first).not.toBe(second);
    expect(first.length).toBeGreaterThan(8);
  });
});

describe('fetchDocumentVersion', () => {
  it('asks the cheap version route and returns what is on disk', async () => {
    respond(200, {
      document_id: 'doc_1',
      project_id: 'alpha',
      path: '章节/第一章.md',
      exists: true,
      trashed: false,
      content_fingerprint: 'fp_disk',
      size: 42,
      escaped: false,
    });

    const result = await fetchDocumentVersion('alpha', 'doc_1');
    expect(result).toEqual({
      kind: 'ok',
      exists: true,
      trashed: false,
      escaped: false,
      fingerprint: 'fp_disk',
      size: 42,
    });
    expect(calls).toEqual([{ method: 'GET', url: '/api/documents/doc_1/fingerprint?project_id=alpha', body: undefined }]);
  });

  it('keeps a missing file as a state rather than an error', async () => {
    respond(200, {
      document_id: 'doc_1',
      exists: false,
      trashed: false,
      escaped: false,
      content_fingerprint: null,
      size: null,
    });
    expect(await fetchDocumentVersion('alpha', 'doc_1')).toMatchObject({
      kind: 'ok',
      exists: false,
      fingerprint: null,
    });
  });

  it('names the states the author has to see separately', async () => {
    respond(200, { document_id: 'd', exists: false, trashed: true, escaped: false, content_fingerprint: null });
    expect(await fetchDocumentVersion('alpha', 'd')).toMatchObject({ kind: 'ok', trashed: true });

    respond(200, { document_id: 'd', exists: false, trashed: false, escaped: true, content_fingerprint: null });
    expect(await fetchDocumentVersion('alpha', 'd')).toMatchObject({ kind: 'ok', escaped: true });
  });

  it('reports a gone identity as its own outcome', async () => {
    respond(404, { detail: { code: 'not_found', message: 'document not found' } });
    expect(await fetchDocumentVersion('alpha', 'doc_x')).toEqual({ kind: 'not-found' });
  });

  it('maps 401 and a dropped connection without inventing a version', async () => {
    respond(401, {});
    expect(await fetchDocumentVersion('alpha', 'doc_1')).toEqual({ kind: 'unauthorized' });
    globalThis.fetch = (async () => {
      throw new TypeError('offline');
    }) as typeof fetch;
    expect(await fetchDocumentVersion('alpha', 'doc_1')).toEqual({ kind: 'failed', detail: 'network' });
  });

  it('refuses to guess when the payload shape changes', async () => {
    respond(200, { document_id: 'd', exists: true });
    expect(await fetchDocumentVersion('alpha', 'd')).toMatchObject({ kind: 'failed', detail: expect.any(String) });
  });
});

/**
 * Plan B §1.2/§1.3 的 story_receipt：后端是 snake_case 白名单投影，前端是 camelCase
 * （`domain/storySyncReceipt.ts` 一处映射 + 一处类型）。这里只证明 transport 层：
 * 1. 作者指纹与 promotion 后指纹**分开保留**，绝不互相冒充；
 * 2. 缺字段/坏形状整份判 `malformed`，作者那次保存的成功不被推翻；
 * 3. 重放查询走 §1.3 的只读 GET，没有回执时是同形 404。
 */
const RECEIPT_RAW = {
  status: 'synced',
  receipt_id: 'story-rule-receipt:abc',
  author_operation_id: 'op_1',
  trigger_module: 'entities',
  needs_decision: [],
  warnings: ['marker_added'],
  promotion: {
    documents: {
      '人物.md': {
        document_id: 'doc_1',
        promotion_id: 'story-marker:abc',
        status: 'applied',
        source_fingerprint: 'fp_author',
        content_fingerprint: 'fp_promoted',
        edits: [{ line: 5, text: '<!-- storyide:entity:ent_a -->\n' }],
      },
    },
    skipped: [],
  },
};

describe('saveDocument story_receipt projection', () => {
  const args = {
    documentId: 'doc_1',
    content: '新正文',
    expectedFingerprint: 'fp_old',
    operationId: 'op_1',
  };

  it('keeps the author fingerprint and the promoted fingerprint apart', async () => {
    respond(200, {
      status: 'applied',
      path: '人物.md',
      content_fingerprint: 'fp_author',
      author_fingerprint: 'fp_author',
      story_receipt: RECEIPT_RAW,
    });

    const result = await saveDocument('alpha', args);

    if (result.kind !== 'ok') throw new Error(`expected ok, got ${result.kind}`);
    // The author's write landed; the promotion moved the file afterwards. Reporting the
    // promoted hash as the author's own would silently rewrite this save's history.
    expect(result.authorFingerprint).toBe('fp_author');
    expect(result.fingerprint).toBe('fp_promoted');
    expect(result.path).toBe('人物.md');
    expect(result.receiptPhase).toBe('synced');
    expect(result.storySync).toEqual({
      status: 'synced',
      receiptId: 'story-rule-receipt:abc',
      authorOperationId: 'op_1',
      triggerModule: 'entities',
      needsDecision: [],
      warnings: ['marker_added'],
      blockedDependency: null,
      skipped: [],
      documents: {
        '人物.md': {
          path: '人物.md',
          documentId: 'doc_1',
          authorOperationId: 'op_1',
          promotionId: 'story-marker:abc',
          status: 'applied',
          sourceFingerprint: 'fp_author',
          fingerprint: 'fp_promoted',
          edits: [{ line: 5, text: '<!-- storyide:entity:ent_a -->\n' }],
        },
      },
    });
  });

  it('carries a copy-marker replacement through as removeText', async () => {
    respond(200, {
      status: 'applied',
      path: '人物.md',
      content_fingerprint: 'fp_author',
      story_receipt: {
        ...RECEIPT_RAW,
        promotion: {
          documents: {
            '人物.md': {
              ...RECEIPT_RAW.promotion.documents['人物.md'],
              edits: [
                {
                  line: 5,
                  removeText: '<!-- storyide:entity:ent_borrowed -->',
                  text: '<!-- storyide:entity:ent_copy -->\n',
                },
              ],
            },
          },
          skipped: [],
        },
      },
    });

    const result = await saveDocument('alpha', args);

    if (result.kind !== 'ok') throw new Error(`expected ok, got ${result.kind}`);
    expect(result.storySync?.documents['人物.md'].edits).toEqual([
      {
        line: 5,
        removeText: '<!-- storyide:entity:ent_borrowed -->',
        text: '<!-- storyide:entity:ent_copy -->\n',
      },
    ]);
    // No separate author hash on the wire: with a promotion present the promoted hash is
    // the only final fingerprint, so the author's own hash falls back to the top level.
    expect(result.authorFingerprint).toBe('fp_author');
    expect(result.fingerprint).toBe('fp_promoted');
  });

  it('leaves a plain document alone', async () => {
    respond(200, { status: 'applied', path: '章节/第一章.md', content_fingerprint: 'fp_plain' });

    const result = await saveDocument('alpha', args);

    if (result.kind !== 'ok') throw new Error(`expected ok, got ${result.kind}`);
    expect(result.authorFingerprint).toBe('fp_plain');
    expect(result.fingerprint).toBe('fp_plain');
    expect(result.storySync).toBeNull();
    expect(result.receiptPhase).toBe('none');
  });

  it.each([
    ['needs_decision', { ...RECEIPT_RAW, needs_decision: ['duplicate_identity'] }, 'held'],
    ['blocked_dependency', { ...RECEIPT_RAW, blocked_dependency: { code: 'facts_missing' } }, 'held'],
    [
      'cas_conflict',
      {
        ...RECEIPT_RAW,
        promotion: {
          documents: {
            '人物.md': { ...RECEIPT_RAW.promotion.documents['人物.md'], status: 'cas_conflict' },
          },
          skipped: [],
        },
      },
      'held',
    ],
    [
      'invalid_plan',
      {
        ...RECEIPT_RAW,
        promotion: {
          documents: {
            '人物.md': { ...RECEIPT_RAW.promotion.documents['人物.md'], status: 'invalid_plan' },
          },
          skipped: [],
        },
      },
      'held',
    ],
    [
      'receipt_too_large',
      {
        ...RECEIPT_RAW,
        promotion: {
          documents: {
            '人物.md': { ...RECEIPT_RAW.promotion.documents['人物.md'], status: 'receipt_too_large' },
          },
          skipped: [],
        },
      },
      'held',
    ],
    [
      'pending',
      {
        ...RECEIPT_RAW,
        promotion: {
          documents: {
            '人物.md': { ...RECEIPT_RAW.promotion.documents['人物.md'], status: 'pending' },
          },
          skipped: [],
        },
      },
      'pending',
    ],
    [
      'outcome_unknown',
      {
        ...RECEIPT_RAW,
        promotion: {
          documents: {
            '人物.md': { ...RECEIPT_RAW.promotion.documents['人物.md'], status: 'outcome_unknown' },
          },
          skipped: [],
        },
      },
      'unknown',
    ],
  ])('derives a receipt phase the client can act on: %s', (_label, raw, phase) => {
    respond(200, { status: 'applied', path: '人物.md', content_fingerprint: 'fp_author', story_receipt: raw });
    return saveDocument('alpha', args).then((result) => {
      if (result.kind !== 'ok') throw new Error(`expected ok, got ${result.kind}`);
      expect(result.receiptPhase).toBe(phase);
    });
  });

  it('keeps the author save successful but refuses to guess at a malformed receipt', async () => {
    respond(200, {
      status: 'applied',
      path: '人物.md',
      content_fingerprint: 'fp_author',
      story_receipt: { status: 'synced', receipt_id: 'r', author_operation_id: 'op_1', promotion: 'nope' },
    });

    const result = await saveDocument('alpha', args);

    if (result.kind !== 'ok') throw new Error(`expected ok, got ${result.kind}`);
    expect(result.storySync).toBeNull();
    expect(result.receiptPhase).toBe('malformed');
    expect(result.fingerprint).toBe('fp_author');
  });

  it('never reports a plan whose edits are not an array of marker edits', async () => {
    respond(200, {
      status: 'applied',
      path: '人物.md',
      content_fingerprint: 'fp_author',
      story_receipt: {
        ...RECEIPT_RAW,
        promotion: {
          documents: { '人物.md': { ...RECEIPT_RAW.promotion.documents['人物.md'], edits: 'nope' } },
          skipped: [],
        },
      },
    });

    const result = await saveDocument('alpha', args);

    if (result.kind !== 'ok') throw new Error(`expected ok, got ${result.kind}`);
    expect(result.receiptPhase).toBe('malformed');
    expect(result.storySync).toBeNull();
  });

  it('rejects the whole plan when one document entry is broken', async () => {
    respond(200, {
      status: 'applied',
      path: '人物.md',
      content_fingerprint: 'fp_author',
      story_receipt: {
        ...RECEIPT_RAW,
        promotion: {
          documents: {
            '人物.md': RECEIPT_RAW.promotion.documents['人物.md'],
            '关系.md': { document_id: 'doc_2', promotion_id: 'p', status: 'applied' },
          },
          skipped: [],
        },
      },
    });

    const result = await saveDocument('alpha', args);

    if (result.kind !== 'ok') throw new Error(`expected ok, got ${result.kind}`);
    // A half-understood plan is worse than none: the client falls back to re-reading disk.
    expect(result.storySync).toBeNull();
    expect(result.receiptPhase).toBe('malformed');
  });
});

describe('fetchStoryReceipt', () => {
  it('reads the persisted receipt back with its phase', async () => {
    respond(200, { phase: 'applied', ...RECEIPT_RAW });

    const result = await fetchStoryReceipt('alpha', 'doc_1', 'op_1');

    expect(calls).toEqual([
      {
        method: 'GET',
        url: '/api/documents/doc_1/story-sync-receipts/op_1?project_id=alpha',
        body: undefined,
      },
    ]);
    if (result.kind !== 'ok') throw new Error(`expected ok, got ${result.kind}`);
    expect(result.phase).toBe('synced');
    expect(result.receipt.documents['人物.md'].promotionId).toBe('story-marker:abc');
  });

  it('tells the client to re-read disk when there is no persisted receipt', async () => {
    respond(404, { detail: { code: 'not_found', message: 'no receipt for this operation' } });

    expect(await fetchStoryReceipt('alpha', 'doc_1', 'op_1')).toEqual({ kind: 'none' });
  });

  it('names an old operation without a new-style receipt instead of inventing one', async () => {
    respond(404, {
      detail: { code: 'legacy_receipt_unavailable', message: 'this operation predates receipts' },
    });

    expect(await fetchStoryReceipt('alpha', 'doc_1', 'op_1')).toEqual({ kind: 'legacy' });
  });

  it('reports a malformed persisted receipt rather than a partial plan', async () => {
    respond(200, { phase: 'applied', status: 'synced' });

    const result = await fetchStoryReceipt('alpha', 'doc_1', 'op_1');

    expect(result).toEqual({ kind: 'failed', detail: 'malformed story receipt' });
  });

  it('maps 401 and a dropped connection without inventing a receipt', async () => {
    respond(401, {});
    expect(await fetchStoryReceipt('alpha', 'doc_1', 'op_1')).toEqual({ kind: 'unauthorized' });

    globalThis.fetch = (async () => {
      throw new TypeError('offline');
    }) as typeof fetch;
    expect(await fetchStoryReceipt('alpha', 'doc_1', 'op_1')).toEqual({ kind: 'failed', detail: 'network' });
  });
});

describe('saveDocument conflict classification', () => {
  it('maps HTTP 409 conflict_revision to conflict outcome', async () => {
    respond(409, { detail: { code: 'conflict_revision', message: '版本已变化' } });
    const result = await saveDocument('alpha', {
      documentId: 'doc_1',
      content: '正文',
      expectedFingerprint: 'fp_1',
      operationId: 'op_1',
    });
    expect(result).toEqual({ kind: 'conflict', message: '版本已变化' });
  });
});
