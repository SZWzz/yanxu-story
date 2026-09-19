import { describe, expect, it } from "vitest";
import { createApiClient, type FetchLike } from "@app/services/api-client";
import { createProjectService } from "@app/services/project-service";

function recording(body: unknown = { ok: true }) {
  const calls: Array<{ method: string; url: string; body: unknown }> = [];
  const fetchImpl: FetchLike = async (input, init) => {
    calls.push({
      method: init?.method ?? "GET",
      url: String(input),
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    });
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  };
  return { calls, service: createProjectService(createApiClient({ fetchImpl, baseUrl: "http://127.0.0.1:5174" })) };
}

describe("project-service", () => {
  it("项目目录是全局请求：不带 project_id", async () => {
    const { calls, service } = recording({ projects: [], unclaimed_projects: [] });
    await service.listProjects();
    expect(calls[0].method).toBe("GET");
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/story/projects");
  });

  it("创建项目提交 project_id/name/description", async () => {
    const { calls, service } = recording({ id: "novel", name: "小说" });
    await service.createProject({ project_id: "novel", name: "小说" });
    expect(calls[0].method).toBe("POST");
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/story/projects");
    expect(calls[0].body).toEqual({ project_id: "novel", name: "小说", description: "" });
  });

  it("删除项目必须带 { confirm: true }（后端要求作者确认）", async () => {
    const { calls, service } = recording();
    await service.deleteProject("novel");
    expect(calls[0].method).toBe("DELETE");
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/story/projects/novel");
    expect(calls[0].body).toEqual({ confirm: true });
  });

  it("项目作用域的列表请求把 project_id 放进查询串", async () => {
    const { calls, service } = recording({ notes: [], folders: [] });
    await service.listNotes("novel");
    await service.listTemplates("novel");
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/notes?project_id=novel");
    expect(calls[1].url).toBe("http://127.0.0.1:5174/api/templates?project_id=novel");
  });

  it("文件夹与笔记的移动走 body（oldPath/newPath），路径不出现在 URL 里", async () => {
    const { calls, service } = recording();
    await service.moveFolder("novel", "第一卷", "第二卷");
    await service.moveNote("novel", "第一卷/开篇.md", "第二卷/开篇.md");
    await service.moveMedia("novel", "图/a.png", "图/b.png");
    expect(calls.map((c) => c.url)).toEqual([
      "http://127.0.0.1:5174/api/folders/move?project_id=novel",
      "http://127.0.0.1:5174/api/notes/move?project_id=novel",
      "http://127.0.0.1:5174/api/media/move?project_id=novel",
    ]);
    expect(calls[0].body).toEqual({ oldPath: "第一卷", newPath: "第二卷" });
    expect(calls[1].body).toEqual({ oldPath: "第一卷/开篇.md", newPath: "第二卷/开篇.md" });
  });

  it("删除文件夹整段转义（%2F），与旧版 encodeURIComponent 口径一致", async () => {
    const { calls, service } = recording();
    await service.deleteFolder("novel", "第一卷/第一幕");
    // 旧版 app.js:11467 对整个路径做 encodeURIComponent，斜杠也被转义；后端 {folder_path:path}
    // 会把它解回 "第一卷/第一幕"。逐段编码会得到不同的 URL 串，oracle 会报出这条差异。
    expect(calls[0].url).toBe(
      "http://127.0.0.1:5174/api/folders/%E7%AC%AC%E4%B8%80%E5%8D%B7%2F%E7%AC%AC%E4%B8%80%E5%B9%95?project_id=novel",
    );
    expect(calls[0].method).toBe("DELETE");
  });

  it("从模板建笔记提交 templateName/notePath", async () => {
    const { calls, service } = recording({ path: "第一卷/开篇.md" });
    await service.createNoteFromTemplate("novel", { templateName: "章节", notePath: "第一卷/开篇.md" });
    expect(calls[0].url).toBe("http://127.0.0.1:5174/api/templates/create-note?project_id=novel");
    expect(calls[0].body).toEqual({ templateName: "章节", notePath: "第一卷/开篇.md" });
  });

  it("列表请求把 AbortSignal 透传到 fetch（迟到响应靠取消丢弃）", async () => {
    const seen: Array<AbortSignal | null | undefined> = [];
    const fetchImpl: FetchLike = async (_input, init) => {
      seen.push(init?.signal);
      return new Response(JSON.stringify({ notes: [], folders: [] }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    };
    const service = createProjectService(createApiClient({ fetchImpl }));
    const controller = new AbortController();
    await service.listNotes("novel", { signal: controller.signal });
    expect(seen[0]).toBe(controller.signal);
  });
});
