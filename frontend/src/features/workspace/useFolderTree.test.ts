import { describe, expect, it } from "vitest";
import { selectFolderTree } from "./useFolderTree";

const notes = [
  { path: "第一卷/开篇.md", name: "开篇", type: "note", folder: "第一卷" },
  { path: "草稿.md", name: "草稿", type: "note" },
];
const folders = ["第一卷", "_attachments"];

describe("selectFolderTree", () => {
  it("同一份输入与选项返回同一引用（派生数据必须按引用缓存，不按渲染计算）", () => {
    const a = selectFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    const b = selectFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(a).toBe(b);
  });

  it("输入或选项变化会重建", () => {
    const a = selectFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: false });
    expect(selectFolderTree(notes, folders, { sortMode: "z-a", hideUnderscoreFolders: false })).not.toBe(a);
    expect(selectFolderTree(notes, folders, { sortMode: "a-z", hideUnderscoreFolders: true })).not.toBe(a);
    expect(selectFolderTree([...notes], folders, { sortMode: "a-z", hideUnderscoreFolders: false })).not.toBe(a);
  });
});
