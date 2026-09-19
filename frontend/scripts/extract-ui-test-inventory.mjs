// 从 tests/test_story_ui.py 提取断言中的行为线索。
// 该文件的测试价值在重写后归零，但其断言是一份人工整理过的行为清单，
// 先榨取再删除。
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../..", import.meta.url));
const source = readFileSync(resolve(repoRoot, "tests", "test_story_ui.py"), "utf8");

const SIGNALS = [
  { name: "Alpine 事件绑定", regex: /@[a-z]+="([^"]+)"/g },
  { name: "Alpine 双向绑定", regex: /x-model="([^"]+)"/g },
  { name: "Alpine 循环", regex: /x-for="([^"]+)"/g },
  { name: "DOM id 契约", regex: /id="([^"]+)"/g },
  { name: "查询选择器", regex: /querySelectorAll?\('([^']+)'\)/g },
];

const found = new Map();
for (const { name, regex } of SIGNALS) {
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
