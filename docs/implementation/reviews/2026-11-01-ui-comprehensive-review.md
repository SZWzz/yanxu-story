# Yanxu Story 全面 UI 评审（2026-11-01）

## 结论

当前界面有明确的写作产品方向：单一任务工作区、按需文稿区、资料与蓝图、作者确认。建议保留现有视觉体系，先修交互和布局。**本轮发现 10 项：P0 0、P1 5、P2 5、P3 0；当前不能通过 UI 验收。** 最先处理资料未保存输入丢失，其次处理首页、文稿、设置、事实登记的布局可达性。

本报告是当前脏工作树的实测，不代表某次 DeepSeek 提交独有的回归。没有修改生产源码，也没有启动真实付费模型或作者 MCP 服务。使用 impeccable 的 audit 工作流；评分是本次覆盖范围内的工程判断，不是 WCAG 合规认证。

## 覆盖与证据

- 重新构建当前 `frontend/src`，由唯一 `backend.main:app` 提供构建后的页面。
- 独立临时 vault、Provider/MCP 配置和端口；测试人物「沈遥」、章节「第一章 雨夜来客」以及测试会话均属于临时项目。作者真实资料库、密钥和服务未用于本轮。
- 人工浏览：1440×1000、700×900、390×844；浅色、深色；首页、任务空态、slash 菜单、离线失败、文稿编辑、资料列表/详情/编辑/创建、事实面、设置、图谱、蓝图、交付、项目切换。
- 定向浏览器测试补充：1600px、长文件名、键盘文件树、主题继承与刷新、对比度、减弱动效、等效缩放、草稿存活、记忆采用。
- 截图位于 [本轮证据目录](../evidence/ui-review-2026-11-01/)，尺寸与测试汇总见 [observations.json](../evidence/ui-review-2026-11-01/observations.json)。截图中的重复任务和长文件名来自测试夹具。
- 尚未覆盖：真实模型的长时间流式交互、原生 Electron 系统窗口/安装流程、Safari/Firefox、屏幕阅读器逐页验收、真实触屏软键盘、全量功能浏览器门禁。当前没有可用真实 Provider，未将离线失败当作模型能力验收。

## 评分与视觉判断

**反模式判断：通过。** 整体不呈现明显的模板化 AI 页面；灰阶底色、蓝色操作色与品牌图形有一致性。无需全面换皮。

| 维度 | 分数 / 4 | 依据 |
| --- | --- | --- |
| 可访问性 | 2 | 部分键盘、语义与对比度测试通过；裁切使主要动作不可达，触控入口偏小 |
| 性能 | 3 | 已有按功能懒加载；构建成功；长流式会话与设备帧率尚未实测 |
| 响应式 | 1 | 首页、文稿、表单、外观设置均有实测问题 |
| 主题与样式 | 3 | 浅深色及系统主题有效，但按钮 CSS 依赖访问顺序 |
| 反模式 | 3 | 整体克制；首页品牌/活动区占比与设置技术文案仍需收敛 |
| **合计** | **12 / 20** | **可用基础存在，仍需较大修复** |

扫描器输出 8 条：6 条侧边强调线、1 条渐变文字、1 条 height 动画。人工复核后没有将其直接算作 8 个 UI 缺陷：侧边线主要表示选中状态；渐变用于运行中的「思考」状态，不是装饰性标题；height 动画用于思考轨迹线。后者可以后续测量优化，未取得掉帧证据前不列为严重性能问题。

## P1：发布前修复

### UI-01：离开资料工作面会静默丢失未保存输入

- **类别 / 位置：** 交互与数据保护；`frontend/src/shell/ProjectShell.tsx#activateWorkspace`、`frontend/src/features/story/material-editing/materialEditCoordinator.ts#useMaterialEditSection`、`frontend/src/features/story/EntityDetailPanel.tsx#EntityDetailPanel`。
- **复现：** 打开沈遥 → 编辑资料 → 修改简介但不保存 → 点击左栏图谱 → 返回故事资料 → 打开沈遥重新编辑。
- **实测：** 连续两次均无离开确认；简介恢复为服务端旧值。输入「UI评审未保存草稿：这段不能默默丢失。」没有保存为可恢复草稿。
- **原因：** 主工作面切换直接卸载资料面，未进入现有离开协调器；编辑区卸载时只清理 active/dirty 登记，不能代替保存草稿。
- **影响：** 作者写出的内容丢失；这是本轮最高优先级。
- **建议：** 在工作面导航、任务选择等会卸载资料面的路径统一接入离开保护，复用现有「保存并离开 / 保留草稿并离开 / 放弃修改 / 取消」。保存失败或结果未知时不得继续离开；设置等不会卸载的路径也要按实际生命周期核对。
- **验收：** 从名称/简介、档案、扩展属性等实际编辑区分别进入图谱、蓝图、首页和其他任务；四个选择均有独立浏览器断言，验证返回/刷新后的正文值。不要只测资料内部切换。
- **证据：** [修改前离开截图](../evidence/ui-review-2026-11-01/24-dirty-material-before.png)、[返回后的编辑值](../evidence/ui-review-2026-11-01/23-dirty-material-return.png)。
- **建议工作流：** `$impeccable harden`。

### UI-02：390px 首页被内容最小宽度撑开，发送与模型设置在屏幕外

- **类别 / 位置：** 响应式、可访问性；`frontend/src/shell/AgentWorkspace.tsx#AgentWorkspace` 的无会话 grid、`frontend/src/features/agent/ChapterActivityHeatmap.tsx#ChapterActivityHeatmap`。
- **实测：** 首页容器宽 306px，隐式 grid 列宽 614px，scrollWidth 630px；输入框宽 594px，右沿 676px；发送按钮位于 x622–672，模型设置位于 x515–614。刷新后仍复现。
- **影响：** 首次进入时品牌、标题、输入及主要动作均被裁切，作者无法在正常视野内开始任务。页面根节点 scrollWidth 仍为 390，因此「无页面级横溢」测试可以通过而漏掉此问题。
- **建议：** 限制 grid 列的最小宽度与 grid item 的 min-width；将热力图等宽内容的横向滚动限制在自身区域。先定位实际撑宽来源，再修布局约束，不要靠外层 overflow-hidden 掩盖。
- **验收：** 390/640/700px 的首页，逐项检查 textarea、发送、模型入口、工作流卡片的矩形位于可视容器内；活动区出现与加载完成后都检查。局部热力图滚动不得带走整个输入区。
- **标准：** 涉及 WCAG 1.4.10 重排能力，需修复后复测。
- **证据：** [首页窄屏](../evidence/ui-review-2026-11-01/11-home-mobile.png)。
- **建议工作流：** `$impeccable adapt`。

### UI-03：从全屏文稿打开设置，设置被文稿遮住

- **类别 / 位置：** 导航、响应式；`frontend/src/shell/ProjectShell.tsx#openSettings`。
- **复现：** 左栏文稿 → 左栏设置，等待加载完成。
- **实测：** 设置状态已打开，DOM 中有设置分组、模型表单，但文稿仍占据可见主区；1440px 时设置区域仅剩宽 40px。手动点击「收起文稿工作区」后设置才显示。
- **影响：** 导航看似无响应，焦点可能落在看不见的设置内容中；尤其妨碍从写作中配置模型。
- **建议：** 打开设置时让设置成为可见工作面，正确处理 maximized/single-pane；保留文稿草稿及布局偏好，关闭设置后的恢复行为要一致。可复用其他主工作面已有的可见性切换规则。
- **验收：** 文稿最大化、分栏及窄屏三种状态进入设置，设置标题/返回入口及首个字段可见、可点击、可键盘访问；返回不丢文稿。
- **证据：** [设置已选中但仍显示文稿](../evidence/ui-review-2026-11-01/07-settings-document-overlap.png)。
- **建议工作流：** `$impeccable harden`。

### UI-04：事实登记表单在桌面和手机都横向溢出

- **类别 / 位置：** 响应式、可访问性；`frontend/src/features/story/StoryPanel.tsx#StoryPanel` 的事实登记 footer。
- **实测：** 桌面事实区 clientWidth 1380、scrollWidth 1421；登记按钮右沿 1473px，超过 1440px 视口。390px 时区域 clientWidth 330、scrollWidth 379，按钮右沿 431px；截图中只剩主体选择可见，其他字段和动作挤到右侧。
- **影响：** 即便宽屏，也难以完成正常事实录入。定向 accessibility 测试同样在 1600px 报出 41px 溢出。
- **建议：** 将主体、谓语、对象、提交改为有明确列宽约束的可换行布局；窄容器纵向排列，避免所有字段都依赖 w-full 却挤在一条 flex 行里。同时核对关系和故事线的同型 footer，未复现的面不直接判错。
- **验收：** 390/700/1440/1600px 录入并提交一个临时事实；字段与提交均在容器内，长名称也不溢出。
- **证据：** [窄屏事实](../evidence/ui-review-2026-11-01/10-facts-mobile.png)、[桌面事实](../evidence/ui-review-2026-11-01/21-facts-desktop.png)。
- **建议工作流：** `$impeccable adapt`。

### UI-05：手机文稿默认文件树挤占正文，编辑宽度仅 78px

- **类别 / 位置：** 响应式、编辑体验；`frontend/src/shell/DocumentDock.tsx#DocumentDock`。
- **实测：** 390px、文稿树展开时 `.cm-content` 宽 78px；手动收起树后增至 270px。工具栏标题「文稿」也折成两行。默认树与正文并排不适合这个容器宽度。
- **影响：** 作者进入文稿后只能逐字断行阅读，必须先识别图标并收起树才能写作。
- **建议：** 小容器默认正文优先；文件树改为按需抽屉/覆盖选择器或选中文件后自动收起。工具栏保留主要动作，把章节辅助动作收进菜单，使用容器宽度决定布局。
- **验收：** 390px 打开文件，正文默认至少具有与收起树相近的可用宽度；文件选择、保存、预览、返回均可触达。独立测试首次打开与已保存布局恢复。
- **证据：** [窄屏文稿](../evidence/ui-review-2026-11-01/13-documents-mobile.png)、[实际正文编辑](../evidence/ui-review-2026-11-01/25-editor-mobile.png)。
- **建议工作流：** `$impeccable adapt`。

## P2：下一轮完成

### UI-06：HeroUI 按钮样式依赖访问顺序

- **位置 / 类别：** 主题与组件一致性；`frontend/src/shell/DocumentDock.tsx#DocumentDock`、`frontend/src/design/globals.css`、`frontend/src/features/story/material-editing/material-leave-dialog.css`。
- **实测：** 刷新后直接进文稿，保存按钮是 32×24px、padding 0，工具栏的预览/保存/返回/收起像连续普通文字；访问资料模块后再进文稿，同一按钮成为 52×32px、水平 padding 12px。
- **代码证据：** 全局只引入 HeroUI base/theme；文稿使用 HeroButton，却借由另一个懒加载模块的 `button.css` 获得样式。
- **建议与验收：** 让组件依赖的 CSS 随组件或公共入口确定加载；验证冷启动直达、刷新恢复、从任意工作面进入的按钮矩形与样式一致。不要仅靠「先访问故事资料」使截图变好看。建议 `$impeccable harden`。
- **截图：** [冷启动文稿](../evidence/ui-review-2026-11-01/06-document-cold.png)。

### UI-07：窄屏外观设置的主题/布局选项被裁切

- **位置 / 类别：** 响应式；`frontend/src/features/settings/SettingsPage.tsx#AppearanceGroup`。
- **实测：** 390px 下主题行仍维持固定标签宽度与横排分段控件；「跟随系统」右侧被裁，写作区左右选项及解释也越过卡片边界。
- **建议与验收：** 窄容器标签在上、控件在下，保证所有分段项可见；通过真实点击选择浅色、深色、跟随系统，再刷新验证。不能只向 localStorage 写值证明设置控件可用。建议 `$impeccable adapt`。
- **截图：** [外观设置窄屏](../evidence/ui-review-2026-11-01/12-settings-mobile.png)。

### UI-08：未配置模型时失败恢复缺少就近的有效下一步

- **位置 / 类别：** 产品引导、错误恢复；`frontend/src/features/agent/Timeline.tsx#TurnRow`、`frontend/src/features/agent/Composer.tsx#Composer`。
- **实测：** offline 且未配置模型时允许发送，产生 provider_unavailable；错误卡主动作只有「重试」，相同配置下无法解决。模型设置入口在输入框底部，错误信息直接展示诊断枚举。
- **建议与验收：** 错误卡按可恢复原因提供「配置模型」并保留请求；连通性故障才突出重试。保留诊断信息但放在展开项。首次进入可提供清晰的「配置模型 / 先手动写作」路径。不要笼统禁止一切离线工作。建议 `$impeccable onboard` / `$impeccable clarify`。
- **截图：** [离线失败](../evidence/ui-review-2026-11-01/20-offline-error-mobile.png)。

### UI-09：手机常用入口的触控区域偏小

- **位置 / 类别：** 可访问性、触控体验；`frontend/src/components/ui/SidebarNav.tsx#SidebarNav`、`frontend/src/features/story/StoryPanel.tsx#StoryPanel`。
- **实测：** 常驻图标侧栏按钮 28×28px，资料面切换按钮 20×20px，资料工具栏多数 32px 高。
- **影响：** 高频切面和图标操作容易误点；折叠栏仅有图标，触屏无法依赖 hover 提示学习。
- **建议与验收：** 粗指针下提供约 44px 的可点击区域，保持小图标本体即可；给关键图标提供可发现的文字/菜单。44px 是本轮触控体验目标，**不是声称所有小于 44px 都违反 WCAG AA**；是否满足 WCAG 2.5.8 的 24px 或间距例外应另行逐项量测。建议 `$impeccable adapt`。

### UI-10：作者界面混入内部实现文案

- **位置 / 类别：** 信息架构、文案；`frontend/src/features/settings/SettingsPage.tsx#SettingsPage` 与 `frontend/src/features/graph/StoryGraphWorkspace.tsx#StoryGraphWorkspace`。
- **实测：** 外观设置显示「对应 `state/layout.ts` 的 dockSide」；MCP 设置解释「唯一工具网关」「用户级事实」；图谱常驻说明「节点上限 100 · 边上限 200 只在焦点图生效；全量图不分页」。
- **建议与验收：** 外观直接解释作者能看到的布局与保存范围；MCP 先说明能接哪些外部能力、保存与发现分别会发生什么；图谱限制在确实影响当前视图时给出。技术信息放入帮助/高级诊断，不删权限和未知结果说明。建议 `$impeccable clarify`。
- **截图：** [深色外观设置](../evidence/ui-review-2026-11-01/08-settings-dark.png)、[图谱窄屏](../evidence/ui-review-2026-11-01/14-graph-mobile.png)。

## Harness 0.5.0a1 的 UI 产品缺口

这是升级范围里的**尚未实现能力**，与上述已有 UI 缺陷分开记录。前端现有「多目标任务」是任务/批次界面；蓝图是故事规划；两者不能代替 H50 Execution Plan 的审阅与控制。

代码核对未发现前端对 `/api/projects/{project_id}/agent/plans` 的接入或 Plan 的 revision / definition_digest / approval / replan 组件。后端已经有 `backend/agent_plan_service.py#AgentPlanService` 和 `backend/http/routers/agent_plans.py`，不意味着作者已能在产品里使用。

后续应在现有任务时间线内提供：计划目标与步骤、依赖与验收条件、资源预算、当前版本、待审批/执行中/暂停/拒绝/失败/结果未知、批准/拒绝/暂停/恢复/取消/重规划，以及需要重审的版本变更。**计划批准与具体写入/工具批准必须有清晰区别**；禁止一个「批准」按钮产生超出其预览范围的授权。

先在后端预算和执行链通过既定验收后接入 UI；用本地受控服务验证过期版本、双击、刷新重放、跨项目切换、取消与未知结果。未完成前继续标记为未开放，不把普通执行日志包装成可用的计划控制功能。

## 现有优点与需要保持的约束

1. 保留统一灰阶与主题令牌。浅深色正文对比度及分档采样通过；系统主题变更、已存偏好和刷新恢复均有通过的浏览器检查。此结论只覆盖采样点，不等同于整站 AA 认证。
2. 项目切换弹层连续 Tab 10 次都留在弹层内；Escape 关闭后焦点回到「切换项目」。文件树键盘与菜单焦点回归测试通过。
3. 390px 的图谱和蓝图主体能阅读、工具条有重排；交付先列出未完成章节并提供就近入口，是良好的失败恢复结构。
4. 运行不可用状态显示真实失败，没有伪造模型成功。离线人工编辑已实测自动保存到临时 Markdown 文件，说明手写不依赖模型的主线可以保留。
5. 设置、编辑器、资料、图谱等使用懒加载。不要为修 CSS 依赖而把所有业务模块提前加载。
6. 资料变更候选仍需作者采用；相关记忆候选浏览器检查通过。修 UI 时继续保留这些边界。

## 自动化验证与结果解释

| 检查 | 结果 | 解释 |
| --- | --- | --- |
| `npm --prefix frontend run build` | 通过 | 含 TypeScript、Vite 与 dist 源码摘要；3834 modules，Vite 3.54s |
| `npm --prefix frontend test -- --reporter=json --outputFile=<临时目录>/vitest.json` | 1719 passed / 22 failed | 共 1741 用例，失败分布 9 个测试文件；不能标绿 |
| 定向 Playwright：7 个 spec | 25 passed / 5 failed | max-failures=5，runner 另报告一个停止错误；不是全量浏览器验收 |
| impeccable detector | 8 条待复核提示 | exit 2 表示发现模式；人工复核见前文 |

本轮 Playwright 使用临时配置，将 accessibility、theme、layout、narrow-faces、reading-column、contrast-tiers、settings-memory 指向本轮临时后端；命令：`node frontend/node_modules/@playwright/test/cli.js test --config <临时目录>/pwconfig.mjs --max-failures=5`。配置摘要随 observations 保存。

**浏览器 5 项失败的归类：**

- 事实面 41px 溢出：真实缺陷，已人工复现（UI-04）。
- 「上传文档」定位失败：当前入口已收进加号动作，测试仍找直接按钮；不可据此断言导入功能坏了，应按真实入口补测。
- 窄屏选中任务后宽度 126px：失败采样发生在侧栏收起动画期间；人工等待稳定后正文宽 330px，700px 时宽 640px。先修同步/等待断言，再判断是否有持久几何问题。
- 首页输入框不贴底：当前首页已是品牌、输入、起步卡片、活动区的布局，旧断言仍要求空态与任务态都贴底。需要产品约定与测试同步，不能单凭此判为缺陷；但本轮独立复现的首页横向裁切仍须修。
- 设置里找不到「跟随系统」：测试从设置默认分组找外观选项，没有先进入外观；人工进入后可以选择，键盘方向键也切换成功。窄屏裁切则另见 UI-07。

**Vitest 失败文件：** `App.test.tsx` 3、`numeric-guard.test.ts` 1、`scale-guard.test.ts` 3、`token-guard.test.ts` 1、`services/agent.test.ts` 1、`ProjectShell.test.tsx` 1、`Composer.test.tsx` 5、`Timeline.test.tsx` 6、`StoryMaterialWorkflowPanel.test.tsx` 1。包含过时定位/锚点、设计令牌偏移、API 合同期望与候选内容断言；未做同源干净基线比较，不将它们一概归为既有失败或本轮回归。

产物体积：入口 CSS 105.50kB（gzip 16.45）；React chunk 221.88/69.05kB；task-shared 324.59/94.86kB；default-task 263.49/76.56kB；StoryPanel 361.96/97.88kB；MarkdownEditor 487.79/170.08kB。业务 chunk 已拆分；这些数字不足以单独证明设备性能，需要长会话与冷启动实测后再定优化目标。

## 给 DeepSeek 的实施顺序

1. **保护输入（UI-01）**：先写失败浏览器测试，覆盖离开资料工作面，而不只覆盖资料内部切换；再接统一离开保护。
2. **修可达性（UI-02～05、07）**：首页 grid、文稿树、设置工作面、事实表单、外观控件。每一项都检查内部内容矩形，禁止只断言根页面无横溢。
3. **统一组件与恢复（UI-06、08～10）**：确定 CSS 所有权、可用的模型配置入口、触控范围和作者文案。
4. **同步门禁**：先区分产品约定变更、定位过时与真实行为错误，不能靠删除断言或放宽到看不见问题来变绿。完成后运行 typecheck、单测、build、受影响浏览器测试，再跑完整浏览器门禁。
5. **再接 H50 Plan UI**：沿用既定后端验收与授权约束，不新增第二工作台。
6. **最后视觉整理**：缩减首页品牌占位，调整资料详情的信息密度、动作层级与留白；保留现有品牌和阅读体验。该项是体验建议，未另计成缺陷。

对应工作流按顺序可用 `$impeccable harden` → `$impeccable adapt` → `$impeccable clarify` / `$impeccable onboard` → `$impeccable audit` → `$impeccable polish`。这些是后续实施建议，本轮没有执行修复。

文档自检：本报告 `docs_anchor_check.py` **17 / 17 OK**；本轮相关路径 `git diff --check` 通过。审查用临时后端已正常停止。
