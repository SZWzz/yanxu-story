# StoryIDE 前端第三方来源与许可声明

日期：2026-09-20（T04）。范围：`frontend/` 中来自本地组件库的源码、设计令牌与运行时依赖。
本文件是产品内第三方声明的权威副本；发布界面若需要面向作者的版本，从这里生成，不另写一份。

## 1. 来源与固定版本

| 来源 | 本地路径 | 固定 commit | 许可 | 引入方式 |
| --- | --- | --- | --- | --- |
| beautiful-ui | `/Volumes/etx/coding/beautiful-ui` | `ff0f74d62d8be9d89bcb735b3632e31a6ccf88dc` | MIT（Copyright (c) 2026 Shane Levine；全文见 [`beautiful-ui-MIT.txt`](beautiful-ui-MIT.txt)） | 少量原语源码复制并改写；Agent 工作流模式按真实数据契约适配 |
| react-bits | `/Volumes/etx/coding/react-bits` | `fcf6679d19cb012bc3ab0888bbae315ef2bd298c` | **MIT + Commons Clause License Condition v1.0**（上游 `LICENSE.md` 第 1 行，Copyright (c) 2026 David Haz） | 源码改写为一个受控组件 |

两个库在本机只作只读来源。StoryIDE 的运行与 CI 不依赖 `/Volumes/etx/coding/` 路径；所选源码已进入 StoryIDE 自身版本管理。

## 2. react-bits 的 Commons Clause 边界（不得写成纯 MIT）

原文（上游 react-bits `LICENSE.md` 第 15 行）：

> You may use this Software, including for any commercial purpose, **so long as you do not sell, sublicense, or redistribute the components themselves-whether alone, in a bundle, or as a ported version.**

授权范围（上游 react-bits `LICENSE.md` 第 5–8 行）明确允许为应用/网站/产品使用、复制、修改、合并、发布与分发，条件是保留版权与许可声明（第 10–11 行）。

对本项目的实际约束：

- ✅ 允许：把改写结果作为 StoryIDE 应用的一部分随产品分发（含商业用途）。
- ❌ 禁止：把 `PanelReveal`（或其任何改写、移植形态）单独发布为组件包、组件集合，或作为可独立复用的库对外提供 —— 条款点名包含 “a ported version”。
- 因此 StoryIDE **不得**把 `frontend/src/components/motion/` 拆成独立 npm 包，也不得建立面向他人的组件分发页。
- 本文件与源码头注释即为所要求的署名保留。

## 3. 逐项落点与本地适配点

### 3.1 beautiful-ui

| 引入物 | 来源 | StoryIDE 落点 | 适配点 |
| --- | --- | --- | --- |
| 设计令牌（`:root`/`.dark`/`@theme inline`） | `app/globals.css:7-166` | `frontend/src/design/globals.css` | 深色保持 class 驱动；字体栈改为本地中文可读栈，**不拉远程字体**（去掉 `next/font` 的 Inter/JetBrains Mono） |
| `cn` | `lib/utils.ts:1-7` | `frontend/src/lib/utils.ts` | 无 |
| Button / Switch / Chip / StatusPill / SegmentedControl | `components/atoms/*.tsx` | `frontend/src/components/ui/` | 见下“适配清单” |
| SidebarNav | `components/primitives/SidebarNav.tsx`（449 行） | `frontend/src/components/ui/SidebarNav.tsx` | 大幅裁剪，见下 |
| PromptBar | `components/primitives/PromptBar.tsx`（712 行） | `frontend/src/components/ui/PromptBar.tsx` | 重写为受控组件，见下 |
| Agent 工作流交互模式与状态原语 | `components/primitives/ThinkingState.tsx`、`LoadingState.tsx`、`ToolChips.tsx`、`TaskRows.tsx`、`ContextCards.tsx`、`DiffTable.tsx`、`ApprovalCard.tsx`、`InsightCards.tsx`、`SearchList.tsx`、`SelectionActions.tsx`、`components/atoms/ProgressRing.tsx`、`Shimmer.tsx` | `features/agent/Timeline.tsx`、`TaskContextPanel.tsx`、`TaskBatchItems.tsx`、`Composer.tsx`、`DraftCandidateReview.tsx`、`ChapterReviewReport.tsx`、`components/ui/ProgressRing.tsx`、`components/ui/ComposerAutocomplete.tsx` | 仅适配交互层级：状态字、Orbit 像素方块、真实事件运行时长、工具步骤、来源卡、段落差异、确认动作、批次环形进度、审稿摘要、搜索建议与选段快捷工作流；不展示虚构步骤、模型思维、原始参数或调用 ID。全部读取 StoryIDE 当前真实数据，沿用原服务端版本/授权/候选审阅规则 |
| GlideMenu | `components/primitives/GlideMenu.tsx` | **未引入** | SidebarNav 的 workspace 菜单在 StoryIDE 里是项目切换，属 T05/T18 设计，不复制 demo 菜单 |

**未复制为独立组件**：`AgentScreen`（其演示编排不对应 StoryIDE 的服务端回合/候选 owner）、`RecordsTable` / `FilterTable`（当前任务、批次和审阅数据不是 CRM 表格）、`Flowchart`（批次按序执行，没有分支拓扑）、`FineTuneCard`（模型设置已有独立流程）、`RecommendationCard`（候选没有置信度或排序语义，仍须逐段审阅）、`ChatComposer` / `StreamingText` / `StreamText`（会重放回复或引入图库脚本数据，现有 Composer 与持久 delta 流已负责输入和真实流式回复）、`InsightCards`（只采用紧凑真实摘要，不采用其商业分析图表/轮播）、`site/*`、`app/*`、`lib/registry.tsx`、Next.js 路由与 API、订阅/邮件收集、付费图标、`posthog-js`、`liveline`、`dialkit`、`@web-kits/audio`。`SearchList` 与 `SelectionActions` 的适用交互分别落在现有键盘可访问的 `ComposerAutocomplete` 与选段工作流按钮中，没有复制其 demo 任务数据或自动提交逻辑。完整清点见[beautiful-ui 适配台账](../implementation/beautiful-ui-adaptations.md)。

### 3.2 依赖变化（与主计划 §4 的偏离，必须显式记录）

| 上游依赖 | 决定 | 原因 |
| --- | --- | --- |
| `@central-icons-react/round-outlined-radius-2-stroke-2`（SidebarNav 用 12 个） | **不引入**，全部换成 `iconoir-react`（MIT） | 该图标集是**付费商业库**，其 `README.md:26-31` 说明安装期会校验 `CENTRAL_LICENSE_KEY`。主计划 §4 行 98 本身要求“替换写死 workspace、示例任务和付费图标” |
| `glimm`（PromptBar 的 WebGL sweep） | **不引入** | 原用法是选中付费模型时播放“升级彩虹扫光”（`PromptBar.tsx:277-302`、`:304-307`、`:129`），属装饰 + 诱导升级；主计划 §4 条 4/5 要求只用实际所需依赖 |
| `gsap` + `ScrollTrigger`（react-bits AnimatedContent） | **不引入** | 本处只需 180ms/6px 的开合位移，CSS transition 足够；`ScrollTrigger` 是页面滚动触发，与受控面板模型不符，且 GSAP 许可状态未在 react-bits 仓库内说明，不新增未核可依赖 |
| `shadow-plugin`（flornkm，globals.css 顶部 import） | **不引入** | 其作用是提供 `--shadow-xs…lg` 分层阴影；StoryIDE 直接把最终阴影值写进令牌，避免为一个视觉细节增加构建依赖 |
| `class-variance-authority` / `clsx` / `tailwind-merge` / `iconoir-react` / `tailwindcss` v4 / `@tailwindcss/vite` | **引入** | 均为 MIT，且是所引源码的实际必需项 |

主计划 §4 条 5 曾写“GSAP 的具体发布版在 P1 兼容性验证后写入 lockfile”。实际验证结论是**本版不需要 GSAP**；若后续动画需求扩大再单独评审。

> **2026-09-20 作者裁决**：上表三项决定（改用 `iconoir-react`、不引入 `glimm`、不引入 `gsap`/`ScrollTrigger`）**已获批准**，本文件 §3.2 即为最终口径，后续任务不得再按主计划 §4 的字面表述重新引入这三项依赖。

### 3.3 删除的 demo 行为（产品代码中不得出现，已由测试锁定）

`frontend/src/design/third-party.guard.test.ts` 对 `frontend/src` 逐文件扫描（剥离注释后匹配代码），禁止出现：`@central-icons-react`、`glimm`、`gsap`、`ScrollTrigger`、`use client`、`scoopdata.io`、`marketbasket.io`、`trends.google.com`、`AUTO_STEPS`、`celebrate(`、`DEFAULT_RECENTS`、`IconPopsicle`。该守卫自带一条“植入违规仍能被检出”的自测，防止剥离注释反而把守卫清空。

被删内容摘要：

- **SidebarNav**：`WORKSPACE` 常量、`NAV_ITEMS`（含 `count: "3/10"`）、`DEFAULT_RECENTS` 8 条假会话、`WorkspaceMenu` 里 New workspace/Invite/Sign out 的空操作、`footerLabel = "Upgrade"` 升级入口、`IconPopsicle2` 演示品牌图形。
- **PromptBar**：`BRANDS`（figma/slack/gmail）、`SOURCES`/`COMMANDS`/`MODELS`/`FILES`/`DICTATION` 常量、`AUTO_STEPS` 自动演示、`demo = true` 默认值、假 2200ms 语音转写、`send()` 只清空草稿不提交。
- **通用**：40 个文件带 `"use client"`（RSC 指令，Vite 下无意义），引入时全部去掉。

### 3.4 补齐的可用性（主计划 §4 条 1 要求“补键盘/禁用/错误状态”）

- `SegmentedControl`：上游只有 `role="tablist"` + 普通按钮，缺 `role="tab"`、`aria-selected`、`tabIndex` 管理与方向键。已补齐（该控件将承载 ask/auto/full 授权切换）。
- `Switch`：`label` 由可选改为必填，并补 `disabled` 与“开/关”文本态。
- `Button`：默认 `type="button"`，避免在表单内误触发提交。
- `SidebarNav`：折叠/展开原设计是两个按钮，折叠态下同名且其中一个不可聚焦；改为单个 `aria-expanded` 控件 + 两个叠放图标，保持单一焦点。
- `PanelReveal`：折叠时保留子树挂载并置 `inert`，满足“收起不等于关闭文档”。

## 4. 运行时第三方依赖

`frontend/package-lock.json` 是唯一锁定来源，记录实际解析版本与完整性哈希。T11 起，`npm ls --omit=dev --all` 的运行时闭包为 **218 个包**（“只有 react 两个运行时依赖”在 T04 之后不再成立，此处按实际闭包口径记录）。开发期依赖含 `tailwindcss`、`@tailwindcss/vite`、`class-variance-authority`、`clsx`、`tailwind-merge`、`iconoir-react`、`vitest`、`jsdom`、`@testing-library/*`、`@playwright/test`、`typescript`、`vite`、`@types/*`。

### 4.1 T03/T04 既有直接依赖

| 包 | 版本口径 | 许可 | 用途 |
| --- | --- | --- | --- |
| `react` / `react-dom` | `^19.3.0` | MIT | 视图运行时 |
| `zustand` | `^5.0.15` | MIT | 布局、任务投影、文档草稿与树状态 |
| `tailwindcss` / `@tailwindcss/vite` | `^4.3.3` | MIT | 设计令牌与样式 |
| `clsx` / `tailwind-merge` / `class-variance-authority` | `^2.1.1` / `^3.7.0` / `^0.7.1` | MIT | beautiful-ui 源码的实际必需项 |
| `iconoir-react` | `^7.12.1` | MIT | 图标（替代付费图标集，见 §3.2） |

### 4.2 T11 新增：编辑器与预览（全部精确锁定，`--save-exact`）

| 包 | 锁定版本 | 许可 | 落点 | 引入理由与边界 |
| --- | --- | --- | --- | --- |
| `@codemirror/state` | 6.7.5 | MIT（`LICENSE:1` “MIT License”） | `components/editor/MarkdownEditor.tsx` | 唯一编辑器状态；文档级 `EditorState` 缓存承载“切换不丢撤销历史” |
| `@codemirror/view` | 6.43.12 | MIT | 同上 | 只创建一个 `EditorView`，切文档走 `setState`（主计划 §8：不重建 CodeMirror） |
| `@codemirror/commands` | 6.11.1 | MIT | 同上 | `history()`/`historyKeymap`/`defaultKeymap`/`indentWithTab` |
| `@codemirror/language` | 6.12.4 | MIT | 同上 | 语法高亮与 Markdown 语言支持所需 |
| `@codemirror/search` | 6.7.2 | MIT | 同上 | 主计划 §5 要求查找替换（`Mod-f` 打开面板） |
| `@codemirror/lang-markdown` | 6.5.2 | MIT | 同上 | Markdown 语法；**不含**列表续行，故 `listContinuation.ts` 自带 Enter/Tab 规则 |
| `@lezer/markdown` | 1.7.2 | MIT | 间接（`lang-markdown` 依赖，此处显式锁定） | 解析器 |
| `@lezer/highlight` | 1.2.3 | MIT | 同上 | `defaultHighlightStyle` 需要它；因被产品代码直接依赖而显式声明，不依赖提升 |
| `marked` | 16.4.2 | MIT（`LICENSE.md` 含 MarkedJS/Christopher Jeffrey 两份版权，MIT 条款） | `domain/preview.ts` | Markdown → HTML；只做解析，不做净化 |
| `dompurify` | 3.4.15 | **MPL-2.0 OR Apache-2.0 双许可**（`package.json:license`；随包 `LICENSE` 文件是 Apache-2.0 全文） | `domain/preview.ts` | 预览边界：净化后的 HTML 才允许进入 DOM |

- 选择 `dompurify` 而不是自写白名单：预览要给作者看真实文档，净化器是被审计过的那一层；自写规则会是第二套“看起来安全”的实现。
- 未引入：`@codemirror/autocomplete`（虽已作为传递依赖被解析，但产品代码不引用）、任何 Mermaid/图表渲染、任何远程字体或 CDN 资源。
- **离线约束复核**：预览对远程图片直接屏蔽（`data-preview-reason="image:remote"`），图片只能走 `/api/media/...` 的项目内路径；`frontend/src/design/third-party.guard.test.ts` 机械禁止远程字体/脚本/样式 URL，并把 `dangerouslySetInnerHTML` 限定在 `components/editor/MarkdownPreview.tsx` 一处。
- `npm audit --omit=dev` 在 T11 结束时为 **0 漏洞**。全量 `npm audit` 有 2 个 moderate，均在测试工具链：`@vitest/mocker`（经 `vitest` 传递，GHSA-82fw-gwwq-j7x9，影响范围 2.1.0–4.1.10）。
  官方修复要求升到 `vitest@5`，属破坏性主版本变更且不改运行时，故本版**不**顺手升级；该包只在开发机与 CI 的 `vitest run` 里执行，不进入 `frontend/dist`，也不由后端承载。T20 收口时若仍需要处理，作为独立决策记录。

**离线约束**：产品运行时不请求远程字体、CDN 或统计端点。`scripts/vendor_assets.py` + `scripts/vendor_lock.json` 仍是后续需要浏览器库（如 Mermaid）时的唯一入口，不直接引 CDN。

## 5. 上游已知缺陷（非本次引入，记录以免被当作 StoryIDE 的行为）

beautiful-ui 的 `app/globals.css:432/433/440/441/447` 引用 `--sidebar-copy-duration`、`--sidebar-easing`、`--sidebar-copy-offset`，但**全仓库没有定义这三个变量**，其侧栏折叠过渡与文字位移在库内实际失效。StoryIDE 在 `frontend/src/design/globals.css` 中显式定义了它们（180ms / 6px / `cubic-bezier(0.23,1,0.32,1)`）。

## 6. 产品内展示义务

主计划 §4 条 6 要求在产品第三方声明中列出。落点：`features/settings/` 的“第三方”入口（T18 交付设置面时接入），内容以本文件为准生成；不得把 react-bits 标为纯 MIT。
