// 切片表：`BI-` 行的归属。
//
// **数组顺序 = 优先级仲裁顺序，先命中者胜。** 项目切换的三段物理上嵌套在别的区间里
// （`#legacy-story-project-setup`(5418-5444) 落在 `#story-workspace`(5379-6021) 内，
// `#story-project-gate`(6530-6558) 与 `story-context-rail` 项目块(6616-6632) 落在
// 上下文抽屉(6484-6840) 内），因此它们必须排在宿主区间**之前**。
//
// `expected` 是本切片声明的条数（由计划 2 的切片设计给出，并已用生成物独立复算过一次：
// 347 + 1828 + 12 = 2187）。`--check` 会断言实际生成结果与它一致——`index.html` 是冻结的，
// 一旦不等就说明区间表或提取口径被改动了。
//
// **2026-09-20 的重切（计划 3 开工前，所有者裁定）**：原 `plan-3-story` 一条 863 条
// （= 计划 2 的 2.5 倍），拆成 3A/3B 两份计划，并把故事工作区里的 tools 区整块判给计划 4。
// 三段的物理边界是实测的：`#story-workspace` 的 header+overview+delivery 到 5845，
// tools 区 `openStoryTools(...)` 那组面板 5846–6021，抽屉/侧栏/主内容区各自独立。
// **总基线 2187 / 2255 未动**（`index.html` 冻结，只是各切片之间的重新分配），
// `--check` 的逐区间与逐切片两类比对就是这次改动的看守。
export const SLICE_MAP = [
  // ── 计划 2：工作区与文件树（含三段高优先级的项目切换） ──
  { slice: "plan-2-workspace", label: "项目创建器表单", ranges: [[5418, 5444]], expected: 18 },
  { slice: "plan-2-workspace", label: "项目门禁 select", ranges: [[6530, 6558]], expected: 20 },
  { slice: "plan-2-workspace", label: "story-context-rail 项目块", ranges: [[6616, 6632]], expected: 12 },
  { slice: "plan-2-workspace", label: "移动端遮罩+侧栏+icon rail", ranges: [[6899, 7205]], expected: 47 },
  { slice: "plan-2-workspace", label: "侧栏面板 + FILES PANEL", ranges: [[7207, 7430]], expected: 62 },
  { slice: "plan-2-workspace", label: "侧栏宽度拖拽把手", ranges: [[8723, 8731]], expected: 4 },
  { slice: "plan-2-workspace", label: "首页网格", ranges: [[8953, 9168]], expected: 50 },
  { slice: "plan-2-workspace", label: "新建下拉", ranges: [[10228, 10318]], expected: 23 },
  { slice: "plan-2-workspace", label: "模板选择模态", ranges: [[10319, 10404]], expected: 21 },
  { slice: "plan-2-workspace", label: "命名/重命名/确认模态", ranges: [[10406, 10541]], expected: 44 },
  { slice: "plan-2-workspace", label: "Quick Switcher", ranges: [[10542, 10608]], expected: 22 },
  { slice: "plan-2-workspace", label: "移动端底部标签栏（部分覆盖）", ranges: [[10794, 10889]], expected: 24 },
  // ── 后续计划 ──
  // 注意 `expected` 是**仲裁之后**的条数：下面这两段各自被前面三条 plan-2 区间挖掉了
  // 18 条与 32 条，所以是 260 与 173，而不是区间原始条数 278 与 205。
  { slice: "plan-3a-story-state", label: "故事工作区主体（header + overview 五段 + delivery）", ranges: [[5379, 5845]], expected: 260 },
  // tools 区整块判给计划 4（rag 48 / jobs 37 / 统一图谱入口 18 / 备份 12 / 数据 16 = 154）。
  { slice: "plan-4-settings", label: "故事工具区（RAG / jobs / 备份 / 数据 / 统一图谱）", ranges: [[5846, 6021]], expected: 154 },
  { slice: "plan-5-agent", label: "Agent 抽屉", ranges: [[6023, 6483]], expected: 171 },
  { slice: "plan-3b-story-panels", label: "上下文抽屉主体", ranges: [[6484, 6840]], expected: 173 },
  { slice: "plan-4-settings", label: "Zen 退出 + Toast", ranges: [[6841, 6898]], expected: 15 },
  { slice: "plan-3b-story-panels", label: "故事侧栏面板群", ranges: [[7432, 7699]], expected: 171 },
  { slice: "plan-4-settings", label: "搜索/标签/大纲/反链/共享", ranges: [[7700, 8035]], expected: 97 },
  { slice: "plan-4-settings", label: "设置面板", ranges: [[8036, 8719]], expected: 328 },
  { slice: "plan-3b-story-panels", label: "主内容区容器 + 任务坞 + 图谱 overlay", ranges: [[8733, 8952]], expected: 105 },
  { slice: "plan-6-editor", label: "编辑器区 / 媒体 / 统计条", ranges: [[9170, 10227]], expected: 298 },
  { slice: "plan-4-settings", label: "Share Modal", ranges: [[10609, 10793]], expected: 56 },
];

/** 未归属（无对应物）的基线：`<body x-data>` + Main Container 头部 + 库加载遮罩。 */
export const UNASSIGNED_EXPECTED = {
  count: 12,
  ids: [
    "BI-0674", "BI-0898", "BI-1886", "BI-1887", "BI-2104", "BI-2114",
    "BI-2119", "BI-2137", "BI-2155", "BI-2173", "BI-2178", "BI-2183",
  ],
};

/** 归一化：同一 slice 的多段合并后再算总数。 */
export function sliceOfLine(line) {
  for (const entry of SLICE_MAP) {
    if (entry.ranges.some(([from, to]) => line >= from && line <= to)) return entry.slice;
  }
  return null;
}
