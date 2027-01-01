import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Folder, Plus, TextSquare, Trash, Undo } from 'iconoir-react';
import { AlertDialog, Button as HeroButton, Dropdown, Label, SearchField } from '@heroui/react';

import { filterTree, flattenTree, type TreeEntry } from '../../domain/tree';
import { parseSearchSnippet } from '../../domain/searchSnippet';
import { fetchDocumentVersion, readDocument, type ReplaceReport } from '../../services/documents';
import { useDocumentsStore } from '../../state/documents';
import { ReplaceDialog } from './ReplaceDialog';
import { ImportManuscriptDialog } from './ImportManuscriptDialog';
import { useTreeStore } from '../../state/tree';
import { cn } from '../../lib/utils';
import { ProjectTextField } from '../forms/ProjectTextField';

/**
 * The project document tree, wired to the real document APIs.
 *
 * Two rules shaped this file. Actions go through the store, which is the only place
 * that knows what the backend said — the tree never recomputes a delete's impact, it
 * renders the `impact` the 409 carried. And every pointer gesture has a keyboard
 * equivalent: drag-and-drop moves a node, and the same move is reachable from the row
 * menu, because a writer with a broken trackpad is still a writer.
 */

interface Props {
  projectId: string;
  onOpenDocument: (entry: { documentId: string; path: string }) => void;
  onNewChapter?: () => void;
}

let operationSequence = 0;
function nextOperation(prefix: string): string {
  operationSequence += 1;
  return `${prefix}-${Date.now().toString(36)}-${operationSequence}`;
}

/**
 * Which row a focused node belongs to, and how to find that row again later.
 *
 * Focus hand-back stores the *path*, not the element: a tree refresh replaces the node
 * the author started from, and calling `focus()` on a detached element does nothing at
 * all — no error, no focus, no way back into the tree with the keyboard.
 */
function rowByPath(path: string): HTMLElement | null {
  // Quoted attribute selector: paths hold slashes and CJK, and `CSS.escape` is not
  // guaranteed in every engine this runs under.
  return document.querySelector<HTMLElement>(`[role="tree"] [data-path=${JSON.stringify(path)}]`);
}

export function DocumentTree({ projectId, onOpenDocument, onNewChapter }: Props) {
  const status = useTreeStore((state) => state.status);
  const detail = useTreeStore((state) => state.detail);
  const tree = useTreeStore((state) => state.tree);
  const filter = useTreeStore((state) => state.filter);
  const expanded = useTreeStore((state) => state.expanded);
  const lastError = useTreeStore((state) => state.lastError);
  const imported = useTreeStore((state) => state.imported);
  const load = useTreeStore((state) => state.load);
  const setFilter = useTreeStore((state) => state.setFilter);
  const toggle = useTreeStore((state) => state.toggle);
  const select = useTreeStore((state) => state.select);
  const requestTrash = useTreeStore((state) => state.requestTrash);
  const rename = useTreeStore((state) => state.rename);
  const move = useTreeStore((state) => state.move);
  const addFolder = useTreeStore((state) => state.addFolder);
  const createNote = useTreeStore((state) => state.createNote);
  const runImport = useTreeStore((state) => state.runImport);
  // 2026-11-24 创作者缺失功能 3：跨全书替换。
  const [replaceOpen, setReplaceOpen] = useState(false);
  const [importDialogOpen, setImportDialogOpen] = useState(false);
  const [exportingArchive, setExportingArchive] = useState(false);
  const [archiveNotice, setArchiveNotice] = useState<string | null>(null);
  const search = useTreeStore((state) => state.search);
  const runSearch = useTreeStore((state) => state.runSearch);
  const clearSearch = useTreeStore((state) => state.clearSearch);

  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  /** 工具栏那个「＋」：Figma 016 要求它展开成菜单，而不是一颗写死“新建目录”的按钮。 */
  const [newMenuOpen, setNewMenuOpen] = useState(false);
  const importInput = useRef<HTMLInputElement>(null);
  const [dropTarget, setDropTarget] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const menuOpener = useRef<string | null>(null);

  useEffect(() => {
    const current = useTreeStore.getState();
    // Leaving a project behind must empty the panel first: its paths mean nothing in
    // the next one, and a selection carried across would open the wrong document.
    if (current.projectId && current.projectId !== projectId) {
      useTreeStore.getState().forget(current.projectId);
    } else if (
      current.projectId === projectId
      && (current.status === 'loading' || (current.status === 'ready' && current.tree))
    ) {
      // Closing the dock unmounts this view, but the project tree stays in its store.
      // Reopening it with a ready (or still-loading) tree must not start another full
      // disk scan that can queue ahead of the document the author is about to open.
      // The visible Refresh action still calls `load` when they want to rescan.
      return;
    }
    void load(projectId);
  }, [projectId, load]);

  // `filterTree` and `flattenTree` are derived here, not in a zustand selector:
  // a selector that returns a new array on every call re-renders forever.
  const nested = useMemo(() => filterTree(tree?.root ?? [], filter), [tree, filter]);
  // Only the rows a reader can see: a collapsed folder's children have no element to
  // move focus to, and walking them made ArrowDown look dead. A matching search term
  // expands its branch, which is why `filter` also opens folders.
  const rows = useMemo(() => walkVisible(nested, expanded, Boolean(filter.trim())), [nested, expanded, filter]);
  const allEntries = useMemo(() => flattenTree(tree?.root ?? []), [tree]);
  const folderPaths = useMemo(
    () => ['', ...allEntries.filter((row) => row.kind === 'folder').map((row) => row.path)],
    [allEntries],
  );

  useEffect(() => {
    if (menuFor) {
      const frame = window.requestAnimationFrame(() => {
        document
          .querySelector('[role="menu"]')
          ?.querySelector<HTMLElement>('[role="menuitem"]')
          ?.focus();
      });
      return () => window.cancelAnimationFrame(frame);
    }
    if (!menuFor) {
      // Let HeroUI close its overlay first, then return to the tree item. Rename keeps
      // focus in its auto-focused field, which is also inside the original row.
      const path = menuOpener.current;
      menuOpener.current = null;
      const active = document.activeElement;
      const renameField = active instanceof HTMLElement && active.getAttribute('aria-label') === '新的名称';
      if (path && !renameField) rowByPath(path)?.focus();
      return;
    }
  }, [menuFor]);

  function focusRow(path: string) {
    // Quoted attribute selector: paths hold slashes and CJK, and `CSS.escape` is not
    // guaranteed in every engine this runs under.
    listRef.current?.querySelector<HTMLElement>(`[data-path=${JSON.stringify(path)}]`)?.focus();
  }

  function openPath(path: string, line?: number) {
    const walk = (entries: TreeEntry[]): TreeEntry | null => {
      for (const entry of entries) {
        if (entry.path === path) return entry;
        if (entry.kind === 'folder') {
          const nested = walk(entry.children);
          if (nested) return nested;
        }
      }
      return null;
    };
    const entry = walk(tree?.root ?? []);
    if (!entry) return Promise.resolve();
    const opened = open(entry);
    if (line !== undefined && entry.kind === 'document' && entry.documentId) {
      useDocumentsStore.getState().requestEditorSelection(
        entry.documentId,
        { start: 0, end: 0, line },
        Date.now(),
      );
    }
    return opened;
  }

  async function open(entry: TreeEntry) {
    if (entry.kind !== 'document' || !entry.documentId) return;
    select(entry.path);
    onOpenDocument({ documentId: entry.documentId, path: entry.path });
  }

  async function onKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const active = document.activeElement as HTMLElement | null;
    // Dropdown owns the menu's Arrow/Home/End keys. React portals still bubble through
    // this tree in React, so don't interpret those keys as tree navigation as well.
    if (active?.closest('[role="menu"]')) return;
    const path = active?.dataset.path ?? null;
    const index = path ? rows.findIndex((row) => row.path === path) : -1;
    const entry = index >= 0 ? rows[index] : null;
    const key = event.key;

    if (key === 'ArrowDown' || key === 'ArrowUp') {
      if (!rows.length) return;
      event.preventDefault();
      const step = key === 'ArrowDown' ? 1 : -1;
      const from = index < 0 ? 0 : index;
      focusRow(rows[Math.max(0, Math.min(rows.length - 1, from + step))].path);
      return;
    }
    if (!entry) return;

    if (key === 'ArrowRight' && entry.kind === 'folder') {
      event.preventDefault();
      if (!expanded.includes(entry.id)) toggle(entry.id);
      else focusRow(entry.children[0]?.path ?? entry.path);
      return;
    }
    if (key === 'ArrowLeft' && entry.kind === 'folder' && expanded.includes(entry.id)) {
      event.preventDefault();
      toggle(entry.id);
      return;
    }
    if (key === 'Enter') {
      event.preventDefault();
      await open(entry);
      return;
    }
    if (key === 'F2') {
      event.preventDefault();
      setRenaming(entry.path);
      return;
    }
    if (key === 'Delete' || key === 'Backspace') {
      event.preventDefault();
      await requestTrash(entry.path, nextOperation('trash'));
      return;
    }
    if (key === 'ContextMenu' || key === ' ') {
      event.preventDefault();
      const opening = menuFor !== entry.path;
      if (opening) menuOpener.current = entry.path;
      setMenuFor(opening ? entry.path : null);
    }
  }

  /**
   * 新建文稿（Figma 016）：算一个没被占用的名字 → 真的建出来 → **立刻进入重命名态**，
   * 复用树里已有的那个输入框。设计里那句“不落一个「未命名文稿.md」再让作者去找”，
   * 说的就是最后这一步：建完必须把光标放进名字里。
   */
  function expandAncestors(folderPrefix: string) {
    const clean = folderPrefix.replace(/\/+$/, '');
    if (!clean) return;
    const parts = clean.split('/');
    const expand = useTreeStore.getState().expand;
    for (let i = 1; i <= parts.length; i += 1) {
      expand(`folder:${parts.slice(0, i).join('/')}`);
    }
  }

  async function addNote() {
    setNewMenuOpen(false);
    const target = selectedFolder(allEntries, useTreeStore.getState().selectedPath);
    const path = nextNotePath(allEntries, target);
    const created = await createNote(path, `# ${baseName(path).replace(/\.md$/i, '')}

`);
    if (!created) return;
    expandAncestors(target);
    window.dispatchEvent(new Event('storyide:word-count-changed'));
    setRenaming(path);
  }

  async function handleAddFolder() {
    setNewMenuOpen(false);
    const target = selectedFolder(allEntries, useTreeStore.getState().selectedPath);
    const path = `${target}${nextFolderName(allEntries, target)}`;
    const created = await addFolder(path);
    if (!created) return;
    expandAncestors(target);
    setRenaming(path);
  }

  function commitRename(from: string, name: string) {
    setRenaming(null);
    const trimmed = name.trim();
    if (!trimmed || trimmed === baseName(from)) return;
    void rename(from, `${parentOf(from)}${withSuffix(from, trimmed)}`, nextOperation('rename'));
  }

  const hasDocuments = allEntries.some(entry => entry.kind === 'document' && entry.documentId);

  return (
    <div className="flex min-h-0 w-full min-w-0 flex-1 flex-col gap-1 overflow-y-auto text-ui text-ink">
      <div className="flex shrink-0 flex-col gap-1 px-1">
        <div className="flex min-w-0 items-center gap-1">
          <SearchField
            value={filter}
            onChange={(value) => {
              setFilter(value);
              if (!value.trim()) clearSearch();
            }}
            onSubmit={() => void runSearch(filter)}
            className="min-w-0 flex-1"
          >
            <Label className="sr-only">按名称查找文件</Label>
            <SearchField.Group className="flex h-8 min-w-0 items-center gap-2 rounded-control bg-field px-2.5 text-ink-3 focus-within:ring-2 focus-within:ring-accent">
              <SearchField.SearchIcon aria-hidden="true" className="size-3.5 shrink-0" />
              <SearchField.Input
                id="tree-search"
                aria-describedby="tree-search-hint"
                placeholder="查找"
                className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3 [&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
              />
              {filter ? (
                <SearchField.ClearButton
                  aria-label="清空搜索"
                  className="inline-flex size-5 shrink-0 items-center justify-center rounded-chip p-0 text-ink-3 hover:bg-hover hover:text-ink"
                />
              ) : null}
            </SearchField.Group>
          </SearchField>
          <Dropdown isOpen={newMenuOpen} onOpenChange={setNewMenuOpen}>
            <HeroButton
              size="sm"
              variant="tertiary"
              className="h-8! w-8! rounded-control! bg-field p-0! text-ink-2 shadow-none hover:bg-hover"
              aria-label="新建文稿或目录"
            >
              <Plus aria-hidden="true" className="size-4" />
            </HeroButton>
            <Dropdown.Popover className="w-40 rounded-control border border-line bg-surface p-1 shadow-overlay">
              <Dropdown.Menu
                aria-label="新建文稿或目录"
                onAction={(key) => {
                  switch (String(key)) {
                    case 'chapter':
                      setNewMenuOpen(false);
                      onNewChapter?.();
                      break;
                    case 'note':
                      void addNote();
                      break;
                    case 'folder':
                      void handleAddFolder();
                      break;
                    case 'import':
                      setNewMenuOpen(false);
                      setImportDialogOpen(true);
                      break;
                  }
                }}
              >
                {onNewChapter && <Dropdown.Item id="chapter" textValue="新建章节"><Label>新建章节</Label></Dropdown.Item>}
                <Dropdown.Item id="note" textValue="新建文稿"><Label>新建文稿</Label></Dropdown.Item>
                <Dropdown.Item id="folder" textValue="新建目录"><Label>新建目录</Label></Dropdown.Item>
                <Dropdown.Item id="import" textValue="导入文件…"><Label>导入文件…</Label></Dropdown.Item>
              </Dropdown.Menu>
            </Dropdown.Popover>
          </Dropdown>
          <HeroButton
            size="sm"
            variant="tertiary"
            className="h-8! shrink-0 rounded-control! bg-field px-2.5! text-ui text-ink-2 shadow-none hover:bg-hover"
            onPress={() => void load(projectId)}
          >
            刷新
          </HeroButton>
        </div>
        <input
          ref={importInput}
          type="file"
          accept=".md,text/markdown"
          multiple
          aria-label="导入 Markdown 文件"
          className="hidden"
          onChange={async (event) => {
            const files = [...(event.target.files ?? [])];
            const items = await Promise.all(
              files.map(async (file) => ({
                path: file.webkitRelativePath || file.name,
                content: await file.text(),
              })),
            );
            if (items.length) void runImport(projectId, nextOperation('import'), items);
            event.target.value = '';
          }}
        />
        {hasDocuments && <div className="flex items-center">
          <HeroButton
            size="sm"
            variant="tertiary"
            className="h-7! rounded-control! bg-field px-3! text-ui text-ink-2 shadow-none hover:bg-hover"
            isDisabled={exportingArchive}
            onPress={() => {
              setExportingArchive(true);
              setArchiveNotice(null);
              const url = `/api/archive?project_id=${encodeURIComponent(projectId)}`;
              void fetch(url, { credentials: 'same-origin' })
                .then(async (res) => {
                  if (!res.ok) {
                    const body = await res.json().catch(() => null);
                    const detail = (body as { detail?: string } | null)?.detail || `HTTP ${res.status}`;
                    setArchiveNotice(`导出失败：${authorErrorDetail(detail)}`);
                    return;
                  }
                  const blob = await res.blob();
                  const href = URL.createObjectURL(blob);
                  const link = document.createElement('a');
                  link.href = href;
                  link.download = `${projectId}.zip`;
                  link.click();
                  window.setTimeout(() => URL.revokeObjectURL(href), 0);
                })
                .catch(() => {
                  setArchiveNotice('网络不可用，无法导出压缩包。');
                })
                .finally(() => setExportingArchive(false));
            }}
          >
            {exportingArchive ? '正在打包…' : '导出全部'}
          </HeroButton>
          <span className="ml-1 inline-flex" title="全书查找替换（先预览再确认）">
            <HeroButton
              size="sm"
              variant="tertiary"
              className="h-7! rounded-control! bg-field px-2.5! text-ui text-ink-2 shadow-none hover:bg-hover"
              onPress={() => setReplaceOpen(true)}
            >
              全书替换
            </HeroButton>
          </span>
        </div>}
      </div>

      {archiveNotice ? (
        <p role="alert" className="mx-1 rounded-chip bg-red-tint px-2 py-1 text-meta text-red">
          {archiveNotice}
        </p>
      ) : null}

      {importDialogOpen ? (
        <ImportManuscriptDialog
          projectId={projectId}
          onClose={() => setImportDialogOpen(false)}
          onImported={({ created, registeredChapters }) => {
            setImportDialogOpen(false);
            setArchiveNotice(null);
            void load(projectId);
            window.dispatchEvent(new Event('storyide:word-count-changed'));
            if (registeredChapters > 0) {
              window.dispatchEvent(new Event('storyide:chapters-changed'));
            }
            void created;
          }}
        />
      ) : null}

      {replaceOpen ? (
        <ReplaceDialog
          projectId={projectId}
          onClose={() => setReplaceOpen(false)}
          onReplaced={(report: ReplaceReport) => {
            const matchedPaths = new Set(report.files.map((file) => file.path));
            const matchedIds = new Set(report.files.map((file) => file.document_id).filter(Boolean));
            const open = useDocumentsStore.getState().openDocuments.filter(
              (doc) => (!doc.projectId || doc.projectId === projectId)
                && (matchedPaths.has(doc.path) || matchedIds.has(doc.documentId)),
            );
            for (const doc of open) {
              if (!doc.dirty) {
                void readDocument(projectId, doc.documentId).then((res) => {
                  if (res.kind !== 'ok') return;
                  useDocumentsStore.getState().applyServerVersion(
                    doc.documentId,
                    res.content,
                    res.fingerprint,
                    doc.baseFingerprint,
                  );
                });
              } else {
                void Promise.all([
                  fetchDocumentVersion(projectId, doc.documentId),
                  readDocument(projectId, doc.documentId),
                ]).then(([ver, res]) => {
                  if (ver.kind !== 'ok' || res.kind !== 'ok' || !ver.fingerprint) return;
                  useDocumentsStore.getState().noteRemoteVersion(doc.documentId, {
                    content: res.content,
                    fingerprint: ver.fingerprint,
                  });
                });
              }
            }
            if (report.status !== 'partial') setReplaceOpen(false);
          }}
        />
      ) : null}

      <p id="tree-search-hint" className={filter ? 'px-1 text-meta text-ink-3' : 'sr-only'}>
        {filter.trim().length === 1
          ? '全文搜索至少输入 2 个字符（文件名可直接筛选）。'
          : '查找文件名；按回车检索正文。'}
      </p>

      {search.status !== 'idle' ? (
        <section aria-label="全文匹配" className="mx-1 rounded-chip border border-line px-2 py-1 text-ui">
          {search.status === 'loading' ? <p className="text-ink-3">正在搜索全文…</p> : null}
          {search.status === 'failed' ? <p className="text-red">全文检索失败：{authorErrorDetail(search.detail)}</p> : null}
          {search.status === 'ready' && !search.hits.length ? <p className="text-ink-3">没有匹配到「{search.query}」</p> : null}
          {search.hits.map((hit, index) => {
            const segments = parseSearchSnippet(hit.context, hit.plainSnippet, hit.highlights);
            return (
              <HeroButton
                key={`${hit.path}:${hit.line}:${index}`}
                type="button"
                size="sm"
                variant="ghost"
                className="flex! h-auto! w-full! justify-start! overflow-hidden! rounded-chip! px-0! py-1! text-left! text-ui! font-normal! hover:bg-hover-2"
                onPress={() => void openPath(hit.path, hit.line)}
              >
                <span className="min-w-0 break-words">
                  {hit.path} 第 {hit.line} 行：
                  {segments.map((segment, segIndex) =>
                    segment.highlighted ? (
                      <span
                        key={segIndex}
                        className="rounded-chip bg-accent-tint px-0.5 font-medium text-accent-ink"
                      >
                        {segment.text}
                      </span>
                    ) : (
                      <span key={segIndex}>{segment.text}</span>
                    ),
                  )}
                </span>
              </HeroButton>
            );
          })}
        </section>
      ) : null}

      {lastError ? (
        <p role="status" className="mx-1 rounded-chip border border-red/40 bg-red/10 px-2 py-1 text-ui text-red">
          {lastError}
        </p>
      ) : null}

      {imported.length ? (
        <ul
          aria-label="导入结果"
          className="mx-1 max-h-24 overflow-auto rounded-chip border border-line px-2 py-1 text-ui"
        >
          {imported.map((item) => (
            <li key={item.path} className="flex justify-between gap-2">
              <span className="truncate">{item.path}</span>
              <span className={item.status === 'imported' ? 'text-ink-2' : 'text-red'}>
                {IMPORT_LABELS[item.status] ?? item.status}
                {item.error_code ? `（${item.error_code}）` : ''}
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      <div
        ref={listRef}
        role="tree"
        aria-label="项目文件"
        aria-multiselectable="false"
        onKeyDown={(event) => void onKeyDown(event)}
        onDragOver={(event) => {
          event.preventDefault();
          setDropTarget('');
        }}
        onDragLeave={(event) => {
          if (event.currentTarget === event.target) setDropTarget(null);
        }}
        onDrop={(event) => {
          event.preventDefault();
          setDropTarget(null);
          const source = event.dataTransfer.getData('text/plain');
          if (source && parentOf(source) !== '') void move(source, '', nextOperation('move'));
        }}
        className={cn(
          'min-h-0 flex-1 overflow-auto outline-none',
          dropTarget === '' && 'ring-1 ring-inset ring-accent',
        )}
      >
        {status === 'loading' && !tree ? <p className="px-2 py-1 text-ink-3">读取文件…</p> : null}
        {status === 'failed' ? <p className="px-2 py-1 text-red">文件列表读取失败：{authorErrorDetail(detail)}</p> : null}
        {status === 'unauthorized' ? <p className="px-2 py-1 text-ink-3">需要登录后才能查看项目文件。</p> : null}
        {tree && !rows.length ? (
          <p className="px-2 py-1 text-ink-3">{filter ? '没有匹配的文件' : '还没有文件'}</p>
        ) : null}
        {nested.map((entry) => (
          <Row
            key={entry.id}
            entry={entry}
            depth={0}
            expanded={expanded}
            menuFor={menuFor}
            renaming={renaming}
            dropTarget={dropTarget}
            onToggle={toggle}
            onOpen={open}
            onSelect={select}
            onMenu={(path) => {
              const opening = menuFor !== path;
              if (opening) menuOpener.current = path;
              setMenuFor(opening ? path : null);
            }}
            onMenuOpenChange={(path, open) => {
              if (open) menuOpener.current = path;
              setMenuFor((current) => (open ? path : current === path ? null : current));
            }}
            onStartRename={(path) => {
              setMenuFor(null);
              setRenaming(path);
            }}
            onCommitRename={commitRename}
            onCancelRename={() => setRenaming(null)}
            onTrash={(path) => void requestTrash(path, nextOperation('trash'))}
            onMoveTo={(source, folder) => void move(source, folder, nextOperation('move'))}
            onDropTarget={setDropTarget}
            moveTargets={folderPaths}
          />
        ))}
      </div>

      {tree?.orphaned.length ? (
        <p className="mx-1 rounded-chip border border-orange/40 bg-orange/10 px-2 py-1 text-ui text-orange">
          {tree.orphaned.length} 份文档的文件已不在原路径（可能在外部被改名），其身份与历史仍保留。
        </p>
      ) : null}

      <DeleteDialog />
      <TrashPanel />
    </div>
  );
}

interface RowProps {
  entry: TreeEntry;
  depth: number;
  expanded: string[];
  menuFor: string | null;
  renaming: string | null;
  dropTarget: string | null;
  onToggle: (id: string) => void;
  onOpen: (entry: TreeEntry) => Promise<void> | void;
  onSelect: (path: string | null) => void;
  onMenu: (path: string) => void;
  onMenuOpenChange: (path: string, open: boolean) => void;
  onStartRename: (path: string) => void;
  onCommitRename: (from: string, name: string) => void;
  onCancelRename: () => void;
  onTrash: (path: string) => void;
  onMoveTo: (source: string, folder: string) => void;
  onDropTarget: (path: string | null) => void;
  /** Every folder the tree can drop into, root included. */
  moveTargets: string[];
}

function Row(props: RowProps) {
  const { entry, depth } = props;
  const isFolder = entry.kind === 'folder';
  const isOpen = isFolder && props.expanded.includes(entry.id);
  // Keep selection updates local to the old and new rows. Subscribing in the parent
  // passed a new selectedPath prop through every row, rebuilding the 1,000-item tree
  // on each document open before the editor could switch to the requested document.
  const selected = useTreeStore((state) => state.selectedPath === entry.path);
  const hasSelection = useTreeStore((state) => state.selectedPath !== null);
  const menuOpen = props.menuFor === entry.path;
  const isRenaming = props.renaming === entry.path;
  const [draft, setDraft] = useState(entry.name);
  useEffect(() => {
    if (isRenaming) setDraft(entry.name);
  }, [isRenaming, entry.name]);
  const unregistered = entry.kind === 'document' && !entry.documentId;

  return (
    <div role={isFolder ? 'group' : undefined}>
      <div
        role="treeitem"
        aria-level={depth + 1}
        aria-expanded={isFolder ? isOpen : undefined}
        aria-selected={selected}
        data-path={entry.path}
        tabIndex={selected || (!hasSelection && depth === 0) ? 0 : -1}
        draggable={!isFolder}
        onDragStart={(event) => event.dataTransfer.setData('text/plain', entry.path)}
        onDragOver={(event) => {
          if (!isFolder) return;
          event.preventDefault();
          event.stopPropagation();
          props.onDropTarget(entry.path);
        }}
        onDragLeave={() => props.onDropTarget(null)}
        onDrop={(event) => {
          event.preventDefault();
          event.stopPropagation();
          props.onDropTarget(null);
          const source = event.dataTransfer.getData('text/plain');
          if (source && parentOf(source) !== `${entry.path}/`) props.onMoveTo(source, entry.path);
        }}
        onClick={() => {
          props.onSelect(entry.path);
          if (isFolder) props.onToggle(entry.id);
          else void props.onOpen(entry);
        }}
        onContextMenu={(event) => {
          event.preventDefault();
          props.onMenu(entry.path);
        }}
        className={cn(
          // 选中态的一个语法（规范 §5.1）：surface 底 ＋ 2px accent 左竖条 ＋ 500 字重。
          // 原来用 accent-tint 铺底 —— 那是"作者的话"和"类型徽标"的用法。
          'document-tree-row flex h-8 items-center gap-2 rounded-control border-l-2 border-transparent px-1.5 hover:bg-hover-2 focus-visible:ring-1 focus-visible:ring-accent',
          selected && 'border-accent bg-surface font-medium',
          props.dropTarget === entry.path && 'ring-1 ring-accent',
          unregistered && 'text-ink-3',
        )}
        style={{ paddingLeft: `${depth * 12 + 4}px` }}
      >
        {isFolder ? (
          <ArrowRight aria-hidden="true" className={cn('size-3 shrink-0 transition-transform', isOpen && 'rotate-90')} />
        ) : (
          <span aria-hidden="true" className="w-3 shrink-0" />
        )}
        {isFolder ? (
          <Folder aria-hidden="true" className="size-3.5 shrink-0 text-accent" />
        ) : (
          <TextSquare aria-hidden="true" className="size-3.5 shrink-0 text-ink-3" />
        )}
        {props.renaming === entry.path ? (
          <div className="min-w-0 flex-1" onClick={(event) => event.stopPropagation()}>
            <ProjectTextField
              autoFocus
              ariaLabel="新的名称"
              label="新的名称"
              value={draft}
              onChange={setDraft}
              onKeyDown={(event) => {
                event.stopPropagation();
                if (event.key === 'Enter') props.onCommitRename(entry.path, draft);
                if (event.key === 'Escape') props.onCancelRename();
              }}
              onBlur={() => props.onCommitRename(entry.path, draft)}
              labelClassName="sr-only"
              className="min-w-0 flex-1"
              inputClassName="h-7! rounded-chip! border border-accent! bg-canvas! px-1! text-ui!"
            />
          </div>
        ) : (
          <span className="min-w-0 flex-1 truncate" title={entry.path}>
            {entry.name}
            {unregistered ? '（未登记）' : ''}
          </span>
        )}
        <span className="document-row-actions shrink-0" data-menu-open={menuOpen} onClick={(event) => event.stopPropagation()}>
          {menuOpen ? (
            <Dropdown
              isOpen
              onOpenChange={(open) => props.onMenuOpenChange(entry.path, open)}
            >
              <HeroButton
                size="sm"
                variant="ghost"
                aria-label={`${entry.name} 的操作菜单`}
                className="size-5! min-w-0! shrink-0 rounded-chip! p-0! text-ink-3 hover:bg-hover-2 hover:text-ink"
              >
                ⋯
              </HeroButton>
              <Dropdown.Popover className="max-h-72 min-w-40 overflow-auto rounded-control border border-line bg-surface p-1 shadow-overlay">
                <Dropdown.Menu
                  aria-label={`${entry.name} 的操作`}
                  onAction={(key) => {
                    const action = String(key);
                    if (action === 'open') void props.onOpen(entry);
                    else if (action === 'rename') {
                      setDraft(entry.name);
                      props.onStartRename(entry.path);
                    } else if (action === 'trash') props.onTrash(entry.path);
                    else if (action.startsWith('move:')) props.onMoveTo(entry.path, action.slice(5));
                  }}
                >
                  {entry.kind === 'document' ? (
                    <Dropdown.Item id="open" textValue="打开"><Label>打开</Label></Dropdown.Item>
                  ) : null}
                  <Dropdown.Item id="rename" textValue="重命名"><Label>重命名</Label></Dropdown.Item>
                  {/* Keep every move reachable from the menu; drag-and-drop is an equivalent
                      gesture, not the only way to organize a file. */}
                  {props.moveTargets
                    .filter((folder) => folder !== parentOf(entry.path).replace(/\/$/, ''))
                    .map((folder) => (
                      <Dropdown.Item
                        key={folder || 'root'}
                        id={`move:${folder}`}
                        textValue={folder ? `移入 ${folder}` : '移入根目录'}
                      >
                        <Label>{folder ? `移入 ${folder}` : '移入根目录'}</Label>
                      </Dropdown.Item>
                    ))}
                  <Dropdown.Item id="trash" textValue="移入回收区" variant="danger">
                    <Label>移入回收区</Label>
                  </Dropdown.Item>
                </Dropdown.Menu>
              </Dropdown.Popover>
            </Dropdown>
          ) : (
            <HeroButton
              size="sm"
              variant="ghost"
              aria-label={`${entry.name} 的操作菜单`}
              aria-haspopup="menu"
              aria-expanded={false}
              onPress={() => props.onMenu(entry.path)}
              onKeyDown={(event) => {
                if (event.key !== 'ArrowDown') return;
                event.preventDefault();
                event.stopPropagation();
                props.onMenu(entry.path);
              }}
              className="size-5! min-w-0! shrink-0 rounded-chip! p-0! text-ink-3 hover:bg-hover-2 hover:text-ink"
            >
              ⋯
            </HeroButton>
          )}
        </span>
      </div>

      {isFolder && isOpen
        ? entry.children.map((child) => <Row key={child.id} {...props} entry={child} depth={depth + 1} />)
        : null}
    </div>
  );
}

/** Shows the impact the backend reported. It never counts anything itself, so the
 * dialog and the service cannot disagree about what a delete covers. */
function DeleteDialog() {
  const confirmation = useTreeStore((state) => state.confirmation);
  const confirmTrash = useTreeStore((state) => state.confirmTrash);
  const dismiss = useTreeStore((state) => state.dismissConfirmation);
  const [pending, setPending] = useState(false);
  const opener = useRef<string | null>(null);
  const confirmationPath = confirmation?.path;

  useEffect(() => {
    if (confirmationPath !== undefined) {
      opener.current ??= confirmationPath;
    } else if (opener.current !== null) {
      const path = opener.current;
      opener.current = null;
      // React Aria restores focus to its trigger when one exists. This dialog is opened
      // by a tree action whose row may have been replaced by the backend refresh, so use
      // the path to hand focus back after the alert dialog's close lifecycle completes.
      if (path) {
        const deadline = performance.now() + 1_000;
        const restoreAfterClose = () => {
          const dialog = document.querySelector<HTMLElement>('[aria-labelledby="delete-dialog-title"]');
          const style = dialog ? window.getComputedStyle(dialog) : null;
          const stillVisible = Boolean(
            dialog?.isConnected &&
            dialog.getClientRects().length > 0 &&
            style?.display !== 'none' &&
            style?.visibility !== 'hidden',
          );
          if (stillVisible && performance.now() < deadline) {
            window.requestAnimationFrame(restoreAfterClose);
            return;
          }
          rowByPath(path)?.focus({ preventScroll: true });
        };
        window.requestAnimationFrame(restoreAfterClose);
      }
    }
  }, [confirmationPath]);

  return (
    <AlertDialog.Backdrop
        isOpen={Boolean(confirmation)}
        onOpenChange={(isOpen) => {
          if (!isOpen) dismiss();
        }}
        isDismissable={false}
        isKeyboardDismissDisabled={false}
        className="fixed inset-0 z-50 grid place-content-center bg-canvas/85 p-4"
    >
        <AlertDialog.Container>
          <AlertDialog.Dialog
            aria-labelledby="delete-dialog-title"
            className="w-[min(420px,90vw)] rounded-control border border-line bg-surface p-3 shadow-lg"
          >
            <AlertDialog.Header>
              <AlertDialog.Heading id="delete-dialog-title" className="text-title font-semibold">
                移入回收区？
              </AlertDialog.Heading>
            </AlertDialog.Header>
            <AlertDialog.Body>
              <p className="mt-1 text-ui text-ink-2">
                {confirmation ? <code>{confirmation.path}</code> : null}
                {confirmation?.impact ? (
                  <>
                    {' '}
                    里还有 <strong>{confirmation.impact.documents}</strong> 份文档、
                    <strong>{confirmation.impact.chapters}</strong> 个章节条目、
                    <strong>{confirmation.impact.entries}</strong> 个项目。
                  </>
                ) : null}
              </p>
              <p className="mt-1 text-ui text-ink-3">
                文稿将移入本项目的回收区，可随时恢复。章节历史和修改记录都会保留。
              </p>
            </AlertDialog.Body>
            <AlertDialog.Footer className="mt-3 flex justify-end gap-2">
              <HeroButton size="sm" variant="secondary" onPress={dismiss}>
                取消
              </HeroButton>
              <HeroButton
                size="sm"
                variant="danger"
                isDisabled={pending}
                onPress={() => {
                  setPending(true);
                  void confirmTrash().finally(() => setPending(false));
                }}
              >
                确认移入回收区
              </HeroButton>
            </AlertDialog.Footer>
          </AlertDialog.Dialog>
        </AlertDialog.Container>
    </AlertDialog.Backdrop>
  );
}

function TrashPanel() {
  const trash = useTreeStore((state) => state.trash);
  const restore = useTreeStore((state) => state.restore);
  const [open, setOpen] = useState(false);
  if (!trash.length) return null;
  return (
    <div className="border-t border-line px-1 py-1">
      <HeroButton
        variant="ghost"
        aria-expanded={open}
        onPress={() => setOpen((value) => !value)}
        className="flex! w-full! items-center! justify-start! gap-1! px-0! text-ui! text-ink-2!"
      >
        <Trash aria-hidden="true" className="size-3.5" />
        回收区（{trash.length}）
      </HeroButton>
      {open ? (
        <ul className="mt-1 max-h-32 space-y-1 overflow-auto">
          {trash.map((entry) => (
            <li key={entry.trash_id} className="flex items-center gap-1 text-ui">
              <span className="min-w-0 flex-1 truncate" title={entry.path}>
                {entry.path}
                {entry.kind === 'folder' ? `（${entry.trashed_documents} 份文档）` : ''}
              </span>
              {entry.available ? (
                <HeroButton size="sm" variant="tertiary" onPress={() => void restore(entry.trash_id, nextOperation('restore'))}>
                  <Undo aria-hidden="true" className="size-3.5" />
                  恢复
                </HeroButton>
              ) : (
                <span className="text-ink-3">内容已不在本机</span>
              )}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}


/** Renaming `第一章.md` to `第一章` is the same file with a typo, and the tree only
 * lists `.md`: keep the extension the original had. */
function withSuffix(from: string, name: string): string {
  const suffix = suffixOf(from);
  return suffix && !name.toLowerCase().endsWith(suffix) ? `${name}${suffix}` : name;
}

function suffixOf(path: string): string {
  const dot = path.lastIndexOf('.');
  return dot > path.lastIndexOf('/') ? path.slice(dot) : '';
}

function walkVisible(entries: TreeEntry[], expanded: string[], forceOpen: boolean): TreeEntry[] {
  const out: TreeEntry[] = [];
  const walk = (list: TreeEntry[]) => {
    for (const entry of list) {
      out.push(entry);
      if (entry.kind === 'folder' && (forceOpen || expanded.includes(entry.id))) walk(entry.children);
    }
  };
  walk(entries);
  return out;
}

/**
 * `新文件夹`, then `新文件夹 2`, skipping any name already in the tree. Counting documents
 * would collide the moment two folders are created with nothing open, and the backend
 * refuses a duplicate path — so the second click would look like a dead button.
 */
function nextFolderName(entries: TreeEntry[], folder = ''): string {
  const taken = new Set(
    entries
      .filter((row) => row.kind === 'folder' && parentOf(row.path) === folder)
      .map((row) => row.name),
  );
  if (!taken.has('新文件夹')) return '新文件夹';
  for (let index = 2; index < 1000; index += 1) {
    const candidate = `新文件夹 ${index}`;
    if (!taken.has(candidate)) return candidate;
  }
  return `新文件夹 ${Date.now()}`;
}

/** 新建时落在哪一层：选中的目录、选中文稿所在的那一层，否则项目根。 */
function selectedFolder(rows: TreeEntry[], selectedPath: string | null): string {
  if (!selectedPath) return '';
  const entry = rows.find((row) => row.path === selectedPath);
  if (entry?.kind === 'folder') return `${entry.path}/`;
  return parentOf(selectedPath);
}

/** `未命名文稿.md`，撞名就 `未命名文稿 2.md` —— 后端会拒同名，界面不能递一个必被拒的名字。 */
function nextNotePath(rows: TreeEntry[], folder: string): string {
  const taken = new Set(rows.map((row) => row.path));
  for (let index = 1; index < 1000; index += 1) {
    const name = index === 1 ? '未命名文稿.md' : `未命名文稿 ${index}.md`;
    const path = `${folder}${name}`;
    if (!taken.has(path)) return path;
  }
  return `${folder}未命名文稿 ${Date.now()}.md`;
}

function baseName(path: string): string {
  return path.split('/').pop() ?? path;
}

function parentOf(path: string): string {
  const parts = path.split('/');
  parts.pop();
  return parts.length ? `${parts.join('/')}/` : '';
}

const IMPORT_LABELS: Record<string, string> = {
  imported: '已导入',
  skipped: '已跳过',
  conflict: '同名冲突',
  rejected: '已拒绝',
};
