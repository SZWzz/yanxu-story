import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { findViolations } from "./check-discipline.mjs";

test("检出 MutationObserver 删除旧 DOM", () => {
  const source = `new MutationObserver(() => { document.querySelector("#x")?.remove(); });`;
  const found = findViolations("a.ts", source);
  assert.equal(found.length, 1);
  assert.match(found[0].rule, /MutationObserver/);
});

test("检出 setInterval 驱动的状态广播", () => {
  const source = `setInterval(() => { emit(snapshot()); }, 160);`;
  const found = findViolations("a.ts", source);
  assert.equal(found.length, 1);
  assert.match(found[0].rule, /定时器/);
});

test("检出 service 层直接调用 fetch", () => {
  const source = `export async function list() { return fetch("/api/notes"); }`;
  const found = findViolations("services/notes.ts", source);
  assert.equal(found.length, 1);
  assert.match(found[0].rule, /api-client/);
});

test("允许 service 层通过 api-client 访问网络", () => {
  const source = `import { api } from "@app/services/api-client";
export async function list() { return api.get("/api/notes"); }`;
  assert.deepEqual(findViolations("services/notes.ts", source), []);
});

test("干净组件不报错", () => {
  const source = `export default function A() { return <div>ok</div>; }`;
  assert.deepEqual(findViolations("components/A.tsx", source), []);
});

test("检出未列入选用清单的 react-bits 组件", () => {
  const source = `export default function Ballpit() { return <canvas />; }`;
  const found = findViolations("components/react-bits/Ballpit.tsx", source);
  assert.equal(found.length, 1);
  assert.match(found[0].rule, /选用清单/);
});

test("选用清单内的 react-bits 组件通过", () => {
  const source = `export default function DotField() { return <canvas />; }`;
  assert.deepEqual(findViolations("components/react-bits/DotField.tsx", source), []);
});

// --- 修复 1：MutationObserver 的 window./globalThis. 作用域前缀 ---

test("检出带 window/globalThis 作用域前缀的 MutationObserver", () => {
  const variants = [
    `new window.MutationObserver(cb);`,
    `new globalThis.MutationObserver(cb);`,
    `new window . MutationObserver(cb);`,
    `new (window as any)["MutationObserver"](cb);`,
    `new (globalThis as any)["MutationObserver"](cb);`,
  ];
  for (const source of variants) {
    const found = findViolations("a.ts", source);
    assert.equal(found.length, 1, `漏报：${source}`);
    assert.match(found[0].rule, /MutationObserver/);
  }
});

test("MutationObserver 的非 new 用法不算违规", () => {
  const source = `const supported = typeof window.MutationObserver === "function";
const Ctor = globalThis.MutationObserver;`;
  assert.deepEqual(findViolations("a.ts", source), []);
});

// --- 修复 2：fetch 的 globalThis/window/self 作用域前缀 ---

test("检出带 globalThis/window/self 前缀的 fetch 调用", () => {
  const variants = [
    `export async function list() { return globalThis.fetch("/api/notes"); }`,
    `export async function list() { return window.fetch("/api/notes"); }`,
    `export async function list() { return self.fetch("/api/notes"); }`,
  ];
  for (const source of variants) {
    const found = findViolations("services/notes.ts", source);
    assert.equal(found.length, 1, `漏报：${source}`);
    assert.match(found[0].rule, /api-client/);
  }
});

test("api.fetch 与 prefetch 不是违规", () => {
  const source = `export async function list() {
  const hinted = prefetch("/api/notes-prefetch");
  return api.fetch("/api/notes");
}`;
  assert.deepEqual(findViolations("services/notes.ts", source), []);
});

test("api-client 只取 globalThis.fetch 的引用、不调用，不算违规", () => {
  // 逐字取自 react/services/api-client.ts:19-20——本仓自己的写法必须静默。
  const source = `function defaultFetch(): FetchLike {
  if (typeof globalThis.fetch === "function") return globalThis.fetch.bind(globalThis);
  throw new Error("StoryIDE API client requires fetch");
}`;
  assert.deepEqual(findViolations("services/api-client.ts", source), []);
});

// --- 修复 3：react-bits 目录布局（folder-per-component / stories） ---

test("react-bits folder-per-component 布局不误报", () => {
  const source = `export { default } from "./DotField";`;
  assert.deepEqual(findViolations("components/react-bits/DotField/index.tsx", source), []);
  assert.deepEqual(findViolations("components/react-bits/DotField/DotField.tsx", source), []);
});

test("react-bits 组件的 stories 附属文件不误报", () => {
  const source = `export default { title: "DotField" };`;
  assert.deepEqual(findViolations("components/react-bits/DotField.stories.tsx", source), []);
  assert.deepEqual(findViolations("components/react-bits/DotField/DotField.stories.tsx", source), []);
});

test("非清单组件在子目录与 stories 布局下仍被检出", () => {
  const source = `export default function Ballpit() { return <canvas />; }`;
  const nested = findViolations("components/react-bits/Ballpit/index.tsx", source);
  assert.equal(nested.length, 1);
  assert.match(nested[0].rule, /选用清单/);
  const stories = findViolations("components/react-bits/Ballpit.stories.tsx", source);
  assert.equal(stories.length, 1);
  assert.match(stories[0].rule, /选用清单/);
});

test("react-bits 根级桶文件不被当成组件放行", () => {
  const source = `export { default as Ballpit } from "../vendor/Ballpit";`;
  const found = findViolations("components/react-bits/index.ts", source);
  assert.equal(found.length, 1);
});

// --- 修复 4：符号链接调用不得静默关掉门禁 ---

test("通过符号链接调用时 CLI 依然运行", () => {
  const scriptPath = fileURLToPath(new URL("./check-discipline.mjs", import.meta.url));
  const dir = mkdtempSync(join(tmpdir(), "discipline-link-"));
  const linkPath = join(dir, "check-discipline-link.mjs");
  symlinkSync(scriptPath, linkPath);
  try {
    const out = execFileSync(process.execPath, [linkPath], { encoding: "utf8" });
    assert.match(out, /三条硬纪律检查通过/);
    // 修复 5：通过时必须打印扫描文件数，空转与干净可区分。
    assert.match(out, /已扫描 \d+ 个文件/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
