import { describe, expect, it } from "vitest";
import {
  isProjectReady,
  projectOptionLabel,
  resolveActiveProjectId,
  validateProjectDraft,
} from "./project-state";

const projects = [
  { id: "default", name: "默认" },
  { id: "novel", name: "小说" },
];

describe("resolveActiveProjectId", () => {
  it("优先已存 id，其次 default，再次第一个项目，都没有则 null", () => {
    expect(resolveActiveProjectId({ projects, storedId: "novel", defaultId: "default" })).toBe("novel");
    expect(resolveActiveProjectId({ projects, storedId: "gone", defaultId: "default" })).toBe("default");
    expect(resolveActiveProjectId({ projects, storedId: "", defaultId: "nope" })).toBe("default");
    expect(resolveActiveProjectId({ projects: [{ id: "a", name: "A" }], storedId: "", defaultId: "default" })).toBe("a");
    expect(resolveActiveProjectId({ projects: [], storedId: "", defaultId: "default" })).toBeNull();
    // 「default」是 API 兼容值，不是可见的首个项目：它不在列表里就不能被选中。
    expect(resolveActiveProjectId({ projects: [{ id: "a", name: "A" }], storedId: "default", defaultId: "default" })).toBe("a");
  });

  it("就绪判定要求 id 与列表中的项目一致（四项与旧版 storyProjectReady 等价）", () => {
    expect(isProjectReady({ activeId: "novel", projects })).toBe(true);
    expect(isProjectReady({ activeId: "", projects })).toBe(false);
    expect(isProjectReady({ activeId: "gone", projects })).toBe(false);
  });

  it("下拉选项文案是「名称 · id」（中间点，两侧带空格）", () => {
    expect(projectOptionLabel({ id: "novel", name: "小说" })).toBe("小说 · novel");
  });
});

describe("validateProjectDraft", () => {
  it("id 必须是 [A-Za-z0-9][A-Za-z0-9._-]{0,63}，名称非空", () => {
    expect(validateProjectDraft({ project_id: "novel-1", name: "小说" }).valid).toBe(true);
    expect(validateProjectDraft({ project_id: "-bad", name: "小说" }).errors.project_id).toBeTruthy();
    expect(validateProjectDraft({ project_id: "a".repeat(65), name: "小说" }).errors.project_id).toBeTruthy();
    expect(validateProjectDraft({ project_id: "novel", name: "  " }).errors.name).toBeTruthy();
    expect(validateProjectDraft({ project_id: "小说", name: "小说" }).errors.project_id).toBeTruthy();
  });
});
