# 试写与分支探索改造

## 2026-12-31 普通对话和章节分支

普通对话可以指明章节试写几百字或一小场。显式整章编排、连写、剧情确认与正式写入规则保留。分支推演按作者问题和章节走向提供写作练习。没有足够信息时使用常规叙事，允许留白，已有作者指定的场景和走向仍然保留。到服务端的采用请求仍只生成待审提案。

- RED 先运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_chapter_plot_host.py -k 'scope or trial' --tb=line`，7 项失败。普通对话把局部试写送去整章编排，整章措辞也有漏判。
- RED 运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_branch_sandbox.py -k 'open_question or authors_existing' --tb=line`，复现默认对峙、无视作者构思。随后联合章节试写用例检查 `neutral_fallback`，复现场景信息丢失。
- GREEN 运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_chapter_plot_host.py tests/test_branch_sandbox.py tests/test_branch_sandbox_model.py tests/test_agent_creation_guidance.py tests/test_agent_plot_range.py --tb=short`，99 项通过，临时库隔离检查通过。仅用本地模板和测试用模型服务，未访问真实模型。

## 章节来源与分支比较

章节来源用标题和已采用的构思摘要展示，仍按服务端给出的版本引用提交。待办统计和合并方式默认收起。作者可以写一个问题，也可以自己写两到三种走向。分支卡片先显示内容和试写入口，整章编排和保存提案放在「更多用法」。模板、模型与失败回退保留明确标识。

试写和编排都只向对话框带入素材。旧分支需要再确认才能存为提案。同一次打开中，已经保存过的分支与场景合并方式不能重复提交。保存结果未知时按项目与章节记住操作号，重开后只做只读核对，不自动重发。

- RED 首轮前端聚焦回归有 4 项失败，涉及开放提问、版本展示和状态切换。随后分别复现自选走向无法比较、试写预填缺素材、提案未知时无法核对、卡片重复提交。
- RED 运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_chapter_plot_host.py -k 'trial_excerpt or scope' --tb=line`，复现「不用编排整章」和书名、原句里的「改剧情图」会改变作者实际意图。
- RED 运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_branch_sandbox.py -k 'scene_alone' --tb=line` 与对应前端用例，确认只写场景时原来只会引用章名。现可用最近的场景起步，动作、结果、情绪也进入推演参考。

## 聚焦验证

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_chapter_plot_host.py tests/test_branch_sandbox.py tests/test_branch_sandbox_model.py tests/test_agent_creation_guidance.py tests/test_agent_plot_range.py tests/test_agent_plot_tools.py tests/test_blueprint_source_binding.py --tb=short` 通过 128 项，vaultguard 未发现真实库访问。
- `npm --prefix frontend test -- src/features/blueprint/BranchSandboxPanel.test.tsx src/features/blueprint/WorkflowSourceSelection.test.tsx src/features/blueprint/ChapterWorkflowWorkspace.test.tsx` 通过 22 项。
- `.venv/bin/python -m ruff check backend/agent_plot_flow.py backend/story_branch_sandbox.py tests/test_chapter_plot_host.py tests/test_branch_sandbox.py` 通过。
- 在 frontend 目录运行 `node_modules/.bin/eslint src/features/blueprint/{ChapterWorkflowWorkspace,BranchSandboxPanel,WorkflowSourceSelection}{,.test}.tsx` 与 `node_modules/.bin/tsc --noEmit --target ES2022 --lib ES2022,DOM,DOM.Iterable --module ESNext --moduleResolution bundler --jsx react-jsx --strict --noUnusedLocals --noUnusedParameters --noFallthroughCasesInSwitch --isolatedModules --verbatimModuleSyntax --skipLibCheck --types vite/client,node src/features/blueprint/{ChapterWorkflowWorkspace,BranchSandboxPanel,WorkflowSourceSelection}{,.test}.tsx` 通过。
- 本次只测本地模板和可控的测试服务。未调用真实模型，未运行全量套件或独立浏览器验收。浏览器端验收由整体改造统一执行。

## 蓝图、大纲与智能体

「接着想」「换个走向」「试写这一场」「展开成章纲」「对照已有正文」保留在对话中。对话里明确要求只给候选时，宿主按只读请求处理。需要对照正文时提供阅读能力。正式拟定蓝图、全书大纲或本章大纲时，作者可以选择暂存提案供审阅。模型不能用这个请求建章、覆盖正文或采用提案。

路由在截取长文本之前处理带明确起始行和引号的素材。素材、书名里的命令与嵌套对白不会触发整章、连写、建章或恢复开书引导。原始消息和作者文句保留给写作。普通表达中的「以下是我选的素材」不单独构成分隔符。已有同类引文时，明确起始行之后的内容都按素材处理。

全书大纲写入 `book.structure` 的自由文本，本章大纲用 `chapter.outline`。工具说明、完整指令和新增工具提示都提醒助手保留原句及留白，场景、目标和冲突可选。蓝图主流程原有的剧情确认与作者采用步骤保留。

- RED 首次运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_blueprint_intent.py --tb=line` 复现 16 项失败。五种探索会误触资料提案，嵌套引文会触发剧情编排，完全访问下的 shadow 模式甚至允许把对话草案存成提案。
- RED 加入全书与本章大纲请求后，`-k 'requested_outline or explains'` 出现 13 项失败，缺少提案能力及说明。补测初始和压缩指令时也验证了旧指令未覆盖这条路径。
- RED 运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_creation_guidance.py -k quoted_blueprint --tb=line`，确认引文可误触新作引导。修复后通过。
- GREEN 运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_blueprint_intent.py --tb=line` 通过 29 项。测试使用真实的隔离会话、工具路由与执行入口，在 routed 和 shadow 下读蓝图、暂存、回读大纲，核对作者已有正文、采用内容与历史。未请求真实模型。
- `.venv/bin/ruff check backend/{agent_harness,agent_blueprint_intent,agent_plot_flow,agent_plot_range,agent_tool_routing,agent_tool_catalog_collaboration,story_creation_guidance}.py tests/{test_agent_blueprint_intent,test_agent_creation_guidance}.py` 与对应文件的 `git diff --check` 通过。
- 新增 `frontend/browser-tests/blueprint-branch-trial.spec.ts` 的定向 ESLint 和 TypeScript 检查通过。该规格会自建临时后端，本地模板走真实接口，拦截意外发送并回读正文、蓝图、提案和剧情图。浏览器结果见主任务记录。
- 扩展路由和访问权限回归首次运行时，大纲范围保护的 9 个新用例先于配套实现加入，652 项通过。工具适配器完成后，以同一命令重跑 661 项全部通过，vaultguard 未发现真实库访问。

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_blueprint_intent.py tests/test_agent_blueprint_tools.py tests/test_agent_plot_range.py tests/test_chapter_plot_host.py tests/test_agent_plot_tools.py tests/test_agent_creation_guidance.py tests/agent_runtime/test_structured_tool_intent.py tests/agent_runtime/test_author_adoption_boundary.py tests/agent_runtime/test_host_tool_routing_phase2.py tests/agent_runtime/test_host_tool_routing_phase3.py tests/agent_runtime/test_host_tool_routing_hardening.py tests/agent_runtime/test_tool_routing_catalog.py tests/agent_runtime/test_tool_exposure.py tests/agent_runtime/test_child_author_limits.py tests/test_story_creation_guidance.py tests/agent_runtime/test_decision_model_router.py tests/agent_runtime/test_prompt_caching_and_prefix.py tests/agent_runtime/test_agent_tool_router.py tests/test_tool_access_acceptance.py --tb=short
```

## 规划技能与直接输入

更新 `skills/story-plan/SKILL.md`、同技能内的规划、工具授权和短篇参考，刷新配套的 `.storyide-routing.json` 指纹。保留技能工具声明与已有创作权限。技能文件的修改时间为 2026-12-31 09:28:16 至 09:29:38 CST，避开上一轮浏览器验收窗口。

- 明确提出生成全书或章节大纲、蓝图时，准备待审提案。讨论、比较或试写只在对话里回复。没有指定范围时优先看绑定章节，未绑定时用全书。明确要求本章却没有目标时先问作者。提案不会自动创建缺失章节。
- 全书大纲允许分段和卷、章、场景短句，本章大纲保留原句、留白与条目 ID。只生成大纲时保留其余字段，剧情图编排与整章起草仍需独立发起。两个示例均经过蓝图规范化和提案大小检查。
- RED `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_skill_consolidation.py -k 'story_plan_' --tb=line` 初跑 3 项失败、1 项通过，复现技能描述不接直接请求、缺章默认建章与大纲示例缺失。修改后 4 项通过。
- GREEN `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_skill_consolidation.py tests/test_skill_routing_metadata.py tests/test_skill_readiness_routing.py --tb=short` 通过 73 项，vaultguard 未发现真实库访问。未调用模型。
- `.venv/bin/ruff check tests/test_story_skill_consolidation.py` 和 `git diff --check -- skills/story-plan tests/test_story_skill_consolidation.py` 通过。
