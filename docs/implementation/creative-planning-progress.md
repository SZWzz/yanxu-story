# 2026-12-31　让作者从一个片段开始构思

## 设计和边界

- 全书大纲复用现有蓝图的 structure 原文。可以先写对白或结尾，再分卷、章、场景。文档、故事板、故事线都操作这份文字，章节目录与正文顺序独立。
- 从片段建章须明确确认。只创建空章，选段进入本地章纲草稿，原文留在大纲。新章采用、剧情编排和正文写入仍各有作者决定。
- 全书与章节首屏保持极简。优先展示原句、继续写和少量动作，其余按需展开。自动恢复不得静默覆盖其他手稿。
- 不调用真实模型，不在作者的作品库验证。全程使用当前工作树和隔离项目。

## 进度

- 大纲原文转换先运行 `npm --prefix frontend test -- src/features/blueprint/outlineText.test.ts`，预期缺模块，随后 3 项通过。
- 视图与探索操作先运行 `npm --prefix frontend test -- src/features/blueprint/BookOutlineView.test.tsx src/features/blueprint/BlueprintAgentActions.test.tsx`，复现 4 项失败，接入三种视图、走向和试写后 18 项通过。
- 工作区的选段建章与试写先验证失败，再补上空章确认、草稿带入和切换同一份文字。核对作用域的同时修复三处旧测试里章和书混用的标识。
- 实屏检查后收起初始新章表单和段落工具。没有章节时隐藏搜索，选中才显示建章，试写以外的拓展操作收进「更多写法」。补测空白入口、整理层级替换、建章取消恢复与故事线回跳。三个组件先有 8 项失败、40 项通过，修订后通过。已按加号的实际步骤更新触控与建章测试。
- 第一轮全前端回归 `npm --prefix frontend test` 共 275 文件、2,959 项通过。多项工作同时推进时首次浏览器启动被源码摘要检查拦下，随后重新构建，保留检查机制。
- 草稿选择、收尾保存与回执核对见[草稿记录](blueprint-draft-progress.md)。剧情图和已采用蓝图的版本检查见[场景记录](blueprint-scene-progress.md)。自然语言、分支与试写见[探索记录](creative-flow-progress.md)。

## 第二轮检查

- `npm --prefix frontend test -- src/features/blueprint/OutlineDraft.test.tsx src/features/blueprint/outlineText.test.ts src/features/blueprint/BookOutlineView.test.tsx` 共 23 项通过。修复前有 8 个失败。重排后清除过期选区，保留 CRLF 原句、缩进和相邻场景的归属，未分线片段可展开。用 Node 枚举五种片段、每份五段、两种换行的 156,250 种移动，未发现片段丢失或非灵感片段归属变化。
- `npm --prefix frontend test -- src/features/blueprint/BlueprintWorkspace.test.tsx` 新增的 3 项失败覆盖建章回执等待期间重复提交、迟到响应强行跳页、每敲一次字重新发起故事线请求。保持原请求锁到读取回执和目录完成，核对真实项目、作用域和空章后才带入原文。
- 智能体与蓝图共用对话输入框。已有对话按会话预填，没有对话按项目预填，不带入群聊。全书大纲和本章大纲各有入口，独立于完整蓝图提案。工作区、输入框和作者提示先有 4 项失败；新增两种大纲请求、重复预填又分别复现 2 项失败。合并后 `npm --prefix frontend test -- src/features/blueprint/BlueprintWorkspace.test.tsx src/features/agent/Composer.test.tsx src/lib/authorLabels.test.ts` 共 123 项通过。
- 已有一次带素材的请求时，再点另一种写法会请作者选择替换或保留。这样不会把新请求写进上次引用的小说文字里。正式提案只暂存，大纲提案在服务端重新核对原话和基线，按范围合并字段。
- 首次 24 个相关浏览器规格文件共 103 项，99 项通过。无效模型回复缺少对应中文原因、过期提案缺比较步骤、窄屏目录展开时被编辑卡片遮挡，均已修复。右栏顶边的 30px 偏差来自后台代码修改期间的重启提示，重新启动隔离后端后通过。已补未选对话、全书大纲和本章大纲的实际交互。
- 初次 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` 在并行开发时执行，7,755 项通过、17 项跳过、10 项未通过。六项为进程启动后的代码或部署指纹变化。三项旧文案断言已按现有界面核准，仍检查协作助手进度节流、只读记忆写入限制、恢复设定的确认及正文保护。最后一项 `test_dockerfile_only_copies_files_a_clean_checkout_has` 要求镜像所需文件都已入索引，实际工作区有 24 个源文件未跟踪，包含本次和此前改动。未更改用户索引。把原索引和镜像所需新增文件放入临时 Git 索引，使用临时对象目录；以此条件重跑首轮全部 10 个失败均通过，原工作区直接跑发布检查仍会报告未跟踪文件。

## 从蓝图和普通对话分别生成

- 先在蓝图选动作，作者确认发送后才请求模型。全书大纲、本章大纲、全书蓝图和章节蓝图分别在浏览器中模拟先读取、再暂存、最后审阅。故意让测试模型同时改动多个字段，核实大纲提案只保留这一项差异。选段试写、换个走向和分支试写不暂存。
- 首轮 37 项核心浏览器检查中，36 项通过。读屏提示重复了已显示的整篇原文，导致阅读页中原句出现两次。组件测试先复现，随后将隐藏提示限定为指令，保持对话中的素材不变。`npm --prefix frontend test -- src/features/blueprint/BlueprintAgentActions.test.tsx` 11 项通过。重新构建后 37 项全部通过，包括用选段建空章、用已采用章纲生成剧情图、把原句同步为蓝图草稿副本、核对正文未变，以及没有对话时预填保留原输入。
- 手打“请生成全书大纲”最初没有匹配工具，“帮我起草章节蓝图”可能分配正文工具。直接发出生成请求时，读取已采用版本并暂存待审提案。未指定范围沿用当前绑定章，没有绑定则处理全书。明确指向本章却没有绑定目标时先核对。承接旧整章任务或剧情图引用时先指出冲突。单独说“生成章纲”不会开始整章编排。限制为“别保存”“只在对话里看”时，只允许读取。引文和假设不作为本轮指令。
- 路由与字段保护先复现 17 项失败，旧写作来源与实际工具调用另复现 9 项失败。随后发现“生成章纲”仍会进入整章起草，6 种不保存的说法也分别补上失败测试。`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_blueprint_intent.py tests/test_agent_blueprint_tools.py` 共 97 项通过。规划技能及其授权说明的检查见[探索记录](creative-flow-progress.md)。
- `npm --prefix frontend run test:browser -- blueprint-workflow.spec.ts -g '对话手打'` 通过。普通对话只发送“请生成全书大纲”。本机未发送原文未进入首轮模型请求，提案只显示整体结构的变化，复制提案不会覆盖本机草稿。这一检查使用隔离的本地测试服务，不能评价真实模型文笔。

## 回归环境

- 第二轮 Python 全集分成五组，7,810 项通过、17 项跳过、4 项失败。发现临时 Git 索引环境变量会被三个需要自己创建 Git 仓库的测试继承，这些仓库的写入又使临时索引中的发布清单失真。实际工作区索引没有变化。恢复默认环境，运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/test_backend_organization_boundaries.py tests/test_release_paths.py -k 'not test_dockerfile_only_copies_files_a_clean_checkout_has'`，116 项通过。随后只对单独的 Docker 文件清单检查使用新的临时索引，1 项通过。
- `npm --prefix frontend test -- --maxWorkers=3` 共 276 个文件、2,990 项通过。`npm --prefix frontend run typecheck`、`npm --prefix frontend run lint`、`npm --prefix frontend run build` 通过。浏览器截图来自虚构作品《隔岸》，可查看[自由大纲](../images/creative-planning/outline.png)、[故事板](../images/creative-planning/board.png)和[窄屏深色故事线](../images/creative-planning/threads-mobile-dark.png)。

## 最终验收

- 已构建的前端使用 `npm --prefix frontend run test:browser -- creative-planning blueprint- chapter-plot right-workspace.spec.ts:176 ui-finish` 验证，38 项全部通过。临时作品库包含空项目、既有正文、旧提案、回执丢失和无可用模型等场景。用本地模拟模型检查工具调用、差异、目标章节和手稿保护。未运行真实模型任务。
- 新增规划技能描述后，切换到 5,000 token 模型重新生成时，保守估算为 5,018，触发请求超限。在临时副本复现并试验精简文案，再缩短正式的技能目录描述、适用场景和例外说明，更新文件指纹。详细规则仍在技能中。预留额度、上下文策略和测试窗口均未改动。`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_core_service_flow.py::test_regenerate_rebudgets_the_pre_answer_snapshot_for_the_current_model tests/test_story_skill_consolidation.py tests/test_skill_routing_metadata.py` 68 项通过。随后 `npm --prefix frontend run test:browser -- blueprint-workflow.spec.ts -g 'AI |对话手打|来源工作流'` 6 项全部通过。
- 已检查作者指南和本次进度文档的 47 个本地引用，均能找到目标。相关文件通过 Ruff 与差异空白检查。验收截图均为浏览器直接输出。
- 最终 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --collect-only` 收集 645 个文件、7,874 项。按文件分六组，分别执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --deselect=tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has <该组文件>`。使用原环境，首次 7,855 项通过、17 项跳过、1 项未通过、1 项单独检查。唯一失败为上面的小窗口重新生成，精简目录说明后运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_core_service_flow.py tests/test_agent_blueprint_intent.py tests/test_agent_blueprint_tools.py tests/test_story_skill_consolidation.py tests/test_skill_routing_metadata.py tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py`，324 项全部通过。各批次 vaultguard 均未发现真实作品库访问。
- 汇总去重后，常规检查 7,856 项通过、17 项跳过。另 1 项发布清单检查用原索引的临时副本补入 24 个未跟踪的镜像源文件，在独立对象目录下通过。真实索引未变，直接从当前 Git 索引检出仍会缺少这些文件。本次没有发布安装包或提交文件。
