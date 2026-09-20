#!/usr/bin/env node
// legacy 基线稳定性验证：跑 N 次 --project=legacy，把失败按**已知签名**分类，输出一张表。
//
// 为什么需要机制而不是原则：把 expect.timeout 从 5s 提到 15s 之后仍然抖动
// （72/2、74/0、74/0、73/1、74/0、73/1、74/0），而其中一次根本不是超时——是 strict mode
// 违规：React 的 DocumentEditor 与旧版 textarea 同 id 并存满 15 秒。那是「两套运行时」
// 这个根因在冻结基准里留下的痕迹，加时间修不好。
//
// 判定口径（所有者确认）：74 个用例，允许至多 1 个**需人工确认的环境性失败**；
// 出现任意「可疑」即失败，必须人工分诊。**不设 retries**——重试会把真实 oracle 差异
// 一起吞掉，而 oracle 是本项目唯一的客观验收手段。
//
// ⚠️ **这里跑的旧版与 `oracle-workspace.spec.mjs` 跑的不是同一种形态**，两条结论不可互相搬运：
// - 本脚本（`--project=legacy`）：完整旧版，**装载**冻结的 `frontend/react/` 迁移层
//   （`index.html` 引入 `agent-react.js`）。它同时是 `#note-editor` 重复 id 的来源——
//   也就是本脚本 `environmental` 那两条签名之一的根因。
// - oracle 对照：在旧版一侧 abort 掉 `agent-react.js*`（附录 C 第 4 条），跑「纯 Alpine 产品」。
// 因此「基线 74/0」不能推断「oracle 的旧版一侧是那样」，反之亦然。
//
// 这个脚本**不进 `npm test`**（`scripts/**/*.test.mjs` 的白名单计数必须停在 22 个文件 /
// 44 个用例），所以它的自检是自带的 `--self-test` 模式，见下。
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createConnection } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = fileURLToPath(new URL("..", import.meta.url));
const repoRoot = fileURLToPath(new URL("../..", import.meta.url));

/**
 * 冻结基线的用例总数。它同时是**收集完好性**的判据：一次运行只收集到 73 个用例
 * （某个 spec 文件被改名/被 testIgnore 吃掉）与「74 个用例里有 1 个失败」是两件事，
 * 而只看 failures 会把前者读成后者——那正是这个脚本最该防住的误判。
 */
const TOTAL_EXPECTED = 74;

/** legacy 后端（也就是旧版页面本身）的端口。 */
const LEGACY_PORT = 4173;

/**
 * 按已知签名给一条失败定性。
 *
 * `environmental` 只有两种签名，两种都有实测依据；其余一律 `suspicious`——
 * 「可疑」必须人工确认，不允许自动放行。
 */
export function classifyFailure(failure) {
  const text = `${failure.title}\n${failure.error}`;
  if (/strict mode violation/.test(text) && /#note-editor/.test(text)) {
    return {
      kind: "environmental",
      reason: "双运行时痕迹：React DocumentEditor 与旧版 Alpine textarea 同 id 并存（根因残留）",
    };
  }
  if (
    /Timeout \d+ms exceeded while waiting on the predicate/.test(text)
    && String(failure.file ?? "").includes("agent-harness-rebuild")
  ) {
    return { kind: "environmental", reason: "负载竞态：expect.poll 用满超时" };
  }
  return { kind: "suspicious", reason: "未命中已知签名，必须人工确认为真实差异" };
}

/** 从 Playwright 的 JSON report 里抽出失败用例（递归走 suites）。 */
export function collectFailures(report) {
  const failures = [];
  const walk = (suite) => {
    for (const spec of suite.specs ?? []) {
      if (spec.ok) continue;
      const error = spec.tests
        ?.flatMap((test) => test.results ?? [])
        ?.flatMap((result) => result.errors ?? [])
        ?.map((item) => item.message ?? "")
        ?.join("\n") ?? "";
      failures.push({ file: spec.file ?? "", title: spec.title ?? "", error });
    }
    for (const child of suite.suites ?? []) walk(child);
  };
  for (const suite of report.suites ?? []) walk(suite);
  return failures;
}

/**
 * 本次运行有没有用过 `retries`。
 *
 * **不设 retries 是停止条件**，但「配置里没写」不是证据——Playwright 也接受 CLI 的
 * `--retries`。JSON 报告里每个 test 的 `results[].retry` 是**运行期事实**：出现过任何
 * `retry > 0` 就说明这次测量被重试污染过，结论不可用。
 */
export function maxRetry(report) {
  let seen = 0;
  const walk = (suite) => {
    for (const spec of suite.specs ?? []) {
      for (const test of spec.tests ?? []) {
        for (const result of test.results ?? []) seen = Math.max(seen, Number(result.retry ?? 0));
      }
    }
    for (const child of suite.suites ?? []) walk(child);
  };
  for (const suite of report.suites ?? []) walk(suite);
  return seen;
}

/**
 * 汇总判定：**≥2 次干净、至多 1 个环境性失败、零可疑** → 通过。
 *
 * 三条一起才是所有者给的口径「74 个用例，允许至多 1 个**需人工确认的环境性失败**」。
 * 只查「干净 ≥2 且可疑 =0」会在 `--runs 6` 这类加跑里**变松**：4 次环境性 + 2 次干净
 * 也算过，而那已经超出「至多 1 个」的口径。环境性失败本身要人工确认，
 * 它的条数因此必须与干净次数一样被断言（评审 Minor #5）。
 */
export function summarize(runs) {
  const cleanRuns = runs.filter((run) => run.failures.length === 0).length;
  const suspicious = runs.flatMap((run, index) =>
    run.failures
      .map((failure) => ({ run: index + 1, ...classifyFailure(failure), failure }))
      .filter((entry) => entry.kind === "suspicious"),
  );
  const environmental = runs.flatMap((run, index) =>
    run.failures
      .map((failure) => ({ run: index + 1, ...classifyFailure(failure), failure }))
      .filter((entry) => entry.kind === "environmental"),
  );
  const pass = cleanRuns >= 2 && suspicious.length === 0 && environmental.length <= 1;
  return { pass, cleanRuns, environmental, suspicious };
}

const SELF_TEST_CASES = [
  {
    name: "strict mode + #note-editor → environmental",
    failure: { file: "storyide-rebuild.spec.mjs", title: "打开章节", error: "strict mode violation: locator('#note-editor') resolved to 2 elements" },
    expect: "environmental",
  },
  {
    name: "poll 超时 + agent-harness-rebuild → environmental",
    failure: { file: "agent-harness-rebuild.spec.mjs", title: "滚动历史", error: "Timeout 15000ms exceeded while waiting on the predicate" },
    expect: "environmental",
  },
  {
    name: "别的文件里的 polling 超时 → suspicious（不因为文案相似就放行）",
    failure: { file: "storyide-rebuild.spec.mjs", title: "x", error: "Timeout 15000ms exceeded while waiting on the predicate" },
    expect: "suspicious",
  },
  {
    name: "请求序列差异 → suspicious",
    failure: { file: "oracle-workspace.spec.mjs", title: "打开笔记", error: "旧版有、新版没有的请求：/api/notes/开篇.md" },
    expect: "suspicious",
  },
];

/** 报告里 test 对象总数（收集完好性判据）。 */
export function collectTestCount(report) {
  let seen = 0;
  const walk = (suite) => {
    for (const spec of suite.specs ?? []) seen += (spec.tests ?? []).length || 1;
    for (const child of suite.suites ?? []) walk(child);
  };
  for (const suite of report.suites ?? []) walk(suite);
  return seen;
}

/**
 * `collectFailures` 与报告自带汇总（`stats.unexpected`）的**交叉检查**。
 *
 * 为什么必须有：`collectFailures` 是整条判定链的输入，它**静默失效的方向是「一切正常」**
 * ——把 `spec.ok` 读反、把 `results[].errors` 取错，都会让一整轮真失败的报告被抽成
 * `failures: []`，于是脚本照样打印「74 | 0 | —」并判「通过」。
 * `collectTestCount`（74）**抓不住**这一类：树遍历没错、用例数没少，只是失败没被认出来。
 *
 * 判据：报告对象里 `stats.unexpected` 是 Playwright 自己数的「非预期结果」条数，
 * 与抽出来的失败条数**必须相等**；不等即说明抽取逻辑与报告结构脱节，一律按可疑处理
 * （宁可人工分诊，也不放过一整轮的失败）。返回一条合成失败或 `null`。
 */
export function crossCheckFailures(report, failures) {
  const unexpected = Number(report?.stats?.unexpected ?? 0);
  if (failures.length === unexpected) return null;
  return {
    file: "verify-legacy-baseline.mjs",
    title: "失败条数与报告汇总不符",
    error: `从报告里抽出 ${failures.length} 条失败，而报告自己的 stats.unexpected 是 ${unexpected} 条：`
      + "抽取逻辑（spec.ok / results[].errors）与报告结构脱节了，这次的「干净」不可信。",
  };
}

/**
 * **测量本身**的判据（不是用例的失败）。全部做成合成失败项：`classifyFailure` 对它们一律
 * 给 `suspicious`，因此不会把下列任何一种情况偷偷算进「干净」的次数里——
 *
 * 1. 失败没被抽出来（`crossCheckFailures`：抽出条数 ≠ 报告自己的 `stats.unexpected`）；
 * 2. 收集到的用例数不等于基线（spec 被改名 / 被 `testIgnore` 吃掉）；
 * 3. **这一轮没有把整套跑满**（`expected + unexpected + flaky + skipped !== 74` 或 `skipped > 0`）；
 * 4. 用了 retries（不设重试是停止条件）。
 *
 * 第 3 条是本轮补的：一份「0 失败、但 `expected: 73` / `skipped: 1`」的报告会让 `cleanRuns`
 * 加一、打印出正常的「74 | 0 | —」，**判通过**——而实际上有一个用例根本没执行。
 * 今天不可达（仓库里没有 `test.skip`/`fixme`，也没有 `globalTimeout`/`grep`），但一行就能封死，
 * 而且它**独立于** `crossCheckFailures`：静默丢弃（少跑一个用例）不会被「抽取条数对不对」抓到。
 * 用 `collectTestCount` 也抓不到：跳过/未执行的用例**仍然在报告树里**，条数照样是 74。
 *
 * 它同时**不得**在真失败时冒出来：`stats.expected` 只数「按预期通过」的用例，一条真失败就让它 73，
 * 所以判据必须把 `unexpected`/`flaky` 一并加回去——否则一次普通的负载抖动会被追加报成
 * 「这一轮没跑满整套」，把人工分诊指向一个不存在的问题（本轮在同一份真实报告上撞到过这个假阳性）。
 */
export function measurementFailures(report, failures) {
  const synthesized = [];
  const crossCheck = crossCheckFailures(report, failures);
  if (crossCheck) synthesized.push(crossCheck);

  const collected = collectTestCount(report);
  if (collected !== TOTAL_EXPECTED) {
    synthesized.push({
      file: "verify-legacy-baseline.mjs",
      title: "用例总数不符",
      error: `本次运行收集到 ${collected} 个用例，期望 ${TOTAL_EXPECTED} 个：某个 spec 文件可能被改名或被 testIgnore 吃掉了，`
        + "此时的失败数不能与「74 个里有 N 个失败」相比。",
    });
  }

  const stats = report?.stats ?? {};
  const expected = Number(stats.expected ?? 0);
  const skipped = Number(stats.skipped ?? 0);
  const flaky = Number(stats.flaky ?? 0);
  const unexpected = Number(stats.unexpected ?? 0);
  // `stats.expected` 只数**按预期通过**的用例，所以**一条真失败**就会让它变成 73。
  // 只比 `expected !== 74` 会把「74 个都跑了、其中一个真失败」误报成「这一轮没跑满整套」，
  // 把分诊者指向一个不存在的问题（本轮实测踩过：一次负载抖动同时带出这条合成失败）。
  // 要问的是**执行总数**：通过 + 真失败 + 时好时坏 + 跳过 = 74，且没有跳过。
  const executed = expected + unexpected + flaky + skipped;
  if (executed !== TOTAL_EXPECTED || skipped > 0) {
    synthesized.push({
      file: "verify-legacy-baseline.mjs",
      title: "本次运行没有跑满整套",
      error: `报告 stats 里 expected=${expected}、unexpected=${unexpected}、flaky=${flaky}、skipped=${skipped}`
        + `（合计 ${executed}），而基线要求 ${TOTAL_EXPECTED} 个用例**全部实际执行**且没有跳过：`
        + "0 失败但少跑了用例（test.skip / test.fixme / grep / globalTimeout 提前收工）会让「74 | 0 | —」这一列"
        + "看起来正常，而那个位置其实什么都没测。跳过与未执行的用例仍然在报告树里，"
        + "因此 `collectTestCount` 数不出这个差异——这里数的是 Playwright 自己的 stats。",
    });
  }

  const retry = maxRetry(report);
  if (retry > 0) {
    synthesized.push({
      file: "verify-legacy-baseline.mjs",
      title: "本次运行使用了 retries",
      error: `报告里出现了 retry=${retry} 的结果。不设 retries 是停止条件（重试会把真实 oracle 差异一起吞掉），`
        + "这次测量不可用。",
    });
  }

  return { synthesized, collected, retry, stats };
}

function runSelfTest() {
  let failed = 0;
  const check = (ok, label) => {
    console.log(`${ok ? "ok" : "FAIL"}  ${label}`);
    if (!ok) failed += 1;
  };
  for (const testCase of SELF_TEST_CASES) {
    const actual = classifyFailure(testCase.failure).kind;
    check(actual === testCase.expect, `${testCase.name}（期望 ${testCase.expect}，实际 ${actual}）`);
  }

  // 判定逻辑的**通过与失败两个方向**都要有夹具。只测「2 干净 + 1 环境性 → 通过」
  // 会让「出现可疑必须失败」「干净次数不足必须失败」两条判据无人验证——那正是
  // 本项目反复出现的「断言不可能失败」那一类。
  const passCase = summarize([
    { failures: [] },
    { failures: [] },
    { failures: [{ ...SELF_TEST_CASES[0].failure }] },
  ]);
  check(passCase.pass === true && passCase.cleanRuns === 2, "summarize 判定：2 次干净 + 1 次环境性 → 通过");

  const suspiciousCase = summarize([
    { failures: [] },
    { failures: [] },
    { failures: [{ ...SELF_TEST_CASES[3].failure }] },
  ]);
  check(
    suspiciousCase.pass === false && suspiciousCase.suspicious.length === 1,
    "summarize 判定：出现可疑 → 失败（即使 2 次干净）",
  );

  const notEnoughClean = summarize([
    { failures: [] },
    { failures: [{ ...SELF_TEST_CASES[0].failure }] },
    { failures: [{ ...SELF_TEST_CASES[1].failure }] },
  ]);
  check(
    notEnoughClean.pass === false && notEnoughClean.cleanRuns === 1,
    "summarize 判定：只有 1 次干净 → 失败（环境性失败也算）",
  );

  // 「至多 1 个环境性失败」这条新判据（评审 Minor #5）也要有夹具，而且夹具必须是
  // **旧判据会放过**的那一组：2 次干净 + 2 个环境性（`--runs 4` 时的真实形态）。
  // 只测「3 个环境性 + 0 干净」是没人验证的：那种情况靠「干净次数不足」就已经红了。
  const tooManyEnvironmental = summarize([
    { failures: [] },
    { failures: [] },
    {
      failures: [
        { ...SELF_TEST_CASES[0].failure },
        { ...SELF_TEST_CASES[1].failure },
      ],
    },
  ]);
  check(
    tooManyEnvironmental.pass === false
      && tooManyEnvironmental.cleanRuns === 2
      && tooManyEnvironmental.environmental.length === 2,
    "summarize 判定：2 次干净但环境性失败有 2 个 → 失败（超出「至多 1 个」口径）",
  );

  // 收集完好性的判据本身也要有夹具：报告里少一个用例不能被读成「干净」。
  const shortReport = { suites: [{ specs: [{ ok: true, tests: [{ results: [{ retry: 0 }] }] }] }] };
  const fullReport = {
    // 真实的全绿报告：74 个用例**全部实际执行**、零跳过、零非预期（`measurementFailures`
    // 会读这两项，因此夹具必须带上它们，否则夹具本身会触发「没跑满整套」）。
    stats: { expected: TOTAL_EXPECTED, unexpected: 0, skipped: 0 },
    suites: [{ specs: Array.from({ length: TOTAL_EXPECTED }, () => ({ ok: true, tests: [{ results: [{ retry: 0 }] }] })) }],
  };
  check(
    collectTestCount(shortReport) === 1 && collectTestCount(fullReport) === TOTAL_EXPECTED,
    `收集计数：报告里有几个 test 就数几个（1 / ${TOTAL_EXPECTED}）`,
  );
  const retriedReport = { suites: [{ specs: [{ ok: true, tests: [{ results: [{ retry: 0 }, { retry: 1 }] }] }] }] };
  check(
    maxRetry(retriedReport) === 1 && maxRetry(fullReport) === 0,
    "重试检测：出现过 retry>0 就要被认出来（1 / 0）",
  );

  // `collectFailures` 本身必须有夹具（评审 Important #2）：它的静默失效方向是「一切正常」
  // ——读错 `spec.ok` / `results[].errors` 会让一整轮真失败被抽成空数组，
  // 而 `collectTestCount` 抓不住（用例数没少，只是失败没被认出来）。
  // 夹具里刻意放**嵌套** suites 与**多条** errors，这两处正是抽取逻辑最容易脱节的地方。
  const failingReport = {
    // 一个绿 + 一个失败 ⇒ Playwright 的 `expected` 只数**期待通过**的那一个（真实报告就是这个形状；
    // 原先写 2 与语义不符，只读 `unexpected` 所以无行为影响，但会误导读者）。
    stats: { expected: 1, unexpected: 1 },
    suites: [
      {
        specs: [{ ok: true, file: "a.spec.mjs", title: "绿的一例", tests: [{ results: [{ retry: 0, errors: [] }] }] }],
        suites: [
          {
            specs: [{
              ok: false,
              file: "storyide-rebuild.spec.mjs",
              title: "打开章节",
              tests: [{
                results: [{
                  retry: 0,
                  errors: [
                    { message: "strict mode violation: locator('#note-editor') resolved to 2 elements" },
                    { message: "第二段错误文案也要被带上" },
                  ],
                }],
              }],
            }],
          },
        ],
      },
    ],
  };
  const extracted = collectFailures(failingReport);
  check(
    extracted.length === 1
      && extracted[0].file === "storyide-rebuild.spec.mjs"
      && extracted[0].title === "打开章节"
      && /strict mode violation/.test(extracted[0].error)
      && /第二段错误文案/.test(extracted[0].error)
      && classifyFailure(extracted[0]).kind === "environmental",
    "collectFailures：嵌套 suites 里的失败 spec 被抽出，且错误文案（多段）完整带回",
  );
  check(
    collectFailures(fullReport).length === 0,
    "collectFailures：全绿报告抽出 0 条（抽取不能凭空造失败）",
  );
  // 交叉检查：抽出的条数必须与报告自己的 stats.unexpected 相等，否则按可疑处理。
  check(
    crossCheckFailures(failingReport, extracted) === null
      && crossCheckFailures(fullReport, []) === null,
    "交叉检查：失败条数与 stats.unexpected 一致时不报异常",
  );
  check(
    crossCheckFailures(failingReport, []).title === "失败条数与报告汇总不符"
      && classifyFailure(crossCheckFailures(failingReport, [])).kind === "suspicious",
    "交叉检查：抽取漏了失败（0 条 vs unexpected=1）→ 合成一条可疑失败",
  );

  // 「没跑满整套」这一条也要有夹具：0 失败 + `expected: 73` + `skipped: 1` 的报告
  // 曾会被判**干净**（`cleanRuns` 加一、打印出正常的「74 | 0 | —」），而实际上有一个用例
  // 根本没执行。夹具刻意让 `collected === 74`（跳过的用例仍在报告树里），
  // 这样它验证的正是「`collectTestCount` 抓不住、必须看 Playwright 自己的 stats」这件事。
  const notFullyRun = {
    stats: { expected: TOTAL_EXPECTED - 1, unexpected: 0, skipped: 1 },
    suites: [{ specs: Array.from({ length: TOTAL_EXPECTED }, () => ({ ok: true, tests: [{ results: [{ retry: 0 }] }] })) }],
  };
  const notFullyRunCheck = measurementFailures(notFullyRun, collectFailures(notFullyRun));
  check(
    notFullyRunCheck.synthesized.length === 1
      && notFullyRunCheck.synthesized[0].title === "本次运行没有跑满整套"
      && classifyFailure(notFullyRunCheck.synthesized[0]).kind === "suspicious",
    `未跑满整套（expected=${TOTAL_EXPECTED - 1} / skipped=1、0 失败）→ 一条可疑失败，不得判干净`,
  );
  check(
    measurementFailures(fullReport, []).synthesized.length === 0,
    "跑满整套且全绿 → 不产生任何合成失败（这条判据不能凭空报错）",
  );
  // 反向夹具：**一条真失败**不是「没跑满整套」。`stats.expected` 只数按预期通过的用例，
  // 所以这种报告的 expected 天生就是 73——判据若只看 `expected !== 74`，每次真失败都会
  // 额外合成一条把人工分诊指向不存在问题的可疑项（本轮在真实报告上撞到过）。
  const oneRealFailure = {
    stats: { expected: TOTAL_EXPECTED - 1, unexpected: 1, skipped: 0 },
    suites: [{ specs: Array.from({ length: TOTAL_EXPECTED }, () => ({ ok: true, tests: [{ results: [{ retry: 0 }] }] })) }],
  };
  check(
    measurementFailures(oneRealFailure, []).synthesized
      .filter((f) => f.title === "本次运行没有跑满整套").length === 0,
    `真失败（expected=${TOTAL_EXPECTED - 1} / unexpected=1 / 0 跳过）→ 不得追加「没跑满整套」`,
  );
  // 而这条判据存在的理由——静默丢弃（少执行一个用例，既没跳过也没失败）——必须仍然抓得住。
  const silentlyDropped = {
    stats: { expected: TOTAL_EXPECTED - 1, unexpected: 0, skipped: 0 },
    suites: [{ specs: Array.from({ length: TOTAL_EXPECTED }, () => ({ ok: true, tests: [{ results: [{ retry: 0 }] }] })) }],
  };
  check(
    measurementFailures(silentlyDropped, collectFailures(silentlyDropped)).synthesized
      .some((f) => f.title === "本次运行没有跑满整套"),
    "静默丢弃（expected=73 / 0 失败 / 0 跳过）→ 仍然报「没跑满整套」",
  );

  process.exitCode = failed === 0 ? 0 : 1;
}

/** 4173 上已经有进程在监听时必须拒绝测量，理由见 main() 里的说明。 */
function assertLegacyPortFree() {
  return new Promise((resolve, reject) => {
    const socket = createConnection({ host: "127.0.0.1", port: LEGACY_PORT });
    const done = (fn, arg) => {
      socket.removeAllListeners();
      socket.destroy();
      fn(arg);
    };
    socket.setTimeout(1_000);
    socket.on("connect", () => done(reject, new Error(
      `4173 端口已被占用：playwright.config.mjs 的 reuseExistingServer 会**静默复用**那个进程，\n`
      + "于是测到的不是你刚构建的那份代码（实测：残留探针后端会让 legacy 假失败 73/1，杀掉后回到 74/0）。\n"
      + `请先结束占用 ${LEGACY_PORT} 的进程再重跑本脚本（例如：lsof -nP -iTCP:${LEGACY_PORT} -sTCP:LISTEN）。`,
    )));
    socket.on("timeout", () => done(resolve));
    socket.on("error", () => done(resolve));
  });
}

function runOnce(runIndex) {
  // 测量前必须清干净：残留的半截测试库会造成测试间污染，产生假失败。
  rmSync(join(repoRoot, ".playwright-data"), { recursive: true, force: true });
  const outputDir = mkdtempSync(join(tmpdir(), "storyide-baseline-"));
  const reportPath = join(outputDir, "report.json");
  let report;
  try {
    try {
      execFileSync(
        "npx",
        ["playwright", "test", "--config", "playwright.config.mjs", "--project=legacy", "--reporter=json"],
        {
          cwd: frontendRoot,
          stdio: ["ignore", "ignore", "inherit"],
          env: { ...process.env, PLAYWRIGHT_JSON_OUTPUT_NAME: reportPath },
        },
      );
    } catch {
      // 非零退出是预期内的：失败信息在 JSON 报告里。
    }
    report = JSON.parse(readFileSync(reportPath, "utf8"));
  } finally {
    rmSync(outputDir, { recursive: true, force: true });
  }
  const failures = collectFailures(report);
  // **测量本身**的判据（见 `measurementFailures` 的说明）：它们的 kind 必然是 suspicious。
  const measured = measurementFailures(report, failures);
  failures.push(...measured.synthesized);
  return { index: runIndex, failures, stats: measured.stats, collected: measured.collected, retry: measured.retry };
}

async function main() {
  if (process.argv.includes("--self-test")) {
    runSelfTest();
    return;
  }
  const runsArg = process.argv.indexOf("--runs");
  const runs = runsArg === -1 ? 3 : Number(process.argv[runsArg + 1]);

  // 测量**之前**先确认 4173 是空的：见 assertLegacyPortFree 的说明。
  // 端口被占用时**明确退出**（而不是继续测出一张假的表）：这是本项目已经付过代价的坑
  // （残留探针后端 → 假失败 73/1，杀掉后回到 74/0）。
  try {
    await assertLegacyPortFree();
  } catch (error) {
    console.error(`\n${error.message}\n`);
    process.exitCode = 1;
    return;
  }
  // 重建冻结基线：磁盘上遗留的产物可能与源码不一致。
  execFileSync("npm", ["run", "build"], { cwd: frontendRoot, stdio: "inherit" });

  const results = [];
  for (let index = 1; index <= runs; index += 1) {
    // ⚠️ 探测放在**每轮循环里**，不只是开头跑一次（评审 Minor #4）：
    // 第 1 轮若因端口冲突/崩溃留下一个孤儿进程，第 2 轮起会被
    // `reuseExistingServer` **静默复用**——而那时 `.playwright-data` 刚被删掉，
    // 复用的进程指向一个已经被删空的目录，测出来的东西与「刚构建的那份代码」不是一回事。
    // 每轮都探测，才能让「第 N 轮测到的是不是这份代码」始终成立。
    try {
      await assertLegacyPortFree();
    } catch (error) {
      console.error(`\n第 ${index} 轮开跑前：${error.message}\n`);
      process.exitCode = 1;
      // 已经跑完的轮次照常输出：一张不完整的表也是证据，比一行错误更有用。
      // `incomplete`：这张表**测完了才叫通过**——少跑的那几轮不能因为「干净 2 次」就判通过。
      printTable(results, runs, { incomplete: true, abortReason: `第 ${index} 轮开跑前检测到 4173 被占用` });
      return;
    }
    results.push(runOnce(index));
  }

  printTable(results, runs, { incomplete: false });
}

/**
 * 打印结果表 + 判定。`incomplete` 为真时（测量被中断）**一律判失败**：
 * 「干净 ≥2」是建立在「跑了 N 轮」之上的判据，少跑的那几轮不能被当成通过。
 */
function printTable(results, requestedRuns, { incomplete, abortReason = "" }) {
  console.log("\n| 次 | passed | failed | 失败分类 |");
  console.log("| --- | --- | --- | --- |");
  results.forEach((run) => {
    const passed = run.stats.expected ?? "?";
    const failed = run.failures.length;
    const kinds = run.failures.map((failure) => classifyFailure(failure).kind).join("、") || "—";
    console.log(`| ${run.index} | ${passed} | ${failed} | ${kinds} |`);
  });

  const verdict = summarize(results);
  for (const entry of [...verdict.environmental, ...verdict.suspicious]) {
    console.log(`- run ${entry.run}：${entry.kind} —— ${entry.reason}（${entry.failure.title}）`);
  }
  const pass = verdict.pass && !incomplete;
  console.log(
    `\n判定：${pass ? "通过" : "失败"}（干净 ${verdict.cleanRuns}/${requestedRuns} 次，`
      + `环境性 ${verdict.environmental.length}，可疑 ${verdict.suspicious.length}；共 ${TOTAL_EXPECTED} 个用例）`,
  );
  if (incomplete) {
    console.log(`测量未完成（${abortReason}）：${results.length}/${requestedRuns} 轮跑完，判定一律为失败。`);
    process.exitCode = 1;
    return;
  }
  if (!verdict.pass) {
    console.log("出现「可疑」时必须人工分诊：先单独重跑该用例，再判断是环境抖动还是真实差异。");
    process.exitCode = 1;
  }
}

if (process.argv[1] && process.argv[1].endsWith("verify-legacy-baseline.mjs")) main();
