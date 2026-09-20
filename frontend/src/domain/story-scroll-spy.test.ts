import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  STORY_WORKSPACE_SECTION_IDS,
  scrollStoryWorkspaceTo,
  updateStoryWorkspaceActiveSection,
  workspaceSectionAtScroll,
} from "./story-scroll-spy";

/**
 * 滚动定位（`app.js:1487-1551`）的单测。三个实现要点，都来自实测：
 *
 * - jsdom 的 `getBoundingClientRect()` 恒返回全 0、`clientHeight` / `scrollHeight` 恒为 0，
 *   所以必须打桩；**桩本身要被钉住**（每个用例第一组断言就是读回桩值），否则整条归并断言恒真。
 * - 那 7 个 section id 在 Task 4 之前不存在于新文档，因此 `getElement` 是第 4 个注入口；
 *   本文件**同时**用真 DOM（默认 `document.getElementById`）与注入两种路径，前者钉「默认值没丢」。
 * - **归并规则有两份**（设计 §2.7 的执行期更正）：滚动方向在 `updateStoryWorkspaceActiveSection`
 *   (`:1550`)、点击方向在 `scrollStoryWorkspaceTo` (`:1493-1495`)。两个方向各一条判别用例。
 */

type Stub = { top: number };

function makeContainer(input: {
  scrollTop?: number;
  clientHeight?: number;
  scrollHeight?: number;
  top?: number;
}) {
  const container = document.createElement("div");
  Object.defineProperty(container, "clientHeight", { value: input.clientHeight ?? 400 });
  Object.defineProperty(container, "scrollHeight", { value: input.scrollHeight ?? 5000 });
  Object.defineProperty(container, "getBoundingClientRect", {
    value: (): Stub => ({ top: input.top ?? 0 }),
  });
  container.scrollTop = input.scrollTop ?? 0;
  document.body.append(container);
  return container;
}

function makeSection(id: string, top: number) {
  const element = document.createElement("div");
  element.id = id;
  Object.defineProperty(element, "getBoundingClientRect", { value: (): Stub => ({ top }) });
  document.body.append(element);
  return element;
}

/** 把 id 列表挂成真 DOM 节点（默认 getElement 路径用）。 */
function mountAll(topById: Record<string, number>) {
  for (const [id, top] of Object.entries(topById)) makeSection(id, top);
}

function getterOf(elements: Array<{ id: string; getBoundingClientRect(): Stub }>) {
  const byId = new Map(elements.map((element) => [element.id, element]));
  return (id: string) => byId.get(id) ?? null;
}

/** 归并测试共用的布局：7 段里只有 story-story-control 落在阅读线上方。 */
function layoutWithStoryControlActive() {
  mountAll({
    "story-continue-writing": 900,
    "story-chapters": 1000,
    "story-settings-section": 1100,
    "story-relationships-section": 1200,
    "story-canon-boundary": 1300,
    "story-deterministic-checks": 1400,
    "story-story-control": 10,
  });
}

beforeEach(() => {
  document.body.innerHTML = "";
});

afterEach(() => {
  document.body.innerHTML = "";
});

describe("STORY_WORKSPACE_SECTION_IDS（app.js:1538-1544）", () => {
  it("7 个 id 与顺序逐字搬运（DOM 契约，计划 7 与 ui-repair.spec.mjs:481 都在读它）", () => {
    expect([...STORY_WORKSPACE_SECTION_IDS]).toEqual([
      "story-continue-writing",
      "story-chapters",
      "story-settings-section",
      "story-relationships-section",
      "story-canon-boundary",
      "story-deterministic-checks",
      "story-story-control",
    ]);
  });
});

describe("workspaceSectionAtScroll（app.js:1499-1521）", () => {
  it("桩生效自检 + 阅读线取最后一段已越线的", () => {
    const container = makeContainer({ clientHeight: 400, scrollHeight: 5000 });
    expect(container.clientHeight).toBe(400);
    expect(container.scrollHeight).toBe(5000);
    const early = makeSection("story-continue-writing", 10);
    const late = makeSection("story-chapters", 300);
    expect(early.getBoundingClientRect().top).toBe(10);
    expect(late.getBoundingClientRect().top).toBe(300);
    // anchor = 0 + min(88, 400*0.16) = 64 → 只有 story-continue-writing 越线
    expect(workspaceSectionAtScroll(container, [...STORY_WORKSPACE_SECTION_IDS], "")).toBe(
      "story-continue-writing",
    );
  });

  it("一段都不存在 → 空串；container 为 null / ids 非数组 → 空串（:1500 的两条守卫）", () => {
    const container = makeContainer({});
    expect(container.clientHeight).toBe(400);
    expect(workspaceSectionAtScroll(container, [...STORY_WORKSPACE_SECTION_IDS], "")).toBe("");
    expect(workspaceSectionAtScroll(null, [...STORY_WORKSPACE_SECTION_IDS], "")).toBe("");
    expect(workspaceSectionAtScroll(container, "story-chapters" as unknown as string[], "")).toBe("");
  });

  it("没越线时回退到**第一段**（`current?.id || sections[0].id`）", () => {
    const container = makeContainer({ clientHeight: 400 });
    expect(container.clientHeight).toBe(400);
    makeSection("story-continue-writing", 500);
    makeSection("story-chapters", 700);
    expect(workspaceSectionAtScroll(container, [...STORY_WORKSPACE_SECTION_IDS], "")).toBe(
      "story-continue-writing",
    );
  });

  it("到底判定（:1505-1507）：scrollTop + clientHeight >= scrollHeight - 4 时取 ids 里**最后一个存在的**段", () => {
    const container = makeContainer({ scrollTop: 596, clientHeight: 400, scrollHeight: 1000 });
    expect(container.clientHeight).toBe(400);
    expect(container.scrollTop).toBe(596);
    expect(container.scrollHeight).toBe(1000);
    // DOM 挂载顺序刻意与 ids 顺序相反：DOM 最后一个存在的段是 story-canon-boundary，
    // 而 ids 里最后一个存在的段是 story-deterministic-checks（story-story-control 没挂）。
    makeSection("story-deterministic-checks", 900);
    makeSection("story-continue-writing", 10);
    makeSection("story-canon-boundary", 20);
    expect(workspaceSectionAtScroll(container, [...STORY_WORKSPACE_SECTION_IDS], "")).toBe(
      "story-deterministic-checks",
    );
    // 同一批节点、只换 ids 顺序 → 结果跟着 ids 顺序走，证明上面那条不是靠 DOM 顺序蒙对
    expect(
      workspaceSectionAtScroll(
        container,
        ["story-deterministic-checks", "story-canon-boundary", "story-continue-writing"],
        "",
      ),
    ).toBe("story-continue-writing");
  });

  it("到底判定的 4px 容差是承重的：再少 1px 就不算到底", () => {
    // scrollTop 595 + 400 = 995 < 1000 - 4 → 不触发到底分支，走阅读线
    const container = makeContainer({ scrollTop: 595, clientHeight: 400, scrollHeight: 1000 });
    expect(container.scrollTop).toBe(595);
    expect(container.clientHeight).toBe(400);
    makeSection("story-continue-writing", 10);
    makeSection("story-deterministic-checks", 900);
    expect(workspaceSectionAtScroll(container, [...STORY_WORKSPACE_SECTION_IDS], "")).toBe(
      "story-continue-writing",
    );
    const bottom = makeContainer({ scrollTop: 596, clientHeight: 400, scrollHeight: 1000 });
    expect(bottom.scrollTop).toBe(596);
    expect(workspaceSectionAtScroll(bottom, [...STORY_WORKSPACE_SECTION_IDS], "")).toBe(
      "story-deterministic-checks",
    );
  });

  it("preferredId 窗口命中时优先返回它，哪怕 ids 里还有更靠后的段也越了线（:1512-1515）", () => {
    const container = makeContainer({ clientHeight: 400 });
    expect(container.clientHeight).toBe(400);
    const first = makeSection("story-chapters", 60);
    const second = makeSection("story-settings-section", 64);
    expect(first.getBoundingClientRect().top).toBe(60);
    // anchor = 64 → 60 在 [0-24, 64+1] 窗口内 → 返回 preferred
    expect(
      workspaceSectionAtScroll(container, ["story-chapters", "story-settings-section"], "story-chapters"),
    ).toBe("story-chapters");
    // 同一个布局、不传 preferred → 走「最后越线段」，得到第二段：证明上面那条不是自证
    expect(
      workspaceSectionAtScroll(container, ["story-chapters", "story-settings-section"], ""),
    ).toBe("story-settings-section");
  });

  it("anchor 由 Math.min(88, clientHeight*0.16) 决定（:1511），窗口不随容器高度无限放大", () => {
    // clientHeight 800 → 0.16*800 = 128，被 Math.min 压回 88 → top=100 的 preferred 段**不**命中。
    // 丢掉 Math.min 就会得到 story-chapters，这条随即转红。
    const container = makeContainer({ clientHeight: 800 });
    expect(container.clientHeight).toBe(800);
    makeSection("story-continue-writing", 10);
    makeSection("story-chapters", 100);
    expect(
      workspaceSectionAtScroll(container, ["story-continue-writing", "story-chapters"], "story-chapters"),
    ).toBe("story-continue-writing");
    // 同一批节点、clientHeight 500 → 0.16*500 = 80 < 88，窗口更浅 → 结论同样是「不命中」
    document.body.innerHTML = "";
    makeSection("story-continue-writing", 10);
    makeSection("story-chapters", 100);
    const shorter = makeContainer({ clientHeight: 500 });
    expect(shorter.clientHeight).toBe(500);
    expect(
      workspaceSectionAtScroll(shorter, ["story-continue-writing", "story-chapters"], "story-chapters"),
    ).toBe("story-continue-writing");
    // 对照组：top 挪到 60、clientHeight 400 → anchor 64 → 命中，说明前两次的差异来自窗口而不是笔误
    document.body.innerHTML = "";
    makeSection("story-continue-writing", 10);
    const preferred = makeSection("story-chapters", 60);
    expect(preferred.getBoundingClientRect().top).toBe(60);
    const base = makeContainer({ clientHeight: 400 });
    expect(base.clientHeight).toBe(400);
    expect(
      workspaceSectionAtScroll(base, ["story-continue-writing", "story-chapters"], "story-chapters"),
    ).toBe("story-chapters");
  });

  it("窗口上界含 `anchor + 1` 这一格容差（:1515 与 :1519）", () => {
    const container = makeContainer({ clientHeight: 400 });
    expect(container.clientHeight).toBe(400);
    // anchor = 64 → top=65 恰好命中；去掉 +1 就差一格
    makeSection("story-continue-writing", 10);
    makeSection("story-chapters", 65);
    expect(
      workspaceSectionAtScroll(container, ["story-continue-writing", "story-chapters"], "story-chapters"),
    ).toBe("story-chapters");
    document.body.innerHTML = "";
    makeSection("story-continue-writing", 10);
    makeSection("story-chapters", 66);
    expect(
      workspaceSectionAtScroll(container, ["story-continue-writing", "story-chapters"], "story-chapters"),
    ).toBe("story-continue-writing");
  });

  it("preferredId 的下界是 containerTop - 24：越线过头的段不算命中", () => {
    const container = makeContainer({ clientHeight: 400 });
    expect(container.clientHeight).toBe(400);
    makeSection("story-chapters", -30);
    makeSection("story-settings-section", 10);
    // 丢掉 `- 24` 下界的话，-30 也会被当作「当前段」返回 preferred
    expect(
      workspaceSectionAtScroll(container, ["story-chapters", "story-settings-section"], "story-chapters"),
    ).toBe("story-settings-section");
    // 边界内一格（-24）就命中
    document.body.innerHTML = "";
    makeSection("story-chapters", -24);
    makeSection("story-settings-section", 10);
    expect(
      workspaceSectionAtScroll(container, ["story-chapters", "story-settings-section"], "story-chapters"),
    ).toBe("story-chapters");
  });

  it("第 4 参 getElement 是真注入口：只给假节点也能算，说明实现没有绕过它去查 document", () => {
    const container = makeContainer({ clientHeight: 400 });
    expect(container.clientHeight).toBe(400);
    // 文档里一个 section 都没有（下面全是假节点）→ 实现若硬用 document.getElementById 会返回 ""
    const fake = [
      { id: "story-continue-writing", getBoundingClientRect: () => ({ top: 10 }) },
      { id: "story-chapters", getBoundingClientRect: () => ({ top: 300 }) },
    ];
    expect(
      workspaceSectionAtScroll(
        container,
        ["story-continue-writing", "story-chapters"],
        "",
        getterOf(fake),
      ),
    ).toBe("story-continue-writing");
    expect(document.getElementById("story-chapters")).toBeNull();
  });

  it("containerTop 参与 anchor 计算（不是恒 0 的默认值）", () => {
    const container = makeContainer({ clientHeight: 400, top: 200 });
    expect(container.getBoundingClientRect().top).toBe(200);
    expect(container.clientHeight).toBe(400);
    // anchor = 200 + 64 = 264 → top=250 越线、top=300 未越线
    makeSection("story-chapters", 250);
    makeSection("story-settings-section", 300);
    expect(
      workspaceSectionAtScroll(container, ["story-chapters", "story-settings-section"], ""),
    ).toBe("story-chapters");
  });
});

describe("updateStoryWorkspaceActiveSection（app.js:1536-1551）—— 滚动方向", () => {
  it("BC-0125 判别式（滚动方向）：命中 story-story-control 时写入的是 story-canon-boundary", () => {
    const container = makeContainer({ clientHeight: 400 });
    expect(container.clientHeight).toBe(400);
    layoutWithStoryControlActive();
    expect(
      workspaceSectionAtScroll(container, [...STORY_WORKSPACE_SECTION_IDS], ""),
    ).toBe("story-story-control");
    expect(updateStoryWorkspaceActiveSection(container, "")).toBe("story-canon-boundary");
    expect(updateStoryWorkspaceActiveSection(container, "story-chapters")).toBe(
      "story-canon-boundary",
    );
  });

  it("其余 6 段原样写入：归并只针对 story-story-control", () => {
    for (const id of [
      "story-continue-writing",
      "story-chapters",
      "story-settings-section",
      "story-relationships-section",
      "story-canon-boundary",
      "story-deterministic-checks",
    ]) {
      document.body.innerHTML = "";
      const container = makeContainer({ clientHeight: 400 });
      expect(container.clientHeight).toBe(400);
      makeSection(id, 10);
      expect(updateStoryWorkspaceActiveSection(container, "")).toBe(id);
    }
  });

  it("算出空串时 active **不变**（:1546 的 `if (id && …)`）", () => {
    const container = makeContainer({ clientHeight: 400 });
    expect(container.clientHeight).toBe(400);
    expect(updateStoryWorkspaceActiveSection(container, "story-chapters")).toBe("story-chapters");
    expect(updateStoryWorkspaceActiveSection(null, "story-canon-boundary")).toBe(
      "story-canon-boundary",
    );
  });
});

describe("scrollStoryWorkspaceTo（app.js:1487-1497）—— 点击方向", () => {
  it("BC-0125 判别式（点击方向）：点 story-story-control 得到的 active 也是 story-canon-boundary", () => {
    const target = makeSection("story-story-control", 10);
    const scrollIntoView = vi.fn();
    target.scrollIntoView = scrollIntoView;
    expect(scrollStoryWorkspaceTo("story-story-control")).toBe("story-canon-boundary");
    // behavior/block 是旧版字面量（Task 4 明写不许换成 smooth）
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: "auto", block: "start" });
  });

  it("其余段原样返回，并且确实滚了目标", () => {
    const target = makeSection("story-chapters", 10);
    const scrollIntoView = vi.fn();
    target.scrollIntoView = scrollIntoView;
    expect(scrollStoryWorkspaceTo("story-chapters")).toBe("story-chapters");
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
  });

  it("目标不存在时**先取后改**：返回 null（调用方保持原 active），且不抛、不滚", () => {
    expect(scrollStoryWorkspaceTo("story-story-control")).toBeNull();
    expect(scrollStoryWorkspaceTo("story-no-such-section")).toBeNull();
  });

  it("注入 getElement 也能工作（Task 4 之前那些 id 不在新文档里）", () => {
    const scrollIntoView = vi.fn();
    const fake = { id: "story-story-control", getBoundingClientRect: () => ({ top: 0 }), scrollIntoView };
    expect(scrollStoryWorkspaceTo("story-story-control", (id) => (id === fake.id ? fake : null))).toBe(
      "story-canon-boundary",
    );
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: "auto", block: "start" });
    expect(
      scrollStoryWorkspaceTo("story-story-control", () => null),
    ).toBeNull();
  });
});
