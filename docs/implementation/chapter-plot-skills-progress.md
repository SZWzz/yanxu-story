# 章节剧情图的 Agent 与技能进度

## P0　行为契约

- 2026-12-30 先运行 `.venv/bin/python -m pytest -q tests/test_story_skill_consolidation.py -k 'plot or consolidated or declaration' --tb=short`，3 个用例失败，缺少编排技能及路由元数据。
- `.venv/bin/python -m pytest -q tests/test_agent_plot_tools.py --tb=short` 先验证工具注册和规划指令缺失，2 个用例失败。追加 `-k 'batches or authority'` 复现 `unknown StoryIDE agent tool: stage_plot_graph`，2 个用例失败。
- 契约将建图批次、候选交审、局部修改建议和作者最终确认分开。首次建图限定宿主会话和回合。差异读取与建议限定服务端绑定的图和选区。确认不属于模型工具。

## P1–P2　技能、工具与事件

- 使用同一个 PlotService。模型只读已绑定的图，提交带版本的完整批次快照，以服务端项目、会话、回合作为权限边界。图交审和建议按会话模式展示审批预览，不提供采用和起草权限。
- 编排技能包含真实工具参数、场景因果、局部重推及分支汇合。同步导航、规划、写作与审稿技能及其路由指纹。新增工具声明、路由、能力目录、紧凑协议和独立规划指令。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_plot_agent_planning.py --tb=short` 先定位正式执行计划仍发送旧方向问答的提示，修正后 3 项通过。脚本流经过实际 AgentService，对已采用及缺蓝图两种来源验证首批、续批、待审事件发出前已有对应版本，回合成功结束，不生成正文或等待审批以外的交互。未连接真实模型。

## P3–P5　改图、确认版与分支

- 用例覆盖修改详情、作者修改与锁、请求重推仅生成提案、未绑定章目标、拒绝伪造授权与越阶段操作。起草阶段独立使用确认快照及写作技能。剧情工具拒绝在起草阶段读取整图。
- 初次工具目录回归发现紧凑协议超过 35 组及 11,500 估算令牌。复用章节暂存组并精简委派工具描述，保留既有检查限额。范围清单新增带未披露人物的场景，作者档可读、POV 档拒绝。执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_tool_scope_inventory.py tests/agent_runtime/test_compact_tool_wire.py tests/test_agent_skills.py tests/test_agent_narrative_tools.py tests/test_agent_settings_v2.py --tb=short`，78 项通过。另复跑 `tests/agent_runtime/test_core_service_flow.py -k four_discovery`，2 项通过。

## P6　打包与回归

- `.venv/bin/python scripts/skill_package_install_proof.py --evidence /tmp/plot-skill-wheel.json` 通过。临时构建并安装 wheel 后，从工作区之外读取全部内置技能、正文参考与三份剧情编排参考。83 份资源和源文件一致。
- 以下各组分别采用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard … --tb=short`。分组有重叠，不合计。均未访问真实书库。
  - `tests/test_agent_plot_tools.py tests/test_plot_agent_planning.py tests/test_agent_blueprint_tools.py tests/test_agent_skills.py tests/test_story_skill_consolidation.py` 通过 74 项。补齐未绑定章目标、提案多选、ask 缺审批记录的保护，验证 full 也遵从 no_write 和 no_candidate。
  - `tests/test_agent_plot_tools.py tests/test_plot_agent_planning.py tests/test_agent_skills.py tests/agent_runtime/test_compact_tool_wire.py tests/test_agent_creation_guidance.py tests/test_agent_links.py` 通过 92 项。补齐发现工具的能力 ID，已采用版优先，起步引导纳入确认环节。
  - `tests/agent_runtime/test_tool_discovery.py tests/test_tool_access_acceptance.py tests/test_story_skill_consolidation.py tests/agent_runtime/test_agent_tool_router.py tests/test_agent_tool_contracts.py tests/test_multi_agent_overhaul.py` 通过 353 项。
- 用户可用提案 ID 或唯一的《提案标题》选稿。模型读取最近一页最多 50 份候选摘要，更早的版本可由作者在蓝图或编排界面指定。建图回合只发候选，正文仍需作者确认走向，应用另行确认。
- 回归检查发现新增剧情词条覆盖了旧的“故事走向”匹配。先复现旧词无对象域，再合并两组词条。按上述 vaultguard 命令复跑 `tests/test_agent_plot_tools.py tests/agent_runtime/test_agent_tool_router.py tests/agent_runtime/test_tool_discovery.py tests/agent_runtime/test_compact_tool_wire.py tests/test_plot_agent_planning.py`，294 项通过。新工具、审批预览、路由和指令相关文件的 Ruff F601、F401、F821 检查通过。

## P6　作者确认后的提交恢复

- 通过真实的临时 AgentStore 在提交入库、创建回合前中断。首次执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_plot_dispatch_recovery.py --tb=short` 复现 9 项失败。另用 `-k public` 复现两个普通消息入口能抢占或重试保留请求号。
- 按会话和确认 ID 查原提交与回合。有效租约继续等待，失败或取消退回作者复核，过期租约及失联的正文任务保留未知结果。读取图只核对任务。尚无提交的确认可按原操作号重发，普通消息入口无权占用起草请求号。
- 使用同一条带 vaultguard 的命令，先合并运行恢复测试、`tests/test_plot_dispatch.py` 和 `tests/test_chapter_plot_host.py`，54 项通过。补齐取消传播和未知回执重试场景后，合并运行恢复测试、`tests/test_agent_submissions.py` 和 `tests/test_submission_turn_contract.py`，44 项通过。两次均未碰真实资料库。仅使用脚本模型。

## P10　让作者用三种方式读同一场戏（2026-12-31）

- 更新 `story-plot` 至 1.4，建图和局部重推共用写法。顺读时，`action` 讲人物为何这样选，紧接着的 `outcome` 交代后果。全章只看标题和结果也能跟上情节，结果建议写在 20 字内，旧图缺失时依次看行动或目标。关系图用 `reason` 点明具体前因、呼应或对照。没有关联就保留顺序。三种视图都不增加剧情字段、模型调用或路线。
- 明确全章第一场不填连线原因，续批仍可呼应此前场景。跨章首场和末场延续原有交接规则。重推只处理选区，沿用版本、锁定、审查和作者确认规则。示例覆盖连续两批和分支，测试把两批示例送进临时库，核对保存的标题、行动、结果及跨批呼应。
- 先运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_skill_consolidation.py tests/test_agent_plot_tools.py tests/agent_runtime/test_compact_tool_wire.py -k 'teaches_one_readable_scene or example_batches or guidance_requests_author_readable or keep_scene_and_snapshot' --tb=short`，7 项失败，实施后 7 项通过。补充区分全章开头和续批开头的检查，先在建图提示中复现缺失，随后补齐。完整工具声明的估算曾达 11,504，缩短说明后为 11,489，保留 11,500 的原上限。
- 回归命令为 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_skill_consolidation.py tests/test_agent_plot_tools.py tests/test_agent_plot_scenes.py tests/test_agent_skills.py tests/test_plot_agent_planning.py tests/agent_runtime/test_compact_tool_wire.py tests/test_agent_plot_continuity.py tests/test_agent_tool_contracts.py tests/test_plot_argument_repair.py --tb=short`。155 项通过，vaultguard 未检测到真实资料库访问。没有调用真实模型。
- `.venv/bin/python scripts/skill_package_install_proof.py --evidence /tmp/p10-story-plot-wheel.json` 通过，安装后能读取剧情技能及参考页，84 个技能文件与源码一致。对本次涉及的五个 Python 文件运行 `.venv/bin/ruff check` 通过。
