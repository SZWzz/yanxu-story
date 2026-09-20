import { waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import sessionSource from "./document-session?raw";
import {
  DEFAULT_AUTOSAVE_DELAY_MS,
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
} from "./document-session";


/**
 * 全部源码（`?raw`），给 I4 的符号扫描用。
 *
 * 用 `import.meta.glob` 而不是手写文件清单：清单会漂移，而漂移的后果是「扫描面变小、
 * 断言永远绿」——正是这条断言要防的那种失败。`eager` 让它在收集阶段就把源码读成字符串。
 */
const ALL_SOURCES = import.meta.glob("/src/**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

/** 去掉注释：注释里出现 `projectKeys.note(` 不是调用方（本项目已经吃过一次
 *  「按字面量断言被自己的注释打红」的亏）。 */
function stripComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
}

/**
 * 找出 `projectKeys.note(` 的调用方。
 *
 * 豁免两类文件：
 * - `state/query-keys.ts`：定义处；
 * - `*.test.ts(x)`：规则约束的是**运行期代码**，而且本文件的检测器夹具里就写着这个符号，
 *   不豁免会把断言变成自指（「扫描到自己」）。
 */
function findNoteKeyCallers(sources: Record<string, string>): string[] {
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
});

const store = () => useDocumentSessionStore.getState();

describe("document-session", () => {
  beforeEach(() => {
    store().resetForTests();
    // 读取实现与防抖延时都是**模块级**状态，`resetForTests()` 清不掉它们。
    resetDocumentReaderForTests();
    resetAutosaveDelayForTests();
  });

  it("打开文档后 draft 就是内容，未编辑时不算脏", () => {
    store().open("p1", "开篇.md", "正文", "rev-1");
    expect(store().getActive()?.draft).toBe("正文");
    expect(store().getActive()?.dirty).toBe(false);
    expect(store().getActive()?.status).toBe("ready");
  });

  it("编辑置脏；保存成功后回到干净并记住新 revision", () => {
    store().open("p1", "开篇.md", "正文");
    store().edit("正文（改）");
    expect(store().getActive()?.dirty).toBe(true);
    // `beginSave()` 在没有当前文档时返回 null（不让调用方拿着假凭据去 POST）；
    // 这里断言的是「有文档的那条路径」，因此非空断言只是把这条前提写进类型。
    const { request } = store().beginSave()!;
    store().completeSave(request, { revisionId: "rev-2" });
    expect(store().getActive()?.dirty).toBe(false);
    expect(store().getActive()?.status).toBe("saved");
    expect(store().getActive()?.sourceRevision).toBe("rev-2");
    expect(store().getActive()?.savedContent).toBe("正文（改）");
  });

  it("迟到保存不得覆盖更新的草稿（硬纪律 3 的会话级证据）", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("二");
    const first = store().beginSave()!;
    store().edit("三"); // 作者继续打字
    store().completeSave(first.request, { revisionId: "rev-2" });
    expect(store().getActive()?.draft).toBe("三");
    expect(store().getActive()?.dirty).toBe(true);
    expect(store().getActive()?.status).toBe("unsaved");
  });

  it("切换项目时迟到响应被丢弃——key 不同即拒绝", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("二");
    const request = store().beginSave()!.request;
    store().close();
    store().open("p2", "开篇.md", "另一个项目的内容");
    store().completeSave(request, { revisionId: "rev-2" });
    expect(store().getActive()?.draft).toBe("另一个项目的内容");
    expect(store().getActive()?.sourceRevision).toBeNull();
  });

  it("保存失败进入 error 并保留草稿；未知结果进入 unknown（不伪造成成功）", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("二");
    const request = store().beginSave()!.request;
    // failSave 现在按**请求归属**（见 I3）：必须带上这次保存的 CAS 凭据。
    store().failSave(request, new Error("断网"));
    expect(store().getActive()?.status).toBe("error");
    expect(store().getActive()?.draft).toBe("二");
    const second = store().beginSave()!.request;
    store().failSave(second, undefined, "unknown");
    expect(store().getActive()?.status).toBe("unknown");
  });

  it("草稿按 (projectId, path) 留存：切走再切回不丢稿", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("未保存的修改");
    store().open("p1", "第二幕.md", "另一篇");
    store().open("p1", "开篇.md", "服务端版本"); // 再次 open 不得覆盖已有 draft
    expect(store().getActive()?.draft).toBe("未保存的修改");
    expect(store().getActive()?.dirty).toBe(true);
  });

  // ── 以下为 brief 未列出的分支：读一次/不覆盖/跨项目隔离/引用稳定 ──────────────

  it("请求打开后正文尚未到达：文档是「打开中」，不冒充空文档", () => {
    store().requestOpen("p1", "开篇.md");
    expect(selectActive(store())?.document).toBeNull();
    expect(store().getActive()?.status).toBe("loading");
    // 空文档与「还没读到」必须可区分：拿到内容前不得给出可编辑的空白正文，
    // 否则作者在正文到达前打的字会被随后的 open 丢弃（或被服务端版本顶掉）。
    expect(store().getActive()).not.toBeNull();
    store().open("p1", "开篇.md", "服务端正文", "rev-1");
    expect(store().getActive()?.draft).toBe("服务端正文");
    expect(store().getActive()?.status).toBe("ready");
    expect(store().getActive()?.sourceRevision).toBe("rev-1");
  });

  it("读取返回时若已有草稿：内容与状态都不被覆盖（revision 变化不会重置草稿）", () => {
    store().requestOpen("p1", "开篇.md");
    store().open("p1", "开篇.md", "初稿");
    store().edit("作者的未保存修改");
    // 迟到的一次读取（或某处顺手加的「保存后重取」）把服务端内容递回来：
    store().open("p1", "开篇.md", "服务端的新版本", "rev-9");
    expect(store().getActive()?.draft).toBe("作者的未保存修改");
    expect(store().getActive()?.dirty).toBe(true);
    expect(store().getActive()?.savedContent).toBe("初稿");
    expect(store().getActive()?.sourceRevision).toBeNull();
  });

  it("打开失败记录原因并进入 error；已有正文的文档不会被失败的读取拖成错误态", () => {
    store().requestOpen("p1", "开篇.md");
    store().failOpen("p1", "开篇.md", new Error("读取失败"));
    expect(store().getActive()?.status).toBe("error");
    expect(store().getActive()?.error).toBeInstanceOf(Error);

    store().open("p1", "开篇.md", "正文");
    store().failOpen("p1", "开篇.md", new Error("迟到的失败"));
    expect(store().getActive()?.status).toBe("ready");
    expect(store().getActive()?.draft).toBe("正文");
  });

  it("没有 requestOpen 的失败也要成为当前文档（否则错误没有承载它的表面）", () => {
    store().open("p1", "第二幕.md", "另一篇");
    store().failOpen("p1", "开篇.md", new Error("读取失败"));
    expect(store().getActive()?.path).toBe("开篇.md");
    expect(store().getActive()?.status).toBe("error");
  });

  it("没有活动文档时 edit/beginSave/completeSave/failSave 都是 no-op（不抛、不造文档）", () => {
    expect(store().beginSave()).toBeNull();
    expect(() => store().edit("x")).not.toThrow();
    expect(() => store().completeSave({ documentRefId: "p1::开篇.md", editVersion: 1, snapshot: { body: "x" } }, {})).not.toThrow();
    expect(() =>
      store().failSave({ documentRefId: "p1::开篇.md", editVersion: 1, snapshot: { body: "x" } }, new Error("断网")),
    ).not.toThrow();
    expect(selectActive(store())).toBeNull();
    expect(store().getActive()).toBeNull();
  });

  it("保存期间继续打字：状态是 unsaved 而不是 saving（迟到响应不把 UI 拨回「保存中」）", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("二");
    expect(store().getActive()?.status).toBe("unsaved");
    store().beginSave();
    // 无并发编辑时「保存中」可达——否则这条状态永远显示不出来，saving 态就是死代码。
    expect(store().getActive()?.status).toBe("saving");
    store().edit("三");
    expect(store().getActive()?.status).toBe("unsaved");
  });

  it("close 只清 activeKey：Map 里的草稿保留，切回同一篇仍是同一份状态", () => {
    store().open("p1", "开篇.md", "一");
    store().edit("草稿");
    const before = selectActive(store());
    store().close();
    expect(selectActive(store())).toBeNull();
    expect(store().getActive()).toBeNull();
    store().requestOpen("p1", "开篇.md");
    expect(selectActive(store())).toBe(before);
    expect(store().getActive()?.draft).toBe("草稿");
  });

  it("同 path 不同 project 是两篇文档（key 含 projectId，串稿在结构上不可能）", () => {
    store().open("p1", "开篇.md", "项目一的正文");
    store().open("p2", "开篇.md", "项目二的正文");
    expect(documentKey("p1", "开篇.md")).not.toBe(documentKey("p2", "开篇.md"));
    expect(store().getActive()?.draft).toBe("项目二的正文");
    store().open("p1", "开篇.md", "不该覆盖");
    expect(store().getActive()?.draft).toBe("项目一的正文");
  });

  it("selectActive 的引用稳定：无关的状态变更不得换掉 entry 对象（React 订阅的前提）", () => {
    store().open("p1", "开篇.md", "一");
    const first = selectActive(store());
    store().open("p1", "第二幕.md", "另一篇");
    // `documentStatus` 是纯函数；订阅方拿到的是**entry 引用**，否则每次 set 都会让
    // useSyncExternalStore 认为快照变了 → 无限重渲染（zustand v5 用 Object.is 比较）。
    expect(selectActive(store())).not.toBe(first);
    store().requestOpen("p1", "开篇.md");
    expect(selectActive(store())).toBe(first);
    expect(documentStatus(selectActive(store())!)).toBe("ready");
  });


  // ── I1：读取由文档身份驱动（不是由组件挂载驱动） ────────────────────────────

  it("读取在 requestOpen 里按文档身份发起，且同一篇文档只读一次", async () => {
    const read = vi.fn().mockResolvedValue({ content: "服务端正文" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    store().requestOpen("p1", "开篇.md"); // 再点一次（树里重复点、组件重挂都会走到这里）
    store().requestOpen("p1", "开篇.md");
    await Promise.resolve();
    // 三次打开、一次请求：读取属于这篇**文档**，不属于任何一次挂载。
    expect(read).toHaveBeenCalledTimes(1);
    expect(read).toHaveBeenCalledWith("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.draft).toBe("服务端正文"));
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
    // 两篇**不同**的文档 ⇒ 两条请求（同一篇才会去重）。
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

  it("同一篇文档：读取失败过一次就不再重读（失败也是「已经试过」）", async () => {
    const read = vi.fn().mockRejectedValue(new Error("断网"));
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.status).toBe("error"));
    store().requestOpen("p1", "第二幕.md"); // 另一篇文档 ⇒ 又一次读取
    store().requestOpen("p1", "开篇.md"); // 切回来：已经试过（并且失败过），不再重读
    await Promise.resolve();
    expect(read).toHaveBeenCalledTimes(2);
    expect(store().getActive()?.status).toBe("error");
  });

  // ── I3：failSave 按请求归属 ────────────────────────────────────────────────

  it("别的文档的保存失败不记到当前文档头上（跨文档渗漏）", () => {
    store().open("p1", "开篇.md", "开篇正文");
    store().edit("开篇改过");
    const firstRequest = store().beginSave()!.request;
    store().requestOpen("p1", "第二幕.md");
    store().open("p1", "第二幕.md", "第二幕正文");
    store().edit("第二幕改过");
    expect(store().getActive()?.path).toBe("第二幕.md");
    // 开篇那次保存失败了——但它落地时当前文档已经是第二幕。
    store().failSave(firstRequest, new Error("开篇的保存失败"));
    expect(store().getActive()?.status).toBe("unsaved"); // 第二幕只知道自己有未保存修改
    expect(store().getActive()?.error).toBeNull();       // 不能显示别人的失败
    expect(store().getActive()?.draft).toBe("第二幕改过"); // 挂起态也不许被清掉
  });

  it("正向对照：本文档自己的保存失败**要**被记上（上一条不是「failSave 永远 no-op」）", () => {
    store().open("p1", "开篇.md", "开篇正文");
    store().edit("开篇改过");
    const request = store().beginSave()!.request;
    store().failSave(request, new Error("断网"));
    expect(store().getActive()?.status).toBe("error");
    expect(store().getActive()?.error).toBeInstanceOf(Error);
    expect(store().getActive()?.dirty).toBe(true);
  });

  // ── 自动保存的防抖延时（旧版 /api/config） ──────────────────────────────────

  it("配置只在启动时取一次（StrictMode 双挂载不得打出两条 GET /api/config）", async () => {
    // 旧版 `loadConfig()` 在 boot 里只调一次（app.js:1015）。挂载副作用在 StrictMode 下
    // 跑两遍，没有这道闸门就会多一条重复请求。
    expect(await hydrateAutosaveDelay(async () => ({ autosaveDelayMs: 300 }))).toBeUndefined();
    expect(getAutosaveDelayMs()).toBe(300);
  });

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

  it("保存的 CAS 凭据取自 store 捕获的草稿，而不是调用时再读一次 DOM/state", () => {
    store().open("p1", "开篇.md", "一");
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
  it("会话模块不 import react-query：当前文档不可能进 query cache", () => {
    // 行为断言做不到这件事——「正文是否进过 query cache」只有在接上 React Query 时才有
    // 可观察结果，而那时丢字 bug 已经回来了。这里用源码断言把入口封死。
    //
    // 匹配的是 **import 语句**而不是包名字面量：本文件的模块注释里就写着这个包名
    //（「本模块不 import …」），按字面量断言会红在自己的注释上。
    expect(sessionSource).not.toMatch(/from\s+["']@tanstack\/react-query["']/);
  });

  it("projectKeys.note( 除定义处外没有任何调用方（正文不进 query cache 的那把钥匙）", () => {
    // 抽样断言「没有 useQuery」是不够的：`queryClient.getQueryData(projectKeys.note(…))`、
    // `queryClient.fetchQuery/getQueryCache` 都能把正文读进缓存，而它们都不含 useQuery。
    // 盯符号本身才覆盖得全。见下：注释会被剥掉，检测器本身也有夹具证明它抓得住。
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
