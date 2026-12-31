# 主执笔按需邀请专家

2026-12-31 · [作者指南](../guide/agent.md#直接说卡在哪里) · [蓝图工作流](creative-p0-p5-progress.md)

## 从作者的意图出发

原调度在模型看到材料前按字面顺序决定是否派人。「全书核对时间线」会先派两人，「核对全书时间线」不会。「帮我构思这一章，父亲劝女儿走又藏票」没有命中预设规则，本轮的委派工具就被关闭。项目助手的专长也没有交给主模型。首批自动协作测试复现 9 个失败。

1. 作者点名、排除、仅主执笔、明确要求多人参与、分别推演继续由服务端核验。既有剧情图确认和分支推演沿用原入口。材料引用与小说引文不能给助手授权。
2. 未指定人选或分工时，主执笔先看请求和可见材料，决定自己回答还是按问题邀请专家。普通对话和蓝图在已有的模型循环内使用同一个只读委派工具。无需增加一次路由模型请求。未派人时不生成虚构的协作结果。
3. 将项目助手的专长、首行简介和会话角色提供给主模型。相同适配度优先项目助手是模型选择指引。成员禁用、只接受点名、排除、角色隔离、资料权限和额度由服务端执行。子任务不能再委派。自动蓝图讨论保留只读工具，作者要求正式生成时只允许主执笔暂存待审提案。
4. 真实浏览器发现泛化的创作请求有时没有匹配工具组。新的测试在生产路由模式下重现。仅在当前模型有资格时把只读委派加入首批候选，继续经过上下文容量、工具声明和执行检查。管理角色、写入等能力不会随之开放。

## 专长、可见信息和反馈

- [专家执行与盲读](expert-profiles-progress.md)记录 8 个内置角色、同名处理、只读工具、追问和人物视角的边界。
- [折叠进度](expert-ui-progress.md)记录对话中的状态变化、部分结果和原入口复用。输入框保留「作者」菜单，零常驻协作控件。
- [隔离浏览器](expert-browser-progress.md)用真实的本机后端和子任务执行器，回环模型按本轮已开放的工具返回调用，再核对汇总、正文和团队开关。

## 联调和回归

- 更新旧断言，区分「允许主执笔请人」和「已经派人」。普通按需请求允许只读委派，主模型没有调用时，子任务账本为空，只有一次主模型请求。仅主执笔仍无委派工具。项目专家和内置专家的公开记录只增加 `expert_kind`，保留原有的内部编号过滤。
- 测试让主模型在一批里分别询问人物动机和悬念铺垫。第一次模拟回复没有阅读依据，两份结论未获完整认定。给两人绑定同一章后，两份独立结论均回到主执笔，两个子任务的输入都没有对方的结论。
- 分组回归首次出现 6 项失败。缩短小窗口指引与工具声明，保留 11,500 的声明预算和 8,192 窗口下两种协议的读章能力。兼容缺少上下文快照的旧调用，去掉公开记录中的项目助手编号。运行中发生源码改动时启动就绪检查失败，源码稳定后连同其他失败文件复跑，161 项通过。前端全量检查发现剧情图半格间隔不符合网格要求，四处统一为一格。
- 后端按下列范围拆为 5 组，另复跑相关文件和新增用例。最终收集 246 个文件、4,055 个用例，汇总 4,054 通过，1 跳过。宿主未设置请求字节上限，无法对照该维度。最后一轮自动调度、指定协作和专家执行共 97 项通过。所有分组的作品库防护均无访问记录。
- 前端 281 个文件、3,114 项测试通过，类型检查、生产构建、ESLint 通过。隔离副本与主树的前后端源码一致。使用相同生产包，Playwright 另选临时端口 14777，28 项通过。涵盖首页构思、章节引用、蓝图与大纲提案、分支推演、子任务取消与追问，以及 1440 和 390 像素布局。
- 使用本机脚本和回环模拟模型，未访问真实供应商。验证了有权调用时工具能到达模型、子任务真实执行及汇总，实际选人频率和建议的文学质量仍需真实模型试写。后端与浏览器为专项回归。
- 复查下列 6 份文档，1 个源码符号和 28 个本地链接均可定位。`git diff --check` 通过。

~~~sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_agent*.py tests/test_multi_agent_overhaul.py tests/test_backend_bootstrap.py \
  tests/test_story_state.py tests/test_story_api.py tests/test_story_blueprint*.py tests/test_branch_sandbox*.py \
  tests/test_story_plot*.py tests/test_plot*.py tests/test_readme_docs.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_expert_dispatch.py \
  tests/test_agent_creative_team.py tests/agent_runtime/test_expert_profiles.py
npm --prefix frontend test -- --maxWorkers=3
npm --prefix frontend run build
npm --prefix frontend run lint
npm --prefix frontend run test:browser -- automatic-experts creative-team child-runs child-conversation \
  creative-collaboration blueprint-branch-trial blueprint-workflow
.venv/bin/python scripts/docs_anchor_check.py \
  docs/implementation/{automatic-experts-progress,expert-ui-progress,expert-profiles-progress,expert-browser-progress}.md \
  docs/guide/{agent,blueprints}.md
git diff --check
~~~
