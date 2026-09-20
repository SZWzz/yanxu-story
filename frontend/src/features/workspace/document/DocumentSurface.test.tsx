import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import DocumentSurface from "./DocumentSurface";
import surfaceSource from "./DocumentSurface?raw";
import { useGlobalShortcuts } from "@app/shell/use-global-shortcuts";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { ApiError } from "@app/services/api-client";
import {
  resetAutosaveDelayForTests,
  resetDocumentReaderForTests,
  setDocumentReaderForTests,
  useDocumentSessionStore,
} from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";

/**
 * KEYS 逐字取自任务书，另补**真实被本组件使用**的 key：
 * - `editor.placeholder` / `editor.note_editor`：旧版正文的 placeholder 与编辑器的
 *   可访问名用的就是这两个（`index.html:9813-9814`），而任务书列的
 *   `notes.input_placeholder`（「文档名称」）是**命名框**的 key，不是正文占位。
 * - `common.loading`：正文到达前的可见文案（loading 态必须有文字）。
 * - `settings.unsaved_changes`：pill 在「有未保存修改」那一档的文案。
 */
const KEYS = [
  "notes.input_placeholder", "editor.placeholder", "editor.note_editor", "common.loading",
  "common.save", "common.saving", "common.saved", "common.error", "settings.unsaved_changes",
];

type SurfaceProps = {
  projectId: string;
  path: string;
  save?: (target: { projectId: string; path: string }, content: string) => Promise<{ revisionId?: string | null }>;
};

/**
 * 生产接线：`DocumentSurface` 永远渲染在装了全局快捷键的外壳里（`AppShell` 调
 * `useGlobalShortcuts()`），而 **Task 9 起 `Ctrl/Cmd+S` 的唯一绑定就在那里**
 * （编辑面自己那一处已按收口 ① 移除）。因此渲染壳必须带上它，否则「按一次 Ctrl/Cmd+S」
 * 在整个文件里不会有任何反应——那正是「绑定只剩一处」的可见后果。
 *
 * 用同一个壳渲染所有用例：`Ctrl/Cmd+S` 能否保存是**接线**的性质，不是某条用例的局部性质；
 * 分成两套壳只会让「一处绑定」这件事在测试里也变成两处。
 */
function SurfaceShell(props: SurfaceProps) {
  // `projectReady: true`：本文件的场景里文档是打开着的（有正文就说明项目已就绪），
  // 而 `Ctrl/Cmd+S` 本身不受就绪守卫影响（只有新建的两条受）。
  useGlobalShortcuts({ projectReady: true });
  return <DocumentSurface {...props} />;
}

/**
 * 渲染壳：QueryClientProvider 是**故意保留**的——本组件不 import react-query（正文不进
 * query cache），有 provider 也要能跑；少了它反而看不出一条「悄悄用了 useQuery」的改动。
 */
function renderSurface(props: SurfaceProps) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <SurfaceShell {...props} />
    </QueryClientProvider>,
  );
}

const store = () => useDocumentSessionStore.getState();

/**
 * 走**生产路径**把一篇文档打开（`requestOpen` + 注入读取），替代已删除的 store 级 `open()`。
 *
 * 不用 `waitFor`：自动保存那几条用例整段跑在假定时器里，`waitFor` 会挂住。
 */
async function seedDocument(projectId: string, path: string, content: string): Promise<void> {
  setDocumentReaderForTests(async () => ({ content }));
  store().requestOpen(projectId, path);
  for (let i = 0; i < 20 && store().getActive()?.draft !== content; i += 1) {
    await Promise.resolve();
  }
  expect(store().getActive()?.draft).toBe(content);
  resetDocumentReaderForTests();
}

describe("DocumentSurface", () => {
  beforeEach(() => {
    store().resetForTests();
    useUiStore.getState().resetForTests();
    // 读取实现与防抖延时都是**模块级**状态（不在 store 里）：不清的话，上一条用例
    // 留下的实现会决定下一条用例观察到什么。
    resetDocumentReaderForTests();
    resetAutosaveDelayForTests();
    window.history.replaceState(null, "", "/app.html");
    installSentinelDictionary(KEYS);
  });

  afterEach(() => {
    // 自动保存用假定时器测（见下），用例结束必须还原，否则后续用例的 waitFor 不再前进。
    vi.useRealTimers();
  });

  it("编辑写进会话 store（不进 query cache），并显示脏状态", async () => {
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md" });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "正文（改）" } });
    expect(store().getActive()?.draft).toBe("正文（改）");
    expect(store().getActive()?.dirty).toBe(true);
  });

  it("Cmd/Ctrl+S 触发保存，且只保存一次（旧版 saveNote 的快捷键是 Ctrl/Cmd+S）", async () => {
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    store().edit("正文（改）");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", metaKey: true });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    // 保存内容取自会话 draft，不是 DOM 里当下的值再读一遍；目标身份随载荷一起给
    // （自动保存的回落会保存「不是当前文档」的那一篇，只给正文会写错路径）。
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "正文（改）");
    await waitFor(() => expect(store().getActive()?.status).toBe("saved"));
  });

  /**
   * 收口 ① 的**核心断言**：一次按键 = 一次 POST（`save` 就是请求边界，它被调用几次就是
   * 几条 `POST /api/notes/<path>`）。
   *
   * 判别力（评审 Minor 校正）：真正会被这条断言红掉的是**绑定被整个移除**（0 次调用）
   * 或**再绑一处且那处不 preventDefault**（2 次调用）。**逐字恢复**旧那一段处理函数
   * 不会红——它自己调用了 `event.stopPropagation()`，原生事件在 React 根容器就被止住，
   * window 上的全局监听收不到；而且它先 `preventDefault()`，全局那一处的让位守卫
   * （`event.defaultPrevented`）也会跳过。所以这条用例守的是「有且只有一条生效的绑定」，
   * 而不是「DOM 里不存在第二处 handler」。
   *
   * 刻意**不**断言「等一会儿还是 1 次」：会话里那个约 1 秒后的防抖保存是旧版行为
   * （「打字 → 立刻 Ctrl+S」两侧都是两次 POST，见下面那条用例），把它算进来会让断言
   * 依赖测试耗时——那正是「红绿不稳且不可诊断」的来源。
   */
  it("焦点在编辑器中按一次 Ctrl/Cmd+S **只发一次 POST**（绑定收敛到全局一处）", async () => {
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    store().edit("正文（改）");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    const textbox = screen.getByRole("textbox");
    textbox.focus();
    expect(document.activeElement, "焦点必须在正文里，否则这条用例测的不是编辑器内按键").toBe(textbox);
    fireEvent.keyDown(textbox, { key: "s", metaKey: true });
    // 同步的那两次调用（若两处绑定并存）已经发生过了，不需要 waitFor。
    expect(save).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(store().getActive()?.status).toBe("saved"));
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "正文（改）");
  });

  /**
   * 收口 ① 顺带拿回来的旧版行为：`Ctrl/Cmd+S` 是 **window 级**监听
   * （`app.js:1141-1145`），焦点不在编辑器里时同样保存——Task 7 的编辑面绑定做不到这一点
   * （事件源在 textarea 上才触发）。
   *
   * 事件源刻意是 `document.body`（代表「焦点在树行/工具栏/页面上」）：只留编辑面那一处
   * 绑定的实现在这里一次都不会调用 `save`。
   */
  it("焦点不在编辑器里（树行/工具栏）按 Ctrl/Cmd+S 也保存", async () => {
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    store().edit("正文（改）");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    (document.activeElement as HTMLElement | null)?.blur();
    expect(document.activeElement).not.toBe(screen.getByRole("textbox"));
    fireEvent.keyDown(document.body, { key: "s", ctrlKey: true });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "正文（改）");
  });

  it("保存按钮在未编辑时禁用（脏才可保存）", async () => {
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md" });
    expect((screen.getByRole("button", { name: sentinel("common.save") }) as HTMLButtonElement).disabled).toBe(true);
  });

  // ── I1：读取由文档身份驱动；渲染/卸载/重挂都不是请求来源 ─────────────────────

  it("打开（requestOpen）时读一次并把内容交给会话 store；渲染本身不触发读取", async () => {
    const read = vi.fn().mockResolvedValue({ content: "服务端的正文" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    renderSurface({ projectId: "p1", path: "开篇.md" });
    await waitFor(() => expect(store().getActive()?.draft).toBe("服务端的正文"));
    // 恰好一次：`requestOpen` 一次 + 渲染零次（渲染不是请求来源）。
    expect(read).toHaveBeenCalledTimes(1);
    expect(read).toHaveBeenCalledWith("p1", "开篇.md");
    expect(store().getActive()?.status).toBe("ready");
  });

  it("同一篇文档卸载重挂不发第二次 GET（读取不挂在挂载上）", async () => {
    const read = vi.fn().mockResolvedValue({ content: "服务端的正文" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    const first = renderSurface({ projectId: "p1", path: "开篇.md" });
    await waitFor(() => expect(store().getActive()?.draft).toBe("服务端的正文"));
    first.unmount();
    renderSurface({ projectId: "p1", path: "开篇.md" });
    await Promise.resolve();
    expect(read).toHaveBeenCalledTimes(1);
  });

  it("渲染一对没有会话条目的 (projectId, path) 不发任何请求（项目切换的那个窗口）", async () => {
    const read = vi.fn().mockResolvedValue({ content: "不该被读到" });
    setDocumentReaderForTests(read);
    await seedDocument("p1", "开篇.md", "正文");
    // 项目切换的那一次提交里，子组件的 effect 会先于父组件的 close() 跑：若读取挂在
    // 挂载上，这里就会拿 `开篇.md` 去**新项目**里读一次（旧版不存在的请求）。
    renderSurface({ projectId: "p2", path: "开篇.md" });
    expect(read).not.toHaveBeenCalled();
    expect(useDocumentSessionStore.getState().activeKey).toBe("p1::开篇.md");
  });

  it("保存成功后**不重新读取**（这就是设计 §8.2 记录的那次丢字：保存 → 重取 → 覆盖缓冲区）", async () => {
    const read = vi.fn().mockResolvedValue({ content: "服务端的正文" });
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "作者改过的正文" } });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", metaKey: true });
    await waitFor(() => expect(store().getActive()?.status).toBe("saved"));
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "作者改过的正文");
    // 保存前 1 次、保存后仍然 1 次：一次保存不得触发任何重读。
    expect(read).toHaveBeenCalledTimes(1);
    expect(store().getActive()?.draft).toBe("作者改过的正文");
  });

  it("迟到的读取不覆盖更新的草稿（key 相同也不行：草稿永远优先）", async () => {
    let release!: (value: { content: string }) => void;
    const read = vi.fn().mockReturnValue(new Promise<{ content: string }>((resolve) => {
      release = resolve;
    }));
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    renderSurface({ projectId: "p1", path: "开篇.md" });
    // 正文还没回来时不可编辑：不给作者一个「看起来是空文档」的表面。
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByRole("status").textContent).toBe(sentinel("common.loading"));
    release({ content: "服务端的正文" });
    await waitFor(() => expect(store().getActive()?.draft).toBe("服务端的正文"));
    store().edit("作者写的内容");
    // 再点开一次（或切走再切回）：**已有正文就不重读**，作者写的东西不会被动。
    store().requestOpen("p1", "开篇.md");
    expect(store().getActive()?.draft).toBe("作者写的内容");
    expect(store().getActive()?.dirty).toBe(true);
    expect(read).toHaveBeenCalledTimes(1);
  });

  it("打开失败：进入 error 并渲染可读文本的 role=alert（不允许无说明的失败）", async () => {
    const read = vi.fn().mockRejectedValue(new Error("断网"));
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    renderSurface({ projectId: "p1", path: "开篇.md" });
    await waitFor(() => expect(store().getActive()?.status).toBe("error"));
    const alert = screen.getByRole("alert");
    // 必须真的带文案：空 alert 等于「失败了但什么也不说」。
    expect(alert.textContent?.trim()).toBeTruthy();
    expect(alert.textContent).toContain("断网");
    // 打开失败时不给可编辑正文（没有内容可编辑）。
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("打开失败后**再点开同一篇**会重试，成功后错误消失、正文出现", async () => {
    const read = vi
      .fn()
      .mockRejectedValueOnce(new Error("断网"))
      .mockResolvedValueOnce({ content: "重试成功的正文" });
    setDocumentReaderForTests(read);
    store().requestOpen("p1", "开篇.md");
    renderSurface({ projectId: "p1", path: "开篇.md" });
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    // 用户在树里再点一次（旧版每次 loadNote 都重新 fetch）⇒ 必须真的再发一次。
    store().requestOpen("p1", "开篇.md");
    await waitFor(() => expect(store().getActive()?.draft).toBe("重试成功的正文"));
    expect(read).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("alert")).toBeNull();
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("重试成功的正文");
  });

  it("保存失败（服务端拒绝）：保留草稿、pill 转红并显示可读原因", async () => {
    const save = vi.fn().mockRejectedValue(new ApiError(500, "保存失败：磁盘只读", null, null));
    await seedDocument("p1", "开篇.md", "正文");
    store().edit("改过的正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", metaKey: true });
    await waitFor(() => expect(store().getActive()?.status).toBe("error"));
    expect(screen.getByRole("alert").textContent).toContain("保存失败：磁盘只读");
    // 草稿不能因为一次失败就消失，按钮也不能被禁掉（否则作者无法重试）。
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("改过的正文");
    expect((screen.getByRole("button", { name: sentinel("common.save") }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("保存结果**未知**（请求没走通，不是服务端拒绝）：进 unknown 而不是 error，也不伪造成成功", async () => {
    // 断网/超时时服务端可能已经落盘，因此不能宣称「失败」——这一档就是 unknown 的来处。
    // 若把它并进 error，重试语义会被写错（作者会以为内容一定没保存）。
    const save = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    await seedDocument("p1", "开篇.md", "正文");
    store().edit("改过的正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", metaKey: true });
    await waitFor(() => expect(store().getActive()?.status).toBe("unknown"));
    expect(store().getActive()?.dirty).toBe(true);
    expect(store().getActive()?.draft).toBe("改过的正文");
    expect(screen.getByRole("alert").textContent).toContain("Failed to fetch");
  });

  it("pill 文案随状态切换（就绪 → 未保存 → 失败），unknown 与 error 有意共用同一个 key", async () => {
    await seedDocument("p1", "开篇.md", "正文");
    const { container } = renderSurface({ projectId: "p1", path: "开篇.md" });
    // 用锚点读 pill：它的文案常常与按钮同 key（「保存中」/「已保存」两处同字），
    // 按文本查会同时命中按钮。
    const pill = () => container.querySelector("[data-document-status]")?.textContent;
    const pillStatus = () => container.querySelector("[data-document-status]")?.getAttribute("data-document-status");
    // 刚打开、没动过：缓冲区与服务端一致 → 「已保存」那一档（绿）。
    expect(pill()).toBe(sentinel("common.saved"));
    expect(pillStatus()).toBe("ready");
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "改" } });
    expect(pill()).toBe(sentinel("settings.unsaved_changes"));
    expect(pillStatus()).toBe("unsaved");
    // 保存结果未知：刻意与 error 共用 `common.error`（更细的分档见 STATUS_LABEL_KEY 的注释）。
    const request = store().beginSave()!.request;
    store().failSave(request, new TypeError("Failed to fetch"), "unknown");
    await waitFor(() => expect(pillStatus()).toBe("unknown"));
    expect(pill()).toBe(sentinel("common.error"));
  });

  it("按钮文案随状态切换：脏→保存、飞行中→保存中、干净→已保存", async () => {
    let release!: (value: { revisionId?: string | null }) => void;
    const save = vi.fn().mockReturnValue(new Promise<{ revisionId?: string | null }>((resolve) => {
      release = resolve;
    }));
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    expect(screen.getByRole("button", { name: sentinel("common.save") })).toBeTruthy();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "改" } });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", ctrlKey: true });
    await waitFor(() => expect(screen.getByRole("button", { name: sentinel("common.saving") })).toBeTruthy());
    release({ revisionId: "rev-2" });
    await waitFor(() => expect(screen.getByRole("button", { name: sentinel("common.saved") })).toBeTruthy());
    expect(store().getActive()?.sourceRevision).toBe("rev-2");
  });

  it("Ctrl+Shift+S 也保存（旧版不要求 !shiftKey），Ctrl+K 不保存（新 slice 里它不是保存键）", async () => {
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    store().edit("改过的正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    const textbox = screen.getByRole("textbox");
    fireEvent.keyDown(textbox, { key: "k", metaKey: true });
    expect(save).not.toHaveBeenCalled();
    fireEvent.keyDown(textbox, { key: "S", metaKey: true, shiftKey: true });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  });

  it("打开时展开该文档所在的各级目录（旧版 loadNote 的树侧动作）", async () => {
    setDocumentReaderForTests(vi.fn().mockResolvedValue({ content: "正文" }));
    store().requestOpen("p1", "第一卷/第一幕/开篇.md");
    renderSurface({ projectId: "p1", path: "第一卷/第一幕/开篇.md" });
    await waitFor(() => expect(useUiStore.getState().expandedFolders.has("第一卷")).toBe(true));
    expect(useUiStore.getState().expandedFolders.has("第一卷/第一幕")).toBe(true);
  });

  it("打开时把 URL 写成深链接（逐段编码、去掉 .md）；URL 已经一致时不重复写历史", async () => {
    setDocumentReaderForTests(vi.fn().mockResolvedValue({ content: "正文" }));
    store().requestOpen("p1", "第一卷/开篇.md");
    const first = renderSurface({ projectId: "p1", path: "第一卷/开篇.md" });
    await waitFor(() => expect(window.location.pathname).toBe("/%E7%AC%AC%E4%B8%80%E5%8D%B7/%E5%BC%80%E7%AF%87"));
    // 已经在这个 URL 上（刷新/前进后退回来）时不得再写一条历史，
    // 否则每刷新一次浏览器后退就多走一步。
    const historyLength = window.history.length;
    first.unmount();
    renderSurface({ projectId: "p1", path: "第一卷/开篇.md" });
    expect(window.history.length).toBe(historyLength);
  });

  // ── I2（二审 B）：store 里**一个**定时器，排程与触发都不查脏 ──────────────────

  /** 打字：`fireEvent.change` 就是旧版 `index.html:9795` 的 @input 那条路径。 */
  const typeInto = (value: string) => fireEvent.change(screen.getByRole("textbox"), { target: { value } });

  it("打字后约 1 秒自动保存一次；保存成功后不再重复排程", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("正文（改）");
    // 未到延时：一次都不许发（防抖的意义就在这里）。
    expect(save).not.toHaveBeenCalled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "正文（改）");
    expect(store().getActive()?.status).toBe("saved");
    // 保存成功后不得再排一次：再等两倍延时，仍然只有那一次 POST。
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(save).toHaveBeenCalledTimes(1);
  });

  it("打字期间连续输入只发一次（每次 input 重新武装同一个定时器）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("一");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    typeInto("一二"); // 还没到 1 秒又打了一个字
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    expect(save).not.toHaveBeenCalled(); // 累计 1.2 秒，但每次都被重新武装
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "一二");
  });

  it("Ctrl/Cmd+S **不取消**已排队的防抖定时器：手动一次 + 约 1 秒后防抖一次 = 两次 POST", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("正文（改）");
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", metaKey: true });
    await act(async () => {
      await Promise.resolve();
    });
    // 手动在先：此刻只有一次。
    expect(save).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    // 防抖那一次**照样发**（旧版 app.js:1141-1153 的 Ctrl+S 也不清 saveTimeout）。
    // 「顺手取消防抖」会让这条断言变成 1 —— Task 10 的编辑保存用例要按两次比对。
    expect(save).toHaveBeenCalledTimes(2);
    expect(save.mock.calls.map((call) => call[1])).toEqual(["正文（改）", "正文（改）"]);
    // 两次的目标都是这一篇（身份随载荷走）。
    expect(save.mock.calls.map((call) => call[0])).toEqual([
      { projectId: "p1", path: "开篇.md" },
      { projectId: "p1", path: "开篇.md" },
    ]);
  });

  it("卸载重挂后**再输入一次**：只发一次 POST（组件级定时器会发两次）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    const first = renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("正文（改）");
    // 编辑面被卸载（例如点「新建项目」把就绪分支换成表单），随后又重挂（取消）。
    first.unmount();
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    // ⚠️ 重挂之后**必须再输入一次**，这条断言才有判别力：修前的组件只在 `onChange` 武装
    // 定时器，若重挂后不再输入，两种实现都只有一个已武装的定时器、都只发一次 POST
    //（那样这条例用对「组件级 ref」的实现同样会绿——等于白写）。
    typeInto("正文（改二）");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1200);
    });
    // 组件级 ref 的实现：旧实例的定时器仍在（卸载不清），新实例又武装了一个
    // ⇒ 同一份内容被写两次。store 里只有一个定时器：第二个 input 直接重新武装它，只发一次。
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "正文（改二）");
  });

  it("打字 → 切换笔记 → 1 秒内：为**当时活动**的那篇发一次（旧版陈旧定时器的同序行为）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    // 先建第二幕、再建开篇：**后建的那篇是当前文档**（否则编辑面渲染的是另一个条目的草稿，
    // 而它的 props 指向开篇——那种错配生产里不会出现，WorkspaceMain 传的就是条目的 path）。
    await seedDocument("p1", "第二幕.md", "第二幕正文");
    await seedDocument("p1", "开篇.md", "开篇正文");
    // 打开开篇（当前文档），打字 → 武装定时器，然后切到第二幕。
    const view = renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("开篇改过");
    store().requestOpen("p1", "第二幕.md");
    view.rerender(
      <QueryClientProvider client={new QueryClient()}>
        <DocumentSurface projectId="p1" path="第二幕.md" save={save} />
      </QueryClientProvider>,
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1200);
    });
    // 旧版那条陈旧的 `saveTimeout` 触发时保存的是 `this.currentNote`——**当时**活动的那篇。
    // 因此这一次保存落在第二幕上（载荷是第二幕的草稿），而不是被取消、也不是写回开篇。
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "第二幕.md" }, "第二幕正文");
  });

  it("排程不查脏：把内容改回与已保存版本一致**也照样**武装一次（旧版 autoSave 不查脏）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("正文"); // 与已保存版本一致 ⇒ 不脏
    typeInto("正文（改）");
    typeInto("正文"); // 又改回来 ⇒ 依然不脏
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1200);
    });
    // 旧版 `@input` → `autoSave()` 是无条件武装的，因此这里会发一次（内容与已保存版本相同）。
    // 上一版实现加了「脏才排程」的收紧，二审已裁定照抄旧版。
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith({ projectId: "p1", path: "开篇.md" }, "正文");
  });

  it("防抖延时取自 /api/config（不是写死的 1000ms）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    const { hydrateAutosaveDelay } = await import("@app/state/document-session");
    await hydrateAutosaveDelay(async () => ({ autosaveDelayMs: 200 }));
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("改");
    // 1000ms 还没到就该已经写过了（旧版把这条延时的来源放在服务端配置里）。
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(save).toHaveBeenCalledTimes(1);
  });

  it("自动保存走的是**登记的保存实现**（与手动保存同一条路）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    await seedDocument("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("正文（改）");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1200);
    });
    // 若自动保存绕开 prop 直接调 service，这里会因为 save 没被调用而红。
    expect(save).toHaveBeenCalledTimes(1);
    expect(store().getActive()?.status).toBe("saved");
  });

  it("正文不进 query cache：组件源码里没有 react-query 的 import（结构性断言）", () => {
    // 匹配 import 语句而不是包名字面量（注释里会出现包名）。
    expect(surfaceSource).not.toMatch(/from\s+["']@tanstack\/react-query["']/);
    expect(surfaceSource).not.toMatch(/import\s*\(\s*["']@tanstack\/react-query["']/);
  });
});
