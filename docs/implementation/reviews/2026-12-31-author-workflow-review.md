# 延叙创作工作流评审

2026-12-31 · 0.6.4a4 工作区源码快照 · 改造前的产品与工程评审。实施结果和复测见[工作流改造记录](../chapter-agent-workflow-progress.md)。

**最完整的路径是作者确认一张剧情图，再把草稿写入指定章节。最容易丢失进度的是换入口、改过正文再采用旧结果、写完一章以后继续。** 建议先修这些交接处，保留现有对话、蓝图、剧情图、文稿和版本管理。前台继续以书和章为中心，专家选择与并行推演按任务需要出现。

## 1. 站在作者一侧看八条工作流

「可走通」表示作者能在产品里完成一个有明确结果的任务，包括必要的审阅和确认。「部分打通」表示已有可用能力，但仍要人工搬运、重新选目标或找回成果。「有断点」表示存在可复现的错误状态或缺少可执行的下一步。

| 工作流 | 当前已经能做什么 | 剩下的交接问题 | 建议改动 |
| --- | --- | --- | --- |
| ① 灵感与立项 · 部分打通 | 新建项目、起步引导、对话选段记灵感或拟定蓝图，采用后能进入资料讨论和首章准备 | 新项目与已有灵感的起步入口分散。记下想法后还要另找从哪里展开 | 在新作空态和灵感原句旁复用「从这个点子开始」，保留原句与去向，可直接返回 |
| ② 角色与世界观 · 部分打通 | 资料卡、关系、规则、伏笔、章节资料核对及全量盘点都已存在。冻结的资料候选能预览、校验、接受或拒绝 | 起步阶段「整理资料清单」主要预填讨论，作者要把讨论结果与已有资料再次对应 | 在讨论结果旁列出已有匹配、拟新增和未确定，勾选后送到已有资料提案，保留暂缓项 |
| ③ 全书与分卷规划 · 部分打通 | 全书大纲能识别卷、章、场景。支持调整结构、选段建空章、带入章纲、版本审阅 | 调整大纲不改变实际章序，卷内多章要逐章建立联系。两份顺序容易分离 | 增加「核对本卷目录」预览，识别已关联、待建和顺序差异。建章、调整文稿顺序分别确认 |
| ④ 章节剧情编排 · 单章可走通 | 选起草依据、生成路线、局部重推、多人对比、承接、审图、确认指定版本后起草已有完整路径 | 文稿菜单没有同等直接的本章图入口。图上「候选已生成」与对话里的待应用稿分开 | 文稿按章定位图，图按图版本定位草稿。多个有效版本时列出来源供选择 |
| ⑤ 正文创作 · 单章可走通，跨章有断点 | 从图起草、续写、整章替换预览、选段精修、草稿对比、确认写入、恢复和连写队列已实现 | 写入结果、已开文稿、回顾待办和下一章的动作散在多处。已结束队列可能阻止返工 | 写入回执提供「打开正文」「核对本章」「继续第 N 章」。刷新无本地改动的正文，遇未保存编辑则给对比 |
| ⑥ 审查与修订 · 单项可走通 | 剧情批注、盲读、衔接检查、正文审稿、勾选修订、候选确认写入均有入口 | 章节待办主要展示数量。「打开」旧成果有时只到对话区或正文。不同检查的适用范围容易被混读 | 让待办逐条可点，直接打开原报告、原回合或候选。按实际来源分别显示结果和有效版本 |
| ⑦ 故事沉淀与维护 · 有断点 | 手动或批量回顾、提取新增事实和已解线索、生成设定提案、下章读取有效回顾均可用 | 回顾派生提案缺少可用的界面决策路径。改稿后仍可在服务层接受旧事实。末章没有下章卡片时难找本章回顾 | 先核对提案来源，再提供就地采用或驳回。把回顾放在本章固定位置，保留下章引用 |
| ⑧ 整理与交付 · 文件交付可走通，选章有断点 | 可选范围、检查章节、就地标为完成、生成并下载 Markdown、TXT、HTML、DOCX、EPUB，能查历史 | 部分预检按全项目计算，会干扰试读稿。全书编辑性复盘与文件预检是分散的任务 | 显示本次阻断、范围外提醒和全书问题。每条直达来源。按需另做全书伏笔、人物弧线、结构复盘 |

主要入口可从[起步引导](../../../frontend/src/features/creation-guidance/CreationGuidance.tsx)、[对话选段](../../../frontend/src/features/agent/timeline/BrainstormBridge.tsx)、[大纲建章](../../../frontend/src/features/blueprint/OutlineDraft.tsx)、[章节工作区](../../../frontend/src/features/blueprint/ChapterWorkflowWorkspace.tsx)、[图中分支](../../../frontend/src/features/plot/PlotChoices.tsx)、[正文草稿](../../../frontend/src/features/agent/Artifacts.tsx)、[章节审稿](../../../frontend/src/features/agent/ChapterReviewReport.tsx)和[交付](../../../frontend/src/features/delivery/DeliveryPanel.tsx)核对。

## 2. 三类后台工作分别做到哪一步

| 工作 | 已有基础 | 下一步 |
| --- | --- | --- |
| 上下文准备 | [任务材料准备](../../../backend/context_prep.py)按目标、视角、选段和预算组织素材。[指定来源](../../../backend/story_workflow_sources.py)能冻结采用蓝图、提纲或候选，避免自动偷换版本 | 把文稿快捷动作、蓝图、剧情图和对话都接到同一套目标检查。显示「正在处理哪一章、哪一版」，会话和目标冲突时先保留输入 |
| 一致性核对 | [相邻章对照](../../../backend/story_plot_neighbors.py)在本地比较已有时间、地点和边界近似句。已有审图可在授权范围内参考下章开头。[对照面板](../../../frontend/src/features/plot/PlotContinuity.tsx)能打开对话意见、正式衔接报告和回顾 | 共享来源、状态与修复入口。自动核对有比较范围，对话意见保留原答，正式报告按版本判定。回顾过期只提示回顾，不抹掉仍有效的其他结果 |
| 状态同步 | [章节刷新通知](../../../frontend/src/state/chapterWorkflowChanges.ts)已覆盖文稿、回顾、衔接等变更。[章节成果](../../../backend/story_chapter_workflow.py)能聚合任务结果、候选和对话成果。[章节待办](../../../backend/http/routers/story_workflows.py)能找出缺失或过期的回顾 | 当前通知主要让已挂载的页面重读。应用、撤销、恢复、切章、重开时都根据服务端现状恢复，不把通知当永久记录。给每一项带上可执行的目标 |

**多智能体贯穿上面的工作。** 主执笔已能按需邀请专家，也支持点名、独立推演和对比。建议默认展示一份汇总结论和对应的处理动作，意见不一致时展示分歧与依据。保留专家原话可查。协作结束后应能把选中结果送回发起的蓝图、场景或资料提案。参见[协作执行](../../../backend/agent_creative_dispatch.py)与[分支对比](../../../frontend/src/features/blueprint/BranchSandboxPanel.tsx)。

## 3. 五个已复现的断点

下列验证均使用临时作品。浏览器中的「确认入口不存在」与直接调用服务后的「允许提交」分开验证。

| 优先级 | 可重复操作与观察 | 修复与验收 |
| --- | --- | --- |
| P0 · 错章和未发消息 | 第一章任务输入一段未发指令，普通切去文稿再回来仍保留。从第二章文稿点「讨论本章」，原输入被第二章提示替换，任务详情仍是第一章。没有发送请求，未验证模型会选哪章 | 文稿动作携带项目、目标章、保存版本和操作类型。已有输入可保留或另开本章对话，不能静默替换。输入框目标、任务详情与实际请求一致。相同预填方式的「审阅已保存正文」一并回归 |
| P0 · 旧事实被采纳 | 正文写「林夜看见船底刻着半枚印信」，由回顾生成提案。随后改成未登船、未见印信。回顾已标正文版本变化，直接调用作者确认服务仍能写入旧事实 | 生成时绑定章节、正文版本与内容指纹、回顾编号，以及事实出处。预览和最终提交都重验。正文或回顾已改时显示差异，允许重提，绝不把旧事实写入。缺少来源的旧提案要求重新核对 |
| P0 · 回顾提案无处确认 | 临时库由回顾生成待审设定提案，在版本管理中打开。详情没有操作按钮，只提示回原对话。来源为回顾服务，没有相应对话。独立的「核对资料」批次有自己的采用流程 | 先完成上一项。在提案详情完整展示所有变更和依据，再复用已有校验、采用、驳回操作。整组采用保持原子性。确认后回到本章，未匹配条目继续保留。不要放宽助手的跨会话权限 |
| P1 · 已完成连写仍占章 | 逐章模式连写三章，逐章确认并转为已应用。批次和会话列表都显示完成。在同一会话重新为第一章建图，被要求打开原图或取消任务。新会话可正常创建 | 新建、挂接、确认都用相同的完成判定，终态队列保留历史并释放占用。临时承接待审稿的批次单独验证改稿后失效，不能提前释放依赖 |
| P1 · 单章试读被其他章阻挡 | 两章均已完成，只选第一章交付，预检可通过。只给第二章添加有效的阻断级审稿问题，再预检第一章即被挡。返回问题只有发现编号和消息，缺少章号 | 预检与生成共用选择范围。仅属于范围外的发现改为提示，选中章、涉及选中章的跨章问题和真正全书级阻断照常处理。范围未知要显式说明，不能静默放行。问题可直达对应报告 |

核对位置如下。

- 文稿预填见 [ProjectShell](../../../frontend/src/shell/ProjectShell.tsx) 的 `discussChapter`、`reviewChapter` 和 [useComposerDraft](../../../frontend/src/features/agent/composer/useComposerDraft.ts)。可复用[蓝图](../../../frontend/src/features/blueprint/BlueprintWorkspace.tsx)的目标选择和[剧情图](../../../frontend/src/features/plot/PlotModule.tsx)的章节冲突检查。
- 回顾提案见[提案生成](../../../backend/story_continuity_service.py)、[提交校验](../../../backend/story_engine_apply.py)、[版本详情](../../../frontend/src/features/version/ProposalsTab.tsx)、[现有接口](../../../frontend/src/services/storyChangesets.ts)。参考[章节资料核对](../../../frontend/src/features/story/StoryMaterialWorkflowPanel.tsx)的完整预览和二次校验。版本页的摘要有条数上限，不能直接充当最终确认预览。
- 连写见[后端队列](../../../backend/story_plot_batch.py)的 `_active`、`_project`、`attach`、`guard_confirmation` 和[连写面板](../../../frontend/src/features/plot/PlotBatchPanel.tsx)。交付见[正文与交付服务](../../../backend/story_narrative.py)的 `preview_delivery`、`_delivery_workflow_issues` 和[交付预检](../../../frontend/src/features/delivery/DeliveryPanel.tsx)。

## 4. 建议的改造顺序

### 第一轮 · 保证每一次操作都对着正确的章和版本

先修 P0，连同提案改稿后过期、已有输入与跨章预填一起补端到端测试。统一「讨论」「审阅」「起草」「继续」的目标传递，区分当前文稿、会话绑定章节、本次请求选定的来源。项目或版本不符时返回可理解的选项，不靠章名、任务标题猜目标。

### 第二轮 · 让本章成为随时能回来的位置

保留蓝图的「起草与审稿」。复用已有章节成果、章节待办、剧情图和审查记录，为当前章组合一份只读摘要。每个入口显示同一个主要动作，旁边保留相关次要动作。后台仍由各模块维护自己的真实状态，避免再建一份会漂移的全局进度。

| 作者当前看到的情形 | 主要动作 | 其他动作 |
| --- | --- | --- |
| 已有采用蓝图，尚无剧情图 | 编排本章 | 直接手写、比较走向 |
| 有正在编排或待确认的图 | 继续编排或确认这一版 | 查看审查建议、切换路线 |
| 草稿已生成 | 审阅这份草稿 | 对比原文、要求修改、返回所依据的图 |
| 正文已写入 | 逐章精修时核对本章，连写时进入队列指定的下一章 | 打开正文、补回顾、查看待审设定 |
| 有旧版结果、提交结果未知或未保存编辑 | 核对来源、原提交回执或本地差异 | 保留手稿、查看旧版、返回上一步 |

这里有四处可以直接复用。

1. [章节成果「打开」](../../../frontend/src/features/blueprint/ChapterWorkflowPanel.tsx)已给出[精确定位信息](../../../frontend/src/features/blueprint/types.ts)。[蓝图的打开回调](../../../frontend/src/features/blueprint/BlueprintWorkspace.tsx)目前主要切换工作区或打开正文。应按原会话、回合、成果或候选编号打开对应原件。不存在或无权访问时明确提示。
2. [章节待办](../../../frontend/src/features/blueprint/ChapterWorkflowDigestBar.tsx)已有待回顾的章节编号，先让数字展开为可点的章节。报告和提案补上对应目标。将「本章回顾」固定在本章操作里，新书末章也能进入。
3. [剧情草稿写入](../../../backend/agent_service_artifacts.py)会登记待回顾。[一般修稿写入](../../../backend/story_narrative.py)在绑定图成果时才有同样处理，项目待办另有扫描兜底。让不同写入路径都刷新本章和相关章对。干净文稿收到回执就重读，有本地修改时保留两版。[窗口获焦和轮询](../../../frontend/src/shell/useRemoteWatch.ts)继续兜底。
4. 「连续草稿」决定何时集中回顾，「连写队列」决定具体章序和是否接受上一章的待审稿。把两项并列讲清，延续逐章授权。完成时展示本组结果，允许回到任一章返工。与此同时修复选章交付的范围。

### 第三轮 · 把规划和交付两端接上

先做卷纲与实际目录对照、起步资料逐项匹配，再把全书复盘结果带到交付预检。作者可以只写一章、跳过规划、集中补回顾。模型调用受现有授权控制，正文写入和正典采用各自留有明确决定点。

**整体验收场景**　第一章对话有未发消息。作者切到第二章讨论，确认图稿并写入，修订章末，审阅回顾派生的设定，再打开第三章。途中换会话、刷新一次，仍能定位第二章原稿和第三章正确承接。最后只导出第二章，范围外问题不干扰，第二章本身的阻断问题仍可追溯和处理。

## 5. 验证范围

- 代码检查针对当前工作区，含未提交改动。两组聚焦 Python 测试分别通过 335 和 122 项，真实库访问防护均通过。浏览器在独立源码副本构建后通过 24 项既有用例。测试使用临时书库和本地模拟模型，未验证真实模型的创作质量。
- 另用独立临时项目核实第 3 节的五个场景。文稿预填和提案详情经浏览器观察，旧事实采用、连写终态和交付范围经服务层复现。这些是额外诊断，既有用例通过不能证明它们已经修复。已打开文稿的更新时机、章节成果跳转及其他未列为实测的问题来自源码检查。
- 初次直接运行浏览器门禁提示「frontend/dist 不是由当前 src 构建的」。临时副本首次配置报 `ConfigError: app must be a mapping`。在副本内补齐最小测试配置并使用当前源码构建，未覆盖原应用构建产物，未重启用户服务。评审未改动产品代码、真实正文或正典。

<details>
<summary>本次聚焦验证命令</summary>

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_author_workflow*.py tests/test_agent_creation_guidance.py tests/test_agent_creative_team.py tests/test_agent_workflows.py tests/test_chapter_summary*.py tests/test_delivery*.py tests/test_http_story_workflows_router.py tests/test_story_blueprint_{adoption,continuity,source_proposal}.py tests/test_story_chapter_{settlements,workflow,workflow_api}.py tests/test_story_creation_guidance.py tests/test_story_plot_{alternatives,batch,continuity}.py tests/test_story_seam_review.py tests/test_story_workflow_sources.py tests/test_plot_successor_review.py --tb=short
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_artifacts_apply.py tests/test_agent_expert_dispatch.py tests/test_agent_plot_range.py tests/test_context_prep_service.py tests/test_drafting_cadence_and_digest.py tests/test_plot_applied_settlement.py tests/test_review_backup.py tests/test_settlement_resync_proposals.py --tb=short
npm --prefix frontend run build
npm --prefix frontend run test:browser -- creation-guidance.spec.ts home-starters.spec.ts chapter-plot.spec.ts chapter-review-revision.spec.ts chapter-task-panel.spec.ts chapter-summary.spec.ts creative-team.spec.ts plot-alternatives.spec.ts story-engine-workflow.spec.ts delivery-face.spec.ts blueprint-delivery-polish.spec.ts novel-workflow.spec.ts
```

</details>
