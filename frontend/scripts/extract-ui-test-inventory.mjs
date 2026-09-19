// 从 tests/test_story_ui.py 提取断言中的行为线索。
// 该文件的测试价值在重写后归零，但其断言是一份人工整理过的行为清单，
// 先榨取再删除。
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../..", import.meta.url));
const source = readFileSync(resolve(repoRoot, "tests", "test_story_ui.py"), "utf8");

// 旧版这里是五个手挑的正则，只认 `@[a-z]+="`、`x-model="`、`x-for="`、`id="` 与
// `querySelector*('...')`。手挑清单的失效方式与 extract-alpine-inventory.mjs 完全相同：
//   - `@[a-z]+="` 要求名字后紧跟 `="`，于是**修饰符链**整类漏掉——
//     `@submit.prevent="saveStoryModelSettings()"` 这四条断言一条线索都产不出；
//   - `x-show=`、`x-text=`、`x-if=`、`:prop=` 没有任何信号，断言的指令字面量落在五类之外。
// 因此改为「发现」而不是「列举」：扫描断言里出现的**全部** `@事件`、`x-*` 指令与 `:prop`
// 属性绑定。名字允许两类后缀，与 extract-alpine-inventory.mjs 同一套锚定规则：
//   1) 冒号参数链（`x-transition:enter`、`x-bind:class`）——它是指令名的一部分；
//   2) 点修饰符链（`@submit.prevent`、`x-model.number`）——不改变名字，在 `=` 前吞掉。
// 前缀必须是行首/空白/引号，避免 `x-if-anything`、`x-bind:class` 这类边界误匹配。
// 这里要求名字后必须跟 `="`：断言的是属性字面量，无值写法（`<div @click.stop>`）不会出现在
// 断言里，而放宽到「空白/行尾」会把 `@media (max-width: 900px)` 当成事件收进来。
// 线索取属性的**值**（与旧版口径一致，旧版取的就是 `match[1]`），这样输出仍是旧的超集。
const ALPINE_ATTRIBUTE =
  /(^|[\s"'])(@[a-z][a-z0-9-]*(?::[a-z][a-z0-9-]*)*(?:\.[A-Za-z0-9_.-]+)*|x-[a-z][a-z0-9-]*(?::[a-z][a-z0-9-]*)*(?:\.[A-Za-z0-9_.-]+)*|:[a-z][a-z0-9-]*)="([^"]*)"/g;

// 非 Alpine 指令、但同为断言对象的两类，保留旧口径（生成物不提取 `id=`，契约文件按新增条目处理）。
const OTHER_SIGNALS = [
  { name: "DOM id", regex: /id="([^"]+)"/g },
  { name: "查询选择器", regex: /querySelectorAll?\('([^']+)'\)/g },
];

const found = new Map();
for (const match of source.matchAll(ALPINE_ATTRIBUTE)) {
  const value = match[3];
  if (!found.has(value)) found.set(value, new Set());
  found.get(value).add(match[2]);
}
for (const { name, regex } of OTHER_SIGNALS) {
  for (const match of source.matchAll(regex)) {
    const value = match[1];
    if (!found.has(value)) found.set(value, new Set());
    found.get(value).add(name);
  }
}

const sorted = [...found.entries()].sort((a, b) => a[0].localeCompare(b[0]));
console.log(`从 tests/test_story_ui.py 提取 ${sorted.length} 条行为线索\n`);
for (const [value, signals] of sorted) {
  console.log(`- \`${value}\` —— ${[...signals].join("、")}`);
}
console.log("\n把以上条目逐条写进 docs/implementation/behavior-contracts.md：");
console.log("能对应到既有 BI 行的，按该 ID 记录语义契约；对不上的在契约文件里新增条目。");
console.log("不要写进 behavior-inventory.md——该文件由脚本整份覆盖生成。");
