import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useDocumentSessionStore } from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";
import { projectKeys } from "@app/state/query-keys";
import { ApiError } from "@app/services/api-client";
import type { NotesResponse } from "@app/services/project-service";

/**
 * 本文件断言的是**请求序列**（方法 + 路径 + 查询串 + body 的**顺序**），不是 URL 拼装
 * ——URL 拼装由 `project-service.test.ts` / `document-service.test.ts` 逐字钉住。
 *
 * 注入发生在**最底层**：把 `createApiClient` 换成「用假 fetchImpl 构造的真实 ApiClient」。
 * 这样 `hooks.ts` 的模块级单例 `projectService` / `documentService` 以及它们抛出的
 * `ApiError`（`errors.ts` 的 `instanceof` 依赖它，用假对象会让那条断言永远走不到 detail 分支）
 * 都保持真实，只有网络出口是假的。
 */
const fetchMock = vi.hoisted(() => vi.fn());

vi.mock("@app/services/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@app/services/api-client")>();
  return {
    ...actual,
    createApiClient: (options: { baseUrl?: string } = {}) =>
      new actual.ApiClient({ ...options, baseUrl: "http://storyide.test", fetchImpl: fetchMock }),
  };
});

import { useNotesQuery } from "./hooks";
import type { OpenDocument } from "./mutations";
import {
  useCreateFolder,
  useCreateNote,
  useCreateNoteFromTemplate,
  useDeleteFolder,
  useDeleteMedia,
  useDeleteNote,
  useMoveItem,
  useRenameFolder,
  useRenameNote,
} from "./mutations";

const PROJECT = "p1";
type MoveKind = "note" | "folder" | "media";
const MOVE_INTO_SELF = "folders.cannot_move_into_self";

type LoggedRequest = { method: string; path: string; body: unknown };

/**
 * 路径**逐字**取应用拼出来的那一串（只剥掉 baseUrl），**不**交给 `new URL()` 重新规范化。
 * `new URL().pathname` 会把非 ASCII 段百分号编码，于是「原样插值」与「逐段编码」两种
 * 拼法在断言里长得一样，本文件最重要的那几条（整段转义 vs 逐段转义）就失去分辨力。
 */
function requestPath(raw: string): string {
  return raw.replace(/^https?:\/\/[^/]+/, "");
}

/** 把 mock 收到的调用翻译成「方法 + 路径（含查询串）+ body」。 */
function requestLog(): LoggedRequest[] {
  return fetchMock.mock.calls.map(([input, init]) => {
    const method = String(init?.method ?? "GET").toUpperCase();
    return {
      method,
      // 含查询串：oracle 的比对包含它，`project_id` 丢了必须在这里就红。
      path: requestPath(String(input)),
      body: typeof init?.body === "string" ? JSON.parse(init.body) : null,
    };
  });
}

function sequence(): string[] {
  return requestLog().map((entry) => `${entry.method} ${entry.path}`);
}

function bodyOf(entry: string) {
  return requestLog().find((item) => `${item.method} ${item.path}` === entry)?.body;
}

/**
 * 应用拼出来的 URL 会被 api-client 的 `new URL()` 规范化：非 ASCII 段百分号编码、
 * **斜杠保留**。这个 helper 复现那一层，好让期望值看得清「哪些字符是应用自己转义的」
 * ——`encodeURIComponent` 整段转义（斜杠变 `%2F`）与逐段转义在断言里的区别正是靠它。
 */
function encoded(path: string): string {
  return path.split("/").map((segment) => encodeURIComponent(segment)).join("/");
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

/** 两类响应分开：`GET /api/notes`（整树列表）与 `GET /api/notes/<path>`（单篇文档）。 */
const SEEDED_LIST: NotesResponse = {
  project_id: PROJECT,
  project_root: { id: PROJECT, path: "" },
  notes: [
    { path: "第一卷/第一幕/开篇.md", name: "开篇", type: "note", folder: "第一卷/第一幕" },
    { path: "草稿.md", name: "草稿", type: "note", folder: "" },
  ],
  folders: ["第一卷", "第一卷/第一幕"],
};

const DOCUMENT = { path: "新章.md", content: "# 新章", metadata: { revision_id: "rev-7" } };

function isListRequest(url: URL, method: string) {
  return method === "GET" && url.pathname === "/api/notes";
}

describe("workspace mutations 的请求序列", () => {
  let client: QueryClient;
  let openDocument: ReturnType<typeof vi.fn>;

  function wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }

  /**
   * 挂上一个真实的 `['notes', projectId]` 观察者：本文件要断言的正是「整树**有没有**被重取」。
   * 没有观察者时 `invalidateQueries` 不会打请求，失败路径的断言就恒真。
   */
  function renderWorkspace() {
    return renderHook(
      () => ({
        list: useNotesQuery(PROJECT),
        createNote: useCreateNote(PROJECT, openDocument as unknown as OpenDocument),
        createFolder: useCreateFolder(PROJECT),
        createFromTemplate: useCreateNoteFromTemplate(PROJECT, openDocument as unknown as OpenDocument),
        renameNote: useRenameNote(PROJECT),
        renameFolder: useRenameFolder(PROJECT),
        deleteNote: useDeleteNote(PROJECT),
        deleteFolder: useDeleteFolder(PROJECT),
        deleteMedia: useDeleteMedia(PROJECT),
        moveItem: useMoveItem(PROJECT),
      }),
      { wrapper },
    );
  }

  /** 挂载并把首屏那一次 `GET /api/notes` 落定，然后清空日志：之后记录的都是动作本身的请求。 */
  async function mount() {
    const rendered = renderWorkspace();
    await waitFor(() => expect(rendered.result.current.list.isSuccess).toBe(true));
    fetchMock.mockClear();
    return rendered.result;
  }

  function cached(): NotesResponse | undefined {
    return client.getQueryData<NotesResponse>(projectKeys.notes(PROJECT));
  }

  function cachedPaths() {
    return {
      notes: (cached()?.notes ?? []).map((note) => note.path),
      folders: cached()?.folders ?? [],
    };
  }

  /** 「整树重取」= 不带路径段的 `GET /api/notes`。 */
  function countListRefetches(): number {
    return sequence().filter((entry) => entry === `GET /api/notes?project_id=${PROJECT}`).length;
  }

  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
    installSentinelDictionary([MOVE_INTO_SELF]);
    openDocument = vi.fn();
    fetchMock.mockReset();
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = String(init?.method ?? "GET").toUpperCase();
      if (isListRequest(url, method)) return json(SEEDED_LIST);
      if (method === "GET") return json(DOCUMENT);
      return json({ ok: true });
    });
    client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 }, mutations: { retry: false } },
    });
  });

  it("新建笔记：POST → GET 这一篇；**不**重取整树", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.createNote.mutateAsync("第一卷/第一幕/新章.md");
    });

    expect(sequence()).toEqual([
      `POST /api/notes/${encoded("第一卷/第一幕/新章.md")}?project_id=${PROJECT}`,
      `GET /api/notes/${encoded("第一卷/第一幕/新章.md")}?project_id=${PROJECT}`,
    ]);
    expect(bodyOf(`POST /api/notes/${encoded("第一卷/第一幕/新章.md")}?project_id=${PROJECT}`)).toEqual({
      content: "",
    });
    expect(countListRefetches(), "成功后重取整树就是 oracle 的 onlyInNext（旧版成功路径不重拉）").toBe(0);
  });

  it("新建笔记：乐观条目在请求前落缓存、父目录链展开、成功时把正文交给文档会话", async () => {
    const result = await mount();

    const pending = result.current.createNote.mutateAsync("第一卷/第一幕/新章.md");
    // 乐观注册发生在 `onMutate`，早于请求落定：不等 await 就要能看见它。
    await waitFor(() => expect(cachedPaths().notes).toContain("第一卷/第一幕/新章.md"));
    expect(useUiStore.getState().expandedFolders.has("第一卷/第一幕")).toBe(true);
    await act(async () => {
      await pending;
    });

    // 乐观条目与旧版 `_optimisticAddNote` 同形：`name` 去掉 `.md`、`type` 为 note。
    const optimistic = cached()?.notes.find((note) => note.path === "第一卷/第一幕/新章.md");
    expect(optimistic?.name).toBe("新章");
    expect(optimistic?.type).toBe("note");
    // 正文与 revision 取自紧随其后的那一次 GET；丢了这个调用，打开文档就没有内容可显示。
    expect(openDocument).toHaveBeenCalledWith(PROJECT, "第一卷/第一幕/新章.md", "# 新章", "rev-7");
    expect(useUiStore.getState().panelError).toBe("");
  });

  it("新建笔记失败：回滚缓存、精确失效（正好一次整树重取）、panelError 取服务端 detail", async () => {
    const result = await mount();
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = String(init?.method ?? "GET").toUpperCase();
      if (method === "POST") return json({ detail: "Note already exists" }, 400);
      if (isListRequest(url, method)) return json(SEEDED_LIST);
      return json(DOCUMENT);
    });

    await act(async () => {
      await result.current.createNote.mutateAsync("新章.md").catch(() => undefined);
    });

    expect(useUiStore.getState().panelError).toBe("Note already exists");
    await waitFor(() => expect(cachedPaths().notes).not.toContain("新章.md"));
    await waitFor(() =>
      expect(countListRefetches(), "失败路径必须重取整树，且正好一次（旧版是 loadNotes({silent:true})）").toBe(1),
    );
  });

  it("新建文件夹：只有 POST /api/folders；成功后切到该目录、父目录与新目录都展开", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.createFolder.mutateAsync({ path: "第一卷/新幕", parentFolder: "第一卷" });
    });

    expect(sequence()).toEqual([`POST /api/folders?project_id=${PROJECT}`]);
    expect(bodyOf(`POST /api/folders?project_id=${PROJECT}`)).toEqual({ path: "第一卷/新幕" });
    expect(cachedPaths().folders).toContain("第一卷/新幕");
    // 旧版 `_finalizeCreateFolder`：`goToHomepageFolder(folderPath)`（**无请求**）之后展开两处。
    expect(useUiStore.getState().selectedHomepageFolder).toBe("第一卷/新幕");
    const expanded = useUiStore.getState().expandedFolders;
    expect(expanded.has("第一卷/新幕")).toBe(true);
    expect(expanded.has("第一卷"), "显式上下文里的父目录也要展开").toBe(true);
    expect(countListRefetches()).toBe(0);
  });

  it("从模板新建：POST → GET 服务端返回的 path；写 lastUsedTemplate；不重取整树", async () => {
    const result = await mount();
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = String(init?.method ?? "GET").toUpperCase();
      if (method === "POST" && url.pathname === "/api/templates/create-note") {
        // 服务端可能改写路径（重名后缀等），新版必须打开**它返回的**那一条。
        return json({ path: "第一卷/开篇-2.md" });
      }
      if (isListRequest(url, method)) return json(SEEDED_LIST);
      return json({ ...DOCUMENT, path: "第一卷/开篇-2.md", content: "# 开篇" });
    });

    await act(async () => {
      await result.current.createFromTemplate.mutateAsync({
        templateName: "章节",
        notePath: "第一卷/开篇.md",
      });
    });

    expect(sequence()).toEqual([
      `POST /api/templates/create-note?project_id=${PROJECT}`,
      `GET /api/notes/${encoded("第一卷/开篇-2.md")}?project_id=${PROJECT}`,
    ]);
    expect(bodyOf(`POST /api/templates/create-note?project_id=${PROJECT}`)).toEqual({
      templateName: "章节",
      notePath: "第一卷/开篇.md",
    });
    expect(openDocument).toHaveBeenCalledWith(PROJECT, "第一卷/开篇-2.md", "# 开篇", "rev-7");
    expect(localStorage.getItem("lastUsedTemplate")).toBe("章节");
    expect(countListRefetches()).toBe(0);
  });

  it("重命名笔记：POST 新路径 → DELETE 旧路径（**不是** /api/notes/move）", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.renameNote.mutateAsync({
        oldPath: "第一卷/旧名.md",
        newPath: "第一卷/新名.md",
        content: "正文",
      });
    });

    expect(sequence()).toEqual([
      `POST /api/notes/${encoded("第一卷/新名.md")}?project_id=${PROJECT}`,
      `DELETE /api/notes/${encoded("第一卷/旧名.md")}?project_id=${PROJECT}`,
    ]);
    expect(bodyOf(`POST /api/notes/${encoded("第一卷/新名.md")}?project_id=${PROJECT}`)).toEqual({
      content: "正文",
    });
    // 旧版 `app.js:12017`/`:12023` 就是「写新 + 删旧」；改走 move 会多一条旧版没有的请求。
    expect(requestLog().some((entry) => entry.path.includes("/api/notes/move"))).toBe(false);
    expect(countListRefetches()).toBe(0);
  });

  it("重命名笔记：收藏里只替换**完全相等**的那一条（不误伤同前缀的兄弟）", async () => {
    const result = await mount();
    useUiStore.getState().setFavorites(["旧名.md", "旧名.md2", "其它.md"]);

    await act(async () => {
      await result.current.renameNote.mutateAsync({
        oldPath: "旧名.md",
        newPath: "新名.md",
        content: "正文",
      });
    });

    expect(useUiStore.getState().favorites).toEqual(["新名.md", "旧名.md2", "其它.md"]);
  });

  it("重命名文件夹：只有 POST /api/folders/rename；收藏与树的路径按前缀级联改写", async () => {
    const result = await mount();
    useUiStore.getState().setFavorites(["第一卷/第一幕/开篇.md", "草稿.md"]);
    useUiStore.getState().setExpandedFolders(["第一卷", "第一卷/第一幕"]);

    await act(async () => {
      await result.current.renameFolder.mutateAsync({ oldPath: "第一卷", newPath: "第二卷" });
    });

    expect(sequence()).toEqual([`POST /api/folders/rename?project_id=${PROJECT}`]);
    expect(bodyOf(`POST /api/folders/rename?project_id=${PROJECT}`)).toEqual({
      oldPath: "第一卷",
      newPath: "第二卷",
    });
    expect(useUiStore.getState().favorites).toEqual(["第二卷/第一幕/开篇.md", "草稿.md"]);
    expect(cachedPaths().folders).toEqual(["第二卷", "第二卷/第一幕"]);
    expect(cachedPaths().notes).toEqual(["第二卷/第一幕/开篇.md", "草稿.md"]);
    // 旧版只改**该目录自身**的展开键，不级联后代（`app.js:11409-11412`）。
    expect(useUiStore.getState().expandedFolders.has("第二卷")).toBe(true);
    expect(useUiStore.getState().expandedFolders.has("第一卷/第一幕")).toBe(true);
    expect(countListRefetches()).toBe(0);
  });

  /**
   * C1 的 **mutation 级**回归：`renameFolder` 的乐观改写必须两处都按旧版的规则走
   * （目录自身等值、后代边界前缀）。上面 `graph.test.ts` 钉的是纯函数，这里钉的是
   * 「`useRenameFolder` 真的调了它」——一个把裸前缀写回 mutation 的实现能通过纯函数测试。
   */
  it("重命名文件夹：兄弟目录不被误伤（改 `第一卷` 不动 `第一卷修订`）", async () => {
    const result = await mount();
    const seeded = cached()!;
    // 造一个**同名前缀**的兄弟目录与一篇同名前缀的笔记——旧版评审给的例子是
    // 「改 `稿` 时 `稿纸` 会变成 `第一卷纸`」，这里用同一形态。
    client.setQueryData(projectKeys.notes(PROJECT), {
      ...seeded,
      folders: [...seeded.folders, "第一卷修订"],
      notes: [...seeded.notes, { path: "第一卷修订.md", name: "第一卷修订", type: "note" }],
    });

    await act(async () => {
      await result.current.renameFolder.mutateAsync({ oldPath: "第一卷", newPath: "第二卷" });
    });

    expect(cachedPaths().folders).toEqual(["第二卷", "第二卷/第一幕", "第一卷修订"]);
    expect(cachedPaths().notes).toEqual(["第二卷/第一幕/开篇.md", "草稿.md", "第一卷修订.md"]);
  });

  it("重命名文件夹：自我延伸只发生一次（`第一卷` → `第一卷修订` 不出现 `修订修订`）", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.renameFolder.mutateAsync({ oldPath: "第一卷", newPath: "第一卷修订" });
    });

    expect(cachedPaths().folders).toEqual(["第一卷修订", "第一卷修订/第一幕"]);
    expect(cachedPaths().notes).toEqual(["第一卷修订/第一幕/开篇.md", "草稿.md"]);
  });

  it("拖拽移动文件夹：同样按等值 + 边界前缀改写（同名前缀的兄弟不动）", async () => {
    const result = await mount();
    const seeded = cached()!;
    // 与旧路径**同名前缀**的兄弟目录：`第一卷/第一幕` 移动时它绝不能被一起改掉。
    client.setQueryData(projectKeys.notes(PROJECT), {
      ...seeded,
      folders: [...seeded.folders, "第一卷/第一幕修订"],
      notes: [...seeded.notes, { path: "第一卷/第一幕修订.md", name: "第一幕修订", type: "note" }],
    });

    await act(async () => {
      await result.current.moveItem.mutateAsync({ path: "第一卷/第一幕", kind: "folder", targetFolder: "" });
    });

    expect(sequence()).toEqual([`POST /api/folders/move?project_id=${PROJECT}`]);
    expect(cachedPaths().folders).toEqual(["第一卷", "第一幕", "第一卷/第一幕修订"]);
    expect(cachedPaths().notes).toEqual(["第一幕/开篇.md", "草稿.md", "第一卷/第一幕修订.md"]);
  });

  it("删除笔记：DELETE 该路径、收藏同步剔除、不重取整树", async () => {
    const result = await mount();
    useUiStore.getState().setFavorites(["草稿.md", "其它.md"]);

    await act(async () => {
      await result.current.deleteNote.mutateAsync("草稿.md");
    });

    expect(sequence()).toEqual([`DELETE /api/notes/${encoded("草稿.md")}?project_id=${PROJECT}`]);
    expect(useUiStore.getState().favorites).toEqual(["其它.md"]);
    expect(cachedPaths().notes).toEqual(["第一卷/第一幕/开篇.md"]);
    expect(countListRefetches()).toBe(0);
  });

  it("删除文件夹：DELETE /api/folders/{整段转义}，收藏与树按前缀收敛", async () => {
    const result = await mount();
    useUiStore.getState().setFavorites(["第一卷/第一幕/开篇.md", "草稿.md"]);
    useUiStore.getState().setExpandedFolders(["第一卷", "第一卷/第一幕"]);

    await act(async () => {
      await result.current.deleteFolder.mutateAsync("第一卷/第一幕");
    });

    // 整段转义（斜杠变 %2F）是旧版 `app.js:11467` 的形态；逐段编码会得到不同的 URL 串。
    expect(sequence()).toEqual([
      `DELETE /api/folders/${encodeURIComponent("第一卷/第一幕")}?project_id=${PROJECT}`,
    ]);
    expect(requestLog()[0].path).toContain("%2F");
    expect(useUiStore.getState().favorites).toEqual(["草稿.md"]);
    expect(cachedPaths().folders).toEqual(["第一卷"]);
    expect(cachedPaths().notes).toEqual(["草稿.md"]);
    expect(useUiStore.getState().expandedFolders.has("第一卷/第一幕")).toBe(false);
    expect(countListRefetches()).toBe(0);
  });

  it("删除媒体：走同一个笔记端点，路径整段转义", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.deleteMedia.mutateAsync("素材/图 1.png");
    });

    expect(sequence()).toEqual([
      `DELETE /api/notes/${encodeURIComponent("素材/图 1.png")}?project_id=${PROJECT}`,
    ]);
    expect(requestLog()[0].path).toContain("%2F");
    expect(countListRefetches()).toBe(0);
  });

  it("拖拽移动笔记：POST /api/notes/move；收藏与缓存路径同步改写", async () => {
    const result = await mount();
    useUiStore.getState().setFavorites(["草稿.md"]);

    await act(async () => {
      await result.current.moveItem.mutateAsync({
        path: "草稿.md",
        kind: "note",
        targetFolder: "第一卷",
      });
    });

    expect(sequence()).toEqual([`POST /api/notes/move?project_id=${PROJECT}`]);
    expect(bodyOf(`POST /api/notes/move?project_id=${PROJECT}`)).toEqual({
      oldPath: "草稿.md",
      newPath: "第一卷/草稿.md",
    });
    expect(useUiStore.getState().favorites).toEqual(["第一卷/草稿.md"]);
    expect(cachedPaths().notes).toContain("第一卷/草稿.md");
    expect(countListRefetches()).toBe(0);
  });

  it("拖拽移动媒体：POST /api/media/move", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.moveItem.mutateAsync({
        path: "素材/图.png",
        kind: "media",
        targetFolder: "",
      });
    });

    expect(sequence()).toEqual([`POST /api/media/move?project_id=${PROJECT}`]);
    expect(bodyOf(`POST /api/media/move?project_id=${PROJECT}`)).toEqual({
      oldPath: "素材/图.png",
      newPath: "图.png",
    });
    expect(countListRefetches()).toBe(0);
  });

  /**
   * **D1 的有意偏离（必须登记在收口记录里）**：旧版拖拽**已展开**的文件夹时会在
   * `this.saveExpandedFolders()`（`app.js:10519`，全仓库无定义）上抛 `TypeError`，
   * 于是 `POST /api/folders/move` **根本不发出**，而本地已经被乐观改过。
   * 新版不搬那个调用 —— 拖拽已展开的目录会**真的移动**。
   *
   * 这条用例把「真的移动了」钉住：一个把 `saveExpandedFolders` 抄回来的实现会红在这里。
   */
  it("拖拽移动文件夹：展开过的目录也要真的移动（D1 有意偏离）", async () => {
    const result = await mount();
    useUiStore.getState().setExpandedFolders(["第一卷", "第一卷/第一幕"]);
    useUiStore.getState().setFavorites(["第一卷/第一幕/开篇.md"]);

    await act(async () => {
      await result.current.moveItem.mutateAsync({
        path: "第一卷/第一幕",
        kind: "folder",
        targetFolder: "",
      });
    });

    expect(sequence()).toEqual([`POST /api/folders/move?project_id=${PROJECT}`]);
    expect(bodyOf(`POST /api/folders/move?project_id=${PROJECT}`)).toEqual({
      oldPath: "第一卷/第一幕",
      newPath: "第一幕",
    });
    // 收藏按前缀级联改写（`app.js:10507-10515`，那里的 oldPrefix 自带尾斜杠）。
    expect(useUiStore.getState().favorites).toEqual(["第一幕/开篇.md"]);
    // 展开键只改**该目录自身**（旧版 `wasExpanded` 分支，`app.js:10516-10519`）。
    expect(useUiStore.getState().expandedFolders.has("第一幕")).toBe(true);
    expect(useUiStore.getState().expandedFolders.has("第一卷/第一幕")).toBe(false);
    expect(countListRefetches()).toBe(0);
  });

  it("拖拽移动到原目录：旧版的 no-op 短路，一个请求都不发", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.moveItem.mutateAsync({
        path: "第一卷/第一幕/开篇.md",
        kind: "note",
        targetFolder: "第一卷/第一幕",
      });
    });

    // 旧版 `if (newPath === draggedPath) return;`（app.js:10551）：路径没变就什么都不做。
    expect(sequence()).toEqual([]);
    expect(countListRefetches()).toBe(0);
  });

  it("拖拽移动文件夹到自身/子目录：原地拒绝，一个请求都不发，且不重取", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.moveItem
        .mutateAsync({ path: "第一卷", kind: "folder", targetFolder: "第一卷/第一幕" })
        .catch(() => undefined);
    });

    expect(sequence(), "本地守卫在发请求之前拒绝（旧版 app.js:10489-10493）").toEqual([]);
    expect(countListRefetches(), "本地拒绝没有本地改动要回滚，也不该重取整树").toBe(0);
    expect(useUiStore.getState().panelError).toBe(sentinel(MOVE_INTO_SELF));
  });

  it("拖拽移动失败：回滚缓存 + 一次整树重取 + panelError 取服务端 detail", async () => {
    const result = await mount();
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = String(init?.method ?? "GET").toUpperCase();
      if (method === "POST" && url.pathname === "/api/notes/move") {
        return json({ detail: "Both oldPath and newPath required" }, 400);
      }
      if (isListRequest(url, method)) return json(SEEDED_LIST);
      return json(DOCUMENT);
    });

    await act(async () => {
      await result.current.moveItem
        .mutateAsync({ path: "草稿.md", kind: "note", targetFolder: "第一卷" })
        .catch(() => undefined);
    });

    expect(useUiStore.getState().panelError).toBe("Both oldPath and newPath required");
    await waitFor(() => expect(cachedPaths().notes).toEqual(["第一卷/第一幕/开篇.md", "草稿.md"]));
    await waitFor(() => expect(countListRefetches()).toBe(1));
  });

  /**
   * 旧版 `renameNote`（`app.js:12023`）**不看** DELETE 的结果——`await fetch(oldPath, {method:'DELETE'})`
   * 之后直接离开 try 块。把它当错误会让「POST 已经成功」的一次改名被回滚、并多打一条
   * `GET /api/notes`（oracle 的 onlyInNext）。
   */
  it("重命名笔记：DELETE 返回非 2xx 不算失败（不回滚、不重取、无 panelError）", async () => {
    const result = await mount();
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = String(init?.method ?? "GET").toUpperCase();
      if (method === "DELETE") return json({ detail: "Not found" }, 404);
      if (isListRequest(url, method)) return json(SEEDED_LIST);
      return json(DOCUMENT);
    });

    await act(async () => {
      await result.current.renameNote.mutateAsync({
        oldPath: "第一卷/旧名.md",
        newPath: "第一卷/新名.md",
        content: "正文",
      });
    });

    expect(result.current.renameNote.isError, "DELETE 的 404 不算失败").toBe(false);
    expect(useUiStore.getState().panelError).toBe("");
    expect(countListRefetches(), "成功后不得重取整树").toBe(0);
  });

  it("重命名笔记：DELETE 的网络层失败仍然算失败（旧版也会 catch 到）", async () => {
    const result = await mount();
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = String(init?.method ?? "GET").toUpperCase();
      if (method === "DELETE") throw new TypeError("Failed to fetch");
      if (isListRequest(url, method)) return json(SEEDED_LIST);
      return json(DOCUMENT);
    });

    await act(async () => {
      await result.current.renameNote
        .mutateAsync({ oldPath: "旧名.md", newPath: "新名.md", content: "正文" })
        .catch(() => undefined);
    });

    expect(useUiStore.getState().panelError).toBe("Failed to fetch");
    await waitFor(() => expect(countListRefetches()).toBe(1));
  });

  /**
   * 拖拽失败的文案按旧版分档：服务端 `detail` 优先，否则回落**按条目类型**的固定文案
   * （`app.js:10533`/`:10577-10578` 的三个 key）。用 `serverMessage` 会拿到 api-client 的
   * 泛化 message，那既不是服务端原因、也不是旧版文案。
   */
  it("拖拽移动失败：没有 detail 时按条目类型回落 move.failed_*（三个 key 各自对号）", async () => {
    installSentinelDictionary([MOVE_INTO_SELF, "move.failed_note", "move.failed_folder", "move.failed_media"]);
    const result = await mount();
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = String(init?.method ?? "GET").toUpperCase();
      if (method === "POST" && url.pathname.includes("/move")) return json({}, 400);
      if (isListRequest(url, method)) return json(SEEDED_LIST);
      return json(DOCUMENT);
    });

    const cases: Array<[MoveKind, string, string]> = [
      ["note", "第一卷/第一幕/开篇.md", "move.failed_note"],
      ["media", "素材/图.png", "move.failed_media"],
      ["folder", "第一卷/第一幕", "move.failed_folder"],
    ];
    for (const [kind, path, key] of cases) {
      await act(async () => {
        await result.current.moveItem
          .mutateAsync({ path, kind, targetFolder: "" })
          .catch(() => undefined);
      });
      expect(useUiStore.getState().panelError, `${kind} 的回落文案`).toBe(sentinel(key));
    }
  });

  /**
   * 新建笔记只展开**直接父目录**（旧版 `app.js:11234-11235` 只 `add(folderPart)`）。
   * 用 `expandFolderForNote` 会把整条祖先链都展开——对多层目录而言是多的那一层。
   */
  it("新建笔记只展开直接父目录，不展开整条祖先链", async () => {
    const result = await mount();

    await act(async () => {
      await result.current.createNote.mutateAsync("第一卷/第一幕/新章.md");
    });

    const expanded = useUiStore.getState().expandedFolders;
    expect(expanded.has("第一卷/第一幕")).toBe(true);
    expect(expanded.has("第一卷"), "祖先目录不在旧版的展开范围内").toBe(false);
  });

  it("删除失败也留文本：ApiError 没有 detail 时回落到 api-client 的 message", async () => {
    const result = await mount();
    fetchMock.mockImplementation(async (input: string, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = String(init?.method ?? "GET").toUpperCase();
      if (method === "DELETE") throw new ApiError(500, "StoryIDE API request failed (500)", null, null);
      if (isListRequest(url, method)) return json(SEEDED_LIST);
      return json(DOCUMENT);
    });

    await act(async () => {
      await result.current.deleteNote.mutateAsync("草稿.md").catch(() => undefined);
    });

    expect(useUiStore.getState().panelError).toBe("StoryIDE API request failed (500)");
  });

  // ── fix pass 5：会话侧镜像旧版对 currentNote 的改写 ──────────────────────────

  /** 走生产路径打开一篇（注入 reader），并注入一个 saver 以便观察保存目标。 */
  async function openInSession(path: string, content: string) {
    const { setDocumentReaderForTests, resetDocumentReaderForTests } = await import("@app/state/document-session");
    setDocumentReaderForTests(async () => ({ content }));
    useDocumentSessionStore.getState().requestOpen(PROJECT, path);
    for (let i = 0; i < 20 && useDocumentSessionStore.getState().getActive()?.path !== path; i += 1) {
      await Promise.resolve();
    }
    resetDocumentReaderForTests();
    expect(useDocumentSessionStore.getState().getActive()?.path).toBe(path);
  }

  it("删除当前打开的笔记：会话关闭，挂起的自动保存不会再往已删除的路径发 POST", async () => {
    const view = await mount(); // 先挂载（`mount` 内部用 waitFor，必须在真实定时器下跑）
    vi.useFakeTimers();
    try {
      await openInSession("草稿.md", "草稿正文");
      useDocumentSessionStore.getState().edit("改过");
      const saver = vi.fn().mockResolvedValue({ revisionId: null });
      useDocumentSessionStore.getState().setDocumentSaver(saver);
      useDocumentSessionStore.getState().scheduleAutosave(); // 1 秒后本来要写一次

      await act(async () => {
        await view.current.deleteNote.mutateAsync("草稿.md");
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_200);
      });
      // **最重要的一条**：那条挂起的定时器不得往已删除的路径发 POST（等于把刚删掉的文件写回来）。
      // 去掉「删除即关闭会话」这一步，这里就会红在这条断言上。
      expect(saver).not.toHaveBeenCalled();
      // 以及它的直接原因：旧版 `app.js:12059` 删除打开的那篇会把 `currentNote` 置空。
      expect(useDocumentSessionStore.getState().getActive()).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("删除包含当前文档的目录：同样关闭会话（旧版 app.js:11461 按前缀判）", async () => {
    const view = await mount();
    await openInSession("第一卷/第一幕/开篇.md", "开篇正文");
    await act(async () => {
      await view.current.deleteFolder.mutateAsync("第一卷");
    });
    expect(useDocumentSessionStore.getState().getActive()).toBeNull();
  });

  it("改名打开中的笔记：会话就地改键，草稿仍在、保存打到新路径", async () => {
    const view = await mount();
    await openInSession("草稿.md", "原稿");
    useDocumentSessionStore.getState().edit("作者的修改");
    await act(async () => {
      await view.current.renameNote.mutateAsync({ oldPath: "草稿.md", newPath: "序章.md", content: "作者的修改" });
    });
    const active = useDocumentSessionStore.getState().getActive();
    expect(active?.path).toBe("序章.md");
    expect(active?.draft).toBe("作者的修改");
    expect(active?.dirty).toBe(true);
    // 保存打到**新**路径（旧实现会打到已经不存在的 `草稿.md`）。
    const saver = vi.fn().mockResolvedValue({ revisionId: null });
    useDocumentSessionStore.getState().setDocumentSaver(saver);
    useDocumentSessionStore.getState().saveNow();
    expect(saver).toHaveBeenCalledWith({ projectId: PROJECT, path: "序章.md" }, "作者的修改");
  });

  it("移动包含当前文档的目录：会话路径级联改写（兄弟目录不动）", async () => {
    const view = await mount();
    await openInSession("第一卷/第一幕/开篇.md", "开篇正文");
    await act(async () => {
      await view.current.moveItem.mutateAsync({ path: "第一卷", kind: "folder", targetFolder: "第二卷" });
    });
    const active = useDocumentSessionStore.getState().getActive();
    expect(active?.path).toBe("第二卷/第一卷/第一幕/开篇.md");
    expect(active?.draft).toBe("开篇正文");
  });
});
