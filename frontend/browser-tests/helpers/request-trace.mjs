// oracle 对照：记录一个操作序列产生的 API 请求，并在新旧两版之间比对。
//
// 为什么不比 DOM：本项目「风格重做、行为对齐」，视觉差异是预期内的。
// 请求序列与落库状态才是行为契约的客观载体。

/**
 * 去掉 scheme/host，只保留路径 + query，使两版（不同端口）可比。
 *
 * ⚠️ query **必须保留**：本仓库几乎把所有列表接口的项目作用域放在 query 里
 * （`/api/story/chapters?project_id=…`、`/api/story/entities?project_id=…`、
 * `/api/folders?project_id=…`、`/api/notes?project_id=…`）。若剥掉 query，
 * 「新版取了错误项目的章节」会与正确实现产生完全相同的 trace，
 * diff 报无差异——这是对「项目隔离」这一首要不变量的自信误判。
 *
 * ⚠️ query 是**按原始字符串**参与比对的，不做任何归一：参数顺序不同、
 * 百分号编码不同（`%20` 与 `+`）、多一个冗余空参数、带 cache-buster，
 * 都会产生假 diff。调用方必须保证两侧 query 构造一致。
 */
export function normalizeUrl(rawUrl) {
  const url = new URL(rawUrl);
  return url.pathname + url.search;
}

/**
 * 执行 action 并记录期间所有 /api 请求。
 *
 * ⚠️ **契约：`action` 必须在返回前等网络落定。** 本函数在 `action()` resolve 的
 * 那一刻就摘掉监听器，因此 action 返回**之后** app 才发出的请求——debounce 触发的
 * 请求、由某个响应触发的 effect——会被静默漏掉。两侧都漏掉时 diff 为空，于是
 * 「两边都没真正验证到」被报成「行为一致」：这是本工具最危险的假阴性。
 *
 * 因此 `action` 结尾必须等网络静默或逐个等被测请求，例如：
 * - `await page.waitForLoadState("networkidle")`；或
 * - 对被测的每个请求显式 `await page.waitForResponse(...)`。
 *
 * @param {import("@playwright/test").Page} page
 * @param {() => Promise<void>} action 返回前必须等网络落定（见上）
 * @returns {Promise<Array<{method: string, path: string}>>}
 */
export async function recordRequestTrace(page, action) {
  const trace = [];
  const listener = (request) => {
    // 只解析一次，并用 pathname 前缀判断是否 /api 请求。
    // 用 `url.includes("/api/")` 会误收 `?redirect=/api/notes` 这类 query 命中，
    // 改用 pathname 前缀后即不再误收（裸 `/api` 仍被排除，但后端没有该路由）。
    const url = new URL(request.url());
    if (!url.pathname.startsWith("/api/")) return;
    trace.push({ method: request.method(), path: url.pathname + url.search });
  };
  page.on("request", listener);
  try {
    await action();
  } finally {
    page.off("request", listener);
  }
  return trace;
}

/**
 * 比对两条请求序列。
 *
 * ⚠️ 这是**集合**比对，不是**序列**比对。它只回答「某一侧出现过、另一侧从未出现」，
 * 因此能检出「整体缺失的请求」，但**检不出**下列差异——别把它当成行为完全一致的证明：
 *
 * - **顺序**：`GET a` 后 `GET b` 与反过来，diff 为空。
 * - **次数**：`GET /api/notes` 调 1 次与调 3 次，diff 为空。
 *   （新版跑在 Vite dev server + React StrictMode 下，effect 会被刻意双调用，
 *   mount 时重复 fetch 是**预期内**的分歧，本函数会把这种差异误判为一致。）
 * - **body**：从未记录 body，所以请求体不同，diff 也为空。
 * - **响应**：只看请求。请求发对了但结果不同，这里看不出来。
 *
 * **推荐**：oracle 对照 spec 用 `diffTracesOrdered`——它序列比对，顺序与次数敏感。
 * 本函数只保留给「整体缺失」这种集合级判断，且不要直接改它的语义、
 * 把两类比对混在一起。保留两个函数只是取舍（集合版更易读）：若日后确认
 * 没有集合级调用方，二者完全可以合并，不必以「怕破坏调用方」为由保留。
 *
 * @param {Array<{method: string, path: string}>} legacy
 * @param {Array<{method: string, path: string}>} next
 */
export function diffTraces(legacy, next) {
  const key = (entry) => `${entry.method} ${entry.path}`;
  const legacyKeys = new Set(legacy.map(key));
  const nextKeys = new Set(next.map(key));
  return {
    onlyInLegacy: legacy.filter((entry) => !nextKeys.has(key(entry))),
    onlyInNext: next.filter((entry) => !legacyKeys.has(key(entry))),
  };
}

/**
 * **有序**比对两条请求序列：逐位比较，顺序与次数都敏感。
 *
 * 与 `diffTraces` 的区别：
 * - 重复：旧版调 1 次、新版调 2 次 → 多出的那一次记入 `onlyInNext`（集合版为空 diff）。
 * - 顺序：`GET a, GET b` 对 `GET b, GET a` → 两个位置都错位，两侧均上报（集合版为空 diff）。
 *
 * 新版在 React StrictMode 下 mount 会双调用 effect，因此**首次**跑出重复请求属预期；
 * oracle spec 应对已知的 StrictMode 双调用做显式归一，而不是退回集合版掩盖它。
 *
 * ⚠️ **逐位比对没有对齐：一次「插入」会让整个尾部错位。** 本函数按下标逐位取两侧元素，
 * 不做任何漂移补偿。因此当某一侧在**头部**多出一条请求时（典型场景：第一个 oracle spec
 * 用 `await page.waitForLoadState("networkidle")` 收尾，于是多抓到一条对方不发的启动请求），
 * 其后**每一个**下标都与另一侧错开，整个剩余尾部会被计入 `onlyInLegacy` / `onlyInNext`。
 *
 * 这**不是假阳性**——每一处上报都是真实的位置错配，两侧在该下标确实不同，也不会漏掉任何
 * 真实差异。但它看起来像「所有行为都分歧了」，容易把「一次插入」误判成 oracle 坏了。
 * 所以看到**成片连续错位**时，先按「只差一处插入」来解释，核对两侧是否仅相差一条请求；
 * 确认如此后，就在 spec 里对这条已知请求做显式归一（例如允许它是可选的尾部差异），
 * 而不是退回集合版把顺序与次数一并掩盖。
 *
 * （本函数刻意不做 LCS 对齐：是否吞掉插入、吞掉哪些，属于第一个 oracle spec 的设计决定，
 * 不该由工具预先定死。）
 *
 * @param {Array<{method: string, path: string}>} legacy
 * @param {Array<{method: string, path: string}>} next
 */
export function diffTracesOrdered(legacy, next) {
  const key = (entry) => `${entry.method} ${entry.path}`;
  const onlyInLegacy = [];
  const onlyInNext = [];
  const length = Math.max(legacy.length, next.length);
  for (let index = 0; index < length; index += 1) {
    const legacyEntry = legacy[index];
    const nextEntry = next[index];
    const legacyKey = legacyEntry === undefined ? undefined : key(legacyEntry);
    const nextKey = nextEntry === undefined ? undefined : key(nextEntry);
    if (legacyKey === nextKey) continue;
    if (legacyEntry !== undefined) onlyInLegacy.push(legacyEntry);
    if (nextEntry !== undefined) onlyInNext.push(nextEntry);
  }
  return { onlyInLegacy, onlyInNext };
}

/**
 * 等到「页面上没有任何在飞的请求，并持续 `idleMs` 毫秒」为止。
 *
 * **为什么不能用 `page.waitForLoadState("networkidle")`**：那是一个**生命周期状态**，
 * 页面在首次达到之后就一直处于该状态，于是第二次调用**立即返回**。放在「两次操作之间」
 * 当同步点用，第二次就什么也没等——录制窗口提前收口，尾部请求被静默漏掉。
 * 对 oracle 而言这是最危险的一类静默失败：漏掉的是**旧版侧**的尾部时，
 * 仅表现为 `onlyInLegacy` 少了几条（看上去像「清单写多了」），
 * 漏掉的是**新版侧**的尾部时，则会把「新版少发了请求」读成两侧一致。
 *
 * 本函数用事件驱动而不是「等一个固定时长」：只有 `requestfinished` / `requestfailed`
 * 把在飞集合清空之后才继续，机器快慢不影响结论。
 *
 * 两条使用约束：
 * - **每一次操作之后都要调用**。少调一次，那次操作触发的尾部请求就会被记进下一步，
 *   于是「同一动作」的两次录制长度不同、逐位比对失去意义；若被截断的是**新版**一侧，
 *   形态还会从「失败」退化成「一致」——最危险的那种假阴性。
 * - **超时必须有限**（`timeoutMs` 默认 15 秒）。这里刻意不提供「无限等」：网络不静默时
 *   应当**失败**并报出还有多少请求在飞，而不是把用例挂死。`idleMs` 只决定判定静默的窗口
 *   长度，不改变超时的存在性。
 *
 * @param {import("@playwright/test").Page} page
 * @param {{ idleMs?: number, timeoutMs?: number }} [options]
 */
export async function waitForNetworkQuiet(page, { idleMs = 400, timeoutMs = 15_000 } = {}) {
  const inFlight = new Set();
  const onRequest = (request) => inFlight.add(request);
  const onSettled = (request) => inFlight.delete(request);
  page.on("request", onRequest);
  page.on("requestfinished", onSettled);
  page.on("requestfailed", onSettled);
  try {
    const deadline = Date.now() + timeoutMs;
    // 第一轮先等一个静默窗口：调用方发出动作与监听器挂上之间若有在飞的请求，
    // 只靠「当前集合为空」会立刻返回。
    for (;;) {
      await page.waitForTimeout(idleMs);
      if (inFlight.size === 0) return;
      if (Date.now() > deadline) {
        throw new Error(`网络在 ${timeoutMs}ms 内没有静默，仍有 ${inFlight.size} 个请求在飞`);
      }
    }
  } finally {
    page.off("request", onRequest);
    page.off("requestfinished", onSettled);
    page.off("requestfailed", onSettled);
  }
}

/**
 * 把某一侧 trace 里**本侧自己的**项目 id 字面量替换成 `{PROJECT}`。
 *
 * 为什么需要：两侧各建一个测试项目（写操作不互相污染，设计 §5.2），因此 project_id
 * 字面量必然不同。归一**只**作用于本侧声明的那个 id：同侧出现的其它项目 id 保持原样，
 * 于是「新版取了别的项目的数据」会直接产生 diff，而不是被归一悄悄抹平。
 * **禁止**把这条规则扩展成「任何 project_id 都归一」——那会退化成假通过。
 *
 * 字面量有两种形态，都要替换（仍然是**同一条**规则、同一个 `{PROJECT}` 占位符，
 * 不是新增归一化规则）：
 * 1. query 形态 `project_id=<id>`（本仓库绝大多数接口的项目作用域在 query 里）；
 * 2. **路径形态** `/api/story/projects/<id>`（附录 A 的 `DELETE /api/story/projects/{project_id}`
 *    与 `POST …/{project_id}/claim`）。少了它，「删除项目」用例的两侧各删自己的项目，
 *    两条 DELETE 会在两侧同时报成差异——而那正是该用例要钉住的那一次请求。
 *
 * 用字面量 `replaceAll` 而不是正则：id 由用例拼出（含 `-`、`.`），走正则要额外转义；
 * 且 `replaceAll` 天然保证「本侧种子 id 是 `<id>-new` 的前缀」时，
 * 路径形态与 query 形态归一后**形状一致**（都得到 `{PROJECT}-new`）。
 */
export function normalizeProjectId(trace, projectId) {
  if (!projectId) throw new Error("normalizeProjectId 需要一个具名的 projectId");
  return trace.map((entry) => ({
    ...entry,
    path: entry.path
      .replaceAll(`project_id=${projectId}`, "project_id={PROJECT}")
      .replaceAll(`/api/story/projects/${projectId}`, "/api/story/projects/{PROJECT}"),
  }));
}

/**
 * 折叠**相邻且完全相同**的 GET，并**报出折叠掉的数量**。
 *
 * 只用于 next 一侧：新版跑在 Vite dev server 上即开发模式 React，StrictMode 会双调用
 * effect，mount 时的重复读是**预期内**的开发期产物。
 * 三条自我约束，防止它变成掩盖差异的口子：
 * - 只对 GET 生效——重复的**写**请求是真差异，必须暴露；
 * - 只折叠**相邻**的重复——间隔出现的重复是真实的重复调用；
 * - 只折叠**完全相同**的方法+路径。
 *
 * ⚠️ **调用方必须断言 `collapsed`**。返回计数是这个函数存在的意义：宽容规则只要不计数，
 * 就会把「新版多发了一次请求」静默吞掉——正是本工具最危险的失败模式。正确形态是
 * 「本用例期望折叠 N 次」写成显式断言，条件一变就红。
 *
 * @param {Array<{method: string, path: string}>} trace
 * @returns {{ trace: Array<{method: string, path: string}>, collapsed: number }}
 */
export function collapseStrictModeDuplicates(trace) {
  const out = [];
  let collapsed = 0;
  for (const entry of trace) {
    const previous = out[out.length - 1];
    if (
      previous
      && previous.method === "GET"
      && entry.method === "GET"
      && previous.path === entry.path
    ) {
      collapsed += 1;
      continue;
    }
    out.push(entry);
  }
  return { trace: out, collapsed };
}

/**
 * 从**旧版一侧**删掉「旧版已存在、新版尚未迁移」的请求，并报出每条模式的命中次数。
 *
 * 为什么不是在断言里容忍差异：`diffTracesOrdered` 是**逐位**比对、不做对齐，一次插入或
 * 删除会让整个尾部错位（见本文件 diffTracesOrdered 的说明）。因此在比对**之前**删除，
 * 才能保持位置可比。
 *
 * 三条防滥用约束（调用方必须落实）：
 * 1. 只允许删**旧版侧**的请求。新版多发任何请求仍然失败；
 * 2. `matched` 必须被断言：命中 0 次的模式说明清单过期（那条行为已经迁移完了），
 *    调用方应让它失败，而不是留着一张越来越长的清单；
 * 3. 每条模式都必须写明归属计划与关闭判据（写在 spec 的注释里）。
 */
export function dropUnmigratedLegacyRequests(trace, patterns) {
  const matched = {};
  for (const pattern of patterns) matched[pattern] = 0;
  const allowed = new Set(patterns);
  const kept = [];
  for (const entry of trace) {
    const key = `${entry.method} ${entry.path}`;
    if (allowed.has(key)) {
      matched[key] += 1;
      continue;
    }
    kept.push(entry);
  }
  return { trace: kept, matched };
}
