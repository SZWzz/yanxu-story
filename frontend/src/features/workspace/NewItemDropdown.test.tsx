import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NewItemDropdown, { DROP_DOWN_ESTIMATED_HEIGHT, newDropdownPosition } from "./NewItemDropdown";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";

const KEYS = [
  "story.new_story_items", "story.new_document_items", "story.new_chapter", "story.new_project",
  "sidebar.new_drawing", "sidebar.new_note", "sidebar.new_folder", "sidebar.new_from_template",
  "sidebar.new_button",
];

describe("NewItemDropdown", () => {
  beforeEach(() => installSentinelDictionary(KEYS));

  it("两段菜单：故事新建三项 + 文档新建三项，每项都是 menuitem", () => {
    const { container } = render(
      <NewItemDropdown position={{ top: 10, left: 10 }} onAction={vi.fn()} onClose={vi.fn()} />,
    );
    expect(container.querySelector("[role='menu']")).toBeTruthy();
    expect(screen.getAllByRole("menuitem")).toHaveLength(6);
    expect(container.querySelector("#story-new-story-actions")).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: sentinel("story.new_chapter") })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: sentinel("sidebar.new_from_template") })).toBeTruthy();
  });

  it("点击菜单项转发动作，不自己决定落点", () => {
    const onAction = vi.fn();
    render(<NewItemDropdown position={{ top: 10, left: 10 }} onAction={onAction} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("menuitem", { name: sentinel("sidebar.new_folder") }));
    expect(onAction).toHaveBeenCalledWith("folder");
  });

  it("下拉是 fixed 定位，且带 z-index（旧版是 1000，低于模态的 1100/1200/1250）", () => {
    const { container } = render(
      <NewItemDropdown position={{ top: 42, left: 7 }} onAction={vi.fn()} onClose={vi.fn()} />,
    );
    const menu = container.firstElementChild as HTMLElement;
    expect(menu.style.position).toBe("fixed");
    expect(menu.style.top).toBe("42px");
    expect(menu.style.left).toBe("7px");
    expect(Number(menu.style.zIndex)).toBe(1000);
    // 超出视口时上翻所需的常量：旧版是 dropdownHeight = 330（test_story_ui.py:105 断言过）
    expect(container.querySelector("[data-dropdown-estimated-height]")?.getAttribute("data-dropdown-estimated-height")).toBe("330");
  });

  /**
   * 补：六项**每一项**都要转发自己的动作。
   *
   * 只断言「点了新建文件夹 → 'folder'」的实现，可能把所有项都接到同一个动作上；
   * 这里逐项点名，一个「六项共用一个 handler」的实现在第二项就会红。
   */
  it("六个菜单项各自转发不同的动作", () => {
    const onAction = vi.fn();
    render(<NewItemDropdown position={{ top: 0, left: 0 }} onAction={onAction} onClose={vi.fn()} />);
    const expected: Array<[string, string]> = [
      ["story.new_chapter", "chapter"],
      ["story.new_project", "project"],
      ["sidebar.new_drawing", "drawing"],
      ["sidebar.new_note", "note"],
      ["sidebar.new_folder", "folder"],
      ["sidebar.new_from_template", "template"],
    ];
    for (const [key, action] of expected) {
      fireEvent.click(screen.getByRole("menuitem", { name: sentinel(key) }));
      expect(onAction).toHaveBeenLastCalledWith(action);
    }
    expect(onAction).toHaveBeenCalledTimes(expected.length);
  });

  it("菜单的可访问名是 t('sidebar.new_button')，且图标都 aria-hidden", () => {
    const { container } = render(
      <NewItemDropdown position={{ top: 0, left: 0 }} onAction={vi.fn()} onClose={vi.fn()} />,
    );
    expect(container.querySelector("[role='menu']")?.getAttribute("aria-label")).toBe(
      sentinel("sidebar.new_button"),
    );
    // 六个图标（每项一个）都必须 aria-hidden：可访问名由可见文字承担，
    // 图标名漏出去会让 `getByRole("menuitem", { name })` 命中不到。
    const icons = container.querySelectorAll("svg");
    expect(icons).toHaveLength(6);
    icons.forEach((icon) => expect(icon.getAttribute("aria-hidden")).toBe("true"));
  });

  it("在菜单外按下指针时关闭（旧版 @click.outside）", () => {
    const onClose = vi.fn();
    const { container } = render(
      <NewItemDropdown position={{ top: 0, left: 0 }} onAction={vi.fn()} onClose={onClose} />,
    );
    fireEvent.pointerDown(container.firstElementChild as HTMLElement);
    expect(onClose, "菜单内部的按下不该关闭").not.toHaveBeenCalled();
    fireEvent.pointerDown(document.body);
    expect(onClose).toHaveBeenCalled();
  });
});

/**
 * 上翻估算常量（旧版 `app.js:11016` 的 `const dropdownHeight = 330`，值在
 * `test_story_ui.py:105` 被断言过）。jsdom 不做布局，因此无法靠渲染验证上翻；
 * 这条纯函数用例是它可被验证的唯一位置——`data-dropdown-estimated-height` 属性
 * 只是把这个常量带到 DOM 上，脱离本函数的常量就是悬空的。
 */
describe("newDropdownPosition", () => {
  const anchor = { top: 100, bottom: 130, left: 20, right: 220 };
  const viewport = { innerWidth: 1280, innerHeight: 800 };

  it("常规情况在锚点下方 4px、左对齐", () => {
    expect(newDropdownPosition(anchor, viewport)).toEqual({ top: 134, left: 20 });
  });

  it("下方放不下时翻到锚点上方", () => {
    const low = { top: 700, bottom: 730, left: 20, right: 220 };
    expect(newDropdownPosition(low, viewport).top).toBe(700 - DROP_DOWN_ESTIMATED_HEIGHT - 4);
    expect(DROP_DOWN_ESTIMATED_HEIGHT).toBe(330);
  });

  it("右侧放不下时按右边缘对齐", () => {
    const right = { top: 100, bottom: 130, left: 1200, right: 1400 };
    expect(newDropdownPosition(right, viewport).left).toBe(1400 - 200);
  });
});
