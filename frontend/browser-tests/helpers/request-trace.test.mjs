import { expect, test } from "@playwright/test";
import {
  collapseStrictModeDuplicates,
  diffTraces,
  diffTracesOrdered,
  dropUnmigratedLegacyRequests,
  normalizeProjectId,
  normalizeUrl,
  recordRequestTrace,
  waitForNetworkQuiet,
} from "./request-trace.mjs";

test("normalizeUrl 去掉易变部分", () => {
  expect(normalizeUrl("http://127.0.0.1:4173/api/notes/a.md")).toBe("/api/notes/a.md");
  expect(normalizeUrl("http://127.0.0.1:5174/api/notes/a.md")).toBe("/api/notes/a.md");
});

test("normalizeUrl 保留 query（项目作用域在 query 里）", () => {
  expect(normalizeUrl("http://127.0.0.1:4173/api/story/chapters?project_id=a")).toBe(
    "/api/story/chapters?project_id=a",
  );
  // 不同端口 + 命中 query：仅丢掉易变的 host，query 必须留在 trace 里。
  expect(normalizeUrl("http://127.0.0.1:5174/api/notes?project_id=b&folder=x")).toBe(
    "/api/notes?project_id=b&folder=x",
  );
});

test("diffTraces 能区分不同 project_id", () => {
  const legacy = [{ method: "GET", path: "/api/story/chapters?project_id=a" }];
  const next = [{ method: "GET", path: "/api/story/chapters?project_id=b" }];
  const diff = diffTraces(legacy, next);
  expect(diff.onlyInLegacy).toEqual([
    { method: "GET", path: "/api/story/chapters?project_id=a" },
  ]);
  expect(diff.onlyInNext).toEqual([
    { method: "GET", path: "/api/story/chapters?project_id=b" },
  ]);
});

test("diffTraces 报告新增与缺失", () => {
  const legacy = [{ method: "GET", path: "/api/notes" }];
  const next = [
    { method: "GET", path: "/api/notes" },
    { method: "POST", path: "/api/folders" },
  ];
  const diff = diffTraces(legacy, next);
  expect(diff.onlyInNext).toEqual([{ method: "POST", path: "/api/folders" }]);
  expect(diff.onlyInLegacy).toEqual([]);
});

test("diffTraces 报告旧版调用、新版缺失（迁移最可能引入的回归）", () => {
  expect(
    diffTraces([{ method: "GET", path: "/api/story/chapters" }], []).onlyInLegacy,
  ).toEqual([{ method: "GET", path: "/api/story/chapters" }]);
});

test("diffTraces 对完全一致返回空差异", () => {
  // 两侧必须用**不同**的数组对象，否则恒等比较会让「硬编码返回空 diff」也通过。
  const legacy = [{ method: "GET", path: "/api/story/chapters" }];
  const next = [{ method: "GET", path: "/api/story/chapters" }];
  const diff = diffTraces(legacy, next);
  expect(diff.onlyInLegacy).toEqual([]);
  expect(diff.onlyInNext).toEqual([]);
});

test("diffTracesOrdered 检出重复请求（集合版会漏）", () => {
  const legacy = [{ method: "GET", path: "/api/notes" }];
  const next = [
    { method: "GET", path: "/api/notes" },
    { method: "GET", path: "/api/notes" },
  ];
  // 集合版对同样的输入返回空 diff——这正是 StrictMode 双调用会被误判为一致的原因。
  expect(diffTraces(legacy, next)).toEqual({ onlyInLegacy: [], onlyInNext: [] });
  expect(diffTracesOrdered(legacy, next).onlyInNext).toEqual([
    { method: "GET", path: "/api/notes" },
  ]);
  expect(diffTracesOrdered(legacy, next).onlyInLegacy).toEqual([]);
});

test("diffTracesOrdered 检出顺序变化（集合版会漏）", () => {
  const legacy = [
    { method: "GET", path: "/api/notes" },
    { method: "GET", path: "/api/story/chapters" },
  ];
  const next = [
    { method: "GET", path: "/api/story/chapters" },
    { method: "GET", path: "/api/notes" },
  ];
  expect(diffTraces(legacy, next)).toEqual({ onlyInLegacy: [], onlyInNext: [] });
  const diff = diffTracesOrdered(legacy, next);
  expect(diff.onlyInLegacy).toEqual(legacy);
  expect(diff.onlyInNext).toEqual(next);
});

test("recordRequestTrace 真的抓得到请求（404 也会发 request 事件）", async ({ page }) => {
  const trace = await recordRequestTrace(page, async () => {
    await page.goto("/app.html");
    await page.evaluate(() => fetch("/api/__trace_probe__").catch(() => {}));
  });
  // 断言「抓到了 probe」而非全等于整条 trace：后者会在 app 于 mount 后多发
  // 请求时失败，把「oracle 坏了」误报成回归。
  expect(trace).toContainEqual({ method: "GET", path: "/api/__trace_probe__" });
  // 负向断言仍锁死过滤器：任何非 /api/ 路径被收进来都应失败。
  expect(trace.some((entry) => !entry.path.startsWith("/api/"))).toBe(false);
});

test("recordRequestTrace 只收 pathname 以 /api/ 开头的请求", async ({ page }) => {
  const trace = await recordRequestTrace(page, async () => {
    await page.goto("/app.html");
    await page.evaluate(() =>
      Promise.all([
        // query 里出现 /api/ 但 pathname 不是 /api/*，不应被收。
        fetch("/not-api?redirect=/api/notes").catch(() => {}),
        // pathname **中段**出现 /api/ 也不应被收：锁死「前缀判断」而非
        // `pathname.includes("/api/")`（/not-api 的 pathname 不含 /api/，锁不住后者）。
        fetch("/static/api/probe").catch(() => {}),
        fetch("/api/__trace_probe_offset__?project_id=x").catch(() => {}),
      ]),
    );
  });
  expect(trace).toContainEqual({
    method: "GET",
    path: "/api/__trace_probe_offset__?project_id=x",
  });
  // 负向断言：旧实现 `url.includes("/api/")` 会把带 `?redirect=/api/notes` 的
  // `/not-api` 一并收进来——这里显式锁死「不误收」。
  expect(trace.some((entry) => entry.path.startsWith("/not-api"))).toBe(false);
  // 负向断言：`pathname.includes("/api/")` 会误收 `/static/api/probe`——上一条
  // /not-api 探针锁不住它，因为其 pathname 里根本没有 /api/。
  expect(trace.some((entry) => entry.path.startsWith("/static/"))).toBe(false);
});

test("normalizeProjectId 只替换本侧的项目 id 字面量", () => {
  const trace = [
    { method: "GET", path: "/api/notes?project_id=alpha" },
    { method: "GET", path: "/api/notes?project_id=beta" },
  ];
  expect(normalizeProjectId(trace, "alpha")).toEqual([
    { method: "GET", path: "/api/notes?project_id={PROJECT}" },
    // 同侧的**其它**项目 id 不被归一——它必然产生 diff，这正是我们要抓住的
    // 「请求了别的项目」。
    { method: "GET", path: "/api/notes?project_id=beta" },
  ]);
});

test("normalizeProjectId 也归一**路径形态**的项目 id（DELETE /api/story/projects/{id}）", () => {
  // 项目 id 不只出现在 query 里：删除项目走的是 `DELETE /api/story/projects/{project_id}`
  // （附录 A），而两侧各建一个种子项目、字面量必然不同。只归一 `project_id=` 形态时，
  // 这条 DELETE 会在两侧都报成差异（新版多一条 + 旧版少一条），而它恰恰是「删除项目」
  // 用例要钉住的那一次请求。
  const trace = [
    { method: "DELETE", path: "/api/story/projects/alpha" },
    // 「创建项目」建出来的是 `<本侧种子 id>-new`：与 query 形态同一条规则——
    // 它归一化后是 `{PROJECT}-new`，两侧因此逐字相同。
    { method: "DELETE", path: "/api/story/projects/alpha-new" },
    { method: "POST", path: "/api/story/projects/alpha/claim" },
    // 同侧别的项目 id 仍然不归一（它必须产生 diff）。
    { method: "DELETE", path: "/api/story/projects/beta" },
  ];
  expect(normalizeProjectId(trace, "alpha")).toEqual([
    { method: "DELETE", path: "/api/story/projects/{PROJECT}" },
    { method: "DELETE", path: "/api/story/projects/{PROJECT}-new" },
    { method: "POST", path: "/api/story/projects/{PROJECT}/claim" },
    { method: "DELETE", path: "/api/story/projects/beta" },
  ]);
});

test("collapseStrictModeDuplicates 只折叠相邻且完全相同的 GET，并报出折叠数量", () => {
  const trace = [
    { method: "GET", path: "/api/notes?project_id=p" },
    { method: "GET", path: "/api/notes?project_id=p" },
    { method: "POST", path: "/api/notes/a.md?project_id=p" },
    { method: "POST", path: "/api/notes/a.md?project_id=p" },
    { method: "GET", path: "/api/folders?project_id=p" },
  ];
  expect(collapseStrictModeDuplicates(trace).trace).toEqual([
    { method: "GET", path: "/api/notes?project_id=p" },
    // POST 是写：即使相邻相同也不折叠，重复的写请求是真差异
    { method: "POST", path: "/api/notes/a.md?project_id=p" },
    { method: "POST", path: "/api/notes/a.md?project_id=p" },
    { method: "GET", path: "/api/folders?project_id=p" },
  ]);
  // 计数必须真的报出来：上面 5 条里只有 1 组相邻相同的 GET。
  // 没有这个数字，「折叠了几次」就无从断言，宽容规则会变成静默吞差异的口子。
  expect(collapseStrictModeDuplicates(trace).collapsed).toBe(1);
});

test("collapseStrictModeDuplicates 的计数语义：非相邻不折叠、写请求不折叠、无重复为 0", () => {
  // 非相邻的重复是真实的重复调用（两次 mount、两次手点），必须保留且不计入折叠。
  const interleaved = [
    { method: "GET", path: "/api/notes?project_id=p" },
    { method: "GET", path: "/api/folders?project_id=p" },
    { method: "GET", path: "/api/notes?project_id=p" },
  ];
  expect(collapseStrictModeDuplicates(interleaved).collapsed).toBe(0);
  expect(collapseStrictModeDuplicates(interleaved).trace).toEqual(interleaved);

  // 写请求的相邻重复是真差异，一次也不许折叠。
  expect(
    collapseStrictModeDuplicates([
      { method: "POST", path: "/api/notes/a.md?project_id=p" },
      { method: "POST", path: "/api/notes/a.md?project_id=p" },
    ]).collapsed,
  ).toBe(0);

  // 三连相同折叠 2 次（不是 1 次）：数字是「被丢掉的条数」，不是「重复组数」。
  expect(
    collapseStrictModeDuplicates([
      { method: "GET", path: "/api/notes?project_id=p" },
      { method: "GET", path: "/api/notes?project_id=p" },
      { method: "GET", path: "/api/notes?project_id=p" },
    ]).collapsed,
  ).toBe(2);

  expect(collapseStrictModeDuplicates([]).collapsed).toBe(0);
});

test("dropUnmigratedLegacyRequests 只删声明的模式，并报出每条命中次数", () => {
  const trace = [
    { method: "GET", path: "/api/story/state?project_id={PROJECT}" },
    { method: "GET", path: "/api/notes?project_id={PROJECT}" },
    { method: "GET", path: "/api/tags?project_id={PROJECT}" },
  ];
  const patterns = ["GET /api/story/state?project_id={PROJECT}", "GET /api/tags?project_id={PROJECT}"];
  const { trace: kept, matched } = dropUnmigratedLegacyRequests(trace, patterns);
  expect(kept).toEqual([{ method: "GET", path: "/api/notes?project_id={PROJECT}" }]);
  expect(matched).toEqual({ "GET /api/story/state?project_id={PROJECT}": 1, "GET /api/tags?project_id={PROJECT}": 1 });
  // 未命中的模式在 matched 里是 0——调用方据此把「清单过期」变成失败，而不是静默放过。
  const stale = dropUnmigratedLegacyRequests(trace, ["GET /api/never?project_id={PROJECT}"]);
  expect(stale.matched["GET /api/never?project_id={PROJECT}"]).toBe(0);
});

test("waitForNetworkQuiet 等到在飞的请求结束，而不是「曾经静默过」就返回", async ({ page }) => {
  await page.goto("/app.html");

  // 用一道闸门把探针请求**确定性地**卡住：不依赖任何时间余量，机器快慢不影响结论。
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  await page.route("**/api/__quiet_probe__", async (route) => {
    await gate;
    await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
  });

  // 关键次序：`waitForNetworkQuiet` 的函数体会**同步**跑到第一个 await（监听器已挂上），
  // 因此「先起等待、后发请求」是确定的。若反过来先发请求再起等待，就会引入竞态。
  const quiet = waitForNetworkQuiet(page, { idleMs: 100 });
  await page.evaluate(() => {
    window.__quietProbeSettled = false;
    fetch("/api/__quiet_probe__")
      .catch(() => {})
      .then(() => {
        window.__quietProbeSettled = true;
      });
  });

  // 反证：此刻页面早已「静默过」（goto 之后的 networkidle 已经触发），
  // 任何只看「曾经静默」的实现都会在这里提前返回，而探针还没结束。
  await page.waitForTimeout(300);
  expect(await page.evaluate(() => window.__quietProbeSettled)).toBe(false);

  release();
  await quiet;
  expect(await page.evaluate(() => window.__quietProbeSettled)).toBe(true);
});
