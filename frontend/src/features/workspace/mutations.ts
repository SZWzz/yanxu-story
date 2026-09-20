import { useMutation, useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { useDocumentSessionStore } from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";
import { projectKeys } from "@app/state/query-keys";
import { t } from "@app/i18n";
import { ApiError } from "@app/services/api-client";
import { folderFromPath, filenameFromPath } from "@app/domain/path-utils";
import type { NotesResponse, NoteSummary } from "@app/services/project-service";
import { serverDetail, serverMessage } from "./errors";
import { documentService, projectService } from "./hooks";
import { dropPathPrefix, parentFolderOf, rewriteFolderPath, rewriteNotePath } from "./graph";

/**
 * 乐观更新 + **精确失效**。
 *
 * 旧版 15 处「先改本地、失败即 `loadNotes({silent:true})` 整树重拉」在这里全部换成：
 * - 成功路径**不重新拉树**——因为旧版成功路径也不拉（只是就地改条目）；
 * - 失败路径只回滚这一条 query 的缓存并失效 `['notes', projectId]`（那正好对上一次
 *   `GET /api/notes` 的重取，与旧版的重拉同形）。
 *
 * 为什么这件事不能凭手感决定：oracle 比对的是**请求序列**。多发一次
 * `GET /api/notes` 就是一条 `onlyInNext`，直接失败。
 */
function useNoteListCache(projectId: string) {
  const queryClient = useQueryClient();
  const key = projectKeys.notes(projectId);
  const cancelAndSnapshot = async () => {
    await queryClient.cancelQueries({ queryKey: key });
    return queryClient.getQueryData<NotesResponse>(key);
  };
  return { queryClient, key, cancelAndSnapshot };
}

/**
 * 就地修补 `['notes', projectId]` 的缓存。
 *
 * **目录还没加载过时不写入**（与 `hooks.ts` 的 `patchProjectsCache` 同一条纪律）：
 * 本地更新是「对已知事实的增量修正」，凭空造一份只有一个条目的列表会让首屏短暂显示
 * 一个错误的树。
 */
function patchList(
  queryClient: QueryClient,
  key: QueryKey,
  patch: (data: NotesResponse) => NotesResponse,
): void {
  const current = queryClient.getQueryData<NotesResponse>(key);
  if (!current) return;
  queryClient.setQueryData(key, patch(current));
}

function withNotes(data: NotesResponse, notes: NoteSummary[]): NotesResponse {
  return { ...data, notes };
}

/**
 * 乐观条目的形状取自旧版 `_optimisticAddNote`（`app.js:8354-8368`）：
 * `name` 对笔记去掉 `.md`、`folder` 由路径推出、`type` 由扩展名推断。
 *
 * `modified` 必须给：`newest`/`oldest` 两档排序按它比较，缺字段的条目会落到排序的
 * 边角上（旧版这里是 `this._isoNow()`）。
 */
function optimisticNote(path: string): NoteSummary {
  const filename = filenameFromPath(path);
  return {
    path,
    name: filename.replace(/\.md$/i, ""),
    folder: folderFromPath(path),
    type: "note",
    size: 0,
    modified: new Date().toISOString(),
    tags: [],
  };
}

/** 换掉展开集（`expandedFolders` 是 Set，必须换新引用才会通知订阅者——硬纪律 2）。 */
function updateExpandedFolders(transform: (current: Set<string>) => string[]): void {
  const store = useUiStore.getState();
  store.setExpandedFolders(transform(useUiStore.getState().expandedFolders));
}

/** 收藏里**完全相等**的那一条替换（旧版 `app.js:12010` / `:10561` 用的就是相等判定，不是前缀）。 */
function replaceExact(list: string[], from: string, to: string): string[] {
  return list.map((item) => (item === from ? to : item));
}

/** 新建笔记时只展开**直接父目录**（旧版 `_finalizeCreateNote` 只 `add(folderPart)`，`app.js:11234-11235`）。 */
function expandDirectParent(notePath: string): void {
  const parent = parentFolderOf(notePath);
  if (!parent) return;
  updateExpandedFolders((current) => Array.from(new Set(current).add(parent)));
}

/**
 * 目录改名/移动的本地改写：**目录数组、笔记数组、展开键、收藏，四处一次改完**。
 *
 * 抽出来的理由是 C1：`useRenameFolder` 与 `useMoveItem` 的文件夹分支本来是同一件事，
 * 第一版在两处各写了一遍**裸前缀**改写，于是同时踩中「兄弟被误伤」与「自我延伸」。
 * 现在两处都只调用这一个函数，规则只存在 `graph.ts` 里一份。
 */
function applyFolderPathRewrite(
  queryClient: QueryClient,
  key: QueryKey,
  oldPath: string,
  newPath: string,
): void {
  patchList(queryClient, key, (data) =>
    withNotes(
      { ...data, folders: data.folders.map((folder) => rewriteFolderPath(folder, oldPath, newPath)) },
      data.notes.map((note) => {
        const rewritten = rewriteNotePath(note.path, oldPath, newPath);
        return rewritten === null ? note : { ...note, path: rewritten, folder: folderFromPath(rewritten) };
      }),
    ),
  );
  // 展开键只改**该目录自身**（旧版 `wasExpanded` 分支，`app.js:11409-11412` / `:10516-10519`）。
  // 级联后代是旧版既有缺陷，修它会改变展开态，属计划外的行为变化。
  updateExpandedFolders((current) => {
    if (!current.has(oldPath)) return Array.from(current);
    const next = new Set(current);
    next.delete(oldPath);
    next.add(newPath);
    return Array.from(next);
  });
  const favorites = useUiStore.getState().favorites;
  const rewritten = favorites.map((path) => rewriteNotePath(path, oldPath, newPath) ?? path);
  // 只在真的改了才写回：`setFavorites` 会写 localStorage，无谓写入会留下多余的持久化。
  if (rewritten.some((item, index) => item !== favorites[index])) {
    useUiStore.getState().setFavorites(rewritten);
  }
}

/**
 * 「打开文档」的注入点。
 *
 * 当前文档的唯一权威是 **Task 7** 的 `state/document-session.ts`，它由 Task 7 创建，
 * 本任务**不预先造一半的实现**（与 Task 5 对 `onOpenNote` 的处置同一条纪律）。
 * 因此这里把「打开」做成一个参数：本切片默认是 no-op——**请求序列已经完整**
 * （`POST` 之后的 `GET` 由本模块发出），只是拿到的正文暂时没有落进会话 store。
 * Task 7 接入时把 `useDocumentSessionStore.getState().open` 传进来即可，
 * 不需要改任何 mutation 的请求序列。
 *
 * 这个参数不是「广告一个到不了的支路」：`mutations.test.tsx` 每一条创建路径都用 spy
 * 断言了它被调用（少调一次就红）。
 */
export type OpenDocument = (
  projectId: string,
  path: string,
  content: string,
  revisionId: string | null,
) => void;

const noopOpenDocument: OpenDocument = () => {};

/* ── 会话侧的镜像（旧版对 `currentNote` 的三类改写） ───────────────────────── */

/**
 * 删掉的那篇/那个目录**就是当前文档**时关掉会话。
 *
 * 旧版 `app.js:12059`（删除打开的那篇）与 `app.js:11461`（删除包含它的目录）都把
 * `currentNote` 置空。少了这一步：**挂起的自动保存定时器会 POST 到一个刚被删掉的路径**
 * ——把文件写回来（比请求序列差异严重得多）。
 */
function closeSessionIfPathRemoved(path: string): void {
  const session = useDocumentSessionStore.getState();
  if (session.getActive()?.path !== path) return;
  session.close();
}

/** 删除目录时，当前文档在它里面也要关掉（旧版 `app.js:11461` 的 `startsWith(prefix)`）。 */
function closeSessionIfFolderRemoved(folderPath: string): void {
  const session = useDocumentSessionStore.getState();
  const active = session.getActive()?.path;
  if (!active) return;
  if (active !== folderPath && !active.startsWith(`${folderPath}/`)) return;
  session.close();
}

/**
 * 改名/移动成功后就地改写会话的键（旧版 `app.js:12014`/`:10522`/`:10565`/`:11422` 改的是
 * `currentNote` 的**值**）。少了这一步，草稿会挂在旧路径上，后续保存打到**已经不存在的路径**。
 *
 * 路径改写规则**只有一份**：`graph.ts` 的 `rewriteNotePath` / `rewriteFolderPath`
 * （后者是「等值 + `oldPath + '/'` 边界」的判据，Task 6 的 C1 就是这条规则写错造成的）。
 */
function rekeySessionNote(oldPath: string, newPath: string): void {
  // **精确相等**，不是 `graph.ts` 的 `rewriteNotePath`：后者判的是「路径在某个**目录**之下」
  // （前缀 + 尾斜杠），拿它改单篇会被自己挡掉（`"草稿.md".startsWith("草稿.md/")` 为假）。
  // 目录级的改写走 `rekeySessionFolder`（那一处用 `rewriteFolderPath` 是对的）。
  useDocumentSessionStore.getState().rekeyPaths((path) => (path === oldPath ? newPath : path));
}

function rekeySessionFolder(oldPath: string, newPath: string): void {
  useDocumentSessionStore.getState().rekeyPaths((path) => rewriteFolderPath(path, oldPath, newPath));
}

function revisionIdOf(document: { metadata?: Record<string, unknown> }): string | null {
  const value = document.metadata?.revision_id;
  return typeof value === "string" ? value : null;
}

/**
 * 新建笔记。请求序列必须是 `POST /api/notes/{path}` → `GET /api/notes/{path}`，
 * **不得**在成功后再拉一次 `GET /api/notes`（旧版成功路径不重拉树，多一条就是 oracle 的 onlyInNext）。
 */
export function useCreateNote(projectId: string, openDocument: OpenDocument = noopOpenDocument) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  return useMutation({
    mutationFn: async (notePath: string) => {
      await documentService.create(projectId, notePath);
      return documentService.read(projectId, notePath);
    },
    onMutate: async (notePath) => {
      const previous = await cancelAndSnapshot();
      patchList(queryClient, key, (data) =>
        data.notes.some((note) => note.path === notePath)
          ? data
          : withNotes(data, [...data.notes, optimisticNote(notePath)]),
      );
      expandDirectParent(notePath);
      return { previous };
    },
    onSuccess: (document, notePath) => {
      setPanelError("");
      openDocument(projectId, notePath, document.content, revisionIdOf(document));
    },
    onError: (error, _notePath, context) => {
      // 精确失效：只回滚并重取这一条列表 query（正好对应旧版失败路径的那一次 GET /api/notes）。
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

/** 新建文件夹：单条 `POST /api/folders`。成功后 `goToHomepageFolder`（**无请求**）+ 展开两处目录。 */
export function useCreateFolder(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  const goToHomepageFolder = useUiStore((state) => state.goToHomepageFolder);
  return useMutation({
    mutationFn: (input: { path: string; parentFolder: string }) =>
      projectService.createFolder(projectId, input.path),
    onMutate: async (input) => {
      const previous = await cancelAndSnapshot();
      patchList(queryClient, key, (data) =>
        data.folders.includes(input.path) ? data : { ...data, folders: [...data.folders, input.path] },
      );
      // 旧版 `_finalizeCreateFolder`（app.js:11286-11288）：父目录（若给了显式上下文）与新目录都展开。
      updateExpandedFolders((current) => {
        const next = new Set(current);
        next.add(input.path);
        if (input.parentFolder) next.add(input.parentFolder);
        return Array.from(next);
      });
      return { previous };
    },
    onSuccess: (_result, input) => {
      setPanelError("");
      goToHomepageFolder(input.path);
    },
    onError: (error, _input, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

/**
 * 从模板新建：`POST /api/templates/create-note` → `GET /api/notes/{服务端返回的 path}`。
 *
 * GET 用的是**响应里的 path**而不是请求里的：服务端可能改写路径（重名后缀等），
 * 打开请求里那个名字会 404（旧版 `app.js:7804`/`:7813` 也是读 `data.path`）。
 */
export function useCreateNoteFromTemplate(projectId: string, openDocument: OpenDocument = noopOpenDocument) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  return useMutation({
    mutationFn: async (input: { templateName: string; notePath: string }) => {
      const created = await projectService.createNoteFromTemplate(projectId, input);
      const path = created?.path || input.notePath;
      return { path, document: await documentService.read(projectId, path) };
    },
    onMutate: async (input) => {
      const previous = await cancelAndSnapshot();
      patchList(queryClient, key, (data) =>
        data.notes.some((note) => note.path === input.notePath)
          ? data
          : withNotes(data, [...data.notes, optimisticNote(input.notePath)]),
      );
      // 旧版 `createNoteFromTemplate`（app.js:7787-7788）同样只展开直接父目录。
      expandDirectParent(input.notePath);
      return { previous };
    },
    onSuccess: (result, input) => {
      setPanelError("");
      // `lastUsedTemplate` 是 Global Constraints 逐字保留的键，**只在这一次行为发生时**写。
      localStorage.setItem("lastUsedTemplate", input.templateName);
      openDocument(projectId, result.path, result.document.content, revisionIdOf(result.document));
    },
    onError: (error, _input, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

/**
 * 重命名笔记：`POST /api/notes/{新路径}` → `DELETE /api/notes/{旧路径}`。
 *
 * **不是 `/api/notes/move`**：旧版 `app.js:12017`/`:12023` 就是「写新 + 删旧」。
 * 走 move 会少一次 POST、多一条旧版没有的请求。
 *
 * `content` 由调用方给（Task 7 从会话 store 的 draft 取）：本模块**不读 DOM、不读草稿**，
 * service 层只收发数据。
 */
export function useRenameNote(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  return useMutation({
    mutationFn: async (input: { oldPath: string; newPath: string; content: string }) => {
      await documentService.save(projectId, input.newPath, input.content);
      // 旧版 `renameNote`（`app.js:12023`）**不看** DELETE 的结果：`await fetch(oldPath, {method:'DELETE'})`
      // 之后直接离开 try 块，连 `response.ok` 都不判。把它当错误会让「POST 已经成功」的一次改名
      // 被回滚并多打一条 `GET /api/notes`——正好是 oracle 的 onlyInNext。
      // 只吞掉「服务端回了非 2xx」这一类（`ApiError`）；网络层失败仍然按失败处理（旧版也会 catch 到）。
      await documentService.remove(projectId, input.oldPath).catch((error: unknown) => {
        if (!(error instanceof ApiError)) throw error;
      });
      return input;
    },
    onMutate: async (input) => {
      const previous = await cancelAndSnapshot();
      patchList(queryClient, key, (data) =>
        withNotes(
          data,
          data.notes.map((note) =>
            note.path === input.oldPath
              ? { ...note, path: input.newPath, folder: folderFromPath(input.newPath), name: filenameFromPath(input.newPath).replace(/\.md$/i, "") }
              : note,
          ),
        ),
      );
      const favorites = useUiStore.getState().favorites;
      if (favorites.includes(input.oldPath)) {
        useUiStore.getState().setFavorites(replaceExact(favorites, input.oldPath, input.newPath));
      }
      return { previous };
    },
    onSuccess: (_result, input) => {
      setPanelError("");
      rekeySessionNote(input.oldPath, input.newPath);
    },
    onError: (error, _input, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

/** 重命名文件夹：单条 `POST /api/folders/rename` + 本地级联改写（目录、子目录、笔记、收藏、展开键）。 */
export function useRenameFolder(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  return useMutation({
    mutationFn: (input: { oldPath: string; newPath: string }) =>
      projectService.renameFolder(projectId, input.oldPath, input.newPath),
    onMutate: async (input) => {
      const previous = await cancelAndSnapshot();
      // 旧版 `_optimisticRenameFolderTree`（app.js:8400-8415）：目录自身与后代一起改，笔记路径同步改。
      applyFolderPathRewrite(queryClient, key, input.oldPath, input.newPath);
      return { previous };
    },
    onSuccess: (_result, input) => {
      setPanelError("");
      rekeySessionFolder(input.oldPath, input.newPath);
    },
    onError: (error, _input, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

/** 删除笔记：单条 `DELETE /api/notes/{path}`（路径原样插值，浏览器负责百分号编码）。 */
export function useDeleteNote(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  return useMutation({
    mutationFn: (notePath: string) => documentService.remove(projectId, notePath),
    onMutate: async (notePath) => {
      const previous = await cancelAndSnapshot();
      patchList(queryClient, key, (data) =>
        withNotes(data, data.notes.filter((note) => note.path !== notePath)),
      );
      const favorites = useUiStore.getState().favorites;
      if (favorites.includes(notePath)) {
        useUiStore.getState().setFavorites(favorites.filter((item) => item !== notePath));
      }
      return { previous };
    },
    onSuccess: (_result, notePath) => {
      setPanelError("");
      closeSessionIfPathRemoved(notePath);
    },
    onError: (error, _notePath, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

/** 删除文件夹：`DELETE /api/folders/{整段转义}` + 按前缀清理目录、笔记、收藏、展开键。 */
export function useDeleteFolder(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  return useMutation({
    mutationFn: (folderPath: string) => projectService.deleteFolder(projectId, folderPath),
    onMutate: async (folderPath) => {
      const previous = await cancelAndSnapshot();
      const prefix = `${folderPath}/`;
      // 旧版 `_optimisticRemoveFolderTree`（app.js:8392-8396）：目录自身、所有后代目录、目录内所有笔记。
      patchList(queryClient, key, (data) =>
        withNotes(
          { ...data, folders: data.folders.filter((folder) => folder !== folderPath && !folder.startsWith(prefix)) },
          data.notes.filter((note) => !note.path.startsWith(prefix)),
        ),
      );
      updateExpandedFolders((current) => {
        if (!current.has(folderPath)) return Array.from(current);
        const next = new Set(current);
        next.delete(folderPath);
        return Array.from(next);
      });
      const favorites = useUiStore.getState().favorites;
      const remaining = dropPathPrefix(favorites, prefix);
      if (remaining.length !== favorites.length) useUiStore.getState().setFavorites(remaining);
      return { previous };
    },
    onSuccess: (_result, folderPath) => {
      setPanelError("");
      closeSessionIfFolderRemoved(folderPath);
    },
    onError: (error, _folderPath, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

/**
 * 删除媒体：**同一个**笔记端点 `DELETE /api/notes/{path}`。
 *
 * 与删除笔记的唯一区别是路径**整段 `encodeURIComponent`**——旧版只在媒体与目录两处转义
 * （`app.js:9271`、`:11467`），路径里的斜杠会变成 `%2F`。这是可观察的 URL 差异，
 * oracle 比对包含查询串与百分号编码。
 *
 * 刻意**不动收藏**：旧版 `deleteMedia`（app.js:9258-9279）也没有清收藏。
 */
export function useDeleteMedia(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  return useMutation({
    mutationFn: (mediaPath: string) => documentService.remove(projectId, encodeURIComponent(mediaPath)),
    onMutate: async (mediaPath) => {
      const previous = await cancelAndSnapshot();
      patchList(queryClient, key, (data) =>
        withNotes(data, data.notes.filter((note) => note.path !== mediaPath)),
      );
      return { previous };
    },
    onSuccess: (_result, mediaPath) => {
      setPanelError("");
      closeSessionIfPathRemoved(mediaPath);
    },
    onError: (error, _mediaPath, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      setPanelError(serverMessage(error));
    },
  });
}

export type MoveInput = { path: string; kind: "note" | "folder" | "media"; targetFolder: string };

/** 落点路径：`targetFolder` 为空串表示项目根（旧版 `onFolderDrop` 的三元表达式）。 */
function moveDestination(path: string, targetFolder: string): string {
  const name = path.split("/").pop() ?? path;
  return targetFolder ? `${targetFolder}/${name}` : name;
}

/** 拖进自身或自己的子目录（旧版 `app.js:10489-10490`）。 */
function isMoveIntoOwnSubtree(path: string, targetFolder: string): boolean {
  return targetFolder === path || targetFolder.startsWith(`${path}/`);
}

const MOVE_INTO_SELF = "folders.cannot_move_into_self";

/** 移动失败时**按条目类型**的回落文案（旧版 `app.js:10533`、`:10577-10578` 的三个 key）。 */
const MOVE_FAILURE_KEY: Record<MoveInput["kind"], string> = {
  note: "move.failed_note",
  folder: "move.failed_folder",
  media: "move.failed_media",
};

/**
 * 拖拽移动。三个端点按条目类型分流（`/api/notes/move`、`/api/media/move`、`/api/folders/move`）。
 *
 * 三条**不发请求**的短路，全部与旧版逐条对齐：
 * 1. 落点等于原路径 → 静默 no-op（`app.js:10551` 的 `if (newPath === draggedPath) return;`）；
 * 2. 文件夹拖进自身/子目录 → 本地拒绝 + 固定文案（`app.js:10489-10493`）。
 *    这种情况下旧版**一个请求都不发**，本地也没有改动，因此这里既不回滚也不重取
 *    ——`onError` 里对这条错误提前返回，否则会多出一条旧版没有的 `GET /api/notes`。
 *
 * **D1 的处置（有意偏离，必须写进收口记录）**：旧版拖拽**已展开**的文件夹会在
 * `this.saveExpandedFolders()`（`app.js:10519`，全仓库无定义）上抛 `TypeError`，
 * 于是 `POST /api/folders/move` 根本不发出、本地已乐观改过的状态留在页面上。
 * 新版**不搬这个调用**：拖拽已展开的目录会真的移动。这是**修复**旧版缺陷，因此在
 * oracle 里表现为「新版发了 POST /api/folders/move，旧版没发」——显式例外，不属未迁移清单。
 */
export function useMoveItem(projectId: string) {
  const { queryClient, key, cancelAndSnapshot } = useNoteListCache(projectId);
  const setPanelError = useUiStore((state) => state.setPanelError);
  return useMutation({
    mutationFn: async (input: MoveInput) => {
      const destination = moveDestination(input.path, input.targetFolder);
      if (destination === input.path) return { moved: false, destination };
      if (input.kind === "folder") {
        if (isMoveIntoOwnSubtree(input.path, input.targetFolder)) throw new Error(MOVE_INTO_SELF);
        await projectService.moveFolder(projectId, input.path, destination);
        return { moved: true, destination };
      }
      if (input.kind === "note") await projectService.moveNote(projectId, input.path, destination);
      else await projectService.moveMedia(projectId, input.path, destination);
      return { moved: true, destination };
    },
    onMutate: async (input) => {
      const destination = moveDestination(input.path, input.targetFolder);
      // 短路的两条都不动缓存（旧版同样在乐观改写**之前**就 return 了）。
      if (destination === input.path) return {};
      if (input.kind === "folder" && isMoveIntoOwnSubtree(input.path, input.targetFolder)) return {};
      const previous = await cancelAndSnapshot();
      if (input.kind === "folder") {
        // 与重命名文件夹共用同一条改写（`saveExpandedFolders` 那个死调用不搬，见 D1 说明）。
        applyFolderPathRewrite(queryClient, key, input.path, destination);
      } else {
        patchList(queryClient, key, (data) =>
          withNotes(
            data,
            data.notes.map((note) =>
              note.path === input.path
                ? { ...note, path: destination, folder: folderFromPath(destination), name: filenameFromPath(destination).replace(/\.md$/i, "") }
                : note,
            ),
          ),
        );
        const favorites = useUiStore.getState().favorites;
        if (favorites.includes(input.path)) {
          useUiStore.getState().setFavorites(replaceExact(favorites, input.path, destination));
        }
      }
      return { previous };
    },
    onSuccess: (result, input) => {
      if (!result.moved) return;
      setPanelError("");
      // 移动与改名改的是同一件事（`currentNote` 的**值**）：目录走级联改写，笔记/媒体走精确改写。
      if (input.kind === "folder") rekeySessionFolder(input.path, result.destination);
      else rekeySessionNote(input.path, result.destination);
    },
    onError: (error, input, context) => {
      // 本地守卫：没有本地改动要回滚，也**不重取**（旧版这条路径一个请求都不发）。
      if (error instanceof Error && error.message === MOVE_INTO_SELF) {
        setPanelError(t(MOVE_INTO_SELF));
        return;
      }
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      void queryClient.invalidateQueries({ queryKey: key });
      // 文案按旧版分档：服务端 `detail` 优先，否则回落**按条目类型**的固定文案
      // （`app.js:10533`/`:10577-10578`）。这里**不能**用 `serverMessage`：它拿不到 detail 时
      // 会回落到 api-client 的泛化 message（「StoryIDE API request failed (400)」），
      // 那既不是旧版文案、也不是服务端给的原因。
      setPanelError(serverDetail(error) || t(MOVE_FAILURE_KEY[input.kind]));
    },
  });
}
