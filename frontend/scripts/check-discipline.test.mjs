import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { findViolations, reactBitsComponentName } from "./check-discipline.mjs";

const SCRIPT_PATH = fileURLToPath(new URL("./check-discipline.mjs", import.meta.url));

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

// --- 修复 1（第二 pass）：清单内组件的文件夹不得成为子文件的豁免伞 ---
// 组件名不再取"路径第一段"，嵌套路径按自身文件名判定（附属文件除外）。

test("清单内组件的文件夹里、非附属文件仍被检出", () => {
  const source = `export default function Ballpit() { return <canvas />; }`;
  for (const [file, name] of [
    ["components/react-bits/DotField/Ballpit.tsx", "Ballpit"],
    ["components/react-bits/DotField/Curtain.tsx", "Curtain"],
  ]) {
    const found = findViolations(file, source);
    assert.equal(found.length, 1, `漏报：${file}`);
    assert.match(found[0].rule, /选用清单/);
    assert.match(found[0].rule, new RegExp(name), `违规信息应点名 ${name}：${file}`);
  }
});

test("清单内组件的附属文件（index / index.<后缀> / 同名 / 同名.<后缀>）不误报", () => {
  const source = `export { default } from "./DotField";`;
  for (const file of [
    "components/react-bits/DotField/index.tsx",
    "components/react-bits/DotField/index.stories.tsx",
    "components/react-bits/DotField/DotField.tsx",
    "components/react-bits/DotField/DotField.stories.tsx",
  ]) {
    assert.deepEqual(findViolations(file, source), [], `误报：${file}`);
  }
});

test("组件名判定：嵌套取目录名，非附属文件取自身文件名", () => {
  const cases = [
    ["components/react-bits/DotField.tsx", "DotField"],
    ["components/react-bits/DotField.stories.tsx", "DotField"],
    ["components/react-bits/DotField/index.tsx", "DotField"],
    // 第三 pass 修复 1：先剥附属后缀、再比 index，故 index.stories 归其目录（此前误判为 index.stories）。
    ["components/react-bits/DotField/index.stories.tsx", "DotField"],
    ["components/react-bits/Ballpit/index.stories.tsx", "Ballpit"],
    ["components/react-bits/DotField/DotField.tsx", "DotField"],
    ["components/react-bits/DotField/DotField.stories.tsx", "DotField"],
    ["components/react-bits/DotField/Ballpit.tsx", "Ballpit"],
    ["components/react-bits/DotField/Curtain.tsx", "Curtain"],
    ["components/react-bits/Ballpit/index.tsx", "Ballpit"],
    ["components/react-bits/Ballpit.stories.tsx", "Ballpit"],
    ["components/react-bits/index.ts", "index"],
  ];
  for (const [file, expected] of cases) {
    assert.equal(reactBitsComponentName(file), expected, file);
  }
});

// --- 修复 2（第二 pass）：附属后缀白名单与注释口径一致 ---
// 注释写明的白名单只有 .stories，故 helpers/types 仍按自身文件名判定、会被检出。

test("附属后缀白名单只有 .stories：helpers/types 不被豁免", () => {
  const source = `export const x = 1;`;
  assert.deepEqual(findViolations("components/react-bits/DotField.stories.tsx", source), []);
  for (const file of [
    "components/react-bits/DotField.helpers.tsx",
    "components/react-bits/DotField.types.ts",
    "components/react-bits/DotField/DotField.helpers.tsx",
  ]) {
    const found = findViolations(file, source);
    assert.equal(found.length, 1, `漏报：${file}`);
    assert.match(found[0].rule, /选用清单/);
  }
});

// --- 修复 4：门禁必须在真实树上生效；符号链接调用不得静默关掉它 ---

test("真实的 src/ 树通过门禁", () => {
  // 该断言直接对 src/（npm test 里的门禁对象）取值：贡献者在 src/ 里放入违规文件时，
  // execFileSync 因非 0 退出码抛错，CI 报的是这条以真实树命名的测试，而不是符号链接那条。
  const out = execFileSync(process.execPath, [SCRIPT_PATH], { encoding: "utf8" });
  assert.match(out, /三条硬纪律检查通过/);
  // 修复 5：通过时必须打印扫描文件数，空转与干净可区分。
  assert.match(out, /已扫描 \d+ 个文件/);
});

test("通过符号链接调用时 CLI 依然运行", () => {
  // 注意：symlinkSync 在 Windows 上需要开发者模式/提权；CI 只跑 ubuntu，故可接受。
  // 本测试只断言"扫到了文件"这一行，不断言"检查通过"，也不看退出码：门禁被静默
  // 关掉时它什么都不打印（stdout 为空），故这一行足以抓住回归。改成 spawnSync 而非
  // execFileSync 是必须的——src/ 里有违规时检查器以退出码 1 结束，execFileSync 会
  // 直接抛错，那样这条测试仍会跟着真实树一起变红、把维护者指向符号链接而非违规
  // 文件。违规的归因交给"真实的 src/ 树通过门禁"那条。
  const dir = mkdtempSync(join(tmpdir(), "discipline-link-"));
  const linkPath = join(dir, "check-discipline-link.mjs");
  symlinkSync(SCRIPT_PATH, linkPath);
  try {
    // 两路输出都要看：通过时扫描行在 stdout，发现违规时改为写入 stderr。
    const { stdout, stderr } = spawnSync(process.execPath, [linkPath], { encoding: "utf8" });
    assert.match(`${stdout ?? ""}${stderr ?? ""}`, /已扫描 \d+ 个文件/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
