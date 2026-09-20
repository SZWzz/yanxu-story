#!/usr/bin/env node
/**
 * 覆盖认领核对器（计划 3A 收口用，也可给后续切片复用）。
 *
 * 它把「这个切片到底覆盖了多少」变成一个可机械回答的问题，核三件事：
 *   ① 切片的全部 `BI-` 行（来自生成物 `behavior-inventory.md` 的「切片」列）
 *      都被某个 Task 的区间认领，且**不重不漏**（区间来自本脚本的 TASK_RANGES）；
 *   ② 台账里登记为「未覆盖」的每一条，都**确实在本切片的行集内**（不许把区间外的行算成本切片的缺口），
 *      且都带**原因 + 归属**（归属为空 = 静默丢弃）；
 *   ③ 「已实现」= 切片行集 − 未覆盖登记，条数如实报，**不宣称 100% 覆盖**。
 *
 * 为什么需要它：设计 §6.1 定了「所有权 ≠ 物理区间」，而那条规则若只靠人记得就会退化——
 * 本仓的教训是「prose rules decay，能机械化的规则要交给门禁」。
 *
 * 自检：`node scripts/check-coverage-claims.mjs --self-test`
 * 实跑：`node scripts/check-coverage-claims.mjs --slice plan-3a-story-state --uncovered <id列表文件>`
 *   （id 列表文件每行一条：`BI-0692 | 原因 | 归属计划`；空行与 `#` 开头忽略）
 *
 * 刻意**不**接进 `gate:app`：它读的是收口时的台账快照，接进 CI 会把「实施中途」变成
 * 必须绿的门槛，而计划 2 §4.2 第 6 条的口径是收口时点判定。
 */
import { readFileSync, existsSync } from "node:fs";
import { dirname, resolve } from "node:path";

const REPO = resolve(dirname(new URL(import.meta.url).pathname), "..", "..");
const INVENTORY = "docs/implementation/behavior-inventory.md";

/**
 * 计划 3A 的 Task → 认领区间。与设计 §6.1 同源；行号是 index.html 的物理行。
 * 5418–5444 那 18 条属于 `plan-2-workspace`（优先级仲裁），所以**不在**本表内。
 */
export const TASK_RANGES = {
  "plan-3a-story-state": [
    ["Task 3", 5379, 5417],
    ["Task 4", 5446, 5497],
    ["Task 5", 5498, 5605],
    ["Task 6", 5606, 5679],
    ["Task 7", 5680, 5708],
    ["Task 8", 5709, 5779],
    ["Task 9", 5780, 5845],
  ],
};

/** 从生成物里取出某切片的全部 `BI-` 行：返回 [{id, line}]。 */
export function sliceRows(inventoryText, slice) {
  const out = [];
  for (const line of inventoryText.split("\n")) {
    const m = line.match(/^\| (BI-\d+) \| [^|]+ \| `?[^`|]+`? \| (\d+) \| \d+ \| `?([^`|]+)`? \|/);
    if (m && m[3] === slice) out.push({ id: m[1], line: Number(m[2]) });
  }
  return out;
}

/** 未覆盖登记文件：每行 `BI-xxxx | 原因 | 归属`。 */
export function parseUncovered(text) {
  const out = [];
  for (const raw of text.split("\n")) {
    const l = raw.trim();
    if (!l || l.startsWith("#")) continue;
    const parts = l.split("|").map((s) => s.trim());
    out.push({ id: parts[0], reason: parts[1] || "", owner: parts[2] || "" });
  }
  return out;
}

/** 核心判定：返回 {errors, stats}。errors 非空即不通过。 */
export function check({ rows, ranges, uncovered }) {
  const errors = [];
  // **一行可以承载多条 `BI-`**（`index.html:5414` 就有两条）。
  // 用 Map<line, row> 会静默丢掉同行的其余 id——第一版就是这么"报出 57 条没人认领"的，
  // 那是检查器的 bug 不是文档的漏洞。这里按行分组，一行上所有 id 一起认领。
  const byLine = new Map();
  for (const r of rows) {
    if (!byLine.has(r.line)) byLine.set(r.line, []);
    byLine.get(r.line).push(r);
  }
  const claimed = new Map();
  for (const [task, from, to] of ranges) {
    for (const [other, ofrom, oto] of ranges) {
      if (other === task) continue;
      if (from <= oto && ofrom <= to) {
        errors.push(`区间重叠：${task}(${from}–${to}) 与 ${other}(${ofrom}–${oto})`);
      }
    }
    for (const line of [...byLine.keys()].sort((a, b) => a - b)) {
      if (line < from || line > to) continue;
      for (const r of byLine.get(line)) {
        if (claimed.has(r.id)) errors.push(`${r.id} 被 ${claimed.get(r.id)} 与 ${task} 双重认领`);
        else claimed.set(r.id, task);
      }
    }
  }
  const orphans = rows.filter((r) => !claimed.has(r.id)).map((r) => r.id);
  if (orphans.length) errors.push(`没有任何 Task 认领这些行：${orphans.join(", ")}`);

  const ids = new Set(rows.map((r) => r.id));
  for (const u of uncovered) {
    if (!ids.has(u.id)) errors.push(`未覆盖登记 ${u.id} 不在本切片行集内（可能是把区间外的行算成本切片的缺口）`);
    if (!u.reason) errors.push(`未覆盖登记 ${u.id} 缺原因`);
    if (!u.owner) errors.push(`未覆盖登记 ${u.id} 缺归属（= 静默丢弃）`);
  }

  return {
    errors,
    stats: {
      sliceRows: rows.length,
      claimed: claimed.size,
      uncoveredRegistered: uncovered.length,
      implemented: rows.length - uncovered.length,
      coverage: rows.length ? `${(((rows.length - uncovered.length) / rows.length) * 100).toFixed(1)}%` : "n/a",
      perTask: ranges.map(([t, f, l]) => `${t} ${f}–${l}:${[...claimed.entries()].filter(([, task]) => task === t).length}`),
    },
  };
}

// ───────────────────────────────────────── self-test ─────────────────────────────────────────
function selfTest() {
  let failed = 0;
  const check1 = (cond, name) => {
    console.log(`${cond ? "ok  " : "FAIL"}  ${name}`);
    if (!cond) failed += 1;
  };
  const ranges = TASK_RANGES["plan-3a-story-state"];
  // 造一个小切片：三行，两个 Task 各认领一行，第三行没人认领
  const rows = [{ id: "BI-0001", line: 10 }, { id: "BI-0002", line: 20 }, { id: "BI-0003", line: 30 }];
  const covering = [["T1", 10, 19], ["T2", 20, 29]];
  const partial = check({ rows, ranges: covering, uncovered: [] });
  check1(partial.errors.some((e) => e.includes("BI-0003") && e.includes("没有任何 Task 认领")),
    "漏认领要报（BI-0003 没人认领 → 必须红）");
  check1(partial.stats.sliceRows === 3 && partial.stats.claimed === 2, "计数如实（3 行里认领了 2 行）");

  const double = check({ rows, ranges: [["T1", 10, 25], ["T2", 15, 30]], uncovered: [] });
  check1(double.errors.some((e) => e.includes("区间重叠")), "区间重叠要报");
  check1(double.errors.some((e) => e.includes("双重认领")), "双重认领要报（同一条被两个 Task 认领）");

  const good = check({ rows, ranges: [["T1", 10, 29], ["T2", 30, 30]], uncovered: [{ id: "BI-0003", reason: "目标表面归计划 6", owner: "计划 6" }] });
  check1(good.errors.length === 0, `全认领 + 一条合规未覆盖登记 → 不报错（实际 ${good.errors.length} 条）`);
  check1(good.stats.implemented === 2 && good.stats.uncoveredRegistered === 1, "已实现 = 行集 − 未覆盖登记");

  const foreign = check({ rows, ranges: [["T1", 10, 29], ["T2", 30, 30]], uncovered: [{ id: "BI-9999", reason: "r", owner: "计划 6" }] });
  check1(foreign.errors.some((e) => e.includes("BI-9999") && e.includes("不在本切片行集内")),
    "把区间外的行登记成本切片缺口要报（防「未覆盖」表被塞私货）");

  const noOwner = check({ rows, ranges: [["T1", 10, 29], ["T2", 30, 30]], uncovered: [{ id: "BI-0003", reason: "有原因但没归属", owner: "" }] });
  check1(noOwner.errors.some((e) => e.includes("缺归属")), "未覆盖登记缺归属要报（归属为空 = 静默丢弃）");
  const noReason = check({ rows, ranges: [["T1", 10, 29], ["T2", 30, 30]], uncovered: [{ id: "BI-0003", reason: "", owner: "计划 6" }] });
  check1(noReason.errors.some((e) => e.includes("缺原因")), "未覆盖登记缺原因要报");

  const parsed = parseUncovered("# 注释行\n\nBI-0692 | 依赖 #note-editor | 计划 6\n");
  check1(parsed.length === 1 && parsed[0].id === "BI-0692" && parsed[0].owner === "计划 6",
    "登记文件解析：跳过空行与注释、三段切分正确");

  // 一行承载两条 id（`index.html:5414` 的真实形态）：第一版按 Map<line,row> 认领，
  // 把同行的兄弟 id 静默丢掉，在真数据上报出 57 条"没人认领"。这条夹具就是它的看守。
  const shared = check({
    rows: [{ id: "BI-0003", line: 10 }, { id: "BI-0903", line: 10 }, { id: "BI-0004", line: 30 }],
    ranges: [["T1", 10, 29], ["T2", 30, 30]],
    uncovered: [],
  });
  check1(shared.errors.length === 0 && shared.stats.claimed === 3 && shared.stats.sliceRows === 3,
    "同一行上的多条 BI- 必须全部被认领（回归：按行建 Map 会静默丢兄弟 id）");

  process.exitCode = failed === 0 ? 0 : 1;
  console.log(failed === 0 ? "全部自检通过" : `自检失败 ${failed} 条`);
}

// ───────────────────────────────────────── main ─────────────────────────────────────────
const args = process.argv.slice(2);
if (args.includes("--self-test")) { selfTest(); process.exit(0); }
const get = (flag) => { const i = args.indexOf(flag); return i >= 0 ? args[i + 1] : null; };
const slice = get("--slice");
const claimsFile = get("--uncovered");
if (!slice || !claimsFile || !existsSync(resolve(REPO, claimsFile))) {
  console.error("用法: node scripts/check-coverage-claims.mjs --slice <名> --uncovered <登记文件> | --self-test");
  process.exit(2);
}
const invPath = resolve(REPO, INVENTORY);
if (!existsSync(invPath)) { console.error(`找不到生成物 ${INVENTORY}；先跑 extract-alpine-inventory.mjs`); process.exit(2); }
const rows = sliceRows(readFileSync(invPath, "utf8"), slice);
const { errors, stats } = check({ rows, ranges: TASK_RANGES[slice] || [], uncovered: parseUncovered(readFileSync(resolve(REPO, claimsFile), "utf8")) });
console.log(`切片 ${slice}：行集 ${stats.sliceRows}，被认领 ${stats.claimed}，未覆盖登记 ${stats.uncoveredRegistered}，已实现 ${stats.implemented}（${stats.coverage}）`);
if (stats.uncoveredRegistered === 0) {
  // 「0 条未覆盖登记」不是「100% 覆盖」——它意味着还没人登记过延迟项，
  // 而 §1.4 至少已知四条。把这种情况打印成 100% 就是假绿。
  console.log("⚠️ 未覆盖登记为空 ⇒ 上面的百分比不可信：这只是「还没登记」，不是「全都实现了」。");
}
console.log(`按 Task：${stats.perTask.join("  ")}`);
if (errors.length) {
  console.log(`不通过，${errors.length} 条：`);
  for (const e of errors) console.log(`  - ${e}`);
  process.exit(1);
}
console.log("通过：不重不漏，未覆盖登记齐原因与归属。");
