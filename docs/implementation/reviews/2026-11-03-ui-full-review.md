# 2026-11-03 全前端 UI / 作者流程评审

本轮结论：基础视觉和故事资料的可用性已有明显改善，但尚不宜宣称“全前端优化完成”。发现 **4 项 P1、8 项 P2**，其中计划启用和人工写作后的交付属于流程缺口，不能靠调整颜色、间距解决。建议保留现有视觉系统，先闭合作者流程，再修响应布局，最后统一文案与设计令牌。

本轮是评审，未修改生产功能、测试断言、依赖或 Git index。重新构建了前端，运行了完整前端单元和浏览器测试；测试按自身逻辑更新的截图属于测试产物，不作为本轮功能修改。保留工作树全部既有变更。

## 1. 范围与方法

- 当前 `frontend/src` → 新构建的 `frontend/dist`，单一 `backend.main:app`。构建摘要中的 388 个文件在评审末再次比对，无字节变化。
- Chromium，1440×1000、700px、390×844；浅色和深色；鼠标、键盘、可访问名称、控件实际边界与命中点。
- 手工检查：首页、任务侧栏、输入区与模型不可用状态、引用/视角弹层、文稿、故事资料、图谱、全书/章节蓝图、计划候选/审阅、交付、全部七组设置、项目选择与创建表单。
- 独立临时 vault、插件目录和凭据配置，8772 端口；测试故事是沈遥、林渡与旧港灯塔。创建/编辑/保存/导出只发生在这份临时数据中。没有修改真实作者项目，没有调用真实 Provider 或作者 MCP。
- 手工确认交付成功分支时，**通过临时夹具 API** 将五章设为 completed 后生成 Markdown，下载返回 200、4492 字节。这个夹具不能证明 UI 已提供章节完成入口。
- 手工确认计划卡时，先真实点击启用并复现失败，再**通过临时夹具的创建候选 API** 完成项目 opt-in；没有批准或执行该候选。成功计划执行、审批与恢复的补充证据来自本机 stub Provider 的浏览器测试，不代表真实模型质量验收。

截图与机器可读记录见 [证据目录](../evidence/ui-review-2026-11-03/README.md)。

## 2. 优先修复的 P1

### UI26-01 设置分组切换静默丢失未保存输入

**复现**：设置 → 项目，修改“项目名字”而不保存 → 外观 → 项目。没有保存/放弃提示，输入恢复为 `Untitled Story`。独立重复项目简介，未保存的句子恢复为空串。

**原因位置**：`frontend/src/features/settings/SettingsPage.tsx#SettingsPage` 条件创建 `groupContent`，切分组直接 `setGroup`；`#ProjectGroup` 的编辑值只在局部 state。已有 dirty 上报用于其他导航保护，未阻止分组卸载。不能因为切项目有保护，就认为切分组也有保护。

**影响**：作者编辑项目信息时实际丢失输入；同类分组表单需一起盘点，不能据两字段复现直接宣称所有分组均已验证。

**验收**：项目名、简介，以及模型/检索/Agent 配置的未保存输入，经过分组切换和返回工作区后仍保留，或明确出现保存/放弃/取消；取消必须留在原表单。覆盖桌面导航与窄屏下拉两种入口，不把密钥草稿写入项目库。

证据：[切换前](../evidence/ui-review-2026-11-03/ui-full-settings-dirty-before.png)、[切换后](../evidence/ui-review-2026-11-03/ui-full-settings-dirty-after.png)。

### UI26-02 手机文稿工具栏裁掉章节操作和收起入口

**复现**：打开真实注册的章节正文，390px 下工具栏外框右边界 370px，但操作组宽 506px、右边界 675px；“本章蓝图”部分越界，“讨论本章”“审阅”“收起”位于屏幕外。操作组 clientWidth 与 scrollWidth 都是 506，设置了 overflow-x-auto 也没有形成可用的内部滚动。

**位置**：`frontend/src/shell/DocumentDock.tsx#DocumentDock`，工具栏操作组同时使用 `min-w-0 shrink-0 overflow-x-auto`，外层又隐藏溢出。

**验收**：390px、700px、窄并排容器下，保存、返回/收起可直接触达；章节次要动作可以进“更多”。逐个验证按钮边界和点击命中，不只检查页面 scrollWidth。长标题与“审阅已保存正文（不含未保存修改）”也需覆盖。

证据：[手机正文](../evidence/ui-review-2026-11-03/ui-full-doc-mobile.png)。正文阅读区本轮测得 270px，旧的正文过窄问题已改善，剩余问题是工具栏。

### UI26-03 “启用执行计划”对已有控制 schema 的未启用项目返回 409

**复现条件**：部署 `AGENT_PLANS_ENABLED=1`；能力 GET 为 `config_enabled=true, control_schema_version=1, available=false, reason=project_not_enabled`。点击页面“启用执行计划”，POST `/api/projects/default/agent/plans/enable` 返回 409，提示仍是“这个项目还没有显式开启执行计划能力”。重复调用同一端点得到相同结果。

**位置**：`backend/http/routers/agent_plans.py#enable_plan_capability` 的前置允许集合只包含 schema_missing、database_missing 和空原因，遗漏 project_not_enabled；同文件 `#_control` 已允许该原因。前端 `frontend/src/features/agent/plan/PlanPanel.tsx#PlanPanel` 在此状态提供启用按钮，作者实际无法完成这一动作。

**验收**：缺库、缺 schema、已有 schema/尚未 opt-in 三种入口都能显式启用；已经启用后再次调用幂等成功；部署关闭、未知 schema 继续拒绝；能力 GET 保持只读。浏览器应从作者已有普通会话进入并点击按钮，不能只用“会话创建前先 API 启用”的 fixture 代替此路径。

证据：[按钮与失败状态](../evidence/ui-review-2026-11-03/ui-full-plan-enable-failed-mobile.png)、[能力与响应](../evidence/ui-review-2026-11-03/observations.json)。

### UI26-04 人工写作保存后，交付要求“已完成”却没有对应的作者操作

**复现**：已注册章节状态 planned；从文稿实际修改正文并点击保存，服务端正文含新增句子、界面显示已保存，但章节仍 planned。交付预检随后显示“有章节还没标成已完成”，仅提供打开正文/蓝图。章节蓝图编辑器、章节更多菜单与文稿工具栏均未提供手动确认章节完成的入口；采用蓝图也明确不改变章节状态。

**位置**：`frontend/src/features/delivery/DeliveryPanel.tsx#DeliveryPanel` 的问题行；`frontend/src/features/blueprint/BlueprintChapterActions.tsx#BlueprintChapterActions`；`frontend/src/features/blueprint/BlueprintEditor.tsx` 的采用提示；`backend/story_narrative.py#preview_delivery` 强制检查 completed。

**影响边界**：手工作者无法沿“写完 → 保存 → 交付预检修正”在这些 UI 中完成闭环。Agent 采用正文可能推进状态、文稿树另有导出全部，都不能替代交付页承诺的修正流程。这里没有声称所有导出方式均不可用。

**验收**：提供作者显式“确认本章完成/恢复写作”入口，绑定当前保存版本并遵循项目隔离、冲突和未知结果处理；成功后重新预检可通过。不应为了通过预检，把每次自动保存都当作章节完成，也不应要求调用模型才能结束手工写作。

证据：[手工保存后的交付阻断](../evidence/ui-review-2026-11-03/ui-full-delivery-manual-block.png)。

## 3. P2：响应布局、审阅清晰度和可读性

| ID | 当前问题与实测 | 位置 / 修正与验收 |
|---|---|---|
| UI26-05 | 390px 交付问题行中的章节说明只剩 **31px** 宽，高 **175.5px**，中文逐字换行；两枚操作占 205px。700px 正常。 | `frontend/src/features/delivery/DeliveryPanel.tsx#DeliveryPanel` 的问题 li。窄容器把章节说明与操作分行，长标题可完整阅读。[截图](../evidence/ui-review-2026-11-03/ui-full-delivery-mobile.png)。 |
| UI26-06 | 图谱从 1440 缩到 390 后，选中节点沈遥仍在 x=525，当前画布看似空白；点“适配”后回到 x=161。 | `frontend/src/features/graph/StoryGraphWorkspace.tsx#FitGraphOnScope` 只跟踪 scope/nodeCount。尺寸变化时至少保持选中节点可见，或明确提示重新适配；不要无条件重置作者正常平移。[截图](../evidence/ui-review-2026-11-03/ui-full-graph-mobile-selected.png)。 |
| UI26-07 | 浅色图谱普通关系边 #d5dade、1.25px，在白色背景对比约 **1.408:1**，方向与连接难辨。 | `frontend/src/features/graph/StoryGraphWorkspace.tsx` 生成 edge 的 style。关系图形使用独立语义令牌，普通连接/箭头争取至少 3:1；浅深色和未选中态分别测量。本项是局部图形测量，不是整站 WCAG 认证。[截图](../evidence/ui-review-2026-11-03/ui-full-graph-wide.png)。 |
| UI26-08 | 文稿树按码点排序，临时五章实测为 **一、七、三、二、十**。章节越多越难沿故事顺序找正文。 | `frontend/src/domain/tree.ts#compareEntries`。对注册章节采用明确章节顺序，或提供自然排序/排序选择；处理中文数词、阿拉伯数字和重名，普通素材文件保留可预测规则。不能只给 localeCompare 加 numeric 就宣称支持中文章号。 |
| UI26-09 | 390px Agent 设置的路由控件宽 274px，四项合计 293px；最后一项伸出自身边界 19px，不能内部滚动。 | `frontend/src/features/settings/SettingsPage.tsx#SemanticRoutingGroup`。折行、纵向选项或简短标签配说明；四项均应完整可读、键盘可选。根页面无横向溢出仍不能算通过。[截图](../evidence/ui-review-2026-11-03/ui-full-settings-Agent行为-mobile.png)。 |
| UI26-10 | 未开计划的普通会话一直展示 `config.storage.agent_plans_enabled` 配置错误和刷新；普通写作用户没有可执行修复。 | `frontend/src/features/agent/plan/PlanPanel.tsx#PlanPanel` 与能力 detail。无计划需求时收敛为能力入口/说明；部署操作与作者动作区分，不能让无效刷新充当修复。 |
| UI26-11 | Provider 错误主行直接混排 provider_unavailable/offline 诊断，错误说明使用 truncate；手机更难读完整原因。已有“配置模型”恢复按钮应保留。 | `frontend/src/features/agent/Timeline.tsx#TurnRow`。主行用可换行的作者语言说明，技术码放可展开诊断。失败、取消、未知仍须明确区分。[截图](../evidence/ui-review-2026-11-03/ui-full-provider-error-mobile.png)。 |
| UI26-12 | 计划待确认卡只列步骤标题、依赖与状态；具体 instruction 只在编辑表单中可见。“预算与验收”展开后也没显示该说明，作者可直接批准执行。 | `frontend/src/features/agent/plan/PlanPanel.tsx#PlanPanel`。审批前提供只读展开的步骤说明/验收内容与预计修改范围；无需进入编辑才能知道批准内容。预算中的 tokens/model_requests/cost_micros 和 accepted 等术语也应加可理解标签，原值放详情。[编辑态截图](../evidence/ui-review-2026-11-03/ui-full-plan-dialog-mobile.png)。 |

## 4. 本轮确认改善、未重复报旧缺陷的部分

- 首页 390px 输入框、发送按钮可触达；700px 也未见页面级溢出。
- 未配置模型时已有就近“配置模型”；没有继续报告旧的“只给重试”问题。
- 冷启动直接打开文稿，保存按钮 52×32，不依赖先访问故事资料加载 CSS。窄屏树自动收起，正文约 270px。
- 故事资料在文稿并排时保留阅读宽度；名称/简介、常用属性、编辑入口、高级信息折叠及返回列表已有改善。390px 深色详情手工打开成功；全量浏览器中同名布局测试停在列表选中阶段，不能把它解释成“正文已经测量不合格”，也不能拿手工通过抹掉该失败。
- 全书蓝图未保存主题切到图谱再返回后，重新打开编辑仍有原文字；本轮不列为草稿丢失。
- 外观主题和文稿左右位置在 390px 可触达；七个设置分组均能打开，没有页面级横向溢出。Agent 分段控件的局部越界仍见 UI26-09。
- 项目创建弹层在 390px 为 358px 宽，表单未溢出，Escape 可关闭；未执行项目删除。
- 交付预检拒绝未完成章节是真实状态，没有伪造成功；临时 completed 夹具能生成并下载真实文件。
- Harness 计划已在 UI 有体现：候选编辑、版本确认、批准执行、暂停/取消、步骤审批、预算、来源、待审产物与恢复。当前问题是启用入口和审阅表达，不能再写成“尚无计划 UI”。现有 session 流驱动更新、断线兜底也已有测试。

## 5. 实际验证与失败分类

| 命令 | 本轮结果 | 解释 |
|---|---|---|
| `npm --prefix frontend run build` | 通过 | 含 typecheck、Vite、map 与源码摘要检查。 |
| `npm --prefix frontend test` | **1742 passed / 25 failed**，166 文件中 8 失败 | 完整运行，无 deselect。不是全绿。 |
| `npm --prefix frontend run test:browser` | **237 passed / 18 failed / 2 did not run**，257 项，15.1 分钟 | 完整单 worker 运行；两个未运行项是 retrieval-index 串行后继。不是全绿。 |
| 构建摘要末次复核 | 388 文件，0 改变 | 生产前端源码与本轮实际构建匹配。 |
| 手工交付下载 | 200，text/markdown，4492 字节 | 仅临时 completed 夹具；没有调用真实模型。 |

持久化命令摘要与失败节点见 [gate-results.txt](../evidence/ui-review-2026-11-03/gate-results.txt)。原完整日志在 `/tmp/yanxu-ui-review-build.log`、`/tmp/yanxu-ui-review-unit.log`、`/tmp/yanxu-ui-review-browser-full.log`；浏览器失败 trace 在 `frontend/test-results/`。

**25 项单元失败**：App 5；numeric/scale/token guard 共 5；services/agent 1；ProjectShell 3；Composer 5；Timeline 6。已直接看到旧工作流/上传入口文案、旧活动/审批结构、默认 authorization_mode=auto 等断言失配，也有设计令牌和尺度约束的实际违规。ProjectShell 的三项在前一批已有改前整组同名基线证据；不能将这个结论外推到剩余 22 项。本轮未重写断言来获得绿灯。

**18 项浏览器失败**分三类处理：

1. 明确存在文案/定位合同失配证据：品牌 StoryIDE/Yanxu Story；授权说明多出 Story；按 button 查找实际 radio；等待旧“连续性检查”工作流；等待已改成可访问 region 名称的可见标题；审批按钮位置；设置“检索”旧分组名；资料高级区默认折叠。这些应对照现行产品合同更新测试，再真正跑完被提前挡住的业务断言。
2. 交互遮挡需单独复现：agent-author-mode 的参考详情层拦截 slash 选项；graph-face 的画布容器拦截目标节点。trace 已记录拦截元素，不能作为“测试旧了”直接删除。手工较小数据集未稳定复现相同遮挡，因此本轮未额外计入十二条确定 UI 发现。
3. 取消/能力状态/租约重试与资料窄屏列表选择：有按钮不存在、turn id 为空、列表精确名称点击超时等失败，业务断言没有完成。必须核对当前接口、运行状态和套件隔离后再分类，不能因历史同名失败就宣称无回归。资料 390px 失败快照显示共享夹具列表已有“加载更多设定”、目标尚不在当前页；测试应先用实际搜索/分页定位新增资料，再测布局，不能靠单独运行时恰好在首页来验收。

这些失败是收口工作，不是“环境挡住无法继续”的证据。没有干净旧基线的部分保留未判定。

## 6. 建议实施顺序

1. **作者输入与流程**：UI26-01、03、04。先写精确失败反例，覆盖切分组丢输入、已有控制 schema 启用、纯手工章节完成到交付；保持作者显式采用与版本约束。
2. **窄容器任务可完成性**：UI26-02、05、09。按实际容器测量并点击关键操作，覆盖 390/700/并排；保留正文空间，不把所有按钮继续堆在一行。
3. **审阅与找资料**：UI26-12、08、06、07。让批准内容可读、章节顺序可预测、画布变化后不丢目标，最后调整关系边视觉令牌。
4. **表达与门禁**：UI26-10、11；分类修复失效测试定位与真实交互缺陷，重新跑完整单元和浏览器集。不能减少断言、泛捕获失败或只报聚焦套件通过。

视觉上继续使用现在的留白、灰阶、蓝色主操作和统一资料阅读结构。首页品牌区/写作热力图的视觉权重、任务/对话/回合用语可以后续收敛；本轮没有把这些偏好提升为阻断项。

**边界**：本次没有进行真实 Provider 文学质量、真实软键盘/触摸、其他浏览器、原生 Electron、安装器、签名/公证、全量 Python 和发布验收。浏览器已有性能预算样本通过不能替代上述验收；本报告也不宣称所有边缘状态或无障碍标准均已覆盖。
