import { beforeEach, describe, expect, it } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClientProvider, useQueries, useQuery } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { applyTranslations, t } from "@app/i18n";
import { ApiError, createApiClient, RequestCanceledError, type FetchLike } from "@app/services/api-client";
import {
  createStoryService,
  storyQueries,
  type StoryQueryDescriptor,
  type StoryService,
} from "@app/services/story-service";
import { createQueryClient } from "@app/app/query-client";

/**
 * 故事域服务层与十条 query 的契约测试。
 *
 * 被测对象是旧版 `storyRequest`（`app.js:2402-2437`）的**六条语义**，加上设计 §2.1 的
 * 「十条独立 query、key 含 projectId、无活动项目不发请求」。每条测试都注明它钉的是旧版哪一行，
 * 因为这一层是与旧版逐字对照的基准（oracle 比的是请求序列）。
 *
 * 两块评审补的覆盖，形状特殊，值得单点名：
 * - **G3 的门禁**（⑤-G3 那三条）：冲突是 400 的 detail 子串，故事域**没有 409**，
 *   所以映射层不得按状态码分支。能被断言的只有「同一个 detail 换码结果不变」，
 *   因此这里刻意出现 `409` 这个数字**作为输入**（生产文件里没有它，也不该有）。
 * - **取消信号的穿透**（最后那个 describe）：`AbortController` 的 signal 必须一路到
 *   `fetchImpl`，且取消上抛的是 `RequestCanceledError` 而不是被改写成一句 detail 文案
 *   （AGENTS.md：取消是显式状态，不得变成静默成功）。
 */

const BASE_URL = "http://127.0.0.1:5174";

/**
 * 一次 fetch 调用的可观察面。
 *
 * `signal` 是评审 I2 补上的：取消信号必须**穿透到 fetch**，而记录型 fetch 原先只留
 * method/url/body，等于对 signal 是瞎的——`story-service.ts:185` 那一行删掉也照样全绿。
 */
type Call = {
  method: string;
  url: string;
  pathname: string;
  search: string;
  body: unknown;
  signal: AbortSignal | null | undefined;
};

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
      signal: init?.signal,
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
      signal: init?.signal,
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
 * 把**状态码**单独拎成变量、其余一切保持不变，返回上抛的那个错误对象。
 *
 * 为什么要这个形状：G3 说的是「映射层不按状态码分支」，那么可测形式就只有
 * 「同一个 detail 在不同码下产出**同一个结果**」。只测 400 的话，往
 * `storyFailure()` 里塞一条 409 特判是测不出来的（评审 I1 的成因）。
 */
async function failureAt(
  status: number,
  payload: unknown,
  run: (service: StoryService) => Promise<unknown>,
): Promise<unknown> {
  return run(serviceWith(async () => jsonResponse(payload, status))).then(
    () => {
      throw new Error(`状态码 ${status} 下本应失败，服务层却成功了`);
    },
    (thrown: unknown) => thrown,
  );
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
  // 词表留空 = 缺 key 的回退形态（`t()` 原样吐出 key）。设计 §4.3 第 2 条要求钉的是回退形态
  // 本身，而不是手抄一句中文/英文文案。
  // 口径范围要说老实：本文件里**只有** `story.project_required` 这一处文案走 `t()`
  // （③ 那两条断言），它确实钉的是回退形态；其余 `Error.message` 断言比的是测试自己
  // 塞给 `fetchImpl` 的假 `detail` 载荷，与词表无关。故此处并非、也不声称钉住「所有文案」。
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
    // 补两条**真有判别性**的（上一条单独存在时挡不住任何东西：普通 `Error` 天生没有 `status`，
    // 换任何实现它都是 undefined）：ApiError 的 status/code/details 都是**自有**可枚举属性，
    // 所以只要它漏出这一层就会红。400/409 配对的完整门禁在下面「⑤-G3 门禁」那三条。
    expect(Object.keys(error as object)).toEqual([]);
    expect((error as Error).constructor).toBe(Error);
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

  it("⑤-G3 门禁：detail 是字符串时，409 与 400 的结果必须逐字相同（映射层不得有 409 分支）", async () => {
    // 这一条是评审 I1 补的门禁。规则出处：故事域的冲突是 **400 + detail 子串**
    // （`app.js:5860` 发请求、`app.js:5867-5868` 用 `includes('revision conflict')` 判冲突并弹文案），
    // 而 `backend/main.py:1088-1090` 全故事域**从不发 409**。所以 `storyFailure()` 里
    // 不该有任何按状态码的分支。判别性来自「同一段 detail 分别按 400 与 409 走一遍，
    // 再逐条比形状、比 message」：任何 `if (error.status === 409) { … }` 特判——改文案、
    // 直接上抛 ApiError、或顺手挂个 status——都会红在下面某一行（实测三条 ⑤-G3 全红）。
    const detail = "revision conflict: chapter c1 revision r0 is stale";
    const write = (service: StoryService) =>
      service.updateChapter("p1", "c1", { content: "正文", expected_revision_id: "r0" });
    const before = (await failureAt(400, { detail }, write)) as Error;
    const suspect = (await failureAt(409, { detail }, write)) as Error;

    for (const error of [before, suspect]) {
      // 出口只有「普通 Error + detail 原文」这一种形态：不是 ApiError、不带 status、
      // 也没有任何自有可枚举属性（ApiError 的 status/code/details 都是自有属性，
      // 所以泄漏一条就会红在这里）。
      expect(error).toBeInstanceOf(Error);
      expect(error).not.toBeInstanceOf(ApiError);
      expect(error.name).toBe("Error");
      expect(Object.keys(error)).toEqual([]);
      // 承重的子串：UI 侧就靠它判冲突（G3）。
      expect(error.message).toContain("revision conflict");
    }
    expect(suspect.message).toBe(detail);
    // ↓ 判别性核心：状态码不是映射层的输入。
    expect(suspect.message).toBe(before.message);
  });

  it("⑤-G3 门禁：detail 是对象时也不分支（message/code 那两档在 409 下取的是同一个值）", async () => {
    const read = (service: StoryService) => service.listChapters("p1");
    const staleDetail = { message: "revision conflict: stale revision", code: "chapter_stale" };
    const before = (await failureAt(400, { detail: staleDetail }, read)) as Error;
    const suspect = (await failureAt(409, { detail: staleDetail }, read)) as Error;
    expect(before.message).toBe("revision conflict: stale revision");
    // ↓ 判别性：对象分支同样与状态码无关。
    expect(suspect.message).toBe(before.message);
    expect(suspect).not.toBeInstanceOf(ApiError);
    expect(Object.keys(suspect)).toEqual([]);

    // 取不到 message 时退到 `code`：这一档也与码无关。
    const four = (await failureAt(400, { detail: { code: "chapter_stale" } }, read)) as Error;
    const nine = (await failureAt(409, { detail: { code: "chapter_stale" } }, read)) as Error;
    expect(nine.message).toBe("chapter_stale");
    expect(nine.message).toBe(four.message);
  });

  it("⑤-G3 门禁：无 detail 的兜底文案只把状态码当**文本**插入，不据它分支", async () => {
    const read = (service: StoryService) => service.listChapters("p1");
    const errors = await Promise.all([400, 409, 500].map((status) => failureAt(status, { error: "boom" }, read)));
    expect(errors.map((error) => (error as Error).message)).toEqual([
      "Story request failed (400)",
      "Story request failed (409)",
      "Story request failed (500)",
    ]);
    for (const error of errors) {
      // 三条形态一致：码只进文案，不作为字段、也不改变错误类型。
      expect(error).toBeInstanceOf(Error);
      expect(error).not.toBeInstanceOf(ApiError);
      expect(Object.keys(error as object)).toEqual([]);
    }
  });

  it("⑤ detail 显式为 null：走状态码兜底，且 `detail !== null` 那道守卫挡的是 TypeError", async () => {
    // 实测行为（不是设想）：`{detail: null}` 上抛的是 `Error("Story request failed (400)")`。
    // `null` 的 typeof 恰是 "object"，所以 `storyFailure()` 里 `detail !== null` 这半条守卫是**承重**的：
    // 摘掉它 → `record.message` 在 null 上取值 → `TypeError: Cannot read properties of null`
    // 顶掉本该带状态码的那句话（这条断言因此对那个变异是红的，见 fix 报告的变异 4）。
    const error = (await failureAt(400, { detail: null }, (service) => service.listChapters("p1"))) as Error;
    expect(error).toBeInstanceOf(Error);
    expect(error).not.toBeInstanceOf(ApiError);
    expect(error.name).toBe("Error");
    expect(error.message).toBe("Story request failed (400)");
    // 空串 detail 同档：falsy → 仍是带码兜底，而不是「原样吐空串」。
    const empty = (await failureAt(400, { detail: "" }, (service) => service.listChapters("p1"))) as Error;
    expect(empty.message).toBe("Story request failed (400)");
  });

  it("⑤ 整个响应体是 null 时不炸，仍是带码兜底（`details` 本身为 null 的那一层可选链）", async () => {
    // 与上一条分开的原因：这里为 null 的是 **`ApiError.details` 整体**，
    // 走的是 `(error.details as …)?.detail` 的可选链；上一条为 null 的是 `detail` 字段。
    const nullBody: FetchLike = async () =>
      new Response("null", { status: 422, headers: { "content-type": "application/json" } });
    const error = await serviceWith(nullBody).listChapters("p1").catch((thrown: unknown) => thrown);
    expect(error).toBeInstanceOf(Error);
    expect(error).not.toBeInstanceOf(ApiError);
    expect((error as Error).message).toBe("Story request failed (422)");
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

describe("story-service：取消信号的穿透（评审 I2；AGENTS.md 要求取消是显式状态）", () => {
  /**
   * 生产路径是这四跳：`descriptor.queryFn` 收到 react-query 的上下文 →
   * `service.xxx(projectId, { signal })` → `api.json(…, { signal })`（`story-service.ts:185`）→
   * `fetchImpl`（`api-client.ts:99-105` 把 options 摊进 fetch）。
   * react-query 每次取数新建一个 `AbortController`，signal 挂在 queryFn 上下文上，
   * 因此「传了」与「传对了」只能靠**对象引用**区分：任何一环写成 `{}` 或漏掉 `signal`，
   * truthy 断言都可能绿，取消却依旧没接上——界面切走了、请求还在跑（旧版 `abortStoryRequests`
   * 的语义就此丢失，而且失败是静默的）。
   */
  const PROJECT_ID = "p1";

  const RESOURCE_ORDER = [
    "project",
    "chapters",
    "entities",
    "relation-types",
    "relationships",
    "proposals-pending",
    "proposals-accepted",
    "diagnostics",
    "commits",
    "rules",
  ];

  function providerWrapper(client: ReturnType<typeof createQueryClient>) {
    return ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);
  }

  it("十条 query 的 signal 逐条穿透到 fetchImpl：与 react-query 交给 queryFn 的是同一个对象", async () => {
    const { calls, fetchImpl } = recording({});
    const service = serviceWith(fetchImpl);
    const descriptors: Array<StoryQueryDescriptor<unknown>> = Object.values(storyQueries(PROJECT_ID, service));
    // 在 queryFn 这一层记账：拿到的是 react-query **自己**造的 signal，不是我们伪造的。
    const driven: Array<{ resource: string; signal: AbortSignal | undefined }> = [];
    const queries = descriptors.map((descriptor) => ({
      ...descriptor,
      queryFn: (context: { signal: AbortSignal }) => {
        driven.push({ resource: String(descriptor.queryKey[2]), signal: context.signal });
        return descriptor.queryFn(context);
      },
    }));
    const client = createQueryClient();
    renderHook(() => useQueries({ queries }), { wrapper: providerWrapper(client) });
    await waitFor(() => expect(calls).toHaveLength(10));

    // 十条各驱动一次，顺序 = 声明顺序（G1）。
    expect(driven.map((entry) => entry.resource)).toEqual(RESOURCE_ORDER);
    const fromQueryFn = driven.map((entry) => entry.signal);
    for (const call of calls) {
      expect(call.signal).toBeInstanceOf(AbortSignal);
      // 引用相等，而不是「又一个 AbortSignal」。
      expect(fromQueryFn.some((signal) => signal === call.signal)).toBe(true);
    }
    // 两侧都是 10 个互不相同的对象 ⇒ 一一对应；共用一个 signal 会让十条 query 互相取消。
    expect(new Set(fromQueryFn).size).toBe(10);
    expect(new Set(calls.map((call) => call.signal)).size).toBe(10);
  });

  it("signal 是活的：取消 query 会让 fetchImpl 收到的那个 signal 进入 aborted，且不会伪成成功", async () => {
    const { calls, fetchImpl, release } = gated({ chapters: [] });
    const descriptor = storyQueries(PROJECT_ID, serviceWith(fetchImpl)).chapters;
    let fromQueryFn: AbortSignal | undefined;
    const observed = {
      ...descriptor,
      queryFn: (context: { signal: AbortSignal }) => {
        fromQueryFn = context.signal;
        return descriptor.queryFn(context);
      },
    };
    const client = createQueryClient();
    const { result } = renderHook(() => useQuery(observed), { wrapper: providerWrapper(client) });
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(fromQueryFn).toBeInstanceOf(AbortSignal);
    expect(calls[0].signal).toBe(fromQueryFn);
    expect(fromQueryFn?.aborted).toBe(false);

    await client.cancelQueries({ queryKey: descriptor.queryKey });
    // ↓ 取消确实打到了那一跳：fetch 侧看到的就是同一个已 aborted 的信号。
    expect(fromQueryFn?.aborted).toBe(true);
    expect(calls[0].signal?.aborted).toBe(true);

    release();
    await waitFor(() => expect(result.current.isFetching).toBe(false));
    // 取消**不是**成功：既没有数据，也不进 success 态（显式状态，不静默）。
    expect(result.current.isSuccess).toBe(false);
    expect(result.current.data).toBeUndefined();
  });

  it("调用方自带的 signal 同样直达 fetchImpl；不带 signal 时是 undefined 而不是伪造的假信号", async () => {
    const controller = new AbortController();
    const { calls, fetchImpl } = recording({ id: "c1" });
    await serviceWith(fetchImpl).updateChapter(
      "p1",
      "c1",
      { content: "正文", expected_revision_id: "r7" },
      { signal: controller.signal },
    );
    // 写请求也带（Task 5 的保存/取消草稿全靠它），且是**同一个** controller 的 signal。
    expect(calls[0].signal).toBe(controller.signal);

    // 缺省形态钉在这里：`signal: undefined` 原样交给 fetch = 「不取消」。
    // 若有人改成 `signal: options.signal ?? new AbortController().signal`，这条会红——
    // 那种写法看着无害，实际让每次请求都持有一个永不 aborted 的信号，取消照样接不上。
    const plain = recording({ chapters: [] });
    await serviceWith(plain.fetchImpl).listChapters(PROJECT_ID);
    expect(plain.calls[0].signal).toBeUndefined();
  });

  it("fetch 因 abort 拒绝时上抛 RequestCanceledError，不改写成 detail 文案", async () => {
    const controller = new AbortController();
    const abortingFetch: FetchLike = (_input, init) =>
      new Promise<Response>((_resolve, reject) => {
        const signal = init?.signal;
        if (!signal) {
          reject(new Error("测试前提被破坏：signal 没有穿透到 fetchImpl，取消接不上"));
          return;
        }
        const onAbort = () => {
          // 浏览器中断 fetch 时抛的就是 name 为 AbortError 的 Error（`api-client.ts:47-49` 认这个名字）。
          const aborted = new Error("This operation was aborted");
          aborted.name = "AbortError";
          reject(aborted);
        };
        if (signal.aborted) onAbort();
        else signal.addEventListener("abort", onAbort, { once: true });
      });

    const pending = serviceWith(abortingFetch).listChapters(PROJECT_ID, { signal: controller.signal });
    controller.abort();
    const error = await pending.catch((thrown: unknown) => thrown);

    expect(error).toBeInstanceOf(RequestCanceledError);
    expect((error as Error).name).toBe("RequestCanceledError");
    // 关键：没有被改写成 detail 那一族文案，也不是 ApiError——「取消」不是一条后端错误。
    expect(error).not.toBeInstanceOf(ApiError);
    expect((error as Error).message).not.toContain("Story request failed");
    // 状态码/详情这类字段一个都不该带出来（ApiError 的三个字段都是自有可枚举属性）。
    expect((error as { status?: unknown }).status).toBeUndefined();
    expect((error as { details?: unknown }).details).toBeUndefined();
  });

  it("非 ApiError 的其它失败（网络层 TypeError）同样原样上抛，映射层不吞、不包装", async () => {
    // 同一条 `throw error` 分支的另一半：离线/连接被拒时 fetch 直接 reject 一个 TypeError，
    // 它必须**逐字**到达调用方，否则「未知结果」会被说成「后端返回了这句话」。
    const network = new TypeError("Failed to fetch");
    const downFetch: FetchLike = async () => {
      throw network;
    };
    const error = await serviceWith(downFetch).getProject(PROJECT_ID).catch((thrown: unknown) => thrown);
    expect(error).toBe(network);
    expect(error).not.toBeInstanceOf(ApiError);
    expect(error).not.toBeInstanceOf(RequestCanceledError);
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
