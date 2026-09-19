import { describe, expect, it } from "vitest";
import { buildNoteLookupMaps, resolveMediaWikilink, resolveWikiLink, wikiLinkExists } from "./note-lookup";

const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note" },
  { path: "开篇.md", name: "开篇", type: "note" }, // 同名不同目录：先到先得
  { path: "图/封面.png", name: "封面", type: "image" },
];

describe("note-lookup", () => {
  const maps = buildNoteLookupMaps(notes);

  it("按路径、去 .md 的路径、名称、末段路径逐级解析（八级优先级的顺序是承重的）", () => {
    expect(resolveWikiLink(maps, "第一卷/开篇.md")).toBe("第一卷/开篇");
    expect(resolveWikiLink(maps, "第一卷/开篇")).toBe("第一卷/开篇");
    expect(resolveWikiLink(maps, "开篇.md")).toBe("开篇"); // 先到的根路径条目胜出
    expect(resolveWikiLink(maps, "开篇")).toBe("开篇");
    // 带前导斜杠的目标**解析不出来**，这是旧版的真实语义：byEndPath 的键是 `/开篇`，
    // 而查找侧拼的是 `'/' + targetLower`，传 `/开篇` 会拼成 `//开篇` 直接失配；
    // 而能命中 byEndPath 的目标（`开篇`）在第 6 级 byNameLower 就已被截住——byEndPath
    // 这两级在旧版里实际是够不到的。用 `app.js:7466-7539` 的逐字副本在 node 下跑过
    // oracle，确认返回 null；此处修正了 brief 原文写成 `"开篇"` 的断言。
    expect(resolveWikiLink(maps, "/开篇")).toBeNull();
    expect(resolveWikiLink(maps, "不存在")).toBeNull();
  });

  it("同名冲突先到先得（setFirst 语义）", () => {
    const reordered = buildNoteLookupMaps([...notes].reverse());
    expect(resolveWikiLink(reordered, "开篇.md")).toBe("开篇"); // 反向输入后仍是"开篇"这条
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
