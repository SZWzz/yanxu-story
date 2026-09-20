import { beforeEach, describe, expect, it } from "vitest";
import sessionSource from "./document-session?raw";
import {
  documentKey,
  documentStatus,
  notePathFromLocation,
  noteUrl,
  selectActive,
  useDocumentSessionStore,
} from "./document-session";

const store = () => useDocumentSessionStore.getState();

describe("document-session", () => {
  beforeEach(() => store().resetForTests());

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
    store().failSave(new Error("断网"));
    expect(store().getActive()?.status).toBe("error");
    expect(store().getActive()?.draft).toBe("二");
    store().beginSave();
    store().failSave(undefined, "unknown");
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
    expect(() => store().failSave(new Error("断网"))).not.toThrow();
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
    //（「本模块不 import …」），按字面量断言会红在自己的注释上。单双引号都覆盖，
    // 另加 useQuery/useMutation 兜住 `import { useQuery } from "…"` 之外的转发写法。
    expect(sessionSource).not.toMatch(/from\s+["']@tanstack\/react-query["']/);
    expect(sessionSource).not.toContain("useQuery");
    expect(sessionSource).not.toContain("useMutation");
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
    // 旧版 loadItemFromURL 接受带 .md 的 URL（mkdocs 集成），还原时原样保留。
    expect(notePathFromLocation("/开篇.md")).toBe("开篇.md");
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
