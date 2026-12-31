# 创作协作 P4 进展

2026-12-31。范围为一次创作对话、项目专家设置与章节走向的独立推演。对应[蓝图与创作协作计划](../superpowers/plans/2026-12-31-blueprint-creative-collaboration-plan.md)的验收 08、10、11。

## 资料引用与助手点名（2026-12-31）

- 只读核对报障记录。章节已应用，后续检查相邻章节时，输入框见到 `@` 就发送自动协作偏好，服务端在空格前截断章名并当成助手，产生 `creative_team_unavailable`。旧的空成员回执导致同回合直接重试也失败。
- 仅在判定邀请时跳过已选的完整资料标签，保留原问题、引用编号、明确的协作设置与额外点名。服务端按项目核对资料身份和名称。恢复旧回合须为明确重试，签收记录没有成员且从未派发子任务。若仍有点名或多人需求，保留原来的失败处理。旧尝试和事件保留。界面让作者从最新的失败卡重试，不在成功的回合下再显示旧的空协作提示。
- 前端先复现了意图判定、输入框发送及失败提示 3 个用例失败。首次构建暴露测试选项与新增组件参数的类型错误，修改测试后重新构建通过。`npm --prefix frontend test -- src/features/agent/{Composer,Timeline,CreativeTeamResult,timeline/TurnOutcomeCard}.test.tsx src/state/creativeTeam.test.ts src/state/agent.test.ts src/domain/agentStream.test.ts src/design/module-size-guard.test.ts` 338 项通过。相关文件的 ESLint 和 `git diff --check` 通过。
- `npm --prefix frontend run build` 与 `npm --prefix frontend run test:browser -- creative-team.spec.ts agent-author-mode.spec.ts` 通过。3 条浏览器路径包括普通章节引用、作者与人物视角及明确指定协作。另用临时资料库加载修复前的协作模块，复现旧版零模型调用的点名错误。切回当前代码，浏览器点原回合「重试」，临时模型只收到一次原问题与同一章节编号，没有子任务，章内容未变，刷新后没有残留的失败提示。

- 后端先复现带空格的章名被截断、同名助手被误邀、选择协作成员时混入资料名、旧失败重试被拒绝等情况。`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_creative_team.py tests/agent_runtime/test_mentioned_references.py tests/test_http_agent_router.py tests/agent_runtime/test_child_delegation_admission.py tests/agent_runtime/test_child_author_limits.py tests/test_branch_sandbox_history.py --tb=short` 93 项通过。补充保留其他失败的回归后，`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_creative_team.py -k 'mention or invitee' --tb=short` 14 项通过。两次 vaultguard 均未检测到真实库访问。
- 核对本地服务无活动回合、子任务、提交、写作任务和审查后重载。旧服务等待浏览器长连接结束，复核空闲后关闭旧连接并按原命令启动。`/health/ready` 返回就绪。只读浏览器拦截所有非 GET/HEAD 请求和插件调用，确认报障会话的最新回合可见专用说明与「重试」按钮。未在真实会话中重试或改写文稿。

## 一次协作怎样生效

- 主对话输入框在作者视角下提供「仅主执笔」「按需」「指定协作」。普通资料查询保留原有会话委派逻辑。一次点名、排除或仅主执笔的优先级高于会话的主动团队设置，发送后复位，不变更会话开关。保留已有引文时会一起放弃新邀请。
- 服务端验证一次性偏好，按作者点名、项目专长与简介、本会话角色、临时分工的顺序挑选。跳过主执笔、停用成员、角色扮演者及不接受自动邀请的专家。已有项目专家默认允许自动邀请。手动邀请可以点名选择不自动参与的专家。
- 只读子任务沿用既有权限、租约、请求账本、模型选择和追问机制。每位助手最多预留三次模型请求，专家自身上限较低时取低值，另给主执笔保留至少两次。无法安排明确邀请时不代为换人。主执笔拿到实际完成的意见，单独汇总。协作中只有完整结果且作者明确要求时才允许主执笔暂存一份待审蓝图。
- 独立推演使用同一份服务器生成的资料和版本标识，子任务之间不共享答复。前端通过消息中的独立推演选项和可选的剧情图片段绑定启动，不靠识别提示词执行存储。主对话的「对比走向」直达该轮记录，后续新推演不会覆盖链接。取消、超时、无效输出和未知结果分开处理。未知结果不能当作成功重试，失败不伪造模板答案。
- 正式剧情图、审查与正文应用沿用原有独立流程。独立推演不允许夹带正式起草、改图或蓝图提案命令。仅主执笔限制普通委派，不撤销原本的正式剧情审查。

## 验证

使用项目虚拟环境、隔离临时库和脚本化模型。未调用真实供应商或打开作者文稿。

1. 新增服务端用例初次运行有 18 个失败。继续补点名、工具直接调用、正式流程冲突、重复提案和回执保护，用各自失败结果核实缺口后修复。旧的按需请求和主动团队兼容用例另有 4 个失败，修复后下列命令通过 40 个用例，vaultguard 未发现真实库访问。
2. 智能体设置首先复现缺少专长和自动参与选项。输入框与协作记录的用例从缺少实现开始，随后复现保留原草稿仍附加新偏好等 4 个失败。修复后下列前端命令通过 7 个文件、307 个用例。所改前端组件、状态及新增浏览器规格的聚焦 ESLint 检查通过。
3. 新增独立的 Playwright 规格，使用独立后端和本机回环模拟端点，检查原稿保留、单人请求、点名补位、两份独立答复、单次汇总和从历史结果定位原推演。对照操作前后的正文、当前蓝图、提案、剧情图和候选成果。浏览器、构建与全量回归由主任务统一执行并另行记录。

~~~sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_creative_team.py
npm --prefix frontend test -- src/features/agent/Composer.test.tsx src/features/agent/CreativeTeamResult.test.tsx src/features/agent/Timeline.test.tsx src/state/creativeTeam.test.ts src/features/agents/AgentsWorkspace.test.tsx src/state/agent.test.ts src/domain/agentStream.test.ts
~~~

## 权限复核

又核实了两项边界。只有蓝图读取权的项目专家或会话角色，不能收到含有资源状态与角色认知差的独立推演资料。在生成快照前就检查全体参与者的权限交集。关闭自动参与的专家也须从旧式主动团队名单中移除。即使助手自己提交了该专家编号，任务登记时也会复查已保存的作者请求。作者主动选择或明确点名仍有效，引文内的名字不算点名。

新增项目专家、会话角色两项权限失败和两项旧团队自动邀请失败。另以明确点名用例核对保留既有能力。修复后以下命令通过 52 个用例，vaultguard 未发现真实库访问。

~~~sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_creative_team.py tests/test_agent_team_collaboration.py
~~~

## 兼容性与组件边界

- 继续核验已有多助手、只读委派、暂存和正式剧情审查。下列后端命令通过 70 个用例，vaultguard 未发现真实库访问。
- 首轮全量前端日志中，草稿确认、定位、技术读数和组件行数检查失败。写入确认信息与定位锚点在并行改动完成后已就绪，复跑三个相关测试文件的 226 个用例通过。另以组件行数检查单独复现 1405 行超过 1347 行，抽出协作偏好和用量限制组件，未修改门槛。最终以下前端命令通过 253 个用例，两个设置文件的 ESLint 检查通过。

~~~sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_multi_agent_overhaul.py tests/agent_runtime/test_child_staged_collaboration.py tests/agent_runtime/test_child_delegation_tool.py tests/agent_runtime/test_child_readonly_runner.py tests/agent_runtime/test_child_overhaul.py tests/test_agent_plot_reviewer.py
npm --prefix frontend test -- src/design/module-size-guard.test.ts src/features/agents/AgentsWorkspace.test.tsx src/features/agent/Timeline.test.tsx src/services/agent.test.ts src/state/agent.test.ts
~~~

## 首页输入框与模型菜单

协作入口改变了居中输入框的位置。全量浏览器首次失败显示，1600×900 下模型详情与当前行偏差 25.42 像素，超过原定 8 像素。先把桌面详情的可滚动高度限制在该行下方可用空间。隔离复验随后发现，上下空间只差约 5 像素时预留高度让菜单翻至下方。继续调整桌面并排布局，在差距小于菜单间距时按上方实际空间预留。

在独立临时根目录复制代码和依赖，使用临时库、回环模拟服务及独立端口。测试副本仅替换端口，未修改验收断言、主仓构建目录或原有模型服务文案。以下命令在临时副本的前端目录执行。类型检查、生产构建、ESLint 和 7 个组件用例通过。原失败用例单独通过，随后连同触屏、推理强度复跑共 3 个浏览器用例通过。

~~~sh
npm run typecheck
node_modules/.bin/vite build && npm run postbuild
node_modules/.bin/eslint src/features/agent/ModelPickerDialog.tsx
npm test -- src/features/agent/ModelPickerDialog.test.tsx
npm run test:browser -- browser-tests/agent-runtime.spec.ts:63
npm run test:browser -- browser-tests/agent-runtime.spec.ts -g '模型选择器'
~~~

## 输入框收尾

按作者反馈移除输入框上方的常驻协作栏。默认「按需」无需点击，点已有的「作者 → 本轮协作」才显示成员选择。明确改动时在同一个视角按钮上标记本轮模式，独立推演进入菜单直接展开。关闭菜单保留邀请和未发请求，发送后复位。先加测试验证旧界面有可见的常驻行，两个用例确实失败，改造后点名、仅主执笔和两种预填取舍共 4 项通过。组件测试还检查未开菜单不请求项目助手。

在 390 像素截图中发现绑定章的内部编号仍出现在对话顶部。先用 Timeline 测试复现，再把编号移到技术诊断，原处改成「本章蓝图」。时间线组件 106 项通过。浏览器复验从此入口进入《第一章 夜船》，核实章节标题和选中行的编号一致。拒绝新邀请后原文保留，按 Esc 回到视角按钮，发送后复位。见[默认输入框](../images/creative-planning/quiet-composer-390.png)和[展开菜单](../images/creative-planning/team-options-390.png)。
