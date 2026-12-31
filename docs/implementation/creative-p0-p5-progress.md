# 创作工作流 P0–P5 实施与验收

2026-12-31 · [设计方案](../superpowers/plans/2026-12-31-blueprint-creative-collaboration-plan.md)

## P0 样本与现状

- 首页仍为对话。未成形的构思走 story-brainstorm，现有出口仅以技能约定交给 story-plan。补上作者选段交接与回到蓝图审阅。
- 在空书的 BlueprintWorkspace 用例中，直接查找写作区失败。改造前的工作树要先点全书大纲，且另有全书蓝图入口。下方对照另取 Git 提交中的更早界面，该版本大纲仍为只读。
- tests/test_branch_sandbox_history.py 用临时作品《隔岸》的《晚饭》、原文原始字节、采用版本、已建图和过期版本验证隔离。初次运行两例失败，旧生成接口不识别 graph_ref，也没有独立助手的快照入口。
- 其余基线复用当前的旧稿和扩展字段、长目录、中文输入、无模型、本章确认与剧场视角隔离用例。测试用临时作品库，Python 启用 vaultguard。代码改动保留工作区现有文件与索引状态。

## P3/P4 数据层先行

- 新增按作品、章节和轮次取回、分页、标记与取消备选。剧情图区间核验版本、章节、连续选中路线，记录全书和前章来源。团队按请求编号仅保存有效结果。
- PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_branch_sandbox*.py，初次 HTTP 旧接口取不到 items，跨项目路径还暴露了旧异常参数错误。修复后 17 项通过，未触碰真实作品库。

## P1 先写一句

- 合并全书入口，文档、故事板、故事线和灵感使用原有全书结构。大纲段落与真实章节分列。章节先写走向，旧目标与章纲保留可读摘要。新增按作品恢复最近位置，未命中退回全书。相同文本才恢复插入点和滚动，切换不自动复选上次文字。
- 手稿保存、冲突、恢复与主动放弃见[原处审阅实录](creative-review-p2-progress.md)。先补测试复现空书没有输入区、失效章节和位置丢失。三个位置用例先失败，修复后 `npm --prefix frontend test -- OutlineDraft.test ChapterBlueprintFields.beats BlueprintWorkspace.test` 共 51 项通过。

## P2 对话和原处审阅

- 对话仍是主页。将 story-brainstorm 的讨论带到蓝图前，显示可编辑的原句。可以只记灵感，或交给 story-plan 拟定大纲和完整蓝图。请求先填到对话，明确发送后才生成。保留未发请求的冲突选择，按作用域、提案号定位。通用旧链接和版本管理继续可用。
- 已更新两份技能与路由文件。创建引导、路由和技能元数据聚焦回归通过 84 项。浏览器首轮复现焦点、重名按钮、草案跳错位置及后台自动命名影响请求计数。修正后对话选句、灵感、撤销、预填均跑通。独立模型桩只用于验证程序行为。
- [原处审阅实录](creative-review-p2-progress.md)记录精确提案查询、复制与采用、收起与驳回、草稿保护、历史复制的失败与复验。

## P3 在同一张图比较

- [剧情图实录](creative-plot-p3-progress.md)记录图上区间、预览、留备选、整条路线导入、同步为独立草稿及真实 ZIP 备份副本。手写两到三种可能时默认本地比较。图上与无图阅读复用相同的走向对照。
- 新增失败测试复现模型场景被截断、摘要被扩成场景、原文恰含指令措辞时被截断、同号异内容重放被误认作成功。摘要不再自动补场，过长和不完整场景判无效，拒绝同号异内容。调整原来假设摘要必有补场的一项断言。修复后 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_branch_sandbox*.py` 21 项通过。

## P4 主执笔与协作者

- [协作实录](creative-team-p4-progress.md)记录按需、仅主执笔、指定协作，明确点名优先，独立推演共享同版来源，按人核验材料权限与预算。暂停自动邀请同样适用于已有主动团队。普通问答保持原会话委派行为。
- 独立推演可从对话回到本轮对照。未完成的助手不能伪造成功，未知结果需先核实。智能体设置已拆为单独组件，通过既有代码体积上限。

## P5 关联入口与验收

- 剧场只带作者选中的公开发言，群聊按编号回到建议，文稿可以进入本章起草与审稿。隔离浏览器覆盖桌面、390 像素窄屏和旧版副本，详见[衔接实录](creative-review-p2-progress.md)。
- 初轮后端六组共 7,904 通过，17 跳过。另一个依赖已跟踪清单的发布用例在临时 Git 索引内通过。未改变真实索引。前端首轮全量发现旧的全书标题断言、组件体积限制及并发开发中的未完成测试。统一复验另记。

## 《晚饭》前后对照

两次都用 1366 × 840 的 Chromium 和独立空作品《隔岸》。旧界面取自提交 `d172c24` 的前端归档，使用本轮后端与相同的离线依赖。此对照只比较交互。两次均写入同样的《晚饭》《添饭》《早市》和一条灵感，检查实际输入值。

| 操作 | 改造前 | 改造后 |
| --- | --- | --- |
| 进入蓝图 | [全书蓝图与大纲各占一行](../images/creative-planning/before-start.png) | [全书大纲自动获得焦点](../images/creative-planning/after-start.png) |
| 找到能写的地方 | [大纲只汇总已采用的章节](../images/creative-planning/before-outline.png)，空书没有输入区 | 进入后直接打字，额外点击 0 次，必填规划字段 0 项 |
| 写入同一段 | 回全书蓝图，编辑，找到[整体结构](../images/creative-planning/before-dinner.png) | [文档中直接写一幕](../images/creative-planning/outline.png)，写完仍是零章 |
| 再做决定 | 章节汇总依赖已建章 | [整理片段](../images/creative-planning/board.png)，选择原句，确认后才[建立空章](../images/creative-planning/chapter-mobile-dark.png) |

默认生成无需选人，审阅无需转到版本管理，查看备选不会写入正式图。正式生成要发送请求，采用和正文写入各自需要作者确认。

## 14 组场景核验

| 场景 | 实际核对的结果 | 证据 |
| --- | --- | --- |
| 01 空书 | 输入焦点、原文空行与标记、刷新恢复、零建章 | creative-planning、editorDrafts |
| 02 大纲和灵感 | 故事板整组移动、撤销、故事线回到原句，灵感可带回 | [小屏故事板](../images/creative-planning/board-mobile-dark.png) · [故事线](../images/creative-planning/threads-mobile-dark.png) · [灵感](../images/creative-planning/inspiration.png) |
| 03 旧章和长篇 | 目录分页、重名定位、旧链接、只改走向时保留原章纲与扩展字段 | BlueprintWorkspace、ChapterBlueprintFields、writing-experience |
| 04 建章与恢复 | 取消不建章，重试核对原回执，过期和并发保留手稿 | blueprint-recovery、blueprint-chapter-actions、[恢复记录](creative-review-p2-progress.md) |
| 05 四种生成 | 全书、本章各有大纲与完整蓝图。只拟大纲时不采纳其他字段，预填不请求模型 | blueprint-workflow、[生成记录](creative-planning-progress.md) |
| 06 讨论与试写 | 只带选句，未发送时保留原稿。讨论、试写和引文中的指令不触发采用 | [对话选句](../images/creative-planning/dialog.png) · creative-collaboration、blueprint-branch-trial |
| 07 同页审阅 | 按提案号核对，继续改、收起、驳回、采用互相独立。旧版本复制成手稿 | CreativeReview、[审阅记录](creative-review-p2-progress.md) |
| 08 预览 | 从章节或剧情图查看其他走向，核对图版、确认、当前路线与正文未变 | [桌面对照](../images/creative-planning/plot-alternatives-1440.png) · [窄屏对照](../images/creative-planning/plot-alternatives-390.png) |
| 09 导入 | 多场方案按区间导入，保留原线与锁定内容，拒绝过期、超限和冲突重放 | test_story_plot_alternatives、test_branch_sandbox_history、[剧情图记录](creative-plot-p3-progress.md) |
| 10 默认分配 | 简单创作请求由主执笔处理。点名优先、缺员不替换。选项只生效一轮 | [默认输入框](../images/creative-planning/quiet-composer-390.png) · [展开协作](../images/creative-planning/team-options-390.png) |
| 11 预算与隔离 | 同版材料按权限检查，子任务只读。预算不足、失败、取消及未知结果各自保留状态 | test_agent_creative_team、child-runs、simulation-theater-isolation、[调度实录](creative-team-p4-progress.md) |
| 12 回到正文 | 看图、审稿、认可草稿分开。确认当前版本后才起草，确认目标文稿后才写入。整章替换只执行一次 | chapter-plot、[剧场选句](../images/creative-planning/stage-choice-390.png) |
| 13 离线和恢复 | 手写、模板、历史取回不依赖模型。验证 ZIP 副本引用、项目隔离与删除 | blueprint-provider-recovery、plot-alternatives、[副本验证](creative-plot-p3-progress.md) |
| 14 界面 | 390、768、1280、1440 像素，明暗主题，触屏、键盘、输入法组合事件，右栏与全屏。Esc 回焦，发送后恢复默认 | creative-team、agent-runtime、blueprint-layout、plot-alternatives |

## 复验结果

2026-12-31，使用项目 Python 3.12、Node 22 和 Chromium。以下统计合并了分组运行与失败项复验，不代表一次运行全部通过。按测试名称去重，浏览器用例与最终清单逐一比对。未对作者的真实作品库做测试。

| 检查 | 结论 |
| --- | --- |
| Python | 收集 7,971 项。工作树中 7,953 项通过，17 项跳过，1 项发布检查受 Git 跟踪状态影响。该项在包含新增文件的临时索引中另行通过 |
| 前端 | 281 个文件、3,071 项全量单元测试通过。类型检查、ESLint、生产构建通过。产物 368 个文件，无 source map 或引用 |
| 浏览器 | 410 项都有通过记录。初轮四组 396 通过、13 失败。逐项修复或隔离复验，再补跑新增的整章续写测试 |
| 性能 | 1,000 篇文稿，普通打开 P95 为 57.3 毫秒，十万字文稿 253 毫秒，输入反馈 9 毫秒。另测 1,000 条对话历史通过。沿用原阈值 |
| 文档 | 方案与本页的 11 处代码锚点通过。五份指南与记录共 51 处本地链接可解析，16 张截图均有引用。README 检查 11 项通过 |

**复验过程**

- Python 按收集清单分六组，使用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`。代码有并行改动时，旧进程的版本与就绪检查报错。另起进程复跑 test_code_freshness、test_harness_startup_readiness、test_backend_bootstrap、test_story_state 和 test_story_api，共 122 项通过。收集后增加的 3 项手写备选测试已随推演回归通过。vaultguard 未报告真实作品库访问。
- `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 检查 Docker 需要的文件是否已受 Git 跟踪。复验时 backend 和 frontend 下共有 51 个未跟踪文件，包括先前已存在的工作和本轮新增文件。默认索引下单独重跑仍失败。复制 Git 索引并将这些文件列入临时索引后复跑通过。没有改动真实索引，没有提交、推送或制作发行包。正式构建前需要确保应交付的新文件进入版本库。
- 前端运行 `npm --prefix frontend test`、`npm --prefix frontend run typecheck`、`npm --prefix frontend run lint`、`npm --prefix frontend run build`。浏览器运行 `npm --prefix frontend run test:browser`，各组使用独立端口和临时作品库。复验使用单独的构建副本，避免并行构建替换浏览器尚未加载的资源。
- 调整模型菜单位置、待批准状态提示和返回阅读操作。空库下资料与侧栏测试先准备已有作品，避免初始化弹窗截获点击。重跑首页、授权、侧栏、长篇写作、模型选择和审批交互。千篇文稿测试在并发时首先等目录超时，单独复验两项均通过。最终追加 `creative-team` 入口、`chapter-plot` 全组和 `creative-planning` 的核对。
- 运行 `.venv/bin/python scripts/docs_anchor_check.py docs/superpowers/plans/2026-12-31-blueprint-creative-collaboration-plan.md docs/implementation/creative-p0-p5-progress.md` 和 `git diff --check`。

**模型验证范围** 使用隔离作品、本地模板和回环模拟模型验证请求、结果、权限与写入流程。真实模型调用需要作者另行授权。本轮未运行真实供应商探测，也未评价模型的文学质量。
