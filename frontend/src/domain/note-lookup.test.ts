import { describe, expect, it } from "vitest";
import { buildNoteLookupMaps, resolveMediaWikilink, resolveWikiLink, wikiLinkExists } from "./note-lookup";

// 两条同名笔记必须在**不同目录**：先到先得只会影响 byName/byNameLower/byEndPath 这几级，
// 而按路径命中（byPath）的一级总是精确等于目标，谁先谁后都返回同一条。
// 旧数据（`第一卷/开篇.md` 与根下的 `开篇.md`）里目标 `开篇.md` 在第 1 级 byPath 就命中，
// 于是把 setFirst 换成 map.set 断言照样绿——用例恒真，验不到任何东西。
const notes = [
  { path: "a/开篇.md", name: "开篇", type: "note" },
  { path: "b/开篇.md", name: "开篇", type: "note" },
  { path: "草稿.md", name: "草稿", type: "note" }, // 根下的普通条目，钉住 byPath 带 .md 的一级
  { path: "图/封面.png", name: "封面", type: "image" },
];

describe("note-lookup", () => {
  const maps = buildNoteLookupMaps(notes);

  it("按路径、去 .md 的路径、名称、末段路径逐级解析（八级优先级的顺序是承重的）", () => {
    expect(resolveWikiLink(maps, "草稿.md")).toBe("草稿"); // 1 级 byPath（整条路径当键）
    expect(resolveWikiLink(maps, "a/开篇.md")).toBe("a/开篇"); // 1 级 byPath
    expect(resolveWikiLink(maps, "a/开篇")).toBe("a/开篇"); // 2 级 byPath（去 .md 的路径也是键）
    expect(resolveWikiLink(maps, "开篇")).toBe("a/开篇"); // 5 级 byName，先到先得
    // 带前导斜杠的目标**解析不出来**，这是旧版的真实语义：byEndPath 的键是 `/开篇`，
    // 而查找侧拼的是 `'/' + targetLower`，传 `/开篇` 会拼成 `//开篇` 直接失配；
    // 而能命中 byEndPath 的目标（`开篇`）在第 6 级 byNameLower 就已被截住——byEndPath
    // 这两级在旧版里实际是够不到的。用 `app.js:7466-7539` 的逐字副本在 node 下跑过
    // oracle，确认返回 null；此处修正了 brief 原文写成 `"开篇"` 的断言。
    expect(resolveWikiLink(maps, "/开篇")).toBeNull();
    expect(resolveWikiLink(maps, "不存在")).toBeNull();
  });

  it("同名不同目录先到先得（setFirst 语义；改成 map.set 会翻成后到覆盖）", () => {
    expect(resolveWikiLink(maps, "开篇")).toBe("a/开篇");
    // 倒序输入：先到的变成 b/开篇.md，胜出的那一条也必须跟着换。
    const reordered = buildNoteLookupMaps([...notes].reverse());
    expect(resolveWikiLink(reordered, "开篇")).toBe("b/开篇");
  });

  it("wikiLinkExists 只是非空判断", () => {
    expect(wikiLinkExists(maps, "开篇")).toBe(true);
    expect(wikiLinkExists(maps, "没有")).toBe(false);
  });

  it("媒体按「带扩展名的文件名（小写）」查，笔记条目不进媒体表", () => {
    expect(resolveMediaWikilink(maps, "封面.PNG")).toBe("图/封面.png");
    expect(resolveMediaWikilink(maps, "开篇.md")).toBeNull();
  });
});
