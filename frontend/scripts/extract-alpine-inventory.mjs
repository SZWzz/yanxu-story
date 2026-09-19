// 从 index.html 的 Alpine 指令机械提取行为清单。
// 指令计数即是行为数量的下界：每个 @click 都是一个必须存在的行为，
// 每个 x-if 都是一个必须保留的分支。
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL("..", import.meta.url));
const html = readFileSync(resolve(frontendRoot, "index.html"), "utf8");
const lines = html.split("\n");

// 覆盖设计文档 §9.1 列出的全部契约类别。x-text（展示契约）与 x-show 曾经被漏掉，
// 而 x-text 是其中数量最大的一类。
const PATTERNS = [
  { directive: "@click", kind: "动作", label: "点击" },
  { directive: "@keydown", kind: "键盘", label: "键盘" },
  { directive: "@submit", kind: "动作", label: "提交" },
  { directive: "@change", kind: "表单", label: "变更" },
  { directive: "x-model", kind: "表单", label: "双向绑定" },
  { directive: "x-if", kind: "分支", label: "条件渲染" },
  { directive: "x-for", kind: "列表", label: "循环渲染" },
  { directive: "x-show", kind: "显隐", label: "显示切换" },
  { directive: "x-text", kind: "展示", label: "文本绑定" },
  { directive: "x-bind", kind: "展示", label: "属性绑定" },
  { directive: ":class", kind: "展示", label: "类名绑定" },
];

const rows = [];
let seq = 0;
for (const { directive, kind, label } of PATTERNS) {
  // 转义正则元字符，`:class` 需按字面匹配
  const escaped = directive.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // 前缀要求行首、空白或引号，避免 x-if 误匹配 x-if-anything、:class 误匹配 x-bind:class。
  // 指令名后可跟 Alpine 修饰符链（`@click.stop`、`@keydown.enter.prevent`、`x-model.number`），
  // 修饰符只由 `.` + 字母数字下划线组成；末尾必须是属性名结束符（`=`、空白、`>`、`/` 或行尾），
  // 否则归入更长的属性名而不计入。漏掉修饰符链会让 @submit（全部写作 `.prevent`）、
  // @keydown（几乎全部带 `.enter`/`.escape`）与 x-model.number 静默归零。
  // 用 g 标志统计同一行内的出现次数：设计文档的口径是「处」，不是「行」。
  const regex = new RegExp(
    `(^|[\\s"'])${escaped}(\\.[A-Za-z0-9_.]+)?(?==|[\\s>/]|$)`,
    "g",
  );
  lines.forEach((text, index) => {
    const hits = [...text.matchAll(regex)].length;
    if (hits === 0) return;
    seq += 1;
    rows.push({
      id: `BI-${String(seq).padStart(4, "0")}`,
      kind,
      label,
      directive,
      line: index + 1,
      occurrences: hits,
      excerpt: text.trim().slice(0, 160).replaceAll("|", "\\|"),
    });
  });
}

// 两个口径都给出：条目数（可逐条执行的清单行）与出现次数（设计文档用的口径）。
const counts = {};
const occurrencesByDirective = {};
for (const row of rows) {
  counts[row.directive] = (counts[row.directive] ?? 0) + 1;
  occurrencesByDirective[row.directive] =
    (occurrencesByDirective[row.directive] ?? 0) + row.occurrences;
}
const totalOccurrences = Object.values(occurrencesByDirective).reduce((a, b) => a + b, 0);

const header = [
  "# StoryIDE 行为清单（机械提取部分）",
  "",
  "**本文件由 `frontend/scripts/extract-alpine-inventory.mjs` 生成，重跑会整份覆盖。**",
  "不要手工编辑。人工维护的语义契约写在 `docs/implementation/behavior-contracts.md`，",
  "按本文件的 `BI-` ID 引用；两份文件共同构成「严格对齐」的验收定义。",
  "",
  "本期提取来源：**仅** `frontend/index.html` 的 Alpine 指令。",
  "",
  "以下来源**尚未提取**，由 Task 7 补进 `behavior-contracts.md`。",
  "在本文件里找不到某个行为，不等于它不存在——不要据此认为验收定义已完整：",
  "",
  "- `tests/test_story_ui.py` 的 301 条断言",
  "- `frontend/app.js` 中被模板引用的 349 个方法",
  "",
  "每条格式：`ID | 类型 | 指令 | 行号 | 出现次数 | 片段`（6 列；契约与状态不在此文件）",
  "",
  "## 提取统计",
  "",
  "「条目」是可逐条执行的清单行数；「出现次数」是设计文档 §9.1 使用的口径。",
  "两者不同是因为同一行 HTML 上可能出现多次同一指令。",
  "",
  "| 指令 | 条目数 | 出现次数 |",
  "| --- | --- | --- |",
  // 按 PATTERNS 顺序输出，使计数为 0 的类别也留在表里（缺失本身就是信息）
  ...PATTERNS.map(
    ({ directive: d }) =>
      `| \`${d}\` | ${counts[d] ?? 0} | ${occurrencesByDirective[d] ?? 0} |`,
  ),
  "",
  `合计：**${rows.length}** 条 / **${totalOccurrences}** 次出现`,
  "",
  "## 清单",
  "",
  "| ID | 类型 | 指令 | 行号 | 出现次数 | 片段 |",
  "| --- | --- | --- | --- | --- | --- |",
  ...rows.map(
    (r) =>
      `| ${r.id} | ${r.kind} | \`${r.directive}\` | ${r.line} | ${r.occurrences} | \`${r.excerpt}\` |`,
  ),
  "",
];

writeFileSync(
  resolve(frontendRoot, "..", "docs", "implementation", "behavior-inventory.md"),
  header.join("\n"),
  "utf8",
);
console.log(`提取 ${rows.length} 条（${totalOccurrences} 次出现）`);
console.log(
  PATTERNS.map(({ directive: d }) => `${d}=${occurrencesByDirective[d] ?? 0}`).join(" "),
);
