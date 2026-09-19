import { expect, test } from "@playwright/test";
import { diffTraces, normalizeUrl } from "./request-trace.mjs";

test("normalizeUrl 去掉易变部分", () => {
  expect(normalizeUrl("http://127.0.0.1:4173/api/notes/a.md")).toBe("/api/notes/a.md");
  expect(normalizeUrl("http://127.0.0.1:5174/api/notes/a.md")).toBe("/api/notes/a.md");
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

test("diffTraces 对完全一致返回空差异", () => {
  const trace = [{ method: "GET", path: "/api/story/chapters" }];
  const diff = diffTraces(trace, trace);
  expect(diff.onlyInLegacy).toEqual([]);
  expect(diff.onlyInNext).toEqual([]);
});
