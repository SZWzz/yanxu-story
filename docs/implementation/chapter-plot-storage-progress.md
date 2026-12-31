# 剧情编排 · 故事库实施记录

2026-12-30，配套[章节剧情编排方案](../superpowers/plans/2026-12-30-chapter-plot-workflow-plan.md)。均为临时库测试。

## P0 / P1 迁移

- RED　`.venv/bin/python -m pytest -q tests/test_story_plot_lifecycle.py` 首次失败 1 项，原有库缺少剧情表。
- 实现　Story 版本 13 升至 14，统一初始化六张项目表。蓝图、章节与正文表保持原样。增加备份计数和项目删除顺序。
- GREEN　`.venv/bin/python -m pytest -q tests/test_story_plot_lifecycle.py tests/test_base_contract.py` 通过 8 项。

## P1～P4 工作图、推演与确认

- RED　`.venv/bin/python -m pytest -q tests/test_story_plot.py` 导入失败，缺少 `backend.story_plot`。
- 实现　快照、来源、版本摘要、批次、锁与选区、隔离建议和部分接受、作者确认及待派发事务。操作号与规范化请求绑定。确认依赖本章版本、文稿指纹、提案或采用版、全书蓝图及上章交接。
- GREEN　`.venv/bin/python -m pytest -q tests/test_story_plot.py --tb=short` 通过 6 项，覆盖双线程重复确认、过期建议、外部改稿、跨项目引用、接管生成和提案拒绝。

## P4 / P5 任务恢复与路线

- RED　`.venv/bin/python -m pytest -q tests/test_story_plot.py -k 'restart or causal' --tb=short` 失败 2 项，缺少会话投影且错误拦截倒叙。相同命令改为 `-k retry` 失败 1 项，上次失败的任务标识未释放。
- GREEN　`.venv/bin/python -m pytest -q tests/test_story_plot.py --tb=short` 通过 9 项。倒叙允许，因果环仅阻断所属路线。重启可查近 50 张会话图，核对待派发和已运行任务。新确认不继承失败任务的回合。

## P6 备份、恢复与删除

- RED　`.venv/bin/python -m pytest -q tests/test_story_plot.py -k 'backup or project_copy' --tb=short` 失败 2 项。恢复的请求会重新派发，另存项目重映射后图快照的摘要不匹配。
- GREEN　同一命令通过 2 项。恢复原库关闭待派发确认。新项目不复用会话、确认或请求，单独重映射引用、保留作者文字并重算图摘要。项目删除逐表计数，源项目未受影响。

## P5 连写承接

- RED　`.venv/bin/python -m pytest -q tests/test_story_plot_batch.py --tb=short` 缺少连写模块。
- GREEN　`.venv/bin/python -m pytest -q tests/test_story_plot_batch.py tests/test_story_plot.py --tb=short` 通过 14 项。逐章精修等待应用，连续草稿核对前章候选并记录版本摘要。暂停、重开、跨章确认顺序、候选变化和取消均有测试。连写增加两张表，与本次版本 14 一同初始化，整库恢复暂停队列，项目另存不迁移会话队列。

## P5 / P6 隔离、真实候选和容量

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot*.py tests/test_base_contract.py tests/test_story_blueprint_lifecycle.py tests/test_project_backup_service.py --tb=short` 通过 33 项，真实工作区未触碰。
- 补充真实 AgentStore 候选与 HTTP 测试，`PYTHONPATH=tests .venv/bin/python -m pytest -p vaultguard -q tests/test_story_plot_batch.py --tb=short` 通过 5 项，含候选版本变化、恢复暂停、会话越界和版本冲突。
- RED　`.venv/bin/python -m pytest -q tests/test_story_plot.py -k 'combined_receipt or explicit_selection' --tb=short` 失败 2 项。空章模式未核对现有正文，合并时丢失推演选区。
- GREEN　`.venv/bin/python -m pytest -q tests/test_story_plot*.py --tb=short` 通过 19 项。选区入库并在接受时重验，拒绝空章模式覆盖已有正文。图、蓝图和建议合计超出详情预算会原子回滚。
- 前端首次构建时画布文件尚未齐备，浏览器门禁检测到旧包。第二次构建阻塞于 `src/shell/useProjectSessionTabs.ts(102,26): error TS2783: 'status' is specified more than once`，已通知主任务修复。

## P6 晚到修改、恢复指引与浏览器联调

- RED → GREEN　`.venv/bin/python -m pytest -q tests/test_story_plot.py -k 'canceled or unknown_outcome' --tb=short` 从失败 2 项到通过 2 项。终态任务拒绝晚到的作者保存，未知结果保留独立原因，禁止重派发。
- `.venv/bin/ruff check backend/story_plot*.py tests/test_story_plot*.py backend/http/routers/plot_batches.py` 通过。
- `npm --prefix frontend run build` 修复前述错误后通过。首次实际 `npm --prefix frontend run test:browser -- chapter-plot.spec.ts` 命中运行时的先读后写校验，协议桩补入真实蓝图读取。第二次完成自动右侧导航、两批场景、V3 审图、修改保存 V4、刷新后卡片恢复和作者确认，但正文回合出现 `agent_failed`。主任务已定位并修复历史消息结构。并发编辑期间前端还短暂报告 `src/features/agent/Composer.tsx(469,52): error TS2552: Cannot find name 'contextForRef'` 及 `TS2451: Cannot redeclare block-scoped variable 'contextForRef'`，已合并为一处定义。

## 集成复核

- `npm --prefix frontend run build` 通过，产物检查 365 个文件。随后 `npm --prefix frontend run test:browser -- chapter-plot.spec.ts` 通过 1 项（41.9 秒）。这次在隔离进程上额外挂接了临时的 `storyide.agent` 错误日志收集器，错误日志 0 字节。
- 浏览器只访问本机的隔离项目与动态 OpenAI 协议桩。前置采用本章蓝图，由 Agent 真实读取、保存两批剧情、跳转右栏。作者在 V3 改动场景并保存 V4，重新打开会话后从卡片回到同一版本，确认后模型收到作者修改，生成一份候选。预览前后文稿保持原样，单独应用后只追加一次。此测试不代表真实模型创作质量。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot*.py tests/test_base_contract.py tests/test_story_blueprint_lifecycle.py tests/test_project_backup_service.py tests/test_agent_plot_tools.py tests/test_chapter_plot_host.py --tb=short` 通过 73 项，真实工作区未触碰。
- 追加上限测试 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot.py -k max_graph --tb=short` 通过 1 项。64 节点、160 条关系、8 条路线的中文图可存储，任一维度超限均整笔回滚，两个同时保存的标签页只有一方能更新版本。

## 恢复副本中的蓝图引用

- RED → GREEN　`.venv/bin/python -m pytest -q tests/test_story_plot.py -k project_copy --tb=short` 加入蓝图参与人物后，复现来源蓝图中的人物仍指向原项目。现在同步改写副本来源内的引用，保留图内稳定 ID 和作者文字，对校验通过的原蓝图重算复制后的摘要。新版测试通过。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot*.py tests/test_story_blueprint_lifecycle.py tests/test_project_backup_service.py --tb=short` 通过 33 项，真实工作区未触碰。

## 剧情图独立模块

- 增加左侧「剧情图」独立入口，检查打开右侧停靠模块。自动定位及刷新后点击待审卡片都要求在独立模块中显示画布，并确认未进入蓝图工作区。
- RED　`npm --prefix frontend run test:browser -- chapter-plot.spec.ts -g '左侧独立剧情图入口'` 因另 9 处前端源文件已变更，先由构建摘要校验拦截。随后对前一个生产包另启临时库和 Chromium，以相同 Playwright 定位断言验证旧行为，左侧导航中的「剧情图」按钮 5 秒内未找到。该次仅用于重现旧行为，不能证明当前源码构建通过。
- 新版首轮实测确认左栏点击按全局模块约定在中栏全屏打开；自动生成与卡片回跳使用独立的「剧情图（右侧停靠）」区域及剧情图标签。该区域与文稿工作区是兄弟元素。按实际结构拆开两条断言，均额外核对未打开蓝图页面。
- GREEN　`npm --prefix frontend run build` 通过。调整上述浏览器测试定位后，`npm --prefix frontend run test:browser -- chapter-plot.spec.ts` 无额外环境参数通过 2 项（19.2 秒）。覆盖空项目独立入口、自动右侧编排、V4 改动、刷新恢复卡片、确认后唯一正文、单独预览和应用。

## 已确认剧情图的成果转存与跨会话审稿

- RED　原浏览器回归等待旧的“来源草稿运行已排队”消息超时。新增 `tests/test_plot_draft_candidate.py` 后，在缺少成果转存能力时 3 项均失败。补充原成果修订后拒绝旧候选送审的测试时，复现旧候选仍能冻结为依据。`npm --prefix frontend test -- src/features/agent/Artifacts.test.tsx` 首轮也因缺少“存为修稿候选”按钮失败。
- 服务端增加作者明确触发的转存入口。调用方仅提交成果版本号，服务器校验项目、会话、正文任务、剧情图版本、确认、路线、原来源和稿件指纹，取已有预览的整章文本，在同一事务写入已交付成果的转存记录与既有修稿候选。历史类型为 `artifact_draft`，状态为 `imported`，记录原成果时间，无模型任务。重复转存保留作者的候选修改。原成果直接应用与候选应用互斥。
- GREEN　`.venv/bin/python -m pytest -q tests/test_plot_draft_candidate.py tests/test_story_workflow_sources.py tests/test_candidate_review_revision.py` 通过 17 项。`npm --prefix frontend test -- src/features/agent/Artifacts.test.tsx` 通过 16 项，`npm --prefix frontend run typecheck` 通过。
- RED → GREEN　补充原确认传递后，在作者按候选稿审稿、确认生成下一版时发现新稿未继承剧情图授权。已令后续修稿继承原图与来源校验，修稿应用完成会在原事务内把图标记为已应用。原稿失效或转入过期状态后均拒绝再送审。`.venv/bin/python -m pytest -q tests/test_plot_draft_candidate.py tests/test_story_workflow_sources.py tests/test_candidate_review_revision.py tests/test_story_chapter_workflow.py` 通过 28 项（20.54 秒）。同组 `-p vaultguard` 并行工作树中观察到真实库时间戳变化两次，原地结果不能证明隔离，独立副本验证由主任务汇总。
- GREEN　`npm --prefix frontend run build` 后运行 `npm --prefix frontend run test:browser -- blueprint-workflow.spec.ts chapter-plot.spec.ts -g '来源工作流|左侧独立剧情图入口|自动打开剧情编排'`，3 项通过（54.7 秒）。使用临时工作区与本机协议桩，覆盖 V1 蓝图、O1 提纲的来源和实际模型输入，逐一确认 V3 后才允许生成正文，由作者转存既有候选、跨会话审稿、勾选证据段落、保存工作副本、再送审并确认生成修稿、逐段选择后写入、回查原图已应用、从交付预检返回蓝图。联调中按右侧剧情图停靠后的窄屏实际操作展开章节目录，保留刷新和每一处来源校验。未访问付费 Provider。
