import { expect, test } from "@playwright/test";
import {
  diffTraces,
  diffTracesOrdered,
  normalizeUrl,
  recordRequestTrace,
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
  expect(trace).toEqual([{ method: "GET", path: "/api/__trace_probe__" }]);
});

test("recordRequestTrace 只收 pathname 以 /api/ 开头的请求", async ({ page }) => {
  const trace = await recordRequestTrace(page, async () => {
    await page.goto("/app.html");
    await page.evaluate(() =>
      Promise.all([
        // query 里出现 /api/ 但 pathname 不是 /api/*，不应被收。
        fetch("/not-api?redirect=/api/notes").catch(() => {}),
        fetch("/api/__trace_probe_offset__?project_id=x").catch(() => {}),
      ]),
    );
  });
  expect(trace).toEqual([
    { method: "GET", path: "/api/__trace_probe_offset__?project_id=x" },
  ]);
});
