import { describe, expect, it } from "vitest";
import {
  escapeHtmlAttr,
  filenameFromPath,
  folderFromPath,
  inferTypeFromPath,
  inferredNewItemTargetFolder,
} from "./path-utils";

describe("path-utils", () => {
  it("目录名与文件名切分", () => {
    expect(folderFromPath("a/b/c.md")).toBe("a/b");
    expect(folderFromPath("c.md")).toBe("");
    expect(filenameFromPath("a/b/c.md")).toBe("c.md");
  });

  it("类型推断表与旧版一致，未知扩展名回落 note", () => {
    expect(inferTypeFromPath("a.md")).toBe("note");
    expect(inferTypeFromPath("无扩展名")).toBe("note");
    expect(inferTypeFromPath("图.PNG")).toBe("image");
    expect(inferTypeFromPath("音.mp3")).toBe("audio");
    expect(inferTypeFromPath("影.mp4")).toBe("video");
    expect(inferTypeFromPath("文.pdf")).toBe("document");
    expect(inferTypeFromPath("怪.xyz")).toBe("note");
  });

  it("HTML 属性转义覆盖五个字符，空值给空串", () => {
    expect(escapeHtmlAttr("<a href=\"x\">&'</a>")).toBe("&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;");
    expect(escapeHtmlAttr("")).toBe("");
  });

  it("新条目落点：显式目录 > 当前文档所在目录 > 首页当前目录；空串是有意义的哨兵", () => {
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: "第一卷", currentNote: "a/b.md", selectedHomepageFolder: "x" })).toBe("第一卷");
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: "", currentNote: "a/b.md", selectedHomepageFolder: "x" })).toBe("");
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: null, currentNote: "a/b.md", selectedHomepageFolder: "x" })).toBe("a");
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: null, currentNote: "", selectedHomepageFolder: "x" })).toBe("x");
    expect(inferredNewItemTargetFolder({ dropdownTargetFolder: null, currentNote: "", selectedHomepageFolder: "" })).toBe("");
  });
});
