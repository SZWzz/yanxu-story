/**
 * 审阅提案的合并与排序。搬运自 `frontend/app.js:2545-2555`（`mergeStoryProposals`），
 * **只搬运不重构**。
 *
 * 旧版有两个调用点，都是「把多条 `proposals?status=…` 响应并成一张表」：
 * `loadStoryState()`（`app.js:2587`，pending + accepted 两条）与
 * `acceptStoryProposal()` 之后（`:6668`）。新版 10 条 query 各自持有结果，
 * 合并仍然发生在这里（渲染前的一次纯函数），**不**聚合成单一事实对象（G1）。
 *
 * 三个承重细节，逐条对应测试：
 * 1. 去重用 `Map.set` → **后出现者胜**（`:2548`）；
 * 2. 排序主键是时间**倒序**、次键是 id **倒序**（`:2550-2553`）；
 * 3. 比较器是**不带 locale 参数**的 `localeCompare` —— 忠实搬运，不改（计划 2 台账第 20 条、
 *    §4.4 第 16 条）。所以本仓库的测试数据一律用 ASCII 键（G8）；中文排序键会得到随 locale
 *    漂移的结果，那是生产代码的行为，不是本文件要修的东西。
 */

/** 提案条目：只有参与合并/排序的三个字段被命名，其余原样透出。 */
export type StoryProposal = {
  id?: string;
  created_at?: string;
  updated_at?: string;
} & Record<string, unknown>;

/** `storyRequest('proposals?status=…')` 的响应形状；旧版对非数组一律容忍。 */
export type StoryProposalsResponse = { proposals?: StoryProposal[] | unknown };

export function mergeStoryProposals(
  ...responses: Array<StoryProposalsResponse | null | undefined>
): StoryProposal[] {
  const byId = new Map<string, StoryProposal>();
  responses
    .flatMap((response) => {
      const list = response?.proposals;
      return Array.isArray(list) ? list : [];
    })
    .forEach((proposal) => {
      if (proposal?.id) byId.set(proposal.id, proposal);
    });
  return [...byId.values()].sort((left, right) => {
    const leftTime = String(left?.updated_at || left?.created_at || "");
    const rightTime = String(right?.updated_at || right?.created_at || "");
    return (
      rightTime.localeCompare(leftTime) ||
      String(right?.id || "").localeCompare(String(left?.id || ""))
    );
  });
}
