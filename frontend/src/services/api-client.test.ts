import { describe, expect, it } from "vitest";
import { ApiError, RequestCanceledError, createApiClient, type FetchLike } from "@app/services/api-client";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

function recordingFetch(response: Response) {
  const calls: Array<{ input: string; init: RequestInit | undefined }> = [];
  const fetchImpl: FetchLike = async (input, init) => {
    calls.push({ input: String(input), init });
    return response;
  };
  return { calls, fetchImpl };
}

describe("api-client", () => {
  it("项目作用域的客户端只加一个 project_id，并保持其余请求选项不变", async () => {
    const { calls, fetchImpl } = recordingFetch(jsonResponse({ ok: true }));
    const client = createApiClient({ fetchImpl }).forProject("project-a");

    const payload = await client.json("/api/notes?limit=10", {
      method: "POST",
      body: JSON.stringify({ content: "draft" }),
      headers: { "content-type": "application/json" },
    });

    expect(payload).toEqual({ ok: true });
    expect(calls).toHaveLength(1);
    const url = new URL(calls[0].input);
    expect(url.searchParams.get("project_id")).toBe("project-a");
    expect(url.searchParams.get("limit")).toBe("10");
    expect(calls[0].init?.method).toBe("POST");
    expect(calls[0].init?.credentials).toBe("same-origin");
    expect(calls[0].init?.body).toBe(JSON.stringify({ content: "draft" }));
  });

  it("暴露结构化的有界错误，并保持取消语义", async () => {
    const conflict = createApiClient({
      fetchImpl: async () => jsonResponse({ code: "revision_conflict", message: "stale" }, 409),
    });
    await expect(conflict.json("/api/notes/chapter.md")).rejects.toMatchObject({
      name: "ApiError",
      status: 409,
      code: "revision_conflict",
      message: "stale",
    });

    const aborted = createApiClient({
      fetchImpl: async () => {
        const error = new Error("aborted");
        error.name = "AbortError";
        throw error;
      },
    });
    await expect(aborted.json("/api/slow")).rejects.toBeInstanceOf(RequestCanceledError);
  });

  it("非 JSON 响应体被截断后放进 ApiError.details，不抛解析异常", async () => {
    const huge = "x".repeat(5_000);
    const client = createApiClient({
      fetchImpl: async () => new Response(huge, { status: 500, headers: { "content-type": "text/plain" } }),
    });

    const error = await client.json("/api/notes").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(500);
    // 4_000 是 MAX_ERROR_DETAIL_LENGTH，末尾带一个省略号
    expect(String((error as ApiError).details).length).toBeLessThanOrEqual(4_001);
  });

  it("text() 走 accept: text/plain，失败时抛出有界的 ApiError", async () => {
    const ok = createApiClient({ fetchImpl: async () => new Response("正文", { status: 200 }) });
    expect(await ok.text("/api/notes/a.md")).toBe("正文");

    const failed = createApiClient({ fetchImpl: async () => new Response("", { status: 404 }) });
    await expect(failed.text("/api/notes/a.md")).rejects.toMatchObject({ name: "ApiError", status: 404 });
  });

  it("空 projectId 被拒绝，且 forProject 不改动原实例", () => {
    const client = createApiClient({ fetchImpl: async () => jsonResponse({}) });
    expect(() => client.forProject("   ")).toThrow(/project_id is required/);
    expect(client.projectId).toBeNull();
    expect(client.forProject("p1").projectId).toBe("p1");
    expect(client.projectId).toBeNull();
  });
});
