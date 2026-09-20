import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import FavoritesSection from "./FavoritesSection";
import type { NoteSummary } from "@app/domain/folder-tree";
import { installSentinelDictionary, sentinel } from "@app/i18n/test-helpers";
import { useUiStore } from "@app/state/ui-store";

const KEYS = ["sidebar.favorites_title", "toolbar.remove_favorite"];

const NOTES: NoteSummary[] = [
  { path: "草稿.md", name: "草稿", type: "note", folder: "" },
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
];

/**
 * 收藏行的**降级形态**必须被钉住。
 *
 * `FavoritesSection` 的行是刻意的普通 `<div>` + `:title`（旧版 `index.html:7277-7283`），
 * **没有** `role`、**没有** `aria-label`：一篇同时出现在树里的笔记若在这里也是
 * `role="button"`，`getByRole("button", { name: "草稿" })` 就会同时命中「树里的行」
 * 「收藏区的行」「行内删除按钮」三处，Playwright 的严格模式随之违规。
 *
 * 这个文件存在的理由就是「把 `role="button"` 加回去，104 条单测仍然全绿」——
 * 也就是说，这个缺陷没有任何既有断言拦得住。下面的断言直接编码那条禁令。
 */
describe("FavoritesSection", () => {
  beforeEach(() => {
    localStorage.clear();
    useUiStore.getState().resetForTests();
    installSentinelDictionary(KEYS);
  });

  function renderSection(onOpenNote = vi.fn()) {
    useUiStore.getState().setFavorites(["草稿.md", "第一卷/开篇.md"]);
    const view = render(<FavoritesSection notes={NOTES} currentNote="" onOpenNote={onOpenNote} />);
    return { ...view, onOpenNote };
  }

  it("收藏行不带 role，也不带 aria-label（重复加上会让定位器同时命中三处）", () => {
    const { container } = renderSection();

    const row = container.querySelector("[data-path='草稿.md']");
    expect(row).toBeTruthy();
    expect(row?.getAttribute("role")).toBeNull();
    expect(row?.getAttribute("aria-label")).toBeNull();
    // `:title` 是旧版承载路径提示的形态，保留。
    expect(row?.getAttribute("title")).toBe("草稿.md");

    // **禁令的可执行形式**：收藏行不得答复「按笔记名取按钮」这类定位器。
    // 加回 `role="button"` 时行名会变成笔记名，这条立刻红。
    expect(screen.queryByRole("button", { name: "草稿" })).toBeNull();
    expect(screen.queryByRole("button", { name: "开篇" })).toBeNull();
    // 每行只有「移除」一个真按钮：整节 = 折叠开关 1 个 + 收藏行 2 个。
    expect(screen.getAllByRole("button")).toHaveLength(3);
    expect(screen.getAllByRole("button", { name: sentinel("toolbar.remove_favorite") })).toHaveLength(2);
  });

  it("点收藏行打开该笔记", () => {
    const { container, onOpenNote } = renderSection();
    fireEvent.click(container.querySelector("[data-path='第一卷/开篇.md']") as HTMLElement);
    expect(onOpenNote).toHaveBeenCalledWith("第一卷/开篇.md");
  });

  it("点移除按钮：只取消收藏，**不**打开该笔记", () => {
    const { onOpenNote } = renderSection();
    // 两行各有一个同名按钮，取第一行（草稿.md）的那个。
    const removeButtons = screen.getAllByRole("button", { name: sentinel("toolbar.remove_favorite") });
    fireEvent.click(removeButtons[0]);

    expect(useUiStore.getState().favorites).toEqual(["第一卷/开篇.md"]);
    // 旧版是 `@click.stop="toggleFavorite(...)"`：少了 stopPropagation 就会顺带打开文档。
    expect(onOpenNote, "移除收藏不得顺带打开该笔记").not.toHaveBeenCalled();
    expect(localStorage.getItem("noteFavorites")).toBe(JSON.stringify(["第一卷/开篇.md"]));
  });

  it("路径在树里找不到的收藏被跳过，且不渲染指向缺失文件的行", () => {
    useUiStore.getState().setFavorites(["已删除.md", "草稿.md"]);
    const { container } = render(
      <FavoritesSection notes={NOTES} currentNote="" onOpenNote={vi.fn()} />,
    );
    expect(container.querySelector("[data-path='已删除.md']")).toBeNull();
    expect(container.querySelector("[data-path='草稿.md']")).toBeTruthy();
  });
});
