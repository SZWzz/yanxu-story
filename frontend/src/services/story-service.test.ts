import { beforeEach, describe, expect, it } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClientProvider, useQueries, useQuery } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { applyTranslations, t } from "@app/i18n";
import { createApiClient, type FetchLike } from "@app/services/api-client";
import { createStoryService, storyQueries, type StoryService } from "@app/services/story-service";
import { createQueryClient } from "@app/app/query-client";

/**
 * 故事域服务层与十条 query 的契约测试。
 *
 * 被测对象是旧版 `storyRequest`（`app.js:2402-2437`）的**六条语义**，加上设计 §2.1 的
 * 「十条独立 query、key 含 projectId、无活动项目不发请求」。每条测试都注明它钉的是旧版哪一行，
 * 因为这一层是与旧版逐字对照的基准（oracle 比的是请求序列）。
 */

const BASE_URL = "http://127.0.0.1:5174";

type Call = { method: string; url: string; pathname: string; search: string; body: unknown };

function jsonResponse(payload: unknown, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "content-type": "application/json" },
  });
}

/** 记录型 fetch：立即成功，响应体由 `payload` 决定（默认 `{}`）。 */
function recording(payload: unknown = {}) {
  const calls: Call[] = [];
  const fetchImpl: FetchLike = async (input, init) => {
    const url = String(input);
    calls.push({
      method: init?.method ?? "GET",
      url,
      pathname: new URL(url).pathname,
      search: new URL(url).search,
      body: typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : undefined,
    });
    return jsonResponse(payload);
  };
  return { calls, fetchImpl };
}

/** 挂起型 fetch：`release()` 之前一直不返回，用于观察并发行为。 */
function gated(payload: unknown = {}) {
  const calls: Call[] = [];
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const fetchImpl: FetchLike = async (input, init) => {
    calls.push({
      method: init?.method ?? "GET",
      url: String(input),
      pathname: new URL(String(input)).pathname,
      search: new URL(String(input)).search,
      body: undefined,
    });
    await gate;
    return jsonResponse(payload);
  };
  return { calls, fetchImpl, release };
}

function serviceWith(fetchImpl: FetchLike) {
  return createStoryService(createApiClient({ fetchImpl, baseUrl: BASE_URL }));
}

/**
 * 带**方法级计数**的服务。
 *
 * 为什么需要它而不是只数 fetch 次数：`enabled` 守卫与 service 内部的就绪守卫（语义 ③）
 * 是两道独立的门。只数 fetch 时，摘掉 `enabled` 也测不出来——service 自己就把请求挡住了。
 * G4 要的是「query 根本不被驱动」，所以必须在**方法**这一层数。
 */
function countingService(fetchImpl: FetchLike) {
  const service = createStoryService(createApiClient({ fetchImpl, baseUrl: BASE_URL }));
  const counts: Record<string, number> = {};
  const target = service as unknown as Record<string, unknown>;
  const proxy = new Proxy(target, {
    get: (object, property: string) => {
      const value = object[property];
      if (typeof value !== "function") return value;
      return (...args: unknown[]) => {
        counts[property] = (counts[property] ?? 0) + 1;
        return (value as (...items: unknown[]) => unknown)(...args);
      };
    },
  }) as unknown as StoryService;
  return { counts, service: proxy };
}

function countedTotal(counts: Record<string, number>) {
  return Object.values(counts).reduce((total, count) => total + count, 0);
}

/** `useQuery` 需要一个 QueryClient；用**生产的**默认值，避免测试环境自己造一套口径。 */
function mountAll(projectId: string, service: StoryService) {
  const client = createQueryClient();
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, children);
  const { result } = renderHook(() => useQueries({ queries: Object.values(storyQueries(projectId, service)) }), {
    wrapper,
  });
  return { client, result };
}

beforeEach(() => {
  // 词表留空 = 缺 key 的回退形态（`t()` 原样吐出 key）。设计 §4.3 要求测试钉住回退形态本身，
  // 而不是钉一句手抄的中文/英文文案；本文件所有文案断言因此都走 `t(...)` 同一来源。
  applyTranslations({ locale: {}, fallback: {} });
});

describe("story-service：storyRequest 的六条语义", () => {
  it("① 路径内嵌的查询串按第一个 ? 拆分，且拼在 project_id 之前（app.js:2403、:2412）", async () => {
    const { calls, fetchImpl } = recording({ proposals: [] });
    await serviceWith(fetchImpl).listProposals("p1", "pending");
    expect(calls).toHaveLength(1);
    // 旧版把**整个原始 path**（含 `?status=pending`）拼进 URL，再追加 project_id：
    // 顺序必须是 status 在前、project_id 在后，且 `?` 不被二次编码进路径。
    expect(calls[0].pathname).toBe("/api/story/proposals");
    expect(calls[0].search).toBe("?status=pending&project_id=p1");
  });

  it("① 拆分只取第一个 ?，后续 ? 原样保留（旧版用的是整段原始 path）", async () => {
    const { calls, fetchImpl } = recording({});
    await serviceWith(fetchImpl).request("p1", "search?q=a?b&limit=50");
    expect(calls[0].pathname).toBe("/api/story/search");
    expect(calls[0].search).toBe("?q=a?b&limit=50&project_id=p1");
  });

  it("①′ 完整 URL 逐字相等：`project_id` 永远拼在最后（G1 补注，2026-09-20 控制器实测）", async () => {
    const { calls, fetchImpl } = recording({});
    const service = serviceWith(fetchImpl);
    await service.listProposals("X", "pending");
    await service.listChapters("X");
    await service.previewDelivery("X", "markdown");
    await service.request("", "projects");
    // 逐字比较**整条 URL**，不是「含 project_id」。gap 清单的字符串就是这个形态
    // （`oracle-workspace.spec.mjs:205-207`、`:233-244`），而 oracle 比对含查询串：
    // 谁改成 `new URLSearchParams({ project_id, ... })` 拼装，`project_id` 就会跑到最前面，
    // 那种实现下面三条断言全红，而单测其余部分仍可全绿。
    expect(calls.map((call) => call.url)).toEqual([
      `${BASE_URL}/api/story/proposals?status=pending&project_id=X`,
      `${BASE_URL}/api/story/chapters?project_id=X`,
      `${BASE_URL}/api/story/deliveries/preview?format=markdown&project_id=X`,
      `${BASE_URL}/api/story/projects`,
    ]);
  });

  it("② `projects*` 前缀不拼 project_id，也不受就绪守卫约束（app.js:2404-2407）", async () => {
    const { calls, fetchImpl } = recording({ projects: [] });
    const service = serviceWith(fetchImpl);
    await service.request("", "projects");
    expect(calls).toHaveLength(1);
    expect(calls[0].search).toBe("");
    // 认领路径同样以 `projects` 开头（app.js:2818），id 已经在路径里，不能再拼一份。
    await service.request("", "projects/p%201/claim", { method: "POST", body: { name: "N" } });
    expect(calls[1].search).toBe("");
    expect(calls[1].method).toBe("POST");
    expect(calls[1].body).toEqual({ name: "N" });
  });

  it("③ 无活动项目时**本地抛错、一个请求都不发**（app.js:2405-2407）", async () => {
    const { calls, fetchImpl } = recording({});
    const service = serviceWith(fetchImpl);
    await expect(service.getProject("")).rejects.toThrow(t("story.project_required"));
    await expect(service.listChapters("")).rejects.toThrow(t("story.project_required"));
    await expect(service.updateChapter("", "c1", { content: "x", expected_revision_id: "r1" })).rejects.toThrow(
      t("story.project_required"),
    );
    // 「不发请求」是这条语义的可测形式——守卫写在拼 URL 之前，摘掉它这里就会多出 3 次调用。
    expect(calls).toHaveLength(0);
  });

  it("③ 空白 id 与缺失 id 同义（旧版靠 falsy 判断，app.js:2405）", async () => {
    const { calls, fetchImpl } = recording({});
    // 旧版 `if (projectScoped && !this.storyProjectId)` 只看 falsy，不做 trim。
    // 逐字搬运：`" "` 是 truthy，因此**照旧发请求**，与本文件上一条形成判别对照。
    await serviceWith(fetchImpl).listCommits(" ");
    expect(calls).toHaveLength(1);
    expect(calls[0].search).toBe("?project_id=%20");
  });

  it("④ project_id 的 ?/& 拼接与 encodeURIComponent（app.js:2408-2410）", async () => {
    const { calls, fetchImpl } = recording({});
    const service = serviceWith(fetchImpl);
    // 无内嵌查询串 → 用 `?`
    await service.listChapters("a&b=c");
    expect(calls[0].search).toBe("?project_id=a%26b%3Dc");
    // 有内嵌查询串 → 用 `&`
    await service.listProposals("a&b=c", "accepted");
    expect(calls[1].search).toBe("?status=accepted&project_id=a%26b%3Dc");
    // 解码后必须回到原值：证明没有二次编码
    expect(new URL(calls[1].url).searchParams.get("project_id")).toBe("a&b=c");
  });

  it("④ 路径里的 id 整段转义（旧版调用点逐字如此，app.js:5856、:6540、:6751）", async () => {
    const { calls, fetchImpl } = recording({});
    const service = serviceWith(fetchImpl);
    await service.getCommitDiff("p1", "a/b");
    expect(calls[0].pathname).toBe("/api/story/commits/a%2Fb/diff");
    await service.deleteEntity("p1", "x y", { expectedUpdatedAt: "2026" });
    expect(calls[1].pathname).toBe("/api/story/entities/x%20y");
  });

  it("⑤ 非 2xx 把后端 detail **原样**变成 Error.message（app.js:2422-2425）", async () => {
    const fetchImpl: FetchLike = async () =>
      jsonResponse({ detail: "revision conflict: chapter c1 revision r0 is stale" }, 400);
    const error = await serviceWith(fetchImpl).listChapters("p1").catch((thrown: unknown) => thrown);
    expect(error).toBeInstanceOf(Error);
    expect((error as Error).message).toBe("revision conflict: chapter c1 revision r0 is stale");
    // G3 的可测形式：UI 侧靠子串判定冲突，因此 message **必须**承载该子串。
    expect((error as Error).message).toContain("revision conflict");
    // 故事域一律 400，映射层不做任何按状态码的分支（后端 `main.py:1088-1090`）。
    expect((error as { status?: unknown }).status).toBeUndefined();
  });

  it("⑤ detail 是对象时取 message、再取 code（app.js:2424 的对象分支）", async () => {
    const objectFetch: FetchLike = async () => jsonResponse({ detail: { message: "带 message", code: "c" } }, 400);
    await expect(serviceWith(objectFetch).listChapters("p1")).rejects.toThrow("带 message");

    const codeFetch: FetchLike = async () => jsonResponse({ detail: { code: "only_code" } }, 400);
    await expect(serviceWith(codeFetch).listChapters("p1")).rejects.toThrow("only_code");

    // 两个字段都没有 → 旧版的兜底文案（带状态码）
    const bareFetch: FetchLike = async () => jsonResponse({ detail: { unrelated: 1 } }, 400);
    await expect(serviceWith(bareFetch).listChapters("p1")).rejects.toThrow("Story request failed (400)");

    // detail 是数组（FastAPI 校验错误的形态）：typeof 是 object、message/code 都不存在 → 同样兜底
    const arrayFetch: FetchLike = async () => jsonResponse({ detail: [{ msg: "x" }] }, 400);
    await expect(serviceWith(arrayFetch).listChapters("p1")).rejects.toThrow("Story request failed (400)");
  });

  it("⑤ 没有 detail、或非 JSON 响应体时用状态码兜底（app.js:2416-2424）", async () => {
    const noDetail: FetchLike = async () => jsonResponse({ error: "boom" }, 500);
    await expect(serviceWith(noDetail).listChapters("p1")).rejects.toThrow("Story request failed (500)");

    const notJson: FetchLike = async () => new Response("<html>gateway</html>", { status: 502 });
    await expect(serviceWith(notJson).listChapters("p1")).rejects.toThrow("Story request failed (502)");
  });

  it("⑤ 未知项目是 400 + 原文，不被吞、也不按 404 分支（main.py:932 + :1088）", async () => {
    const notFoundProject: FetchLike = async () => jsonResponse({ detail: "project not found: nope" }, 400);
    const error = await serviceWith(notFoundProject).listChapters("nope").catch((thrown: unknown) => thrown);
    expect((error as Error).message).toBe("project not found: nope");

    // 同一路由族里 404 确实存在（chapter/entity/relationship/fact/thread/commit 的 GET），
    // 映射口径**不因此改变**：detail 仍然原样成为 message，不存在按码分支。
    const notFoundChapter: FetchLike = async () => jsonResponse({ detail: "chapter not found: c9" }, 404);
    await expect(serviceWith(notFoundChapter).request("p1", "chapters/c9")).rejects.toThrow(
      "chapter not found: c9",
    );
  });

  it("⑥ 非 GET 一律不去重；GET 的并发去重由 query key 承担（设计 §2.1）", async () => {
    const { calls, fetchImpl, release } = gated({});
    const service = serviceWith(fetchImpl);
    const settled = Promise.allSettled([
      service.listChapters("p1"),
      service.listChapters("p1"),
      service.createChapter("p1", { note_path: "a.md", title: "A", status: "planned", content: "" }),
      service.createChapter("p1", { note_path: "a.md", title: "A", status: "planned", content: "" }),
    ]);
    await new Promise((resolve) => setTimeout(resolve, 0));
    // 写请求两次都发（旧版 `method !== 'GET'` 直接 return request()，app.js:2428-2429）。
    expect(calls.filter((call) => call.method === "POST")).toHaveLength(2);
    // 服务层**没有**手写 in-flight map：同一时刻两次同 key 读会各发一条，
    // 去重发生在 query 层（下一条测试）。设计 §2.1 明确「搬运语义、不搬运实现」。
    expect(calls.filter((call) => call.method === "GET")).toHaveLength(2);
    release();
    await settled;
  });

  it("⑥ 同一 query key 的两个订阅者只发一条请求（react-query 承担旧版去重语义）", async () => {
    const { calls, fetchImpl, release } = gated({ chapters: [] });
    const service = serviceWith(fetchImpl);
    const client = createQueryClient();
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);
    const descriptor = storyQueries("p1", service).chapters;
    const first = renderHook(() => useQuery(descriptor), { wrapper });
    await waitFor(() => expect(calls).toHaveLength(1));
    const second = renderHook(() => useQuery(descriptor), { wrapper });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(calls).toHaveLength(1);
    release();
    await waitFor(() => expect(first.result.current.isSuccess).toBe(true));
    expect(second.result.current.isSuccess).toBe(true);
  });
});

describe("story-service：十条 query 的取数形状（设计 §2.1 / G1）", () => {
  const PROJECT_ID = "p1";

  it("key 逐字等于 ['story', projectId, <resource>]，proposals 按 status 分两条", () => {
    const descriptors = Object.values(storyQueries(PROJECT_ID, serviceWith(recording().fetchImpl)));
    expect(descriptors.map((descriptor) => descriptor.queryKey)).toEqual([
      ["story", PROJECT_ID, "project"],
      ["story", PROJECT_ID, "chapters"],
      ["story", PROJECT_ID, "entities"],
      ["story", PROJECT_ID, "relation-types"],
      ["story", PROJECT_ID, "relationships"],
      ["story", PROJECT_ID, "proposals-pending"],
      ["story", PROJECT_ID, "proposals-accepted"],
      ["story", PROJECT_ID, "diagnostics"],
      ["story", PROJECT_ID, "commits"],
      ["story", PROJECT_ID, "rules"],
    ]);
  });

  it("十条是十条：并发挂载后发出 10 条请求，而不是聚合成 1 条", async () => {
    const { calls, fetchImpl } = recording({});
    const { result } = mountAll(PROJECT_ID, serviceWith(fetchImpl));
    await waitFor(() => expect(result.current.every((state) => !state.isFetching)).toBe(true));
    expect(calls).toHaveLength(10);
    expect(calls.map((call) => call.pathname)).toEqual([
      "/api/story/project",
      "/api/story/chapters",
      "/api/story/entities",
      "/api/story/relation-types",
      "/api/story/relationships",
      "/api/story/proposals",
      "/api/story/proposals",
      "/api/story/diagnostics",
      "/api/story/commits",
      "/api/story/rules",
    ]);
    // 每一条都带上了活动项目（G4 的另一半：projectId 必须真的进到请求里）。
    expect(calls.every((call) => new URL(call.url).searchParams.get("project_id") === PROJECT_ID)).toBe(true);
    // 两条 proposals 靠查询串区分，不得被并成一条（app.js:2571-2572）。
    expect(calls.slice(5, 7).map((call) => call.search)).toEqual([
      "?status=pending&project_id=p1",
      "?status=accepted&project_id=p1",
    ]);
  });

  it("G4 判别断言：projectId 为空时十条 query 一次都不驱动服务层（GET /story/project 会写库）", async () => {
    const { calls, fetchImpl } = recording({});
    const { counts, service } = countingService(fetchImpl);
    const { result } = mountAll("", service);
    // 等待刻意给到 50ms 而不是一个宏任务：react-query 在**调用取数函数之前**就会把
    // fetchStatus 翻成 fetching，等得太短会让下面两条断言假绿。
    await new Promise((resolve) => setTimeout(resolve, 50));
    // ↓ 判别性就在这一条：摘掉 descriptor 里的 `enabled` 后，红在这里（10 次 ≠ 0 次）。
    expect(countedTotal(counts)).toBe(0);
    // 后端 `main.py:1253-1256` 在缺 project_id 时 INSERT 隐式项目 + 建子 Agent 档案：
    // 多发一条就不是「读失败」而是**凭空造了一个项目**。
    expect(calls).toHaveLength(0);
    // React Query v5 里「被 enabled 挡住」= status 停在 pending 且 fetchStatus 是 idle。
    expect(result.current.map((state) => [state.status, state.fetchStatus])).toEqual(
      Array.from({ length: 10 }, () => ["pending", "idle"]),
    );
  });

  it("G4 正向对照：有 projectId 时十条 query 各驱动一个服务方法", async () => {
    const { fetchImpl } = recording({});
    const { counts, service } = countingService(fetchImpl);
    const { result } = mountAll("p1", service);
    await waitFor(() => expect(result.current.every((state) => state.fetchStatus === "idle")).toBe(true));
    expect(counts).toEqual({
      getProject: 1,
      listChapters: 1,
      listEntities: 1,
      listRelationTypes: 1,
      listRelationships: 1,
      // 两条 proposals 是**两个不同的 key**、同一个方法（app.js:2571-2572）
      listProposals: 2,
      listDiagnostics: 1,
      listCommits: 1,
      getRules: 1,
    });
    expect(countedTotal(counts)).toBe(10);
  });

  it("retry 沿用 query-client 的默认值，不在这里加 retries", () => {
    for (const descriptor of Object.values(storyQueries(PROJECT_ID, serviceWith(recording().fetchImpl)))) {
      expect(descriptor).not.toHaveProperty("retry");
    }
    expect(createQueryClient().getDefaultOptions().queries?.retry).toBe(false);
  });
});

describe("story-service：写方法的 body 形状（CAS 字段与 confirm）", () => {
  it("章节 PATCH 带 expected_revision_id（app.js:5856-5862）", async () => {
    const { calls, fetchImpl } = recording({ id: "c1" });
    await serviceWith(fetchImpl).updateChapter("p1", "c1", { content: "正文", expected_revision_id: "r7" });
    expect(calls[0].method).toBe("PATCH");
    expect(calls[0].body).toEqual({ content: "正文", expected_revision_id: "r7" });
  });

  it("实体 PATCH 带 expected_updated_at，DELETE 带 confirm:true（app.js:6498-6506、:6540-6545）", async () => {
    const { calls, fetchImpl } = recording({ id: "e1" });
    const service = serviceWith(fetchImpl);
    await service.updateEntity("p1", "e1", {
      kind: "character",
      name: "主角",
      aliases: ["A"],
      summary: "",
      status: "active",
      expected_updated_at: "2026-09-20T00:00:00Z",
    });
    expect(calls[0].method).toBe("PATCH");
    expect(calls[0].body).toEqual({
      kind: "character",
      name: "主角",
      aliases: ["A"],
      summary: "",
      status: "active",
      expected_updated_at: "2026-09-20T00:00:00Z",
    });
    await service.deleteEntity("p1", "e1", { expectedUpdatedAt: "2026-09-20T00:00:00Z" });
    expect(calls[1].method).toBe("DELETE");
    expect(calls[1].body).toEqual({ confirm: true, expected_updated_at: "2026-09-20T00:00:00Z" });
  });

  it("关系 DELETE 带 confirm:true + expected_revision_id；proposal 只有 {status}（app.js:6751-6756、:6661-6664）", async () => {
    const { calls, fetchImpl } = recording({ id: "x" });
    const service = serviceWith(fetchImpl);
    await service.deleteRelationship("p1", "rel1", { expectedRevisionId: "r3" });
    expect(calls[0].method).toBe("DELETE");
    expect(calls[0].body).toEqual({ confirm: true, expected_revision_id: "r3" });
    await service.updateProposal("p1", "pr1", "rejected");
    expect(calls[1].method).toBe("PATCH");
    expect(calls[1].body).toEqual({ status: "rejected" });
  });

  it("commit 与 restore 的 body（app.js:6243-6247、:6259-6262）", async () => {
    const { calls, fetchImpl } = recording({ id: "cm1" });
    const service = serviceWith(fetchImpl);
    await service.createCommit("p1", { message: "检查点" });
    expect(calls[0].method).toBe("POST");
    expect(calls[0].body).toEqual({ message: "检查点", author: "author" });
    // 后端对 restore **不要求** confirm（设计 §8 偏离 4 登记为既有事实）。
    await service.restoreCommit("p1", "cm1");
    expect(calls[1].method).toBe("POST");
    expect(calls[1].pathname).toBe("/api/story/commits/cm1/restore");
    expect(calls[1].body).toEqual({});
  });

  it("交付段只用旧版真正用到的三条（设计 §10 风险 4）", async () => {
    const { calls, fetchImpl } = recording({});
    const service = serviceWith(fetchImpl);
    await service.listDeliveries("p1");
    await service.previewDelivery("p1", "markdown");
    await service.createDelivery("p1", { format: "markdown", title: "T" });
    expect(calls.map((call) => `${call.method} ${call.pathname}${call.search}`)).toEqual([
      "GET /api/story/deliveries?limit=20&project_id=p1",
      "GET /api/story/deliveries/preview?format=markdown&project_id=p1",
      "POST /api/story/deliveries?project_id=p1",
    ]);
  });
});
