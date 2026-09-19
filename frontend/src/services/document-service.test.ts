import { describe, expect, it } from "vitest";
import { createApiClient, type FetchLike } from "@app/services/api-client";
import { createDocumentService } from "@app/services/document-service";

function recording() {
  const calls: Array<{ method: string; url: string; body: unknown }> = [];
  const fetchImpl: FetchLike = async (input, init) => {
    calls.push({
      method: init?.method ?? "GET",
      url: String(input),
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    });
    return new Response(JSON.stringify({ path: "x", content: "" }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };
  return { calls, service: createDocumentService(createApiClient({ fetchImpl, baseUrl: "http://127.0.0.1:5174" })) };
}

describe("document-service", () => {
  it("读取单篇：路径原样进入 URL（不逐段编码），project_id 进查询串", async () => {
    const { calls, service } = recording();
    await service.read("novel", "第一卷/开篇.md");
    expect(calls[0].method).toBe("GET");
    // 旧版 app.js:10603 用原始路径插值；浏览器会做百分号编码，但斜杠保持字面量。
    // URL.pathname 对非 ASCII 永远返回百分号编码形态，所以这里断言的就是**线上形态**：
    // 中文段被编码、而分隔斜杠是字面量 `/`；若实现改成逐段 encodeURIComponent，
    // 这里会看到 `%2F`（本断言正是为了钉死这条差异）。
    expect(new URL(calls[0].url).pathname).toBe("/api/notes/%E7%AC%AC%E4%B8%80%E5%8D%B7/%E5%BC%80%E7%AF%87.md");
    // 解回来必须等于原始路径：证明没有二次编码。
    expect(decodeURIComponent(new URL(calls[0].url).pathname)).toBe("/api/notes/第一卷/开篇.md");
    expect(new URL(calls[0].url).search).toBe("?project_id=novel");
  });

  it("保存是 last-write-wins，body 只有 content（不伪造 CAS）", async () => {
    const { calls, service } = recording();
    await service.save("novel", "开篇.md", "# 开篇");
    expect(calls[0].method).toBe("POST");
    expect(calls[0].body).toEqual({ content: "# 开篇" });
  });

  it("新建等价于保存空内容；删除走 DELETE 同一路径", async () => {
    const { calls, service } = recording();
    await service.create("novel", "新章.md");
    await service.remove("novel", "新章.md");
    expect(calls[0].body).toEqual({ content: "" });
    expect(calls[1].method).toBe("DELETE");
    // 同上：pathname 是百分号编码形态，斜杠保持字面量。
    expect(new URL(calls[1].url).pathname).toBe("/api/notes/%E6%96%B0%E7%AB%A0.md");
  });
});
