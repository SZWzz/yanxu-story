import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Folder, Plus, Search, TextSquare, Trash, Undo } from 'iconoir-react';

import { filterTree, type TreeEntry } from '../../domain/tree';
import { downloadText } from '../../services/documents';
import { useTreeStore } from '../../state/tree';
import { cn } from '../../lib/utils';
import { Button } from '../ui/Button';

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
function rowPathOf(node: Element | null): string | null {
  return node?.closest?.('[data-path]')?.getAttribute('data-path') ?? null;
}

function rowByPath(path: string): HTMLElement | null {
  // Quoted attribute selector: paths hold slashes and CJK, and `CSS.escape` is not
  // guaranteed in every engine this runs under.
  return document.querySelector<HTMLElement>(`[role="tree"] [data-path=${JSON.stringify(path)}]`);
}

export function DocumentTree({ projectId, onOpenDocument }: Props) {
  const status = useTreeStore((state) => state.status);
  const detail = useTreeStore((state) => state.detail);
  const tree = useTreeStore((state) => state.tree);
  const filter = useTreeStore((state) => state.filter);
  const expanded = useTreeStore((state) => state.expanded);
  const selectedPath = useTreeStore((state) => state.selectedPath);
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
  const runExport = useTreeStore((state) => state.runExport);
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
    const previous = useTreeStore.getState().projectId;
    // Leaving a project behind must empty the panel first: its paths mean nothing in
    // the next one, and a selection carried across would open the wrong document.
    if (previous && previous !== projectId) useTreeStore.getState().forget(previous);
    void load(projectId);
  }, [projectId, load]);

  // `filterTree` and `flattenTree` are derived here, not in a zustand selector:
  // a selector that returns a new array on every call re-renders forever.
  const nested = useMemo(() => filterTree(tree?.root ?? [], filter), [tree, filter]);
  // Only the rows a reader can see: a collapsed folder's children have no element to
  // move focus to, and walking them made ArrowDown look dead. A matching search term
  // expands its branch, which is why `filter` also opens folders.
  const rows = useMemo(() => walkVisible(nested, expanded, Boolean(filter.trim())), [nested, expanded, filter]);
  const folderPaths = useMemo(
    () => ['', ...rows.filter((row) => row.kind === 'folder').map((row) => row.path)],
    [rows],
  );

  useEffect(() => {
    if (!menuFor) {
      // Only hand focus back if nothing else claimed it: "重命名" closes this menu and
      // opens an autoFocus input in the same commit, and yanking focus out of that
      // input would put the keyboard author back on the row they came from.
      // The row is re-queried by path because a tree refresh replaces the node we
      // started from, and focusing a detached element is a silent no-op.
      const path = menuOpener.current;
      menuOpener.current = null;
      if (path && (document.activeElement === document.body || !document.activeElement)) {
        rowByPath(path)?.focus();
      }
      return;
    }
    menuOpener.current = rowPathOf(document.activeElement);
    listRef.current?.querySelector<HTMLElement>('[role="menu"] [role="menuitem"]')?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenuFor(null);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [menuFor]);

  function focusRow(path: string) {
    // Quoted attribute selector: paths hold slashes and CJK, and `CSS.escape` is not
    // guaranteed in every engine this runs under.
    listRef.current?.querySelector<HTMLElement>(`[data-path=${JSON.stringify(path)}]`)?.focus();
  }

  function openPath(path: string) {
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
    return entry ? open(entry) : Promise.resolve();
  }

  async function open(entry: TreeEntry) {
    if (entry.kind !== 'document' || !entry.documentId) return;
    select(entry.path);
    onOpenDocument({ documentId: entry.documentId, path: entry.path });
  }

  async function onKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const active = document.activeElement as HTMLElement | null;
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
      setMenuFor(menuFor === entry.path ? null : entry.path);
    }
  }

  /**
   * 新建文稿（Figma 016）：算一个没被占用的名字 → 真的建出来 → **立刻进入重命名态**，
   * 复用树里已有的那个输入框。设计里那句“不落一个「未命名文稿.md」再让作者去找”，
   * 说的就是最后这一步：建完必须把光标放进名字里。
   */
  async function addNote() {
    setNewMenuOpen(false);
    const target = selectedFolder(rows, selectedPath);
    const path = nextNotePath(rows, target);
    const created = await createNote(path, `# ${baseName(path).replace(/\.md$/i, '')}

`);
    if (!created) return;
    setRenaming(path);
  }

  function commitRename(from: string, name: string) {
    setRenaming(null);
    const trimmed = name.trim();
    if (!trimmed || trimmed === baseName(from)) return;
    void rename(from, `${parentOf(from)}${withSuffix(from, trimmed)}`, nextOperation('rename'));
  }

  const documentEntries = rows.filter((row) => row.kind === 'document' && row.documentId);

  return (
    <div className="flex min-h-0 w-full min-w-0 flex-1 flex-col gap-1 overflow-y-auto text-ui text-ink">
      <div className="flex shrink-0 flex-col gap-1 px-1">
        <div className="flex min-w-0 items-center gap-1">
          <label className="sr-only" htmlFor="tree-search">
            按名称查找文件
          </label>
          <label className="flex h-8 min-w-0 flex-1 items-center gap-1.5 rounded-control bg-field px-2.5 text-ink-3 focus-within:ring-2 focus-within:ring-accent">
            <Search aria-hidden="true" className="size-3.5 shrink-0" />
            <input
              id="tree-search"
              type="search"
              value={filter}
              onChange={(event) => {
                setFilter(event.target.value);
                if (!event.target.value.trim()) clearSearch();
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter') void runSearch(filter);
              }}
              aria-describedby="tree-search-hint"
              placeholder="查找文件"
              className="min-w-0 flex-1 bg-transparent text-ui text-ink outline-none placeholder:text-ink-3"
            />
          </label>
          <div className="relative shrink-0">
            <Button
              size="sm"
              variant="quiet"
              className="h-8! w-8! rounded-control! bg-field p-0! text-ink-2 shadow-none hover:bg-hover"
              aria-label="新建文稿或目录"
              aria-expanded={newMenuOpen}
              aria-haspopup="menu"
              onClick={() => setNewMenuOpen((open) => !open)}
            >
              <Plus aria-hidden="true" className="size-4" />
            </Button>
            {newMenuOpen ? (
              <div
                role="menu"
                aria-label="新建文稿或目录"
                className="absolute top-8 left-0 z-30 w-40 rounded-control border border-line bg-surface p-1 shadow-overlay"
              >
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => void addNote()}
                  className="flex h-7 w-full items-center rounded-control px-2 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
                >
                  新建文稿
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setNewMenuOpen(false);
                    void addFolder(nextFolderName(rows));
                  }}
                  className="flex h-7 w-full items-center rounded-control px-2 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
                >
                  新建目录
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setNewMenuOpen(false);
                    importInput.current?.click();
                  }}
                  className="flex h-7 w-full items-center rounded-control px-2 text-left text-ui text-ink-2 hover:bg-hover hover:text-ink"
                >
                  导入文件…
                </button>
              </div>
            ) : null}
          </div>
          <Button
            size="sm"
            variant="quiet"
            className="h-8! shrink-0 rounded-control! bg-field px-3! text-ui text-ink-2 shadow-none hover:bg-hover"
            title="重新读取磁盘上的文件与登记信息"
            onClick={() => void load(projectId)}
          >
            刷新
          </Button>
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
        <div className="flex items-center">
          <Button
            size="sm"
            variant="quiet"
            className="h-7! rounded-control! bg-field px-3! text-ui text-ink-2 shadow-none hover:bg-hover"
            disabled={!documentEntries.length}
            onClick={() => {
              void runExport({
                documentIds: documentEntries.map((row) => (row.kind === 'document' ? String(row.documentId) : '')),
              }).then((items) =>
                items.forEach((item) => {
                  if (item.content !== undefined) downloadText(String(item.path), item.content);
                }),
              );
            }}
          >
            导出全部
          </Button>
        </div>
      </div>

      <p id="tree-search-hint" className="px-1 text-meta text-ink-3">
        输入即时按名称筛选，回车向服务端查全文。
      </p>

      {search.status !== 'idle' ? (
        <section aria-label="全文匹配" className="mx-1 rounded-chip border border-line px-2 py-1 text-ui">
          {search.status === 'loading' ? <p className="text-ink-3">服务端检索中…</p> : null}
          {search.status === 'failed' ? <p className="text-red">全文检索失败：{search.detail}</p> : null}
          {search.status === 'ready' && !search.hits.length ? <p className="text-ink-3">没有匹配到「{search.query}」</p> : null}
          {search.hits.map((hit) => (
            <button
              key={`${hit.path}:${hit.line}`}
              type="button"
              className="block w-full truncate text-left hover:bg-hover-2"
              onClick={() => void openPath(hit.path)}
            >
              {hit.path} 第 {hit.line} 行：{hit.context}
            </button>
          ))}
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
        className="min-h-0 flex-1 overflow-auto outline-none"
      >
        {status === 'loading' && !tree ? <p className="px-2 py-1 text-ink-3">读取文件…</p> : null}
        {status === 'failed' ? <p className="px-2 py-1 text-red">文件列表读取失败：{detail}</p> : null}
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
            selectedPath={selectedPath}
            menuFor={menuFor}
            renaming={renaming}
            dropTarget={dropTarget}
            onToggle={toggle}
            onOpen={open}
            onSelect={select}
            onMenu={(path) => setMenuFor(menuFor === path ? null : path)}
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
  selectedPath: string | null;
  menuFor: string | null;
  renaming: string | null;
  dropTarget: string | null;
  onToggle: (id: string) => void;
  onOpen: (entry: TreeEntry) => Promise<void> | void;
  onSelect: (path: string | null) => void;
  onMenu: (path: string) => void;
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
  const selected = props.selectedPath === entry.path;
  const [draft, setDraft] = useState(entry.name);
  const unregistered = entry.kind === 'document' && !entry.documentId;

  return (
    <div role={isFolder ? 'group' : undefined}>
      <div
        role="treeitem"
        aria-level={depth + 1}
        aria-expanded={isFolder ? isOpen : undefined}
        aria-selected={selected}
        data-path={entry.path}
        tabIndex={selected || (!props.selectedPath && depth === 0) ? 0 : -1}
        draggable={!isFolder}
        onDragStart={(event) => event.dataTransfer.setData('text/plain', entry.path)}
        onDragOver={(event) => {
          if (!isFolder) return;
          event.preventDefault();
          props.onDropTarget(entry.path);
        }}
        onDragLeave={() => props.onDropTarget(null)}
        onDrop={(event) => {
          event.preventDefault();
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
          'flex h-8 items-center gap-1.5 rounded-control border-l-2 border-transparent px-1.5 hover:bg-hover-2 focus-visible:ring-1 focus-visible:ring-accent',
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
          <input
            autoFocus
            aria-label="新的名称"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onClick={(event) => event.stopPropagation()}
            onKeyDown={(event) => {
              event.stopPropagation();
              if (event.key === 'Enter') props.onCommitRename(entry.path, draft);
              if (event.key === 'Escape') props.onCancelRename();
            }}
            onBlur={() => props.onCommitRename(entry.path, draft)}
            className="min-w-0 flex-1 rounded-chip border border-accent bg-canvas px-1 text-ui outline-none"
          />
        ) : (
          <span className="min-w-0 flex-1 truncate" title={entry.path}>
            {entry.name}
            {unregistered ? '（未登记）' : ''}
          </span>
        )}
        <button
          type="button"
          aria-label={`${entry.name} 的操作菜单`}
          aria-haspopup="menu"
          aria-expanded={props.menuFor === entry.path}
          onClick={(event) => {
            event.stopPropagation();
            props.onMenu(entry.path);
          }}
          className="size-5 shrink-0 rounded-chip text-ink-3 hover:bg-hover-2 hover:text-ink"
        >
          ⋯
        </button>
      </div>

      {props.menuFor === entry.path ? (
        <div
          role="menu"
          aria-label={`${entry.name} 的操作`}
          className="mb-1 flex flex-wrap gap-1 border border-line bg-surface px-1 py-1 text-ui"
          style={{ marginLeft: `${depth * 12 + 16}px` }}
        >
          {entry.kind === 'document' ? <MenuItem label="打开" onSelect={() => void props.onOpen(entry)} /> : null}
          <MenuItem
            label="重命名"
            onSelect={() => {
              setDraft(entry.name);
              props.onStartRename(entry.path);
            }}
          />
          {/* One item per folder that could take this file, so a drop is not the only
              way to move. The folder it already sits in is not offered. */}
          {props.moveTargets
            .filter((folder) => folder !== parentOf(entry.path).replace(/\/$/, ''))
            .map((folder) => (
              <MenuItem
                key={folder || 'root'}
                label={folder ? `移入 ${folder}` : '移入根目录'}
                onSelect={() => props.onMoveTo(entry.path, folder)}
              />
            ))}
          <MenuItem label="移入回收区" tone="danger" onSelect={() => props.onTrash(entry.path)} />
        </div>
      ) : null}

      {isFolder && isOpen
        ? entry.children.map((child) => <Row key={child.id} {...props} entry={child} depth={depth + 1} />)
        : null}
    </div>
  );
}

function MenuItem({ label, onSelect, tone }: { label: string; onSelect: () => void; tone?: 'danger' }) {
  return (
    <button
      type="button"
      role="menuitem"
      onClick={onSelect}
      className={cn(
        'rounded-chip border border-line px-1.5 py-0.5 hover:bg-hover-2',
        tone === 'danger' && 'border-red/40 text-red',
      )}
    >
      {label}
    </button>
  );
}

/** Shows the impact the backend reported. It never counts anything itself, so the
 * dialog and the service cannot disagree about what a delete covers. */
function DeleteDialog() {
  const confirmation = useTreeStore((state) => state.confirmation);
  const confirmTrash = useTreeStore((state) => state.confirmTrash);
  const dismiss = useTreeStore((state) => state.dismissConfirmation);
  const [pending, setPending] = useState(false);
  const dialogRef = useRef<HTMLDivElement>(null);
  const opener = useRef<string | null>(null);
  const wasOpen = useRef(false);

  useEffect(() => {
    // Capture and hand-back happen once per open/close cycle. A refresh that replaces the
    // confirmation object re-runs this effect while focus is already inside the dialog,
    // and re-capturing there records "no row" — Escape then drops the author at the top
    // of the document with nothing focused.
    if (confirmation && !wasOpen.current) {
      wasOpen.current = true;
      // The row the dialog is *about*, rather than whatever held focus at this instant:
      // opening from the row menu is followed by a reload that replaces the rows, and
      // focus can be mid-air exactly when the 409 comes back.
      opener.current = confirmation.path;
      // An aria-modal dialog the focus never enters is invisible to a screen reader, and
      // the author cannot reach 取消/确认 without hunting for them with Tab.
      dialogRef.current?.focus();
    } else if (!confirmation && wasOpen.current) {
      wasOpen.current = false;
      const path = opener.current;
      opener.current = null;
      if (path && (document.activeElement === document.body || !document.activeElement)) {
        rowByPath(path)?.focus();
      }
    }
    if (!confirmation) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') dismiss();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [confirmation, dismiss]);

  if (!confirmation) return null;
  const impact = confirmation.impact;
  return (
    <div className="absolute inset-0 z-30 grid place-content-center bg-canvas/85 p-4">
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-dialog-title"
        className="w-[min(420px,90vw)] rounded-control border border-line bg-surface p-3 shadow-lg"
      >
        <h2 id="delete-dialog-title" className="text-title font-semibold">
          移入回收区？
        </h2>
        <p className="mt-1 text-ui text-ink-2">
          <code>{confirmation.path}</code>
          {impact ? (
            <>
              {' '}
              里还有 <strong>{impact.documents}</strong> 份文档、<strong>{impact.chapters}</strong> 个章节条目、
              <strong>{impact.entries}</strong> 个项目。
            </>
          ) : null}
        </p>
        <p className="mt-1 text-ui text-ink-3">
          内容先进入本项目的回收区，可随时恢复；章节历史与 Story Commit 不受影响。
        </p>
        <div className="mt-3 flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={dismiss}>
            取消
          </Button>
          <Button
            size="sm"
            variant="danger"
            disabled={pending}
            onClick={() => {
              setPending(true);
              void confirmTrash().finally(() => setPending(false));
            }}
          >
            确认移入回收区
          </Button>
        </div>
      </div>
    </div>
  );
}

function TrashPanel() {
  const trash = useTreeStore((state) => state.trash);
  const restore = useTreeStore((state) => state.restore);
  const [open, setOpen] = useState(false);
  if (!trash.length) return null;
  return (
    <div className="border-t border-line px-1 py-1">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-1 text-ui text-ink-2"
      >
        <Trash aria-hidden="true" className="size-3.5" />
        回收区（{trash.length}）
      </button>
      {open ? (
        <ul className="mt-1 max-h-32 space-y-1 overflow-auto">
          {trash.map((entry) => (
            <li key={entry.trash_id} className="flex items-center gap-1 text-ui">
              <span className="min-w-0 flex-1 truncate" title={entry.path}>
                {entry.path}
                {entry.kind === 'folder' ? `（${entry.trashed_documents} 份文档）` : ''}
              </span>
              {entry.available ? (
                <Button size="sm" variant="ghost" onClick={() => void restore(entry.trash_id, nextOperation('restore'))}>
                  <Undo aria-hidden="true" className="size-3.5" />
                  恢复
                </Button>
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
function nextFolderName(rows: TreeEntry[]): string {
  const taken = new Set(rows.filter((row) => row.kind === 'folder').map((row) => row.name));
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
