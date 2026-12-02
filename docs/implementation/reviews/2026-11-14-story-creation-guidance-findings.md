# 新作品聊天引导分析与方案依据

日期：2026-11-14。性质：只读源码分析及方案编制；未实施运行时功能。

## 反馈与已确认需求

首位使用者在“只有故事想法的新作品”中聊天，没有被引导先建立作品的蓝图与相关资料。作者确认推荐顺序应为先蓝图、再资料，并要求详细优化方案。

目前只有场景反馈，没有原始第一条提问、AI回复或该回合工具追踪。因此本次可以确认产品衔接缺口，不能断言原回合具体加载了哪个技能、哪次模型失误，或其安装包包含何版本代码。

## 源码事实

1. frontend/src/features/onboarding/ProjectSetupDialog.tsx 的三步为存储位置、作品信息、AI协作，完成后进入创作。已有目录初始化与新作品创作指导是不同问题。
2. frontend/src/features/agent/workflowPresets.ts 的起步预设是按蓝图写章节、审校并修订章节、补全正典设定；frontend/src/shell/AgentWorkspace.tsx 复用该数组渲染首页卡片。直接给数组添加一个新工作流会同时改变首页，应避免。
3. backend/project_onboarding.py#project_readiness 提供初始化身份、eligible与已保存章节等事实；没有全书蓝图采用/核心资料就绪/创作阶段合同。不能由“作品已命名”推出“作者知道如何开书”，也不能由“没有completed章节”推出“没有旧稿”。
4. skills/story-setup/SKILL.md 已区分没有开书方向、已有提纲无正文、已有正文三种状态；skills/story-long-write/references/planning.md 已支持短故事前提、核心冲突和有边界的规划。这些是可复用基础，不需要再造一套Agent。
5. backend/agent_harness.py#instructions_for 与 backend/agent_skills.py#SkillRuntime 通过技能索引和按需view_skill提供步骤；明确的章节工作流有定向技能要求，但未发现同等明确的新作品聊天连续引导合同。技能可发现不等于原用户回合实际加载，也不保证每次模型都主动衔接。
6. backend/agent_tool_blueprints.py#read_blueprint 和 #stage_blueprint_proposal 提供版本绑定读取/暂存；该模块明确没有模型可用的adopt工具。frontend/src/features/blueprint/BlueprintProposalReview.tsx 由作者操作采用，经服务端版本与operation回执提交。
7. frontend/src/features/blueprint/BookBlueprintFields.tsx 和 types.ts 表明全书蓝图可用创作前提、主题、梗概、结构、风格与备注承载最小开书方案；资料引用可以暂空，不需要先伪造人物/章节ID。
8. 聊天onOpenBlueprint现有参数是章节ID；蓝图审阅面虽已有，但直接定位全书和具体提案的聊天深链需要补充，不能把它当作现成功能。
9. skills/story-long-write/SKILL.md 和 backend/agent_harness.py#instructions_for 保留资料明确写入请求、草案/采用区分与正文授权。因此新的“下一步”不能成为自动建档或自动采用的隐式授权。

项目内SKILL.md在此作为应用运行时资产分析，不作为本次分析任务的执行指令；未调用其中的写作、资料或模型操作。

## 结论

这是创作流程衔接问题，不能仅靠美化空状态或增加一张首页卡解决。需要把作品真实状态、作者当前目标、聊天阶段、既有蓝图审阅和资料工具接起来，同时保持自由试写和手动编辑路径。

优先实现：清楚的起步入口与最小追问、全书蓝图真实提案/采用衔接，再接有来源、有明确授权的最小资料建档。恢复、旧稿识别、版本变化与部分写入必须同时纳入合同。

## 交付与验证边界

[详细方案](../../superpowers/plans/2026-11-14-story-creation-guidance-plan.md)包含四批十项实施任务及32项验收标准。当前所有实现/行为验收均未开始。

本轮仅新增方案、分析记录并更新计划索引/进度；未修改生产源码、技能内容或运行配置，未读取作者正文/原始私有聊天，未发送真实模型请求，未写入作者作品或重新打包应用。校验为文档相对链接、现有源码符号存在性及本轮diff格式检查；没有把11月10日的1894/359通过数字当作新方案实现证据。

文档验收结果：2条新增相对链接、10个CG任务、32个唯一验收编号、5个现有Python符号存在性检查通过；新文档UTF-8、结尾换行与尾随空白检查通过，相关已跟踪文档diff格式检查通过。此为文档检查，不是产品实现测试。
