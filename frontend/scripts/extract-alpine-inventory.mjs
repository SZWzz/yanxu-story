// 从 index.html 的 Alpine 指令机械提取行为清单。
// 指令计数即是行为数量的下界：每个 @click 都是一个必须存在的行为，
// 每个 x-if 都是一个必须保留的分支。
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { SLICE_MAP, UNASSIGNED_EXPECTED, sliceOfLine } from "./slice-map.mjs";

// `--check` 不写文件，只断言「生成结果与切片表声明一致」。它是这个生成器的回归保护：
// `index.html` 是冻结的，`npm test` 的计数也被设计钉在 44（见计划 2 的偏差表第 8 条，
// 所以不能新增 `scripts/*.test.mjs`）——两者相遇，唯一的位置就是脚本自带一个检查模式。
const checkOnly = process.argv.slice(2).includes("--check");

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

// <style> 块内也有 @media / @keyframes。按行区间排除，避免被误当成 Alpine 事件；
// 不直接删除块内容——那会让后续所有行号整体偏移。
const styleRanges = [];
{
  const re = /<style[\s\S]*?<\/style>/gi;
  let m;
  while ((m = re.exec(html)) !== null) {
    const start = html.slice(0, m.index).split("\n").length;
    styleRanges.push([start, start + m[0].split("\n").length - 1]);
  }
}
const inStyle = (lineNo) => styleRanges.some(([a, b]) => lineNo >= a && lineNo <= b);

// 事件是行为的入口，x-* 是行为指令，两者全量展开。
// 手挑的 PATTERNS 只覆盖 11 类，会漏掉 @compositionstart/@compositionend（输入法合成，
// 中文写作的核心行为）、@paste/@drop（编辑器粘贴与拖放）、@pointer*（白板绘制）、
// @input/@scroll/@blur 等。
//
// 顺序很关键：先用 PATTERNS 生成既有 11 类，保住 BI-0001..BI-1957 的既有编号
// （Task 7 的契约文件已按这些 ID 引用）；再把新发现的名字按字典序追加在后面。
const known = new Set(PATTERNS.map((entry) => entry.directive));
const discovered = new Map();
lines.forEach((text, index) => {
  if (inStyle(index + 1)) return;
  // 名字有两种后缀，缺一不可：
  //   1) 冒号参数链——它是指令名本身的一部分，必须并入 directive：
  //      `x-transition:enter`、`x-bind:class`、`x-on:click`、`@custom:event`。
  //      漏掉它会让整类行为静默消失：index.html 里 x-transition 的 6 种冒号形态共 69 处，
  //      此前只认出裸的 1 处，表格却把它显示成「1 条 / 1 次」，把漏统计伪装成统计结果。
  //   2) 点修饰符链——`@click.stop`、`@keydown.enter.prevent`、`x-model.number`，
  //      不改变名字，只需在终止符前吞掉。
  for (const m of text.matchAll(/(^|[\s"'])@([a-z][a-z0-9-]*)((?::[a-z][a-z0-9-]*)*)(\.[A-Za-z0-9_.-]+)?(?==|[\s>/]|$)/g)) {
    const directive = `@${m[2]}${m[3]}`;
    if (!known.has(directive)) discovered.set(directive, { kind: "动作", label: "事件" });
  }
  for (const m of text.matchAll(/(^|[\s"'])x-([a-z][a-z0-9-]*)((?::[a-z][a-z0-9-]*)*)(\.[A-Za-z0-9_.-]+)?(?==|[\s>/]|$)/g)) {
    const directive = `x-${m[2]}${m[3]}`;
    if (!known.has(directive)) discovered.set(directive, { kind: "指令", label: "指令" });
  }
});
const ALL_PATTERNS = [
  ...PATTERNS,
  ...[...discovered.entries()]
    .map(([directive, meta]) => ({ directive, ...meta }))
    .sort((a, b) => a.directive.localeCompare(b.directive)),
];

// 片段必须包含它自己记录的那条指令。直接截前 160 字，长行上会把指令截到窗外，
// 于是「指令」列在片段里查无此字——那等于把一行行为的证据截掉一半（最坏的一例是
// 一行标 `@click`、片段却停在 `:disabled="storyDeleteBu…`）。
// 规则：首次命中已落在旧的 160 字前缀内时保持旧口径（避免整表无谓抖动）；
// 否则以命中位置为中心向两侧各开 60 字，被裁掉的一端补省略号。确定性：只看命中位置。
const EXCERPT_WIDTH = 160;
const EXCERPT_CONTEXT = 60;
const excerptAround = (text, match) => {
  const body = text.trim();
  const indent = text.length - text.trimStart().length; // 缩进长度，用于把命中位置换算到 body 坐标
  const index = Math.max(0, match.index - indent);
  if (index + match[0].length <= EXCERPT_WIDTH) {
    return body.slice(0, EXCERPT_WIDTH).replaceAll("|", "\\|");
  }
  const from = Math.max(0, index - EXCERPT_CONTEXT);
  const to = Math.min(body.length, index + match[0].length + EXCERPT_CONTEXT);
  const window = `${from > 0 ? "…" : ""}${body.slice(from, to)}${to < body.length ? "…" : ""}`;
  return window.replaceAll("|", "\\|");
};

const rows = [];
let seq = 0;
for (const { directive, kind, label } of ALL_PATTERNS) {
  // 转义正则元字符，`:class` 需按字面匹配
  const escaped = directive.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // 前缀要求行首、空白或引号，避免 x-if 误匹配 x-if-anything、:class 误匹配 x-bind:class；
  // 指令名后可跟 Alpine 修饰符链（`@click.stop`、`@keydown.enter.prevent`、`x-model.number`）。
  // 漏掉修饰符链会静默清零整类行为：@submit 全部写作 @submit.prevent，@keydown 几乎全带 .enter/.escape。
  // 用 g 标志统计同一行内的出现次数：设计文档的口径是「处」，不是「行」。
  const regex = new RegExp(
    `(^|[\\s"'])${escaped}(\\.[A-Za-z0-9_.]+)?(?==|[\\s>/]|$)`,
    "g",
  );
  lines.forEach((text, index) => {
    if (inStyle(index + 1)) return;
    const matches = [...text.matchAll(regex)];
    if (matches.length === 0) return;
    seq += 1;
    rows.push({
      id: `BI-${String(seq).padStart(4, "0")}`,
      kind,
      label,
      directive,
      line: index + 1,
      // 切片归属是**加列**，不参与编号：`BI-` 的分配只由「指令分组顺序 × 行号升序」决定，
      // 因此既有的 97 条 `BC-` 回指不会因这一列失效。
      slice: sliceOfLine(index + 1) ?? "—",
      occurrences: matches.length,
      excerpt: excerptAround(text, matches[0]),
    });
  });
}

// `:` 属性绑定只做汇总，不逐条展开。表内多数（`:class`、`:style`、`:title`、`:aria-*` 等）
// 是从同一状态派生的展示投影，源头状态已在事件与 x-* 里被记录；
// 但 `:disabled` 与 `:readonly` 例外——它们**门控交互**（决定某个操作此刻能否触发），
// 不是展示投影。整张汇总表对它们同样完整，只是不能用「展示投影」一句话概括全部绑定。
// 汇总仍给出，使缺口可见而非静默。
const bindingCounts = {};
lines.forEach((text, index) => {
  if (inStyle(index + 1)) return;
  for (const m of text.matchAll(/(^|[\s"']):([a-z][a-z0-9-]*)(?==)/g)) {
    const binding = `:${m[2]}`;
    bindingCounts[binding] = (bindingCounts[binding] ?? 0) + 1;
  }
});

const counts = {};
const occurrencesByDirective = {};
for (const row of rows) {
  counts[row.directive] = (counts[row.directive] ?? 0) + 1;
  occurrencesByDirective[row.directive] =
    (occurrencesByDirective[row.directive] ?? 0) + row.occurrences;
}
const totalOccurrences = Object.values(occurrencesByDirective).reduce((a, b) => a + b, 0);

// 切片归属：同一 slice 的多段（`SLICE_MAP` 里的多项）合并计数；未归属按行序收集 `BI-`。
// 表按 `SLICE_MAP` 的首次出现顺序输出——那张表本身是有序的，这里的顺序必须与它同源。
const sliceCounts = new Map();
const unassignedIds = [];
for (const row of rows) {
  if (row.slice === "—") unassignedIds.push(row.id);
  else sliceCounts.set(row.slice, (sliceCounts.get(row.slice) ?? 0) + 1);
}
const expectedBySlice = new Map();
for (const { slice, expected } of SLICE_MAP) {
  expectedBySlice.set(slice, (expectedBySlice.get(slice) ?? 0) + expected);
}

if (checkOnly) {
  const TOTAL_ROWS = 2187;
  const TOTAL_OCCURRENCES = 2255;
  const problems = [];
  if (rows.length !== TOTAL_ROWS) problems.push(`总条数应为 ${TOTAL_ROWS}，实测 ${rows.length}`);
  if (totalOccurrences !== TOTAL_OCCURRENCES) {
    problems.push(`总出现次数应为 ${TOTAL_OCCURRENCES}，实测 ${totalOccurrences}`);
  }
  // 逐**区间项**比对（比逐切片更严）：同一 slice 的多段合并后比较会互相抵消
  // ——一段多 1、另一段少 1，切片合计仍然相等。这里对 SLICE_MAP 的每一项单独计数。
  //
  // **归属由 `sliceOfLine` 说了算**，区间只用来把这一行落到**具体的区间项**上
  // （同一 slice 有多个区间项，所以不能只按 slice 名归组）。这里刻意不自己重写一遍
  // 「先命中者胜」的仲裁规则：那个规则只有一处实现，改它的时候这个守卫必须跟着变，
  // 否则守卫会在生成逻辑已经改变之后仍然自洽地通过。
  //
  // 不需要断言「每一行都落进了某个区间项」：`row.slice` 就是 `sliceOfLine(row.line)` 的结果，
  // 而命中的那个区间项自身一定包含该行——那个断言恒真，加进来只会是一条不能失败的断言。
  const perEntry = SLICE_MAP.map(() => 0);
  for (const row of rows) {
    if (row.slice === "—") continue;
    const index = SLICE_MAP.findIndex(
      (entry) =>
        entry.slice === sliceOfLine(row.line) &&
        entry.ranges.some(([from, to]) => row.line >= from && row.line <= to),
    );
    if (index >= 0) perEntry[index] += 1;
  }
  SLICE_MAP.forEach((entry, index) => {
    if (perEntry[index] === entry.expected) return;
    const ranges = entry.ranges.map(([from, to]) => `${from}-${to}`).join("+");
    problems.push(
      `区间「${entry.label}」(${entry.slice}, ${ranges}) 应为 ${entry.expected} 条，实测 ${perEntry[index]} 条`,
    );
  });
  for (const [slice, expected] of expectedBySlice) {
    const actual = sliceCounts.get(slice) ?? 0;
    if (actual !== expected) problems.push(`切片 ${slice} 应为 ${expected} 条，实测 ${actual} 条`);
  }
  for (const slice of sliceCounts.keys()) {
    if (!expectedBySlice.has(slice)) problems.push(`出现切片表中没有声明的切片 ${slice}`);
  }
  if (unassignedIds.length !== UNASSIGNED_EXPECTED.count) {
    problems.push(`未归属应为 ${UNASSIGNED_EXPECTED.count} 条，实测 ${unassignedIds.length} 条`);
  }
  if (unassignedIds.join("、") !== UNASSIGNED_EXPECTED.ids.join("、")) {
    problems.push(
      "未归属的 BI- 列表与 UNASSIGNED_EXPECTED.ids 不一致：\n" +
        `    实际：${unassignedIds.join("、")}\n` +
        `    期望：${UNASSIGNED_EXPECTED.ids.join("、")}`,
    );
  }
  if (problems.length > 0) {
    console.error("切片表自检失败（--check 不写文件）：");
    for (const problem of problems) console.error(`  - ${problem}`);
    console.error("若这次不等是**有意**的（区间表或被冻结的 index.html 变了），请先确认那次改动，再更新 slice-map.mjs 的 expected。");
    process.exit(1);
  }
  console.log(
    `切片表自检通过：${rows.length} 条 / ${totalOccurrences} 次出现；` +
      `SLICE_MAP 的 ${SLICE_MAP.length} 个区间项与 ${expectedBySlice.size} 个切片合计全部等于 expected；` +
      `未归属 ${unassignedIds.length} 条且 BI- 列表逐字相同`,
  );
  process.exit(0);
}

const header = [
  "# StoryIDE 行为清单（机械提取部分）",
  "",
  "**本文件由 `frontend/scripts/extract-alpine-inventory.mjs` 生成，重跑会整份覆盖。**",
  "不要手工编辑。人工维护的语义契约写在 `docs/implementation/behavior-contracts.md`，",
  "按本文件的 `BI-` ID 引用；两份文件共同构成「严格对齐」的验收定义。",
  "",
  "本期提取来源：**仅** `frontend/index.html` 的 Alpine 指令。",
  "",
  "下列两个来源不在本文件的提取范围（本文件只收 `index.html` 的 Alpine 指令），",
  "已由 Task 7 翻译成语义契约、补进 `behavior-contracts.md`，并按 `BI-` ID 回指本文件：",
  "",
  "- `tests/test_story_ui.py` 的 301 条断言 —— 已收入 `behavior-contracts.md`",
  "- `frontend/app.js` 中被模板引用的 306 个方法 —— 已收入 `behavior-contracts.md`（§6）",
  "",
  "在本文件里找不到某个行为，不等于它不存在——不要据此认为验收定义已完整。",
  "",
  "每条格式：`ID | 类型 | 指令 | 行号 | 出现次数 | 切片 | 片段`（7 列；切片由 slice-map.mjs 决定，契约不在此文件）",
  "",
  "## 提取统计",
  "",
  "「条目」是可逐条执行的清单行数；「出现次数」是设计文档 §9.1 使用的口径。",
  "两者不同是因为同一行 HTML 上可能出现多次同一指令。",
  "",
  "| 指令 | 条目数 | 出现次数 |",
  "| --- | --- | --- |",
  // 按 ALL_PATTERNS 顺序输出，使计数为 0 的类别也留在表里（缺失本身就是信息）
  ...ALL_PATTERNS.map(
    ({ directive: d }) =>
      `| \`${d}\` | ${counts[d] ?? 0} | ${occurrencesByDirective[d] ?? 0} |`,
  ),
  "",
  `合计：**${rows.length}** 条 / **${totalOccurrences}** 次出现`,
  "",
  "## 切片归属",
  "",
  "切片表在 `frontend/scripts/slice-map.mjs`，**数组顺序 = 优先级仲裁顺序，先命中者胜**：",
  "项目切换的三段物理上嵌套在别的区间里（项目创建器落在 `#story-workspace` 内，",
  "项目门禁与 `story-context-rail` 项目块落在上下文抽屉内），因此它们排在宿主区间**之前**。",
  "下表按该顺序输出，同一 `slice` 的多段合并后计数。",
  "",
  "| 切片 | 条数 |",
  "| --- | --- |",
  // `Set` 保序：首次出现顺序即 `SLICE_MAP` 的顺序，也就是优先级仲裁顺序
  ...[...new Set(SLICE_MAP.map((entry) => entry.slice))].map(
    (slice) => `| \`${slice}\` | ${sliceCounts.get(slice) ?? 0} |`,
  ),
  `| **未归属** | **${unassignedIds.length}**（${unassignedIds.join("、")}） |`,
  "",
  "未归属 = 不属于任何切片区间：`<body x-data>`、Main Container 头部与库加载遮罩的指令。",
  "它们在 `behavior-coverage.md` 里登记为「由 React 根与事件系统替代，无对应物」。",
  "",
  "自检：`npm --prefix frontend run check:slice-map`（= `node scripts/extract-alpine-inventory.mjs --check`）",
  "——不写文件，只断言上表与 `slice-map.mjs` 的 `expected` 逐项相等、合计仍为 2187 条 / 2255 次出现、",
  "未归属仍为 12 条且 `BI-` 列表逐字相同。它接在 `gate:app:fonts-free` 里，所以本表随 CI 一起被核对。",
  "",
  "## `:` 属性绑定汇总（不逐条展开）",
  "",
  "属性绑定只做汇总、不逐条成行。表内多数（`:class`、`:style`、`:title`、`:aria-*` 等）",
  "是从同一状态派生的展示投影，源头状态已在上面的事件与 x-* 指令里记录。",
  "但 `:disabled` 与 `:readonly` **不是**展示投影——它们门控交互，决定某个操作此刻能否触发；",
  "汇总对它们同样完整（种类与计数俱在），只是不能用「展示投影」一个理由概括整张表。",
  "此处列出是为了让缺口可见——本表为空才说明真的没有绑定。",
  "",
  "| 绑定 | 出现次数 |",
  "| --- | --- |",
  ...Object.entries(bindingCounts)
    .sort((a, b) => b[1] - a[1])
    .map(([name, n]) => `| \`${name}\` | ${n} |`),
  "",
  `绑定合计：**${Object.keys(bindingCounts).length}** 种 / **${Object.values(bindingCounts).reduce((a, b) => a + b, 0)}** 处`,
  "",
  "## 清单",
  "",
  "| ID | 类型 | 指令 | 行号 | 出现次数 | 切片 | 片段 |",
  "| --- | --- | --- | --- | --- | --- | --- |",
  ...rows.map(
    (r) =>
      `| ${r.id} | ${r.kind} | \`${r.directive}\` | ${r.line} | ${r.occurrences} | ${r.slice === "—" ? "—" : `\`${r.slice}\``} | \`${r.excerpt}\` |`,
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
  ALL_PATTERNS.map(({ directive: d }) => `${d}=${occurrencesByDirective[d] ?? 0}`).join(" "),
);
console.log(
  `属性绑定汇总：${Object.keys(bindingCounts).length} 种 / ${Object.values(bindingCounts).reduce((a, b) => a + b, 0)} 处`,
);
console.log(
  `切片归属：${[...new Set(SLICE_MAP.map((entry) => entry.slice))]
    .map((slice) => `${slice}=${sliceCounts.get(slice) ?? 0}`)
    .join(" ")} 未归属=${unassignedIds.length}`,
);
