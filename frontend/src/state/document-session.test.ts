import { waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import sessionSource from "./document-session?raw";
import {
  DEFAULT_AUTOSAVE_DELAY_MS,
  cancelAutosaveForTests,
  documentKey,
  documentStatus,
  getAutosaveDelayMs,
  hydrateAutosaveDelay,
  notePathFromLocation,
  noteUrl,
  resetAutosaveDelayForTests,
  resetDocumentReaderForTests,
  selectActive,
  setDocumentReaderForTests,
  useDocumentSessionStore,
  type DocumentReadResult,
} from "./document-session";

/**
 * 全部源码（`?raw`），给 `projectKeys.note(` 的符号扫描用。
 *
 * 用 `import.meta.glob` 而不是手写文件清单：清单会漂移，而漂移的后果是「扫描面变小、
 * 断言永远绿」——正是这条断言要防的那种失败。`eager` 让它在收集阶段就把源码读成字符串。
 */
const ALL_SOURCES = import.meta.glob("/src/**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

/**
 * 去掉注释。**逐字符扫描而不是正则替换**：正则版本有两个会「失败开口」的形状——
 * 字符串里的 `//`（例如 `"https://…"`）会把同一行后半截当成注释删掉；
 * 而 glob 串里的 `/*` 会被当成块注释起点、把一大段代码吃掉。两者都会让真正的调用方
 * **被藏起来**（断言于是永远不会红）。这里只在字符串字面量之外识别注释。
 */
export function stripComments(source: string): string {
  let out = "";
  let i = 0;
  while (i < source.length) {
    const ch = source[i];
    const next = source[i + 1];
    if (ch === "/" && next === "/") {
      while (i < source.length && source[i] !== "\n") i += 1;
      continue;
    }
    if (ch === "/" && next === "*") {
      i += 2;
      while (i < source.length && !(source[i] === "*" && source[i + 1] === "/")) i += 1;
      i += 2;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      const quote = ch;
      out += ch;
      i += 1;
      while (i < source.length && source[i] !== quote) {
        if (source[i] === "\\") {
          out += source[i];
          i += 1;
        }
        if (i < source.length) {
          out += source[i];
          i += 1;
        }
      }
      if (i < source.length) {
        out += source[i];
        i += 1;
      }
      continue;
    }
    out += ch;
    i += 1;
  }
  return out;
}

/**
 * 找出 `projectKeys.note(` 的调用方。
 *
 * 豁免两类文件：
 * - `state/query-keys.ts`：定义处；
 * - `*.test.ts(x)`：规则约束的是**运行期代码**，而且本文件的检测器夹具里就写着这个符号，
 *   不豁免会把断言变成自指（「扫描到自己」）。
 */
export function findNoteKeyCallers(sources: Record<string, string>): string[] {
  return Object.entries(sources)
    .filter(([file]) => !file.endsWith("/state/query-keys.ts") && !/\.test\.tsx?$/.test(file))
    .filter(([, source]) => stripComments(source).includes("projectKeys.note("))
    .map(([file]) => file);
}

describe("projectKeys.note 的调用方扫描器（夹具：证明上面那条断言抓得住）", () => {
  it("真正的调用被抓住（含 getQueryData / fetchQuery 这类不含 useQuery 的形态）", () => {
    expect(findNoteKeyCallers({ "/src/a.ts": 'const q = projectKeys.note("p1", "x.md");' })).toEqual(["/src/a.ts"]);
    expect(
      findNoteKeyCallers({ "/src/b.ts": "queryClient.getQueryData(projectKeys.note(p, x))" }),
    ).toEqual(["/src/b.ts"]);
  });

  it("定义处与测试文件豁免，注释里提到符号不算调用方", () => {
    expect(findNoteKeyCallers({ "/src/state/query-keys.ts": "note: (p, x) => projectKeys.note(" })).toEqual([]);
    expect(findNoteKeyCallers({ "/src/a.test.ts": "projectKeys.note(" })).toEqual([]);
    expect(findNoteKeyCallers({ "/src/c.ts": "// 不许写 projectKeys.note(\nconst a = 1;" })).toEqual([]);
    expect(findNoteKeyCallers({ "/src/d.ts": "/* 别用 projectKeys.note( */" })).toEqual([]);
  });

  it("去注释器不会「失败开口」：字符串里的 // 与 glob 里的 /* 都不得吞掉后面的真调用", () => {
    // 夹具必须**真的能把调用藏起来**，否则这条断言对旧实现也成立（等于白写）：
    // - 行注释形状：调用必须在**同一行的 `//` 之后**——正则版 `\/\/.*$` 会把该行后半截删掉；
    // - 块注释形状：glod 串里的 `/*` 之后必须**再出现一个 `*/`**，正则版
    //   `\/\*[\s\S]*?\*\/` 才会把两者之间的代码整段吃掉（含那次真调用）。
    const sameLineHidden = 'const u = "https://x"; const q = projectKeys.note(p, x);';
    const eager = [
      'const glob = "/src/**";',
      'const q = projectKeys.note("p1", "x.md");',
      '/* 一段普通注释 */',
    ].join("\n");
    expect(findNoteKeyCallers({ "/src/e.ts": sameLineHidden })).toEqual(["/src/e.ts"]);
    expect(findNoteKeyCallers({ "/src/h.ts": eager })).toEqual(["/src/h.ts"]);
    // 反向：注释里的符号（行注释与块注释）都不得被当成调用方。
    expect(findNoteKeyCallers({ "/src/f.ts": "/* projectKeys.note( */\n// projectKeys.note(" })).toEqual([]);
    // 字符串里带符号的形态（本文件自己就有这种夹具）应当被找到——说明它没被当成注释删掉。
    expect(findNoteKeyCallers({ "/src/g.tsx": 'it("projectKeys.note( 的调用方", () => {});' })).toEqual([
      "/src/g.tsx",
    ]);
  });
});

/**
 * 走**生产路径**打开一篇文档：`requestOpen` + 注入的读取实现，等正文落地。
 *
 * 这一层是刻意保留的：store 不再暴露「直接塞一份正文」的 `open()`——它与线上路径已经
 * 漂移（线上走 `startRead` → `applyReadResult`，而且被动落地**不改 activeKey**），
 * 因此测试也必须走同一条路，否则测试会为一条死方法背书（二审 C 条）。
 */
async function openDocument(
  projectId: string,
  path: string,
  content: string,
  revisionId: string | null = null,
): Promise<void> {
  setDocumentReaderForTests(async () => ({ content, revisionId }));
  store().requestOpen(projectId, path);
  // 刷新微任务让读取落地。**刻意不用 `waitFor`**：它在假定时器下会挂住（那几条自动保存
  // 用例整段跑在假定时器里），于是「打开一篇文档」这个前置步骤会变成 5 秒超时。
  for (let i = 0; i < 20 && store().getActive()?.draft !== String(content ?? ""); i += 1) {
    await Promise.resolve();
  }
  // 断言仍然在：读取没落地就必须红，而不是静默继续（前置步骤失败会污染后面所有断言）。
  expect(store().getActive()?.draft).toBe(String(content ?? ""));
  resetDocumentReaderForTests();
}

const store = () => useDocumentSessionStore.getState();

describe("document-session", () => {
  beforeEach(() => {
    store().resetForTests();
    // 读取实现与防抖延时都是**模块级**状态，`resetForTests()` 清不掉它们。
    resetDocumentReaderForTests();
    resetAutosaveDelayForTests();
  });

  it("打开文档后 draft 就是内容，未编辑时不算脏", async () => {
    await openDocument("p1", "开篇.md", "正文", "rev-1");
    expect(store().getActive()?.draft).toBe("正文");
    expect(store().getActive()?.dirty).toBe(false);
    expect(store().getActive()?.status).toBe("ready");
  });

  it("编辑置脏；保存成功后回到干净并记住新 revision", async () => {
    await openDocument("p1", "开篇.md", "正文");
    store().edit("正文（改）");
    expect(store().getActive()?.dirty).toBe(true);
    const { request } = store().beginSave()!;
    store().completeSave(request, { revisionId: "rev-2" });
    expect(store().getActive()?.dirty).toBe(false);
    expect(store().getActive()?.status).toBe("saved");
    expect(store().getActive()?.sourceRevision).toBe("rev-2");
    expect(store().getActive()?.savedContent).toBe("正文（改）");
  });

  it("迟到保存不得覆盖更新的草稿（硬纪律 3 的会话级证据）", async () => {
    await openDocument("p1", "开篇.md", "一");
    store().edit("二");
    const first = store().beginSave()!;
    store().edit("三"); // 作者继续打字
    store().completeSave(first.request, { revisionId: "rev-2" });
    expect(store().getActive()?.draft).toBe("三");
    expect(store().getActive()?.dirty).toBe(true);
    expect(store().getActive()?.status).toBe("unsaved");
  });

  it("切换项目时迟到响应被丢弃——key 不同即拒绝", async () => {
    await openDocument("p1", "开篇.md", "一");
    store().edit("二");
    const request = store().beginSave()!.request;
    store().close();
    await openDocument("p2", "开篇.md", "另一个项目的内容");
    store().completeSave(request, { revisionId: "rev-2" });
    expect(store().getActive()?.draft).toBe("另一个项目的内容");
    expect(store().getActive()?.sourceRevision).toBeNull();
  });

  it("保存失败进入 error 并保留草稿；未知结果进入 unknown（不伪造成成功）", async () => {
    await openDocument("p1", "开篇.md", "一");
    store().edit("二");
    const request = store().beginSave()!.request;
    // failSave 按**请求归属**：必须带上这次保存的 CAS 凭据。
    store().failSave(request, new Error("断网"));
    expect(store().getActive()?.status).toBe("error");
    expect(store().getActive()?.draft).toBe("二");
    const second = store().beginSave()!.request;
    store().failSave(second, undefined, "unknown");
    expect(store().getActive()?.status).toBe("unknown");
  });

  it("草稿按 (projectId, path) 留存：切走再切回不丢稿", async () => {
    await openDocument("p1", "开篇.md", "一");
    store().edit("未保存的修改");
    await openDocument("p1", "第二幕.md", "另一篇");
    // 再打开同一篇：**已有正文就不重读**（读取都不该发生），草稿原样保留。
    const read = vi.fn().mockResolvedValue({ content: "服务端版本" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    resetDocumentReaderForTests();
    expect(read).not.toHaveBeenCalled();
    expect(store().getActive()?.draft).toBe("未保存的修改");
    expect(store().getActive()?.dirty).toBe(true);
  });

  it("请求打开后正文尚未到达：文档是「打开中」，不冒充空文档", async () => {
    let release!: (value: DocumentReadResult) => void;
    setDocumentReaderForTests(() => new Promise<DocumentReadResult>((resolve) => {
      release = resolve;
    }));
    store().requestOpen("p1", "开篇.md");
    expect(selectActive(store())?.document).toBeNull();
    expect(store().getActive()?.status).toBe("loading");
    // 空文档与「还没读到」必须可区分：拿到内容前不得给出可编辑的空白正文。
    expect(store().getActive()).not.toBeNull();
    release({ content: "服务端正文", revisionId: "rev-1" });
    await waitFor(() => expect(store().getActive()?.draft).toBe("服务端正文"));
  });

  it("打开失败：进入 error 且原因可读", async () => {
    setDocumentReaderForTests(async () => {
      throw new Error("读取失败");
    });
    store().requestOpen("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.status).toBe("error"));
    expect(store().getActive()?.error).toBeInstanceOf(Error);
    // 用条目本身断言「没有正文」，而不是投影：`getActive()` 的投影里没有 `document` 字段
    // （它给的是 draft/dirty/status 这些展示用的量）。
    expect(selectActive(store())?.document).toBeNull();
  });

  // ── 二审 A：读取失败必须可重试 ──────────────────────────────────────────────

  it("读取失败后**再打开同一篇会重试**（第二次真的发请求），成功后错误消失", async () => {
    const read = vi
      .fn()
      .mockRejectedValueOnce(new Error("断网"))
      .mockResolvedValueOnce({ content: "重试成功的正文", revisionId: "rev-2" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.status).toBe("error"));
    expect(read).toHaveBeenCalledTimes(1);

    // 用户再点一次（或切走再切回、或前进后退回来）：旧版每次 `loadNote` 都会重新 fetch，
    // 所以这里必须**再发一次**——「整个会话内不再重试」会让这篇文档只能靠刷新页面恢复。
    store().requestOpen("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.draft).toBe("重试成功的正文"));
    expect(read).toHaveBeenCalledTimes(2);
    expect(store().getActive()?.status).toBe("ready");
    expect(store().getActive()?.error).toBeNull();
  });

  it("失败后**切走再切回**同样会重试（不是只有「第一次打开」才算数）", async () => {
    const read = vi
      .fn()
      .mockRejectedValueOnce(new Error("断网"))
      .mockResolvedValueOnce({ content: "第二幕" })
      .mockResolvedValueOnce({ content: "开篇的重试结果" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.status).toBe("error"));
    store().requestOpen("p1", "第二幕.md");
    await waitFor(() => expect(store().getActive()?.draft).toBe("第二幕"));
    store().requestOpen("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.draft).toBe("开篇的重试结果"));
    expect(read).toHaveBeenCalledTimes(3);
  });

  it("挂住的读取可以由用户重新打开来救（不是永远 loading）", async () => {
    const read = vi
      .fn()
      .mockReturnValueOnce(new Promise<DocumentReadResult>(() => {})) // 永远不落地（没有超时）
      .mockResolvedValueOnce({ content: "第二次读到了" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    expect(store().getActive()?.status).toBe("loading");
    // 用户再点一次：**照发**（旧版每次 loadNote 都 fetch）。若这里复用了那条挂住的请求，
    // 这篇文档就永远停在「打开中」，只能刷新页面。
    store().requestOpen("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.draft).toBe("第二次读到了"));
    expect(read).toHaveBeenCalledTimes(2);
  });

  it("旧响应后到：只认**最新**的那次读取（挂住的那条落地时不得覆盖新内容）", async () => {
    const pending: Array<(value: DocumentReadResult) => void> = [];
    setDocumentReaderForTests(() => new Promise<DocumentReadResult>((resolve) => {
      pending.push(resolve);
    }));
    store().requestOpen("p1", "开篇.md"); // 第 1 次读取：挂住
    store().requestOpen("p1", "开篇.md"); // 用户再点一次 → 第 2 次读取
    pending[1]({ content: "最新一次读到的内容" });
    await waitFor(() => expect(store().getActive()?.draft).toBe("最新一次读到的内容"));
    // 第 1 次（更旧的那条）现在才落地：必须被生成令牌挡掉，否则会把新内容换回旧的。
    pending[0]({ content: "旧的迟到内容" });
    await Promise.resolve();
    expect(store().getActive()?.draft).toBe("最新一次读到的内容");
  });

  it("没有活动文档时 edit/beginSave/completeSave/failSave/saveNow/scheduleAutosave 都是 no-op（不抛、不造文档）", () => {
    expect(store().beginSave()).toBeNull();
    expect(() => store().edit("x")).not.toThrow();
    expect(() =>
      store().completeSave({ documentRefId: "p1::开篇.md", editVersion: 1, snapshot: { body: "x" } }, {}),
    ).not.toThrow();
    expect(() =>
      store().failSave({ documentRefId: "p1::开篇.md", editVersion: 1, snapshot: { body: "x" } }, new Error("断网")),
    ).not.toThrow();
    expect(() => store().saveNow()).not.toThrow();
    expect(() => store().scheduleAutosave()).not.toThrow();
    expect(selectActive(store())).toBeNull();
    expect(store().getActive()).toBeNull();
    cancelAutosaveForTests();
  });

  it("保存期间继续打字：状态是 unsaved 而不是 saving（迟到响应不把 UI 拨回「保存中」）", async () => {
    await openDocument("p1", "开篇.md", "一");
    store().edit("二");
    expect(store().getActive()?.status).toBe("unsaved");
    store().beginSave();
    // 无并发编辑时「保存中」可达——否则这条状态永远显示不出来，saving 态就是死代码。
    expect(store().getActive()?.status).toBe("saving");
    store().edit("三");
    expect(store().getActive()?.status).toBe("unsaved");
  });

  it("close 只清 activeKey：Map 里的草稿保留，切回同一篇仍是同一份状态", async () => {
    await openDocument("p1", "开篇.md", "一");
    store().edit("草稿");
    const before = selectActive(store());
    store().close();
    expect(selectActive(store())).toBeNull();
    expect(store().getActive()).toBeNull();
    store().requestOpen("p1", "开篇.md");
    expect(selectActive(store())).toBe(before);
    expect(store().getActive()?.draft).toBe("草稿");
  });

  it("同 path 不同 project 是两篇文档（key 含 projectId，串稿在结构上不可能）", async () => {
    await openDocument("p1", "开篇.md", "项目一的正文");
    await openDocument("p2", "开篇.md", "项目二的正文");
    expect(documentKey("p1", "开篇.md")).not.toBe(documentKey("p2", "开篇.md"));
    expect(store().getActive()?.draft).toBe("项目二的正文");
    store().requestOpen("p1", "开篇.md");
    expect(store().getActive()?.draft).toBe("项目一的正文");
  });

  it("selectActive 的引用稳定：无关的状态变更不得换掉 entry 对象（React 订阅的前提）", async () => {
    await openDocument("p1", "开篇.md", "一");
    const first = selectActive(store());
    await openDocument("p1", "第二幕.md", "另一篇");
    // `documentStatus` 是纯函数；订阅方拿到的是**entry 引用**，否则每次 set 都会让
    // useSyncExternalStore 认为快照变了 → 无限重渲染（zustand v5 用 Object.is 比较）。
    expect(selectActive(store())).not.toBe(first);
    store().requestOpen("p1", "开篇.md");
    expect(selectActive(store())).toBe(first);
    expect(documentStatus(selectActive(store())!)).toBe("ready");
  });

  it("deep-link 调用方带 dedupeInFlight：同一次挂载里的两次 requestOpen 只发一条", async () => {
    const read = vi.fn().mockResolvedValue({ content: "服务端正文" });
    setDocumentReaderForTests(read);
    // StrictMode 下深链接 effect 会跑两遍，而旧版由 URL 进入时只发一条 GET。
    store().requestOpen("p1", "开篇.md", { dedupeInFlight: true });
    store().requestOpen("p1", "开篇.md", { dedupeInFlight: true });
    await waitFor(() => expect(store().getActive()?.draft).toBe("服务端正文"));
    expect(read).toHaveBeenCalledTimes(1);
    expect(read).toHaveBeenCalledWith("p1", "开篇.md");
  });

  it("迟到的读取只落在自己的 key 上，**不把当前文档拨回去**（切走之后响应才回来）", async () => {
    const pending = new Map<string, (value: { content: string }) => void>();
    const read = vi.fn((_projectId: string, path: string) =>
      new Promise<{ content: string }>((resolve) => {
        pending.set(path, resolve);
      }),
    );
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    store().requestOpen("p1", "第二幕.md"); // 作者立刻切走
    // 两篇**不同**的文档 ⇒ 两条请求。
    expect(read).toHaveBeenCalledTimes(2);
    expect(store().getActive()?.path).toBe("第二幕.md");
    pending.get("开篇.md")!({ content: "开篇的服务端正文" });
    await waitFor(() => expect(store().getActive()?.draft).toBe(""));
    // 当前文档仍是第二幕（被动的读取结果不许改 activeKey——否则「切走」白做，
    // 第二幕的编辑面还会被开篇的内容顶掉）；
    expect(store().getActive()?.path).toBe("第二幕.md");
    // 开篇那份内容落在它自己的条目上，切回去就能用。
    store().requestOpen("p1", "开篇.md");
    expect(store().getActive()?.draft).toBe("开篇的服务端正文");
  });

  // ── fix pass 5：带正文打开 / 404 清空 / 改名改键 ─────────────────────────────

  it("openWithContent：正文已在手上就不再读一次（新建笔记那条 POST→GET 各一次的依据）", async () => {
    const read = vi.fn().mockResolvedValue({ content: "不该被读到" });
    setDocumentReaderForTests(read);
    store().openWithContent("p1", "新章.md", "# 新章", "rev-7");
    expect(store().getActive()?.path).toBe("新章.md");
    expect(store().getActive()?.draft).toBe("# 新章");
    expect(store().getActive()?.sourceRevision).toBe("rev-7");
    expect(store().getActive()?.dirty).toBe(false);
    // **关键**：一次读取都不发（mutation 的 `POST` 之后那条 `GET` 已经把正文带回来了）。
    expect(read).not.toHaveBeenCalled();
    // 回落候选也要跟着设：之后若打开别篇而它还没读到，定时器要能写回这一篇。
    expect(useDocumentSessionStore.getState().lastActiveWithDocument).toBe("p1::新章.md");
  });

  it("openWithContent：已有草稿的条目不会被覆盖（与 requestOpen 同一条规则）", async () => {
    await openDocument("p1", "新章.md", "原稿");
    store().edit("作者的修改");
    store().openWithContent("p1", "新章.md", "服务端版本");
    expect(store().getActive()?.draft).toBe("作者的修改");
    expect(store().getActive()?.dirty).toBe(true);
  });

  it("404 打开：清掉当前文档与回落候选（旧版 app.js:10610 把 currentNote 置空）", async () => {
    const { ApiError } = await import("@app/services/api-client");
    await openDocument("p1", "A.md", "A 的正文");
    store().edit("A 改过");
    expect(useDocumentSessionStore.getState().lastActiveWithDocument).toBe("p1::A.md");
    setDocumentReaderForTests(async () => {
      throw new ApiError(404, "not found", null, { detail: "not found" });
    });
    store().requestOpen("p1", "缺失.md");
    await waitFor(() => expect(store().getActive()).toBeNull());
    // 两处都清空（旧版清的是 `currentNote`）⇒ 那条挂起的定时器触发时无事可做。
    expect(useDocumentSessionStore.getState().activeKey).toBe("");
    expect(useDocumentSessionStore.getState().lastActiveWithDocument).toBe("");
    resetDocumentReaderForTests();
  });

  it("500 打开**不清**当前文档（只有 404 才是「这篇不存在」）", async () => {
    const { ApiError } = await import("@app/services/api-client");
    await openDocument("p1", "A.md", "A 的正文");
    setDocumentReaderForTests(async () => {
      throw new ApiError(500, "boom", null, { detail: "boom" });
    });
    store().requestOpen("p1", "B.md");
    await waitFor(() => expect(store().getActive()?.status).toBe("error"));
    // 失败的是 B，但它仍是「当前文档」：错误可见、可重试（旧版只有 404 才早退回首页）。
    expect(store().getActive()?.path).toBe("B.md");
    expect(useDocumentSessionStore.getState().lastActiveWithDocument).toBe("p1::A.md");
    resetDocumentReaderForTests();
  });

  it("rekeyPaths：改名后就地换键，草稿保留、后续保存打到**新**路径", async () => {
    await openDocument("p1", "草稿.md", "原稿");
    store().edit("作者的修改");
    await openDocument("p1", "别篇.md", "别篇正文"); // 会话里放第二篇，确认它不被动
    store().requestOpen("p1", "草稿.md");
    expect(store().getActive()?.path).toBe("草稿.md");
    // 与 graph.ts 的两条规则同源的 mapper（store 不复制规则）。
    store().rekeyPaths((path) => (path === "草稿.md" ? "序章.md" : path));
    expect(store().getActive()?.path).toBe("序章.md");
    expect(store().getActive()?.draft).toBe("作者的修改"); // 草稿没丢
    expect(store().getActive()?.dirty).toBe(true);
    expect(useDocumentSessionStore.getState().lastActiveWithDocument).toBe("p1::序章.md");
    // 保存打到新路径（CAS 凭据也换成新键——否则 completeSave 找不到拥有者条目）。
    const saver = vi.fn().mockResolvedValue({ revisionId: "rev-9" });
    store().setDocumentSaver(saver);
    store().saveNow();
    expect(saver).toHaveBeenCalledWith({ projectId: "p1", path: "序章.md" }, "作者的修改");
    await waitFor(() => expect(store().getActive()?.status).toBe("saved"));
    // 另一篇不受影响。
    store().requestOpen("p1", "别篇.md");
    expect(store().getActive()?.draft).toBe("别篇正文");
    // 旧键已经不在了。
    expect(useDocumentSessionStore.getState().entries.has("p1::草稿.md")).toBe(false);
  });

  /**
   * **撞名不覆盖**：目标键已被另一条会话占用时，改键必须**跳过**那一条。
   * `Map.set` 是静默覆盖，后果是另一篇文档的内存草稿**无声消失**——作者切回去才发现
   * 改动没了（服务端那条路径不存在，草稿只活在内存里）。可达路径很窄（把笔记拖进一个
   * 已有同名笔记的目录，服务端也会覆盖那个文件），但代价是别人的未保存内容。
   */
  it("rekeyPaths：目标键已被占用时跳过，双方的条目与草稿都还在", async () => {
    await openDocument("p1", "草稿.md", "草稿正文");
    store().edit("草稿的未保存修改");
    await openDocument("p1", "序章.md", "序章正文");
    store().edit("序章的未保存修改");

    // 把「草稿.md」改键到已被「序章.md」占用的那个键上。
    store().rekeyPaths((path) => (path === "草稿.md" ? "序章.md" : path));

    const entries = useDocumentSessionStore.getState().entries;
    const draftOf = (key: string) => String(entries.get(key)?.document?.snapshot.body ?? "");
    expect(entries.has("p1::草稿.md"), "撞名时保持旧键，不覆盖目标").toBe(true);
    expect(draftOf("p1::草稿.md")).toBe("草稿的未保存修改");
    expect(draftOf("p1::序章.md"), "被撞的那条不许被动").toBe("序章的未保存修改");
    expect(entries.size, "只应有这两条").toBe(2);
  });

  it("rekeyPaths：mapper 返回原值表示不受影响（兄弟目录/未命中都不动）", async () => {
    await openDocument("p1", "第一卷/开篇.md", "第一卷正文");
    await openDocument("p1", "第二卷/开篇.md", "第二卷正文");
    // 移动「第一卷」→「幕一」：只有前缀命中的那条被改写（与 graph.ts 的边界规则同源）。
    store().rekeyPaths((path) =>
      path === "第一卷/开篇.md" ? "幕一/开篇.md" : path,
    );
    const entries = useDocumentSessionStore.getState().entries;
    expect(entries.has("p1::幕一/开篇.md")).toBe(true);
    expect(entries.has("p1::第二卷/开篇.md")).toBe(true);
    expect(entries.has("p1::第一卷/开篇.md")).toBe(false);
  });

  /**
   * **改键后必须重新武装读取**：首读还在飞时改名/移动，`applyReadResult` 会按**旧键**
   * 找条目、找不到就返回 → 条目永远停在 `loading`（编辑面一直转圈），直到作者再点一次。
   * 这里让读取可控地"慢"，在它落地之前改键，断言最终正文落在**新键**上。
   */
  it("rekeyPaths：首读仍在飞时改键，读取重新武装并落到新键", async () => {
    // 可控的读取：每一次调用都挂住，直到测试自己放行。
    const resolvers: Array<(value: { content: string; revisionId: string | null }) => void> = [];
    setDocumentReaderForTests(
      () =>
        new Promise((resolve) => {
          resolvers.push(resolve);
        }),
    );
    /** 冲干净微任务，让 `.then` 链上的落地逻辑跑完。 */
    const flush = async () => {
      for (let i = 0; i < 10; i += 1) await Promise.resolve();
    };

    store().requestOpen("p1", "草稿.md");
    expect(resolvers, "首读已经武装").toHaveLength(1);
    // 首读还在飞：条目存在但还没有正文（正是会卡在 loading 的那个形态）。
    expect(useDocumentSessionStore.getState().entries.get("p1::草稿.md")?.document).toBeNull();

    store().rekeyPaths((path) => (path === "草稿.md" ? "序章.md" : path));
    expect(resolvers.length, "改键后必须重新武装一次读取").toBe(2);

    // 旧键的那次读取落地：条目已经不在旧键上 → 只能是 no-op（不得写回任何东西）。
    resolvers[0]({ content: "旧键的迟到正文", revisionId: null });
    await flush();
    const afterOld = useDocumentSessionStore.getState().entries;
    expect(afterOld.has("p1::草稿.md"), "旧键不得被迟到响应复活").toBe(false);
    expect(afterOld.get("p1::序章.md")?.document, "旧键的内容不得写进新键").toBeNull();

    // 重新武装的那次读取落地 → 正文出现在**新键**上（界面不再停在 loading）。
    resolvers[1]({ content: "新章正文", revisionId: "rev-1" });
    await flush();
    expect(
      useDocumentSessionStore.getState().entries.get("p1::序章.md")?.document?.snapshot.body,
      "正文必须落到新键上",
    ).toBe("新章正文");
    resetDocumentReaderForTests();
  });

  // ── 二审 B/C：保存与自动保存各只有一条路径 ──────────────────────────────────

  it("saveNow 走登记的 saver，并把结果按 CAS 落地（手动与自动保存共用这条路）", async () => {
    await openDocument("p1", "开篇.md", "正文");
    store().edit("改过的正文");
    const saver = vi.fn().mockResolvedValue({ revisionId: "rev-7" });
    store().setDocumentSaver(saver);
    store().saveNow();
    await waitFor(() => expect(store().getActive()?.status).toBe("saved"));
    // 载荷 = beginSave 捕获的那份草稿（注入点只吃正文；项目与路径由 store 从条目取）。
    expect(saver).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "改过的正文");
    expect(store().getActive()?.sourceRevision).toBe("rev-7");
  });

  it("saveNow 的失败按 ApiError 与非 ApiError 分成 error / unknown", async () => {
    const { ApiError } = await import("@app/services/api-client");
    await openDocument("p1", "开篇.md", "正文");
    store().edit("改过的正文");
    store().setDocumentSaver(vi.fn().mockRejectedValue(new ApiError(500, "磁盘只读", null, null)));
    store().saveNow();
    await waitFor(() => expect(store().getActive()?.status).toBe("error"));
    store().setDocumentSaver(vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    store().saveNow();
    await waitFor(() => expect(store().getActive()?.status).toBe("unknown"));
    expect(store().getActive()?.draft).toBe("改过的正文");
  });

  it("scheduleAutosave：重新武装只留一个定时器，触发时保存**当时活动的那篇**", async () => {
    vi.useFakeTimers();
    try {
      await openDocument("p1", "开篇.md", "正文");
      store().edit("开篇改过");
      const saver = vi.fn().mockResolvedValue({ revisionId: "rev-1" });
      store().setDocumentSaver(saver);
      store().scheduleAutosave();
      await vi.advanceTimersByTimeAsync(600);
      store().scheduleAutosave(); // 再武装一次：旧的必须被清掉
      await vi.advanceTimersByTimeAsync(600);
      expect(saver).not.toHaveBeenCalled(); // 累计 1.2s，但每次都被重新武装
      await vi.advanceTimersByTimeAsync(500);
      expect(saver).toHaveBeenCalledTimes(1); // 只有一个定时器 ⇒ 只有一次保存
      expect(saver).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "开篇改过");
    } finally {
      vi.useRealTimers();
    }
  });

  it("scheduleAutosave：触发时没有活动文档 ⇒ no-op（不抛、不发请求）", async () => {
    vi.useFakeTimers();
    try {
      const saver = vi.fn();
      store().setDocumentSaver(saver);
      store().scheduleAutosave();
      await vi.advanceTimersByTimeAsync(1500);
      expect(saver).not.toHaveBeenCalled();
    } finally {
      cancelAutosaveForTests();
      vi.useRealTimers();
    }
  });

  it("scheduleAutosave：触发时保存的是**当时**活动的那篇（旧版陈旧定时器的同序行为）", async () => {
    vi.useFakeTimers();
    try {
      await openDocument("p1", "开篇.md", "开篇正文");
      await openDocument("p1", "第二幕.md", "第二幕正文");
      store().edit("第二幕改过");
      const saver = vi.fn().mockResolvedValue({ revisionId: null });
      store().setDocumentSaver(saver);
      store().scheduleAutosave(); // 在「第二幕」是当前文档时武装
      store().requestOpen("p1", "开篇.md"); // 1 秒内切到开篇（定时器**不**被清）
      await vi.advanceTimersByTimeAsync(1200);
      // 旧版那条陈旧的 saveTimeout 触发时保存的是 `this.currentNote`，即**当时**活动的那篇：
      // 于是这次保存落在开篇上（载荷是开篇的草稿）。
      expect(saver).toHaveBeenCalledTimes(1);
      expect(saver).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "开篇正文");
    } finally {
      vi.useRealTimers();
    }
  });

  it("自动保存的回落：**两个脏候选**时保存的是「上一个活动文档」，不是 Map 顺序里的最后一个", async () => {
    vi.useFakeTimers();
    try {
      // A 与 B 都有正文、都脏，而且 B 是**后首次打开**的那篇（Map 的迭代顺序是首次插入顺序）。
      await openDocument("p1", "A.md", "A 的正文");
      await openDocument("p1", "B.md", "B 的正文");
      const saver = vi.fn().mockResolvedValue({ revisionId: null });
      store().setDocumentSaver(saver);
      // 再回到 A 编辑（A 成为**上一个活动文档**；它的 Map 位置仍在 B 之前）。
      store().requestOpen("p1", "A.md");
      store().edit("A 改过");
      store().requestOpen("p1", "B.md");
      store().edit("B 改过");
      store().requestOpen("p1", "A.md"); // 上一个活动文档 = A，且 A 脏
      store().edit("A 又改");
      // 打开 C，而 C 的读取**挂住**（正文还没到）⇒ 触发时活动条目没有正文，走回落。
      let releaseC!: (value: DocumentReadResult) => void;
      setDocumentReaderForTests(() => new Promise<DocumentReadResult>((resolve) => {
        releaseC = resolve;
      }));
      store().requestOpen("p1", "C.md");
      expect(store().getActive()?.path).toBe("C.md");
      expect(selectActive(store())?.document).toBeNull();
      store().scheduleAutosave();
      await vi.advanceTimersByTimeAsync(1200);
      // 旧版 `loadNote` 在 `await response.json()` **之后**才改 `currentNote`（app.js:10621），
      // 所以此刻它保存的是 A。用 `.filter(dirty).pop()`（Map 顺序）会取到 **B**——
      // 请求序列分歧，而且 A 最后几笔改动没被冲刷、定时器又已被消费。
      expect(saver).toHaveBeenCalledTimes(1);
      // 目标路径也要钉住：只断言正文的话，把候选内容打到活动文档路径上（错写）仍然会绿。
      expect(saver).toHaveBeenCalledWith({ projectId: "p1", path: "A.md" }, "A 又改");
      releaseC({ content: "C 的正文" });
    } finally {
      resetDocumentReaderForTests();
      vi.useRealTimers();
    }
  });

  it("自动保存的回落**也不查脏**：上一个活动文档已清脏，仍按旧版写一次", async () => {
    vi.useFakeTimers();
    try {
      await openDocument("p1", "A.md", "A 的正文");
      const saver = vi.fn().mockResolvedValue({ revisionId: null });
      store().setDocumentSaver(saver);
      // 编辑后手工保存（清脏）：旧版 `saveNote()` 没有脏检查（app.js:11878-11883），
      // 因此这条陈旧的 `saveTimeout` 触发时仍会写一次。
      store().edit("A 改过");
      const { request } = store().beginSave()!;
      store().completeSave(request, { revisionId: null });
      expect(store().getActive()?.dirty).toBe(false);
      setDocumentReaderForTests(() => new Promise<DocumentReadResult>(() => {}));
      store().requestOpen("p1", "B.md"); // 挂住 ⇒ 活动条目没有正文
      store().scheduleAutosave();
      await vi.advanceTimersByTimeAsync(1200);
      expect(saver).toHaveBeenCalledTimes(1);
      expect(saver).toHaveBeenCalledWith({ projectId: "p1", path: "A.md" }, "A 改过");
    } finally {
      resetDocumentReaderForTests();
      vi.useRealTimers();
    }
  });

  it("自动保存的回落：**没有任何有正文的文档** ⇒ no-op（这才是真正的空转）", async () => {
    vi.useFakeTimers();
    try {
      const saver = vi.fn().mockResolvedValue({ revisionId: null });
      store().setDocumentSaver(saver);
      setDocumentReaderForTests(() => new Promise<DocumentReadResult>(() => {}));
      store().requestOpen("p1", "A.md"); // 从头到尾没有正文
      store().scheduleAutosave();
      await vi.advanceTimersByTimeAsync(1200);
      expect(saver).not.toHaveBeenCalled();
    } finally {
      resetDocumentReaderForTests();
      vi.useRealTimers();
    }
  });

  it("close 之后没有回落候选（旧版清 currentNote ⇒ 那条陈旧定时器不写任何东西）", async () => {
    vi.useFakeTimers();
    try {
      await openDocument("p1", "A.md", "A 的正文");
      store().edit("A 改过");
      const saver = vi.fn().mockResolvedValue({ revisionId: null });
      store().setDocumentSaver(saver);
      store().close(); // 旧版 clearCurrentDocumentForStoryProject：currentNote = ''
      store().scheduleAutosave();
      await vi.advanceTimersByTimeAsync(1200);
      expect(saver).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  // ── I3（二审修正）：失败记到拥有者条目 ──────────────────────────────────────

  it("别的文档的保存失败不记到当前文档头上（但**记在它自己的条目上**）", async () => {
    await openDocument("p1", "开篇.md", "开篇正文");
    store().edit("开篇改过");
    const firstRequest = store().beginSave()!.request;
    await openDocument("p1", "第二幕.md", "第二幕正文");
    store().edit("第二幕改过");
    expect(store().getActive()?.path).toBe("第二幕.md");
    // 开篇那次保存失败了——但它落地时当前文档已经是第二幕。
    store().failSave(firstRequest, new Error("开篇的保存失败"));
    // 当前文档（第二幕）不受影响：不显示别人的失败，草稿与挂起态也不动。
    expect(store().getActive()?.status).toBe("unsaved");
    expect(store().getActive()?.error).toBeNull();
    expect(store().getActive()?.draft).toBe("第二幕改过");
    // 而开篇那次失败的**确实被记在了开篇自己的条目上**：切回去看到的不是卡住的
    // 「保存中」（旧实现整条丢弃 ⇒ 源条目永远停在 `saving: true`），而是一条带原因的 error。
    const owner = useDocumentSessionStore.getState().entries.get("p1::开篇.md");
    expect(owner?.document?.saving).toBe(false);
    expect(owner?.document?.saveError).toBeInstanceOf(Error);
    expect(documentStatus(owner!)).toBe("error");
  });

  it("切换文档后完成的那次保存落到**拥有者条目**上（不会永远停在 saving: true）", async () => {
    await openDocument("p1", "开篇.md", "开篇正文");
    store().edit("开篇改过");
    const request = store().beginSave()!.request;
    // 保存还在飞的时候切到另一篇：过去这份成功响应会被整条丢弃 ⇒ 开篇永远停在
    // `saving: true`（脏标记也一直挂着）。
    await openDocument("p1", "第二幕.md", "第二幕正文");
    store().completeSave(request, { revisionId: "rev-3" });
    const owner = useDocumentSessionStore.getState().entries.get("p1::开篇.md");
    expect(owner?.document?.saving).toBe(false);
    expect(owner?.document?.dirty).toBe(false);
    expect(owner?.document?.sourceRevision).toBe("rev-3");
    expect(documentStatus(owner!)).toBe("saved");
    // 当前文档（第二幕）不受影响。
    expect(store().getActive()?.path).toBe("第二幕.md");
    expect(store().getActive()?.status).toBe("ready");
  });

  it("正向对照：本文档自己的保存失败**要**被记上（上一条不是「failSave 永远 no-op」）", async () => {
    await openDocument("p1", "开篇.md", "开篇正文");
    store().edit("开篇改过");
    const request = store().beginSave()!.request;
    store().failSave(request, new Error("断网"));
    expect(store().getActive()?.status).toBe("error");
    expect(store().getActive()?.error).toBeInstanceOf(Error);
    expect(store().getActive()?.dirty).toBe(true);
  });

  it("请求所属的文档已经不在会话里时 failSave 是 no-op（不造文档）", () => {
    store().failSave({ documentRefId: "p1::早已关闭.md", editVersion: 1, snapshot: { body: "x" } }, new Error("断网"));
    expect(selectActive(store())).toBeNull();
    expect(useDocumentSessionStore.getState().entries.size).toBe(0);
  });

  // ── 自动保存的延时来源（旧版 /api/config） ──────────────────────────────────

  it("防抖延时默认 1000ms；可由 /api/config 覆盖；非法值一律忽略", async () => {
    expect(getAutosaveDelayMs()).toBe(DEFAULT_AUTOSAVE_DELAY_MS);
    expect(DEFAULT_AUTOSAVE_DELAY_MS).toBe(1000); // 旧版 CONFIG.AUTOSAVE_DELAY（app.js:5）
    await hydrateAutosaveDelay(async () => ({ autosaveDelayMs: 250 }));
    expect(getAutosaveDelayMs()).toBe(250);
    // 服务端夹过区间，这里只做「有限正数」校验：0 / 负数 / 字符串 / NaN 都不许覆盖。
    for (const bad of [0, -5, "300", Number.NaN, null, undefined]) {
      await hydrateAutosaveDelay(async () => ({ autosaveDelayMs: bad }));
      expect(getAutosaveDelayMs()).toBe(250);
    }
    // 配置读失败保留当前值（旧版同样是失败即回落，不让自动保存消失）。
    await hydrateAutosaveDelay(async () => {
      throw new Error("断网");
    });
    expect(getAutosaveDelayMs()).toBe(250);
  });

  it("默认加载器只跑一次：两次启动调用只发一条 GET /api/config（StrictMode 双挂载）", async () => {
    // 这条刻意**不传自定义 load**，直接 stub 掉 fetch 走真正的默认加载器
    // （`loadBackendConfig` → `createApiClient().json("/api/config")`）。
    // 上一版传了自定义 load，等于绕过 `usesDefaultLoader` 那道闸门——断言钉不住它命名的性质。
    const fetchStub = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify({ autosaveDelayMs: 300 }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchStub);
    try {
      await hydrateAutosaveDelay();
      await hydrateAutosaveDelay(); // StrictMode：挂载副作用跑第二遍
      expect(fetchStub).toHaveBeenCalledTimes(1);
      expect(String(fetchStub.mock.calls[0]?.[0])).toContain("/api/config");
      expect(getAutosaveDelayMs()).toBe(300);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("保存的 CAS 凭据取自 store 捕获的草稿，而不是调用时再读一次 DOM/state", async () => {
    await openDocument("p1", "开篇.md", "一");
    store().edit("二");
    const { request } = store().beginSave()!;
    // 打开不算一次编辑（editVersion 从 0 起），因此这里正好是 1；
    // 写成常量同时钉住「版本号是每次编辑 +1」这条语义。
    expect(request).toEqual({
      documentRefId: "p1::开篇.md",
      editVersion: 1,
      snapshot: { body: "二" },
    });
    store().edit("三");
    expect(store().beginSave()!.request.editVersion).toBe(2);
    // 返回值是**那次捕获**的快照：调用方拿它去 POST，正好是 request.snapshot.body。
    // 作者在保存飞行途中继续打字，也不得改变那次请求的载荷（否则 CAS 会误判为「同一份草稿」）。
    expect(request.snapshot.body).toBe("二");
  });
});

describe("硬规则的结构性断言", () => {
  it("会话模块不 import react-query（静态或动态）：当前文档不可能进 query cache", () => {
    // 行为断言做不到这件事——「正文是否进过 query cache」只有在接上 React Query 时才有
    // 可观察结果，而那时丢字 bug 已经回来了。这里用源码断言把入口封死。
    //
    // 五条都要：静态 `from "…"`、**动态** `import("…")`（它没有 `from`），以及把正文读进
    // 缓存的调用符号（`useQuery` / `getQueryData` / `fetchQuery`）。它们都是**符号**级断言，
    // 而本模块的生产源码里没有这些符号（注释里也没有），因此不会被一句话误伤。
    expect(sessionSource).not.toMatch(/from\s+["']@tanstack\/react-query["']/);
    expect(sessionSource).not.toMatch(/import\s*\(\s*["']@tanstack\/react-query["']/);
    expect(sessionSource).not.toContain("useQuery");
    expect(sessionSource).not.toContain("getQueryData");
    expect(sessionSource).not.toContain("fetchQuery");
  });

  it("projectKeys.note( 除定义处外没有任何调用方（正文不进 query cache 的那把钥匙）", () => {
    // 抽样断言「没有 useQuery」是不够的：`queryClient.getQueryData(projectKeys.note(…))`、
    // `queryClient.fetchQuery/getQueryCache` 都能把正文读进缓存，而它们都不含 useQuery。
    // 盯符号本身才覆盖得全。见上：注释会被剥掉，检测器本身也有夹具证明它抓得住。
    expect(findNoteKeyCallers(ALL_SOURCES)).toEqual([]);
    // 反恒真：扫描面必须真的覆盖到了源码（空集合 / 半截集合都会让上面那行永远绿）。
    expect(Object.keys(ALL_SOURCES).length).toBeGreaterThan(50);
    expect(Object.keys(ALL_SOURCES).some((file) => file.endsWith("/state/query-keys.ts"))).toBe(true);
  });
});

describe("笔记 URL 与深链接还原", () => {
  it("noteUrl：去掉 .md 并**逐段**编码（旧版 app.js:10660-10668）", () => {
    expect(noteUrl("开篇.md")).toBe("/%E5%BC%80%E7%AF%87");
    // 逐段编码：目录分隔符不能被编码成 %2F，空格与中文各自编码。
    expect(noteUrl("第一卷/第一幕/开篇.md")).toBe(
      "/%E7%AC%AC%E4%B8%80%E5%8D%B7/%E7%AC%AC%E4%B8%80%E5%B9%95/%E5%BC%80%E7%AF%87",
    );
    expect(noteUrl("草稿 一.md")).toBe("/%E8%8D%89%E7%A8%BF%20%E4%B8%80");
  });

  it("notePathFromLocation：深链接还原成笔记路径（含旧版的 .md 形态）", () => {
    expect(notePathFromLocation("/%E5%BC%80%E7%AF%87")).toBe("开篇.md");
    expect(notePathFromLocation("/第一卷/开篇")).toBe("第一卷/开篇.md");
    // 与 noteUrl 互逆：应用内写出的 URL 刷新后必须还原回同一篇文档。
    expect(notePathFromLocation(noteUrl("第一卷/第一幕/开篇.md"))).toBe("第一卷/第一幕/开篇.md");
    // 旧版 loadItemFromURL 接受带 .md 的 URL（mkdocs 集成），并把扩展名统一成**小写**
    // （app.js:10748-10770：先大小写不敏感地判掉 .md，再拼回小写的 .md）。
    expect(notePathFromLocation("/开篇.md")).toBe("开篇.md");
    expect(notePathFromLocation("/开篇.MD")).toBe("开篇.md");
    expect(notePathFromLocation("/%E5%BC%80%E7%AF%87.Md")).toBe("开篇.md");
    // 只归一扩展名，不改路径主体的大小写。
    expect(notePathFromLocation("/Note.MD")).toBe("Note.md");
  });

  it("notePathFromLocation：入口页与真实资源不是笔记（否则刷新会把 app.html 当文档打开）", () => {
    // 新版入口是 /app.html（旧版是 /）。把它当笔记会让每次刷新都发一条
    // `GET /api/notes/app.html.md`——旧版没有的请求。
    expect(notePathFromLocation("/app.html")).toBe("");
    expect(notePathFromLocation("/index.html")).toBe("");
    expect(notePathFromLocation("/")).toBe("");
    expect(notePathFromLocation("")).toBe("");
    expect(notePathFromLocation("/api/notes/x")).toBe("");
    expect(notePathFromLocation("/assets/app-abc.js")).toBe("");
    expect(notePathFromLocation("/static/fonts/a.woff2")).toBe("");
    // 坏编码不猜（decodeURIComponent 会抛）：宁可不打开，也不能打开一篇错文档。
    expect(notePathFromLocation("/%E5%BC")).toBe("");
  });
});
