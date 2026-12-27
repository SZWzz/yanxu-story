/**
 * The document tree, built from the two listings the backend already answers.
 *
 * `GET /api/notes` is the disk truth (every markdown file and folder, including ones
 * created outside the app) and `GET /api/documents` is the identity truth. Neither
 * alone can render the tree: the first has no `document_id`, the second has no
 * folders. This module is the only place allowed to join them, and it is pure so the
 * join can be tested without a DOM.
 */

export interface NotesListing {
  notes: Array<{
    name: string;
    path: string;
    folder: string;
    modified: string;
    size: number;
    type: string;
    tags?: string[];
  }>;
  folders: string[];
}

export interface DocumentRecord {
  document_id: string;
  path: string;
  needs_reassociation: boolean;
  trashed_at: string | null;
}

export type TreeEntry = FolderEntry | DocumentEntry;

export interface FolderEntry {
  kind: 'folder';
  id: string;
  path: string;
  name: string;
  children: TreeEntry[];
}

export interface DocumentEntry {
  kind: 'document';
  id: string;
  path: string;
  name: string;
  /** Null for a file the registry has never seen; it opens after the next scan. */
  documentId: string | null;
  modified: string;
  size: number;
  type: string;
  tags: string[];
}

export interface DocumentTree {
  root: TreeEntry[];
  /**
   * Registered documents whose file is gone. They cannot sit in the tree — there is
   * no path to put them at — but they must not disappear from the workspace either:
   * an externally renamed file still has an identity, chapters and history.
   */
  orphaned: DocumentRecord[];
}

/** Locale-independent natural order, including common Chinese chapter numbers. */
export function naturalName(name: string): string[] {
  const normalized = name.replace(/^第([零〇一二两三四五六七八九十百千万]+)([章回节卷])/, (_all, raw: string, suffix: string) => {
    const digits: Record<string, number> = { 零: 0, 〇: 0, 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 };
    let total = 0, section = 0, digit = 0;
    if (!/[十百千万]/.test(raw)) return `第${[...raw].map((c) => digits[c]).join('')}${suffix}`;
    for (const char of raw) {
      if (char in digits) digit = digits[char];
      else if (char === '万') { total += (section + digit) * 10_000; section = 0; digit = 0; }
      else { section += (digit || 1) * ({ 十: 10, 百: 100, 千: 1000 }[char] ?? 0); digit = 0; }
    }
    return `第${total + section + digit}${suffix}`;
  });
  return normalized.match(/\d+|\D+/g) ?? [];
}

/** Compare two file/chapter names or paths using Chinese-numeral natural ordering. */
export function compareNaturalNames(leftName: string, rightName: string): number {
  const leftParts = leftName.split('/');
  const rightParts = rightName.split('/');
  for (let seg = 0; seg < Math.min(leftParts.length, rightParts.length); seg += 1) {
    if (leftParts[seg] === rightParts[seg]) continue;
    const a = naturalName(leftParts[seg]), b = naturalName(rightParts[seg]);
    for (let i = 0; i < Math.min(a.length, b.length); i += 1) {
      if (a[i] === b[i]) continue;
      if (/^\d+$/.test(a[i]) && /^\d+$/.test(b[i])) {
        const x = a[i].replace(/^0+/, '') || '0', y = b[i].replace(/^0+/, '') || '0';
        if (x.length !== y.length) return x.length - y.length;
        if (x !== y) return x < y ? -1 : 1;
      } else return a[i] < b[i] ? -1 : 1;
    }
    if (a.length !== b.length) return a.length - b.length;
    return leftParts[seg] < rightParts[seg] ? -1 : 1;
  }
  if (leftParts.length !== rightParts.length) return leftParts.length - rightParts.length;
  return leftName < rightName ? -1 : leftName > rightName ? 1 : 0;
}

function compareEntries(left: TreeEntry, right: TreeEntry): number {
  if (left.kind !== right.kind) return left.kind === 'folder' ? -1 : 1;
  const byName = compareNaturalNames(left.name, right.name);
  if (byName !== 0) return byName;
  return left.path < right.path ? -1 : left.path > right.path ? 1 : 0;
}

export function buildTree(listing: NotesListing, documents: DocumentRecord[]): DocumentTree {
  const identity = new Map<string, DocumentRecord>();
  for (const document of documents) {
    if (document.trashed_at) continue;
    identity.set(document.path, document);
  }

  // A folder is a node because the author can create one before putting anything in
  // it, and an ancestor of a file must exist even if the listing omitted it.
  const declared = new Set<string>(listing.folders);
  for (const note of listing.notes) {
    const parts = note.path.split('/');
    for (let index = 1; index < parts.length; index += 1) {
      declared.add(parts.slice(0, index).join('/'));
    }
  }

  const childrenOf = new Map<string, TreeEntry[]>();
  const addTo = (parent: string, entry: TreeEntry) => {
    const bucket = childrenOf.get(parent);
    if (bucket) bucket.push(entry);
    else childrenOf.set(parent, [entry]);
  };

  for (const path of declared) {
    addTo(parentPath(path), { kind: 'folder', id: `folder:${path}`, path, name: baseName(path), children: [] });
  }
  for (const note of listing.notes) {
    const record = identity.get(note.path);
    addTo(parentPath(note.path), {
      kind: 'document',
      id: `document:${note.path}`,
      path: note.path,
      name: note.name,
      documentId: record?.document_id ?? null,
      modified: note.modified,
      size: note.size,
      type: note.type,
      tags: note.tags ?? [],
    });
  }

  const attach = (parent: string): TreeEntry[] => {
    const entries = (childrenOf.get(parent) ?? []).slice().sort(compareEntries);
    for (const entry of entries) {
      if (entry.kind === 'folder') entry.children = attach(entry.path);
    }
    return entries;
  };

  return {
    root: attach(''),
    orphaned: documents.filter(
      (document) => document.needs_reassociation && !listing.notes.some((note) => note.path === document.path),
    ),
  };
}

export function flattenTree(entries: TreeEntry[]): TreeEntry[] {
  const out: TreeEntry[] = [];
  const walk = (list: TreeEntry[]) => {
    for (const entry of list) {
      out.push(entry);
      if (entry.kind === 'folder') walk(entry.children);
    }
  };
  walk(entries);
  return out;
}

/**
 * Substring filter over name and path. A folder survives when anything inside it
 * matches, so searching for a chapter does not leave its parent collapsed and empty.
 */
export function filterTree(entries: TreeEntry[], needle: string): TreeEntry[] {
  const query = needle.trim().toLowerCase();
  if (!query) return entries;
  const kept: TreeEntry[] = [];
  for (const entry of entries) {
    if (entry.kind === 'folder') {
      const children = filterTree(entry.children, needle);
      if (children.length || entry.name.toLowerCase().includes(query)) {
        kept.push({ ...entry, children });
      }
      continue;
    }
    if (entry.name.toLowerCase().includes(query) || entry.path.toLowerCase().includes(query)) {
      kept.push(entry);
    }
  }
  return kept;
}

function baseName(path: string): string {
  const parts = path.split('/');
  return parts[parts.length - 1] ?? path;
}

function parentPath(path: string): string {
  const parts = path.split('/');
  parts.pop();
  return parts.join('/');
}
