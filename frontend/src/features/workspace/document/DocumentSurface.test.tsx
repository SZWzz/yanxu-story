import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import DocumentSurface from "./DocumentSurface";
import surfaceSource from "./DocumentSurface?raw";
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

/** 渲染壳：QueryClientProvider 是**故意保留**的——本组件不 import react-query（正文不进
 *  query cache），有 provider 也要能跑；少了它反而看不出一条「悄悄用了 useQuery」的改动。 */
function renderSurface(props: {
  projectId: string;
  path: string;
  save?: (content: string) => Promise<{ revisionId?: string | null }>;
}) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <DocumentSurface {...props} />
    </QueryClientProvider>,
  );
}

const store = () => useDocumentSessionStore.getState();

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

  it("编辑写进会话 store（不进 query cache），并显示脏状态", () => {
    store().open("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md" });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "正文（改）" } });
    expect(store().getActive()?.draft).toBe("正文（改）");
    expect(store().getActive()?.dirty).toBe(true);
  });

  it("Cmd/Ctrl+S 触发保存，且只保存一次（旧版 saveNote 的快捷键是 Ctrl/Cmd+S）", async () => {
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    store().open("p1", "开篇.md", "正文");
    store().edit("正文（改）");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", metaKey: true });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    // 保存内容取自会话 draft，不是 DOM 里当下的值再读一遍（避免读到半截输入法合成）
    expect(save).toHaveBeenCalledWith("正文（改）");
    await waitFor(() => expect(store().getActive()?.status).toBe("saved"));
  });

  it("保存按钮在未编辑时禁用（脏才可保存）", () => {
    store().open("p1", "开篇.md", "正文");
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

  it("渲染一对没有会话条目的 (projectId, path) 不发任何请求（项目切换的那个窗口）", () => {
    const read = vi.fn().mockResolvedValue({ content: "不该被读到" });
    setDocumentReaderForTests(read);
    store().open("p1", "开篇.md", "正文");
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
    expect(save).toHaveBeenCalledWith("作者改过的正文");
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
    store().open("p1", "开篇.md", "先到的正文");
    store().edit("作者写的内容");
    release({ content: "服务端的旧版本" });
    await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
    expect(store().getActive()?.draft).toBe("作者写的内容");
    expect(store().getActive()?.dirty).toBe(true);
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

  it("保存失败（服务端拒绝）：保留草稿、pill 转红并显示可读原因", async () => {
    const save = vi.fn().mockRejectedValue(new ApiError(500, "保存失败：磁盘只读", null, null));
    store().open("p1", "开篇.md", "正文");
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
    store().open("p1", "开篇.md", "正文");
    store().edit("改过的正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "s", metaKey: true });
    await waitFor(() => expect(store().getActive()?.status).toBe("unknown"));
    expect(store().getActive()?.dirty).toBe(true);
    expect(store().getActive()?.draft).toBe("改过的正文");
    expect(screen.getByRole("alert").textContent).toContain("Failed to fetch");
  });

  it("pill 文案随状态切换（就绪 → 未保存 → 失败），unknown 与 error 有意共用同一个 key", async () => {
    store().open("p1", "开篇.md", "正文");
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
    store().open("p1", "开篇.md", "正文");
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
    store().open("p1", "开篇.md", "正文");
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


  // ── I2：1 秒防抖自动保存（旧版 autoSave，app.js:11479-11517） ────────────────

  /** 打字：`fireEvent.change` 就是旧版 `index.html:9795` 的 @input 那条路径。 */
  const typeInto = (value: string) => fireEvent.change(screen.getByRole("textbox"), { target: { value } });

  it("打字后约 1 秒自动保存一次；保存成功后不再重复排程", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    store().open("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("正文（改）");
    // 未到延时：一次都不许发（防抖的意义就在这里）。
    expect(save).not.toHaveBeenCalled();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith("正文（改）");
    expect(store().getActive()?.status).toBe("saved");
    // 保存成功后不得再排一次：再等两倍延时，仍然只有那一次 POST。
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(save).toHaveBeenCalledTimes(1);
  });

  it("打字期间连续输入只发一次（每次 input 重新排程）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    store().open("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("一");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    typeInto("一二"); // 还没到 1 秒又打了一个字
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    expect(save).not.toHaveBeenCalled(); // 累计 1.2 秒，但每次都被重新排程
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith("一二");
  });

  it("Ctrl/Cmd+S **不取消**已排队的防抖定时器：手动一次 + 约 1 秒后防抖一次 = 两次 POST", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    store().open("p1", "开篇.md", "正文");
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
    expect(save.mock.calls.map((call) => call[0])).toEqual(["正文（改）", "正文（改）"]);
  });

  it("防抖延时取自 /api/config（不是写死的 1000ms）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    const { hydrateAutosaveDelay } = await import("@app/state/document-session");
    await hydrateAutosaveDelay(async () => ({ autosaveDelayMs: 200 }));
    store().open("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "改" } });
    // 1000ms 还没到就该已经写过了（旧版把这条延时的来源放在服务端配置里）。
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(save).toHaveBeenCalledTimes(1);
  });

  it("切换文档会清掉挂起的定时器（那一篇不再发 POST）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    store().open("p1", "开篇.md", "正文");
    store().open("p1", "第二幕.md", "第二幕正文");
    const view = renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("开篇改过");
    // 切到另一篇文档（换的是 path → 触发切换清理）
    view.rerender(
      <QueryClientProvider client={new QueryClient()}>
        <DocumentSurface projectId="p1" path="第二幕.md" save={save} />
      </QueryClientProvider>,
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(save).not.toHaveBeenCalled();
  });

  it("未变脏不排程（把内容改回与已保存版本一致）", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    store().open("p1", "开篇.md", "正文");
    renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("正文"); // 与已保存版本一致 ⇒ 不脏
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(save).not.toHaveBeenCalled();
    expect(store().getActive()?.dirty).toBe(false);
  });

  it("卸载时不清定时器（组件没了，作者刚打的字仍要落盘）；文档切走则一次都不写", async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockResolvedValue({ revisionId: "rev-2" });
    store().open("p1", "开篇.md", "正文");
    const view = renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("正文（改）");
    view.unmount(); // 旧版编辑器是 x-show 不卸载；本切片条件渲染会卸载
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(save).toHaveBeenCalledTimes(1);

    // 反向：定时器只对排程时那篇文档负责——切走之后它一次都不许写。
    save.mockClear();
    const second = renderSurface({ projectId: "p1", path: "开篇.md", save });
    typeInto("再改一次");
    store().requestOpen("p1", "第二幕.md");
    store().open("p1", "第二幕.md", "第二幕正文");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(save).not.toHaveBeenCalled();
    // 当前文档仍是第二幕，它的草稿没有被别人写掉。
    expect(store().getActive()?.path).toBe("第二幕.md");
    expect(store().getActive()?.dirty).toBe(false);
    second.unmount();
  });

  it("正文不进 query cache：组件源码里没有 react-query 的 import（结构性断言）", () => {
    // 匹配 import 语句而不是包名字面量（注释里会出现包名）。
    expect(surfaceSource).not.toMatch(/from\s+["']@tanstack\/react-query["']/);
  });
});
