import { describe, expect, it } from "vitest";
import { SYSTEM_NOTE_PATHS, isStorySystemNote } from "./system-notes";

describe("system-notes", () => {
  it("四篇固定资料笔记", () => {
    expect([...SYSTEM_NOTE_PATHS].sort()).toEqual(["世界.md", "人物.md", "关系.md", "故事线.md"].sort());
  });

  it("三条件缺一不可：类型是 note、路径无层级、名称在集合内", () => {
    expect(isStorySystemNote({ path: "人物.md", name: "人物", type: "note" })).toBe(true);
    // 目录里的同名文件不算系统笔记
    expect(isStorySystemNote({ path: "附录/人物.md", name: "人物", type: "note" })).toBe(false);
    // 媒体不算
    expect(isStorySystemNote({ path: "人物.md", name: "人物", type: "image" })).toBe(false);
    expect(isStorySystemNote({ path: "草稿.md", name: "草稿", type: "note" })).toBe(false);
    expect(isStorySystemNote(null)).toBe(false);
  });
});
