import { describe, expect, it } from 'vitest';

import { buildTree, filterTree, flattenTree, type DocumentRecord, type NotesListing } from './tree';

function note(path: string, extra: Partial<NotesListing['notes'][number]> = {}) {
  const parts = path.split('/');
  return {
    name: (parts.pop() ?? path).replace(/\.md$/, ''),
    path,
    folder: parts.join('/'),
    modified: '2026-09-20T10:00:00+00:00',
    size: 12,
    type: 'note',
    ...extra,
  };
}

function record(path: string, documentId: string, overrides: Partial<DocumentRecord> = {}): DocumentRecord {
  return {
    document_id: documentId,
    path,
    needs_reassociation: false,
    trashed_at: null,
    ...overrides,
  };
}

const listing = (notes: NotesListing['notes'], folders: string[] = []): NotesListing => ({ notes, folders });

describe('buildTree', () => {
  it('按中文与数字章号自然排序，并保留重名、前导零和普通文件的确定顺序', () => {
    const names = ['第十章', '第二章', '第七章', '第一章', '第三章', '第二十一章', '第一百零二章'];
    expect(buildTree(listing(names.map((n) => note(`${n}.md`))), []).root.map((e) => e.name))
      .toEqual(['第一章', '第二章', '第三章', '第七章', '第十章', '第二十一章', '第一百零二章']);
    expect(buildTree(listing(['第10章.md', '第2章.md', '第01章.md', '第1章.md', '附录10.md', '附录2.md'].map((p) => note(p))), []).root.map((e) => e.name))
      .toEqual(['第01章', '第1章', '第2章', '第10章', '附录2', '附录10']);
  });
  it('nests files under their folders and attaches the document identity', () => {
    const tree = buildTree(
      listing([note('章节/子目录/第二节.md'), note('章节/第一章.md'), note('资料.md')], ['章节', '章节/子目录']),
      [
        record('章节/第一章.md', 'doc_one'),
        record('章节/子目录/第二节.md', 'doc_two'),
        record('资料.md', 'doc_three'),
      ],
    );

    expect(tree.root.map((entry) => entry.name)).toEqual(['章节', '资料']);
    const chapter = tree.root[0];
    expect(chapter?.kind).toBe('folder');
    if (chapter?.kind !== 'folder') return;
    expect(chapter.children.map((entry) => entry.name)).toEqual(['子目录', '第一章']);
    expect(tree.root[1]).toMatchObject({ documentId: 'doc_three' });
  });

  it('shows a folder that holds nothing, because the author just created it', () => {
    const tree = buildTree(listing([], ['草稿']), []);
    expect(tree.root).toHaveLength(1);
    expect(tree.root[0]).toMatchObject({ kind: 'folder', name: '草稿', children: [] });
  });

  it('creates the ancestors a file needs even when the folder listing omits them', () => {
    const tree = buildTree(listing([note('a/b/c.md')], []), []);
    expect(flattenTree(tree.root).map((entry) => entry.path)).toEqual(['a', 'a/b', 'a/b/c.md']);
  });

  it('never invents an identity: an unregistered file stays openable after a scan', () => {
    const tree = buildTree(listing([note('外部建的.md')], []), []);
    expect(tree.root[0]).toMatchObject({ documentId: null });
  });

  it('does not borrow the identity of a trashed row with the same path', () => {
    // Trash frees the path for a new document, so a trashed row must not be joined
    // back onto whatever now sits there.
    const tree = buildTree(
      listing([note('a.md')], []),
      [record('a.md', 'doc_trashed', { trashed_at: '2026-09-20T09:00:00+00:00' })],
    );
    expect(tree.root[0]).toMatchObject({ documentId: null });
  });

  it('lists a registered document whose file has gone as orphaned, not as missing', () => {
    const tree = buildTree(
      listing([note('还在.md')], []),
      [record('还在.md', 'doc_kept'), record('被外部改名.md', 'doc_gone', { needs_reassociation: true })],
    );
    expect(tree.root.map((entry) => entry.path)).toEqual(['还在.md']);
    expect(tree.orphaned.map((document) => document.document_id)).toEqual(['doc_gone']);
  });

  it('orders by code point, deterministically for CJK names', () => {
    const tree = buildTree(listing([note('资料.md'), note('章.md')], []), []);
    // 章 is U+7AE0 and 资 is U+8D44, so code point puts 章 first. This is a
    // placeholder until the product chooses a Chinese collation.
    expect(tree.root.map((entry) => entry.name)).toEqual(['章', '资料']);
  });

  it('keeps folders before files regardless of name', () => {
    const tree = buildTree(listing([note('aaa.md')], ['zzz']), []);
    expect(tree.root.map((entry) => entry.kind)).toEqual(['folder', 'document']);
  });
});

describe('filterTree', () => {
  const tree = buildTree(
    listing([note('章节/第一章.md'), note('章节/第二章.md'), note('设定/人物.md')], ['章节', '设定']),
    [],
  );

  it('keeps the parent branch when a deeper file matches', () => {
    const filtered = filterTree(tree.root, '第二章');
    expect(filtered.map((entry) => entry.path)).toEqual(['章节']);
    const folder = filtered[0];
    expect(folder?.kind === 'folder' && folder.children.map((entry) => entry.path)).toEqual([
      '章节/第二章.md',
    ]);
  });

  it('matches on the whole path, so a folder name is enough to keep it', () => {
    expect(filterTree(tree.root, '设定').map((entry) => entry.path)).toEqual(['设定']);
  });

  it('returns the untouched tree for an empty or whitespace needle', () => {
    expect(filterTree(tree.root, '   ')).toBe(tree.root);
  });
});
