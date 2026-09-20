/**
 * 故事工作区的滚动定位（scroll-spy）。搬运自 `frontend/app.js:1487-1551`，**只搬运不重构**：
 *
 * | 符号 | app.js | 说明 |
 * | --- | --- | --- |
 * | `scrollStoryWorkspaceTo` | `:1487-1497` | 点导航项 → 滚过去 + 写 active |
 * | `workspaceSectionAtScroll` | `:1499-1521` | 纯测量：滚动位置 → 段 id |
 * | `updateStoryWorkspaceActiveSection` | `:1536-1551` | 滚动事件 → 写 active（设计 §4.1 原写 1552，实测末行 `},` 在 1551） |
 *
 * **归并规则有两份**（设计 §2.7 的执行期更正，`BC-0125` 因此是双向契约）：
 * `story-story-control` 命中时记成 `story-canon-boundary` —— 滚动方向在 `:1550`、
 * 点击方向在 `:1493-1495`。两条独立的代码路径，只搬一份就是「滚动时高亮对、点导航时高亮错」，
 * 而且不会有任何断言变红。本文件两个方向都搬，测试各有一条判别式。
 * 理由照旧版注释：Story Commit 是刻意挂在正典边界下面的披露块，不新增第 7 个导航项。
 *
 * 三条形态说明（都是「不重构」的边界内改动）：
 * 1. 旧版读写 `this.storyWorkspaceActiveSection`；本文件**返回**该写的值，不碰 store。
 *    `updateStoryWorkspaceActiveSection` 在算出空串时返回传入的原值（对应 `:1546` 的 `if (id && …)`
 *    「不写」），`scrollStoryWorkspaceTo` 在目标不存在时返回 `null`（对应 `:1488-1489` 的**先取后改**：
 *    取不到 target 就 return，一个字段都不动）。调用方（Task 4）据 `null` 决定不写。
 * 2. 旧版直接 `document.getElementById`；本文件把它做成**可选注入参数**（默认仍是
 *    `document.getElementById`）。不注入就只能靠 DOM 桩去验归并窗口，而第 7 段之前那 7 个 id
 *    在新文档里根本不存在。
 * 3. **禁止**换成 `IntersectionObserver` 或加任何定时器（§2.7 判为行为改变）。旧版是
 *    `@scroll.passive` 驱动的纯测量，这里一个字不改。
 */

/** 被测的 7 个段 id，**顺序逐字**来自 `app.js:1538-1544`（DOM 契约，计划 7 的断言在读它）。 */
export const STORY_WORKSPACE_SECTION_IDS = [
  "story-continue-writing",
  "story-chapters",
  "story-settings-section",
  "story-relationships-section",
  "story-canon-boundary",
  "story-deterministic-checks",
  "story-story-control",
] as const;

/** 只需要这三项测量值 + 一个 top；真 `HTMLElement` / `HTMLElement` 滚动容器都满足。 */
export type ScrollSpyElement = {
  id: string;
  getBoundingClientRect(): { top: number };
};

export type ScrollSpyContainer = {
  scrollTop: number;
  clientHeight: number;
  scrollHeight: number;
  getBoundingClientRect(): { top: number };
};

/** `scrollStoryWorkspaceTo` 的目标：除测量外还得能滚（选项形状用 DOM lib 的 `ScrollIntoViewOptions`，
 *  旧版传的字面量是 `{ behavior: 'auto', block: 'start' }`）。 */
export type ScrollTargetElement = ScrollSpyElement & {
  scrollIntoView(options?: ScrollIntoViewOptions): void;
};

export type ScrollSpyGetElement = (id: string) => ScrollSpyElement | null;
export type ScrollTargetGetElement = (id: string) => ScrollTargetElement | null;

const byId = (id: string) => document.getElementById(id);

/**
 * `app.js:1499-1521`。四步逐字搬运：守卫 → 收集存在的段（**按 ids 顺序**，不是 DOM 顺序）→
 * 到底判定 → 阅读线窗口（preferredId 优先，`Math.min(88, clientHeight*0.16)`）。
 */
export function workspaceSectionAtScroll(
  container: ScrollSpyContainer | null | undefined,
  ids: string[],
  preferredId = "",
  getElement: ScrollSpyGetElement = byId,
): string {
  if (!container || !Array.isArray(ids)) return "";
  const sections = ids.map((id) => getElement(id)).filter(Boolean) as ScrollSpyElement[];
  if (!sections.length) return "";
  if (container.scrollTop + container.clientHeight >= container.scrollHeight - 4) {
    return sections[sections.length - 1].id;
  }
  // Section headings keep a small scroll margin for the sticky navigator. Use a shallow
  // reading line so the next section does not become active while the current one is still
  // dominant.（旧版注释，`:1508-1510`）
  const anchor =
    container.getBoundingClientRect().top + Math.min(88, container.clientHeight * 0.16);
  const preferred = sections.find((section) => section.id === preferredId);
  if (preferred) {
    const preferredTop = preferred.getBoundingClientRect().top;
    if (
      preferredTop >= container.getBoundingClientRect().top - 24 &&
      preferredTop <= anchor + 1
    ) {
      return preferred.id;
    }
  }
  const current = sections
    .filter((section) => section.getBoundingClientRect().top <= anchor + 1)
    .pop();
  return current?.id || sections[0].id;
}

/**
 * `app.js:1536-1551`（滚动方向）。`currentActiveSection` 就是旧版传给自己的
 * `this.storyWorkspaceActiveSection`（既是 preferredId，也是「不写」时的返回值）。
 */
export function updateStoryWorkspaceActiveSection(
  container: ScrollSpyContainer | null | undefined,
  currentActiveSection: string,
  ids: string[] = [...STORY_WORKSPACE_SECTION_IDS],
  getElement: ScrollSpyGetElement = byId,
): string {
  const id = workspaceSectionAtScroll(container, ids, currentActiveSection, getElement);
  if (id && id !== "story-story-control") return id;
  // Story Commit is intentionally reached through the canonical boundary action; keep its
  // disclosure state as the source of truth instead of adding a seventh nav item.（`:1547-1549`）
  if (id === "story-story-control") return "story-canon-boundary";
  return currentActiveSection;
}

/**
 * `app.js:1487-1497`（点击方向）。返回**该写入的 active 值**，目标不存在时返回 `null`
 * （旧版那一步就是 `return`，一个字段都不改）。
 *
 * 一处已知的形态差异（如实记下，不隐藏）：旧版是「先写 active，再 `scrollIntoView`」，
 * 本版把写交给调用方（Task 4），所以副作用顺序是「取 target → 滚 → 由调用方写」。
 * 只在 `scrollIntoView` **抛异常**时可观察（真浏览器里它不抛；jsdom 里它是 `undefined`，
 * 所以测试必须自己挂桩）：旧版会留下已写的 active，本版不会。
 */
export function scrollStoryWorkspaceTo(
  sectionId: string,
  getElement: ScrollTargetGetElement = byId,
): string | null {
  const target = getElement(sectionId);
  if (!target) return null;
  // Story Commit history is nested below the canonical boundary; keep the parent navigation
  // item active while the disclosure is opened and brought into view.（`:1490-1492`）
  const active = sectionId === "story-story-control" ? "story-canon-boundary" : sectionId;
  target.scrollIntoView({ behavior: "auto", block: "start" });
  return active;
}
