import { beforeEach, describe, expect, it, vi } from "vitest";
import { useStoryStore } from "@app/state/story-store";

/**
 * 故事工作区的**视图态** store。
 *
 * 字段名与默认值逐字对齐旧版 `app.js` 的控制器字段（下方每个断言都标了行号），
 * 因为这一层是「同一份事实的两种表达」里被对照的那一侧；改名等于制造第二套口径。
 */

function reset() {
  localStorage.clear();
  useStoryStore.getState().resetForTests();
}

beforeEach(reset);

describe("story-store", () => {
  it("初值与 app.js 逐字对齐", () => {
    const state = useStoryStore.getState();
    expect(state.storyWorkspaceOpen).toBe(false); // app.js:547
    expect(state.storyWorkspaceView).toBe("overview"); // app.js:573
    expect(state.storyWorkspaceActiveSection).toBe("story-continue-writing"); // app.js:1474
    expect(state.storyHistoryOpen).toBe(false); // app.js:694
  });

  it("四个视图字段都能显式改写（硬纪律 2：状态变更走 set，不留定时器广播）", () => {
    const store = useStoryStore.getState;
    store().setStoryWorkspaceOpen(true);
    store().setStoryWorkspaceView("delivery");
    store().setStoryWorkspaceActiveSection("story-canon-boundary");
    store().setStoryHistoryOpen(true);
    expect(useStoryStore.getState()).toMatchObject({
      storyWorkspaceOpen: true,
      storyWorkspaceView: "delivery",
      storyWorkspaceActiveSection: "story-canon-boundary",
      storyHistoryOpen: true,
    });
  });

  it("setStoryWorkspaceActiveSection 不改其它字段、同值不产生新状态", () => {
    const store = useStoryStore.getState;
    store().setStoryWorkspaceOpen(true);
    const before = useStoryStore.getState();
    store().setStoryWorkspaceActiveSection(before.storyWorkspaceActiveSection);
    expect(useStoryStore.getState()).toBe(before);
    store().setStoryWorkspaceActiveSection("story-chapters");
    const after = useStoryStore.getState();
    expect(after).not.toBe(before);
    expect(after.storyWorkspaceOpen).toBe(true);
    expect(after.storyWorkspaceView).toBe("overview");
  });

  it("resetForTests 一并清四个字段（漏一个就是跨用例串味）", () => {
    const store = useStoryStore.getState;
    store().setStoryWorkspaceOpen(true);
    store().setStoryWorkspaceView("project-setup");
    store().setStoryWorkspaceActiveSection("story-deterministic-checks");
    store().setStoryHistoryOpen(true);
    store().resetForTests();
    expect(useStoryStore.getState()).toMatchObject({
      storyWorkspaceOpen: false,
      storyWorkspaceView: "overview",
      storyWorkspaceActiveSection: "story-continue-writing",
      storyHistoryOpen: false,
    });
  });

  it("这里只有视图态：字段集合是封闭的，数据一律归 query cache", () => {
    // 「一个对象装所有故事事实」正是旧版 `loadStoryState()`（app.js:2557-2600）的形态，
    // 也是总设计 §8 判定的双事实源。本 store 的键集合因此是**结构断言**：
    // 有人往里塞 storyChapters/storyEntities 这类数据字段，这里就会红。
    expect(Object.keys(useStoryStore.getState()).sort()).toEqual([
      "resetForTests",
      "setStoryHistoryOpen",
      "setStoryWorkspaceActiveSection",
      "setStoryWorkspaceOpen",
      "setStoryWorkspaceView",
      "storyHistoryOpen",
      "storyWorkspaceActiveSection",
      "storyWorkspaceOpen",
      "storyWorkspaceView",
    ]);
  });

  it("视图态不写 localStorage（旧版那四个字段都不是持久化偏好）", () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const store = useStoryStore.getState;
    store().setStoryWorkspaceOpen(true);
    store().setStoryWorkspaceView("tools");
    store().setStoryWorkspaceActiveSection("story-story-control");
    store().setStoryHistoryOpen(true);
    store().resetForTests();
    expect(setItem).not.toHaveBeenCalled();
    setItem.mockRestore();
  });
});
