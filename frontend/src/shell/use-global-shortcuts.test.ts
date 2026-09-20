import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useGlobalShortcuts } from "./use-global-shortcuts";
import {
  resetDocumentReaderForTests,
  setDocumentReaderForTests,
  useDocumentSessionStore,
} from "@app/state/document-session";
import { useUiStore } from "@app/state/ui-store";

/**
 * 全局快捷键的单测。
 *
 * **这里只测「按键 → 状态」这一跳**：真实的 POST 计数（一次 Ctrl/Cmd+S 只发一条
 * `POST /api/notes/<path>`）在 `document/DocumentSurface.test.tsx` 里按生产接线验
 * ——那边有真的 `save` 注入点，也就是请求边界；这里把 `saveNow` 换成 spy，验的是
 * 「快捷键有没有接上、接了几次」。
 *
 * 派发用 `window.dispatchEvent(new KeyboardEvent(...))`：旧版的唯一一处监听就挂在
 * `window` 上（`app.js:1141` 的 `window.addEventListener('keydown', ...)`），而真实按键
 * 是从焦点元素冒泡到 window 的——在 window 上派发走的正是同一条路径的最后一段。
 */

const ui = () => useUiStore.getState();
const session = () => useDocumentSessionStore.getState();

function press(init: KeyboardEventInit): KeyboardEvent {
  const event = new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init });
  window.dispatchEvent(event);
  return event;
}

/** 走**生产路径**把一篇文档打开（注入读取实现），让 `getActive().path` 有值。 */
async function seedOpenDocument(projectId: string, path: string): Promise<void> {
  setDocumentReaderForTests(async () => ({ content: "正文" }));
  session().requestOpen(projectId, path);
  for (let i = 0; i < 20 && session().getActive() === null; i += 1) {
    await Promise.resolve();
  }
  expect(session().getActive()?.path).toBe(path);
  resetDocumentReaderForTests();
}

describe("useGlobalShortcuts", () => {
  beforeEach(() => {
    localStorage.clear();
    ui().resetForTests();
    session().resetForTests();
    resetDocumentReaderForTests();
    window.history.replaceState(null, "", "/app.html");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("Ctrl/Cmd + Alt + P 打开 Quick Switcher（不是 Ctrl+K）", () => {
    renderHook(() => useGlobalShortcuts());
    const ctrl = press({ key: "p", ctrlKey: true, altKey: true });
    expect(ui().quickSwitcherOpen).toBe(true);
    // 旧版这一支 `preventDefault()` 之后直接 return（`app.js:1156-1160`）。
    expect(ctrl.defaultPrevented).toBe(true);

    ui().setQuickSwitcherOpen(false);
    press({ key: "P", metaKey: true, altKey: true });
    expect(ui().quickSwitcherOpen).toBe(true);

    // 大写/无 Alt 的组合都不是它。
    ui().setQuickSwitcherOpen(false);
    press({ key: "p", ctrlKey: true });
    press({ key: "p", altKey: true });
    expect(ui().quickSwitcherOpen).toBe(false);
  });

  it("Ctrl/Cmd + K **不**打开 Quick Switcher（旧版注释与绑定不一致，以 app.js:1156 为准）", () => {
    renderHook(() => useGlobalShortcuts());
    // `index.html:10542` 的注释写「Ctrl+K」，而绑定是 Cmd/Ctrl+Alt+P；
    // Ctrl/Cmd+K 是**编辑器内**的插入链接（`app.js:1277`），本切片不在这里接。
    const event = press({ key: "k", metaKey: true });
    expect(ui().quickSwitcherOpen).toBe(false);
    press({ key: "k", ctrlKey: true });
    expect(ui().quickSwitcherOpen).toBe(false);
    // 连「打开状态没被开出来」之外，也不该顺手打开任何其它浮层。
    expect(ui().nameModal).toBeNull();
    // Ctrl+K 上没有 preventDefault：浏览器/编辑器的默认行为留给计划 6 的编辑器。
    expect(event.defaultPrevented).toBe(false);
  });

  it("Ctrl/Cmd + Alt + N / F 打开命名模态，落点由 inferredNewItemTargetFolder 决定", () => {
    renderHook(() => useGlobalShortcuts());
    // 没有打开文档时落到首页当前目录（旧版 `this.selectedHomepageFolder || ''`）。
    ui().goToHomepageFolder("第一卷");
    const newNote = press({ key: "n", ctrlKey: true, altKey: true });
    expect(newNote.defaultPrevented).toBe(true);
    expect(ui().nameModal).toEqual({ kind: "note", targetFolder: "第一卷", value: "" });

    ui().closeNameModal();
    press({ key: "f", metaKey: true, altKey: true });
    expect(ui().nameModal).toEqual({ kind: "folder", targetFolder: "第一卷", value: "" });

    // 大写键名同样命中（旧版用 `e.key.toLowerCase()`）。
    ui().closeNameModal();
    press({ key: "N", ctrlKey: true, altKey: true });
    expect(ui().nameModal?.kind).toBe("note");
  });

  it("打开中的文档是最强上下文：Ctrl/Cmd + Alt + N 落到**它所在的目录**", async () => {
    await seedOpenDocument("p1", "第二卷/第三幕/开篇.md");
    ui().goToHomepageFolder("别处");
    renderHook(() => useGlobalShortcuts());
    press({ key: "n", ctrlKey: true, altKey: true });
    // 少接 `currentNote` 的实现会落回「别处」（红），完全不传落点的实现是空串（也红）。
    expect(ui().nameModal?.targetFolder).toBe("第二卷/第三幕");
  });

  it("Ctrl/Cmd + S 保存一次：不要求 !shiftKey、focus 在哪都一样、且只调用一次 saveNow", () => {
    const saveNow = vi.spyOn(session(), "saveNow").mockImplementation(() => {});
    renderHook(() => useGlobalShortcuts());

    const meta = press({ key: "s", metaKey: true });
    expect(meta.defaultPrevented).toBe(true);
    expect(saveNow).toHaveBeenCalledTimes(1);

    // 旧版 `app.js:1147` 没有 `!e.shiftKey`：Ctrl/Cmd+Shift+S 同样保存（怪癖保留）。
    press({ key: "S", metaKey: true, shiftKey: true });
    expect(saveNow).toHaveBeenCalledTimes(2);

    // ctrlKey 一侧同样命中（旧版是 `e.ctrlKey || e.metaKey`）。
    press({ key: "s", ctrlKey: true });
    expect(saveNow).toHaveBeenCalledTimes(3);

    // 无关按键不得保存：Ctrl+K 是插入链接、Ctrl+Z 是撤销，都不走这里。
    press({ key: "k", ctrlKey: true });
    press({ key: "z", ctrlKey: true });
    expect(saveNow).toHaveBeenCalledTimes(3);
  });

  it("一次按键只保存一次（两处绑定并存时这里会是 2）", () => {
    const saveNow = vi.spyOn(session(), "saveNow").mockImplementation(() => {});
    renderHook(() => useGlobalShortcuts());
    press({ key: "s", metaKey: true });
    // 与下面那条「焦点在编辑器里」的用例合起来：本切片把绑定收敛到**这一处**，
    // 编辑面不再自己绑（否则同一次按键会走两条路，各发一条 POST）。
    expect(saveNow).toHaveBeenCalledTimes(1);
  });

  it("更近的处理器已经 preventDefault 的 Ctrl/Cmd+S 不再保存（编辑器的让位守卫）", () => {
    const saveNow = vi.spyOn(session(), "saveNow").mockImplementation(() => {});
    renderHook(() => useGlobalShortcuts());
    // 模拟「更近的处理器（计划 6 的编辑器）自己处理了这次按键并 preventDefault」。
    const handled = new KeyboardEvent("keydown", {
      key: "s",
      metaKey: true,
      bubbles: true,
      cancelable: true,
    });
    handled.preventDefault();
    window.dispatchEvent(handled);
    expect(saveNow).not.toHaveBeenCalled();
    // 反证：同一次按键**没有**被 preventDefault 时会保存——否则上面那条断言恒真。
    press({ key: "s", metaKey: true });
    expect(saveNow).toHaveBeenCalledTimes(1);
  });

  it("卸载后不再响应（StrictMode 的卸载/重挂不会留下第二个监听）", () => {
    const saveNow = vi.spyOn(session(), "saveNow").mockImplementation(() => {});
    const { unmount } = renderHook(() => useGlobalShortcuts());
    press({ key: "s", ctrlKey: true });
    expect(saveNow).toHaveBeenCalledTimes(1);
    unmount();
    press({ key: "s", ctrlKey: true });
    press({ key: "p", ctrlKey: true, altKey: true });
    // 少一个 cleanup 的实现会在这里各多一次：一次按键两条 POST 的来源之一。
    expect(saveNow).toHaveBeenCalledTimes(1);
    expect(ui().quickSwitcherOpen).toBe(false);
  });
});
