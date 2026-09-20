import { fireEvent, render } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuickSwitcher from "./QuickSwitcher";
import globalsCss from "@app/design/globals.css?raw";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "quick_switcher.placeholder", "quick_switcher.no_results", "quick_switcher.recent_hint",
  "quick_switcher.navigate", "quick_switcher.open", "quick_switcher.close",
];
const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "第二幕.md", name: "第二幕", type: "note" },
];

/**
 * 浮层根节点。**必须是 `document.body` 的直接子节点**——与 NameModal/TemplateModal/ConfirmModal
 * 同一条结构要求（评审 C2）：浮层渲染在侧栏内部时，侧栏的 `translate` 会变成 `fixed` 的包含块
 * （`fixed inset-0` 量到的是侧栏那一列）、`overflow-hidden` 会裁掉它、折叠时 `md:invisible`
 * 还会让它看不见也点不动。jsdom 不做布局，所以只能靠这条**结构断言**守住。
 *
 * 注意：浮层的内容**不在** RTL 的 `container` 里（portal 到 body），因此本文件全部用
 * `document` / `overlay()` 查询，不能用 `container.querySelector`。
 */
function overlay(): HTMLElement {
  const element = document.querySelector("[data-overlay='quick-switcher']");
  expect(element, "浮层不存在").toBeTruthy();
  expect(
    (element as HTMLElement).parentElement,
    "浮层必须 portal 到 document.body（评审 C2）",
  ).toBe(document.body);
  return element as HTMLElement;
}

const card = () => overlay().firstElementChild as HTMLElement;
const input = () => document.querySelector("#quickSwitcherInput") as HTMLInputElement;
const rows = () => Array.from(document.querySelectorAll("[data-quick-switcher-item]")) as HTMLElement[];
const selected = () => document.querySelectorAll(".quick-switcher-selected");

describe("QuickSwitcher", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("输入框自动聚焦、结果行带 data-quick-switcher-item", () => {
    const { container } = render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(document.activeElement).toBe(input());
    expect(container.querySelectorAll("[data-quick-switcher-item]")).toHaveLength(0);
    expect(rows()).toHaveLength(2);
    // 选中项有 .quick-switcher-selected 钩子（旧版是测试专用钩子，无 CSS 规则）
    expect(selected()).toHaveLength(1);
    expect(selected()[0]).toBe(rows()[0]);
  });

  it("无查询时显示「最近」提示；有查询无结果时显示空态", () => {
    render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(overlay().textContent).toContain(sentinel("quick_switcher.recent_hint"));
    // 提示与空态**互斥**（旧版 recent_hint 带 `x-show="quickSwitcherResults.length > 0"`）：
    // 只断言「出现了」的话，一个两条都渲染的实现照样绿。
    expect(overlay().textContent).not.toContain(sentinel("quick_switcher.no_results"));
    fireEvent.change(input(), { target: { value: "不存在" } });
    expect(overlay().textContent).toContain(sentinel("quick_switcher.no_results"));
    expect(overlay().textContent).not.toContain(sentinel("quick_switcher.recent_hint"));
    expect(rows()).toHaveLength(0);
  });

  it("ArrowDown/ArrowUp 移动选中项（不越界），Enter 打开选中项，Escape 关闭", () => {
    const onSelect = vi.fn();
    const onClose = vi.fn();
    render(<QuickSwitcher notes={notes} onSelect={onSelect} onClose={onClose} />);
    fireEvent.keyDown(input(), { key: "ArrowDown" });
    // 已在末条，不再下移（旧版 `Math.min(index + 1, results.length - 1)`）；
    // 不夹取的实现会走到 index=2，下面的 Enter 于是选中空条目、onSelect 一次都不被调用。
    fireEvent.keyDown(input(), { key: "ArrowDown" });
    expect(selected()[0]).toBe(rows()[1]);
    fireEvent.keyDown(input(), { key: "ArrowUp" });
    expect(selected()[0]).toBe(rows()[0]);
    // 已在首条，不再上移（旧版 `Math.max(index - 1, 0)`）。
    fireEvent.keyDown(input(), { key: "ArrowUp" });
    expect(selected()[0]).toBe(rows()[0]);
    fireEvent.keyDown(input(), { key: "Enter" });
    expect(onSelect).toHaveBeenCalledWith("第一卷/开篇.md");
    expect(onClose).toHaveBeenCalled();
    fireEvent.keyDown(input(), { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("鼠标悬停切换选中项（旧版 @mouseenter 语义）", () => {
    const onSelect = vi.fn();
    render(<QuickSwitcher notes={notes} onSelect={onSelect} onClose={vi.fn()} />);
    const list = rows();
    fireEvent.mouseEnter(list[1]);
    fireEvent.keyDown(input(), { key: "Enter" });
    expect(list[1].className).toContain("quick-switcher-selected");
    // 悬停后的 Enter 必须打开**被悬停**的那条：只断言类名的话，一个「悬停只改样式、
    // 不改选中索引」的实现能让类名红、但看不到 Enter 仍然打开第一条。
    expect(onSelect).toHaveBeenCalledWith("第二幕.md");
  });

  it("点击遮罩关闭（@click.self），点击卡片本身不关闭", () => {
    const onClose = vi.fn();
    render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={onClose} />);
    fireEvent.click(input());
    expect(onClose, "卡片内的点击不得关闭").not.toHaveBeenCalled();
    fireEvent.click(overlay());
    expect(onClose).toHaveBeenCalledTimes(1);
    // 卡片本体（遮罩的子节点）不关闭：`@click.self` 的语义。
    fireEvent.click(card());
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("点击结果行：打开该条并关闭浮层（旧版 selectQuickSwitcherNote 的两步）", () => {
    const onSelect = vi.fn();
    const onClose = vi.fn();
    render(<QuickSwitcher notes={notes} onSelect={onSelect} onClose={onClose} />);
    fireEvent.click(rows()[1]);
    expect(onSelect).toHaveBeenCalledWith("第二幕.md");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("浮层**上面**叠着另一层浮层的输入框时，在那个输入框里按 Enter 不打开本浮层的选中项（评审 I2）", () => {
    const onSelect = vi.fn();
    const onClose = vi.fn();
    render(
      <>
        <QuickSwitcher notes={notes} onSelect={onSelect} onClose={onClose} />
        {/* 模拟叠在上面的命名模态：它的输入框同样是 INPUT，同样在 document 上冒泡。 */}
        <input id="stacked-modal-input" />
      </>,
    );
    const stacked = document.querySelector("#stacked-modal-input") as HTMLInputElement;
    stacked.focus();
    fireEvent.keyDown(stacked, { key: "Enter" });
    // 旧版把整组键绑在 `#quickSwitcherInput` 自己的 `@keydown` 上（index.html:10560），
    // 那个事件永远到不了别处的输入框：不能打开笔记（会多一条 GET /api/notes/<path>）、
    // 也不能把切换器关掉。
    expect(onSelect, "在别处的输入框里按回车不得打开本浮层选中的条目").not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    // 反证：焦点回到本浮层的输入框时，同一次按键必须照常打开——否则上面两条断言对
    // 「Enter 完全不工作」的实现也成立。
    input().focus();
    fireEvent.keyDown(input(), { key: "Enter" });
    expect(onSelect).toHaveBeenCalledWith("第一卷/开篇.md");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("Escape 在输入框之外也能关闭（旧版是 @keydown.escape.window）", () => {
    const onClose = vi.fn();
    render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={onClose} />);
    // 事件源刻意不是输入框：只把 Escape 绑在输入框上的实现（或只在浮层节点上监听、
    // 而焦点在浮层之外时）在这里收不到事件。
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("行结构：title=path、Page 图标 aria-hidden、目录只在有目录时渲染、页脚是文字提示", () => {
    render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={vi.fn()} />);
    const list = rows();
    expect(list[0].getAttribute("title")).toBe("第一卷/开篇.md");
    // 图标必须是 aria-hidden：否则行内会多出一个可读的图标名，可访问名变成「Page 开篇 第一卷」。
    expect(list[0].querySelector("svg[aria-hidden='true']")).toBeTruthy();
    expect(list[0].textContent).toContain("开篇");
    expect(list[0].textContent).toContain("第一卷");
    // 没有目录的那条不渲染目录行（旧版 `x-show="note.folder"`）。
    expect(list[1].textContent).toContain("第二幕");
    expect(list[1].textContent?.replace("第二幕", "").trim()).toBe("");
    // 页脚：`↑↓` / `↵` / `esc` 是**文字**（键盘提示），不是图标；三个 key 文案都要在。
    // 页脚在卡片**内部**（旧版 index.html:10599-10605 的 `border-t` 那一块），不是遮罩的子节点。
    const footer = card().lastElementChild as HTMLElement;
    expect(footer.textContent).toContain("↑↓");
    expect(footer.textContent).toContain("↵");
    expect(footer.textContent).toContain("esc");
    expect(footer.textContent).toContain(sentinel("quick_switcher.navigate"));
    expect(footer.textContent).toContain(sentinel("quick_switcher.open"));
    expect(footer.textContent).toContain(sentinel("quick_switcher.close"));
    expect(footer.querySelector("svg")).toBeNull();
  });

  it("输入框的可访问名来自 quick_switcher.placeholder，结果容器是 #quickSwitcherResults", () => {
    render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(input().getAttribute("aria-label")).toBe(sentinel("quick_switcher.placeholder"));
    expect(input().getAttribute("placeholder")).toBe(sentinel("quick_switcher.placeholder"));
    expect(document.querySelector("#quickSwitcherResults")).toBeTruthy();
  });

  it("过滤：图片条目即使混进 props 也不出现；换查询后选中项回到第一条", () => {
    const mixed = [
      ...notes,
      { path: "图/开篇.png", name: "开篇", type: "image", folder: "图" },
    ];
    render(<QuickSwitcher notes={mixed} onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(rows()).toHaveLength(2);
    fireEvent.keyDown(input(), { key: "ArrowDown" });
    expect(selected()[0]).toBe(rows()[1]);
    // 旧版 `x-effect` 在 query 变化时把 index 归 0；不归零的实现此刻**没有任何行**带选中钩子。
    fireEvent.change(input(), { target: { value: "开篇" } });
    expect(rows()).toHaveLength(1);
    expect(selected()).toHaveLength(1);
    expect(selected()[0]).toBe(rows()[0]);
  });

  it("顶部对齐、层级 1200、内联 var() 引用必须是主题里真的存在的 token", () => {
    render(<QuickSwitcher notes={notes} onSelect={vi.fn()} onClose={vi.fn()} />);
    const root = overlay();
    // 顶部对齐（与居中的模态不同）：旧版 index.html:10545 的 `items-start pt-24`。
    expect(root.className).toContain("items-start");
    expect(root.className).toContain("pt-24");
    expect(Number(root.style.zIndex)).toBe(1200);
    // 内联样式引用了主题里不存在的自定义属性时整条声明在计算值阶段失效，**不报错**：
    // 第一版抄旧版样式表的 `--bg-primary` / `--text-secondary` 正是这么静默失效的。
    // jsdom 不解析变量，因此这里检验**引用本身**在主题源文件里有定义。
    //
    // 评审 I1：这条断言原先只遍历 `[root, card()]`——两层的内联样式分别只有
    // `background-color` + `z-index`（root）与**根本没有 style 属性**（card），于是正则
    // 循环体一次都不执行，用例**空转通过**；而组件里**唯一**的内联 `var()` 是选中行上的
    // `var(--accent-tint)`，从未被检查。现在把选中行纳入遍历，并断言**至少检查到一条引用**。
    const selectedRow = rows()[0];
    expect(selectedRow.getAttribute("style"), "选中行必须有内联的高亮底色").toContain("var(--accent-tint)");
    // 遍历的三层里，`selectedRow` **必然**带一条 `var(--accent-tint)`（上面那一条刚断言过），
    // 因此循环一定至少执行一次——非空转由那一条保证，不再另设计数器。
    // 曾经这里还有一条 `expect(checked).toBeGreaterThan(0)`：它被上面那条断言**蕴含**
    // （同一元素、同一属性串），单独不可能失败，属于「看起来更严」的假覆盖。
    for (const element of [root, card(), selectedRow]) {
      for (const match of (element.getAttribute("style") ?? "").matchAll(/var\((--[\w-]+)\)/g)) {
        expect(globalsCss, `内联样式引用了主题里不存在的 token：${match[1]}`).toContain(`${match[1]}:`);
      }
    }
  });
});
