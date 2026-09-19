import { test } from "node:test";
import assert from "node:assert/strict";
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
