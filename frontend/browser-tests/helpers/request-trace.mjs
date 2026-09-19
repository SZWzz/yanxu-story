// oracle 对照：记录一个操作序列产生的 API 请求，并在新旧两版之间比对。
//
// 为什么不比 DOM：本项目「风格重做、行为对齐」，视觉差异是预期内的。
// 请求序列与落库状态才是行为契约的客观载体。

/** 去掉 scheme/host/query，只保留方法 + 路径，使两版（不同端口）可比。 */
export function normalizeUrl(rawUrl) {
  const url = new URL(rawUrl);
  return url.pathname;
}

/**
 * 执行 action 并记录期间所有 /api 请求。
 * @param {import("@playwright/test").Page} page
 * @param {() => Promise<void>} action
 * @returns {Promise<Array<{method: string, path: string}>>}
 */
export async function recordRequestTrace(page, action) {
  const trace = [];
  const listener = (request) => {
    const url = request.url();
    if (!url.includes("/api/")) return;
    trace.push({ method: request.method(), path: normalizeUrl(url) });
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
 * - **query / body**：`normalizeUrl` 刻意剥掉 query，且从未记录 body，
 *   所以 `?folder=x` 与 `?folder=y`、不同请求体，diff 都为空。
 * - **响应**：只看请求。请求发对了但结果不同，这里看不出来。
 *
 * 需要顺序或次数敏感时，应另建一个有序比对函数（例如 `diffTracesOrdered`），
 * 而不是直接改这个——它的语义已被后续任务的调用方依赖。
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
