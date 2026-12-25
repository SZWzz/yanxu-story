# beautiful-ui 原语适配台账

本文件记录每次从 `<VOLUME>/coding/beautiful-ui` 复制原语到 `frontend/src` 时所做的适配动作。
**由人维护**：每复制一个原语就追加一行，并补全图标对照表。

> 与 `docs/implementation/behavior-inventory.md` 的区别：后者由脚本整体覆盖生成，
> 机器生成、生命周期随脚本；本文件是人写的适配决策记录，写进行为清单会被抹掉。

## 固定适配动作（每次复制原语都要做）

1. **`cn` 路径改写**：`@/lib/utils` → `@app/utils/cn`。
   目标文件 `frontend/src/utils/cn.ts`，实现与 beautiful-ui 的 `lib/utils.ts` 等价
   （同为 `twMerge(clsx(inputs))`）。
2. **移除 `"use client"` 指令**：Next.js 专用标记，Vite 下是无害字符串但会污染代码意图。
   源文件没有该指令时记为「不需要（无该指令）」。
3. **图标替换（条件性）**：仅当原语引用了 `@central-icons-react/...` 时才执行，见下节。

> **上游注释逐字保留**：仓库的「中文注释」规则**只适用于新写的代码**，不适用于从
> beautiful-ui 复制进来的原语——那些注释必须与上游一字不差，否则「与上游只差已记录项」
> 这条保证就不成立，而本台账的全部价值正在于这条保证（例：`StatusPill.tsx` 里保留的英文
> 上游注释）。要写中文说明，请写在文件外部或新增行，不要改写上游文字。

## 图标替换规则

`@central-icons-react` 是付费库，需要 `CENTRAL_LICENSE_KEY`，且 `npm install` 时会跑 license 校验，
本项目不采用。引用了它的原语一律替换为 `iconoir-react`（本项目依赖，语义等价的免费图标集）。

**不得机械按名字替换**——必须人工确认语义一致后再替换，并把对照关系记入下表，
避免同一语义在不同组件里用了不同图标。图标只替换「含义」，不改变原有尺寸、颜色与布局类名。

### 图标对照表（`@central-icons-react` 名 → `iconoir-react` 名）

| central-icons 名 | iconoir-react 名 | 语义 | 首次出现于 |
| --- | --- | --- | --- |
| （暂无） | | | |

## 已复制原语

| 原语 | 来源 | 移除 use client | cn 路径改写 | 图标替换 |
| --- | --- | --- | --- | --- |
| StatusPill | atoms/StatusPill.tsx | 不需要（无该指令） | 已完成 | 无图标引用 |

### StatusPill

- 来源：`<VOLUME>/coding/beautiful-ui/components/atoms/StatusPill.tsx`
- 目标：`frontend/src/components/StatusPill.tsx`，测试：`frontend/src/components/StatusPill.test.tsx`
- 真实契约：**具名导出** `export function StatusPill`；
  props 为 `tone`（`"green" | "orange" | "red" | "accent" | "neutral"`，默认 `"neutral"`）、
  `children`、`dot`（默认 `true`）、`className`。
- 依赖：`class-variance-authority`（`cva` + `VariantProps`）与 `cn`。
- 除固定适配动作外未做任何改动：未重命名、未重排类名、未改动默认值。

## Agent 交互模式适配（以真实数据重建模式，未复制演示原语源代码）

本轮按真实 Agent 数据和既有工作流复现适用的视觉/交互模式，没有把 gallery 组件或演示数据复制进产品代码。
参考来源固定为 beautiful-ui `ff0f74d62d8be9d89bcb735b3632e31a6ccf88dc`；MIT 全文见
[`../licenses/beautiful-ui-MIT.txt`](../licenses/beautiful-ui-MIT.txt)，第三方落点见
[`../licenses/yanxu-story-frontend-third-party-notices.md`](../licenses/yanxu-story-frontend-third-party-notices.md)。

| 优先级 | 上游模式 | StoryIDE 落点 | 适配与边界 |
| --- | --- | --- | --- |
| P0 作者决策 | ContextCards | `features/agent/Composer.tsx` | 将服务端清单显示为来源卡，保留正文来源、类型、路径和 pin/exclude 控制；排除项不含 excerpt |
| P0 作者决策 | ApprovalCard | `features/agent/Timeline.tsx#ApprovalItem` | 卡片呈现目标、绑定版本、完整正文展开、错误/结果和确认动作；交互 ID、版本、到期与 CAS 仍由原 owner 校验 |
| P0 作者决策 | DiffTable | `features/agent/DraftCandidateReview.tsx` | 原稿/修稿按真实段落差异并排呈现，逐项采用仍由原 checkbox、工作副本、候选 hash 和章节 revision 控制 |
| P1 执行透明 | ThinkingState / ToolChips | `features/agent/Timeline.tsx#AgentActivity` | 从持久事件投影显示状态和最近工具步骤；不显示模型思维、原始参数或调用 ID |
| P1 执行透明 | LoadingState · Orbit / Shimmer / elapsed | `features/agent/Timeline.tsx#AgentActivity`、`design/globals.css#agent-activity-shimmer` | 九个方块按外围顺序循环点亮；状态字渐亮；耗时只从最近的真实 `run_started` / `run_retry` 事件计算，时间缺失或无效时不展示；服从系统减少动态效果设置 |
| P1 执行透明 | TaskRows | `features/agent/TaskBatchItems.tsx` | 展示真实批次状态、尝试历史和可选目标；不生成演示步骤 |
| P1 执行透明 | ProgressRing | `components/ui/ProgressRing.tsx`、`features/agent/TaskContextPanel.tsx` | 读取批次服务端完成数/总数，提供 ARIA progressbar 语义；总数为 0 时不展示进度环 |
| P2 发现与复核 | SearchList / SelectionActions | `components/ui/ComposerAutocomplete.tsx`、`features/agent/Composer.tsx` | 沿用分组、实时过滤和键盘选择；对已选段落提供“局部重写/连续性检查”快捷工作流，点击不会发送，作者仍编辑并提交要求 |
| P2 发现与复核 | InsightCards | `features/agent/ChapterReviewReport.tsx#ReviewInsightSummary` | 仅汇总当前报告的目标状态、发现数和作者选择；不接入 `liveline`，不画无关业务趋势图 |

## 全量组件清点

下面覆盖 `components/atoms/`、`components/primitives/` 和 `components/site/` 中本次评估的全部组件；“沿用”表示 StoryIDE 已有等价实现或同一交互，不代表需要再复制一个组件。

| beautiful-ui 组件 | 结论 | StoryIDE 对应位置或不采用的原因 |
| --- | --- | --- |
| Button、Chip、SegmentedControl、StatusPill、Switch | 已采用 | `components/ui/` 已有本地适配版本，分别用于现有交互、状态与选择控件 |
| Shimmer | 已采用 | 只用于运行中的 Agent 状态字；静止/减少动态效果时显示稳定文字 |
| ProgressRing | 已采用 | 多目标批次真实完成数；有明确服务端分子和分母 |
| TextRow | 沿用同一模式 | 审批目标与版本已用语义化 `dl/dt/dd` 呈现标签和值，不另复制通用原语 |
| EntityChip | 暂不采用 | 普通 Agent 文本没有可验证的实体 ID、类别或 monogram；将名字染成实体标签会制造结构化含义 |
| ValuePill | 暂不采用 | 当前回合无独立的类型化值对象；状态已有 StatusPill，路径/版本保持可读文本 |
| StreamText | 暂不采用 | 真实回复已经按服务端 delta 更新；对每次增长的整段文本重新播放会重置光标和阅读位置 |
| AgentScreen | 暂不采用 | 展示站的完整演示编排与 StoryIDE 现有工作区、服务端回合及候选 owner 不匹配 |
| ApprovalCard、ContextCards、DiffTable、TaskRows、ThinkingState、ToolChips | 已适配 | 按上表映射到审批、来源、候选差异、批次任务、真实执行事件；保留服务端授权与版本边界 |
| LoadingState | 已适配 | 只采用 Orbit 像素、Shimmer 和真实运行时长；不采用 Drive/Dots/Surfer 展示变体或视频 |
| PromptBar、SidebarNav | 已采用 | `components/ui/PromptBar.tsx`、`components/ui/SidebarNav.tsx` 已服务真实创作输入与会话导航 |
| SearchList、SelectionActions | 已适配 | 分别落入键盘可访问的 `ComposerAutocomplete` 和选段快捷动作；不复制演示任务或自动提交 |
| InsightCards | 部分采用 | 只采用当前报告的紧凑真实摘要；商业分析图表、轮播与 `liveline` 没有相应数据依据 |
| ChatComposer、StreamingText | 暂不采用 | 它们包含另一套对话界面、脚本回复、外部假来源和独立定时器；现有 Composer 与持久事件流已负责这些职责 |
| CodeBlock | 沿用现有能力 | Agent 回复经过统一的 Markdown 安全预览管线，可渲染代码围栏；不引入虚构文件名、语法着色或与正文编辑无关的 Diff 开关 |
| FilterTable、RecordsTable | 暂不采用 | 当前任务与审阅数据不是可任意筛选/编辑的 CRM 表格；继续使用按真实顺序和 owner 展示的任务/报告列表 |
| FineTuneCard | 暂不采用 | 上游是产品属性检查器，不对应 Agent 回合数据；模型连接配置已有独立设置流程 |
| Flowchart | 暂不采用 | 当前多目标批次按 ordinal 串行执行，没有分支、条件或节点拓扑可画 |
| RecommendationCard | 暂不采用 | Agent 候选没有置信度、排序方案或可直接接受的建议结构；仍须作者逐段审阅并显式采用 |
| GlideMenu | 暂不采用 | 现有项目切换和任务导航已有明确的选择状态；悬浮滑块不会增加产品能力 |
| site/*、app/*、Harness、图表与音效 | 不进入产品 | 属于营销页、图库、演示脚手架、外部服务或装饰效果，与本地 Agent 工作流无关 |

所有采用模式使用现有 StoryIDE design tokens，没有引入新运行时依赖。未引入 `liveline`、远程素材、演示数据或自动执行行为。
