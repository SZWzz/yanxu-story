# StoryIDE 开发档案

更新：2026-10-05。本文是开发事实、当前状态、未闭合问题和决策记录的唯一维护入口；一般后续改进候选统一记在 [FUTURE_WORK](FUTURE_WORK.md)。
专项计划继续分列，见[计划索引](superpowers/plans/README.md)；产品边界见 [PRODUCT](../PRODUCT.md)，工程规则见 [AGENTS](../AGENTS.md) 与 [RTK](../RTK.md)。

## 当前状态

SQLite + sqlite-vec 当前状态（2026-10-05）：向量检索选型研究、隔离合成实验、收益报告与 SV00–SV09 详细计划已登记；SV00–SV09 全部待实施，未改生产检索路径、数据库结构或项目依赖。研究与实验边界见 DEV-20261004-040/041，执行计划见 DEV-20261004-045。

Agent 输入区改造当前状态（2026-10-05）：作者启动 [Agent 对话与输入区交互重整方案](superpowers/plans/2026-10-05-agent-composer-experience-plan.md) 的实施目标。阶段 A–F 已完成；生产构建和 136 项浏览器门通过，Composer/Agent 聚焦回归通过。只读复审提出的目标绑定、压缩恢复与幂等、删除计数、POSIX 路径判定问题已修复并有聚焦回归。全量 Vitest 与 Python 守卫仍有项目级或 Windows 环境失败，证据和边界见 DEV-20261005-005。工作留在 `codex/agent-composer`，未提交或推送；原工作区的 SQLite 向量检索改动未触碰。

### DEV-20261005-005 — Agent Composer 阶段 E–F、复审修正与整体验收

日期 / 实施者：2026-10-05 / Codex。依据：作者明确要求开启目标模式并实施完整 Agent 对话与输入区方案，产品约束见计划正文。

改动范围与原因：阶段 E 完成每请求思考强度传递与 Provider 能力校验、仅返回安全 descriptor 的项目 Skill 目录和服务端 fingerprint 复核、作者确认的上下文压缩预览/检查点、schema v10 增量迁移及 Agent 压缩表备份登记。压缩检查点只改变后续模型读取路径；完整原始会话历史、时间线和恢复来源继续保留。阶段 F 更新过时浏览器交互定位器以匹配 `/` 命令与 `+` 文档导入，并修复窄屏弹窗以视口全宽计算导致的溢出：390px 视口中旧弹窗右沿达到 421px，现改为跟随输入区宽度、最大 28rem。回合事件 golden 同步普通回答不再产生 `artifact_staged` 的既定语义。

验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run build` → typecheck 与生产构建通过，Vite 转换 1869 个模块；存在既有大 chunk 提示。设置 `STORYIDE_PYTHON=<REPO>\\.venv\\Scripts\\python.exe` 后，`npm --prefix frontend run test:browser -- --reporter=line` → **136 passed / 0 failed**（Chromium、Windows、Playwright 自建临时 vault，约 5 分钟）。追加恢复/路径修正后，`npm --prefix frontend test -- --run src/components/ui/ComposerAutocomplete.test.tsx src/components/ui/PromptBar.test.tsx src/features/agent/Composer.test.tsx` → **54 passed**；`npm --prefix frontend run build` 再次通过 typecheck 与生产构建（1869 个模块）。较早的前端复审聚焦套件 → **125 passed**，Composer 文件独立 → **37 passed**。最后一次完整 Vitest（在追加恢复/路径修正前）`NODE_OPTIONS=--no-experimental-webstorage npm --prefix frontend test -- --reporter=dot` → **1206 passed / 4 failed（1210 total）**：未改动的 `src/design/token-guard.test.ts` 有两条设计 token 失败；全量并行运行中 Composer 的一条 `@` 搜索测试超时，但该文件独立 37/37 及前述聚焦套件通过；另有两条未改动 `StoryPanel.test.tsx` 异步加载断言失败。Agent 后端复审回归 `tests/test_agent_context_compression.py tests/test_agent_workflows.py` → **33 passed**，`tests/test_agent_contracts.py tests/test_http_agent_router.py` → **28 passed**；项目删除计数新增用例 → **1 passed**，删除门文件整体 **9 passed / 4 failed**（4 条失败均为 Windows `WinError 1314` symlink 权限，未到产品断言）。此前 Agent/schema 聚焦回归 `tests/test_agent_context_compression.py tests/test_agent_tasks.py tests/test_agent_artifacts.py tests/test_agent_event_recovery.py tests/test_agent_p08_checkpoint.py` → **102 passed**；`tests/test_backend_bootstrap.py` → **24 passed**；早前工作流/上下文/API/契约/Skill 聚焦套件 **90 passed**，stub Provider 套件 **87 passed**。回合事件守卫 `tests/test_run_turn_phases.py::test_run_turn_phases_keep_the_same_event_sequence_and_terminal` → **1 passed**。

全量 `PYTHONPATH=tests <REPO>\\.venv\\Scripts\\python.exe -m pytest -q -p vaultguard` 在本轮复审修正前完成：**25 failed / 2833 passed / 13 skipped**（505 秒）；vaultguard 明确 `clean`，未有测试触碰 worktree 的 `data/.storyide`。修正后的相关 Python 用例已聚焦复验，但没有重跑完整 Python 守卫。全量失败类别为 Windows 环境缺少 `printf` / `cat` / `sleep`（4 项）、symlink 用例无 `SeCreateSymbolicLink` 权限（10 项）、Windows `icacls` 无法为 P10 单元测试收紧临时 key 文件 ACL（1 项；真实 Provider canary 未执行）、以及既有故事面快照/约束差异（故事资料槽位 4→5、story-record 路由数 72→97、Docker clean-checkout 文件清单、三项 story knowledge、两项 story backup inventory、一项 story rule sync projection）。两项 story backup inventory 指向既有 `project_relation_types`、`story_*_profiles` 等表未登记；Agent 压缩表已经登记，Agent 的 checkpoint 备份/删除守卫通过。

未做 / 风险 / 阻塞：未运行 author-gated 真实 Provider canary，未触碰 live vault；浏览器门使用临时 vault。没有修复无关的设计 token、故事资料/路由快照、旧规则同步、Docker 清单或 Windows symlink/ACL 环境失败。服务 `127.0.0.1:8765` 属于原主工作区，本轮未重启或覆盖。所有实现保留在 `<WINDOWS_PATH>` 的 `codex/agent-composer` worktree，未暂存、提交或推送；主工作区 SQLite/sqlite-vec WIP 未触碰。

退出条件逐项结论：普通回答、折叠执行记录、仅在实际有草稿时展示的待审阅产物，Codex 风格 `/`、`@`、独立目标模式、蓝图引用、`+` 文档导入、思考强度、项目技能与作者确认压缩均已实施。Feature-focused 前后端回归、启动门和完整浏览器门通过；全量单测和全量 Python 守卫存在上述残余项目级失败，不能表述为全仓全绿。

代码复审结论与修正：只读复审发现 `/` 目标模式未传入服务端产物绑定、重挂载后压缩操作不可恢复、重复确认不幂等、项目删除计数漏记压缩表，以及 POSIX 路径可能触发 `/` 菜单。现已补入稳定 `target_selection`（服务端按当前项目解析 chapter/document，校验重写引用匹配并将目标写入回合上下文）、最新可恢复压缩操作查询与 Composer 恢复、运行中操作的状态刷新、同一压缩确认幂等、项目删除行数登记以及 slash 命令候选过滤；相应 RED/GREEN 聚焦回归记录见上述命令。复审跟进确认这些问题均已闭合，未发现明显遗留项。

提交或未提交状态：未暂存、提交或推送。

### DEV-20261005-003 — Agent Composer 阶段 A–C

日期 / 实施者：2026-10-05 / Codex。依据：作者启动 Agent 输入区完整方案的实施目标；方案范围、产品边界及阶段门见上方链接。

改动范围与原因：阶段 A 将普通回答留在时间线，隐藏重复 `assistant_answer` 产物卡，并把工具调用放进每回合默认折叠的执行记录；阶段 B 加入 `/`、`@` 语义弹窗、键盘/IME 保护、工作流与产物目标分组；阶段 C 新增项目隔离且限量的 `GET /api/agent/context-suggestions`，支持项目文档、章节、角色、世界、世界规则、地点、其他实体及本书/章节蓝图。文档和结构化对象使用稳定来源 ID；服务端从当前项目重新解析资料。蓝图建议标明 `empty`、`adopted`、`legacy`、`external-change`，空蓝图不可选，旧版与外部变更选择后仍由 context preview 绑定当前内容指纹、采用版本和章节版本。`@` 选中资料显示可移除标签并随 context preview 进入请求；高级自动参考范围保留在 `@` 菜单中。

验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend test -- src/services/agent.test.ts src/features/agent/Composer.test.tsx src/components/ui/ComposerAutocomplete.test.tsx src/components/ui/PromptBar.test.tsx` → **93 passed**；`npm --prefix frontend run typecheck` → exit 0。以 `<REPO>\.venv\Scripts\python.exe`（Python 3.12，工作目录为当前隔离 worktree）运行 `tests/test_http_agent_router.py tests/test_agent_context_scope.py tests/test_agent_blueprint_tools.py tests/test_story_blueprint_operations.py tests/test_document_workspace.py` → **173 passed / 2 failed**。两条失败均在既有 symlink 测试创建符号链接时收到 `OSError: [WinError 1314] 客户端没有所需的特权`，未运行到产品断言；剩余相关路由、蓝图、文档与上下文用例通过。工具/产物 A 阶段此前聚焦回归为 **122 passed**，时间线和弹窗前端聚焦回归通过；以上不是全量项目验收。

未做 / 风险 / 阻塞：`+` 直接文档导入、思考强度显式参数、项目 Skill 安全目录、上下文摘要预览/确认与完整方案的全量前后端/浏览器门尚未实施。Windows 当前进程不具备建立 symlink 的权限，故 `test_document_workspace.py` 全量结果有两项环境失败。未调用真实 Provider canary，未触碰 live vault。方案文档本身在隔离 worktree 中仍为未跟踪文件；没有 staging、commit 或 push。

退出条件逐项结论：普通答案/执行记录/待审阅产物分离，`/` 与 `@` 弹窗、目标模式、项目资料检索及蓝图当前版本上下文已接线并有聚焦回归。阶段 A–C 达到各自代码与聚焦验收；完整目标尚未达到，不能声明整项方案完成。

下一步：阶段 D 的文档导入在 DEV-20261005-004 收口；继续阶段 E 与 F，不从本记录推断整项方案已经验收。

### DEV-20261005-004 — Agent Composer 阶段 D：文档导入

日期 / 实施者：2026-10-05 / Codex。依据：作者明确要求启动完整 Agent Composer 方案实施；阶段 D 遵守既有项目文档导入流程。

改动范围与原因：`+` 直接打开 Markdown 文件选择器，格式接受范围与文档树一致；复用项目作用域 `runImport` / `importBatch`，不走图片媒体上传。前端对齐服务端 500 文件/批次和每文档 2 MB 上限；格式、超限、读取失败、名称冲突、部分成功和结果未确认均逐项呈现。成功登记的文档以 `document:<id>` 稳定来源 ID 加入本次 `@` 标签，冲突或失败项不会被引用；文件选择取消和导入失败保留原草稿。显式 project id 防止项目切换后回写另一项目的文档树状态。

验证命令 / 环境 / 结果 / 证据：先加 Composer 导入 RED 用例，运行 `npm --prefix frontend test -- src/features/agent/Composer.test.tsx -t "composer document import"` → 2 failed，均因 Composer 尚无“上传文档”入口。实现后同组用例覆盖成功导入、选择取消、名称冲突/无效格式/超限逐项显示、导入失败保留草稿；`npm --prefix frontend test -- src/services/documents.test.ts src/features/agent/Composer.test.tsx src/components/tree/DocumentTree.test.tsx src/state/tree.test.ts src/components/ui/PromptBar.test.tsx` → **132 passed**。`npm --prefix frontend run typecheck` → exit 0；`git diff --check` → exit 0。

未做 / 风险 / 阻塞：没有运行浏览器文件选择端到端测试；浏览器原生文件选择器在 Vitest 中以 input change 模拟，交互仍待阶段 F 实际门覆盖。导入网络断连视为结果未确认，界面提示刷新并核对，未盲目重试。没有调用真实 Provider 或触碰 live vault。

退出条件逐项结论：`+` 已变为直接文档导入；成功引用、项目作用域、取消保留草稿与失败/冲突/格式/大小反馈已有前端回归。阶段 D 代码与聚焦验收完成；阶段 E/F 未完成，整体目标保持进行中。

提交或未提交状态：所有修改保留在 `codex/agent-composer` 隔离 worktree；未暂存、提交或推送，主工作区的 SQLite 向量检索 WIP 未触碰。

下一步：实施阶段 E，先沿请求契约、Provider 思考能力、SkillRuntime 与持久化上下文路径写失败测试，再实现每请求配置及作者确认的压缩检查点；最后进行阶段 F 验收。

### DEV-20261005-002 — B14 全量浏览器失败闭环与验收收口

日期 / 实施者：2026-10-05 / Codex。依据：作者授权改动代码，并选择将目标扩为修复 DEV-080 原列的全部 22 个全量浏览器失败；蓝图资料引用缺失时只允许从本地待编辑副本移除，仍须保存并由作者明确采用。

改动范围与原因：补齐 B14 此前缺少的浏览器恢复闭环：旧 API 更新章节目标、全书蓝图改版导致提案 stale、删除被引用资料后移除缺失引用、provider timeout 与 `invalid_model_output` 显示精确错误并重试原失败运行。服务 `frontend/src/services/story.ts` 新增 Narrative run recovery state/read/retry-and-run：重试使用原 run 与 idempotency key，响应不确定时仅 GET 核对，不盲目重 POST；`ChapterWorkflowPanel` 显示精确错误码并提供受控的「重试最近一次」。`BlueprintReferences` / `BlueprintEditor` / `BlueprintWorkspace` 只从本地缓冲移除缺失实体引用；保存不改 current，只有作者另行采用才更新当前版本。`story_blueprint_service.py#_draft_freshness` 按读取时的当前 book revision 计算旧章节提案 freshness，不写库。全量 Python 守卫又发现两项直接相关缺口：新蓝图工具未归入小说扩展、`stage_blueprint_proposal` 未要求审批/journal；修复为 `blueprint.*` 归 `novel` 扩展，提案工具通过 requires-approval operation journal 网关执行。未新增 adopt Agent 工具。

RED 证据：book revision freshness 新测试先失败（旧提案仍显示 `fresh`）；缺失引用浏览器用例在缺少「移除」操作处失败；timeout 与 invalid-output 两个浏览器场景都已先断言服务端精确错误码，再因 panel 缺少「重试最近一次」入口而失败；前端 retry service 测试在实现缺失时失败；扩展归属与 journal 两条现有守卫修复前 **2 failed**。对应 GREEN 见下列聚焦与完整门结果。

验证命令 / 环境 / 结果 / 证据：系统 Node **v26.8.1** 跑 Vitest 时需 `NODE_OPTIONS=--no-experimental-webstorage`（否则 Node 内建 localStorage 与 jsdom 冲突，出现 `Cannot read properties of undefined (reading 'clear')`）。`NODE_OPTIONS=--no-experimental-webstorage npm --prefix frontend test` → **1181 passed / 1 failed**；唯一失败 `frontend/src/design/token-guard.test.ts` 指名 `frontend/src/features/story/entity-timeline/EntityTimelineSection.tsx:text-amber` 与 `frontend/src/features/story/relation-types/RelationTypeManager.tsx:divide-y`。`npm --prefix frontend run build`（含 typecheck）→ exit 0；仅有既存大 chunk 提示。前端受影响聚焦命令 `npm --prefix frontend test -- --run src/services/story.test.ts src/features/blueprint/ChapterWorkflowPanel.test.tsx` → **63 passed**；`BlueprintReferences`/Editor/Workspace 测试 → **24 passed**。

后端 RED/GREEN：新扩展/journal 守卫在修复前 **2 failed**，逐项为 `read_blueprint`/`stage_blueprint_proposal` 无 extension，及 `stage_blueprint_proposal` 未进入 journal；修后 `.venv/bin/python -m pytest -q tests/agent_runtime/test_extensions_and_flows.py tests/test_agent_p08_checkpoint.py tests/test_agent_blueprint_tools.py tests/test_agent_tool_registry.py` → **36 passed**。蓝图 freshness/proposal 回归 `.venv/bin/python -m pytest -q tests/test_story_blueprint_source_proposal.py tests/test_story_blueprint_service.py tests/test_agent_blueprint_tools.py` → **32 passed**。

浏览器门使用项目 Python 3.12、Playwright Chromium 153.0.8010.12、本地 stub 和独立临时 vault。B14 六份 spec（`blueprint-workflow.spec.ts blueprint-recovery.spec.ts blueprint-provider-recovery.spec.ts chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts`）→ **21 passed / 0 failed**；完整 `STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser` → **136 passed / 0 failed**（3.0 分钟），dist 新鲜度门通过。DEV-080 中全部 22 个历史失败现在均通过；provider 行为由本地 stub 证明协议，不代表真实 Provider 质量。

全量 Python `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` → **12 failed / 2820 passed / 13 skipped / 1 warning**（202.21s）；vaultguard 明确 clean。两项原蓝图失败已消失。剩余失败完整名称及当前原因：

* `tests/test_agent_store_schema_split.py::test_the_built_database_shape_is_unchanged`：构建数据库与 Agent schema golden 不同。
* `tests/test_agent_tool_scope.py::test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces`：夹具断言四个规则文档槽位，实际有五个。
* `tests/test_http_story_records_router.py::test_story_record_routes_live_in_a_main_independent_router`：断言 72 条路由，实际 97 条。
* `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`：唯一命中本轮文件 `frontend/browser-tests/blueprint-provider-recovery.spec.ts`；它按共享工作树约束保持未暂存/未入索引。
* `tests/test_run_turn_phases.py::test_run_turn_phases_keep_the_same_event_sequence_and_terminal`：取消场景 observed 将 `execution_plan` 放在 `run_cancel_requested` 前；provider stream 日志有连接拒绝。
* `tests/test_story_knowledge.py::test_structured_story_records_are_appended_to_author_rule_documents`：临时 `世界.md` 不存在。
* `tests/test_story_knowledge.py::test_story_rule_documents_use_chinese_values_and_accept_chinese_manual_values`：世界规则文档未出现预期 `（类型：世界）`。
* `tests/test_story_knowledge.py::test_story_delete_is_bidirectional_for_entities_world_and_relationships`：删除响应缺少 `content` 键。
* `tests/test_story_navigation.py::test_every_project_scoped_table_is_backed_up_or_registers_a_reason` 与 `::test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory`：若干既有项目表未登记备份理由；这两条在蓝图改动前的记录中已出现。
* `tests/test_story_rule_sync_projection.py::test_sync_projection_matches_the_pre_refactor_baseline`：projection 与 golden 不同，含 `守护着` 关系类型不支持、世界文档缺失。
* `tests/test_vault_note_modules.py::test_templates_lists_and_renders`：无效日期格式 `{{date:%Q}}` 被渲染成 `Q`。

除 COPY 守卫新命中的未索引浏览器文件外，上述 11 个残余失败均在旧开发记录中出现，未删除或 skip 测试换绿。`docker compose config --quiet` → exit 127，`zsh: command not found: docker`。`.venv/bin/python scripts/docs_anchor_check.py` → exit 0：2899 个引用，804 OK、419“无从判断”、1676 上游不可核对；`--show-unverifiable` 将 419 项分为 177 无可归属标识符、121 同行已被另一格认领、79 名称不在被引行/区间、40 名称不在文件、2 空行。按仓库规则，“无从判断”不算通过。`git diff --check` 与 `git diff --cached --check` 均 exit 0。未触碰 live vault，未运行真实 Provider canary；保留作者与蓝图执行线现有 staged/unstaged 变更，不暂存、不 commit、不 push。

退出条件逐项结论：原 22 项浏览器失败全部关闭；B14 专项 21/21、全量 136/136；B14 步骤 1–4、B02 marker/恢复与方案第 3 节完成判据已按证据勾选。全量前后端套件的未闭合 baseline、COPY 守卫与 Docker 环境限制全部公开记录；不将整体仓库测试描述为全绿。验收材料见 `docs/implementation/blueprint-acceptance.md`。

提交或未提交状态：没有新增 stage/commit/push；共享工作树中既有 staged/unstaged WIP 原样保留；`frontend/browser-tests/blueprint-provider-recovery.spec.ts` 与作者的 sqlite-vec probe 保持 untracked。

下一步：B14 验收收口完成。剩余 Vitest 色板守卫、11 个既有 Python 失败、COPY 索引状态与 Docker 命令可用性属于单独跟进项，不阻挡已通过的浏览器目标。

### DEV-20261005-001 — 蓝图恢复闭环补充与 131 项浏览器门复验

日期 / 实施者：2026-10-05 / Codex。依据：作者授权修复 DEV-080 的全部 22 个全量浏览器失败，并继续蓝图 B14 验收交接。

改动范围与原因：补充蓝图草稿恢复的浏览器覆盖：页面关闭后重新打开仍恢复本地未保存文字；服务端已采用新蓝图时，旧基线保存被拒后本地文字保留且可比较；章节保存响应迟到时，不覆盖另一章节的新本地稿。冲突用具名临时项目隔离，避免测试修改默认项目状态。迟到回执场景先以 RED 单测复现 `dirty=false` 且已有 `serverDraftId` 的服务端草稿被 `seed()` 覆盖，再调整 `frontend/src/features/blueprint/editorDrafts.ts#useEditorDrafts.seed`：有本地脏稿、在途/未知操作或已保存的服务端工作副本时，基线读取不能替换作者内容；仅显式 `replace` 才允许替换。恢复 browser spec 现共 7 项，覆盖刷新、关页、切章、切项目、保存冲突、迟到 ack、unknown 回执。

验证命令 / 环境 / 结果 / 证据：Node 24.19.0、Playwright Chromium 153.0.8010.12、项目 Python 3.12；浏览器后端使用 Playwright 自建的 `storyide-e2e-*` 临时 vault。`npm --prefix frontend test -- src/features/blueprint/editorDrafts.test.ts src/features/blueprint/BlueprintReferences.test.tsx` → **16 passed**；新增草稿语义先经 RED（`editorDrafts.test.ts` 1 failed / 10 passed）再修为 11 passed。`npm --prefix frontend run typecheck` → exit 0；`npm --prefix frontend run build` → exit 0（Vite 1868 modules，`dist/.src-digest.json` 记录 250 个源文件；仅有既存大 chunk 提示）。B14 五份指定 spec（`blueprint-workflow.spec.ts blueprint-recovery.spec.ts chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts`）→ exit 0，**16 passed**。全量命令 `STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser` → exit 0，**131 passed / 0 failed**（2.8 分钟）；dist 新鲜度门通过。原 DEV-080 记录的 22 个失败全部通过，全量门没有新增失败。此前本任务已通过的后端聚焦回归为 130 passed 与 48 passed（命令见 DEV-082）；本轮全量浏览器用例也通过 IME、取消回合、provider unavailable 显式失败与重试用例。provider 失败/来源输入证据仍是测试桩或未配置分支，不代表真实模型质量。`git diff --check` → exit 0；`.venv/bin/python scripts/docs_anchor_check.py` → exit 0，但 2887 个引用中仅 792 个为 OK，419 个归入“无从判断”，1676 个为上游不可核对，故该结果不代表所有文档引用均已验证。

未做 / 风险 / 阻塞：B14 步骤 3 仍未全部闭合：旧 API 修改章节目标、book 改版和蓝图资料引用删除已有 API/单元级拒绝或显式缺失状态判据，但本轮未增加每种情形从浏览器触发并走到恢复结束的闭环；provider timeout 与 `invalid_model_output` 也有后端显式状态/合同测试，本轮全量浏览器只覆盖 provider unavailable/重试和回合取消，未实跑 timeout 与 invalid-output 的界面恢复路线。步骤 3 保持未勾，`docs/implementation/blueprint-acceptance.md` 不创建。真实 Provider canary、live vault 均未触碰；作者同期 WIP 原样保留。

退出条件逐项结论：原 22 个全量 browser failure 全部修复且 **131/131** 通过；B14 指定 browser 专项 **16/16** 通过；刷新、关页、切章、切项目、冲突、迟到 ack、unknown 只读核对及 IME/取消/provider-unavailable 有实际浏览器证据。B14 步骤 3 的目标漂移/book 依赖/删除资料与 timeout/invalid-output 尚缺端到端恢复证据，故不声称 B14 全部完成。

提交或未提交状态：没有由本阶段新增 staging、commit 或 push；保留共享工作树中此前作者和蓝图执行线的 staged/unstaged WIP，不触碰同期 WIP。

下一步：如继续收口 B14，先为章节目标/API 漂移、book 改版、删除资料、provider timeout 与 invalid output 补浏览器可见结果及恢复闭环；据实重跑专项与全量浏览器门后，再决定是否勾 B14 步骤 3 与创建验收材料。

### DEV-20261004-082 — B14 生命周期与深色键盘验收续接

日期 / 实施者：2026-10-04 / Codex。依据：作者明确授权改动代码，并将范围扩为修复 DEV-080 记录的全部 22 个全量浏览器失败；继续执行 `docs/implementation/blueprint-browser-handoff.md`。

改动范围与原因：修复候选审稿报告确认修稿时的来源核验：`backend/story_narrative.py#assert_chapter_review_revision_current` 继续比较被审章节的保存 CAS 基线；对于独立冻结的候选来源，则重新核验报告冻结的 source kind/id/hash/base body hash/body，不再误拿当前已保存章节正文与候选正文比较。新增回归验证原候选不变可确认、候选内容变化仍判 stale。浏览器补充项目切换时蓝图未保存字隔离与恢复、章节 POST 已落地但回执丢失后的 operation 只读核对（单次 POST、不盲重试），以及深色主题键盘路线：章节目录、表单编辑、保存/采用、打开资料引用、回到蓝图；覆盖焦点恢复、设置 pane 的 inert 与三种视口横溢检查。

验证命令 / 环境 / 结果 / 证据：Node 24.19.0、Playwright Chromium 153.0.8010.12、`.venv/bin/python` Python 3.12，浏览器后端使用临时 `storyide-e2e-*` vault。`npm --prefix frontend run typecheck` → exit 0。新增用例聚焦命令 `STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser -- blueprint-recovery.spec.ts blueprint-workflow.spec.ts --grep '切项目时|回执丢失|深色键盘路径'` → exit 0，3 passed。B14 指定专项命令（DEV-081 所列 5 份 spec）→ exit 0，13 passed。全量命令 `STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser` → exit 0，**128 passed / 0 failed**（2.7 分钟）；DEV-080 原列 22 个全量失败由 DEV-081 修复，当前全量再次确认全部通过。后端聚焦回归 `.venv/bin/python -m pytest -q tests/test_candidate_review_revision.py tests/test_candidate_goal_review.py tests/test_narrative_director.py tests/test_story_api.py` → 130 passed；`.venv/bin/python -m pytest -q tests/test_story_marker_promotion_api.py tests/test_story_receipt_transport.py` → 48 passed（同一实现阶段已完成）。

真实浏览器截图（浅色全书：`blueprint-book-empty-1280.png` 为 1280×720 空态，`blueprint-book-adopted-1280.png` 为 1280×720 采用态，`blueprint-book-768.png` 为 768×844，`blueprint-book-390.png` 为 390×844；深色键盘路线：`blueprint-keyboard-dark-1280x720.png`、`blueprint-keyboard-dark-768x844.png`、`blueprint-keyboard-dark-390x844.png`，分别为 1280×720 / 768×844 / 390×844）。深色截图在作者完成键盘采用与引用回退路线后实拍；在三断点读取真实 Chromium `documentElement.scrollWidth/clientWidth` 并核对蓝图面边界。视觉抽查截图未见横向溢出或界面互相覆盖。Provider 相关路径是本地测试 Provider 或未配置 Provider 的显式失败分支，来源冻结请求捕获为**桩证据**，不代表真实模型质量；未跑真实 Provider canary。

未做 / 风险 / 阻塞：B14 步骤 3 的完整组合判据仍开着；本阶段新增项目切换和 unknown operation recovery 证据，但关闭页面后重开、蓝图保存迟到 ack / 冲突，以及旧 API 目标更新、book 改版、资料删除、取消/超时/invalid output 的逐项恢复入口仍需按 B14 文本核齐。B14 步骤 4 的视口、主题、键盘、焦点 / inert 与真实截图证据已完成。全量 Vitest 的 DEV-081 未闭合项（token-guard 色板失败）未在本阶段重跑或修改。未读写 live vault、未调用真实 Provider canary；保留作者同期 WIP。

退出条件逐项结论：全量原 22 个 Playwright 失败当前 0 失败；B14 专项 13/13；B14 步骤 1、2、4 与 B02 / 第 3 节已勾选的判据有对应证据。B14 步骤 3 仍未勾，因此 `docs/implementation/blueprint-acceptance.md` 继续不创建。

提交或未提交状态：变更保留在共享工作树，未 commit、未 push、未 stage；未动作者同期 WIP。

下一步：补齐并实证 B14 步骤 3 的剩余生命周期 / 失效 / 错误恢复组合，然后只按实际通过情况更新该复选框；全部退出判据满足后再建验收材料。

### DEV-20261004-081 — 修复全量浏览器失败并重跑 B14 浏览器门

日期 / 实施者：2026-10-04 / Codex。依据：作者将范围扩展为修复 DEV-080 记录的全部 22 个全量 Playwright 失败，并继续执行 `docs/implementation/blueprint-browser-handoff.md`。

改动范围与原因：修正流已连接状态显示、章节创建请求明确发送空正文、同作用域蓝图刷新保留编辑器状态、输入区底部留白；更新答案行宽和诊断入口、章节选择、文稿导航、设置主题夹具等过期/脆弱的浏览器假设。第一轮修复后全量浏览器剩余 1 例：采用本章蓝图时 `contract.blueprint` 与 `contract.goals` 按服务契约更新，而正文 hash、当前 revision 和状态不变；参照 `tests/test_story_blueprint_adoption.py::test_adoption_is_metadata_only`，将验收拆成正文快照不变与新采用规划元数据存在两项断言。补齐 `ProjectShell.test.tsx` 的空蓝图提案/历史分页 mock，以及 `EntityScopeSections.test.tsx` 的名单添加/撤回回执 mock，避免异步测试触发缺失返回值。

验证命令 / 环境 / 结果 / 证据：Node 24.19.0；浏览器由 Playwright Chromium 153.0.8010.12 运行，后端用 `.venv/bin/python` 和临时 `storyide-e2e-*` vault。`STORYIDE_PYTHON="$PWD/.venv/bin/python" PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser -- blueprint-workflow.spec.ts` → exit 0，2 passed；B14 指定专项命令（`blueprint-workflow.spec.ts blueprint-recovery.spec.ts chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts`）→ exit 0，7 passed；全量同命令但不带 spec 参数 → exit 0，**122 passed / 0 failed**（2.4 分钟）。DEV-080 中列出的全部 22 个失败名称本轮均通过，失败原因仍按 DEV-080 的原始观测记载；第一轮剩余的章节 contract 断言问题也已消除。前端受影响聚焦回归 `npm --prefix frontend test -- src/services/story.test.ts src/features/blueprint/state.test.ts src/features/agent/Timeline.test.tsx` → exit 0，90 passed；`npm --prefix frontend test -- src/shell/ProjectShell.test.tsx` 首次 6 个未处理错误（缺 `fetchBlueprintDrafts` / `fetchBlueprintHistory` mock）→ 补齐后 exit 0，34 passed。生产构建与 typecheck 在同一实现阶段先前均 exit 0（DEV-080 之后的代码状态，1868 modules，dist 摘要 250 个源文件）；本次后续改动只涉及 browser spec、测试 mock 与本记录。

全量 Vitest 边界：最新 `npm --prefix frontend test` exit 1，**1177 passed / 1 failed / 0 errors**。唯一失败为 `src/design/token-guard.test.ts`，报告 `EntityTimelineSection.tsx: text-amber` 与 `RelationTypeManager.tsx: divide-y`。前一轮全量曾短暂报告 `StoryPanel.test.tsx > mounts the organization profile on organization records only`（期望宗旨 `守护王城`，读到空值），最新复跑该例通过。补 mock 后 `ProjectShell.test.tsx` 34 passed，`EntityScopeSections.test.tsx` 6 passed，整套 Vitest 不再有未处理异步错误。剩余色板失败涉及本轮未修改的组件；没有以删测或 skip 换绿。

真实浏览器截图（`frontend/test-results/`，均为全页原始 Playwright 截图，默认浅色主题）：`blueprint-book-empty-1280.png`、`blueprint-book-adopted-1280.png`（1280×720，全书空态 / 采用态）；`blueprint-book-768.png`（768×844，全书采用态）；`blueprint-book-390.png`（390×844，全书采用态）；`blueprint-chapter-1280.png`（1280×720，本章采用态）。它们证明了这些单次场景，不构成深色主题或完整键盘路线证据。模型相关浏览器用例只经过本地测试 Provider / 未配置 Provider 的明确失败分支；仍无 B14 步骤 2 所要求的 `workflow_source` / `plan_layers` Provider 输入捕获，不把桩输出写成真实创作质量。

未做 / 风险 / 阻塞：B14 的 AI 全书/本章提案完整浏览器路径与跨会话来源链尚未覆盖；刷新/切章外的项目切换、迟到 ack、冲突/unknown 浏览器恢复，深色主题完整截图与键盘走完目录/表单/采用/引用/回退，B02 marker dedup 与真实进程重启恢复仍缺浏览器证据。`docs/implementation/blueprint-acceptance.md` 未创建。未读写 live vault、未调用真实 Provider canary；保留作者同期 WIP。

退出条件逐项结论：DEV-080 原 22 个全量浏览器失败已全部清零；指定 B14 专项门及全量门通过；§3「专项 browser 门与受影响回归通过、全量失败边界如实交接且不把桩当真实 Provider 质量」已满足。B14 步骤 1–4 与 B02 遗留条款仍未满足，对应四项及一项复选框保持未勾；验收材料继续不创建。

提交或未提交状态：变更保留在共享工作树，未 commit、未 push；不改动作者同期 WIP。

下一步：补齐 B14 提案/冻结来源整链、生命周期与视口/主题/键盘证据，以及 B02 marker dedup / 重启恢复；按真实结果逐项关闭剩余判据。

### DEV-20261004-080 — B14 浏览器门实跑

日期 / 实施者：2026-10-04 / Codex。依据：`docs/implementation/blueprint-browser-handoff.md`、蓝图工作流计划 B14 与第 3 节完成判据、原 Plan B Task 6/7 的 B02 遗留条款。

**环境与准备。** 使用 Node 24.19.0（`<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin`）、项目 `.venv` Python 3.12.14、Playwright Chromium 153.0.8010.12。`npm --prefix frontend ci` exit 0（199 packages；npm 阻止了 esbuild/fsevents 安装脚本）；`.venv/bin/python scripts/vendor_assets.py` exit 0（5 个库，11.8 MB）；`npx playwright install chromium` exit 0；`npm --prefix frontend run build` exit 0，`dist/.src-digest.json` 记录 250 个 src 文件。浏览器配置自建 `storyide-e2e-*` 临时 vault，`AUTHENTICATION_ENABLED=false`；全程未读写 live vault，未调用真实 Provider。Agent 侧模型证据来自本地测试桩；不得视为创作质量证据。

**静态与前端单测。** `npm --prefix frontend run typecheck` exit 0。以 Node 24 PATH 执行 `npm --prefix frontend test` exit 1：1173 passed / 2 failed，并有 12 个未处理错误；两例为 `src/design/token-guard.test.ts`（色板守卫）和 `src/App.test.tsx`（provider 失败渲染），与 DEV-078 所记相同；另有 `ProjectShell.test.tsx` mocks 缺少 `fetchBlueprintDrafts` / `fetchBlueprintHistory` 导出，产生 12 个未处理错误。未修改产品代码处理这些失败。

**专项 browser 门。** 实际命令：

```bash
STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser -- blueprint-workflow.spec.ts blueprint-recovery.spec.ts chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts
```

exit 1，7 tests 中 4 passed / 3 failed。通过的是 `blueprint-recovery.spec.ts` 两例、`chapter-review-revision.spec.ts` 一例、`chapter-task-panel.spec.ts` 一例。失败：

* `blueprint-workflow.spec.ts >> 无模型：全书蓝图手工编辑→保存→采用，正文与正典都不动`：没有找到采用成功提示 `已采用。当前蓝图版本已更新；正文与章节状态未被改动。`；失败上下文里已显示当前蓝图采用版本与内容，但用例在提示断言处停止，其后正文 / 正典断言没有执行。
* `blueprint-workflow.spec.ts >> 本章蓝图：从真实目录建章→编辑→保存→采用，正文 revision/status 不变`：建章提示 `新建章节被拒绝：content must be a string`，未到达 `章节蓝图` 标题断言。
* `novel-workflow.spec.ts >> T20 §10.1 必跑链路 >> 建目录与文稿 → 手改保存 → 引用选段 → 成果 → 对比 → 精修 → 授权提交 → 刷新恢复 → 回收恢复 → Story Commit → 刷新`：回收恢复后等待精确按钮 `打开文稿` 超时 15 秒。

静态追踪确认建章失败经过 `BlueprintWorkspace.createChapter` → `createStoryChapter`（请求体只有 `status/title/note_path/operation_id`）→ `POST /api/story/chapters`（路由把缺失字段作为 `content=None` 传入）→ `DocumentService.create`，空目标文件因此抛出 `content must be a string`。这条浏览器失败与当前 UI/API 接线相符，不能当作过期断言。采用用例虽从失败上下文看到 current 已更新，但成功提示断言失败、后续正文 / 正典守卫未执行；本轮没有足够证据进一步归因。

为修正第二个 recovery 用例的夹具状态，`frontend/browser-tests/blueprint-recovery.spec.ts` 在切到甲/乙章后先点 `编辑蓝图` 再断言文本框（只改浏览器测试，不改产品）；聚焦命令 `STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser -- blueprint-recovery.spec.ts --grep '切到另一章再切回来'` exit 0，1 passed。专项门随后包含该修正并仍为 4/7。

**全量 browser 门。** 实际命令：

```bash
STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser
```

exit 1，122 tests：100 passed / 22 failed，用时 8.2 分钟。失败名与观察到的原因如下：

* 以下 13 例都等 `getByTestId('stream-status')` 显示 `已连接`，5 秒后仍为 `连接中`。这是共同观察到的 UI stream 状态，不足以归因到 provider 不可用：其中 approval/expiry/retry 等 spec 启动了隔离后端与本地测试桩。全量主 server 对未配置模型的 turn 请求另有 `ProviderUnavailable: 没有配置可用的 Agent 模型服务` 日志，但它不能解释隔离桩用例的连接状态失败。失败名：`agent-tasks.spec.ts >> the conversation creates a three-document task, links its session, and reviews a manual summary`；`agent-workspace.spec.ts >> a real turn streams once, fails honestly, and resumes from its cursor`；`agent-workspace.spec.ts >> switching tasks holds exactly one stream and stops using the previous one`；`agent-workspace.spec.ts >> the chosen task type is sent and becomes part of the turn record`；`approval-expiry.spec.ts >> 审批卡挂到过期：屏幕上收成一个说得出原因的显式状态，且什么都没落库`；`approval.spec.ts >> 作者按下拒绝之后 >> 拒绝之后那一笔既不执行也不再问，屏幕上也不留第二次批准的机会`；`approval.spec.ts >> 审批卡：批准之前一笔都不落库，点下去之后那条记忆恰好出现一次`；`artifacts.spec.ts >> reading and refusing to act on the Agent answer writes no file into the vault`；`cancel.spec.ts >> 进行中的回合：按下取消，服务端收下并停在「已取消」，不会被当成回答完成`；`retry.spec.ts >> Provider 不可达说清楚是哪一格，改回配置后点重试真的重跑成功`；`retry.spec.ts >> 服务端已接受但回执损坏时仍保留 request id 并幂等重试`；`retry.spec.ts >> 服务端已接受但返回 5xx 时仍用原 request id 核对结果`；`retry.spec.ts >> 首条消息连接中断后保留输入，并用同一请求快照核对重试`。
* `answer-typography.spec.ts >> 回复正文：15px 与一行 35–45 个中日韩字，都是量出来的`：实测 640px / 15px 得 43 字每行，断言上限为 42。`answer-typography.spec.ts >> 技术读数收在「技术诊断」里：默认看不见，展开才看得见，且没被删掉`：15 秒内没有出现 `/技术诊断/` 按钮。
* 上面专项门的两例 `blueprint-workflow.spec.ts` 也在全量门失败，原因相同：采用成功提示缺失；建章被 `content must be a string` 拒绝。
* `contrast-tiers.spec.ts >> F07 对比度分档：两个主题，每一档都量我自己那一格`：超时 180 秒。`entity-timeline.spec.ts >> author timeline waits for a chosen position and stays within narrow and wide layouts`：超时 30 秒。
* 上面专项门中的 `novel-workflow.spec.ts` T20 长链也在全量门失败：回收恢复后找不到精确 `打开文稿` 按钮，15 秒超时。`reading-column.spec.ts >> 阅读栏与稳定的输入区 >> 输入区在空态与工作态都贴底，距离同一档`：实测底部间距 12px，断言至少 16px。`settings-memory.spec.ts >> 主题：深色那一套令牌真的挂得上，并且活过一次刷新`：等 `.bg-canvas` 超时 30 秒。

**定点复核 stream 状态。** 命令 `STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser -- approval.spec.ts --grep '批准之前一笔'` exit 1（1 failed，5.4 秒）。该用例确实启动隔离后端、配置本地 Provider 桩；Playwright trace 记录其 `/events/stream` GET 收到 HTTP 200、`text/event-stream`，响应头用时 7.532 ms，但 UI 在 `stream-status` 断言时仍为 `连接中`。因此本轮证据更支持“流请求已响应而界面状态未切换”的问题；具体是客户端状态更新还是测试等待仍未定，不把缺 Provider 当共同根因。未因此改产品代码。

源码合同核对补充：`Timeline.streamLabel` 没有 `已连接` 分支；连接成功后的 `live + idle` 返回空字符串，`live + running` 才显示 `正在接收事件`。`streamAgentEvents` 在成功且有 response body 后回调 `open`，`useAgentStream` 将其写为 `live`。因此 13 个检查 `已连接` 的断言与当前 UI 文案不一致；但定点 trace / DOM 在断言时仍见 `连接中`，故只能确认断言文案过期，不能据此消除真实状态转换疑点或替换成仅检查 HTTP 200 的弱断言。

**浏览器截图。** 本轮实际生成的文件仅有三张：`frontend/test-results/blueprint-workflow-无模型：全书蓝图手工编辑→保存→采用，正文与正典都不动/blueprint-book-empty-1280.png`（1280×720，默认浅色，未采用全书蓝图空态）；`frontend/test-results/chapter-task-panel-章节任务按需显示当前目标，模型未配置时仍可打开文稿，390px-下不横向溢出/chapter-task-panel-desktop.png`（1600×900，默认浅色，章节任务面板桌面态）；同目录 `chapter-task-panel-390px.png`（390×844，默认浅色，窄屏任务面板且 Tab 已到章节选择控件）。全书采用后、本章蓝图、768px 与深色截图均未生成；失败门没有提供这些场景证据。

**后端与其余门。** `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` exit 1：13 failed / 2815 passed / 13 skipped（203.62 秒），vaultguard 输出 `clean`，没有测试触碰 `data/.storyide/`。失败节点及首要观察：

* `tests/agent_runtime/test_extensions_and_flows.py::test_every_registered_tool_is_claimed_by_one_extension`：`read_blueprint`、`stage_blueprint_proposal` 未归属 extension；`tests/test_agent_p08_checkpoint.py::test_every_mutating_tool_is_journaled`：`stage_blueprint_proposal` 未满足 journal/审批守卫。
* `tests/test_agent_store_schema_split.py::test_the_built_database_shape_is_unchanged`：构建出的数据库 columns / objects 与 golden 不同。`tests/test_agent_tool_scope.py::test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces`：夹具断言 4 份作者规则文档，实际 5 份。
* `tests/test_http_story_records_router.py::test_story_record_routes_live_in_a_main_independent_router`：预期 72 条路由，实际 97 条。`tests/test_run_turn_phases.py::test_run_turn_phases_keep_the_same_event_sequence_and_terminal`：取消事件顺序不同，观察为 `execution_plan` 先于 `run_cancel_requested`；该用例日志亦见 provider stream 连接拒绝。
* `tests/test_story_knowledge.py::test_structured_story_records_are_appended_to_author_rule_documents`：预期的临时 `世界.md` 不存在；`test_story_rule_documents_use_chinese_values_and_accept_chinese_manual_values`：正文缺少预期的 `（类型：世界）`；`test_story_delete_is_bidirectional_for_entities_world_and_relationships`：删除后的响应缺 `content` 键。
* `tests/test_story_navigation.py::test_every_project_scoped_table_is_backed_up_or_registers_a_reason` 与 `test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory`：项目作用域的新表未进入备份清单 / 未登记理由。`tests/test_story_rule_sync_projection.py::test_sync_projection_matches_the_pre_refactor_baseline`：投影与 golden 不同，报告 `守护着` 是 unsupported relation type，且世界文档为 missing。
* `tests/test_vault_note_modules.py::test_templates_lists_and_renders`：无效日期格式 `{{date:%Q}}` 被渲染成 `Q`，而断言要求保留原串。以 `--tb=short` 对以上 13 节点单独复跑，仍 13 failed；vaultguard 仍 clean。

`docker compose config --quiet` exit 127：`zsh:1: command not found: docker`。`.venv/bin/python scripts/docs_anchor_check.py` exit 0；DEV-080 写入后的复跑报告 2884 个锚点（789 OK、419 无从判断、1676 上游不可核对），其中“无从判断”不计为通过。`git diff --check && git diff --cached --check` 在 DEV-080 写入后 exit 0。

**退出条件与状态。** 计划 B14 四条、§3 专项 browser 门、B02 IME/selection/scroll/undo/marker dedup/重启恢复这 6 个复选框均保持未勾：专项 / 全量 browser 门未通过；B14 步骤 2 的完整链及 `workflow_source` / `plan_layers` 测试 Provider 输入捕获仍无 browser 证据；B14 视口 / 主题 / 键盘全矩阵未完成；B02 也缺 marker dedup 与进程重启证据（编辑器 IME、selection/scroll/undo 的部分用例虽在全量门通过）。因此没有创建 `docs/implementation/blueprint-acceptance.md`。不改产品代码；浏览器测试代码仅有上述 recovery spec 夹具修正。本次续审只补充源码追踪解释，没有重跑 browser gates。工作树里的既有 B00–B13 暂存内容与作者同期 WIP 保留；**未 commit、未 push**。下一步需先处理这些失败并补齐缺失 browser 覆盖，再重跑专项与全量门。

2026-10-04 蓝图收尾（DEV-20261004-079）：浏览器门第三次复现同一阻塞，另补一条服务面的整链守护。**阻塞（同一件事，连续第三轮）**：本轮再次跑 `npx playwright test --config playwright.chrome.config.ts blueprint-recovery.spec.ts blueprint-workflow.spec.ts`（系统 Chrome 通道、`STORYIDE_PYTHON` 指向 3.12 解释器、临时 vault），仍然是 `[WebServer] ERROR: [Errno 1] error while attempting to bind on address ('127.0.0.1', 4173): operation not permitted` —— 本沙箱**禁止任何进程监听端口**，与 Playwright Chromium 下载被挡（`Failed to download Chrome for Testing 153.0.8010.12`）、`scripts/vendor_assets.py` 外网 403 一起，构成 B14 六条判据的硬阻塞。这六条是：B14 场景 1–4、完成判据的「专项 browser 门」、以及 B02 挂在浏览器上的 IME/undo/重启验收（DEV-044 当初就写明留给 B14）。**补的守护（服务面，可跑）**：`tests/test_story_blueprint_adoption.py` 新增 `test_a_staged_proposal_is_never_adopted_by_itself_and_the_manual_copy_is_what_gets_adopted` —— 把 B14 场景 1 后半段（AI 提案 → 作者复制成手工副本 → 采用手工副本）的语义钉在服务层：暂存不改 current 且不动正文；复制出的是**另一份** manual 草稿、提案原样留在 `proposed`；采用只改规划，正文一个字节不动、提案仍在。文件 **9 passed**（vaultguard clean）。**这条不是新行为**：语义在 B07/B09 已经实现，所以它第一次跑就绿；为了不让它变成空断言，做了一次变异检查——用 `-p` 插件把 `BlueprintService.adopt` 换成 no-op 再跑，**7 failed（含这一条）**，说明它真的盯着采用这条路（不是靠断言常量过关）。**其余门复跑**：`scripts/docs_anchor_check.py` exit 0（本轮新增记录后重跑）。**交接（未闭合项只剩浏览器那六条）**：作者在有端口绑定能力、能装 Playwright 浏览器与 `frontend/public/vendor` 的环境里，按方案 B14 的命令跑 `STORYIDE_PYTHON=… npm --prefix frontend run test:browser -- blueprint-workflow.spec.ts blueprint-recovery.spec.ts chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts` 即可收口；两份新 spec 已过 `--list`（4 tests in 2 files）、`tsc`，且可访问名/文案逐条与源码核过（DEV-078），但**从未执行**。`docs/implementation/blueprint-acceptance.md` 按方案「仅完成时创建」仍未建。改动分范围已暂存，**未 commit、未 push**。

2026-10-04 蓝图收尾盘点（DEV-20261004-078）：除**六条必须真浏览器**的判据外，方案 B00–B14 全部勾完。**本轮最终门（全部实跑）**：`tsc --noEmit` exit 0；全量前端 vitest **1173 passed / 2 failed**（两例既有：`design/token-guard.test.ts` 色板、`App.test.tsx` provider 失败渲染）；`npm run build` exit 0（dist 摘要 250 文件）；全量后端 `pytest -q -p vaultguard` **91 failed / 2733 passed / 16 skipped**（比 DEV-067 少 1 例失败、多 13 例通过：`test_docs_anchor_check` 已修绿 + 本轮新增用例；91 例的族谱与 DEV-067 分类一致——provider/子进程环境族 80 例、作者漂移 11 例，无一是本方案文件）；`scripts/docs_anchor_check.py` exit 0；`git diff --check` 与 `git diff --cached --check` 均 exit 0。**仍空的 6 条（全部要真浏览器）**：B14 的四条场景判据、完成判据里的「专项 browser 门」、以及 B02 那条把 IME/undo/重启验收挂在浏览器上的条款。本沙箱**禁止监听端口**，本轮再次复现同一 error：`[WebServer] ERROR: [Errno 1] error while attempting to bind on address ('127.0.0.1', 4173): operation not permitted`（Playwright 自带 Chromium 也下不来：`Failed to download Chrome for Testing 153.0.8010.12`；`scripts/vendor_assets.py` 取外网库 403）。**把没跑过的浏览器用例的风险量了一遍（静态审计）**：`blueprint-workflow.spec.ts` / `blueprint-recovery.spec.ts` 里用到的每一个可访问名与文案——`workspace-status`、`blueprint-workspace`、`蓝图`、`全书蓝图`/`章节蓝图`、`尚未采用任何版本`、`新建章节标题`/`新建章节并打开蓝图`、`编辑蓝图`/`保存工作副本`/`采用此版本`、`创作前提`/`本章目的`/`走向说明`，以及三条提示文案（「工作副本已保存…」「已采用。当前蓝图版本已更新…」「已恢复你上次未保存的蓝图工作副本。」）——逐条回源码里核过，全部存在（`grep -rF` 命中）；两个 spec 也过 `playwright test --list`（4 tests in 2 files）与 `tsc`。**仍未执行**：这一条只是把「词儿写错」这类必红排掉，不等于场景通过。**未闭合项（与 DEV-071 的差异）**：DEV-071 列的非浏览器项（B06 步骤 3、B07 引用缺失/共享 body/建章回执、B09 两条、B10 两条、B12 段落合并）已在本轮 DEV-072…077 全部落地并勾选；现在只剩上面 6 条浏览器判据。`docs/implementation/blueprint-acceptance.md` 按方案「仅完成时创建」仍未建。**WIP/提交**：分范围已暂存（`git status --short`：74 A / 64 M / 1 AM / 1 ??，其中 `??` 是作者自己的 `scripts/sqlite_vec_benefit_probe.py`，未动）；**未 commit、未 push**。作者同期 WIP（AGENTS/RTK/PRODUCT/FUTURE_WORK/PROJECT_PLAN/plans README/sqlite-vec 两份实现文档与评测数据）保持原样。

2026-10-04 蓝图 B12 收口（DEV-20261004-077）：普通正文成果的段落合并入口按「服务端可证明的候选关联」把门。`features/agent/Artifacts.tsx` 的差异/应用面板现在：（a）始终写清应用范围（`artifact-scope`：「这里比较与应用的都是**整份成果**；段落级选择只在服务端证明这份成果关联到某个修稿候选时出现」）；（b）段落级选择只在成果 `source_manifest.draft_candidate_id` 有值时出现——候选 id **只从服务端 manifest 读**，绝不把 `artifact_id` 当候选 id 用（测试专门断言按钮文案含 `cand_9` 且不含成果 id `a1`）；有回调就按该候选 id 打开候选面板，没有回调就如实说明「段落级选择在候选面板里做」，不画假按钮；（c）没有关联时保持原样：`lineDiff`/`mergeRows` 的整份差异 + 「应用到目标文档」，**没有另写 diff 算法，也没有新授权通道**。**RED 证据（不是靠 import 失败）**：两例新测试先对着**HEAD 版本的组件**跑（把 `git show HEAD:frontend/src/features/agent/Artifacts.tsx` 放进工作副本）→ 2 failed（`expected … to contain '整份成果'`、`Unable to find [data-testid="artifact-paragraph-merge"]`），同一文件既有的 11 例照旧通过；换回新实现后 **13 passed**。全量前端 **1173 passed / 2 failed**（两例既有：色板守卫、App provider 失败渲染），`tsc --noEmit` exit 0。plan 勾选：B12「对普通Agent正文Artifact只有服务端可证明candidate关联时开放同一段落合并；无关联保留原type/lineDiff路径，主界面说明应用范围。UI不cast artifact_id成candidate_id；不另写diff算法或授权通道」与「3. 完成判据」里「候选先审不临时写正文，修稿新建候选且保留原来源，段落合并/人工采用复用既有能力」两条。

2026-10-04 蓝图 B10 收口（DEV-20261004-076）：request 指纹 replay 与两条前端「先让作者表态」。（a）`NarrativeStore.create_run` 现在为每条请求算一份**请求身份指纹**（kind/章/card/作者要求/story commit/预算/来源引用/上下文指纹，**不含**当前章节与实时库状态）并存进 run 私有 JSON：给了显式 `idempotency_key` 时先按它 replay —— 源或章节后来变了也返回**原来那次运行**，不拿变化后的来源另造一个 run；同一把 key 换参数 → `narrative_idempotency_conflict`，不再「找到旧行就返回」。没有显式 key 的自动路径保持原样（状态变了就是新 run）。（b）`WorkflowSourceSelection` 会核对「已选定的来源」是否还在服务端给的「仍基于当前正文」列表里，不在就显式报警（`workflow-source-stale`：重新选或清掉，**你写的要求不会被清空**）——409 之前就把选择摆回作者面前；选源本身仍然只预填。（c）`Composer` 新增「任务章 ≠ 浏览章」的显式选择：任务绑定的章来自服务端 `session.chapter_id`，浏览的章来自蓝图作用域（只有**显式在蓝图面上**选的那一章才算），不一致时给「切到本章任务」（服务端列表里真的有一条同章会话才画）与「新建本章会话」（`createAndOpen(projectId, title, chapterId)`，用真实 chapter_id 建会话）；同一章时不打扰。**RED→GREEN**：新增 `tests/test_narrative_run_idempotency.py` 3 例（replay-after-source-moved / 同 key 换参数 409 / 无 key 仍造新 run），其中 409 与 replay 两例先红 → **3 passed**；受影响后端回归（story_api/workflow_sources/两个 source binding/candidate review/narrative director/chapter workflow）**163 passed**。前端 `Composer.test.tsx` 新增 2 例（不一致给两个出口、一致不打扰）与 `WorkflowSourceSelection.test.tsx` 新增 1 例（过期来源报警）都先红 → 实现后 `features/blueprint`+`features/agent`+`shell` **286 passed（26 files）**，`tsc --noEmit` exit 0。plan 勾选：B10「新request校验白名单/项目/session绑定→source访问/status/hash→goals/current/dependency→持久freeze→排队；已有相同request先原始指纹replay…create_run的idempotency_key不同input fingerprint拒绝…」与「dispatch前复核source；dispatch后变化结果保留但stale；刷新/重启保留同冻结输入；frontend选源只预填，409保留请求文本并重新选择；任务章与浏览章不一致先明确新建/选择正确会话」两条。注：白名单/session 绑定/source 访问冻结/dispatch 前复核由既有 `StrictToolArgs` 工具边界与 `test_outline_source_binding.py::test_the_worker_refuses_to_dispatch_when_the_frozen_source_went_stale` 等覆盖（本轮未改）。

2026-10-04 蓝图 B09 收口（DEV-20261004-075）：`proposal_from_source` 落地，成果转提案这条路补齐。`BlueprintService` 新增 `proposal_from_source(*, target_ref, source_kind, source_id, source_hash, operation_id)`：**先按 `target_ref` 核对当前蓝图**（content_hash/采用版本/全书依赖任何一项不符即 409 `blueprint_stale`），**再去服务端读来源**；来源只在服务端读，模型/浏览器自带不了。能无损转的只有现有 run 输出协议里写明的字段：成功的 `direction` 成果 → 本章 `direction`，成功的 `outline` 成果 → 按行成为 `outline` 节拍，结构化 Agent 成果 → manifest 里那份合格 BlueprintContent；其他字段一律保留当前规划。读不到/不属于本章/不是成功成果 → `blueprint_source_unavailable`；hash 对不上 → `blueprint_source_stale`；普通正文、跨 scope、没有蓝图内容的成果 → `blueprint_source_not_convertible`（消息里直接让作者手工复制，UI 侧的复制入口是既有的「复制到工作副本」）。转换只写一条 `proposed` 草稿，同一 operation 幂等、异参拒绝。Agent 库与蓝图库仍是两个 owner：`BlueprintService(store, artifact_reader=...)` 只收一个**按 id 读**的回调，服务自己不跨库翻表。**RED→GREEN**：新增 `tests/test_story_blueprint_source_proposal.py`，9 例先全红（方法/注入点都不存在）→ **9 passed**；第一轮红里有两例是我的夹具写错（种子草稿本来就在列表里、草稿列表顺序），已按真实语义改成「没有多出草稿」，不是放宽断言。受影响回归（蓝图全家桶 + Agent 蓝图工具 + 工具/权限清单）**86 passed**。plan 勾选：B09「全书可用项目级无章会话…普通assistant文字不自动解析采用…`proposal_from_source`先冻结target_ref再按server source读取…」与「stage参数或输出不合格、timeout、取消、provider unavailable不创建完整可采用提案；已真实暂存但回执丢失按原operation核对…」两条。注：`proposal_from_source` 目前只有服务面与测试，**还没有 HTTP 路由/UI 按钮**——作者侧「按来源起草」走的是 B10 的提示词与来源选择流程，这一点在 DEV 里明写，免得被当成已接线。

2026-10-04 蓝图 B07 共享审稿 body（DEV-20261004-074）：把审稿可读主体从 Timeline 的 `<li>` 外壳里**抽成共享 body**。`features/agent/ChapterReviewReport.tsx` 现在导出两个：`ChapterReviewBody`（读报告那条路：取数、freshness、证据定位、候选 owner、修稿 CAS 全在这一份里，外壳由 `as` 决定）与 `ChapterReviewReport`（旧对话入口，`as="li"`，外壳与 testid 原样）——**没有第二份算法**：蓝图面直接挂 `ChapterReviewBody`（`BlueprintWorkspace` 的本章作用域，紧挨「本章成果」面板），`<div>` 外壳。于是「跨任务定位保留 identity（证据/候选都带原身份）、unknown 只核对、恢复残片不当成功候选」这些既有语义在蓝图面同样成立，因为它们本来就是同一个 body 的语义。**RED→GREEN**：蓝图面那例先红（`chapter-review-report` 找不到）→ 实现后 `features/blueprint`+`features/agent`+`shell` **283 passed（26 files）**；旧 `ChapterReviewReport.test.tsx` 全绿说明 `<li>` 外壳契约没变。实现过程中两例建章用例短暂转红，原因是本章面新挂了 body 而夹具没给报告桩——已把「没有报告」设为默认桩（不是放宽断言）。**证据**：全量前端 **1168 passed / 2 failed**（两例既有：色板守卫、App provider 失败渲染），`tsc --noEmit` exit 0。plan 勾选：B07「将审阅可读主体从Timeline <li> 外壳中抽为共享body…不复制算法…跨任务定位保留identity，unknown只核对，恢复残片不当成功候选」一条。未做（不属于本条）：成果列表里的候选/审稿 locator 在蓝图面仍不画「打开」按钮（`onOpenLocator` 没传就不画假入口），要按身份打开候选时现在可以直接用页面里那份共享 body。

2026-10-04 蓝图 B07 收口（DEV-20261004-073）：引用核对与建章回执两格补齐。（a）新增 `features/blueprint/BlueprintReferences.tsx` 并接进蓝图工作区：内容里的 `references`/`thread_plans` **按 id 逐条**用 `fetchEntity`/`fetchStoryThread` 核对，`chapter_notes` 按真实章节目录的 id 核对；还在的显示真名并可「到故事资料/到图谱」跳到**既有**管理面，删掉的显示「已删除（缺失）：<原 id>」，核对不到服务端时显示「没能到达服务端，引用没核对」而不是画成空。**不按名字找回**：测试里专门放了一条同名但不同 id 的记录，断言缺失行不会显示那个名字。（b）建章未知结果改为**先查原 operation 回执**：`BlueprintWorkspace.createChapter` 在 `unknown-outcome` 时调 `fetchDocumentOperation(projectId, operationId)`，回执 `applied` 就按**发出去的那条 note_path** 在真实目录里认回这一章并打开它的蓝图（消息如实说明、仍然只有一次 POST）；回执 `failed` 就如实说没建成功、允许换路径重试；回执查不到则回落到只读重读目录那条老实话。（c）顺带修掉一个真实竞态：`state.loadChapters` 现在**返回这次读到的目录行**，调用方不再依赖「await 之后 store 一定已落地」——并发读取会按 epoch 跳过迟到的 `set`，上一版写法会读到空数组（这正是 (b) 那条测试第一次跑红的原因，是真缺陷不是夹具问题）。**RED→GREEN**：`BlueprintReferences.test.tsx` 5 例（先因组件不存在而红）→ 5 passed；`BlueprintWorkspace.test.tsx` 新增引用缺失例与两条回执例先红 → **82 passed（12 files）**，`tsc --noEmit` exit 0；受影响回归（blueprint/agent/delivery/shell/state/App）**506 passed / 1 failed**（既有 `<App>` provider 失败渲染）。plan 勾选：B07「采用基线只读+工作副本表单…引用删除显示缺失不按名称替换」与「创建章节复用 ChapterDocumentAdapter/DocumentService…operation未知先查原DocumentService receipt…」两条。注：路径碰撞按确定性安全后缀避让（`-2/-3`）并在成功消息里**写出真实路径**，不是交互式选路径；「升格文稿」沿用既有 promote 入口，蓝图面没有第二套。

2026-10-04 蓝图 B06 步骤 3（DEV-20261004-072）：设置面板改成「藏着但不拆」，脏设置切项目先问作者。`SettingsPage` 新增 `visible`/`onDirtyChange`/`discardToken`：`visible=false` 时 `aria-hidden`，脏按**分组**记账（项目名/简介、向量与重排的 apiKey、Agentic 的 apiKey 各报各的，组间不互相抹掉），`discardToken` 递增即把各组输入还原到服务端那一版。`ProjectShell` 记住 `settingsMountedFor`：**同一项目**里切工作面只是把面板收起来（`hidden` + `inert`，`className` 也跟着换，否则 Tailwind 的 `flex` 会盖掉 `hidden`），实例与作者填的表单原地留着；换项目才重新挂一份，并清掉脏标记。切项目走新的唯一入口 `requestProjectSwitch`：有未保存改动时**不静默丢**，弹出 `settings-switch-prompt`（`role=alertdialog`）给「留在设置」（重新显示设置面让作者保存）与「放弃改动并切换」（先递增 discardToken 还原表单，再切）。**契约变更（已同步改既有断言）**：原先「关掉/切工作面 = 卸载设置页」，现在改为「收起展示」。三处旧断言（Esc 关闭、`返回工作区`、从设置进蓝图）从 `queryByTestId('settings-page')).toBeNull()` 改成 `settings-pane` 的 `hidden`/`inert` 断言——这是方案 B06 步骤 3 明确要求的行为，不是为了让测试变绿而放宽。**RED→GREEN**：新增两例先红（`settings-pane` 找不到 / `settings-switch-prompt` 找不到），实现后 `ProjectShell.test.tsx` + `features/settings` **50 passed（3 files）**；受影响回归（App/SidebarNav/shell/settings/blueprint/agent）**328 passed / 1 failed**（该失败是既有的 `<App>` provider 失败渲染 `stream-status`）；前端全量 **1159 passed / 2 failed**（两例既有：色板守卫与 App provider），`tsc --noEmit` exit 0。plan 勾选：B06 步骤 3（keep-alive + hidden/inert/visible；脏设置切项目明确留在/丢弃；retry generation/abort 与「真失败不当空目录」由 DEV-049 的 (b) 两条 epoch + AbortController 与 loading/empty/failed 分开覆盖）。

2026-10-04 蓝图 B00–B14 交接（DEV-20261004-071）：结果、退出码、未闭合项与 WIP 状态一次性交清。浏览器门在本沙箱跑不了（端口绑定被禁，精确 error 见 DEV-070），所以 B14 的浏览器四条与「全部退出判据」那条**不勾**，`docs/implementation/blueprint-acceptance.md` 也按方案「仅完成时创建」而没有建。

**逐任务结果（每条的 RED→GREEN 细节与失败名在对应 DEV 记录里）**

| 任务 | 记录 | 结果 |
| --- | --- | --- |
| B00 | DEV-041 + [基线](implementation/blueprint-baseline.md) | HEAD `e7ac8e8`、7 个 M + 2 个 ?? 全部登记；聚焦后端 68 passed、前端 4 文件 54 passed、`tsc` exit 0 |
| B01 | DEV-043 | RED 4 failed（人工合并稿/正文采用/章读取保护）→ GREEN 87 passed |
| B02 | DEV-044 | RED 7 failed（mutation：临时停用新入口）→ GREEN 116 passed |
| B03 | DEV-046 | RED 19 failed（heads 索引引用不存在列）→ GREEN 26 passed |
| B04 | DEV-047 | 48 passed（保存/采用/拒绝/恢复/核对 + 12 路由 `extra=forbid`） |
| B05 | DEV-048 | RED 3 failed（含 `legacy`→`external-change` 误报）→ GREEN 6 passed |
| B06 | DEV-049 | 导航/启动重试/位置恢复；步骤 3（设置 keep-alive 与脏设置切项目拦截）未做 |
| B07 | DEV-050/051 | 编辑器/工作副本/采用/历史/提案/章准备；命令集 70 passed |
| B08 | DEV-052 | 本章成果投影（64 KiB 子类）；99 passed |
| B09 | DEV-053/054 | 服务端暂存语义 + 两工具接线（无 adopt 工具）；101 passed / 1 既有失败 |
| B10 | DEV-055…059 | 来源冻结 + 真进 prompt + 服务端选源 + 派发前复核；`tests/test_story_*.py` 851 passed / 6 failed（6 例全既有） |
| B11 | DEV-060…062 | 审指定候选、正文保持原样；后端命令集 76 passed、前端 189 passed |
| B12 | DEV-063 | 报告驱动修稿以被审候选为底稿；新增 `test_candidate_review_revision.py` 4 passed；后端 86 / 前端 44 passed |
| B13 | DEV-064…066/069 | Agent 收简 + 文稿三支就近动作 + 交付反向定位；命令集 173 passed（17 files），受影响回归 511 passed（43 files） |
| B14 | DEV-067/068/070 | 全量后端 92 failed / 2720 passed / 16 skipped；全量前端 1157 passed / 2 failed（既有）；`build` exit 0；锚点 exit 0；浏览器门被环境挡住 |

**本轮新增的生产接口与类型**：HTTP `GET /api/story/blueprints/current|chapters|drafts|history|history/{id}|operations/{id}`、`POST /api/story/blueprints/drafts|adopt|restore`、`PATCH .../drafts/{id}`、`POST .../drafts/{id}/reject`（预算两档：目录 64 KiB、蓝图 320 KiB，共享 512 KiB 兜底）；`GET /api/story/chapters/{id}/workflow`（64 KiB）；Agent 工具 `read_blueprint`、`stage_blueprint_proposal`（**没有** adopt 工具，INCONCLUSIVE 登记）；服务端 JSON 约定 `review_source`/`workflow_source.{kind,id,hash,base_revision_id}`、`source_kind/source_id/source_hash/base_revision_id/base_body_hash`；前端 `features/blueprint/*`、`state/{workspaceLocation,candidateReviewDrafts,chapterReadVersions,reviewDrafts}`、`state/agent#authorWorkflowSource/composerRequest`。

**来源真的进 prompt 的证据**（都是断言请求体/提示词内容，不是断言按钮）：`tests/test_outline_source_binding.py`、`tests/test_blueprint_source_binding.py`（冻结引用 + 变化即阻断、无 latest fallback）、`tests/test_candidate_review_revision.py`（提示词里出现候选原文与被选问题 key，且**不**出现已保存章体）、`tests/test_story_workflow_sources.py`（分层与预算报错）。模型侧一律用桩 provider 注入，**真实 canary 未授权、未运行**。

**全量失败名集合（既有/环境，未删未 skip）**：后端 92 例——`agent_runtime/test_provider_openai_compat.py` 51、`test_agent_stub_provider.py` 13、`test_agent_history_scope.py` 3（失败正文即 `PermissionError: [Errno 1] Operation not permitted`）、`agent_runtime/test_provider_registration.py` 3、`agent_runtime/test_core_provider_multiround.py` 3、`test_story_knowledge.py` 3、`test_story_navigation.py` 2、`test_run_turn_phases.py` 2，其余 12 份各 1（`test_vault_note_modules`、`test_story_rule_sync_projection`、`test_p10_provider_canary`、`test_http_story_records_router`、`test_docs_anchor_check`→本轮已修绿、`test_ai_jobs_rag`、`test_agent_tool_scope`、`test_agent_store_schema_split`、`test_agent_rebuild`、`test_agent_p08_checkpoint`、`test_public_dto_leak`、`test_extensions_and_flows`）；前端 2 例——`src/design/token-guard.test.ts`（`EntityTimelineSection.tsx: text-amber`、`RelationTypeManager.tsx: divide-y`）与 `src/App.test.tsx`（provider 失败渲染）。本方案本轮**自己弄红又自己修绿**两处：`test_story_api.py` 的 DTO 投影（顺带修掉 `source_review` 两份投影形状不一致的真实缺陷）与 `test_docs_anchor_check.py` 的裸文件名歧义。

**未闭合项（如实列名，不含糊）**

1. B14 浏览器四条：刷新/关闭/切项目/切章/迟到 ack/IME/冲突的作者字保全与窄屏/深浅色/键盘截图要真实浏览器证据；本环境禁止监听端口、Playwright 浏览器下载与外网都被挡（DEV-070 逐条给了 error）。两个 spec 已写好并通过 `--list`（4 tests）与 `tsc`，但**从未执行**。
2. B06 步骤 3：设置面 keep-alive/`hidden`+`inert`+`visible` 与「切项目时脏设置」拦截。
3. B07 步骤 4 的一支：被引用资料的删除显示「缺失」而不是按名字替换；`BlueprintDirectory.tsx` 抽取。
4. B07 步骤（共享审阅 body）：把审阅可读主体从 Timeline `<li>` 壳里抽成共享 owner —— 未实现。
5. B09 步骤 4/5：Agent 提案的边界情形（输出不合格/timeout/取消/provider unavailable 不留「完整可采用提案」）只由桩与既有 story 套件间接覆盖；没有专门的浏览器/端到端证据。
6. B10 步骤 2 的收尾：消息接收层白名单/项目-session 绑定/同 request 指纹 replay 的**请求级**校验（工具边界已冻结并有测试，接收层这一格没做）。
7. B10 步骤 5 的一支：派发**之后**来源变化只标 stale 的展示（派发前复核已做并有测试）。
8. B12 步骤 2：普通 Agent 正文产物的「服务端可证候选关联 → 同段落合并」未实现（无关联时保持原 type/lineDiff 路径）。
9. 计划里 3. 完成判据的「候选先审 → 修稿新候选 → **段落合并**」与「专项 browser 门」两条因此未勾。
10. `docker compose config`、`scripts/p10_install_start_proof.py`、`scripts/vendor_assets.py` 在本环境不可用（error 见 DEV-070），未作为通过证据。

**WIP / 提交状态**：全部改动**分范围已暂存、未 commit、未 push**（`git status --short` = 71 A / 63 M / 1 ??，具体见 `git status`）。作者同期 WIP（`AGENTS.md`、`RTK.md`、`PRODUCT.md`、`docs/FUTURE_WORK.md`、`docs/PROJECT_PLAN.md`、sqlite-vec 两份实现文档与 `sqlite-vec-evaluation/*`、`plans/README.md`）未被覆盖；`PRODUCT.md` 只做了 B13 要求的那一处「尚未实施 → 实施实况」补充。旧 I01–I06/F01–F09 映射未删，保留在各自计划里供追溯。

**本轮 plan 勾选（按实际判据，不能勾的都没勾）**：B00 三条、B05 scope/旧 manifest/dangling 一条、B10 两条（RED/GREEN 套件、prompt 分层）、B12 一条（durable job + 报告指纹 + 冻结来源进 prompt/指纹）、3. 完成判据的 590/591/592/593/594/595/597 与 B14 交接条。B14 的 1–4 与「全部退出判据」条仍空。

2026-10-04 蓝图 B14 收口尝试（DEV-20261004-070）：浏览器门在本沙箱**不可能跑**，其余可跑的门全部跑过并留了退出码。**新增浏览器用例**（方案点名两份）：`frontend/browser-tests/blueprint-workflow.spec.ts`（无模型：全书蓝图手工编辑→保存工作副本→采用，断言服务端 `adopted_revision_id` 非空、`premise` 含本轮串、正文快照（content_hash/current_revision_id/status/contract）与正典实体列表逐字段未变；本章蓝图：从真实目录建章→编辑→保存→采用，正文快照不变；含 1280/768/390 截图与横向溢出、焦点可达断言）与 `frontend/browser-tests/blueprint-recovery.spec.ts`（刷新后本地稿恢复且提示如实、服务端规划 hash/采用版本不变；切到另一章再切回、本地稿不串章）。**静态验证（可跑的部分）**：`npx playwright test --list ... blueprint-workflow.spec.ts blueprint-recovery.spec.ts` → **4 tests in 2 files**；`npx tsc --noEmit -p tsconfig.json`（tsconfig 的 include 里本来就有 `browser-tests`）**exit 0**。**浏览器门为何没跑（精确 error，一律不算 GREEN）**：（a）Playwright 自带的 Chromium 下载被网络挡住：`Failed to download Chrome for Testing 153.0.8010.12 (playwright chromium v1243), code=1`。（b）改用系统 Chrome（临时 `playwright.chrome.config.ts` 只加 `channel: 'chrome'`，没改仓库配置）后 webServer 起不来：`[Errno 1] error while attempting to bind on address ('127.0.0.1', 4173): operation not permitted`；直接量沙箱的绑定能力也是 `BIND_FAIL [Errno 1] Operation not permitted` —— 本环境禁止任何进程监听端口。（c）门的前置也缺：`scripts/vendor_assets.py` → `ERROR: Could not download https://cdn.jsdelivr.net/npm/marked@12.0.2/marked.min.js: <urlopen error Tunnel connection failed: 403 Forbidden>`（`frontend/public/vendor` 本来就不存在，服务端启动时警告 7 份离线库缺失）。（d）`docker compose config --quiet` → `docker: command not found`。（e）`scripts/p10_install_start_proof.py` → `[1/6] 构建 wheel` 处 `ERROR: Failed to build 'file://<VOLUME>' when installing build dependencies`（无 `.venv`、构建隔离装不了依赖）。**其余可跑的门（本轮实测）**：`npm run typecheck` exit 0；`npm test`（全量）**1157 passed / 2 failed**，两例均为既有失败（`src/design/token-guard.test.ts` 报 `EntityTimelineSection.tsx: text-amber`、`RelationTypeManager.tsx: divide-y`；`src/App.test.tsx` provider 失败渲染），与本方案无关；`npm run build` exit 0（dist 摘要 248 文件）；`PYTHONPATH=tests python -m pytest -q -p vaultguard` **92 failed / 2720 passed / 16 skipped**（分类见 DEV-067）；`scripts/docs_anchor_check.py` **exit 0**；`git diff --check` 与 `git diff --cached --check` 均 **exit 0**。**未创建**：`docs/implementation/blueprint-acceptance.md` —— 方案写明「仅完成时创建」，浏览器证据缺失即未完成，所以不建。plan 勾选：B14 第 5/6/7 条（环境错记名不判 GREEN、全量失败按名/因分类、四表 schema/backup/delete/Story Commit 恢复/重启/旧库与路由打包守卫）。B14 的 1–4 与交接条保持未勾：它们要真实浏览器证据（截图/键盘/窄屏/恢复往返），本环境给不出。

2026-10-04 蓝图 B13 收口（DEV-20261004-069）：文稿侧三支就近动作齐了。`state/agent.ts` 新增 `composerRequest`/`prefillComposer`：**预填通道不是发送通道**——只把一句话落到当前草稿槽（有会话落该会话草稿、没会话落未绑定草稿等会话落地），发不发由发送键决定。`Composer` 消费它并透传 `focusToken`，`PromptBar` 按递增 token 聚焦输入框（连点同一动作也能再聚焦）。`DocumentDock` 除「本章蓝图」外新增「讨论本章」「审阅已保存正文」：章身份仍按服务端目录的 `note_path` 映射（不用文件名/标题猜）；审阅动作带上**已保存版本 id**（`current_revision_id`）写进 aria-label，草稿脏时按钮自己写「（不含未保存修改）」——未保存内容提示所审保存版本，不靠作者猜。没有回调就不取目录也不画按钮。`ProjectShell` 把两个动作接到 `prefillComposer` 并切到 agent 面。**RED→GREEN**：新增测试先跑出 **6 failed / 22 passed**（3 例找不到按钮、2 例预填没落地、2 例旧调用点因助手改写而找不到「打开本章蓝图」），补齐实现后 **60 passed（3 files）**。受影响回归：`features/agent`+`features/delivery`+`features/blueprint`+`shell`+`state`+`components/ui` = **511 passed（43 files）**，`tsc --noEmit` exit 0。plan 勾选：B13「文稿提供打开本章蓝图/讨论本章/审阅已保存正文的就近动作…preflight反向定位…」一条（四支均有测试：`DocumentDock.test.tsx`、`Composer.test.tsx`、`ProjectShell.test.tsx`、`DeliveryPanel.test.tsx`）。仍未做：`PRODUCT.md` 真实状态补充（B13 Files 里的文档项）。

2026-10-04 蓝图 B14 修复（DEV-20261004-068）：修掉本方案自己撞出来的锚点门红。新增 `frontend/src/features/blueprint/types.ts`（方案 B06/B07 点名的路径）后，`scripts/docs_anchor_check.py` 的**裸文件名**解析把这批 0.6.0 P01 文档里裸写文件名（`types.ts`）后面跟 `:341-348` 那类引用认成了我这个 280 行的同名文件（解析顺序：本地精确路径 → 上游/vendored → 上游不可核对 → **本地裸名**），报出 19 条假「越界」。先在 detached worktree（HEAD `e7ac8e8`）复现：把新文件放回去，越界 19 条、缺陷全指向该文档与我的文件；同一棵树里 `docs_anchor_check.py` 在 HEAD 上是 exit 0 —— 即这红确由本方案引入，不是既有漂移。修法是把那些**上游**引用写全成包内路径 `` `packages/agent/src/types.ts:...` ``（vendored 副本 `docs/reference/pi-0.86.1/upstream/packages/agent/src/types.ts` 共 463 行、按 commit c7cdb46 逐字节核过）。**不**改检查器、不放宽档位。**证据**：`scripts/docs_anchor_check.py` **exit 0**（锚点 2873：OK 778、无从判断 419、上游不可核对 1676；越界/行号已漂移/文件不存在/符号不存在各 0）；`tests/test_docs_anchor_check.py` **44 passed / 12 skipped**。副作用是**更好的**：OK 由 736 升到 778，那 40 格以前落到「无从判断」，现在真按 vendored 字节核过了（`types.ts` 数字原本是量 c7cdb46 那棵树得来的，所以核得上）。

2026-10-04 蓝图 B14（进行中，DEV-20261004-067）：全量后端基线与失败分类已采集，浏览器门未做（B14 保持未勾）。命令：`PYTHONPATH=tests python -m pytest -q -p vaultguard` → **92 failed / 2720 passed / 16 skipped**（160s，vaultguard clean）。按文件分组：`agent_runtime/test_provider_openai_compat.py` 51、`test_agent_stub_provider.py` 13、`test_agent_history_scope.py` 3、`agent_runtime/test_provider_registration.py` 3、`agent_runtime/test_core_provider_multiround.py` 3、`test_story_knowledge.py` 3、`test_story_navigation.py` 2、`test_run_turn_phases.py` 2，以及 `test_vault_note_modules/test_story_rule_sync_projection/test_p10_provider_canary/test_http_story_records_router/test_docs_anchor_check/test_ai_jobs_rag/test_agent_tool_scope/test_agent_store_schema_split/test_agent_rebuild/test_agent_p08_checkpoint/test_public_dto_leak/test_extensions_and_flows` 各 1。分类（逐条给依据，不把无关失败算成 GREEN，也不删/skip 换绿）：（a）**环境类 ~82 例**：provider/子进程/子 CLI 一族——`test_agent_history_scope` 的失败正文就是 `PermissionError: [Errno 1] Operation not permitted`（本沙箱禁止子进程写盘），`test_agent_stub_provider`/`test_provider_openai_compat`/`test_provider_registration`/`test_core_provider_multiround`/`test_p10_provider_canary`/`test_run_turn_phases`/`test_agent_rebuild`/`test_ai_jobs_rag`/`test_vault_note_modules`/`test_agent_store_schema_split`/`test_public_dto_leak`/`test_extensions_and_flows` 同族（它们不碰本方案改动的模块：`git status backend/` 里的文件集中在本方案新增/蓝图表与工具接线）。（b）**既有漂移 7 例**：`test_story_navigation`（2，对账守卫，B03 已证 HEAD 上就红）、`test_story_knowledge`（3）+`test_story_rule_sync_projection`（1）+`test_agent_tool_scope`（1）属作者规则文档/投影漂移（相关实现文件 `git diff` 为空）、`test_http_story_records_router` 断言 `len(routes)==72` 而该路由模块现有 97 条（本方案只新增 blueprint 与 workflow 两条到**别的**模块）。（c）**本轮由本方案引起并已修 2 例**：`test_story_api` 的两条审稿投影用例——一条空态断言需要补上 B11 新增的 `source_kind/source_id/source_hash/base_revision_id`（已补，属方案预定的 DTO 变更），另一条暴露**真实缺陷**：`source_review` 有**两份投影**（修稿状态投影与候选投影），我只改了后者，两边形状不一致——已让两处共用同一形状。修后 `tests/test_story_api.py` **54 passed**，全量从 94 failed 降到 92 failed。（d）**1 例需在 B14 收口**：`test_docs_anchor_check` 报 `v0.6.0-p01-p02-contract-scope.md:21 越界 frontend/src/features/blueprint/types.ts 引用了 341-348`。该文档里的引用其实是**裸文件名 `types.ts`**（指上游 agent 的 types.ts），检查器按名字解析时命中了本方案新增的同名文件（280 行）——不是内容缺陷，是解析歧义；B14 需要把那条引用写全路径或重新钉位。未完成（B14 剩余）：新增 `frontend/browser-tests/blueprint-workflow.spec.ts` 与 `blueprint-recovery.spec.ts` 并跑浏览器门（本沙箱未验证 Playwright 浏览器可用性）、`npm run build`、`docker compose config --quiet`、`docs/implementation/blueprint-acceptance.md`（仅在全部退出判据满足时才建）、以及把 (d) 的锚点收口。

2026-10-04 蓝图 B13 补记二（DEV-20261004-066）：交付预检问题可反向定位到问题章蓝图。`DeliveryPanel` 新增可选 `onOpenBlueprint`，每条带 `chapter_id` 的预检问题除「打开对应文稿」外多一个「打开问题章蓝图」；`AgentWorkspace` 把 shell 的处理器透传。**交付面没有新增任何阻断规则** —— 这一格只是多一条就近入口，章节顺序/交付 manifest/正文版本合同一字未改，旧无蓝图项目照样可以交付（既有交付用例全绿）。**证据**：`features/delivery` + `features/blueprint` + `ProjectShell` + `DocumentDock` + `features/agent` = **231 passed（22 files）**；`tsc --noEmit` exit 0。未完成（B13 步骤 4 的两支）：文稿侧的「讨论本章」「审阅已保存正文」预填动作与「未保存内容提示所审保存版本」；`PRODUCT.md` 的真实状态补充。

2026-10-04 蓝图 B13 补记（DEV-20261004-065）：文稿侧的就近跳转已接线。`DocumentDock` 新增可选 `onOpenBlueprint`：有回调时才去读服务端章节目录，并把**当前文稿的 `note_path`** 映射到 `chapter_id`（不用文件名/标题猜），在工具栏出现「本章蓝图」；没回调就不取也不画按钮（不伪造跳不动的入口）。`ProjectShell` 把已有的 `openChapterBlueprint` 一并传给文稿栏。新增方案点名的 `src/shell/DocumentDock.test.tsx`：本章文稿 → 按钮出现并带回真实 chapter id；不属于任何章的文稿 → 没有该动作；未接蓝图面 → 不读目录也不画按钮。**证据**：B13 前端命令集（`ChapterTaskPanel`/`Composer`/`Timeline`/`delivery`/`blueprint`/`ProjectShell`/`DocumentDock`）= **173 passed（17 files）**；`tsc --noEmit` exit 0。未完成（B13 步骤 4/5）：文稿侧的「讨论本章」「审阅已保存正文」预填动作与「未保存内容提示所审保存版本」；`DeliveryPanel` 预检问题反向定位到问题章蓝图/文稿；`PRODUCT.md` 真实状态补充（旧 spec 指向新设计）。

2026-10-04 蓝图 B13（进行中，DEV-20261004-064）：Agent 侧的「打开本章蓝图」深链已接线（步骤 2/4/5 未勾）。`ChapterTaskPanel` 新增可选 `onOpenBlueprint(chapterId)`：选中某章后出现「打开本章蓝图」，功能只是**跳转**（编辑/采用仍在蓝图面，不在任务面板并列第二套表单）；`Composer`/`AgentWorkspace`/`ProjectShell` 逐层传递，shell 的处理器先把蓝图作用域换成 `chapter:<id>`（`loadCurrent` 同步落 `scopeKey`）再切到蓝图面，所以位置提示记的也是这一章。同时修掉一个会让深链失效的真实问题：`BlueprintWorkspace` 原来每次挂载都强制 `loadCurrent(projectId, 'book')`，而切工作面会卸载/重挂蓝图 —— 深链进来会被立刻盖回全书。现在**同一项目内**改读 store 里已有的 `scopeKey`，只有项目切换才回到全书并重读目录。**证据**：`src/features/agent/ChapterTaskPanel.test.tsx`（新增：面板只负责跳转且带真实 chapter id）、`src/features/blueprint/BlueprintWorkspace.test.tsx`（新增：从别处设好的章作用域在挂载后**不被盖回全书**）、`Composer`/`ProjectShell` 回归 = **71 passed（4 files）**；`tsc --noEmit` exit 0；前端全量 **1147 passed / 2 failed**（仍为既有 token-guard 与 App provider）。未完成（B13 步骤 2/4/5）：`DocumentDock` 的就近动作（打开本章蓝图/讨论本章/审阅已保存正文，且当前文稿经 chapter 稳定映射找 scope）与方案点名的新 `src/shell/DocumentDock.test.tsx`；`DeliveryPanel` 预检问题反向定位到问题章蓝图/文稿；`PRODUCT.md` 的真实状态补充；B13 完整命令集（含 delivery 与 DocumentDock）。

2026-10-04 蓝图 B12（DEV-20261004-063）：报告驱动的修稿候选已改成「以被审的那份候选为底稿」。`confirm_chapter_review_revision`：报告若带冻结来源（B11 的 `review_source`），修稿底稿取 `review_source_body`（并复核候选仍成立），**不再**用碰巧同名的已保存章体；已保存章体仍要过同一条 CAS 检查（`current_chapter_goal_body`），但只当基准不当底稿。确认快照新增 `source_kind/source_id/source_hash/base_body_hash`，并随 prompt 的 `chapter_review_revision` 进入真实 worker 输入。顺带修掉一处**真实的相互矛盾**：`chapter_goal_report_freshness` 原本要求报告的 `body_hash` 等于当前章体 hash，而候选报告记的是候选 hash —— 那条路径会让合法候选报告被判 stale。现在：显式来源的报告用 `base_body_hash` 比章体；旧报告没有这一格，仍按 `body_hash` 比（旧语义一字不变）。`validate_chapter_goal_results` 也把来源字段带进报告。候选投影 `source_review` 同步暴露 `source_kind/source_id/source_hash/base_body_hash`。**证据**：新增方案点名的 `tests/test_candidate_review_revision.py` **4 passed**（修稿底稿=候选正文且 `source_kind/source_id` 正确、旧候选逐字不动、真实 prompt 里是候选正文与作者所选那一项且**不含**已保存章体、同 request 重放只有一个 revision、同 key 异选项 `narrative_idempotency_conflict`、候选被改写后确认报 `context_preview_stale`、旧报告无来源时仍用已保存章体）；B12 后端命令集（含 `test_draft_apply_race/test_narrative_director/test_review_backup/test_candidate_goal_review`）= **86 passed（vaultguard clean）**；前端命令集（DraftCandidateReview/ChapterReviewReport/Artifacts/ChapterWorkflowPanel）= **44 passed**。未完成（B12 步骤 3 的一支）：普通 Agent 正文 Artifact 的「服务端可证明 candidate 关联时开放同一段落合并」未做（无关联时保持原 type/lineDiff 路径这一半是既有行为）。

2026-10-04 蓝图 B11 完成（DEV-20261004-062）：审稿侧四步齐了。前端 `ChapterReviewReport.openEvidence` 现在按报告的 `source_kind` 分流：来源是候选时**打开候选 owner**（证据 offset 是对候选成立的），不去开当前 Markdown；DTO 的类型同步补上 `source_kind/source_id/source_hash/base_revision_id`（旧 payload 仍兼容）。成果投影里的 review 条目也会说清来源：有冻结来源就是 `candidate_review` + 候选 id/hash，旧报告归一为 `chapter_body`；审稿成果不发 `selection_source`（它不是可起草来源）。**证据**：`tests/test_story_chapter_workflow{,_api}.py` 13 passed（新增 review 来源归一两例）、`src/features/agent` + `src/features/blueprint` **189 passed**（含新增「候选来源的 evidence 开候选而不开 Markdown」）、`tsc --noEmit` exit 0、前端全量 **1145 passed / 2 failed**（仍为既有 token-guard 与 App provider）。B11 方案命令集与后端回归在前几轮已记（76 passed）。说明：「把引文区间作为参数传给候选面板」未做（当前只负责按来源打开正确 owner）；那属于候选面板自身的定位增强，B12 会碰同一批组件。

2026-10-04 蓝图 B11 补记（DEV-20261004-061）：审稿行为已切换为「审指定候选、正文保持原样」。`NarrativeStore.create_run(..., review_source_ref=…)`：review run 现在可携带作者选定的候选来源，服务端**冻结**它（`review_source` 进私有 run/job JSON），跨章来源直接拒；prompt 新增 `review_source`（kind/id/hash/base_revision_id/body），送审正文就是候选内容，而 `chapter_goal_snapshot` 保持「已保存章体」不变 —— 两者**不强行相等**。`StoryJobWorker._narrative_review_source`：有 `review_source` 时用 `review_source_body`（会先复核候选仍成立）取正文，并返回**校验副本**（`body_hash` 换成候选 hash、`chapter_revision_id` 仍是它基于的已保存版本、附 `source_kind/source_id/source_hash/base_body_hash`），**不改原 `chapter_goal_snapshot`**；派发后候选被改写即抛 stale（调用方按既有 `context_preview_stale` 收尾）。`latest_review_report` DTO 新增 `source_kind/source_id/source_hash/base_revision_id`：有显式来源照实报，**旧记录显式归一为 `chapter_body`**（不空缺、也不让整份报告变不新鲜）。**证据**：`tests/test_candidate_goal_review.py` **10 passed**（含：review run 携带候选正文与章体基准不变、真实 job prompt 里就是候选正文、worker 用候选正文验证且报告的 body_hash 是候选 hash 而 chapter_revision_id 是已保存版本、非 BMP 字符 offset 按字符语义、Story Commit 数不因送审候选而增加、候选排队后被改写阻断 worker、DTO 来源字段与旧记录归一）；命令集 `test_candidate_goal_review + test_narrative_director + test_review_api`（vaultguard）= **76 passed**。未完成（B11 步骤 4 剩余）：前端 evidence/打开动作改开**候选 owner**而不是当前 Markdown、workflow item 的 `selection_source` 对 review 报告的说法统一、dispatch 后变化保留历史报告并标 stale 的界面语义。

2026-10-04 蓝图 B11（进行中，DEV-20261004-060）：**审稿侧的自适应接缝已就位，行为切换未做**（B11 步骤保持未勾）。`ReviewService` 新增三个方法，全部委托来源 owner：`freeze_review_source(ref)`（冻结作者选定的送审来源）、`current_review_source(snapshot)`（派发/验证前复核，不回退到最新）、`review_source_body(snapshot)`（有 `source_kind` 就用冻结的送审正文，否则沿用**原封不动**的 `current_chapter_goal_body` 旧路径）。分工明写：frozen 章体+目标那条路没变，新增的这条冻的是「作者明确选定的那一份候选」，CAS 基准仍是已保存章体。新增 `tests/test_candidate_goal_review.py`（方案点名的文件）**5 passed**：审候选时送审正文取候选内容，而章节 Markdown 字节与 `current_revision_id` 逐项不变；候选在送审前被改写即 `workflow_source_stale`（不能拿新内容顶替）；跨章候选 `workflow_source_unavailable`；无 `source_kind` 的旧快照仍返回已保存章体；空/缺失快照报错而不是当空正文。未完成（B11 步骤 2/3/4 待做）：把 `review_source_snapshot` 记进 review run（`create_run`/审稿创建路径）、worker 用候选正文做验证与报告并保留 `base_body_hash` 的章体 CAS、latest-review/workflow DTO 暴露 `source_kind/source_id/source_hash/base_revision_id`（旧记录归一为 `chapter_body`）、引文 offset 按字符语义对候选成立、前端 evidence 定位改开候选 owner。这些会改 review 校验路径本身，建议单独一轮完成以免留下半改状态。

2026-10-04 蓝图 B10 补记三（DEV-20261004-059）：worker **派发前**复核作者来源。`StoryJobWorker._narrative_context_error` 现在连同 run 的 `input_json` 一起读出来，若里面有 `workflow_source` 就调 `assert_workflow_source_current`：来源已改/已被替换/章体前进即返回 `workflow_source_stale`，**不调 provider**；这一格排在既有的「可重放上下文」门之后，所以旧行为与旧错误码不变。**证据**：`tests/test_outline_source_binding.py` 新增一例——经 Agent 工具路径创建 run（只有它会带可重放的上文清单）后，`_narrative_context_error(job)` 先为 `None`，把章节正文前进一版后同一 job 返回 `workflow_source_stale`。命令集 `test_outline_source_binding/test_story_workflow_sources/test_blueprint_source_binding/test_narrative_director`（vaultguard）= **78 passed**。过程中发现并绕开一个真实前提：直接 `create_run`（无来源选择）会被**既有**上下文门先拒（`context_preview_stale: narrative context has no replayable source selection`），所以判据必须走真实创建路径。未完成（B10 步骤 2/4/5 保持未勾）：`agent_service` 消息接收层的校验/replay 与 `author_blueprint_target` 冻结；派发**后**来源变化的 stale 标注；review 路径的来源分层。

2026-10-04 蓝图 B10 回归核对（DEV-20261004-058）：为确认 `create_run`/prompt/路由/来源冻结这些改动没有破坏既有 story 面，运行全部 `tests/test_story_*.py`（81 份，vaultguard）：**851 passed / 6 failed**。逐条分类，6 例**全部**与本次改动无关，且都有文件级证据：（a）`test_story_navigation.py` 两例对账守卫（作者 10 张已在 schema 建表却未登记进备份清单的表）；（b）`test_story_knowledge.py` 三例与 `test_story_rule_sync_projection.py` 一例属作者规则文档/投影一族——失败形态是 `FileNotFoundError: …/.storyide/projects/alpha/notes/世界.md` 与 GOLDEN 基线不符（与先前 `test_agent_tool_scope` 的「规则文档槽位 4 → 实测 5」同源，即作者 WIP 新增了第 5 个规则文档）；所有相关实现文件 `backend/story_rule_documents.py`、`story_record_markdown.py`、`story_knowledge.py`、`story_world_rule_sync.py` 均 `git diff` 为空、`git status` 干净，本次未触碰。本方案自己的面在同一批运行里全绿：蓝图规则/schema/repo/service/采用/幂等/HTTP/生命周期、章成果投影与 API、Agent 蓝图工具、来源冻结与两份 binding 共 **约 190 项**均通过（前几轮已分别记录）。

2026-10-04 蓝图 B10 补记二（DEV-20261004-057）：服务端开始下发**可直接使用的作者来源引用**，前端选源接线完成。`story_chapter_workflow` 现在为「仍基于当前正文」的成功提纲与待审候选填 `selection_source`（服务端算 `result_hash`/`candidate_hash`，正文仍不进投影），失败/过期/已拒绝的成果不发引用；并有**环比判据**：拿投影给出的引用去 `freeze_workflow_source` 必须成功（否则就是给了前端一份假引用）。前端新增 `features/blueprint/WorkflowSourceSelection.tsx`：列出服务端给的可选来源 + 采用版本（无采用版本就没有「按采用蓝图起草」，并明说工作副本不算采用），选中只**预填自然语言请求**、由作者发送；`state/agent.ts` 新增 `authorWorkflowSource` 并把它并入消息 `context.author_workflow_source`，发送被接受后清空、结果未知时保留（重试复用同一份 idempotency 快照）。**证据**：`tests/test_story_chapter_workflow.py` 8 passed（含 selection_source 与环比冻结）；前端 `src/features/blueprint` + `state/agent` **102 passed**、`tsc --noEmit` exit 0、前端全量 **1144 passed / 2 failed**（仍为既有 token-guard 与 App provider）。过程中修掉 4 处自造缺陷：测试里 JSX 属性写成 `x="c".repeat(64)`、联合类型未收窄取 `result_hash`、组件里未使用的 helper 参数、以及同一 test 内二次 `render` 未清理导致旧 DOM 命中。未完成（B10 步骤 2/4/5 保持未勾）：`agent_service` 在**消息接收层**的校验/replay（当前冻结发生在工具边界；浏览器引用会先原样进 turn context）、`author_blueprint_target` 的冻结、worker 派发前 `assert_workflow_source_current` 复核与派发后 stale 标注、review 路径的来源分层。

2026-10-04 蓝图 B10 补记（DEV-20261004-056）：作者来源已接进 Agent 的 run 创建路径（**工具边界冻结**）。`agent_tool_narrative_workflows._frozen_author_source(ctx, chapter_id)` 从服务端回合上下文读 `author_workflow_source` 引用，白名单校验后**按真实 owner 冻结**，再传给 `NarrativeStore.create_run(workflow_source=…)`；三类失败都变成明确的工具拒绝：形状/预算不合法（含多带 provider/工具/权限字段）、引用的章不是这次要写的章（`workflow_source_mismatch`）、来源已改或已被替换（`workflow_source_stale`）。浏览器仍然只给「哪一份」的引用，内容读取与冻结全在服务端；模型无法自己塞来源（读的是 `ctx.context_snapshot`，不是工具参数）。**证据**：`tests/test_outline_source_binding.py` 新增两条工具级判据：经 `create_story_narrative_run` 工具创建 run 后，**持久行**的 `input.previous_run_id == run_o1` 且真实 job prompt 的 `previous_step.result` 逐字是 O1、O2 不出现；跨章引用与带 `provider` 的引用各被 `ToolRejected`。命令集 `test_outline_source_binding/test_story_workflow_sources/test_blueprint_source_binding/test_agent_blueprint_tools/test_narrative_director`（vaultguard）= **90 passed**。未完成（B10 步骤 2–5 保持未勾）：消息接收层的校验/replay（当前在工具边界冻结，`agent_service` 只做 JSON 体积校验）；`context.author_blueprint_target` 的冻结；worker 派发前的 `assert_workflow_source_current` 复核与派发后 stale 标注；前端 `features/blueprint/WorkflowSourceSelection.tsx` 与 `services/agent.ts` 接线（只预填、409 保留请求文本）；review 路径的来源分层。

2026-10-04 蓝图 B10（进行中，DEV-20261004-055）：来源冻结与「真进 worker prompt」已交付，HTTP/前端选源与 dispatch 前复核未做（B10 步骤 2–5 保持未勾）。新增 `backend/story_workflow_sources.py`：`validate_author_workflow_source`（三种引用的白名单形状、≤2 KiB、64 位小写 hex；多带 provider/工具/权限字段整份拒绝）、`freeze_workflow_source`（**按真正的 owner 读内容**：候选读候选、提纲读 kind=outline 且成功 的 run、蓝图只认**采用版本**并连带冻结全书计划参考层；hash/状态/基础正文不符即 stale/unavailable）、`assert_workflow_source_current`（重读比对 base 正文、章节目标指纹与来源 hash；不回退到最新成功）、`workflow_result_hash`（同一 canonical helper）。`NarrativeStore.create_run(..., workflow_source=…)`：显式来源**取代**自动的「同 revision 最新成功」选择（提纲来源驱动 `previous_run_id`/`previous_result`/prompt 的 `previous_step`）；冻结快照只进私有 run/job JSON；prompt 新增分层 `workflow_source`（`author_instruction > chapter_adopted_constraints > book_plan_reference > saved_materials` + 明写「全书蓝图是计划参考不是事实」）。跨章来源由 create_run 直接拒（`workflow_source_mismatch`）。**证据**：`tests/test_story_workflow_sources.py` 9 passed、`tests/test_outline_source_binding.py` 3 passed、`tests/test_blueprint_source_binding.py` 3 passed，与 `tests/test_narrative_director.py` 合并 **75 passed（vaultguard clean）**。关键判据用的是**真实 worker 输入**（读 `story_jobs.input_json` 里的 prompt，不是自算的字符串）：选 O1 后 prompt 里 `previous_step.result` 逐字是 O1、O2 不在其中；采用 V1 时 prompt 只有 V1 的内容与 hash，未被采用的工作副本文字整份不出现；V2 被采用或正文前进后旧来源 `workflow_source_stale`，历史版本仍可读。未完成（B10 其余步骤）：`agent_service` 的消息上下文校验（`context.author_workflow_source`/`author_blueprint_target` 白名单+项目/session 绑定+冻结+同 request 原始指纹 replay）、worker 派发前的 `assert_workflow_source_current` 复核与派发后 stale 标注、前端 `features/blueprint/WorkflowSourceSelection.tsx`（只预填、409 保留请求文本）与 `services/agent.ts` 接线、审稿/蓝图来源在 review 路径的 dispatch 分层。

2026-10-04 蓝图 B09 补记（DEV-20261004-054）：Agent 工具接线与前端动作已交付。新增 `backend/agent_tool_blueprints.py`（`read_blueprint` 返回当前作用域内容 + **服务端算出的 target 指纹**；`stage_blueprint_proposal` 只暂存 `proposed` 草稿，source 由工具上下文产生、operation 取 `agent:{session}:{turn}:{tool_call}` 故同一 tool call 只暂存一份；作用域由服务端判定：绑定了某章的会话只能读写那一章或全书，跨章/跨项目 `ToolRejected`，过期目标 `blueprint_stale`，伪造 source/权限字段 `ToolArgsInvalid`）；`agent_tool_schemas.py` 新增两个 `StrictToolArgs` 模型；`build_story_tool_catalog` 注册 `read_blueprint`/`stage_blueprint_proposal`；前端新增 `BlueprintAgentActions.tsx`（自然语言请求、只预填不发送、已有 Composer 输入追加保留、无任务时禁用并说明仍可手工编辑），并在 `BlueprintWorkspace`/`AgentWorkspace` 接线到既有 `useAgentStore.setDraft`。**证据**：`tests/test_agent_blueprint_tools.py` **13 passed**（工具级：读回服务端指纹、暂存后 current/正文/采用历史零变化、同一 tool call 只一份、跨章与过期拒绝、伪造字段 4 种 `ToolArgsInvalid`、项目级会话可读写全书）；B09 指定命令集（含 `test_agent_tool_registry/test_agent_tool_scope/test_tool_scope_inventory/test_story_blueprint_adoption`）= **101 passed / 1 failed**；前端 `src/features/blueprint` + `AgentWorkspace` **66 passed**，B09 前端命令集（含 Composer）**30 passed**，`tsc --noEmit` exit 0；前端全量 **1136 passed / 3 failed**（既有 token-guard、App provider，另 `StoryPanel` 负载相关偶发 —— 单独运行恒 78 passed）。**按作者自己的量具规矩更新的守卫**：`test_agent_tool_registry.py` 工具数 76 → **78**（真实工具数）；`test_tool_scope_inventory.py` 把 `read_blueprint` 登记进 **INCONCLUSIVE（未证）** 而不是「实测 []」——夹具里没有任何一章带规划内容，登记成通过会被作者自己的反懒判据 `test_the_probe_reaches_the_blocked_material` 挡住（实测确实报了 `read_blueprint 在作者档也问不出被挡材料：这条判据是空的`），补测条件写进了理由。首次尝试给探针传 `scope_key=chapter:later` 会与夹具会话绑定冲突而 `ToolRejected`，已回退。另一个失败 `test_agent_tool_scope.py#test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces`（作者档规则文档槽位 4 → 实测 5）与本次改动无关：`backend/story_rule_documents.py` 与 `tests/test_agent_tool_scope.py` 均 `git diff` 为空、`git status` 干净，属作者树里**改动前就存在**的漂移。未完成（B09 步骤 4/5 保持未勾）：`proposal_from_source`（按服务端 source 把成功 run/Artifact 转成提案，含 Artifact 关系与 source_manifest 校验）、`agent_service` 在 turn context 里冻结 `author_blueprint_target`、以及用桩模型跑一遍「模型真的调了 stage tool」的 loop 级用例。

2026-10-04 蓝图 B09（进行中，DEV-20261004-053）：AI 提案的**服务端语义**已交付，工具接线与前端动作未做（B09 步骤保持未勾）。新增 `BlueprintService.stage_proposal(target_snapshot, content, source, operation_id)`：目标指纹（scope + 当前内容 hash + 采用指针 + 全书依赖）逐项 CAS，任一项变化即 `blueprint_stale` 作废；内容走工具预算（>30,000 字节 `proposal_too_large`，不截断）；写入 `origin='ai'`、`status='proposed'` 草稿并返回 `{'proposal': …}`；**不采用、不改 current、不写正文、不碰正典**；幂等按 operation id 即工具调用算，同 call 重放返回原提案、同 call 异参 `operation_conflict`。**证据**：`tests/test_agent_blueprint_tools.py` 6 passed（暂存后 current/正文/采用历史逐项不变、同 call 只一份提案、目标被作者改动后作废、全书依赖变化使章提案作废、跨项目/缺失章 404、超预算整份拒绝），与 adoption/operations 合并 **22 passed**；后端蓝图全家桶（rules/schema/repo/service/adoption/operations/api/lifecycle/workflow×2/tools）= **73 passed（vaultguard clean）**。过程中修掉 1 处自造缺陷：超预算用例最初用单个超长字段，先撞 `field_too_long`（单项预算）而不是 `proposal_too_large`（总预算）——改成每个字段合规定、总量超预算的输入，测试才真正钉住「总预算」这一层。未完成（B09 其余步骤，保持未勾）：`backend/agent_tool_blueprints.py` 的 `read_blueprint`/`stage_blueprint_proposal` 适配器与 `agent_tool_schemas`/`agent_tool_registry`/`agent_tools`/`agent_service` 接线（含 AgentToolContext 提供服务器解析的 `author_blueprint_target` 与 `tool_call_id`、工具清单不注册 adopt、scope inventory 与工具数守卫更新），以及前端 `features/blueprint/BlueprintAgentActions.tsx`（只预填可编辑请求、保留已有 Composer 输入、不自动 send）。

2026-10-04 蓝图 B08（DEV-20261004-052）：本章跨任务成果投影已完成。新增 `backend/story_chapter_workflow.py`（有界只读投影：narrative_runs + draft_candidates + agent_v2_artifacts，全部先 project/chapter 过滤再 LIMIT；artifact 查询不选 `content_text`；`latest_attempt` 单独返回；freshness 由 base_revision 与 live chapter 比较得出；未知 kind/未知归属一律跳过而不按标题归并；页面按 64 KiB 预算从尾部收窄并把 `has_more` 保持为真）与 `GET /api/story/chapters/{chapter_id}/workflow`（复用 `StoryRecordBudgetRoute` 的 64 KiB 子类，路由注册放在文件末尾以便结构性守卫逐条比对）。前端新增 `features/blueprint/workflowService.ts` 与 `ChapterWorkflowPanel.tsx`（最新的失败尝试单独一行、更早成功仍在列表；fresh/stale/unverifiable 如实显示；游标失效→显式重读首页；「已加载 N 项」；不传 `onOpenLocator` 时不画「打开」按钮），并接入章作用域。**RED 过程中修掉四个真实缺陷**：（a）投影层对 `sqlite3.Row` 调 `.get()`（`AttributeError`）——查询统一转 dict；（b）`agent_v2_artifacts` 是懒建表，老库里不存在时投影抛 `OperationalError`——现在缺表即「没有 Agent 成果」；（c）`chapter_not_found` 未在 `_BLUEPRINT_STATUS` 里 → 缺失章返回 400 而非 404；（d）`tests/test_http_chapters_router.py` 的**精确路由清单**因新增路由而红——按守卫本意更新清单并把新路由排在文件末尾。**证据**：`tests/test_story_chapter_workflow.py` 7 passed、`tests/test_story_chapter_workflow_api.py` 4 passed（vaultguard clean），与 `test_http_chapters_router/test_backend_bootstrap/test_story_blueprint_api/test_story_api` 合并 **99 passed**；前端 `src/features/blueprint` **61 passed**、`tsc --noEmit` exit 0；前端全量 **1132 passed / 2 failed**（仍为既有 token-guard 与 App provider 两例）。未完成（B08 步骤 4 保持未勾）：「把审阅可读主体从 Timeline <li> 外壳抽为共享 body」与「不同 locator 调不同真实 owner」的具体接线（候选/审稿/会话成果的打开路径）归 B11/B12；本轮只提供并测试了 `onOpenLocator(locator)` 这一接缝，未在蓝图里复制第二套审阅组件。

2026-10-04 蓝图 B07 补记（DEV-20261004-051）：编辑闭环全部接线。新增 `chapterPreparation.ts`（标题规范化 + 安全 `章节/<stem>.md` 路径 + 冲突时 `-2/-3` 后缀，纯函数）与 `services/story.ts#createStoryChapter`（带 operation_id；网络/5xx/损坏回执一律 `unknown-outcome`），`BlueprintWorkspace` 增「新建章节标题 + 新建章节并打开蓝图」：一次拿到真实 chapter_id 后直接 `loadCurrent('chapter:<id>')`；**结果未知时只重新读目录核对，不再 POST 第二章**。新增 `BlueprintProposalReview.tsx`：列出 `proposed` 提案（来源/基础 freshness/时间）、「以此提案编辑」= 复制成手工工作副本（内容经 `/drafts/{id}` 读；作者本地有未保存修改时明确拒绝，不静默替换）、「拒绝提案」（带 revision 的 CAS，失败/未知分别说明）。`BlueprintEditor` 增「基础规划已在别处变化」区块：保留旧稿，提供「比较当前版本」（并列显示服务端当前与本地副本）与「基于当前版本另存副本」（保留作者文字、把基础换成当前服务端版本 ⇒ 保存会写成**新的** manual 草稿）。**证据**：B07 方案命令集 `src/features/blueprint` + `src/domain/recovery.test.ts` + `src/shell/useDraftRecovery.test.tsx` = **70 passed（9 files）**；`tsc --noEmit` exit 0；前端全量 **1120 passed / 2 failed**（仍为既有 `design/token-guard.test.ts` 与 `App.test.tsx` provider 失败）。B07 仍未做（方案步骤 4/6 保持未勾）：「引用被删除时显示缺失而不是按名称替换」（当前字段只显示引用计数）、「路径碰撞提供显式换路径」之外的**升格文稿走既有 promote 入口**这一支；`BlueprintDirectory.tsx` 未单独抽文件（章节目录目前内联在 `BlueprintWorkspace`，行为与顺序已按既有 `chapter_sequence` 委托）。

2026-10-04 蓝图 B07（进行中，DEV-20261004-050）：编辑器/工作副本/采用与历史已交付，B07 尚未完成（不勾选其步骤）。已完成：`features/blueprint/editorDrafts.ts`（按 project+scope+draft 身份持有工作副本；`seed` 只在本地干净或显式 replace 时换基线；`ack(identity, sentGeneration, receipt)` 只结算发出的那一个 generation，保存期间继续输入不会被迟到回执覆盖、dirty 保持 true；`markUnknown/clearUnknown` 提供「结果未知先核对、不重发」的冻结位；`persistEditorDraft/loadEditorDraft/removeEditorDraft` 用既有 recovery store 的 `kind='blueprint'` + 显式命名空间键 `blueprint:<scope>:<draft>`，脏副本镜像、变干净即删、损坏行返回 null）；`services.ts` 写侧（save/adopt/reject/restore/history/revision/operation）与**结果语义**：401/403 unauthorized、404 not-found、409 conflict(带服务端 code)、网络/5xx/408/损坏成功回执一律 **unknown**（写可能已提交，只能核对）；`BlueprintEditor.tsx`（采用基线只读 + 工作副本表单；保存/采用/放弃分开；dirty 或未保存时「采用此版本」禁用；unknown 时只显示「核对操作结果」；冲突保留作者文字并可再存）、`BlueprintHistory.tsx`（列表 + 查看 + 恢复＝新增采用版本）、`BookBlueprintFields.tsx`/`ChapterBlueprintFields.tsx`（目标/提纲是带稳定 ID 的列表：旧目标保留原 ID，新增项现铸 ID），并接线进 `BlueprintWorkspace`。过程中修掉两个真实缺陷：（a）`services.ts` 写侧的类型收窄错误（`Transport` 联合未收窄，改用既有 `isTransportFailure` 守卫）；（b）`BlueprintEditor` 与工作区都渲染名为「全书蓝图」的标题，导致同一 accessible name 出现两个 heading（同时是读屏可读性问题）——编辑器标题改为「…工作蓝图副本」。**证据**：`src/features/blueprint`（types/services/state/editorDrafts/editor/history/workspace）**37 passed**；`tsc --noEmit` exit 0；受影响 shell/nav/location 90 passed；前端全量 **1103 passed / 3 failed**（既有 `design/token-guard.test.ts`、`App.test.tsx` provider 失败，加上 `StoryPanel.test.tsx` 的一次**负载相关偶发**：同一文件名在不同全量运行里换着红、单独运行恒 78 passed，与本次改动无代码路径交集）。未完成（B07 其余步骤，保持未勾）：`BlueprintProposalReview.tsx`（列出 proposed 提案 / 以此提案编辑成手工副本 / 拒绝）、`chapterPreparation.ts` 与「新建章节一次拿到真实 chapter_id 并打开其蓝图」、「基础规划变化时保留旧稿 + 比较当前版本 / 基于当前版本另存副本」交互、`BlueprintDirectory.tsx` 目录组件抽取、以及 B07 指定的 RED/GREEN 命令集整体跑一遍。这些是下一步的第一件事。

2026-10-04 蓝图 B06（DEV-20261004-049）：蓝图导航、启动重试与工作位置恢复已完成。`WorkspaceSection` 增 `blueprint`，左栏在「交付」上方新增「蓝图」（展开与折叠两种形态都可进入）；`ProjectShell.activateWorkspace` 现在会关闭设置，并只**一次**应用刷新恢复的工作面（作者自己点过就不许迟到提示抢回去）；`AgentWorkspace` 以宽版工作面渲染 `BlueprintWorkspace`（无输入区）。新增 `features/blueprint/`：`types.ts`（与 §1.3 DTO 一一对应）、`services.ts`（显式 project_id；404/401/409/失败各自映射）、`state.ts`（当前蓝图与章节目录**各自 epoch** + 项目 epoch，取消也分开）、`BlueprintWorkspace.tsx`（全书/章节两种作用域、章节目录+alignment、loading/empty/failed/unauthorized/not-found 分开、重试真实重读）。新增 `state/workspaceLocation.ts`（只存 project/section/session/blueprintScope 的版本化 ID 提示，旧 taskId 记录迁移为 v1 task 位置），`App` 恢复时校验项目存在与会话仍在已加载任务里，不自动建任务/不发请求，并给 `无法连接后端` 加了真重试（`重新连接` 重新发 /api/config）。**RED/GREEN 过程中修掉三个真实缺陷**：（a）`features/blueprint/services.ts` 的 URL 少了 `/current` 路径段（被新写的 `services.test.ts` 抓到）；（b）state 只有一个 generation 计数器，并发发出的章节目录读取会把当前蓝图读取判成迟到，界面**永远停在「正在读取蓝图…」**——改为两条读取流各自 epoch 与各自 AbortController；（c）`App` 的恢复 effect 写在三个 early return 之后，触发 React “Rendered more hooks than during the previous render”，已移到 early return 之前。**证据**：`src/features/blueprint`（types/services/state/component）17 passed、`state/workspaceLocation.test.ts` 6 passed、`SidebarNav.test.tsx` 20 passed（含「蓝图在交付之上 + 折叠可达」）、`ProjectShell.test.tsx` 31 passed（含「从设置进蓝图会关掉设置」「提示只存 ID」「迟到提示不覆盖作者选择」）、`App.test.tsx` 重试用例 passed（该文件另有一例 provider 失败渲染是**改动前就存在**的失败）；`tsc --noEmit` exit 0；前端全量 **1086 passed / 2 failed**（既有 `design/token-guard.test.ts` 与 `App.test.tsx` provider 失败，均非本方案文件；`StoryPanel.test.tsx` 曾在一次全量运行中偶发失败，单独跑 78 passed）。未做：B06 步骤 3 的「设置为同一实例 + hidden/inert/visible 保焦点」与「切项目时有未保存设置字段先让作者选留在/丢弃」——这两条来自旧 F04，本轮只做了「点工作区即关设置」，尚未接 keep-alive 与 dirty 设置拦截；已在方案 B06 勾选表里保持未勾。

2026-10-04 蓝图 B05（DEV-20261004-048）：蓝图四表生命周期已完成。四表已进 `counted_table_names()`（B03）；本任务把四表加进 `story_project_repository.delete_project` 的 `deletion_priority`（草稿/版本/操作先于 heads），并新增 `tests/test_story_blueprint_lifecycle.py`：**RED 首次 3 failed / 2 passed**，三例均为真实发现——（a）`delete_project` 对隐式项目报错（测试需先 `create_project`）；（b）外部入口拿掉 contract 里的采用指针后服务报 `legacy` 而非 `external-change`（**产品缺陷已修**：现在会查 head，有历史采用版本就报 `external-change` 并附 `adopted_pointer_missing` 诊断）；（c）一条断言写错。修后 **GREEN 6 passed（vaultguard clean）**，覆盖：manual/AI提案/rejected/adopted/operation 五类行 backup→restore 逐行相等（章+全书+全部 operation 核对）；旧无蓝图表的备份仍可恢复且四表读作空；备份漏掉一表（声称数过、库里没有）**拒绝恢复且不发布半个目标目录**；删除项目清零且同名新项目零旧数据（另一个项目数据原样）；Story Commit 恢复后读取重新比较 live 字段自动重新对齐，台账/draft/提案不被回写；蓝图 DTO 不含 provider/工具载荷字段。方案 B05 命令集（vaultguard）= **49 passed / 2 failed**，两例仍为 B03 已证实的既有 `test_story_navigation.py` 对账守卫（作者 10 张未登记表），与本方案无关。未做：dangling source 检测与「运行来源 stale」属 B10（agent_tool_call/narrative_run 来源尚未存在），不提前造接口。

2026-10-04 蓝图 B04（DEV-20261004-047）：保存副本、采用、幂等与 HTTP 已完成。`BlueprintService` 新增 `save_draft/reject/adopt/restore/operation`，全部写入在 `store.transaction(immediate=True)` 内完成：先核对 operation 指纹（同操作同输入→原回执；同号异参→409 `operation_conflict`），再做 current/draft CAS，章节采用经既有 `update_chapter`（不带 content_hash ⇒ 不产生正文 revision）在同一事务中合并 contract（保留其他键）并追写不可变版本与 heads。新增 `backend/http/routers/blueprints.py`（prefix `/story/blueprints`，12 条路由，固定 `extra="forbid"` 请求体）并接入 `backend/main.py`；预算复用 `story_json_budget` 同一 owner（新增 `BlueprintDetailRoute`=320 KiB 双向、`BlueprintDirectoryRoute`=64 KiB 响应，共享 512 KiB 兜底不变），`errors.py` 新增 `blueprint_http_error` 映射。**RED**：`api_router.get(..., route_class_override=...)` 不被装饰器支持（`TypeError`），改用显式 `add_api_route` 后 **GREEN**：`test_story_blueprint_adoption.py`+`test_story_blueprint_operations.py` 15 passed；`test_story_blueprint_api.py` 8 passed（vaultguard clean）；方案 B04 命令集（含 `test_http_chapters_router.py test_backend_bootstrap.py`）= **48 passed**。回归：`test_backup_restore_gates/test_review_backup/test_story_state/test_chapter_sequence` 64 passed；`test_story_api.py` 54 passed（vaultguard clean）。方案指定用例 `test_adoption_is_metadata_only` 通过：adopt 只改 `contract.goals`/规划与明确选择的 chapter metadata，正文 bytes、`current_revision_id`、`status`、`note_path`、`content_hash` 均不变，重放回原回执只产生一个采用版本；另测：保存不改 current（正文/正典不动）、过期指纹采用 409、故障注入（最后一步写 operation 失败）整事务回滚（指针/版本/contract/草稿状态全回退）、全书采用不建章不改章目标、restore 新增版本不改历史、reject 不动 current、旧 contract 其他键保留且允许无目标采用。未做：B09 的 stage 提案工具与 `proposal_from_source`。提交状态：文件已写入工作树，未暂存（沙箱不写 `.git`）、未提交、未推送。

2026-10-04 蓝图 B03（DEV-20261004-046）：蓝图规则、schema、repository 与只读服务已实现。新增 `backend/story_canonical.py`（单一 canonical JSON/预算/hash owner，供 B10 来源冻结复用）、`story_blueprint_rules.py`（作用域、白名单/预算、hash、live chapter 映射与版本化游标）、`story_blueprint_schema.py`（四表+索引）、`story_blueprint_repository.py`、`story_blueprint_service.py`（current/chapters/drafts/draft/history/revision）；`story_schema.initialize_extension_schema` 接线四表 DDL，`story_state` 只增一个 facade 方法 `blueprint_service()`。**RED**：首次运行 19 failed / 7 passed，失败为 `sqlite3.OperationalError: no such column: id`（heads 索引引用了不存在的列）——真实 DDL 缺陷，不是环境错误；修索引后 **GREEN 26 passed（rules/schema/repository/service 四文件，exit 0）**。方案指定用例 `test_book_read_is_virtual_and_never_mutates` 通过：空项目两次读全书返回同一虚拟空态、adopted 为 null、四表零行、数据库文件 sha256 与各表行数完全不变；legacy 章映射、adopted↔external-change 切换、目录分页/游标 409、跨项目隔离、全部读路径零副作用均通过。**受影响回归**：`test_story_state/test_chapter_sequence/test_backend_bootstrap/test_review_backup/test_project_deletion_gates/test_story_navigation/test_story_snapshot_extensions`（PYTHONPATH=tests + vaultguard）**95 passed / 2 failed**；两例均为**改动前就存在**的 `tests/test_story_navigation.py` 项目作用域表对账守卫，证据：`git show HEAD:backend/story_schema.py` 中 `story_entity_profiles`、`story_world_rule_owners`、`project_relation_types` 各有 3–4 处定义，而 `git show HEAD:backend/story_backup.py` 均为 0 处；与本任务无关，不修改。本任务把四表登记进 `_OPTIONAL_COUNTED_TABLES`（备份快照按 sqlite_master 全表切割，登记后即进清单），登记后失败集从 14 个名字缩到上述 10 个既有表名。`scripts/docs_anchor_check.py` exit 0（736 OK）、`git diff --check` exit 0。**环境阻塞（非代码）**：`tests/test_release_paths.py#test_dockerfile_only_copies_files_a_clean_checkout_has` 报 `backend ← backend/story_blueprint_*.py` 等 10 项，原因是它用 `git ls-files --others --exclude-standard` 把**未入库**的新源码当成 Dockerfile 多拿的东西；本轮 `git add` 被沙箱拒绕（`.git/index.lock: Operation not permitted`），无法暂存，故该项在提交/暂存前必然红。未做：B04 的写侧与 HTTP（采纳事务、幂等、预算接线）、B05 的备份往返/删除判据。提交状态：文件已写入工作树；**未能暂存**（上句原因），未提交、未推送。


2026-10-04 蓝图 B02（DEV-20261004-044）：同步暂停的可证明恢复路径已完成。`SyncHold` 扩展为带身份（operationId/projectId/documentId/sentGeneration/sentContent），旧 hold 仍可缺这些字段。新增 `resolveDocumentSyncHold(documentId)`（`shell/useAutosave.ts`）作为唯一恢复入口：receipt-first 先读服务端持久化回执，再用**同一个** `planPromotionSettlement` 规划器结算；相位非 synced、身份不符、旧 hold 缺 operation、基础指纹不明、规划器要求作者裁决时一律保持冻结且零写入，重复回执只解冻（`already-applied`）不二次提升。`StorySyncNotice` 的「重新查询」现在同时调用该入口并如实显示 resolved/held/conflict。**RED**（mutation-style：临时禁用新入口重跑）7 例全红 / 27 例绿，失败名即 7 个 resolve 用例（`keeps the hold and writes nothing when the requery has no persisted receipt`、`keeps the hold for pending, unknown, legacy, unauthorized and failed receipts`、`keeps the hold when the requery itself cannot be reached`、`lifts the hold exactly once for an already-applied receipt without touching base or buffer`、`refuses a legacy hold with no operation identity and never queries or writes`、`refuses a hold whose document identity is not the one being resolved`、`has nothing to resolve when there is no hold`）；恢复后 **GREEN 116 passed（4 files, exit 0）**，`tsc --noEmit` exit 0，前端全量 **1059 passed / 2 failed**（仍为 `design/token-guard.test.ts` 与 `App.test.tsx` 两例既有无关失败）。已同步修正 `shell/useAutosave.test.tsx` 里的 hold 精确 `toEqual`；`state/documents.test.ts` 因新字段可选无需改动。未做：IME/selection/scroll/undo 与重启的浏览器级验收（留 B14），故原 Plan B Task6/7 对应条目保持未关闭。


2026-10-04 蓝图 B01（DEV-20261004-043）：人工合并稿/正文采用/章节读取保护已完成。**RED**：`DraftCandidateReview.test.tsx` 新增四例先真实失败（`keeps an unsaved manual merge across 刷新候选和章节 for the same candidate hash`、`keeps an unsaved manual merge and its undo stack when the review is closed and reopened`、`compares instead of silently replacing a dirty local merge when the server candidate changed`、`refuses to write the chapter while the target document has unsaved or unproven local changes`），**4 failed / 4 passed**。**GREEN**：8 份聚焦文件 **87 passed（exit 0）**；`tsc --noEmit` exit 0；前端全量 **1050 passed / 2 failed**，两例均在未修改文件（`design/token-guard.test.ts` 报 `features/story/entity-timeline/EntityTimelineSection.tsx: text-amber`、`features/story/relation-types/RelationTypeManager.tsx: divide-y`；`App.test.tsx` 的 provider 失败渲染），与本任务无关，不修改。实现：新增 `state/candidateReviewDrafts.ts`（按 project/chapter/candidate 身份持有工作副本，`candidateRefreshDecision` 区分 replace-clean/retain-local/compare-remote，回执只结算发出的 generation）、`state/chapterReadVersions.ts`（失效 epoch + project+path→chapter 注册表）、`state/reviewDrafts.ts`（审稿选择与意见按 project/chapter/run 持有）。`DraftCandidateReview` 工作副本移出组件、写正文前穿 `documentWriteBlockers`（dirty/in-flight/unknown/syncHold 阻断，apply HTTP 零次）、成功采用只 invalidate 对应章、未保存副本镜像进 recovery（`kind=candidate`，显式命名空间键）。`domain/recovery.ts` 引入 `kind=document/candidate/blueprint`，旧无 kind 行归一为 document；`services/recovery.ts` 在存储边界规范化。`ChapterTaskPanel` 订阅失效重读并显示「任务绑定章 / 正在查看章」两个身份；`useAutosave` 在 held/settled/markSaved 结算点按路径失效对应章；`ChapterReviewReport` 的作者选择与意见改为 owner 持有（刷新/重挂不再丢）。未做：浏览器级真实文字/undo 验收、生产 build，留待 B14；未跑后端全量（本任务未改后端）。提交状态：全部留在工作树，未暂存/提交/推送。

2026-10-04 蓝图工作区实施开工与基线（DEV-20261004-042）：作者已授权按[统一实施方案](superpowers/plans/2026-10-04-blueprint-workflow-integration-plan.md) B00–B14 顺序实施，并先按复核结论补入 6 项执行约束（复用 `backend/http/story_json_budget.py` 预算 owner、单一 canonical hash helper、章节目录委托 `chapter_sequence` 与真游标、扩展 `SyncHold` 须同步改既有精确断言、HTTP 预算两档语义、baseline 登记全部 WIP）。B00 已执行并写出[实施基线](implementation/blueprint-baseline.md)：HEAD `e7ac8e8`，7 个已跟踪修改 + 方案/设计两份新增全部保留；聚焦基线 `tests/test_narrative_director.py tests/test_draft_apply_race.py tests/test_chapter_sequence.py` **68 passed（exit 0）**，前端 `DraftCandidateReview/ChapterTaskPanel/useAutosave/ProjectShell` **4 files / 54 passed（exit 0）**，`tsc --noEmit` exit 0。环境与 AGENTS/RTK 有偏差并已登记：仓库无 `.venv`，本轮用 `$TMPDIR` 内 CPython 3.12.14 + `requirements.txt`；仓库卷对 shell 只读，前端在 `$TMPDIR` 工作副本内装依赖并运行。另发现已提交的叠加 `@classmethod` 写法在 Python 3.14 下抛 `TypeError`、3.12 下正常，判定为解释器差异，不属本方案修改范围。B00 未改生产行为，未跑全量门与真实 Provider。


2026-10-04 蓝图与创作融合方案（DEV-20261004-039）：作者确定蓝图位于左栏交付上方、随项目切换，固定全书蓝图与真实章节蓝图支持手工编辑、AI提案及作者采用版本。新[设计合同](superpowers/specs/2026-10-04-blueprint-workspace-design.md)和[统一实施方案](superpowers/plans/2026-10-04-blueprint-workflow-integration-plan.md)已吸收旧融合I01–I06和前端F01–F09；旧两份计划不再独立执行。B00–B14全部待实施；本轮只修改文档，未改生产UI/代码、未修复审查缺陷或进行运行时验收。

2026-10-04 历史规划与暂停（DEV-20261004-037–038）：当时两份Luna方案编制后，前端因蓝图构想暂停。现由DEV-039的新蓝图方案替代执行排程；历史研究、审查和暂停记录保留供追溯，不按旧F/I顺序开工。

2026-10-04 剩余故事资料类型专属档案（DEV-20261004-034–035）：13 kind 目录、领域 profile 和详情策略计划 Task 1–9 已实施；资料范围验证通过。项目级浏览器门 **99 passed / 19 failed**，失败在 Agent/审批、主题/对比度、交付取消、novel workflow 和阅读列等独立模块；不称全项目验收通过。world 详情通过 world-rule 所属领域提供的 project-scoped 分页查询展示绑定规则，不把它伪装成普通关系。完整类型处置和分阶段证据见[设计说明](superpowers/specs/2026-10-04-story-material-type-profiles-design.md)、[实施计划](superpowers/plans/2026-10-04-story-material-type-profiles.md)与 DEV-035。

2026-10-04 故事资料旧兼容条目入口（DEV-20261004-036）：旧 event/thread/fact entity 只读详情现在能打开各自专用管理面，再返回并读取原条目；未按名称关联、修改或删除旧 entity，也未创建 event/thread/fact 专用记录。专项前端回归、typecheck、production build 通过。项目级浏览器门的 19 项失败继续开放，由独立事项处理。详见[实施计划](superpowers/plans/2026-10-04-story-material-legacy-entry-plan.md)。

2026-10-03 世界规则简介与结构化设定（DEV-20261003-019）：实施已完成。`world_rule.summary` 作为“简介”保留；独立 profile 支持适用范围、生效条件、规则效果、限制与例外；所属世界仍由归属模块维护；详情隐藏不适用的通用关联区块。后端聚焦回归 79 passed、1 项因 Windows TestClient 挂起排除；前端相关用例 13 passed、类型检查和正式 bundle 构建通过。前端全量仍有 9 failed、889 passed、10 个未处理错误，未宣称全量通过。8765 Uvicorn 重启被 WinError 10013 阻断，profile API/live 保存未核验；未写 live vault，不暂存、不提交。详细边界见 DEV-019。

2026-10-03 作者故事资料模型与时点依据体验（DEV-20261003-010–014）：已完成项目自定义关系类型目录、世界规则专用归属、结构化人物档案和只读时点/依据投影；复核后又把关系校验与世界归属 Markdown 同步移至专责模块。Store facade 与详情页只委托/组合接线。最终领域回归 171 项、前端聚焦 61 项、typecheck、production build 和临时 vault 浏览器用例均通过。完整 `tests/test_story_api.py` 因 Windows asyncio `socketpair()` 环境挂起未运行；新增 API 由直接路由用例覆盖。live 项目没有写入样例资料；本轮按既有授权重启 8765，OpenAPI 返回 200 且确认 profile/timeline 路由已加载；关系目录和世界绑定未额外做 live 手工复核。最终 `docs_anchor_check.py` exit 0（715 OK、404 无从判断、1729 上游不可核对），`git diff --check` exit 0（只有 LF/CRLF 提示）。无提交或推送。

2026-10-03 故事资料返回入口与搜索收纳（DEV-20261003-008）：详情与新建状态的“返回”移到“故事资料”标题前；搜索栏默认折叠为图标，点击展开并支持回车搜索、Esc 收起。Figma 当前前端对齐帧 `76:294` 同步更新；8765 live 页面已刷新并核对示例人物详情与搜索展开/收起。typecheck/build 通过；自动化测试未运行。

2026-10-03 故事资料关联摘要与入口对齐（DEV-20261003-007）：复核 Figma 204 后，箭头行标签为 Noto Sans SC Regular 13px/400，数量与补充值为 Regular 11px/400，并非粗体；前端改为主文字色标签、三级文字色的 11px 值。故事线两个操作复用项目现有“登记披露”样式并右对齐。聚焦样式测试 4 项、StoryPanel 新增用例 1 项、typecheck/build 通过（1809 modules）；StoryPanel 全文件仍有 7 项旧英文枚举断言失败及 8 个未处理读取 mock 错误。8765 已刷新到当前构建并在“示例作品 → 故事资料 → 示例人物”核对右对齐。

2026-10-03 Figma 字体补正（DEV-20261003-006）：按当前 Figma 页的 `Noto Sans SC` UI 字体和 `UI/Title-17`（17px、700、150% 行高）调整全局字体优先级、故事资料标题字重与 Figma 标题行高；等宽字体优先 `JetBrains Mono`。本机 Noto Sans SC 已安装，浏览器报告可用并确认全局栈以它开头；字体未打包，缺少相应系统字体的机器仍走回退。聚焦 Vitest 3 项通过，前端 typecheck/build 通过（1808 modules）。npm 镜像不可解析（`ENOTFOUND registry.npmmirror.com`），未下载字体包。8765 服务原先停机，按既有启动请求重新启动；当前默认项目故事资料为空，未在 live 页面验证示例人物标题。

2026-10-03 故事资料登记入口悬停边框（DEV-20261003-005）：按用户反馈将关系、披露、人物认知和事实登记入口的边框改为仅悬停显示，默认透明；保留蓝字、悬停底色和标题行右对齐。前端构建通过，live 页面默认计算样式确认无可见边框，悬停样式类已加载。未运行自动化测试。

2026-10-02 巨石拆分第 4 步（DEV-20261002-016）：`backend/agent_store.py` 外提 schema/迁移到 `agent_store_schema.py`（1091 行）+ 共用小助手 `agent_store_util.py`（55 行），store 保留同名门面、锁、连接与写前门；差分用**数据库形状金样本**（117 对象/56 表/61 索引/9 版）+ 14 个函数体“只差接收者改名”的 AST 证明 + 委托 spy；聚焦 **449 + 154 passed**（5 条符号链接环境失败）；K9 变异改指新常量后实跑 **KILLED**；顺带修掉 step 3 让 `test_docs_anchor_check.py` 收集期红（44 passed）并清掉一条变异预检噪声。详见 [拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 与下方 DEV-20261002-016。

2026-10-02 巨石拆分第 3 步（DEV-20261002-015）：`backend/ai.py`（2526 行）拆为 5 个平铺模块（provider_contracts / model_catalog / model_output / provider_openai / model_settings）并留 244 行 facade；D1 用运行时命名空间冻结 125 个绑定、D2 97 个符号身份等价、D3 97 个定义 AST 相同、语句序列 97/97、D4 无环；聚焦 **338 passed**；新增 facade-patch 纪律门（先说 12 处、修完 0 处）；文档锚点 exit 0（修 10 处）、变异预检 8 条改指新 owner 后回到既有噪声。详见 [拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 与下方 DEV-20261002-015。

2026-10-02 巨石拆分第 2 步（DEV-20261002-014）：`backend/story_knowledge.py`（4027 行）拆为 4 个平铺模块并留 282 行 facade，11 个内嵌闭包提为顶层函数；D1–D6 逐项通过（含 144 个名字冻结、112 个定义 AST 相同、行为快照锁、函数体逐行证明、语句序列 113/113），聚焦 **197 + 361 passed**；当场抓到并修掉“拆分器漏掉纯语句”的真缺陷。详见 [拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 与下方 DEV-20261002-014。

2026-10-02 巨石拆分第 1 步（DEV-20261002-013）：`backend/utils.py`（1224 行）拆为 6 个平铺模块并留 154 行 facade，`note_index` 的反向 lazy import 改指 `vault_scan`；差分六门中 D1（71 个名字全在）、D2（46 个符号身份等价）、D3（47 个定义 AST 与基线相同）、D4（无回指）、D5（21 个 importer 零改动）通过；全量 **2025 passed, 12 skipped, 16 failed**，逐条归因后**本步引入的失败为 0**（14 条在 HEAD 基线同样失败的环境项，1 条并发写入者的路由计数，1 条未入索引新文件）。详见 [拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 与下方 DEV-20261002-013。

2026-10-02 后端巨石职责盘点（DEV-20261002-012）：只读盘点 `story_state.py`、`agent_store.py`、`agent_service.py`、`story_knowledge.py`、`ai.py`、`utils.py` 等 12 个候选模块的职责块、importer 面与拆分成本，登记“事务/schema owner 不可拆、DDL 已分三处共 58 张表、hub 必须保留同名 facade”三条硬约束与建议顺序；未改运行时代码、未跑测试、未读真实 vault。详见 [后端巨石职责盘点](implementation/backend-monolith-inventory.md) 与下方 DEV-20261002-012。

2026-10-02 CommandCode 模型目录端点补正（DEV-20261002-010）：模型目录失败时后端回退到单一内置 DeepSeek；当保存的 Base URL 含 `/chat/completions` 时，目录请求会错误拼成 `/chat/completions/models`。现已剥离 Chat Completions 后缀再请求 `/models`，`tests/test_ai_providers.py` 27 项通过。当前 8765 服务的 Provider DTO 仍只返回 `id`/`label`，而当前源码还会返回安全的 `base_url`/`model`，说明运行实例未加载当前工作树；重启后才能确认 UI 使用修复后的实现。详见下方 DEV-20261002-010。

2026-10-02 故事资料类型徽标补正（DEV-20261002-009）：按用户指出补改示例人物详情标题旁的“人物”徽标，Figma 节点 `17:5628`/`17:5629` 使用 `#E9F3FF` 底、`#0070DD` 字，6px 圆角、22px 高。前端 build/typecheck 通过，刷新后的 8765 页面已人工确认蓝底蓝字；未运行自动化测试。详见下方 DEV-20261002-009。

2026-10-02 Figma 视觉一致性修正（DEV-20261002-007）：已实现本轮能从 Figma 帧与变量确认的背景/边框、对话 metrics、状态行、响应式轨道、图谱/故事/交付和超宽设置排布。人工预览覆盖 1440×900、1032×768、768×1024、390×844、3000×800；用户提出运行页未显示改动后，执行前端 typecheck/build 均通过，新 hash 资源由 8765 返回 200，无需重启后端。未运行自动化测试。深色状态 tint 精确值与 207 文稿标题线仍缺少可复核源稿；492px/500px 冲突继续保留。详见下方 DEV-20261002-007。

2026-10-02 故事资料色彩对齐（DEV-20261002-008）：按用户复核修正人物选中项背景/勾选色和“已确认”徽标；Figma Light 对应 `#E9F3FF`、`#0285FF`、`#E8F5ED`、`#00702D`，徽标 6px 圆角/22px 高；Dark tint 使用精确值 `#27374A`、`#263931`。前端 typecheck/build 通过，8765 新 hash 资源 HTTP 200；刷新后的 1093×1109 故事资料页已人工确认颜色，未运行自动化测试。此记录更正 DEV-007 将深色 tint 列为无 Figma 值的暂记；文稿 207 标题线仍未核实，492px/500px 冲突仍保留。详见下方 DEV-20261002-008。

2026-10-02 Figma 实施补齐（DEV-20261002-001）：Provider 选项由独立只读接口提供，设置面改用服务端 Provider 下拉并按选择刷新 Model；项目根布局增加 8px 侧栏间距。前端 32 项与后端路由 3 项聚焦验证通过；390px 与 1440px 浏览器实测 gap 为 8px。服务现运行于 `http://127.0.0.1:8765/`。

2026-10-02 模型设置联动修复（DEV-20261002-004）：Provider 下拉返回非敏感 profile 的 Base URL/模型，选择后同步填入并用草稿测试连接；CommandCode 模型目录只列出支持 OpenAI Chat Completions 的型号。聚焦前后端 **48 passed**、typecheck/build 通过，生产浏览器设置用例通过。整套 Browser 为 115 passed / 2 failed；两条失败（1000 文稿打开 P95 365ms、已记录间歇的 novel-workflow 跨项目步骤）与本次设置改动无关，长链隔离复跑仍复现。详见下方 DEV-20261002-004。

2026-10-02 CommandCode 型号与推理强度选择（DEV-20261002-005）：目录按型号返回精确或通用强度档位，设置草稿 key 查询目录；模型切换同步更新可选档，Agent 将非默认档作为 `reasoning_effort` 发给上游。目录没有档位（含目录失败或手动输入未知型号）时保留 CommandCode 通用档，并将旧 Provider 不兼容值归一到默认档。后端聚焦 **89 passed**，设置页相关 Vitest **30 passed**，typecheck/build 通过。全前端 Vitest 的 859 条断言通过，但因 `EntityScopeSections.test.tsx`、`StoryPanel.test.tsx` 报 11 个未处理拒绝而退出码为 1；详见下方 DEV-20261002-005。

2026-10-02 图谱工作面（DEV-20261002-003）：未选中节点时隐藏详情侧栏并让画布扩展；选中可见或受限节点时显示其详情。

2026-10-01 M01–M07 产品实施已完成，M07 最终验收已执行并记录环境受限项：作者要求以 GitHub 最新 main 为基线按 TODO-001–013 执行 M01–M07；N01–N10 已由 DEV-20261001-098 验收关闭。实施基线为 9f8cab06a40bd594d0463586503fdca8751d842f。M01 盘点/合同见 [M 当前基线](implementation/m-baseline.md) 与 [M 合同](implementation/m-contracts.md)；M 阶段记录见 DEV-20261001-099 至 DEV-20261001-117。M01 仅新增可复现临时夹具脚本与文档；M02-A 将故事资料/交付迁至左侧并保护文稿入口；M02-B/C 完成八类资料卡片、关系/事件卡片及分页；M02-D 修复历史版本说明提前清空和 IME Enter 误提交；M03-A/B 完成材料身份/时点、固定协议与发送前失效复核；M04-A/B/C 完成目标审稿、freshness/证据定位、作者确认快照、durable job 执行与独立修稿候选，不自动应用且无 schema 变化；M05-A/B 完成段落局部接受，以及失败正文的持久恢复候选与受检续写；M05-C 补齐文件回执丢失时的候选恢复与损坏快照的受控待核处理；M06-A 按需复用现有章节目标/人物、Composer 当前参考预览和文档草稿，章节切换新建绑定会话且人工编辑始终可用；M06-B 增加按章节筛选和计划/已发生区分、稿件章节/故事时点双标签、证据版本与引文偏移校验，以及独立项目事件视图；M06-C 让交付预检问题可跳转到对应文稿，并在网络中断、损坏 2xx 回执或可能发生在持久提交后的 5xx/408 时保留原请求快照与 request id 供幂等核对。M04-C 确认回执已收敛为 512 KiB 内的五字段状态投影。M07 已关闭 OPEN-038/039，并经合并前复核补齐 review commit 回执预算；原始实施提交后的全量 Python 为 1,938 passed、12 skipped、15 项 Windows 环境权限失败，DEV-117 后定向 review/workflow 套件 7 项通过（全量未重跑）；前端与生产 Browser 分别 807/111 项通过。安装门与同条件性能差分等未验证限制见 M 验收。OPEN-018 的稿件顺序与故事发生顺序仍分离且未裁定。原 41 个有效日加约 25% 缓冲是估算，不是日历承诺。

GitHub 交付状态：M01–M07 实施分支已快进合入并推送至 `main`；代码与 DEV-117 补充修复的合入提交为 `d3f1cd4`。完整测试边界见 [M 验收](implementation/m-acceptance.md)。

2026-09-30 N07 durable event retention、快照与游标恢复（DEV-20260930-094）：Agent schema 升至 v9，新增 project-scoped epoch/watermark 与快照表；从 v8 迁移时保留已有事件并按最大 sequence 初始化耐久水位，删除事件后也不复用 sequence。Recovery GET 在一个 SQLite 读事务中返回完整 turn/attempt 投影、epoch、水位、最早可回放 sequence 与不透明 session/project/epoch 绑定 cursor；当前恢复投影硬限为 1,000 回合、10 MiB UTF-8，超限显式冲突而不截断。SSE 新协议优先用 opaque cursor；旧数字游标在清理兼容门开启后被拒绝并要求恢复。清理默认 dry-run、自动清理关闭；只可显式清理可靠投影覆盖的 delta/completed/progress 事件，活动回合、审批、unknown 和操作审计均保留，快照、删除与水位推进在同一事务提交。备份/恢复与项目删除覆盖两张新表，不执行 VACUUM。

N07 空间读数（临时 vault，40 条各含 2,048 个 CJK 字符的增量事件）：候选/删除均 40；page_count 301 保持不变，freelist 从 0 增至 80 页（320 KiB），SQLite 文件仍为 1,232,896 bytes（delta 0）。这证明页已可复用，不证明文件已缩小；自动清理仍关闭。

N07 验证：`tests/test_agent_event_recovery.py`、事件流、备份/删除覆盖与 v1–v8 升级选择共 **27 passed, 1 deselected**，vaultguard clean；被排除的 cursor 跨 session/project 测试单独 **1 passed** 且 vaultguard clean。合并运行时同一用例窗口曾收到 `data/.storyide/story.sqlite3-shm` mtime 变化报告；单测隔离复跑 clean，来源未能确认，不将合并那次记作 vaultguard 通过。前端相关 Vitest **102 passed**、typecheck/build 通过；bundle 主 JS 1,167.22 KB（仍高于 500 KB 建议线）。生产产物浏览器全门 **99 passed（2.3 分钟）**；其中 1000 回合历史含 5,000 条事件重放、1,000/1,000 条作者原话、完整打开 733 ms、首绘 640 ms。文档锚点门待收尾。未运行真实 Provider canary、真实 vault 操作或 RET 退役；随后进入 N08。

2026-09-30 N08 确定性评测与报告（DEV-20260930-095）：新增 `scripts/n_evaluation.py`，固定 `n-evaluation-v1` / `k10-synthetic-v1` fixture、环境和源码 SHA-256；新增同 session/epoch、仅 project 不同的 cursor 硬判据，避免旧跨项目测试被 session mismatch 误挡。`docs/implementation/n-evaluation.md` 将同名/别名、否定误解/回忆、时点/认知、计划/正典、长章、目标 stale、摘要失效、pause/resume、谱系/重复 usage、事件恢复映射到硬断言，并将确定性、性能、真实质量分栏。固定 pytest 套件同环境重复 **2 轮，各 309 passed、0 failed、0 skipped**；需 loopback 的 stub 初次因沙箱 socket 权限失败，获准本机绑定后两轮通过。合并轮次的 vaultguard 均报告不同的 `story.sqlite3-shm` mtime 窗口；命中测试使用 `tmp_path`，但来源未确认，单独复跑的分页竞态测试 clean，不把合并报告标为 clean。`n-evaluation.md` 专项锚点 **20/20 OK**；真实 Provider 写作质量未运行。随后进入 N09。

2026-09-30 N06 统一诊断与观测（DEV-20260930-093）：新增只读 `AgentDiagnosticsService` 与 `GET /api/agent/sessions/{session_id}/diagnostics`。报告按服务端 project/session scope 投影最近 100 个 attempt、至多 1200 个生命周期 milestone 和 200 个 operation 状态；给出排队/运行/首正文/取消收敛耗时、重启恢复计数、usage 完整度及全局/项目/session 容量占用。attempt/event 时钟倒退标 anomaly；高增量流只留下首正文时间，不让 delta 淹没生命周期状态。诊断 SQL 只读现有 owner 行，未增 schema、未接 `/api/stats` 或外发遥测；响应不取 prompt、正文、异常文本、provider 帧、operation 参数/结果/错误或文件路径。运行取消由 owner 幂等记录不带理由的 `run_cancel_requested` 事件，用于计算收敛时间。

N06 验证：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_diagnostics.py --tb=short`（**10 passed**，vaultguard clean）；Agent/事件/队列/任务/取消组合（命令见下）**127 passed**，vaultguard clean。启动、发布路径与 Agent 重建组合 **78 passed, 1 failed, 1 deselected**；唯一失败 `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 检出 6 个未入索引路径（含本轮新增模块、先前已有的 `agent_task_service.py` 与 TaskContextPanel 文件），共享索引按要求保留，未暂存。`.venv/bin/python -m py_compile` 与 `git diff --check` 通过；P02 `--check-anchors` 382 项 stale 0、保留既有 MX9/MX134 重复锚点。未运行完整 mutation battery、真实 Provider canary、真实 vault 或 RET 退役。随后进入 N07。

N06 Agent/事件/队列/任务/取消组合命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_diagnostics.py tests/test_agent_event_stream.py tests/test_agent_durability.py tests/test_agent_tasks.py tests/test_agent_admission.py tests/test_agent_release_hardening.py tests/test_job_late_result.py tests/test_http_story_workflows_router.py --tb=short`。

2026-09-30 N05 容量、背压与公平调度（DEV-20260930-092）：共享 `execution_admission` 接入既有 AgentStore/AgentService 和 DurableJobService/StoryJobWorker，不增第三个模型循环或 schema。默认全局/项目/Agent session running 槽为 **1/1/1**；混合 Agent/Story Job queued 行上限为 **200/50/32**；执行 JSON payload 上限 **512 KiB UTF-8**。满队列返回 429 `capacity_exceeded`，payload 超限返回 413 `payload_too_large`，事务回滚且不留半条记录；Story Job enqueue 与 claim 均在 `BEGIN IMMEDIATE` 下检查。Agent runnable attempts 按已知项目轮转；paused batch 和同 session 前序 `waiting_user` 不挡住其他 runnable project。Agent 内嵌 `run_story_narrative` 通过父 attempt + lease token 复用同一槽，过期/错误 token 不可续租或冒领；过期/null lease 不占槽且 heartbeat/迟到结算被拒，当前 project 恢复时保留显式 `outcome_unknown`。既有慢 SSE、取消、Provider timeout 与重启恢复路径通过回归。README 已声明单 StoryIDE 进程/单 Uvicorn worker；跨进程 SQLite claim 保护不等于多 worker 全链路支持。

N05 验证：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_admission.py tests/test_job_late_result.py tests/test_ai_jobs_rag.py tests/test_http_story_workflows_router.py tests/test_agent_durability.py tests/test_agent_event_stream.py tests/test_agent_tasks.py tests/test_agent_audit_remediation.py tests/agent_runtime/test_core_service_flow.py tests/test_agent_rebuild.py -k 'not test_a_provider_that_goes_silent_becomes_provider_timeout_not_a_hanging_turn' --tb=short`（**186 passed, 1 deselected**，vaultguard clean）；被排除的 loopback timeout 用例用仓库已授权的精确命令单独重跑（**1 passed**，vaultguard clean）。唯一告警为既有 Starlette/AnyIO `BlockingPortal` 弃用。无 real Provider canary、真实 vault 或 RET 退役。随后进入 N06。

2026-09-30 N04 成果谱系与重试用量（DEV-20260930-091）：Agent schema v7/v8 增加同项目无环 artifact parent、retry source、每 attempt 耐久 usage 与 applied result；成功的旧 attempt usage 和旧 apply 证据按白名单迁移，非法/无价格版本的费用保持未知。项目成果 API 提供 task/item 归属、来源详情与不含旧正文的限量修订审计；成果区可选择/清除来源、查看可用来源全文、失败 attempt、版本摘要和实际写入 operation/路径/写后指纹/章节修订。apply 仍走 fingerprint/CAS 和作者确认，Story Commit 仍由原作者流程单独创建。后端 artifact/runtime/task 聚焦 **121 passed**、备份/删除/恢复 **42 passed**，vaultguard clean；前端 **691 passed**、typecheck/build 通过，生产 bundle 浏览器门 **99 passed**。F07 对比度用例最初命中折叠的用量说明，改为只采可见段落后单项与全门通过。构建主 JS 为 1,165.81 KB，仍有既有 500 KB 建议提示。未运行真实 Provider canary、真实 vault 或 RET 退役。N04 退出，进入 N05 容量、背压、公平性与取消。

N04 验证命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_artifacts.py tests/test_agent_artifacts_apply.py tests/test_agent_durability.py tests/agent_runtime/test_core_runner.py tests/test_agent_tasks.py --tb=short`（121 passed）；`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_project_backup_service.py tests/test_project_deletion_gates.py tests/test_backup_restore_gates.py --tb=short`（42 passed）；`npm --prefix frontend test`（691 passed）、`npm --prefix frontend run typecheck`、`npm --prefix frontend run build`、`npm --prefix frontend run test:browser`（99 passed）。`.venv/bin/python scripts/docs_anchor_check.py`：2834 anchors，0 defect；`git diff --check` clean。

2026-09-30 N03-D 对话批次进度与刷新恢复（DEV-20260930-090）：现有任务上下文区从服务端读取批次，展示 completed/total、各状态计数和 item 状态；可为未分批目标创建耐久 batch，但不会自动启动模型。当前会话关联后，作者逐项选择目标到输入区，再由既有 Composer/AgentService 发送绑定 task/batch/item 的消息；暂停与继续使用稳定 request_id 和 control_version CAS。切换任务与刷新会重新读取项目内批次，整页刷新后暂停状态仍可恢复。前端测试 **682 passed**、typecheck/build 通过，生产 bundle 浏览器门 **99 passed**（含刷新恢复/继续）；没有 backend schema 变更。构建仍有主 JS bundle 超过 500 KB 建议线的既有提示。真实 Provider canary、真实 vault 与 RET 退役均未运行。N01、N02、N03-A/B/C/D 已退出，N04 成果谱系与重试用量接续。

2026-09-30 N02-D 现有对话 UI 接入（DEV-20260930-086）：对话内可创建/切换多目标任务、按文稿名/路径筛选并绑定 1–32 个有当前指纹的文稿、把不同同项目会话显式关联、浏览目标/来源/摘要/决定，并人工创建、修订和接受摘要/决定。任务选择不 remount Composer；同一 session 的未提交文本保留。任务创建遇到网络/服务端未知结果时锁定表单并用缓存的目标指纹、原 payload 与原 request_id 重试。真实临时 vault 的浏览器链路覆盖三文稿、session link 和摘要接受。前端全套 **676 passed**、类型检查/构建通过、生产 bundle 浏览器门 **99 passed**；任务 API 路由调用守卫通过且 vaultguard clean。构建有既有 bundle size 提示（主 JS 约 1.15 MB，超过 500 KB 建议线）。N02 全部切片退出，进入 N03。未运行真实 Provider canary、未读真实 vault、未执行 RET 退役。

2026-09-30 N02-C 摘要与作者决定闭环（DEV-20260930-085）：支持 task 摘要创建、CAS 修订、待审/接受、由接受动作生成持久决定；决定编辑产生待确认修订；来源 turn.version 或 artifact_version 改变后持久标 stale 且拒绝接受。Agent schema 升至 v4，保留 v3 旧 summary/decision 行并补幂等/失效元数据；20,000 字符文本的规范化摘要请求限制为 78 KiB UTF-8。task/schema/summary/backup/delete 聚焦回归 **47 passed**、vaultguard clean；随后进入 N02-D。未运行真实 Provider、未读真实 vault、未执行 RET 退役。

2026-09-30 N02-B 同项目跨会话关联（DEV-20260930-084）：在 N02-A task/item 基础上，新增 request-id 幂等的 session link；task 读取返回 link 元数据，不返回 transcript 或授权。关联校验 task、item、session 均属同一 project；外部 project 与不匹配的 item 返回相同 404。Agent schema 升至 v3，v2 旧 link 可保留并安全回填，重复的旧未限定 link 拒绝升级且不改数据库。task/link/迁移/备份/删除聚焦回归 **43 passed**、vaultguard clean；随后进入 N02-C。未运行真实 Provider、未读真实 vault、未执行 RET 退役。

2026-09-30 N02-A 任务/目标身份闭环（DEV-20260930-083）：在 Agent 专属 schema v2 新增有序 task/item、服务端稳定 ID、request_id + payload hash 幂等、项目边界与 40 KiB UTF-8 payload cap；接入 task 创建/读取 API，并纳入备份、恢复和项目删除。旧无 marker Agent 库升级保留 session 行；未知 schema 在写入前拒绝。聚焦回归 **38 passed**、vaultguard clean；随后进入 N02-B。未运行真实 Provider、未读真实 vault、未执行 RET 退役。

2026-09-30 N01 盘点与合同冻结（DEV-20260930-082）：N01 逐项核对 B05、AgentStore/AgentService、story_jobs、备份/删除、K/R 交接；新增 [N 合同台账](implementation/n-contracts.md) 与 [N 基线](implementation/n-baseline.md)。隔离聚焦回归 **531 passed**、vaultguard clean；N02–N10 owner、测试计划、数据影响和合成规模已登记。无产品代码/schema 变更；随后进入 N02。真实 Provider、真实 vault 与 RET 退役均未执行。

2026-09-29 N/RET 规划记录（DEV-20260929-081）：作者要求制定供 Luna 后续接手的 N 详细方案，并给当前保留项排实施期。[N01–N10](superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md)已补齐目标、切片、数据/协议、失败测试、退出门与开工提示词，估算 35 个有效工作日加缓冲；[RET 专项](superpowers/plans/2026-09-29-legacy-retirement-plan.md)安排 N 内保留/盘点、N10 后证据筛选、M 内迁移及 M07 后兼容期满足时分批退役。截至当日 N01 与 RET 删除均未启动，未创建或发送 Luna 任务；本条只记录规划，不代表产品验证。旧计划文件名沿用以修复既有 N 链接，实际接手人为 Luna。

2026-09-29 R 状态记录（DEV-20260929-080）：DEV-079 发现的应用级插件路由隔离、项目删除失败恢复、Provider 慢流定时刷新三项问题已修复并重新验收。R02、R07、R09 相关退出条件已补证。详见下方 DEV-079/080、[R 审查报告](implementation/r-plan-review-20260929.md)与更新后的[R→N 交接](implementation/backend-organization-handoff.md)。

2026-09-29 R01–R09 结构整理与全链路验收（DEV-20260929-078）仍是历史阶段记录；DEV-079/080 补齐独立复核发现的三个正确性/流式缺口并重新核验相关退出条件。当前全量 Python 为 **1734 passed**，P06 A/B 使用本轮新窗口通过既定预算。N01 尚未开始。真实 Provider 未运行，真实 vault 未读取；共享工作树的原有混合 Git 状态及未跟踪材料保留。当前证据见 DEV-20260929-080 与 [R→N 交接](implementation/backend-organization-handoff.md)。

2026-09-28 计划实施状态（DEV-20260928-033）：R01 合同与基线已收口，R02 配置/装配/生命周期开始实施。[R01 合同台账](implementation/backend-organization-contracts.md)和下方记录保留同探针差分、完整验证读数及真实 vault 误触事件；该事件没有被读取、检查或回滚。R 后端整理仍按 R02 → R09 顺序，不恢复撤销的 0.7.0 Harness 方案。

2026-09-28 排期与计划补齐（DEV-20260928-032）：作者确认 K 后主线为 R → N → M，并要求编写 R 详细计划。[R01–R09 后端整理计划](superpowers/plans/2026-09-25-backend-organization-qwen-handoff-plan.md)现已按当前代码补写，沿用历史链接文件名；后由 DEV-033 开始实施。R01 从 DEV-031 修复后的实际树重采契约与验证基线，不恢复撤销的 0.7.0 Harness 方案。

2026-09-28 实施审查补记（DEV-20260928-030）：在 K01–K10 已记录通过后，独立复核发现五项可复现的上下文契约缺陷（误解投影、披露轴合并、预览版本/接线、无 POV 扩权、正文重复）。详见[审查报告](implementation/k-plan-review-20260928.md)。历史通过记录保留；这些缺口待修复与重新验证，不以既有全绿结论覆盖。

2026-09-28 修复复核补记（DEV-20260928-031）：KR-01–KR-05 已修复并通过聚焦后端、Agent runtime、Composer 与复现门；本轮暂未跑全量 Python/浏览器/真实 Provider 门。具体证据、边界和提交状态见下方记录。

2026-09-28 当前状态（DEV-20260928-029）：K01–K10 退出复核通过，K 计划已交付。K10 完成 §7 合成场景与范围硬门、全量后端/前端/浏览器门、旧库迁移、备份/恢复、安装布局和五轮性能对照；详见 [K10 验收与交付](implementation/k10-acceptance.md)。真实 Provider 写作质量仍单独等待作者授权；未读取真实连载稿。OPEN-018 的稿件顺序语义仍未裁定，现有界面只表达故事时点，不据此推断“前文”。后续阶段按路线图继续，不在本记录中提前开工。

2026-09-27 澄清更新（DEV-20260927-033）：OPEN-028 按 DEC-005 的默认排除执行；OPEN-027 的投影归属由打包层负责（既有 DEC-004 的技术落实）。模型侧精确 excluded 数量已由 DEC-004 排除，不再待裁。以上均待实施验证；不改变现有测试读数或阶段验收状态。

2026-09-27 决策更新（DEV-20260927-026 / DEC-003–008）：作者在本聊天明确授权“六项你来裁定”，OPEN-019 / 021 / 022 / 023 / 024 / 025 已由 Codex 代为裁定，状态统一为**已裁定、待实施与验证**。下表既有实现读数及历史“等裁”措辞不构成当前决策状态；六项以新决定为准，阶段验收仍未完成。§8-1 / §8-2、事件与线程节点是否进入候选不在本次六项授权范围内。

2026-09-28 状态回核（DEV-20260928-005）：OPEN-019 的 DEC-003 已有实现和对应判据；此前把整项写成“仍等作者选择”属于状态过宽。引用身份与被挡/不存在查询的针对性判据本轮通过。其当时阶段状态由后续开发记录更新；OPEN-018 仍约束 K08 的“前文/本次参考资料”顺序说明。

以下为统一归档时从既有记录迁入的状态，不表示本轮重跑测试或重新验收。状态变更必须关联下方开发记录 ID 与证据。

| 范围 | 当前记录口径 | 依据 |
| --- | --- | --- |
| 排期 | 当前主线 F → K → R → N → M；其后接 A01–A03。A04 需 K09/K10、OPEN-018 作者决定和 M01 证据满足条件；A05 目前仅为需求评估闸门。P 为已交付基线 | [A01–A05 后续路线](superpowers/plans/2026-09-26-author-workflow-expansion-roadmap.md)、[原计划索引快照](archive/development/plan-index-before-unification-2026-09-26.md) |
| P / F | 既有记录为已交付；遗留问题与真实 Provider 条件仍须分别追踪 | [P 历史记录](implementation/v0.6.0-python-pi-agent-core-progress.md)、[F 历史记录](implementation/v0.6.0-frontend-workspace-progress.md) |
| K02 | K02 已于 DEV-20260928-016 通过退出复核。以下流水是各开发记录当时的历史观察；版本/来源拆分、稳定 ID 与不按名字猜测、强制 PATCH CAS 的当前状态以 DEV-20260928-014 / -016 为准。 真 CAS + 导航 + 迁移/恢复证明**已收口到可判程度**：恢复发布那一步的 Windows 根因修掉、旧包恢复与新表端到端读回有判据（DEV-20260926-016）；「更新入口逐一核实」做完全量并修掉两处空守卫（DEV-20260926-023）。**旧库迁移那一格已量成可复现判据**（DEV-20260927-008）：把现形状库削回旧形状（DROP K03 七表 + 两个后加列 + marker）再开，七表与两列补回、四类行一条不丢、episode 只补一段、重开零变化、库比代码新则拒；顺带把预检面 `dry_run_migration` 从"比一个自 0.3.0 起从没动过的整数"改成 `StoryStateStore#probe_schema`（在临时副本上跑**真迁移**再差回来）；「新表不漏备份」那条守卫的分母从"当前库里存在的表"扩到"后端源码里会建的表"（49 张写 `project_id` 的：45 进清单 / 4 登记理由 / 0 两边都不在，DEV-20260927-009）。**旧库那一格已从"形状等价"升到"真旧码产物"**（DEV-20260927-013：`scripts/k02_old_vault_migration_proof.py` 在 0.3.0 那棵树上亲自 seed、现树开同一份库比八条规则，七处反向抽查逐处问过"撤掉它哪条该红"；顺带证伪了我自己第一版的 R7 —— 挡住旧事实的是缺认知不是披露）。**当时仍开放三句**：版本列服务端生成 vs 调用方自填（含 `revision_id` 兼职来源戳）、身份映射（`UNIQUE(kind,name)` 与同名回落）；**K02 片（2026-09-27 规则文档反向同步）**：`sync_story_rule_documents` 那四个 upsert 此前**没有任何函数级判据**，补上之后实测三处丢更新（entity / relationship / fact 同时写`metadata` 整列时会抹掉作者刚写进去的键），thread 那一处绿是因为它在循环里又读了一次现值（把这条实测钉进判据）；四处现在都走 `backend/story_record_markdown.py#_sync_write`（守卫钉在**调用方读过的那一行**的 `updated_at` 上，撞车才重读重算），而 `facts` / `relationships` 原本根本没有会前进的守卫令牌 —— 两张表的 `revision_id` 与 threads 同一形状（服务端写一次不前进），故 `backend/story_state.py#update_fact` / `#update_relationship` 各补了一道 `expected_updated_at`（SQL 条件 + 查影响行数，与 `update_thread` / `update_entity` 同口径，**不动** `revision_id` 的语义）。顺带量出新缺陷 OPEN-025：GUI 建的事实被写进 `## 关系` 小节，反向同步把它当关系解析 ⇒ 事实这一族“文档→正典”那半从来就没通过（DEV-20260927-020）；**同日续片（DEV-20260927-021）**：`backend/story_record_markdown.py#_persist_story_record_source` 剩下那三支（relationship / fact / thread）带的 `expected_revision_id` 被实测证伪为**假牙** —— 这三张表的 `revision_id` 由调用方自填、服务端写一次不前进，于是三条新判据一上线全红（作者同时写的 metadata 键被整列覆写抹掉）；四支现在都接在同一份 `backend/story_record_markdown.py#_sync_write` 上（守卫钉在调用方读过的那一行的 `updated_at`，撞车才重读重算），上一片为 entity 那一支写的 bespoke 重试循环一并收进来，旧注释里那句「另外三支都带了预期版本」随之更正；**同日再续（DEV-20260927-022）**：上一片读码定位到的那处（`backend/story_record_markdown.py#sync_story_rule_documents` 里 `remove_stale_record` 摘线程成员那一步整列裸写）先写成判据再改 —— **第一版判据是绿的，绿不是挡住了**：窗口演在「读列表」那一次上，而这一趟同步前后读了三次线程表，删除那一步读到的是新值；把注入换成「在同步落笔那一刻让并发者提交」（wrap `StoryStateStore.update_thread`）之后当场红，红法是并发加进来的成员被落笔之前那份成员表抹掉。修法是抽出唯一 owner `backend/story_record_markdown.py#_detach_entity_from_threads`（守卫 + 撞车后按新读到的成员表重算），`#_delete_story_record_impl` 与同步那处都改为调它 —— 同一份逻辑此前有两份，一份有牙一份没牙；**片（2026-09-27 同日，DEV-20260927-024）**：「K02 / K03 / K04 那几张新表纳入项目删除」这句从读码升级成读数 —— `tests/test_story_navigation.py#test_deleting_a_project_clears_every_navigation_and_phase_table` 把九张表逐张点名 `deleted_rows`（认知、披露、线程节点、事件、关系阶段、位置边、位置、目录成员、目录），并钉住另一个项目一行不动；既有那条 delete_project 判据只建实体与故事线，量不到这一族。牙检两处的读数顺带改掉了我写在 docstring 里的因果：把「目录成员」从删除顺序里摘掉，红的不是外键失败，而是它被父表级联先清空、计数报 0 ⇒ 这一格量的是「这张表有没有被自己的 DELETE 点到」；**同日再一片（DEV-20260927-025）**：把上一片 D1 读数与产码注释对不上的那句核清楚了 —— `backend/story_state.py#StoryStateStore` 里「反过来删会撞上外键」这句**没有依据**：五对父子表（目录→成员、关系→阶段、位置→边、事件→节点、实体→认知）各真删一次再回滚，**没有一对抛错**，子表的键是 `ON DELETE CASCADE`（四对）或 `ON DELETE SET NULL`（节点上的 `event_id` / `position_id`）；⇒ 顺序真正要的是「逐表计数说实话」与「别静默断链」。注释已按实测改写（只改注释），并新钉 `tests/test_story_navigation.py#test_deleting_a_parent_row_first_cascades_or_detaches_instead_of_refusing`；牙检 F1 / F2 把那两条键改成 `RESTRICT` 才第一次出现旧注释所说的 `FOREIGN KEY constraint failed` | DEV-20260926-016、-023、-025、DEV-20260927-008、-009、[K 历史记录](implementation/story-knowledge-context-progress.md)、DEV-20260927-020、DEV-20260927-021、DEV-20260927-022、DEV-20260927-024、DEV-20260927-025 |
| K03 片 1–6（故事位置、关系阶段、事件与故事线节点，含 HTTP 读法；片 4＝阶段作用到送给模型的材料；片 5＝计划阶段不升格为既成事实；片 6＝事件/节点成为范围受限候选） | K03 退出复核通过并在 DEV-20260928-019 以工具清单和真实网关回包再次复核。事件与故事线节点已进入唯一候选发现入口；认知、披露、证据范围闸作用于常规与固定来源；节点正文不复制父线程或关联事件正文。原始处理器清单保留作者审计身份，网关模型内容移除隐藏身份与正文。 | DEV-20260926-002、-003、-004、DEV-20260927-016、DEV-20260927-017、DEV-20260927-023、DEV-20260928-018、-019 |
| K04 片 1–2（认知、披露、统一范围判定 + HTTP、Agent 工具与图谱 DTO） | K04 退出复核通过（DEV-20260928-019）：正典/人物信念分离、未知认知显式降级、发生与披露双时点、证据过期、HTTP 与 store 共用判定、真实 Agent 上下文与图谱按 POV 服务端过滤均有判据。POV 图谱可见记录附完整范围判定，隐藏记录无标签/正文，结构边随隐藏端点移除。OPEN-020 的全入口清单仍是 K06 验收项，不阻止 K04 已列出的出口合同通过；K08 负责作者界面的点名入口。 | DEV-20260926-005、-006、DEV-20260928-019 |
| K05 片 1–3（上下文准备服务 + 发现归一 + `build_context` 换到新打包层 + 夹具验收面） | K05 退出复核通过（DEV-20260928-020）：五项退出判据在当前入口均通过——长章尾部必需段落入包、无关材料不挤掉必需来源、预算不足显式报缺口/部分覆盖、续写/改写/检查/规划分别应用选择额度、manifest 与实际模型块字节一致。事件与线索节点已纳入候选后仍共享同一预算和范围过滤。 | DEV-20260926-007、-008、-009、-010、-012、DEV-20260928-020 |
| K06 片 1–42（翻向 + 工具补查/检索/图/正典读/记忆/旧历史携带同一范围 + 入口透传 + 端到端对账 + 全入口实测清单 + 历史差分 + 交付物两条读路径与差分里的字符串格子 + 审计/发现两条派生记录 + Agent 记忆这条通道（打包层与运行时段）+ 规则文档这一载体（量出，未处置）+ 挂起的提案清单 + 清单面八格改成先判后切 + 检索/派生三处同样改成先判后切 + 诊断清单接闸（量具补上第三类身份键）+ 项目技能这一载体量出来 + 叙事运行两面接闸 + 清单表加第五堆（端的不是项目材料）+ 设定候选清单接闸（顺带量出「在册却没牙」与「空身份把 POV 问炸」各一处）+ 第八种载体：项目行自己的自由文本（量出，未处置）+ 真仓库夹具与第三把尺子（被挡记录的文件路径整条回来）+ **项目技能那一族的五处入口收口**（片 19 量出、DEV-20260927-030 挡下清单/正文/系统索引三格，DEV-20260927-031 补上文件系统遍历与检索语料两格 —— `read_file` 整份读、`list_directory` 连加载失败那份的名字、`search_files` 占掉 `max_results` 的名额、`search_story_context` 把 `SKILL.md` 当笔记语料，四处接同一个 owner，**片 29 补上第七处 `git_diff`（技能与规则文档的非章节那一半整块不回）并挡掉规则原文三格工具面**：分区 **32 有闸 / 1 只剩身份字段 / 5 整段正文漏 / 3 未证 / 3 端的不是项目材料**，剩那 5 格里两格在打包层（等 OPEN-027）、一格项目行文本（等 OPEN-028 那句读法）、一格未标注记忆、一格片 25 的搭车标题）**片 31（DEV-20260927-035）**：未标注记忆那一族在工具面 / 打包层 / 运行时段三个面裁掉（分区 → 33/1/4/3/3），并按 DEC-004 的澄清把 `excluded.*` 的真实条数从模型面收进作者审计（出口一次改写）；顺带补住 `_get_agent_memory` 在 kept 变空后回落整行的漏、以及登记两句裁定的矛盾 OPEN-030）**片 32（DEV-20260927-036，DEC-004 主体）**：范围裁后投影的纯规则下沉成 `backend/scope_projection.py` 一份，打包层的 `fingerprint` 只对**可见投影**算（实测：只改视角读不到的那条事实，`model_input` 一字不变而指纹会变；摘掉被挡行的身份五格与 retrieval 那三项裁前产物之后才稳），`budget.omitted_count` / `candidate_count` 这类精确隐藏条数从模型面收进 `scope_audit`，模型侧换成一个不随隐藏材料增减变化的 `scope_limited`）**片 33（DEV-20260927-037，DEC-005 落到打包层）**：装行那一道按 DEC-005 把四份作者规则文档与项目自带技能那些行标成范围省略（量出**技能族的第八处入口**：技能以普通 `note` 行整份进 POV 的包，`model_input` 带 119 字正文），打包层新增一族缺口 `scope_project_free_text`（只报数不报名）；路径口径下沉成 `backend/project_text.py` 一份，工具面与打包面共用（改一次口径两面一起红，已按变异验过）；`get_story_project` 按 OPEN-028 裁成 B 的那一读只清 `description` 且只在真裁掉字时报数 ⇒ 分区 **33/1/4/3/3 → 34/1/3/3/3**；顺带量出并登记 OPEN-031（检索切块把 `<!-- storyide -->` 打断 ⇒ 嵌块判定在那条通道失明），裁块那一格判据搬到通道可控的章节正文上（搬完重验有牙）**片 34（DEV-20260927-038，OPEN-031 归因，产码未动）**：那一格的根因不是索引切块而是检索摘要窗口（`_snippet` 取命中点前 60 字、共 180 字 ⇒ 必从中间切开 60 字长的标记），于是挡不挡取决于查询词落在块前还是块后；钉一条两侧都会红的现状判据（块后＝半截标记 + 正文照旧进 `model_input`；块前＝标记完整、裁得动 + 笔记自己的话留着），清单面分区一格没动 **34/1/3/3/3****片 35（DEV-20260927-039，DEC-007 第 1 片）**：新增 `story_visibility_grants`（项目内 POV 名单，形状跟着认知/披露走，`entity_id` 级联）并接满七处登记（建表索引 / 备份对账 / 提交快照 / 恢复 / 历史差分（含 `frontend/src/services/history.ts` 的 `DIFF_COLLECTIONS` 一项）/ 项目删除优先序 / 项目隔离），`record_scope` 把 `visibility` 接成**第三道门**：`public` 只是"可继续按两轴判"、`private` 含作者档永不进模型、`pov-limited` 要显式名单（端点不自动授予知情，空名单拒绝并提示补标）、未知值拒绝；**门关着就不再问两轴**（免得把作者点过的限制混进 `coverage_gap` 计数）；八条判据 + 五处变异都有牙，既有那两条"新表必须进备份清单"的门实测会替我盯住漏登记；对外读写与 `OPEN-032`（`pov-limited` 在作者档那一支的读法）待下一片 | **K06 退出复核通过（DEV-20260928-021）**：当前工具清单 44/44 已归组（40 GATED、3 无项目材料、1 控制流；身份/正文漏项与未证均为 0）；直接查询同态、路径/备注裁剪、端到端 Provider/manifest 对账、预算与既有恢复/审批/request_id/单流协议均有本轮回归证据。以下是此前各片的历史实现流水，保留原读数。两个开关已翻；`get_current_context` 不再写死作者档，选段进包；`search_story`/`read_chapter`/`read_file`/`search_files`/RAG/图/正典 getter/记忆检索/旧历史都问同一处范围判定并报 `withheld`；`preview_story_context` 与 `backend/main.py` 两处入口已透传 `viewer_entity_id`/`story_position_id`，`history_scope` 事件有断言；量出并修掉五处更深缺陷（认知轴套在载体上、桶额度只算字符、两遍打包报错理由、历史里 `details` 只是状态信封、复合 id 问判定会 500）+ 笔记里嵌入正典块的泄漏（裁块 + 重算指纹）。§6 两句退出各有端到端判据。**残余三格"判不动"只报不挡**（笔记纯散文、模型自述文本、无引用的记忆）⇒ 阶段验收未完成。**片 5（2026-09-26）改口径为"问出来"**：注册表 44 个模型可见读工具逐个实测，量出并修掉六处免检路径（列表三处、打包入口只读参数、`scope` 默认值盖掉快照、笔记块没有记录身份、语义分析整份回、交付预览端出目录）+ withheld 重复报，新判据 13 条；但清单面仍有 30 格本轮量不出（OPEN-020），"所有路径都已验"这句不成立。**片 6**：`diff_story_commit` 实测把被挡事实的改前改后一起带回（`$.diff.facts.changed[0].before.object_value`），按八族「集合名→记录类型」表逐集合裁，改前与改后一起丢、只留身份与理由，1 条判据两头带反向对照。**清单面补第二把尺子**（DEV-20260926-029）：除正文标记外再问「被挡记录的 id 有没有整条回来」，分区从 12/3/29 改成 **17 有闸 / 3 只剩身份字段 / 24 未证** —— 那 5 格是之前量得到却没量，不是新修好的。**片 7**：`git diff` 是同一段正文的第三条入口，按 `diff --git` 分块后用既有 owner 认章节、整块不回；非 ASCII 路径要还原 git 的八进制转义，否则认不出章节就等于没挡（判据含三格反向对照）。**片 8**：可核引用（逐章抽索引、问未登场人物时整条挡下）与审计生成（挡下就不真的落一份审计）也接上同一道闸；清单分区 22 有闸 / 1 只剩身份字段 / 6 整段正文漏 / 15 未证。**片 16**（2026-09-27）：八张清单表原本先截断再判范围，被挡的那一行占掉可给那一行的名额（`limit=1` 且窗口内那条被挡时 POV 档拿到**空列表**，而这些工具没有 offset，问不回来）；统一成一份 `backend/agent_tool_scope.py#_scope_window` 先判后切、凑满名额即停（实测判定 1.18 ms/条，所以不能整表判完再切），人物表与审计两处补了取数层 offset；反向抽查 MX6 暴露出「取数层不走就是死循环」，于是加了停当条件并有判据。**片 17**（同日）：同一族剩下的检索/派生三处（`search_story`、`find_story_semantic_references`、`search_agent_memory`）也给取数层补了 offset 并走同一份 `_scope_window`；`list_story_deliveries` 按实测排除（交付物那一行自己不会被挡下，闸裁的是它内嵌的章），`search_story_context` 按结构排除（它的 `limit` 同时喂五处，改顺序要先改 RAG 预算与 trace 语义）。这一轮还抓到量具自己的一处假绿：`__pycache__` 按 (int 秒 mtime, size) 认新，相邻两轮同尺寸的改动会复用上一轮的字节码 —— 反向抽查的子进程从此必须带 `PYTHONDONTWRITEBYTECODE=1` 并回读盘上文本核对。**片 18**（2026-09-27）：把未证堆逐格重扫时量到 `list_story_diagnostics` 的一行带着被挡关系的 `relationship_id`（清单表的第二把尺子只认 `id`/`record_id`/`chapter_id`，生产侧片 15 早就认键名族，量具没跟上 ⇒ 这一格在未证堆里绿着）。尺子扩到那一族键名后当场红，随后这一面接上同一道闸；未证堆 14 格改成各自的实测读数，含一处更正（`get_story_narrative_run` 实测是调用不起来，不是「回包不含标记」）。**片 19**（2026-09-27）：给表加第七个标记 + 一份真项目技能，量出 `list_skills`/`view_skill` 两格整段正文漏、`search_story_context` 在册读数多一项（笔记检索把 `SKILL.md` 当语料）；更前一格是 `backend/agent_harness.py` 把技能索引拼进**系统指令**，两档读数逐字相同 ⇒ 这一路不经过工具也不问视角。分区 23 / 1 / 8 / 12；处置等 OPEN-022。**片 20**（同日）：`list_story_narrative_runs` / `get_story_narrative_run` 两面一次判定都没跑，POV 档读到被挡那一章的整行（三格都带那条 `chapter_id`，`input` 里还有存储层写进去的章标题）；运行行自己写着 `chapter_id` ⇒ 属**可判的免检入口**，接闸而不是排队等裁 ⇒ 分区 25 / 1 / 8 / 10。**片 21**（同日）：清单表加第五堆「端的不是项目材料」（运行环境、词表、暂停面的问句三格，每次重量、拒空读数），并撤回我自己写的一条假读数——`ask_story_direction`/`ask_user_question` 那句「调用直接 ValidationError」是量具只支持一个参数造成的，补上参数就正常 deferred；顺带量到 `ask_story_direction` 是条存在性探针（记进 OPEN-019）。这一片的反向抽查还证伪了第一版尺子（只扫被挡材料时 `list_directory` 能混进第五堆），换成扫全库字符串。**片 22**（2026-09-27）：`list_story_setting_candidates` 从未证堆进有闸堆 —— 夹具缺的不是 stub provider 而是一次真 worker 结算（`DurableJobService.claim` → `finish` → `stage_setting_candidates`）；同一份夹具顺带量到两处更根本的：① `diff_story_commit` 那一格**在册但闸没有牙**（候选行的身份装在 `payload_json` 这个字符串列里，片 9 那道字符串闸解开后交给的树过滤器只裁"列表里的行"，于是从未判过）⇒ 认身份那一层现在会自己解字符串列；② 不绑章的项目级运行让 POV 档**直接报错**（空 `chapter_id` 送去判定得到 `record_id is required`），修在判定入口：批量侧先过 `_judgeable`、单条侧空身份回"判不动"。中途我加的一遍"按内容整行裁"被自己的反向抽查证伪（撤掉它判据照绿），已删。**片 23**（同日，只动量具）：加第八个标记量"项目行自己写着的自由文本"⇒ 44 个读面两档逐个问，只有 `get_story_project` 的 `$.project.description` 带它、且**两档逐字节相同**（判定对它没有答案：`projects` 不是可判记录类型，也没有披露/认知挂点）；这一格从"未证"改册进第四堆，未证 6 → 5，实测**牵动零格**（兑现上一轮"会牵动其余读数 ⇒ 单独一片"那句待办）。**片 24**（同日）：清单表配上真 git 仓库，未证堆从 5 → 3，同时加"被挡记录的**文件路径**整条回来"这把第三尺子 —— 它一上线连挖三处：`git_status` 整面一次判定都没跑（连 `scope`/`withheld` 都没有）、交付物三面把 `chapter_order` 那串文件名原样端出（差分一行里三格一起带）、预览面只裁了 `chapters` 一格而 `manifest.chapters` 没过闸。三处都接同一个 owner（`chapter_id_by_note_path` → 单条判定），路径整条抹掉；`git_diff` 按实测改成"半挡半漏"（章节那块挡住、作者改过的非章节文件随差分回来）；**片 25 量第九种载体（关系行自己的 `notes`）**：被挡那一行零牵动（裁整行的闸连行里的字符串一起裁掉），而**允许给出**的那一行把未披露章的标题带了出去 ⇒ 分区现值 **26 / 1 / 11 / 3 / 3**，第四堆第一次出现"判定答了可给"的一格；**片 26 把 `event`/`thread_node` 这两类可判记录第一次送进清单表**（夹具此前从没造过它们）：44 面里只有 `diff_story_commit` 端得出事件，而它的注解行族（`cognitions`/`disclosures`）把被挡事件的 id 与注解正文一起带回 POV 档 —— 已按被注解记录补一道闸（DEV-20260927-018），分区现值不变 26 / 1 / 11 / 3 / 3；**片 27 给清单表补第四、五类形状**（允许那一行里的**一串 id**、以及**以记录 id 当键**的那一格），两处都落在交付物的章目索引上（`included_chapter_ids` / `manifest.chapters` / `manifest.revisions`），按片 24 已裁的口径整格抹掉并留痕；同时改掉量具自己那处宽免（“留痕不算”原先沿路往下传，根上点名一次就整包免检）—— 分区现值仍 26 / 1 / 11 / 3 / 3，`participant_entity_ids` 一形登记为实测零格、处置等 OPEN-019（DEV-20260927-019）**片 37（2026-09-27，DEV-20260927-041）**：DEV-040 下一步① 落地 —— 七处判定入口不再按 `filtered` 短路，**作者档也问同一处判定**，`private` 那行的正文不再由 `diff_story_commit` / `get_story_relationship` / `list_story_audits` / `list_story_relationships` 带进模型输入（片 36 那张现状表归零并换成正面断言）；**另量到第五处、那张表覆盖不到的一面**：打包层 `context_prep.py#_apply_scope` 在作者档整段不跑，作者档的 `included` 里确实带着 `private` 那一行 ⇒ 记录判定改成两档都跑，DEC-005 那三族自由文本裁块仍只在 POV 那一趟。代价实测（作者档 `limit=20` 清单面）`1.29→14.82 ms` / `0.63→13.87 ms`，四组反向抽查各有对应判据红。**片 39（2026-09-27，DEV-20260927-043）**：7 项等裁里第一项落地 —— OPEN-031 按作者授权代裁成 DEC-010，
检索摘要的窗口不再切开嵌块标记（`backend/story_rag.py#_outside_embedded_marker`，标记正则提进 `backend/vault_notes.py#EMBEDDED_MARKER_RE` 一份；2026-10-02 拆分前在 `backend/utils.py`），
以前漏那一档现在整行进 `omitted` 且理由说得出是嵌块，原本裁得动那一档一格没变；清单表 44 面读数**零牵动**（那几格走的是整份读文件那条路，不是摘要窗口）
| DEV-20260926-013、-014、-015、-027、-028、-029、-030、DEV-20260926-031、DEV-20260926-032、DEV-20260926-033、DEV-20260926-034、DEV-20260926-035、DEV-20260926-036、DEV-20260926-038、DEV-20260927-001、DEV-20260927-002、DEV-20260927-003、DEV-20260927-004、DEV-20260927-005、-006、-007、-010、-011、DEV-20260927-014、DEV-20260927-015、DEV-20260927-018、DEV-20260927-019 |
| K07 片 1（备份/恢复：Windows 发布根因 + 备份带走别的项目字节 + 正文与版本戳对不上） | 三处都按病因量出来后修掉：`backend/story_state.py#_ClosingConnection` 让 `with` 退出即关连接（Windows 不许改名内含打开文件的目录），`#_scope_snapshot` 补 `VACUUM`（删行不等于删字节），`backend/main.py` 的 `include=content` 与指纹同一个域。**新表端到端恢复第一次在本机成立**（ZIP→恢复到新目录→产品自己的读法答回来）。全量 A/B 从 24 红降到 11 红、新增 0 名，护栏 clean。**K07 阶段未收口**：修订失效/兼容那一格未动 | DEV-20260926-016 |
| K07 片 2（检索派生物的修订失效：误命中 / 增量 / 删除残留 / provider 换型 / 外部编辑） | 这一片**起手就是量**：动手前 `grep ensure_rag_index tests/` 是空的，检索索引的失效面此前一格判据都没有。新写 5 条（`tests/test_story_rag_invalidation.py`），量出一真一开两件事：**图那一臂会把盘上已不存在的稿子当可用材料答回来**（空 snippet 空指纹照样排进结果；修在唯一漏斗 `backend/story_rag.py#_graph_retrieval` 的 `add_note`，并按 §4.3 把挡下的条数与路径报进 trace，不静默少答），以及 **dense 臂零重叠也给 0.5 底分**（与失效无关，属检索精度，不改判据对象、记 OPEN-017 等裁）。②④⑤ 一开始就绿 = 增量重算与外部编辑跟上这两句现在有据。全量 A/B **11 红逐条不变、1328 passed（+5）、护栏 clean**  | DEV-20260926-018 |
| K07 片 3（章节重排：谁在谁前面） | 库里**没有章节顺序列**，而 `list_chapters()` 排的是 `updated_at` —— 打包层拿它的列表位置当「之前各章」。实测：把第一章挪到最后再挪上来，「前文」整段消失（`set()`），而不是排错序；不重排的那条基线当时是绿的（`updated_at` 与命名恰好同序，这就是洞能活着的原因）。修法是给「稿件顺序」一个 owner `backend/story_state.py#StoryStateStore.chapter_sequence`（`note_path` 自然序），打包层与投递交付都改走它，并删掉第二处自己排的 `_natural_key`。新判据 5 条，全量 A/B **11 红逐条不变、1333 passed（+5）**，护栏 clean。哪条轴该优先（载体命名 vs `story_positions.ordinal`）记 OPEN-018 等裁；「取消与迟到重算」那一格仍未测 ⇒ K07 阶段验收未完成 | DEV-20260926-019 |
| K07 片 4（取消与迟到重算） | 三条判据量出来：`finish` 的落笔不重复它自己刚检查过的 `status='running' AND lease_token=?`，于是作者那次取消被迟到的结算盖掉、事件流读成 `queued → running → canceled → succeeded`；`claim` 抢到 0 行也照样发租约（= 发一把注定失效的）；反方向那格今天是绿的 —— `ensure_rag_index` 中途炸掉之后表与哈希逐条不变，没有"半新半旧还标着已刷新"，本轮第一次有据。修法是三处读-改-写都让落笔重复检查、把"改到 0 行"当成拒：`lease_invalid` / `already_claimed` / 取消抢到 0 行就回读返回（不回头改终态）。全量 A/B **11 红逐条不变、1336 passed（+3）**，护栏 clean。**并发证明分三层**（DEV-20260926-021/022 补写）：插桩与线程两层**有牙**（撤守卫后线程版 3/3 红），进程层判据写出来了但撤守卫后仍绿 = **无牙**，所以「进程级双领」按未证记名；`heartbeat`/`retry` 仍只读码看过 ⇒ K07 阶段验收未关闭（还差作者裁的 OPEN-001/003/017/018）。**片 5（2026-09-27，DEV-20260927-044）**：
"整套里才红"的那条线程判据**不是 flake，是真缺陷** —— 负载下 8 个 worker 一轮只消化 1~2 条活、其余全被 `already_claimed` 撵走，
6 条 job 四轮排不空（读数在记录里）。`claim` 的两种问法分开：点名抢输仍报错，讨活抢输换下一条（上限 200）；
新增插桩判据 + 线程版"讨活讨到没有为止且不报错" + **补上跨进程版在 HEAD 上漏掉的那句断言**（那里只有 `refused = …` 赋值，
仓库没有 lint 门所以没人报）。电池 MX131 有牙；"进程级双领"那一格**仍未证**，不借本片改口。**片 6（2026-09-27，DEV-20260927-045）**：`heartbeat`/`retry` 那一格从读码升级成六条判据（产码一行未动）——
持票人才续得到期、错票连 `updated_at` 都不许碰、到期回收落 `outcome_unknown`（不是换人接着跑）、重试带齐五项绑定并前进 attempt、
四种拒答各有各的理由。**一条牙检活了下来**：把 heartbeat 的 `status='running'` 改哑判据照绿 ⇒ 真正挡事的是"进终态即清租约"，
状态那一半是重复层；判据改成量机制，并写明留着它是防御、不冒充实测覆盖。新登记 **OPEN-034**（没有血缘列 ⇒ 两次重试都自称 attempt=2，现状已钉）。
电池 MX132–MX135 四条点名全杀死；全量 **1501 passed / 0 failed**。§5.3 衍生记录新鲜度见 K07 片 8；K07 尚未逐项完成阶段退出审查 | DEV-20260926-020、-021、-022、DEV-20260927-044、-045 |
| K07 片 8（派生审计 / 草稿候选 / 交付物的新鲜度） | 新增只读 `freshness` 读数：审计按输入指纹、设定与草稿候选按可重放上下文指纹（草稿另比修订/标题/契约/正文）、交付物按章集合/顺序/修订/标题/状态/正文判定；旧审计发现不再阻塞当前交付，历史交付文件和状态不被改写。同批设定候选逐条作者确认仍可继续，其余候选会显式显示上下文已变化。新增关系状态与 POV 认知改动的直接 stale / apply 拒绝判据（DEV-20260928-007）；Story Commit 历史恢复后，候选仍按恢复后的结构化故事状态重算 freshness，apply 拒绝已覆盖（DEV-20260928-009）；稿件顺序改变、候选所依赖的前文章节退出当前上下文后也会 stale 并拒绝 apply（DEV-20260928-011）；旧/自定义上下文缺少重放参数时返回 `unverifiable`，草稿应用拒绝；草稿终态写入另有 `status='staged'` 条件 CAS，防止并发输家回写赢家结果（DEV-20260926-025、-20260928-003）；apply 还在 SQLite 即时写事务中重核上下文，并将章节 revision 与候选 applied 状态原子提交；线程判据确认并发故事写入无法穿过该 freshness/write 窗口（DEV-20260928-012）。**K07 已通过阶段退出复核（DEV-20260928-022）**：OPEN-034 已收口；OPEN-018 不属于 K07 阻塞项，须在进入 K08 前确定“前文/参考资料”的顺序轴；OPEN-019 按 DEC-003 已回核；OPEN-029 已按 DEC-013 收口。 | DEV-20260927-048、DEV-20260928-001、-003、-005、-007、-009、-011、-012、[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) |
| K07 ZIP 交付恢复补片 | ZIP 现对数据库引用的项目内历史交付文件独立打包并在新目录重定位 `artifact_path`；缺失、越权或不适合跨平台恢复的文件名会拒绝生成不完整/越权备份，恢复发布后清除临时展开目录。恢复后卡片、运行、草稿/设定候选、审计/发现与交付经产品读法可用；旧清单无 `delivery_files` 仍兼容，隔壁项目交付不进入本项目包。新增过期候选往返判据：源上下文已变更的草稿候选备份/恢复后仍显示 stale，应用继续拒绝（DEV-20260928-006）；Story Commit 恢复到与候选输入不同的关系状态后，候选仍 stale 且不可应用（DEV-20260928-009）；DEV-20260928-021 的历史矩阵为 345 passed；本轮 K07 最终交叉矩阵为 352 passed，阶段退出复核通过（DEV-20260928-022）。OPEN-034 已关闭；OPEN-018 留作 K08 开工前的顺序展示决定。 | DEV-20260928-004、-005、-006、-007、-009、-011、-012 |
| K08 | 退出复核通过（DEV-20260928-027）：本次参考资料与缺口、后端校验的固定/排除、键盘树/别名搜索/服务端分页均已交付；故事时点保持独立于 OPEN-018 的稿件顺序语义 | [K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md)、DEV-20260928-027 |
| K09 | 退出复核通过（DEV-20260928-028）：后端焦点/类型/时点/POV 过滤和 100 节点/200 边上限；旧无焦点 API 兼容；POV 投影不回传被过滤边身份；节点/关系有可访问清单与详情证据导航 | [K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md)、DEV-20260928-028 |
| K10 | 退出复核通过（DEV-20260928-029）：确定性 §7 场景、隔离/范围硬门、后端/前端/浏览器全量门、旧库与备份恢复、安装启动及同条件性能复测均有证据；真实 Provider 质量单独待授权 | [K10 验收与交付](implementation/k10-acceptance.md)、[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) |
| K10 | 当前阶段：连载场景确定性夹具、宿主集成、全量门禁、迁移/备份恢复、K01 同条件性能对照与交付说明尚未验收；真实 Provider 评估仍需单独授权 | [K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md)、DEV-20260928-028 |
| R / N / M | R01–R09 已验收；DEV-080 关闭复核缺口；N01–N10 已验收；M01–M07 已实施，OPEN-038/039 已关闭；M07 环境阻塞与未验证项见验收档案 | [计划索引](superpowers/plans/README.md)、[M 验收](implementation/m-acceptance.md)、DEV-20261001-116 |
| 作者工作流前端补充 UX01–UX05 | 仍未实施：UX01 在当前切片完成后独立修复；UX02–UX04 并入 K08；UX03-V 已有前端设计审查交接；UX05 并入 M02。主线 K → R → N → M 与原依赖不变 | DEV-20260926-009、DEV-20260926-024、[Qwen 计划](superpowers/plans/2026-09-26-author-workflow-frontend-qwen-plan.md) |
| A01–A05 作者工作流后续能力 | 作者已确认排期并形成专项路线，尚未实施。A01–A03 排在 M 后；A04 受 K09/K10、OPEN-018 和 M01 证据约束；A05 先做需求评估，实施另行立项 | DEV-20260926-026、[A 路线](superpowers/plans/2026-09-26-author-workflow-expansion-roadmap.md) |

## 未闭合问题

这些条目从既有记录迁入。关闭时填写开发记录 ID、实际证据与结论，不以日期较新或下一阶段已开工推定关闭。

| ID | 问题与边界 | 归属 / 下一步 | 来源 |
| --- | --- | --- | --- |
| OPEN-001 | K01 §8 那三格空白，2026-09-26 逐条对着现有证据复核完（DEV-20260926-023）：**(a) 恢复承诺覆盖到哪一层 —— 已可表述**：备份→恢复到新目录后，结构化记录、正文稿、故事位置/先后边/因果边/关系阶段/事件/故事线节点都由产品自己的读法答得回来，且包内不含别的项目的字节（DEV-20260926-016/018），边界是「不覆盖正文的历史版本回退」——`chapter_revisions` 只有 hash 无正文这一事实仍在。**(b) 版本语义 —— 已授权裁定：拆分版本与来源戳，PATCH 纳入服务端版本契约；待实施验证（DEV-20260928-014）**，且本轮量到实测后果：`threads.revision_id` 服务端写一次不前进，导致带它的守卫形同不存在（DEV-20260926-023）。**(c) 作者调查 vs POV 生成的用途标注 —— 已于 2026-09-27 完成实施与判据核对**（DEV-20260927-012；不再等待作者选择）。 | (b) 决策已闭合，实施验证待完成；(a)(c) 已闭合，依据见左 | [契约盘点 §8](implementation/k01-contract-inventory.md)、DEV-20260926-016、-018、-023、DEV-20260927-012 |
| OPEN-002 | 旧记录把 Codex 的 11 条技术意见多处称为“作者裁定”；本聊天明确说明它们不是作者授权 | 后续实施者：按 DEC-002 区分工程建议与确需作者选择的产品取舍 | DEV-20260926-001 |
| OPEN-003 | K02 四格现状（2026-09-26 复核）：**真迁移/恢复证明已收口**（Windows 发布那一步的根因修掉、旧包恢复与位置/事件/节点端到端判据绿，DEV-20260926-016）；**「逐一核实更新入口」这一格也做完了**——18 处带 `expected_*` 的写入口 + `story_jobs` 三处逐条读全函数体，量出并修掉两处整列 JSON 覆写的空守卫（DEV-20260926-023）；**服务端版本 vs 来源戳分离、无预期版本时的写入策略仍等你裁**（实测后果见 DEV-20260926-023：`revision_id` 不前进 ⇒ 眼下只能靠 `updated_at` 挡丢更新）；**身份映射仍开放**：`entities` 的 `UNIQUE(project_id, kind, name)` 未动，放开属对外可见的行为变更（同名实体 POST 从 400 变 200），且 `_find_entity_for_rule` 的回落到 `kind+name` 在同名多行时会取第一行 —— 要么同时规定「多义不猜、报需核对」，要么留到身份映射做完。 | K02 已于 DEV-20260928-016 通过退出复核：版本/来源、稳定身份与 CAS 链路均已实施并验证；后端焦点组 351 passed，旧库 R1–R8 通过，前端类型检查/定向 45 项/构建通过。前端全量有 1 条本地日期格式断言失败，列入 K10 复核。 | [K 历史记录末尾](implementation/story-knowledge-context-progress.md)、DEV-20260926-016、-023、DEV-20260928-014、-015 |
| ~~OPEN-004~~ 已关闭 | Windows 下备份恢复最终目录替换报 WinError 5，新表端到端恢复未获本机证明。**根因不是环境**：`StoryStateStore._connect` 每次调用新开连接，而 sqlite3 的 `with connection:` 只提交不关闭，句柄等回收才释放；Windows 不许改名"里面还有打开文件"的目录（POSIX 许），所以发布那一步只在 Windows 红，同一段代码在 Linux 绿。第一版假设"是恢复函数自己那条连接"，套 `contextlib.closing` 后 9 条判据一条没绿（假设被证伪并撤回），改由枚举活连接 + 逐文件 WinError 32 定位到存储层。**结论**：`backend/story_state.py#_ClosingConnection` 让 `with` 退出即关（事务那一支走代理、不关外层的门，另有判据钉住），9 条 WinError 5 同名红逐名转绿、全量 A/B 新增 0 名；新判据 `test_a_restored_project_answers_the_position_queries_it_was_backed_up_with` 走 ZIP→恢复到新目录→产品自己的读法问位置/先后边/因果边/关系阶段/事件/节点，本机端到端成立。归档侧证据（DEV-20260926-002）与发布侧证据现在是同一台机器上的同一趟，不再互相冒充。 | 关闭证据与修法见 DEV-20260926-016 | DEV-20260926-002、DEV-20260926-016 |
| OPEN-005 | U13 后端结算一致性及历史矛盾展示问题独立追踪，不能靠文档整理关闭 | 独立修复：核对事务与终态证据 | [F 历史裁定](implementation/v0.6.0-frontend-workspace-progress.md) |
| OPEN-006 | vendor 上游固定 commit 校验的跨平台问题及真实 Provider 复跑条件 | 独立核验：沿用既有授权边界，不自动运行 canary | [F 历史记录](implementation/v0.6.0-frontend-workspace-progress.md)、[P 历史记录](implementation/v0.6.0-python-pi-agent-core-progress.md) |
| OPEN-007 | `facts` 没有 `visibility` 列 ⇒ 一条事实要标"秘密"目前只能靠"有没有人知道它"（认知行）间接表达，读者轴的披露闸也只在作者显式写过披露行时才生效 | K04/K05：先定"秘密"在 fact 上的表达方式，再决定要不要给 facts 补可见性列（补列属对外可见的行为变更） | DEV-20260926-005 |
| OPEN-008 | 范围判定的 `purpose` 目前只有 `author_view` 与 `pov_generation` 两档；"作者调查任务"与"POV 生成"在同一会话里如何标注用途仍待作者定一句 | 作者裁定后再补第三档，实现侧不猜 | DEV-20260926-005、[契约盘点 §8](implementation/k01-contract-inventory.md) |
| ~~OPEN-009~~ 已关闭 | 浏览器门 `story-face.spec.ts:215 服务端不收的登记不进列表` 曾为 95 passed / 1 failed。**根因**（两次受控混合先排除后端，再由临时诊断件量出形状）：`frontend/src/state/story.ts` 的 6 个写动作复用读侧 `mine(projectId, generation)`，面板重新挂载推进代次后，已 200 的写回执被**静默丢弃** —— 设定列表不长、`事实主体` 下拉不渲染、面板也不给任何一句解释。**结论**：写回执改为只认"是否同一个项目"，读侧 `mine()` 守卫不动；新竞态判据先红（`expected 'failed' to be 'ok'`）后绿，门回到 96 passed / 0 failed，受影响那份再独立跑两次各 8 passed。该用例未放宽也未删除。 | 关闭证据与修法见 DEV-20260926-010 | DEV-20260926-009、DEV-20260926-010 |
| OPEN-010 | 浏览器门的 perf 判据（`frontend/browser-tests/perf-budget.spec.ts` 里"1000 个 MD 的树：展开文稿与输入反馈的 P95"那一格）只有"核数 ≥ 4"一道自检（`perf-budget.spec.ts#minCoresForVerdict`），**不挡并发负载**：与 pytest / 锚点门同跑一趟，`展开文稿 P95` 从 212ms 变成 360ms（`treeLoadMs` 1535→3195），判据当场红，而仪器报告仍是 `budgetVerdict:"judged"`。**不挡**任何一步实施（红可以靠"独占重跑"排除），**挡**的是"这门的绿/红可直接采信"这句话本身。**2026-09-26 升级**：现在不必与人同跑也能红 —— 独占两趟 `95 passed / 1 failed`，红的就是这一格，且红的是其中那条**内容断言**（三十来次按键只落 1~2 个字符；另一趟读到的还是上一篇文档的正文），同格 `treeLoadMs` 在 1535/2047/2049/2062/3205/4239 之间飘。逐处 A/B 已排除当天的三处改动（见 DEV-20260926-016）。这一格把"页面已经停当"寄托在固定一次 rAF 等待上，机器一慢就量错对象 —— 修法是让它等一个可判定的停当条件，并在负载不允许判定时**明说"未判"**，而不是把红当成结论。 | 独立核验（量具）：**已交付一半**（DEV-20260926-017）——那格红的根因是"等 `visible` 量不到文档挂好了"，不是负载；补上停当条件后整套门回到 96/0，按键落地数也进了报告。**仍未做**的是另一半诉求：让负载本身成为**判定条件**（超阈值时 `budgetVerdict` 记"未判"而不是照常判定），这属口径变化，等作者点一句。**2026-09-26 又拿到一种新形状**：K06 片 6 那轮整套跑两次都红这一格（`openP95` 327ms / 447ms，预算 300ms），而同一份代码同一份构建单独跑这一份 spec 两次都绿（`openP95Ms` 199 / 229ms）；第二次红时 `treeLoadMs=2030` 已回到正常 —— 所以「机器整体慢」这一种解释不足以覆盖它，「整套语境」本身就是第二个变量。仍按未证记名：不放宽预算、不删断言、不加等待，这一格的红不判绿。**2026-09-26 再补一刀（DEV-20260926-031）**：同一份代码在慢窗口里整套与独占都红（`treeLoadMs` 4239 / 4462），快窗口里两者都绿（2020 / 2038 / 2071）；我先前写的"整套语境本身就是第二个变量"是拿**时间顺序**误当**运行形态**，按同窗口背靠背重测后撤回。仍未解释的是 -028 那次 `treeLoadMs=2030` 仍红到 447ms 的读数。归因口径改定：**跨时间的对比不算 A/B**。**2026-09-26 片 11 再收窄一句**：同日做了同窗口背靠背 A/B 后，这一格在**快窗口里也红**（趟③ `treeLoadMs=2042` 而 `openP95=323`；把当轮新加的那一步接掉，读数一样 323 ⇒ 该轮的改动被排除；被测 `frontend/dist` 自 12:05 未变，`frontend/src` 无比它更新的文件 ⇒ 不是前端换过）。于是「窗口慢」不再是这一格唯一站得住的解释，剩下唯一同向的量是报告自带的负载温度计 `harnessWaitOneFrameMs`（14:21 绿趟 19 → 这几趟 34/38/50）—— 但它仍只是**相关量**，不是判定条件，正是本条没做完的那一半。**2026-09-26 片 14（DEV-20260926-037）把这条剩下的解释也推翻了一半**：① 试着把一帧往返改成**开跑前的静窗条件**（≤25ms 才判预算），实测无效 —— 红的两趟起始是 10/13/19ms（都算安静），同一趟结束时同一测量才 33–40ms，它是这趟跑**自身的结果**，不是先行状态；那套改动**已还原**（判不出该判的场合就是假安全网，还会把真退化降成 withheld）。② 与红趟同跑 CPU 采样器（`os.cpus()` 增量，313 个样本）：全机忙率中位 8.4%、p90 12.6%、max 21.9%（32 核），可用内存中位 15.3GB ⇒ **「并发负载」这一支不成立**。③ 同一格换了红法：还原后又跑一趟，红的不是预算而是等 `十万字草稿` 出现在树里 5s 超时（`treeLoadMs=4229`）—— 与 -031 那次同一形状 ⇒ 这一格现在是**两种红交替**，不是稳定超预算。④ `openP95` 在快窗（2042）与慢窗（4282）里都稳定 320–358 ⇒ 两个数不同源。**同日再收窄一次（DEV-20260926-038）**：还原之后跑第五趟，这一格**绿了**（`openP95=189`、`treeLoadMs=2038`），所以本条上面那句『快窗里也红』只是一个样本，已被后续样本反驳；这一格真实性质是**双峰摆动**（同日 189/227/274/320/323/334/349/351/358），既不是稳定退化也不能用 `treeLoadMs` 单独解释。剩下未排除的：工作树里**非本线**的在制品改动（`backend/main.py`、`story_knowledge.py` 等，不替作者/Codex 定论）、Windows 侧扫描/调度、真实渲染退化；分清要按文件 bisect 的工作树，等作者点头。修根因，不是加标记，也不许把 `toContain` 改松（新增形状见左）。**2026-09-27 换到 macOS（Apple M4 ×10）补一档读数**：
整套浏览器门 93 passed / 0 failed，这一格 `budgetVerdict:"judged"`、`openP95Ms=146`（预算 300）、`treeLoadMs=939`、
`harnessWaitOneFrameMs=9` ⇒ 那个双峰摆动在这台机器上未复现。这只说明"这一族的读数与机器/平台绑定"，
**不据此结案**：本条要的那一半仍是"负载不允许判定时明说未判"，而那句等作者点（见左） | DEV-20260926-012、DEV-20260926-016、DEV-20260926-017、DEV-20260926-037 |
| OPEN-011 | `docs/DEVELOPMENT.md` 的记录号 `DEV-20260926-009` 现有两条：一条是 Codex 的"作者工作流前端改进计划与 Qwen 排期"，一条是 Qoder 的"K05 片 2"。规则 3 要求写入前重读尾部，两条各自重读时都不知对方会撞号。按规则 5 不静默改写他人记录。 | 作者裁定改哪一条的号（改后者=改本轮 K 记录及其 4 处引用；改前者=改规划记录）；裁之前所有引用继续写 `DEV-20260926-009` 并带标题 | DEV-20260926-012 |
| OPEN-012 | **行号引用的批量腐烂**：在 `backend/agent_tools.py` 第 421 行插入 helpers 之后，全仓 **88 处**指向该文件的行号引用整体前移 113 行。锚点门当场抓到 1 条真漂移（已改符号锚点），另有约 37 格从 OK 的"调用处"退到"无从判断"，**而退出码仍是 0**（退化不等于缺陷）。**不挡**任何实施；**挡**的是"锚点门 0 缺陷"被读成"引用都可核"。 | 独立一轮：把那 88 处按 AGENTS 的口径转成 `path#symbol`（或至少把 OK 的那一批转掉）。同族先例见 DEV-013 第 9 点 | DEV-20260926-013 |
| OPEN-013 | K06 翻向的**产品后果**：POV 档现在在进模型之前按认知/披露过滤，未做认知标注的项目里断言类资料会被**全部挡下**（`withheld` + `scope_unannotated` 有报，不静默）；另一下限是 Token 预算紧时章末窗口按本桶 Token 额度被截（实测 2400 Token 下 1200 字→约 993）。方向是 §4.3 要的，但"认知标注从可选变成必要条件"与四套 `TASK_BUDGETS` 比例是否按币种重排，都是产品取舍。 | 作者裁：界面是否催补标注、是否给未标注项目一条明示的降级路径、预算比例要不要重定。本轮不改比例也不放宽判据 | DEV-20260926-013 |
| OPEN-014 | **三格"判不动"目前是只报不挡**：① 笔记正文里未登记为正典记录的秘密（`note:` 行没有 record 身份，`#_clip_embedded_records` 只裁得到带 `<!-- storyide:fact:… -->` marker 的那些）；② 模型自己复述过的段落（`history_prose_unbounded`，按关键词改写会造出"历史已净化"的假保证）；③ 没有可核 `source_refs` 的记忆（`unjudged_prose`）。**不挡** K06 两句退出（点名的路径各有闸与留痕），也**不挡** K07 的修订失效/备份恢复；**挡**的是"POV 档不可能读到视角外内容"这句更强的话 —— 现在只能说"凡有 record 身份的都不许绕回，其余三格如实报数"。 | 作者裁口径：要不要给载体（笔记行）与记忆补 record 身份或强制引用；裁之前实现侧不加启发式擦除。K08/K09 若要动"作者端看到的那句话"，本条是前提 | DEV-20260926-015 |
| OPEN-015 | 连接生命周期改动（`backend/story_state.py#_ClosingConnection`）让 244 处 `with …_connect()` 变成"每次调用开一条、用完即关"。功能面已由全量 A/B 证到无新红。**2026-09-26 先量了一格方向**：浏览器门那一格的 `treeLoadMs` 在开着关闭时是 2047/2062、把关闭 A/B 掉（回到旧的"开着不关"）反而 **3205** —— 即"用完即关"在本机不是负担，留着不关才是。**仍没量**的是 §3.2 的窗口预算（`scripts/p06_perf_stream_baseline.py`，`P06_STUB_DELAY=0` 那一档）与写入密集路径（每调用一次是否触发 WAL 检查点）。**不挡**任何一步实施；**挡**的是"这次修改对性能无影响"这句更强的话。 | 独立一趟：跑 §3.2 预算窗口并与 DEV-20260926-012 的记录对比；perf 门那一格要独占（OPEN-010 未修） | DEV-20260926-016 |
| OPEN-016 | **两族本机不可验的判据（10 名红）**：① `os.symlink` 报 WinError 1314"客户端没有所需的特权"（3 名：符号链接逃逸守卫、回收站里的软链）；② `run_bash` 的白名单是 POSIX 工具，Windows 上没有 `printf` 等可执行文件，报 `allowlisted executable is not available`（7 名）。②还有一层产品含义：Windows 作者看到的是一个永远报"白名单里没有"的工具，而不是一句"这台机器上不可用"。**不挡** K07 其余条款；**挡**的是"安全逃逸类守卫在本机算验过"和"run_bash 在三个平台上行为一致"这两句话。 | 验证环境：开发者模式/管理员或一趟 WSL/Linux 再跑这 10 名（不改成 skip、不换判据）。产品侧那句平台说明要不要写，等作者裁一句 | DEV-20260926-016 |
| OPEN-017 | **dense 检索臂没有相似度下限**：`backend/story_rag.py#_dense_search` 把分数算成 `(余弦 + 1) / 2`，而零重叠的向量余弦是 0 ⇒ **底分 0.5**，任何查询都会带出接近 `limit` 篇。实测：把一份笔记改成与"灯塔"一字不重合之后，`trace.dense.result_count` 仍是 2、合成分 0.55。**不挡** K07 的失效判据（②④⑤ 都绿）；**挡**的是"交给模型的参考资料都是相关的"这句 —— 也挡着 K06 那条"范围之外的不许冒充材料"的更强说法：闸挡住了视角外的，无关的照样涌进来。**挡**还有 K09 的图/详情一致性那一格（分数不可比）。 | 作者裁一句阈值口径：本地词袋型嵌入零重叠就当无信号（不返回），远端语义向量要不要显式 `min_similarity`；裁之前实现侧不加自定的阈值。**〔2026-09-27 已裁：DEC-012。本地臂按"token 有无交集"判无信号（不是取阈值 —— 实测零重合仍有余弦 0.0256，那是特征哈希的碰撞），远端臂不自定下限。本片不落地，因为与图臂的悬空引用留痕冲突 ⇒ 前置见 OPEN-035；判据以 strict-xfail 存在。〔**2026-09-27 已落地并验证**：OPEN-035 第①步做完之后，
本地臂按 token 交集判无信号、xfail 标记摘掉即为 GREEN，哨兵是电池 MX139 ⇒ **本条关闭**（远端 `min_similarity` 另计，仍要作者给数）。〕 | DEV-20260926-018 |
| OPEN-018 | 作者尚未裁定“前文/谁在谁前面”按稿件顺序还是故事发生顺序解释。系统保留 `chapter_sequence`（稿件文件顺序）与 `story_positions.ordinal`（故事时点）两个独立轴。M03-A 只用前者标注稿件顺序更早章节的正文，并保留章节状态；计划事件依据发生状态/故事位置，未把两轴合并。**不阻挡 M03-A**；M06 若要用统一“前文/本次资料”顺序文案仍需作者裁定。 | 作者裁定顺序语义；不得从文件顺序推断事件发生或读者披露 | DEV-20260926-019、DEV-20261001-104 |
| OPEN-019 | **当前：DEC-003 已裁定并有实施/测试证据。2026-09-28 回核 8 条判据通过：引用数组身份、被挡记录自身标题/稳定 ID、范围省略清单身份、被挡与不存在的直接查询同态、模型与作者审计隔离及桩 Provider 实际输入对账（DEV-20260928-005）；DEV-20260928-021 又为 8 类 POV 单条直查补上被挡/不存在同态判据。此前标为“未处置/等裁”的 participant_entity_ids 与 ask_story_direction 两格不再等待作者选择；本行后续保留发现时事实与选项，不能作为当前状态。K06/K07 的阶段验收仍分别追踪其余未闭合项。** **被挡记录的"身份字段"该不该跟着回包走**（2026-09-26 实测两处）：① `backend/agent_tool_story_reads.py#_read_chapter` 挡下未披露章时仍把整行元数据（含**章标题**）留在回包里，只去了 `note_path` 与正文；② 打包层的省略行带 `label`，对人物记录来说 `label` 就是**人名**（`get_current_context`、`preview_story_context` 实测各一处）。两侧口径本身就不一致：单条 getter 用 `#_scrub` 只留 `id/kind/status`（不含名字）。**不挡**任何实施（正文一律没漏，K06 两句退出仍成立）；**挡**的是"POV 档不可能知道某人物/某章存在"这句更强的话。 | 作者裁一句：留痕要留到"哪一条"还是只到"哪个类型 + id"；裁之前不改 `_scrub` 的白名单也不改 `_omitted` 的 `label`（改了会动界面已有的那行提示）。**2026-09-27 片 21 又量到一格同一件事**：`ask_story_direction` 之前没有范围判定，POV 档拿被挡那一章的 id 去问得到 deferred、拿不存在的 id 去问得到 「chapter not found」⇒ 差出来的是「书里有这一章」这一格事实（判据已钉住，挡它要合并那两种失败，那是处置）。**〔2026-09-27 片 27 多出一形，原文不改〕**同一族还有一形：**允许给出的那一行顺带提到别人家的 id**（`participant_entity_ids` 这类字符串列表 —— 清单表的尺子现在认它）。本轮夹具实测**零格命中**（被挡人物没有参与任何允许给出的章），所以这一形是「量具认得、还没有读数」，不是「已裁」；要裁的就是『这一章里有某某』这句话本身算不算披露 —— 与 `ask_story_direction` 那条「拿到 id 就算知道有这一章」是同一问。见 `docs/DEVELOPMENT.md#DEV-20260927-019` | DEV-20260926-027 |
| OPEN-020 | **当前：2026-09-28 全入口清单已核完（DEV-20260928-021）：44 个读工具全部归组，其中 40 GATED、3 个只返环境/词表/控制外问句材料、1 个控制流；身份泄漏、正文漏项、未证格均为 0，覆盖与反懒判据通过。** 以下保留发现时事实与逐轮历史读数：**POV 全入口的清单面还剩 3 格未证（另有 3 格已量出「端的不是项目材料」）**：`tests/test_tool_scope_inventory.py` 把 44 个"模型可见的读工具"按实测分三堆 —— **两把尺子**（正文标记 + 记录身份）量下来 22 格有闸、6 格整段正文漏（第四堆，见 OPEN-022）、3 格只剩 OPEN-019 那一格身份泄漏、**15 格两把尺子都问不到**（11 格这条路径端的是别的记录/结构化字段，3 格要先造出技能/回合循环，1 格 `git_diff` 要真 git 仓库、由工具面那条判据量）。清单本身由 `test_every_read_tool_is_bucketed` 钉住：新工具不入册就红；`test_inconclusive_cells_are_really_unreachable` 再管一道：量得到的格不许躲进未证堆。**不挡** K07 其余条款；**挡**的是"K06 的『全入口』已经验收"这句 —— 现在只能说"两把尺子点名的 23 格各有闸（23 有闸 + 1 只剩身份字段），另外 15 格已登记但问不到，另有 6 格实测整段正文漏 —— 那三格是判不动的自由文本，不是绕回（第四堆 = OPEN-022）。**现值以 2026-09-27 片 24 为准：27 有闸 / 1 只剩身份字段 / 10 整段正文漏 / 3 未证 / 3 端的不是项目材料**（片 22 改对一格在册读数：`diff_story_commit` 的闸对"身份装在字符串列里"的行原本没有牙；片 23 把 `get_story_project` 量成"两档逐字节相同＝判定对它没有答案"册进第四堆；片 24 配上真仓库后按实测把 `git_status` 归有闸、`git_diff` 归第四堆（章节那半挡住、判不动的技能那半整段回来），未证只剩 `list_directory` / `list_story_commits` / `ask_story_direction` 三格，**全都是"要裁"不是"量不到"**）；上面那句里 22 格有闸、3 格只剩身份、15 格未证与 11+3+1 那组分法是 DEV-20260926-038 前后的读数，按规则 5 不静默改写，以本句为准。未证堆从这一日起每格写自己的实测读数（「端的是运行环境/词表」「这一趟是空读数」「调用直接 ValidationError」是三种不同的事，混在一堆会让『量不到』读成同一个原因）"。（分区演变：12/3/29 = DEV-20260926-027/028；补第二把尺子后 17/3/24 = DEV-20260926-029 —— 那 5 格是**之前量得到却没量**，不是新修好的；18/3/23 = -030/-031；20/3/21 = DEV-20260926-032，压掉的两格是**真修**：读已落库的交付物时那道闸原本一次都没跑；22/3/19 = -033，这两格要夹具能造出**真审计**才量得到 —— 而审计快照端的是全项目的记录；23/1/3/17 = DEV-20260926-034，补 Agent 记忆夹具后 `get_agent_memory` 进有闸堆，同时**新开第四堆**：工作记忆是自由文本，三格整段正文漏，处置等 OPEN-022；21/1/6/16 = DEV-20260926-036，给表加了**第二种载体**（作者的规则文档，带自己的标记）：`get_story_rules` 进第四堆，`search_files`/`search_story_context` 从有闸堆搬出 —— 它们章节那半仍挡住，在册读数里只有设定标记；DEV-20260926-038 再压掉一格（`list_pending_proposals`：挂起的提案里就是将要写进正典的那一份正文，比读工具更早 —— 改动还没发生，正文已经进了模型输入）。25/1/8/10 = DEV-20260927-005；25/1/8/7/3 = DEV-20260927-006；26/1/8/6/3 = DEV-20260927-007 —— 那最后压掉的一格要的不是 stub provider 而是一次真 worker 结算；26/1/9/5/3 = DEV-20260927-010（`get_story_project` 从未证堆进第四堆：第八种载体＝项目行自己的自由文本，未证只剩 5 格，其中四格本质是**处置待裁**不是"量不到"）；27/1/10/3/3 = DEV-20260927-011（配上真仓库夹具 + 第三把尺子"被挡记录的**文件路径**整条回来"，一上线就连挖三处没接闸的路径：`git_status` 一整面、交付物三面里的 `chapter_order` 文件名清单，并把 `git_diff` 按实测改成"半挡半漏"）。（未证堆到这里已经见底：剩下三格全是"等一句处置"，不是"量不到"。） | 逐轮补夹具把 15 格往下压：下一步 `get_story_rules`（四份设定全文）与 card sets/audits 那批"作者面材料在 POV 趟里要不要挡"（用途标注即 OPEN-008）；`find_story_semantic_references` 要造出可核指认，不许改成关键词猜。同一张表上另有一族不是「量不到」而是「给不满名额」：先截断再判范围 —— 片 16 收掉八张 SQL 表，片 17 收掉三处检索/派生（`_search_story`、`_find_story_semantic_references`、`_search_agent_memory`，各自取数层补了 offset）。`_list_story_deliveries` 按实测排除：交付物那一行自己不写章节身份，闸裁的是它内嵌的章，外层行不会被挡下，所以这一格不存在「被挡的行占名额」；`_search_story_context` 仍待一片 —— 它的 `limit` 在 `story_rag.py#retrieve_story_context` 里同时喂五处（笔记检索、内部 `search_story`、hybrid 扩展、reranker 输入、`trace.*result_count`），改顺序要先改 RAG 预算与 trace 的语义 | DEV-20260926-027、-028、-029、-030、-031、DEV-20260926-032、DEV-20260926-033、DEV-20260926-034、DEV-20260926-035、DEV-20260926-036、DEV-20260926-038、DEV-20260927-005、-006、-007、-010、-011 |
| OPEN-021 | **当前：已裁定，待实施验证（DEC-004 / DEV-20260927-026）；以下保留发现时事实与选项。** **按行裁完清单之后，同一份清单里的标量与顺序表还留着**（2026-09-26 片 9 实测）：`get_story_delivery` / `list_story_deliveries` / `preview_story_delivery` / `diff_story_commit` 四处读的是同一份交付物预检，闸把未披露那一章的**整行**裁掉之后，`preflight.chapter_count` 仍是 2、`preflight.chapter_order` 仍是 `['章节/0001.md', '章节/0002.md']`（第二个就是被挡那章的文件路径）。计数与 `withheld` 点名的条数自洽（1 可见 + 1 被挡），顺序表则是一个**指向被挡记录的悬空指针**：模型拿着它去 `read_file` 仍会被挡，正文没漏。同一族里片 10 又多出一格：审计快照按行裁完之后，`report.context.fingerprint` 仍是**裁之前**算出的哈希，谁拿它去核对'这份上下文没被动过'会得到一个假失败。**〔2026-09-27 片 24 分掉一半，见 DEV-20260927-011，原文不改〕**顺序表那一半按既有口径处理掉了：`chapter_order` 里指向被挡记录的**文件名整条抹掉**（`get_story_delivery` / `list_story_deliveries` / `preview_story_delivery` / `diff_story_commit` 四面同时），理由是它与"被挡的行整格不给"同族 —— 路径本身就是"书里有这一章"的指涉，第三把尺子一上线就量到它。剩下的仍是那两句待裁：**标量**（`chapter_count` 还是 2）与**裁之前算出的指纹**要不要跟着改，以及界面/模型要不要把"少了几章"显示出来。**不挡**任何实施（四格正文都不漏，片 9 的判据绿）；**挡**的是『POV 档的回包里找不到被挡记录的任何指涉』这句更强的话，也挡着界面/模型要不要把"少了几章"这件事显示出来。**〔2026-09-27 片 27 又抹掉一形，原文不改〕**章目索引那一族按片 24 同一口径处理掉了：`included_chapter_ids` / `manifest.chapters`（一串章 id）与 `manifest.revisions`（**把章 id 写成键**）都在同一份 payload 里，现在整格抹掉并留痕；**剩下的仍是那两句**（标量 `chapter_count` 还是 2、裁之前算出的指纹），本片没顺手改标量。见 `docs/DEVELOPMENT.md#DEV-20260927-019` | 作者裁一句：清单被裁之后，同清单内的 `*_count` / 顺序表要不要跟着改；裁之前不用字段名硬编（那是拿判据去凑读数） | DEV-20260926-032 |
| OPEN-022 | **当前：DEC-005 默认排除与工具侧自由文本收口已由 K06 清单复核（DEV-20260928-021）：44 个读工具没有身份/正文漏项，允许关系的 `notes` 只留作者审计；模型自述的无身份历史文本仍单列 OPEN-014，不在此宣称已消除。** 以下保留早期发现与逐轮历史：**原状态：已裁定；技能那一族六处入口闭合（清单/正文/系统索引见 `#DEV-20260927-030`，文件系统遍历与检索语料见 `#DEV-20260927-031`，`git_diff` 那一处见 `#DEV-20260927-032`）；规则原文族再挡了三格工具面（`get_story_rules` / `read_file` / `search_files` / `search_story_context` / `git_diff`），剩两格在打包层（OPEN-027 的归属经 `#DEV-20260927-033` 已判给打包层；**同一份可见投影与它的指纹已经合成一份** —— 纯规则下沉到 `#backend/scope_projection.py`、指纹只对可见投影算、`budget` 那两个精确条数收进作者审计，见 `#DEV-20260927-036`；还剩的是「打包层把规则原文当成合法材料整份进包」那一半）；**未标注记忆那一族已实施**（工作记忆 + 无引用/悬空引用的长期记忆，三个面，`#DEV-20260927-035`），同一篇还把模型面的**真实隐藏条数**收回作者审计（DEC-004 澄清推翻了前三片\"报数不报名即符合\"那句结论）。其余待实施：项目行自由文本（这一族另见 OPEN-028，裁句有两种读法）/ 允许行里搭着别人家的标题。** **〔2026-09-27 范围不一致要如实记：技能不进 POV 这句话现在只对清单与正文两个读面成立，对 `search_files` / `search_story_context` 把 `SKILL.md` 当检索语料捞出来那一面还不成立。〕**以下保留发现时事实与选项。** **判不动的自由文本载体要不要进 POV 的包**（2026-09-26 片 11 实测三处）：`get_current_context` / `preview_story_context` / `search_agent_memory` 三个面都带着同一份Agent **工作记忆**（`working.md` 的自由文本），它没有任何记录引用 ⇒ 统一范围判定对它给不出答案；同族还有第二种：一条长期记忆引的记录已被删（引用悬空），同样判不动。片 13 又量出**第三种载体**：作者的四份规则文档（`人物.md` / `世界.md` / `关系.md` / `故事线.md`）里的设定条目 —— 它们不是 `SCOPE_RECORD_TYPES` 里的记录，也没有披露轴，`get_story_rules` 在 POV 档整份端出（实测在册读数 `设定文档的正文` + `未登场人物的名字`），`search_files` / `search_story_context` / `get_current_context` / `preview_story_context` 四格跟着一起带上那一段。本轮把两件事分开了：**该挡的**（引用可判且被挡）在打包层与运行时段都按引用裁掉（片 12 起 `#partition_memory_sources` 是这一组合的唯一一份，运行时还会落一条 `memory_scope` 事件），`excerpt` 清空只留元数据；**判不动的**照旧进包，但必须自报缺口 `scope_memory_free_prose`（计数，与 `scope_unannotated` 分列）。**不挡**任何实施（可判的那一半已经挡住并有判据）；**挡**的是『POV 的生成输入里没有未披露材料』这句更强的话。 | 作者裁一句处置：① 整份不给（会断掉模型自己的连续性）② 只给指纹/修订号 ③ 照给但按视角改写摘要 ④ 维持现状 + 自报（本轮的实现）。裁之前不猜。2026-09-27 片 19 又量出**同族两种载体**：① 项目自带技能（`<workspace>/skills/…/SKILL.md`）—— 描述与整份正文会经 `list_skills` / `view_skill` / `search_story_context` 进 POV 档；② 更前一格：`backend/agent_harness.py` 把技能索引（名字 + 描述）拼进系统指令，这一路不经过工具、也不经过清单，实测 POV 与作者档两行逐字相同。两处都只登记不处置。**2026-09-27 片 23 量出第六种载体，且它和前面几种不同问**：项目**那一行自己**写着的自由文本（`projects.description`）经 `get_story_project` 整行进 POV 档，实测 `$.project.description` **两档逐字节相同** —— 别几种是"有文本没有引用可判"，这一种是"连挂点都没有"（`projects` 不在 `SCOPE_RECORD_TYPES`，无披露行、无认知行），所以它多一条前置问题：**项目级文本要不要挂在披露/时点轴上**（或永远算作者元数据、不参加视角过滤）。这一格未处置、只登记。**〔2026-09-27 片 25 多出一条可达的实测，原文不改〕**此前这族的读数都是'判定对这一格没有答案'的载体；现在有一格是**判定答了'可给'**：视角人物拿得到的那条关系，它自己的 `notes` 里写着未披露那一章的标题 ⇒ `list_story_relationships` 在 POV 档把标题端了出去（改册在 `TEXT_LEAK_OPEN`，反证是只改那句备注就让钉住的那格红）。要裁的其实不是这段上下文本身，而是它顺带提到的**别人家的身份** —— 这句让'整段不给'这个选项比别几格更贵。见 `docs/DEVELOPMENT.md#DEV-20260927-015` | DEV-20260926-034、DEV-20260926-035、DEV-20260927-004、DEV-20260927-010、DEV-20260927-030 |
| OPEN-023 | **当前：已裁定，待实施验证（DEC-006 / DEV-20260927-026）；以下保留发现时事实与选项。** **旧库带上来的断言类记录，在 POV 档里默认一条都给不出去**（2026-09-27 真旧码量具实测）：旧树写不出认知行，而 `StoryStateStore#record_scope` 的口径是**没有认知记录就不可给**（并自报 `coverage_gap`，实测 6/6 都报了）⇒ 同一份 0.3.0 的库，作者档 11 条全可给，POV 档只有人物 3 + 章 2 = 5 条，事实/关系/故事线三类**全空**。方向本身是安全的（默认拒绝，不是泄漏），也与 CI 里既有口径一致（`tests/test_story_cognition_scope.py#test_a_person_and_a_chapter_are_not_things_a_character_may_not_know`）；**不挡** K02/K03/K06 已收口的判据，也**不挡** K04 的判定实现本身；**挡**的是"把 0.3.0 的库带上来就能直接写 POV 章"这句产品话，也挡着 K04 的回填边界。 | 作者裁一句：迁移时是否给旧记录补一份"视角人物知道本章节里出现过的一切"级别的认知；还是不回填、改为在首次进 POV 档时明说"这批旧记录没人知道，需要标注"（`coverage_gap` 已经在报）。裁之前量具里的 R8 那一格（判据写在 `scripts/k02_old_vault_migration_proof.py#verdict`）钉住现状形状，做了回填就该让它红。 | DEV-20260927-013 |
| OPEN-024 | **当前：已裁定，待实施验证（DEC-007 / DEV-20260927-026）；以下保留发现时事实与选项。** **`visibility` 到今天还没参与统一范围判定**（2026-09-27 直接量判定本身，DEV-20260927-014）：非端点读者挂上认知行之后，`public` / `private` / `pov-limited` 三种值在 `record_scope`、`filter_records_for_scope` 与端到端 `build_context(scope="pov")` 三处读数**全部一样：可给、无原因**；对照组里端点人物反而被挡（挡住的是缺认知，不是可见性）。另有两处形状事实：① 关系行上**没有**"限定给哪些 POV"的名单字段 ⇒ `pov-limited` 今天不可实现为"只给某人看"；② `list_relationships` 返回整行（`notes`/`metadata`/`evidence`/`visibility` 都在），工具面 `backend/agent_tool_story_reads.py#_list_story_relationships` 不裁字段 ⇒ 一条关系只要判为可给，它的自由文本备注整段进模型（第九种载体，与 OPEN-022 同族不同格）。**不挡** K02/K03/K06 已收口的判据（那些量的都是认知/披露两轴）；**挡**三句：K04"覆盖所有进入模型的路径"、K05 里以 `pov-limited`/`private` 表达的禁止项、清单表里"关系自由文本"那一格。 | 作者裁一句（三条候选互不等价，实现侧不类推）：**A** 不加字段 —— `pov-limited` 只对两个端点人物可给、`private` 永不进模型；**B** 加一列 POV 名单 —— 语义完整但要动表结构与 K01 §6 那 11 处登记；**C** 把 `visibility` 并进现有两轴（`pov-limited` = 端点自动 knows）。裁之前 `notes` 那一格按 OPEN-022 的既有口径只报不挡。**〔DEC-007 第 1 片已实施，`#DEV-20260927-039`〕**：`story_visibility_grants` 表 + 七处登记 + `visibility` 独立门已落地并有判据有牙（B 选项里那句"新增项目内 POV 名单"不再只是纸面）；**未闭合**的是对外读写（HTTP/工具/界面点名入口）与"提示作者补标"的可见处，见 ①②③；`pov-limited` 在作者档那一支的读法另登记 **OPEN-032**。 | DEV-20260927-014 |
| OPEN-025 | **当前：已裁定，待实施验证（DEC-008 / DEV-20260927-026）；以下保留发现时事实与选项。** **正向写文档时事实块落在 `## 关系` 小节，反向同步就把它当关系解析**（2026-09-27 量 `sync_story_rule_documents` 时实测）：`backend/story_rule_documents.py#_append_story_rule_block` 的 `section_title` 参数被 `_STORY_RULE_SECTIONS[key]` 那组名字盖掉，而 `relations` 那组里没有“事实” ⇒ GUI 建的事实时`sync_story_record` 明明指定了“事实”那一节，块仍被插进 `## 关系`；反向解析又**只按小节分类**（`add_relation(..., is_fact=...)` 的 `is_fact` 来自块在哪个小节，不看有没有 `- 谓词：`）⇒ 这条事实被当关系条目送去同步，报一句 `relations: Luna守护灯塔: unsupported relation type: 守护` 就跳过 —— **作者刚建的事实永远同步不回正典**，且 `synced` 计数读起来像“已核过”。本轮没顺手改：三个处置选项对**已有文档**的效果不同（① 只改放置：旧文档里那些已经在 `## 关系` 下的事实块仍解析成关系，要么迁移要么留一份不兼容；② 改解析按字段分：`- 谓词：` 优先于小节，老文档立刻好，但作者手写在关系小节里的“谓词”块含义会变；③ 两边都认 + 一次迁移）。**不挡**任何实施（HTTP 面直接建事实仍写进库，只有“文档→库”这一半断）；**挡**的是“规则文档与正典双向对账”这句 —— 现在只能说三个模块对得上、事实这一族对不上。 | 作者裁一句走哪个选项（本轮按“量出来 + 登记”处理，判据要落地得先知道按小节还是按字段）。见 `docs/DEVELOPMENT.md#DEV-20260927-020` | DEV-20260927-020 |
| OPEN-026 | **`docs/implementation/k01-contract-inventory.md` 不在 `scripts/docs_anchor_check.py` 的 `DEFAULT_DOCS` 语料里 ⇒ 那道锚点门永远不为它那些 `path:行号` 引用报红**（2026-09-27 实测：单跑这一份 162 格 = **OK 25 / 无从判断 111 / 行号已漂移 26**，漂移集中在 `backend/story_state.py`、`context_builder.py`、`agent_tools.py`、`story_backup.py` 这些 09-26 之后又长了几千行的文件上）。这是**登记过的免检面**，不是漏检：不挡任何实施，挡的是"锚点门已经覆盖 K01 证据位"这句误读。 | 两个选项，不在这轮替作者定：① 把这份档案接进 `DEFAULT_DOCS`（代价：那 26 格当场把门拉红，要逐格改成 `path#symbol`）；② 维持免检并在档案头写明"这些行号是抄表当天的地址"（当前做法，口径提示已在档案头上并指向本条）。 | DEV-20260927-027 |
| OPEN-027 | **当前：投影归属已明确，打包层负责，待实施验证；附带的 project_summary 删除问题仍须核对兼容性，见 DEV-20260927-033。** **DEC-004 动手之前要先答一句归属："裁后投影"由谁建**（2026-09-27 实测三条读数，见 `docs/DEVELOPMENT.md#DEV-20260927-027` 的"未做⑦"）。真活着的那格：`backend/context_builder.py#build_context` 末尾的 `fingerprint` 把整份 manifest 喂进哈希，而 manifest 里被挡那些行带着 `content_fingerprint`（＝**被挡正文自己**的 sha256，见 `backend/context_prep.py#_omitted`）⇒ 改一条隐藏正文会改 POV 档拿到的指纹，DEC-004 那句"改隐藏记录不改可见投影与其指纹"今天不成立。而摘身份这一歩现在住在网关（DEC-003②③ 的落点），两边看的不是同一份投影。 | 两条候选，作者点一句选哪个（改的是内部契约形状，不动对外词汇）：① 打包层自己产一份"可见投影"并对它哈希，网关不再二次裁；② 打包层复用网关那份投影（代价：两个 owner 互相依赖）。**选定之前 DEC-004 不动 `fingerprint` 的算法。** 顺带请一句：`_project_inventory` 那份 `project_summary` 全仓**零消费者**（实测 `grep -rn project_summary backend/` 只命中赋值那一行），但每次 `build_context` 都为它读最多 20 个章节文件 —— 删（对外产物少一格）还是留（继续付 I/O）？ | DEV-20260927-027 |

| OPEN-028 | **当前：歧义已澄清，选 B，待实施验证；见 DEV-20260927-033。** **DEC-005 那句“项目描述保留为作者元数据、不新增披露轴”有两种读法，实施侧不许挑**（2026-09-27 写 `#DEV-20260927-031` 时撞上的）。读法 A＝**豁免**：项目行的自由文本属作者元数据，可以照旧进模型输入，只是不给它新增一条披露轴；读法 B＝仍属“判不动的项目自由文本”那一族，“不新增披露轴”只否掉了实现手段，处置仍是**默认排除**。两种读法差的是 `get_story_project` 那一格今天的读数（实测 `$.project.description` 两档逐字节相同），不改写其余格的读数。本片**没有据这句话改任何读数**，也没顺手把那一格划进“已处置”。 | 作者点一句：A 还是 B。点之前不动 `get_story_project`；点 A 则把 OPEN-022 里“项目行自由文本”那一族从待实施改成已豁免并写明理由，点 B 则接同一个 owner 补判据。 | DEV-20260927-031 |
| OPEN-029 | **已裁定并实施（DEC-013，承接工作树中已有的正向回归判据）**：`DELETE /api/story/relationships/{id}` 与 `DELETE /api/story/entities/{id}` 必须提交资源当前的 `expected_updated_at`；缺失或过期令牌返回 400，当前令牌才可删除。此项不改变 `revision_id` 的生成语义；现有前端没有调用这两条删除入口，K08 新增调用时须传入当前读到的 `updated_at`。历史现状与本轮收口见 DEV-20260927-034、DEV-20260928-001。 | DEC-013：必需会前进的 `expected_updated_at` | DEV-20260927-034、DEV-20260928-001 |
| OPEN-030 | **DEC-003③ 与 DEC-004 在 `withheld` 聚合的 count 这一格上互相矛盾，实施侧不挑**（2026-09-27 `#DEV-20260927-035` 撞上）。DEC-003③ 与 §4.3 要求模型读得到\"有几条按你的视角挡下了\"（否则空结果被读成\"书里没有\"），DEV-20260927-027 那期还把它钉成判据：`tests/test_agent_stub_provider.py` 里那句 `count == 1` 读的是**桩服务收到的真实请求体**。而 DEC-004 经 `docs/DEVELOPMENT.md#DEV-20260927-033` 澄清后写的是\"原始计数、指纹、精确隐藏数量仅留作者审计，模型侧用不随隐藏材料增减而变化的通用视角提示\" —— `withheld.count` 正是随隐藏材料增减的数。同一句话我已经在 `excluded.*` 上按 DEC-004 做了（出口一次改写，见 035 那条的②），但 `withheld` 这一格牵动一条**已立的判据与一条已记的裁定**，不是能两边各取一半的地方。 | 作者点一句：A＝DEC-004 优先 ⇒ 聚合改成不报条数的通用提示，`count == 1` 那条判据跟着改口并记为什么改；B＝DEC-003③ 优先 ⇒ 给\"精确隐藏数量\"划一条边界（候选集内被挡条数不算泄漏），我把 035 里那句\"符合 DEC-004\"的口径收窄到 `excluded.*`。点之前不动 `_withheld_aggregate`。**〔2026-09-27 已裁定并实施：DEC-011 选 A（DEC-004 优先）〕**
模型面不再有随隐藏材料增减的精确条数，"被挡过"由 `scope_limited` 说，身份与计数只留 `scope_audit`；
三条既有判据（含读真实请求体那一条）随之改口并各留了改口理由，哨兵是 MX136/MX137。本条关闭。 | DEV-20260927-035、DEV-20260927-046 |
| OPEN-031 | **打包层「那一行里嵌着的正典块要裁掉」那道判定，在检索这一条通道上是瞎的**（2026-09-27 `#DEV-20260927-037` 换载体时量到）。同一份笔记里的 `<!-- storyide:fact:<id> -->` 块：按整份文档端进包时标记完整，`#backend/context_prep.py#_clip_embedded_records` 裁得动；经 RAG 检索召回时那一段是 `!-- storyide:fact:<id> --> …`（行首少一个 `<`，块前那段笔记自己的话也不在），`EMBEDDED_MARKER_RE` 认不出来 ⇒ 被挡那条事实的正文原样进了 POV 档的 `model_input`。不是片 33 改出来的（DEC-005 那一族裁的是整行，这一格是**形状被切块改坏**），也不属任何一条既有裁定：要修得先决定「切块不许切开标记」还是「按整份文档重扫标记」，两条路代价不同（前者动索引与指纹语义，后者每次打包多读一遍文件）。现状：裁块那一格的判据已经搬到通道可控的那一条（`tests/test_context_prep_service.py#test_a_fact_block_embedded_in_a_kept_row_is_cut_before_the_model_sees_it`），检索这一条通道**没有**判据覆盖。**〔DEV-20260927-038 改口〕归因已量清：不是索引切块，而是摘要窗口** —— `#backend/story_rag.py#_snippet` 取「命中点前 60 字起、共 180 字」，标记长 60 字 ⇒ 查询词落在块内或块之后时窗口起点必掉进标记中间；现在这一格**有**判据了（`tests/test_context_prep_service.py#test_a_retrieval_snippet_never_splits_a_canon_marker`，钉的是现状，两侧都有牙：把 `_snippet` 改成不切标记它会红）。下面的 A/B/C 仍是处置选项，实施等点。 | 作者点一句：A＝切块侧保证标记原子性（索引要重建，`content_fingerprint` 会变）；B＝打包侧对被裁过的行按整份正文重扫标记（不动索引，多一遍文件读）；C＝先加一条只登记读数的判据（把这一格从「没判」变成「在册」），处置随 K06 收口一起做。点之前不动 `backend/story_rag.py` 与 `_clip_embedded_records`。**〔片 39 已处置并验证（DEC-010，作者本轮授权代裁）〕**：
A 那条的代价前提被片 34 自己的归因推翻了 —— 切块发生在**查询时**的 `_snippet`，不在索引里，所以"索引要重建、指纹会变"这句不成立。
于是做的是 `backend/story_rag.py#_outside_embedded_marker`：窗口起点若掉进标记中间，退到那个标记的开头（形状只剩"标记整段在窗口里"
或"整块不在窗口里"两种）。实测读数：以前漏的那一档现在**整行进 `omitted`**（`reason=scope`、`detail` 说得出是嵌块），
原本就裁得动那一档一格没变；`EMBEDDED_MARKER_RE` 同时从 `context_prep` 提进 `backend/utils.py`，因为现在有两处读它。
牙：电池 **MX129**（不等边界）与 **MX130**（退错方向，退到标记结尾）各红这条判据。
代价要说出来：那一档的召回从"带秘密的片段"变成"整行不给"，块**后面**那句笔记自己的话也一起没了 ——
这是 `_clip_embedded_records` 既有的"标记→下一个标记或结尾算一块"的语义，本片没改它。 | DEV-20260927-037 |
| OPEN-032 | **`pov-limited` 在"没有视角"那一支怎么读，裁定没写**（2026-09-27 `#DEV-20260927-039` 撞上）。DEC-007 明写 `private` 不进模型"含作者档模型"，对 `pov-limited` 只写了"要求人物在显式名单中且两轴通过" —— 而作者档那一支根本没有视角可问。实施侧今天按"名单管的是视角"放行（`visibility` 与 `pov_grant_count` 照样报出来，不静默），并把这一格登记在这里；不类推 `private` 那句，也不把它写成已裁。 | 作者点一句：A＝维持今天这样（作者档可给，名单只约束有视角的那一趟）；B＝`pov-limited` 连作者档也不给（与 `private` 同一形状，作者本地界面照读）；C＝作者档要给"点名时"另设一个默认名单（比如章内视角人物自动入单，但这与"端点身份不自动授予知情"那句要一起重读）。点之前不动 `#record_scope` 里那一支。 | **已裁定并实施：DEC-009 选 A**（2026-09-27，作者授权本聊天代裁）。判据＝清单表里那张 `POV_LIMITED_IN_AUTHOR_TIER` 面名集合（作者档照带、且只在册那三面），`#DEV-20260927-041`。本行上半句"实施侧今天按…放行"是发现时的事实，不改写。 | DEV-20260927-039 |
| OPEN-033 | **vitest 有一格是"设了 locale 才绿"**：`frontend/src/App.test.tsx`「相对话说到三十天以内，再旧给本地日期，绝不直出原始 ISO」断言 `/\d{1,2}.\d{1,2}.\d{2}:\d{2}/`，而 shell 里不带 `LANG`/`LC_ALL` 时 Node 按 en-US 打印成 `08/18, 08:13 PM` ⇒ 同一份测试本机两种读数：不设 locale **1 failed / 620 passed**，`LANG=zh_CN.UTF-8` **620 passed**（两组都是 52 个文件，2026-09-27 实测）。**不挡**任何 K 实施（本片只跑过 zh_CN 那一档并如实标注）；**挡**的是"前端门与机器无关"这句 —— CI 那一侧今天没量过，不写"CI 也红"。 | 独立一轮：先定契约在哪一侧（作者看的是界面，界面走的是浏览器 locale，测试跑的是 Node locale），再决定是产品代码显式绑 locale、还是判据收两种形状。**不许只把正则放宽** —— 那是拿判据去凑读数。同一族的环境事实见 [[project-storyide-verification-environment]] 里"未设 locale == CI 形状"那条 | DEV-20260927-042 |
| OPEN-034 | 2026-09-27 实测：同一行 failed 被两次重试会产生两条 attempt=2；该历史读数最初由 `test_two_retries_of_one_failed_job_currently_both_claim_attempt_two` 钉住，之后由 `test_retries_of_one_failed_job_are_serialized_and_follow_attempt_lineage` 替换为修复判据。 | 2026-09-28 已按最小处置③收口（DEV-20260928-022）：使用现有 `story_job_events` 的 `retry_created` 记录父子关系，在 `BEGIN IMMEDIATE` 事务中检查整条血缘；相同幂等键回放原任务，活动后代拒绝第二个任务，attempt 按最大后代递增，未知后代要求人工复核。不新增表列，也不按 input_fingerprint 猜血缘。 | DEV-20260927-045、DEV-20260928-022 |
| OPEN-035 | **图那一臂的"悬空引用留痕"是从结果种子里数出来的，所以任何相关度过滤都会顺手把它静默**（2026-09-27 落地 DEC-012 时实测到）。`#backend/story_rag.py#_graph_retrieval` 里 `dangling` 是在 `for path in seed_paths:` 这一圈里累加的（`dangling_reference_count` / `dangling_paths` 都取自它），而 `seed_paths` 是**已经进了结果的那些路径**。后果不是分数难看，是**一条已建的失效保证会变成条件的**：片 2 那次修的正是"图把盘上已不存在的稿子当材料答回来还不吭声"，加了相关度下限之后 `test_a_deleted_note_stops_answering_and_its_chunks_leave_the_index` 的 `dangling_reference_count` 从 1 掉到 0 —— 挡下的那一篇不再留痕，"静默少答一篇"以另一种形式回来了。**不挡** DEC-011（withheld 那一族）与 K06/K07 已收口的判据；**挡** OPEN-017 那半句落地（判据已以 strict-xfail 挂在 `tests/test_ai_jobs_rag.py#test_the_local_dense_arm_treats_zero_overlap_as_no_signal`）。 | 先后顺序已定：① 把悬空引用的检查搬到**不依赖结果集**的那一层（对索引里出现过的全部路径问"还在不在盘上"，与相关度无关），并给这一格补一条独立判据；② 再落 DEC-012 的 token 交集判据、摘掉 xfail 标记。两步各自一片，不合并做。**〔2026-09-27 两步都做完（第①步与第②步在同一片里按顺序走，先搬留痕再落下限）：
| OPEN-038 | **已关闭（DEV-116）**：故事列表、关系、事件、事实、故事线、嵌套节点和实体详情共用分页/折叠上限；DOM 结果卡同时不超过 50 张，可继续翻页。 | 关闭。已运行生产 Browser 全套 111 项，事件页 DOM 上限用例通过。 | DEV-20261001-116、implementation/m-contracts.md §5、implementation/m-acceptance.md |
| OPEN-039 | **已关闭（DEV-116）**：共享服务端响应预算为 512 KiB JSON，故事结构写请求预检上限 480 KiB；超限不截断，可能已提交的超大写回执返回 `outcome_unknown`。 | 关闭。受影响故事/review API 与全量 Python 回归覆盖预算及未知结果语义；全量 Python 中剩余失败为 Windows 环境和未暂存 Git 索引检查。 | DEV-20261001-116、implementation/m-contracts.md §5、implementation/m-acceptance.md |
`#backend/story_rag.py#_graph_note_paths` 建图后先扫全集，`#_dense_search` 才拿 token 交集当信号 ⇒ 本条关闭〕**
判据 `tests/test_story_rag_invalidation.py#test_a_dangling_reference_is_reported_even_with_no_seeds_at_all` 起手是红的
（`matched_node_count: 0 / dangling_reference_count: 0` 而图里有 3 节点 3 条边），哨兵 MX138。见 `#DEV-20260927-047` | DEV-20260927-046 |
## 决策登记

| ID | 日期 | 类型 / 来源 | 内容与适用范围 |
| --- | --- | --- | --- |
| DEC-001 | 2026-09-26 | 作者确认 / 本聊天“可以按照你推荐的来” | 采用一个主档案、历史归档、专项证据附件；计划继续分列。旧 progress 停止追加重复流水账，工程入口同步更新。授权范围是文档整理，不是运行时变更、阶段验收或提交推送。 |
| DEC-002 | 2026-09-26 登记 | 技术建议 / 本聊天前序 Codex 回复 | 对 K01 的 11 项技术意见不得标为作者裁定。原计划已明确的约束仍按计划执行；新增产品取舍需要明确来源。历史误称保留，通过本条更正，不伪造追认。 |

| DEC-003 | 2026-09-27 | 作者授权 Codex 裁定 / 本聊天“六项你来裁定” | OPEN-019：POV 模型侧不返回被挡记录的名字、标题、路径、稳定 id、字典身份键或引用列表中的身份；允许记录不因自身可见而豁免其引用。被挡与不存在的直接查询使用同一外部状态与通用文案，不触发不同的 deferred 流程。模型侧不逐条点名 withheld；作者侧独立审计保留身份与原因，不能回流模型。 |
| DEC-004 | 2026-09-27 | 作者授权 Codex 裁定 / 本聊天“六项你来裁定” | OPEN-021：模型侧计数、顺序、索引及内容指纹均从裁后投影重新派生；计数注明可见集合或当前页口径，不伪装全库总数。原始计数、指纹、精确隐藏数量仅留作者审计，不用占位行暴露缺口数量。POV 统一提示“结果受当前视角限制”，不根据实际被挡条数改变提示；原始工件及其校验值不覆写，新增投影指纹须明确范围。 |
| DEC-005 | 2026-09-27 | 作者授权 Codex 裁定 / 本聊天“六项你来裁定” | OPEN-022：采用默认排除。无法由确定性规则证明在当前 POV 范围内的项目自由文本，不进该 POV 模型输入；不以模型改写摘要替代权限判定。自由文本字段独立于所属记录判定，记录可给不代表 notes 可给；结构化已判内容仍可用。项目描述保留为作者元数据、不新增披露轴；未标注记忆、规则原文、项目技能名字/描述/正文及系统指令里的项目技能索引同样排除。平台通用指令不受项目材料规则牵连。作者界面保留原文和可定位缺口；未来作者审定的 POV 摘要须绑定来源版本、人物与时点，变更即失效。 |
| DEC-006 | 2026-09-27 | 作者授权 Codex 裁定 / 本聊天“六项你来裁定” | OPEN-023：旧库不自动回填认知，不把“章节出现过”视为“人物知道”。首次进入 POV 时向作者明确缺口并提供标注入口；批量回填只能先产生可审查提案，作者明确提交后生效。无认知继续拒绝并报缺口，不静默切为作者档。 |
| DEC-007 | 2026-09-27 | 作者授权 Codex 裁定 / 本聊天“六项你来裁定” | OPEN-024：采用 B，新增项目内 POV 名单，visibility 作为独立门与认知、披露取交集。public 仅表示可继续按两轴判定；pov-limited 要求人物在显式名单中且两轴通过，端点身份不自动授予知情；private 不进模型（含作者档模型），作者本地界面仍可读。旧 pov-limited 名单为空时拒绝并提示作者补标，不推定端点或迁移为 public；未知值拒绝。新增持久化形状必须覆盖迁移、备份、恢复、删除、快照、差分与项目隔离登记。 |
| DEC-008 | 2026-09-27 | 作者授权 Codex 裁定 / 本聊天“六项你来裁定” | OPEN-025：采用③的保守兼容方案：新事实正确写入事实小节；旧机器生成块仅在稳定记录身份/来源标记可无歧义证明其为事实时按事实解析，不让单个“谓词”字段全局压过小节。手写或身份冲突块给出定位诊断、保留原文，不猜类型、不计为同步成功。一次整理旧文档先生成可审查迁移提案，经作者提交后移动块；重复执行幂等，保留稳定身份，避免重复建记录；未迁移的已确认旧事实块也须可正确往返。 |
| DEC-009 | 2026-09-27 | 作者授权本聊天代裁（“我按既有口径代裁”）/ 实施侧撞上 | OPEN-032：采用 **A** —— `pov-limited` 在作者档（无视角那一支）**照给**，名单只约束有视角的那一趟。依据：DEC-007 只对 `private` 明写“含作者档模型”，对 `pov-limited` 写的是“要求人物在显式名单中且两轴通过”，而作者档根本没有视角可问；§4.3 与 DEC-005 又都要求“作者界面保留原文”。代价：作者档那一趟的模型输入读得到 `pov-limited` 的自由文本，这一格由清单表里那张面名集合（`POV_LIMITED_IN_AUTHOR_TIER`）钉住，读法一变即红。可回退点：`#StoryStateStore.record_scope` 的 `clean_viewer is None` 那一支加一句 `pov-limited` 拒绝，同时把那张集合改成空集。B/C 两条不再等裁，`#DEV-20260927-039` 里那句“登记待裁”自本条起作废。 |

| DEC-010 | 2026-09-27 | 作者授权本聊天代裁（“我按既有口径代裁”）/ 实施侧撞上 | OPEN-031：原三条候选里 A 的代价前提（“索引要重建、`content_fingerprint` 会变”）被片 34 自己的归因推翻 —— 切块发生在查询时的 `_snippet`，不在索引里。故处置为“**检索摘要的窗口起点不许落在嵌块标记中间**”：起点掉进标记里就退到标记开头，形状收敛成“标记整段可见”或“整块不在窗口”两种，判定不再被位置蒙住。不动索引、不动指纹语义、不加第二次文件读（B 的代价）。代价与边界：那一档的召回变成“整行省略”，块之后的笔记正文一起不算入 —— 这是 `_clip_embedded_records` 既有的块语义，本条不改它；要改另列一片并给判据。可回退点：`backend/story_rag.py#_outside_embedded_marker` 一处调用摘掉即回到现状，判据与 MX129/MX130 会同时红。 |
| DEC-011 | 2026-09-27 | 作者授权本聊天代裁 / 实施侧撞上 | OPEN-030：**DEC-004 优先**。`withheld` 聚合不再带 `count`（模型面不留任何随隐藏材料增减的精确数），"有东西按你的视角被挡"这一句由 `scope_limited: true` 承载，`kinds` 仍带 `(类型, 理由, 认知状态, 是否覆盖缺口)` 但不带每项条数；分组改成按该元组排序，保证同一份输入产出同一份字节。精确计数与身份只留在 `scope_audit` 那一侧，由既有判据看着不回流。代价：模型读不到"挡了几条"，只读得到"挡了、哪一类、为什么"，可能要作者界面去补那个数（K08 那格）。可回退点：`backend/agent_tool_scope_filters.py#_withheld_aggregate` 一处，把 `count` 放回去即恢复原状（MX136 就是这一枚回退的哨兵）。 |
| DEC-012 | 2026-09-27 | 作者授权本聊天代裁 / 实施侧撞上 | OPEN-017：**本地词袋那一臂把"零重合"当无信号，远端语义向量不自定阈值**。落地时补一条实测：本地向量是 `cjk_tokens` 的特征哈希，两段毫无共同 token 的文本仍会得到余弦 **0.0256**（哈希碰撞）⇒ "下限"不能凭手感取数，只能按这向量自己的构造判（token 集合有无交集）。**但本片不落地**：相关度一收，图那一臂的"悬空引用留痕"会跟着被静默（它从 `seed_paths` 数出来），那是 `#DEV-20260926-018` 故意建的保证、比 0.5 底分更贵。先后顺序写进 OPEN-035；判据以 strict-xfail 存在，搬完之后会自己变 XPASS 把标记拉红。 |

后续每项决定须写来源、范围和类型：作者确认、技术建议、待确认、已被替代。技术建议可以指导授权范围内的常规实现，但不能冒充作者批准。被替代的决定保留原文并链接后继 ID。

## 开发记录

### DEV-20260930-096 — N09：只读升级预检、安装版 CLI 与负载证明

- 日期 / 实施者：2026-09-30 / Codex。
- 依据：N01–N10 计划 §4 N09、§5 验证矩阵；N09 的合同、schema 与数据边界见 `implementation/n-contracts.md`。
- RED：先写 `tests/test_upgrade_workflow.py` 的未知 Story/Agent schema 首写拒绝、只读诊断/预检、升级副本、恢复与 CLI 判据；实现前 **7 项预期失败**。P06 新增 N07 opaque cursor 配对/作用域判据，旧配对器不能通过。
- 实施：集中 schema 版本；Store 首次写入前只读拒绝超前/不完整 schema；增加只读 diagnose、临时副本全迁移预检、逐表 schema/data 指纹、复制式升级、预升级 SQLite 快照与 ZIP restore CLI。升级只写新目标，保留源；需停服以让数据库与 Markdown 来自同一时间点。P06 只改量具游标解析，不改生产事件协议。
- 验证：升级/备份聚焦命令 **75 passed**，同一命令加 `-p vaultguard` 为 **75 passed, vaultguard clean**；包含任务/事件/Admission 的 195 项扩展组合为 195 passed，但批次 guard 报告两个 `story.sqlite3-shm` mtime 窗口；对应两个用例之后各自单独启用 guard 均 clean，合并批次来源未确认，不冒称 clean。`tests/test_p06_quiet_window.py` **19 passed**。安装 wheel 7/7 claims 通过，/health 200，外部目录 diagnose/preflight/升级副本/ZIP restore 均成立；两项目、1,000 中文名稿件、1,000 事件及 40 次 pause/resume 的一次性负载完成，RSS peak 48,594,944 bytes。细节见 [N09 升级证明](implementation/n-upgrade-proof.md)。
- P06 / 判定边界：修正配对器后 A 安静窗口 peak load 1.967，0 cursor mismatch/0 clock anomaly；short/long 各 104 回合，首事件 P95 34.011/33.282 ms，整回合 P95 86.409/92.642 ms。长答超过既有 80 ms 门，需 N10 同条件复测并解释，N09 不报全性能通过。B 使用 250 ms stub，但 peak load 2.425，P95≤50 ms 门判定撤销；虽记录到 27.264 ms 进度帧 P95，不作预算结论。
- 未做 / 风险 / 阻塞：只验证 macOS 27 arm64 与 CPython 3.12.13；Windows/Linux、实际磁盘耗尽、断电级中断、真实 vault 与真实 Provider 均未测。维护命令要求停服；升级目标为新 vault，不覆盖源；wheel health 显示 `ui_not_built`。P06 B 需在合格安静窗口重跑，长答 80 ms 差异在 N10 继续追踪。未运行 P02 mutation battery 或 RET 删除。
- 退出条件：未知 schema 首写拒绝、预检源 hash/WAL 稳定、空间/坏输入/失败中断/备份/恢复/非空目标、外部 wheel 启动维护及 1,000 文件负载均有证据；平台未验证项已命名。N09 实施与交付完成，性能差异转入 N10 最终验收，不抹为通过。
- 提交状态：未暂存、未提交、未推送；保留此前全部共享工作树改动。
- 下一步：N10 执行全量 Python、前端、浏览器、Docker、旧库与合同差分门，从空项目复演 pause→restart→resume→review→authorized apply，并完成 `n-acceptance.md` 与 `n-handoff.md`。

### DEV-20260930-089 — N03-C：安全暂停边界与显式恢复

- 日期 / 实施者：2026-09-30，Codex。
- 依据：N 计划 N03-C；batch item 仍复用既有 session/turn/attempt 与唯一 AgentService 调度器。
- RED：先加 idle pause、item 顺序 claim、resume CAS 三条判据。idle pause 返回 `pause_requested` 而非可证实的 `paused`；第二个 session 的后序 item 可抢先 claim；显式 resume 路由缺失。逐项按安全边界实现。
- 实施：pause 请求与 claim 保持同一 SQLite 写序列；无 running attempt/operation 时立即确认 `paused`，在途 attempt 保持 `pause_requested`，服务端只在 turn 收尾且所有相关 operation 均非 planned/running 后结算。审批等待被视作安全等待点，interaction/card 保持 pending；任一 attempt/operation outcome unknown 则批次进入 `outcome_unknown`，禁止普通 resume。claim 现在要求更早 ordinal 已 succeeded、批次内无其他 running attempt，故跨 session 也串行。每个 turn 结算后由现有 AgentService 唤醒 durable queue。
- 恢复：新增 `POST /agent/tasks/{task_id}/batches/{batch_id}/resume`，以 `request_id` fingerprint 与 `expected_control_version` CAS 解锁。resume 逐项复核未完成目标的 chapter revision 或 document fingerprint；queued attempt 必须无 active worker/lease、operation 不含 planned/running/unknown，session 必须仍存在。当前 session authorization_mode 覆盖 queued attempt 的旧快照；持久 context_window/max_output_tokens 通过原有预算校验后才放行，新 lease 仅由后续 claim 创建。批次累计 usage/cap 尚未建模，仍归 N04/N05 负责；未声称已验证累计剩余用量。
- 关联修正：审批恢复和显式 retry 创建新 attempt 时，同事务更新 batch item 指针到最新 attempt/run；否则进度会停留在旧的 waiting_user/failed attempt。
- 验证：test-first RED 观察到 idle 状态与乱序 claim 两条失败，resume 路由此前不存在；task/迁移/控制全套 **31 passed**，vaultguard clean；pause→restart→resume 三 item each-once 服务链 **1 passed**；core service/checkpoint/rebuild（排除 loopback fixture）**72 passed, 1 deselected**，此前获准的 loopback 单测单独 **1 passed**；项目 backup/delete/Agent 表覆盖 **16 passed**；Agent 路由 wire guard **9 passed**。各 pytest 均启用 vaultguard，干净。py_compile 与 `git diff --check` 通过；仅既有 Starlette/AnyIO `BlockingPortal` 弃用告警。
- 边界：本片不建 batch 累计用量/费用 cap，不改 turn/attempt 的既有终态枚举，也不接批次 UI；累计 usage/cap 由 N04/N05，UI 由 N03-D。真实 Provider canary、真实 vault 和 RET 退役未运行。
- 退出条件：pause 只有在安全边界被证实时才落 `paused`；unknown operation 不可 resume；顺序 claim、重启阻塞、resume 幂等/CAS、目标版本与权限复核、三 item each-once 均有证据。
- 提交状态：未提交；保留共享工作树既有混合改动。
- 下一步：N03-D 在现有对话上下文面显示 batch/item 进度与控制，刷新后从服务端恢复状态。

### DEV-20260930-090 — N03-D：对话批次进度与刷新恢复

- 日期 / 实施者：2026-09-30，Codex。
- 依据：N 计划 N03-D；复用现有多目标任务上下文面、AgentService 消息入口、batch API 与唯一 Composer，不新增工作台、调度器或模型循环。
- RED：先加批次 service 与暂停恢复 UI 判据。实现前 service 用例因 `fetchAgentTaskBatches` 不存在而失败；组件用例无法读到后端的 `paused · completed/total` 状态。
- 实施：对话任务面板载入批次并展示批次状态、completed/total、各状态计数、逐 item 状态；对未分批目标提供作者选择与持久创建，创建只登记批次，不自动调用模型。已关联当前会话的作者可把批次下一项绑定到输入区，Composer 始终显示目标并允许取消；既有 `sendMessage` 仅增加 task_id/batch_id/item_id 三个绑定字段，attempt 与授权仍走原服务端入口。暂停/继续发送 request_id 与 control_version，未知结果保留相同幂等键供重试。
- 刷新恢复：每次选择任务或重新打开页面从服务端重新列出批次；另有显式“刷新进度”。恢复后的暂停批次保留状态和控制版本，继续仍由服务端复验安全条件。
- 验证：新增 service、store、面板、Composer 判据；`npm --prefix frontend test` **682 passed**，`npm --prefix frontend run typecheck` 通过，`npm --prefix frontend run build` 通过，`npm --prefix frontend run test:browser` **99 passed**，其中真实临时 vault 完整覆盖创建三目标任务/批次、暂停、整页刷新、继续。构建提示主 JS bundle 约 1,154 kB，超过 500 kB 建议线但未失败。
- 边界：不自动派发下一项；作者仍需在已关联会话中写消息并显式提交，当前授权和批准边界不变。批次累计 usage/cap 仍待 N04/N05 建模。真实 Provider canary、真实 vault、RET 退役均未运行。
- 退出条件：对话内可查看当前批次进度并暂停/继续；刷新后从服务端恢复而非依赖前端队列；三 item 各状态有可读文本；消息与既有 turn/attempt 持久绑定。
- 提交状态：未提交；保留共享工作树既有混合改动。
- 下一步：N04 成果谱系、失败重试来源与用量关联。

### DEV-20260930-088 — N03-B：持久暂停请求与 attempt claim 门

- 日期 / 实施者：2026-09-30，Codex。
- 依据：N 计划 N03-B；沿用 N03-A batch/item 身份与既有 Agent attempt owner，不增建 worker，也不把暂停并入 cancel。
- RED：新增暂停 API 契约时因路由不存在返回 **405**；补充迁移覆盖后又发现 v4→v5 只迁到 v5、没有继续 v5→v6，修正迁移递归与版本断言后转绿。
- 实施：Agent schema v6 新增 project-scoped `agent_v2_task_batch_controls` 控制账本与 `(project_id, batch_id, request_id)` 幂等键；`POST /agent/tasks/{task_id}/batches/{batch_id}/pause` 校验同项目 task/batch，以 `expected_control_version` CAS 写入 `pause_requested`。SQLite `BEGIN IMMEDIATE` 将 pause 与 queued attempt claim 串行化；claim 检查未通过时，已恢复的本地调度任务退出而不反复轮询或调用 Provider。接口明确返回请求状态，不伪装在途 turn 已安全停止。
- 数据：v5→v6 在事务中创建控制表并预检完整形状；v4→v5→v6 递归升级。控制账本加入项目备份计数、restore 与删除顺序；同项目隔离、请求重放、payload 冲突、CAS 冲突均有判据。
- 验证：test-first 路由 RED 405；`tests/test_agent_tasks.py` **24 passed**；项目 backup/delete **15 passed**；Agent 表覆盖 **1 passed**；路由 wire 守卫 **2 passed**；core service/checkpoint/rebuild 回归合计 **72 passed**（其中本地 loopback fixture 在沙箱内因 socket bind 权限失败，获准后单独重跑该用例 **1 passed**）。上述 pytest 均启用 vaultguard；py_compile 与 `git diff --check` 通过。唯一提示为既有 Starlette/AnyIO `BlockingPortal` 弃用告警。
- 边界：本片只建立耐久 `pause_requested` 和阻止新 claim/派发的门；尚未处理在途 operation 的安全停点、证明 batch `paused`、显式 resume 的来源/授权/预算/lease 复核，也未接入批次 UI。审批中暂停保留 waiting_user 与待处理交互。真实 Provider canary、真实 vault 与 RET 退役均未运行。
- 退出条件：持久控制、pause/claim 串行化、重启不派发、审批不被拒绝、项目备份/删除覆盖均有聚焦证据；进入 N03-C 处理已授权执行的安全边界与可验证继续。
- 提交状态：未提交；保持共享工作树和原有混合改动。
- 下一步：N03-C 为在途执行定义可证实安全边界，并实现显式 resume 与重验证。

### DEV-20260930-087 — N03-A：持久批次与现有 turn/attempt 绑定

- 日期 / 实施者：2026-09-30，Codex。
- 依据：N 计划 N03-A；复用现有 Agent session、turn、attempt、run_id 和 claim/lease，不建并行执行器。
- RED：先新增三目标批次→首项 turn/attempt 绑定用例；运行时因 `POST /agent/tasks/{task_id}/batches` 尚不存在而以 **405** 失败。随后同项目 session 范围判据发现拒绝请求仍把空 session 标题改成 prompt；预检前移后该副作用消失，turn 创建事务内继续二次校验以覆盖并发变化。
- 实施：Agent schema v5 新增 `agent_v2_task_batches` 与 `agent_v2_task_batch_items`。创建批次时固定有序 item 清单；消息 DTO 可提交 task/batch/item 三元组，服务端要求 session 已显式关联任务，且 batch/item 同属当前 project/task。Store 在 `BEGIN IMMEDIATE` 事务里新建既有 turn、首个 attempt 并写入 batch-item 的 turn_id/attempt_id/run_id，任何校验或并发冲突都回滚整条 turn。相同 request_id/payload 返回已有 batch/turn；绑定不同 payload 返回 409。GET 返回逐 item attempt 状态、completed/total 与状态计数，均从已有账本读取。
- 数据：v4→v5 增量迁移并保留旧 task；两个新表均带 project_id，加入 backup manifest 行计数/restore 和项目删除子表顺序。Agent v3 升级测试也验证递归迁移到 v5；迁移前形状检查不会让不完整 v5 表被标记为当前版本。
- 验证：单用例 RED 为 405；随后 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tasks.py` **20 passed**；backup/delete 套件 **15 passed**；Agent 路由 wire 套件 **2 passed**；所有 vaultguard clean。`git diff --check` 通过。环境仅有既有 Starlette/AnyIO `BlockingPortal` 弃用提示。
- 边界：本片只持久化批次和 item 到 turn/attempt 的身份关联，不实现 pause/resume 或自动派发，也不把新增 POST 伪装成 UI 已接入；wire guard 暂以此集成测试说明该 POST 将由 N03-D 接入。真实 Provider canary、真实 vault 和 RET 退役均未运行。
- 退出条件：N03-A 的稳定关联、幂等、同项目 session 关联、迁移/备份/删除均有聚焦证据；N03 继续由 N03-B 加持久 pause_requested，再处理安全边界与恢复。
- 提交状态：未提交；保持共享工作树和原有混合改动。
- 下一步：N03-B 持久 pause_requested，并证明与 claim 竞争时不会启动新的授权 operation。

### DEV-20260930-086 — N02-D：现有对话 UI 接入

- 日期 / 实施者：2026-09-30，Codex。
- 依据：N 计划 N02-D；复用现有 `agent.ts`、Agent 对话、Composer、文稿树、任务/摘要/决定 API；不建并行工作台或状态源。
- RED：先加 API service 契约，四组新增用例因 `createAgentTask`、任务读取/关联/摘要/决定方法不存在而失败。面板的三目标创建、手工摘要与当前会话关联判据先于面板实现添加；真实浏览器流程在第一轮先暴露 test selector 对重复 `role=status` 和关联会话标题的歧义，修正测试定位后通过。另加第 33 份文稿可搜索判据，未实现搜索时因缺少搜索控件而失败。
- 实施：对话 header 新增可收起的多目标任务上下文区，内嵌当前项目的 task selector、目标文稿、显式关联会话、摘要与决定。新建任务从共享文稿树选已登记文件，逐份用现有 `readDocument` 读取当前 fingerprint，支持最多 32 个目标；名称/路径搜索能访问前 32 份以外的文件。选任务不更换 session、不卸载 Composer。可关联当前会话，也可换左侧会话后接续关联；UI 展示 link 元数据，提示历史与授权保持独立。人工摘要先为待审，作者可 CAS 编辑/接受；接受生成决定，proposed 决定可编辑/接受，accepted 决定可修订。来源 id/version 与 stale 原因可见，stale 项不提供接受操作。
- 未知结果：任务 POST 的网络断开或 HTTP 5xx 映射到 `unknown`。创建面板锁住表单，以缓存的原目标 fingerprint、规范 payload、request_id 重试，避免重读出新版本后改用新幂等键；断线后实际读文稿次数仍为一次。各 summary/decision 写请求按操作与参数 fingerprint 保留 request_id；无模型时摘要可人工维护，不调用模型。
- 验证：`npm --prefix frontend test` **676 passed**；`npm --prefix frontend run build`（含 typecheck）通过；`npm --prefix frontend run test:browser` **99 passed**，新增真实临时 vault 三文稿→task→同项目 session link→手工摘要→接受决定链路；`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_interaction_wire_contract.py::test_every_mutating_agent_route_is_either_called_by_the_ui_or_explained` **1 passed**，vaultguard clean。构建提示主 JS 1,146.80 kB 超过 500 kB 建议线；无构建失败。
- 边界：不启动 Agent turn、不授权正典写入、不复制或合并 session transcript，不改变既有 Composer 文本和 session authorization。真实 Provider canary、真实 vault、RET 退役均未运行。

### DEV-20260930-085 — N02-C：持久摘要、作者决定与来源失效

- 日期 / 实施者：2026-09-30，Codex。
- 依据：N 计划 N02-C；N01 合同冻结的待审/接受、来源版本、CAS、项目隔离及备份/恢复约束。
- RED：摘要 create/list/edit/accept 和决定 edit/accept 的集成判据先添加；新摘要 POST 初始返回 405。覆盖合成 turn 与 artifact 两种 source、项目隔离、请求幂等、版本 CAS、stale 拒绝与字节 cap。
- 实施：task summary 支持无 source 的作者手工维护，也可绑定同 task 已关联 session 中的 turn 或 artifact。源绑定传当前 turn.version 或 artifact.artifact_version；payload fingerprint 绑定 source/item/content。summary 创建为 pending_review，CAS 编辑产生新 revision 并将旧 revision 标 superseded；显式接受在同一事务中把 summary 标 accepted 并新建 accepted decision。decision 编辑保留旧行并生成 proposed revision；作者再显式接受后才成为 accepted。list 与编辑/接受操作检查 source 版本；变化时持久写 stale/stale_reason，source 缺失或已脱离 task 时写 source_missing_or_unlinked；stale 内容不能被接受。
- 迁移 / 数据：Agent marker 升至 v4。v3 summary/decision 行在原事务中补 request fingerprint、stale_reason、decision acceptance idempotency 字段，旧行 content/status/revision 保留并回填 `legacy:<id>` request key；v2→v3 session link→v4 summary/decision 可连续升级。`StoryStateStore.SCHEMA_VERSION` 不变；summary/decision 已在 backup/delete 表清单内，本轮验证恢复内容与项目隔离。
- 验证：RED 后运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tasks.py tests/test_agent_p08_checkpoint.py::test_every_agent_table_is_covered_by_backup_and_project_deletion tests/test_backup_restore_gates.py tests/test_project_backup_service.py`：**47 passed, 1 warning**，vaultguard clean。包括 v2 link、v3 summary/decision 升级，重复旧 NULL-item link 阻断无写入，40 KiB task 与 78 KiB summary UTF-8 过限拒绝，backup/restore/delete、跨项目 source、turn/artifact source stale、幂等与 CAS。warning 为既有 Starlette/AnyIO `BlockingPortal` 弃用提示。
- 边界：N02-C 不调用模型、不自动生成摘要，不自动改正典；source stale 在 list 或相应写操作时惰性计算并持久写入。摘要不能替代 K 的 scope/provenance。N02-D 接入现有对话/成果 UI，并处理 mutating-route 前端调用守卫。

### DEV-20260930-084 — N02-B：同项目跨会话显式关联

- 日期 / 实施者：2026-09-30，Codex。
- 依据：N 计划 N02-B；N02-A 建立的 task/item 身份与 N01 冻结的跨项目、历史/授权隔离合同。
- RED：跨会话关联、跨项目拒绝、同 request_id 冲突、重复逻辑 link 拒绝和 v2 link schema 升级判据先行。新关联 API 起初返回 405；实现后第一轮发现外部 session 与错误 item 的 404 文案不同，再统一为同一不可探测错误。
- 实施：task session link 使用 request_id 与规范化参数 SHA-256；重复同一请求回放原 link（200），参数冲突返回 409；相同 task/session/item 的不同 request_id 不能重复建关联。只存 session ID、可选 item ID 与 relation，不复制 history、不改变 authorization。task GET 返回关联元数据但不含 transcript。SQLite request-id 唯一索引与覆盖 NULL item 的两个部分唯一索引保护持久身份。
- 迁移 / 数据：Agent marker 升至 v3。v2 link 表在一个事务中补 request_id/hash 并将旧行标为 `legacy:<link_id>`；已存在多个相同 task/session 且 item 为空的旧记录时，拒绝创建不可能满足唯一约束的升级，不更改 schema、marker 或行。旧 link 及 task rows 保留；backup manifest/restore 使用当前 Agent schema 版本，project delete 继续级联清理 link。
- 验证：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tasks.py tests/test_agent_p08_checkpoint.py::test_every_agent_table_is_covered_by_backup_and_project_deletion tests/test_backup_restore_gates.py tests/test_project_backup_service.py`：**43 passed, 1 warning**，vaultguard clean。另跑 N01 聚焦回归组合：**529 passed, 2 failed**。一个静态守卫报告 `POST /api/agent/tasks` 尚未被 UI 调用，将在 N02-D 接入；另一个 release-path 守卫报告新增的 `backend/agent_task_service.py` 尚未进入 Git index。保持混合工作树原样，未 stage；因此该守卫当前不能证明干净 checkout 能打包此新增文件。`git diff --check` 通过；N02-B 文档更新后的锚点检查 **2832 anchors: OK 1978 / 无从判断 762 / 上游未 vendored 40 / 上游多处同名 52**。warning 为既有 Starlette/AnyIO `BlockingPortal` 弃用提示。
- 边界：跨会话只建立可追踪关系，不合并历史、不继承授权，也不触发模型执行。task 摘要/决定、来源失效与 CAS 属于 N02-C；现有界面消费 task/link 属于 N02-D。

### DEV-20260930-083 — N02-A：有序多目标任务与 schema v2

- 日期 / 实施者：2026-09-30，Codex。
- 依据：N 计划 N02-A；N01 冻结的身份、幂等、项目隔离、备份与迁移合同。
- RED：新 task API 初始返回 405；任务持久化/多目标/幂等、同名目标稳定身份、跨项目不可探测 404、客户端 body 不可指定 `project_id` 等判据均先于实现添加。schema v1 升级/未知版本、备份恢复/删除与表覆盖守卫先跑红；payload 上限判据先观察到 201，证明既有 64 KiB cap 对合法 DTO 不可达。
- 实施：增加 Agent 专属 schema marker v2 与五张 task/item/session-link/summary/decision 表；旧 marker-less 数据按 v1 只读识别后升级，不改旧 session/history。新增 `AgentTaskService` 及 task create/list/get/item GET；服务端生成稳定 task/item ID，item ordinal 持久，request_id 在 project 内唯一，规范化 payload hash 冲突返回 409，task 内重复 target 拒绝。新增 40 KiB UTF-8 规范化 JSON 限额，超限返回 413 `payload_too_large`，并验证拒绝不落部分 task。task 表计数进入 backup manifest；restore 校验 Agent schema version；project delete 按子表优先序清理。
- 数据 / 兼容：`StoryStateStore.SCHEMA_VERSION` 不变。Agent schema marker 是数据库级元数据，不属于 project 行数；五张 project-scoped 表进入备份/恢复/删除覆盖。高于当前支持的 Agent schema 版本在 Agent DDL 前拒绝。旧 session 与另一个 project 的 task 均保留且互不可见。
- 验证：RED 后运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tasks.py tests/test_agent_p08_checkpoint.py::test_every_agent_table_is_covered_by_backup_and_project_deletion tests/test_backup_restore_gates.py tests/test_project_backup_service.py`：**38 passed, 1 warning**，vaultguard clean。warning 是现有 Starlette/AnyIO `BlockingPortal` 弃用提示。测试中的项目删除 row count 修正为 3 个 item；它是夹具期望值，不是产品缺陷。`git diff --check` 通过；文档锚点检查当时输出 2831 anchors: OK 1977 / 无从判断 762 / 上游未 vendored 40 / 上游多处同名 52。
- 边界：本片不启动模型、不绑定目标到真实正文、不执行 task；旧 base_version 在 N03 执行前重验。跨 session 写关联、摘要/作者决定、摘要 stale/CAS 与 UI 显示属于 N02-B/C/D。

### DEV-20260926-001 — 统一开发档案与记录职责

- 日期 / 实施者：2026-09-26，Codex。
- 依据：DEC-001；用户批准本聊天中的档案结构。
- 本轮步骤：建立主档案 → 原位保留旧 progress 并加历史提示 → 保存计划索引原文并收敛为导航 → 更新 AGENTS、RTK、项目入口与活动计划的记录规则 → 验证文档链接及差异。
- 修改：新增本档案和索引历史快照；旧进度只加入口提示，保留历史正文。今后开发记录只写一次，盘点/测试等附件按需单独维护。
- 迁入事实：K 历史记录记载浏览器门从 91 passed / 2 failed 到隔离修补后的 96 passed / 0 failed；两次记录对应不同阶段，不是同一次运行。最新 K02 全量后端记录为 25 failed / 1221 passed / 12 skipped，对照 HEAD 基线 24 failed / 1199 passed / 16 skipped；新增失败被原记录归因于未入库文件。本轮未复测，也未独立确认该归因，原始命令与限制保留在 K 历史记录。
- 更正：计划索引曾同时写“K01 交付完成”和“退出条件差 3 条”。本档案将材料交付与阶段验收分开；K02 已有实施记录这一事实不构成对 K01 退出条件的追认。作者裁定误称见 DEC-002。
- 数据 / 兼容：仅文档，不迁移数据库，不修改运行时、测试、真实 vault 或既有未提交代码。
- 验证：PowerShell 内联文档检查（`[regex]::Matches` 提取 Markdown 链接，`GetFullPath` + `Test-Path -LiteralPath` 核验目标）通过：主档案、计划索引、索引快照共 83 个本地链接，三份文档围栏配对与行尾空白检查通过；9 份旧 progress 的历史提示与 8 个工程/项目/活动计划入口检查通过。`git diff --check -- AGENTS.md RTK.md README.md docs` 通过；Git 的 LF/CRLF 提示不是检查失败。本轮不运行产品测试，不编造 RED/GREEN。
- 环境阻塞：尝试通过 `.venv/Scripts/python.exe -` 执行文档脚本时返回 `error: uv trampoline failed to spawn Python child process` / `Caused by: permission denied (os error 5)`，脚本未执行；改用 PowerShell 完成文档操作和检查，不据此推断产品故障。
- 未完成：OPEN-001 至 OPEN-006；既有专项证据仍按原记录的可验证范围解释。
- 提交状态：本轮不暂存、不提交、不推送；工作区已有其他未提交改动，不能把整个 diff 归为本轮成果。
- 下一步：后续实施者先读本页当前状态和未闭合项，再读所属专项计划；完成一个实施阶段后在本页追加记录并同步顶部状态。

### DEV-20260926-002 — K03 片 1：故事位置与关系阶段（episode）

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：K 计划 §4.2 与 §6 K03；口径另见 2026-09-25 的技术意见第 3 条（关系行保留稳定身份、
  多阶段另建 episode、旧时间留 legacy、不为身份唯一性删关系）。按 DEC-002，该意见是技术建议，
  **不是作者裁定**；本轮未向作者提请新裁定。
- 改动范围与原因：只动数据层，未动 HTTP 与生成链。
  `backend/story_state.py` 加三张表（`story_positions` / `story_position_edges` /
  `relationship_episodes`）与读取方法；`_initialize` 末尾按"这条关系一段阶段都没有"补一段
  `origin='legacy'`、**两端 NULL**，`create_relationship` 走同一条 helper，故新关系也自带一段无时点基线。
  区间语义取**左闭右开** `[start, end)`；没有时点的阶段不参与定位回答；答不上来返回
  `unknown` + `reason`，互斥多条返回 `disputed` + 全部候选；区间重叠而状态不同 → 拒，
  显式 `allow_overlap` 才并存并记 `overlap_accepted`。三张表接入
  `story_backup.counted_table_names()`、`delete_project` 优先序、`_story_snapshot`、`diff_commit`、
  `restore_commit` 与前端 `DIFF_COLLECTIONS`（三项）。
- 数据 / 兼容影响：打开旧库会为**已有关系**向新表插入行；不碰任何既有行的字段，
  `valid_from="0003-01-01"` 那类裸 ISO 原样留在关系行上不映射。
- 验证命令 / 环境 / 结果 / 证据（全部本机 `.venv/Scripts/python.exe -X utf8`，Windows）：
  - **RED 可复现**：把 `tests/test_story_relationship_phases.py` 原样拷进 HEAD worktree（`3738a55`，
    三张表尚不存在）跑 → **10 failed**，均为
    `AttributeError: 'StoryStateStore' object has no attribute 'create_position'`。判完即清除副本，
    worktree 回到 `git status` 干净。**第 11 条（旧库 `DROP` 三表后升级）是实现后补的，没有"先红"这一段**，
    如实记下，不假装它有红。
  - 实现过程中 2 条真红是我自己的代码错：`_connected()` 递归把 `head/tail` 两列写反，
    先后环判不出、`causes` 恒空；改成 `out` 走 `WHERE from_position_id = ?` 后两条同时转绿。
  - GREEN：`tests/test_story_relationship_phases.py` **11 passed**。
  - 相邻面：`test_story_state / test_story_navigation / test_story_knowledge_cas /
    test_backup_restore_gates / test_review_backup / test_story_history_gates` 合跑
    **53 passed / 7 failed**。7 条**逐条核对为 HEAD 同名同因**：6 条 `os.replace` WinError 5；
    第 7 条（`test_stale_audit_and_corrupt_backup_never_publish_partial_state`）单跑会绿、整文件跑时
    在同一个 WinError 5 之后剩 `['story.sqlite3'] == []`，在 worktree 按 HEAD 跑同一文件得到**同样一条红**。
  - **全量后端 A/B（按失败名集合，不用数量）**：本轮 **25 failed / 1233 passed / 12 skipped**（265.02s），
    HEAD worktree **24 failed / 1199 passed / 16 skipped**（256.52s）。多出的名字只有 1 个 ——
    `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`，报的是上一片
    （F 遗留裁定 3）那两个未入库文件 `frontend/browser-tests/portOwnership.ts`、
    `vault-isolation.spec.ts`，即"先不 stage"的直接后果，不是本轮判据；**少的集合为空**
    （没有原本绿的用例被弄坏）。本轮新增用例在 HEAD 一侧不存在，故名集合只覆盖两侧共有用例。
    数量口径一并记：`passed` 从 1199→1233 含两份记录的用例增长，**不以此推断任何结论**。
  - 真实 vault 守卫：`PYTHONPATH=tests ... -p vaultguard` 对 K 线四份（含建 TestClient 的
    `test_story_api`）**50 passed** —— 增量迁移没碰到 `data/.storyide/`。
  - 前端：`npm --prefix frontend run typecheck` 干净；`npm --prefix frontend test` **52 文件 / 620 passed**
    （`DIFF_COLLECTIONS` 与 `tests/test_story_history_gates.py` 的双向比对同时通过）。浏览器门本轮未跑
    （未动前端运行时代码）。
- 归档侧新证据（补 OPEN-004 的一格）：`test_the_archive_both_counts_and_carries_the_new_phase_rows`
  打开备份 zip，既核 `manifest["counted_tables"]` 含三张新表、`counts` 为 `2/2/2`
  （legacy 基线 + 本次一段），又把归档里的 `story.sqlite3` 按 `<vault>/.storyide/` 布局摆好后
  **从归档副本里问了一次 `position_order()`** —— 先后边与因果边真在。
- 未做 / 风险 / 阻塞：K03 阶段整体未收口 —— 事件（event）与故事线节点、HTTP/API 面、
  把 `relationship_episode_at()` 接进上下文选择与 POV 过滤（属 K04/K06 验收面）、虚构日历与真实时间轴换算，
  全部未做。`restore_story_backup` 末尾 `restored_root.replace(target)` 在本机 WinError 5 被拒 ⇒
  端到端恢复与"恢复后对账行数"本机判不了，留给 Linux CI。
- 记录职责更正：本条最初被写成 K03 流水账追加到
  [K 历史记录](implementation/story-knowledge-context-progress.md)，与本页规则 7 冲突；
  已撤回该段，只在该文件末尾留一句指向本条的提示，历史正文未改写。
- 退出条件逐项结论：本片自己的 6 条判据（按位置问阶段 / 改当前值不覆盖历史 / 旧关系恰好一段 legacy
  且不猜时点（含重跑与旧库升级两条路径）/ 矛盾重叠拒或显式争议 / 计划不当已发生 / 进提交历史与备份清单）
  **全部通过**；**K03 阶段验收未完成**，因为阶段级判据（事件、故事线节点、进入生成链）尚未落地。
- 提交或未提交状态：**未暂存、未提交、未推送**（作者口径"先不 stage"，推送单独授权）。
  工作树另有多份未提交改动，不能把整个 diff 归为本轮成果。
- 下一步：K03 片 2 —— 事件与故事线节点挂到同一套位置模型；随后把阶段读取接进 K04/K06 的入口清单。
  OPEN-001 / OPEN-003 的四处待裁（服务端版本 vs 调用方自填、`UNIQUE(project_id, kind, name)`、
  K07 恢复承诺边界、任务用途标注）仍需作者选一句，不由实现侧推定。

### DEV-20260926-003 — K03 片 2：事件详情与故事线节点（埋设→推进→兑现）

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：K 计划 §6 K03（"增补事件详情…故事线节点""同一事件推进多条线""计划事件不作为既成事实"
  "同一地点多条关系""补 threads 更新契约及 CAS/授权/提交记录"）。本轮没有新的作者裁定需求，
  也不把任何技术建议写成作者批准（DEC-002）。
- 改动范围与原因：仍只动数据层。`backend/story_state.py` 加 `story_events` 与 `story_thread_nodes`
  两张表与两条索引；节点阶段是封闭词表 `plant/progress/payoff`（带中文别名归一与标签回显）。
  一条事件是**一条记录**，多条线各挂节点指回它；节点不建唯一键（一条线在同一事件上再推进一次是合法叙事，
  身份只由 id 承担）。`occurrence` 不给时跟随所连事件；显式矛盾（把 planned 事件登记成 occurred 节点）
  **拒**而不是静默改档。`thread_progress_at()` 把节点分成 `reached / unranked / deferred` 三堆：
  未定时点的不顶替答案、也不静默丢；被 `only_occurred` 挡下的计划节点单独报出来。
  两张表接入 `counted_table_names()`、`delete_project` 优先序（节点先于事件与故事线）、
  `_story_snapshot`、`diff_commit`、`restore_commit` 与前端 `DIFF_COLLECTIONS`（共五项 K03 集合）。
- 数据 / 兼容影响：纯新增表；`threads` 行本身不加列、不改语义。
- 验证命令 / 环境 / 结果 / 证据（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - **RED**：`pytest -q tests/test_story_events_and_threads.py` → **6 failed**，报
    `AttributeError: 'StoryStateStore' object has no attribute 'create_event'` / `add_thread_node`。
    第 7 条（同一地点多条关系互不牵动）**在片 1 的实现上就已经是绿的**，所以它没有"先红"这一段 ——
    这一格判据不需要新代码，如实记下。
    写判据时我自己造错两处，都是测试的错不是产品的错：`located_in` 的 target kind 是
    `place/world`（我先写了 `location`，又被端点 kind 校验拒成 `faction -> faction`）。
  - GREEN：`tests/test_story_events_and_threads.py` **7 passed**。
  - K 线合跑（`test_story_events_and_threads / test_story_relationship_phases / test_story_navigation /
    test_story_history_gates / test_story_state / test_story_knowledge_cas`）**58 passed**。
  - **全量后端 A/B（按失败名集合）**：**25 failed / 1241 passed / 12 skipped**（207.18s），
    对 HEAD worktree（`3738a55`）基线 **24 failed / 1199 passed / 16 skipped**。
    多出的名字仍然只有 `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`
    （未入库的上一片浏览器门文件，"先不 stage"的后果）；**少的集合为空**。
    `passed` 1233→1241 的 +8 与本轮新增用例数对得上（片 1 之后补的旧库升级 1 条 + 本片 7 条），
    数量只作为一致性核对，不作为结论。
  - 真实 vault 守卫：`-p vaultguard` 对五份（含建 TestClient 的 `test_story_api`、`test_backend_bootstrap`）
    **74 passed**。
  - 前端：`typecheck` 干净；vitest **52 文件 / 620 passed**。浏览器门未跑（未动前端运行时代码）。
- 未做 / 风险 / 阻塞：事件与节点的 **HTTP/API 面**、把 `thread_progress_at()` 与
  `relationship_episode_at()` 接进上下文选择和 POV 过滤（属 K04/K06 验收面）、
  事件参与者建模（现在靠 `participates_in` 关系，不另造表）都未做；
  备份的**发布**一步仍是 WinError 5（OPEN-004），本片的归档证据只到
  "manifest 计数含两张新表 + 从归档副本能问出节点"。恢复路径本机只测到 `restore_commit`
  （提交历史内恢复，能跑），`restore_story_backup`（从 zip 发布回盘）跑不了。
- 退出条件逐项结论：计划 K03 四条判据中，**"同一事件推进多条线""计划事件不作为既成事实"
  "同一地点多条关系""区间冲突与因果/顺序区别"（片 1）都有实测**；
  "补 threads 更新契约及 CAS/授权/提交记录"里 CAS 与提交记录已在（片 1 之前 + 本片），
  **threads 的对外契约文案未动**；"故事线可追踪埋设、推进和兑现"在数据层成立，
  但**尚未进入任何生成入口** ⇒ **K03 阶段验收未完成**，仍差事件/节点的对外面与接入生成链。
- 提交或未提交状态：**未暂存、未提交、未推送**。
- 下一步：K03 片 3（事件与故事线节点的路由 + DTO，含"这条线走到哪一格"的作者视图读法），
  或直接接 K04（认知、披露与证据生命周期），按作者给的依赖顺序判断 —— 阶段级"进入生成链"的判据
  与 K04/K06 的验收面是同一批入口，合并做比再做一遍接口更省。

### DEV-20260926-004 — K03 片 3：故事位置 / 阶段 / 事件与节点的对外读法

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：K 计划 §6 K03（片 1–2 留下的"对外面"那一格）与 checklist 第 11 行（新表要过 API 校验）。
  本轮无新的作者裁定需求；按 DEC-002 也不把任何技术建议写成作者批准。
- 改动范围与原因：只加路由，不改数据层语义、不改任何既有对外字段。
  `backend/main.py` 在目录路由之后补 16 条：
  `GET/POST /story/positions`、`POST /story/positions/precedence`、`POST /story/positions/cause`、
  `GET /story/positions/{id}/order`、`GET/POST /story/relationships/{id}/episodes`、
  `GET /story/relationships/{id}/episode-at`、`DELETE /story/episodes/{id}`、
  `GET/POST /story/events`、`GET/POST /story/threads/{id}/nodes`、
  `GET /story/threads/{id}/roadmap`、`GET /story/threads/{id}/progress-at`、
  `DELETE /story/thread-nodes/{id}`。规则本身仍住在 store 里，路由只做参数搬运与 4xx 映射 ——
  **不在客户端做第二套判断**（那正是 K04 要避免的事）。
- 数据 / 兼容影响：无迁移、无新表；既有路由一字未动。错误码沿用 `story_http_error` 的 400 口径
  （含 revision 冲突也是 400）—— 这是既有契约，抬成 409 属对外行为变更，留给版本语义那格一起裁。
- 验证命令 / 环境 / 结果 / 证据（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - **RED**：`pytest -q tests/test_story_phases_api.py` → **5 failed**，`KeyError: 'id'`
    （路由尚不存在，POST 返回 404 的 `{"detail":"Not Found"}`）。
  - GREEN：同文件 **5 passed**；`test_story_api / test_backend_bootstrap / test_review_api` 合跑
    **45 passed / 1 failed**，那 1 条
    （`test_review_api.py::test_review_and_backup_routes_use_the_same_story_project_boundary`）
    **在 HEAD 基线名集合里就在**（本轮另外单独核过一次），不是本片引入。
  - **全量后端 A/B（按失败名集合）**：**25 failed / 1246 passed / 12 skipped**（207.32s），
    对 HEAD（`3738a55`）**24 failed / 1199 passed / 16 skipped**。多出的名字仍是唯一那条
    `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`，
    报的内容**逐字未变**（还是上一片那两个未入库的 `frontend/browser-tests/*.ts`），
    新增的 `tests/test_story_phases_api.py` 没进它的清单 —— 说明该守卫只看 Dockerfile 实际复制的目录；
    **少的集合为空**。`passed` 1241→1246 与本片新增 5 条对得上，数量只作一致性核对。
  - 真实 vault 守卫（AGENTS：动了 `main.py` 路由、建了 TestClient 必须跑）：
    `-p vaultguard` 对 `test_story_phases_api / test_story_api / test_backend_bootstrap` **45 passed**。
  - 前端未跑：本片没动前端运行时代码，`DIFF_COLLECTIONS` 在片 2 已同步并被
    `tests/test_story_history_gates.py` 双向比对覆盖。
- 未做 / 风险 / 阻塞：**没有做界面** —— 阶段、位置、节点现在只有 HTTP 读法，作者视图看不到
  "这条线走到哪一格"，那属 F/R 线的前端活；`relationship_episode_at` / `thread_progress_at`
  **仍未接进任何模型输入路径**（K04/K06 的"POV 全入口 + 历史过滤"验收面）；
  事件参与者建模、`only_occurred` 在生成链上的强制点也未做。备份发布一步仍是 WinError 5（OPEN-004）。
- 退出条件逐项结论：计划 K03 的"查询指定故事位置能返回相应阶段，未知时点明确"在数据层与 HTTP 层
  都成立 ✅；"故事线可追踪埋设、推进和兑现"数据层 + 读法成立 ✅，**但未进入生成**；
  "补 threads 更新契约"的**文案与对外字段本轮未动** ⚠；
  因此 **K03 阶段验收仍未完成**，缺的是"历史过滤真正作用于送给模型的材料"这一格，
  它与 K04/K06 的验收面是同一批入口 —— 下一片合并做，不做两遍接口。
- 提交或未提交状态：**未暂存、未提交、未推送**。
- 下一步：K04 —— 认知与披露记录 + **统一范围判定函数**，并把 K03 的阶段/进度读取接进
  §4 入口清单里的每一处模型输入（作者指令：POV 全入口与历史过滤进 K04/K06 的明确验收面）。

### DEV-20260926-005 — K04 片 1：认知、披露与唯一一处范围判定

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：K 计划 §4.2「断言认知与披露」、§4.3「正典、计划、认知的边界」、§6 K04。
  本轮无新的作者裁定需求（DEC-002：不把技术建议写成作者批准）。
- 改动范围与原因：只动数据层，未动 HTTP 与生成链。两张新表
  `story_cognitions`（谁 / 针对哪条有类型的 record_ref / 相信成什么 / 从哪幕到哪幕 / 证据）与
  `story_disclosures`（读者或某人物的**被告知位置**）。信念正文只住在本表，**永不写回 fact/relationship** ——
  误解与正典并存是这一片的基本形状。新增唯一判定 `record_scope()` 与批量的
  `filter_records_for_scope()`：读取端与生成端往后都问这一处，不在客户端做第二套过滤。
  两表接入 `counted_table_names()`、`delete_project` 优先序、`_story_snapshot`、`diff_commit`、
  `restore_commit`（新走一个 `_restore_cognition_rows`，引用不成立即拒）与前端 `DIFF_COLLECTIONS`。
- 一个被规则逼出来的设计变更（值得记）：`record_scope()` 收**两个**位置参数 ——
  `at_position_id`（写到哪一幕，管认知区间）与 `reader_position_id`（读者读到哪，管披露进度）。
  我最初按 §6 K04 的"插叙披露"写了一条只传一个 `at_position` 的判据，写完实现发现它自相矛盾：
  插叙就是"读者位置 < 发生位置"，用一个数当两条轴会让第一遍正文永远判不可用。
  **三条轴必须分离**这一条不是文风要求，是接口形状。判据同步改写，没为了让旧写法变绿而放宽判定。
- 数据 / 兼容影响：纯新增表，旧库不迁移既有行；没有认知标注的旧项目照旧可编辑可检索。
- 验证命令 / 环境 / 结果 / 证据（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - **RED**：`pytest -q tests/test_story_cognition_scope.py` → **8 failed**，
    `AttributeError: 'StoryStateStore' object has no attribute 'record_cognition'`。
  - 实现后第一遍是 **7 passed / 1 failed**，那条红是**我的测试造错**：跨项目那一格我另开了一个临时库，
    而 StoryIDE 是"一个库多项目"，从本库看那条记录只是不存在 ⇒ 得到 `missing record` 而不是
    `belongs to another project`。改成同 `vault_root` 换 `project_id="beta"` 之后 8 passed。
    这条判据现在明确写着"另开临时库量不到项目边界"。
  - GREEN：`tests/test_story_cognition_scope.py` **8 passed**。
  - **判据有效性抽查（不是靠"绿"交差）**：临时脚本单验披露闸 ——
    有披露行时读者位置 10 → `allowed False`、位置 30 → `True`；
    把那条披露行删掉 → 闸整个跳过（`True`）。即"作者管过才设闸，没管过不 retroactively 隐藏"，
    与 §4.3"旧项目仍可编辑和检索"一致，也证明这一格不是恒真断言。
  - 相邻面：`test_story_cognition_scope / test_story_events_and_threads / test_story_relationship_phases /
    test_story_navigation / test_story_history_gates / test_story_api` 合跑 **67 passed**。
  - **全量后端 A/B（按失败名集合）**：**25 failed / 1254 passed / 12 skipped**（208.50s），
    对 HEAD（`3738a55`）**24 / 1199 / 16**。多出的名字仍只有那条未入库文件守卫，**少的集合为空**；
    `passed` 1246→1254 恰为本片新增 8 条。
  - 真实 vault 守卫：`-p vaultguard` 对 `test_story_cognition_scope / test_story_phases_api /
    test_backend_bootstrap` **34 passed**。
  - 前端：`typecheck` 干净；vitest **52 文件 / 620 passed**。浏览器门未跑（未动前端运行时代码）。
- 未做 / 风险 / 阻塞：**范围判定还没有接到任何一个模型输入入口上** —— K01 §4 那张 22 行入口表
  今天一个都没改，所以 §6 K04 的退出（"相同问题在作者视图和不同 POV 得到符合契约的材料"）
  目前只在数据层成立；`purpose` 词汇（作者视图 / POV 生成 / 作者调查在同一会话里怎么标注）
  仍是 OPEN-001 待作者定的一句，本片只落了前两档，第三档不猜；
  facts 没有 visibility 列 ⇒ 秘密只能靠"有没有认知行"表达，这一格缺口写进未闭合；
  备份发布一步仍是 WinError 5（OPEN-004）。
- 退出条件逐项结论：§6 K04 第一行的五条先测项（真相/误解并存、作者知道但人物不知道、插叙披露、
  视角切换、原文改动导致证据过期）**全部有实测判据** ✅；"实现认知与披露记录及统一范围判定函数，
  复用版本化证据"✅（证据复用现有 `evidence_json` 形状 + `chapters.current_revision_id`）；
  "API、工具和图谱 DTO 返回完整但按用途受限的信息"❌ 未做；
  退出条款"未知认知有明确降级，不当作已知"在函数层成立（`coverage_gap` + `epistemic='unknown'`），
  在**生成链层未证** ⇒ **K04 阶段验收未完成**。
- 提交或未提交状态：**未暂存、未提交、未推送**。
- 下一步：K04 片 2 —— 把 `filter_records_for_scope()` 接进 K01 §4 入口表里的读入口
  （先 `get_current_context` / `preview_story_context` / `list_*` / `get_story_graph` / `search_story`），
  每个入口都带 manifest 与"为何被排除"的计数；这同时是 K06 的验收面。

### DEV-20260926-006 — K04 片 2：认知 / 披露 / 范围判定的对外读法

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：K 计划 §6 K04 第三条（"API、工具和图谱 DTO 返回完整但按用途受限的…信息，
  **不在客户端做唯一过滤**"）。分工先核过：把判定接进上下文打包属 **K05**，接进
  `agent_service`/`agent_tools`/runtime 全路径属 **K06** —— 本片只做 HTTP 面，不越到那两阶段里去
  （上一轮我把这条误记成"接进 §4 全部入口"，已按计划改回任务口径）。
- 改动范围与原因：`backend/main.py` 补 8 条路由：`GET/POST /story/cognitions`、
  `DELETE /story/cognitions/{id}`、`GET/POST /story/disclosures`、`DELETE /story/disclosures/{id}`、
  `GET /story/scope`、`POST /story/scope/check`。路由**不自己算任何规则**，一律转发到片 1 的
  `record_scope()` / `filter_records_for_scope()`；`Mapping` 用的是 `main.py` 已有的那个导入。
- 数据 / 兼容影响：无新表、无迁移、既有路由与字段一字未动。
- 验证命令 / 环境 / 结果 / 证据（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - **RED**：`pytest -q tests/test_story_cognition_api.py` → **5 failed**（路由 404，响应体里没有 `id`）。
  - GREEN：同文件 **5 passed**。其中两条是这一片的真正目的：
    `test_the_http_scope_answer_is_the_same_single_judgement_as_the_store` 拿 `main.get_story_store(None)`
    直接调同一个函数，比对 `allowed`/`reason`/`coverage_gap` 与 HTTP 结果逐字相同 —— 路由若自己算一套就分叉；
    `test_excluded_records_never_carry_the_record_body` 断言排除项的键集合 ⊆ 那六个元数据键，
    并断言 `"盐帮" not in str(batch)`（秘密不因"被排除"而回显）。
  - 相邻面 + 真实 vault 守卫：`-p vaultguard` 对 `test_story_cognition_api / test_story_phases_api /
    test_story_api / test_backend_bootstrap / test_review_api` **50 passed / 1 failed**，
    那 1 条（`test_review_and_backup_routes_use_the_same_story_project_boundary`）在 HEAD 基线名集合里就在。
  - **全量后端 A/B（失败名集合）**：**25 failed / 1259 passed / 12 skipped**（212.31s），
    对 HEAD（`3738a55`）**24 / 1199 / 16**：多出的仍只有未入库文件那条守卫，**少的集合为空**；
    `passed` 1254→1259 恰为本片新增 5 条。
  - 前端与浏览器门未跑：本片没动前端代码，`DIFF_COLLECTIONS` 无新增集合。
- 未做 / 风险 / 阻塞：`GET /story/scope` 的 `viewer` 只有 `author_view` / `pov_generation` 两档，
  **第三档"作者调查"仍等作者定一句**（OPEN-008）；图谱 DTO 的有界投影属 K09；
  判定尚未作用于任何真实生成入口 ⇒ §6 K04 的退出条款在**生成链层仍未证**。
- 退出条件逐项结论：§6 K04 第三条在"新记录的读取面"这一格成立（服务端一处判定、客户端不重算、
  排除不带正文）✅；"图谱 DTO"与"进生成链"两格未做 ❌ ⇒ **K04 阶段验收未完成**。
- 提交或未提交状态：**未暂存、未提交、未推送**。
- 下一步：K05 片 1 —— §5 的任务上下文准备服务（目标解析、相关性/时间/视角过滤、分桶预算、
  语义截取、来源去重、覆盖缺口与实际 manifest），先用 K01 夹具复现 C01–C04。

### DEV-20260926-007 — K05 片 1：任务上下文准备服务（§5.1 单一入口 + §5.2 八步）

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：K 计划 §5.1（一个权威准备入口、请求与产物的最小字段）、§5.2（选择流程与预算八步）、
  §6 K05（"先用 K01 夹具复现 C01–C04，再实现第 5 节服务""四类任务不能一套固定优先级包办"）。
- 改动范围与原因：新增 `backend/context_prep.py`（唯一入口 `prepare_task_context()` + `check_preview()`），
  本轮**没有任何调用方** —— 它是被建出来给 K05 片 2 / K06 接的，不是"已经生效"的东西。
  按 §5.2 实现：目标解析（未给章回退会话绑定章，跨项目明说 `belongs to another project`，
  选段带旧修订直接拒）；四类任务各一套桶额度（`TASK_BUDGETS`，续写 45% 给现场、检查 45% 给证据）；
  范围过滤在打包**之前**走 K04 的 `filter_records_for_scope()`；排序键 `RANKING_KEYS` 里
  `source_id` 只准站最后一格；必需项放不下时报 `required_bucket_short`/`required_token_short`
  并留 `partial` + `missing_range`，不静默截、不把截断标成全文；
  按"文档身份+修订+片段范围 / 结构化断言 id"去重并记合并次数；
  产物带 `model_input` 逐字可对照的 `included_preview`、桶额度用量、缺口表、指纹。
  `backend/story_state.py` 顺带加 `locate_record()`（把"跨项目"与"不存在"分开报），
  `SCOPE_RECORD_TYPES` 收 `chapter`。
- 数据 / 兼容影响：无迁移、无新表；旧入口 `context_builder.build_context` 一字未动，
  **两套策略暂时并行**是本轮已知的、被测试盯着的状态，不是已完成。
- 验证命令 / 环境 / 结果 / 证据（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - **RED**：`pytest -q tests/test_context_prep_service.py` → collection error
    `ModuleNotFoundError: No module named 'backend.context_prep'`；
    实现过程中另有 4 轮真红，其中 **3 类是我的测试自己写错**（`create_entity()` 返回 dict 却当 id 用、
    `update_chapter(summary=...)` 这个字段根本不存在、`build_context(scene=)` 用了不存在的 `"continue"`），
    **1 类是实现错**（`_candidate(type_=...)` 被 `**common` 里的 `"type"` 键撞出 TypeError）。
  - **§5.2 复现是量出来的，不是断言出来的**：
    `test_the_current_entry_still_lets_the_random_id_decide_ties` 把同一份夹具（12 条同优先级 fact + 长章）
    喂给**现役** `build_context`，实测三件事：manifest 里没有任何 `partial` 键、产物没有 `coverage_gaps`、
    最大同优先级组有 **12 条**且其顺序**恰好等于 source_id 字典序**。这条测试现在断言"缺陷还在"，
    并在文案里写明：片 2 把旧入口转成适配层之后，它必须翻向断言同一形状已消失。
  - GREEN：`tests/test_context_prep_service.py` **12 passed**。
  - **全量后端 A/B（失败名集合）**：**25 failed / 1271 passed / 12 skipped**（217.48s），
    对 HEAD（`3738a55`）**24 / 1199 / 16**：**少的集合为空**；
    多出的仍只有 `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`，
    但它报的内容从 2 个变成 **3 个** —— 新增一条 `backend ← backend/context_prep.py`。
    这是那条守卫在正常工作（新运行时代码不在 git 里，干净检出就缺），
    也是"先不 stage"的直接代价；`tests/` 下的新文件不在 Dockerfile 复制范围，所以不触发它。
  - 真实 vault 守卫：`-p vaultguard` 对 `test_context_prep_service / test_agent_context_budget`
    **22 passed**，输出 `clean: no test touched data\.storyide`。
  - 前端未跑（没有对外面变化）。
- 未做 / 风险 / 阻塞：**`prepare_task_context` 目前没有任何生产者调用它** ——
  续写/改写/检查/规划四类任务今天实际用的还是旧入口，所以 §5.2 的退出条款
  （长章尾部进续写包、无关资料不挤掉必需项、预算不足明确失败）**在真实生成链上尚未生效**；
  这块属 K05 片 2（`build_context` 转适配层）+ K06（`agent_service`/`agent_tools`/runtime 接线）。
  检索分数（RAG）这一轮没参与排序 —— 桶内只用相关度/邻近性/权威性，避免把离线向量服务的缺失
  当成通过（§6 K05 第三条：不为门禁依赖在线模型）。`recent_summary` 桶在 `chapters` 没有摘要列的
  现状下取"前章正文开头截取"，并在 label 与 reason 里明说是自动截的。
- 退出条件逐项结论：§5.1 的产物字段（实际模型块 / 入选清单 / 版本与片段定位 / 纳入理由 /
  省略与部分截取 / 预算使用与预留 / 覆盖缺口 / 准备 ID 与指纹）**齐了**，
  预览失效判据 `check_preview` 有实测 ✅；§5.2 八步里第 1/3/4/5/6/7 步在**服务内**成立 ✅，
  第 2 步的"检查目标断言与对照证据"只做了预算分配、没做断言级选择 ⚠，第 8 步的"系统指令 / 工具 schema /
  历史 / 输出预留共用总预算"未做（那是 K06 的统一预算）⚠。
  **K05 阶段验收未完成**：服务没有接进任何一个真实入口之前，都不能说 C01–C04 被修好。
- 提交或未提交状态：**未暂存、未提交、未推送**。
- 下一步：K05 片 2 —— 把 `context_builder.build_context` 改成调用本模块的适配层，
  用现有 `test_agent_context_budget` / `test_story_context*` 全套做回归网，并把上面那条对照测试翻向。

### DEV-20260926-008 — K05 片 1 补记：发现通道归一个所有者（并修掉固定来源静默丢弃）

- 日期 / 实施者：2026-09-26，Qoder。属 DEV-20260926-007 同一片的后半，单独记是因为它**动了现役生产路径**。
- 依据 / 决策 ID：§5.1"避免两套选择策略长期并行"；K01 盘点 N1（作者点名的非 `entity:`/`note:` 前缀
  被静默丢掉，既不报错也不可见）。
- 改动范围与原因：
  - `backend/context_builder.py` 抽出公开函数 `collect_context_candidates()`
    （当前章契约、故事记录、笔记与标签、RAG、Agent 记忆、作者固定来源），
    `build_context` 改为调用它；`backend/context_prep.py` **删掉自建的三条发现通道**
    （`_evidence_candidates` / `_note_candidates` / `_memory_candidates` / `_summary_candidates`，
    净减 8.6k 字符），改为共用同一个收集器。
    发现取 `scope="author"` 取全，**判定只在新服务里做一处** —— 两处置于两处就会各说一套。
  - 固定来源现在支持 `entity/fact/relationship/event/thread/chapter` 六种前缀：
    经 `store.locate_record()` 校验存在性与项目归属，钉住什么、拒了什么写进产物 `pins`。
    这条是**现役行为的对外变化**：以前点名一条 fact 会被静默丢弃。
  - `chapter:<id>` 契约行补记 `revision_id`，否则"预览漂移"对它是恒不触发；
    正文窗口另用 `chapter:<id>#scene`（同一文档的不同片段本来就不该互相吞掉）。
- 验证命令 / 环境 / 结果 / 证据（Windows）：
  - 现役路径回归：`test_context_prep_service / test_agent_context_budget / test_ai_jobs_rag`
    **35 passed**；`test_agent_memory` 两条红**在 HEAD 基线名集合里就在**
    （其一是 Windows 路径分隔符 `\\` vs `/` 的断言，与本轮无关）。
  - 抽通道这一步先单独量过一次：`48 passed / 2 failed`，2 条同名于基线。
  - **全量后端 A/B（失败名集合）**：`25 failed / 1271 passed / 12 skipped`（220.87s），
    对 HEAD（`3738a55`）`24 / 1199 / 16`：多的仍只有未入库文件那条守卫，少的为空；
    **与本片补记之前的那次全量结果逐名 diff 为空** —— 即"换成一个发现所有者"没有动到任何现有判定。
  - 判据变化：去重那一条从"我的 `dedupe` 计数 == 2"改成断言**整条管线**的性质
    （固定来源与证据通道合并成一行、只付一次预算、`reason` 含"作者固定来源"、`pins.resolved` 点名它）。
    计数搬到了收集器那一层，留在服务层的旧断言已经不描述真实形状，改掉而不是留着让它勉强绿。
  - 漂移那一条现在期望两行（契约行 + `#scene` 窗口行）都报漂移，并跳过"没记修订号"的行。
- 未做 / 风险 / 阻塞：`prepare_task_context` **仍然没有生产调用方**；
  `build_context` 目前只是共用发现，**打包与预算仍是旧的那一套**，
  所以 C01/C03/C04 在现役生成链上依旧存在（DEV-007 里那条对照测试仍断言"缺陷还在"）。
  把 `build_context` 整体转成调用新打包层的适配动作是下一步，风险集中在
  现有上下文测试对 `priority`/`omitted_reason` 形状的依赖上。
- 退出条件逐项结论：§5.1"一个发现所有者"✅（本轮达成并有逐名 diff 佐证）；
  §5.1"避免两套选择策略并行"⚠ 半成品 —— 发现已归一，**选择与打包仍是两套**，
  在适配层翻转完成之前不能算这条闭合；固定来源经后端校验 ✅（K01 N1 的可见性缺口关闭）。
- 提交或未提交状态：**未暂存、未提交、未推送**。
- 下一步：`build_context` 转适配层（含 `budget`/`manifest` 的向后兼容映射），
  然后 K06 把 `agent_tools` 的入口接上。

### DEV-20260926-009 — 作者工作流前端改进计划与 Qwen 排期

- 日期 / 实施者：2026-09-26，Codex。
- 依据：作者在源码审查后要求“好的，你来写个计划给Qwen。排期要合理啊”。本轮授权为编制交接计划；排期细化由 Codex 按现有依赖安排，不追认其他待裁事项。
- 改动范围：[前端补充计划](superpowers/plans/2026-09-26-author-workflow-frontend-qwen-plan.md) 新增 UX01–UX05、源码依据、前置、修改位置、RED/GREEN 场景、退出条件、验证矩阵和 Qwen 提示词；同步计划索引、K08 与 M 的归属说明。
- 排期：不打断当前 K 切片；首个安全空档修 UX01 输入保全。UX02 目标摘要、UX03 资料与任务连续性、UX04 实际参考资料合入 K08，等 K06/K07 接线和契约就绪。UX05 长文编辑舒适度并入 M02，保留 F/K/R/N 前置；不重复统计原阶段预算。
- 依据边界：新增设定失败清空与面板卸载丢表单来自源码审查，实施前须复核并实跑失败测试；未运行当前 UI，浏览器工具初始化报 `failed to write kernel assets: 系统找不到指定的路径。 (os error 3)`。布局与字体建议尚未实屏验收。
- 验证：本轮仅文档：PowerShell 检查 5 份文档、71 个本地链接和围栏配对通过，索引单一引用及 K/M/开发档案关联通过；定向 `git diff --check` 通过。新增计划另检查 UX01–UX05 标题及行尾空白。不运行产品测试，不编造 RED。
- 退出结论：交付的是可执行计划，不是 UX 功能完成或 K/M 阶段验收。
- 未完成 / 提交状态：UX 实现均未开始；已有其他实现者改动保留，本轮不暂存、不提交、不推送，不发送消息到其他聊天。
- 下一步：Qwen 先核对当前切片是否完成以及工作树占用，符合前置后只实施 UX01；其余项到所属阶段再执行。

### DEV-20260926-009 — K05 片 2：`build_context` 换到新打包层（含一条未闭合的浏览器门红）

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：§5.1"避免两套选择策略长期并行"；DEV-20260926-007 里我写下的"翻向"条件。
- 改动范围与原因：`context_builder.build_context` 的**本地打包段整段删掉**，改调
  `context_prep.prepare_task_context()`，再把产物映射回旧结果键（`priority`/`omitted_reason`/
  `selected`/`included_*`/`visible_sources`/`builder_version`/`retrieval*`），旧键之上叠加
  `bucket`/`partial`/`missing_range`/`borrowed`/`relevance` 与 `coverage_gaps`。
  `scene → task_type` 走 `TASK_TYPE_BY_SCENE`；`story face` 那条 import 放在函数里
  （服务在模块级用本模块的发现通道，放头部会成循环导入 —— 依赖方向必须是"适配层 → 服务"）。
  两个开关先关着：`include_scene_window=False`、`apply_viewer_filter=False`，
  即**这一片只换"怎么排预算"，不换"包里有什么"** —— 两件事一起翻，回归就说不清是谁造成的；
  翻向排在 K06。产物里 `viewer_filter_applied` 会自己承认这件事，不靠注释。
- 打包器自己的一处真缺陷（写判据时量出来的，不是猜的）：只按桶额度硬切会出现
  "某个桶满了、整包还剩 1600 字（2400 里只用了 606）"，于是 13 条资料被报成"超预算"
  —— 那比旧的一根预算更糟。改成**两遍 + 显式借调**（第二遍仍按同一套排序键，行上标
  `borrowed`），并把省略理由分成"字符窗口不够"与"Token 上限不够"两种，不再混写一句"超预算"。
- 验证命令 / 环境 / 结果 / 证据（Windows）：
  - **翻向判据**：`test_the_current_entry_still_lets_the_random_id_decide_ties` 原样保留在
    DEV-007 的语义上但**翻成断言缺陷已消失**，改名
    `test_the_live_entry_now_reports_what_it_cut_and_what_it_kept`：manifest 每行都有
    `partial`/`missing_range`、产物有 `coverage_gaps`、`omitted_count>0`，
    且同优先级组内**单调性**成立（不存在"丢高相关留低相关"）、必需项（作者点名）仍在包里。
    我第一版这条断言写成了"入选集合不等于 id 字典序前几名"，实测**判不出东西**
    （一组 relevance 全等的资料里任何确定性策略最后都只能按 id 收），已换成单调性并写明原因。
  - K05 判据 **12 passed**；`test_context_prep_service + test_agent_context_budget +
    test_ai_jobs_rag + test_agent_memory` **48 passed / 2 failed**，2 条同名于 HEAD 基线
    （其一为 Windows 路径分隔符断言）。
  - **全量后端 A/B**：**25 failed / 1271 passed / 12 skipped**（208.69s），
    与本片之前那次全量**逐名 diff 为空**；对 HEAD 仍只多未入库文件那条守卫。
  - **浏览器门（真后端 + 真 dist）**：先 94 passed / 2 failed，修掉其一后
    **95 passed / 1 failed (3.9m)**。
    - 修掉的那条：`novel-workflow.spec.ts:281` 把差异组写成硬编码 `toHaveLength(19)`，
      K02/K03/K04 之后实际是 28 组。我**没有把断言放宽**，而是改成比对**名字集合**
      （少一组、多一组都会指名道姓），并保留"每组必须是 {added,removed,changed}"的形状检查。
    - 未闭合的那条：`story-face.spec.ts:215 服务端不收的登记不进列表，原因写在屏幕上`。
      已排除的与被排除的依据写全，避免下一轮重复走：
      (1) **不是后端**：把 `main.py`/`story_state.py`/`story_backup.py`/`context_builder.py`
      四个文件临时换成 HEAD 版本（跑完按字节还原，已核 `diff -q` 全部 identical）后，
      这一条**仍然红**（同场还多红一条历史面，原因是那份 dist 是 28 组清单配 HEAD 后端的错配，
      属我制造的混合态，不是产品事实）；
      (2) **不是顺序耦合**：单跑（`-g`）与整文件跑都稳定红，而 HEAD worktree 整文件跑
      **8 passed** —— 所以差异确实出现在我这一侧，只是不在后端四个文件里；
      (3) 症状：`事实主体` 下拉里找不到刚登记的设定，而该下拉只在
      `entities.length > 0` 时渲染 —— 即面板拿到的设定列表为空；
      (4) 已用 TestClient 复现同一串 HTTP（POST 该名字 → GET `?status=active`、
      GET 带空 `kind`）全部 200 且能读到该行 ⇒ 后端答得对，问题在浏览器侧（dist 或规格前置状态）；
      (5) 真实 vault 未被污染（`data/.storyide` 0 实体、mtime 未变），门用的是 throwaway NOTES_DIR。
      下一轮该查的第一件事：把 **HEAD 的 dist** 配我的后端跑这一条（反向混合），
      以确认是 `history.ts` 之外还有没有 src 差异，以及该用例是否依赖同文件前一条用例留下的面板状态。
- 未做 / 风险 / 阻塞：现役 `build_context` 仍**不做视角过滤、也不注入章末正文窗口**
  （两个开关关着），所以 §5.2 第 2 步与 §6 K04/K06 的"POV 不绕过限制"在真实生成链上仍未生效；
  K01 的 C02（视角）与 N1 的"排除来源"只在新入口可读，旧调用方没接；
  上面那条浏览器门红未闭合 ⇒ **K05 阶段不能算验收完成**。
- 退出条件逐项结论：§5.1"一个权威入口 + 一套选择策略"✅（发现与打包都只有一个所有者，
  旧入口是薄适配层）；§5.2 第 4/5/6/7 步在**真实入口上**成立 ✅（由翻向判据量出）；
  第 1/3 步部分 ⚠（目标解析与选段版本已生效；视角过滤被关闭）；
  §10.1 浏览器门 95/1 ⇒ **K05 阶段验收未完成**。
- 提交或未提交状态：**未暂存、未提交、未推送**；临时换过的 4 个后端文件已按字节还原。
- 下一步：先按上面 (5) 把那条浏览器门红定到根因（不猜），再翻 `apply_viewer_filter`（带浏览器门与
  `test_agent_context_budget` 一起看），最后接 K06 的全路径统一预算。

### DEV-20260926-010 — 关闭 OPEN-009：写回执被读代次吃掉（前端竞态），浏览器门回到 96/0

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：OPEN-009；判据来自 DEV-20260926-009 记录的两次受控混合与临时诊断件读数。
- 根因（不是猜，是一步一步量出来的）：`frontend/src/state/story.ts` 里**写**动作
  （`addEntity` / `patchEntity` / `addRelationship` / `addFact` / `patchFact` / `addThread`）
  复用读侧的 `mine(projectId, generation)` 作守卫。`generation` 是"第几趟读"的计数，
  面板重新挂载就会 +1；于是"POST 已经 200、服务端已经落行"的回执会因为
  一个并发读把代次推进了而被**静默丢弃**：既不写进列表，也不留一句 notice。
  诊断件量到的形状：`POST /api/story/entities → 200`、随后浏览器**再没有** `GET entities`、
  `[data-testid="story-entity-row"]` 建完仍为 0 行、`getByRole('status')` 为空、控制台无报错，
  而服务端 `GET /api/story/entities` 读得到那一行；`事实主体` 下拉只在 `entities.length > 0` 时渲染
  ⇒ `story-face.spec.ts:215` 的 `selectOption` 永远等不到选项。
  为什么它表现成"时好时坏"：竞态结果取决于微任务时序，两份 bundle 只差几字节的调度差就足以翻转 ——
  这正是我用"HEAD 后端 + 我的 dist / 我的后端 + HEAD 的 dist"两次受控混合先排除后端的原因。
- 改动范围与原因：写动作的守卫换成 `sameProject(projectId)`（只认"还是不是同一个项目"），
  读侧的 `mine()` 原样保留（列表读到一半换项目/重挂，那一份列表确实该丢）。
  6 个写点全部改到位，删掉随之无用的 `const generation = get().generation;`。
  **没有**放宽 `story-face.spec.ts:215` 那条用例，也没有删它。
- 验证命令 / 环境 / 结果 / 证据（Windows）：
  - 先 RED 后 GREEN：新判据 `frontend/src/state/story.test.ts`
    “does not eat a write receipt just because a read of the same project started meanwhile”
    —— 修之前 `expected 'failed' to be 'ok'`（写回执确实被丢），修之后
    `src/state/story.test.ts` **19 passed**。
  - `npm --prefix frontend run typecheck` 干净；`npm --prefix frontend test` **52 文件 / 621 passed**（+1 为本次新增）。
  - 浏览器门（清 `node_modules/.vite` 与 `dist` 后重建再跑，先排除陈旧 bundle 这一解释）：
    **96 passed / 0 failed (3.3m)**；因这是竞态，一次绿不算证明，故把受影响的
    `story-face` 整份**再独立跑两次** → **8 passed / 8 passed**。
  - 后端本轮未改，故 DEV-009 记录的全量 A/B（25 failed / 1271 passed / 12 skipped，
    与 HEAD 基线逐名比只多"未入库文件"那条守卫）继续有效。
- 未做 / 风险 / 阻塞：同一形状在别处可能还在 —— 我只按这条用例的量到结果改了故事面的 6 个写点，
  没有通查其他 store 是否也用读代次拦写回执（记在此处，不当已查）。
  竞态类缺陷的复现靠时序，两次重跑绿不等于永久不复发；`scripts/tmp_patch_story_state.py`
  与临时诊断规格（`tmp-diagnose-story-face.spec.ts`、其 JSON）均已删除。
- 退出条件逐项结论：**OPEN-009 关闭**（根因、修法、判据、复跑齐全）。
  浏览器门从"95/1 且一条来历不明的红"变成"96/0 且红的那条有根因和反竞态判据"。
  K05 阶段仍不判完成：视角过滤与章末窗口两个开关还关着（K06）。
- 提交或未提交状态：**未暂存、未提交、未推送**。
- 下一步：回 K05/K06 主线 —— 翻 `apply_viewer_filter`（连同 `test_agent_context_budget`
  与浏览器门一起看），再做 `agent_tools`/`agent_service` 全路径接线与统一预算。

### DEV-20260926-011 — 补入编辑区视觉打磨

- 日期 / 实施者：2026-09-26，Codex。
- 依据：作者表示编辑区观感不佳，并明确要求“可以的，你把这块加进去”；授权为补充前端交接计划。
- 修改：[前端计划](superpowers/plans/2026-09-26-author-workflow-frontend-qwen-plan.md) 增加 UX03-V，随 K08 布局实施，UX03 预算从 2–3 轮调整为 3–4 轮；同步 K08、计划索引和本页当前状态。
- 设计范围：正文视觉中心、减少容器套层、工具栏与保存状态层级、中文默认排版、辅助文件树、编辑/预览一致性；先采集当前实屏，按明暗主题和三档窗口做前后对照。
- 边界：用户偏好设置、新专注模式、标题导航与选段快捷入口仍归 M02/UX05，不提前扩功能；保持当前 K 切片与主线顺序，不修改运行时代码。
- 验证：PowerShell 检查 4 份文档、65 个本地链接、围栏与 UX03-V 关联通过；定向 `git diff --check` 通过。不运行产品测试，视觉效果尚未实现或验收。
- 下一步 / 提交：Qwen 到 K08 的 UX03 再执行本视觉片；本轮仅更新计划，未暂存、提交或推送。

### DEV-20260926-012 — K05 片 3：用 K01 合成夹具量 §6 的退出条款，量出三处真缺陷

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §6 K05 退出条款与 §7 验收表；承接 DEV-20260926-007、-008、-009。
  作者 2026-09-25 那条"合成基线采集须使用已证明隔离的临时环境"落在判据跑法上：夹具由 `tmp_path_factory` 现造，
  `vaultguard` 那一趟证明没碰 `data/.storyide/`。
- 改动范围与原因（三处都是**量出来**的，不是读码推出来的）：
  1. `backend/context_prep.py#_pack` 的最后一道上限改为**按整块退让**（新增 `backend/context_prep.py#_fitting_block_count` 二分），
     不再用 `[:max_chars]` / `truncate_context_tokens(model_input, …)` 切进行内。
     实测形状（夹具第 9 章，7000 字 / 2800 Token）：修之前 84 行声明 4238 字 + 分隔 166 = 4404，
     而 `model_input` 只有 4378 —— 末尾那条 `fact:fact_cb13174e…` 自称进了 46 字，模型实际只看到 20 字。
     修之后 83 行、Σ声明字数 + 分隔 = `len(model_input)` = 4343，退让的那 1 条以 `reason="token_ceiling"`
     出现在 omitted 并点名在 `budget.reconciled_rows`；`budget` 同时摊开两本账
     （`packer_token_estimate=2792` 与 `used_tokens=2784`）。根因是"每条各自向上取整、分隔符按条计"的增量账
     与拼好之后的整串重估不是同一个数 —— 以前这个差额由**切进行里**买单，等于让 manifest 说谎。
  2. `backend/context_prep.py#prepare_task_context` 的作者排除名单补 `was_candidate` 两态。
     以前只回话"进过候选又被拿掉的"，从未成为候选的排除项一声不响 —— 夹具里正是**另一个项目**那条实体
     `entity:ent_9843bffb…`：作者读到"我的排除没生效"，实际是"它本来不在候选里"，两件事必须分开说。
  3. `backend/context_prep.py#_current_text_candidates` **从来没读 `selection.end`**，且 `start=0` 时把 end 判成"整章"。
     实测：作者选 60 字，locator 报 `0-31810`（夹具第 12 章 31,810 字整章进包）。
     现在 `backend/context_prep.py#_selection_offset` 拒非整数 / 负数 / 反向 / 越过章首，超尾的夹回并写**夹之后**的真范围；
     `include_scene_window=False` 却带 selection 的请求直接拒 —— 原来那格会被静默吞掉，正是 K01 N1 的形状。
  4. 排序键加 `required` 一档（`RANKING_KEYS` 现值 `("required", "bucket", "proximity", "relevance", "authority", "source_id")`）。
     必需项排在召回材料之后时，作者 pin 住的关系在 3000 字 / 1200 Token 下被截到 200 字 ——
     §5.2 第 6 步"以完整段落/事件/断言打包"与 §7"无关资料不挤掉指定必需项"都不成立。
     判据现在按 rank 分层核（`max(必需项 rank) < min(召回项 rank)`），不靠"这一条恰好还在包里"。
  5. `backend/context_builder.py#build_context` 产物补 `scene_window_included` / `viewer_filter_applied` 两格，
     把"适配层今天只换了打包、没换包里有什么"写进产物；`legacy_reasons` 补 `char_ceiling` / `token_ceiling` 两个映射。
  6. `scripts/p02_mutation_proof.py` 两支锚点（C8、K10）重指：`backend/story_backup.py` 的清单缩进从 8 空格变 4 空格之后
     锚点文字已不在盘上，`--check-anchors` 报 BROKEN 2 条（上一次记录是 0 坏 —— 漂移发生在 K03/K04 补表那几轮之间）。
     **只重指锚点，没动判据**；电池独占点名重跑 2/2 KILLED，还原自证 True。
  7. `scripts/docs_anchor_check.py#DEFAULT_DOCS` 补上 `docs/DEVELOPMENT.md`（按表尾注释追加，不换 `DEFAULT_DOCS[2]` 的语料）。
     量出来的覆盖面缺陷：2026-09-26 规则 2 把记录统一到这份主档案之后，锚点门的语料**仍然只有旧的四份 progress**，
     于是 DEV-001…DEV-012 全部引用一格都没被扫过。显式把它当参数扫第一趟就抓到 1 条真缺陷 —— 是**我自己刚写的**
     `perf-budget.spec.ts:85` 邻接 `minCoresForVerdict`（该符号在第 245 行），当场改成"测试按标题引、闸按 `path#symbol` 引"。
     新守卫 `tests/test_docs_anchor_check.py#test_the_record_entry_itself_is_inside_the_scanned_corpus` 先红（"唯一记录入口被锚点门漏掉了"）后绿。
  8. `tests/test_docs_anchor_check.py#test_an_import_site_is_verified_as_a_registration_not_a_definition` 的靶子行号改成**从盘上算**。
     它硬写 `Timeline.tsx:5`，而 `Button` 的 import 现在在第 9 行（上面添过几行 import）—— 这条自测因此长期落在
     本轮 25 红里，顶红的是尺子的自测而不是判据。改法照同文件已有的先例（正则定位 + 现算行号），
     断言一字未放宽（仍要求 `OK` 且 note 里带"注册"）。**基线从 25 红变 24 红就是这么来的**，不是门槛放松。
- 判据：新增 `tests/test_context_prep_fixture.py` 8 条，全部跑在 K01 合成夹具上（>30,000 字长章、500 条量级混合记录、
  场景级"必须入选 / 绝不许进模型输入"两张表）。先 RED 的读数：首轮 6 failed / 1 passed，其中 3 条是**我自己写错的判据**
  （夹具 `required_sources` 的键是中文场景名不是任务名、quota dict 塞进 set 报 unhashable、
  把 §6 K05 的"翻向"提前判成红），逐条改掉后剩 4 条红 → 3 条是真缺陷（上面 1/2/4），
  1 条是现役入口的 K06 状态：改成钉"产物自己承认没带 + 尾部确实不在包里"，翻向那天它会红，逼人回看这一格。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `pytest -q tests/test_context_prep_fixture.py tests/test_context_prep_service.py` → **20 passed**（夹具 8 + 服务 12）；
    再加 `tests/test_agent_context_budget.py tests/test_ai_jobs_rag.py` → **43 passed**。
  - `PYTHONPATH=tests pytest -q -p vaultguard tests/test_context_prep_service.py tests/test_context_prep_fixture.py tests/test_story_api.py tests/test_agent_context_budget.py`
    → **49 passed**，`clean: no test touched data\.storyide`。
  - **全量后端 A/B（按失败名集合，不用数量）**：改动结束后独占两趟。
    第一趟（工具未动之前）**25 failed / 1279 passed / 12 skipped（247.92s）**，失败名与本轮起点
    （DEV-20260926-010 记的 25 / 1271）**逐名相同**，passed 多的 8 条正是新夹具的 8 条。
    第二趟（含上面第 7/8 两处工具改动之后）**24 failed / 1281 passed / 12 skipped（222.31s）** ——
    少的那一名是第 8 点修掉的尺子自测，多的 2 条 = 该自测转绿 + 新的语料守卫，**没有任何一名新增**。
  - 锚点门 `scripts/docs_anchor_check.py`（主档案进语料之后）→ 2481 格 / OK 377（符号位 144、定义位 132、注册位 14、
    调用处 54、行内含名 33）/ 无从判断 376 / 上游不可核对 1728 / 缺陷 0 / **退出码 0**。"无从判断"不是通过，照旧单列。
    单扫主档案这一份：24 格 / OK 14（全是 `path#symbol` 符号位）/ 无从判断 1 / 上游不可核对 9 / 缺陷 0。
  - `pytest -q tests/test_docs_anchor_check.py` → **44 passed / 12 skipped**（改前该文件 1 failed）。
  - 电池体检 `scripts/p02_mutation_proof.py --check-anchors` → 365 条 / **0 坏**（另报"同文锚点 1 条"= MX9，
    历史记录里写明是故意的镜像行，不动）。
  - 浏览器门：第一次 **95 passed / 1 failed**，红的正是负载敏感的 `perf-budget.spec.ts:85 展开文稿 P95 360ms > 300ms` ——
    同一趟我并发跑了 pytest 与锚点门，**这条读数作废**。门独占重跑 → **96 passed / 0 failed（3.4m）**，
    同一条读数 `treeLoadMs` 3195→1535、`openP95Ms` 360→212、`keyFeedbackP95Ms` 18.2→8.5。
    教训：这门只挡"核数 < 4"（`perf-budget.spec.ts#minCoresForVerdict`），不挡并发负载，被污染时照样给
    `budgetVerdict:"judged"`，所以"绿/红"之前先要"独占"（已挂 OPEN-010）。
    第 7/8 两点之后没有再重跑门：那两处只改 `scripts/`、`tests/` 的量具，产品运行时代码一字未动。
- 未做 / 风险 / 阻塞：
  - `apply_viewer_filter` 与 `include_scene_window` 在现役链路上**仍关着**（K06 的活）；本片只把"没翻"这件事写进产物并让判据钉住。
  - perf 门缺"负载/共存进程"自检这一格，本轮只记形状并挂 OPEN-010，没顺手改尺子（与 F 线记的"perf 门先排 4199 端口/进程身份"同族）。
  - 电池**没有整份重跑**（最近一次整跑仍是 §64 那轮的 349 杀 / 0 活）；本轮只独占点名重跑了重指的 C8/K10（2/2 KILLED）。
  - `docs/DEVELOPMENT.md` 刚进锚点门语料，只证明"这一趟它被扫到且缺陷 0"；旧四份 progress 的**总数级**读数与本轮不可横向比大小
    （2481 里含主档案贡献的 24 格）。
  - `docs/DEVELOPMENT.md` 里 DEV-20260926-009 这个号现有两条（Codex 的"作者工作流前端改进计划"与我的"K05 片 2"）。
    规则 3 要求写入前重读尾部：我写那条时尾部还没有它。按规则 5 不静默改写他人记录，只在此记名，已挂 OPEN-011 等作者裁定。
  - `agent_tools` / `agent_service` 的全路径接线与统一预算未动（K06）。
- 退出条件逐项结论：§6 K05 自己的五条退出（长章尾部进续写包、无关资料不挤掉指定必需项、预算不足明确失败/部分覆盖、
  四类任务不共用一套固定优先级、manifest 描述真正发给模型的那一份）在**新服务**上逐条有实测判据且绿；
  在**现役入口**上仍未生效 ⇒ **K05 片 3 材料已交付并本机实测通过，K05 阶段不判验收完成**（与 -009、-010 同一口径）。
- 提交或未提交状态：**未暂存、未提交、未推送**（作者 2026-09-25 起要求；作者并发的文档编辑原样保留）。
- 下一步：K06 —— 翻那两个开关（连同 `test_agent_context_budget` 与浏览器门一起看）、`agent_tools`/`agent_service` 全路径接线、统一预算。

### DEV-20260926-013 — K06 片 1–2：翻向、工具补查携带同一范围，量出两处更深的缺陷

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §6 K06（退出两句：端到端实际输入与 manifest 对得上；禁止信息不许由 search/read_file/read_chapter 或旧历史绕回 POV 生成输入）、§5.2 第 1/3/5/8 步；承接 DEV-20260926-009、-012；任务清单 #15。
- 改动范围与原因：
  1. **翻向**（`context_builder.build_context`）：`include_scene_window=True`、`apply_viewer_filter=(scope=="pov")`，
     并把 `viewer_entity_id` / `story_position_id` / `editor_selection` 透传给唯一入口。
     判据先钉后翻：DEV-012 留的那条"产物承认没带窗口、尾部确实不在包里"按预期红了一次，
     再改成钉新契约（`test_the_live_entry_carries_the_scene_window_and_names_its_eyes`）。
  2. **`backend/agent_tools.py#_get_current_context` 写死 `scope="author"`** —— 实测发现的第一处：
     Agent 的生成入口一直用作者的钥匙读，§5.2"POV 生成不得经另一条工具路径绕过限制"在这条路径上不成立。
     现在默认 `pov`，升档必须由快照显式声明；同时把**选段从 bundle 外拼接送进包里**
     （`backend/context_prep.py#_editor_selection_candidate`，`source_id` = `selection:<章id>#<内容指纹>`、占预算、进清单）：
     以前交出去的那串字节 = bundle 外加一段裸选段再整串截断，`fingerprint`/`used_chars` 量的都不是它。
  3. **视角解析收成一处**（`backend/context_prep.py#resolve_reader`）：生成入口与工具补查问同一个函数；
     本章 `pov_entity_id` 是唯一回退来源；调用方给的 id 不在本项目就不接受（`viewer_entity_source` 说清是哪来的）；
     认不出视角人物时**降级成作者档并报 `pov_viewer_unknown`**，不静默按作者读。
  4. **工具补查携带同一范围**（`backend/agent_tool_scope.py#tool_scope`、`backend/agent_tool_scope_filters.py#_scope_partition`、`backend/agent_tool_scope.py#_chapter_verdict`）：
     `search_story`、`read_chapter`、`read_file`、`search_files` 四条路径改前对 `filter_records_for_scope` 是**零调用**
     （盘上实测：该符号除 `story_state.py` 外一次都没出现）。现在挡下的条目只回身份与理由、永不回正文，
     且必须出现在 `withheld` 里 —— 空列表会被模型读成"故事里没有这把钥匙"（§4.3"未知不等于已知不存在"）。
     `search_files` 连命中数都不报，只报"这一份现在读不了"。
  5. **`backend/story_state.py#record_scope` 的认知轴用错了维度**（实测，第二处更深缺陷）：它把"缺认知标注 = 不许进"
     套在全部七种记录上，翻向后 POV 生成包里**本章视角人物自己的卡片**与**正在写的这一章**都被
     `no cognition recorded for this viewer` 挡下 —— 那不是保护视角，是把包掏空。
     §4.3 原话是"**断言**认知与披露"，故新增 `COGNITION_BEARING_RECORD_TYPES`：认知轴只管断言，
     载体（人物/章节）仍受披露轴与证据新鲜度约束（新判据专门钉了"给章写了披露行照样挡"那一格）。
     新守卫 `tests/test_story_cognition_scope.py#test_a_person_and_a_chapter_are_not_things_a_character_may_not_know` 先红后绿。
  6. **桶额度只算字符、不算 Token**（实测第三处）：`continue` 档给 `current_text` 45%，中文里 1 字≈1 Token，
     于是 1100 字 / 460 Token 的请求里章末窗口按字符拿走 455 字＝约 455 Token，把整份 Token 预算花完，
     evidence/constraints 一格都进不去，而产物同时报 `unused_chars 530` —— C03 换了个币种重演。
     `_pack` 现在按同一套比例分两份额度（`token_quotas` / `left_tokens`），借调那一遍两个维度都不受本桶限；
     `budget` 补 `packable_tokens`、`unused_tokens` 和每桶 `quota_tokens` / `used_tokens` / `borrowed_tokens` / `left_tokens`。
     **代价写在脸上**：预算紧时章末窗口会按 Token 额度被截并报 `required_bucket_short`
     （2400 Token 那一档下，1200 字尾巴留约 993）。这是额度在起作用而非静默切，但它让
     "小 Token 预算下的续写尾巴变短"成为真实后果 —— 见"未做"。
  7. **两遍打包的理由报错了格子**（顺手量出）：第一遍按字符额度拒、第二遍借调时被 Token 拦住的行，
     以前写的是**第一遍**的理由（`budget`），作者就盯着没用满的字符窗口找不到原因。
     现在记最终拒它的那一格，前一遍理由留在 `first_pass_reason`。
  8. `backend/context_builder.py` 适配层：`omitted_code` 与 `omitted_reason` 分开给（旧字段只有中文文案，判据按文案比一改就碎，
     端机器码是给作者看天书）；`scope` 那一格的文案取判定给的 `detail`；补 `char_ceiling` / `token_ceiling` / `scope` 映射。
  9. **历史引用的行号腐烂**：本轮在 `agent_tools.py` 第 421 行插入 helpers 之后，全仓 **88 处**指向该文件的
     行号引用整体前移 113 行。锚点门当场抓到 1 条真漂移（旧 progress 里 `_execute_process` 那一格），
     已按 AGENTS 的口径改成符号锚点；另有约 37 格从 OK 的"调用处"退到"无从判断"，**退出码仍是 0**（退化不算缺陷）——
     这条已挂 OPEN-012。
- 判据（全先红后绿）：`tests/test_agent_context_scope.py` 3 条（生成入口的视角档、manifest 与实际字节、未声明视角要承认）、
  `tests/test_agent_tool_scope.py` 4 条（search / read_chapter / read_file / 未声明档）、
  `tests/test_context_prep_service.py` +3（固定来源不越权、无视角人物降级、桶额度分 Token）、
  `tests/test_context_prep_fixture.py` 现役入口两条改钉新契约 + 夹具 POV 面一条、`tests/test_story_cognition_scope.py` +1。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `pytest -q tests/test_context_prep_service.py tests/test_context_prep_fixture.py tests/test_agent_tool_scope.py tests/test_agent_context_scope.py tests/test_agent_context_budget.py tests/test_story_cognition_scope.py` → **50 passed**。
  - `pytest -q tests/test_docs_anchor_check.py` → **44 passed / 12 skipped**。
  - **全量后端 A/B（按失败名集合）**：翻向当趟 **24 failed / 1287 passed**；
    加完工具接线当趟 **26 failed / 1290**（多出的两名都是本轮自己的：一条旧 progress 的行号引用、一条 `test_a_required_item…` 的旧预算口径）；
    修完 5/6/7/9 之后 → **24 failed / 1293 passed / 12 skipped（224.37s）**，
    失败名与本轮起点（DEV-012 末趟的 25→24 名）**逐名相同**，新增 0 名；passed 多的 6 条是本轮新判据。
  - 锚点门 `scripts/docs_anchor_check.py` → 2489 格 / OK 350 / 无从判断 411 / 上游不可核对 1728 / 缺陷 0 / 退出码 0。
    本条记录自己的引用先按短写法核对过一轮：`context_prep#resolve_reader` 那类**省掉 `.py`** 的短写
    根本不会被尺子收成锚点（等于免检），补成 `path#symbol` 后符号位从 149 涨到 155。
    **不把退出码 0 当覆盖**：`--show-unverifiable` 的成因分档见上文第 9 点。
  - 浏览器门（独占，不与任何测试同跑）→ **96 passed / 0 failed（3.4m）**。
  - 实测形状两例（写下来免得只剩结论）：翻向前 `get_current_context` 交出的串比清单多一段包外选段且 `used_chars` 对不上；
    翻向后 POV 包里 `chapter:<id>#scene` / 两张人物卡 / 标注过的事实进，未标注的示例人物乙秘密以 `scope` + `no cognition recorded for this viewer` 留在清单上。
- 未做 / 风险 / 阻塞：
  - **产品后果一条，需要作者看一眼**：翻向之后，没做认知标注的项目里 POV 生成包会把断言类资料**全部挡下**
    （`withheld` + `scope_unannotated` 会报出来，不是静默）。这是 §4.3 要的保守方向，
    但它让"认知标注"从可选变成 POV 生成质量的必要条件；界面要不要催、以及 OPEN-008 的用途第三档怎么定，归作者。
  - 同一后果的另一面：Token 预算紧时章末窗口按 45% 的 Token 额度被截（本轮实测 2400 Token 下 1200 字→约 993）。
    `TASK_BUDGETS` 那四套比例是**按字符直觉定的**，是否需要按币种重排，等 §8 的对照读数与作者意见，本轮不私自改比例。
  - 旧历史那条退出（`bounded_core_history` 把上一轮读到的秘密带回本轮）未动 —— 挂 K06 片 3。
  - 端到端 stub Provider 捕获实际输入与 manifest 对账（§6 K06 退出第一句的机器证明）未做：
    量具已定位（`tests/stub_openai_server.py#StubProvider.requests_seen` + `tests/test_agent_stub_provider.py#_wired`），挂 K06 片 3。
  - `preview_story_context` 工具与 `main.py` 的两处入口尚未透传 `viewer_entity_id` / `story_position_id`（今天由服务端从本章 POV 兜住，翻向已生效）；
    `search_agent_memory` 与图扩展 `story_graph` 也还没带范围 —— 与旧历史那一格同批做。
  - OPEN-012：88 处 `agent_tools.py` 行号引用的整体腐烂（本轮改的只是被抓到的那 1 条 + 记数），另列一次性转符号锚点的活。
- 退出条件逐项结论：§6 K06 退出第二句在 **search / read_file / read_chapter / 生成入口** 四条路径上已实现并有判据（旧历史那一格未做）；
  退出第一句（端到端捕获输入对账）**只有单元级证据（`used_chars == len(model_input)`、选段进清单），没有 stub Provider 级证明**
  ⇒ **K06 片 1–2 材料已交付并本机实测通过，K06 阶段验收未完成**。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑（DEV-011、计划与索引改动）原样保留、未 stage。
- 下一步：K06 片 3 —— 旧历史不带回秘密、`story_graph`/记忆检索带同一范围、stub Provider 端到端对账，然后才谈 K06 收口。


### DEV-20260926-014 — K06 片 3：旧历史与检索/图/正典读路径带同一范围，并补上端到端那条对账

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §6 K06 两句退出、
  §5.2 第 3 步"story search、图扩展、上下文工具与直接读文件都要携带同一任务范围"；承接 DEV-20260926-013；任务 #15。
- 改动范围与原因：
  1. **旧历史那一格（§6 退出第二句剩下的半句）**：新增 `backend/agent_tool_scope.py#scope_history_for_turn`，
     在宿主侧（`backend/agent_service.py` 的历史装配处，不下进 core 通用循环）把上一回合的工具回包
     **按本回合的视角重判一遍**：带着被挡记录的 `toolResult` 换成占位说明，角色与 `tool_call_id` 配对不动
     （一次净化不该把整回合变成 provider 拒收的坏请求）。模型自己复述过的那段话**不擦，只报
     `history_prose_unbounded`** —— 按关键词改写会造出"历史已净化"的假保证。
     视角解析与工具/生成入口共用 `backend/agent_tool_scope.py#resolve_turn_scope`（同一处规则，两处各判必分叉）。
  2. **正典读路径不再免检**：`get_story_fact` / `get_story_entity` / `get_story_thread` / `get_story_relationship` /
     `list_story_facts` / `list_story_threads` / `story_graph` / `search_story_context`（RAG）全部接上同一判定，
     挡下的条目回 `withheld`（只带身份与理由）。这一格的实际形状是"**拿着 id 再问一次**"：
     `search_story` 的回包本来就不带 `object_value`，泄漏的是那条指认本身。
  3. 端到端那条对账（§6 退出第一句）第一次有了**机器证明**而不只是单元级：新判据驱动真管线
     （`submit_message` → harness → provider → `tests/stub_openai_server.py` 的 `requests_seen()`），
     在桩服务**实际收到**的那一格里核 `budget.used_chars == len(model_input)`、选段作为一条来源在清单里、
     视角外的事实在输入里不出现、并且第 2 回合的历史不带第 1 回合读到的那条指认。
- 实测到并已修掉的三个形状（都是端到端判据抓的，单元层当时全绿）：
  1. 中立历史里 `details` 是 `{"kind": "ok"}` 这类别的状态信封，**工具回包在 `content` 那段文本里**；
     我第一版优先读 `details`，于是一格都没读到 → 什么都没挡，而单元判据因为把载荷同时塞进两个字段而全绿。
     现在两个来源都扫（`#_history_payloads_of`），并把单元夹具改成**真实存储形状**。
  2. RAG 条目的 `type` 与 `id` 会带重复前缀（`chapter` + `chapter:chapter_xxx`）、图里还有 `thread:章节` 这类
     **复合 id**：归一（`#_reference`）之前拿它去问判定会直接抛 `scope reference points at a missing record`，
     一次读工具整个 500。不可解析的引用改由 `#_judgeable` 留在原处不参与判定（它们不带正文）。
  3. 本轮在 `backend/agent_tools.py`、`backend/agent_service.py` 中间插入代码，把两份旧 progress 的
     行号引用又顶烂 2 条、把尺子自己的一条自测靶子行顶烂（`agent_service.py:1515/1516`）：
     文档侧改符号锚点（`retry` 在服务里有两处定义，符号锚点不许歧义 → 改指 `#_provider_snapshot`），
     尺子自测改成**从盘上算行号**并保留"紧邻下一行不含这个名字"这个牙口。这正是 OPEN-012 记的那族。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 8 条（`tests/test_agent_history_scope.py` 5、`tests/test_agent_tool_scope.py` +3）逐条先红后绿；
    `pytest -q tests/test_agent_tool_scope.py tests/test_agent_history_scope.py tests/test_agent_context_scope.py` → 14 passed。
  - **全量后端 A/B（按失败名集合）**：接入中途一趟 **26 failed / 1299**（多出的两名都是本轮自己的：两条行号腐烂）；
    修完之后独占一趟 → **24 failed / 1301 passed / 12 skipped（226.67s）**，失败名与 DEV-20260926-012/013 基线**逐名相同**，新增 0 名。
  - `pytest -q tests/test_docs_anchor_check.py` → **44 passed / 12 skipped**；锚点门 2489 格 / OK 350（符号位 157）/
    无从判断 411 / 上游不可核对 1728 / 缺陷 0 / 退出码 0。
  - 浏览器门（独占，不与任何测试同跑）→ **96 passed / 0 failed（3.4m）**。
- 未做 / 风险 / 阻塞：
  - `search_agent_memory` 仍不带范围：记忆不是故事记录（没有 record 身份可问），但**它可能引用过秘密**，
    所以这一格是"知道挡不住"而不是"判过了"。旧历史那一格同类残余是 `history_prose_unbounded`（只报不擦）。
  - 挡历史时宿主会落一条 `history_scope` 事件到 `agent_v2_events`（`agent_store.list_events` 可读），
    但本轮判据只到"送到 provider 的那一份干净"，**事件那一格没有断言** —— 不把它记成已验。
  - `preview_story_context` 工具与 `backend/main.py` 两处入口仍不透传 `viewer_entity_id` / `story_position_id`
    （由本章 `pov_entity_id` 兜住）；K07 的"修订失效/备份恢复"那批也未动。
  - OPEN-012 的范围这轮又涨：两份旧 progress + 一条尺子自测被同一机制打断，共 4 处（本轮已修）。
  - 真实 Provider canary 仍未授权跑；§8-4 那格不变。
- 退出条件逐项结论：
  - §6 退出第二句（禁止信息不由 search / read_file / read_chapter / 旧历史重新进入 POV 生成输入）：
    **四条路径都有端到端或单元判据且绿**，残余是"模型自述文本"与"记忆正文"两格，已按"只报不擦"记名，不判为已覆盖。
  - §6 退出第一句（端到端捕获输入与 manifest 对得上）：**已成立**（真管线 + 桩服务捕获的那一份上核对字节数、来源登记与泄漏）。
  ⇒ **K06 片 3 材料已交付并本机实测通过；K06 阶段仍不判验收完成**（上面两格残余 + 事件账未断言 + 作者待裁的 OPEN-013）。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留。
- 下一步：K07（修订失效、备份恢复与兼容收口）之前，先补两格小账 —— 记忆读路径的范围口径、
  `history_scope` 事件的判据；OPEN-013 等作者裁一句（未标注项目要不要给明示降级路径、预算比例是否按币种重排）。


### DEV-20260926-015 — K06 收口三格小账：记忆按引用判定、旧历史留下事件账、入口透传视角与时点（并修掉笔记里嵌入块的泄漏）

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 处理意见"POV 全入口和历史过滤纳入 K04/K06 的明确验收面，不留到最后补洞"；
  [K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §5.2 第 2/3 步与 §6 K06 退出两句；
  承接 DEV-20260926-013、-014（后者的"下一步"栏点名的就是这里的第 1、2 格）；任务清单 #17。
- 改动范围与原因：
  1. **记忆读路径接上同一判定**（DEV-014 里那一格的口径原本是"知道挡不住"）：新增
     `backend/agent_tool_memory.py#_memory_gate`，按一条记忆的 `source_refs` 指向哪些正典记录来判它能不能给本回合看，
     `search_agent_memory` 与 `get_agent_memory` 共用同一处。引用为空的条目**判不动就明说**：
     计入返回里的 `scope.unjudged_prose`，不许一个空的 `withheld` 被模型或作者读成"这条已按视角核过"。
  2. **`history_scope` 事件补上断言**（DEV-014 明确写了"不把它记成已验"）：判据走公开投影 `timeline()`，
     核四样 —— 存在 `type == "history_scope"` 的事件、`status == "withheld"`、
     `payload.scope.viewer_entity_source == "chapter_pov"`、`payload.actions` 里带 `history_withheld`。
     第一版我按 store 内部字段名 `event_type` 去筛，公开投影里那一格叫 `type` → 过滤恒空、断言在空转：
     "查不到"被写成了"没发生"，这类写法一并改掉。
  3. **入口透传视角与故事时点**（DEV-014 记的"由本章 `pov_entity_id` 兜住"那一格）：
     `backend/agent_tool_schemas.py#PreviewStoryContextArgs` 增 `viewer_entity_id` / `story_position_id`，
     经 `#_context_bundle` 转发到打包层 —— 没绑章节的 preview 也能按某个视角读，
     而历史阶段那条轴没有时点就只能报"无从判"。`backend/main.py` 的两处 `build_context` 调用点
     （`/api/story/context/preview` 与导演动作那处）同样带走这两个参数。
     顺带把"作者点名固定来源**不提升权限**"（§5.2 第 1 步）在 HTTP 面上钉住：pin 住一条视角外的事实，
     POV 档仍挡（清单上 `selected=False`、`omitted_code="scope"`）、作者档仍读到，两档各验一次。
- 实测到并已修掉的两个形状：
  1. **笔记里嵌入的正典块把秘密带了回来**。POV 档下 `fact:<id>` 那一行确实被挡，但同一条事实会以
     `<!-- storyide:fact:<id> -->` 块嵌在一份 `note:` 行里，而 note 行没有 record 身份、第一轮过滤整行都不看它 ——
     闸后的正文从"载体"这一侧原样进入模型输入。修：新增 `backend/vault_notes.py#EMBEDDED_MARKER_RE`（2026-10-02 拆分前在 `backend/utils.py`）
     与 `#_clip_embedded_records`（在 §5.2 第 3 步的同一处判定里按 marker 偏移裁掉被挡的块、保留前文与未挡的块，
     并重算 `excerpt` 与 `content_fingerprint` —— 发出去的是裁过的，指纹就得是裁过的那份；
     整行都是被挡块就连行挡下并写明 `detail`），产物侧报 `embedded_withheld` 与缺口 `scope_embedded_withheld`。
     〔片 39 的更正：这份正则当时定义在 `backend/context_prep.py`，片 39 因为检索通道也要读它，把它提进了 `backend/utils.py` 一份〕
     配套的适配器漏读也修掉：`backend/context_builder.py#_legacy_row` 此前不透传 `embedded_withheld`，
     生产端写了、对外面读不到 ⇒ 作者端看不见"裁了几块"；同一处回包另有 `partial_count`（被额度截断的行数，
     与裁块是两件事，分开计）。
  2. **缺口计数被顶位，`scope_unannotated` 静默消失**。`#_apply_scope` 从三元改成四元返回时，
     我把"不启用 / 非 POV 用途 / 认不出视角人物"那条早退分支留在旧形状上：两种缺口并成一个数、
     `if coverage_gaps:` 恒假 ⇒ 未标注降级那一格不再报出。**不报错、只是少报**，比抛异常危险。
     现在四格各有名分（留下的行、被挡的行、缺标注条数、被裁行数），`scope_unannotated` 与
     `scope_embedded_withheld` 是两条缺口 —— 把"缺标注"和"笔记里嵌着秘密"写成一件事是假的。
     打印核对实测：缺口清单 `['scope_embedded_withheld', 'scope_unannotated', 'story_position_unknown']`，
     同一趟里"血债"不在 `model_input`、"灯标是三月修的"在。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 本轮新增判据 4 条：`tests/test_agent_memory_scope.py`（3 条，含"引用为空的那条要自己说判不动"）与
    `tests/test_story_cognition_api.py::test_the_preview_endpoint_honours_the_view_it_is_asked_for`；
    另在 `tests/test_agent_history_scope.py::test_a_wider_read_lands_in_history_and_the_next_pov_turn_does_not_carry_it`
    里补上事件那一格。四条都先看过红（带被挡引用的记忆仍出正文 / 事件清单里没有 `history_scope` /
    `viewer_filter_applied` 恒 `False` / 被挡事实的嵌入块仍在 `model_input`）后转绿。
  - 受影响 8 份判据合集（memory_scope、history_scope、tool_scope、context_scope、context_prep_fixture、
    context_prep_service、story_cognition_scope、story_cognition_api）→ **58 passed（15.42s）**。
  - **全量后端 A/B + 真实 vault 护栏**（本轮动过 `backend/main.py`，按 AGENTS 口径带 `-p vaultguard`，独占一趟）：
    `PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q -p vaultguard` →
    **24 failed / 1306 passed / 12 skipped（229.64s）**，护栏输出 `[vaultguard] clean: no test touched …\data\.storyide`。
    失败名与 DEV-20260926-012/013/014 的 24 名基线同族同数（bash 安全 / durability / rebuild / skills /
    备份恢复 / 文档工作区 / 删除闸 / Docker 路径 / review），本轮碰过的 8 份判据一条都不在里面。
    为使下一轮 A/B 可机械比对，把这 24 名以 `path::symbol` 钉在此处（锚点门现算，改名或修好都会当场报）：
    ```text
    tests/test_agent_bash_safety.py::test_run_bash_drains_pipes_without_retaining_unbounded_output
    tests/test_agent_bash_safety.py::test_run_bash_executes_the_parsed_argv_without_bash
    tests/test_agent_durability.py::test_bash_cannot_escape_workspace_or_spawn_child_interpreters
    tests/test_agent_memory.py::test_agent_memory_is_included_in_project_backup_and_restored
    tests/test_agent_memory.py::test_short_term_memory_is_agent_level_markdown_with_a_hard_byte_cap
    tests/test_agent_rebuild.py::test_bash_cancellation_terminates_the_child_process
    tests/test_agent_rebuild.py::test_basic_workspace_tools_are_scoped_and_operational
    tests/test_agent_rebuild.py::test_workspace_write_is_atomic_and_patch_checks_expected_hash
    tests/test_agent_skills.py::test_runtime_views_main_and_reference_files_with_workspace_boundaries
    tests/test_backup_restore_gates.py::test_a_backup_taken_before_artifacts_were_counted_still_restores_them
    tests/test_backup_restore_gates.py::test_a_project_backup_carries_no_rows_from_another_project
    tests/test_backup_restore_gates.py::test_a_restored_project_does_not_present_an_interrupted_run_as_still_running
    tests/test_backup_restore_gates.py::test_a_restored_project_sees_only_its_own_data
    tests/test_backup_restore_gates.py::test_a_restored_run_is_not_retried_on_its_own
    tests/test_backup_restore_gates.py::test_the_author_provider_choice_comes_back_from_the_archive
    tests/test_document_workspace.py::test_a_document_saved_by_the_service_shows_the_new_size_in_the_listing
    tests/test_document_workspace.py::test_old_backup_without_the_new_count_keys_still_restores
    tests/test_document_workspace.py::test_scan_then_read_document_by_stable_id
    tests/test_document_workspace.py::test_symlinked_files_are_not_registered
    tests/test_document_workspace.py::test_version_probe_refuses_a_symlink_escape
    tests/test_project_deletion_gates.py::test_a_symlinked_recycle_bin_stops_the_deletion
    tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has
    tests/test_review_api.py::test_review_and_backup_routes_use_the_same_story_project_boundary
    tests/test_review_backup.py::test_stale_audit_and_corrupt_backup_never_publish_partial_state
    ```
  - 浏览器门（独占，不与任何测试同跑）→ **96 passed / 0 failed（3.4m）**（OPEN-010 的负载自检未修，
    所以"独占"仍是我这一读数的条件而不是门的自检）。
  - 记录写完之后重跑锚点门：`.venv/Scripts/python.exe -X utf8 scripts/docs_anchor_check.py` →
    锚点总数 2523：OK 382（符号位 189、定义位 129、注册位 14、调用处 17、行内含名 33）、无从判断 413、
    上游不可核对 1728，**无缺陷行、退出码 0**；`pytest -q tests/test_docs_anchor_check.py` → 44 passed / 12 skipped；
    `git diff --check` 无空白错误（只有 autocrlf 的既有提示）。相对 DEV-014 的 2489 / OK 350（符号位 157），
    本轮新增的 34 格里 32 格落进可核档 —— 上面那 24 行基线名以 `path::symbol` 写法**被门现算**，
    改名或修好都会当场报，不再是抄一段谁也不会再读的清单。
- 未做 / 风险 / 阻塞：
  - **判不动的三格仍是"只报不挡"**：笔记纯散文里没登记为正典记录的秘密（note 行没有 record 身份，
    裁块只覆盖带 marker 的那些）、模型自己复述过的段落（`history_prose_unbounded`）、
    没有可核引用的记忆（`unjudged_prose`）。三格合记为 OPEN-014。
  - `search_agent_memory` 的判定完全依赖 `source_refs`：写记忆时不带引用，这一闸就无从下手。
    "记忆要不要强制可核引用"是产品取舍，本轮不自行加约束。
  - 真实 Provider canary 仍未授权跑；§8-4 那格不变。K07（修订失效、备份恢复、兼容）未动，
    Windows 侧发布/恢复证据仍受 OPEN-004（WinError 5）阻塞，归档侧已实测这一点不与之互相冒充。
  - OPEN-012 本轮无新增受害者：新写的引用全部走 `path#symbol` / `path::symbol`。
- 退出条件逐项结论：
  - §6 退出第一句（端到端实际输入与 manifest 对得上）：**成立**（DEV-014 起有桩服务捕获的证据；
    本轮的裁块 + 重算指纹判据在同一条链上绿，清单与字节仍对得上）。
  - §6 退出第二句（禁止信息不由 search / read_file / read_chapter / 旧历史绕回 POV 生成输入）：
    点名的四路，加本轮补齐的记忆 / 图 / RAG / getter / preview 五路，**都有闸且留痕**；
    残余是上面三格"判不动"，按"只报不挡"记名，不判为已覆盖。
  ⇒ **K06 材料已交付并本机实测通过；K06 阶段验收仍未关闭**（三格残余待作者定口径 + OPEN-013 未裁）。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：进 K07。开工前向作者提一句 OPEN-014 的口径（三格"判不动"是接受为已知限制，还是要给
  载体/记忆/自述文本补身份），以及 OPEN-013 的两句。


### DEV-20260926-016 — K07 片 1：先问"基线 24 红到底为什么红"，量出一处 Windows 恢复根因与两处被它掩盖的真缺陷

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §6 K07（备份恢复与兼容收口）；
  OPEN-004（"Windows 下备份恢复最终目录替换报 WinError 5，新表端到端恢复未获本机证明"）；
  承接 DEV-20260926-015 的"下一步：进 K07"；任务清单 #18。
- 起手方式：不猜。先把 24 条基线红**按病因分堆**（WinError 5 / WinError 1314 / 其他），再逐堆量到底。
  1. **WinError 5 一堆（9 条，全在备份恢复族）**：红在 `backend/story_backup.py#restore_story_backup`
     的发布那一步 `restored_root.replace(target)`。
     我第一版假设"是恢复函数自己那条连接没关"，给它套了 `contextlib.closing` ——
     **复跑同一批判据，9 条一条都没绿**（假设当场被证伪；那次改动已全部撤回，该处净变化为零）。
     改成实测驱动：失败瞬间枚举 `gc.get_objects()` 里的活连接 → 仍有 **3 条**指向暂存库，
     且暂存目录里 `story.sqlite3`、`-shm`、`-wal` 三个文件各自改名报 **WinError 32（文件正在使用）**；
     做一次 `gc.collect()` 之后活连接归 0、改名立刻成功。
     根因因此不在恢复那几行，而在存储层的习惯：`backend/story_state.py#StoryStateStore._connect`
     每次调用新开一条连接，而 sqlite3 的 `with connection:` **只提交、不关闭** —— 句柄要等对象被回收才释放。
     POSIX 允许改名"里面还有打开文件"的目录，Windows 不许，所以同一段代码在 Linux 一直是绿的，
     这 9 条红此前被当成"本机环境问题"记着（OPEN-004），其实是被环境差异掩盖的产品缺陷。
  2. 修法落在根因那一处，不在恢复那几行：新增 `backend/story_state.py#_ClosingConnection`
     （`__exit__` 在提交/回滚之后关掉自己），由 `#_connect` 以 `factory=` 使用。
     244 处 `with …_connect() as connection:` 从此确定性关门；事务那一支拿到的是
     `#_TransactionConnectionProxy`，它的 `__exit__` 不关外层那扇门 —— 这一格我原先只是推理，
     现在由 `tests/test_story_state.py::test_an_inner_connection_does_not_close_the_transaction_it_borrowed` 钉住。
     另有 11 处 `connection = self._connect()` 早就是 try/finally 显式关闭（如 `#backup_to`，那里本就有
     "close before the rename"的教训），不受影响。
     中途也试过"发布前加一次 `gc.collect()`"那一版：判据能过，但把正确性押在"对象恰好没人引用"上，
     已放弃 —— 写在这里是为了让后来人别把回收时机当成设计。
  3. **WinError 1314 一堆（3 条）**：`os.symlink` 报"客户端没有所需的特权" —— 本机没有创建符号链接的特权
     （要开发者模式或管理员）。不改判据、也不改成 skip，按环境阻塞记名。
  4. **"allowlisted executable is not available: printf" 一堆（7 条）**：`run_bash` 的白名单是 POSIX 工具，
     Windows 上没有那些可执行文件。同样是环境阻塞，不当成"已验"。
  5. **同堆里量出来的两处真缺陷**（不是平台假设，先前被 24 这个总数糊在一起看不见）：
     a. 备份带走了别的项目的**字节**：`#_scope_snapshot` 只 DELETE，别的项目的文本留在 free page 里 ——
        实测打包出的 `story.sqlite3` 能原样读到"乙的秘密"。代码注释此前明确写着"只证行不证字节"，
        而判据要的是字节也不许在。补 `VACUUM`（放在 commit 之后：它不许跑在事务里；也必须在清单算
        size/sha 之前），注释改成现在证得起的那句话。
     b. **同一份回包里正文与它自己的版本戳对不上**：`backend/main.py` 的 `include=content` 用
        `read_bytes()` 解原始字节，而 `backend/story_documents.py#content_fingerprint` 的域是
        `read_text()` 归一后的文本。盘上是 CRLF 的笔记（别的编辑器写的，或 `write_text` 在 Windows 落的）
        哈希对不上，前端"盘上没变"这句话就没法核对。改这一处读法与服务层一致（CRLF/CR→LF）。
        新判据 `tests/test_document_workspace.py::test_the_content_the_http_face_hands_out_hashes_to_the_fingerprint_it_returns`
        先红（断言里看得见多出来的 `\r`）后绿；它显式写 CRLF 字节，所以在 Linux 上也咬人 —— 不是只为 Windows 打的补丁。
  6. 另有两条是**测试自己踩的平台假设**（断言的强度一字未减）：
     `tests/test_agent_memory.py` 拿 POSIX 分隔符比本机绝对路径 → 先 `as_posix()` 再比；
     `tests/test_document_workspace.py` 的 `expected_fingerprint` 按原始字节哈希（与产品声明的域不同，
     于是导入被当成外部改动 `conflict`）→ 改按归一后的文本哈希，`status == "imported"` 与 size 两格照旧。
- K07 那一格"新表端到端恢复"第一次在本机成立：新判据
  `tests/test_backup_restore_gates.py::test_a_restored_project_answers_the_position_queries_it_was_backed_up_with`
  走 ZIP → 恢复到新目录 → 用**产品自己的读法**问位置、先后边、因果边、关系阶段、事件、故事线节点
  （不去手扒 SQL：扒得到 SQL 不等于答得回来）。写它时我先按"结束位置含在内"预期，答回 `unknown` ——
  查了原库同一问的答法才确认 `end_position_id` 是**排他**的，错在我的夹具不在恢复；
  判据因此改成"恢复前后必须答得一模一样"，并加一条"夹具当场确实覆盖到某一段"看守，免得相等是空断言。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据逐条先红后绿：连接生命周期那条在临时撤回原实现后报 `DID NOT RAISE ProgrammingError`，
    装回 `factory=_ClosingConnection` 后绿（`pytest -q tests/test_story_state.py` → 15 passed）；
    内容/指纹那条先红后绿；恢复那条绿（同文件 15 passed）。
  - 受影响判据合集（story_state、backup_restore_gates、document_workspace、agent_memory、review_backup、
    review_api、agent_tool_scope、agent_history_scope、context_prep_fixture 九份同跑，23.13s）→
    **175 passed / 2 failed**，那两条同名红就是第 3 点记的符号链接特权环境问题（WinError 1314），不是本轮带出来的。
  - 全量后端 A/B（带真实 vault 护栏，独占一趟）：
    `PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q -p vaultguard` →
    **11 failed / 1323 passed / 12 skipped（241.63s）**，护栏 `[vaultguard] clean: no test touched …\data\.storyide`。
    相对 DEV-20260926-015 钉下的 24 名基线：**新增 0 名、修好 13 名**（9 条 WinError 5 + 备份字节 1 条 +
    内容/指纹 2 条 + 记忆路径 1 条）。剩下的 11 名逐条按病因归类并写在本条第 3/4/7 点：
    ```text
    tests/test_agent_bash_safety.py::test_run_bash_drains_pipes_without_retaining_unbounded_output
    tests/test_agent_bash_safety.py::test_run_bash_executes_the_parsed_argv_without_bash
    tests/test_agent_durability.py::test_bash_cannot_escape_workspace_or_spawn_child_interpreters
    tests/test_agent_rebuild.py::test_bash_cancellation_terminates_the_child_process
    tests/test_agent_rebuild.py::test_basic_workspace_tools_are_scoped_and_operational
    tests/test_agent_rebuild.py::test_workspace_write_is_atomic_and_patch_checks_expected_hash
    tests/test_agent_skills.py::test_runtime_views_main_and_reference_files_with_workspace_boundaries
    tests/test_document_workspace.py::test_symlinked_files_are_not_registered
    tests/test_document_workspace.py::test_version_probe_refuses_a_symlink_escape
    tests/test_project_deletion_gates.py::test_a_symlinked_recycle_bin_stops_the_deletion
    tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has
    ```
    第 11 条不是缺陷也不是环境问题：它说"Dockerfile 复制了 git 里没有的东西"，而那三样
    （`backend/context_prep.py`、`frontend/browser-tests/portOwnership.ts`、
    `frontend/browser-tests/vault-isolation.spec.ts`）正是 K05/K01 新写、作者尚未提交的文件
    （`git status --porcelain` 三条都是 `??`）。提交后即消，别当产品红去追。
  - **浏览器门今天不是 96/0：是 95 passed / 1 failed**，独占两趟红的都是同一格
    （`frontend/browser-tests/perf-budget.spec.ts` 的"1000 个 MD 的树：展开文稿与输入反馈的 P95"那一格，
    红的是它里面 `toContain('aaaa')` 那条内容断言 —— 编辑器里只留下 1~2 个 `a`）。我没有把这句红直接记成"本轮改动带坏的"，而是逐处 A/B（每处都是独占复跑同一格）：
    关掉 `factory=_ClosingConnection` → 仍红，且 `treeLoadMs` 更差（**3205**，对比开着时的 2047/2062）；
    撤掉 `backend/main.py` 的换行归一 → 仍红（`treeLoadMs` 2049）；`VACUUM` 不在这条链上。
    今天动的三处代码**没有一处解释得了这一红**；顺带把 OPEN-015 担心的那半格先量了：
    连接改成用完即关在本机不是负担，反而是**关掉它更慢**。
    红的形状在两趟之间还不一样：一趟 `Received string` 是 `"a# 章节 5…"`（小文档还挂在编辑器上），
    另一趟是 `"aa# 十万字草稿…"`（大文档在，但三十来次按键只落了两个），
    同一格的 `treeLoadMs` 在各趟之间从 1535（DEV-20260926-015 那次绿读数）到 2047/2049/2062/3205/4239 不等。
    也就是说这一格把"页面已经停当"当成了一件用固定一次 rAF 就能等到的事，机器一慢它就量错对象 ——
    这正是 OPEN-010 说的那件事，本轮把它从"数字会飘"升级成"**内容断言会红**"，补记在该条。
    ⇒ 门的其余 95 格绿（含 K06/K07 涉及的文稿面、设定面与本轮动过的正文读取），
    **但本轮不宣称浏览器门全绿**：那一格的绿要等 OPEN-010 的根因修完再判。
  - 记录写完后重跑：锚点门 `scripts/docs_anchor_check.py` → 锚点总数 2544：OK 403
    （符号位 210、定义位 129、注册位 14、调用处 17、行内含名 33）、无从判断 413、上游不可核对 1728，
    **无缺陷行、退出码 0**；`git diff --check` 只有 autocrlf 的既有提示。本条新写的引用一律走
    `path#symbol` / `path::symbol`，perf 那一格改按格子标题与断言字面量指认，不留行号（OPEN-012 那一族的预防）。
- 未做 / 风险 / 阻塞：
  - 符号链接特权与 POSIX 可执行文件两族仍红（10 名）。**挡**的是"这些判据在本机算验过"；
    **不挡** K07 其余条款，也不挡 K08/K09。要让它们变绿需要开发者模式/管理员或一趟 WSL/Linux，
    不在本机换判据、不改 skip 顶替。
  - 连接生命周期动的是存储层最宽的一格（244 处 `with` 从此关连接）。全量 A/B 未见新红，
    方向也已 A/B 过一回（开着关闭 2047/2062 vs 关掉关闭 3205 —— 不关才是负担），
    但 §3.2 的窗口预算与写入密集路径（每调用一次是否触发 WAL 检查点）仍未量，记在 OPEN-015，
    不把它写成"性能无影响"。
  - `VACUUM` 证到的是"别的项目的文本不在这个包里"；它**不**等于"删除的内容在任何地方都消失了"
    （源库、别处副本、WAL 历史各自是各自的处置）。这一格按边界写清，不夸。
  - K07 的"修订失效"那一格未动：`expected_version` 与 `expected_fingerprint` 两套守卫各管哪一条轴，
    要等 OPEN-001/OPEN-003 与 DEC-002 里作者裁的版本语义。
- 退出条件逐项结论：
  - "备份/恢复不丢新表"：成立（新判据端到端，且恢复后由产品读法答回位置/边/阶段/事件/节点）。
  - "备份不带走别的项目"：成立到**字节**这一层（VACUUM 后实测那条反例判据绿）。
  - "恢复出来的运行不装活着"：本轮未改，6 条同名判据在 Windows 上从"因 WinError 5 红"变成真跑真绿。
  ⇒ **K07 片 1 材料已交付并本机实测通过；K07 阶段验收未完成**（修订失效/兼容收口未动，两族环境红按名记着）。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留。
- 下一步：见 DEV-20260926-017 —— 这一条里"浏览器门那一格红"的根因当晚就找到了并修掉了，
  读数与判据的更正走新记录，不改写本条当时的事实。K07 剩下的"修订失效"那一格仍等作者裁
  （OPEN-001/OPEN-003 的版本语义），OPEN-013/014/016 也各等一句。

### DEV-20260926-017 — perf 门那一格的根因不是负载：`visible` 量不到"文档挂好了"，按键打在上一篇文章上

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：OPEN-010（perf 判据不挡负载）与 DEV-20260926-016 里那句"本轮不宣称浏览器门全绿"；
  作者 2026-09-25 口径"**预算一格不放宽、一条不跳过**、修根因而不是加标记"；任务清单 #19。
- 改动范围与原因（只动量具 `frontend/browser-tests/perf-budget.spec.ts`，产品代码零改动）：
  1. **停当条件补上**。那一格原来这样等："点大文档 → 等 textbox `visible`"。而切文档时那个
     textbox **一直是可见的** —— 里面还是上一篇文章也算通过。于是三十多次按键打在没换掉的小文档上，
     红在 `toContain('aaaa')`。现在等的是它真正依赖的那件事：编辑器里已经挂着"十万字草稿"那一篇
     （`toHaveText(new RegExp(bigName))`，20s 上限，超时消息直说"`visible` 量不到'挂好了'"）。
  2. **红的时候要能分清是谁的锅**。断言本身一字未放宽（仍是连着四个 `a`），只是失败消息带上同趟证据：
     按键总数、测量窗口内「keydown→DOM 被改」的标记数、`treeLoadMs`、`expand1000Ms`。
  3. **读数进报告**：`[perf]` 那行 JSON 新增 `measuredPressesPerArm` / `warmPressesPerArm` /
     `bigMutationMarks` / `controlMutationMarks`。这里订正一处我自己差点写错的口径：
     `measureInPage()` 返回的是 `slice(baseline)`，**已经把 6 次热身切掉**，所以标记数对着
     `KEYSTROKES`（30）看，不是 36 —— 我第一版按 36 写进了注释和字段，复跑读数 30/30 才暴露出来。
- 验证命令 / 环境 / 结果（Windows，独占，`STORYIDE_PYTHON=.venv/Scripts/python.exe npm --prefix frontend run test:browser`）：
  - 记录写完后重跑：`scripts/docs_anchor_check.py` → 锚点总数 2544：OK 403、无从判断 413、上游不可核对 1728，
    **无缺陷行、退出码 0**（本条新增 0 格锚点：故意只按"文件 + 格子标题"指认，不留行号）；
    `pytest -q tests/test_docs_anchor_check.py` → 44 passed / 12 skipped；`git diff --check` 无空白错误。
  - 单跑那一格 → **2 passed**；读数 `measuredPressesPerArm:30, bigMutationMarks:30, controlMutationMarks:30`
    —— 挂对文档之后**没有一个按键丢失**，所以这不是"输入丢失"的产品缺陷，而是量具测错了对象。
    同趟 `keyFeedbackP95Ms=8.6`、`openP95Ms=191`、`controlSmallDocP95Ms=0.9`、`budgetVerdict:"judged"`
    （DEV-20260926-012 那次的绿读数是 keyFeedback 8.5 / openP95 212，同一档）。
  - 整套门独占 → **96 passed / 0 failed（3.5m）**，`npm --prefix frontend run typecheck` 无输出（过）。
  - `scripts/docs_anchor_check.py` 与本档案自测在记录写完后重跑（结果见下）。
- 未做 / 风险 / 阻塞：
  - **OPEN-010 只关了一半**：已交付的是"那格为什么红"的根因与修好的读数，以及把按键落地数记进报告；
    **仍未做**的是它另一半诉求 —— 让负载本身成为**判定条件**（比如对照臂或 harness 一帧耗时超阈值时
    把 `budgetVerdict` 写成"未判"而不是照常判定）。我没有顺手改判定语义：那会同时改变"红意味着什么"，
    属于口径变化，等作者点一句再动。
  - `treeLoadMs` 本机读数 2040 仍高于 DEV-20260926-012/015 的 1535 一档；那一格不受预算判据管
    （预算量的是 `openP95` 与 `keyFeedbackP95`），但**树加载本身变慢**这件事本轮没定性，别把它说成"没影响"。
  - 本轮没有再动产品代码，故全量后端 suite 未重跑；DEV-20260926-016 那次读数仍是当前有效基线。
- 退出条件逐项结论：
  - "浏览器门可采信"这一句：在**这一格**上恢复了 —— 96/0 且红的原因被定位并修掉（不是靠重跑碰运气转绿）。
  - "perf 门挡负载"这一句：**未成立**（上面第 1 条），OPEN-010 保持未闭，边界按"半"写清。
  ⇒ **量具修复材料已交付并本机实测通过；OPEN-010 未关闭**。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留。
- 下一步：回 K07 —— 要么按作者裁的口径动"修订失效"那一格，要么先把 OPEN-010 的判定语义那一半裁下来
  （要不要"负载过高就记未判"，还是继续让红照旧出现）；两条都比"再跑一遍门看运气"值钱。

### DEV-20260926-018 — K07 片 2：检索那份派生物此前一格判据都没有，一量就量出两件事

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §6 K07 退出第一句
  （"先测正文编辑/外部编辑、章节重排……"）与退出条款"修改相关材料后缓存不可误命中；未改材料不全库重算；
  失败有可诊断状态"；承接 DEV-20260926-016 的"下一步"；任务清单 #20。
- 起手就是量，不预设"这块应该已经对了"：`grep -rn "ensure_rag_index\|updated_chunks" tests/` 在动手前是**空的** ——
  检索索引的失效面在整个 `tests/` 里从没被断过。新写 `tests/test_story_rag_invalidation.py` 5 条：
  ① 改掉的句子不再被当现行材料、旧稿的内容指纹不许还挂在结果上；
  ② 只改一篇时 `updated_chunks` 要停在那一篇的块数上（不许全库重算）；
  ③ 外部删除之后这篇不许被答出来、它的块要从表里消失、**并且挡下要留痕**；
  ④ provider 换了是唯一该全库重算的那一格（本轮不真连远端，改成把表里 provider 改成别家，量的就是那一处比较）；
  ⑤ 外面改的文件（不走 API、不触发 `on_note_saved`）要在同一次检索里跟上。
- 实测到的两个形状（一真一开）：
  1. **图那一臂会把已经不存在的稿子当可用材料答回来**（判据 ③ 当场红）。形状：文件删了、
     `story_rag_chunks` 的行也确实被清掉了（实测 `chunk_count` 4→3、表里只剩 0002 的三块），
     但结果里还有 `note:章节/0001.md` —— `snippet` 与 `content_fingerprint` 都是**空的**、分数照样排进来。
     来源是 `backend/story_rag.py#_graph_retrieval`：图从 DB 的引用/反向链接建，篇目不在盘上也还是节点。
     修法落在那一处的唯一漏斗 `add_note`：路径对应的文件不是现行普通文件就不算"可用材料"，
     并把挡下的条数与路径报进 `trace.graph.dangling_reference_count` / `dangling_paths`（前 20 条）——
     **不静默少答一篇**，因为 §4.3 要的是 unknown ≠ known absent；也不去删图数据：引用本身是历史事实。
  2. **dense 那一臂没有相似度下限**（判据 ① 一开始红的真正原因，与失效无关）。实测：把 0001 改成与
     "灯塔"一字不重合之后，`trace.dense.result_count` 仍是 2、合成分 0.55 ——
     `_cosine` 对不相关向量给 0，而 `_dense_search` 把分数算成 `(相似度 + 1) / 2`，
     于是**零重叠的底分就是 0.5**，任何查询都会带出接近 `limit` 篇。
     这一格是检索精度而不是修订失效，**本轮没有顺手改**：阈值怎么定会影响"模型看到什么"与远端嵌入的语义，
     属产品取舍 ⇒ 新记 OPEN-017 等作者裁一句。判据 ① 因此改成断它能站住的那件事
     （被改掉的正文与被改掉的指纹不许再出现），并在测试里把"这篇仍可能出现、为什么"写清 —— 不偷偷换判据对象。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 5 条先看见过红：①③ 红（③ 是 `assert '章节/0001.md' not in {…}` 带着空 snippet 的结果原样报出来；
    ① 的红最后定位到 OPEN-017 那格），②④⑤ 一开始就绿（现状确实做到了增量与外部编辑跟上 —— 这句现在有据）。
  - 修完之后：`pytest -q tests/test_story_rag_invalidation.py tests/test_ai_jobs_rag.py` → **18 passed**。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1328 passed / 12 skipped（227.83s）**，
    失败名与 DEV-20260926-016 钉下的 11 名**逐条相同**（新增 0、修好 0 —— 本轮动的不是那两族），
    passed 多的 5 条正是这批新判据；护栏 `[vaultguard] clean: no test touched …\data\.storyide`。
  - 记录写完后重跑：`scripts/docs_anchor_check.py` → 锚点总数 2547：OK 406（符号位 213）、无从判断 413、
    上游不可核对 1728，**无缺陷行、退出码 0**；`pytest -q tests/test_docs_anchor_check.py` → 44 passed / 12 skipped。
- 未做 / 风险 / 阻塞：
  - **本轮自己的两次过程错**（记下来免得重复）：往 `docs/DEVELOPMENT.md` 的两张表插新行时，
    我拿"上一行的开头"当 Edit 锚点做替换，结果把**被当作锚点那一行的开头吃掉了**（OPEN-014 那一行、
    当前状态表里 K07 片 1 那一行各一次），新行与原行粘成一行。两次都靠"数列数 + 读回原文"当场查出并补齐，
    没有留下坏行。正确做法是**只在新行末尾插入**（锚点用前一行独有的结尾文本），而不是替换前一行的开头。
  - **OPEN-017（dense 无下限）**等作者裁：底分 0.5 要不要按 provider 分别设阈（本地词袋型嵌入零重叠就是无信号，
    远端语义向量零重叠也可能余弦 > 0），还是先只做"零重叠不返回"。本轮不改。
  - `trace.graph.dangling_paths` 上限 20 条：真出问题时先报前 20，不假装是全量。
  - §6 K07 那句还点了"章节重排""取消和迟到重算结果"两格，本轮**没测到**：重排对打包邻近性的影响、
    以及一次被取消的重算不许把旧素材写成"已刷新"。这两格要单独立一片，不从这一条推定。
  - 浏览器门本轮未重跑：改的是后端检索的一处过滤与 trace 字段，不接前端渲染路径；
    DEV-20260926-017 之后的 96/0 仍是当前有效读数，这一句按"没重跑"记而不是"应该没影响"。
- 退出条件逐项结论：
  - "修改相关材料后缓存不可误命中"：**检索这一路成立**（外部编辑/删除都不再答旧稿，且失效可核）。
  - "未改材料不全库重算"：**成立**（判据 ② 实测 `updated_chunks` 只算改动那篇，`chunk_count` 不变）。
  - "失败有可诊断状态"：**部分成立**（dense 不可用、图不可用、挡下的悬空引用三处各有状态与 detail；
    OPEN-017 那格是"成功但没信号"，属另一类，未修）。
  - "恢复后新旧身份与关系一致，无跨项目污染"：见 DEV-20260926-016（已成立）。
  ⇒ **K07 片 2 材料已交付并本机实测通过；K07 阶段验收未完成**（重排/取消迟到重算两格未测 + 版本语义待裁）。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：K07 剩下的两格按顺序量 —— 先"章节重排"（重排后打包邻近性与图都要跟上），
  再"取消与迟到重算"（一次中断的重算不许把旧素材标成已刷新）；OPEN-017 与 OPEN-013/014/016 各等作者一句。

### DEV-20260926-019 — K07 片 3：章节重排之后"前文"漂成空集，因为库里有两套"谁在谁前面"

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §6 K07 退出第一句里
  的"章节重排"；承接 DEV-20260926-018 的"下一步"；任务清单 #21。
- 起手仍是先量：`chapters` 表**没有任何顺序列**（`id/project_id/note_path/title/status/pov_entity_id/…/created_at/updated_at`，
  见 `backend/story_state.py` 的建表段），而 `#StoryStateStore.list_chapters` 排的是 `ORDER BY updated_at, id`；
  打包层 `backend/context_builder.py` 取"当前章节之前的正文"用的正是这个列表的**位置**（`chapter_list[:current_index]`）。
  同一件事在库里另有第二处口径：`backend/story_narrative.py` 的投递交付自己按 `note_path` 的自然序排了一遍。
  ⇒ 于是"这一篇在第几章"（稿件顺序）与"最后动过哪一篇"（改动时间）共用一个读法，
  而送给模型的那一个恰好是后者。
- 实测到的形状（新判据 `tests/test_chapter_sequence.py::test_reordering_chapters_moves_what_counts_as_the_previous_one`）：
  三章 0001/0002/0003，当前 0002；把第一章挪到最后（改名 + `#StoryStateStore.update_chapter_note_path`，
  这条 API 的存在理由正是审计 F04）再把原第三章挪到 0001 —— 重排后"之前各章正文"这一通道端出来的是
  **空集**（`set()`），而稿件顺序说应该是原第三章那一篇。前文不是排错了序，是**整段消失**。
  基线那条判据（不重排时前文 = 第一章）当场是绿的：本夹具里 `updated_at` 与 `note_path` 恰好同序，
  这正是这个洞能长期活着的原因。
- 修法（一处新读法 + 两处改用它）：
  1. 新增 `backend/story_state.py#StoryStateStore.chapter_sequence`：按 `note_path` 的**自然序**
     （`#_note_path_key`：数字段按数值比，`0010` 排在 `0002` 之后而不是之前），
     与"最后动过哪一篇"无关。`list_chapters()` 不动 —— 它回答的是另一个问题。
  2. `backend/context_builder.py` 的前文通道改走 `chapter_sequence()`。
  3. `backend/story_narrative.py#_ordered_delivery_chapters` 收敛到同一处读法，
     并删掉它自己那份 `_natural_key`（两处口径迟早分叉，分叉的方向是"投递交付的顺序"与"送给模型的前文顺序"不是一个）。
- 判据（5 条，`tests/test_chapter_sequence.py`）：前文跟随稿件顺序 / 重排后前文挪对（这条是本片的红→绿）/
  `chapter_sequence` 不随"回头改第一章"漂 / 自然序两档参数化（0002·0010·0100）。
  其中"稳定性"那条里我原本还断了一句 `list_chapters()[0] == 第一章`（以为 `updated_at` 是"最新在前"），
  **一跑就红：它是升序**。我把那句去掉而不是去把实现改成符合我的直觉 —— 判据里写进内部排序方向，
  只会让判据跟着实现漂；改成断"两个读法给出不同顺序"这件真正需要成立的事。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `pytest -q tests/test_chapter_sequence.py` → **5 passed**（重排那条先红：`assert set() == {'章节/0001.md'}`）。
  - 相关合集（`tests/test_chapter_sequence.py tests/test_narrative_director.py tests/test_context_prep_service.py
    tests/test_story_api.py tests/test_agent_audit_remediation.py tests/test_agent_capability_integration.py
    tests/test_agent_rebuild.py`，17.44s）→ **105 passed / 3 failed**，那 3 条同名红是 DEV-20260926-016
    第 4 点记的 POSIX 白名单可执行文件那一族（`test_agent_rebuild.py` 的 workspace/bash 三条），与本片无关。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1333 passed / 12 skipped（227.64s）**：
    失败名与 DEV-20260926-018 的 11 名**逐条相同**（新增 0），passed 多的 5 条正是这批新判据；
    护栏 `[vaultguard] clean: no test touched …\data\.storyide`。
  - 记录写完后重跑：`scripts/docs_anchor_check.py` → 锚点总数 2552：OK 411（符号位 218、定义位 129、
    注册位 14、调用处 17、行内含名 33）、无从判断 413、上游不可核对 1728，**无缺陷行、退出码 0**；
    `pytest -q tests/test_docs_anchor_check.py` → 44 passed / 12 skipped；`git diff --check` 无空白错误。
    本条新写的引用全部走 `path#symbol`（`#StoryStateStore.chapter_sequence`、`#_note_path_key`、
    `#_ordered_delivery_chapters`、`#StoryStateStore.update_chapter_note_path`、`#list_positions`），
    门的读数一格没写进代码引用。
- 未做 / 风险 / 阻塞：
  - **OPEN-018（新）**：`note_path` 的自然序现在是"稿件顺序"的唯一 owner，但 K03 已经引入了
    `story_positions.ordinal`（故事发生轴）。"谁在谁之前"到底以**文件命名**为准还是以**故事位置**为准，
    是 §4.3 三条轴上的产品取舍：本轮按"载体顺序"实现（与投递/树/审计 F04 那条链现状一致），
    并在 `chapter_sequence` 的文档串里写清它管的是稿件顺序、不管故事发生顺序。要不要让位置轴优先，等作者裁。
  - §6 K07 那句里的"取消和迟到重算结果"这一格**仍未测**（下一片）。
  - 其余 `list_chapters()` 的调用点（`agent_tools` 3 处、`document_service` 2 处、`story_knowledge` 2 处、
    `story_documents`/`story_review`/`story_semantics` 各 1 处）本轮**逐个看过但没有全改**：
    其中"给一个 note 找它属于哪一章""按 id 解析章节"这类不问顺序，改之无益；
    `story_knowledge` 那两处是按 title 去重/映射，也不问顺序。**没有**为它们写判据 —— 这句按"读码判断"记，不写成"已验证"。
- 退出条件逐项结论：
  - §6 K07 第一句的"章节重排"：成立（重排后前文跟着稿件顺序，且有判据；此前它是整段消失）。
  - "取消与迟到重算"：未测 ⇒ K07 阶段验收未完成。
  ⇒ **K07 片 3 材料已交付并本机实测通过；K07 阶段验收未完成**。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：K07 片 4 —— "取消与迟到重算"那一格先量现状（RAG 重建与认知/事件投影在被中断时会不会把旧素材标成已刷新）。

### DEV-20260926-020 — K07 片 4：迟到的结算把作者那次"取消"盖掉了，账变成 `canceled → succeeded`

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：[K 计划](superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §6 K07 第一句最后的
  "另测取消和迟到重算结果"与退出条款"失败有可诊断状态"；承接 DEV-20260926-019 的"下一步"；任务清单 #22。
- 读出来的形状（不是猜的）：`backend/story_jobs.py#DurableJobService.finish` 先
  `SELECT … WHERE id=? AND project_id=? AND status='running' AND lease_token=?` 看过一眼，
  再 `UPDATE … WHERE id=? AND project_id=?` 落笔 —— **落笔那一句没重复它自己刚检查过的两个条件**。
  `#claim` 是同一个形状（UPDATE 带了 `status='queued'`，但不看 rowcount，抢到 0 行也照样把租约发出去）。
- 实测到的（新判据 `tests/test_job_late_result.py`，用一个连接代理把"另一头的那次变更"精确插到
  SELECT 与 UPDATE 之间；插的语句与产品自己 `cancel`/`claim` 落笔的一字不差，不靠真并发时序）：
  1. 作者在 worker 结算的同一瞬间点了取消 → `finish` **照样返回 `succeeded` 并把迟到结果写进行里**，
     事件流读成 `queued → running → canceled → succeeded`：行与账各说一套。
     判据当时红在 `DID NOT RAISE JobError`，且我用 `holder["fired"]` 核过"拦截确实触发了"
     —— 没有这一条，红/绿都可能是空转（这是我自己写的判据里最容易骗自己的一格）。
  2. 另一个 worker 在同一条 job 上抢到了领取 → 我方仍拿到一把**注定失效的租约**并被当成领取成功，
     worker 会据此去跑一整段模型请求。判据当时红在同一条 `DID NOT RAISE`。
  3. 反方向那一格今天是**绿的**：`ensure_rag_index` 中途炸（嵌入在半路抛异常）之后，
     `story_rag_chunks` 的行与内容哈希与炸之前**逐条相同** —— 没有"半新半旧还标着已刷新"。
     这条我留着：它不是本轮修出来的，是本轮第一次有据可说它成立。
- 修法：三处读-改-写都让**落笔重复检查**，并把"改到 0 行"当成拒而不是当成成功。
  1. `#finish` 的 UPDATE 带上 `AND status='running' AND lease_token=?`，`rowcount == 0` → `JobError("lease_invalid")`
     （异常在 `with connection:` 里抛出会回滚整段，不会留下半个终态，也不追加那条自相矛盾的事件）。
  2. `#claim` 的 guarded UPDATE 之后 `rowcount == 0` → `JobError("already_claimed")`，不发死租约。
  3. `#cancel` 反方向同修：`AND status IN ('queued','running')`，抢到 0 行就**直接回读返回**，
     不把刚结算成的 `succeeded` 改回 `canceled`（账要往前长，不许回头改终态）。
- 自己踩到的一次判据错（记下来）：第一条判据我先按数据库列名断 `fresh["result_json"]`，
  一跑是 `KeyError` —— 服务对外给的是解析过的 `result`。改成按公开形状断，没去动 `_row()` 迁就我的写法。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `pytest -q tests/test_job_late_result.py` → **3 passed**（前两条先红：各一次 `DID NOT RAISE JobError`）。
  - 相关合集（`tests/test_ai_jobs_rag.py tests/test_agent_durability.py` 同跑）→ **42 passed / 1 failed**，
    那条红是 DEV-20260926-016 第 4 点记的 POSIX 白名单基线红（`test_agent_durability.py` 的 bash 逃逸那条）。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1336 passed / 12 skipped（274.61s）**：
    失败名与 DEV-20260926-018/019 的 11 名**逐条相同**（新增 0 名），passed 多的 3 条即本批判据；
    护栏 `[vaultguard] clean: no test touched …\data\.storyide`。
  - 记录写完后重跑：锚点门 → 锚点总数 2553：OK 412（符号位 219、定义位 129、注册位 14、调用处 17、行内含名 33）、
    无从判断 413、上游不可核对 1728，**无缺陷行、退出码 0**；`pytest -q tests/test_docs_anchor_check.py`
    与 `git diff --check` 见本条末尾复核。
- 未做 / 风险 / 阻塞：
  - 判据用的是**受控插桩**（把并发对手要写的那一句提前写进去），不是真起两个线程：
    它测的是"落笔会不会重复它的检查"，这一点与线程时序无关；但**真实多进程 worker 同时抢单**
    这一格仍未跑过（`StoryJobWorker` 起多 worker 的并发领取），不把两者混着说成"并发已验证"。
  - `heartbeat` 与 `retry` 本轮读码看过、未写判据（心跳本来就带 lease_token 条件、重试要幂等键），
    按"读码判断"记，不写成已验。
  - OPEN-017（dense 无相似度下限）与 OPEN-018（顺序以命名还是以故事位置为准）仍未裁；
    真实 Provider canary 未授权跑，§8-4 那格不变。
- 退出条件逐项结论（§6 K07 的四条退出句子现在各有判据）：
  - "修改相关材料后缓存不可误命中"：成立（DEV-20260926-018 检索三格 + 本条的悬空引用与迟到结算）。
  - "未改材料不全库重算"：成立（DEV-20260926-018 判据②）。
  - "恢复后新旧身份与关系一致，无跨项目污染"：成立（DEV-20260926-016）。
  - "失败有可诊断状态"：**部分成立** —— 中断的重建不留半刷新、被抢的结算/领取/取消各自拒并有事件账；
    仍不成立的是 OPEN-017 那种"成功但没信号"，以及上面写的"真多进程并发未跑"。
  ⇒ **K07 片 4 材料已交付并本机实测通过；K07 阶段验收仍未关闭**：差的是等作者裁的
  OPEN-001/003（版本与兼容语义，正是 K07 正文里"修复 K02–K06 遗留兼容适配"那一格的前提）与
  OPEN-017/018，以及真并发那一格。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：要么等作者裁 OPEN-001/003 再收 K07 的兼容那一格，要么先补"真多进程 worker 并发领取"那一格判据
  （不依赖插桩，起两个 `StoryJobWorker`）；K08 的界面收敛在 K07 未收口前不并行开。

### DEV-20260926-021 — K07 片 4 补格：真起线程抢单，实测修之前"6 条 job 被 8 个 worker 领成 3 条"

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：本档案里 DEV-20260926-020 的"未做/风险"第一条（**那句写的是"真并发那一格还没跑"，
  本条把它补上，不改写那条当时的事实**）；§6 K07 "另测取消和迟到重算结果"；任务清单 #22 的续格。
- 改动范围与原因：**只补判据，产品代码零改动**（守卫是 DEV-020 那一轮装的）。
  新判据 `tests/test_job_late_result.py::test_real_threads_contending_for_jobs_never_both_own_the_same_one`：
  6 条 queued job，**4 轮 × 8 条线程**，每条线程自己 `StoryStateStore` + 自己的连接（连接不共用才算真并发），
  `threading.Barrier` 同时放行，各自 `claim()`。要求三件事：
  成功的领取集合**互不重叠**；每条成功领取的租约**只能结算一次**（第二次必须 `lease_invalid`）；
  被拒的那次结算**不许已经把结果写进去**（拒要拒彻底）。
- 反向抽查（这条判据到底有没有牙 —— 按 DEV-20260926-013 起我自己定下的规矩：新判据要能说出什么输入会让它红）：
  临时把 `#claim` 的 `rowcount == 0 → JobError("already_claimed")` 那两行撤掉，同一判据连跑三趟，
  **三趟全红**，第一趟的读数是：8 条线程只领到 **3 个不同的 job id**（同一条 job 被 4 条线程各自"领到"一次，
  即修之前一条稿子可以被四个 worker 各跑一遍模型请求）。装回守卫后 4 passed。
  这一格的重要程度因此比 DEV-020 记的更高：**不是"账会不好看"，是同一份工作会被重复做 N 遍**
  （花钱、且副作用重复）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 撤守卫：`pytest -q tests/test_job_late_result.py -k real_threads` ×3 → 3 趟全 failed；
    装回守卫：同文件 → **4 passed**。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1337 passed / 12 skipped（283.81s）**，
    失败名与 DEV-20260926-020 的 11 名**逐条相同**（新增 0），passed 多的 1 条即本条判据；
    护栏 `[vaultguard] clean: no test touched …\data\.storyide`。
- 未做 / 风险 / 阻塞：
  - 判据是**线程**级并发（同进程 8 条线程、各自连接），不是 8 个独立进程。
    SQLite 的写串行化在两种形态下是同一道锁，但"多进程 + 文件锁跨进程可见"这一格仍未单独特测，
    这句按边界写清，不说成"多进程已验证"。
  - `heartbeat`/`retry` 仍只有读码判断，没写判据（同 DEV-020 那条）。
- 退出条件逐项结论：
  - K07 第一句的"取消和迟到重算"：**现在既有插桩判据也有真并发判据**，且后者做过反向抽查；
    DEV-020 写的"真实多进程 worker 并发领取未跑"这一条**由本条部分补上**（线程级），
    进程级那一格仍按未做记名。
  ⇒ **K07 片 4 的补格材料已交付并本机实测通过；K07 阶段验收仍未关闭**（等作者裁 OPEN-001/003/017/018 + 进程级并发那一格）。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：同一批里可以顺手把进程级那一格也补上（`subprocess` 起两个 worker 进程抢单），
  再之后就只剩等你裁的那四句 —— K07 的兼容那一格（`expected_version` / `expected_fingerprint` 各归哪条轴）
  没有你那句我不动。

### DEV-20260926-022 — K07 片 4 再补一格：进程级判据写出来了，但它的反向抽查是绿的（ negative 结果照实记）

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：DEV-20260926-021 的"下一步"（进程级并发那一格）；§6 K07 "另测取消和迟到重算结果"。
- 改动范围与原因：**判据与测试辅助，产品代码零改动**。
  新增子进程 worker `tests/claim_jobs_child.py`（领 → 打印 `claimed` → 干活 → 结算，只走 stdio 报结果），
  判据 `tests/test_job_late_result.py::test_two_real_processes_contending_never_both_own_the_same_job`
  经仓库唯一入口 `tests/child_process.py#popen_python_child` 起 4 个真进程、
  共用一道"门文件"对齐起跑（跨进程没有 `threading.Barrier`），断三件事：
  同一条 job 不许被两个进程各领走、不许被结算两次、`claimed` 与 `settled` 必须一一对上且行里状态与结果相符。
- **量到的 negative 结果（这条记录的正文）**：把 `backend/story_jobs.py#claim` 的
  `rowcount == 0 → JobError("already_claimed")` 守卫撤掉，24 条 job × 4 进程连跑，
  **这条进程级判据仍然绿** —— 跨进程要撞进 `SELECT`→`UPDATE` 那个亚毫秒窗口，
  在本机这个量级下撞不出来；而**同一份判据的线程版是 3/3 红**（DEV-20260926-021 的反向抽查）。
  ⇒ 结论按实说：**"进程级双领"这一格仍未证**，不是"已验证"；这一条判据真正的价值是它确实能断的那部分
  （跨进程不重复结算、账实相符），我在它的文档串里直接写明"撤守卫后反向抽查是绿的，
  别把它当进程级已验证"，也不去把断言改松或改成睡得更久来凑一个红。
  要真证进程级双领，得能在两条语句之间停住 —— 那正是插桩版（本文件第一条判据）在做的事。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 撤守卫：`pytest -q tests/test_job_late_result.py -k real_processes` → **1 passed（无牙，已记名）**；
  - 装回守卫：`pytest -q tests/test_job_late_result.py` → **5 passed**（插桩 2 条 + 中断重建 1 条 + 线程 1 条 + 进程 1 条）；
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1338 passed / 12 skipped（262.03s）**，
    失败名与 DEV-20260926-020/021 的 11 名**逐条相同**（新增 0），passed 多的 1 条即本条判据；
    护栏 `[vaultguard] clean`。中途我自己写坏过一次子进程入参（`main(*args)` 把轮数当字符串传下去，
    `TypeError: 'str' object cannot be interpreted as an integer`）和一次断言（要求"必须有 claim_refused"，
    而抢不到的一方看到的是队列空、返回 `None` —— 那是我的判据在要求一个不该有的形状），两处都改判据侧。
- 未做 / 风险 / 阻塞：
  - **进程级双领未证**（上面正文）。这一格**挡**的是"跨进程领取竞态已验证"这句话；
    **不挡** K07 收口（同一条缺陷已由插桩 + 线程两格证明并修好，守卫在位）。
  - 新加的 `tests/claim_jobs_child.py` 是测试辅助件，`scripts/p02_mutation_proof.py` 的锚点不涉及它；
    真实 Provider canary 仍未授权跑。
- 退出条件逐项结论：§6 K07 "取消和迟到重算"这一句现在有插桩、线程、进程三层判据，其中**线程层有牙（3/3 红→绿）、
  进程层无牙（照实记）**；K07 阶段验收仍未关闭（等作者裁 OPEN-001/003/017/018）。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：只剩等你裁的那四句（版本与兼容语义 OPEN-001/003、dense 阈值 017、顺序归轴 018、
  以及"负载要不要成为 perf 门的判定条件"OPEN-010 另一半）；裁之前 K08 不开，也不把 K07 判成验收完成。

### DEV-20260926-023 — K02 欠的"逐一核实"：CAS 入口全量过一遍，量出两处空守卫，还量到 `revision_id` 根本不前进

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 2 条处理意见里那句"**其他更新入口要逐一核实，不能类推**"
  （K01 盘点 §8 第 2 条；本轮任务 #23 回查 K01 空白时发现这一格仍未做）；
  以及 §6 K02 的真 CAS 那一格。审计的**读法**由我另派了一次独立复核，但三处结论我逐条读全函数体自己核过。
- 逐条核过的 CAS 入口（18 处带 `expected_*` 的写入口 + `story_jobs` 三处）：
  15 处是 `GUARDED+ROWCOUNT`（SQL 里带守卫且看影响行数）；`story_jobs` 那三处是本轮早些时候修的；
  **两处是空守卫**，形状和 `story_jobs` 那个一模一样（读后预检，落笔不带条件）：
  - `backend/story_record_markdown.py#_persist_story_record_source`：关系 / 事实 / 故事线三支都传了预期版本，
    **只有 entity 那一支 `update_entity(record_id, metadata=metadata)` 不传** —— 而 `metadata` 是整列 JSON 覆写。
    实测（判据 ①，先红）：作者同时写的 `{"作者的键": "作者的值"}` 被一次设定文档同步**整列抹掉**。
  - `backend/story_record_markdown.py#_delete_story_record_impl`：摘 `entity_ids` 那一支同样不传，
    `entity_ids` 也是整列覆写。实测（判据 ②，先红）：删实体时**作者刚加进这条线的成员跟着消失了**（`[]`）。
- 修的过程中量到一件更要紧的事（判据 ③ 把它钉住）：**`threads.revision_id` 由调用方自填，服务端写一次不会让它前进**。
  所以我第一版给 `update_thread` 加的 `expected_revision_id` 守卫**形同不存在** —— 判据仍然红，
  因为旧快照带的版本戳与库里那一行仍然相等。这正是 §8 第 2 条待裁空白的**实测后果**：
  在"版本列要不要服务端生成"裁下来之前，唯一真能挡住丢更新的令牌是服务端每次写入都置新的 `updated_at`。
- 改动范围：
  1. `backend/story_state.py#update_thread` 增 `expected_updated_at`（预检 + SQL 里
     `AND (? IS NULL OR updated_at = ?)`，行数检查原有）；**不动** `revision_id` 的语义（那是待裁空白）。
  2. `#_persist_story_record_source` entity 那一支带上 `expected_updated_at`，撞车时**基于新读到的行重算**再写一次
     （要落的只是一个键，重算即幂等），两次都撞才把冲突报出去；
     `#_delete_story_record_impl` 的摘成员同样处理（重算成员表，别人已摘掉就跳过，不再写一次）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 三条新判据先红后绿：红读数是 `作者的值` 变成 `None` 与成员表变 `[]`（两处都是整列覆写的形状）；
    `pytest -q tests/test_story_knowledge_cas.py` → **8 passed**（原有 5 条 + 新 3 条），
    `tests/test_story_knowledge.py` 同跑 16 passed 无回归。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1341 passed / 12 skipped（268.49s）**，
    失败名与 DEV-20260926-022 的 11 名**逐条相同**（新增 0），passed 多的 3 条即本条判据；护栏 `[vaultguard] clean`。
  - 记录写完后重跑：`scripts/docs_anchor_check.py` → 锚点总数 2561：OK 420（符号位 219+）、无从判断 413、上游不可核对 1728，**无缺陷行、退出码 0**；`pytest -q tests/test_docs_anchor_check.py` → 44 passed / 12 skipped；`git diff --check` 无空白错误。
- 未做 / 风险 / 阻塞：
  - **`apply_draft` 那一处仍没修**：独立复核把它报成 `PRECHECK ONLY (race)`（`backend/story_narrative.py#apply_draft` 三条
    `UPDATE draft_candidates` 不带 `AND status='staged'`、不看行数）。我读了全函数确认形状属实，
    但**没能写出有牙的判据**：单线程下第二次的预检就会拒（`already resolved`），
    要让"输家把赢家的 `applied` 改写成 `stale`"必须真同时交错 —— 线程版能否撞中还没量（本轮未做）。
    这条按**已定位、未修、未证**记名，不当"已核实通过"。
  - `story_knowledge.py` 的 `_find_entity_for_rule` 回落 `kind + name` 那一支仍受
    `UNIQUE(project_id, kind, name)` 影响（§8 第 1 条待裁），本轮没动。
  - 其余 15 处 `GUARDED+ROWCOUNT` 是**读全函数体**得到的结论，不是 grep 推断；
    但"守卫用的是什么令牌"这一层我这轮只逐处看了 entity/thread/fact 三支，
    其余支若有同类"版本戳不前进"的问题，需要像本条这样用并发判据才量得出来 —— 未做。
- 退出条件逐项结论：作者第 2 条处理意见的"逐一核实"这一格**第一次做完全量**（18 处 + `story_jobs` 三处），
  并据此修掉两处空守卫；K02 的"真 CAS"因此从"三条 UPDATE 有守卫"扩到"全量入口过一遍 + 一处实测语义缺陷有据"。
  K01 §8 第 2 条**仍不闭合**：它要的是版本语义的裁定，本轮只把裁定之前的部分做完，并给裁定补了实测后果。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：把 `apply_draft` 那处补成有牙的判据（或量明"进程/线程都撞不到"再决定），
  并把 K01 §8 三格空白按现有证据逐条判"已闭合 / 仍等你裁"写回当前状态表。

### DEV-20260926-025 — 把 DEV-023 记成"未修未证"的那格补上：`apply_draft` 的终态不许被输家回写

- 日期 / 实施者：2026-09-26，Qoder。
- 编号更正（规则 3）：本条写入时与 Codex 的并发记录**撞了同一个 `-024`**（我按重读到的尾部编号，
  但对方在我落笔前后占了同一个号）。按"不改写他人记录"的原则，**改的是我自己这一条 → `-025`**，
  因此本条在文件中的位置排在 `-024` 之上，属并发写入留下的顺序倒置，不是时间倒序。
- 依据 / 决策 ID：DEV-20260926-023 的"未做"第一条（同一形状，当时只定位、没判据也没修）；
  作者 2026-09-25 第 2 条处理意见"条件更新要在 SQL 里带守卫并检查影响行数"；任务清单 #24。
  **本条不是改写 DEV-023 当时的事实，是把它空着的那格补上。**
- 为什么此前没判据：单线程下第二次 `apply_draft` 会被开头的预检挡掉（`already resolved`），
  撞不到窗口；DEV-022 那次的进程级线程法也证不到这类"读后落笔"的形状。
  这次沿用 `tests/test_story_knowledge_cas.py` 早就定下的口径 —— **patch 预检那一读**演出
  "我手上这份是赢家提交之前的 `staged` 快照"，窗口就是确定性的，不靠线程运气。
- 实测到的形状（新判据 `tests/test_draft_apply_race.py` 两条，先红）：
  ① 输家在适配器里撞到章版本冲突后，把赢家刚写的 `applied` 改回 `stale`
  （红读数 `assert 'stale' == 'applied'`），而 `applied_revision_id` 还留着赢家的 ——
  行与字段自相矛盾；② 走"章版本已变"那一支同样会回写。
- 修法：`backend/story_narrative.py#_mark_candidate_stale` 与 `#_mark_candidate_applied`
  两条落笔都带上 `AND status = 'staged'` 并检查影响行数，改到 0 行就报
  `draft candidate is already resolved`。
  过程中我自己纠了一次形状：先写了一个用 f-string 拼列名的 `_resolve_candidate`，
  那是"聪明但难读"的东西，改成两个各带一条显式 SQL 的小方法（动态 SQL 不值得为省四行换来）。
  还有第二条判据的先红其实是**我写错**：它报 `Regex pattern did not match`，
  因为守卫生效后输家听到的那句从 `stale` 变成 `already resolved` —— 那句更贴事实
  （它那次写根本没落进表），我改的是判据里那句文案期望，并在注释里写明"重点在下面两行状态断言"，
  没有把断言从"状态不许变"降成"随便报什么错都行"。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 先红：`assert 'stale' == 'applied'`（两条各一次）；后绿：
    `pytest -q tests/test_draft_apply_race.py tests/test_narrative_director.py` → **11 passed**
    （既有那条"第二次 apply 会被预检拒"的判据一字未动）。
  - 反向抽查（判据有没有牙）：把守卫的 `AND status = 'staged'` 撤掉即回到两条全红的形状 ——
    这次的窗口是 patch 预检读演出来的，**确定复现，不靠运气**，与 DEV-20260926-022 那格
    "撤守卫仍绿"的进程级判据是两种性质，别混着引用。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1343 passed / 12 skipped（235.17s）**，
    失败名与 DEV-20260926-023 的 11 名**逐条相同**（新增 0），passed 多的 2 条即本条判据；
    护栏 `[vaultguard] clean: no test touched …\data\.storyide`。
  - 浏览器门（独占，本轮动过 `apply_draft` 与 `update_thread`，精修→提交那条链要过 HTTP 面）→
    **96 passed / 0 failed（3.7m）**：两处守卫没有改变任何一次正常交付的结果，只挡住输家的回写。
  - 记录写完后重跑：`scripts/docs_anchor_check.py` → 锚点总数 2562：OK 421（符号位 220）、无从判断 413、
    上游不可核对 1728，**无缺陷行、退出码 0**；`pytest -q tests/test_docs_anchor_check.py` → 44 passed / 12 skipped。
- 未做 / 风险 / 阻塞：
  - 只修了"候选终态被回写"这一格；`story_knowledge` 里其余"整列 JSON 覆写"的入口本条只核过
    `_persist_story_record_source` / `_delete_story_record_impl` 两处（DEV-20260926-023），
    没有全景扫描。
  - K01 §8 的 (b) 版本语义与 (c) 用途标注仍等作者裁；K07 的"进程级双领"那一格仍按未证记名。
- 退出条件逐项结论：作者第 2 条"逐一核实"的三处已知空守卫（`story_jobs` 两处语义 +
  `story_knowledge` 两处 + `apply_draft`）现在**都有判据且修完**；
  但"核实"不等于"全库入口都验过"，这句按边界写清 ⇒ K07 阶段验收仍未关闭。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：仍只剩等你裁的那几句（版本语义、用途标注、dense 阈值、顺序归轴、perf 门判定语义）；
  裁之前不动 K08，也不把 K06/K07 判成验收完成。

### DEV-20260926-024 — 前端实屏审查整理为 UX03-V 的 Qwen 交接

- 日期 / 实施者：2026-09-26，Codex。
- 依据 / 决策 ID：作者工作流补充计划 §5 UX03-V；此前对隔离临时空 vault、约 720×1080 视口的前端走查。主线顺序与阶段前置不变。
- 改动范围与原因：新增 `docs/superpowers/plans/2026-09-26-frontend-design-review-handoff-qwen.md`，汇总当前源码确认的四项改进线索、走查限制、K08 开工门、实施顺序与退出条件；在 UX03-V 主计划与计划索引增加链接。当前状态表注明“交接已形成、产品未实施”。
- 验证命令 / 环境 / 结果 / 证据：源码复核覆盖 `DocumentDock`、`ProjectShell`、`AgentWorkspace`、`Timeline`、`MarkdownEditor`、`MarkdownPreview`、`DocumentTree`、`globals.css`；尚未运行产品测试、构建或浏览器门。文档完成后执行 `git diff --check` 并核对新增文档中的相对链接和实现前置。
- 未做 / 风险 / 阻塞：本轮只交付文档，不改产品代码。早前走查截图未保存在仓库，故 Qwen 开工时必须在隔离临时 vault 重新采集基线；空 vault 未验证中文长章。UX01/K08/K06/K07 前置未因本记录而视为满足。
- 退出条件逐项结论：交接文档和索引链接已形成；UX03-V 实施与视觉验收仍未开始，K08 不因此判定完成。
- 提交或未提交状态：未暂存、未提交、未推送；保留工作树中的其他修改。
- 下一步：Qwen 先读交接与开发档案，核对阶段前置与共享工作区占用；未满足时只报告阻塞证据，满足后按 UX03-V 单片推进。

### DEV-20260926-026 — 作者确认 M 后续能力排期 A01–A05

- 日期 / 实施者：2026-09-26，Codex。
- 依据 / 决策 ID：作者确认将 GitHub 对标研究得到的后续能力纳入开发计划并制定排期；承接现有 F → K → R → N → M 主线。
- 改动范围与原因：新增 A01–A05 后续路线，依次安排证据化连贯性审阅、安全导入与迁移预览、出版导出配置；将场景规划列为依赖 K09/K10、OPEN-018 作者决定和 M01 证据的条件阶段；系列资料目前只列需求评估闸门。更新计划索引和本档案当前排期，避免把后续能力混入 M01–M07 发布收尾。
- 验证命令 / 环境 / 结果 / 证据：三个文档的相对链接目标均存在；计划索引执行 git diff --check，无空白错误。未跟踪文档行尾空白扫描发现 docs/DEVELOPMENT.md:52 的 OPEN-018 行有既存尾随空格，本轮未改动该既有内容；新计划未发现尾随空格。本轮未运行产品测试或构建。
- 未做 / 风险 / 阻塞：未修改产品代码、未开始功能实施；没有团队产能和发布日期依据，故不填日历日期。A04 仍依赖 OPEN-018 作者决定与后续验收证据；A05 的实现范围尚未授权立项。
- 退出条件逐项结论：作者确认的排期已形成单独专项路线，并接入计划索引与开发状态；产品功能尚未实施或验收。
- 提交或未提交状态：未暂存、未提交、未推送；保留工作树中的其他修改。
- 下一步：按 F → K → R → N → M 的现有主线推进；主线收尾后先核对 A01 前置，再开始 A01。A04/A05 按专项路线的闸门重新评估。

### DEV-20260926-027 — K06 片 5：POV「全入口」不再靠静态走查 —— 列表面、打包层与笔记身份四处实测缺陷

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条处理意见（`visibility` 必须参与统一范围判定，且**覆盖所有进入模型的路径**）；
  [契约盘点 §4](implementation/k01-contract-inventory.md) 那句"这张表就是 K06 的对照面"；任务 #25。
  编号说明：落笔前重读尾部时 -026 已被作者的 A01–A05 排期记录占用，本条顺延为 **-027**（同日第二次撞号，规则 3 的"重读"这次起作用了）。
- 起手读数与被撤回的结论：先做了一次注册表级**静态走查**（76 个在册工具名，15 个的调用链走到 `_tool_scope`）。
  这个读数在两个方向上都判错过，两条都撤回：① `preview_story_context` 被报"没接范围判定"—— 它其实经打包层接了，
  走查追不进 `build_context`；② `search_story_context` 被报"接了"—— 它确实调了过滤器，
  但笔记块没有记录身份，**正文照样从 snippet 回来**。结论：**入口有没有闸只能问出来，不能读出来**。
  清单面因此改成行为产生（`tests/test_tool_scope_inventory.py`），静态走查只留下"该问哪些工具"这张名单。
- 实测到并修掉的六处（每处先有红判据）：
  ① **列表面是单条 getter 的第二条免检路径**：`_list_story_entities` / `_list_story_relationships` / `_list_story_chapters`
     三个读工具一格判定都没问（逐行读全函数体核过，不是走查），`get_story_entity` 挡住的那条，列表整批发。
     修法：三处都走既有的 `#_scope_partition`（与 `list_story_facts`/`list_story_threads` 同一形状），不是新写一套。
  ② **打包入口只读参数、不读这一趟**：`backend/agent_tool_context.py#_context_bundle` 的视角/位置/章全部来自 args，
     快照里明明有视角人物却报 `viewer_filter_applied=False` 并降级成作者范围读。
  ③ 同处的 `scope` 更隐蔽：模型默认值是 `pov`，按"空就算没给"判断**分不清调用方说了 pov 与调用方没说过**，
     于是快照里的 `author` 档永远传不进去 —— 实测连作者档的包都被裁了同一刀。
     修法：用 `model_fields_set` 区分"显式给了"与"默认值"，默认值才回落到快照（`#_arg_or_turn`）。
  ④ **笔记块没有记录身份**（工具面 RAG 与打包层各一处）：`#_records_inside` 只认 `type/id`，
     检索回来的笔记只有 `path`，于是同一份稿子 `read_chapter` 挡住了、检索片段却带着正文回来；
     打包层 `_from_discovered` 同一条规则也只给实体/断言补身份。
     修法：身份归到存储层一处 owner `backend/story_state.py#StoryStateStore.chapter_id_by_note_path`，
     工具面 `#_note_chapter_index`、打包层 `#_from_discovered` 与 `#_chapter_for_note` 都走它（后者原本自己扫一遍 `list_chapters`，一并收掉）。
  ⑤ `#_analyze_chapter_semantics` 从正文抽索引却一格判定都没问：整份符号索引回给 POV 趟。
  ⑥ `#_preview_story_delivery` 端出整本目录（含未披露章的标题）；另修 `#_unique_withheld` ——
     一次检索实测报回 **10 条 withheld 而背后只有 4 条记录**（同一条被 `path`/`graph_evidence`/嵌套格子各报一次），
     模型读到的数目与真实缺口不符，还白占包的空间。
- 我自己写错的三处判据（照实记，都已改）：
  第一条 preview 判据原写 `SECRET not in model_input`，而那个常量在本夹具里根本不存在 ⇒ **恒真断言**；
  改成断言"包里没有 `[fact]` 块 + 清单里那条的 `omitted_code==scope`"。
  位置那一格起初接在同一条判据后面，被夹具里后建的第三章挤掉检索名额，前一半（作者档进得来）量不出 ⇒ 拆成独立判据；
  我还错过一次 `omitted_code` 的形状（留下的行是 `""` 不是"没有这一格"），按实测改成 `== ""`。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 13 条：`tests/test_agent_tool_scope.py` +8、`tests/test_tool_scope_inventory.py` 5 条，先红后绿；
    范围相关 8 个套件（工具面/历史/记忆/上下文/预算/打包服务/夹具/清单）→ **66 passed**。
  - 反向抽查（每处守卫各撤一次，文件从内存快照还原并核 sha256 一致）：撤 ① 的三处分区 → 各红 1 条；
    撤 ② ③ 的快照回落 → **3 红**；撤 ④ 的存储层 owner → **7 红**（含既有那条 `read_file` 判据）；
    撤打包层那一行补身份 → 位置那条红。清单面另做四条反证：新工具不入册红、删在册项红、
    把仍漏身份的一格谎报成已修红、把标记字符串改死时**反向对照**红（这条最关键：它保证"没漏"不会退化成"没问到"）。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1356 passed / 12 skipped（237.54s）**：
    失败名与 DEV-20260926-025 的 11 名**逐条相同**（新增 0），passed 多的 13 条即本批判据；
    护栏 `[vaultguard] clean: no test touched …\data\.storyide`。中途一次读数是 11/1349（当时 7 条判据尚未落盘），只作过程记录。
    改号那一下只动注释与文档字符串，之后按同一命令重跑一遍取终值：**11 failed / 1356 passed / 12 skipped（236.28s）**，失败名仍逐条相同。
  - 浏览器门（独占，本轮动的是工具面与打包层的读路径）→ **96 passed / 0 failed（3.6m）**，
    其中 perf 那一格是判定过的（`treeLoadMs=2041`，OPEN-010 说的那格没红）；
    闸加在工具面之后，正常交付的读数一条没变，说明补的是免检路径而不是改既有结果。
- 未做 / 风险 / 阻塞：
  - **新增 OPEN-019**：被挡记录的身份字段仍跟着回包走（`read_chapter` 留章标题、打包层 `_omitted` 留 `label`=人名），
    且与单条 getter 的 `#_scrub`（只留 `id/kind/status`，不含名字）**口径本来就不一致** —— 属披露语义，等作者裁一句，不替他定。
  - **新增 OPEN-020**：44 个"模型可见的读工具"本轮实测 11 格有闸、3 格只剩 OPEN-019 那一格、**30 格量不出结论**
    （26 格回包只带记录身份/结构化字段，本轮四个标记碰不到；4 格要先有交付物/记忆/技能/回合循环）。清单钉住了这 30 格的名字与原因。
  - OPEN-014 的 ① 因这次补身份而**边界收窄但未关闭**：注册过的稿子现在认得是哪一章，
    自由笔记与未带 `<!-- storyide:fact -->` marker 的散文仍判不动。
- 退出条件逐项结论：作者第 4 条里的"覆盖所有进入模型的路径"这一格，从"15 个工具有闸"扩到"26 个工具有闸 + 3 格只剩身份字段 + 30 格有名有因未证"；
  **仍不能说"所有路径都已验"** ⇒ K04 状态行那句"范围判定仍未作用于任何一个真实生成入口"按实测翻向（改为已作用、但清单面未证完），
  K04/K06 阶段验收都仍未关闭，K07 也不判成验收完成。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑（A01–A05 排期行与 DEV-20260926-026 记录）原样保留、未 stage。
- 下一步：OPEN-020 那 30 格按优先级往下压（先 `diff_story_commit` 与 `get_story_rules`）；
  其余仍等作者那几句（版本语义、用途标注、dense 阈值、顺序归轴、perf 门判定语义、OPEN-019 的身份留痕）。

### DEV-20260926-028 — K06 片 6：历史差分接同一道闸；浏览器门的 perf 那格在整套里又红了两次（照实记）

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条处理意见（覆盖所有进入模型的路径）；OPEN-020 里我标的第一优先格；任务 #28。
- 实测到的形状（先红）：`backend/agent_tool_story_reads.py#_diff_story_commit` 一格范围判定都没问，POV 一趟里
  把被挡那条事实的**改前与改后**文本一起带回，落点是 `$.diff.facts.changed[0].before.object_value`（差分读的就是记录本身，
  不是正文文件），回包既没有 `scope` 也没有 `withheld`。
- 修法（沿用既有形状，不新造机制）：差分回包的集合名 → 记录类型是一张固定的八族表（`#_DIFF_RECORD_TYPES`），
  `#_scope_filter_diff` 逐集合用 `#_scope_partition` 裁 —— `changed` 行连 `before`/`after` 一起丢，
  挡下的只留身份与理由并按记录去重。表里没有的集合（audits/findings/jobs/card_sets/narrative_runs…）
  **原样留着**，这件事由清单那张表点名（OPEN-020），不装作已过。
- 同轮改掉的一条虚判据：`tests/test_agent_tool_scope.py` 里既有那条"拿着 id 再问一次"的判据写的是
  `object_value != SECRET`，而 `SECRET` 这个字符串在本夹具里压根不存在 ⇒ 恒真。
  按挡下分支的真实形状改成 `object_value is None` + `predicate` 仍在，并写了为什么改。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 1 条（`#test_a_history_diff_does_not_print_a_withheld_records_old_and_new_text`）先红
    （`assert '灯座夹层里那把钥匙在第9幕被示例人物乙说出' not in ...`），后绿；两头都有反向对照：
    作者档 2 条 changed 行、新旧文本都在；POV 档 1 条 changed 行（视角人物已知的那条还在），
    被挡的那条进 `withheld` 且理由 `no cognition recorded for this viewer`。
  - 清单面同步收口：`diff_story_commit` 从 INCONCLUSIVE 移到 GATED，夹具加了"提交后再改两条事实"的形状，
    标记字符串从四个加到五个（新增"改后的秘密正文"）；`tests/test_tool_scope_inventory.py` 5 条仍绿。
  - 反向抽查（撤守卫即红，文件从内存快照还原并核 sha256 一致）：撤"逐集合分区"→ 两个套件各红 1 条；
    撤"记录类型表"里的 `facts` 一行 → 同样各红 1 条。
  - 定点套件（历史/API/工具/清单/rebuild）→ 85 passed / 3 failed，3 名全在既有 11 名基线内（POSIX 白名单族）。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1357 passed / 12 skipped（234.60s）**，
    失败名与 DEV-20260926-025/027 的 11 名**逐条相同**（新增 0），passed 多的 1 条即本条判据；护栏 `[vaultguard] clean`。
  - 浏览器门（独占，不与任何其他进程同跑）→ **两次整套都是 95 passed / 1 failed**，红的都是 OPEN-010 那一格
    （`perf-budget.spec.ts` 展开文稿 P95）：第一次 `openP95=327ms`、`treeLoadMs=4218`；
    第二次 `openP95=447ms` 而 `treeLoadMs=2030`（已经回到正常水平）。
    同一份代码同一份构建单独跑这一份 spec → **2 passed**，`openP95Ms=199`、`treeLoadMs=2043`。
    **归因写到这一格为止**：整套跑与单独跑的差异能复现（229/327/447 vs 199），但"机器整体慢"这一种解释
    被第二次读数打了一半 —— `treeLoadMs` 正常时 `openP95` 仍能超预算。所以本轮**不把浏览器门说成绿**，
    也不放宽判据、不删断言、不加等待；OPEN-010 那句"负载不允许判定时要明说未判"仍未做，
    这次的多出来的形状已写进 OPEN-010。
- 未做 / 风险 / 阻塞：
  - 清单面还剩 29 格未证（OPEN-020 已按实测改数：25 格是回包不含本轮标记字符串，4 格缺可造夹具）。
  - `list_story_commits` 只带提交元数据，本轮没有把它算成有闸 —— 提交说明是作者写的文本，属"模型自述/作者文本"那一类（OPEN-014 ②）。
  - 浏览器门那格的红没有 A/B 到基线 worktree（工作树里 K 线的改动全部未提交，HEAD 版对照无意义），
    只做到"同一份代码在整套/单跑之间翻面"这一层 —— 再往下要的是量具改造（OPEN-010 未做完的那一半），不是把预算改松。
- 退出条件逐项结论：§6 K06"禁止信息由第二条路径重新进入 POV 输入"这一格，本轮把**历史差分**这条路径接上了同一处判定并有判据；
  但"全入口"仍未证完（29 格），且浏览器门本轮不判绿 ⇒ **K06 阶段验收继续不关闭**，K07 也不因本条判成完成。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑（A01–A05 排期行、DEV-20260926-026 记录）原样保留、未 stage。
- 下一步：OPEN-020 下一格按表里写的顺序（`get_story_rules` 与那批作者面材料的用途标注 = OPEN-008）；
  浏览器门那格要么按 OPEN-010 补成"负载/整套语境下明说未判"，要么由作者裁一句这一格在整套里的判定地位。
### DEV-20260926-029 — 清单面加第二把尺子（记录身份）：未证堆从 29 格降到 24，其中 5 格是「量得到但此前没量」

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：任务 #26（OPEN-020 逐格压）；`tests/test_tool_scope_inventory.py` 自身的读法缺陷。
  写前重读尾部：最新一条是 DEV-20260926-028，本条取 **-029**。
- 为什么要加第二把尺子：这张表原先只扫五个**正文标记字符串**。一跑就知道它漏了一类形状 ——
  `search_story` 在作者档用「血契」把未披露那一章**整条**送回（`$.results[0].id` 就是那条 chapter id），
  但回包里的字段是 id/label/predicate，不含那五个字符串 ⇒ 这格被写成"本轮量不到"。
  `list_story_relationships`/`list_story_threads`/`get_story_relationship`/`get_story_thread` 同一形状。
  **把"我没量到"写成"量不到"就是这张表最坏的一种错**：它给后面的实施者一张已核过的假账。
- 第二把尺子的口径：被挡那五条记录的 id 整条出现在回包里就算漏；放过三种留痕 ——
  `withheld` 里的身份、清单里带 `omitted_code` 的那一行、单条 getter 挡下时那份只留身份字段（旁边挂着 `withheld`）的 scrub 行。
  最后一类一开始就被我误判成漏（`get_story_entity` 报红），按 `#_scrub` 的实际形状改成"父层 `withheld` 点名的 id 不算"，
  这条豁免写进注释而不是靠加白名单名字 —— 它和 OPEN-019 那句待裁是同一件事的两面。
- 实测结果：**17 格有闸 / 3 格只剩 OPEN-019 那一格身份泄漏 / 24 格两把尺子都问不到**（原 12 / 3 / 29）。
  这 5 格**不是被修好的**：它们的闸是片 3 与片 5 补上的，本轮只是终于量到了。这句话按原样写清，避免读成"又修了 5 处"。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `tests/test_tool_scope_inventory.py` + `tests/test_agent_tool_scope.py` + 历史/记忆/上下文范围三个套件 → **33 passed**。
  - 新门一条：`#test_inconclusive_cells_are_really_unreachable` —— 作者档问得出被挡材料的格不许停在未证堆。
  - 反向抽查两条：① 撤掉 `_list_story_relationships` 的分区（还原并核 sha256 `a702af0f…` 一致）→
    只有新那条两维判据红（`test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows`），
    **证明第二把尺子有独立的牙**：这条若只按标记量根本不会红；
    ② 把 `read_file` 塞回未证堆 → 反懒那条红。**本轮没有改任何生产文件**，
    所以 DEV-20260926-028 的全量 A/B（11 / 1357 / 12，失败名逐条相同）仍是现值，不另跑一次冒充新读数。
- 未做 / 风险 / 阻塞：
  - 剩下 24 格里 19 格是"这条路径端的是别的记录/结构化字段"（`get_story_rules`、card sets、deliveries、audits、
    `git_diff`、`list_directory` 等），5 格要先造出交付物/记忆/技能/回合循环才问得到。
  - `find_story_semantic_references` 仍量不到：本夹具里 `analyze_story_document` 认不出一句普通散文提到谁
    （references 来自可核的指认，不是关键词匹配）—— 下一轮要么造出可核指认，要么继续按未证记名，别改成关键词猜。
- 退出条件逐项结论：§6 K06「全入口」这一格的**度量方式**补成两维；阶段验收仍未关闭（24 格未证 + OPEN-019 待裁），
  与 DEV-20260926-027/028 的结论一致。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留。
- 下一步：OPEN-020 继续按两维分区往下压（`get_story_rules` 那批要先有作者用途那句裁定）。
### DEV-20260926-030 — K06 片 7：`git diff` 是同一段正文的第三条入口；另记一次我自己的反向抽查是空操作

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条处理意见（范围判定要**覆盖所有进入模型的路径**）；任务 #26。
  上一轮我把 `git_diff` 归进"回包不含标记字符串"那 19 格 —— 那个归类标准是**我的量具看不见**，
  不是**这条路径不端正文**。本轮按后者重排：凡端的是同一段稿子的入口都算一格。
- 实测到的形状（先红）：POV 一趟里 `git_diff` 把"第 9 幕才披露"那一章的新正文整块带回
  （落点是 `$.stdout` 里 `+……示例人物丙在第9幕才出场，还带来了父亲的戒指。`），
  回包既没有 `scope` 也没有 `withheld` —— 这条工具一格判定都没问。
- 修法（不新造机制）：按 `diff --git` 分块 → 取两侧相对路径 → 用**既有那一处** owner
  `#_chapter_for_note`（它自己走 `#StoryStateStore.chapter_id_by_note_path`）认"这是哪一章" →
  命中且这一趟读不到就整块不回，只留 `#_withheld_record` 的身份与理由；认不出章节的文件原样留着。
  非 ASCII 路径这一格是真的：git 默认 `core.quotePath=true` 会把 `章节/0002.md` 写成带八进制转义的引号形式，
  第一版我按 `" b/"` 切整行 ⇒ 切出一坨带引号的残片 ⇒ 认不出章节 ⇒ 照样泄漏。改成**先按引号切 token、再还原转义**。
- 我自己出的两个错（都照实记，因为它们是这轮真正的信息量）：
  ① **Edit 又把锚点行吃了**：拿 `_git_status` 的整行签名当 `old_string`、`new_string` 里没复述它 ⇒
     签名消失、函数体挂在上一个函数后面。语法居然还能过（变成不可达的死代码），
     所以 `ast.parse` 不算证据。修：按 junction 字符串定位补回签名，并跑 `py_compile` + 全套件确认。
     这是 DEV-20260926-027 那条"用相邻行当锚点"的第三种形状：**整行当锚点 = 整行消失**。
  ② **第三个反向抽查是空操作**：我把 `kept = list(preamble)` 改成 `kept = []`，而 preamble 本来就是空的，
     循环还在往 `kept` 里 append ⇒ 程序行为一点没变 ⇒ "整块都不回"这种懒实现照样全绿，
     我差点据此判成"控制断言没牙"。发现方式：直接调函数打印 `stdout` 长度（525，没变）。
     改成把循环里的 `kept.extend(lines)` 变成 `pass` 之后，判据立刻红在
     `已披露那一章的差分被顺带藏掉了`。**口径**：反向抽查要先证明"变异确实改变了程序行为"
     （至少看一次读数变化），否则"撤守卫仍绿"这句话分不清是判据没牙还是变异没生效。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 1 条 `#test_git_diff_of_an_undisclosed_chapter_is_withheld_not_printed`：
    先红（正文回来）后绿；内含三格反向对照 —— 作者档问得到、已披露那一章的差分不许被顺带藏掉、
    非章节文件（便签）不许受章节闸管。`tests/test_agent_tool_scope.py` → **18 passed**。
    便签那格一开始也是我写错的：未跟踪的新文件根本不进工作区差分，控制断言成了空断言 ⇒ 改成先跟踪再改。
  - 反向抽查三条（每条都先看读数确实变了，文件从内存快照还原并核 sha256 `5e9b1d4f…` 一致）：
    撤 git 的范围过滤 → 红；撤八进制转义还原 → 红；把能读的也整块不回 → 红在"已披露那一章的差分被顺带藏掉了"。
  - 清单表把 `git_diff` 的原因从"回包不含标记"改成"**这张表量不到**（临时工作区不是 git 仓库），
    这一格由那条建了真仓库的判据量" —— 不拿"看不见"冒充"没问题"。`tests/test_tool_scope_inventory.py` → 5 passed。
  - 工作区/工具/技能/耐久/文档工作区八套件 → **199 passed / 9 failed**，9 名全在既有 11 名基线内。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1358 passed / 12 skipped（285.50s）**，
    失败名与 DEV-20260926-025/027/028 的 11 名**逐条相同**（新增 0），passed 多的 1 条即本条判据；
    护栏 `[vaultguard] clean: no test touched …\data\.storyide`。
  - 浏览器门（独占）：**95 passed / 1 failed（4.8m）**，红的仍是 OPEN-010 那一格：`展开文稿 P95 332ms > 300ms`，同趟 `treeLoadMs=4250`（与 DEV-20260926-028 第一次红的 4218 是同一形状；那一轮也记下了 `treeLoadMs` 正常时仍能红的第二种形状）。其余 95 格全过 ⇒ 本条改动没把任何一次正常交付的结果改坏；这一格按 OPEN-010 原样记名，既不判绿也不放宽。
- 未做 / 风险 / 阻塞：
  - `git_status` 与 `list_directory` 仍会报出**文件名** —— 那泄露的是"存在这样一章"，属 OPEN-019 那句待裁，
    本轮不替他定；`run_bash` 的 stdout 仍是原文（授权面另说，OPEN-016 那 7 名 Windows 量不到）。
  - `find_story_semantic_references` 仍量不到：本夹具里 `analyze_story_document` 认不出一句普通散文提到谁
    （references 来自可核指认，不是关键词匹配）—— 下一轮要么造出可核指认，要么继续按未证记名。
- 退出条件逐项结论：作者第 4 条的"所有进入模型的路径"又多接上一条（正文的第三条入口）；
  两把尺子合起来的清单分区仍是 17 / 3 / 24（`git_diff` 换了未证的原因，不是换了结论）；
  **K04/K06 阶段验收继续不关闭**。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：把 `git_status`/`list_directory` 的文件名留痕与 OPEN-019 一并裁；
  清单面下一格按"端的是不是同一段正文"排：`get_story_delivery`/`preview_story_*` 那批要先造出交付物。
### DEV-20260926-031 — K06 片 8：可核引用与"下审计"这两条派生入口也接上同一道闸

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条处理意见（覆盖所有进入模型的路径）；任务 #26/#29 之后按"这条路径端的是不是同一段正文"重排的下一批。
  取号前重读尾部：最新一条是 DEV-20260926-029/030 一族，本条按当时尾部顺延（并发写号是这天的常态）。
- 实测到的两处（都先红）：
  ① `find_story_semantic_references` **逐章**抽可核引用 —— 它自己把每一章的正文读一遍，
     回包却带着未披露那一章的 `chapter_id`+`chapter_title`+`note_path`+`raw`（引用行本身），
     一格判定都没问；问一个读者还没见过的人物时更是整条查询照答。
  ② `create_story_audit` 会**读那一章的正文并落一份长期存在的审计记录**，POV 趟里对未披露那一章下审计
     等于把正文拉进模型输入、还留下一份可被以后每次读到的派生物。
- 修法（沿用既有判定与分区，不新造机制）：
  ① 两层：先问"被问的人物这一趟读不读得到"（读不到就整条挡下并点名，不给空列表冒充"书里没有"），
     再对每条引用按其 `chapter_id` 走 `#_scope_partition`；
  ② 走 `#_chapter_verdict`，挡下时**不真的产出审计**，只回身份与理由。
- 度量口径跟着补一刀：清单表原来只认 `id`/`record_id`，认不出"`chapter_id` 说这行活在哪一章"这种形状 ⇒
  把 `chapter_id` 也纳入第二把尺子，并加一条豁免：**回包自己顶层就写着 `withheld` 点名同一条**时，
  它自己的身份字段不算泄漏（片 5 那个挡下信封被这条豁免救回来，否则是假红）。
  加上可核引用的夹具（`[[示例人物]]` 这种链接，不是关键词匹配）之后，`find_story_semantic_references`
  从"量不到"进到有闸一堆：**清单分区 18 / 3 / 23**（原 17 / 3 / 24）。
- 我自己写错的三条判据（照实记）：
  ① `assert store.list_audits(...) == []` —— `list_audits` 在 `ReviewService` 上不在 store 上（AttributeError）；
  ② 改成"一份都没有"仍是错的：同一趟里作者档那一次**本来就该留下一份** ⇒ 正确的断言是"挡下这一次没有新增"（比 before/after 两次的返回值）；
  ③ 未跟踪的新文件不进 `git diff`，所以"非章节文件不受闸管"那格一开始是空断言（片 7 已记，本轮同一夹具里继续用）。
  三条都属于"判据写虚"而不是产品问题；改完都是绿的。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 2 条（`#test_reference_lookup_does_not_walk_into_chapters_the_reader_has_not_reached`、
    `#test_a_story_audit_is_not_run_over_a_chapter_the_reader_has_not_reached`），每条两头都有反向对照：
    作者档两章都问得到；已披露那一章的引用/审计不许被顺带挡掉。
    `tests/test_agent_tool_scope.py` + 语义/审阅/审计整改/清单四族 → **31 passed**；清单表 5 passed。
  - 反向抽查三条（还原并核 sha256 `e7c87901…` 一致）：撤"按章裁引用"→ 清单表红；
    撤"引用查询对人物本身的判定"→ 工具面红；撤"审计对章节的判定"→ 工具面红。三条各自只红在自己那一格，说明钉得准。
  - 全量后端 A/B（带真实 vault 护栏）→ **11 failed / 1360 passed / 12 skipped（288.36s）**，
    失败名与 DEV-20260926-025/027/028/030 的 11 名**逐条相同**（新增 0），passed 多的 2 条即本条判据；
    护栏 `[vaultguard] clean: no test touched …\data\.storyide`。
  - 浏览器门（独占）：**最终整套独占 → 96 passed / 0 failed（3.6m，`treeLoadMs=2020`）**；中途 13:25 那次整套 95/1 与 13:29 那次独占 1 failed 都落在慢窗口，三趟对比见下面单列的那条。
- 浏览器门这一格多做了三趟，结论值得单列（它顺带动了一条我以前的推论）：
  ① 13:25 整套 → 95/1，红的还是那一格，但这次红在**另一条断言**上（等树里出现十万字那份稿，5s 内没等到），
     同趟 `treeLoadMs=4239`；② 13:29 独占 → 仍红（`openP95 323ms`、`treeLoadMs=4462`）
     ⇒ 这直接**推翻我上一轮写下的"独占跑这一格是绿的"**那句话（DEV-20260926-030 与 -028 里"整套语境本身就是第二个变量"的推论同样证据不足）；
  ③ 于是做了**同窗口背靠背 A/B**：把片 8 两处闸撤掉再跑独占 → 2 passed（`treeLoadMs=2071`）；
     还原后立刻再跑一次 → 2 passed（`treeLoadMs=2038`）；再整套跑一次 → **96 passed / 0 failed**（`treeLoadMs=2020`）。
     还原后核 sha256 与撤前一致（`e7c87901…`）。
  **口径**：红的四次全落在 `treeLoadMs≈4239/4462` 的慢窗口，绿的全在 `≈2020-2071` —— 所以这台机器的**窗口漂移**是第一个变量，
  我先前拿"整套 vs 独占"当解释是拿**时间顺序**误当**运行形态**（每趟隔了 25 分钟以上）。
  但 `treeLoadMs` 这个量本身也解释不全：DEV-20260926-028 记过一次 `treeLoadMs=2030` 时 `openP95` 仍红到 447ms，
  这一格仍未定论，OPEN-010 继续按未做完记名；今后归因一律要求**同窗口背靠背**成对读数，跨时间的对比不算 A/B。
- 未做 / 风险 / 阻塞：
  - `stage_chapter_change` 会读那一章的当前正文做差异预览，`before` 也带着章的元数据 —— 但它是**作者写路径**
    （模型暂存改动给作者审），POV 趟里要不要禁掉属"用途标注"那一句（OPEN-008），本轮不动、只点名。
  - `list_story_audits`/`list_story_findings` 读的是**已落库**的派生物：里面可能含未披露章的内容片段，
    同属 OPEN-008 那一问；清单表里这两格仍按未证记名。
  - 清单面还剩 23 格两把尺子都问不到。
- 退出条件逐项结论：作者第 4 条的"所有进入模型的路径"又接上两条（可核引用、审计生成）；
  K04/K06 阶段验收继续不关闭，K07 也不因本条判成完成。
- 提交或未提交状态：**未暂存、未提交、未推送**；作者并发的文档编辑原样保留、未 stage。
- 下一步：OPEN-020 剩 23 格里，能靠补夹具量的先做（交付物/记忆/技能那四格）；
  "作者面材料在 POV 趟里要不要挡"要 OPEN-008 那一句。
### DEV-20260926-032 — K06 片 9：交付物两条读路径接上同一道闸，顺带量出"差分行里装着字符串"的第三格

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条（范围判定要覆盖**所有**进入模型的路径）；这一片的入口是清单表自己的反懒门，不是新的假设。
  取号前重读尾部：最新一条是 DEV-20260926-031，本条顺延。
- 实测到的三格（前两条先红，第三条是被反懒门点出来后才发现的）：
  ① ② `get_story_delivery` / `list_story_deliveries` 读的是**已落库的交付物**，片 5 只把"交付预览"接了闸，
     这两条一次判定都没跑 —— 未披露那一章的**整行**（标题、`note_path`、`content_hash`、修订号）
     在 `preflight.chapters` 与 `preflight.manifest.chapters` 两处原样端给模型。
  ③ 接上闸后 `#test_inconclusive_cells_are_really_unreachable` 立刻把这两格从未证堆点名出来，
     顺带查出第三格：`diff_story_commit` 的 `delivery_artifacts.added[].preflight_json` 是
     **字符串装着的整份预检** —— 按记录类型裁的那道闸走不进一个字符串，所以未披露章的整行照旧回来，
     而且第二把尺子（记录身份）**看不见它**（`整条=[]`），只有正文标记红。
     这一格要到本轮造得出真交付物（预检要求每一章 `completed`）才量得到：夹具没有交付物时那一条差分本来就是空的。
- 修法（沿用既有判定与分区，不新造机制）：
  ① ② 两条读路径改走 `#_scope_filter_tree`，回包带 `scope`/`withheld` 信封，与其余清单面同一种形状；
  ③ `#_filter_embedded_json`：把"看起来是 JSON 的字符串"解开来过同一棵树，**只有真挡下东西时才重新序列化**
     —— 没挡下就不动那一格的字节（否则差分行会被我的序列化写法改写，键序与空格都变，等于用一个副作用去掩盖没判的事实）。
- 我自己多写的一层，量出无牙就撤（这一条要单独记，它是"先加后撤"不是"已验证"）：
  同一轮补丁里顺手加了"任何 id 只要存储层说它是一章，就按那一章判"的通用识别
  （`#_records_inside` 多一个 `chapter_ids` 索引，配套在存储层加 `chapter_identity()` 一次查询给两个索引）。
  反向抽查：撤掉这一层，两条新判据**都还是绿的** —— 交付物 preflight 的行虽然不带 `type`，但带 `note_path`，
  片 5 那条"笔记路径→章节 id"的索引已经认得它。没有任何一格判据需要这层 ⇒ 全部还原，
  连带还原"每次列表/树过滤都多扫一遍 `chapters` 表"这个开销（原本是按需查的）。
- 反向抽查四格（有牙/无牙逐层点名，不合并成"已验证"）：
  A 撤"解析字符串格子" → `#test_a_commit_diff_gate_reaches_a_blocked_chapter_hidden_inside_a_json_string` 红（有牙）；
  C 撤"详情那条接闸" → `#test_a_stored_delivery_does_not_carry_a_chapter_this_turn_cannot_read` 红（有牙）；
  D 撤"列表那条接闸" → 同一条判据里列表那一半红（有牙，两半各管一条读路径）；
  B 撤"id 认章" → 两条都绿（**无牙，已还原**）。四格之后核 sha256 一致（`50bdb3ea…`）。
- 一处既有判据跟着改形状（不是放松）：`tests/test_agent_rebuild.py#test_registered_story_tools_read_project_scoped_state`
  原先钉"空清单时回包恰好两个键"，交付物清单现在多 `scope`/`withheld` 两键 ⇒ 改成同时断言
  `deliveries == []` **且** `withheld == []`：比原来更具体（原来分不出"这一趟没有交付物"与"有但被挡"），
  且这是全量跑抓出来的**唯一**新红（12 名 vs 基线 11 名），不是我自己先想到的。
- 还着不动、另记一格（OPEN-021）：按行裁完之后同一份预检里 `chapter_count` 仍是 2、
  `chapter_order` 仍留着被挡那章的 `章节/0002.md`。前者与 `withheld` 点名的条数自洽；
  后者是一个**指向被挡记录的悬空指针**（拿着它去 `read_file` 仍会被挡，正文没漏）。
  要不要让闸跟着改写清单里的标量与顺序表，属"计数/指针算不算披露"这一类，等作者裁 ——
  本轮不用字段名（`chapter_count`/`chapter_order`）硬编去凑一个"看起来干净"的读数。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `tests/test_agent_tool_scope.py` + `tests/test_tool_scope_inventory.py` → **27 passed**；
    清单分区 **20 有闸 / 3 只剩身份字段 / 21 未证**（原 18 / 3 / 23）。
  - 全量后端 A/B → **11 failed / 1362 passed / 12 skipped（277.39s）**，
    失败名与 DEV-20260926-025/027/028/030/031 的 11 名**逐条相同**（新增 0），passed 多的正是本轮两条新判据。
  - `PYTHONPATH=tests … -p vaultguard`（动的两族 + bootstrap）→ **48 passed**，真库没被碰。
  - `scripts/docs_anchor_check.py` → exit 0（锚点 2567：OK 425 / 无从判断 414 / 上游不可核对 1728）。
  - 浏览器门（独占）：**96 passed / 0 failed（3.8m，`treeLoadMs=2056`、`openP95Ms=227`（预算 300）、`budgetVerdict=judged`）**。这一片动的是**模型侧**工具回包形状（交付物清单多 `scope`/`withheld` 两键），HTTP 那两条同名路由是 `backend/main.py` 里另一处实现，界面没有跟着变 ⇒ 这一格量到的是"没有回归"，不是"交付物面已按 POV 裁过"（后者仍属 OPEN-008 那批作者面材料）。
- 未做 / 风险 / 阻塞：
  - OPEN-020 剩 21 格未证；`get_story_rules`（四份设定全文）与 card sets / audits 那批仍要作者裁用途（OPEN-008）。
  - `_filter_embedded_json` 只认"整格是一段 JSON"这一种夹带；把正文塞进**非 JSON 的自由文本**
    （例如差分行里一句"预检摘要：…"）这一层还是看不见 —— 这一格按未证留在案上，不装作已覆盖。
- 退出条件逐项结论：本条压掉 OPEN-020 两格并新量出一格（另记 OPEN-021），
  K04/K06 阶段验收仍不关闭；K07 其余条款不受本条影响。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令：保留并发未提交的文档编辑）。
- 下一步：OPEN-021 等裁；OPEN-020 剩 21 格里挑"这条路径端的是不是同一段正文"还能量得动的。

### DEV-20260926-033 — K06 片 10：审计与发现两条派生记录读路径，外加一层"整行嵌在别人快照里"的身份

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条（范围判定要覆盖所有进入模型的路径）。取号前重读尾部：最新一条是 DEV-20260926-032。
- 实测到的漏（先红两条，第三条是被清单表的反懒门连带量出来的）：
  ① `list_story_audits` 一次判定都没跑：POV 档读到**两次**审计，其中一次是对读者还没翻到的那一章下的；
  ② 更要紧的是每一行审计都嵌着 `report.context.entities` / `.facts` / `.relationships` —— 那是**全项目**的记录快照，
     不是那一章的：未登场人物"示例人物丙"的名字、被挡事实的正文都从这一格回来（`get_story_entity`/`get_story_fact`
     那两条单条 getter 早就挡住了，绕这一条路整份能读）。
  ③ 夹具能造出真审计之后，清单表又报出 `diff_story_commit`：`diff.audits.added[0].report.context.*` 同样嵌着快照，
     而 `diff.findings.added[0].message` 里带着未披露章的标题 —— 这一格**第二把尺子读成"整条=[]"**：
     被挡那一章的 id 本来就出现在回包的 `withheld` 里（片 8 加的留痕豁免），于是"行还在"与"行被裁了、只留点名"
     在那张表上看不出区别。这不是豁免写错了，是**这张表量不了这种形状** ⇒ 另写一条按行本身判的判据（见下）。
- 修法（三层都只在"存储层说得出这一格是什么"时才判，不猜）：
  ① `#_records_inside` 认 `chapter_id`：有些行不报自己的身份，只说"我这行活在哪一章里"；
  ② `#_bare_record_types` + `#StoryStateStore.record_types_for_ids`：嵌着的整行**只有 `id` 没有 `type`**
     （审计快照端的就是存储层原始行），类型只能问存储层 —— 按 `fact_`/`ent_` 前缀猜会把实现细节写进判定，前缀一改判据就漂；
  ③ `#_audit_chapter_map`：发现行只写 `audit_id`，要跳回那一章才判得动；清单面与差分面共用这一跳。
  两条读路径（`#_list_story_audits`、`#_list_story_findings`）与差分（`#_scope_filter_diff`）都接上。
- 又一层"先加了没牙的守卫"，量出来就撤（这是 K06 这一路第二次，上一次是片 9 的 `chapter_ids`）：
  `_list_story_audits` 一开始既显式按 `chapter_id` 走 `#_scope_partition`，又跑一遍通用树过滤。
  反向抽查：撤掉显式那层，判据**仍是绿的**（通用层的 `chapter_id` 规则已经覆盖同一件事）⇒ 删掉显式那层，只留一处判定。
  留两层的代价不是重复劳动，是**以后只改一处就会不一致**。
- 一次操作事故（照实记，因为它差点留下一棵被改坏的树）：
  反向抽查脚本第一版在 `finally` 里 `sys.exit(0)` —— 那会**吞掉正在传播的异常**；
  同一次运行里写文件撞上 `OSError 22`（写入失败），于是后面的变异没跑，树上留下了半截变异
  （`_list_story_findings` 的闸被摘掉的状态）。发现方式只有两条：输出比预期少一格，以及 `grep -c` 找残留。
  改法：还原 → 脚本改成"还原放 `try/finally`、`finally` 里不 `exit`、写入带重试、锚点数不对就显式打'这一格没测到'"。
  与 `tests/` 里那条"插桩型判据要自己断言插桩真的触发了"同族：**变异型量具也要自己断言变异真的落上了**。
- 反向抽查（每层各撤一次，红在自己那一格）：
  E 撤"`chapter_id` 认身份" → 审计清单、差分审计**两条判据都红**，清单表也红（一层管三处）；
  F 撤"问存储层裸 id 的类型" → 快照那条红；H 撤"发现清单接闸" → 发现那条红；
  I 撤"差分里的发现绑回章" → 清单表红；G（显式 partition）**撤了仍绿 ⇒ 已删**。四格之后核 sha256 一致。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 4 条（`#test_an_audit_list_does_not_replay_a_chapter_the_reader_has_not_reached`、
    `#test_an_audit_snapshot_does_not_smuggle_in_records_the_reader_cannot_read`、
    `#test_a_finding_is_not_listed_for_an_audit_of_a_chapter_the_reader_has_not_reached`、
    `#test_a_commit_diff_does_not_print_an_audit_of_a_chapter_the_reader_has_not_reached`）。
    每条都带反向对照：允许那一章的审计/发现必须还在，**且**快照里示例人物/示例人物乙/已知事实/公开关系都还在
    —— 把整份 `context` 抹掉也能让前半句变绿，那不算判据。
  - `tests/test_agent_tool_scope.py` + `tests/test_tool_scope_inventory.py` → **31 passed**；
    清单分区 **22 有闸 / 3 只剩身份字段 / 19 未证**（原 20 / 3 / 21）。
  - 全量后端 A/B → **11 failed / 1366 passed / 12 skipped（246.20s）**，失败名与 -025/-027/-028/-030/-031 的 11 名逐条相同。
    这一片没再出现"回包形状变了撞坏既有判据"（片 9 有过一次），因为审计/发现两条的回包以前没人钉过形状。
  - `PYTHONPATH=tests … -p vaultguard`（动的两族 + 审阅 API + 审计整改）→ **43 passed**，`[vaultguard] clean`。
  - `scripts/docs_anchor_check.py` → exit 0。
  - 浏览器门（独占）：**96 passed / 0 failed（3.7m，`treeLoadMs=2054`、`openP95Ms=274`（预算 300）、`bigOpenP95Ms=216`、`keyFeedbackP95Ms=7.9`、`budgetVerdict=judged`）**。这一片动的是**模型侧**两条工具回包（审计、发现），前端读的是 HTTP 上那两条同名路由（`backend/main.py` 里另一处实现）⇒ 这一格量到的是"没有回归"，不是"作者面已按 POV 裁过"。`openP95` 从片 9 那趟的 227 抬到 274（同一份代码、同一个快窗口 `treeLoadMs≈2050`）——两档都在预算内，但这条按 OPEN-010 的口径只记读数、不记结论："这一格变慢了"要同窗口背靠背才成立。
- 未做 / 风险 / 阻塞：
  - 裁完之后 `report.context.fingerprint` 是**裁之前**算出来的哈希，不再对应回包里的内容 —— 已并入 OPEN-021 那一族（清单内的派生标量）。
  - `_filter_embedded_json` 只认"整格是一段 JSON"；把正文写进**自由文本**格子（如"预检摘要：…"）仍看不见。
  - OPEN-020 剩 19 格未证；`get_story_rules` 那批仍要作者裁用途（OPEN-008）。
- 退出条件逐项结论：本条压掉 OPEN-020 两格，并把"嵌在别人快照里的整行"这一类形状收进通用层
  （一处判定，三处生效）；K04/K06 阶段验收仍不关闭。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：OPEN-021 等裁；OPEN-020 剩 19 格里继续挑"这条路径端的是不是同一段正文"。

### DEV-20260926-034 — K06 片 11：Agent 记忆是另一条进模型的路，它引了什么就得跟着同一道判定走

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条（范围判定要覆盖**所有**进入模型的路径）。取号前重读尾部：最新一条是 DEV-20260926-033。
- 这一片的入口还是清单表自己：给 `_vault` 补上 Agent 记忆夹具（两条 active 长期记忆 + 一份工作记忆草稿）之后，
  反懒门与反证门同时报出新读数：
  ① `get_agent_memory` 从"量不到"变成**有闸**（POV 档整条挡下并点名）；
  ② `search_agent_memory` 的长期记忆半边挡住了，但 `short_term.content` 把整段未披露章正文原样带回；
  ③ 最要紧的一格：`get_current_context` 的身份泄漏读数从 1 个标记变成 2 个 —— 打包层的
     `sources[].excerpt` 里端着一整条**引了被挡事实的长期记忆**。
- 实测到的根因（不是"忘了接"，是"这条形状压根不在判定能看见的地方"）：
  `#context_prep._apply_scope` 只裁带 `row["record"]` 的行，而 Agent 记忆那类行的 `source_id` 是
  `agent-memory:<id>` —— `#_from_discovered` 那一处认不出它是可判记录，于是整行**绕过过滤**进包。
  工具面早就有 `#_memory_gate`（按记忆引用的记录判），两个面于是给出两个答案。
- 修法（把"一条记忆引了什么"这条规则收成一处，两个面共用）：
  ① `#memory_reference_records`（在 `#backend/agent_memory.py`）—— 唯一一处；工具面 `#_memory_gate` 与
     打包层 `#_apply_scope` 都改问它，不再各自解析 `source_refs`；
  ② `#AgentMemoryStore.context_sources` 把 `source_refs` 随记忆行一起交出去（此前只有 `memory_id`，
     打包层要判就得回查存储层）；
  ③ `#_apply_scope` 按引用裁记忆行：被挡时走 `#_omitted` 那一格 —— 只留元数据与理由，`excerpt` 清空；
  ④ 悬空引用（作者把那条记录删了）不交给判定：`#StoryStateStore.judgeable_records`（原先是
     `#_judgeable` 里的私有实现，现在提到存储层，工具面与打包层共用同一处），判不动的按自由文本同一格报。
- 一个我没有当场替作者决定的问题（另记 OPEN-022）：
  **工作记忆是一份自由文本，没有任何引用可判**。现状是"照样进包 + 明说判不动"，
  我在 `#_apply_scope` 里补了缺口 `scope_memory_free_prose`（"3 条判不动的记忆"这样的计数），
  但"要不要整份藏起来 / 只给指纹 / 按视角改写"是**处置**决策，不是判定缺失 ——
  藏起来会断掉模型自己的连续性，我不替作者选。判据只钉两件事：正文回来时**必须自报判不动**，
  以及读数钉到标记一级（`TEXT_LEAK_OPEN` 第四堆，改好了也会红，逼着回来改册）。
- 反向抽查五层（每层各撤一次，红在自己那一格）：
  M1 不先问哪些引用判得动 → 悬空引用那条红（一次打包被一条旧引用炸掉）；
  M2 不按引用裁记忆行 → 打包面那条红；M3 判不动的不数出来 → 两条红（自报那半格）；
  M4 引用规则给出空集（= 抽掉共用那一处）→ 打包面红 **且** 清单表两格红 ⇒ "一处规则、两个面"是真的量到的；
  M5 缺口清单里不安那一格 → 自报那条红。三文件还原后 sha256 逐个核过一致。
- 我自己写歪的一条判据（照实记）：先写成"被挡那条记忆的 id 不许出现在清单里"——
  实测它确实出现，但出现的是 `#_omitted` 那一格（`excerpt=""`、只带元数据与理由）。
  那是**留痕**，与 OPEN-019 同一格待裁，不是这条判据的对象；改成判"正文与摘录必须是空的 + 允许那条必须还带着摘录"，
  并把"id 还在"这件事显式写在注释里当已知边界，不装作量过了。
- 顺手记一条本机量具规矩（已写进项目 memory 第 36 项旁边）：这棵树里各文件的**行尾并不统一**
  （`backend/agent_memory.py` 工作树是 CRLF，`backend/agent_tools.py` 是 LF），
  变异脚本按 LF 锚点去匹配 CRLF 文件会得 0 命中 —— 命中数不是 1 时必须显式报"这一格没测到"，
  不许当成"没有变异可撤"。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 3 条（`tests/test_agent_context_scope.py`：打包按引用裁记忆、判不动必须自报、悬空引用不炸包）
    + 清单表新加的一格反证 `#test_pinned_text_leak_cells_are_exactly_the_measured_prose`。
  - `tests/test_agent_tool_scope.py` + 清单表 + 打包四族 → **53 passed**（`-p vaultguard` 同跑，`clean`）。
  - 全量后端 A/B → **11 failed / 1370 passed / 12 skipped（264.68s）**，
    失败名与 -025/-027/-028/-030/-031 的 11 名**逐条相同**（新增 0）。
  - 清单分区 **23 有闸 / 1 只剩身份字段 / 3 整段正文漏 / 17 未证**（原 22 / 3 / 19）。
  - 浏览器门（独占）：**95 passed / 1 failed（4.5m）—— 红的还是 perf 那一格（`展开文稿 P95`）**。这次没有拿「窗口漂」当解释，而是做了同窗口背靠背 A/B，四趟读数：① 整套（带本片的层）`treeLoadMs=4244 openP95=323` 红；② 单跑（带）`4251 / 404` 红；③ 单跑（把 `#_apply_scope` 里本片新加的那一步接掉）`2042 / 323` **仍红**；④ 单跑（还原）`4235 / 320` 红。⇒ **本片的改动被排除**（没有它那一层，这一格一样 323）。另两条口径要一起记下：a) 被测构建是同一份 —— `frontend/dist` 自 12:05 未变，`frontend/src` 没有任何文件比它新，所以 274→320 不是前端代码换过；b) 同一份报告里的负载温度计 `harnessWaitOneFrameMs` 从 14:21 那趟绿的 19 变成这几趟的 34/38/50，而快窗口（`treeLoadMs=2042`）里也红 ⇒ **「窗口慢」不再能单独解释这一格**，OPEN-010 里「绿的两次都在快窗口」那句读法要收窄。本条不放松阈值，也不把这一格判绿。
- 未做 / 风险 / 阻塞：
  - OPEN-022 等作者裁（自由文本载体的处置）；裁之前不动 `short_term.content` 的给法。
  - `agent_service.py` 那一处 `context_sources` 直接把记忆拼进 prompt，**不经过** `#_apply_scope`
    ⇒ 这条通道的记忆引用目前仍不受本片的裁剪；这一格按未证留在案上，下一片接着量。
  - OPEN-020 剩 17 格未证。
- 退出条件逐项结论：本条压掉 OPEN-020 一格、新开第四堆（3 格）并另记一格未证（agent_service 那条通道）；
  K04/K06 阶段验收仍不关闭。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：把 `agent_service` 那条记忆通道接到同一处判定上（同一规则，不是再抄一遍）；OPEN-022 等裁。

### DEV-20260926-035 — K06 片 12：运行时那段 Agent 记忆是第三条进模型的路，把它接到同一处判定上

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条（范围判定要覆盖所有进入模型的路径）；这一片的入口是上一条记录（DEV-20260926-034）
  里我自己按未证记名的那一格：「`agent_service` 那一处 `context_sources` 直接把记忆拼进 prompt，不经过 `_apply_scope`」。
- 实测（先红一条）：一条引了「视角人物不知道的事实」的 active 长期记忆，它的正文原样出现在**桩服务收到的 system 消息**里
  （`<agent-memory>` 段）。同一份材料在打包层（片 11 之后）是挡住的 ⇒ 同一句话两个面给出两个答案 ——
  与片 5（列表面）、片 10（审计快照）、片 11（打包层）是同一形状：不是忘了接某条规则，是**又多了一条没人管的路**。
- 修法（把重复的"组合"收掉，而不是再抄一遍）：
  ① `#partition_memory_sources`（`#backend/agent_memory.py`）= 「按一条记忆引用的记录判」这一组合的唯一一份；
     它组合的两条规则本身也各只有一处：引用怎么读 `#memory_reference_records`、悬空/不可判怎么滤
     `#StoryStateStore.judgeable_records`；
  ② 打包层 `#_apply_scope` 从"自己把 records 与 memory refs 混进一次判定"改成调它 ——
     片 11 那一段是我自己拼的组合，读的人看不出两堆材料从哪来，且规则一旦漂就要改两处；
  ③ 运行时那一侧（`#backend/agent_service.py`）调用它，并把「挡了几条 / 几条判不动」写成一条
     `memory_scope` 事件（与 `history_scope` 同一形状，`status=withheld|reported`）。
- 一条自我约束（值得单独记）：我一开始只往 `memory_snapshot` 里加了两个计数字段，
  然后发现**没有任何判据读得到它** —— 那份快照只活在内存里的 `AgentToolContext`，
  回合结束就没了。那等于交一件"材料"而不是一条"证据"。要么让它事后可读（事件），要么别加。
  于是补了 ③ 与端到端那条判据里的四句断言。
- 反向抽查三格（各撤一次，红在自己那一格；跑完 grep 残留 = 无，两文件 sha256 与开跑前一致）：
  N1 运行时不接判定 → 端到端那条红（正文回到发给模型的体里）；
  N2 那条事件不安 → 端到端那条红（断言读不到 `memory_scope`）；
  N3 共用那一处不判引用 → 打包两条红 ⇒ 片 11 的成果没有因为这次重构掉牙。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 1 条端到端（`tests/test_agent_history_scope.py#test_a_pov_turn_does_not_receive_memory_it_cannot_be_told_about`）：
    除"被挡那条不许出现"之外还钉了反向对照 —— **允许那条记忆的正文必须在发给模型的体里**（否则整段不发也算绿）；
    事件必须点名被引那条 `record_id`、必须带 `agent-memory:` 的来源、必须**不含**被挡正文、
    且工作记忆必须被计成 `unjudged_prose ≥ 1`。
  - `tests/test_agent_history_scope.py` + `tests/test_agent_context_scope.py` + `tests/test_agent_memory.py` → **27 passed**；
    再加清单表一族并开 `-p vaultguard` → **33 passed**，`[vaultguard] clean`。
  - 全量后端 A/B → **11 failed / 1371 passed / 12 skipped（284.92s）**，失败名与基线 11 名**逐条相同**（新增 0）。
  - `scripts/docs_anchor_check.py` → exit 0。
  - 浏览器门（独占）：**95 passed / 1 failed（4.8m）** —— 红的仍是 perf 那一格（`展开文稿 P95 349ms > 300ms`，`treeLoadMs=4237`、`harnessWaitOneFrameMs=40`、`keyFeedbackP95=18`）。这一格自片 11 起连红五趟且与本片的改动无关（片 11 已做过同窗口背靠背 A/B：把那一步接掉读数一样 323），本片的改动同样不在文档打开那条路径上；除它以外 95 格全绿，**含 `agent-runtime` 那一族**（本片动的正是运行时回合的组装：记忆段少了被挡那条，回合仍能跑完）。阈值不动、不判绿，OPEN-010 继续挂着。
- 未做 / 风险 / 阻塞：
  - OPEN-022 仍未裁：这一片把自由文本的**计数**报进事件与缺口，但照旧发出去 —— 处置不是我能替作者定的。
  - `partition_memory_sources` 现在被打包层与运行时各调一次；同一次回合里两条路径都会判同一批记忆（幂等，但多一次判定）。
    收口成"一次判完传给下一层"要动回合的数据流，本轮不做，先记在这里。
  - OPEN-020 剩 17 格未证；第四堆那 3 格（整段正文漏）等 OPEN-022。
- 退出条件逐项结论：K06 §5.2 那句「都要携带同一任务范围」现在覆盖到**运行时记忆段**这一条路；
  阶段验收仍不关闭（第四堆与 17 格未证在案）。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：OPEN-022 等裁；OPEN-020 剩 17 格继续按"这条路径端的是不是同一段正文"往下压。

### DEV-20260926-036 — K06 片 13：给清单表加第二种载体（作者的设定文档），六格按实测重钉

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条（覆盖所有进入模型的路径）。入口是清单表里挂了三轮的那一格：
  `get_story_rules` 在册写的是"量不到"（`_BLIND_NO_MARKER`），但它端的是**四份规则文档的全文**。
- 做法（这一片**不动产品代码**，只加长量具）：
  ① 给 `tests/test_tool_scope_inventory.py` 的夹具补两份能解析出条目的设定文档（`人物.md` / `世界.md`），
     并给它**自己的标记** `设定文档的正文`；
  ② 按实测把钉子搬到四堆里，搬完分区从 23 / 1 / 3 / 17 变成 **21 有闸 / 1 只剩身份字段 / 6 整段正文漏 / 16 未证**。
- 实测到的读数（POV 档，同一座库）：
  - `get_story_rules`：整份端出（`设定文档的正文` + `未登场人物的名字`）—— 从未证堆进第四堆；
  - `search_files`、`search_story_context`：**从 GATED 搬出来**。这两格要说清楚，
    它们的"章节文件"那半仍然挡住（在册读数里**没有**章节标记），漏的只有设定文档那半；
  - `get_current_context`、`preview_story_context`：各多出一个 `设定文档的正文` 标记（打包层把规则条目当证据选了进来）。
- 为什么这一片不顺手把设定文档也挡掉（不是偷懒，是没有判定可问）：
  规则文档不是 `SCOPE_RECORD_TYPES` 里的记录，也没有披露轴 —— K03 那两条轴挂在 entity / chapter / thread 上，
  作者写的"示例人物丙是示例人物的父亲"这种设定条目今天**没有任何一条 `visibility`/认知/披露记录**可以对上。
  要挡它就等于**新造一条判定**（"设定文档按不按读者进度发"），那是处置问题，与 OPEN-022 同一族，等作者裁；
  本轮不做的事：拿字段名或关键词猜哪条设定算剧透，也不为了少一格红去放宽阈值。
- 一条方法论收获（值得单独记，它是"别写存在性断言"那个老错的新形状）：
  同一个工具、两种载体时，共用一个标记只会留下一个"漏"字 ——
  读的人分不清"章节那半到底挡没挡住"。所以新载体必须带**自己的标记**，
  在册读数才能同时说出"这半挡住了、那半没判定"。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `tests/test_tool_scope_inventory.py` → **6 passed**；再并 `tests/test_agent_tool_scope.py` +
    `tests/test_agent_context_scope.py` → **38 passed**。
  - 全量后端 A/B → **11 failed / 1371 passed / 12 skipped（280.67s）**，失败名与基线 11 名**逐条相同**（新增 0）。
  - `PYTHONPATH=tests … -p vaultguard`（清单表 + 工具面）→ **32 passed**，`[vaultguard] clean`。
  - 浏览器门：**本片没有产品代码改动**（只改测试夹具与在册钉子），未重跑；
    同一批产品代码的上一趟（片 12 之后）是 **95 passed / 1 failed**，红的仍是 perf 那一格
    （片 11 已用同窗口背靠背 A/B 把它与本线的改动分开）。
- 未做 / 风险 / 阻塞：
  - OPEN-022 现在罩着**两种**载体：Agent 工作记忆的自由文本、作者的规则文档全文。两者都不是"闸没接"，是"没有判定可对"。
  - OPEN-020 剩 16 格未证；其中 `get_story_project` / `list_story_commits` 这类"端的是结构化字段"的，
    下一轮要么加**第三种标记**（比如把某条设定写进项目元数据），要么如实继续按未证记名。
- 退出条件逐项结论：K06 §6 的"全入口"这一格，从今天起**不再把规则文档算作已覆盖**；
  阶段验收仍不关闭（第四堆 6 格 + 未证 16 格在案）。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：OPEN-022 等裁；裁之后再决定规则文档要不要进披露轴。

### DEV-20260926-037 — OPEN-010：把"语境"变成判定条件的第一个候选量被实测证伪；顺带记两处我自己弄坏又修回的东西

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：OPEN-010 未完成的那一半（作者 2026-09-25 口径：等停当条件，并在负载下明说"未判"）；
  本条同时**收窄** DEV-20260926-031/034 里我自己写下的"窗口漂移"那句话（规则 5：不静默改写，新记录 + 指回去）。
- 做了什么（一个假设，量到就被推翻）：
  把 `harnessWaitOneFrameMs`（页内一帧往返）改成**开跑前的静窗条件**：
  采样到 ≤25ms 才判预算，等不到就 `withheld` 并在注解里写"这一格未判"（仍按上限硬判，不放宽阈值）。
  阈值来源是同一天同一份 `frontend/dist`：绿的趟这项 19/21ms，红的五趟 34/38/40/49/50ms。
- 三组实测把它推翻了：
  ① **代理量选错了时刻**：加了静窗之后，两趟的起始一帧是 10ms / 13ms / 19ms（完全"安静"），
     同一趟**结束时**同一测量是 33 / 35 / 40ms —— 它跟着这趟跑自身走高，是**结果不是原因**，
     当不了先行条件。
  ② **机器不忙**：另起一个采样器（`os.cpus()` 增量，500ms 一次，313 个样本）与红的 perf 趟同时跑，
     全机忙率中位 **8.4%**、p90 12.6%、最大 21.9%（32 核），可用内存中位 15.3GB。
     ⇒ 之前几轮把这一格的红归到"机器窗口慢"，至少**并发负载**这一支不成立了。
  ③ **两个数不是同一个原因**：`openP95` 在快窗与慢窗里稳定 320–358（同一天绿趟是 274），
     而 `treeLoadMs` 在同一批趟里 2042 ↔ 4282 摆动。把静窗接掉再跑，`openP95` 仍是 323（片 11 的 A/B）
     ⇒ 文档打开那一档的退化与树加载的摆动不同源，也和本线改动无关。
- 还有一处**新的红法**（同一格换了断言）：还原门之后这一趟不是红在预算，而是红在
  `expect(treeitem /十万字草稿/).toBeVisible()` 5s 超时（种子写进去了、树里没等到）——
  与 DEV-20260926-031 记的那趟（`treeLoadMs=4239` 时"等树里出现十万字那份稿"超时）同一形状。
  这一格现在是**两种红交替出现**，不是稳定的"超预算"。
- 处置：**没有把静窗这套留在树上**。它实测判不出该判的场合，留着就是"看着有安全网、其实没有"，
  而且会把真退化降成 `withheld`。改动全部还原，`npm run typecheck` 通过、门重跑 **95 passed / 1 failed**
  （红的就是这一格），报告里 `quietWindow*` 字段为 0 次。
- 两处我自己造成的损伤（照实记，因为都**没有第一时间发现**）：
  ① 还原时用 Python 切片 `t[:start] + t[end:]` 删助手块，把**不属于我加的那段**也切掉了
  （`api` / `vault` / `ORIGIN` / `project` 的声明），症状是 typecheck 三条 `Cannot find name`。
  靠类型检查抓到、按用法补回声明块。**教训**：删代码要按锚点成对删（`replace` 到明确结尾），
  不要用行号/索引切片；切片前也该先落一份字节备份。
  ② 我给 `perf-budget.spec.ts` 动手前**没有字节快照**，而那本身是作者/Codex 未提交的在制品
  （`startIsolatedBackend` 那套隔离改造就在同一个文件里）。所以我只能声明：
  "逐块还原 + typecheck 通过 + 门跑通"，**不能**声称与我动手前逐字节相同。
  以后动别人的在制品之前，先 `cp` 一份到 Temp 并把 sha256 记进当轮日志。
- 验证命令 / 环境 / 结果（Windows，独占跑门）：
  - `npm --prefix frontend run typecheck` → 干净（补回声明块之后）。
  - 浏览器门（还原后，整套独占）→ **95 passed / 1 failed（4.4m）**；失败是 perf 那一格，
    换成了树里等不到 `十万字草稿`（`treeLoadMs=4229`）。
  - perf 单跑（带静窗的两趟）→ `quietWindowFrameMs=13 / 10`、`openP95Ms=351 / 334`，两趟都 `budgetVerdict:"judged"`
    且都红在预算上 ⇒ 静窗条件对这两趟**没有任何过滤作用**。
  - 采样器：313 个样本，忙率中位 8.4% / p90 12.6% / max 21.9%（32 核），free 内存中位 15.27GB。
- 未做 / 风险 / 阻塞：
  - OPEN-010 **不结案**，且现在方向变了：剩下的候选解释不再是"并发负载"，而是
    ①工作树里**非本线**的并发改动（`backend/main.py`、`story_knowledge.py` 等，作者/Codex 在制品，
    我不动也不替它们定论）；②Windows 侧的扫描/调度（Defender 对 1000 文件新 vault 的首扫这类）；
    ③渲染侧的真实退化。要分清这三者需要**按文件 bisect 的工作树**，那要作者点头才做（会动到在制品）。
  - 这一格在 CI 里没有等价信号（本地门未接 CI），所以 K04/K06 任何"门禁全绿"的说法都不成立。
- 退出条件逐项结论：本条不推进任何一格的验收，它**收窄**了一条已经写歪的归因（窗口/负载），
  并把门恢复到本线动手前的形状。
- 提交或未提交状态：**未 stage、未推送**；`frontend/browser-tests/perf-budget.spec.ts` 已按上述方式还原，
  作者/Codex 的在制品（隔离改造那部分）保留。
- 下一步：要么按作者许可做工作树 bisect 归因，要么这一格继续以"红/未判都写清读数"的方式跑下去。

### DEV-20260926-038 — K06 片 15：挂起的提案里就是"将要写进正典的那一份正文"，它也得过同一道闸

- 日期 / 实施者：2026-09-26，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条（覆盖所有进入模型的路径）+ 第 2 条那条"版本由服务端生成、逐入口核实不类推"的口径。
  取号前重读尾部：最新一条是 DEV-20260926-037。
- 实测到的（先红）：`list_pending_proposals` 一次判定都没跑。作者用 `stage_chapter_change` 给
  **读者还没翻到的那一章**挂了一份新稿之后，POV 档读清单会拿到
  `payload.changes.content`（整份新稿）+ `before`（那一章的整行，含标题与 `note_path`）；
  `stage_fact_change` 那条被挡事实的新值同理在 `payload.changes.object_value` 里。
  这条通道比读工具更早：**改动还没发生，正文已经进了模型输入**。
- 一处身份规则要补：提案表没有 `chapter_id` 列，被动的记录身份**写在 `payload` 里**
  （`payload.chapter_id`、`payload.fact_id`，`affected` 里也带）。
  `#_records_inside` 原来只认 `chapter_id` 一个键，现在认 `SCOPE_RECORD_TYPES` 里那些类型名拼出来的
  **完整键名**（`fact_id` / `entity_id` / `relationship_id` / `thread_id` …）。
  这不是按 id 前缀猜类型（那层在片 9/10 已按实测撤掉过），而是键名自己说了它是哪一类记录；
  只匹配完整键名，所以 `subject_entity_id` / `pov_entity_id` / `viewer_entity_id` 这些"引用别人的字段"不会被误当成身份。
- 修法：`#_list_pending_proposals` 走 `#_scope_filter_tree`，回包带 `scope`/`withheld` 信封（与片 5/9/10 同一形状）。
- 一处既有判据跟着改形状（与片 9 同一类，不是放松）：
  `tests/test_agent_rebuild.py#test_registered_story_tools_read_project_scoped_state` 原来钉
  "提案清单恰好等于 `{"project_id", "proposals": []}`" ⇒ 改成同时断言 `proposals == []` **且** `withheld == []`。
  这条又是**全量跑抓出来的唯一新红**（12 名 vs 基线 11 名），我自己先写的判据里没料到。
- 反向抽查（两层各撤一次，红在自己那一格）：
  P1 撤"按键名认身份" → 提案那条判据红（被挡事实的新值回来）；
  P2 撤"清单接闸" → 同一条红，且清单表 `test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows` 也红。
  跑完还原并核 sha256 一致、残留为无。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 2 条（`#test_a_pending_proposal_does_not_hand_over_material_the_reader_cannot_read`
    与作者档那条 `#test_a_pending_proposal_is_still_listed_in_full_for_the_author`）：
    POV 档挡下两份提案、留出已披露那一章的提案当反向对照；作者档必须三份都读得到（挡住只发生在 POV）。
  - `tests/test_agent_tool_scope.py` + 清单表 → **34 passed**；`-p vaultguard` 同跑 → `[vaultguard] clean`。
  - 清单分区 **22 有闸 / 1 只剩身份字段 / 6 整段正文漏 / 15 未证**（原 21 / 1 / 6 / 16）。
  - 全量后端 A/B → **11 failed / 1373 passed / 12 skipped（239.82s）**，失败名与基线 11 名**逐条相同**。
  - 浏览器门（独占）：**96 passed / 0 failed（3.5m）** —— 连 perf 那一格都绿了（`openP95Ms=189`、`treeLoadMs=2038`、`keyFeedbackP95=7.5`、`harnessWaitOneFrameMs=22`、`budgetVerdict=judged`）。这条读数顺带**反驳了 DEV-20260926-037 里我写的一句**：那句说『快窗口里这一格也红』（凭一趟 `treeLoadMs=2042 / openP95=323`），而这趟是快窗 + 更低的 `openP95`。合起来看这一格是**双峰摆动**（同日读数 189 / 227 / 274 / 320 / 323 / 334 / 349 / 351 / 358），不是稳定超预算，也不是 `treeLoadMs` 单独能解释的 —— 见下面 OPEN-010 又收窄的那句。
- 未做 / 风险 / 阻塞：
  - `list_pending_proposals` 的 `limit` 先切后滤（先取前 N 条再挡），所以 POV 档可能在被挡之后**少于** N 条。
    这与其余清单面同源（片 5 就记过一次），要正确得改成"过滤后再截断"，那要动 store 的取数接口 —— 本轮不做，先记名。
  - 其他提案种类（`stage_entity_change` / `stage_relationship_change` / `stage_story_draft_candidate` …）
    现在都能被键名规则认出来，但**只有章节与事实两种我实测过**；其余按未证留在案上，不类推为已覆盖。
  - OPEN-020 剩 15 格未证。
- 退出条件逐项结论：K06 §5.2 那句"携带同一任务范围"多覆盖一条入口（提案清单）；阶段验收仍不关闭。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：把"先切后滤"那一格改成过滤后截断（要动取数接口，单独一片）；OPEN-020 剩 15 格。

### DEV-20260927-001 — K06 片 16：清单面八格改成"先判后切"，被挡的那一行不再占掉可给那一行的名额

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条（覆盖所有进入模型的路径）；DEV-20260926-038 的"下一步"点名的那一格；任务 #37（承 #26）。
  取号前重读尾部：最新一条是 DEV-20260926-038，20260927 还没有人写过。
- 实测到的（先红，读数都在判据里）：八张清单表都写成 `store.list_*()[: args.limit]` 之后才过范围闸，
  两件事同时错。① 窗口里被挡的行把名额吃掉：`limit=1` 且那一条被挡时，POV 档拿到**空列表**
  （事实/章节/关系/伏线/提案/发现/审计七格各是"该给 1 条给了 0 条"，人物表是"2 格里只给 1 条"），
  而这些工具**没有 offset**，模型没有任何办法把窗口外那一条可给的行问回来 —— 它只能把"没读到"当成"没有"。
  ② `withheld` 因此只点名窗口内被挡的那几条，回包读起来像"这一趟能问的都问过了"。
  另有一格同族：窗口 5 格、表里 21 条（最前 1 条被挡）时只给回 4 条。
- 一处旧结论按实测收窄（更正 DEV-20260926-038 里我自己写的一句，不静默改）：那条说这一格"要动 store 的取数接口"。
  实际八处里**只有两处**要动：`backend/story_state.py#list_entities` 与 `backend/story_review.py#list_audits`
  把 `limit` 下推进了 SQL；其余六张表（章节/事实/关系/伏线/发现/提案）本来就把整表取回内存再切，
  改成先判后切不需要动取数层。
- 修法：一份 `backend/agent_tool_scope.py#_scope_window` 说一条顺序规则 —— 一页判一次，**凑满名额就停**。
  为什么不一次判完整表：`filter_records_for_scope` 对每条记录要开好几次查询，本机实测
  1.18 ms/条（20/50/200/500 条 → 23.8 / 58.9 / 236.4 / 604.3 ms。这一趟是临时量具：直接对 `filter_records_for_scope` 计时，没入库，也没有进 `scripts/`，所以这几个数是本机读数，不可跨机复现），
  几百行的表会把一次清单调用拖到几百毫秒。绑在 `limit` 上才是可负担的；只有真被挡下行时才继续往下走。
  作者档走快路径（一次判定都不跑）。回包形状**一个字段都没加**，所以这轮没有形状钉要改。
- 一处实测把"看着像安全网"的东西逼出来：MX6（把 `list_audits` 的 offset 绑成 0）跑起来不是红，是**挂住**——
  取数层不走而窗口填不满就是死循环，`agent_service` 这条链上没有单工具超时兜着。
  于是 `#_scope_window` 加了"这一页与上一页相同就停"那半个条件，并配 `tests/test_agent_tool_scope.py#test_a_fetcher_that_never_advances_cannot_hang_the_window_walk`
  （那个 `assert len(pages) <= 20` 是故意放在取数函数里的：少停当条件时这条要**红**，不要**挂**）。
- 一处判据被反向抽查证伪（同轮内自己修的）：我先写的"作者档那一格判定都不该跑"是**无牙**的 ——
  MX3 撤掉快路径后它照样绿，因为短路发生在 `#_scope_partition` 里面，量不到外层这一支。
  换成能分辨的那一问：作者档不许为判定去调 `#_audit_chapter_map`（`test_the_author_arm_never_enters_the_scope_walk`，
  带 POV 档确实要问一次的反向对照，免得整条判据只是 spy 没生效）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 11 条（八格各一条 + 窗口代价 + 停当条件 + 作者档快路径）先红：红读数见上；修后 `tests/test_agent_tool_scope.py` 38 条全绿。
  - `tests/test_story_state.py` + `tests/test_review_backup.py` 各补 1 条取数层 offset 判据（翻页不重不漏、只给 offset 那一支、负数报错）。
  - 四套同跑（scope / 清单表 / story_state / review-backup）→ **67 passed**；`-p vaultguard` 同跑 → `[vaultguard] clean`。
  - K06 相关六套（rebuild / context_scope / history_scope / memory_scope / memory / story_api）→ 3 failed 全部与基线同名（Windows 符号链接与 bash 环境那三格），82 passed。
  - 全量后端 A/B → **11 failed / 1386 passed / 12 skipped（244.59s）**，失败名与基线 11 名**逐条相同**；绿的一侧 +13，正好是本轮新增判据数。
  - 反向抽查七处各有牙（每处只红在自己那一格，跑完 sha256 与基线一致）：
    MX1 整表判完再切 → 只红"窗口代价"那条；MX2 退回先切后滤 → 九条齐红；MX3 撤作者档快路径 → 红在 `_audit_chapter_map` 那一问；
    MX4 存储层忽略 offset → 人物格 + 取数层格；MX5 `LIMIT -1 OFFSET` 那一支改坏 → 取数层格；
    MX6 审计忽略 offset → 审计格 + 取数层格（加了停当条件之后才从"挂"变成"红"）；MX7 撤停当条件 → 红在"不许挂"那条。
  - 清单分区不变：**22 有闸 / 1 只剩身份字段 / 6 整段正文漏 / 15 未证**（这一片修的是"给了几行"，不是"挡不挡"）。
  - 浏览器门（独占，`STORYIDE_PYTHON='.venv\Scripts\python.exe'`）：**96 passed / 0 failed（3.5m）**。
    单跑 perf 两格另取读数：`treeLoadMs=2046`、`openP95Ms=196`、`bigOpenP95Ms=168`、`keyFeedbackP95=9.2`、
    `harnessWaitOneFrameMs=27`、`controlSmallDocP95Ms=0.8`、`budgetVerdict=judged` —— OPEN-010 那句"双峰摆动"再添一个绿点（196）。
- 未做 / 风险 / 阻塞：
  - **同一族还剩 5 处**：`#_search_story`、`#_find_story_semantic_references`、`#_list_story_deliveries`、
    `#_search_agent_memory`、`#_search_story_context` —— 这五处的 `limit` 下推进了各自的取数层
    （`store.search_story` / `find_story_references` / `NarrativeStore.list_deliveries` / `AgentMemoryStore.search` /
    `retrieve_story_context`），改成先判后切要一处一处给取数层补 offset（或让它按"够填满窗口"取），下一片单独做。
  - 最坏情况的代价没变：库里几千条且**几乎全被挡**时，填满不了窗口就得走完，判完整表约 1.2 ms/条。
    没有加"最多判 N 条"的闸，因为那种闸会把这轮刚修掉的缺陷以"少给且不说"的形式带回来；
    要压这一格该压的是判定本身（`filter_records_for_scope` 逐条开查询那一层批量掉），单独一片做并先量。
  - 走窗口时停在第几页之外的事没写进回包：`withheld` 只覆盖走过的行。这与 `limit` 本身"还有更多"的含义一致，
    但"窗口填满即停"与"表已走完"两种停在模型侧不可分辨 —— 要不要显式声明属 OPEN-019/OPEN-021 那一族（留痕留到多细），不自己定。
  - `list_story_card_sets` / `list_story_narrative_runs` / `list_story_setting_candidates` / `list_story_commits` 的截断同样在闸之前，
    但这几面本来就没接闸（登记在未证堆），不在本族范围。
- 退出条件逐项结论：K06 §5.2"携带同一任务范围"这句多了一条**给足名额**的保证（八张表）；阶段验收仍不关闭（5 处同族未做 + OPEN-020 剩 15 格未证 + 三格判不动等裁）。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）；`git diff --cached` 为空。
- 下一步：把上面那 5 处按同一份 `#_scope_window` 收掉（先给取数层补 offset，一处一片判据）；OPEN-020 仍剩 15 格。

### DEV-20260927-002 — K06 片 17：检索与派生三条读路径也改成先判后切；第四处按实测排除

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：作者 2026-09-25 第 4 条；DEV-20260927-001 的"下一步"点名的 5 处；任务 #38。
  取号前重读尾部：最新一条是 DEV-20260927-001。
- 实测到的（先红）：`search_story` / `find_story_semantic_references` / `search_agent_memory` 三处仍是
  "先按 `limit` 切，再过范围闸"，被挡的行占掉可给行的名额 —— 三格都是 `limit=1` 且窗口内那条被挡时
  POV 档拿到空列表（红读数分别在各条判据的第一句里）。这三处的 `limit` 是下推进**各自取数层**的，
  所以"往下走一格"要先给取数层 `offset`。
- 一处**按实测排除**（不写成为数）：`list_story_deliveries` 量不出这一格。交付物那一行自己不写着章节身份
  （`included_chapter_ids` / `chapter_order` 是列表里的裸串，`#_records_inside` 不认），
  闸只会裁它内嵌的 `preflight.chapters` ⇒ 外层行永远不会被挡下 ⇒ "被挡的行占名额"在这格不成立。
  实测读数：两份交付物在 POV 档都在（各自裁掉嵌进去的那一章），所以这一格不动代码，只记名。
  顺带确认：裁完之后 `chapter_order` / `included_chapter_ids` 里仍留着被挡那一章的路径与 id ——
  这正是 OPEN-021 已登记的那格悬空指涉，不另开新格。
- 另一处**按结构排除并留证据**：`search_story_context` 的 `limit` 不是"这一页几条"，
  而是 `backend/story_rag.py#retrieve_story_context` 里那个 `effective_limit`，同时喂五处
  （笔记检索、其内部的 `search_story`、hybrid 扩展、reranker 输入、`trace.*result_count`）。
  在那里改成先判后切等于改 trace 与预算的语义，要单独一片并先量预算侧 —— 本轮不做。
- 修法：三处取数层各加一个 `offset`（`backend/story_state.py#search_story`、
  `backend/story_semantics.py#find_story_references`、`backend/agent_memory.py#search`），
  三处工具侧统一走片 16 那份 `#_scope_window`。排序稳定性逐处写明理由：检索列是四张表按各自排序键拼出来的
  确定顺序，指认按 `list_chapters()` 逐章抽，记忆列按 `score` 倒排 + 稳定排序（同分保持取数顺序）。
  `#_memory_gate` 那份"判不动的散文"计数改成按页累加（跨页不重复、不丢）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新增 6 条判据：三格工具面各一条（先红后绿，窗口大小从作者档实测顺序里量）
    + 三处取数层各一条（翻页不重不漏、走完为空、负数 `offset` 报错）。
    `tests/test_agent_tool_scope.py` 42 条全绿。
  - 十一套同跑（scope / 清单表 / memory / memory_scope / semantics / story_state / context_scope /
    history_scope / rebuild / context_prep_service / context_budget）→ **3 failed / 160 passed**，
    3 名全与基线同名（Windows 符号链接与 bash 那三格）。
  - 全量后端 A/B → **11 failed / 1392 passed / 12 skipped（246.79s）**，失败名与基线 11 名逐条相同；
    绿的一侧比片 16 那次 +6，正好是本轮新增判据数。`-p vaultguard` 同跑 → clean。`git diff --cached` 为空。
  - 清单分区不变：22 / 1 / 6 / 15（这三面本来就在册，本轮改的是"给几行"）。
  - 反向抽查六处各有牙（P1–P3 撤工具侧 offset、P4–P6 撤取数层 offset，每处只红在自己那两格，跑完 sha256 一致）：
    P1 → `test_a_blocked_search_hit…`；P2 → `test_a_blocked_reference…`；P3 → `test_a_blocked_memory…`；
    P4/P5/P6 → 各自那两格（工具面 + 取数层）。
  - **量具本身的一处假绿（记进 Windows 跑门那一册）**：P2 第一次跑成"绿（无牙！）"，手工复现同一个改动却是红。
    根因是 `__pycache__` 认新只看 `(int 秒级 mtime, size)` —— 相邻两轮改动**同为 −2 字节**又落在同一秒里，
    于是 pytest 复用了上一轮（P1 那份）的 .pyc，量到的不是盘上那份代码。
    修的是跑法不是代码：反向抽查的子进程一律带 `PYTHONDONTWRITEBYTECODE=1`，并在写完后回读盘上文本核对
    （"锚点命中 1"只证明匹配唯一，不证明落盘）。加固后重跑：片 16 的 MX1/2/4/5/7 与片 17 的 P1–P6 全部为红。
- 未做 / 风险 / 阻塞：
  - `search_story_context` 那一处仍先切后滤，理由与证据在上面（要连同 RAG 预算与 trace 语义一起改）。
  - 三处取数层的 `offset` 是新公开参数，只有各自的判据在钉；HTTP 面没有暴露 offset，界面侧不受影响。
  - OPEN-020 仍剩 15 格未证；本轮三格仍在 GATED 堆，只是"给足名额"这句更强了一点。
- 退出条件逐项结论：K06 §5.2"携带同一任务范围"这句多覆盖三条检索/派生入口的名额语义；阶段验收仍不关闭。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：`search_story_context` 与 RAG 预算/trace 一起判（先量再动）；OPEN-020 那 15 格按表继续压。

### DEV-20260927-003 — K06 片 18：这一格是尺子修对了才红的那一格（`relationship_id` 这类身份键）

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #26（OPEN-020 逐格压）与 #39；作者 2026-09-25 第 4 条（覆盖所有进入模型的路径）。
  取号前重读尾部：最新一条是 DEV-20260927-002。
- 起点不是"再压一格"，是**问量具自己有没有漏看**：片 17 之后我把清单表那 15 格逐格扫了一遍
  （临时量具，扫三样：记录 id、记录自己写着的名字/标题/正文/路径、工作区文件与目录名），
  想分出一堆"这一格端的根本不是故事材料"。分出来的同时撞见另一件事：
  `list_story_diagnostics` 的一行写着 `relationship_id`，值就是那条**被挡关系**的 id
  （实测路径 `$.diagnostics[0].relationship_id`，同一条消息还说它"缺证据"）。
- 为什么此前一直绿：清单表的第二把尺子只认 `id` / `record_id` / `chapter_id` 三种键，
  而生产侧片 15 已经认"`SCOPE_RECORD_TYPES` 里那些类型名拼出来的完整键名"（`fact_id` / `chapter_id` / …）。
  **量具没跟上生产规则**，于是这一格被记成"两把尺子都问不到"，在未证堆里绿色通过了一段时间。
  把尺子扩到同一族键名之后，它当场红 —— 这一格是被量出来的，不是我猜的。
- 修法：`backend/agent_tool_story_reads.py#_list_story_diagnostics` 走片 16 那份 `#_scope_window` +
  `#_scope_filter_tree`（诊断行没有自己的记录身份，身份在它引用的那条记录上），
  回包加 `scope`/`withheld` 信封；`tests/test_tool_scope_inventory.py#_blocked_rows` 扩那一族键名；
  `tests/test_agent_rebuild.py#test_registered_story_tools_read_project_scoped_state`
  里诊断那一格**改严**（原来只钉 `project_id`，现在钉作者档 `withheld == []` 且 `filtered is False`）——
  与前两轮同类，是收紧不是放松。
- 顺带把未证堆那 14 格逐格写成**各自的实测读数**（原来两条笼统原因会把三种不同情况混成一堆：
  "端的是运行环境/词表"、"这一趟空读数"、"调用直接 `ValidationError`"）。
  其中一处是更正旧读数：`get_story_narrative_run` 此前挂在"回包不含标记字符串"，
  实测它根本没被调用起来（缺夹具参数 → `ValidationError`）—— 按记录规则 5 在这里点名，不静默改。
  另有两格按实测**不能算与库无关**，只是本轮夹具碰巧干净：
  `list_skills`（工作区可自带四处 skills 目录，本轮只有 builtin 技能）、
  `get_story_project`（回包带项目行 `name`/`description`，作者自由文本=又一个载体，本轮是默认值）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 先红：撤闸形状下 POV 档读得到被挡关系的 id（判据第一句红）；作者档那条红在 `KeyError: withheld`。
  - 修后：`tests/test_tool_scope_inventory.py` + `tests/test_agent_tool_scope.py` + `tests/test_agent_rebuild.py`
    → 3 failed（全名与基线同：Windows 符号链接与 bash 那三格）/ 83 passed。
  - 全量后端 A/B → **11 failed / 1394 passed / 12 skipped（245.24s）**，失败名与基线 11 名逐条相同；
    绿的一侧 +2 正是本轮两条新判据。`-p vaultguard` clean；清单分区 **23 有闸 / 1 只剩身份字段 / 6 整段正文漏 / 14 未证**。
  - 反向抽查（子进程一律 `PYTHONDONTWRITEBYTECODE=1`，见 DEV-20260927-002 那条假绿）：
    D1 撤诊断闸 → 三条红（两条工具面判据 + 清单表那条 GATED 门）；
    D2 撤生产侧"按键名认身份" → 两条红（同一格换了根因）；
    D3 撤量具的键名扩展 → **绿**，这是预期的：撤掉之后就是片 18 之前那个盲区状态，
    它的牙只能由"引入那一刻该格从绿变红"来证明（已记在上面），不能拿"撤掉后不再报警"当无牙的把柄。
  - 本轮**没重跑浏览器门**：改的是模型侧读工具与量具，前端产物与 HTTP 面没动；
    上一轮（片 17 之后）那次是 96 passed / 0 failed。
- 未做 / 风险 / 阻塞：
  - 下一片的三个候选已按实测点名（都在 `INCONCLUSIVE` 的理由里写着）：
    ① 项目内技能夹具（`<workspace>/skills` 那四处）+ ② 项目行自由文本（要加第六个标记，会牵动其余格读数）
    + ③ `search_story_context` 与 RAG 预算/`trace` 一起判（DEV-20260927-002 记过）。
    ④ 另有两格要真夹具：`list_story_narrative_runs` / `list_story_setting_candidates`（本轮是空读数）。
  - `list_directory` 报出的文件/目录名、`list_story_commits` 的 commit message 都属"判不动的载体"那一族
    （OPEN-022 同族，不是新的判定缺失），处置仍等作者那一句。
- 退出条件逐项结论：§5.2"所有进入模型的路径都带同一任务范围"这一格又落实一面（诊断清单）；
  同时**度量手段本身**补严了一档（键名族），这直接改变了其余 14 格的可信度 —— 阶段验收仍不关闭。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）；`git diff --cached` 为空。
- 下一步：按上面①②③④顺序压 OPEN-020；OPEN-019/021/022 那几句仍等作者裁。

### DEV-20260927-004 — K06 片 19：作者放进项目的技能是又一种载体，其中一路连工具都不经过

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #40（承 #26）；作者 2026-09-25 第 4 条（覆盖所有进入模型的路径）。
  取号前重读尾部：最新一条是 DEV-20260927-003。
- 起点是片 18 留的第①条：`list_skills` 那句"回包不含材料"当时就标着"只是本轮夹具的形状"——
  工作区可以自带四处技能目录（`.storyide/skills`、`.agents/skills`、`.claude/skills`、`skills/`）。
  这一轮给清单表加**第七个标记**（`项目技能的正文`，与规则文档的标记分开，否则分不清漏的是哪一份文件）
  并造一份真项目技能，然后按实测重钉。
- 量到的三格（都是 POV 档整段正文读得到）：
  ① `list_skills` —— 技能描述整条进包（在册读数 `未登场人物的名字` + `项目技能的正文`）；
  ② `view_skill` —— 连 `SKILL.md` 正文一起进包（同上读数）；
  ③ `search_story_context` —— 在册读数**多出一项**：笔记检索把工作区里的 `SKILL.md` 当语料捞进来了。
  分区因此从 23 / 1 / 6 / 14 变成 **23 有闸 / 1 只剩身份字段 / 8 整段正文漏 / 12 未证**。
- 更前一格（这一路的重点，不是工具面）：`backend/agent_harness.py` 把
  `backend/agent_skills.py#system_prompt_index`（每行 `名字: 描述`）拼在**系统指令**尾部，
  于是每一趟 POV 生成的输入里都带着作者写的技能描述 ——
  这一路不经过任何工具、也不经过打包层的清单，清单表上那些"这一趟读不到"对它一句都没说。
  实测两档（POV / 作者）该行**逐字相同** ⇒ 这条通道从来就不问视角（它拿不到视角参数），
  不是"这一趟降级成作者档"造成的。判据在 `tests/test_agent_memory.py`，钉的是当前读数。
  〔2026-09-27 改口：DEC-005 裁成"整份不给"并已实施（见本条末尾的 `#DEV-20260927-030`），
  这一格不再是"只钉读数"。重钉只换了读数方向与函数名，两档对比那把尺子留着，原句不删。〕
- 处置：**本轮不改生产代码，只登记**。技能文本没有记录引用（不是 `SCOPE_RECORD_TYPES` 里的东西），
  统一范围判定给不出答案；"整份不给 / 只给名字不给描述 / 照给但自报缺口"与
  OPEN-022 那几句是同一个问题，等作者裁，不在这里替他定。
  与片 11–13 同一纪律：能判的才动手，判不动的钉读数 + 点名。
- 处置更新（2026-09-27 `#DEV-20260927-030`）：作者 2026-09-27 裁 DEC-005 ⇒ 技能这一族按"整份不给"实施：
  `list_skills` / `view_skill` / 系统指令索引三格载体都接上同一个 owner，平台自带技能照旧。
  本条当时那句"本轮不改生产代码"仍成立（片 19 确实没改），只是这族今天已经改完了。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 加标记与夹具后先红（两处门各自报出实测 vs 在册）：
    `search_story_context 的正文漏读变了：实测=[… '项目技能的正文'] 在册=[…]'；
    未证堆里 `list_skills` / `view_skill` 被 `test_inconclusive_cells_are_really_unreachable` 点出"问得出材料"。
    按实测重钉后 `tests/test_tool_scope_inventory.py` → 6 passed。
  - 新判据 1 条（系统指令那一路的登记）：当年命名 test_a_project_skill_description_enters_the_pov_system_prompt_measured，
    2026-09-27 随 DEC-005 实施重钉为
    `tests/test_agent_memory.py::test_a_project_skill_description_no_longer_enters_the_pov_system_prompt_measured`
    （引用只认活符号，故指针改指现名；上面那几行当年量到的"两档逐字相同"读数一字未删，
    处置过程见 `#DEV-20260927-030`）
  - `tests/test_agent_memory.py` + 清单表 → 23 passed；全量后端 A/B →
    **11 failed / 1395 passed / 12 skipped（246.49s）**，失败名与基线 11 名逐条相同；`-p vaultguard` clean。
  - 反向抽查（这一片没改生产代码，牙要在"钉吃不吃夹具"）：
    Q1 抽掉清单表那份技能夹具 → `test_pinned_text_leak_cells_are_exactly_the_measured_prose` 红；
    Q2 抽掉登记判据自己的夹具 → 那条登记红。两处都还原、sha256 与基线一致，
    且子进程带 `PYTHONDONTWRITEBYTECODE=1`（DEV-20260927-002 记的那处假绿）。
  - 本轮未跑浏览器门：这一片只改测试与量具（清单表 + 那条登记），生产代码一行未动。
- 未做 / 风险 / 阻塞：
  - 这三格 + 系统指令那一路的处置等作者裁（OPEN-022 已把两种新载体记进去）。
    真要自报缺口，得先决定"技能索引"这类非记录文本要不要进 manifest —— 那是打包层的语义，不顺手扩。
  - 未证堆剩 12 格，下一步两条仍点着名：项目行的自由文本（要第八个标记，会牵动其余格读数）、
    `list_story_narrative_runs` / `list_story_setting_candidates`（本轮是空读数，要先有真记录）。
  - 第七个标记会让 `search_files` 那类"按词搜工作区"的格多带上技能文件；本轮用词避开，
    所以在册读数没变——这条不是验证过的性质，是夹具的巧合，已按巧合写在表注释里。
- 退出条件逐项结论：K06 §6 那句"禁止信息不会由…重新进入当前 POV 生成输入"多量出一条**不经工具**的通道，
  本轮只登记未处置 ⇒ 阶段验收不关闭（这一格恰恰是退出条件的正面反例，不装作已过）。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）；`git diff --cached` 为空。
- 下一步：把技能这两格与系统索引一并交作者裁（OPEN-022 新增两种载体）；裁之前不动 `agent_harness`。

### DEV-20260927-005 — K06 片 20：叙事运行两面接闸（这一族是可判的，不该去排队等裁）

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #41（承 #26 第①类）；作者 2026-09-25 第 4 条。
  取号前重读尾部：最新一条是 DEV-20260927-004。
- 实测到的（先红）：`list_story_narrative_runs` 与 `get_story_narrative_run` 一次判定都没跑。
  给两章各挂一条真运行之后，POV 档读到被挡那一章的整行 ——
  三处都带着那条 `chapter_id`：`$.runs[1]`、`$.runs[1].input`、`$.runs[1].job`；
  详情面同一个 id 在 `$.run` / `$.run.input` / `$.run.job` 三格。
  红读数还包括存储层自己写进 `input` 的 `chapter_title`（不是我塞进 instruction 的那句）：
  一次运行的行嵌着那一章的标题、修订号与作业负载。
- 与片 19 的分界（这句是要紧的）：运行行**自己写着** `chapter_id` ⇒ 统一范围判定答得出这一格，
  所以它属"免检入口"，接闸就完事；技能/规则文档那种没有记录引用的自由文本才是"判不动、等裁"那一族。
  分错这两类，要么把能挡的留着漏，要么拿判据去替作者决定处置。
- 修法：清单面走片 16 那份 `#_scope_window`（`_sliced` + 按 `chapter_id` 切两堆，顺带把这一格从"先切后滤"里免掉）；
  详情面走 `#_record_verdict` + `#_scrub`（挡下只留 `id/kind/status`，正文、`input`、`job` 都不带），
  再对留下的那一份跑 `#_scope_filter_tree` 裁嵌进去的格子。两面回包都带 `scope`/`withheld` 信封。
- 一处既有形状钉跟着**改严**（与片 9/15/18 同一类，不是放松）：
  `tests/test_agent_rebuild.py#test_registered_story_tools_read_project_scoped_state` 原来钉
  `runs == {"project_id", "runs": []}` ⇒ 改成同时断言 `runs == []`、`withheld == []` 且 `scope.filtered is False`。
  这条红是新形状自己抓出来的（第一次四套同跑 4 红 → 3 红 = 基线名）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 新判据 2 条（`tests/test_agent_tool_scope.py#test_a_narrative_run_list_does_not_name_a_chapter_the_reader_has_not_reached`
    与 `#test_a_narrative_run_detail_refuses_the_chapter_behind_it`）：都带反向对照（公开那一章的运行必须照原样读得到）。
  - 清单表加了两条真 run 当靶子（`ids["run"]` = 被挡那一章那条），两格从 未证 进 GATED ⇒
    分区 **25 有闸 / 1 只剩身份字段 / 8 整段正文漏 / 10 未证**（原 23 / 1 / 8 / 12）。
  - 六套同跑（清单表 / 工具面 / rebuild / workflows / narrative_director / story_api）→
    3 failed 全名与基线同（Windows 符号链接与 bash 那三格）/ 135 passed。
  - 全量后端 A/B → **11 failed / 1397 passed / 12 skipped（247.78s）**，失败名与基线 11 名逐条相同；
    绿的一侧 +2 = 本轮新判据。`-p vaultguard` clean；`git diff --cached` 为空。
  - 反向抽查三处各有牙（子进程带 `PYTHONDONTWRITEBYTECODE=1`）：
    E1 撤清单闸 → 清单判据 + 表的 GATED 门两条红；E2 撤详情闸 → 详情判据 + GATED 门；
    E3 把夹具里被挡那一章的运行换成公开那章 → `test_the_probe_reaches_the_blocked_material` 红
    （证明这两格的"作者档问得到"是吃夹具的，不是空钉）。三处跑完 sha256 与基线一致。
  - 本轮未跑浏览器门：改的是模型侧两面读工具与其判据；上一次整套浏览器门是片 17 后的 96 passed / 0 failed。
- 未做 / 风险 / 阻塞：
  - `list_story_setting_candidates` 仍量不到：它要有 **succeeded** 的 setting run 才长出候选行，
    那要接 stub provider（`tests/stub_openai_server.py` 那条路）—— 下一片要么补这条夹具，要么继续按未证记名。
  - 运行行里 `context_manifest` / `input` 的其余字段这轮没逐格审（`_scope_filter_tree` 按"格子里带着被挡记录"裁，
    裁不到的自由文本同 OPEN-022 那一族）。
  - 未证堆剩 10 格，等裁的两类载体（技能、系统指令里的技能索引）不变。
- 退出条件逐项结论：§5.2"story search、图扩展、上下文工具与直接读文件都要携带同一任务范围"多覆盖两条派生读面；
  阶段验收仍不关闭（10 格未证 + 三处等裁 + 片 19 那条不经工具的通道）。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：补 stub-provider 的 setting run 夹具压 `list_story_setting_candidates`；
  项目行自由文本要第八个标记（会牵动其余格读数）；OPEN-019/021/022 那几句仍等作者裁。

### DEV-20260927-006 — K06 片 21：第五堆——"量不到"与"问出来不带材料"不是一句话

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #26 第④类；作者 2026-09-25 第 4 条。
  取号前重读尾部：最新一条是 DEV-20260927-005。
- 起点是一句在册的旧读数被实测推翻：`ask_story_direction` / `ask_user_question` 两格一直写着
  "本轮造不出夹具参数，调用直接 `ValidationError`"。给它们把参数补上（`question` + 两个 `options`）之后
  两档都正常走到 `ToolDeferred` —— **那是量具自己的缺漏，不是那两面的性质**（同一天还顺带发现
  `_invoke` 只支持一个参数，多参数的格根本传不进去，这才是那两条 `ValidationError` 的真因）。
- 于是这张表加第五堆 `NO_BLOCKED_MATERIAL_MEASURED`：**问出来了，答案是这一格端的不是项目材料**。
  分出来是必要的——"未证"是我们的问题，"不端材料"是这一格的性质，混在堆里读起来都像"K06 还没验完"。
  现在三格：`get_agent_runtime`（运行环境事实，两档逐字节相同）、`list_story_relation_types`（内置词表）、
  `ask_user_question`（暂停面的 metadata 只有模型自己写的问句与选项）。
  暂停面没有回包，所以扫的是 `ToolDeferred.metadata`——那才是真正交给运行时的东西。
- 一处判据被自己的反向抽查证伪（同轮内改强，不留错的）：第一版那把尺子只扫"被挡材料的字符串"，
  F1（把 `list_directory` 塞进第五堆）跑出来是**绿的** —— 它报的是 `人物.md` / `章节` 这类
  **可读文件的名字**，不含被挡材料，于是弱尺子放行，那正是"收容所"的走法。
  尺子换成"本库任何字符串"（`_project_strings`：记录 id、名字、标题、正文、路径、工作区文件与目录名 + 七个标记）
  之后 F1 红。换成这把强尺子的直接代价：`ask_story_direction` 不干净了（它的 metadata 回显这一趟的
  `chapter_id`），于是它**退回未证堆**并写着实测理由，而不是留在第五堆里蒙混。
- 同一轮量到的一条新事实（登记，不改行为）：`ask_story_direction` 是一条**存在性探针**——
  POV 档拿被挡那一章的 id 去问得到 `ToolDeferred`，拿一个不存在的 id 去问得到
  `StoryStateError: chapter not found`。差出来的那格事实是"书里有这一章"。
  要挡就得把这两种失败合并成一句，那会让作者档也分不清"章不存在"与"这一趟没绑章" ⇒ 这是**处置**，
  属 OPEN-019 那句待裁，已按实测记进那一行；本轮只钉判据（`tests/test_agent_tool_scope.py#test_ask_story_direction_answers_a_blocked_chapter_exactly_like_a_missing_one`）。
    〔2026-09-27 片 28：这条判据当时叫 `test_ask_story_direction_lets_a_pov_turn_probe_whether_a_chapter_exists`，
    DEC-003④ 把它**翻面并改名**（钉的从"两种问法回话不同"改成"逐字相同、都不挂起"）。
    锚点门按活符号解析，旧名字当场报"符号不存在" ⇒ 引用跟着换成新名；本段写的仍是片 21 那次实测，正文一字未改〕
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 清单分区：**25 有闸 / 1 只剩身份字段 / 8 整段正文漏 / 7 未证 / 3 端的不是故事材料**（未证从 10 降到 7）。
  - 新增门 1 条 `tests/test_tool_scope_inventory.py#test_measured_not_project_material_cells_stay_clean`
    （每次重量两档回包 + 拒绝空读数）与新判据 1 条（存在性探针那条）。
    `tests/test_tool_scope_inventory.py` + `tests/test_agent_tool_scope.py` → 54 passed。
  - 全量后端 A/B → **11 failed / 1399 passed / 12 skipped（246.01s）**，失败名与基线 11 名逐条相同；
    `-p vaultguard` clean；`git diff --cached` 为空。
  - 反向抽查三处：F1 把 `list_directory` 塞进第五堆 → 新门红（换强尺子之前这条是绿的，见上面那句自我证伪）；
    F2 撤掉 `_invoke` 的 `ToolDeferred` 捕获 → 新门红（暂停面扫不到就不许算"与库无关"）；
    F3 撤掉生产侧那句章节存在校验 → 探针判据红。三处跑完 sha256 与基线一致，子进程带 `PYTHONDONTWRITEBYTECODE=1`。
  - 本轮未跑浏览器门：生产代码只被 F3 临时改过并还原，落盘净变化为测试与量具。
- 未做 / 风险 / 阻塞：
  - 未证堆剩 7 格：`get_story_project`（项目行自由文本，要第八个标记）、`list_directory`（文件名）、
    `list_story_commits`（commit message + 非可判记录）、`list_story_setting_candidates`（要有 succeeded 的
    setting run ⇒ 需 stub provider）、`git_diff` / `git_status`（临时工作区不是仓库）、
    `ask_story_direction`（存在性探针，等 OPEN-019 裁）。
  - 第五堆那把尺子内建一个已知宽容：短于 4 字的串与项目 id 不进靶子集（否则 `.`、`null` 会误命中），
    写在这堆的注释里；`get_agent_runtime` 的 `workspace_root` 就是 `.`，属于这条宽容覆盖的形状，
    所以那一格"干净"这句依赖该宽容——已在注释点名，不装作无前提。
- 退出条件逐项结论：K06 §6 那句的可验范围往前挪了一点（三格从"没验"变成"验过：不端材料"），
  同时多了一条等裁的存在性探针 ⇒ 阶段验收仍不关闭。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：`list_story_setting_candidates` 补 stub-provider 夹具；`get_story_project` 要不要第八个标记
  （会牵动其余格读数，先量再定）；OPEN-019/021/022 那几句仍等作者裁。

### DEV-20260927-007 — K06 片 22：候选接闸时顺带量到"在册却没牙"与"POV 被问炸"各一处

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #26（OPEN-020 未证堆）；作者 2026-09-25 第 4 条。
  取号前重读尾部：最新一条是 DEV-20260927-006。
- 改动范围与原因（四件事都由同一份夹具量出来，不是先想到再去找证据）：
  1. `backend/agent_tool_story_reads.py#_list_story_setting_candidates` 接同一道闸（`_scope_window` + `_scope_filter_tree`，
     回 `scope` / `withheld`）。上一轮写着"这一格要 stub provider 才问得到"（DEV-20260927-006 那条）
     **是错的**：要补的是一次**真 worker 结算** —— `DurableJobService.claim` → `finish` →
     `stage_setting_candidates`。把表里的 status 直接改成 succeeded 是假夹具（`get_run` 会从 job 同步回来覆盖）。
  2. `backend/agent_tool_scope.py#_records_inside` 新增"解开装在字符串列里的 JSON"（`_embedded_json`）：
     实测到 `diff_story_commit` 的 `setting_candidates.added[].payload_json` 写着 `chapter_id` 与那一章的正文，
     而片 9 那道字符串闸把它交给的树过滤器只裁"列表里的行"、这一格解开是个对象 ⇒ **这一格从未被判过**。
  3. 判定的入口不再被"判不动的身份"炸掉：批量那侧（`_scope_partition`）先过 `_judgeable`，
     单条那侧（`_record_verdict`）空身份直接回"判不动"。触发者是项目级 setting run 的 `chapter_id=""` ——
     POV 档一次 `list_story_narrative_runs` / `get_story_narrative_run` 得到
     `StoryStateError: record_id is required`（可用性缺陷，且它让那道闸永远跑不到）。
  4. 运行清单面对**留下的**那几行补一遍嵌套树过滤：不绑章的那一行仍嵌着候选载荷。
  5. 自我证伪一处：中途另写的一遍"按内容整行裁"显式 pass，反向抽查撤掉它判据照绿 ——
     末尾那次 `_scope_filter_tree` 走的是同一把尺子，那一遍是重言式，**已删**；
     `backend/agent_tool_scope_filters.py#_DIFF_RECORD_TYPES` 那段"其余集合原样留着"的注释同步按实测改错。
  6. 测试面：`tests/test_agent_tool_scope.py` 三条新判据（候选清单 / 差分里的字符串列 / 项目级运行），
     `tests/test_tool_scope_inventory.py` 夹具补真结算并把该格从"未证"改册，
     `tests/test_agent_rebuild.py` 的形状钉**移回它真正调的那一面** ——
     我先把它写在了 `list_story_draft_candidates` 的返回上（那一面没有 `withheld`，KeyError 才暴露认错面），
     现在两面各钉各的：草稿候选保持原形状，设定候选钉"空 `withheld` 必须在场"。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 红→绿：三条新判据先各自跑红（POV 端出候选整行 / 差分端出 `payload_json` / 项目级运行问炸），
     修后 `tests/test_agent_tool_scope.py` 50 passed。
  - 清单分区：**26 有闸 / 1 只剩身份字段 / 8 整段正文漏 / 6 未证 / 3 端的不是故事材料**；
     `tests/test_tool_scope_inventory.py` 7 passed（含 GATED 那两道表门）。
  - 全量后端 A/B → **11 failed / 1402 passed / 12 skipped（248.95s）**，失败名与基线 11 名逐条相同；
     `-p vaultguard` clean；`git diff --cached` 为空。
  - 反向抽查六处（M1 候选清单闸 / M2 字符串列认身份 / M4 批量侧 `_judgeable` / M5 清单侧嵌套过滤 /
     M6 单条侧空身份）→ **6 格全红**，M2 同时把清单表的 GATED 门判红；跑完 sha256 与基线一致、
     三处变异文本 grep 无命中、复跑两套件 57 passed；子进程一律 `PYTHONDONTWRITEBYTECODE=1`。
  - 过程事故一条要记：第一次反向抽查在 `write_bytes` 撞上 Windows `OSError 22`（子进程刚退出时文件被占），
     `finally` 里的还原**也**失败 —— 当时无法证明树上没留半截变异。判定干净所凭的是
     "复跑两套件全绿 + grep 三处变异文本无命中 + 文件可解析 + sha256 与随后一次成功还原一致"，
     之后给写盘加了重试与回读核 sha。这与 `windows-gate-run-traps` 第 36 项是同一个坑的第二种表现
     （那次是 `finally` 吞异常，这次是写不上）。
  - 本轮未跑浏览器门：净变化为 `backend/agent_tools.py` 四处 + 测试与量具，无 HTTP / 前端面改动。
- 未做 / 风险 / 阻塞：
  - 未证堆剩 6 格：`get_story_project`（项目行自由文本，要第八个标记）、`list_directory`（文件名）、
     `list_story_commits`（commit message + 非可判记录）、`git_diff` / `git_status`（临时工作区不是仓库）、
     `ask_story_direction`（存在性探针，等 OPEN-019 裁）。
  - `list_story_card_sets` / `list_story_draft_candidates` 量到"整份端出被挡那一章"，但两面
     `model_visible=False` ⇒ 不在 §5.2 那句范围里，本轮**不接闸**；以后若有模型路径读它们要重量。
  - 认身份那一层现在会 `json.loads` 字符串格：只碰"首字符是 `{`/`[`"的串，解析失败原样留着。
     代价随差分行数走，本机差分面一次调用未量到可感变慢（未做基准，这句只是未反证的估计）。
- 退出条件逐项结论：OPEN-020 的清单面从 7 未证降到 6，并新增一条"在册但没牙"的修正；
  K06 §6 仍不关闭（OPEN-019 / 021 / 022 三句等作者裁）。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：`get_story_project` 要不要第八个标记（会牵动其余格读数，先量再定）；
  `git_diff` / `git_status` 那两格要真仓库夹具；OPEN-019 / 021 / 022 与 K02 那两项等作者裁。

### DEV-20260927-008 — K02 迁移代次：旧库那格先量成可复现的判据，顺带把"永远说不用迁移"的预检面修成量出来的

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #9 第③项（K01 契约退出条件里"旧库迁移/恢复证明"那句）；作者 2026-09-25 处理意见。
  取号前重读尾部：最新一条是 DEV-20260927-007。
- 先把"这一格到底缺什么"量清楚（原来那句"要证多代 `schema_meta` 迁移序列"隐含了一个不存在的前提）：
  `backend/story_state_base.py#SCHEMA_VERSION` 一直是 `1` —— `git log -S "SCHEMA_VERSION = "` 只有一条命中
  （`67269ee feat: rebuild StoryIDE through 0.3.0`），**从没被加过号**。**这个事实不是本轮新量到的**：
  K01 盘点 §6 早就写着"版本号恒为 1、从未递过"（`docs/implementation/k01-contract-inventory.md`），
  本轮量到的是它的**两个后果**：① 于是"多代迁移序列证明"这句没有对应对象，任务 #9 里"这一格与①的版本
  裁定绑定"那句随之撤回 —— 它讲的是 schema 形状，与 `revision_id` 语义无关；② 前进兼容全靠 `_initialize`
  每次开库跑一遍幂等建表/加列/marker，所以"能迁移"只能问出来。改写成一格真能问的东西：
  **一座形状落后的库，现役码带不带得上来、带上来之后重开还改不改**。
- 改动范围与原因：
  1. 判据三条（`tests/test_base_contract.py`，全部先量过现状再钉）：
     - `test_an_old_shaped_vault_comes_forward_without_losing_a_row`：把现形状库**削回旧形状**
       （DROP 掉 K03 那七张表 + `relationships.visibility`/`direction` + 删 marker），再开一次 ⇒
       七张表全部回来、两个列补回默认值、entities/facts/chapters/relationships **行数逐名相同**、
       `relationship_episodes` 恰好等于关系条数（K03 §6 那条无时点 episode 只补一次）、marker 回来。
       诚实标注：这是**形状等价**，不是真旧码产物 —— 真旧码的库由 `scripts/p10_legacy_vault_proof.py` 跨树量。
     - `test_opening_the_same_vault_again_changes_nothing`：迁移每次开库都跑 ⇒ 必须收敛；第二次开的形状
       （表→列、索引、每张表行数、`schema_meta` 全键）与第一次**逐项相同**。
     - `test_a_vault_newer_than_the_code_refuses_to_open`：把 `schema_version` 写成 99 ⇒ 构造即拒
       （`unsupported story state schema version`），不许"看懂多少算多少"地半迁移。
  2. 一处被量成假话的预检面（生产改动，`backend/story_state.py#probe_schema`、`#dry_run_migration`）：
     原 `dry_run_migration` 比的是那个从没有过的整数，而且它**只能在构造函数之后问** —— 构造函数已经把迁移
     跑完，所以"不用迁移"任何时刻都成立，是没量过的恒真句。新做法：把**真迁移**放到一份临时副本上跑
     （`sqlite3.backup` 复制库 → 构造副本 → 差 `sqlite_master` 与行数），`dry_run_migration` 走同一份量法。
     这样以后多一步迁移不需要有人记得回来改清单（那份"记得改"的清单本身就会腐烂）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 预检先红（`probe_schema` 不存在）后绿；`tests/test_base_contract.py` + `tests/test_story_state.py`
    + `tests/test_backup_restore_gates.py` → 38 passed；加 `tests/test_story_relationship_phases.py` → 17 passed。
  - 实测读数（临时脚本打印）：一座削旧的库，`probe_schema` 回 `upgrade_required` 并点名 17 项
    （7 张 `create_table`、其中 `backfill_rows:relationship_episodes+1`、2 项 `add_column`、7 项 `create_index`），
    且用户的库在预检前后逐字节同形状（只读承诺有判据）。
  - 全量后端 A/B → **11 failed / 1406 passed / 12 skipped（251.72s）**，失败名与基线 11 名逐条相同
    （绿侧 1402 → 1406 = 本条四条新判据）；`-p vaultguard` clean；`git diff --cached` 为空。
  - 反向抽查七处（R1 预检退回比整数 / R2 不报补写的行 / R3 不报缺的列 / R4 预检顺手迁移真库 /
    R5 摘掉"库比代码新则拒" / R6 开库不补 episode / R7 补写不再先看有没有过）→ **7 格全红**；
    R6、R7 同时把 K03 那条既有判据判红（各 2 与 3 个失败），说明新判据与旧判据量的是同一件事不是平行账。
    跑完 `backend/story_state.py` sha256 与起点一致（`478383b6b941…`）、变异文本 grep 无命中、复跑 17 passed。
  - 未跑浏览器门：本条只动 `backend/story_state.py` 与测试，无 HTTP/前端面语义变化（`dry_run_migration`
    在 `backend/project_context.py` 有一层薄委托，仓库内没有其他调用方）。
- 未做 / 风险 / 阻塞：
  - `probe_schema` 的代价是一份库副本 + 一遍开库，**不挂在每次开库上**（只给预检/恢复前用）；
    副本走 `sqlite3.backup`，因此读得到 WAL 里未落主文件的帧。
  - "形状等价"这句有边界：本条证的是"缺表/缺列/marker 的库能被带上来越不丢行"，没证"旧码写入过、
    后来语义变了的字段值"（那种要跨树用真旧库，属 `scripts/p10_legacy_vault_proof.py` 那一格）。
  - `docs/implementation/v0.4.0-agent-workspace-contracts.md` M-01 那段里"`dry_run_migration` 不列出待执行 DDL"
    已按规则 5 **不静默改写**，在其下追加更正提示并链到本条。
  - K02 仍开的两句不变，都等作者裁：版本列服务端生成 vs 调用方自填（OPEN-001/003、DEC-002）、
    身份映射的对外 DTO 口径。
- 退出条件逐项结论：K01/K02 那句"旧库能被发现并带到现形状"第一次有了可复现判据（含收敛与拒开两支），
  预检面从恒真改成观察值；但 K02 的版本语义与身份映射两句仍等裁 ⇒ **K02 阶段验收不关闭**。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：把本条读数回填进 K02 状态行与 K01 盘点的退出条件那句；OPEN-019/021/022 与
  K02 那两句仍等作者裁；K06 清单面剩 6 格（其中四格本质是处置待裁）。

### DEV-20260927-009 — K02 备份清单守卫：旧那条抓不到"从没被打开过的懒建表"，补一条按源码 DDL 抖分母的

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #44（K02 迁移代次）续；作者 2026-09-25 第 7 条（新表不漏备份要可核）。
  取号前重读尾部：最新一条是 DEV-20260927-008。
- 起因是 DEV-20260927-008 留的那句"仍开着：新表若靠懒建 ⇒ 清点见不到"。把这句量到底之后它**不成立成缺口**：
  后端源码里 55 张 `CREATE TABLE IF NOT EXISTS` 中写着 `project_id` 列的 49 张，
  45 张进 `story_backup#counted_table_names`、4 张在 `story_backup#BACKUP_EXCLUSIONS` 里有理由，
  **两边都不在的 0 张**。但现有守卫抓不到"下一张"：
  `tests/test_story_navigation.py#test_every_project_scoped_table_is_backed_up_or_registers_a_reason`
  的分母是 `_project_scoped_tables(connection)` —— **当前库里存在的表**。一张谁都没打开过的懒建表
  压根不进分母，漏登记也绿。（那条测试自己的 docstring 就记过这个坑：不能拿"表必须已存在"当判据。）
- 改动范围与原因（**只动测试，无生产改动**）：新增
  `tests/test_story_navigation.py#test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory`
  —— 分母换成"扫后端源码抖出的建表语句"（`_table_bodies_created_by_backend_code()`，按括号配平取列定义原文），
  要求每张写着 `project_id` 的表要么进对账清单、要么登记理由。两条防空跑断言：
  抖不出任何表 ⇒ 红；`project_id` 表数 ≤ 30 ⇒ 红（扫描形状变了要说一声，不许静默放行）。
  同一轮把原来那份重复的扫描逻辑收敛成一份（旧 `_tables_created_by_backend_code()` 现在只是 `set(...)` 新 helper）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `tests/test_story_navigation.py` → 17 passed（含新守卫）；全量后端 A/B →
    **11 failed / 1407 passed / 12 skipped（241.72s）**，失败名与基线 11 名逐条相同（绿侧 1406 → 1407 = 新守卫）；
    `-p vaultguard` clean；`git diff --cached` 为空。
  - 反向抽查两格（跑完 `backend/story_jobs.py` 与 `backend/story_backup.py` sha256 均与起点一致）：
    G1 在 `story_jobs.py` 末尾塞一张**谁都不打开**的 `story_probe_only_table(id, project_id, note)` DDL ⇒
    **新守卫红、旧守卫绿** —— 这一对差集就是这条守卫存在的理由（旧那条结构上看不到它）；还原后新守卫复绿。
    G2 把 `story_cognitions` 从对账清单摘掉 ⇒ 新守卫红（旧守卫同场景也红，属冗余覆盖，不算无效）。
  - 未跑浏览器门（本条无生产改动）。
- 未做 / 风险 / 阻塞：
  - 分母只认 `CREATE TABLE IF NOT EXISTS`（实测后端 55 张建表语句**全部**是这一形状，故当下无漏）；
    以后若出现别的建表写法，那条"≤30"的防空跑断言会先喊，而不是静默放行。
  - 分类靠 DDL 文本里出现 `project_id` 列，是**运行时规则（`_project_scoped_tables` 按 PRAGMA 找那一列）的保守超集**：
    宁可多要求一次登记，也不放过一张真表。
  - 三张 `story_*_settings` 用的是 `scope_id` 而不是 `project_id`，因此不在文本分母里 —— 它们本来就进对账清单；
    这个差别说明"按列名判项目作用域"这条运行时规则本身还有第二形状（属 K02 身份映射那族，另计）。
- 退出条件逐项结论：K02「新表不漏备份」这句的守卫从"当前库里存在的表"扩到"代码里会建的表"，
  K01 盘点 §6 那条推断的残余缺口由此收掉（盘点文档已按规则 5 加提示，不改原文）。K02 仍不判阶段验收完成
  （版本语义、身份映射两句等作者裁）。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：K01 §6 与 K02 状态行的现值已同步；仍等作者裁 OPEN-001/003（版本语义）、身份映射 DTO 口径、
  OPEN-019/021/022；K06 清单面剩 6 格未证（其中四格本质是处置待裁）。

### DEV-20260927-010 — K06 片 23：第八种载体是项目行自己写着的自由文本（实测牵动零格）

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #26 / #45；作者 2026-09-25 第 4 条。
  取号前重读尾部：最新一条是 DEV-20260927-009。
- 改动范围与原因（**只动量具，无生产改动**）：给 `tests/test_tool_scope_inventory.py` 加第八个标记
  `SECRET_PROJECT`（写进 `projects.description`），把 `get_story_project` 这一格从"未证"改册进
  `TEXT_LEAK_OPEN`（第四堆）。上一轮那句"要钉它得加标记，而**那会牵动其余格的读数** ⇒ 单独一片"
  是当时的担心，本轮实测到的牵动范围是 **零格**：
  44 个模型可见读面逐个两档问一遍，只有 `get_story_project` 的 `$.project.description` 带它，
  打包面（`get_current_context` / `preview_story_context`）、图、诊断、检索都不含项目行文本。
- 这一格为什么与前面几堆都不同（这条区别要留住，别读成"又一个漏"）：
  它**两档读数逐字节相同** —— 不是"POV 被挡下又绕回来"，而是统一范围判定对它**没有答案**：
  `projects` 不在 `SCOPE_RECORD_TYPES`，那一行既没有披露挂点也没有认知行。
  所以本轮**不接闸、不改行为**：要挡，先得由作者决定"项目级文本挂在哪条轴上"
  （披露轴？故事时点？还是永远算作者元数据、不进视角过滤）—— 这与 OPEN-022 那族
  "判不动的自由文本要不要处置"同族，但**多一条具体的处置选项**，故单独写进 OPEN-022 那一格。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 反懒门先红：`test_inconclusive_cells_are_really_unreachable` 点名
    "这些格作者档问得出被挡材料，不能留在未证堆：`get_story_project` 标记=['项目行的自由文本']" ——
    这一句是本片唯一的"产品读数"，改册后清单门 **7 passed**。
  - 清单分区：**26 有闸 / 1 只剩身份字段 / 9 整段正文漏 / 5 未证 / 3 端的不是故事材料**。
  - 全量后端 A/B → **11 failed / 1407 passed / 12 skipped（248.68s）**，失败名与基线 11 名逐条相同
    （计数不变：本片没加新测试，只改册 + 改夹具）；`-p vaultguard` clean；`git diff --cached` 为空。
  - 反向抽查三格（都改量具本身，跑完 sha256 与起点一致 `68ca0ab1c2a2`）：
    T1 把这一格挪回未证堆 → 反懒门红；T2 册子里多写一个它其实不带出去的标记 → 钉读数的门红
    （**读数按相等判，不按子集放过**）；T3 删掉夹具里那句写简介的 → 两门红
    （"这格改好了"也逼着回来改册）。三格全红，无牙 0。
  - 未跑浏览器门（无生产改动）。
- 未做 / 风险 / 阻塞：
  - 未证堆剩 5 格：`list_directory`（文件名）、`list_story_commits`（commit message，非可判记录）、
    `git_diff` / `git_status`（清单表的临时工作区不是仓库；工具面另有真仓库判据量过）、
    `ask_story_direction`（存在性探针，等 OPEN-019）。其中四格本质是**处置待裁**，不是"量不到"。
  - 第八个标记与其余七个标记**故意不共用任何字**（否则分不清是谁把文本带出去的）；
    这条写在标记定义的注释里。
  - `store.update_project` 自己不建项目行（走 `get_project(create_if_missing=False)`）——
    夹具里那句 `store.get_project()` 就是为这句补的，注释按实测写，没写成"create_entity 会建项目行"那种推定。
- 退出条件逐项结论：K06 §6"所有进入模型的路径"这句的可验范围又挪一格 —— 这一格现在是
  "量到了、判定没有答案、处置等裁"，不再是"没量"。K06 阶段验收仍不关闭。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：`git_diff`/`git_status` 两格要不要给清单表配真仓库夹具（会牵动 `list_directory` 等格的读数，
  本轮已见过一次"牵动零格"不是常态）；OPEN-019 / 021 / 022 与 K02 那两句仍等作者裁。

### DEV-20260927-011 — K06 片 24：配上真仓库之后，第三把尺子（路径整条回来）一上线就连挖三处

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #46 / #26；作者 2026-09-25 第 4 条（覆盖所有进入模型的路径）。
  取号前重读尾部：最新一条是 DEV-20260927-010。
- 起点是把未证堆里最后两格"能靠补夹具量的"量掉：清单表的夹具现在把工作区变成**真 git 仓库**
  （建仓库 → 提交 → 之后各改一笔：被挡那一章的稿子 + 项目技能文件）。
  两处夹具细节是量过的：① 建仓库时屏蔽全局 git 配置（这台机器 `core.autocrlf=true`，一提交每个 LF 文件
  都变成"行尾改动"，`git diff` 会把没动过的文件整份端出来，读数就分不清噪声与内容）；
  ② 追加的那两行文字**故意不含检索词"灯"** —— 带上就会挤动 `search_files` 的结果窗口，
  把别的格的读数改掉（本轮真的先被这样改走过一次）。
- 改动范围与原因：
  1. **量具**：新增第三把尺子「被挡记录的**文件路径**整条回来」（`MARKERS` 里那条
     `未披露章的文件路径` = `章节/0002.md`），并把扫描改成走**字符串叶子**（`_payload_text`）+
     解 git 的八进制转义（`_git_unescaped`）。为什么必须走叶子：JSON 序列化会把 `\347` 写成 `\\347`，
     在文本层解不开 ⇒ 之前那次"作者档也问不出材料"是量具瞎，不是这一格干净。
  2. **产品（三面一处漏 + 一面没闸）**，都是这把尺子一上线就报出来的：
     - `preview_story_delivery` 只裁了 `chapters` 那一格，回包里 `chapter_order`（一串文件名）与
       `manifest.chapters`（嵌着的另一份章目）**从未过闸**；
     - `get_story_delivery` / `list_story_deliveries` / `diff_story_commit` 带着同一串 `chapter_order`
       （差分那一行还是 `chapter_order_json` / `preflight_json` / `manifest_json` 三格一起带）；
     - `git_status` 这一面**一次判定都没跑**，连 `scope` / `withheld` 两格都不在回包里，
       POV 档照读 `M 章节/0002.md` —— 那一条说的是"书里有这一章，而且改了"。
     修法：`backend/agent_tool_scope_filters.py#_filter_note_path_list` 按键名（`_NOTE_PATH_LIST_KEYS`）认"一串笔记路径"
     这种形状，走同一个 owner（`chapter_id_by_note_path` → `#_record_verdict`）整条抹掉；
     预览面改成整个回包再过一遍 `#_scope_filter_tree`；
     `backend/agent_tool_commands.py#_filter_git_status_by_scope` 把状态行逐行认章节、被挡的整行不给。
  3. **两格改册**：`git_status` → 有闸（路径行不再出现）；`git_diff` → 第四堆，
     实测读数 `['未登场人物的名字', '项目技能的正文']` —— 它是**半挡半漏**（与 `search_files` 同形状）：
     章节那一块挡住，作者改过的非章节文件（项目技能）随差分整段回来，而这一族没有判定可问（OPEN-022）。
  4. 顺带一条口径：第五堆那把"最宽的尺子"现在**不把 `.git/**` 的文件名算作项目材料**
     （那是夹具自己建仓库建出来的版本控制管道）。这条窄化的代价写在代码注释里：
     以后若有面把 `.git` 内容当工作区条目报出来，本表不再算作漏 —— 与 `list_directory` 那格
     "文件名不算材料"是同一条口径。另外"不回显我传进去的词"从"抹掉那个词"改成"不扫顶层那个键"
     （`query` / `path`），只剥顶层，嵌套里的 `path` 照扫；`chapter_id` **不剥**，那正是 OPEN-019 待裁的那格。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - 红→绿：`git_status` 那条判据先红在"路径报了出去"，第三把尺子那条先红在 `get_story_delivery`
    的 `chapter_order`；修后 `tests/test_agent_tool_scope.py` 52 passed、清单门 7 passed（合跑 59 passed）。
  - 分区：**27 有闸 / 1 只剩身份字段 / 10 整段正文漏 / 3 未证 / 3 端的不是项目材料**（未证从 5 降到 3）。
  - 全量后端 A/B → **11 failed / 1409 passed / 12 skipped（236.55s）**，失败名与基线 11 名逐条相同
    （绿侧 1407 → 1409 = 本片的两条新判据）；`-p vaultguard` clean；`git diff --cached` 为空。
  - 反向抽查六格全红（R1 树过滤器不认文件名列表 / R2 差分那列不解开 / R3 撤掉 `git status` 行级闸 /
    R4 预览面不整个过闸 / **R5 扫描不解八进制** / **R6 靶子集不排除 `.git`**）——
    最后两格是**量具自己**的改动，它们必须有牙，否则那两笔等于没在量东西。
    跑完 `backend/agent_tools.py` 与 `tests/test_tool_scope_inventory.py` sha256 均与起点一致
    （`18db6ca98a8e` / `51fa1f018225`）、grep 无变异残留、复跑 59 passed。
  - 浏览器门跑了（本片动了工具回包形状）：`npm --prefix frontend run build` 之后
    `STORYIDE_PYTHON='<REPO>\.venv\Scripts\python.exe' npm --prefix frontend run test:browser`
    → **96 passed (3.4m)**，含 `vault-isolation.spec.ts` 那三条隔离证明 ——
    `git_status` / 预览面新出现的 `scope`、`withheld` 两格没有撞翻任何形状判据。
- 未做 / 风险 / 阻塞：
  - 未证堆剩 3 格，全部是"要裁不要量"：`list_directory`（文件名）、`list_story_commits`
    （commit message 是自由文本，commit 又不是可判记录）、`ask_story_direction`（存在性探针，OPEN-019）。
  - OPEN-021 那格被本片**分掉一半**：顺序表里"指向被挡记录的指针"已按既有口径抹掉；
    `chapter_count: 2` 这种**标量**仍留着，等作者裁（与"少了几章要不要显示给模型/界面"是同一问）。
  - 本轮我自己犯了两次记忆里已记的错，都当场发现：
    ① 用 `python -c` 写带反引号的内容 ⇒ Git Bash 做命令替换、参数炸掉（幸而没写盘）；
    ② `read_text()` 通用换行 + `write_bytes(text.encode())` ⇒ 整档 CRLF 变 LF（当场还原）。
    两条都已在 `windows-gate-run-traps` 里，下轮改文档/表格一律走 Temp .py 脚本 + Edit 工具。
- 退出条件逐项结论：清单面的"量不到"往下压掉两格，同时新连上三处判定（预览面、交付物三面的文件名清单、
  `git status`）；K06 §6 那句仍不关闭（OPEN-019 / 021 / 022 三句等裁，`git_diff` 的第四堆读数待处置）。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：OPEN-020 已到"只剩等裁"的地步（3 格全是要一句处置，不是量不到）；转回 K02 那两句等裁的与 K06 其余条款；
  `git_diff` / `list_skills` / 项目行文本这些第四堆的读数要往下走，也都在同一批裁定之后。

### DEV-20260927-012 — K01 §8 两条空白回查：恢复承诺"到哪一层"用判据量，用途标注那条按现有实现核清

- 日期 / 实施者：2026-09-27，Qoder。
- 依据 / 决策 ID：任务 #47（K01 契约退出条件的 3 条空白，任务 #23 起）；objective 里"收口 K01"那一句。
  取号前重读尾部：最新一条是 DEV-20260927-011。
- §8-3「同一会话里『作者调查』与『POV 生成』的用途标注」**按现有实现核清，不需要新代码**：
  打包工件带 `purpose`（要的那一档）、`purpose_applied`（真正生效的那一档）、`viewer_entity_source`
  （视角人物从哪来：`caller` / `chapter_pov` / `""`），要 POV 却认不出视角人物时写的是
  **coverage_gap + 一句"降级成作者范围读"**（`backend/context_prep.py#resolve_reader` 与它下游的工件构造），
  历史事件里带同一份 `scope`。
  两侧都已有判据（`tests/test_context_prep_service.py#test_a_pov_request_with_no_viewer_degrades_and_says_so`、
  `tests/test_agent_history_scope.py#test_a_wider_read_lands_in_history_and_the_next_pov_turn_does_not_carry_it`、
  `tests/test_story_cognition_api.py` 的 `viewer_entity_source == "caller"` 那条）⇒ 这一条从"空白"改成"已实现且可复现"，
  K01 那句"契约无关键空白"在它这一半成立。
- §8-1「恢复承诺覆盖到哪一层」缺的是**正面证据**：对账清单量的是"每张表有几行"，
  而承诺说的是"作者回来还能不能问到那一轮对话、那一笔提交"。新增
  `tests/test_backup_restore_gates.py#test_a_restored_project_still_reads_its_conversation_and_its_commit_history`
  —— 造一趟完整对话 + 一次 Story Commit，备份→恢复到新根，再按原样问回来：
  时间线的 prompt 与正文、事件流非空、提交列表**含顺序**一致、`diff_commit` 读回那一笔新增。
  过程里自己踩到一次判据写错：我先建实体再提交，`diff_commit` 比的是"那次提交 → 现在的库"，
  于是差分是空的 —— 改成先立基线再改动（这条不是产品缺陷，是我把方向写反，当场改）。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`）：
  - `tests/test_backup_restore_gates.py` → **16 passed**；全量后端 A/B →
    **11 failed / 1410 passed / 12 skipped（253.61s）**，失败名与基线 11 名逐条相同；
    `-p vaultguard` clean；`git diff --cached` 为空。
  - 反向抽查两格都是"行还在、读路径断了"：S1 时间线读不回事件流、S2 `list_commits` 读不回行
    ⇒ **新判据红、计数对账门绿** —— 这一对正是要证的事：这条判据不是对账清单的重复。
    跑完 `backend/agent_store.py`（`46853cfebc39`）与 `backend/story_state.py`（`478383b6b941`）
    sha256 与起点一致，无残留。
  - 未跑浏览器门：本条**没有生产改动**，只加了一条测试。
- 未做 / 风险 / 阻塞：
  - §8-1 的完整边界现在写成一句可核的话：**45 张表按行数对账**（DEV-20260927-009 把守卫分母扩到
    "代码里会建的表"）、4 张排除表逐张有理由、正文与笔记按文件归档、工作记忆 `agent-memory/working.md` 随包走、
    作业与运行恢复后降级为"待恢复"不自动重发（`test_a_restored_*` 两条）、
    凭据与引擎目录**明确不带**（两条拒绝判据）；本轮新增"对话时间线与提交历史读得回来"这一层。
    仍未被任何判据覆盖的是：**恢复后 `.storyide` 之外的宿主侧文件**（导出目录、回收站）—— 那是主机文件系统的事，
    不在这份承诺里，写清楚免得被读成"什么都恢复了"。
  - §8-2「更新入口统一按服务端生成版本，是否含对外 PATCH 契约」仍是**作者裁**（OPEN-001/003、DEC-002），本轮不动。
- 退出条件逐项结论：K01 三条空白里两条（§8-1、§8-3）现在有答案且可复现，
  剩 §8-2 等裁 ⇒ **"契约无关键空白"仍不成立**，K01 不补判阶段收口；本轮不改变 K02–K06 的任何形状。
- 提交或未提交状态：**未 stage、未推送**（作者 2026-09-25 指令）。
- 下一步：把两条结论回填进 `docs/implementation/k01-contract-inventory.md` 的 §8/§11（按规则 5 只加提示不改原文）；
  K06 侧仍等 OPEN-019 / 021 / 022。

### DEV-20260927-013 — K02 真旧码那一格：0.3.0 那棵树亲自写的库，八条规则量完；我的 R7 被自己的反向抽查证伪一次

- 日期 / 实施者：2026-09-27 / Qoder（接作者 2026-09-25 处理意见：收口 K01 → K02）。取号前重读尾部：最新一条是 DEV-20260927-012。
- 依据 / 决策 ID：K01 §6 与 §11 里那格"只能实测钉住"的**旧库→新代码真迁移**；DEV-20260927-008 当时留的话 —— 那两处"旧库"都是把现形状**削**出来的形状等价（DROP K03 七表 + 两个后加列 + marker），证的是"缺表缺列能带上来且不丢行"，不是"当年那份代码真写出来的库能带上来"。
- 改动范围与原因：**只加一把仓外跨树量具** `scripts/k02_old_vault_migration_proof.py`，本轮**没动产码、没动测试文件**。旧树 = `git worktree add --detach <WINDOWS_PATH> 67269ee`；seed 那一趟在**子进程**里用旧树自己的 `StoryStateStore` + `save_note` 写库（3 人物 / 2 事实 / 2 关系 / 2 故事线 / 2 章 / 1 提交），再由现树开**同一个文件**逐条比。守卫四道，全部是这轮踩出来的：① 两棵树必须看同一份 `.storyide/story.sqlite3`（路径不一致或文件不存在 ⇒ exit 2 —— 否则现树**静悄悄新建一个空库**，八条规则全在空集上跑，那比不量更坏）；② 两侧提交号都要取得到且不相等（把脚本抄到别处跑时 `git_rev(current)` 取空，旧写法照样放行并打印出"→ 现树 （空）"）；③ `--work` 指向已有产物的目录 ⇒ exit 2（实测第二趟 seed 在 `create_entity` 就抛 `entity already exists`，报出来像旧树 API 坏了）；④ 量具半路抛了也**要把已量到的读数落进报告**（`_conditions.量具抛了` + 退出码 1）。
- 八条规则的读数（旧树 `67269ee` → 现树 `3738a55`，exit 0）：R1 旧树 10 张表在现树 20 张里一张没被漏认；R2 四类旧行**一条不少、逐字段值不变**；R3 两条旧关系各补**恰好一段**无时点 episode（`[1, 1]`）；R4 `schema_version` 旧 `"1"` → 新 `"1"`（再次印证 DEV-20260927-008 那句"那个整数自 0.3.0 起没动过"），现树只补一行 `legacy_default_project_marked`；R5 旧提交仍在列表且 `diff_commit` 读得回来（32 个差分集合，有内容的是 facts / relationship_episodes / relationships / threads 四族）；R6 新形状的位置写得进旧库；R7 **两条轴各自单独决定读数**：A 两轴都空 ⇒ 0 可给，B 只挂认知 ⇒ 2 可给，C 再加一条晚披露 ⇒ 1 可给，D 读到披露之后 ⇒ 放开，E 不传阅读时点 ⇒ 挡，且三种原因串互相分得开（`no cognition recorded for this viewer` / `not disclosed to the reader at this position` / `reader disclosure position is unknown`）；R8 **旧库原样对视角读者的默认形状**：11 条送判 / 5 可给（人物 3 + 章 2）/ 6 挡下（事实 2、关系 2、故事线 2 **全空**），挡下原因唯一且 **6/6 自报 `coverage_gap`**；作者档（不传 viewer）11 条全可给。
- 反向抽查七处（变异脚本 `<WINDOWS_PATH>`，一次性量具不入册）：V1 seeder 的根多套一层 `data` ⇒ **exit 2 拦下**；V2 改旧行的一个值 ⇒ R2 红；V3 开库前删一行 threads ⇒ R2 红（`旧 2 新 1`）；V4 删掉那条晚披露写入 ⇒ R7-C 红；V5 删掉两条认知写入 ⇒ R7-B 红；V6 开库后清空 `relationship_episodes` ⇒ R3 红（`[0, 0]`）；V7 删掉 R7 会引用的 facts 行 ⇒ 拦下**且 R2 的读数仍落进报告**（守卫④就是为它加的）。七处全部照预期。
- **本条的主体是我自己那条 R7 被证伪**：第一版只钉"一挡一放"，V4（删掉披露那行）**照样全绿** —— 挡住那条旧事实的从来不是披露，是"没人被记成知道它"（旧树根本写不出认知行）。改法不是把判据调松，而是把混在一格的 R6/R7 拆成 A→E **每步只动一个变量**，并把"旧库原样"那一格（R8）**提到任何写入之前**去读 —— 第一版 R8 排在 R6/R7 之后，`fact` 那一类已被前一步挂上认知，读出来的"默认"是假的。这与本文 DEV-20260926-030 里那句"我自己的反向抽查有一处是空操作"是同一把尺子，只是这次量的是**归因**而不是牙。
- 三条附带实测（都不是读码推的）：① **缺认知 ⇒ 默认不可给**，但记录会自报 `coverage_gap` ⇒ 迁移之后 POV 档拿到的是"人物 + 章"，断言类（事实/关系/故事线）**全空**，直到认知被写进来。这是作者看得见的第一屏，登记成 **OPEN-023** 等一句裁（迁移时回填？还是首次进 POV 档就明说"这批旧记录没人知道"？）；② `StoryStateStore#record_scope` 对**悬空引用**是响亮失败（`scope reference points at a missing record`）而不是放行，这一条由 V3 的第一次尝试顺带量到；③ 载体类与断言类这个分界在现形状上早有 CI 判据（`tests/test_story_cognition_scope.py#test_a_person_and_a_chapter_are_not_things_a_character_may_not_know`）⇒ R8 是**在真旧数据上复核**它，不是新结论。另记一处计数陷阱：`grep -c "CREATE TABLE IF NOT EXISTS"` 在旧树里数出 11，其中一条是注释里的英文句子（`… does not add columns …`），真表是 10 张。
- 验证命令 / 环境 / 结果：
  - `git worktree add --detach <WINDOWS_PATH> 67269ee`（已存在则复用）；
  - `PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 scripts/k02_old_vault_migration_proof.py --work <WINDOWS_PATH> --out <仓外路径>` ⇒ **exit 0**，末行`结果：八条规则全过（旧树 67269ee → 现树 3738a55）`；
  - 同一命令复用旧 `--work` ⇒ exit 2（守卫③，实测打印出目录里已有的 `vault, seed-manifest.json`）；
  - `.venv/Scripts/python.exe -X utf8 /e/tmp/k02_reverse_check.py` ⇒ 七处全按预期；
  - 同一轮稍后补跑全量：`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q` ⇒ **11 failed / 1410 passed / 12 skipped**，失败名集合与已知 Windows 基线逐名相同（POSIX 白名单可执行文件 7 + 符号链接特权 3 + 那三个未入库在制品撑红的 Dockerfile 守卫 1），绿侧数量与本轮之前一致 —— 本轮只加脚本与文档，未动产码/测试文件。
  - `PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_commit_fixture_integrity.py tests/test_release_paths.py` ⇒ **30 passed / 1 failed**。那一条红**不是本轮引入**：它列的是三个未入库的**在制品**（`backend/context_prep.py`、`frontend/browser-tests/portOwnership.ts`、`frontend/browser-tests/vault-isolation.spec.ts`），Dockerfile 要 COPY 它们而它们在 `git ls-files --others` 里；按"保留作者并发未提交内容、不 stage"的约定我不动那道门，也不把它关掉。
  - 报告**不落 `docs/implementation/fixtures/`**：这一格契约是本轮当场量到的 —— 往那棵树丢一个原件，`test_the_transform_is_deterministic_from_the_originals` 就要它的清理版孪生（实测把 k02 报告丢进去，那道守卫当场红；已移出并重跑至绿）。这份报告二十来秒可重跑，不值得为它改共享钉版表；真要提交就老老实实跑 `scripts/prepare_commit_fixtures.py` 并同步 `tests/test_commit_fixture_integrity.py#PINNED_CLEANED_SHA256`。顺带把 `_conditions` 里的工作目录改成**只记目录名**：`prepare_commit_fixtures.py` 的机器路径净化只认 HOME 与 POSIX 临时目录，Windows 的 `<WINDOWS_PATH>` 它清不掉，别让绝对路径有机会进证据树。
- 未做 / 风险 / 阻塞：① 读的是**合成语料**写的旧库，作者真实连载稿与真实 Provider 仍不在射程内（约定如此）；② OPEN-023 未裁 ⇒ "旧库能用"今天只在**作者档**成立，POV 档对断言类记录是空的（**挡** K04 的回填边界这一句，**不挡** K02 余下的两条判据与 K03/K06 已收口的部分）；③ R8 钉的是**现状形状**（默认拒绝），将来若做认知回填这条判据**应当红**，那时改判据并另记一条，不静默放宽；④ `StoryStateStore#probe_schema`（DEV-008）与本量具互补：前者在树内用"削出来的形状"跑 CI，后者在树外用真旧码产物做一次性证明，两者都不能替代真用户库上的实测恢复。
- 退出条件逐项结论：K01 §6/§11 那格"旧库→新代码的真迁移只能实测钉住" ⇒ **已实测并写成可重跑量具**（八条 + 七处反向抽查）；K02 的"旧库迁移"由形状等价**升到真旧码产物**；K02 整体仍**不判验收完成** —— 剩两句等裁（版本语义含不含对外 PATCH 契约、身份映射 DTO 口径），OPEN-023 是本轮新加的第三句。
- 提交或未提交状态：**未 stage、未推送**（跑完 `git diff --cached` 仍为空）。本轮新增 `scripts/k02_old_vault_migration_proof.py`，并只改本文与两处专项文档；AGENTS.md 是作者在制品，**没有**替它登记这把新量具 —— 用法与 fixtures 契约写在脚本 docstring 与本条里。
- 下一步：K01 §6/§11 与 K02 行同步指向本条；然后按依赖回 K04 的统一范围判定（OPEN-023 那句裁了才好定回填边界），OPEN-020 剩 3 格仍待处置裁定。

### DEV-20260927-014 — `visibility` 到今天**还没参与**统一范围判定：把这句量成读数，并把它要的那句裁定写清楚

- 日期 / 实施者：2026-09-27 / Qoder（作者 2026-09-25 的在册要求："visibility 必须参与统一范围判定，且覆盖所有进入模型的路径"）。取号前重读尾部：最新一条是 DEV-20260927-013。
- 依据 / 决策 ID：上一条留的"回到 K04 的统一范围判定"；K01 盘点 §10 那句"`visibility` 参与选择这件事当前不存在"当时是**从别的数据反推**的（那条 `pov-limited` 关系在松预算下进了包），本条直接问判定本身。
- 改动范围与原因：**零产码、零测试文件改动** —— 一次读数（脚本 `<WINDOWS_PATH>`、`<WINDOWS_PATH>`，Temp 库里自己造数据，不碰 `data/.storyide/`）。这一格要的是"该不该现在改判定"的前提，不是实现：语义还没定，先按"不许类推"把形状量下来。
- 实测读数（三份关系，端点都是 示例人物乙 ↔ 某组织，读者是**非端点**的示例人物，并且都给示例人物挂了一条"知道这条关系"的认知行 —— 这是判定唯一在读的轴）：
  | visibility | `record_scope` 单条 | `filter_records_for_scope` 批量 | 端到端 `build_context(scope="pov")` 里那条 `relationship:<id>` |
  | --- | --- | --- | --- |
  | `public` | 可给（无原因） | 可给 | 在包里 |
  | `private` | 可给（无原因） | 可给 | 在包里 |
  | `pov-limited` | 可给（无原因） | 可给 | 在包里 |
  对照组一：同一批关系对**端点人物示例人物乙**反而 `false` —— 她没被挂认知行，挡住的是缺认知，**不是** visibility（与 DEV-20260927-013 的 R7/R8 同一口径）。
  对照组二：不传 viewer（作者档）可给，符合既有设计。
- 两处形状事实（决定这件事不是一行代码能改完的）：
  ① 关系行上**没有任何"限定给哪些 POV"的名单字段**：`create_relationship` 的字段是 `source/target_entity_id, relation_type, direction, evidence, status, valid_from/to, visibility, source, confidence, revision_id, notes, metadata`，`grep` 全行没有含 `pov`/`viewer` 的键 ⇒ `pov-limited` 今天**不可实现**为"只给某个人看"，除非加字段（那要走 K01 §6 的**新增一张表/一列的 11 处登记**）或改语义。
  ② `StoryStateStore#list_relationships` / `#get_relationship` 返回**整行**（含 `notes`、`metadata`、`evidence`、`visibility`），`backend/agent_tool_story_reads.py#_list_story_relationships` 的 `allowed` 就是这些行本身（只过判定与窗口，不裁字段）⇒ 一旦某条关系判定为可给，它的**自由文本备注整段进模型**。端到端那次实测里 `context_builder` 只把 `"主体 关系类型 客体"` 拼进正文（备注没跟着走），但**工具面那条路是整行**。这是第九种载体，与 OPEN-022 里"项目行自己写着的自由文本"（片 23）同族、不同格。
- 为什么没直接实现：作者要求"技术处置意见不得改写成'作者已裁定'"。三个候选规则互相不等价，且都需要一句产品裁：
  **A**（不加字段）`pov-limited` ⇒ 只有两个端点人物可给；`private` ⇒ 永不进模型（只作者档）；
  **B**（加一列名单）`pov-limited` 配一份"对哪些人物可见"的名单 ⇒ 语义完整但要动表结构、迁移与 K01 §6 那 11 处登记；
  **C**（并入现有两轴）把 `visibility` 当作认知/披露的**另一种写法**：`pov-limited` 等价于"端点人物自动 knows、其他人 unknown"，不新增判定轴。
  A 与 C 实现都小，但**对旧数据的效果不同**（旧库里 `visibility` 全是默认 `public` 之外没有值 —— DEV-20260927-013 的旧树根本写不出这三种值），所以先量后裁比先写再问更省。
- 验证命令 / 环境 / 结果：`PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 /e/tmp/vis_probe.py` ⇒ 上表三档全部"可给、无原因"，端到端三条都在包里；`... /e/tmp/vis_dto.py` ⇒ 行字段清单如上。本轮**没有**新的门禁可跑（没动产码/测试），全量基线仍是 DEV-20260927-013 末那条（11 failed / 1410 passed / 12 skipped）。
- 未做 / 风险 / 阻塞：**登记为 OPEN-024**。这条**不挡** K02/K03/K06 已收口的判据（那几处量的都是认知/披露两轴，结论不受 visibility 影响）；**挡**三句：K04 的"统一范围判定覆盖所有进入模型的路径"这句还不能说成立；K05 的"禁止项 0"里凡以 `pov-limited`/`private` 表达的禁止项今天**判不出来**；清单表（OPEN-020/022）里"关系的自由文本"这一格尚未被问过。
- 退出条件逐项结论：作者在册那句"visibility 必须参与统一范围判定"⇒ **未满足**，且第一次有了可复核的读数与三条候选；本条不宣布任何实现完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 空）。改动面只有本文 + `docs/DEVELOPMENT.md` 的 OPEN-024 行与 K04 状态行；AGENTS.md 是作者在制品，未动。
- 下一步：不等裁定、先把**第九种载体**量完 —— 给 `tests/test_tool_scope_inventory.py` 的夹具加一条"关系行 notes 里的标记"（片 23 那种形状），实测它牵动几格，再把结果并进 OPEN-022/024 的处置清单。

### DEV-20260927-015 — K06 片 25：第九种载体是**允许给出的那一行里的自由文本**，第四堆第一次出现"判定答了可给"的一格

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-014。
- 依据 / 决策 ID：上一条留下的下一步（"不等裁定，先把第九种载体量完"）；OPEN-022 那一族（判不动的自由文本要不要进包）；作者在册要求"覆盖所有进入模型的路径"。
- 改动范围与原因：只改 `tests/test_tool_scope_inventory.py`（夹具 + 两堆改册 + 头注），**零产码**。上一片实测到 `StoryStateStore#list_relationships` 回的是**整行**（含 `notes`/`metadata`/`evidence`），而 `backend/agent_tool_story_reads.py#_list_story_relationships` 不裁字段 —— 清单表此前从没问过这一族（片 23 给项目行加标记时也没覆盖到关系行）。
- 两格分开问，答案不一样，这是本片的全部要点：
  ① **被挡**那条关系的备注（新标记 `SECRET_REL_NOTE`，措辞与其他标记不共用任何词）：POV 档 **0 格**带出它；作者档 4 格照原样带出（`get_story_relationship` / `list_story_relationships` / `list_story_audits` / `diff_story_commit`）⇒ 裁整行的那几道闸把行里的字符串一起裁掉了。这一半是**已挡住**的读数，不改任何册。
  ② 换成视角人物**拿得到**的那一条关系（给他挂一条 `knows` 认知），备注里写着未披露那一章的标题 —— `list_story_relationships` 在 POV 档当场端出"未披露章的标题"。⇒ 这一格从 `GATED` 搬进 `TEXT_LEAK_OPEN`，在册读数就是那一项。
  两格合起来说的是：**第四堆里此前那 10 格都是"判定对这一格没有答案"，这一格是"判定答了'可给'，而它裁的对象是整行、不是行里的字符串"**。标题是搭着一段合法上下文出去的。
- 改册与现值：`MARKERS` 共 10 个标记（头注里"最初只有 5 个"那句已按实测更正）；分区从 **27 / 1 / 10 / 3 / 3** 变成 **26 / 1 / 11 / 3 / 3**（演变链写在文件头注里）。
- 验证命令 / 环境 / 结果：
  - `PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_tool_scope_inventory.py` ⇒ 第一次跑（只加①）**7 passed**（零牵动，与片 23 的"牵动范围要实测"同一口径）；加②之后按预期红在 `test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows`，改册后 **7 passed**。
  - 反向抽查（`<WINDOWS_PATH>`）：**只**把②那句备注改成无标记文本 ⇒ 红在钉住的那一格（`assert set() == frozenset({'未披露章的标题'})`，FAILED `test_pinned_text_leak_cells_are_exactly_the_measured_prose`）⇒ 归因确实落在 `notes` 这一段，不是别处搭车。还原后 sha256 与动手前逐字节相同（`c578544e64da…`）；变异窗口内还加了一道"文件是否被别人改过"的检查（这份树有人在并发编辑），本次没有触发。
  - 局部回归：`pytest -q tests/test_tool_scope_inventory.py tests/test_agent_tool_scope.py tests/test_agent_rebuild.py` ⇒ 92 passed / 3 failed，那 3 条红的是 `allowlisted executable is not available: printf`（已知 Windows 环境阻塞那一族：PATH 白名单里没有 `printf`），与本片无关 —— 报错在 `backend/agent_tool_commands.py#_run_bash` 的白名单检查里，本片没碰产码。
  - 全量 A/B：跑完 **11 failed / 1410 passed / 12 skipped**，失败名集合与 DEV-20260927-013 那次**逐条相同**（`diff` 输出为空），绿侧数量不变 ⇒ 夹具这一改没有牵动其余测试。那 11 条是已知 Windows 环境阻塞那一族：POSIX 白名单可执行文件 7（`printf` 一类）+ 符号链接特权 3 + 那三个未入库在制品撑红的 Dockerfile 守卫 1。
- 未做 / 风险 / 阻塞：**没改产码**。要把这一格挡住，得决定"是否按引用扫自由文本" —— 那是 OPEN-022 那一句的处置范围，而且这一格比那几格多一层别扭：**要裁的不是这段上下文本身，而是它顺带提到的别人家的身份**。当场把备注整段不返回会毁掉作者写给这条关系的合法说明，所以只登记读数。（`docs_anchor_check` 的现值与退出码记在本条末；`git diff --cached` 跑完仍为空。）
- 退出条件逐项结论：K06 的"全入口"**仍不判阶段验收完成** —— 现在只能说"十把尺子点名的 11 格各有实测读数、26 格有闸、3 格未证、3 格端的不是项目材料"。本片把 OPEN-022 那一族从"只有载体级读数"推进到**第一格可达的实测**（有反证、有改册、有红），等裁的那一句因此多了一条具体的例子。
- 提交或未提交状态：**未 stage、未推送**。改动面：`tests/test_tool_scope_inventory.py` + 本文（OPEN-022 行、K06 行、本条）。
- 下一步：OPEN-022 / OPEN-024 两句等裁（前者裁"自由文本要不要按引用裁"，后者裁 `visibility` 的语义）；裁之前 K04 的统一判定与 K05 的禁止项验收都只能停在"认知/披露两轴已覆盖"这句范围内。

### DEV-20260927-016 — K03 片 4：关系阶段（episode）终于作用到**送给模型的材料**上，两个方向的错各有一条判据

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-015。
- 依据 / 决策 ID：K03 状态行自己写着的那格未收口条件 —— "阶段/进度还没作用到送给模型的材料上"；K 计划 §6 K03。**这一格不需要新裁定**：阶段的语义（左闭右开、没有时点就不参与、争议不替作者挑一答）在片 1 已由判据钉住，缺的只是打包层去问它。
- 起手实测（探针 `<WINDOWS_PATH>`，现形状库，作者档不掺视角判定）：打包层的关系循环读的是**关系行上的当前 status**，`relationship_episode_at` 在生产链上**没有任何消费者**（只有 `backend/http/routers/story_records.py#read_story_relationship_episode_at` 那一个 HTTP 读面 + 存储层判据）。于是两个方向都答反：
  | 关系行 status | 所读那一幕的阶段 | 存储层答 | 包里实际 |
  | --- | --- | --- | --- |
  | `ended` | `active` | active | **没有这条关系**（该给的没给） |
  | `active` | `ended` | ended | **有，且当作活跃关系**（不该给的给了） |
  另量到第三格：`list_relationships` / `get_relationship` 回的那一行里**没有任何含 `episode`/`position` 的键**，而那条关系实际有 3 段阶段 ⇒ 模型自己也无法从行上判断当前看到的是哪一幕的状态。
- 改动范围与原因：
  - `backend/context_builder.py#_story_sources` 新增 `at_position_id`，关系那一族按**所读那一幕的阶段**决定算不算现场材料；问不到阶段（legacy 那种没有时点的基线、区间没覆盖）或**争议**时**沿用当前投影**，但把"这是沿用不是阶段答案"写进材料的 `reason` —— 未知不等于"已知就是活跃"，这一句是 §4.3"未知不等于已知不存在"在打包层的落点。
  - `backend/context_builder.py#collect_context_candidates` 多接一个 `story_position_id` 并往下传。
  - `backend/context_prep.py` 的那一处调用传 `story_position_id=clean_position`（**一行、纯增量**）。这份文件是作者/Codex 正在写的在制品（未入库）：不传这一行，上面那个参数就是"生产上永远不生效的死配置"，所以宁可动这一行；反向抽查 M3 专门证明它生效。
  - `tests/test_story_relationship_phases.py` 补判据 `test_the_phase_at_the_readers_position_decides_which_relationships_go_to_the_model`（三格：少给 / 多给 / 降级要说出来）+ 头注一条。**先写先跑红**：第一次跑红在"该幕仍在同盟的关系没进材料（行上 status 是 ended）"，与探针读数同一形状。
- 验证命令 / 环境 / 结果：
  - 失败前置：`pytest -q tests/test_story_relationship_phases.py::test_the_phase_at_the_readers_position_decides_which_relationships_go_to_the_model`（改产码之前）⇒ 1 failed，红在该给的那条断言。
  - 实现后同一条 + 整份文件 ⇒ **12 passed**。
  - 牵动面：`pytest -q tests/test_context_prep_service.py tests/test_context_prep_fixture.py tests/test_story_cognition_scope.py tests/test_agent_context_budget.py tests/test_chapter_sequence.py tests/test_ai_jobs_rag.py tests/test_agent_memory.py tests/test_tool_scope_inventory.py` ⇒ **85 passed**（打包层的既有判据没被这条改动顶掉）。
  - 反向抽查三处（`<WINDOWS_PATH>`，跑完逐字节还原、两份文件 sha 核过一致）：M1 撤掉阶段判断 ⇒ 红在"该给的没给"；M2 保留判断但把 `reason` 退回固定文案 ⇒ **只**红在"沿用当前投影没说出来"；M3 撤掉 `context_prep` 那一行传参 ⇒ 红在同一处（证明参数不是死配置、现役链真在传时点）。三处各红在**不同的**断言上，这一族才算被分别钉住。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q` ⇒ **11 failed / 1411 passed / 12 skipped**；失败名集合与 DEV-20260927-015 那次**逐条相同**（`diff /tmp/fail-015.txt /tmp/fail-016.txt` 为空），绿侧 1410 → 1411（多的就是这条新判据） ⇒ 这条产码改动没有牵动其余判据。那 11 条仍是已知 Windows 环境阻塞那一族。
- 未做 / 风险 / 阻塞：① 工具面那一行仍然只回当前投影、不带任何阶段字段 —— 模型看单条关系时问不出"这是哪一幕的状态"。这一格属**对外契约文案**（与 K03 状态行里"threads 对外契约文案未动"同族），要动的是 DTO 与前端读法，不在本片最小改动里；② "阶段作用到材料上"这一格对**关系**已成立；`_story_sources` 的候选族里压根没有事件与故事线节点（实测：`context_builder.py` 里 `event` 只出现在固定来源解析那一处查表），所以那两族要说"阶段也作用到材料"得先量清它们**该不该**进候选，别顺着关系的结论类推；③ 每条关系多一次 `relationship_episode_at` 查询（一次连接）—— 夹具量级（几十条）无感，真稿大库若 §3.2 预算出现回归，优化点在存储层提供一个批量时点查询，而不是在打包层自己解析区间（那会变成第二套选择策略，§5.1 明令禁止）。
- 退出条件逐项结论：K03 状态行那句"阶段/进度还没作用到送给模型的材料上"对**关系这一族已不成立**（有判据、有反证、有现役链证据），**K03 阶段仍不判验收完成** —— 剩对外契约文案那半（含 `threads`）与事件/节点是否进候选那一问。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 跑完为空）。改动面：`backend/context_builder.py`、`backend/context_prep.py`（作者在制品，仅加一行传参）、`tests/test_story_relationship_phases.py`、本文。AGENTS.md 未动。
- 下一步：把"事件/故事线节点该不该进候选"量成一格读数（照本片的路子：先探针、再判据、再最小改动）；对外契约文案（单条关系回不带阶段）与 `threads` 那一族一起等 K03 收口时处理。

### DEV-20260927-017 — K03 片 5：我上一片刚接上的那条阶段判断，把"作者计划里"当成了"那一幕已发生"

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-016。本条**更正并补充** DEV-20260927-016，原条不改写（规则 5）。
- 依据 / 决策 ID：K03 §先测第四条"计划事件不作为既成事实"（存储层早有判据 `tests/test_story_relationship_phases.py#test_a_planned_phase_never_answers_as_something_that_already_happened`，靠的是 `relationship_episode_at(only_occurred=True)`）。片 4 把阶段接进打包层时**用的是默认那一答**（`only_occurred=False`），这一半没人量过 —— 不是 DEV-016 的"未做"里漏记，是它当时确实没被问到。
- 起手实测（探针 `<WINDOWS_PATH>`）：行上 `status=ended`、第 9 幕挂一段 `status=active / occurrence=planned` 的计划 ⇒
  | 那一问 | status | occurrence | 打包层行为（片 4） |
  | --- | --- | --- | --- |
  | `only_occurred=False`（片 4 用的） | `active` | `planned` | 关系**进包**，`reason` 写"按所读那一幕的阶段：active" |
  | `only_occurred=True` | `unknown` | `null` | （存储层早就答"没有已发生的阶段覆盖这一时点"） |
  ⇒ 我那条"接上阶段"的改动自己制造了一个既成事实化：作者计划里第 9 幕才结盟的关系，在第 9 幕那趟里被当成现场材料送出去。
- 另一处形状事实：`RELATION_STATUSES` 是 `active/ended/rumored/secret/disputed/unknown`，**没有** `proposed`/`confirmed`
  ⇒ "还在计划里"这件事在阶段那一侧**只由 `occurrence` 表达**。所以正确的修法不是换成 `only_occurred=True` 就完事 ——
  那样会把"计划"与"问不到"压成同一种降级，作者在界面/审计里就分不清"这里没标注"与"这里标注了但还没发生"。
- 改动范围与原因（一处分支 + 四种文案 + 一处"看哪一段"的取法，全在 `backend/context_builder.py#_story_sources`）：
  已发生的阶段 ⇒ 用它，`reason` 写"按所读那一幕**已发生**的阶段"；
  只有计划中的阶段 ⇒ **不改写**关系行现值，`reason` 明写"未当既成事实采用"；
  争议 ⇒ 不挑一答、沿用现值；问不到 ⇒ 沿用现值并说明。
  "这一幕到底有没有已发生的那一段"要**遍历 `candidates`** 判，不能读查到的第一条 —— 默认那一答的 head 是哪一段
  取决于行序，读 head 会让同一份库给出两种不同的取舍（P4 量到的正是这个）。
  判据先写先跑红：`test_a_planned_phase_is_not_packaged_as_something_that_already_happened`
  第一次跑红在"只有计划里的阶段被当成第9幕的既成事实送进了材料"，与探针同一形状；实现后整份文件 **13 passed**。
  判据本身是四格（已发生的进 / 计划的不进 / 行 active 而计划是"破裂"时**不许被挤出**且 `reason` 要提"计划" /
  同一时点并排挂着 occurred+planned 两段时按**有没有已发生那一段**说，不许跟着查到的第一条漂），
  第三、四格防的是两种过度纠正：把计划一律当噪声挡掉，作者写好的"下一幕要破裂"会从材料里消失；
  只读 head 的 `occurrence` 则会让同一种库状态因为行序而给出不同的**取舍**（不只是措辞）。
- 验证命令 / 环境 / 结果：
  - 失败前置 ⇒ 1 failed（红在既成事实化那一格）；实现后 ⇒ `tests/test_story_relationship_phases.py` **13 passed**。
  - 反向抽查四处（`<WINDOWS_PATH>` 与 `<WINDOWS_PATH>`，每处跑完 sha 回读一致）：
    P1 撤掉"计划"这一支 ⇒ 红在"计划被当既成事实进了材料"；P2 保留分支但 `reason` 不提"计划" ⇒ 红在第三格；
    P3 把"计划"并进"问不到"那一谈 ⇒ 也红在第三格（证明这两种降级在判据里是分开的，不是只多一句文案）；
    P4 把候选扫描退回只看 head ⇒ 红在**第四格**，而且红法是 `已发生过的那一段被'只有计划'的说法盖掉了：None`
    —— 说明行序依赖不只影响措辞，它真的会把一条已发生的关系挤出材料。
  - 牵动面：`pytest -q tests/test_context_prep_service.py tests/test_context_prep_fixture.py tests/test_story_cognition_scope.py tests/test_agent_context_budget.py tests/test_chapter_sequence.py tests/test_ai_jobs_rag.py tests/test_agent_memory.py tests/test_tool_scope_inventory.py tests/test_story_events_and_threads.py` ⇒ **92 passed**。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q` ⇒ **11 failed / 1412 passed / 12 skipped**，失败名集合与 DEV-20260927-016 那次基线**逐条相同**（`diff` 为空），绿侧 1411 → 1412 就是这条新判据。中途还有一次只跑到前三格的读数（1412 同集合），两次都核过名集合，不拿数量当结论。
- 未做 / 风险 / 阻塞：① 对外 DTO（`list_relationships` / `get_relationship`）仍然只回当前投影，**不带阶段也不带 `occurrence`** ⇒
  工具面读到的关系里，"计划"与"已发生"的区别只能从打包层的 `reason` 文案看出来，单条 getter 那条路看不见。这一格与
  DEV-20260927-016 留的"对外契约文案"是同一件事，仍然没做；② 事件与故事线节点进不进候选仍未定（不类推）；
  ③ 阶段判断现在是**每条关系一次查询**，计划分支只是多读一个字段，没加查询数。
- 退出条件逐项结论：K03 §先测第四条"计划事件不作为既成事实"在**送给模型的材料**这一侧第一次有判据与反证；
  DEV-20260927-016 那句"关系阶段已作用到材料上"要收窄成"**已发生的**阶段已作用到材料上，计划阶段只作为计划出现"。
  K03 阶段仍不判验收完成（对外 DTO、事件/节点是否进候选、threads 契约文案三处未闭合，最后那处等 §8 第 2 条裁定）。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/context_builder.py`、
  `tests/test_story_relationship_phases.py`、本文（含 K03 状态行那句收窄）。AGENTS.md 未动。
- 下一步：对外 DTO 要不要带"那一幕的阶段 + occurrence"（这是文案与契约问题，等 §8 第 2 条一并裁）；
  在此之前，材料侧的这条轴已经有牙。

### DEV-20260927-018 — K06 片 26：事件与故事线节点第一次进清单表，顺带量出"注解行"这条真漏（还抓到我一处错位的编辑）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-017。
- 依据 / 决策 ID：作者在册要求"POV 全入口要覆盖**所有**进入模型的路径"；K06 的"全入口"验收面。`SCOPE_RECORD_TYPES` 认八种记录，其中 `event` 与 `thread_node` 这两类**夹具里从来没造过** —— 44 个读面一次都没被问过"一条被挡的事件回不回得来"，所以这两类此前在清单表里是"没量到"，不是"已挡住"。
- 改动范围与原因：
  - `tests/test_tool_scope_inventory.py` 加 `SECRET_EVENT`（措辞与别几个标记不共用词，也不含检索词"第9幕"）+ 第 11 个标记；夹具补一条事件（认知轴先给视角人物标上"知道"，让挡住它的**只有披露**这一条轴 —— DEV-20260927-013 里 R7 被证伪后立的口径）和一个指回它的故事线节点；造在提交**之后**，`diff_story_commit` 比的正是"那次提交 → 现在"，否则这两行压根不进差分。`_blocked_ids` 与 `_project_strings` 跟着补上这两类。
  - `backend/agent_tools.py`：新增 `_DIFF_ANNOTATION_COLLECTIONS` 与一道按 `record_type` + `record_id` 判的 pass（见下）。
- 量到的三件事：
  1. **44 面里只有 `diff_story_commit` 一面会端出事件**（作者档带标记，POV 档 0 格带出）⇒ `diff.events` 那一道既有闸**本来就有牙**：整行被裁空，分区 26/1/11/3/3 一格没动。
  2. 但被挡事件的 **id 与注解正文照样回来**：`$.diff.cognitions.added[0].record_id`、`$.diff.disclosures.added[0].record_id`，认知行里连 `content="他亲耳听过一次"` 都带着。`_DIFF_RECORD_TYPES` 那本映射是"这一行**就是**某条记录"，而这两族"这一行是**关于**某条记录的注解"，行 id 是注解自己的 ⇒ 判定问错了对象，等于没问 ⇒ 已补一道按被注解记录判的 pass。修完同一把尺子再走一遍：带 id 的路径从 4 条降到 2 条，只剩 `withheld` 里点名（那是 OPEN-019 已登记的留痕，不是本片对象）。
  3. **我自己一处错位的编辑被反向抽查抓出来**：我想给差分补"留痕去重"，那段代码实际落进了 `_search_story_context`（另一面）。变异 Q2 撤掉它，差分的判据**照样绿** —— 我第一反应写成"这道守卫多余"，量的结果才看清真因：`_scope_filter_diff` 的返回本来就是 `_unique_withheld(withheld)`（唯一所有者 `backend/agent_tool_scope.py#_unique_withheld`（行号不写进引用，那会漂）），我那份既不在之路上、也不是第二份必要守卫。已删掉错位代码，`_search_story_context` 逐行回到改前。⇒ 一条判据"撤掉不红"至少有三种解释：**守卫多余 / 守卫不在之路上 / 判据没测到那件事**，得逐个排掉才能写"多余"。
- 验证命令 / 环境 / 结果：
  - 判据先写先跑红：`tests/test_agent_tool_scope.py::test_a_commit_diff_does_not_hand_over_an_annotation_about_a_blocked_record`（改产码之前）红在"被挡那条事件的 id 还从'关于它的认知/披露行'里回来"，红法里能看见注解正文跟着走。
  - 实现后：同一条判据 1 passed；`pytest -q tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/test_agent_rebuild.py tests/test_story_cognition_scope.py` ⇒ **102 passed / 3 failed**，那 3 条是 `allowlisted executable is not available: printf` 的已知 Windows 环境阻塞（与本片无关，本片动的面里不含 `run_bash` 白名单）。
  - 反向抽查两处（`<WINDOWS_PATH>`，跑完 sha 回读一致）：Q1 撤掉注解行这一道 ⇒ 判据红在 id 又回来；Q2 ⇒ 见上第 3 点。
  - `PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 -m py_compile backend/agent_tools.py` ⇒ 通过（错位删除之后重跑）。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q` ⇒ **11 failed / 1413 passed / 12 skipped**，失败名集合与 DEV-20260927-017 那次基线**逐条相同**（`diff` 为空），绿侧 1412 → 1413 就是本片这条新判据。
- 未做 / 风险 / 阻塞：① 其余 43 面对事件/节点"问不出材料"这一事实只记成**这一族本来就不从它们走**，不当成已验 —— 若以后有面开始端事件（例如把事件加进候选，K03 留的那问），这张表要重新量；② `withheld` 点名被挡事件与节点的身份仍属 OPEN-019 待裁；③ 判据只钉了 `cognitions`/`disclosures` 两族（实测 diff 里只有这两族的行带 `record_id`）；以后若新增"引用别人"的行族，得同样按被引用记录判，不能再往上映射表里加行 id 的判法。
- 退出条件逐项结论：K06 "全入口"对 `event`/`thread_node` 两类第一次有实测读数与一道有牙的闸；仍**不判阶段验收完成** —— 清单表现值 26/1/11/3/3 里有 11 格整段自由文本待处置（OPEN-022）、3 格等裁（OPEN-020），加上本片新钉的注解行族要在 OPEN-019 那句裁完才谈"留痕到位"。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/agent_tools.py`、`tests/test_agent_tool_scope.py`、`tests/test_tool_scope_inventory.py`、本文（含 K06 状态行）。AGENTS.md 未动。
- 下一步：OPEN-019 / 021 / 022 / 023 / 024 五句等裁；在那之前，K04 的统一判定与 K05 的禁止项验收仍只能声明"认知/披露两轴 + 已量到的载体族"这个范围。


### DEV-20260927-019 — K06 片 27：允许给出的那一行里挂着"一串 id"和"以 id 当键"，两处都在交付物的章目索引上（量具自己那处宽免同时改掉）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-018。
- 依据 / 决策 ID：作者在册要求"POV 全入口要覆盖**所有**进入模型的路径"。处置**沿用**片 24 已裁的那句（DEV-20260927-011：指向被挡记录的字符串整条抹掉 + `withheld` 留痕），本片不新立处置、也不改标量（那是 OPEN-021）。
- 改动范围与原因：
  - `tests/test_tool_scope_inventory.py#_blocked_rows` 补两类形状（列表里的字符串元素、**字典的键**），并把"留痕不算"那道宽免从"沿路往下传"收窄成"只放过**直接子格**"（scrub 行那一类）。
  - `_RECORD_ID_LIST_KEYS`、`_RECORD_ID_MAP_KEYS` 与 `_filter_record_id_list`、`_filter_record_id_map`（当时都住在 `backend/agent_tools.py`），接在 `backend/agent_tool_scope_filters.py#_scope_filter_tree` 那一处 —— 交付物四面（`get_story_delivery` / `list_story_deliveries` / `preview_story_delivery` / `diff_story_commit`，含装在 `*_json` 字符串列里的那份）共用同一个 owner，与片 24 那道 `chapter_order` 闸同一条路。
    〔2026-09-27 这四个名字为何退回普通代码跨度：DEC-003① 那片把两张键名白名单连同这两个助手整个删了（换成通用的 `backend/agent_tool_scope_filters.py#_filter_record_id_refs`，见 `#DEV-20260927-027`）。
    本段写的仍是片 27 当时做的事，不重写；只是锚点门按**活符号**解析，删掉的名字再写成 `path#symbol` 会让门一直红在"符号不存在"上，
    那读起来像记录抄错而不是代码改过 —— 故改回普通代码跨度并在这里留下改口原因。〕
  - 记录 id 的**类型**只问存储层（`StoryStateStore.record_types_for_ids`），不按 id 前缀猜 —— 与前一片 `_bare_record_types` 同一口径。
  - 新判据 `tests/test_agent_tool_scope.py#test_a_delivery_does_not_index_a_blocked_chapter_by_id`。
- 量到的四件事：
  1. `$.delivery.included_chapter_ids[1]` 与 `$.delivery.manifest.chapters[1]` 就是读者没翻到的那一章的 id（POV 档两格都在，作者档也在 —— 反向对照成立）。片 24 抹掉的是同一份 payload 里那串**文件名**，id 只是同一条指涉换了载体。
  2. 量具补上对**键**的比较以后，同一格又露出第二处：`$.delivery.manifest.revisions` 是 `{章id: 修订号id}` —— 键不是"值"，逐格递归永远看不见它。
  3. **这两处此前一直读成"干净"，根因在量具自己**：`_blocked_rows` 把"父格 `withheld` 点过名"一路往下传，根上点名一次 ⇒ 整包免检。收窄成只放过直接子格以后，`GATED` 那一堆红出来的只有这两面，其余 24 面一格不牵连。
  4. 顺序上的一个自证：我**先**只加了"列表元素"这一类比较、没动宽免 ⇒ 清单表 7 passed 全绿，而生产确实在漏。⇒ "新尺子上线还是绿"必须先问"绿是没漏，还是没看见"。
- 未处置、只登记：① `participant_entity_ids` 是同一类形状，但它说的是"这一章里有某某" ⇒ 要裁的是**允许那一行顺带提到的别人家的身份**，属 OPEN-019 那句待裁（与 `_BLIND_DIRECTION_PROBE` 那条"拿到 id 就算知道有这一章"同问）；本轮夹具里被挡人物没有参与任何允许给出的章 ⇒ 这一形是"量具认得、实测零格"，没顺手改产码。② `preflight.chapter_count` 仍是 2、裁之前算出的指纹照旧 —— OPEN-021 已记着那半，片 24 的口径也不改标量。
- 验证命令 / 环境 / 结果：
  - 判据先写先跑红：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_agent_tool_scope.py::test_a_delivery_does_not_index_a_blocked_chapter_by_id`（改产码之前）红在"读者没翻到的那一章还在章目索引里"，红法里两个 id 并列可见。
  - 实现后：同一判据 + 整张清单表 ⇒ `pytest -q tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py` = **61 passed**（改前 60）。
  - 牙检三处（`<WINDOWS_PATH>`：按字节改真文件、跑完 sha256 回读一致，第一版误用 `write_text` 会把 LF 变 CRLF，已换成 `write_bytes`）：
    V1 撤掉"一串 id"那道闸 ⇒ 新判据 + `test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows` **两条都红**；
    V2 撤掉"以 id 当键"那道闸 ⇒ 同上两条红；
    V3 把"父格点名"的豁免整个撤掉（连直接子格也不放过）⇒ 清单表红在 `get_story_entity`（scrub 行被误报）⇒ 这道豁免是**承重**的那一层，不是可以顺手删掉的宽免；
    还原后复跑 exit 0。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q -rf` ⇒ **11 failed / 1414 passed / 12 skipped（273.62s）**；失败名 11 条与本会话前几轮同一组 Windows 环境阻塞（POSIX 白名单 7、symlink 权限 3、Dockerfile 发布路径守卫 1），名单存 `<WINDOWS_PATH>`。绿侧 +1（就是本片新判据那一条）。
  - `PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 -m py_compile backend/agent_tools.py` ⇒ 通过；`... scripts/docs_anchor_check.py` ⇒ 见本条写完后那次。
- 未做 / 风险 / 阻塞：① 生产侧只认 `included_chapter_ids` / `chapters` / `revisions` 这三个**实测到的键名**（与 `_NOTE_PATH_LIST_KEYS` 同一口径），量具是通用的 ⇒ 以后多一种键名会由这张表红出来，不会静默；② `participant_entity_ids` 等 OPEN-019；③ 标量与指纹等 OPEN-021；④ 浏览器门本轮未跑（这批改动没有一条判据落在浏览器面上），不写成已验。
- 退出条件逐项结论：K06"全入口"对**引用型载体**（一串 id、以 id 当键）第一次有实测读数与一道有牙的闸；清单表分区 **26 / 1 / 11 / 3 / 3 一格没动**（那两面仍在有闸堆，只是现在按五类形状都量得动）。仍**不判阶段验收完成** —— 11 格整段自由文本待处置（OPEN-022）、3 格等裁（OPEN-020）、身份留痕与 `participant_entity_ids` 等 OPEN-019、标量与指纹等 OPEN-021。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/agent_tools.py`、`tests/test_agent_tool_scope.py`、`tests/test_tool_scope_inventory.py`、本文（K06 状态行 + OPEN-019 / OPEN-021 两行）。AGENTS.md 未动。
- 下一步：OPEN-019 / 021 / 022 / 023 / 024 五句等裁；K03 侧仍留着"事件/节点进不进候选"与对外契约文案两句没做。


### DEV-20260927-020 — K02 片：规则文档反向同步那四处整列覆写没有守卫；顺带量出 facts / relationships 的守卫是假牙

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-019。
- 依据 / 决策 ID：作者 2026-09-25 第 2 条在册要求"版本由服务端生成，DB 条件更新必须带版本守卫并检查受影响行数，**其它更新入口逐条核实不许类推**"；K01 盘点 §8 第 2 条同一句。本片是那条"逐条核实"里剩下的一族入口。
- 改动范围与原因：
  - `tests/test_story_knowledge_cas.py` 新增 6 条判据：`test_a_rule_document_sync_must_not_erase_a_concurrent_metadata_key`（四种记录类型各一格，**这个入口此前没有任何函数级判据**，它的入口是 `backend/main.py` 里那条规则文档同步路由）+ `test_a_fact_write_with_a_stale_updated_at_expectation_is_blocked_in_sql` + `test_a_relationship_write_with_a_stale_updated_at_expectation_is_blocked_in_sql`。
  - `backend/story_state.py#update_fact`、`backend/story_state.py#update_relationship` 各补 `expected_updated_at`（读后预检 + SQL 条件 `AND (? IS NULL OR updated_at = ?)` + 查影响行数），口径抄 `#update_thread` / `#update_entity`。**没有**动 `revision_id` 的语义（那是 §8 第 2 条待裁）。
  - `backend/story_record_markdown.py#_sync_write`：四个 upsert 共用的新 owner。守卫钉在**调用方读过的那一行**的 `updated_at`；撞车才重读现值，并按新读到的那一行重算 `metadata`（同步只 Own `story_rule_source` 那一格，别的是别人家的键）；两次都撞就把冲突抛出去（由各 `process_*` 记成 skipped，不静默覆盖）。
- 量到的四件事：
  1. **三处实测丢更新**（entity / relationship / fact）：反向同步读到过期快照后把 `metadata` **整列**写回，作者刚写进去的键一起被抹掉且没有任何报错。thread 那一格绿 —— 绿的原因不是有守卫，而是那一支在循环里**又读了一次现值**；这条实测用 `calls >= 2` 钉在判据里，免得下一位把绿读成"这一支已经有牙"。
  2. **`facts` / `relationships` 的 `revision_id` 与 threads 同一形状**：实测服务端写一次不前进 ⇒ 旁边那三支 `_persist_story_record_source` 现在带的 `expected_revision_id` 对丢更新**没有牙**（本轮只量不改，见未做①）。
  3. 这两张表此前**根本没有** `expected_updated_at` 参数（实测报 `unsupported fact fields: expected_updated_at`）—— 这就是"逐条核实"和"类推"的差：threads / entities 有的那道守卫，facts / relationships 没有。
  4. **我自己的第一版被牙检证伪两次**：(a) 助手内部先重读现值再写 ⇒ 守卫永远不撞，V1 撤掉守卫**零条红**；改成"守卫钉在调用方读过的那一行"才有牙。(b) 夹具里作者那一笔写成"只加键、不换同步那一格" ⇒ V2 撤掉撞车重算也**零条红**（不写也不丢），改成"整列覆写自己那一格"之后"同步必须落地"才成为可断言的事。⇒ 与片 27 同一课：撤掉不红，先问判据测没测到那件事，再问改动落没落在调用链上。
- 顺带量出的新缺陷（登记为 OPEN-025，本轮不动产码）：GUI 建事实时 `sync_story_record` 指定了 `section_title="事实"`，但 `backend/story_rule_documents.py#_append_story_rule_block` 用 `_STORY_RULE_SECTIONS[key]` 那组名字定位小节（`relations` 那组里没有"事实"）⇒ 块被插进 `## 关系`；而反向解析只按小节分类（`add_relation` 的 `is_fact` 来自块在哪个小节，不看有没有 `- 谓词：`）⇒ 这条事实被当关系解析，报 `unsupported relation type: 守护` 后跳过。本片的 fact 判据是**手工把块挪进 `## 事实`** 才走到 `process_fact` 的。
- 验证命令 / 环境 / 结果：
  - 判据先写先红：`pytest -q tests/test_story_knowledge_cas.py::test_a_rule_document_sync_must_not_erase_a_concurrent_metadata_key`（改产码之前）⇒ 3 failed / 1 passed，红法里能看见 `story_rule_source` 那一格顶掉了作者刚写的键。
  - 实现后：`pytest -q tests/test_story_knowledge_cas.py tests/test_story_knowledge.py` ⇒ **23 passed**；整个 CAS 文件 14 passed。
  - 牙检四处（`<WINDOWS_PATH>`：真文件按字节改、跑完 sha256 回读一致并复原 mtime；两个目标文件行尾不同，锚点各按 `\r\n` / `\n` 拼）：
    V1 撤掉守卫（写的时候不带令牌）⇒ 3 条红；V2 撤掉撞车后重读现值 ⇒ 3 条红；V3 撤掉 facts 的 SQL 守卫 ⇒ 6 条红（含既有那条 `test_fact_path_keeps_the_guards_it_already_has`）；V4 撤掉 relationships 的 SQL 守卫 ⇒ 6 条红；还原后复跑 exit 0。
  - `py_compile backend/story_state.py backend/story_knowledge.py` ⇒ 通过。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q -rf` ⇒ **11 failed / 1420 passed / 12 skipped（273.84s）**；失败 11 条与本会话前几轮同一组 Windows 环境阻塞（POSIX 白名单 7、symlink 权限 3、Dockerfile 发布路径守卫 1）。绿侧 +6（本片新增的六条判据，一条不多一条不少）。
- 未做 / 风险 / 阻塞：① `_persist_story_record_source` 的 relationship / fact / thread 三支仍带**假牙**（`expected_revision_id`），同一形状、同一判据写法，另开一片补；② OPEN-025 只登记（三个处置选项对已有文档效果不同）；③ thread 那一处现在虽然带了守卫，但**没有独立的丢更新判据** —— 要造出"第二次读也旧"的窗口才有牙，那属下一片；④ 浏览器门本轮未跑（这批改动没有一条判据落在浏览器面上），不写成已验。
- 退出条件逐项结论：K02 的"真实 CAS"这一格从"两个 getter 有守卫 + 一处整列覆写有守卫"扩到"四个规则文档同步入口带真令牌、两张表的 SQL 守卫有实测读数"；仍**不判阶段验收完成** —— §8-1（同名多义）与 §8-2（版本列 vs 来源戳）两句仍等裁，加上本片新登记的 OPEN-025 与未做的①。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/story_state.py`、`backend/story_knowledge.py`、`tests/test_story_knowledge_cas.py`、本文（K02 状态行 + 新增 OPEN-025 行）。AGENTS.md 未动。
- 下一步：①那三支假牙；②OPEN-019 / 021 / 022 / 023 / 024 / 025 六句等裁。


### DEV-20260927-021 — K02 续片：那三支"带了预期版本"是假牙；四支并成一份 owner

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-020。本条**更正并补充** DEV-20260927-020 里"另外三支都带了预期版本"那句（原条不改写，规则 5）—— 那三支确实带了 `expected_revision_id`，但那枚令牌在这三张表上**不前进**，所以"带着"不等于"挡得住"。
- 依据 / 决策 ID：作者 2026-09-25 第 2 条在册要求"DB 条件更新必须带版本守卫并检查受影响行数，**其它更新入口逐条核实不许类推**"。上一片量的是反向同步四个入口，这一片是它旁边那三支同一形状、同一族入口。
- 改动范围与原因：
  - `tests/test_story_knowledge_cas.py#test_a_source_stamp_write_must_not_erase_a_concurrent_author_edit`（参数化 relationship / fact / thread 三格）：形状照既有那条 entity 判据来，只换记录类型；两头都钉 —— 作者的键必须活着，**来源戳也必须落地**（否则"不写"就能骗过判据）。判据里另外钉住两件事：`revision_id` 仍不前进（若哪天变成服务端生成，本条与守卫的理由都要重判）、`updated_at` 确实前进了（否则窗口是空的）。
  - `backend/story_record_markdown.py#_persist_story_record_source`：四支并成一次 `#_sync_write` 调用。上一片为 entity 补的那段 bespoke 重试循环一并收进来 —— 同一件事不该有四套写法，且那三支的"假牙"正是照着它改掉的。
- 量到的三件事：
  1. **三支全红，红法就是丢更新**：过期快照 + 整列覆写 ⇒ 作者刚写进去的 metadata 键被抹掉，只剩来源戳。relationship / fact / thread 各一格，没有一格是"其实挡住了"。
  2. **假牙的成因在存储层不在调用方**：`update_relationship` / `update_fact` / `update_thread` 的 `revision_id` 由调用方自填且服务端写一次不前进（本文件早就钉过 threads 那一格，本片把 facts / relationships 也钉上），所以"我传了 expected_revision_id"这句话对丢更新**没有任何含义**。
  3. **牙检 W2 的一处读法要写清**：把 `_sync_write` 里的守卫换成 `expected_revision_id` 之后，红的不止三格 —— entity 那一支会直接抛 `unsupported entity fields: expected_revision_id`，于是同一趟同步里的 `[thread]` 那格是被这个错带红的，**不是**丢更新的读数。W2 只用来证伪"假牙够用"这一句，不用来给 thread 归因。
- 验证命令 / 环境 / 结果：
  - 判据先写先红：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q "tests/test_story_knowledge_cas.py::test_a_source_stamp_write_must_not_erase_a_concurrent_author_edit"`（改产码之前）⇒ 3 failed，三条红法都是"作者的键被抹掉、只剩 `story_rule_source`"。
  - 实现后：`pytest -q tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_story_api.py tests/test_story_navigation.py tests/test_draft_apply_race.py tests/test_agent_memory.py` ⇒ **81 passed**（含既有那条 entity 判据，说明并 owner 没改掉它的行为）。
  - 牙检（`<WINDOWS_PATH>`，按字节改、跑完 sha256 回读一致并复原 mtime）：
    W1 撤掉 owner 里的守卫 ⇒ **7 条红**（反向同步三格 + 本片三格 + 既有那条 entity）⇒ 这一道守卫同时给两族入口承重；
    W2 换成假牙 ⇒ 8 条红（读法见上面第 3 点）；
    W3 撤掉"接 owner"这一步 ⇒ 8 条红（同一族回退）；
    还原后复跑 exit 0、零红。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q -rf` ⇒ **11 failed / 1423 passed / 12 skipped（263.71s）**；失败 11 条与本会话前几轮同一组 Windows 环境阻塞（POSIX 白名单 7、symlink 权限 3、Dockerfile 发布路径守卫 1，后者由作者未提交的三个文件引起）。绿侧 +3（本片新加的三格参数化判据）。
  - `PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 -m py_compile backend/story_knowledge.py` ⇒ 通过。
- 未做 / 风险 / 阻塞：① 反向同步 thread 那一支仍**没有独立的丢更新判据** —— 它今天不红是因为那一支在循环里又读了一次现值（已用 `calls >= 2` 钉住这个事实），要造出"第二次读也旧"的窗口才谈得上给它一条有牙的判据；〔2026-09-27 **这一小条已闭合**，见 `#DEV-20260927-028`：窗口造出来了（把每一次 `list_threads` 都演成旧快照，只留守卫自己那一次重读），牙检同时把"这一格的绿是借来的"做成实验证据 —— 摘掉那枚令牌时 `test_a_rule_document_sync_must_not_erase_a_concurrent_metadata_key[thread]` 仍然绿，新那条红。本段其余部分（②③④）未动〕② 本轮只把"来源戳 + 反向同步"这一族收口。按 §8 第 2 条继续逐条核实时**读码定位到一处同形状的未挡入口**：`backend/story_record_markdown.py#sync_story_rule_documents` 里那个删除函数，同步删实体那一段把线程的 `entity_ids` 按这一次读重算后**整列写回，一个 expected_ 都没带**—— 而 `_delete_story_record_impl` 里那段几乎同样的逻辑早就带守卫 + 撞车重算（`backend/story_record_markdown.py#_delete_story_record_impl` 里那段带 `expected_updated_at` 的重试）。这一条是**读码定位、尚未判据量过**（红法与两侧不对称只是线索，不算读数），下一片要先写判据再改；另注意它不能直接套 `_sync_write`：那一处要重算的是"从新读到的成员表里摘掉那一个"，而 `_sync_write` 只重算 metadata，重试时会把原 `changes` 再贴一次。③ OPEN-025（事实块放错小节）只登记未修；④ 浏览器门未跑（这批改动没有一条判据落在浏览器面上）。
- 退出条件逐项结论：K02"真实 CAS"这一格现在覆盖"写来源戳四支 + 反向同步四支 = 八个入口，一份 owner、一枚真会前进的令牌"；仍**不判阶段验收完成** —— §8-1（同名多义）、§8-2（版本列 vs 来源戳）两句仍等作者裁，且 ① 那一格没有独立判据。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/story_knowledge.py`、`tests/test_story_knowledge_cas.py`、本文（K02 状态行）。AGENTS.md 未动。
- 下一步：① thread 那一格的独立判据；② OPEN-019 / 021 / 022 / 023 / 024 / 025 六句等裁。


### DEV-20260927-022 — K02 再续：同一份摘成员逻辑有两处，同步那一处没带守卫（先把窗口注入法换对，才量出它真丢）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-021。本条兑现 -021 未做② 里那句"读码定位、尚未判据量过"—— 量过了，它真的丢。
- 依据 / 决策 ID：作者 2026-09-25 第 2 条在册要求"其它更新入口逐条核实不许类推"；DEV-20260927-021 未做② 留的位置。
- 改动范围与原因：
  - 新判据 `tests/test_story_knowledge_cas.py#test_removing_an_entity_from_a_rule_document_must_not_erase_a_concurrently_added_thread_member`：作者在文档里删掉一个条目 ⇒ 同步删该实体并把它从线程成员里摘掉；同一时刻作者往那条线里加进第三位 ⇒ 那一位必须活着，且实体必须真的被删掉（反向对照，免得"什么都没做"也算通过）。
  - `backend/story_record_markdown.py#_detach_entity_from_threads`（新）：两处同形逻辑并成一份 owner。原先 `#_delete_story_record_impl` 那一份带 `expected_updated_at` + 撞车重算，而同步里的 `remove_stale_record` 那一份**一个 expected_ 都不带** —— 同一件事两份写法，一份有牙一份没牙。
- 量到的三件事：
  1. **读码定位那一处确认是真丢更新**：判据先写先红，红法是并发加进来的成员消失（`members` 只剩留下的那位），同时 `deleted.entities` 确实是 1 ⇒ 删除那一步走到了、写也写了。
  2. **第一版判据绿过一次，而绿是"没演到那一幕"**：第一版把窗口演在 `list_threads` 的第一次读上 —— 实测这一趟同步前后读了三次线程表，删除那一步拿到的是新值，于是"挡住了"是假象。换成**在同步落笔那一刻**再让并发者提交（wrap `StoryStateStore.update_thread`），窗口与"读了几次"无关，测的才真是"写的时候有没有守卫"。
     ⇒ 判据要红得起来，注入点得钉在**写**上；钉在某一次读上，读到几次旧值全看那一支代码结构怎么排。
  3. 抽取之后牙还在：牙检 M1（摘掉守卫、整列裸写）与 M2（撞车后不重读成员表）**各红两条** —— 其中一条是既有那条 `_delete_story_record_impl` 的判据，说明并 owner 没把它的牙磨掉。
- 验证命令 / 环境 / 结果：
  - 判据先写先红：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q "tests/test_story_knowledge_cas.py::test_removing_an_entity_from_a_rule_document_must_not_erase_a_concurrently_added_thread_member"`（改产码之前）⇒ 1 failed，红法里成员表只剩一位。
  - 实现后：`pytest -q tests/test_story_knowledge_cas.py` ⇒ **18 passed**；再带 `tests/test_story_knowledge.py tests/test_story_api.py tests/test_story_navigation.py tests/test_project_deletion_gates.py tests/test_backup_restore_gates.py` ⇒ 88 passed / 1 failed（`test_a_symlinked_recycle_bin_stops_the_deletion`，本机 symlink 权限，属那 11 条环境阻塞）。
  - 牙检两处（按字节原地改、跑完 sha256 回读一致并复原 mtime；锚点用单行 —— 这文件是 CRLF，带换行的锚点一律数不到）：
    M1 摘掉守卫 ⇒ 2 条红；M2 撞车后原样再贴一次 ⇒ 2 条红；还原后复跑 exit 0、零红。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q -rf` ⇒ **11 failed / 1424 passed / 12 skipped（267.64s）**；失败 11 条与 DEV-20260927-021 那次**逐条同名**（POSIX 白名单 7、symlink 权限 3、Dockerfile 发布路径守卫 1）。绿侧 +1（本片新加的那一格判据）。
  - `PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 -m py_compile backend/story_knowledge.py` ⇒ 通过。
- 未做 / 风险 / 阻塞：① `remove_stale_record` 里的 `delete_relationship` / `delete_fact` 仍带那枚实测不前进的 `expected_revision_id` —— 但**删除撞车的后果与整列覆写不是一件事**（少删/多删 vs 抹掉别人的键），判据形状要另想，没顺手照搬本片写法；〔2026-09-27 **① 闭合**：`#DEV-20260927-029` 另想了判据形状 —— 竞态窗口钉在"同步读完候选之后、动手删之前"（第一版钉在"改完再同步"是顺序剧本，测的不是并发，那条记录里如实写着），三张表的删除与五处调用点各有一层会红的牙。**② 仍挂着**：同一处 `store.delete_entity(record["id"])` 一个守卫都不带，那是"从来没有令牌"的另一格，不许从这一片类推〕② 同一处 `store.delete_entity(record["id"])` 不带守卫，同样未量；〔2026-09-27 **② 闭合**：`#DEV-20260927-034` 先量出裸删除的后果（`deleted:{entities:1}` 而 `errors` 空），再补上会前进的那枚令牌，两头都有判据（有并发写删不掉、没并发写删得掉）〕③ 反向同步 thread 那一支仍没有独立的丢更新判据（-021 未做①）；④ OPEN-025 未修；⑤ 浏览器门未跑（这批改动没有一条判据落在浏览器面上）。
- 退出条件逐项结论：K02"真实 CAS"的**删除族**第一次有实测读数与一份有牙的 owner；仍**不判阶段验收完成** —— ①②两处删除侧未量、-021 未做①未做、§8-1 / §8-2 两句仍等作者裁。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/story_knowledge.py`、`tests/test_story_knowledge_cas.py`、本文（K02 状态行）。AGENTS.md 未动。
- 下一步：① 删除侧那两处的形状；② OPEN-019 / 021 / 022 / 023 / 024 / 025 六句等裁。


### DEV-20260927-023 — K03 片 6：打包这条路上没有事件与故事线节点候选（把"没有"钉成判据，而不是钉成"挡住了"）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-022。
- 依据 / 决策 ID：作者在册要求"POV 全入口要覆盖**所有**进入模型的路径"；DEV-20260927-018 留的那句"以后若把事件加进候选，这张表要重新量"。本片去量的正是**打包**这条进模型的路 —— K06 那张清单表量的是 44 个工具面，打包不是其中之一。
- 实测（探针 `<WINDOWS_PATH>`，同一份夹具跑三档：作者档 / POV 早档 / POV 晚档）：`backend/context_builder.py#build_context` 的 `manifest` 与 `visible_sources` 里**既没有** `event:` 也**没有** `thread_node:` 任何一行，事件标题也不在整包文本里 —— **连作者档都没有**。⇒ 结论只能是"这一族不进候选"，不能写成"POV 档挡住了这一族"。
- 改动范围与原因：只有判据，没有产码改动（这一族的处置未裁，见未做①）。
  - 当时的否定判据钉住了“候选不存在”的旧形状；作者于 2026-09-28 裁定纳入后，正向候选与范围判据由 DEV-20260928-018 的 `tests/test_story_relationship_phases.py#test_events_and_thread_nodes_are_context_candidates_with_shared_scope_filter` 替换。
  - 自己抓到自己一处空转：第一版判据没挂认知就断 `allowed is True`，被那条反向对照当场拦下。缺认知被挡 与 不进候选 是两件事，混在一起就分不清红的是哪一个（同 DEV-20260927-013 里 R7 被证伪那一课）。
- 牙检：往 `backend/context_builder.py#_story_sources` 插一段最小注入（把事件当候选、**不带**范围判定），本条判据立刻红在 `event:evt_…` 出现在 manifest；跑完按字节还原、sha256 回读一致，复跑 14 passed ⇒ 这条钉不是恒真的"什么都测不到"。
- 验证命令 / 环境 / 结果：
  - `PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_story_relationship_phases.py` ⇒ **14 passed**。
  - 探针：`PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 <WINDOWS_PATH>` ⇒ 三档都"事件不在包里 / 节点不在包里"，而 `record_scope` 对同一事件回 `allowed=false, reason="not disclosed to the reader at this position"`（判定有答案，只是这条路不取）。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q -rf` ⇒ **11 failed / 1425 passed / 12 skipped（283.45s）**；失败 11 条与 DEV-20260927-022 那次**逐条同名**（同一组 Windows 环境阻塞）。绿侧 +1（本片新钉的那一条）。
- 未做 / 风险 / 阻塞：① 当时“是否进入候选”未裁；作者于 2026-09-28 明确裁定纳入，发现与范围判定的实施和验证见 DEV-20260928-018；② 打包这条路对**已有**几族（entity / fact / relationship / thread / chapter / note）的范围判定早有判据（K05 片 3、K06 片 12），本片不重述；③ 浏览器门未跑（本片没有一条判据落在浏览器面上）。
- 退出条件逐项结论（截至 2026-09-27）：K03 与 K06 交叉的那一格读数为**零格**，且当时有一条会红的否定判据；阶段尚未验收。作者决定后的新读数与 K03 退出结论见 DEV-20260928-018。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`tests/test_story_relationship_phases.py`、本文（K03 状态行）。`backend/context_builder.py` 只在牙检里被临时改过，已按字节还原。AGENTS.md 未动。
- 下一步：① 等"事件/节点进不进候选"这一句；② OPEN-019 / 021 / 022 / 023 / 024 / 025 六句仍等裁。


### DEV-20260927-024 — K02 片：「新表纳入项目删除」从读码升级成读数（牙检把我写错的因果改了过来）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-023。
- 依据 / 决策 ID：K02 步骤里"新表要接满登记（备份 / 删除 / 恢复 / 快照 / API 校验…）"这一项，此前只有读码结论；作者在册要求"替代指标不算验证"。
- 改动范围与原因：只有判据，没有产码改动。
  - `tests/test_story_navigation.py#test_deleting_a_project_clears_every_navigation_and_phase_table`：同一 vault 里显式建 alpha / beta 两个项目，两边各灌一套 K02 / K03 / K04 新形状（目录 + 成员、位置 + 边 + 事件 + 线程节点、关系阶段、认知 + 披露），删掉 alpha，然后**逐张表点名** `deleted_rows >= 1`，再钉 beta 一行不动。
- 实测结果：**绿**（18 passed）。⇒ "这几张新表确实纳入项目删除"这句现在是读数，不是读码。
- 牙检两处（按字节原地改 `backend/story_state.py`、跑完 sha256 回读一致并复原 mtime）：
  - D1 把 `"story_catalog_members"` 从删除顺序里摘掉 ⇒ 判据红，但红法是 `deleted_rows=0` 而**不是**外键失败：父表 `story_catalogs` 一删，成员被级联先清空，那一行轮不到自己的 DELETE。
  - D3 把 `deleted_rows[table] = max(0, int(cursor.rowcount))` 改成恒报 0 ⇒ 判据红（`story_cognitions` 那一格）。⇒ 这条判据读的是**逐表计数**，不是"整体没抛异常"。
- 我写错并被自己的牙检改掉的一句（规则 5：这里如实记，不静默改写）：判据 docstring 第一版写着"顺序错了不是漏删，是整个删除直接失败（FK）"。D1 的读数证明这句**没有依据** —— 真发生的是级联先清、计数报 0。docstring 已按实测改写（判据正文与断言一字未动，改的是我对它的说明）。
- 验证命令 / 环境 / 结果：
  - `PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_story_navigation.py` ⇒ **18 passed**。
  - 全量 A/B：`PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> .venv/Scripts/python.exe -X utf8 -m pytest -q -rf` ⇒ **11 failed / 1426 passed / 12 skipped（266.69s，全量输出留在 <WINDOWS_PATH>）**；失败 11 条与 DEV-20260927-023 那次**逐条同名**（同一组 Windows 环境阻塞）。绿侧 +1（本片新钉的那一条）。
  - `docs_anchor_check` 见本条写完后那次；`git diff --cached` 为空。
- 未做 / 风险 / 阻塞：① "删除顺序真撞外键会怎样"这一格**本片没量到**（D1 走的是级联路径），要量得挑一张没有级联的父表，另开一片；② `delete_project` 对隐式项目直接拒（既有守卫），所以判据要先 `create_project` —— 这是夹具形状，不是被测行为；③ OPEN-025 与 -022 未做①②、-021 未做①都还挂着；④ 浏览器门未跑。
- 退出条件逐项结论：K02 登记项里的"纳入项目删除"这一格有逐表计数读数与两处牙检；**其余登记项不因本条升级**（备份那一族另有 DEV-20260927-009 的判据）；阶段验收仍不判完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`tests/test_story_navigation.py`、本文（K02 状态行）。`backend/story_state.py` 只在牙检里被临时改过，已按字节还原。AGENTS.md 未动。
- 下一步：① 没有级联的那张父表的顺序格；② OPEN-019 / 021 / 022 / 023 / 024 / 025 六句等裁。


### DEV-20260927-025 — K02 片：「反过来删会撞上外键」这句没有依据 —— 实测是级联清空与静默摘链

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-024。本条起因于 -024 的 D1 读数与产码注释互相打脸：D1 红的是"计数报 0"，而注释说会得到"外键报错"。
- 依据 / 决策 ID：作者在册要求"替代指标不算验证、失败与未知要如实分开"；K02 的"新表接满登记（删除）"这一格的**因果说明**是否成立。
- 改动范围与原因：
  - `backend/story_state.py#StoryStateStore` 里 `delete_project` 的 K02 段注释按实测改写（**只改注释，未动任何行为**）。
  - 新判据 `tests/test_story_navigation.py#test_deleting_a_parent_row_first_cascades_or_detaches_instead_of_refusing`：钉住"先删父行不抛错"与"节点上那两条 SET NULL 各自把链接摘成 NULL"。
- 实测（探针 `<WINDOWS_PATH>`：建库→五对父子表各删一次→SAVEPOINT 回滚，不改脏库）：
  - `story_catalogs → story_catalog_members`：CASCADE，父删后子表 1→0，不抛错；
  - `relationships → relationship_episodes`：CASCADE，2→0（夹具里那条关系自带一段 legacy episode）；
  - `story_positions → story_position_edges`：CASCADE，1→0；
  - `entities → story_cognitions`：CASCADE，1→0；
  - `story_events → story_thread_nodes`：`event_id` 与 `position_id` 是 `ON DELETE SET NULL`、`thread_id` 是 `ON DELETE CASCADE` ⇒ 删事件后**节点还在**，只是 `event_id` 变成 NULL（链断了，没人报错）。
  - ⇒ 旧注释那句"撞上外键"在这五对里**一对都不成立**。它唯一成立的前提是键为 `RESTRICT` —— 牙检正是去证这一点（见下）。
  - ⇒ 那份 child-first 顺序真正的用处是两条：① 让 `deleted_rows` 逐表说实话（-024 的 D1 就是被级联先清空报成 0 的）；② 不在没人看见的情况下把引用摘成 NULL。
- 验证命令 / 环境 / 结果：
  - `PYTHONDONTWRITEBYTECODE=1 TEMP=TMP=TMPDIR=<WINDOWS_PATH> PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_story_navigation.py` ⇒ **19 passed**。
  - 牙检两处（按字节原地改 `backend/story_state.py` 的建表 DDL、跑完 sha256 回读一致并复原 mtime）：
    F1 把节点的 `event_id` 键改成 `ON DELETE RESTRICT` ⇒ 判据红，`sqlite3.IntegrityError: FOREIGN KEY constraint failed`；
    F2 把 `story_catalog_members.catalog_id` 改成 `RESTRICT` ⇒ 同一条红，同一句 IntegrityError；
    还原后复跑 exit 0、零红。⇒ 旧注释描述的那个世界**只有改成 RESTRICT 才存在**，而现在的库不是。
  - 全量 A/B（整份输出留在 `<WINDOWS_PATH>`，失败名与上一轮 diff 对表）：**11 failed / 1427 passed / 12 skipped（295.53s）**；失败 11 条与 DEV-20260927-024 那次逐条同名（同一组 Windows 环境阻塞：POSIX 白名单 7、symlink 权限 3、Dockerfile 发布路径守卫 1）。绿侧 +1（本片新钉的那一条）。
  - `PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8 -m py_compile backend/story_state.py` ⇒ 通过。
- 未做 / 风险 / 阻塞：① `deleted_rows` 的真实语义（"这张表被它自己的 DELETE 点到几行"，而不是"这张表少了几行"）只在这两条判据里钉住，没写进任何对外文档；② 其余文件里若还有"外键会挡住"这类因果句，本轮只核了 `delete_project` 这一处，不类推为"都核过了"；③ -022 未做①②、-021 未做①仍挂着；④ 浏览器门未跑。
- 退出条件逐项结论：K02"删除登记"这一格现在**行为与因果都对齐**，并有两条会红的钉（逐表计数 + FK 机制）；仍不判阶段验收完成（②③④未清、§8-1 / §8-2 与 OPEN-019/021/022/023/024/025 等裁）。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/story_state.py`（只有注释）、`tests/test_story_navigation.py`、本文（K02 状态行 + 本条记录）。AGENTS.md 未动。
- 下一步：① 把 `deleted_rows` 的语义写进 K01 盘点那一节（或就地注释）；② 等六句裁定；③ -022 的删除侧两处。

### DEV-20260927-026 — 六项待裁问题由作者授权 Codex 裁定

- 日期 / 实施者：2026-09-27 / Codex。
- 依据 / 决策 ID：作者本聊天原话“六项你来裁定”；DEC-003–008。来源为作者授权代理裁定，不冒充作者逐项亲选。
- 改动范围与原因：仅本档案；更新日期、当前状态、六项 OPEN 状态与决策登记。既有历史记录不改写，原来的“等裁”由本记录接续。
- 取舍理由：身份与原始计数也能暴露被挡材料，故 POV 模型只见可见投影；无法判定的自由文本采用默认排除，代价是上下文连续性减少，作者侧须展示缺口。旧库自动回填与端点自动知道都会创造未经作者确认的故事事实，故不采用。显式 POV 名单比仅限关系端点更能表达第三方知情，代价是增量迁移和完整登记。事实解析不全局按字段猜类型，避免修复机器生成块时改变作者手写文本含义。
- 实施验收要求：每项先写聚焦失败判据；身份项覆盖引用数组、字典键和不存在/被挡查询；派生项证明改变隐藏记录不改变可见投影与其指纹；自由文本项覆盖工具、打包、系统指令与历史/记忆重放，允许行的备注也不能免检；旧库项证明不自动新增认知；visibility 项覆盖三值、名单、两轴交集及跨项目；事实项覆盖新旧往返、歧义诊断、幂等迁移与不同步成功计数。不得用当前“没有候选”判据代替过滤证明。
- 验证命令 / 环境 / 结果：本轮只进行决策文档编辑；git diff --check 通过，暂存区为空。docs_anchor_check 实际命令为 .venv/Scripts/python.exe -X utf8 scripts/docs_anchor_check.py（PYTHONDONTWRITEBYTECODE=1），exit 1：error: uv trampoline failed to spawn Python child process / Caused by: permission denied (os error 5)，故锚点检查未完成。改用 PowerShell 核验六条 DEC 唯一、六条 OPEN 状态已更新、DEV 编号唯一及新增段落无行尾空白；不声称产品测试或行为修复通过。
- 未做 / 风险 / 阻塞：六项均待实施与测试，不能继续以“等作者裁”为它们的阻塞理由。§8-1 / §8-2、事件/线程节点候选处置仍在本次范围外；DEV-022 删除侧两处、DEV-021 thread 独立判据及浏览器门仍未清。默认排除会减少 POV 输入材料，是本次明确接受的取舍。
- 退出条件逐项结论：六项决策完成；K02/K03/K06 阶段验收仍未完成。
- 提交或未提交状态：不 stage、不提交、不推送；保留现有用户改动与未跟踪在制品。
- 下一步：按上述决定分片实施并更新验证证据；涉及正典或旧文档迁移的内容变更继续遵守作者审查与提交边界。

### DEV-20260927-027 — DEC-003 前两片落地（引用身份与模型侧聚合）＋浏览器门重跑与 K01 盘点档的锚点腐烂读数

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-026（Codex 的六项裁定）。
  本条原拟取 -026，重读尾部时发现该号已被占用 ⇒ 顺延为 -027，并把 `docs/implementation/k01-contract-inventory.md`
  那条口径提示里指向 `#DEV-20260927-026` 的引用改成本条（它当时写的就是本条要记的那批读数）。
- 依据 / 决策 ID：DEC-003（`#DEV-20260927-026`，作者授权代理裁定）＋ OPEN-019（`#DEV-20260926-027`、`#DEV-20260927-019`）。
  DEC-003 那句话有四个可判分量，本条只做了前两个半：①引用数组 / 字典键里的身份，③模型侧不逐条点名 ＋ 作者侧审计不回流。
  ②（被挡记录自己的名字 / 标题 / 路径）与④（被挡与不存在的直接查询合并）见"未做"。
- 改动范围与原因：
  - `backend/agent_tool_scope_filters.py#_scope_partition`：允许给出的那一行再过一遍同一份树过滤器（`judge_rows=False`，
    只裁引用不重判行），被挡的引用整格抹掉并留痕。**理由**：名单面过去只裁"哪一行可给"，
    行里 `participant_entity_ids` 这类指向别处的 id 原样跟着走 —— 裁决明写"允许记录不因自身可见而豁免其引用"。
  - `backend/agent_tools.py`：删掉按键名白名单那两张表（`_RECORD_ID_LIST_KEYS` / `_RECORD_ID_MAP_KEYS`）与它们的助手，
    换成通用的 `#_filter_record_id_refs`（字典的键 + 全字符串列表的元素）＋ `#_looks_like_record_id` ＋ `#_record_id_types` 备忘缓存。
    **理由**：键名白名单是"第三把尺子漏在哪"的根因，不是实现细节 —— 补一个名字就漏下一个。
  - `backend/agent_tool_scope_filters.py#withheld_for_model`（新）＋ `#SCOPE_AUDIT_KEY`：把模型那一份 `withheld` 从逐条列表换成聚合
    （`count` ＋ 按 `record_type/reason/epistemic/coverage_gap` 分组的计数），身份另交一份挂在网关结果的顶层键上。
  - `backend/agent_runtime/tools.py#run_gateway_tool`：出口处只做上面那一步（`_model_text(safe_result)`），审计键随结果一起返回。
    **为什么落在边界而不是 50 个处理器里**：处理器 dict 整份序列化给模型只有这一处；
    逐处删字段是第二份实现，新增工具必漏。身份为什么不回流模型也是实测出来的，不是推的：
    `#_result_message` 与续跑侧 `backend/agent_runtime/runner.py`（把 resumed 结果拼成 `ToolResultMessage` 的那一段）都只把
    `content` / `details` / `usage` 三个键抄进消息，只有消息会进历史、被下一轮重放给模型；
    顶层那个键因此只随 `tool_execution_end` 落进 `agent_v2_events` 给作者读。
  - `backend/agent_tool_scope_filters.py#_drop_blocked_rows`（新，DEC-003②）：边界照 `withheld` 点名的那批 id，
    把**行自己就是那条被挡记录**的负载从模型那一份里摘掉（单格换成 null、列表里整条删掉）。
    只认行自己的 `id` / `record_id`，不认 `pov_entity_id` 那类引用 —— 引用那一半是①在处理器里裁的，
    两层各管一形，在边界再核一遍会把允许给出的那一行整个误删。
  - `backend/agent_tool_narrative_workflows.py#_ask_story_direction`（DEC-003④）：接上同一道范围判定，被挡那一章与不存在的章
    回同一个外部状态、同一句通用文案 `"ask_story_direction chapter unavailable"`，不再走 deferred。
    措辞既不写"不存在"也不写"被挡"（§4.3 未知不等于已知不存在）。
  - `backend/agent_tool_scope_filters.py#_trim_scope_manifest_rows` ＋ `#_strip_source_identities`（新，DEC-003② 打包面那一半）：
    打包清单里 `omitted_code == "scope"` 的那些行，模型那一份摘掉身份五格
    （`source_id`/`label`/`path`/`locator`/`content_fingerprint`），`type`/`reason`/`omitted_reason`/`selected`
    与行数都留着（缺口要说，身份不给）。认行**只按打包层自己那个标记**，不在边界重跑一遍判定。
    探针（`<WINDOWS_PATH>`）量到 `get_current_context` 的 POV 档有 5 格这种行，
    四样身份一次齐（`entity:ent_…` 稳定 id、"示例人物丙"人名、"第1章 灯灭之夜"章标题、`章节/0001.md` 路径）。
    匹配口径是**按 `source_id` 等值**而不是按 `path`/`label` 的值横扫 —— 这不是省事，是实测逼的：
    按值横扫会把作者亲手交进来的那一格 `selection:` 选段的身份也摘掉（它与被挡载体同路径），
    那等于偷改作者看得见的输入。同一个 `source_id` 在别处再出现一次（`sources` 那份材料清单）也照样摘。
  - `tests/test_agent_history_scope.py#test_the_context_a_stub_provider_actually_received_matches_its_manifest`
    按新事实重钉：那条端到端对账原来直接 `row["source_id"]` 扫清单 —— 清单里现在**合法地**有匿名行，
    于是它 `KeyError`。改法是扫描走 `.get`，并把原来那句"id 不在清单里 或 那行没被选中"
    换成两句分开的（`fact:<id>` 整串不许出现 ＋ 至少要有一行 `omitted_code == "scope"` 且未选中）——
    合成一句就会重新变成"悄悄删掉也算过"。
- 实测：
  - 新增判据 5 条、翻面 1 条，全部**先红后绿**：
    `tests/test_agent_tool_scope.py#test_an_allowed_row_does_not_carry_a_blocked_identity_in_its_reference_array`
    （红法＝读者还没碰到的人物 id 躺在允许那一章的参与者名单里）、
    `#test_the_model_face_of_a_tool_result_does_not_name_withheld_records`（红法＝那段 `TextContent` 里还带着 `record_id` 与 `viewer_entity_id`）、
    `#test_the_author_face_of_a_tool_result_still_names_what_was_withheld`（反向对照：作者档 `withheld` 仍是空列表，聚合那一步不许把它改成"看不见"）、
    `tests/test_agent_stub_provider.py#test_a_pov_tool_result_reaches_the_provider_without_naming_withheld_records`
    （端到端：桩服务留下的**第二笔请求体**里那条 tool 消息，身份不在、聚合在）、
    `tests/test_agent_tool_scope.py#test_a_blocked_row_does_not_keep_its_own_title_or_stable_id_in_the_model_text`
    （②：红法＝`"title":"第2章 示例人物丙"` 与被挡那一章的 `chapter_...` 原样进了模型那一份；
    反向对照钉住作者档仍读得到自己写的章标题）、
    `#test_ask_story_direction_answers_a_blocked_chapter_exactly_like_a_missing_one`
    （④：把片 21 那条"只钉读数不改行为"的判据**翻面** —— 原来钉的是两种问法回话不同，
    今天钉的是逐字相同、都不挂起，外加两条反向对照：这一趟读得到的那一章与作者档照旧走暂停面）。
  - 牙检（`<WINDOWS_PATH>`：按字节把 `#withheld_for_model` 改成原样透传，跑完 sha256 回读一致并复原）
    ⇒ **2 failed / 1 passed**：单元边界那条与端到端那条同时红，红字里就是被挡事实的 id 原样送进模型；
    引用数组那条不红 —— 它由①修，不由③修，这正是两片各位一处的证据。
    第二趟（`<WINDOWS_PATH>`：只撤 `safe = _drop_blocked_rows(...)` 那一步，聚合留着）
    ⇒ **1 failed / 2 passed**，红的正是②那一条（红字回显 `"title":"第2章 示例人物丙"`）。
    ④那条不另做牙检：它是"从两种回话合并成一种"的判据，未合并的世界就是它今天红过的那个世界
    （翻面之前它按旧断言是绿的、按新断言是红的，这已经是它的牙）。
    第三趟（`<WINDOWS_PATH>`：把规则 3 那一步换成 `list(manifest), []`，即省略行原样发给模型）
    ⇒ **2 failed / 1 passed**：②打包面那条红（红字是"清单那一行还带着 source_id"），
    端到端对账那条同时红（它真在数 provider 收到的那一份），③那条不红 —— 三条判据各盯一层，互不代劳。
  - 端到端那条第一版判据是**写坏的**：拿整包字符串去比 `"withheld":{"count":1`，而 tool 消息的 content 自己是
    一段被转义的 JSON 文本 ⇒ 假红。改成照模型那样先 `json.loads` 解开再判结构（顺带把 `kinds[0].record_type/reason` 钉上）。
  - 同一批聚焦 suite 在**①③之后**跑过一次：**3 failed / 425 passed（102.84s）**，那 3 条与干净基线
    `<WINDOWS_PATH>` 逐条同名（`test_basic_workspace_tools_are_scoped_and_operational`、
    `test_workspace_write_is_atomic_and_patch_checks_expected_hash`、`test_bash_cancellation_terminates_the_child_process`
    —— 本机 `printf` / `sleep` 不在白名单 PATH 上那一条链）；在**①②③④全部落地之后**又跑过一次：
    `tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/agent_runtime tests/test_agent_stub_provider.py`
    ⇒ **361 passed / 0 failed**。全量 A/B 见下一条。
  - 全量 A/B 跑了三趟（①③ 之后 / ②工具面＋④ 之后 / ②打包面之后），整份输出分别在
    `<WINDOWS_PATH>`、`<WINDOWS_PATH>`、`<WINDOWS_PATH>`，失败名集合与 -025 那次逐条对表：
    **12 failed / 1430 passed / 12 skipped（282.07s）** ⇒ **12 failed / 1431 passed（288.24s）**
    ⇒ **11 failed / 1433 passed / 12 skipped（292.83s）**。
    末趟那 11 条与 -025 基线**逐条同名**（`comm -3` 两边都空 ⇒ 没有新增红、也没有红转绿），
    就是同一组 Windows 环境阻塞：POSIX 白名单 7、symlink 权限 3、Dockerfile 发布路径守卫 1。
    前两趟各多出一条红，都是锚点门
    （`tests/test_docs_anchor_check.py#test_the_whole_corpus_is_clean_even_without_the_upstream_tree`）：
    第一趟红在 DEV-20260927-019 用 `path#symbol` 引用的四个名字（`_RECORD_ID_LIST_KEYS`、`_RECORD_ID_MAP_KEYS`、
    `_filter_record_id_list`、`_filter_record_id_map`）—— 本片把它们删了 ⇒ 活符号锚点报"符号不存在"四格；
    第二趟红在 DEV-20260927-006 引用的那条判据名 —— ④把它**改名**了 ⇒ 同一族、另一个引信（**删**与**改名**都会喊）。
    两处处置一样：历史正文一字不改，只在下面补一句改口原因，死掉的写法退回普通代码跨度 / 换成活着的新名。
    这正是 `path#symbol` 相对 `path:行号` 的用处：**代码改了名或删了东西，档案自己会喊**，不用等下一位猜哪一行曾经对过。
    **绿侧净 +6，本批只解释得了 +5**（5 条新判据；④那条是改名翻面不增数）。多出来的那 1 条我没有归因清楚：
    末趟比上一趟总收集数多 1，而这两次之间我只往 `tests/` 里加了一条判据，`find tests -mmin -25` 也只有我碰过的
    两个文件变过 ⇒ 不是我这两批之外的并发改动，但也拿不出一条证据说它是谁。**记成未归因，不当"多测了一条更好"。**

- 浏览器门重跑（当前树上第二次，K06 收口要用的那格）：`npm --prefix frontend run test:browser`
  （`STORYIDE_PYTHON` 指到 `.venv\Scripts\python.exe` —— `frontend/browser-tests/pythonCommand.ts#backendPython`
  默认写的是 POSIX 那条 `.venv/bin/python`，本机不存在，属环境阻塞，未擅自改成跨平台）⇒ **95 passed / 1 failed，4.7m，gate_exit=1**。
  隔离那一面本轮又跑到 3 个 spec 同批绿（含改造后的 shared-vault 顺序耦合那两处），失败的只有 perf 那一条：
  单独静跑（`<WINDOWS_PATH>`，2.2m）读数 `openP95Ms=332`（样本 273…332）对 `DOC_OPEN_BUDGET_MS=300` ⇒ 超 32 ms，
  `budgetVerdict="judged"`、`cores=32`（≥ `minCoresForVerdict=4`）、同批 `bigOpenP95Ms=278`、`keyFeedbackP95Ms=18.8`、
  对照组 `controlSmallDocP95Ms=1.5` ⇒ 这一格是**判出来的红**，不是"未判"，也没有拿对照组当替代指标。
  未处置：perf 预算归 perf（OPEN-010 那串），本轮不为此放宽门槛。
- K01 盘点档的锚点腐烂读数（顺手量的一格，不改原文）：`... scripts/docs_anchor_check.py docs/implementation/k01-contract-inventory.md`
  ⇒ 162 格 **OK 25 / 无从判断 111 / 行号已漂移 26**；且本档**不在** `DEFAULT_DOCS` 语料里 ⇒ 主那道门不为它报红。
  两件事分开登记：①"免检面"写成 OPEN-026（新登记，不挡任何实施，挡的是"锚点门覆盖 K01 证据"这句误读）；
  ②那 26 格漂移是 2026-09-26 之后 `story_state.py` / `context_builder.py` / `agent_tools.py` 又长了几千行的结果，
  不是当时抄错 ⇒ 口径提示写在档案头上，原文一字不改。
- 验证命令 / 环境 / 结果汇总：上面各条已带完整命令与结果；`git diff --cached` 全程为空。
- 未做 / 风险 / 阻塞：
  ① **DEC-003② 打包面这一片做了，另两格如实留着**。顺带更正一条我自己读码读错的话：
     这一页早先（同条本段第一版）写的是"打包材料不走网关出口，它是拼进 prompt 的文本" —— **实测相反**：
     省略行从不进 `model_input`（`backend/context_prep.py` 里 `model_input = BLOCK_SEPARATOR.join(blocks)`，
     而 `blocks` 只由 included 那几行渲染），所以省略行进模型**只**经过网关那一个出口
     ⇒ 规则 3 落在边界上就够了，不需要在 `_omitted` 里预分两份投影。
     仍然漏的两格：(a) `sources` 里有一条**允许给出**的行，自己的 `path` 格子写着被挡载体的路径；
     (b) `model_input` 的块头里也出现同一个路径。两格按现状钉在判据里（哪天真挡住了，那条会红，逼回来改口），
     为什么没顺手扫掉：按 `path`/`label` 的值横扫能把 (a) 一次挡掉，但会把作者亲手交进来的 `selection:`
     选段的身份一起摘掉 —— 那是改作者看得见的输入。**要挡 (a)(b) 先得裁一句**：
     "允许给出的那一行能不能带着别人家载体的路径"，与 `model_input` 里那块状态/契约文本一起归 DEC-005 那一堆。
  ② **DEC-003④ 的 getter 那一半**：`#_ask_story_direction` 本片已合并（被挡与不存在同一句通用文案、
  不再走 deferred）。剩下的没合并的是**单条 getter**：被挡时模型拿到的是 `{chapter: null, withheld:{count:1}}`，
  不存在时拿到的是 `story_state_error: chapter not found` —— 仍是两个外部状态，仍是那条存在性探针。
  要合并就得让"不存在"也改口成通用文案（对外词汇变更），并想让拒绝也留作者侧审计就得给抛错那条路
  另开一条带身份的通道（今天抛错只有 `is_error` 那一格，没有身份与理由）—— 两句都不是本片的判据能替作者定的，
  登记为待裁继续跟（DEC-003 那句写的是"同一外部状态"，实施到哪一档要作者点一次）。
  ③ 清单表 `tests/test_tool_scope_inventory.py` 量的是**处理器返回的那一份＝作者侧**，③④ 之后模型侧与作者侧
  已经是两份东西。本表 `IDENTITY_LABEL_OPEN` 那一格今天按"作者侧带着它＝性质"钉，不再写"等裁"；
  把整张表重锚到模型面（每个探针改问 `#withheld_for_model` 之后的那一份）是另起一片的事。
  ④ 浏览器门那 1 条 perf 红；⑤ 真 Provider canary 仍未跑（作者门）；⑥ -021/-022 的删除侧与 thread 独立判据仍挂着。
  ⑦ **DEC-004 的开量读数**（本片顺手量的，三条都是读数不是结论）：
     (a) `backend/context_builder.py#_project_inventory` 那份 `project_summary` 里 `count`/`exists`/`summary`
     逐条是**裁前全表**（`store.list_*()` 不带视角），可它**一个消费者都没有** —— `grep -rn project_summary backend/`
     只命中它自己那一行赋值。所以 DEC-004 那句"标量按裁后重派生"对这堆**没有可改的对象**，
     真正的问题是另一件事：每次 `build_context` 都为没人读的字段读最多 20 个章节文件（磁盘 I/O）＋ 五张全表。
     删它是对外契约变更（产物里少一格），不删它就是白付一遍 I/O —— 两种都不该由我这一片替作者定。
     (b) 同一层的 `graph_result_count` 取的是 RAG 检索条数，而检索发生在 `_apply_scope` 之前 ⇒
     这个数会随"隐藏材料有多少"动。它同样没被 `_context_bundle` / `get_current_context` 端给模型（子集里没有它）。
     (c) **真正还活着的一格**：`backend/context_builder.py#build_context` 末尾那个 `fingerprint`
     把整份 manifest（含被挡行的 `content_fingerprint`，那份指纹是**被挡正文自己**的 sha256，
     见 `backend/context_prep.py#_omitted` 与 `backend/context_builder.py#_source`）喂进了哈希 ⇒
     "改隐藏记录不许改可见投影与其指纹"这句今天**不成立**：改一条被挡的正文，POV 档拿到的 `fingerprint` 就变。
     要修得先答一句归属：**"裁后投影"由谁建** —— 现在摘身份在网关（DEC-003②③ 的落点），
     而哈希在打包层算，两边不是同一份东西。要么打包层自己产一份"可见投影"再对它哈希（把 ②③ 那一步搬上来，
     网关只负责不再二次裁剪），要么把网关那份投影交回打包层复用（两个 owner 互相依赖）。
     这决定改的是内部契约形状，**登记成 OPEN-027 继续跟，不在这一片替作者定**。
- 退出条件逐项结论：DEC-003 四个可判分量里，**①②③ 三面已实施**（②含工具面与打包面两处载体，
  剩下两格如实钉成"现状"并写清为什么不顺手扫掉），④ 做了暂停面那一半；
  证据是 5 条新判据 ＋ 1 条翻面 ＋ 1 条按新事实重钉的端到端对账，三趟牙检各自只红自己那一层。
  ④ 的 getter 面未做 ⇒ **不判 DEC-003 完成**，也不判 K06 / K02 阶段验收完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/agent_tools.py`、
  `backend/agent_runtime/tools.py`、`tests/test_agent_tool_scope.py`、`tests/test_agent_stub_provider.py`、
  `tests/test_agent_history_scope.py`（端到端对账那条按新事实重钉）、
  `tests/test_tool_scope_inventory.py`（两处口径注释）、`docs/implementation/k01-contract-inventory.md`（口径提示的 DEV 号）、
  本文（本条记录 + OPEN-019 状态 + OPEN-026 新行 + DEV-20260927-019 那四处锚点的改口注
  + DEV-20260927-006 那条判据改名后的跟换）。
  AGENTS.md 未动；作者 / Codex 的并发在制品（README.md、RTK.md、docs/PROJECT*.md、plans、rebuild-progress、
  frontend/*、backend/main.py、backend/story_knowledge.py、backend/context_prep.py）未改。
- 下一步：① DEC-003④ 的 getter 那一半要不要合并（那要把"不存在"也改口成通用文案 ＝ 对外词汇变更，
  且要给抛错那条路另开一条带身份的审计通道）；② "允许给出的那一行能不能带着别人家载体的路径"
  与 `model_input` 里那块状态/契约文本一起归 DEC-005；③ 之后才是 DEC-004…008；④ 清单表重锚到模型面另片。


### DEV-20260927-028 — K02 片：反向同步 thread 那一支的"绿"是借来的 —— 补一条独立守卫判据（-021 未做①闭合）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-027（我自己上一条）。
- 依据 / 决策 ID：DEV-20260927-021 的"未做①"；作者在册要求"其它更新入口要逐条核实、不许类推"与
  "带了 `expected_*` 不等于有守卫"。这一片不新裁任何事，只把一条**已经写进档案的怀疑**做成实测。
- 改动范围与原因：
  - 只加判据，**产码一行没动**：`tests/test_story_knowledge_cas.py#test_the_thread_branch_is_guarded_even_when_every_list_read_is_stale`。
  - 为什么原来那条不算数：四个 upsert 共用的那条 parametrized 判据靠 `#_stale_first_list` 演"读现值读到旧快照"，
    而它只演**第一次** `list_threads`。`backend/story_record_markdown.py#sync_story_rule_documents` 里 thread 那一支
    在自己的循环中读现值读了两次（先扫成员、再按标题取 `existing`）⇒ 喂给 `#_sync_write` 的那一行是新值，
    守卫压根没被试过。DEV-20260927-021 当时把这件事钉成 `calls >= 2` 的"读数说明"，但**没有一条会因此变红**。
  - 新判据把**每一次** `list_threads` 都演成旧快照，只留 `#_sync_write` 撞车后自己那一次 `get_thread` 读到现值，
    并分开钉三件事：①作者同时写的那一格活着且同步自己那一格也落地；②第一次写带的是那枚**过期**令牌
    （`stale["updated_at"] in stamps`）—— 少了这一句，"结果对"仍然可以是"多读一次表"给的；
    ③第二次写带的是新令牌且 `get_thread` 确实被走过（救场的是重算，不是又一次读表）。
- 实测（牙检 `<WINDOWS_PATH>`：把 `#_sync_write` 那枚 `expected_updated_at` 换成 `None`，
  跑完按字节 sha256 回读一致并复原）：摘掉守卫 ⇒ **8 failed / 20 passed**，其中
  **本条新判据红**（红在"过期那枚令牌没出现在写里"这一句上），而
  `test_a_rule_document_sync_must_not_erase_a_concurrent_metadata_key[thread]` **仍然绿** ——
  这正是"那一格的绿是借来的"的实验证据，不再只是我读码读出来的说法。
  同一趟还带红另外 6 条（entity / relationship / fact 三支规则文档同步、来源戳四支），
  说明这一枚令牌是这八个入口共用的那一道守卫，与 -021 "四支并成一份 owner" 那句一致。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`，`TEMP=TMP=TMPDIR=<WINDOWS_PATH>`）：
  - `... -m pytest -q tests/test_story_knowledge_cas.py -k thread_branch` ⇒ **1 passed**（先证明它能立住，再去做牙检）。
  - `... -m pytest -q tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_story_state.py tests/test_story_api.py`
    ⇒ **64 passed / 0 failed**。
  - 牙检见上；`restore sha256 match: True`（产码逐字节回到改前）。
  - 本条记录写入后还要重跑 `scripts/docs_anchor_check.py` 那一门（新记录里有 `path#symbol` 引用）。
- 未做 / 风险 / 阻塞：
  ① DEV-20260927-022 的"未做①"**已闭合**（下一条 `#DEV-20260927-029`：三张表的删除换上会前进的令牌，
  五处调用点各交出**自己读到的那一行**的 `updated_at`，M1/M2 两层各自会红 —— 调用点与存储层分开钉）。
  剩下的"未做②"仍挂着：同一处 `store.delete_entity(record["id"])` 一个守卫都不带，那是"从来没有令牌"的另一格，
  要从那一片另起一次量，不许从这一片类推。
  ② 那条 parametrized 判据的 `[thread]` 一格今天仍然会"无守卫也绿"（我只在它旁边补了一条会红的，
  没有把它改成一条也要求证守卫的 —— 两支判据分工不同：那条管"四支都别丢工作"，这条专管"这一支真有牙"）。
  ③ 全量 A/B 与浏览器门：见本条之后的补记。④ §8-1 / §8-2 仍等作者裁，不在这次六项授权范围内。
- 退出条件逐项结论：K02"真实 CAS"这一格现在**八个入口每一个都有一条会红的钉**（此前 thread 那一支是
  唯一"只靠读码说法"的）；DEV-20260927-021 的未做①闭合。**仍不判 K02 阶段验收完成** ——
  ①③④未清，且 DEC-004…007 与 DEV-20260927-027 的两格未挡读数都还开着。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空，实测 `git status --short` 里
  `docs/DEVELOPMENT.md` 与这批 tests/ 文件都还是未跟踪/未暂存状态）。改动面：
  `tests/test_story_knowledge_cas.py`（新增一条判据）、本文（本条记录 + 在 DEV-20260927-021 的未做①上标闭合）。
  产码未动；AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① -022 的删除侧两处（先量"删到被人改过的行"会怎样，再谈改）；② 全量 A/B 复跑并回填本条；
  ③ DEC-005（判不动的自由文本默认排除，第四堆 11 格 + 系统指令索引）—— 它不等 OPEN-027 那句归属裁定。

### DEV-20260927-029 — K02 片：反向同步那五处删除带上会前进的令牌（-022 未做①闭合；顺带把我自己写错的一条判据抓出来）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-028。
- 依据 / 决策 ID：DEV-20260927-022 未做①（作者 2026-09-25 第 2 条在册要求"其它更新入口逐条核实、不许类推"）。
  -022 当时特意写明"删除撞车的后果与整列覆写不是一件事，判据形状要另想，不许照搬本片写法"—— 这一片就是那条另想。
- 改动范围与原因：
  - `backend/story_state.py`：`#delete_fact`、`#delete_relationship`、`#delete_thread` 各多一个 `expected_updated_at`，
    守卫进 SQL（`AND (? IS NULL OR updated_at = ?)`）+ 检查 `rowcount` 后抛 `revision conflict`，
    与同文件 `#delete_entity` 已有的那一形**逐字同构**（不是新发明）。原来那枚 `expected_revision_id` 保留 ——
    它实测不前进（DEV-20260927-020），但删掉它会顺手改掉"调用方自填版本不符就不删"这一层既有语义。
  - `backend/story_record_markdown.py#sync_story_rule_documents` 里 `remove_stale_record` 的**五处**删除
    （删实体时连带删的关系 / 事实，以及按文档缺块删的关系 / 事实 / 故事线）都把**自己读到的那一行**的
    `updated_at` 交出去。撞车之后不静默：外层那圈本来就 `mark_skipped(...)` 并写进 `result["errors"]`。
  - 判据（`tests/test_story_knowledge_cas.py`）：
    `#test_a_delete_with_a_stale_updated_at_expectation_is_blocked_in_sql`（三张表各一格，含"新令牌删得动"的反向对照）、
    `#test_the_reverse_sync_must_not_delete_a_row_another_writer_just_changed`（竞态窗口 + `skipped`/`errors` 报告 +
    撤掉并发写后"确实删得掉"的反向对照）。
- 我自己写错的一条判据（如实记，不静默改掉）：第一版把并发写插在**跑同步之前**，然后断言"同步不许删"。
  它红得很干净，红出来的读数是"行被删了、`status: synced`、`errors: []`" —— 我当时差点把这写成一条产品缺陷。
  量下去才发现那**不是竞态**：同步自己读到的就是改后的新值，守卫按同一份读匹配上，
  而"作者把文档里那一块删了 ⇒ 记录跟着删"正是这一支的设计行为。窗口必须钉在"同步读完候选之后、动手删之前"
  （做法：包住 `list_relationships`，先把行交出去、再落那一笔写）。
  ⇒ 教训与 `story-scope-test-traps` 里"守卫助手自己先重读现值"是同一族：**判据要量的是窗口，不是先后顺序**。
- 实测 / 牙检（两处独立变异，跑完按字节 sha256 复原一致，见 `<WINDOWS_PATH>`）：
  - M1 只撤调用点那枚令牌（`remove_stale_record` 里关系那一处）⇒ **1 failed / 22 passed**，
    红的正是那条竞态判据 ⇒ 它确实是在测"这个调用方有没有把它读到的令牌交出来"，不是只测存储层有守卫。
  - M2 只撤 SQL 里那句守卫 ⇒ **2 failed / 21 passed**：存储层那一格与竞态那一格同时红。
  - 两趟都 `restore ... : True`。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`，`TEMP=TMP=TMPDIR=<WINDOWS_PATH>`）：
  - 先红：三格 `TypeError: ... got an unexpected keyword argument 'expected_updated_at'` + 竞态那一格红（当时的产码会删）。
  - 修后：`... -m pytest -q tests/test_story_knowledge_cas.py` ⇒ **23 passed**；
    `... tests/test_story_state.py tests/test_story_api.py tests/test_story_knowledge.py
    tests/test_backup_restore_gates.py tests/test_story_navigation.py` ⇒ **80 passed**。
  - 全量 A/B（整份输出 `<WINDOWS_PATH>`，失败名集合与 -025 / -028 那两次逐条对表）：
    **11 failed / 1438 passed / 12 skipped（292.74s）** —— 11 条与基线**逐条同名**（`comm -3` 两边都空），
    绿侧 **+4** 正是本批新增的四格（三张表各一格 + 竞态那一格），没有一条既有的红转绿或绿转红。

- 未做 / 风险 / 阻塞：
  ① DEV-20260927-022 的**未做②**照旧挂着：同一处 `store.delete_entity(record["id"])` **一个守卫都不带**。
  本片故意不顺手补 —— 那是"从来没有令牌"的另一格，要先照同一办法量出窗口再改，补进去就成了我刚批评过的类推。
  ② HTTP 那条删除入口（`#_delete_story_record_impl`）今天仍只带 `expected_revision_id`；
  它与反向同步不是同一个调用方（它自己就在同一趟里读过现值），要不要也交 `updated_at` 要单独量，不类推。
  ③ 浏览器门未跑（这批判据没有一条落在浏览器面上）。④ §8-1 / §8-2 仍等作者裁。
- 退出条件逐项结论：K02"真实 CAS"的删除族现在有三张表带**会前进**的令牌、有五处调用点、有两层各自会红的牙；
  -022 未做①闭合。仍**不判 K02 阶段验收完成**（①②③④未清）。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/story_state.py`、
  `backend/story_knowledge.py`、`tests/test_story_knowledge_cas.py`、本文（本条 + 在 DEV-20260927-022 的未做①
  与 DEV-20260927-028 的未做①上标闭合/改口）。AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① 同一办法量 `delete_entity` 那一格（-022 未做②）与 HTTP 删除入口；② DEC-005 的判不动自由文本；
  ③ 清单表重锚到模型面；④ OPEN-027 那句归属请作者点一句，之后才动 DEC-004。

### DEV-20260927-030 — DEC-005 第一片：项目自带技能默认不进 POV 模型输入（三格载体 + 系统指令索引）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-029。
- 依据 / 决策 ID：DEC-005（OPEN-022，`#DEV-20260927-026`）那句
  "项目技能名字 / 描述 / 正文及系统指令里的项目技能索引同样排除；平台通用指令不受项目材料规则牵连"。
  这一片只做**技能**这一族；DEC-005 列的另外几族（未标注记忆、规则原文、项目行自由文本、
  允许行里搭车的备注）见"未做"。
- 改动范围与原因：
  - `backend/agent_tool_files.py#project_skill_material_hidden`（新，一处 owner）：这一趟能不能把项目技能文本
    给模型 —— 只看统一范围判定那个 `filtered`（判定对这类文本没有答案 ⇒ 按裁决默认排除，
    不拿"模型改一段摘要"冒充权限判定）。
  - `#_list_skills`：`source == "project"` 的行从 `skills` **和** `skipped` 两串里一起摘掉，
    回 `excluded.project_skills` 的数目（不留名字）。
  - `#_view_skill`：项目技能在视角档抛与"根本没有这一份"**逐字相同**的 `skill not found` 之外的通用文案
    `"skill unavailable"`；原路径那句带着请求里的名字，所以连不存在那一支也一起换成不点名的通用句
    （DEC-003④ 在技能面上顺手做掉 —— 技能的名字本身就是 DEC-005 要挡的东西，留着差别就是留着探针）。
  - `backend/agent_skills.py#system_prompt_index`：多一个 `include_project_skills`；
    两处 `skipped.append` 现在写 `source` —— 没有这一格，`skipped` 就是**挡不住的第三格载体**。
  - `backend/agent_harness.py#instructions_for`：索引这条路**不经过**网关出口（它拼进 system prompt），
    所以这一格要自己接同一个判定；用的是同一个 owner，不是第二份口径。
- 实测：
  - 新判据两条，都先红后绿：
    `tests/test_agent_tool_scope.py#test_a_project_skill_is_excluded_from_a_pov_run_in_all_three_carriers`
    （先红的红法＝POV 的清单里还带着整条描述；三条断言分别盯 描述 / 名字 / `skipped` 那串，
    并且先钉住"作者档确实读得到、坏技能确实进了 `skipped`"这个前提 —— 否则后一句"没漏"只是"没量到"）、
    `#test_the_system_prompt_index_omits_project_skills_for_a_pov_run`
    （先红的红法＝`lamp-disclosure-pacing` 就在系统指令里；这条还反向钉住平台技能**必须**留在索引里，
    挡过头也是错）。
  - **12 个红里有一个是我自己的账**：第一次全量 A/B 多出的那名是
    `tests/test_agent_memory.py` 里的 test_a_project_skill_description_enters_the_pov_system_prompt_measured
    —— 片 19 那条登记**按它自己 docstring 写的约定红**
    （"改好了这条也会红（那时要把登记改成『已处置』并链接原句，不是把判据删掉）"）。
    处置照原约定走：重钉成
    `tests/test_agent_memory.py::test_a_project_skill_description_no_longer_enters_the_pov_system_prompt_measured`，保留片 19 那把**两档对比**的尺子
    （作者档那一行逐字仍在且钉出整行形状 `- 名字: 描述`，POV 一档整行必须没有 —— 只断言"POV 没有"会被"哪里都没有索引"糊过去），
    并在 `#DEV-20260927-004` 上按"新记录更正 + 链回原处"补写，当年那句"本轮不改生产代码"不删。
    符号改名会把文档门改红（那条记录以 `path::symbol` 引用它），所以引用一起改口，不是留给下一次。
  - 重钉后再牙检（`<WINDOWS_PATH>`，同一把变异：`_project_skill_material_hidden` 永远 `False`）
    ⇒ **3 failed**：本片的三条判据各红一次，含刚重钉的那条 ⇒ "在册≠有牙"这一格这次是量过的；复原 `restore sha256 match: True`。
    （这一趟的目标清单只有 `test_agent_memory.py` + `test_agent_tool_scope.py` 两个文件，
    所以下面那条早期牙检里的清单表判据不在其中 —— 两次红名不重合，各记各的。）
  - 牙检（`<WINDOWS_PATH>`：把 `_project_skill_material_hidden` 改成永远 `False`，跑完 sha256 复原）
    ⇒ **3 failed**：上面两条 + `tests/test_tool_scope_inventory.py#test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows`。
    第三条是关键：清单表把 `list_skills` / `view_skill` 从第四堆搬进有闸堆之后，**它自己那把尺子**会盯着这两格，
    不是我把它们划过去就完事。
  - 分区改动：`26 / 1 / 11 / 3 / 3` ⇒ **`28 / 1 / 9 / 3 / 3`**（两张表里都写了来历；
    `TEXT_LEAK_OPEN` 原地留了一条指路注释）。清单表探针也改了一处：`view_skill` 在 POV 档现在是**拒答**，
    拒答就是一种"这一面没带材料"，而哪天不拒了，标记会重新出现在 payload 里，那两把尺子当场红。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`，`TEMP=TMP=TMPDIR=<WINDOWS_PATH>`）：
  - `... -m pytest -q tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/agent_runtime`
    ⇒ **343 passed**。
  - `... tests/test_agent_skills.py tests/test_agent_rebuild.py tests/test_agent_planning.py tests/test_agent_p08_checkpoint.py`
    ⇒ 4 failed，四条**全在册基线里**（`comm` 对过 `<WINDOWS_PATH>` 的失败名单）：POSIX 白名单 3 +
    那份 `write_text` 在 Windows 上写出 CRLF 的技能文件测试 1。
  - 真库守卫 `-p vaultguard`（`<WINDOWS_PATH>`）⇒ `[vaultguard] clean: no test touched <REPO>\data\.storyide`，且 **11 failed / 1440 passed / 12 skipped（265.50s）**，失败名与上一趟逐条同名（`comm -3` 双向空）。
  - 全量 A/B 第一趟 `<WINDOWS_PATH>` ⇒ **12 failed / 1439 passed / 12 skipped（289.86s）**：
    基线 11 名逐条同名（`comm -13 <WINDOWS_PATH>` 只多出上面那条登记红），**新增产品回归 0 名**。
  - 重钉后第二趟 `<WINDOWS_PATH>` ⇒ **11 failed / 1440 passed / 12 skipped（268.25s）**，失败**名集合**与基线 11 名逐条同名（`comm -13` 双向都空：新增 0 名、消失 0 名 —— 口径是按名比，不是按数比）。总数与基线（`<WINDOWS_PATH>` 11 failed / 1438 passed / 12 skipped）差 2 条 passed，正是本片新增的两条判据；那条 12th 红已按上面的重钉口径转绿。
- 未做 / 风险 / 阻塞：
  ① DEC-005 其余四族没动，`TEXT_LEAK_OPEN` 仍 9 格：`get_current_context` / `preview_story_context` 的
  规则文档正文与未披露章正文、`get_story_rules` 的设定原文、`search_files` / `search_story_context` 把
  `SKILL.md` 与规则文档当检索语料捞出来那几格、`search_agent_memory` 的未标注记忆、`get_story_project`
  的项目行文本、以及片 25 那格"允许给出的那一行里搭着的别人家标题"。
  ② 注意 ① 里有一格与本片的**范围不一致**（如实记，不当已处置）：`search_files` / `search_story_context`
  走的是文件检索，本片的 `_project_skill_material_hidden` 管不到它们 —— 也就是说
  "技能不进 POV"这句话现在对**清单与正文两个读面**成立、对**把它们当语料搜出来**那一面还不成立。
  〔2026-09-27 片 28 闭合这一格：四条入口（`read_file` / `list_directory` / `search_files` /
  `search_story_context`）都接上同一个 owner，并有判据与牙 —— 见 `#DEV-20260927-031`。上面那三行是本片当时的实情，不改写。〕
  ③ 浏览器门未跑（这批判据都不落在浏览器面上；`frontend/src` 与 `frontend/dist` 未改）。
  ④ §8-1 / §8-2 与 OPEN-027 仍等作者；DEV-20260927-027 的"未做②"（getter 那两种外部状态）也还开着。
- 退出条件逐项结论：DEC-005 的**技能族**（含索引那一格）有判据、有牙、且清单表跟着改册；
  其余四族未动 ⇒ **不判 DEC-005 完成**，也不判 K06 阶段验收完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/agent_tools.py`、
  `backend/agent_skills.py`、`backend/agent_harness.py`、`tests/test_agent_tool_scope.py`、
  `tests/test_agent_memory.py`（片 19 那条登记重钉）、`tests/test_tool_scope_inventory.py`、
  本文（本条 + 在 `#DEV-20260927-004` 的登记与引用上改口 + OPEN-022 现状）。
  AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① 把 ② 那格（把技能当检索语料）接进同一个 owner〔已完成，`#DEV-20260927-031`〕；② 再做规则文档与未标注记忆那几格；
  ③ DEC-004 等 OPEN-027；④ -022 未做②（`delete_entity` 一格）另起。

### DEV-20260927-031 — K06 片 28：项目技能在**文件系统与检索那一面**还有四条入口，全部接上同一个 owner（闭 DEV-030 的"未做②"）

> 〔2026-09-27 更正（`#DEV-20260927-032`）：本条写"技能族到此闭合"是**漏了一处**的说法 ——
> `git_diff` 在 POV 档仍把技能正文整块带回，实测在 032 那片补上了；本条正文一字未删。
> 同一片把本条引用的共用谓词 `_inside_hidden_skill` 改名为 `_inside_hidden_path`（它现在服务技能与规则文档两族）。〕

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-030。
- 依据 / 决策 ID：DEC-005（OPEN-022，`#DEV-20260927-026`）那句"项目技能名字 / 描述 / 正文……同样排除"。
  本片闭掉 `#DEV-20260927-030` 的"未做②"（那句如实记的**范围不一致**：技能不进 POV 只对清单与正文两格成立，
  把它们当**检索语料 / 工作区文件**的那几面不成立）。
- 先量后改（两把探针，不读码猜）：`<WINDOWS_PATH>`、`<WINDOWS_PATH>` 量出四条没接闸的入口
  1. `read_file(path="skills/<名字>/SKILL.md")` 在 POV 档**整份带回正文**（原有的闸只认"这一章的笔记路径"，技能不是章）；
  2. `list_directory(recursive=True)` 在 POV 档带出两份技能目录名连 `SKILL.md` 路径 ——
     其中一份是**故意加载失败**的那份，也就是说这一面比技能自己的清单（`list_skills` 已挡的三格载体）**还多看得见一格**；
  3. `search_files` 在 POV 档 `max_results=20` 时四行命中里三行是技能；`max_results=1` 时拿到的**就是**技能那一行
     （实测 `files_scanned=1`、`truncated=True`）⇒ 片 16/17 那一族（先切后滤吃掉名额）的又一个形状，不是"少挡一行"；
  4. `search_story_context` 走混合检索，把两份 `SKILL.md` 当笔记语料带回（词法 / 向量 / 图三条通道都给它算过分数）。
  还量了一条决定"这是不是产品缺陷"的前提：生产里 `workspace_root_provider` **没有第二处传法**
  （`backend/agent_host.py#get_story_agent_service` 只交 store 与 notes_root 两个 provider，
  `AgentService.__init__` 那行默认 `workspace_root_provider or notes_root_provider`）
  ⇒ 技能根就住在笔记语料里，上面四格不是夹具形状。
- 改动范围与原因（判定只一处、目录名只一份）：
  - `backend/agent_skills.py#project_skill_roots`（新）+ `#PROJECT_SKILL_ROOT_RELATIVES`：
    `SkillRuntime` 的发现路径与文件 / 检索面的排除路径**共用这一份**目录名清单（此前那个元组内联在 `__init__` 里，
    要再排除就得抄第二遍 —— 抄一份就是改一处漏一处）。
  - `backend/agent_tool_files.py#hidden_skill_roots` / `#is_inside_hidden_path`：把**既有**判定
    `_project_skill_material_hidden` 翻译成路径形状；四个入口都问它，不在调用点各判一次视角。
  - `#_read_file`：被隐掉的路径报**与"这个路径不存在"逐字同句**（DEC-003②）。为了让"同句"是同句，
    把 `_workspace_path` 回显文本的拼法抽成 `#_workspace_path_text`（原来那行 `str(raw).strip() or "."` 若在两处各写一遍，
    早晚会长得不一样，那时就又做成了一支存在性探针）。
  - `#_list_directory` / `#_search_files`：跳过发生在 `max_entries` / `max_results` 那一步**之前**（挡下的不许占可给那一行的名额），
    并回 `excluded` 的**计数**（不报名字）。
  - `backend/story_rag.py#lexical_search` / `#_dense_search` / `#_hybrid_note_retrieval` / `#retrieve_story_context`：
    多一个 `exclude_paths`，在**取数层**跳过；`excluded_counter` 把裁掉多少带回。
    `#ensure_rag_index` / `#_note_chunks` **故意不动**：索引是共享产物，按视角去删它会让一趟 POV 请求
    把作者那一半的分块删掉（那是另一种数据丢失）。⇒ 如实写：**索引里仍然存着技能分块**，只是不进模型输入。
- 判据 2 条（都先红后绿，红法各不同）：
  `tests/test_agent_tool_scope.py#test_a_project_skill_is_invisible_to_the_workspace_file_tools_on_a_filtered_run`
  （第一次红的红法＝`read_file` 压根不报错；含"两档对比"：作者档整份读得到 + 章节条目在 POV 清单里一条不少，
  以及被挡与不存在**同一句文案**那条）、
  `#test_a_project_skill_does_not_take_a_slot_in_the_workspace_search_faces_on_a_filtered_run`
  （红法＝POV 的文件搜索还带着技能正文；这条同时钉"名额让给可给的章节行"与"检索语料里没技能"）。
- 清单表改册：`tests/test_tool_scope_inventory.py` 把"项目技能的正文"从 `search_story_context` 的在册读数撤下，
  `search_files` 那格当年"没有技能那一项"写明是**用词避开的巧合**（片 13 自己就留了这句怀疑，本轮换成真命中的词复测证实）。
  分区 **28 / 1 / 9 / 3 / 3 不变** —— 这两格还漏规则文档那一族，堆没动；表头补了片 28 这一段来历（历史只追加，不改当年读数）。
- 牙检五处（`<WINDOWS_PATH>`，跑完 `restore sha256 match: True`）：
  V1 撤 `read_file` 的隐句 ⇒ 判据 1 红；V2 撤目录清单的 `continue` ⇒ 判据 1 红；V3 撤文件搜索的跳过 ⇒ 判据 2 红；
  V4 撤检索语料的传参 ⇒ 判据 2 **+ 清单表那条**红（表的尺子自己盯着这一格，不是我把读数划掉就完事）；
  **V5 把文件搜索改成"先切后滤"** ⇒ 按预期**只红"名额"那一句**（`assert [] == ['章节/0001.md']`），
  而"POV 没有技能"那一句在这把变异下仍绿 ⇒ 两条断言不重复、名额那半有独立的牙。
  V5 第一次我写错：末尾那次过滤没分档，先把**作者档前提**打红了（`[] == ['skills/…']`），
  改对（只在有排除根的那一趟过滤）才量到想问的那一句 —— 错的那版也按原样记在这里。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`，`TEMP=TMP=TMPDIR=<WINDOWS_PATH>`）：
  - `... -m pytest -q tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py` ⇒ **70 passed**。
  - `... tests/test_agent_skills.py tests/test_document_workspace.py tests/test_ai_jobs_rag.py tests/test_story_rag_invalidation.py`
    ⇒ 3 failed，三条**全在册基线里**（符号链接特权 2 + Windows `write_text` 写出 CRLF 那份技能文件 1）。
  - `py_compile` 三个改动文件 ⇒ 通过；`grep MUTANT backend/ tests/` ⇒ 无残留。
  - `scripts/docs_anchor_check.py` ⇒ 锚点 2681：OK 539、无从判断 414、上游不可核对 1728、**符号不存在 0**
    （这次往 `story_rag.py` / `agent_tools.py` 中间插行没有把任何行号引用改红，是按门判的，不是按"应该没事"判的）。
  - 全量 A/B + 真库守卫：`<WINDOWS_PATH>` ⇒ **11 failed / 1442 passed / 12 skipped（264.95s）**，
    失败**名集合**与基线 11 名逐条同名（`comm -13` / `comm -23` 双向都空 ⇒ 新增回归 0 名、消失 0 名），
    passed 比上一趟多 2 条就是本片新增的两条判据；`[vaultguard] clean: no test touched data\\.storyide`。
- 未做 / 风险 / 阻塞：
  ① DEC-005 其余三族仍未动：规则文档原文、未标注记忆、以及片 25 那格"允许给出的那一行里搭着别人家的标题"
  （DEC-005 现在多了一句依据 —— "自由文本字段独立于所属记录判定，记录可给不代表 notes 可给"）。
  ② `excluded` 那个**计数**要不要给模型，本片按 `_list_skills` 已有的形状做了"报数不报名"；
  但 OPEN-019 那句"被挡记录的身份 / 路径 / 存在性探针要留痕到哪一格"**仍是等裁**，这句不是我替作者定的。
  ③ RAG 索引里存着技能分块（见上"故意不动"），要连索引一起按视角走，得先裁"索引是不是共享产物"。
  ④ **裁句有两种读法**：DEC-005 写"项目描述保留为作者元数据、不新增披露轴"，
  这既可读成"豁免照给"，也可读成"仍属判不动文本、要排除"。本片**没有据这句话改任何读数**，
  登记为 OPEN-028 等作者点一句（不许类推）。
  ⑤ 浏览器门未跑（这五格判据都不落在浏览器面上；`frontend/` 一行未改）。
- 退出条件逐项结论：DEC-005 的**技能族**（清单、正文、系统索引、文件系统遍历、检索语料五处）
  第一次全部有判据、有牙且清单表跟着改册；其余三族未动 ⇒ **不判 DEC-005 完成**，也不判 K06 阶段验收完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/agent_tools.py`、
  `backend/agent_skills.py`、`backend/story_rag.py`、`tests/test_agent_tool_scope.py`、
  `tests/test_tool_scope_inventory.py`、本文（本条 + 在 DEV-20260927-030 的"未做②"上标闭合）。
  AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① 规则文档那一族（同一个 owner 已经能认路径，剩下的形状量过）；② 片 25 那格按"自由文本独立于记录"裁；
  ③ OPEN-027 那句归属请作者点一句，之后才动 DEC-004。

### DEV-20260927-032 — K06 片 29：规则原文那一族接上同一个 owner，并更正我上一片"技能族五处入口"那句（漏了 `git_diff`）

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-031（我上一片写的）。
- 先更正上一条（归档规则第 5 条：新段更正 + 链回原处，不静默改写）：
  `#DEV-20260927-031` 写"项目技能那一族**五处**入口全部实施"，本片实测到那是**漏了一处**的说法 ——
  `git_diff` 在 POV 档照样把技能正文整块带回（`<WINDOWS_PATH>`：`[git_diff pov] 带出=['技能正文']`，
  而它自己在清单表里的在册读数早就写着"项目技能的正文"，是我写那片时没去对那格）。
  技能族今天才是**闭合**的：六处（`list_skills` / `view_skill` / 系统指令索引 / `read_file` / `list_directory` +
  `search_files` / `search_story_context` / `git_diff`）。同一片还把 `_hidden_skill_roots` 的共用谓词改名为
  `_inside_hidden_path`（它现在服务两族路径），那片里对旧名的引用跟着改口 —— 见本文对 031 那条的补充。
- 依据 / 决策 ID：DEC-005（OPEN-022，`#DEV-20260927-026`）那句"未标注记忆、**规则原文**、项目技能名字/描述/正文
  及系统指令里的项目技能索引同样排除"。本片做**规则原文**那一族的工具面。
- 实测先行（`<WINDOWS_PATH>`，用清单表自己那座库 `_vault` 与它自己的调用器 `_invoke`，两档各问一次）：
  POV 档带出"规则原文"标记的有 `get_story_rules`、`read_file("人物.md")`、`search_story_context`、
  `get_current_context`、`preview_story_context` 五格，作者档同样带出 ⇒ 这条通道从来就不问视角。
  同时量到两点与技能不同、**不能类推**的地方：
  ① 规则文档的**文件名**不是要挡的东西（DEC-005 排的是原文；`list_directory` 报 `人物.md` 仍算合法上下文，
  片 21 那句"可读文件的名字"就是这么定的）⇒ 这一族只挡正文/条目/差分块，不挡名字；
  ② `get_story_rules` 的回包本来就有 `exists: false` 这一档 ⇒ 可以留空壳，但那会被模型读成"作者还没写规则"，
  比"报名字"更坏，所以选择整格不给 + 报数。
- 改动范围与原因（判定仍一处、目录/文件名各只一份）：
  - `backend/story_rule_documents.py#story_rule_document_paths`（新）：四份规则文档的路径**只从**
    `STORY_ENTRY_DEFINITIONS` 派生（那张表已经有主，抄文件名就是第二份口径）。
  - `backend/agent_tool_files.py#hidden_project_text_paths`（新）：这一趟要隐掉的 = 项目技能整棵子树 + 四份规则文档；
    仍只问 `_project_skill_material_hidden` 那一处。`#_inside_hidden_skill` 改名 `#_inside_hidden_path`（服务两族）。
  - `#_read_file` / `#_search_files` / `#_search_story_context`：从"只管技能"换成问 `_hidden_project_text_paths`。
    `#_list_directory` **仍**用 `_hidden_skill_roots`（见上面①那句不类推）。
  - `#_get_story_rules`：过滤档回 `documents: {}` + `excluded.rule_documents = N`（N 只数真的存在的那些），
    不留四行空壳、不报名字。
  - `#_filter_git_diff_by_scope`：认不出章节不等于不用管 —— 块路径落在隐掉的那些里就整块不回，
    返回值多一位"裁掉几块"；`#_git_diff` 把它写成 `excluded.project_text_blocks`。
  - 计数键改名：`project_skill_files` / `project_skill_chunks` ⇒ `project_text_files` / `project_text_chunks`
    （同一处混着两族材料，再按族分键就会互相看不见）。**改名要改两处**：产码 + 片 28 那两条判据的断言，
    两片判据都跟着改了，不是把断言放宽。
- 判据 2 条，都先红后绿，红法各不同：
  `tests/test_agent_tool_scope.py#test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces`
  （先红＝`_get_story_rules` 压根不挡；这条还钉"作者档本来读得到"这个前提，以及被挡与不存在**同一句**文案）
  `#test_a_rule_document_does_not_take_a_slot_in_the_workspace_search_faces_on_a_pov_run`
  （先红＝POV 的文件搜索/检索语料还带着规则文档那块；这条里的**反向对照**是作者档仍能看见 `SKILL.md` ——
  拿它证明"POV 没有技能"是真挡了，不是尺子瞎了）
- 清单表改册：`get_story_rules` / `search_files` / `search_story_context` / `git_diff` 四格实测 `[]`，从第四堆搬进有闸堆；
  分区 **28 / 1 / 9 / 3 / 3 ⇒ 32 / 1 / 5 / 3 / 3**（表头写了来历与还剩那 5 格各自的名目）。
- 牙检五处（`<WINDOWS_PATH>`，跑完 `restore sha256 match: True`）：
  W1 撤 `#_get_story_rules` 的过滤 ⇒ 判据 1 + `test_the_probe_reaches_the_blocked_material` 红；
  W2 `read_file` 退回只管技能 ⇒ 判据 1 红；W3 两个搜索面退回只管技能 ⇒ 判据 2 + 清单表"有闸堆不许露"那条红；
  W4 撤 `git_diff` 的块级丢弃 ⇒ **只有清单表红**（这一处没有我新写的判据，牙在表上 —— 如实记）；
  W5 把规则文档那份路径清单变空 ⇒ 三处齐红 ⇒ `story_rule_document_paths` 不是死配置。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`，`TEMP=TMP=TMPDIR=<WINDOWS_PATH>`）：
  - `... -m pytest -q tests/test_agent_tool_scope.py` ⇒ 65 passed；`tests/test_tool_scope_inventory.py` ⇒ 7 passed。
  - `import backend.agent_tools / story_knowledge / story_rag` ⇒ 通过；`grep MUTANT backend/ tests/` ⇒ 无残留。
  - 全量 A/B + 真库守卫：`<WINDOWS_PATH>` ⇒ **11 failed / 1444 passed / 12 skipped（264.18s）**，
    失败名与基线 11 名逐条同名（`comm -13` / `comm -23` 双向都空 ⇒ 新增回归 0 名），
    passed 比上一趟（1442）多的 2 条就是本片新增的两条判据；`[vaultguard] clean: no test touched data\\.storyide`。
- 未做 / 风险 / 阻塞：
  ① **打包层那一族两格没动**（`get_current_context` / `preview_story_context` 仍带规则原文）。
  挡它们要先定"被挡的规则文档在 manifest 里算什么、指纹跟着不跟着变" —— 那是 OPEN-027 等裁的那句归属，
  不顺手定（与 DEV-20260927-027 的口径一致）。
  ② 未标注记忆（`search_agent_memory`）、片 25 那格（允许行里搭着别人家的标题）、项目行文本仍在第四堆。
  ③ `excluded` 那些**计数**要不要给模型，仍属 OPEN-019 那句待裁；本片沿用了 `_list_skills` 已确立的"报数不报名"形状，
  这不是裁定，是同一个悬而未决的形状多用了三次 —— 已如实写在 030/031 与本条。
  ④ RAG 索引里仍存着规则文档与技能的分块（片 28 写过同一句：按视角删索引是另一种数据丢失）。
  ⑤ 浏览器门未跑（本批判据都不落在浏览器面上）。
- 退出条件逐项结论：DEC-005 的**技能族**到本片才真的闭合（六处）、**规则原文族**闭合了工具面五格里的三格
  （打包面两格未动）⇒ **不判 DEC-005 完成**，也不判 K06 阶段验收完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/agent_tools.py`、
  `backend/story_knowledge.py`、`backend/story_rag.py`、`tests/test_agent_tool_scope.py`、
  `tests/test_tool_scope_inventory.py`、本文（本条 + 在 `#DEV-20260927-031` 上更正"五处"那句与符号改名）。
  AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① 打包层两格（要先等 OPEN-027 那句归属）；② 未标注记忆那一格；③ 片 25 那格按 DEC-005
  "自由文本字段独立于所属记录判定"补判据；④ OPEN-028 请作者点一句（项目描述是豁免还是排除）。

### DEV-20260927-033 — 澄清 DEC-004 / DEC-005，明确可见投影归属

- 日期 / 实施者：2026-09-27 / Codex。
- 依据 / 决策 ID：作者此前“六项你来裁定”的授权、DEC-004 / DEC-005；本聊天转来的 DEV-031 / DEV-032 交接。本文是既有裁定的语义澄清与内部实现选择，不声称作者重新逐项确认。
- OPEN-028：明确选 B。DEC-005 的“项目描述保留为作者元数据”表示作者界面继续保存和展示；它不构成 POV 模型输入的豁免。项目描述属默认排除的项目自由文本，不新增披露轴。get_story_project 应保留必要结构化字段，排除未经范围证明的 description，接共用判定并写失败判据；同样覆盖其他实际输入路径。普通作者档仍按既有规则，不把本项扩成全模式禁用。
- OPEN-027：采用候选①的职责方向。打包层负责产出最终可见投影并只对该投影计算内容指纹；过滤所用纯规则可下沉为双方共用模块，不从打包层 import 网关。网关仍保留幂等防御校验，不能依赖“上游声称裁过”就跳过；对于已打包投影，重复校验不得再改变参与内容哈希的字段，否则应修正同一份投影规则，不能返回失配的指纹。原始 manifest、被挡正文哈希、原始计数及详细排除原因仅留作者审计，不进入模型侧投影或其哈希输入。模型侧上下文、manifest 与指纹必须针对同一份可见材料。
- DEV-032 未做③更正：精确 excluded 数量不是尚待裁定。DEC-004 已明确“原始计数、指纹、精确隐藏数量仅留作者审计”，因此 excluded.rule_documents / project_text_blocks 等真实隐藏数量不能给 POV 模型。“报数不报名”只能描述现状，不能作为已符合 DEC-004 的验收结论。使用不随隐藏材料增减而变化的通用视角提示；可见集合/当前页计数仍可按已明确口径给出。
- OPEN-027 附带的 project_summary：不从“Python 源码零消费者”直接推出“对外删字段兼容”。移除无用内部读取可作为常规技术优化，但先核对公开返回形状、测试和前端消费者；若只是内部死值，可去掉构建与章节 I/O；若已暴露在外部契约，保留兼容或单独处理契约变更。此项不阻塞可见投影修复。
- 改动范围与原因：仅本档案的当前状态、OPEN-027/028 状态和本记录；原始发现与历史表述保留。本轮未修改运行时、测试或用户在制品。
- 验证要求：打包后网关投影幂等且指纹一致；只改被挡正文或数量时，模型侧可见投影与内容指纹保持不变；作者审计仍可定位排除项；项目描述作者侧可读、POV 输入不可读。避免把传输 request_id 或计时字段混入内容指纹判据。
- 验证命令 / 结果：本轮 PowerShell 文本回读核验新增记录唯一、两条 OPEN 状态更新及新增记录无行尾空白；未重跑产品套件或 docs_anchor_check。交接中的 11 failed / 1444 passed 与 vaultguard clean 属 DEV-032 的历史结果，本轮未独立复验。
- 未做 / 风险 / 阻塞：上述规则仍待实现和判据验证；原有剩余五格及浏览器门不因这次澄清判通过。技能入口的自然语言“六处”实际混合了入口分组，验收应逐一按工具名与系统指令路径对表，不以分组数代替覆盖率。
- 退出条件逐项结论：OPEN-028 无需再次裁定；OPEN-027 的投影归属不再阻塞实施；K06 与 DEC-005 仍未验收完成。
- 提交或未提交状态：不 stage、不提交、不推送。
- 下一步：按本条接通打包层两格、项目描述、未标注记忆和允许行中的自由文本，并清理模型侧隐藏计数；先 RED 后 GREEN，独立记录实际证据。

### DEV-20260927-034 — K02 删除侧收口：实体那一支补上会前进的令牌；HTTP 那条删除入口的"令牌不前进"量成读数并登记 OPEN-029

> 〔2026-09-27 改号：本条落盘时用的号是 `DEV-20260927-033`，与同一轮 Codex 写的
> `DEV-20260927-033 — 澄清 DEC-004 / DEC-005` 撞号（`#DEV-20260927-035` 记了这件事）。
> 按"后写的让先落盘的"，**Codex 那条保持 033**，本条改号为 034；正文一字未改。〕

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部：最新一条是 DEV-20260927-032。
- 依据 / 在册要求：作者 2026-09-25 第 2 条"版本由服务端生成；DB 条件更新必须带版本守卫并检查受影响行数；
  **其它更新入口逐条核实，不许类推**"，加上 `#DEV-20260927-022` 未做②（删除侧那两枚假牙）。
- ① 修的（一处，`backend/story_record_markdown.py#remove_stale_record` 的实体分支）：
  同一个函数里三枝子记录的删除都带着两枚令牌，最后那句实体却是裸的 —— `store.delete_entity(record["id"])`。
  判据先红在预测的那一处：`deleted:{entities: 1, relationships: 1, facts: 1}`、`skipped.entities: 0`、`errors: []`
  ⇒ 作者在这一瞬改过的那个人物被静默删掉，报告上什么都读不出来。
  补 `expected_updated_at=record.get("updated_at")` 之后两头都绿：有并发写 ⇒ 那一行还在 + `skipped`/`errors` 说得出为什么没删；
  没有并发写 ⇒ 同一份文档状态**确实删得掉**（反向对照，防"改成不删了"蒙过判据）。
  窗口是自己造的（把那笔写插在同步"按 `entity_id` 数完事实之后"）—— 上一片那条教训：先改再同步测的是顺序剧本，不是并发。
- ② 量的（**不改契约**，`PATCH/DELETE /api/story/relationships/{id}`）：三条读数钉成一条现状判据
  `tests/test_story_knowledge_cas.py#test_an_http_delete_requires_a_token_that_actually_moves`（旧现状判据已按 DEC-013 改成正向契约回归）：
  (a) 服务端 PATCH **不前进** `revision_id`（`#DEV-20260927-028` 那句在这条入口上复测成立）；
  (b) 对外 DTO **本来就带 `updated_at`** ⇒ 修法不缺材料，缺的是要不要把它变成删除的必需令牌；
  (c) 客户端拿着"我看过的那个 `rev-1`"删除 ⇒ 200，那一行连同作者刚写进去的备注一起消失；
  (d) **干脆不送** `expected_revision_id` ⇒ 也 200 —— 这一入口连那枚不会前进的守卫都可以整体跳过。
  (e) 顺手把范围钉准（免得下次类推）：走 `delete_story_record` 的 HTTP 入口全仓**只有两条**（实测 `grep -n delete_story_record( backend/main.py` 只命中两处调用）—— `relationships` 只认那枚不前进的 `expected_revision_id`，`entities` 已经认 `expected_updated_at`（读码 `delete_story_entity`）但同样可以不送；`facts` / `threads` **没有**自己的 DELETE 路由。
  ⇒ 动它要改对外契约（前端开始送会前进的令牌、界面要能解释 409），已登记 **OPEN-029** 等作者点一句；
  实施侧今天不类推、不代裁。判据每条红名里都写了"读数变了就回来改口"，将来无论改约还是改坏都会把它打红。
- 顺手量到的两处对外形状（写进判据注释，免得下次又当成产品缺陷）：
  PATCH 的正文除 `expected_revision_id` 外**一律当字段**（夹带 `project_id` 直接 400）；
  关系词表未注册也 400 —— 我第一版随手编了个 `friend_of`，那是一次假红，不是读数。
- 牙检两处（`<WINDOWS_PATH>`，跑完 `restore sha256 match: True`）：
  T1 撤掉刚加的令牌 ⇒ 新判据红（1 failed）；
  T2 把令牌换成**不会前进**的那一枚（`record.get("status")`）⇒ 两条红：新判据 + 既有的
  `test_removing_an_entity_from_a_rule_document_must_not_erase_a_concurrently_added_thread_member`
  ⇒ 反向对照确实在守着"守卫过头就删不掉"这一头。
- 一处如实记的现状（不顺手改）：实体那一支是**逐条各自提交**的 —— 子记录先删成、实体那一步被守卫拒绝时，
  这一趟就是半应用（孩子们没了、父亲还在）。下一次同步会再试、再报一遍原因；
  要"整棵子树要么全删要么不删"得给这段加事务边界，那与 U13 那句"检查与终态提交要在同一事务边界"同族，
  属另一件事，不在这里替作者定。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`，`TEMP=TMP=TMPDIR=<WINDOWS_PATH>`）：
  - `... -m pytest -q tests/test_story_knowledge_cas.py` ⇒ **25 passed**（本片新增 2 条：一条修、一条钉现状）。
  - `py_compile backend/story_knowledge.py` ⇒ 通过；`grep MUTANT backend/ tests/` ⇒ 无残留。
  - 全量 A/B + 真库守卫：`<WINDOWS_PATH>` ⇒ **11 failed / 1446 passed / 12 skipped（267.01s）**，
    失败名与基线 11 名逐条同名（`comm -13` / `comm -23` 双向都空 ⇒ 新增回归 0 名），
    passed 比上一趟（1444）多的 2 条就是本片新增的两条判据；`[vaultguard] clean: no test touched data\\.storyide`。
- 未做 / 风险 / 阻塞：
  ① **OPEN-029** 等裁：HTTP 删除要不要改成"必须带会前进的令牌"（射程就是上面 (e) 那两条入口，不含 `facts` / `threads`）；
  裁之前不动对外契约，也不动前端。
  ② 半应用那格（上面那段）要不要加事务边界，另等裁 —— 它与 U13 是同族不同格。
  ③ K02 §8-1 / §8-2 与身份映射那几格仍等作者（`#DEV-20260927-008` 起那串）。
- 退出条件逐项结论：`#DEV-20260927-022` 未做② 的两半今天都有了读数 —— ①闭合（有判据、有牙、有反向对照），
  ②量成 OPEN-029（不再是一句"要不要类推"的猜测）。
  **K02 仍不判阶段验收完成**（③未清）。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/story_knowledge.py`、
  `tests/test_story_knowledge_cas.py`、本文（本条 + 新增 OPEN-029 一行 + 在 DEV-20260927-022 的未做②上标闭合/改口）。
  AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① OPEN-029 / 半应用那格两句请作者点；② 回 DEC-005 剩那三格（未标注记忆、片 25 那格、项目行文本等 OPEN-028）；
  ③ 打包层那两格在 OPEN-027 之后。

### DEV-20260927-035 — K06 片 31：判不动的记忆文本按 DEC-005 裁掉；接住 Codex 的 DEC-004 澄清，把"真实隐藏条数"从模型面收回来

- 日期 / 实施者：2026-09-27 / Qoder。
- **先记一件撞号（第三次）**：本片原拟用 `DEV-20260927-033`，取号时读到尾部最新是 032；落盘之后才看到
  Codex 在同一轮也写了一条 033（"澄清 DEC-004 / DEC-005，明确可见投影归属"，行号在前）。
  按"后写的让先落盘的"处理：**Codex 那条 033 不动**；我上一条 K02 记录 `DEV-20260927-033` 改号为
  `#DEV-20260927-034`（只改标题与对它的双处引用，正文一字未动），本条记 035。
  这与 `OPEN-011`（DEV-20260926-009 撞号）同族 —— 那条等作者裁，我这两条是自己让号，不需作者裁，
  但**同一件事撞了三次号**说明"写前先重读尾部"这句还需要一道机械检查（见"未做③"）。
- 依据：DEC-005（OPEN-022）"未标注记忆……同样排除"；以及 Codex 的 `docs/DEVELOPMENT.md#DEV-20260927-033`
  那条澄清（DEC-004："原始计数、指纹、精确隐藏数量仅留作者审计"）—— 它**推翻了我这片之前三片的验收口径**
  （DEV-030/031/032 都写着"报数不报名 ⇒ 符合裁决"，那句现在只算描述现状，不算结论）。
- ① 未标注记忆这一族被裁掉（三个面，规则只在一处定义）：
  - `backend/agent_memory.py#partition_memory_sources`：判不动的行**不再留在 kept**，并把"是哪些行"作为第四样交出去。
    "判不动"的定义没变（没有引用、或引用全部不可判/悬空）。
  - `backend/context_prep.py`：这些行改写成缺口行 —— `omitted_code` 复用 `scope`，
    因为网关那道"模型面不许点名被挡材料"的规则认的就是这个码，**新造一个码等于悄悄绕开那道闸**（DEV-027 的②）。
    配套那句缺口说明从"包照样带着这份文本（等作者裁）"改口成"按 DEC-005 不进这一趟的包"。
  - `backend/agent_service.py`：运行时记忆段跟着四元组解包；事件 `memory_scope` 的 `status`
    从"只有 blocked 才算 withheld"改成"blocked **或** 判不动都算 withheld"（判不动今天也是"裁掉"，只自报不算）。
  - `backend/agent_tool_memory.py#_memory_gate`：工具面的"判不动"此前只问"引用列表空不空"，
    **悬空引用那条会被算成判过且放行** —— 与打包层对齐成"有没有一条引用判得出"。
  - 顺手补住一处**本片自己造出来的**漏：`_get_agent_memory` 原来写 `kept[0] if kept else item`，
    kept 变空之后那支回落会把整条原文端回去，还带着一个像"已处置"的外壳。改成 `memory: None` + 计数，
    并补判据 `tests/test_agent_memory_scope.py#test_reading_one_unjudgeable_memory_by_id_does_not_fall_back_to_the_row`。
  - 判据 3 条（都先红后绿）：`#test_unjudgeable_memory_text_is_not_carried_into_a_pov_run_in_either_face`
    （红法＝工作记忆那段自由文本原样进 POV；两头钉：作者档照旧读得到、判得动且可给的那条不许被顺带裁掉；
    指纹**故意留在模型面** —— 全清会被读成"工作记忆是空的"）、
    `#test_a_memory_whose_only_reference_died_counts_as_unjudgeable_in_the_tool_face_too`、
    以及上面那条回落判据。
  - 牙检四处（`<WINDOWS_PATH>`，`restore sha256 match: True`）：
    X1 判不动的行改回留在 kept ⇒ 三条红；X2 工作记忆不再清正文 ⇒ 新判据 + 清单表"有闸堆不许露"红；
    X3 撤掉回落那一支 ⇒ 那条回落判据红；
    **X4 把工具面的"判不动"退回"只看引用列表空不空" ⇒ 第一趟跑出来一格都不红** ——
    那就是"在册≠有牙"，我先补了 X4 对应的那条判据（悬空引用那条），再跑 X4 才红在该红的那一条。
- ② DEC-004 澄清带来的更正：模型面不再读得到"真实隐藏条数"。
  - 我前三片在回包里加的 `excluded.{project_skill_files→project_text_files, project_text_chunks,
    project_skill_entries, project_text_blocks, rule_documents, working_memory}` 全部**只在出口改写一次**：
    `backend/agent_tool_scope_filters.py#withheld_for_model` 把整张 `excluded` 交给作者侧（`SCOPE_AUDIT_KEY`），
    模型那一份换成不随数量变化的 `{"trimmed_by_scope": true}`（全为 0 时连这一格都不留）。
    出口只改一次 ⇒ 七个处理器不用各删一遍，下一个新增的工具也自动被覆盖。
  - 判据 `tests/test_agent_tool_scope.py#test_the_model_face_is_told_that_material_was_trimmed_but_not_how_much`
    先红在预测的那处（模型文本里读到 `"excluded":{"project_text_files":4}`），后绿；
    它同时钉**两面**：模型面两个不同裁量的面（`search_files` 裁到 4 行 / `get_story_rules` 裁到 2 份）
    拿到的那句要逐字相同，而作者侧那两个数仍然各自对得上。
  - 牙检两处（`<WINDOWS_PATH>`）：Y1 撤掉整段 ⇒ 判据红；Y2 让模型那句跟着条数变 ⇒ 判据红。
    如实记一句：Y2 红在**形状**那一句（第三句断言），没走到"两句必须相同"那一句 ⇒ 第五句目前是防漂移的冗余守卫，
    不是独立有牙的断言（片 28 V5 那条教训的镜像：要说清红在哪一句）。
- 清单表改册：`search_agent_memory` 实测 `[]` ⇒ 搬进有闸堆；
  `get_current_context` / `preview_story_context` 各少一项读数（"未披露章的正文"是**工作记忆那段**带上来的，
  片 31 裁掉了；剩两项是打包层的规则原文那一族）。分区 **32 / 1 / 5 / 3 / 3 ⇒ 33 / 1 / 4 / 3 / 3**。
- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`，`TEMP=TMP=TMPDIR=<WINDOWS_PATH>`）：
  - `... tests/test_agent_memory_scope.py tests/test_agent_context_scope.py tests/test_agent_history_scope.py
     tests/test_tool_scope_inventory.py tests/test_agent_tool_scope.py tests/test_agent_stub_provider.py`
    ⇒ 全绿（含本片新增 4 条判据）。
  - 全量 A/B 第一趟 `<WINDOWS_PATH>` ⇒ **11 failed / 1449 passed / 12 skipped（258.24s）**，
    失败名与基线 11 名逐条同名；`[vaultguard] clean`。（这一趟在②之前。）
  - ②之后的第二趟 `<WINDOWS_PATH>` ⇒ **11 failed / 1450 passed / 12 skipped（251.94s）**，
    失败名与基线逐条同名（`comm -3` 双向空），passed 多的 1 条就是②那条判据；`[vaultguard] clean`。
- 未做 / 风险 / 阻塞：
  ① **OPEN-030（本条新登记，等作者点一句）**：Codex 的澄清说"精确隐藏数量只留作者审计"，
  但 DEC-003③ 那一族现在给模型的 `withheld` **聚合里带着 count**，
  而 DEV-027 期的判据把"模型读得到『有 1 条被挡』"钉成了 §4.3 的硬要求
  （`tests/test_agent_stub_provider.py` 里那句 `count == 1`）。
  两句在 `withheld.count` 这一格上互相矛盾：要么模型只读一句不随条数变化的通用提示（DEC-004 优先，
  现有判据要改口），要么聚合条数保留（DEC-003③ 优先，那句"精确数量"要划边界）。
  **我没动它** —— 这不是可以两边各取一半的地方，也不该由实施侧挑。
  ② 打包层那两格（规则原文那半）与 `get_story_project`：Codex 的澄清已经把 OPEN-027（投影归属）与
  OPEN-028（选 B：项目描述属默认排除）**判掉了** ⇒ 那两格现在不阻塞实施，下一片做。
  ③ 撞号第三次：`docs_anchor_check` 不查记录 ID 唯一性。补一条"DEV-YYYYMMDD-NNN 在本文里必须唯一"的
  机械检查很便宜（同一份文件已经在门里），但它是**门的扩展**，本片不顺手加，登记待裁。
  ④ 浏览器门未跑（这批判据都不落在浏览器面上）。
- 退出条件逐项结论：DEC-005 的**记忆那一族**（工作记忆 + 无引用/悬空引用的长期记忆）在工具面、打包层、
  运行时段三个面都有判据、有牙；`excluded` 的真实条数从模型面收回一处、作者侧保留。
  **DEC-005 仍不判完成**（打包层规则原文两格 + `get_story_project` + 片 25 那格未做），
  K06 阶段验收也不判完成，且 OPEN-030 这一格是**裁定之间互相矛盾**，不是我没做完。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/agent_memory.py`、
  `backend/context_prep.py`、`backend/agent_service.py`、`backend/agent_tools.py`、
  `tests/test_agent_memory_scope.py`、`tests/test_agent_tool_scope.py`、`tests/test_tool_scope_inventory.py`、
  本文（本条 + 把 `DEV-20260927-033`（K02 那条）改号为 034 并更新其双处引用 + 新增 OPEN-030 + OPEN-022 现状）。
  AGENTS.md 未动；作者 / Codex 的并发在制品未改（Codex 那条 033 一字未动）。
- 下一步：① 按 OPEN-027 澄清的"打包层产可见投影 + 只对投影算指纹"接上那两格（DEC-004 的主体）；
  ② 按 OPEN-028 选 B 把项目行自由文本接进同一个 owner；③ 片 25 那格按"自由文本独立于记录"补判据；
  ④ OPEN-030 那句请作者点，点之前不动 `withheld` 聚合。

### DEV-20260927-036 — K06 片 32 / DEC-004 主体：可见投影与它的指纹合成一份，模型面不再读到裁前的哈希与精确条数

- 日期 / 实施者：2026-09-27 / Qoder。取号前重读尾部（含本次落盘前最后一次重读）：最新一条是 DEV-20260927-035，无撞号。
- 依据 / 决策 ID：DEC-004（OPEN-021）＋ `docs/DEVELOPMENT.md#DEV-20260927-033` 那句澄清
  （"打包层负责产出最终可见投影并只对该投影计算内容指纹；过滤所用纯规则可下沉为双方共用模块，
  不从打包层 import 网关；网关仍保留幂等防御校验…原始 manifest、被挡正文哈希、原始计数及详细排除原因
  仅留作者审计，不进入模型侧投影或其哈希输入"）。本条把 K01 契约里那句"指纹与可见材料不是同一份"补完。

- 实测先行（三把探针，全部走两档）：
  - `<WINDOWS_PATH>`：只改"视角读不到的那条事实"的正文 ⇒ `model_input` **一字不变**（网关没漏，这一半此前就对），
    可 `fingerprint` 变了 ⇒ 哈希输入里还有被挡材料的派生物；只改可见正文 ⇒ 也变（不是假稳定）。
  - `<WINDOWS_PATH>`：把"指纹变了"定位到**哪一行**——被挡那条 fact 的行带着 `locator: 0-20 → 0-28`
    与 `content_fingerprint`（＝被挡正文自己的 sha256），这两个都是**由隐藏材料派生**的量。
  - `<WINDOWS_PATH>`：模型面（网关之后）确实读不到那行的 id 与指纹——**摘身份这一半是对的**；
    问题只在哈希输入与标量。另外这一把还顺手量到模型面**没有** `retrieval` / `input_fingerprint` 顶层键，
    所以那几项只是"进了哈希"而不是"直接送给模型"。
  - 另一处标量读数：POV 模型面 `budget.omitted_count=3`、`candidate_count=10`（作者档 `0 / 10`）
    ⇒ 精确隐藏条数与"含被挡那些的候选池大小"都说给了模型听。

- 改动范围与原因（一条规则一份，两个消费者）：
  - `backend/scope_projection.py`（新）：范围裁后投影的**纯规则**——`SCOPE_ROW_IDENTITY_KEYS`（身份五格）、
    `SCOPE_OMITTED_CODE`、`HIDDEN_BUDGET_SCALAR_KEYS`、`#is_scope_omitted`、`#trim_scope_rows`、`#visible_projection`。
    澄清说打包层与网关共用一份、且"不从打包层 import 网关"，所以这份规则不住在任何一边。
    它不读库、不判范围：认行只按打包层自己写的 `omitted_code`，判定仍然只有 `StoryStateStore.record_scope` 一处。
  - `backend/agent_tool_scope_filters.py#_trim_scope_manifest_rows` 变成对 `#trim_scope_rows` 的一次委托
    （当时为保留档案引用，符号留在 `agent_tools.py`；后续 R06 的 DEV-067 将它迁到此 owner，锚点随当前定义更新；
    `_SCOPE_ROW_IDENTITY_KEYS` 同理留成别名，注记写明定义已经下沉）。
  - `backend/agent_tool_scope_filters.py#withheld_for_model`：出口多管一段 `budget` —— 那两个标量搬进 `scope_audit.budget_hidden`，
    模型面换成一个**不随隐藏材料增减变化**的 `scope_limited`（值取这一趟过没过范围过滤），
    可见集合自己的数（`selected_count`、`used_chars`…）照给。作者侧 payload 一字不动。
  - `backend/context_builder.py#build_context`：指纹的哈希输入换成 `visible_projection(manifest)`，
    并**摘掉三项裁前产物**（`retrieval` trace、`retrieval_input_fingerprint`、`retrieval_index`）——
    RAG 那份 `input_fingerprint` 是对整份语料算的（含视角读不到的块），留着就等于让隐藏材料通过哈希说话。
    取数层的 `row["source_id"]` / `row["content_fingerprint"]` 改成 `.get(...)`：被摘过身份的行本来就没有这两格，
    这不是防御性写法，而是"投影与哈希同一份材料"的直接后果。

- 判据 3 条（都先红后绿）：
  `tests/test_agent_context_scope.py#test_the_projection_fingerprint_only_hashes_what_the_model_will_see`
  （两头钉：只改被挡正文 ⇒ 指纹不变；只改可见正文 ⇒ 必须变。第一趟红在"只改被挡正文指纹就变"，
  第二趟我把 retrieval 那三项摘掉才绿——**中间那次绿不是我把断言放宽**，是又多清了一处隐藏派生输入）
  `#test_the_model_face_is_not_told_how_many_items_were_hidden`
  `#test_the_projection_rule_is_idempotent_so_the_two_consumers_cannot_diverge`
  第三条要如实记两件事：它测的是**规则形状**（两处消费者会不会分叉），不是产品行为；
  而且我第一版断的是"第二遍不再标记任何行"，实测**不对**——第二遍仍会把同一行再标记一次
  （裁身份不裁 `omitted_code`），只是摘不出任何东西。断言按实测改成"字段不再变"，原设想写在这儿。

- 牙检三处（`<WINDOWS_PATH>`，`restore sha256 match: True`）：
  Z1 指纹退回对整份原始 manifest 算 ⇒ 判据 1 红；Z2 撤掉出口的 `budget` 摘除 ⇒ 判据 2 红；
  Z3 让投影规则漏摘 `content_fingerprint` ⇒ 三红（判据 1、判据 3、以及 DEV-031 那条"被挡行不留名字/路径/身份"的判据）
  ⇒ 规则下沉之后，旧判据仍在盯同一份规则，没有变成两套。

- 验证命令 / 环境 / 结果（Windows，`.venv/Scripts/python.exe -X utf8`，`TEMP=TMP=TMPDIR=<WINDOWS_PATH>`）：
  - `... tests/test_agent_context_scope.py` ⇒ 9 passed；再连上
    `tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/test_agent_stub_provider.py
     tests/test_agent_context_budget.py tests/test_story_state.py` ⇒ 129 passed（牙检前）。
  - 全量 A/B + 真库守卫：`<WINDOWS_PATH>` ⇒ **11 failed / 1453 passed / 12 skipped（251.78s）**，
    失败名与基线 11 名逐条同名（`comm -13` / `comm -23` 双向都空 ⇒ 新增回归 0 名），
    passed 比上一趟（1450）多的 3 条就是本片新增的三条判据；`[vaultguard] clean: no test touched data\\.storyide`。
  - `scripts/docs_anchor_check.py` 与 DEV ID 唯一性：见落盘后那次核验。

- 未做 / 风险 / 阻塞：
  ① **清单表那两格还没清**：`get_current_context` / `preview_story_context` 的"设定文档的正文 + 未登场人物的名字"
  来自打包层把四份规则文档**当成合法材料整份进包**（它们没被标成 `omitted_code = "scope"`，所以本片的投影规则碰不到）。
  下一片要在装行那一层按 DEC-005 把规则原文与项目行文本标成"判不动⇒省略"，而不是在出口再判一次。
  ② `budget.scope_limited` 的**存在**在"这一趟没裁任何东西"时会是 `false`（不是消失）——
  这与 OPEN-019 那句"留痕留到哪一格"仍连着，等裁；本条只保证模型读不到条数量级。
  ③ OPEN-030 未动（`withheld` 聚合里仍带 `count`）；DEC-004 与 DEC-003③ 那句矛盾还挂着。
  ④ 浏览器门未跑（本批判据都不落在浏览器面上；`frontend/` 一行未改）。
- 退出条件逐项结论：DEC-004 的**投影与指纹一份、裁前派生物不进哈希、精确隐藏条数只留作者审计**这三句
  第一次有了判据、有牙、且清单表与旧判据都在盯同一份规则；但 DEC-004 还牵着"标量按裁后投影重派生"的
  其余格（`graph_result_count` 那格 DEV-027 已量出不 reconcile）与打包层规则原文那两格 ⇒ **不判 DEC-004 完成**，
  也不判 DEC-005 / K06 阶段验收完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/scope_projection.py`（新）、
  `backend/context_builder.py`、`backend/agent_tools.py`、`tests/test_agent_context_scope.py`、本文（本条
  + DEV-20260927-035 的"打包层两格仍等实施"那句在本条往前推了一步，未改写它）。
  AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① 打包层装行那一层把规则原文与项目行自由文本标成省略（DEC-005 剩下的两格 + `get_story_project`）；
  ② `graph_result_count` 那格按同一口径重派生；③ 片 25 那格补判据；④ OPEN-030 / OPEN-019 两句等作者点。

### DEV-20260927-037 — K06 片 33：DEC-005 落到**打包层的装行那一格**（技能族的第八处入口在这里量出来），`get_story_project` 按 OPEN-028=B 处置，裁块判据换通道

- 实施者：Qoder（主 agent）；日期：2026-09-27。
- 依据：DEC-005（判不动的项目自由文本默认不进模型输入）+ `#DEV-20260927-033` 对它的澄清（项目描述那句读作 B＝排除，"保留为作者元数据"说的是作者界面继续保存展示，不是模型输入的豁免）+ DEC-004 把"可见投影归打包层"之后剩下的那两格打包层归属（OPEN-027 的实施侧）。
- 先量再改（三份只读量具，都不在仓库里）：
  - `<WINDOWS_PATH>`：**POV 那一趟的包里躺着两条 `story_document` 行，`excerpt` 就是整份文档正文**（实测长度 62 / 77 字），`model_input` 带着世界规则那句话与人物那一格"第9幕才揭晓"；网关之后（模型面）那两行照样带着 `path` 与正文 —— 片 29 挡住的是**工具面**七处入口，打包面一处没挡。同一份量具另量到一处形状：`preview_story_context` 的回包**没有 `sources` 那一格**，只看 `sources` 会量漏，它的 `model_input` 一样带着那句话。
  - `<WINDOWS_PATH>`：**技能族的第八处入口**——项目自带技能以普通 `note` 那一类行进包（`note:skills/dengweng/SKILL.md`，POV 档带 119 字正文进 `model_input`）。它不是 `story_document`，也不在 RAG 语料里（片 28 已挡），所以此前那七处入口一处都挡不到它；`backend/context_prep.py` 里连 "skill" 这个词都没出现 ⇒ **这一格读码看不出来，只有量**。
  - 夹具前提另量一次：`get_project(create_if_missing=False)` 在项目行不存在时抛 `project not found` ⇒ 判据要先 `store.get_project()` 把那一行建出来（我第一次跑就红在夹具上，不是红在产码上）。
- 改了什么（口径只加一份，不复制）：
  1. 新纯规则模块 `backend/project_text.py`：`#project_free_text_paths`（项目技能整棵子树 + 四份规则文档，只从 `#backend/agent_skills.py#project_skill_roots` 与 `#backend/story_rule_documents.py#story_rule_document_paths` 派生）与 `#inside_hidden_path`（前缀算法只有一份）。**规则文档被隐的基准从"工作区根"改成"笔记根"**，跟 `#read_story_rule_documents` 的读取口径对齐：现役接线里两根是同一个目录（`#backend/main.py` 只给了 `notes_root`，`#backend/agent_service.py#AgentService.__init__` 是 `workspace_root_provider or notes_root_provider`）⇒ 读数一格没动，改的是"两根真分开时不再挡错方向"那一格。
  2. `#backend/agent_tool_files.py#hidden_project_text_paths` 与 `#is_inside_hidden_path` 改成问那份规则（本模块继续只答"这一趟算不算被过滤"，那一格仍是 `project_skill_material_hidden` 一处）。
  3. `#backend/context_prep.py#_apply_scope`：新增 `notes_root` 参数，把落在被隐路径里的行标成 `omitted_code="scope"` 的省略行（正文清空、理由写"判定对它没有答案"，不复显正文），并**单独回一个计数**（回六样）⇒ 打包产物新增一族缺口 `scope_project_free_text`（只报数不报名，DEC-003①）。这一支放在装行那一道而不是发现那一道，是因为 `#prepare_task_context` 里那句既有口径"发现取全，判定只在本模块做一处"；`_note_sources` 里 `scope in {"author","project"}` 说的是**发现口径**，不是放行口径 —— 实测 POV 档确实带着它们。
  4. `#backend/agent_tool_story_reads.py#_get_story_project`：过滤档只清 `description` 那一格自由文本，项目身份与结构化那几格照给；`excluded.project_description` **只在真裁掉了字时**才报 1（空描述没东西可挡，报数就是虚报缺口）。条数与理由按片 31/32 已有的出口改写进作者审计。
- 判据（五条新的、一条搬的，都先红再修）：
  - `tests/test_agent_context_scope.py#test_the_package_does_not_carry_the_author_rule_documents_into_a_pov_run`（作者档带原文那一头也钉住；另钉模型面不出现正文与 `path`）、`#test_the_package_does_not_carry_a_project_skill_as_an_ordinary_note_row`、`#test_the_context_preview_does_not_carry_the_author_rule_documents`（预览面读 `model_input`，理由见上面那份量具）；
  - `tests/test_agent_tool_scope.py#test_the_project_row_free_text_is_not_a_pov_input`；
  - 清单表重钉：`get_current_context` / `preview_story_context` 两格从"设定文档的正文"改成只剩"未登场人物的名字"，`get_story_project` 从第四堆搬进有闸堆 ⇒ 分区 **33/1/4/3/3 → 34/1/3/3/3**；搬走的理由按老规矩留在原处注释里（别让下一位把"两档逐字节相同"读成"本来就该给"）。
- 一处被迫搬家的判据（形状值得记）：`tests/test_story_cognition_api.py#test_the_preview_endpoint_honours_the_view_it_is_asked_for` 里"允许那一行里嵌着的正典块要裁掉"那一格，原本的载体就是 `关系.md`（结构化同步把块写进规则文档）。片 33 之后规则文档**整行**不进 POV 的包，那一面就再也量不到"裁块"这一档。我先试着换一份普通笔记，结果量到**另一件事**：经检索召回的那一行，标记是被切开的（`!-- storyide:fact:…`，行首那个 `<` 落在块边界外），`#EMBEDDED_MARKER_RE` 认不出来 ⇒ 秘密原样进了 `model_input`（`"血债" not in model_input` 当场红）。这是既有缺陷、不是本片改出来的，也不属 DEC-005 那一族 ⇒ 登记 **OPEN-031** 另片处置，不在这里顺手改。裁块那一格搬到通道可控的那一条：`tests/test_context_prep_service.py#test_a_fact_block_embedded_in_a_kept_row_is_cut_before_the_model_sees_it`（载体换成章节正文，标记完整），两头都钉：知道那一档**不裁**、裁的是那块不是那一行（笔记自己的话留着）。搬完立刻按"在册≠有牙"重验：把 `_clip_embedded_records` 的标记扫描整条禁掉，只有这条新判据红。
- 牙（五处逐条改坏，每处改完按 sha256 还原并校验）：
  T1 `hidden_project_text = ()` ⇒ 恰好那三条打包判据红；
  T2 缺口那一族不再单独报 ⇒ 两条（规则文档 + 技能）红；
  T3 `project_free_text_paths` 只认技能不认规则文档 ⇒ **五条**红：新三条里的两条 + 片 29 那两条工具面判据（`#test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces`、`#test_a_rule_document_does_not_take_a_slot_in_the_workspace_search_faces_on_a_pov_run`）+ 片 31 那条计数判据 —— 这一处正是"两张脸共用一份规则"想要的证据：改一次口径，两面一起红；
  T4 `_get_story_project` 不清那一格 ⇒ 恰好项目行那条红；
  T5 嵌块扫描整条瞎掉 ⇒ 恰好搬过去的那条红（HTTP 那面不再依赖它，符合预期）。
- 验证命令与结果：
  - `.venv/Scripts/python.exe -X utf8 -m pytest -q`（全量）：**11 failed / 1458 passed / 12 skipped**；失败名集合与片 32 基线（`<WINDOWS_PATH>`）逐条同名（`comm -3` 空），通过数 +5 ＝ 本片新写五条 + 搬过来一条、净增五条。日志 `<WINDOWS_PATH>`。
  - `PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q -p vaultguard`：同样 11 红，且 `[vaultguard] clean`（无测试碰到 `data\.storyide`）。
  - `.venv/Scripts/python.exe -X utf8 scripts/docs_anchor_check.py`：**exit=0**（四档失败「文件不存在 / 越界 / 行号漂移 / 符号不存在」全零），总数 2714：OK 572、无从判断 414、上游不可核对 1728 —— 本片把新增符号都按 `path#symbol` 写法钉住（`#project_free_text_paths`、`#inside_hidden_path`、`#_clip_embedded_records` 与两条新判据的名字），所以它们在下一轮改动里漂移就会把这道门变红；「无从判断」那一档不是通过，仍按既有口径留着。
  - 未跑：浏览器门（`npm --prefix frontend run test:browser`）与真 Provider canary —— 本批判据都不落在那两个面上（`frontend/` 一行未改；canary 属作者点名才可跑）。
- 未做 / 仍挂着：
  ① **OPEN-031**（本片量出）：检索切块会把 `<!-- storyide:… -->` 打断 ⇒ 嵌块判定在检索通道失明；它挡"K06 收口那句『所有进模型的路径都问过判定』"，不挡本片四条判据；
  ② 片 25 那格（`list_story_relationships` 的搭车标题）仍未动，"未登场人物的名字"在打包两格也仍在；
  ③ DEC-004 剩下的标量那格（`graph_result_count` 是否按裁后投影重派生）未动；
  ④ OPEN-030（`withheld.count` 与 DEC-004 那句矛盾）未动；⑤ 浏览器门与真旧库恢复证据未重跑。
- 退出条件逐项结论：DEC-005 那句"判不动的项目自由文本默认排除"到今天为止在**工具面七处 + 系统指令索引 + 打包层装行 + 运行时记忆段 + 项目行自由文本**这些面上都有判据；但检索通道那一格（OPEN-031）是**另一类**漏（载体本身可判，形状被切块改坏），不属 DEC-005 ⇒ **不判 DEC-005 完成**，也不判 K06 阶段验收完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/project_text.py`（新）、`backend/context_prep.py`、`backend/agent_tools.py`、`tests/test_agent_context_scope.py`、`tests/test_agent_tool_scope.py`、`tests/test_tool_scope_inventory.py`、`tests/test_context_prep_service.py`、`tests/test_story_cognition_api.py`、本文（本条 + OPEN-031 一行 + 状态行那一格）。AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① OPEN-031 那片先把"标记被切断"这一格量成判据（含检索侧为什么丢 `<`），再定处置（候选：切块不切开标记 / 按整份文档重扫标记）；② `graph_result_count` 按 DEC-004 重派生；③ 片 25 那格补判据；④ OPEN-030 / OPEN-019 / OPEN-029 三句等作者点。


### DEV-20260927-038 — K06 片 34：OPEN-031 归因量清（是检索摘要的窗口在切标记，不是索引切块）并钉一条两侧都会红的现状判据，产码一行未动

- 实施者：Qoder（主 agent）；日期：2026-09-27。
- 依据：`docs/DEVELOPMENT.md#OPEN-031`（片 33 量出、当时只登记）。这一片做的是那条登记里**不阻塞**的那半：
  先把"检索侧为什么丢 `<`"量清楚，处置仍等作者点 A/B/C ⇒ **`backend/story_rag.py` 与 `_clip_embedded_records` 一行未改**。
- 归因（读码定位 + 算术核对 + 实测复现，三者同向）：
  - 不是索引切块：`#backend/story_rag.py#_note_chunks` 按 1200 字定长切、重叠 120，本例这份笔记整份不足 1200 字 ⇒
    chunk 0 就是全文，标记完整。
  - 是**摘要窗口**：`#backend/story_rag.py#_snippet` 取 `content[position-60 : position+120]`（`width=180`、
    左边界＝命中点前 `width // 3`）。本例标记长 60 字（`<!-- ` + `storyide:fact:` + 37 字 id + ` -->`），
    块内正文的命中点落在标记末尾之后 1 字 ⇒ 窗口起点正好掉进标记第 2 个字，`<!-- storyide:…` 被切成 `!-- storyide:…`；
    同时窗口把块前那段笔记自己的话切到外面（片 33 现场看到的正是这两件事）。
  - 由这条算术得出一个**位置敏感**的结论（也是这条判据要钉的形状）：查询词落在块内或块之后 ⇒ 标记必被切断 ⇒ 判定看不见 ⇒
    被挡正文原样进 `model_input`；落在块**之前** 180 字内 ⇒ 标记完整落进窗口 ⇒ `#_clip_embedded_records` 裁得动。
    同一份材料、同一条被挡事实，挡不挡只看在哪儿问 —— 比"稳定漏"更难被发现，因为它大部分时候是好的。
- 判据（一条，两侧都钉）：`tests/test_context_prep_service.py#test_a_retrieval_snippet_never_splits_a_canon_marker`
  〔片 39 改口：这一条当时叫 `test_a_canon_block_whose_marker_is_cut_by_the_snippet_window_still_reaches_the_model`
  （钉的是现状），处置之后按它自己 docstring 里那句"读数变了就回来改口"换成正面断言并改了名。下面三行是当时的读数，不改写〕
  - 现状那一侧：断言摘录里是 `!-- storyide:fact:` 而**不是** `<!-- storyide:fact:`（先证"标记确实被切成半截"），
    再断言被挡正文在 `model_input` 里，红话写着"这一格已经不漏了 ⇒ 回来改口"；
  - 反向对照那一侧：换一个落在块之前的查询词，断言笔记自己的话留着、`embedded_withheld >= 1`、正文不在 `model_input`
    —— 这一档的作用是**不许把这条判据写成"检索通道永远不判"**（那会把一道大部分时候有效的闸说成没有闸）；
  - 再加一格两档差值：切成半截那一档 `embedded_withheld == 0`（若哪天两档都开始裁，说明口径变了，就地红）。
  - 我自己先撞了一次错：第一版把反向对照的查询词也写成块之后（"擦的人没说话"），实测窗口左边界落进 id 中间
    （`t_056ddf… -->`），标记照样是断的 ⇒ 反向对照根本立不起来；换成块之前的"那一夜的账"才成。
    另修正一处措辞：裁过之后摘录里本来就不再有标记，所以那一侧该钉"笔记自己的话留着"，不是"标记在摘录里"。
- 牙（两处变异，改完按 sha256 还原并校验）：
  M1 `_snippet` 改成永远从正文开头取窗口（＝模拟"标记不再被切断"）⇒ **恰好这条现状判据红**，
  且先红在 `!-- storyide` 那一句（正是"改好了要回来改口"的信号，不是误伤别的判据）；
  M2 `_clip_embedded_records` 的标记扫描整条清空（闸瞎）⇒ 这条判据与片 33 搬过去的那条一起红（两处该红，其余 15 条不牵连）。
- 验证命令与结果：
  - `.venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_context_prep_service.py`：17 passed（新增 1 条）；
  - `.venv/Scripts/python.exe -X utf8 -m pytest -q`（全量）：**11 failed / 1459 passed / 12 skipped**，失败名集合与片 32 基线逐条同名（`comm -3` 空），通过数比片 33 再多 1 ＝ 本片这条现状判据（日志 `<WINDOWS_PATH>`）；
  - `PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q -p vaultguard`：同样 11 红 / 1459 绿，`[vaultguard] clean: no test touched <REPO>\data\.storyide`；
  - `.venv/Scripts/python.exe -X utf8 scripts/docs_anchor_check.py`：**exit=0**，锚点总数 2714 → **2719**（OK 572 → 577，其中符号位 378 → 383）—— 本片新写的引用都按 `path#symbol` / `path#test_…` 钉住。
- 未做 / 仍挂着：① **处置本身没做**（选项 A 切块/摘要保证标记原子性、B 打包侧按整份正文重扫、C 只登记读数随收口一起做），
  等作者点一句；② 这一格的**同类形状没扫**：凡是"把整份材料的片段端进包"的通道都可能切开结构化标记，
  本片只验了 `note:` 这一条（不类推成"全部通道都验过"）；③ 浏览器门与真 Provider canary 未跑（不落在这两个面上）。
- 退出条件逐项结论：OPEN-031 从"量到了但没人知道为什么"推进到"归因清楚、有现状判据、两侧都有牙"；
  但它**仍是未处置**的一格 ⇒ K06 收口那句"所有进模型的路径都问过判定"不成立，DEC-005 / K06 阶段验收都不判完成。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`tests/test_context_prep_service.py`、
  本文（本条 + OPEN-031 那一行改口 + 状态行接一句）。AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① 作者点 OPEN-031 的处置（点完 M1 那把变异就是回归守门人）；② 若选 B，先把"还有哪些通道在端片段"扫一遍再动闸；
  ③ 回到 DEC-004 剩下的 `graph_result_count` 那格（#60）与片 25 那格（#26）。


### DEV-20260927-039 — K06 片 35：DEC-007 落地第 1 片 —— 新增 `story_visibility_grants`（项目内 POV 名单）并把 `visibility` 接成第三道门，形状接满七处登记

- 实施者：Qoder（主 agent）；日期：2026-09-27。
- 依据：`DEC-007`（OPEN-024 选 B：新增项目内 POV 名单，`visibility` 作为**独立门**与认知、披露取**交集**；
  `public` 只表示"可继续按两轴判"；`pov-limited` 要求人物在**显式名单**中且两轴通过，**端点身份不自动授予知情**；
  `private` 永不进模型，**含作者档的模型输入**，作者本地界面照读；旧数据名单为空时**拒绝并提示作者补标**，
  不推定端点、不迁移成 `public`；未知值拒绝）。裁定还明写新持久化形状要覆盖迁移、备份、恢复、删除、快照、差分与项目隔离。
- 判据先写、先红：`tests/test_story_visibility_grants.py` 八条一次写完，第一轮全红（红在 `add_visibility_grant` 不存在、
  以及 `allowed is True` 这类**真实现状**上）；其中最后一条红在"脏值 `roommate` 今天照样可给"这一格，
  正是 `#DEV-20260927-014` 量出来那句（判定完全不读 `visibility`）的复现。
- 形状与七处登记（每张清单都点名，不是"看着接上了"）：
  1. 建表与索引：`story_visibility_grants(id, project_id, record_type, record_id, entity_id, created_at, updated_at)`，
     `UNIQUE(project_id, record_type, record_id, entity_id)`，`entity_id` 对 `entities` 走 `ON DELETE CASCADE`；
     形状跟着认知/披露那两张表（按 `(record_type, record_id)` 指回权威记录）。
  2. 备份对账清单：`#backend/story_backup.py#_CORE_COUNTED_TABLES` 加一张表 ⇒ 既有那条
     `test_every_project_scoped_table_is_backed_up_or_registers_a_reason` 与
     `test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory` 是**现成的门**（X4 变异实测：摘掉清单里那一行 ⇒ 这两条当场红）。
  3. 提交快照键：`#_story_snapshot` 新增 `visibility_grants`；4. 恢复：新增 `#_restore_visibility_grant_rows`
     （引用必须指向**这一次恢复出来的**实体与记录，与认知行同一句理由）并接进恢复调用序；
  5. 历史差分键：`#diff_commit` 新增一族 ⇒ 逼出**跨树登记**：`frontend/src/services/history.ts` 的 `DIFF_COLLECTIONS`
     必须同步加一项，否则 `test_the_history_client_knows_every_collection_the_server_diffs` 红（这条门是真的在管两侧对齐）。
  6. 项目删除优先序：`#delete_project` 的 `deletion_priority` 里排在认知/披露同侧；7. 项目隔离：读写全部带 `project_id`，
     判据里用两个项目各建一份名单互相问不到（`beta` 的记录 id 送进 `alpha` 的判定会报引用不在本项目）。
- 门在判定里那一处（`#record_scope`，不新增第二处）：
  `visibility` 与名单在同一次连接里读出来（`#_record_visibility` / `#_visibility_grant_entities`，
  表名只写在 `VISIBILITY_CARRIER_TABLES` 一处 —— 今天只有 `relationships` 带这一列，实测），
  答案里多两格 `visibility` / `pov_grant_count`；理由文案见判据。**门关着就不再问两轴**：
  交集里已有一项为假，再报一次"缺认知标注"会把作者点过的限制混进 `coverage_gap` 那个计数（K04 的账）。
- 一处我自己撞出来的越界（值得留着）：第一版把作者档那一支写成"`allowed = not (visibility_block + 证据过期)`"，
  于是 `test_story_cognition_scope.py#test_editing_the_source_text_ages_the_evidence_and_downgrades_the_answer`
  那句"作者视图仍然看得见这条正典"当场红 —— 既有语义是**证据过期在作者档只说不撤读**，DEC-007 没打算改它。
  改回"`allowed` 只由 `visibility` 决定，过期理由照旧列进 `reasons`"。裁定没要求的范围不顺手扩大。
- 一句没跟着走的读法（另登记）：`pov-limited` 在**没有视角**那一支按"名单管的是视角"放行，并登记 `OPEN-032` 等作者点
  （裁定只写了 `private` 含作者档，没写 `pov-limited` 的作者档读法）；我没有把"含作者档"那句类推过去，也没反过来写成已裁。
- 牙（五处变异，每处改完按 sha256 还原并校验）：X1 `private` 那一支禁掉 ⇒ 恰好 private 那条红；
  X2 `pov-limited` 不看名单 ⇒ 恰好名单那条红；X3 名单不进快照 ⇒ 恢复与差分两条红；
  X4 摘掉备份清单里那一行 ⇒ 我这条判据 + **两条既有登记表门**一起红；X5 门关着仍问认知轴 ⇒ 名单那条红（它钉着 `coverage_gap is False`）。
- 验证命令与结果：
  - `.venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_story_visibility_grants.py`：**8 passed**；
  - 同一批数据层门禁文件（navigation / history_gates / cognition_scope / base_contract / backup_restore_gates / project_deletion_gates）：全绿，
    其中 `test_a_symlinked_recycle_bin_stops_the_deletion` 是既有 Windows 环境红（在基线名单里，不是本片改出来的）；
  - `npm --prefix frontend test -- --run`：**52 files / 621 tests 全绿**。中途我自己把 TS 注释写成 `#` ⇒ 四个前端测试文件
    以"载入即失败、no tests"的形状红了一片（vitest 会把这种失败报成 4 failed files 而不报具体错，得单独跑那个文件才看得见 esbuild 的语法错）；
    改成 `//` 后回到全绿。教训：**跨树加一项，前端那条"文件加载失败"就是门禁**，别把 `#` 当注释；
  - `.venv/Scripts/python.exe -X utf8 -m pytest -q`（全量）：**11 failed / 1467 passed / 12 skipped**，失败名集合与片 32 基线逐条同名（`comm -3` 空），
    通过数 1459 → 1467 ＝ 本片八条新判据（日志 `<WINDOWS_PATH>`）；
  - `PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q -p vaultguard`：同样 11 红 / 1467 绿，`[vaultguard] clean`；
  - `.venv/Scripts/python.exe -X utf8 scripts/docs_anchor_check.py`：**exit=0**，回填后复跑：**锚点总数 2722、OK 580（符号位 386）、无从判断 414、上游不可核对 1728**（本句自己被数进去一次）—— 本片新写的引用（`#backend/story_backup.py#_CORE_COUNTED_TABLES`、`#_restore_visibility_grant_rows` 等）都按 `path#symbol` 钉住。
- 未做 / 仍挂着：
  ① **对外读写还没接**：HTTP 与工具面没有"点名/撤名/读名单"的入口，作者界面也看不见这一格 ⇒ 片 36；
  ② `OPEN-032`（`pov-limited` 在作者档那一支的读法）等点；
  ③ **旧库那条"名单为空就拒绝"只在判定里成立**：迁移脚本没有把 legacy `pov-limited` 推定成端点可见或 `public`（按裁定就该这样），
     但"提示作者补标"目前只存在于理由字符串里，界面/工具上还没有一处点名入口 ⇒ 与 ① 同片补；
  ④ 清单表（`tests/test_tool_scope_inventory.py`）的量具今天问不出这一族：它的夹具里关系都是 `public`，
     要把 `pov-limited` / `private` 送进去当**第十一种载体**才有读数 ⇒ 片 36 一起做；
  ⑤ 浏览器门未跑（前端只改了一行常量；`npm test` 绿，`test:browser` 需要重建 dist，留到对外面接完那一片）。
- 退出条件逐项结论：DEC-007 的"独立门 + 显式名单 + 空名单拒绝 + 未知值拒绝 + 新形状七处登记"这一半**有了判据、有牙、
  并且被既有清单门管住**；但裁定里"作者本地界面仍可读"与"提示作者补标"要靠对外读写才成立 ⇒ **不判 DEC-007 完成**，
  K04"覆盖所有进入模型的路径"那句也因此仍未闭合（`pov-limited`/`private` 现在真的会挡，但界面无法点名）。
- 提交或未提交状态：**未 stage、未推送**（`git diff --cached` 为空）。改动面：`backend/story_state.py`、
  `backend/story_backup.py`、`frontend/src/services/history.ts`（作者在制品同文件，我只加了一行数组项与一行注释）、
  新增 `tests/test_story_visibility_grants.py`、本文。AGENTS.md 未动；作者 / Codex 的并发在制品未改。
- 下一步：① 片 36 接对外读写（HTTP DTO + 工具面 + 界面点名）并把 `pov-limited`/`private` 送进清单表当第十一种载体；
  ② 等 `OPEN-032` 那一句；③ DEC-004 剩下的 `graph_result_count`（#60）与 OPEN-031 处置（#69）。


### DEV-20260927-040 — K06 片 36（暂停点）：POV 名单接上 HTTP 读写，`visibility` 送进清单表当新载体，并量出"作者档仍把 `private` 端进模型输入"这一族四格

- 实施者：Qoder（主 agent）；日期：2026-09-27。作者让在此处暂停，本条同时是**交接点**。
- 依据：`DEC-007`（OPEN-024 选 B）剩下那半句 —— "作者本地界面仍可读""名单为空时提示作者补标"；
  以及作者 2026-09-25 那句 POV 全入口属 K04/K06 验收面（不许最后补钉）。
- 做完的两件：
  1. **HTTP 读写**：`backend/main.py` 新增三条路由 `/story/visibility-grants`（GET 列 / POST 点名 / DELETE 撤名），
     与认知、披露同一形状（`project_id` 走查询参数，`StoryStateError` → 4xx）。判据
     `tests/test_story_cognition_api.py#test_the_author_names_the_pov_list_over_http_and_the_refusal_stays_visible`：
     空名单时判定先把"要作者补标"说到位（`pov_grant_count == 0` + 理由含 author/grant list），点名后两轴仍然要紧
     （`cognition` 那句还在），撤名后回到 0，四种坏参数（人物不在本项目、记录不存在、给载体点名、撤不存在的行）都是 400 不是 500。
     **模型侧没有新增工具**：写名单是作者动作，模型只能从判定的 `visibility` / `pov_grant_count` 知道"这一格被第三道门挡了、名单上有几个人"，
     读不到名单成员 —— 与 DEC-003① 同一口径。
  2. **清单表送进 `visibility` 这一族**：夹具加两条关系（`mentor`＝pov-limited 且点名给示例人物乙；`siblings`＝private），
     两条都事先给视角人物标了"知道" ⇒ POV 档若还带得出去，只能怪第三道门（归因与两轴分开，口径来自 DEV-20260927-013）；
     两个新标记、`_blocked_ids` 与第五堆的"被挡材料自己写着的字符串"清单一起接上。
     **实测读数：POV 档 44 面一格都没带出这两行**（`test_pinned_gated_tools…` 与第四堆那三条判据在原钉值上绿着，
     没改过一个在册读数）⇒ 片 35 那道门在所有已量的面上都吃得到。
- 新量出来的缺陷（本片**没修**，只钉现状）：`private` 的正文在**作者档**那一趟仍被四个面带进模型输入 ——
  `diff_story_commit`、`get_story_relationship`、`list_story_audits`、`list_story_relationships`。
  归因不在判定：`#StoryStateStore.record_scope(viewer=None)` 今天就把 private 判成不可给（片 35 的判据钉着）；
  是这四面在作者档**根本不调用判定**（`_tool_scope(ctx)["filtered"]` 为假就整段跳过）。
  钉在 `tests/test_tool_scope_inventory.py#test_a_private_record_never_enters_model_input_in_either_tier`
  + 常量 `PRIVATE_LEAK_IN_AUTHOR_TIER`（集合相等 ⇒ 变多、变少都红；变零就是那片把作者档接上同一处判定的信号）。
  反空读数也留着：同一次作者档读数里这三个面确实带得出 `pov-limited` 那行的正文，
  第四个（`get_story_relationship`）是直调对准 private 那一行问的。
  牙：这一格是**集合等价的现状钉**，没造"已修好"的变异（那要先把修复做出来），所以它的强度只到"面名一变就红"。
- 验证命令与结果：`.venv/Scripts/python.exe -X utf8 -m pytest -q tests/test_tool_scope_inventory.py` 8 passed；
  `tests/test_story_cognition_api.py` 7 passed；全量与 vaultguard 的结果回填在下一条（提交前跑的门槛，见本条末）。
- 下一步（恢复工作时按这个顺序，别重新找）：
  ① **把作者档接上同一处判定** —— 射程就是上面那四个面，判据已经写好（`PRIVATE_LEAK_IN_AUTHOR_TIER` 变零即红），
     改完把这条判据换成"两档都不许带"的正面断言；这一格挡住 DEC-007 判完成，也挡住 K04 那句"覆盖所有进入模型的路径"。
  ② 界面点名入口（`frontend/src/features/story` 那一族）—— 裁定的"作者本地界面仍可读"要看得见名单才成立；
     注意 `frontend/src/services/history.ts` 与 `frontend/src/state/story.ts` 有作者在制品，改前端要先按 hunk 只动自己的。
  ③ 清单表那两格的"未登场人物的名字"仍等 K04/`DEC-007` 之外的裁（`OPEN-019`），别顺手挡。
  ④ 挂着未动的等裁：`OPEN-029`、`OPEN-030`、`OPEN-031`(A/B/C)、`OPEN-032`（`pov-limited` 在作者档那一支怎么读）、`OPEN-019`。
  ⑤ 未跑的门槛：浏览器门（`npm --prefix frontend run test:browser`，要 `npm --prefix frontend run build` 在前）、
     真 Provider canary（作者点名才可跑）、变异电池（独占窗口才可跑）。
- 提交或未提交状态：本条写完由作者指示**提交并推送**（`#暂停点`）。按"同文件混着作者在制品只带自己的那一格"的口径处理：
  `frontend/src/services/history.ts` 只带本片加进 `DIFF_COLLECTIONS` 的那一项（`git apply --cached` 单 hunk），
  `AGENTS.md` / `README.md` / `RTK.md` / `docs/PROJECT_PLAN.md` / `docs/superpowers/plans/*` / `frontend/browser-tests/*` /
  `frontend/src/state/*` 这些**作者自己的在制品不进这次提交**。提交前复核（Windows）：`.venv/Scripts/python.exe -X utf8 -m pytest -q` 与 `PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m pytest -q -p vaultguard` 均在 pytest 启动前退出（exit 1）。两次的原始错误相同：`error: uv trampoline failed to spawn Python child process`，`Caused by: permission denied (os error 5)`；因此没有测试结果，不能记为通过。
可用的静态核验：`git diff --cached --check` 在整理提交范围、修复 `tests/test_story_cognition_api.py` 文件尾多出的空行后 exit 0。

### DEV-20260927-041 — K06 片 37：作者档也问同一处判定 —— `private` 那一行不再进四个读工具面，也不再进打包层（打包层是这一片新量到的第五处）

- 实施者：Qoder（主 agent）；日期：2026-09-27。**机器换了**：片 1–36 在 Windows 上量，本片起在 macOS
  （`<REPO>`，`.venv/bin/python` 3.12.13）。换机器的后果先量了一遍，写在下面"开工基线"。
- 依据：`DEC-007` 剩下那半句（`private` 不进模型，**含作者档的模型输入**；作者本地界面照读）＋ `#DEV-20260927-040` 下一步①。
  作者本轮另授权"7 项等裁按既有口径代裁"⇒ 这一片撞上的 `OPEN-032` 裁成 **DEC-009**（见决策登记表），
  因为它正是"作者档那一支 `pov-limited` 怎么读"这一格，不裁就没法写判据。
- **开工基线（独占跑，先量再动）**：`.venv/bin/python -X utf8 -m pytest -q` ⇒ **3 failed / 1489 passed**
  （Windows 那两族记录是 11 红 / 24 红，**不可跨机器引用**；OPEN-016 那 10 名符号链接/POSIX 白名单的红在这里全绿）。
  三条红逐条归因，都不属本片：
  ① `tests/test_story_history_gates.py::test_the_history_client_knows_every_collection_the_server_diffs` ——
  前端 `DIFF_COLLECTIONS` 少 **9** 族（catalogs / catalog_members / positions / position_edges / relationship_episodes /
  events / thread_nodes / cognitions / disclosures）。查 `git show <ref>:frontend/src/services/history.ts`：
  `fb2e21e`、`9941670`、HEAD 三处这一族**一次都没出现过** ⇒ K02 片 2、K03、K04 各自记的"前端 DIFF_COLLECTIONS 已同步、
  双向比对通过"与 HEAD 不符（规则 5：不静默改写那三条，在此链回）。另立一片补，不在本片夹带。
  ② `test_the_git_status_face_does_not_name_a_chapter_the_reader_has_not_reached` —— **夹具的前提交设跨平台不成立**：
  `_hidden` 把 `章节/0002.md` 写成 body X，测试 `git commit` 之后又写**同一个 X** ⇒ POSIX 上字节没变，`git status` 只回便签那一行，
  于是红在"夹具：作者档没把被挡那一章的状态行读到"这句自己设的前置上。Windows 那趟是 `write_text` 的 CRLF 翻译"意外改了一笔"
  才让这一格问得到东西。判据本身（POV 档不许带那条路径）没问题，改的是造前置的手法。
  ③ `test_job_late_result.py::test_real_threads_contending_for_jobs_never_both_own_the_same_one` —— 单跑绿、整套红 ⇒
  负载相关的并发格，正是 K07 片 4 记的"进程级双领无牙"那一族，进 K07 收口，不当 flake 记。
- **这一片做的两件**：
  1. **读工具面（DEV-040 点名的四面）**：`backend/agent_tools.py` 七处不再按 `filtered` 短路 ——
     `#_record_verdict` / `#_scope_partition` / `#_scope_window` / `#_scope_filter_list` / `#_filter_note_path_list` /
     `#_filter_record_id_refs` / `#_scope_filter_diff`。口径写成一句话：`filtered` 说的是"这一趟按视角裁**载体**"
     （DEC-005 那几族自由文本仍然只在 POV 那一趟裁），而**凡带着 record 身份的行，两档都要问判定**；
     作者那一支的判定本来就只挡 `visibility`（`#StoryStateStore.record_scope` 的 `clean_viewer is None` 分支），
     所以"作者看得到自己全部资料"这句一字未动。`#_scope_window` 的 `active` 形参随短路一起作废，14 处调用同步删首参。
  2. **打包层 —— DEV-040 那张表没覆盖到的第五处**：`backend/context_prep.py#_apply_scope` 原本
     `purpose != "pov_generation"` 就整段不跑（`backend/context_builder.py` 传的 `apply_viewer_filter=(scope == "pov")`
     把它连记录判定一起关掉）。**实测到的形状**：作者档 `prepare_task_context` 的 `included` 里确实带着
     `relationship:<private>` 那一行 —— 漏的不是 `notes` 正文（打包渲染的是"源 关系 目标"那三个名字），
     是**这一行本身进了包**，而包就是模型输入。现在记录判定两档都跑，DEC-005 那三族裁块仍绑 `pov_pass`。
- **判据先写、先红**（RED 原文照抄）：
  - `tests/test_context_prep_service.py#test_a_private_record_stays_out_of_the_author_tier_package` ——
    RED：`AssertionError: 作者档的包里带着一条 private 关系`。三条一格：`private` 不进包且要作为 `omitted` 报出来
    （detail 说得出 `visibility is private`）／`pov-limited` 在作者档照进包／反证那条 POV 读不到的事实作者档照读得到。
  - `tests/test_tool_scope_inventory.py#test_a_private_record_never_enters_model_input_in_either_tier` ——
    RED 第一次量到的正是 DEV-040 那同一族四个面名。它**沿用了片 36 那个名字**：我第一版把它改名成
    `test_the_author_tier_asks_...`，全量当场把记录那一格拉红 —— 锚点门说 `#DEV-20260927-040` 里那句符号引用
    指向的定义没了。这是门在替历史记录盯着代码，不是门有毛病，遂沿用旧名、把"同名不同义"写进 docstring。
    片 36 那张现状表 `PRIVATE_LEAK_IN_AUTHOR_TIER` 归零并删掉，四个面名留在注释里不静默抹。
  - 两处**我自己写错的判据**（都没改产码）：① 反证那一格我拿标记 `fact 正文` 去问 `get_story_fact`，
    实测回的是 `改后的秘密正文` —— 夹具对同一条事实改过一轮，标记选错；② 两档各问一遍之后 `view_skill`
    在 POV 档抛 `SkillError`，而 `_invoke` 只吞 `ToolDeferred`（这张表别处早就吞了，我抄漏）。
- **被这一片作废的两条既有判据**（钉的都是"作者档不跑判定"这个**代价**性质，不是安全性质）：
  - `tests/test_agent_tool_scope.py#test_the_scope_walk_stops_once_the_window_is_full` 末段那句
    "作者档那一格范围判定都不许跑" → 换成"作者档恰好判一页（实测 `[5]`）：掉回零次＝`private` 那道门又被关上，
    判到整表＝代价没绑在窗口上"；
  - `test_the_author_arm_never_enters_the_scope_walk` → 改名
    `test_the_author_arm_asks_no_more_than_the_pov_arm`，钉"作者档为判定问的次数不比 POV 那一趟多"。
    `#DEV-20260927-001` 里那句"作者档不许为判定去调 `_audit_chapter_map`"自本片起不成立，按规则 5 在此更正并链回原文。
- **代价实测**（这一片给作者档加的钱；200 条事实 + 40 条关系的库、`limit=20`、9 次取中位、同一台机器同一座库；
  "之前"是把 `#_scope_partition` 这一处临时摘掉＝改前行为，两趟各起子进程）：
  `list_story_facts` **1.29 ms → 14.82 ms**，`list_story_relationships` **0.63 ms → 13.87 ms**。
  界仍绑在 `limit` 上而不是表大小上（先判后切那条性质有判据）。这一族数字与 OPEN-015 同性质：**记的是"这次修改对作者档
  清单面有代价"，不是"性能通过"**。
- **牙**（四组反向抽查，独占窗口跑，跑完 sha256 三处还原一致 True）：M1 单条 getter 的作者档短路回来 → 红在 private 判据；
  M2 清单面（`_scope_partition`）的短路回来 → 红在同一条判据；M3 打包层按用途整段关闸回来 → 红在打包判据；
  M4 `#_visibility_gate_reason` 的 `private` 分支整个摘掉 → 三条同时红（含片 35 那八条 `tests/test_story_visibility_grants.py`）
  ⇒ 归因落在**那道门**与**两处的接线**上，不在别处搭车。脚本在 `/tmp/k037_teeth.py`、`/tmp/k037_cost.py`（一次性量具，不入库）。
- **验证命令与结果**（macOS）：受影响面 `test_agent_tool_scope / test_tool_scope_inventory / test_context_prep_service /
  test_story_cognition_scope / test_story_visibility_grants / test_agent_stub_provider` **130 passed / 1 failed**
  （那 1 条＝基线②夹具红）；全量 **1491 passed / 2 failed**（＝基线②③，本片新增 0 名，绿的一侧 +2 是这两条新判据）；
  `PYTHONPATH=tests .venv/bin/python -X utf8 -m pytest -q -p vaultguard` 对
  `test_tool_scope_inventory / test_agent_tool_scope / test_context_prep_service / test_backend_bootstrap`
  **113 passed / 1 failed**（同一条夹具红），无一条碰到 `data/.storyide/`；锚点门 **2724 格 / OK 1864 / 无从判断 768 /
  上游未 vendored 40 / 上游多处同名 52**，`test_the_whole_corpus_is_clean_even_without_the_upstream_tree` 绿（＝缺陷 0）；
  `git diff --check` 干净。
- **未做 / 阻塞**：① 上面基线①②那两条红另片处理（①补 `DIFF_COLLECTIONS` 九族，②改夹具的前提交设）；
  ② DEV-040 下一步②「界面 POV 名单点名入口」未动 —— 顺带量清一件事：`frontend/src` 里 **`cognition` / `disclosure`
  一个字都没有**（`grep -ri` 只命中 `services/story.ts` 的 `visibility: string` 这一格），
  所以"给 POV 名单做个界面入口"不是加一个控件，是要先有那一族界面的形状 ⇒ 归 K08 一起做，不夹带；
  ③ 真 Provider canary 未跑（作者未点名，按环境阻塞记名，不用 stub 冒充）；④ 浏览器门未跑（本片零前端文件，
  `frontend/dist` 也就没有换过）。
- **退出条件逐项结论**：DEC-007 那句"`private` 永不进模型（含作者档）"现在在**已量的 44 个模型可见读工具面 + 打包层**
  两处都成立且各有判据（作者档这一支的判据＝本片两条新的）；K06 §6 那句"端到端 stub Provider 捕获的实际输入与 manifest
  对得上；禁止信息不会由 search/read_file/read_chapter 或旧历史重新进入 POV 生成输入"不因本片改变（那是 POV 那一趟，
  片 3–36 已各格有闸）。**仍不成立**的仍是 OPEN-014 那三格"判不动的自由文本"与清单表那 3 格未证 ⇒ **K06 阶段验收仍未关闭**。
- 提交状态：本片改动**已本地提交、未推送**（作者裁定"每完成一片本地提交一次"）。
- **下一步（恢复工作时按这个顺序）**：① 基线①那格补 `DIFF_COLLECTIONS` 九族（那道双向门会自己盯着）；
  ② 基线②那格只改夹具不改判据，并在改完之后把这条判据在 POSIX 上跑绿；③ K07 收口（③并发格的整套红 + `heartbeat`/`retry`
  只读码那两格 + §5.3"修订失效/兼容"那一格）；④ 剩下 6 句等裁按 DEC-009 的写法一条条代裁并落地。

### DEV-20260927-042 — K06 片 38：把开工基线那两条红量到底 —— 差异清单三处不同步（前端 / 标签 / 浏览器门写死的 19），外加 6 条电池条目

- 实施者：Qoder（主 agent）；日期：2026-09-27（macOS）。
- 依据：`#DEV-20260927-041` 开工基线里点名"另立一片"的那两条红（①`DIFF_COLLECTIONS` 少九族、②`git status` 夹具的
  Windows-only 前提交设）。这一片不动生产语义，只把**跨树清单**与**量具自己**修对。
- 做完的四件：
  1. `frontend/src/services/history.ts`：`DIFF_COLLECTIONS` 补上 K02 目录两族、K03 位置/先后/阶段/事件/节点五族、
     K04 认知/披露两族（共 9）。守卫 `tests/test_story_history_gates.py::test_the_history_client_knows_every_collection_the_server_diffs`
     当场从红转绿 —— 它是**双向**比对的，所以这一族既不许少也不许多。
  2. `frontend/src/features/story/HistoryPanel.tsx`：给这九族 + `visibility_grants` 补中文标签，并**新写一条守卫**
     `tests/test_story_history_gates.py#test_every_diff_collection_has_an_author_label`（两个方向都管：少标签＝面板说行话，
     多标签＝留着服务端不再答的一族）。这条守卫起手就是红的，红的正是片 36 漏的那一格
     `visibility_grants` —— 它当时把族名加进了清单，两侧对齐那道门照绿，作者读到的是英文键名。
     这就是"在册却没牙"：清单对齐的门管不到标签表。
  3. `frontend/browser-tests/novel-workflow.spec.ts`：§10.1 必跑链路里那一格原本写死 `expect(groups).toHaveLength(19)`。
     19 是 0.4.0 时期的数，K02/K03/K04/DEC-007 各加一族之后它一直红着 —— **今天才量到，因为上一轮浏览器门根本没跑**
     （DEV-040 的⑤把这条列成未跑门槛）。改成按**同一份清单**比（`import { DIFF_COLLECTIONS }`，那个模块零 import，
     跨这一道边界安全）：少一族、多一族、改名都红，数字不再会烂。这一条不是放宽 —— 它比一个整数强。
  4. `tests/test_agent_tool_scope.py` 的夹具前置：`章节/0002.md` 那一笔改成**真的换掉字节**
     （原来重写成与 `_hidden` 完全相同的正文，Windows 靠 `write_text` 的 CRLF 翻译"意外改了一笔"才让 `git status` 列出行来，
     POSIX 上前置自己红）。判据一字未改。
- 电池条目 +6（`scripts/p02_mutation_proof.py`，只读体检 371 条 / 0 问题）：**MX123–MX126** 是片 37 那四组手写反向抽查
  的常设版（单条 getter 接线 / 清单面接线 / 打包层接线 / 门本身，四者各红在不同判据上，撤一处另一处仍绿）；
  **MX127** 补 `git status` 那道闸的证明 —— 片 24 接闸时没留证明，而那一格判据在 POSIX 上还一度量的是空读数；
  **MX128** 摘掉一族中文标签 → 新守卫红。点名重跑：**6 条全部杀死，全部文件按快照还原 True**。
- 验证命令与读数（macOS / Apple M4 10 核）：
  - `npm --prefix frontend run typecheck` 干净；`LANG=zh_CN.UTF-8 npm --prefix frontend test` **52 文件 / 620 passed**；
    **但同一份测试在 shell 不带 `LANG`/`LC_ALL` 时 1 红**（`src/App.test.tsx` 那格相对日期断言，
    en-US 的 `08/18, 08:13 PM` 不匹配 `/\d{1,2}.\d{1,2}.\d{2}:\d{2}/`）—— 与既有"未设 locale == CI 形状"那条环境事实同族，
    新登记 **OPEN-033**，不在本片改判据。
  - `npm --prefix frontend run build` 通过（postbuild 写了 116 个文件的 src 摘要）；
    `npm --prefix frontend run test:browser` **93 passed / 0 failed**。其中 OPEN-010 那格 perf 这次是
    `budgetVerdict:"judged"`、`openP95Ms=146`（预算 300）、`treeLoadMs=939`、`harnessWaitOneFrameMs=9`、`cores:10` ⇒
    Windows 上那个"双峰摆动"在这台机器上**未复现**；OPEN-010 **不据此结案**，只补一档新环境的读数。
  - 全量 `.venv/bin/python -X utf8 -m pytest -q`：**1493 passed / 1 failed**，剩的那一条是
    `test_job_late_result.py::test_real_threads_contending_for_jobs_never_both_own_the_same_one` ——
    单跑绿、整套红，**本轮第二次复现**，因此不再按 flake 记，进 K07 收口（片 4 那句"进程级双领按未证记名"是同一族）。
- 未做 / 风险：POV 名单的界面点名入口仍未动（DEV-040 下一步②）—— 顺带量清一句：`frontend/src` 里
  `cognition` / `disclosure` 零命中，那一族界面根本还没长出来 ⇒ 见下一步。
- 退出条件逐项结论：本片收的是"跨树清单三处不同步"这一族缺陷，不改变任何阶段验收状态；
  K06 阶段验收仍因 OPEN-014 / OPEN-020 那几格未闭合而**未关闭**。
- 提交状态：本片改动**已本地提交、未推送**。
- **下一步**：① K07 收口 —— 那条并发红拿到根因（`heartbeat`/`retry` 只读码、进程级双领无牙都在这格上）；
  ② POV 名单的界面入口：先要 K08 那条"作者资料面"的形状（认知/披露/名单同一族控件），不夹带来一个孤零零的下拉框；
  ③ 其余 6 句等裁按 DEC-009 的写法逐条代裁并落地（OPEN-019 / 017 / 018 / 029 / 030 / 031）。

### DEV-20260927-043 — K06 片 39：OPEN-031 代裁成 DEC-010 并落地 —— 检索摘要的窗口不许再切开嵌块标记

- 实施者：Qoder（主 agent）；日期：2026-09-27（macOS）。
- 依据：作者本轮授权"7 项等裁按既有口径代裁"⇒ OPEN-031 裁成 **DEC-010**；依据是片 34 自己那条归因
  （`#DEV-20260927-038`：切块发生在查询时的 `_snippet`，不在索引里），它把选项 A 的代价前提"索引要重建、指纹会变"直接推翻，
  所以三条候选里剩下的不是"A 与 B 哪个贵"，而是"在 `_snippet` 一处收边界"。
- 改动范围（三处，产码 21 行）：
  1. `backend/vault_notes.py#EMBEDDED_MARKER_RE`（2026-10-02 拆分前在 `backend/utils.py`）—— 从 `context_prep` 提上来。理由不是整洁：现在**有两个读它的人**
     （打包层的裁块判定、检索通道的窗口），而 `story_rag` 不能反向 import `context_prep`
     （`context_builder → story_rag`、`context_prep → context_builder`，那条边会成环）；`utils` 是两侧都无依赖的那一层。
  2. `backend/story_rag.py#_outside_embedded_marker` —— 窗口起点掉进标记中间就退到标记**开头**（不是结尾：退到结尾等于
     把标记整段丢出窗口，块正文留下，正是这次要修的那个形状；MX130 钉的就是方向）。宽度不变，少给的是命中点之后那几个字。
  3. `backend/context_prep.py` 删掉本地定义改为 import，顺带删掉因此不再用的 `import re`。
- 判据（**改名不改义** 的一次，先红后绿）：`tests/test_context_prep_service.py#test_a_retrieval_snippet_never_splits_a_canon_marker`
  —— RED 原文（改产码之前跑出来的）：`查询词「账簿」这一档的窗口把标记切成了半截：!-- storyide:fact:fact_455681… --> 账簿藏在灯塔底座  后来灯座被人擦过一遍…`。
  绿了以后钉的三格：① 那一档不再进 `model_input`，且整行进 `omitted`（`reason=scope`、`detail` 带"嵌入块"）；
  ② 原本就裁得动那一档**一格没变**（`embedded_withheld == 1`、摘录仍是笔记自己的话）；③ 反证目标章现场材料没被顺带裁掉。
  这一条按它自己 docstring 里那句"读数变了就回来改口"改的，不是新写。
- 实测到的两处**代价与形状**（不藏）：① 那一档的召回从"带秘密的片段"变成"整行不给" —— 块**之后**那句笔记自己的话
  也一起不算入，因为 `_clip_embedded_records` 的块语义是"标记→下一个标记或结尾"。本片没改那条语义，要改另列一片。
  ② 清单表那 44 面的在册读数**一格没动**（`tests/test_tool_scope_inventory.py` 全绿）—— 那几格的漏走的是整份读文件那条路，
  不是摘要窗口；所以"OPEN-031 处置了"不等于"第四堆小了"。
- 牙：电池新增 **MX129**（不等边界）与 **MX130**（退错方向），点名跑 **2/2 杀死、还原 sha256 一致 True**；
  只读体检 `--check-anchors` 373 条 / 0 问题（唯一那条"多处同文"仍是 MX9 的镜像行，登记过的已知项）。
- 验证命令与结果：`test_context_prep_service / test_ai_jobs_rag / test_tool_scope_inventory / test_agent_tool_scope /
  test_story_rag_invalidation` **111 passed**；全量 **1492 passed / 2 failed** —— 其中
  `test_docs_anchor_check.py::test_the_whole_corpus_is_clean_even_without_the_upstream_tree` 那条红是**我自己改判据名改出来的**（记录里两处
  `path#symbol` 引用指向旧名），已按"改引用不改事实"补回并各留一句括号说明；另一条仍是 K07 那格并发红（第 3 次复现）。
  vaultguard 对 `test_context_prep_service / test_tool_scope_inventory / test_backend_bootstrap` **47 passed**、无一条碰真实 vault；
  锚点门与 `git diff --check` 的复跑结果回填在本条末。
- **我自己弄坏又改回的三处**（都是编辑手法，不是产品问题；记下来是因为它们各自差点变成静默改史）：
  ① 用 Edit 替换 `def get_note_content(...)` 那一行时把它下面的 docstring 一起吞了 —— 补回；
  ② 插 DEC-010 时 old_string 选了「后续每项决定须写来源、范围和类型」那段话的开头，结果段落被表格行接走 —— 补回；
  ③ 片 38 插 OPEN-033 时把上一行的"来源"单元格吃掉，两条问题并成一行 —— 当场发现并拆开；
  ④ 本条改判据名时又打出一个重复词（"其中 其中"）—— 同一趟改完即发现。
  教训是同一条：往**巨型单行表格**里插行，old_string 必须选中"整行的结尾 + 换行"，不能选下一行的开头；
  而**记录里改一个符号名 = 同时改两处引用**，改完必须立刻跑锚点门，别攒到阶段末。
- 未做 / 阻塞：`story_knowledge.py` 里那 8 处标记的 **f-string 写入**仍各写各的（这份格式一处定义、两处读、八处写）——
  另列一片收；OPEN-014 那三格"判不动"与 OPEN-020 那三格仍未闭合 ⇒ K06 阶段验收继续不关闭。
- 提交状态：本片改动**已本地提交、未推送**。
- 下一步：K07 收口 —— 那条并发红拿根因（`heartbeat`/`retry` 只读码、进程级双领无牙都在这格上），再补 §5.3 的
  修订失效/兼容那一格。

### DEV-20260927-044 — K07 片 5：那条"整套里才红"的并发红不是 flake —— 讨活的 worker 抢输一次就被撵走，队列排不空

- 实施者：Qoder（主 agent）；日期：2026-09-27（macOS）。
- 依据：`#DEV-20260927-041` 开工基线③ 与 `#DEV-20260927-042`（第 2 次复现）、本片跑完整套第 3 次 ——
  一条判据在 HEAD 上"单跑绿、整套红"复现三次，就不再能按 flake 记。
- **先拿读数，不猜**：把那条判据的场景搬进一次性探针（`/tmp/k07_concurrency_probe.py`，不入库），
  配 12 个忙等进程（`load 16.2`）跑一遍，打印每条 job 的终态与每轮的领取/报错数。读数（原文）：
  `第1轮 领到 1 条 / 报错 7 条 …already_claimed`、`第2轮 领到 2 条 / 报错 6 条`、`第3轮 领到 1 条 / 报错 7 条`、
  `第4轮 领到 1 条 / 报错 7 条`，最终 `job_ef4051d86d03: queued`。⇒ 机制不是"双领"，也不是租约到期（TTL 60 s，整趟 < 1 s），
  而是 **`claim()` 一次只给一条活，且抢输的那一次以 `JobError("already_claimed")` 收场** —— 8 个 worker 一轮只消化 1~2 条，
  6 条 job 在 4 轮里排不空。空机器上绿是因为抢输的次数少，不是性质不同。
- 为什么这条以前没人看见：`#DEV-20260926-020` 那期把"落笔重复自己的检查"补成守卫时，同时把抢输当成了**要报出来的错误**，
  而生产里 `story_job_worker.py#run_once` 是被泵循环反复调的 —— 对"手边有活就给一条"的问法，抢输是**正常路径**不是错误。
  这条判据当时只断言"不许双领"，所以守卫的形状对了、worker 的语义错了。
- **处置（常规实现决定，不改变对外契约词汇）**：`backend/story_jobs.py#DurableJobService.claim` 分成两种问法——
  - 点名 `job_id`：抢输仍 `raise JobError("already_claimed")`（`test_a_stolen_claim_is_refused_instead_of_handing_out_a_dead_lease` 一字未动）；
  - 讨活：跳过被抢走的那条，看下一条（`#_claim_candidate` 的 `id NOT IN (tried)`，参数化拼接，占位符由列表长度生成不是字符串插值），
    上限 `#_CLAIM_SCAN_LIMIT = 200` —— 有上限才不做无界循环，到顶就回 `None` 让泵循环下一轮再来。
  抽出 `#_write_claim` 一份（`rowcount == 1` 才算领到），两条问法共用，不再各写一份 UPDATE。
- 判据三条（先红后绿）：
  1. 历史判据 `test_a_worker_that_loses_a_race_gets_the_next_job_instead_of_an_error`（新写）——
     受控插桩演"扫描看见的那条在落笔前被人拿走"（新触发器 `steal-scan`，用**同一条 ORDER BY** 找受害者，不假设谁最早）。
     RED 原文：`backend.story_jobs.JobError: already_claimed`。绿了钉：拿到的是下一条、被抢那条的 `worker_id`/`lease_token` 仍是别人的、
     抢输那一趟**不留领取痕迹**。
     我自己写错过一次断言：先写成"事件流里应有一笔 other-worker 的 `running`"，红在自己身上 ——
     拦截器是拿裸 UPDATE 演对手的，不会替它写事件；实际形状是只有 `queued` 那一笔（判据写错，不是产品缺陷）。
     N05 的全局单槽替代了允许同一时刻领取下一条的旧语义；当前判据见 `tests/test_job_late_result.py#test_an_anonymous_claim_respects_the_global_slot_after_another_worker_claims`，共享 Agent/Story Job 槽见 `tests/test_agent_admission.py#test_agent_and_story_job_claims_share_one_global_running_slot`。
  2. 线程版 `test_real_threads_contending_for_jobs_never_both_own_the_same_one`：每条线程改成**讨活讨到没有为止**
     （生产里就是这个形状），并新增 `assert errors == []`。RED 原文（**不加负载也红**）：
     `第 1 轮有 worker 吃到异常：['w7: JobError: already_claimed', …共 6 条]`。
     原有那三句（同轮不双领 / 同一把租约只结算一次 / 账实相符）一字未动。
  3. 跨进程版 `test_two_real_processes_contending_never_both_own_the_same_job` 末尾那格 ——
     **HEAD 上是半成品**：`refused = [event for event in events if …]` 赋值之后**没有断言**（`git show HEAD:tests/test_job_late_result.py` 末尾就是这一行）。
     仓库没有 lint 门（`.venv/bin` 里 ruff/flake8 都没有），所以一个死变量不会为任何人报红。
     补上它本来要断言的性质：`assert not refused`。这条现在既是新断言也是"进程级"那一档的证据。
- 牙：电池新增 **MX131**（把"换下一条"退回成"撵走 worker"）⇒ 新判据红；`--check-anchors` 374 条 / 0 问题；点名跑 1/1 杀死、还原 sha256 一致 True。
- **"进程级双领"那一格仍是未证**，不借这片改口：`#DEV-20260926-022` 记的反向抽查（撤掉守卫也撞不出来，因为
  guarded-UPDATE 的 `WHERE status='queued'` 本身就挡住了第二条 UPDATE）在这里仍然成立 —— 我补的是**抢输不该报错**这一格，
  不是"双领已验"。两件事分开记，别让一条判据替另一条背书。
- 验证命令与结果：`tests/test_job_late_result.py` **6 passed**（负载下三趟同样绿，load 见上）；
  `test_ai_jobs_rag / test_agent_capability_integration / test_agent_workflows` 合跑 **54 passed**；
  全量 **1495 passed / 0 failed**（开工基线是 3 红 → 片 37 记的 2 红 → 本片起 0 红；绿的一侧 +3 是这三条新判据）、
  `PYTHONPATH=tests … -p vaultguard tests/test_job_late_result.py tests/test_backend_bootstrap.py` **27 passed** 且不碰真实 vault、
  锚点门 **2745 格 / OK 1885（符号位 417）/ 无从判断 768 / 缺陷 0 / exit 0**、`git diff --check` 干净。
- 未做 / 下一步：① `heartbeat` / `retry` 仍只有读码证据（`#DEV-20260926-022` 点名的第二格），下一片补判据；
  ② §5.3 的"定向失效 / 按需重建"那一格仍未动 —— 那是 K07 阶段验收的最后一条。
- 提交状态：本片改动**已本地提交、未推送**。

### DEV-20260927-045 — K07 片 6：`heartbeat`/`retry` 从"读码看过"变成六条判据 —— 一处牙检活下来，暴露我这条判据量错了对象

- 实施者：Qoder（主 agent）；日期：2026-09-27（macOS）。
- 依据：`#DEV-20260926-022` 点名的第二格（"`heartbeat`/`retry` 仍只读码看过"）。**产码一行未动** ——
  这一格今天就有据，缺的是判据。
- 新增六条（`tests/test_job_late_result.py`）：
  1. `test_a_heartbeat_only_moves_the_lease_of_the_worker_that_holds_it` —— 持票人续期成功且租约往后；
     拿错票续期 ⇒ `False` 且**整行逐字节不变**（不是"状态没变"那么松：`updated_at` 被碰过，作者读到的"什么时候动过"就开始说谎）。
  2. `test_a_heartbeat_cannot_reach_a_job_that_is_already_over` —— 取消/结算之后续期被拒、行不被救回。
  3. `test_an_expired_lease_becomes_outcome_unknown_instead_of_a_silent_handover` —— 到期回收落的是
     `outcome_unknown` + `reason=lease_expired` + 清 worker/租约 + 一笔事件，**不是**"换个人接着跑"；
     旧持票人此后既不能续期也不能结算；事件流与账同为 `queued → running → outcome_unknown`。
  4. `test_retry_carries_the_bindings_forward_and_counts_the_attempt` —— 重试另起一行，`task`/`input_fingerprint`/
     `chapter_id`/`chapter_revision_id`/`input` 五项原样带过去，attempt 前进，旧行仍留在 `failed`。
  5. `test_retry_refuses_the_statuses_that_are_not_mine_to_retry` —— `succeeded`/`running` 各回 `job_not_retryable`、
     `outcome_unknown` 回 `outcome_unknown_requires_manual_review`、不存在的 job 回 `job_not_found`（四种理由不许混成一句）。
  6. 当时的现状钉 `test_two_retries_of_one_failed_job_currently_both_claim_attempt_two` 于 DEV-20260928-022 改为修复判据 `test_retries_of_one_failed_job_are_serialized_and_follow_attempt_lineage`；历史读数仍见 OPEN-034。
- **我自己写错的三处前提**（都改成按实测的形状，没动产码）：
  ① 第 3 条第一版把"租约到期"演成"另一个 worker 领到同一条"，红在 `claim` 返回 `None` 上 ——
     `_recover_expired` 从来不重排队，它写 `outcome_unknown`。前提假了，判据整个换成量真正的语义。
  ② 第 3 条里我用 sqlite 的 `datetime('now','-30 seconds')` 造过期 —— 那是"空格分隔、无时区后缀"，
     而列里存的是 ISO 微秒带偏移，混用之后"到没到期"变成字符串比大小的巧合。改成按产品自己的格式造。
  ③ 第 4 条读 `again["input_json"]` —— `#_row` 早把它解码成 `input` 了（KeyError 红在我自己身上）。
- **牙检里的一条存活（N2），按"等价变异"处理而不是按"缺陷"处理**：把 `heartbeat` 的 `status = 'running'` 改成永不匹配，
  第 2 条判据照绿 —— 真正挡住旧持票人的是"进终态即清 `lease_token`"，状态那一半在此是**重复层**。
  处置：把第 2 条改成把机制写出来（终态后 `lease_token`/`worker_id` 为 NULL + 续期被拒），并在 docstring 里说明
  "状态条件留着是防御将来新增'不清租约的终态'，不冒充实测覆盖"。与 `#DEV-20260926-022` 那条
  "进程级双领无牙 ⇒ 按未证记名"是同一条纪律。其余四组都有牙（N1 心跳不比对票面 / N3 到期比较反了 /
  N4 retry 不再单独挡 unknown / N5 attempt 不前进），并常设成电池 **MX132–MX135**：点名跑 4/4 杀死、还原 sha256 一致 True。
- **新登记 OPEN-034**（发现于第 6 条的形状）：`story_jobs` 没有血缘列，`retry` 的 attempt 是从那一行读出来 +1 算的 ⇒
  同一行 `failed` 点两次重试（各带新幂等键）会造出两条都自称 `attempt = 2` 的可领任务。
- 验证命令与结果：`tests/test_job_late_result.py` **12 passed**；全量 **1501 passed / 0 failed**（开工 3 红 → 0 红，
  绿的一侧 +6 是这六条新判据）；`PYTHONPATH=tests … -p vaultguard` 对 `test_job_late_result / test_backend_bootstrap /
  test_agent_workflows` **55 passed** 且不碰真实 vault；`--check-anchors` 378 条 / 0 问题；锚点门与 `git diff --check` 复跑见下条回填。
- 退出条件逐项：K07 §6 那串"先测…另测取消和迟到重算结果"里，**取消 / 迟到重算 / 租约与重试**这一族今天各有判据了；
  仍未动的是 §5.3 那句"**只重算受影响项** + 定向失效 + 按需重建 + 回退"（片 2 只收了检索索引那一臂）⇒
  **K07 阶段验收仍未关闭**，且 OPEN-001(b)/003/017/018/029/030 那几句仍在等。
- 提交状态：本片改动**已本地提交、未推送**。
- 下一步：§5.3 那一格（正文/设定改动之后，摘要/嵌入块/派生候选的定向失效与按需重建），以及 OPEN-034 的处置。

### DEV-20260927-046 — K06 片 40：代裁 DEC-011（withheld 不再报精确条数）并落地；DEC-012（dense 零重合）量到一处保证冲突，退一步登记 OPEN-035

- 实施者：Qoder（主 agent）；日期：2026-09-27（macOS）。
- 依据：作者本轮授权"7 项等裁按既有口径代裁" ⇒ 这一片处理 **OPEN-030**（DEC-011）与 **OPEN-017**（DEC-012）。
- **DEC-011 已落地**：`backend/agent_tool_scope_filters.py#_withheld_aggregate` 的产出从 `{count, kinds[…count]}` 变成
  `{scope_limited: true, kinds[{record_type, reason, epistemic, coverage_gap}]}`，分组按元组排序（同一份输入产出同一份字节）。
  裁由：DEC-003③ 要"模型知道有东西被挡"，DEC-004 澄清要"精确隐藏条数只留作者审计"，两句在 `count` 这一格上互斥 ⇒
  取 DEC-004 优先，"被挡过"这句改由布尔承载。三条既有判据随之改口，**每条都在原地写了为什么改**：
  `tests/test_agent_stub_provider.py`（读的是**桩服务收到的真实请求体**，这条性质唯一的端到端证据）、
  `tests/test_agent_tool_scope.py` 两处（fact 面与章面）。作者审计侧仍逐条带身份（紧跟着那条既有断言没动）。
  代价：模型读不到"挡了几条"，只读得到"挡了、哪一类、为什么" ⇒ "少了几章要不要显示给作者"回到 K08 那句界面账。
- **DEC-012 不落地，原因是一条实测冲突**（不是我没做完）：把"零重合当无信号"加进 `#_dense_search` 之后，
  `tests/test_story_rag_invalidation.py::test_a_deleted_note_stops_answering_and_its_chunks_leave_the_index`
  的 `dangling_reference_count` 从 1 掉到 **0** —— 图那一臂的悬空引用留痕是从 `seed_paths`（已经进了结果的路径）数出来的，
  所以**任何**相关度过滤都会顺手把它静默。那条留痕是 `#DEV-20260926-018` 故意建的（"静默少答一篇会被读成故事里没有这一条"），
  比 0.5 底分贵 ⇒ 产码退回，先后顺序登记成 **OPEN-035**（① 把悬空检查搬到不依赖结果集的那一层，② 再落 DEC-012）。
  判据不删、不放宽：以 `@pytest.mark.xfail(strict=True)` 挂着，搬完之后它会自己变 XPASS 把标记拉红。
- **两处顺带量到的事实**：
  ① 本地嵌入是 `cjk_tokens` 的**特征哈希**，两段毫无共同 token 的文本仍得到余弦 **0.0256**（碰撞）⇒
     "零重合"不能拿 `similarity <= 0` 判，也不能凭手感取阈值，只能按这向量自己的构造（token 有无交集）判。
     这一条写进 DEC-012，省得下一位再取一个数。
  ② 我自己第一版判据拿 `trace.dense.results` 去比路径 —— `trace.dense` 里只有 `result_count`，那一格永远"不含"，
     是**空读数**（这张表第二次栽在同一类上）。改成问结果项自己的 `channels`，并把这一格为什么换写法写进判据。
- 牙：电池新增 **MX136**（把 `count` 放回模型面）与 **MX137**（把 `kinds` 里的理由抹成空壳），
  点名跑 **2/2 杀死、还原 sha256 一致 True**；`--check-anchors` 380 条 / 0 问题（唯一"多处同文"仍是 MX9 的镜像行）。
- 验证命令与结果：受影响面 `test_ai_jobs_rag / test_story_rag_invalidation / test_agent_tool_scope /
  test_agent_stub_provider / test_tool_scope_inventory` **114 passed / 1 xfailed**（那条 xfailed 就是 DEC-012 挂着的那格）；
  全量 **1501 passed / 1 xfailed / 0 failed**（那条 xfailed 就是 DEC-012 挂着的一格）；
  `PYTHONPATH=tests … -p vaultguard` 对 `test_agent_stub_provider / test_ai_jobs_rag / test_backend_bootstrap`
  **55 passed / 1 xfailed** 且不碰真实 vault；锚点门 **2751 格 / OK 1891（符号位 423）/ 无从判断 768 / 缺陷 0 / exit 0**；
  `git diff --check` 干净。
- 未做 / 阻塞：OPEN-035 那一层搬迁未做（下一片）；OPEN-018（"前文"以哪条轴为准）与 OPEN-029（HTTP 删除令牌）
  两句还没裁到落地；K01(b) 的版本语义与 K02 的身份映射仍是作者自留。
- 退出条件逐项结论：K06 的 §6 两句（端到端对得上 manifest / 禁止信息不重新进入 POV 生成输入）**不因本片改变**；
  OPEN-030 关闭 ⇒ "等作者点一句"那一族从 7 项减到 4 项（018 / 029 / 019 残余 / 017 前置）；
  **K06 阶段验收仍未关闭**（OPEN-014 三格"判不动"、OPEN-020 三格"等处置"、界面点名入口仍缺）。
- 提交状态：本片改动**已本地提交、未推送**。
- 下一步：① OPEN-035 的第①步（悬空检查搬家 + 独立判据），然后摘 xfail 落 DEC-012；② OPEN-018 / OPEN-029 两句裁并落地；
  ③ K07 最后一格 §5.3"只重算受影响项 / 定向失效 / 按需重建"。

### DEV-20260927-047 — K07 片 7 / K06 片 41：OPEN-035 的两步都走完了 —— 悬空引用留痕搬到不依赖结果集的那一层，DEC-012 随即落地

- 实施者：Qoder（主 agent）；日期：2026-09-27（macOS）。
- 依据：`DEC-012` 与 `OPEN-035` 定下的先后顺序（`#DEV-20260927-046`）：① 先把图那一臂的悬空引用检查
  搬到不依赖检索结果的那一层，② 再落本地 dense 臂的"零重合当无信号"。**两步都在本片做完，顺序没颠倒** ——
  颠倒就会拿 `#DEV-20260926-018` 那条失效保证去换检索精度（那正是上一片量到的后果）。
- 第①步（产码）：`backend/story_rag.py#_graph_note_paths` + `#_graph_retrieval` 里在建 `dangling` 之前先扫一遍
  图自己知道的全部笔记路径（节点 id `note:<路径>`、节点上的 `path`/`note_path`、边两端），
  盘上不在的那些直接记进 `dangling`。`add_note` 里那一处仍然留着（它挡"把不存在的稿子当现行材料"，
  顺路发现的额外形状也一起留痕）—— 两处置同一份集合，不是两份判定。
- 第②步（产码）：`#_dense_search` 在 `provider == "builtin-local"` 时按 **token 有无交集** 决定这条候选算不算信号。
  拿的是这向量自己的构造（`builtin_local_embedding` 就是 `cjk_tokens` 的特征哈希），不是手感的阈值 ——
  实测两段毫无共同 token 的文本仍有余弦 **0.0256**，所以 `similarity <= 0` 那种写法根本挡不住（我上一片就是这么写的，退回过）。
  远端语义向量那一臂**不动**：字面不重合而意思相近是正当情形，`min_similarity` 要作者给数。
- 判据（两处，都是先红后绿）：
  1. `tests/test_story_rag_invalidation.py#test_a_dangling_reference_is_reported_even_with_no_seeds_at_all` ——
     **观察点换过一次**：第一版我把这格放在整条检索链上量（删一篇、留一篇毫不相关的稿子引用它），当场就绿 ——
     原因是 `matched` 那一圈会拿 token 重合去过每个节点的 `metadata`，而 metadata 里带着反向链接，
     引用关系自己走到了 `add_note`。那是另一条巧合的路径，不是我要钉的性质。搬到直接问 `_graph_retrieval`
     （`seed_paths=set()`、查询词与所有节点都不重合）之后 RED 读数干净：
     `{'node_count': 3, 'edge_count': 3, 'matched_node_count': 0, 'dangling_reference_count': 0}` ⇒ 图知道那一篇、却一格不报。
  2. `tests/test_ai_jobs_rag.py#test_the_local_dense_arm_treats_zero_overlap_as_no_signal` ——
     上一片以 `xfail(strict=True)` 挂着，本片摘掉标记即为 GREEN；strict 的作用兑现了（不摘就会 XPASS 拉红）。
     这一格也换过一次写法：第一版读 `trace.dense.results` 比路径，而那一格里只有 `result_count` ⇒ **空读数**（永远"不含"）。
- 牙：电池新增 **MX138**（拿掉先扫全集那一圈 ⇒ 留痕又变成"检索到才报"）与 **MX139**（拿掉 token 交集判据 ⇒ 0.5 底分回来），
  点名跑 **2/2 杀死、还原 sha256 一致 True**；`--check-anchors` 382 条 / 0 问题。
- 顺带更正一段会误导人的注释：`test_an_edited_passage_answers_with_the_new_sentence_not_the_old_one` 里
  那句"dense 臂对零重合也给 0.5 底分、任何查询都带得动"是 DEC-012 之前的事实，已就地标注为历史原因（判据对象没改，
  它断的仍是"被改掉那句话不再被当现行材料"）。
- 验证命令与结果（macOS）：受影响面 `test_ai_jobs_rag / test_story_rag_invalidation / test_tool_scope_inventory /
  test_context_prep_service / test_agent_tool_scope / test_story_relationship_phases` **127 passed**；
  全量 **1503 passed / 0 failed / 0 xfailed**（上一片那枚 xfail 已摘）；
  vaultguard 对 `test_story_rag_invalidation / test_ai_jobs_rag / test_backend_bootstrap` **41 passed** 且不碰真实 vault；
  锚点门 **2751 格 / OK 1891 / 无从判断 768 / 缺陷 0**；`git diff --check` 干净。
- 未做 / 风险：清单表那 44 面的在册读数**一格没动**（那几格的漏走的是整份读文件那条路，不是检索摘要）——
  所以"DEC-012 落地"不等于"第四堆小了"。远端 `min_similarity` 仍等作者给数。
- 退出条件逐项：OPEN-035 关闭、OPEN-017 关闭（本地臂）；K07 §6"另测取消和迟到重算"与 §5.3 的
  "派生物能不能判定 fresh/stale/missing"里，**检索那一臂**今天既有失效判据也有留痕判据；
  §5.3 的"只重算受影响项 / 按需重建（非检索那部分派生物）"仍未动 ⇒ **K07 阶段验收继续不关闭**。
- 提交状态：本片改动**已本地提交、未推送**。
- 下一步：① 等裁只剩 OPEN-018（"前文"以哪条轴为准）与 OPEN-029（HTTP 删除令牌）+ OPEN-019 的残余那两格；
  ② §5.3 剩下的派生物（审计/候选/交付物那一族）的定向失效；③ K08 的作者界面（含 POV 名单点名入口，
  顺带把"少了几章"这类只留作者审计的数显示出来 = DEC-011 的界面账）。

### DEV-20260927-048 — K07 片 8：给审计、草稿候选和交付物补上可判的新鲜度

- 实施者：Codex（主 agent）；日期：2026-09-27（macOS）。
- 依据：K07 §5.3 与 DEV-20260927-047 下一步②。目标是让已生成的衍生记录能显式回答是否仍对应当前来源，不改写历史记录。
- 改动范围：
  1. `backend/story_review.py` 为审计、发现清单增加只读 `freshness`；按审计时的输入指纹与当前章节/项目知识输入比较。投递预检跳过过期审计产生的旧错误发现，发现行和历史审计本身保留原样。
  2. `backend/story_narrative.py` 为设定候选按可重放上下文指纹显示新鲜度；为草稿候选检查底稿修订、生成时章节标题与契约快照、磁盘正文对数据库 `content_hash` 和模型上下文。上下文发生变化时拒绝应用草稿；外部正文未同步时把正文指纹作为写入前置条件。交付 manifest 保存正文指纹和章节标题/状态；读回时比较章节集合、顺序、修订、标题、状态和正文，旧交付只增加新鲜度读数，不重写导出文件或 `generated` 状态。候选生成和清单读取按 run 共享一次上下文重建。
  3. `backend/context_builder.py` 将上下文选择参数与指纹一同返回，供派生候选按同一选择重建输入指纹；`backend/main.py` 将参数保存在叙事运行上下文中。旧/自定义上下文没有选择参数时显式报 `unverifiable`。
  4. `backend/story_documents.py` 的章节更新适配器支持正文指纹条件写入。
  5. 新增判据位于 `tests/test_review_backup.py`、`tests/test_narrative_director.py`、`tests/test_story_api.py`：先复现缺失 freshness、旧审计发现仍阻塞、正文/契约/上下文变更误判 fresh、交付标题变更误判 fresh，再落实修正；API 判据同时钉住同一批设定候选连续作者确认时，其余候选的上下文变化可见；构造两条候选时先复现重建上下文两次，再收敛为每个 run 一次；Story Commit 恢复后验证上下文重放参数与交付章节元数据仍可读。
- 验证命令 / 环境 / 结果：
  - 初始 K07 交叉矩阵：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_story_rag_invalidation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_delivery.py tests/test_job_late_result.py tests/test_context_prep_service.py tests/test_narrative_director.py tests/test_story_api.py tests/test_review_api.py`：**165 passed**，1 条 Starlette / AnyIO 弃用警告；vaultguard clean。
  - K07 交叉矩阵：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_story_rag_invalidation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_delivery.py tests/test_job_late_result.py tests/test_context_prep_service.py tests/test_narrative_director.py tests/test_story_api.py tests/test_review_api.py tests/test_chapter_sequence.py tests/test_story_snapshot_extensions.py`：**173 passed**，1 条 Starlette / AnyIO 弃用警告；vaultguard clean。覆盖未改笔记不重算全库、章节重排、备份/恢复、项目隔离、审计/候选/交付、取消与迟到结果。
  - Agent 写章相关回归：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_workflows.py -k 'chapter or stale or revision'`：**5 passed, 17 deselected**；vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope.py tests/test_agent_rebuild.py -k 'delivery or candidate or audit'`：**12 passed, 91 deselected**，1 条同类弃用警告；vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py`：**21 passed**，1 条同类弃用警告；vaultguard clean。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：逐个读取候选会按需重建该运行输入上下文；候选生成和清单读取对同一运行只重建一次，本片未做性能采样。旧/自定义上下文参数不可重放时不猜 fresh；草稿应用拒绝，设定候选仍由作者明确调用 apply，API 同时回传 freshness。OPEN-034 的并发重试处置尚未获作者选择；完整 K07 退出审查与非检索派生物的隔离重算范围仍需逐项核对。未跑全量套件、mutation battery 或真实 Provider canary；未触碰预存的 `tests/test_story_knowledge_cas.py` 工作区改动。
- 退出条件逐项结论：审计、设定候选、草稿候选、交付物现在都能标注来源新鲜度；外部正文变化不会被误判为可覆盖，历史交付仍可追溯；Story Commit 恢复后候选上下文与交付 manifest 可读。同批候选顺序应用可继续，但其余候选会显式显示上下文已经变化。**K07 阶段仍未关闭**；须处理 OPEN-034、完成阶段退出清单复核，并按作者选择收口 OPEN-018 / OPEN-019。OPEN-029 已由 DEC-013 收口（DEV-20260928-001）。
- 提交或未提交状态：未提交、未暂存；保留当前工作区中已有的 `tests/test_story_knowledge_cas.py` 改动。
- 下一步：收到 OPEN-034 处置后补并发重试判据与实现；再按 K07 §6 与 §5.3 完成阶段退出审查，确认未改材料/受影响派生物的隔离重算读数和恢复闭环读回。进入 K08 前仍需处理影响契约与界面的 OPEN-018 / OPEN-019。

### DEV-20260928-001 — OPEN-029 承接 DEC-013：HTTP 关系 / 实体删除必须使用当前 `updated_at`

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：接手时工作树已存在的 `tests/test_story_knowledge_cas.py#test_an_http_delete_requires_a_token_that_actually_moves` 明确把 OPEN-029 改为 DEC-013：两条 HTTP 删除入口必须提交会随服务端写入前进的 `expected_updated_at`。本片承接该既有判据与契约，不更改 `revision_id` 的生成语义。
- 改动范围：
  1. `backend/http/routers/story_records.py#delete_story_relationship` 与 `#delete_story_entity` 拒绝缺失或空白 `expected_updated_at`；关系删除把这枚令牌传入存储层，不再以调用方自填且不前进的 `expected_revision_id` 作为删除守卫。
  2. `backend/story_record_markdown.py#_delete_story_record_impl` 的关系分支把 `expected_updated_at` 传到 `StoryStateStore.delete_relationship`，由 SQL CAS 与影响行数检查挡住陈旧令牌；实体分支沿用已有的同类 CAS。
  3. 既有判据里关系单行 GET 路由并不存在，且重命名后遗留了旧变量 `second`。将这几处读回改为现存关系清单和实体单条 GET，不增加新的产品路由；`tests/test_story_knowledge.py` 的旧删除调用改为提交它们刚读到的令牌。
  4. 前端源码复查只找到记忆删除使用 `DELETE`，没有关系或实体删除调用；K08 若新增这些调用须提交读取时拿到的 `updated_at`。
- 验证命令 / 环境 / 结果：
  - 实现前 RED：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_knowledge_cas.py::test_an_http_delete_requires_a_token_that_actually_moves`：旧关系入口接受仅含 `expected_revision_id` 的删除，返回 200 而预期 400；vaultguard clean。
  - 实现后聚焦：同一命令 **1 passed**；缺失、旧版本、过期时间戳均拒绝，当前令牌删除成功；vaultguard clean。
  - 关系 / 实体回归：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_knowledge_cas.py tests/test_story_api.py tests/test_story_knowledge.py`：**53 passed**，1 条 Starlette / AnyIO 弃用警告；vaultguard clean。
  - K07 与删除契约交叉矩阵：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_story_rag_invalidation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_delivery.py tests/test_job_late_result.py tests/test_context_prep_service.py tests/test_narrative_director.py tests/test_story_api.py tests/test_review_api.py tests/test_chapter_sequence.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py`：**207 passed**，1 条 Starlette / AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python -m py_compile backend/main.py backend/story_knowledge.py`：通过。
  - `.venv/bin/python scripts/docs_anchor_check.py`：总数 2759，**OK 1899、无从判断 768、上游未 vendored 40、上游多处同名 52、缺陷 0；退出码 0**（无从判断不计为通过）。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：API 契约现在要求删除方持有当前 `updated_at`；本轮未发现现有前端调用，不代表未来调用可省略。尚未跑全量套件、mutation battery 或真实 Provider canary。
- 退出条件逐项结论：OPEN-029 按 DEC-013 收口；这不等于 K02 或 K07 阶段验收完成。K07 仍待 OPEN-034 处置、§5.3/§6 逐项退出审查，以及 OPEN-018 / OPEN-019 的作者选择。
- 提交或未提交状态：未提交、未暂存；保留接手时已有的改动，其余新改动均为本片契约实现、判据读回修正与本记录。
- 下一步：继续 K07 退出审查；OPEN-034 处置后补并发重试判据与实现，随后再进入 K08。

### DEV-20260928-002 — K07 退出审查：§5.3 / §6 覆盖映射与剩余阻塞

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K07 要求验证相关材料变化后的失效、未改材料的隔离重算、恢复闭环，以及取消 / 迟到重算失败状态。本条只审查已有判据，不把“有测试文件”当成阶段通过。
- 覆盖复核：
  1. 正文编辑、外部编辑、删除与 Provider 配置变化后的检索失效：`tests/test_story_rag_invalidation.py`；只改一篇时 `updated_chunks` 小于全库块数由 `test_only_the_touched_note_is_recomputed_not_the_whole_vault` 直接约束。
  2. 关系阶段与认知/披露改变如何进入当前人物材料：`tests/test_story_relationship_phases.py`、`tests/test_story_cognition_scope.py`；章节顺序变化：`tests/test_chapter_sequence.py`。
  3. Story Commit 与 ZIP 备份恢复后的新数据、历史、项目隔离：`tests/test_story_state.py`、`tests/test_story_snapshot_extensions.py`、`tests/test_backup_restore_gates.py`，并由导航/关系阶段/认知测试覆盖各自新增记录的恢复。
  4. Agent 写章、派生审计/候选/交付新鲜度、取消与迟到结算、重建中断：`tests/test_agent_workflows.py`、`tests/test_agent_tool_scope.py`、`tests/test_agent_rebuild.py`、`tests/test_review_backup.py`、`tests/test_narrative_director.py`、`tests/test_job_late_result.py`。
- 验证命令 / 环境 / 结果：
  - 与 DEV-20260928-001 同一 K07 交叉矩阵：**207 passed**，1 条 Starlette / AnyIO 弃用警告；vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_workflows.py -k 'chapter or stale or revision'`：**5 passed, 17 deselected**；vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope.py tests/test_agent_rebuild.py -k 'delivery or candidate or audit'`：**12 passed, 91 deselected**，1 条同类弃用警告；vaultguard clean。
- 未做 / 风险 / 阻塞：OPEN-034 仍能复现同一失败行被两次重试后各产生 `attempt = 2`；尚无作者选择，不动 job schema 或重试契约。K07 对已覆盖的失效/恢复路径有回归证据，但阶段审查不能据此绕过 OPEN-034；OPEN-018 / OPEN-019 仍按作者选择待处理。未跑 K10 全量套件、mutation battery 或真实 Provider canary。
- 退出条件逐项结论：§5.3 的正文/外部材料、关系/认知、章节顺序、未改材料隔离重算、派生物新鲜度、恢复、取消/迟到及中断重建已有针对性判据；K07 **仍未验收完成**，OPEN-034 未解决且 §6 阶段退出审查不能盖章。K08 不提前开工。
- 提交或未提交状态：未提交、未暂存；本条仅补覆盖映射与阶段状态。
- 下一步：等 OPEN-034 的作者处置；并在进入 K08 前按作者选择收口 OPEN-018 / OPEN-019，再做 K07 最终退出复核。

### DEV-20260928-003 — K07 补核草稿应用终态 CAS：两条确定性交错判据已绿

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K07 要求迟到结果不能覆盖更新状态。复核 K07 交叉矩阵时发现遗漏 `tests/test_draft_apply_race.py`；现行代码已有 DEV-20260926-025 的 `status='staged'` 条件更新，但旧风险段保留了发现时的“未修未证”描述。
- 核对结果：两条判据分别把 `get_candidate` 的预检读演成赢家提交前的 staged 快照，再让输家经过适配器修订冲突或章节修订检查分支；输家必须报 `already resolved`，赢家的 `applied` 状态与 `applied_revision_id` 均保留。状态更新在 SQL 条件中要求 `status='staged'` 并检查影响行数；两条窗口确定，不靠线程时序碰运气。
- 失败可诊断证据：`tests/test_job_late_result.py#test_an_expired_lease_becomes_outcome_unknown_instead_of_a_silent_handover` 明确写 `outcome_unknown` 与 `reason=lease_expired`；`tests/test_narrative_director.py#test_draft_candidate_with_an_opaque_context_is_unverifiable_and_cannot_apply` 回报 `unverifiable` 并拒绝应用；`tests/test_review_backup.py#test_stale_audit_and_corrupt_backup_never_publish_partial_state` 与 `tests/test_job_late_result.py#test_an_interrupted_rebuild_leaves_no_half_refreshed_index` 覆盖失败回滚与重建中断，不静默标成功。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_draft_apply_race.py`：**2 passed**；vaultguard clean。
  - 将 `tests/test_draft_apply_race.py` 追加到 DEV-20260928-001 所列 K07 交叉矩阵命令后重跑：**209 passed**，1 条 Starlette / AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python scripts/docs_anchor_check.py`：总数 2763，**OK 1903、无从判断 768、上游未 vendored 40、上游多处同名 52、缺陷 0；退出码 0**（无从判断不计为通过）。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：本条只补核既有修复与当前证据，未改产品代码；OPEN-034 重试 attempt 血缘仍待作者选择，不能由草稿候选 CAS 的通过替代。
- 退出条件逐项结论：草稿应用的并发终态回写格已由两条有牙判据覆盖并通过；K07 仍不关闭，剩余 OPEN-034 与阶段退出项按 DEV-20260928-002 追踪。
- 提交或未提交状态：未提交、未暂存；本条仅更新 K07 当前状态与验证记录。
- 下一步：待 OPEN-034 处置，继续 K07 最终退出审查。

### DEV-20260928-004 — K07 ZIP 备份恢复补片：历史交付文件在新 vault 可读

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K07 要求新数据、阶段与证据纳入恢复闭环；DEV-20260928-002 覆盖矩阵显示 ZIP 归档虽计数 `delivery_artifacts`，但尚无跨目录产品读回判据。
- 修改范围：`backend/story_backup.py` 仅从快照数据库读取当前项目 `delivery_artifacts`；将其引用的项目内 Markdown/HTML 导出以校验哈希的独立成员写入 ZIP，恢复时复制到目标项目交付目录并更新行路径。拒绝缺失文件、非项目目录直接子项、不可移植文件名和格式/扩展名不匹配；未引用的 `.storyide` 文件仍排除。恢复成功发布后删除临时解包副本，避免在目标旁遗留第二份数据库和正文。旧格式缺少 `delivery_files` 映射时继续按原兼容路径恢复。
- RED：`tests/test_backup_restore_gates.py::test_backup_restore_keeps_k07_artifacts_readable_in_the_new_vault` 首次运行 **1 failed**。卡片、成功运行、草稿候选、设定候选、审计和发现都从恢复目录读回且新鲜度正确；交付行的 `artifact_path` 仍指向已移除的源 vault，目标目录的文件无法读回。完整性补核的 `test_restore_refuses_a_torn_delivery_file_map` 首次也红（清单删掉文件映射与成员后恢复仍发布）；目标路径保护的 `test_backup_destination_cannot_overwrite_a_delivery_artifact` 首次红（备份直接覆盖了历史导出）；清理解包残留的 `test_restore_removes_its_private_staging_tree_after_publication` 首次红（成功恢复后遗留临时目录）；跨平台路径补核的 `test_restore_refuses_a_windows_drive_relative_delivery_filename` 首次红（POSIX 路径规则接受 `C:escape.md`）。
- 验证命令 / 环境 / 结果：
  - K07 交叉矩阵（含 ZIP、旧库与文档恢复、RAG 失效、关系/认知、叙事/评审、取消/迟到、章节顺序及草稿 CAS）：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_story_rag_invalidation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_delivery.py tests/test_job_late_result.py tests/test_context_prep_service.py tests/test_narrative_director.py tests/test_story_api.py tests/test_review_api.py tests/test_chapter_sequence.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_draft_apply_race.py tests/test_document_workspace.py tests/test_agent_memory.py`：**337 passed**，1 条 Starlette / AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python -m py_compile backend/story_backup.py tests/test_backup_restore_gates.py`：通过。
  - `git diff --check`：通过。
  - `.venv/bin/python scripts/docs_anchor_check.py`：**2764 总数，OK 1904、无从判断 768、上游未 vendored 40、上游多处同名 52；退出码 0**（无从判断不计为通过）。
  - 全量套件、mutation battery 与真实 Provider canary 未运行；未触及启动配置或 `main.config`。
- 未做 / 风险 / 阻塞：旧备份本来不含交付文件，仍可恢复其数据库行，但无法凭空恢复旧包未携带的导出字节；本片保证新 ZIP 后续完整携带。K07 的其他阶段退出问题仍在。
- 退出条件逐项结论：交付物 ZIP 往返现有红绿判据，且项目隔离与旧格式兼容通过；这只关闭恢复矩阵中的一格，K07 **仍未验收完成**，OPEN-018 / OPEN-019 与 OPEN-034 按 DEV-20260928-002 继续追踪。K08 不提前开始。
- 提交或未提交状态：未暂存、未提交、未推送；保留接手时已有改动。
- 下一步：继续不依赖作者选择的 K07 退出审查；OPEN-034 的实现等作者处置，收齐 K07 后再决定 K08 顺序。

### DEV-20260928-005 — OPEN-019 / DEC-003 当前状态回核：此前标为待裁的两格已有判据

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：作者 2026-09-27 授权六项由 Codex 裁定并写入 DEC-003；OPEN-019 当前行及近期 K07 状态仍将残余身份格写成待作者选择。本次只核对已授权决策的实施证据并校正当前记录，不新增产品决定。
- 核对结果：DEC-003 明确规定允许记录不能豁免其引用身份，并要求被挡与不存在的直接查询使用同一状态/文案、不触发不同 deferred 流程。此前跟踪的 participant_entity_ids 与 ask_story_direction 两格均有当前实现和针对性判据；被挡章节自身标题/稳定 ID、上下文省略清单身份也有判据。模型侧聚合、作者侧审计隔离及桩 Provider 实际请求体对账一并复核。
- 验证命令 / 环境 / 结果：
  - PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope.py::test_ask_story_direction_answers_a_blocked_chapter_exactly_like_a_missing_one tests/test_agent_tool_scope.py::test_an_allowed_row_does_not_carry_a_blocked_identity_in_its_reference_array tests/test_agent_tool_scope.py::test_a_blocked_row_does_not_keep_its_own_title_or_stable_id_in_the_model_text tests/test_agent_tool_scope.py::test_a_scope_omitted_manifest_row_keeps_its_reason_but_not_its_name_path_or_id tests/test_agent_tool_scope.py::test_the_model_face_of_a_tool_result_does_not_name_withheld_records tests/test_agent_tool_scope.py::test_the_author_face_of_a_tool_result_still_names_what_was_withheld tests/test_agent_stub_provider.py::test_a_pov_tool_result_reaches_the_provider_without_naming_withheld_records tests/test_agent_history_scope.py::test_the_context_a_stub_provider_actually_received_matches_its_manifest：8 passed，vaultguard clean。
  - .venv/bin/python -m py_compile backend/agent_tools.py：通过。
  - git diff --check：通过。
  - 运行 `.venv/bin/python scripts/docs_anchor_check.py`：2772 个锚点，OK 1912、无从判断 768、上游未 vendored 40、上游多处同名 52，退出码 0（无从判断不计为通过）。
- 未做 / 风险 / 阻塞：没有修改运行时代码。未跑全量套件、mutation battery 或真实 Provider canary。K06 全路径验收状态不变；本记录不把测试子集扩大成整阶段通过。
- 退出条件逐项结论：OPEN-019 不再是待作者选择项，DEC-003 的相关引用身份与直接查询格有当前证据。K07 仍未验收；OPEN-018、OPEN-034 和 §5.3/§6 最终退出复核仍待处理。
- 提交或未提交状态：未暂存、未提交、未推送；只更新 docs/DEVELOPMENT.md 的当前状态与回核记录。
- 下一步：继续 K07 退出复核；OPEN-034 的重试 attempt 血缘处置继续等待作者回答，OPEN-018 的顺序轴决定仍需作者选择。

### DEV-20260928-006 — K07 补验：恢复不会把过期草稿候选变成 fresh

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K07 §5.3 要求恢复和派生依赖保持一致，旧候选不能静默表现为当前结果。现有 ZIP 往返判据证明新鲜候选恢复后仍可读，但没有直接证明来源已改变的候选恢复后仍保持过期。
- 改动范围：仅新增 tests/test_backup_restore_gates.py::test_backup_restore_keeps_a_stale_draft_candidate_stale_and_unapplicable。测试先生成草稿候选，再改变结构化上下文，确认备份前 freshness 为 stale；恢复到新 vault 后仍为 stale，apply 被拒，正文保持原内容。生产实现没有修改。当前代码已满足该场景，因此该验收补测首次运行即绿；不编造 RED 或为测试而改行为。
- 验证命令 / 环境 / 结果：
  - PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backup_restore_gates.py::test_backup_restore_keeps_a_stale_draft_candidate_stale_and_unapplicable：1 passed，vaultguard clean。
  - PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_story_rag_invalidation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_delivery.py tests/test_job_late_result.py tests/test_context_prep_service.py tests/test_narrative_director.py tests/test_story_api.py tests/test_review_api.py tests/test_chapter_sequence.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_draft_apply_race.py tests/test_document_workspace.py tests/test_agent_memory.py：338 passed，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - git diff --check：通过。
  - `.venv/bin/python scripts/docs_anchor_check.py`：首轮因 DEV-005 记录中脚本路径后紧贴锚点总数而误报 1 个越界；修正文案后复跑为 **2775 个锚点，OK 1914、无从判断 769、上游未 vendored 40、上游多处同名 52、越界 0，退出码 0**。无从判断不计为通过。
- 未做 / 风险 / 阻塞：本片只补恢复后的过期状态证据，未跑全量套件、mutation battery 或真实 Provider canary；真实 Provider 仍按授权边界保留未测。
- 退出条件逐项结论：K07 恢复矩阵新增“候选已 stale → ZIP → 新 vault → freshness 仍 stale → apply 拒绝”证据。这只关闭一个恢复子场景；K07 尚未验收，仍待 OPEN-018、OPEN-034 与 §5.3/§6 最终退出复核。
- 提交或未提交状态：未暂存、未提交、未推送；保留所有既有工作区修改。
- 下一步：继续 K07 退出审查；OPEN-034 与 OPEN-018 的作者输入到达后再按其契约收口。

### DEV-20260928-007 — K07 补验：关系与 POV 认知变化会使草稿候选失效

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K07 §5.3 明列关系/认知变化需检查派生依赖。此前 `test_draft_candidate_stales_when_its_story_context_changes` 只通过新增人物改变上下文，缺少关系和 POV 认知两种直接触发判据。
- 改动范围：仅新增 `tests/test_narrative_director.py::test_draft_candidate_stales_when_a_relationship_changes` 与 `::test_draft_candidate_stales_when_pov_cognition_changes`。第一条将关系从 active 改为 ended；第二条在 POV 草稿候选生成后新增视角人物的 knows 记录。两条都验证候选 freshness 为 stale 且 apply 被拒；生产代码未修改。既有代码满足场景，因此没有编造 RED 或修改行为。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_narrative_director.py::test_draft_candidate_stales_when_a_relationship_changes tests/test_narrative_director.py::test_draft_candidate_stales_when_pov_cognition_changes`：2 passed，vaultguard clean。
  - 沿用 DEV-20260928-006 所列完整 K07 交叉矩阵命令：340 passed，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：这是定向 stale 行为证据，不证明 K07 已验收；未跑 K10 全量套件、mutation battery 或真实 Provider canary。K01–K10 仍按计划顺序，真实 Provider 仍按授权边界保留未测。
- 退出条件逐项结论：关系与 POV 认知更新的输入变化现在都有“旧候选 → stale → apply 拒绝”直测；K07 仍待 OPEN-018、OPEN-034 与 §5.3/§6 最终退出复核。
- 提交或未提交状态：未暂存、未提交、未推送；保留接手时已有工作区修改。
- 下一步：继续 K07 逐项退出审查；作者输入到达后处理 OPEN-018 / OPEN-034，并保持 K01–K10 全范围。

### DEV-20260928-008 — K01 补齐性能条件与 OPEN-001 当前状态

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K 计划 §7 要求 K01 固定机器/配置/负载并确定新上下文服务的耗时与内存门槛；旧的 2026-09-26 采集只留 Windows 临时路径，没有机器信息或硬门槛。当前表 OPEN-001 另有一格过期：用途标注已由 DEV-20260927-012 实施并核验，却仍写“等作者选择”。
- 改动范围：没有改运行时代码，也没有覆盖旧基线。新增两份完整采集与一份 500 记录 RSS 采集到 `docs/implementation/baseline/`；将 OPEN-001 当前口径改为仅(b)版本语义待作者决定，(a)恢复边界与(c)用途标注已闭合；DEV-005 的脚本统计数字不再贴在路径后以免被锚点门误当作行号；K07 ZIP 状态行补入 DEV-006 引用。
- 固定条件：macOS 27.0 (26A428)，Darwin 27.0 arm64，Mac16,10，10 CPU，16 GiB RAM；`.venv/bin/python` 为 3.12.13；`TMPDIR=/private/tmp`；无 HTTP 服务；脚本创建两个隔离项目、60 章、31,810 字长章，500 记录主夹具为 11 entities / 433 facts / 59 relationships / 2 threads；四类任务使用 12,000 字符预算，另测 100 / 1,000 / 10,000 条缩放。
- 验证命令 / 环境 / 结果：
  - `TMPDIR=/private/tmp .venv/bin/python scripts/k01_context_baseline.py --out <REPO>/docs/implementation/baseline/k01-context-baseline-20260928.json`：**BASELINE OK**，4 类任务 / 4 档缩放；`isolation_failures=[]`，真实 vault 数据库 SHA-256 前后相同。
  - 同命令输出到 `k01-context-baseline-20260928-repeat.json`：**BASELINE OK**，4 类任务 / 4 档缩放；真实 vault SHA-256 前后相同。
  - `/usr/bin/time -l env TMPDIR=/private/tmp .venv/bin/python scripts/k01_context_baseline.py --scales 500 --out <REPO>/docs/implementation/baseline/k01-context-baseline-20260928-memory.json`：**BASELINE OK**；最大 resident set 为 **48,889,856 bytes**。三次 500 记录任务采样（两份完整报告 + RSS 报告）的中位数：续写 318.6 ms、局部改写 275.9 ms、连续性检查 263.4 ms、规划 279.6 ms。
  - 两次完整报告的缩放最大观测值：100 条 fixture build / probe = 503.5 / 147.1 ms；1,000 条 = 3,349.6 / 510.1 ms；10,000 条 = 31,964.8 / 4,245.1 ms。
  - 门槛由“重复观测最大值 + 25% 余量”向上取整：500 记录续写 ≤400 ms、改写 ≤350 ms、检查 ≤335 ms、规划 ≤355 ms；100 条 build/probe ≤650/190 ms，1,000 条 ≤4,300/650 ms，10,000 条 ≤40,000/5,400 ms；500 记录脚本最大 RSS ≤64 MiB。K10 同条件顺序重复 5 次，以耗时中位数和 RSS 最大值对照这些固定门槛，不临时上调。
  - 首轮默认临时目录显示为 `<TMPDIR>`，SQLite 解析到 `<TMPDIR>`，脚本报告 `BASELINE INVALID`；指定物理路径后，曾因 `--out /tmp/...` 触发 `ValueError: ... is not in the subpath of ...`（报告已写出且隔离哈希相同）。以上两次试跑不作为完整成功命令；后续将输出放入仓库 baseline 目录后两次完整采集均成功。
  - 最终 `.venv/bin/python scripts/docs_anchor_check.py`：2778 个锚点，OK 1917、无从判断 769、上游未 vendored 40、上游多处同名 52、越界 0，退出码 0；无从判断不计为通过。`git diff --check`：通过。
- 未做 / 风险 / 阻塞：采集报告中的 `missing_required` 等上下文质量字段原样保留，`BASELINE OK` 只证明隔离自检成功，不代表 K01 选择质量或 K05/K10 验收通过。RSS 上限是固定合成脚本进程的上限，不宣称任意 StoryIDE 服务部署的内存预算。第一份 `/tmp` 报告的命令最终打印路径时报错；其 JSON 自检通过，但阈值只按两份命令完整成功的缩放报告及三份已通过 SHA 自检的 500 任务样本计算。
- 退出条件逐项结论：K01 的环境/固定负载/性能门槛现已可复测；K01 **仍未验收完成**，OPEN-001(b) 的 `revision_id` 版本语义及 PATCH 契约选择仍待作者答复。
- 提交或未提交状态：未暂存、未提交、未推送；新基线文件保持未跟踪供审阅，不改动旧报告。
- 下一步：收到 OPEN-001(b) 决定后完成 K01 契约闭合；随后严格按 K02→K10 顺序接手，K07 当前未结项另按 OPEN-018 / OPEN-034 与退出清单继续核对。

### DEV-20260928-009 — K07 补验：Story Commit 恢复后草稿候选仍按实际故事状态判 stale

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K07 §5.3 要求来源变化后废弃派生结果；已有 ZIP 备份恢复判据（DEV-20260928-006）不证明 Story Commit 历史恢复也不会令候选 freshness 误判为 fresh。
- 改动范围：仅新增 `tests/test_narrative_director.py::test_draft_candidate_stays_stale_after_restoring_story_history`。用候选生成时关系为 active 的上下文，先将关系改为 ended 并创建 Story Commit，再改回 active 验证候选 fresh，最后恢复关系 ended 的提交；恢复后验证关系状态、候选 freshness、apply 拒绝及章节正文不变。生产代码未修改，现有实现已满足要求，因此没有编造 RED 或为测试更改行为。
- 验证命令 / 环境 / 结果：
  - `.venv/bin/python -m pytest -q tests/test_narrative_director.py::test_draft_candidate_stays_stale_after_restoring_story_history`：**1 passed**。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_story_rag_invalidation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_delivery.py tests/test_job_late_result.py tests/test_context_prep_service.py tests/test_narrative_director.py tests/test_story_api.py tests/test_review_api.py tests/test_chapter_sequence.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_draft_apply_race.py tests/test_document_workspace.py tests/test_agent_memory.py`：**341 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python scripts/docs_anchor_check.py`：**2780 个锚点，OK 1919、无从判断 769、上游未 vendored 40、上游多处同名 52；越界/缺陷 0，退出码 0**。无从判断不计为通过。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：只覆盖 Story Commit 恢复与草稿候选输入指纹的一种场景，不等同于 K07 阶段退出验收；未跑 K10 全量套件、mutation battery 或真实 Provider canary。
- 退出条件逐项结论：K07 新增“候选输入 A → 保存故事状态 B → 状态回到 A → 恢复 B → freshness stale → apply 拒绝”判据。K07 仍未验收，OPEN-018、OPEN-034 与 §5.3/§6 最终复核仍待闭合。
- 提交或未提交状态：未暂存、未提交、未推送；保留现有工作区内容。
- 下一步：继续 K07 逐项退出复核；同步等待 OPEN-001、OPEN-018、OPEN-034 的作者决定后按 K01→K10 顺序接续。

### DEV-20260928-010 — 状态同步：计划索引从过期的 F03 更新为 K 主线

- 实施者：Codex；日期：2026-09-28。
- 依据：RTK 要求从计划索引进入当前计划。索引仍写着 F03 待开工、K 尚未实施，与 F 专项进度“F01–F07 收口”、本文当前状态及 K01/K07 的 2026-09-28 开发记录冲突；这会把接手者导向错误阶段。
- 改动范围：更新 `docs/superpowers/plans/README.md` 的日期、主线、阶段摘要与 F/K 文档表，明确 F 已交付、K01–K10 正在执行、K01 `OPEN-001(b)` 仍待作者决定、后续阶段已有证据不表示可跳过顺序或已验收；将 K 计划开头“已规划，未实施”改为“执行中”，指向本文作为当前状态来源。没有改历史事实、产品代码或测试。
- 验证命令 / 环境 / 结果：
  - `.venv/bin/python scripts/docs_anchor_check.py`：**2780 个锚点，OK 1919、无从判断 769、上游未 vendored 40、上游多处同名 52；越界/缺陷 0，退出码 0**。无从判断不计为通过。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：本条按现有进度记录纠正文档状态，不重跑或重判 F01–F07 验收门；K01 版本语义 / PATCH 契约、OPEN-018 顺序轴、OPEN-034 重试血缘仍待作者决定。
- 退出条件逐项结论：计划入口现与当前开发档案对齐；这只修正文档导航，不关闭 K01 或 K07，不授权越过 K01→K10 顺序。
- 提交或未提交状态：未暂存、未提交、未推送。
- 下一步：按 K01 当前退出条件继续，作者决定到达后再依序处理 K02–K10；K07 只作已有证据的退出复核，不提前开启 K08。

### DEV-20260928-011 — K07 补验：稿件顺序变化使依赖旧前文的草稿候选失效

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K07 §6 点名章节重排，§5.3 要求检查重排后的派生依赖。`tests/test_chapter_sequence.py` 已证明重排会改变当前打包的前文章节，但没有直接证明既有草稿候选会随其输入材料变化而 stale。
- 改动范围：仅新增 `tests/test_narrative_director.py::test_draft_candidate_stales_when_manuscript_chapter_order_changes`。先为第二章打包包含第一章的上下文并暂存候选，再把第一章移到第二章之后；候选 freshness 变为 `stale/source_context_changed`，apply 被拒且第二章正文未变。现有实现已满足此不变量，聚焦测试首次运行即绿，没有编造 RED 或修改运行时代码。判据只约束“实际打包上下文变化后必须失效”，不替 OPEN-018 决定用稿件命名顺序还是故事位置顺序。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_narrative_director.py::test_draft_candidate_stales_when_manuscript_chapter_order_changes`：**1 passed**；vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_story_rag_invalidation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_delivery.py tests/test_job_late_result.py tests/test_context_prep_service.py tests/test_narrative_director.py tests/test_story_api.py tests/test_review_api.py tests/test_chapter_sequence.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_draft_apply_race.py tests/test_document_workspace.py tests/test_agent_memory.py`：**342 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python scripts/docs_anchor_check.py`：**2782 个锚点，OK 1921、无从判断 769、上游未 vendored 40、上游多处同名 52；越界/缺陷 0，退出码 0**。无从判断不计为通过。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：没有改顺序选择契约；OPEN-018 仍待作者决定。未跑 K10 全量套件、mutation battery 或真实 Provider canary。
- 退出条件逐项结论：已暂存候选依赖的前文章节因重排退出上下文时，候选明确 stale 且不可应用；这是 K07 的一个判据补格，不代表阶段验收。K01→K10 顺序仍须保持，K07 阶段最终退出审查未完成。
- 提交或未提交状态：未暂存、未提交、未推送。
- 下一步：依序继续 K01 的版本语义 / PATCH 契约收口；取得 OPEN-001(b) 决定后再向后推进，待到 K07 时处理 OPEN-018 / OPEN-034 与阶段退出复核。

### DEV-20260928-012 — K07 补验：草稿应用与并发故事写入串行化

- 实施者：Codex；日期：2026-09-28（macOS）。
- 依据：K07 §5.3 要求派生候选只应用于其仍依赖的故事上下文，§6 要求覆盖迟到/竞态结果。DEV-20260928-003 覆盖候选终态 CAS，但尚未直接证明关系或其他故事材料不会在 freshness 复核与章节写入之间穿插提交。
- 改动范围：新增 `tests/test_narrative_director.py::test_draft_apply_serializes_story_context_writers_with_chapter_write`。测试在 pre-write freshness 回调内暂停候选应用，让第二个 SQLite 连接以 `timeout=0` 更新关系；锁被拒后继续应用候选，再验证该关系更新能在章节/候选原子提交后成功。此前 `test_a_story_context_change_before_the_draft_write_rejects_the_candidate` 另测在进入写事务前已提交的上下文变化，会使候选 stale 且章节正文不变。生产实现（本轮之前完成）使用 `BEGIN IMMEDIATE` 包住上下文复核、章节写入/revision 与候选 applied 状态更新；失败时回滚数据库和仍由本次写入持有的 Markdown 字节。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_narrative_director.py::test_draft_apply_serializes_story_context_writers_with_chapter_write`：**1 passed**；vaultguard clean。
  - K07 交叉矩阵：沿用 DEV-20260928-011 的 21 个文件命令并包含新增并发判据：**345 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python -m py_compile backend/story_state.py backend/story_documents.py backend/story_narrative.py tests/test_narrative_director.py`：通过。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：并发判据验证 SQLite 同库写者会被 `BEGIN IMMEDIATE` 串行化；不代表外部编辑器直接改 Markdown 文件与 SQLite 事务具备跨资源原子性。未跑 K10 全量套件、mutation battery 或真实 Provider canary。OPEN-018 / OPEN-034 与 K07 §5.3/§6 最终退出复核仍未闭合；K01→K10 顺序不能跳过。
- 退出条件逐项结论：候选 fresh check、章节 revision 与候选 applied 终态现在在同一 SQLite 写事务内；直接并发写入被锁串行化，窗口之前已提交的上下文变化被 stale 判据拦截。该补验关闭一个 K07 竞态判据，不代表 K07 阶段验收通过。
- 提交或未提交状态：未暂存、未提交、未推送；保留接手时已有工作区修改。
- 下一步：按计划回到 K01 `OPEN-001(b)` 版本 / PATCH 契约；K07 的阶段关闭仍待 OPEN-018、OPEN-034 处置及完整退出复核。

### DEV-20260928-013 — K01 状态同步：契约盘点把唯一剩余空白标清

- 实施者：Codex；日期：2026-09-28。
- 依据：K01 退出条件要求没有关键契约空白。`docs/implementation/k01-contract-inventory.md` 的开头仍写 §8 尚差三条，虽然 DEV-20260927-012 已闭合恢复边界与用途标注、DEV-20260928-008 已复测上下文基线并把 OPEN-001 收窄为只剩(b)。
- 改动范围：只在 K01 盘点文档加入带日期的状态更正，保留 2026-09-26 的历史分析原文；没有修改产品代码、作者决策或基线数值。
- 验证命令 / 环境 / 结果：
  - `.venv/bin/python scripts/docs_anchor_check.py`：**2784 项，OK 1923、无从判断 769、上游未 vendored 40、上游多处同名 52；越界/缺陷 0，退出码 0**。无从判断不计为通过。
  - `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/docs_anchor_check.py docs/implementation/k01-contract-inventory.md`：退出码 1；162 项中 OK 24、无从判断 112、行号已漂移 26。漂移来自盘点文档保留的 2026-09-26 历史行号；文档头部已登记该档不在默认语料内且这些引用按旧工作树理解。本次新增状态注记使用 `path#DEV` 引用，没有引入新的越界或缺失锚点。无从判断不计为通过。
  - `git diff --check`：通过。
- 未做 / 风险 / 阻塞：OPEN-001(b) 的 `revision_id` 与来源戳语义、是否把服务端版本策略扩展到 PATCH，仍须作者决定；本条只是使 K01 状态入口不再误报三项未决。未运行产品测试，因为本条为文档状态同步。
- 退出条件逐项结论：截至本记录，K01 §8-1 与 §8-3 已有决策和判据；唯一剩余关键契约空白为 §8-2 / OPEN-001(b)，故 K01 仍未验收完成。
- 提交或未提交状态：未暂存、未提交、未推送。
- 下一步：等待 OPEN-001(b) 作者决定后闭合 K01 契约，再按顺序进入 K02；不据此重开 K07 或绕过 K01→K10 顺序。

### DEV-20260928-014 — OPEN-001(b) 授权裁定：记录版本与来源分离，PATCH 强制 CAS

- 授权：作者在本轮列明两个待决问题并明确说“你来裁定”；以下是 Codex 在该授权内作出的决定，不声称作者逐字指定了实现细节。
- 记录版本：知识记录的 `revision_id` 只承担服务端并发版本令牌，不再承载 `document:<id>` 等来源。采用服务端生成、不可由调用方指定、不可复用的不透明字符串；客户端只能比较相等，不解释大小或推算下一版。entities 补齐相同契约，facts / threads / relationships 统一执行。已有章节修订 ID 的历史引用含义不改变。
- 来源：独立 `source_stamp` 保留来源戳，现有结构化来源引用继续保留。增量迁移将旧知识记录 `revision_id` 原值逐字保存为 `source_stamp`，包括 `initial` 和自定义值，不猜测其含义、不丢弃；为该行另发新版本。迁移须幂等，重复打开不换版本、不改 ID 或引用，备份/恢复/历史快照与 DTO 同步覆盖新字段。
- 写契约：POST 由服务端发版本，拒绝客户端指定新 `revision_id`；来源输入使用独立字段。PATCH 必须提交读到的 `expected_revision_id`；缺失返回 400 / `expected_revision_required`，过期返回 409 / `revision_conflict`，两者均无写入副作用。成功写入原子地产生新令牌并在响应中返回；空 PATCH 拒绝，非空成功 PATCH 即换令牌。读取与旧数据保留兼容，不保留无版本 PATCH 的裸写兼容。
- 全部调用路径：HTTP、工具、Markdown 同步、后台服务均在写入事务内以 `project_id + id + expected_revision_id` 做条件更新并检查影响行数。内部服务可持有刚读到的版本；冲突后只能重新读取、重算可安全重放的同步操作，不能替作者盲重试覆盖。现有 `updated_at` 守卫在新版本链路验证完成前保留，时间戳不再作为最终版本权威。
- 恢复语义：将旧快照应用回现有项目也属于新写入，必须发新令牌，不复用历史令牌导致旧客户端重新获得写权限；恢复到新项目沿用既定项目隔离边界。来源历史原样保留。
- K02 验证要求：先 RED，再最小实现；覆盖旧库无损/重复迁移、POST 服务端发版、PATCH 缺版/旧版拒绝与原子竞态、每次成功换版、跨项目访问、同步冲突、备份恢复及历史回退不复用版本。同步更新前端和工具调用方，不能只改存储层宣称契约完成。
- 本轮范围：仅记录决策并同步当前状态入口；未修改运行时代码，未运行产品测试、全量套件或真实 Provider canary。既有 K07 的 345 passed / vaultguard clean 仍仅是 DEV-20260928-012 的历史证据。
- 验证：本轮涉及的三份文档 `git diff --check` 通过。
- 退出与接续：OPEN-001(b) 的等待决策阻塞解除；不等同于实现完成或 K01/K07 自动验收。先复核 K01 全部退出条件，再按 K02→K10 一阶段一阶段继续。本轮不扩展裁定 OPEN-018 / OPEN-034，也不将目标标记完成。

### DEV-20260928-015 — K01 退出复核通过；转入 K02 实施

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K 计划 §6 K01 的退出条款；作者已授权裁定版本契约（DEV-20260928-014）；F01–F07 交付证据与 K01 合成基线。
- 复核结论：① C01–C10 与功能分层见 K 计划 §2–3、盘点 §1；② 后端与 StoryPanel 调用、模型输入入口见盘点 §2–4；③ 字段/ID 映射、公开 HTTP DTO、schema_meta/内联迁移和 Markdown 权威数据规则见盘点 §5–7；④ 合成夹具、选择读数及 2026-09-28 固定负载门槛见盘点 §10 与 DEV-20260928-008；⑤ F 前置证据见 [F 专项进度](implementation/v0.6.0-frontend-workspace-progress.md)。
- 决策空白复核：恢复承诺边界（DEV-20260926-016）、作者调查与 POV 用途标注（DEV-20260927-012）、记录版本与来源拆分及 PATCH CAS（DEV-20260928-014）均已有明确契约。稳定 `record_ref` 身份映射、旧 `kind=thread/fact` 保留且不按名字合并已有明确规则；作者处理意见要求名字不承担身份唯一性。实现歧义回落的需核对行为列入 K02，不阻挡 K01 的契约交付。
- 文档改动：盘点新增四类知识记录的公共响应字段、列表包装及写路由现状；更新盘点与计划索引的 K01/K02 当前状态，并更正 OPEN-003 状态列。未修改运行时代码或测试。
- 验证：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_story_api.py`：**36 passed**；1 条 Starlette/AnyIO deprecation warning；vaultguard clean。
  - `.venv/bin/python scripts/docs_anchor_check.py`：2784 anchors；OK 1923、无从判断 769、上游未 vendored 40、上游多处同名 52；无从判断不计为通过。
  - `git diff --check`：待本文记录与索引更新后执行。
- 未做 / 风险 / 阻塞：未运行全量套件（按计划留给 K10），未启动服务或触碰真实 vault；未运行真实 Provider canary。K01 通过只表示盘点、契约与基线退出，不表示 K02 版本链路已经实现。
- 退出条件逐项结论：K01 五项材料均有对应证据，关键契约空白已闭合，**K01 退出复核通过**。K02 仍需先 RED 再实现和验证。
- 提交状态：未暂存、未提交、未推送；接手时既有工作区修改全部保留。
- 下一步：在 `tests/test_story_knowledge_cas.py`、`tests/test_story_api.py` 及迁移/恢复相关测试中先补服务端令牌与来源戳分离判据，先确认 RED，再动存储和调用链。

### DEV-20260928-016 — K02 退出复核通过；按顺序转入 K03

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K 计划 §6 K02 退出条件；DEV-20260928-014 服务端版本与来源戳契约；项目工作流要求功能修改先 RED 后 GREEN。
- 修改范围：完成知识记录版本与来源拆分、旧库增量迁移、稳定身份映射与歧义拒绝；HTTP/API、工具、Markdown 同步、备份/恢复/历史及前端写入调用链使用服务端版本和 CAS。新增 `tests/test_story_revision_contract.py`，并将旧测试调用改为提供当前预期版本；保留同名实体，不按名字合并。K02 未修改前端界面。
- RED / GREEN：
  - 新版本契约判据首轮按预期 RED（10 项失败），覆盖服务端发版、来源戳分离、强制 CAS、成功换版和迁移。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_revision_contract.py tests/test_story_state.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_story_navigation.py tests/test_story_history_gates.py tests/test_base_contract.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_backend_bootstrap.py tests/test_story_relationship_phases.py tests/test_story_events_and_threads.py tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/test_story_visibility_grants.py tests/test_agent_memory_scope.py tests/test_agent_capability_integration.py tests/test_agent_authorization.py tests/test_agent_durability.py tests/agent_runtime/test_extensions_and_flows.py --tb=short`：**351 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python scripts/k02_old_vault_migration_proof.py --old-tree <HOME>/.codex/worktrees/k02-old-vault-proof/StoryIDE`：退出码 0，R1–R8 全部通过；在 0.3.0 旧代码产出的数据库上验证迁移、数据/引用保留、幂等重开与旧历史读取。
  - `npm --prefix frontend run typecheck`：通过；`npm --prefix frontend run test -- src/services/story.test.ts src/state/story.test.ts src/features/story/StoryPanel.test.tsx`：3 个文件、**45 passed**；`npm --prefix frontend run build`：成功，Vite 报告大 chunk 警告。
  - `npm --prefix frontend test`：**620 passed、1 failed**。失败在未改动的 `frontend/src/App.test.tsx` 日期本地化断言，预期正则未接受本机格式 `08/19, 07:35 AM`；登记为 K10 全量回归复核项，不属于 K02 版本链路。
  - `.venv/bin/python -m py_compile backend/*.py`：通过；本记录写入后运行 `git diff --check`。
- 未做 / 风险 / 阻塞：未跑完整 Python 套件、K10 全量门禁、mutation battery、真实服务/真实 vault 或 Provider canary；canary 仍按授权边界未运行。旧库证明使用隔离的 managed worktree 与临时 vault。前端全量的日期断言需在 K10 复核。
- 退出条件逐项结论：旧库升级、重复迁移与旧值/引用保留由 R1–R8 和版本契约测试覆盖；服务端版本与来源戳分离、缺失/过期版本拒绝、成功写入换版、历史恢复换发版本、备份恢复与项目隔离由后端组覆盖；前端版本传递类型检查、定向测试和构建通过。**K02 退出复核通过**。
- 提交状态：未暂存、未提交、未推送；保留既有工作区修改。
- 下一步：严格进入 K03，先对照其退出条件盘点关系阶段、事件、故事位置/线节点和线程更新契约；未验收前不进入 K04。

### DEV-20260928-017 — K03 补齐线程作者更新契约；等待事件候选处置后做退出复核

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K 计划 §6 K03 的线程更新 CAS、授权、提交记录及指定故事位置查询退出条件；DEV-20260927-023 明确记录“事件与故事线节点要不要进入模型候选”须由作者裁定。
- 修改范围：新增 `PATCH /api/story/threads/{thread_id}`，仅在显式 `confirm=true`、携带当前 `expected_revision_id` 和非空 Story Commit `message` 时更新；可选 `expected_updated_at` 作为附加守卫。CAS 更新和快照提交在一个 `BEGIN IMMEDIATE` 事务中完成，缺版本、旧版本、跨项目 ID 或 Story Commit 失败均不留下部分更新。Agent 的线程变更仍经待审 proposal；测试确认 author accept 前正典不变，接受后写入 Story Commit。前端 typed client 会传版本并解析提交回执；面板说明改成当前只支持查看和登记，没有提前增加 K08 编辑界面。
- RED / GREEN：
  - 新 PATCH 判据首轮返回 **405 Method Not Allowed**（HTTP 更新路由缺失）；实现后验证作者确认、缺失/伪造/过期版本、跨项目访问、成功旋转版本、提交快照、提交失败回滚。
  - HTTP 集成判据直测关系的旧 current 投影、不同故事位置的历史阶段、未知位置、事件跨故事线复用、埋设/推进/兑现三档，以及 planned 事件在 `only_occurred` 查询中被 deferred。
  - Agent `thread_update` proposal 保持 pending 且无正典副作用；显式接受后才落库并产生 Story Commit。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_story_api.py tests/test_story_relationship_phases.py tests/test_story_events_and_threads.py tests/test_story_navigation.py tests/test_story_history_gates.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_review_api.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_project_entry.py --tb=short`：**170 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `npm --prefix frontend run test -- src/services/story.test.ts src/state/story.test.ts src/features/story/StoryPanel.test.tsx`：3 个文件、**46 passed**。
  - `npm --prefix frontend run typecheck`：通过；`npm --prefix frontend run build`：成功，Vite 提示 JS chunk 大于 500 kB。
  - `.venv/bin/python -m py_compile backend/*.py`、`git diff --check`：通过。
  - `.venv/bin/python scripts/docs_anchor_check.py`：**2784 anchors，OK 1923、无从判断 769、上游未 vendored 40、上游多处同名 52、缺陷 0，退出码 0**。无从判断不计为通过。
- 未做 / 风险 / 阻塞：事件与故事线节点仍未进入 `build_context`；是否加入候选及同时接入范围判定会改变模型输入，现有记录把它列为作者决定。本轮没有改发现集合或模型输入。未跑 Python/前端全量套件、浏览器门、mutation battery、真实服务或真实 vault；真实 Provider canary 未运行。DEV-016 已记录一条前端全量日期断言失败，留给 K10 复核。
- 退出条件逐项结论：K03 的关系阶段/旧关系迁移/位置关系、事件与节点、旧 current 读法与历史查询、故事位置排序和因果分离、备份/Story Commit 恢复均有既有判据；本轮补齐 HTTP 阶段/线索查询及线程 PATCH CAS、授权和提交快照证据。**K03 暂不盖阶段通过章**：先等作者决定事件与线索节点是否进入模型候选，再按该处置执行并完成退出复核。
- 提交状态：未暂存、未提交、未推送；保留接手时已有工作区改动。
- 下一步：收到事件候选处置后，只沿该决定继续 K03 的必要工作；其余阶段保持 K01→K10 顺序。

### DEV-20260928-018 — 按作者决定纳入事件与线索节点候选，K03 退出复核通过

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K 计划 §6 K03 的事件、故事位置、线索节点与范围要求；作者本轮明确决定“纳入并做范围过滤”，闭合 DEV-20260927-023 / DEV-20260928-017 留下的处置。
- 修改范围：`backend/context_builder.py#_story_sources` 将项目事件与故事线节点纳入唯一发现通道；事件文本显式标“已发生”或“计划中，尚未发生”。节点只暴露自身阶段、时点与备注，不复制父线程标题或所连事件正文，避免一个可见节点绕过父记录或关联事件的范围闸。`backend/context_prep.py#_from_discovered` 为两类来源附上稳定记录身份，使它们由唯一 `record_scope` / `_apply_scope` 处理认知、披露与证据；固定来源解析也支持 event / thread_node，固定来源仍先过同一道闸。上下文策略版本升为 `k05.2`，让准备产物与指纹反映候选集合策略变化。
- RED / GREEN：将历史“候选缺席”判据改为正向候选与范围判据。首次运行在作者档 `event:<id>` 不存在处按预期失败；实现后作者档可读，POV 档只送入允许的事件/节点，未披露事件、人物明确不知的节点、未来披露的计划和父线程被范围标记排除。固定来源优先级仍为 `-1`，但不会越过范围过滤。实际 Agent 工具网关回包的判据确认模型侧不含隐藏正文、标题、ID；作者侧 `scope_audit.omitted_scope` 保留被挡记录身份。另验证节点不会夹带被挡事件标题或其父线程标题。
- 验证命令 / 环境 / 结果：
  - 首轮 RED：`.venv/bin/python -m pytest -q tests/test_story_relationship_phases.py::test_events_and_thread_nodes_are_context_candidates_with_shared_scope_filter --tb=short`：失败于作者档没有 `event:<id>`，证明缺口是候选发现，而不是范围闸拒绝。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_story_api.py tests/test_story_relationship_phases.py tests/test_story_events_and_threads.py tests/test_story_navigation.py tests/test_story_history_gates.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_review_api.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_project_entry.py tests/test_context_prep_service.py tests/test_agent_context_scope.py tests/test_story_cognition_scope.py tests/test_story_cognition_api.py tests/test_story_phases_api.py --tb=short`：**222 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python -m py_compile backend/context_builder.py backend/context_prep.py`、`git diff --check`：通过。
- 未做 / 风险 / 阻塞：未运行全量 Python/前端门、浏览器门、mutation battery、真实服务或真实 vault；真实 Provider canary 未运行。K10 全量回归仍需复验已有的全前端日期格式断言。新加入事件与节点共享现有候选预算与范围审计，后续 K05/K06 仍按计划复核四类任务的选择与所有工具路径。
- 退出条件逐项结论：指定故事位置的关系阶段与未知状态、旧关系身份迁移、事件与节点的多线复用/三阶段追踪/计划状态、先后与因果分离、current 投影与历史查询、备份/提交恢复、线程作者 PATCH CAS/确认/提交，均有既有判据；新增正向候选、统一范围过滤、固定来源同闸与实际 Agent 网关审计判据通过。**K03 退出复核通过**。
- 提交状态：未暂存、未提交、未推送；接手时已有工作区改动与本轮改动均保留。
- 下一步：严格进入 K04（人物认知、披露与证据生命周期），先逐条审其计划退出条件；K05 及之后不得提前验收。

### DEV-20260928-019 — 复核 K03 全入口清单边界，补 K04 POV 图谱投影并通过退出审查

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K 计划 §6 K03/K04；作者决定将事件与线索节点纳入模型上下文并做范围过滤；K04 明列 API、工具与图谱 DTO 必须共用用途受限的时间/证据/不确定信息，不能只在客户端过滤。
- 修改范围：`StoryStateStore#story_graph_for_scope` 汇总既有图谱记录并统一调用 `filter_records_for_scope`。新增 `GET /api/story/graph` POV 参数 `viewer_entity_id` / `at_position_id` / `reader_position_id`；可见节点/边附上判定，隐藏行只回安全身份与理由，不回标签、正文、端点；复合结构边仅在两个端点都可见时返回。`backend/agent_tool_story_reads.py#_get_story_graph` 改用同一 store projection，并保留 200 节点 / 400 边上限；不带 POV 参数的作者图谱读法保持原形。K03 工具清单复核发现事件标题只在处理器的作者侧 omitted manifest 中出现，excerpt 为空；真实 Agent 网关会移除隐藏标题、正文与 ID，因此将两种表面分别量测，不把作者审计字段记成模型泄漏。`test_canon_extensions.py` 移除已被 K02 契约禁止的调用方 `revision_id` 输入。
- RED / GREEN：新增 POV 图谱 HTTP 判据，先红于边 DTO 缺少 `scope` verdict；实现后同一条路径验证事实认知、发生位置、读者披露位置、证据状态与未知关系的无正文排除。K03 事件/节点网关判据确认模型面不含隐藏标题、正文或身份，作者侧审计保留被挡记录 ID。
- 验证命令 / 环境 / 结果：
  - RED：`.venv/bin/python -m pytest -q tests/test_story_cognition_api.py::test_graph_projection_filters_pov_edges_and_carries_the_scope_verdict --tb=short`：按预期因 edge 没有 `scope` 字段失败。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_story_api.py tests/test_story_cognition_scope.py tests/test_story_cognition_api.py tests/test_story_visibility_grants.py tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/test_story_relationship_phases.py tests/test_story_events_and_threads.py tests/test_story_navigation.py tests/test_story_history_gates.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_review_api.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_project_entry.py tests/test_context_prep_service.py tests/test_story_phases_api.py tests/test_canon_extensions.py --tb=short`：**308 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python -m py_compile backend/story_state.py backend/main.py backend/agent_tools.py`、`git diff --check`：通过。
- 未做 / 风险 / 阻塞：未运行全量 Python、前端 typecheck/test/build、浏览器门、mutation battery、真实服务或真实 vault；真实 Provider canary 未运行。K06 的 OPEN-020 全入口清单与 K08 作者界面入口继续留在各自阶段，不由这次 K04 通过代替；K05/K06 仍需按计划验收任务预算和所有追加入口。
- 退出条件逐项结论：正典与角色信念独立、真相/误解可并存、缺认知显式 `unknown`/coverage gap、认知时段左闭右开、故事发生和读者披露两轴分离、证据修订变化降级、HTTP 与 store 单一判定、实际 POV Agent 上下文与图谱 DTO 在服务端同闸并携带完整安全判定均有当前判据。**K03 退出复核由工具清单与真实网关补验；K04 退出复核通过。**
- 提交或未提交状态：未暂存、未提交、未推送；工作区既有改动和本轮修改均保留。
- 下一步：严格进入 K05（任务上下文选择与打包），先对照四类任务预算、相关性/时点与完整 manifest 逐条验收；K06 全入口不提前盖章。

### DEV-20260928-020 — K05 任务上下文选择与打包退出复核

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K 计划 §5.2、§6 K05 与 §7 确定性夹具；K03 已按作者决定把事件和线索节点加入候选集合，故本次按当前候选入口重新核对预算与范围，而非只接受旧夹具结果。
- 复核范围：逐项检查五条退出条件：长章末尾必需材料进入续写上下文；无关材料增加不挤掉必需来源；预算不足有明确缺口/部分覆盖状态；续写、改写、检查、规划各自使用任务选择配额；manifest 描述实际交给模型的上下文块与字节。额外核对事件和线索节点与其他候选共用预算、范围过滤和作者侧审计。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_context_prep_service.py tests/test_context_prep_fixture.py tests/test_agent_context_budget.py tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/test_story_cognition_scope.py tests/test_story_cognition_api.py --tb=short`：**142 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
- 未做 / 风险 / 阻塞：本阶段为验收复核，没有新增运行时代码；未运行全量 Python、前端 typecheck/test/build、浏览器门、mutation battery、真实服务或真实 vault。真实 Provider canary 未运行；K05 计划明确不依赖在线模型，实际 Provider 写作质量仍属 K10 交付评估的独立项。
- 退出条件逐项结论：上述五条当前入口判据全部通过；事件/线索候选加入后仍共用预算与范围过滤。**K05 退出复核通过**。这不替代 K06 全工具读取路径清单、追加工具预算与端到端实际输入对账。
- 提交或未提交状态：未暂存、未提交、未推送；接手时已有工作区改动与本轮改动均保留。
- 下一步：严格进入 K06，先按全量工具注册表复核读取路径及 OPEN 项的当前状态，再决定每格应补判据、收口实现或记为明确排除；K07 尚未验收，K01→K10 目标仍未完成。


### DEV-20260928-021 — K06 全入口、直查同态与 Agent/runtime 退出复核

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K 计划 §6 K06；DEC-003/004/005 的当前投影与自由文本边界；此前 Qwen 片 1–41 的运行时、范围与历史证据。本条按 K01→K10 顺序仅验收 K06，不提前验收 K07。
- 修改范围：`backend/agent_runtime/tools.py` 在宿主网关出口统一 POV 单条直查的 blocked/missing 状态；`backend/agent_tool_scope_filters.py#scope_lookup_unavailable_for_model` 集中判定适用工具及稳定 not-found 文案。模型侧两种情况均得到 `available=false` 与通用 `requested material unavailable`，详情状态相同；被挡记录的逐条身份仍仅由 `scope_audit` 交作者侧。覆盖 `read_chapter`、语义分析、实体/事实/关系/线程 getter、语义引用和叙事运行详情。原始处理器与作者档读法不变。
- 同轮 K06 补缺证据：递归目录不再列出 POV 未披露章节路径；POV Story Commit 列表不再回放未经范围判定的自由文本 `message`；允许的关系行上的无判据 `notes` 在实际模型网关出口被清空，并由作者审计保留路径、记录身份与字符量。工具清单的 `_invoke` 现在按实际模型投影测量，而不是将处理器的作者侧原始结果冒充模型回包。
- RED / GREEN：`tests/test_agent_tool_scope.py#test_direct_scope_getters_do_not_distinguish_blocked_records_from_missing_records` 首次在缺失章节处红：被挡查询回 JSON + `kind=ok`，不存在查询抛 `chapter not found`。增加同态投影后，8 类直查均逐项比较模型内容与 details，并验证被挡身份只在作者审计中；回归通过。递归路径、commit message 与允许关系备注判据均对实际网关回包量测；K06 清单反向门同时覆盖所有注册读工具。
- 当前清单分区：注册表 44 个模型可见读工具全部已分类：40 GATED，3 `NO_BLOCKED_MATERIAL_MEASURED`，1 `CONTROL_FLOW`；`IDENTITY_LABEL_OPEN`、`TEXT_LEAK_OPEN` 与 `INCONCLUSIVE` 均为空。清单覆盖门 `test_every_read_tool_is_bucketed` 与反懒门 `test_inconclusive_cells_are_really_unreachable` 随清单套件通过。
- 验证命令 / 环境 / 结果（macOS，项目 Python 3.12）：
  - `.venv/bin/python -m pytest -q tests/test_agent_tool_scope.py::test_direct_scope_getters_do_not_distinguish_blocked_records_from_missing_records --tb=short`：先 RED（1 failed），后 GREEN（1 passed）。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/test_agent_context_scope.py tests/test_agent_context_budget.py tests/test_agent_memory_scope.py tests/test_agent_memory.py tests/test_agent_stub_provider.py tests/test_story_history_gates.py --tb=short`：**153 passed**；vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_agent_rebuild.py tests/test_agent_context_budget.py tests/test_context_prep_service.py tests/test_context_prep_fixture.py tests/test_agent_history_scope.py --tb=short`：**354 passed**；vaultguard clean。桩 Provider 实际请求与 manifest 对账、工具历史范围及上下文选择/预算均包含在内。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_durability.py tests/test_agent_release_hardening.py tests/test_agent_stream_recovery.py tests/test_agent_session_metadata.py tests/test_agent_interaction_expiry.py tests/test_agent_authorization.py --tb=short`：**90 passed**；vaultguard clean。覆盖恢复/审批、request_id、单流和终态协议。
  - `.venv/bin/python -m py_compile backend/agent_tools.py backend/agent_runtime/tools.py tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py`、`git diff --check`：通过。
  - `.venv/bin/python scripts/docs_anchor_check.py`：**2,790 anchors，OK 1,929、无从判断 769、上游未 vendored 40、上游多处同名 52；exit 0 / 缺陷 0**。无从判断仍按档案状态披露，不记作通过。
- 未做 / 风险 / 阻塞：OPEN-014 的三类无记录身份自由文本（笔记散文、模型自述历史、无引用记忆）仍按其自身边界如实登记；本结论仅覆盖 K06 明列的有范围身份工具路径及旧工具历史，不宣称消灭所有 POV 自由文本风险。未跑全量 Python、前端/浏览器门、mutation battery、真实 vault 或真实 Provider canary；canary 仍未获授权。
- 退出条件逐项结论：① Stub Provider 收到的 POV 输入与实际 manifest 相符；② 禁止材料不能经 `search` / `read_file` / `read_chapter` 或旧工具历史回到当前 POV 输入；全部 44 个追加/现有读面已按行为分类且无未证格。K06 退出复核通过，严格进入 K07；K07 与 K08–K10 尚未验收。
- 提交或未提交状态：未暂存、未提交、未推送；接手前用户/Qwen 的在制改动保持原样。
- 下一步：进入 K07，逐项复核正文/外部编辑、章节重排、关系/认知变化、历史与备份恢复，以及取消/迟到结果；再对定向失效、按需重建、恢复闭环和 K02–K06 兼容适配补充红绿证据。

### DEV-20260928-022 — K07 关闭重试血缘竞态并通过阶段退出复核

- 日期 / 实施者：2026-09-28 / Codex。
- 依据 / 决策 ID：K 计划 §5.3 / §6 K07；OPEN-034 的三种实现处置。接手 K01–K10 的授权覆盖本轮常规、可逆实现；本次选最小处置③，明确记作实现侧决定，不称为作者裁定。
- 改动范围与原因：`backend/story_jobs.py#DurableJobService.retry` 现在在 `BEGIN IMMEDIATE` 事务内完成源状态检查、父子关系读取、retry 插入和 `retry_created` 事件写入，消除此前状态检查与 enqueue 分属两笔事务的空窗。复用 `story_job_events` 记录父子 job ID，遍历整条后代链计算最大 attempt + 1；存在 queued/running 后代时拒绝第二个新请求，相同幂等键重放原任务；存在 `outcome_unknown` 后代时要求人工复核。`enqueue` 抽出同连接插入器供 retry 原子复用，不增加表或列，也不按 input fingerprint 猜测血缘。测试覆盖同键重放、不同键重复、8 线程同时重试、失败后的 attempt 继续递增；ZIP 与 Story Commit 往返都验证 lineage 留存，并钉住未知后代阻断。
- RED / GREEN：`tests/test_job_late_result.py#test_retries_of_one_failed_job_are_serialized_and_follow_attempt_lineage` 在实现前 RED：同一 failed 行带第二个新幂等键再次 retry，旧实现没有抛 `retry_already_in_progress`，产生了第二个 attempt 2。实现后，lineage、线程竞争、retry 绑定/拒绝和备份/Story Commit 恢复判据均通过。
- 验证命令 / 环境 / 结果（macOS，项目 Python 3.12）：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_job_late_result.py`：**13 passed**；vaultguard clean。
  - ZIP 与 Story Commit 血缘恢复专项：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_snapshot_extensions.py::test_story_checkpoints_capture_review_and_job_workflow_state tests/test_backup_restore_gates.py::test_retry_lineage_survives_zip_restore_and_unknown_child_blocks_parent_retry tests/test_job_late_result.py::test_retries_of_one_failed_job_are_serialized_and_follow_attempt_lineage tests/test_job_late_result.py::test_concurrent_retries_of_one_failed_job_create_only_one_active_child --tb=short`：**4 passed**；vaultguard clean。
  - K07 最终交叉矩阵（21 个相关文件，含修订/外部编辑、未改材料隔离重算、关系/认知、章节顺序、Story Commit、ZIP、候选新鲜度、迟到/取消和 job lineage）：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_backup_restore_gates.py tests/test_review_backup.py tests/test_story_rag_invalidation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_delivery.py tests/test_job_late_result.py tests/test_context_prep_service.py tests/test_narrative_director.py tests/test_story_api.py tests/test_review_api.py tests/test_chapter_sequence.py tests/test_story_snapshot_extensions.py tests/test_story_knowledge_cas.py tests/test_story_knowledge.py tests/test_draft_apply_race.py tests/test_document_workspace.py tests/test_agent_memory.py`：**352 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `.venv/bin/python -m py_compile backend/story_jobs.py tests/test_job_late_result.py tests/test_backup_restore_gates.py tests/test_story_snapshot_extensions.py`、`git diff --check`：通过。
  - `.venv/bin/python scripts/docs_anchor_check.py`：**2,795 anchors，OK 1,934、无从判断 769、上游未 vendored 40、上游多处同名 52；exit 0 / 缺陷 0**。无从判断仍不记为通过。
- 未做 / 风险 / 阻塞：未跑 K10 全量 Python/前端/浏览器门、mutation battery 或真实 Provider canary；canary 未获授权。线程层做了 8 路真实 SQLite 竞争，本片没有另起多进程重试竞争判据；SQLite 即时写事务负责跨进程串行化。升级前已生成、但没有 `retry_created` 事件的旧 sibling retry 行保留原样，无法安全推断其血缘，因此本次不伪造或回写旧 attempt；新重试从当前任务链按已记录事件递增。OPEN-018 不影响 K07 退出，但 K08 要显示“前文/本次参考资料”的顺序时必须先明确稿件顺序与故事位置轴的口径。
- 退出条件逐项结论：相关材料变动后派生缓存/候选不误命中；未改材料不全库重算；Story Commit 与 ZIP 恢复后的稳定身份、关系和 job lineage 可读，恢复任务保持 `outcome_unknown` 并阻止祖先盲目重复；取消、迟到、缓存重建中断和 retry 竞态都有可诊断状态与当前回归证据。**K07 退出复核通过。**
- 提交或未提交状态：未暂存、未提交、未推送；接手时已有工作区改动全部保留。
- 下一步：K08 开工前处理 OPEN-018 的作者顺序口径；不跨过该 UI 契约问题开始依赖顺序的界面实现。随后继续 K08→K09→K10。

### DEV-20260928-023 — K08 故事资料导航、详情与故事线预备片
日期 / 实施者：2026-09-28 / Codex。
依据 / 决策 ID：K08 默认作者资料入口、实体详情、关系阶段/证据、故事线节点和状态维护；K03“事件与故事线节点纳入候选并按统一范围过滤”已由作者决定并在 DEV-20260928-018 退出复核通过。OPEN-018 仍待作者决定，故本片只展示明确标为“故事内顺序”的位置，不实现“前文/本次参考资料”的顺序解释。
改动范围与原因：工作区入口与区域标题统一为“故事资料”；主导航收敛至人物与地点、关系、故事线；事实、记忆、历史放入“高级资料”，仍保留既有入口。人物/地点清单按稳定 ID 打开详情，按该 ID 读取关系与事实，显示服务端登记的证据和文档来源；关系阶段按需加载，显示状态、计划/发生、证据及故事位置。窄屏切换列表/详情并管理焦点；刷新重读详情。故事线可以作者显式编辑标题、简介与状态；保存必填 Story Commit 说明，发送当前 revision/updated_at 守卫，列表只采纳服务端回应。每条线可按需读取其节点、同项目事件与故事位置，并登记埋设/推进/兑现节点；关联计划事件时让服务端决定节点 occurrence，屏幕明确呈现“计划中，尚未发生”。节点写请求连接中断/服务端 5xx/成功体损坏都显式回报 unknown outcome，给出重读入口，不提示盲目重试。浏览器旧测试同步到新的故事资料主/高级导航，并把过期的事实 revision 断言改为 K02 当前的服务端换版契约。
验证命令 / 环境 / 结果 / 证据：导航、详情与节点服务判据先 RED（旧导航缺少“故事资料分类”tablist；旧面板没有可选择的人物条目；缺少关系阶段/事件/线节点 typed service）。故事线状态编辑先 RED（旧面板没有编辑按钮）；写响应丢失判据先 RED（`fetchStoryEvents`/节点服务不存在）。实现后 `npm --prefix frontend test -- --run src/features/story/StoryPanel.test.tsx src/features/story/MemoryPanel.test.tsx src/features/story/HistoryPanel.test.tsx src/services/story.test.ts src/state/story.test.ts src/shell/ProjectShell.test.tsx`：**6 files / 85 passed**；`npm --prefix frontend run typecheck`、`npm --prefix frontend run build`、`git diff --check`：通过。定向浏览器门 `npm --prefix frontend run test:browser -- browser-tests/accessibility.spec.ts browser-tests/story-face.spec.ts browser-tests/settings-memory.spec.ts browser-tests/approval.spec.ts browser-tests/novel-workflow.spec.ts`：**20 passed**，覆盖 1600/700 像素主/高级分类标签、记忆、事实/历史和完整合成作者工作流。第一次全浏览器门尝试因旧入口名造成多项等待超时，在 5.5 分钟后被本轮主动中断（76 passed、7 failed、1 interrupted、9 did not run）；更正定位和 revision 断言后上述受影响规格全绿，未将中断轮记为全门通过。浏览器服务有 7/7 vendored Markdown/高亮库缺失警告；本组规格不覆盖公开分享/打印预览。
未做 / 风险 / 阻塞：未跑完整前端浏览器门、K10 全量套件或真实浏览器的手工窄屏视觉复查。关系另一端若不在已读取实体列表会显示稳定 ID。故事线节点目前可查看/登记、不可编辑/删除；人物/章节关联、事件独立维护、来源/缺口预览、搜索树、加载更多和 context manifest 仍未完成。OPEN-018 答案尚未到达。此片不改变后端范围判定或存储契约。
退出条件逐项结论：入口收敛、实体详情、关系/事实读取、证据/来源、关系阶段、故事线标题/简介/状态的作者 CAS+Story Commit，以及故事线节点读取/登记均有当前前端与指定浏览器判据；人物/章节关联、完整事件/节点编辑、上下文引用解释、搜索/树/加载更多和真实窄屏人工验收仍未做，**不构成 K08 阶段通过**。
提交或未提交状态：未暂存、未提交、未推送；接手时已有工作区改动继续保留。
下一步：在不受 OPEN-018 影响的范围内补人物/章节关联编辑和事件维护入口；完成后再按 K08 退出条款盘点搜索/树、加载更多、参考资料/缺口及作者可判断的固定/排除联动。OPEN-018 的顺序说明须待其作者决定。

### DEV-20260928-024 — K08 故事线人物与章节稳定 ID 关联

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K08 的人物/章节关联与作者显式故事线维护条款；DEV-20260928-023 的 K08 预备片。此片不解释 OPEN-018 的“前文/参考资料”顺序轴，也不改服务端存储契约。
- 改动范围：故事线编辑器按稳定 ID 搜索并维护人物/地点和章节关联。人物搜索通过后端接受的 `active`、`archived`、`stale` 状态分批请求、按 ID 合并；已关联但当前搜索不可见的身份仍留在所选项中。章节候选显式显示标题、状态和源路径，加载失败不会伪装成空列表。保存继续要求 Story Commit 说明并带当前 `revision_id`、`updated_at` 守卫；请求成功只采纳服务端返回的关联行和 commit ID。store 类型现在声明并传递两组 ID，消除了先前 UI 对类型契约的越界调用。
- RED / GREEN：新增的实体状态选项判据先红，量到前端仍提供后端不接受的 `inactive`；同步为服务端枚举后转绿。state 层关联转交判据覆盖稳定 ID、当前 revision/update 时间和服务端回写；typecheck 曾因 `patchThread` state 签名未包含两组 ID 而红，补齐后通过。全量测试暴露新增焦点环使用色板外 `ring-focus`；改为项目已有 `ring-accent` 后 token guard 通过。
- 验证命令 / 环境 / 结果：
  - `npm --prefix frontend test -- --run src/state/story.test.ts src/features/story/StoryPanel.test.tsx src/services/story.test.ts src/design/token-guard.test.ts`：**4 files / 65 passed**。
  - `npm --prefix frontend run typecheck`：通过；`npm --prefix frontend run build`：通过，Vite 仍报告约 1.09 MB 的主 JS chunk 警告。
  - `npm --prefix frontend test -- --run`：**637 passed、1 failed**；唯一失败仍是 `src/App.test.tsx` 的旧本地日期正则（本机输出 `08/19, 01:15 PM`，正则只接受数字日期和 24 小时制）。同一环境差异已在 DEV-20260928-016 记录；本片不改动时间格式代码。其余 51 个测试文件通过。
  - `git diff --check`：开发档案同步前后均通过，后一次结果见 DEV-20260928-025。
  - `.venv/bin/python scripts/docs_anchor_check.py`：结果见 DEV-20260928-025；2795 anchors，OK 1934、无从判断 769、上游未 vendored 40、上游多处同名 52。无从判断不算通过。
- 未做 / 风险 / 阻塞：未加独立故事线关联的浏览器端到端用例；现有前端交互、API 参数和 store 回写有聚焦证据。未运行完整浏览器门、真实窄屏手工视觉检查、Python 全量门或 Provider canary。事件创建/编辑尚未有作者入口；事件节点目前只能读取与登记，节点不可编辑/删除。资料树、加载更多、来源/缺口预览仍未实现。
- 退出条件逐项结论：人物/章节关联使用同项目服务端候选与稳定 ID；已有缺失候选仍保留其身份；保存受 CAS 与显式 Story Commit 保护。此片关闭 K08 的“支持关联人物和章节”一项，**K08 仍未验收通过**。
- 提交状态：未暂存、未提交、未推送；继续保留接手时已有的工作区修改。
- 下一步：在不依赖 OPEN-018 的范围内调查事件直接创建的提交/恢复契约，再补作者事件维护入口；随后继续核对来源/缺口、树/搜索和加载更多退出点。

### DEV-20260928-025 — K08 作者登记可复用事件并原子保存 Story Commit

- 日期 / 实施者：2026-09-28 / Codex。
- 依据：K08 同一对象详情中的事件与线索节点、故事线维护条款；K03 已按 DEV-20260928-018 把事件/线节点纳入模型候选并走统一范围过滤。此片的作者登记只经显式表单触发，不改变“计划事件尚未发生”的语义。
- 改动范围：`POST /api/story/events` 的显式 `confirm=true` 形状要求非空提交说明，在同一 `BEGIN IMMEDIATE` 事务中写事件和 Story Commit 快照；提交失败会回滚事件。未带确认的新旧 API 调用保留事件单独响应以兼容现有读写面。前端增加带 project scope 的 typed `createStoryEvent`，包含确认文案和发生状态；传输中断、5xx 或成功响应缺 commit/事件身份都报告 unknown outcome。故事线节点详情内新增独立事件登记面：可登记标题、简介、计划/已发生和故事位置；事件作为同项目独立记录进入所有故事线的选项，可被多条线复用；登记事件本身不会自动生成线节点。写结果未知时先锁定二次登记，重读同项目事件后再由作者决定。
- RED / GREEN：后端新契约先红于旧路由响应没有 `story_commit`；实现后 commit 快照包含新事件，空提交说明不写事件，注入 commit 写失败时事件与提交一并回滚。服务层用例先红于 `createStoryEvent` 不存在；新增成功响应、project scope / payload 与畸形成功体未知结果判据后转绿。组件用例验证计划事件状态、提交 ID、第二条故事线可选同一事件且不会自动创建节点；unknown outcome 需先重读事件列表。全量前端另暴露一条旧日期断言受机器 locale 影响（本机 `08/19, 01:29 PM`）；只调整测试为比较 `localDateTime()` 结果并排除原始 ISO，没有改变产品显示代码。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_phases_api.py tests/test_story_api.py tests/test_story_events_and_threads.py --tb=short`：**36 passed**；vaultguard clean；1 条 Starlette/AnyIO 弃用警告。
  - `npm --prefix frontend test -- --run src/features/story/StoryPanel.test.tsx src/services/story.test.ts src/state/story.test.ts src/design/token-guard.test.ts`：**4 files / 69 passed**；`npm --prefix frontend run typecheck` 与 `npm --prefix frontend run build`：通过，Vite 报告约 1.09 MB 的主 JS chunk 警告。
  - `npm --prefix frontend run test:browser -- browser-tests/story-face.spec.ts`：**9 passed**。新浏览器判据查服务端事件与 Story Commit 快照，并验证同一事件可以进入另一条线的选项。
  - `npm --prefix frontend test -- --run`：**52 files / 642 passed**。全量门因 locale 测试改为机器格式比较而绿。
  - `.venv/bin/python -m py_compile backend/main.py tests/test_story_phases_api.py`、`git diff --check`：通过。
  - `.venv/bin/python scripts/docs_anchor_check.py`：开发档案与计划索引同步后完成；2795 anchors，OK 1934、无从判断 769、上游未 vendored 40、上游多处同名 52，退出码 0。无从判断不算通过。
- 未做 / 风险 / 阻塞：事件目前可登记/读取/跨线引用，但没有编辑/删除入口；线节点仍不可编辑/删除。事件登记入口在故事线节点详情里，尚无全局事件/时间线清单。未跑完整浏览器门、全量 Python 门、真实窄屏手工检查、mutation battery 或 Provider canary；公开分享/打印预览仍受浏览器服务缺失的 vendor 资源影响。OPEN-018 仍不允许 UI 把故事位置称为稿件“前文”。
- 退出条件逐项结论：事件作者登记、计划状态保持、稳定 ID 跨线复用、unknown-outcome 重读与创建时可恢复的 Story Commit 快照均有前端、后端和浏览器证据。此片完成 K08 事件登记一项，**K08 未验收通过**；事件更新/删除、节点写面完整性、上下文引用解释、树/搜索/加载更多和视觉复查仍待做。
- 提交状态：未暂存、未提交、未推送；接手时已有的工作区修改继续保留。
- 下一步：继续 K08 的事件/节点编辑与移除，并让每次作者更改都使用 CAS、明确确认和可恢复提交；随后处理来源/缺口、树/搜索/加载更多，顺序展示继续等 OPEN-018。

### DEV-20260928-026 — K08 事件与故事线节点作者维护、CAS 与提交恢复

- 日期 / 实施者：2026-09-28 / Codex。
- 依据 / 决策 ID：K08 的故事线节点维护、稳定 ID 与可恢复作者写入条款；K03/K05 已将事件与线索节点纳入候选发现并统一做范围过滤（DEV-20260928-018–020）；作者已明确要求“纳入并做范围过滤”。OPEN-018 仍只约束“前文/本次参考资料”的展示轴。
- 改动范围与原因：前端事件编辑/删除现在必须带现有 `revision_id` / `updated_at`、确认说明和 Story Commit；服务端事件 occurrence 修改时同步已关联节点并轮换节点 CAS，删除事件时显式解除关联并轮换每个节点的 revision/updated_at，再原子生成快照。故事线节点的作者新增、编辑、删除均在事务中创建 Story Commit；PATCH / DELETE 要显式确认、非空说明和当前 CAS；PATCH 校验所属事件状态，计划事件不能被节点伪报为已发生。前端节点写面提供编辑/删除、提交说明和 unknown-outcome 后重读锁；成功状态来自服务端行与 Story Commit。未确认的旧 API 节点创建形状仍保持兼容，但 StoryPanel 统一走已确认写法。
- RED / GREEN：节点作者 PATCH 首先在旧 API 上以 405 变红；事件删除后的节点版本判据首先证明 SET NULL 会留下相同 `revision_id='1'`，从而红在节点 CAS 未前进。随后覆盖作者 node create 的快照/提交失败回滚、PATCH 当前/过期 CAS、计划状态矛盾拒绝、DELETE 当前 CAS、提交快照恢复，及事件删除时链接节点 CAS 轮换。前端服务测试核实 project scope、PATCH/DELETE 请求体与 commit 响应；组件测试核实新增需提交说明、节点编辑/删除、未知结果锁与事件写入状态。浏览器测试以实际构建和临时 vault 走事件共享、occurrence 同步、节点 create/edit/delete 与提交恢复。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_phases_api.py tests/test_story_api.py tests/test_story_events_and_threads.py tests/test_story_state.py --tb=short`：**57 passed**；vaultguard clean；1 条 Starlette/AnyIO 弃用警告。
  - `npm --prefix frontend test -- --run`：**52 files / 650 passed**；`npm --prefix frontend run build`：通过，产物主 JS chunk 约 1.10 MB，Vite 仍提示大于 500 KB。
  - `npm --prefix frontend run test:browser -- browser-tests/story-face.spec.ts`：**11 passed**，包括真实后端事件/节点编辑删除、CAS 状态更新与 Story Commit 恢复。浏览器启动仍报告 7 个未安装的离线 Markdown/highlight 库，公开分享/打印预览仍回答 503，本 spec 未覆盖它们。
- 未做 / 风险 / 阻塞：K08 仍缺参考资料/缺口视图、树/搜索/加载更多、窄屏列表/详情与实际视觉走查；“前文”语义不擅自绑定故事位置或稿件序号，等待 OPEN-018。尚未运行完整 Python suite、完整 browser suite、mutation battery、performance 对照或 Provider canary；canary 未获新授权继续不运行。
- 退出条件逐项结论：事件和故事线节点写入均有作者确认、CAS、事务内 Story Commit 和可恢复快照；事件状态/删除会推进关联节点令牌，计划事件不能变成既成事实；unknown outcome 要先成功重读；这些判据已有后端、前端和真实浏览器证据。**K08 尚未退出**，界面来源/缺口与树/搜索/加载更多、OPEN-018 展示契约和视觉验收仍未闭合。
- 提交状态：未暂存、未提交、未推送；所有接手时的工作区修改保留。
- 下一步：继续 K08 的“本次参考资料”摘要、可展开来源与范围缺口视图；仅按当前后端经过项目/POV 过滤的读回结果呈现，不在前端预先裁剪或把故事位置改称稿件前文。随后完成树/搜索/加载更多与窄屏实测，再审 K08 退出条件。

### DEV-20260928-027 — K08 范围预览、键盘资料树与服务端分页退出复核

- 日期 / 实施者：2026-09-28 / Codex。
- 依据 / 决策：K08 §6；DEC-004 的作者审计与模型投影边界；既有 DEC-003/DEC-011 POV 过滤约束；作者明确要求事件与故事线节点纳入候选并通过同一范围过滤（DEV-20260928-018–020、-026）。OPEN-018 仍未裁定，因此本片只使用“故事时点”表示关系阶段/事件的故事内位置，不解释为稿件前文或章节顺序。
- 改动范围与原因：Composer 增加“本次参考资料”预览、范围缺口及展开来源清单；固定/排除来源经同一后端 preview 与实际 turn snapshot 校验，排除与固定互斥，项目/POV 过滤不因作者固定而绕过。预览失效时清除旧结果；模型投影不暴露被挡来源身份或可反推出隐藏数量的重复行，作者审计保留原始明细。资料页实体搜索使用稳定 ID 服务端分页，资料树支持类别展开、方向键/Enter、别名命中、长名称换行及窄屏列表/详情切换。实体列表 API 增加精确 `has_more`，避免满页末尾再显示一个空分页；前端继续兼容没有该字段的旧响应。token guard 抓到 `divide-y` 非项目色板类，改用项目现有的 `border-t border-line`。
- RED / GREEN：实体分页 API 判据先 RED：响应缺少 `has_more`；服务层契约判据先 RED：前端未映射 `has_more`。两条实现后通过。范围过滤/隐藏来源哈希判据及 80 项 Composer/StoryPanel/store/service 聚焦测试通过。全前端门首次发现唯一失败为 `Composer.tsx` 的 `divide-y` 颜色 token 未登记，替换为现有边框 token 后全绿。
- 验证命令 / 环境 / 结果（macOS，项目 Python 3.12）：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_story_state.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_backend_bootstrap.py --tb=short`：**160 passed**，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。
  - `npm --prefix frontend test -- --run`：**52 files / 658 passed**。
  - `npm --prefix frontend run typecheck`、`npm --prefix frontend run build`：通过；构建仍报告约 1.11 MB 主 JS chunk 大于 500 KB。
  - `npm --prefix frontend run test:browser -- browser-tests/story-face.spec.ts browser-tests/novel-workflow.spec.ts browser-tests/accessibility.spec.ts`：**18 passed**，覆盖资料别名搜索、键盘与 390px 窄屏详情切换、主题对比、reduced motion、故事主流程。浏览器服务记录 7 个未安装的离线 Markdown/highlight 资源；分享页/打印预览因而仍为 503，不属于本次覆盖。
  - `git diff --check` 与 `.venv/bin/python scripts/docs_anchor_check.py`：结果在本记录写入后补跑。
- 未做 / 风险 / 阻塞：未跑完整 Python suite、完整 browser suite、K10 合成规模/性能对照或 mutation battery。真实 Provider canary 仍按作者门控未运行。OPEN-018 未关闭；若以后要展示稿件前文与“本次”之间的顺序，必须先解决它。构建主包体积警告和缺失的离线分享/打印依赖继续留作既有交付风险。
- 退出条件逐项结论：作者可直接进入写作主流程（novel-workflow 浏览器用例）；资料写入、上下文引用和作者可见来源使用服务端稳定 ID；固定/排除仍受项目与 POV 过滤；资料树的搜索/键盘/长名称/窄屏与精确分页有单测和浏览器证据；F 草稿/侧栏/响应式相关浏览器门通过。**K08 退出复核通过**。OPEN-018 的顺序语义不在当前界面代替裁定；K09/K10 尚未验收。
- 提交状态：未暂存、未提交、未推送；接手前工作区已有变更均保留。
- 下一步：进入 K09，把现有故事图 API 改为后端执行焦点、关系类型、时点、范围及节点/边上限的局部投影，再提供图与等价可访问列表入口；不把目录布局写回正典。

### DEV-20260928-028 — K09 有界局部图谱与范围过滤退出复核

- 日期 / 实施者：2026-09-28 / Codex。
- 依据 / 决策 ID：K09 §6；K04 的统一范围判定和故事时点语义；用户要求“纳入并做范围过滤”。目录成员仍只作导航投影，不成为故事关系或改写正典。
- 改动范围与原因：`GET /api/story/graph` 增加焦点、关系类型、故事位置、POV、深度与上限参数。无焦点调用维持原响应，带焦点调用通过 project-scoped 邻接查询构造一跳/显式二跳；节点硬上限 100、边硬上限 200，返回截断与可继续信息，不调用全量 `story_graph()`。关系类型仅过滤语义关系边；故事位置阶段读取复用 `relationship_episode_at()`；POV 在后端调用统一范围判定并在投影前去除不允许节点/边，被过滤边 ID、标签和端点不会进入新投影，只返回泛化的“范围有限”提示。新增邻接索引。前端在实体详情内提供主题 token 驱动的静态 SVG 关系概览，并将 SVG 隐藏于辅助技术；键盘可用的节点/关系清单作为等价操作路径，关系阶段/证据可跳入实体详情。选择边时优先打开相对当前焦点的另一端；若该实体不在资料分页中，按当前项目用单条实体 API 读取，服务端失败保留显式失败状态。图形不做动画；现有 reduced-motion 全局规则继续覆盖按钮过渡。目录导航与语义边没有互相写入。
- RED / GREEN：后端聚焦图判据先红于旧路由忽略焦点/上限及 scoped 图泄露隐藏边身份，随后验证项目隔离、关系类型过滤、截断/继续、节点硬上限、两跳、故事时点阶段和 POV 投影。前端跨分页关系证据判据先红：从图选择远端实体后详情标题不可见；进一步发现按钮固定指向边起点，修复为优先打开焦点另一端并对远端实体作稳定 ID 点读后转绿。
- 验证命令 / 环境 / 结果 / 证据（macOS，项目 Python 3.12）：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_story_state.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_story_navigation.py tests/test_story_relationship_phases.py tests/test_story_cognition_api.py tests/test_backend_bootstrap.py --tb=short`：**204 passed**；vaultguard clean；1 条 Starlette/AnyIO 弃用警告。
  - K09 聚焦追加门 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_knowledge.py::test_story_graph_api_returns_bounded_focused_neighborhood_and_continuation tests/test_story_knowledge.py::test_story_graph_api_rejects_invalid_focus_depth_and_caps tests/test_story_knowledge.py::test_story_graph_api_expands_two_hops_and_uses_relationship_phases_at_story_time tests/test_story_cognition_api.py::test_graph_projection_filters_pov_edges_and_carries_the_scope_verdict --tb=short`：**4 passed**；vaultguard clean。范围投影判据确认被隐藏关系 ID 不在 bounded POV JSON 任意位置。
  - `npm --prefix frontend test -- --run`：**53 files / 662 passed**；`npm --prefix frontend run build`（含 typecheck）：通过。主 JS chunk 为 1,124.16 kB，Vite 仍报告超过 500 kB。
  - `npm --prefix frontend run test:browser -- browser-tests/story-face.spec.ts -g "局部图按当前焦点读取，关系证据可打开本页之外的资料"`：**1 passed**；真实临时 vault、390px 视口下关系从焦点局部图跳到不在当前搜索分页的实体详情并读到原文证据。
  - 浏览器宿主提示 7 个离线 Markdown/highlight vendor 文件缺失，公开分享与打印预览会返回 503；本次局部图用例不覆盖这两项。
- 未做 / 风险 / 阻塞：未跑全量浏览器门、K10 的 100/1,000/10,000 知识规模测试、K01 条件下的性能对照、迁移/备份恢复全矩阵或 mutation battery；这些归 K10。构建主包体积警告继续记录，不临时放宽门槛。真实 Provider canary 未获新授权，未运行。OPEN-018 仍未裁定，K09 不把故事位置解释为稿件“前文”。
- 退出条件逐项结论：API 与 UI 都以稳定项目内 ID 聚焦，旧图调用兼容；服务端先过滤并硬限制节点/边，范围外身份不回流；一跳/两跳和关系故事阶段有判据；静态图不引入图数据库或第三方组件，辅助操作由等价清单提供，移动视口证据可访问详情/证据；未涉及目录归类写回。**K09 退出复核通过**。
- 提交或未提交状态：未暂存、未提交、未推送；接手时的其他工作区修改均保留。
- 下一步：进入 K10，使用既有 K01 固定负载/基线做同条件重复采样，完成计划第 7 节确定性夹具、宿主集成、全量测试与浏览器门、迁移/备份恢复及隔离证明；逐项记清阈值和环境限制，Provider canary 仍单独等待授权。

### DEV-20260928-029 — K10 连载场景验收与交付退出复核

- 日期 / 实施者：2026-09-28 / Codex。
- 依据 / 决策 ID：K10 §6–§8；K01 固定性能阈值 DEV-20260928-008；用户要求把相关故事资料纳入并做范围过滤；真实 Provider canary 按作者凭据/额度授权规则保持独立。
- 改动范围与原因：新增 `tests/synthetic_novel.py#build_k10`，在不改变 K01 计时夹具的情况下给同一合成小说加上稳定关系的结盟/决裂/再结盟三个 story-position episode；新增 K10 夹具判据。修正基准采集器对 macOS `/var` / `/private/var` 临时目录别名的隔离校验，并为它加 symlink 回归判据。将 4 个表面层删除回滚测试补入现行 CAS revision，保持 K08 已落地的接口契约。新增 [K10 验收与交付](implementation/k10-acceptance.md)，记录兼容面、覆盖矩阵、阈值/包大小/调用数/UI 预算与环境限制。
- RED / GREEN：临时路径别名测试先因缺少 canonical containment helper 而红，修复后通过；K10 episode 判据先因 `build_k10` 不存在而红，加入 timeline overlay 后与 K03 既有阶段测试共 3 passed；4 个表面层删除测试在全量门发现缺少必需 `expected_revision_id`，补入 CAS 值后 4 passed。旧 K01 基准探针的改写/计划来源预期不再匹配 task-specific 入口；未改写历史报告，当前硬质量门由 context fixture、scope/tool 和 relationship/cognition suites 独立断言。
- 验证命令 / 环境 / 结果 / 证据：
  - 五份正式完整基准报告均在 `TMPDIR=/private/tmp`、同一 macOS/M4/Python 环境下顺序采集，隔离失败数为 0；四任务中位数及 100/1,000/10,000 规模建立/探测时间均低于 DEV-008 固定阈值。500 条专用 RSS 五次最大 49,201,152 bytes（64 MiB 门槛内）。一轮 macOS 临时路径诊断采样因旧校验红，不纳入统计；canonical path 修复 RED/GREEN 后重跑正式报告。
  - 计数器包装全量合成采集器：12 次本地 `build_context`、0 次 HTTP/Provider 请求。K01 与 K10 采集器保持相同调用结构；采集器的请求数不等于模型回合质量或真实 Provider 配额。
  - K10 范围/关系/上下文/备份聚焦集：**150 passed**，vaultguard clean；`docker compose config --quiet` 退出 0。
  - 全量后端：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`：**1,567 passed**，vaultguard clean，1 条 Starlette/AnyIO 弃用警告。
  - 全量前端：`npm --prefix frontend test -- --run`：**53 files / 662 passed**；`npm --prefix frontend run typecheck` 与 `npm --prefix frontend run build` 通过，主 JS 1,124.16 kB / gzip 362.79 kB，保留 Vite >500 kB 提示。
  - 全量浏览器：`npm --prefix frontend run test:browser`：**98 passed（2.2 分钟）**；文档打开 P95 164 ms / 300 ms，十万字输入反馈 P95 8.6 ms / 50 ms，1,000 条消息完整打开 650 ms，均未放宽预算。
  - `scripts/k02_old_vault_migration_proof.py --old-tree <HOME>/.codex/worktrees/k10-legacy-proof/StoryIDE --out <REPO>/docs/implementation/baseline/k10-old-vault-proof-20260928.json`：旧 67269ee → 当前 402820f，8 条迁移/范围规则全过。`scripts/p10_install_start_proof.py` 安装/导入/服务启动与临时 vault 请求全过；脚本没有 `--help` 参数，本轮以 `--help` 调用时实际执行了证明并刷新了被 `.gitignore` 排除的原始 `p10-install-start.json`。文档锚点检查退出码 0：2,800 个锚点中 1,939 OK、769 无从判断、40 upstream-not-vendored、52 duplicate-symbol；无从判断不算通过。`git diff --check` 通过。
- 未做 / 风险 / 阻塞：真实 Provider canary 未运行，未读或上传作者真实连载稿；不能从 stub 推断生成质量。浏览器宿主缺 7 个离线 Markdown/highlight vendor 文件，公开分享与打印预览仍返回 503；生产主 JS 保留体积提示。K01 旧性能探针会报告已过时的改写/计划来源 ID 与连续性约束字段，详见 K10 说明；这些字段不用于冒充当前质量通过。OPEN-018 的稿件顺序裁定仍单独开放。
- 退出条件逐项结论：K10 确定性范围/必需项/预算断言、宿主完整浏览器路径、全量后端和前端门、schema 1 旧库无损升级、备份/Story Commit 恢复与性能阈值均有可复核证据。真实 Provider 质量按 §6 K10 单独等作者授权，未用 stub 替代。**K10 退出复核通过，K01–K10 均已通过。**
- 提交或未提交状态：未提交、未推送。为通过发布路径“干净构建”门，将 5 个 K09 新前端文件及 2 个新增专项测试文件暂存；其余历史工作区修改保持原样，K10 文档、报告与记录未提交。
- 下一步：K 计划结束；后续按作者批准的路线图继续。若作者要评估真实写作质量，再单独提供 Provider 凭据/额度授权；OPEN-018 仍需作者决定后才能改变稿件顺序展示语义。

### DEV-20260928-030 — K 计划实施审查：五项上下文契约缺陷

- 日期 / 实施者：2026-09-28 / Codex；用户要求检查 K 计划实施是否有缺陷。
- 基准与范围：`ab197a7`；对照 K03–K10 退出记录，重点核对范围判定、候选发现、实际输入打包、预览与发送接线，另跑版本/事件/历史/合成夹具相关测试。
- 交付：[审查报告](implementation/k-plan-review-20260928.md)及可单独运行的失败复现脚本。KR-01 至 KR-04 为 P1，KR-05 为 P2。没有修改运行时代码或默认测试套件。
- 验证：相关现有测试 **80 passed**（1 条 Starlette/AnyIO 弃用警告）；补充应有行为判据 **5 failed**，两组均 vaultguard clean。命令、复现结果、代码符号与修复建议见报告。文档差异检查通过。
- 边界：预览 helper 漏检已实测；浏览器展示与发送不绑定部分为静态调用链证据，未声称实跑浏览器。无 POV 扩大读取为既有行为的契约风险，本轮通过实际 model_input 证实，不冒称新引入回归。
- 未做：全量套件、浏览器、真实 Provider、mutation battery 均未运行；未触碰真实 vault、未暂存或提交。
- 结论与下一步：保留历史验收事实，但不能继续将 K01–K10“通过”解读为上述语义已闭合。按报告先修复最终输入语义与预览绑定，再复核受影响阶段及 K10 场景门。本轮是审查，不是修复完成。

### DEV-20260928-031 — K 实施审查问题修复与复核

- 日期 / 实施者：2026-09-28 / Codex。
- 依据 / 决策 ID：DEV-20260928-030、审查报告 KR-01 至 KR-05；作者明确要求检查报告与修复建议，确认 K 实施存在问题。
- 改动范围与原因：为允许的认知记录构造统一 POV 信念投影，并接入候选打包、直接读取及历史；区分故事时点与读者披露位置；为 Composer 预览、发送、运行时快照增加依赖指纹与 stale 阻断；POV 缺失改为安全场景/请求/选段且范围工具拒绝未指定作者权限；按文档修订与偏移合并重叠文本。无预览的 API/旧调用在运行时创建同一快照，避免内部记忆更新造成伪 stale。修正两条因本次服务函数插入而漂移的历史行号引用，改用符号锚点。完整解释见[审查报告修复复核](implementation/k-plan-review-20260928.md)。
- RED / GREEN：原报告五项复现脚本修复后现有 **6 passed**；第六项是在修复期间添加的 POV 过滤旁路判据。新增 Composer 判据确认可见预览与发送前新预览不一致时停止提交；Provider 请求清单断言改为人物信念文本而非正典原文；缺 POV 的旧用例改为显式作者范围或断言安全降级。
- 验证命令 / 环境 / 结果：相关后端、服务、工具、历史、认知、上下文、Bootstrap 与报告复现门：**249 passed**，`-p vaultguard` clean，1 条 Starlette/AnyIO 弃用警告。前端 Agent service/story/state/Composer：**106 passed**；`npm --prefix frontend run typecheck`、相关 Python `py_compile`、`git diff --check` 通过。`docs_anchor_check.py` 退出码 0：2,800 项中 1,939 OK、769 无从判断、40 upstream 未 vendored、52 duplicate-symbol；无从判断和上游缺件不算通过，未发现缺失/漂移/无效锚点。
- 未做 / 风险 / 阻塞：未运行全量 Python、全量前端、完整 Browser suite、真实 Provider canary 或 mutation battery；宿主缺少离线 Markdown/highlight 依赖的问题仍沿用 K10 历史记录。本轮依据限于上述聚焦用例，不能外推为全仓无其他缺陷。
- 退出条件逐项结论：五项报告发现均已在最终模型输入、独立时点、实际发送与 runtime、无 POV 安全默认、部分重叠预算路径中有覆盖证据。Composer 新 stale-preview 行为有组件测试。K01–K10 历史读数未改写；报告所述五项不再待修复。
- 提交或未提交状态：已提交 `dcbe58b` 并推送至 `origin/codex/k-context-contract-repairs`；`docs/implementation/baseline/` 的原始采集 JSON 保留在本地。
- 下一步：本轮修复与推送已完成。

### DEV-20260928-032 — 补写 R01–R09 后端整理详细计划

- 日期 / 实施者：2026-09-28 / Codex。作者要求编写 K 后下一期 R 的详细实施计划，本轮只写计划。
- 依据：R 历史进度的九阶段定义、F → K → R → N → M 排期、AGENTS/RTK/PRODUCT、DEV-029/031 及当前 HEAD `7df5732`。静态核对 main/lifespan、project context、文稿/故事/Agent 入口、CLI 和显式 setuptools 包清单。
- 交付：[R 详细计划](superpowers/plans/2026-09-25-backend-organization-qwen-handoff-plan.md)。沿用缺失旧文档的路径修复历史引用，但明确是当日重新编写，不声称恢复历史原稿。包含九阶段片序、任务、判据、退出条件，模块依赖方向、事务/资源/授权所有权、合同差分、安装包含性、验证矩阵、回退与 N 移交条件。
- 状态同步：计划索引补入下一期 R 与后续 N/M；R 历史进度只加入口更正，不追加实施流水。K 审查五项已有修复，不重复登记为未修复；R01 要求从修复后的当前代码复验，不能复用修复前的 K10 通过数字。
- 验证：专项文档检查通过（新计划本地链接、九阶段顺序、围栏、现存测试/脚本路径与行尾）；本轮文档差异 `git diff --check` 通过。未运行产品测试，计划内所有实施命令均为未来验证要求，不是本轮成绩。
- 未做 / 风险 / 阻塞：未移动或修改产品代码、未启动 R01、未运行 Provider 或触碰真实 vault；N/M 的缺失详细计划不在本轮补写范围，链接仅引用现存历史阶段定义。未暂存、提交或推送。
- 退出与下一步：R 详细开工依据已补齐；获得实施任务后从 R01 契约/基线开始，不直接搬移代码，也不重开旧 L/H 序列。

### DEV-20260928-033 — R01 基线收口并启动 R02

- 日期 / 实施者：2026-09-28 / Codex。作者要求按补齐后的 R 计划直接实施。
- 依据：R01–R09 计划 §1、§3、§4；同日 K 修复后的当前树；R01 合同台账与固定/current 同探针输出。
- 改动范围与原因：R01 完成 HTTP/OpenAPI、工具 schema、配置/env、数据库/备份/删除、项目隔离、SSE、符号/导入图盘点与迁移归属记录；同一探针在固定 revision `7df5732` 与当前树采集完整报告。采集中发现 8 路并行独立文稿创建会发生 SQLite 读后写锁升级失败，先以 `tests/test_document_workspace.py::test_concurrent_independent_document_creates_are_all_journalled` RED，再将 `DocumentStore.register()` / `begin_operation()` 改为 `BEGIN IMMEDIATE`，相邻聚焦判据 GREEN。另修 vaultguard 的 `pytest.ExitCodes` 无效枚举名，并将 R01 probe test 改为独立 UTF-8 子进程，阻止复用已导入的 `backend.main`。
- 验证命令 / 环境 / 结果 / 证据：
  - Python 全量：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`，修复后 **1576 passed, 1 skipped, 1 warning in 178.80s**，vaultguard clean；warning 为 Starlette/AnyIO BlockingPortal 弃用。
  - K 复现：`PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/k-plan-review-repro-20260928.py`，**6 passed**，vaultguard clean。
  - 文稿并发/新建前置判据：**2 passed**；浏览器门修复后 **98 passed**。前端重跑：typecheck 通过；`npm --prefix frontend test` **53 files / 665 passed**；build 通过，主 chunk 1,126.42 kB（gzip 363.26 kB），保留既有 Vite >500 kB 告警。
  - 安装布局 proof **1 passed** + vaultguard clean；`docker compose config --quiet`、`scripts/p01_vendor_reference.py --verify`（11 files）、`compileall -q backend`、`git diff --check` 通过。
  - `scripts/docs_anchor_check.py` exit 0：2800 anchors / 1939 OK / 769 无从判断 / 40 upstream 未 vendored / 52 duplicate-symbol；无从判断与缺上游不计通过，未发现缺失/漂移/无效锚点。`scripts/p02_mutation_proof.py --check-anchors`：382 entries，broken 0；MX9/MX134 为已知重复 literal。完整 mutation battery 未运行。
  - 固定/current 同一探针比较只出现两项已解释差异：K title 修复增加事件上下文，以及本片修复的文稿注册并发成功率。原始报告与 metrics 见 [R01 合同台账](implementation/backend-organization-contracts.md) 和 `implementation/baseline/r01-{fixed-7df5732,current}-20260928.json`。
- 未做 / 风险 / 阻塞：真实 Provider canary 未运行。第一次全量 Python 运行时，R01 probe 在已导入 `backend.main` 的进程内启动了 TestClient，并使用模块先前捕获的真实 vault 配置；vaultguard 记录 `story.sqlite3`、`-wal`、`-shm` 触碰，测试路径可能留下合成 session/turn/event 或启动恢复副作用。没有读取、检查或回滚真实库；修复后聚焦、全量及浏览器测试都使用隔离路径，vaultguard clean。完整事件已在 R01 台账记录，不能声称真实 vault 从未触碰。
- 退出条件逐项结论：合同覆盖和可复跑差分已完成；K 六项通过；并发 writer-slot 缺陷关闭；R01 全量回归基线完成。R01 作为基线阶段收口，但上述真实 vault 误触保持显式未恢复事项。当前开始 R02；先测配置解析/来源错误与临时 app 运行时资源归属，再做最小实现，不扩展业务或 API 合同。
- 提交或未提交状态：未暂存、未提交、未推送。工作树原有 K 改动和本轮 R01 文件均保留，不把混合 diff 归属为单次成果。
- 下一步：R02 RED 判据覆盖配置 snapshot 优先级/显式 invalid failure、两个独立临时 app 与 vault、lifespan 重入及 startup failure 清理、后台 Agent 关闭收束；之后抽配置/运行时/lifespan，同时保持 `backend.main:app` 与 CLI 行为兼容。

### DEV-20260929-034 — 收口 R02 配置/运行时/生命周期，启动 R03

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R02、R01 合同台账、仓库 AGENTS/RTK；在保留原 K/R01 混合工作树的前提下继续实现。
- 改动范围与原因：新增 `backend/bootstrap/config.py`、`runtime.py`、`lifecycle.py`；配置快照解析文件/env/default、显式校验 server/auth/options，并统一 `PORT` 与 `STORYIDE_HOST` bind resolver；`AppRuntime` 隔离 config、项目上下文、插件/Agent 资源；main 保留 `app`、`config` 与 plugin manager 兼容 façade。生命周期编排移入 bootstrap，固定 startup 次序、部分失败回收及 Agent→索引→插件 shutdown。PluginManager 延迟到每 app startup 后创建，插件 API 按 app 目录挂载、继承 auth 并置于 SPA fallback 前，支持重复启停不重复注册；插件协议新增 `on_app_shutdown`。AgentService 新增停止领取、宽限/取消/await 收束。Provider 快照不复制：沿用 `ai.get_model_settings_snapshot` 的非秘密快照，key 仍在 adapter 边界现取。新 `backend.bootstrap` 已加入 setuptools packages；P02 M1 锚点同步到实际清单。
- RED/GREEN：配置环境端口和 warmup/Agent 顺序两项判据各先红；插件 shutdown dispatch 先红；import 不创建插件目录与两个临时 app 按自身插件目录挂载/认证隔离也先红，随后分别通过。启动中途 Agent 获取后的清理、重复启停、Agent 背景任务 shutdown 与现有两 vault config/project 隔离继续通过。
- 验证命令 / 环境 / 结果：
  - `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/test_bootstrap_config.py tests/test_bootstrap_runtime.py tests/test_plugin_lifecycle.py tests/test_backend_bootstrap.py tests/test_backend_cli_entrypoint.py tests/test_r01_contract_probe.py tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`：41 passed，vaultguard clean。
  - 最终全量：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`：1588 passed、1 skipped、1 warning，178.61s；vaultguard clean。warning 为 Starlette/AnyIO `BlockingPortal` 弃用。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check` 通过。P02 `--check-anchors` 首次因新增 bootstrap 包令旧 M1 锚点过期；更新 M1 后复跑：382 entries、0 broken，MX9/MX134 为既知重复 literal。`scripts/docs_anchor_check.py` exit 0：2803 anchors（1942 OK、769 无从判断、40 upstream 未 vendored、52 upstream duplicate-name）；无从判断/未 vendored 不计通过。无 mutation battery、真实 Provider canary 或访问真实 vault。
- 未做 / 风险 / 阻塞：`backend.main` 仍保留 app/大部分 route 声明，R03 将按健康/配置→文稿→story/context→Agent/SSE→share/export/static 迁组。SlowAPI 装饰器当前仍绑定 import-time limiter；per-app DEMO_MODE 限流行为移入 R03 依赖/中间件边界验证。P10 install-start 脚本未运行，因为它读取真实 vault WAL 哨兵；仓库外 backend 复制布局、包声明和 installed import 已由隔离测试覆盖。真实 vault 误触事项仍按 R01 台账标记未恢复，本阶段没有读取、检查或回滚。
- 退出条件逐项结论：配置优先级/显式错误、仓库外导入、两个临时 vault/config/auth/plugin 路由隔离、连续启停、启动中途失败释放、任务 warmup/Agent 恢复顺序、服务关闭和新包安装包含性通过；现有 unknown recovery 与 provider key 边界保持。R02 收口。R03 尚未完成退出条件，当前只在 R02 生命周期工作中把插件路由改为每 app 动态挂载并保持 auth/fallback 顺序。
- 提交或未提交状态：只暂存 `backend/bootstrap/` 新包文件，以便发布路径守卫确认 Docker COPY 覆盖的是已登记文件；其余代码、测试和文档保持未提交，未提交 commit、未推送。工作树仍混有此前 K/R01 修改，不把它们归为本记录。
- 下一步：R03 先拆依赖与错误适配、health/config routes，再逐组迁移；记录每组 OpenAPI/认证/状态码差分，修 per-app limiter 限制并运行对应 API 与浏览器门。

### DEV-20260929-035 — R03 片 1：依赖、错误、system 与 presentation 路由

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 合同台账、DEV-20260929-034；作者要求按补齐后的 R 计划继续实施。
- 改动范围与原因：新建 `backend/http/dependencies.py` 和 `errors.py`，迁出认证依赖、密码/API key 校验、安全错误消息及 HTTPException handler；新建 `routers/system.py`，迁出 `/api/config` 与 `/health*`；新建 `routers/presentation.py`，迁出 theme list/detail 和 locale catalog/detail。系统/展示 router 不导入 `backend.main`，通过 `request.app.state` 获取 runtime 与资源目录；`main` 暂保留同名函数/依赖兼容导出，并负责组合 router。路由注册顺序遵循 R01，公开 `GET /api/themes/{theme_id}` 和 locale，认证 `GET /api/themes` 的边界维持原样。补入 `backend.http` setuptools 包清单；app factory 为每 app 提供 static/theme/locale 资源状态。
- RED / GREEN：新增 presentation router 边界测试先红（模块不存在），迁入后通过；第一次系统路由回归发现 health 对 UI 状态读取 app-local static root，而既有测试夹具只替换模块路径；同步夹具之后变绿。新增请求级 auth boundary 测试锁定匿名 locale/theme detail、匿名 theme list 401、API key theme list 200。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_presentation_router.py tests/test_http_system_router.py tests/test_backend_bootstrap.py tests/test_bootstrap_runtime.py tests/test_story_api.py tests/test_r01_contract_probe.py tests/test_agent_authorization.py tests/test_release_paths.py`：**82 passed, 1 warning in 8.88s**；vaultguard clean。唯一 warning 为 Starlette/AnyIO `BlockingPortal` 弃用。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD` 通过。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-current-final.json`：contract SHA-256 `e7c07570ccf2a975b2ec178d02dff63eea43fa7161825df0590c592c7f2bd2cc`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与 R01 当前基线相比，240 条 route 的 method/path/order/name/type/schema 形状完全相同，OpenAPI 全量结构相同；运行时行为报告哈希相同。探针现用 FastAPI effective route context 展开延迟 router，避免漏掉嵌套 `/api` 前缀和继承依赖；probe 回归断言覆盖 `/api/config` 顺序和认证依赖。
  - `scripts/docs_anchor_check.py`：2803 项，1942 OK、769 无从判断、40 upstream 未 vendored、52 upstream duplicate-name；未发现缺失/漂移/无效锚点，无从判断与未 vendored 不计通过。`scripts/p02_mutation_proof.py --check-anchors`：382 entries，broken 0；MX9/MX134 为已知重复 literal。未运行 mutation battery。
- 未做 / 风险 / 阻塞：R03 仍未收口，项目/文稿、story/context、Agent/SSE、share/export/static 路由组尚未迁移。SlowAPI decorator 的 import-time limiter 与 per-app DEMO_MODE 行为仍待 R03 后续切片。未跑全量 Python、浏览器、Provider canary 或 P10 install-start proof；本片所有 TestClient 用例由 vaultguard 监护并 clean，没有访问 `data/.storyide/`。R01 早先真实 vault 误触及未恢复边界仍见合同台账 §10，本片没有读取或检查真实库。
- 退出条件逐项结论：认证与错误适配、health/config、主题/语言路由已经独立成组；路径注册顺序、OpenAPI schema、状态响应与授权边界有定向回归。R03 退出条件尚未满足，main 仍有多数路由 handler 与 mutable-global 兼容调用。
- 提交或未提交状态：未提交、未推送；`backend/http/` 新包源文件暂存，用于 clean-checkout 发布路径门。`backend/bootstrap/` 保持 R02 发布路径门所需的暂存状态。其余本次测试与探针修改未暂存；K/R01 混合工作树其他修改保持原样。
- 下一步：R03 下一个切片迁移 project/document route group，优先把 endpoint 的 runtime/project 输入改为显式 app dependency，并检查未知项目/跨项目权限与文件响应；随后继续 story/context、Agent/SSE 和 share/export/static，最后处理 per-app rate limiter 并完成本阶段退出核对。

### DEV-20260929-036 — R03 片 2：project/document routes 与 per-app limiter

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 合同台账、DEV-20260929-035；继续按原路由次序分组迁移。
- 改动范围与原因：新增 `backend/http/routers/projects.py`、`documents.py`；项目列出/创建/删除/认领和 11 条文稿 identity/CAS/import/export routes 从 `backend.main` 搬出，main 保留同对象 handler export 并在原注册位置组合 router。路由通过当前 runtime 的 project registry/known-project checks 获取 Store 与 notes 路径；删除仍清理项目 Story 状态、notes、trash、deliveries 和缓存，文稿操作继续委托 `DocumentService`。另新增 `backend/http/rate_limits.py`：每个 app 持有自己的 SlowAPI limiter，rate-limit decorator 在请求时绑定所属 app limiter，修复 import-time limiter 被多个 app 共用后 DEMO 限速错误的问题；为缺少 request 参数的 note-tags endpoint 增加不进入 schema 的 Request 参数。
- RED / GREEN：per-app 限流判据先红：DEMO app 第 11 次 `/api/archive` 请求返回 403，预期 429；修复后两个独立 DEMO app 各自在第 11 次得到 429，自托管 app 不启用 DEMO 限流。projects/documents router 边界判据在迁移前因模块不存在而红，迁出后以公开 route 表和无 `backend.main` import 判据变绿。项目删除门继续覆盖未知项目、活动任务/缓存与项目外文件边界。
- 验证命令 / 环境 / 结果 / 证据：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_projects_router.py tests/test_bootstrap_runtime.py tests/test_project_deletion_gates.py tests/test_story_api.py tests/test_document_workspace.py tests/test_agent_session_metadata.py tests/test_agent_workflows.py tests/test_backend_bootstrap.py tests/test_agent_authorization.py tests/test_r01_contract_probe.py tests/test_release_paths.py`：**242 passed, 1 warning in 15.34s**，vaultguard clean；warning 为 Starlette/AnyIO `BlockingPortal` 弃用。R01 probe 与 `docs/implementation/baseline/r01-current-20260928.json` 比较：240 routes 的公开 route shape、OpenAPI、behavior sample 一致，当前 contract SHA-256 `5b6b570d84e09e5d3e525884789f28f60da3c86b8a42cf3a729578dff017e2fe`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。`npm --prefix frontend run build` 通过（Vite 保留 >500 kB chunk 提示）；`npm --prefix frontend run test:browser` **98 passed**（2.2m，throwaway vault）。
- 未做 / 风险 / 阻塞：未跑全量 Python、Provider canary、P10 install-start 或真实 vault 检查；浏览器门有完成的单次样本，不替代 R09 全链路门。R01 早先真实 vault 误触未恢复事项保持原样，本片没有读写该路径。
- 退出条件逐项结论：project/document endpoints 已从 main 独立成组，项目隔离/删除、文稿文件路径与 operation-journal 归属仍保持；per-app limiter 已按 public API 测试验证。R03 尚未关闭；story/context、Agent/SSE、share/export/static 等迁移与 SSE reconnect/cancel 证据待做。
- 提交或未提交状态：未提交、未推送；新 router 源文件按 clean-checkout release-path 守卫需要暂存，其他变更继续保持原混合状态。
- 下一步：迁移 story/context routes，维持 app runtime/project boundary 并比较 route/OpenAPI contract。

### DEV-20260929-037 — R03 片 3：context/RAG routes

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 合同台账、DEV-20260929-036；继续实现 story/context 路由组。
- 改动范围与原因：新建 `backend/http/routers/context.py`，迁出 11 条上下文预览、RAG 搜索及 RAG/agentic-RAG/embedding/reranker 设置 routes。router 不 import `backend.main`，从当前 runtime 的 `ProjectContextRegistry` 解析 vault/store/notes；在原 routes 注册点嵌入，main 同对象 re-export handler。`workflow_http_error` 和 `narrative_http_error` 移入 `backend/http/errors.py`，main 保持兼容导出。新增 route 表/AST 边界判据，并增加双 app 全局 RAG 设置隔离测试；`test_story_api` 的模型目录 monkeypatch 改指向迁移后的实际依赖所有者，仍经 TestClient 调公开 API 断言真实结果。
- RED / GREEN：router 边界测试在实现前因缺少模块失败（2 failed）；第一轮回归发现原测试缝仍 patch `main.list_agentic_rag_models`，迁移后 API 实际调用 context router 绑定，调整测试注入目标后公开 API 断言变绿。没有更改业务响应或错误 shape。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_context_router.py tests/test_ai_api.py tests/test_story_knowledge.py tests/test_story_cognition_api.py tests/test_story_api.py tests/test_r01_contract_probe.py tests/test_backend_bootstrap.py`：**76 passed, 1 warning in 9.06s**，vaultguard clean；warning 为 Starlette/AnyIO `BlockingPortal` 弃用。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_context_router.py tests/test_bootstrap_runtime.py::test_context_routes_keep_global_rag_settings_inside_each_app_runtime`：**24 passed, 1 warning in 2.32s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-context.json`：contract SHA-256 `7bf2249cd63d7f58b3006e6fa4490117bce6d52ecfa7599290e362fc4bf89d65`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与上一片临时报告 `/tmp/storyide-r03-projects.json` 比较，240 条 route registration（含继承依赖）完全一致，OpenAPI snapshot/hash 一致，behavior snapshot 一致；contract hash 的变化来自模块/import inventory。
  - `.venv/bin/python scripts/r01_contract_probe.py --compare docs/implementation/baseline/r01-current-20260928.json /tmp/storyide-r03-context.json` 不作为本片零差分门：该 R01 snapshot 早于 R02/R03 auth adapter 提取，比较报告中可见的注册差别包括 `require_auth` callable 的模块限定名从兼容入口变为 `backend.http.dependencies`；本片对照上一片的 route/OpenAPI/behavior comparison 通过。
  - `.venv/bin/python scripts/docs_anchor_check.py`：2805 anchors，1944 OK、769 无从判断、40 upstream 未 vendored、52 upstream duplicate-name；无缺失/越界/漂移，未将无从判断和 upstream 项计作通过。
- 未做 / 风险 / 阻塞：未跑全量 Python、浏览器、Provider canary、P10 install-start 或真实 vault 检查；route/OpenAPI 证据不覆盖尚未迁移的 story handlers、Agent SSE 断线重连/取消，也不构成 R03 退出验收。真实 vault 历史误触未恢复事项未检查/读回。
- 退出条件逐项结论：context/RAG route 组已独立且经两个临时 app 验证 vault 设置隔离；注册形状、OpenAPI、behavior sample 与上一片保持一致。R03 尚未关闭，`main` 仍承载大量 story、Agent/SSE 与 share/export/static handlers。
- 提交或未提交状态：未提交、未推送；新增 `context.py` 暂存用于 package inclusion/release-path guard，其余工作树保持混合状态。
- 下一步：继续迁移其余 `/api/story/*` handler groups，之后再拆 Agent/SSE 与 share/export/static，并在 R03 收口前验证未知 API、SSE reconnect/cancel 和对应浏览器路径。

### DEV-20260929-038 — R03 片 4：story settings 与 provider test routes

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 合同台账、DEV-20260929-037；保持 route registration contract。
- 改动范围与原因：新建 `backend/http/routers/story_settings.py`，迁出 `/story/scaffold`、`/story/rules`、`/story/project*`、`/story/model-settings*` 与 `/story/ai/test` 8 条 routes。模块不导入 main，使用当前 app runtime 的 project/store/notes resolver；`main` 保留同对象 handler export。model catalog 继续用 `asyncio.to_thread`，错误 shape 继续走共享 `workflow_http_error`。清理 main 中仅供这些 routes 使用的 Provider/model/story-knowledge imports。增加 router route table、无反向 import、兼容 export 判据；模型目录线程池测试 patch 新 owner，并通过 TestClient 继续验证 HTTP 回包。
- RED / GREEN：新 router 边界测试在实现前因模块不存在而 2 failed；迁移后原模型目录测试仍 patch `main.list_provider_models`，API 回到真实 provider catalog，按新 router 的 service owner 调整注入后公开 HTTP 断言通过。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_story_settings_router.py tests/test_http_context_router.py tests/test_story_api.py tests/test_ai_api.py tests/test_story_knowledge.py tests/test_story_cognition_api.py tests/test_r01_contract_probe.py tests/test_backend_bootstrap.py tests/test_bootstrap_runtime.py`：**84 passed, 1 warning in 9.56s**，vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_story_settings_router.py`：**23 passed, 1 warning in 2.15s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-story-settings.json`：contract SHA-256 `261b75c7ea66609eb960579cb20be97231dd1ed8018876e83a84a98267ea25cf`；behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与上一片临时报告 `/tmp/storyide-r03-context.json` 比较：240 条 route registration（含 dependencies）完全相同，OpenAPI snapshot/hash 与 behavior snapshot 相同；仅 `backend_import_graph`、`backend_symbols` 改变。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD`、P02 `--check-anchors`（382 条，broken 0，MX9/MX134 已知重复文字）通过。`scripts/docs_anchor_check.py`：2806 anchors，1945 OK、769 无从判断、40 upstream 未 vendored、52 upstream duplicate-name；无缺失/越界/漂移。
- 未做 / 风险 / 阻塞：未跑全量 Python、浏览器、Provider canary、P10 install-start 或真实 vault 检查；story 其他 route groups 与 Agent SSE 仍在 main。真实 vault 误触历史未恢复边界未读取/检查。
- 退出条件逐项结论：story settings/provider-config routes 已分组，当前 app runtime 隔离由 RAG 双 app 判据与现有 AI/story API suite 验证；R01 route/OpenAPI/behavior 采样保持相同。R03 尚未关闭，剩余 story、Agent/SSE、share/export/static handlers 与 reconnect/cancel/browser path 未完成。
- 提交或未提交状态：未提交、未推送；`story_settings.py` 暂存供 release-path/package inclusion gate 使用，其他代码、测试与文档保持混合工作树原状。
- 下一步：继续迁移 story audits/jobs/review 与 chapter/record routes，保持每组在原注册位置嵌入；之后完成 Agent/SSE、share/export/static 与 R03 退出核对。

### DEV-20260929-039 — R03 片 5：chapter/semantic routes

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 合同台账、DEV-20260929-038；继续在原 route registration 次序分组迁移。
- 改动范围与原因：新建 `backend/http/routers/chapters.py`，迁出章节列表/创建/读取/修订/CAS 更新、draft promotion、章节语义分析及 refactor preview/apply/reference 10 条 routes。router 不 import `backend.main`，以当前 app runtime/project registry 构造 `ChapterDocumentAdapter`；main 保留同对象 handler export。公开 path/method/order/schema 均保持原值。
- RED / GREEN：新 router 边界测试先因模块不存在而 2 failed；迁出后 route table、无反向 import、main compatibility export 判据通过。旧章节内容缺少 revision precondition 时仍返回原 400 detail，refactor preview/apply 原样验证 project、revision 与 fingerprint。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_chapters_router.py tests/test_chapters.py tests/test_story_revision_contract.py tests/test_semantics.py tests/test_story_phases_api.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_r01_contract_probe.py tests/test_backend_bootstrap.py`：**93 passed, 1 warning in 9.42s**，vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_chapters_router.py`：**23 passed, 1 warning in 2.15s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-chapters.json`：contract SHA-256 `4a0b19117e7dc7bf4ca7cbc402ab880f1ec467b0d602aa0ae76c56e4e444baad`；behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与片 4 临时报告比较：240 条 route registration（含 dependencies）完全相同，OpenAPI snapshot/hash 和 behavior snapshot 相同；只变 backend import graph 与 symbol inventory。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD`、P02 `--check-anchors`（382 条，broken 0，MX9/MX134 为已知重复文字）通过。
- 未做 / 风险 / 阻塞：未跑全量 Python、浏览器、Provider canary、P10 install-start 或真实 vault 检查；多数 story CRUD/workflow、Agent/SSE、share/export/static routes 仍待迁移。R01 真实 vault 误触历史边界未读取/检查。
- 退出条件逐项结论：chapter/semantic route group 已独立，章节 revision/CAS 和语义预览/应用相关 suites 通过；route/OpenAPI/behavior snapshot 与上一片一致。R03 尚未关闭。
- 提交或未提交状态：未提交、未推送；`chapters.py` 暂存供 package inclusion/release-path gate 使用，其他代码、测试与文档仍保留混合状态。
- 下一步：继续迁移故事记录 CRUD、审计/任务/叙事工作流；随后完成 Agent/SSE 与 share/export/static routes，再按计划核对 R03 退出条件。


### DEV-20260929-040 — R03 片 6：story records CRUD/query routes

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 合同台账、DEV-20260929-039；保持 240 项 route registration 顺序与兼容导出。
- 改动范围与原因：新增 `backend/http/routers/story_records.py`，迁出 67 条 story entity/relationship/fact/thread/catalog/position/event/cognition/disclosure/scope/graph/search/diagnostic/commit/proposal routes。Agent helper functions 留在 main；新 router 经 app-owned runtime 解析项目 store/context/notes，不 import `backend.main`；main 在原位置 include router 并 re-export 同一 handler 对象。既有 revision/CAS、story error 和 workflow error 映射未改。
- RED / GREEN：新增边界测试先因模块不存在而 2 failed；抽取后检查 67 条路由的次序/路径、selected route anchors、无反向 import 与 main 同对象导出通过。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_story_records_router.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_story_cognition_api.py tests/test_story_navigation.py tests/test_story_relationship_phases.py tests/test_story_phases_api.py tests/test_story_api.py tests/test_story_revision_contract.py tests/test_story_state.py tests/test_r01_contract_probe.py tests/test_backend_bootstrap.py`：**168 passed, 1 warning in 12.79s**，vaultguard clean；warning 为 Starlette/AnyIO `BlockingPortal` 弃用。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_story_records_router.py`：**23 passed, 1 warning in 2.40s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-story-records.json`：contract SHA-256 `3d7d3aab44978c216fa3d73bf61bbaee7f303eddd279ea2bc9e2c14111b299aa`；behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与 `/tmp/storyide-r03-workflows.json` 比较，240 条 routes/registration/dependencies、OpenAPI snapshot/hash、所有其他 contract fields 与 behavior snapshot 均相同；只有 backend import graph 和 symbol inventory 按预期变化。探针通用 `--compare` 因把这两类架构盘点也纳入严格等值而返回 exit 1，差异正是新 router/module 与 main 中 handler 从函数定义变为 facade import，不是 route/OpenAPI/behavior 漂移。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD`、P02 `--check-anchors` 通过：382 entries，broken 0；MX9/MX134 为已知重复 literal。
- 未做 / 风险 / 阻塞：未跑全量 Python、browser gate、Provider canary、P10 install-start 或真实 vault 检查；Agent/SSE、share/export/static routes 与 SSE reconnect/cancel/browser path 仍待实施/验收。真实 vault 历史误触边界未读取或检查。
- 退出条件逐项结论：story records handler group 已迁，焦点数据/范围/CAS suites 通过，route/OpenAPI/behavior 合同对照上一片一致；R03 尚未关闭。
- 提交或未提交状态：未提交、未推送；`story_records.py` 仅暂存以满足 clean-checkout package/release-path gate，其余既有混合改动保持原样。
- 下一步：迁移 Agent/SSE routes，复核响应声明、cursor/sequence/reconnect/cancel；再处理 share/export/static，并以未知 API、实际浏览器读回和 R03 退出条件收口。


### DEV-20260929-041 — R03 片 7：Agent routes 与 SSE 响应声明

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 风险 R01-E、DEV-20260929-040；维持 Agent HTTP route registration 和持久会话/事件协议。
- 改动范围与原因：新增 `backend/http/routers/agent.py`，迁出 24 条 memory/session/artifact/interaction/operation routes 与事件流；兼容 handler/helper 仍由 `backend.main` 同对象 re-export。新增 `backend/agent_host.py` 作为 runtime-owned AgentService 构造入口，并在 `AppRuntime` 记录已绑定的 notes root；HTTP router 不 import main mutable globals。
- RED / GREEN：路由边界测试先因模块缺失而 2 failed。另行新增 SSE OpenAPI 判据先失败：旧 OpenAPI 对 `/api/agent/sessions/{session_id}/events/stream` 的 200 声明 `application/json`。抽取首轮暴露 `_runtime_project_id` helper 漏带与裸 `StreamingResponse` 没有 OpenAPI media 声明；补齐后边界、兼容导出、SSE content-type 判据通过。响应迭代器仍使用原 `StreamingResponse` 数据/断连检查和 `id/event/data` 编码，只将 OpenAPI response_class 的 media type 声明成 `text/event-stream`。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_agent_router.py tests/test_agent_contracts.py tests/test_agent_authorization.py tests/test_agent_memory.py tests/test_agent_artifacts.py tests/test_agent_rebuild.py tests/test_agent_workflows.py tests/test_agent_stream_recovery.py tests/test_agent_durability.py tests/test_backend_bootstrap.py tests/test_r01_contract_probe.py`：**184 passed, 1 warning in 31.11s**，vaultguard clean；warning 为 Starlette/AnyIO `BlockingPortal` 弃用。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_agent_router.py`：**24 passed, 1 warning in 2.50s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-agent.json`：contract SHA-256 `566efb62ce0be91d2e150c0683e40708254c3c9b388a75edba6cf8435755010d`；behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与片 6 报告对照，240 route registrations、behavior snapshot、非 `openapi` / import graph / symbol inventory 合同字段相同；OpenAPI 唯一 operation 差异为 SSE 200 content 从 JSON/缺失 SSE 语义改成 `text/event-stream` string schema；import graph 和 symbols 是预期模块迁移差异。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD` 与 P02 `--check-anchors` 通过：382 entries，broken 0；MX9/MX134 为已知重复 literal。
- 未做 / 风险 / 阻塞：未跑全量 Python、browser gate、Provider canary、P10 install-start 或真实 vault 检查；浏览器断线/重连路径在 R03 末门继续验证。真实 vault 历史误触边界未读取或检查。
- 退出条件逐项结论：Agent handlers 独立并保留兼容导出；R01 SSE OpenAPI discrepancy 已修；既有 Agent authorization/durability/stream focused tests 通过。R03 尚未关闭，share/export/static 与 unknown API/browser 最短真实路径仍待完成。
- 提交或未提交状态：未提交、未推送；`agent_host.py`、`backend/http/routers/agent.py` 暂存用于 package/release-path gate；其余用户和本轮改动保持混合状态。
- 下一步：迁移 share/export/static routes；之后验证 unknown API 不被 SPA catch-all 吞掉、浏览器真实路径、SSE cursor/reconnect/cancel，并完成 R03 退出核对。


### DEV-20260929-042 — R03 片 8：分享管理与公开分享页

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 分享访问合同、DEV-20260929-041；继续保持认证 API 与公开 bearer-link 页面边界。
- 改动范围与原因：新增 `backend/http/routers/sharing.py`，用 authenticated `api_router` 承载 5 条 share 管理 routes，用独立 `public_router` 承载 token 页面；在原 API/public route 注册位置分别 include。解析 notes/project/share origin 使用 app runtime，主题目录和 offline vendor 根使用 `request.app.state`，无 main import。修订 `tests/conftest.py` 两个 offline-assets fixture 同时指向当前 app 的 `static_root`，继续让尚留在 main 的 print-preview fixture 使用旧 `static_path`。
- RED / GREEN：sharing 边界测试先因模块不存在而 2 failed。首轮公开分享页回归发现测试 fixture 只 patch `main.static_path`、迁移 router 已正确读 app-owned `static_root`；fixture 同时 patch 两处后，分享页离线资源拒绝/本地资源呈现与故事 API 回归转绿。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_sharing_router.py tests/test_story_api.py tests/test_release_paths.py tests/test_story_state.py tests/test_agent_authorization.py tests/test_backend_bootstrap.py tests/test_r01_contract_probe.py`：**95 passed, 1 warning in 9.32s**，vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_sharing_router.py`：**23 passed, 1 warning in 2.43s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-sharing.json`：contract SHA-256 `db6a3b9a2b3ce32a4a8c6e27677f2503d1cb1fd1d777bf4a08059ff751ec869c`；behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与 Agent 片报告比较，240 route registration、OpenAPI snapshot/hash、其他合同字段和 behavior snapshot 全部相同；只变 import graph/symbol inventory。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD` 与 P02 `--check-anchors` 通过（382 entries、broken 0、MX9/MX134 两条既知重复 literal）。
- 未做 / 风险 / 阻塞：未跑全量 Python、browser gate、Provider canary、P10 install-start 或真实 vault 检查；导出、legacy note/workspace、搜索/统计与 static/login/catch-all routes 仍在 main。真实 vault 历史误触边界未读取或检查。
- 退出条件逐项结论：授权 share management 与公开 bearer-link route 已隔离成 router，分享页离线资源失败状态与回归保持，合同快照与上片相同；R03 尚未关闭。
- 提交或未提交状态：未提交、未推送；`backend/http/routers/sharing.py` 暂存供 package/release-path gate 使用，fixture、测试和文档继续保持混合状态。
- 下一步：迁移 export/archive 路由，随后迁移 legacy workspace routes 和剩余 static/login/SPA routes，按原顺序保留 documents 与 catch-all。


### DEV-20260929-043 — R03 片 9：archive/export routes 与共享宿主适配

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 导出/下载合同、DEV-20260929-042；保持 archive/export route 顺序和离线资源拒绝语义。
- 改动范围与原因：新增 `backend/http/routers/exports.py`，迁出 ZIP archive 和独立 HTML export 2 条 routes，并在原注册点 include。新建 `backend/http/offline_assets.py`，让 main、share 和 export 使用同一离线资源清单与 503 adapter；新建 `backend/plugin_host.py`，共用 app-runtime plugin manager 构造，`backend.main` 继续同函数导出。archive 常量和 `_attachment_headers` 也从 main 兼容 re-export，startup sweep 仍使用原 archive prefixes。
- RED / GREEN：导出 router 边界测试先因模块不存在而 2 failed。实现首轮 module collection 暴露 `BackgroundTask` 应从 Starlette 导入而不是 FastAPI；修复后 export/archive、Chinese attachment header、share/print preview offline assets、启动/plugin lifecycle 与 R01 probe 回归通过。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_exports_router.py tests/test_http_sharing_router.py tests/test_release_paths.py tests/test_story_api.py tests/test_backend_bootstrap.py tests/test_static_cache_gates.py tests/test_plugin_lifecycle.py tests/test_r01_contract_probe.py`：**80 passed, 1 warning in 8.84s**，vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_exports_router.py`：**23 passed, 1 warning in 2.43s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-exports.json`：contract SHA-256 `2641579e67f9650ef2ec12e60df34717402375deb15cc1661569286bace3c0ae`；behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与分享片报告比较，240 route registration、OpenAPI snapshot/hash、其他合同字段和 behavior snapshot 相同；import graph/symbol inventory 因模块 ownership 变化。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD` 与 P02 `--check-anchors` 通过（382 entries，broken 0；MX9/MX134 为已知重复 literal）。
- 未做 / 风险 / 阻塞：未跑全量 Python、browser gate、Provider canary、P10 install-start 或真实 vault 检查；folder/media/tag/template/legacy notes/search/graph/plugin/stats、static/login/catch-all routes 仍在 main。真实 vault 历史误触边界未读取或检查。
- 退出条件逐项结论：archive/export routes 已迁，下载头部、安全压缩、offline print-preview 响应和 share-page vendor assets 用现有回归验证；与上片 API/OpenAPI/behavior 合同相同。R03 尚未关闭。
- 提交或未提交状态：未提交、未推送；`exports.py`、`plugin_host.py`、`offline_assets.py` 暂存以满足 package/release-path gate；其他改动保留混合状态。
- 下一步：迁移 legacy workspace files/notes/search routes，之后将 static/login/SPA catch-all 移出 main 并保持 catch-all 最后；完成未知 API 与浏览器实际读回门。


### DEV-20260929-044 — R03 片 10：legacy workspace routes

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 route/文件写入合同、DEV-20260929-043；保留 legacy workspace API 与 DocumentService 写路径。
- 改动范围与原因：新增 `backend/http/routers/workspace.py`，迁出 23 条 folders、media/upload、note/folder moves、tags、templates 和 legacy note routes，在原 API 注册位置 include。notes/store/context 与 chapter adapter 从当前 app runtime 构造；rule-document sync helpers 由 workspace router 持有。`backend.main` 保留相同 route handler/helper 对象导出，文稿事务继续委托唯一 `DocumentService`。
- RED / GREEN：`tests/test_http_workspace_router.py` 先因 router 模块缺失而 2 failed。完整迁移后 workspace、story API、document workspace、项目删除、chapters/revision、bootstrap、release-path 与 R01 probe 回归转绿。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_workspace_router.py tests/test_story_api.py tests/test_document_workspace.py tests/test_project_deletion_gates.py tests/test_release_paths.py tests/test_chapters.py tests/test_story_revision_contract.py tests/test_backend_bootstrap.py tests/test_r01_contract_probe.py`：**197 passed, 1 warning in 12.08s**，vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_workspace_router.py`：**23 passed, 1 warning in 2.46s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-workspace.json`：contract SHA-256 `cc249238fdee93e307643b0d8605f2a1490e2878d662fa225e2c5620af499e31`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与 `/tmp/storyide-r03-exports.json` 比较：240 route registrations、OpenAPI、其他合同字段和 behavior snapshot 相同；只变 import graph/symbol inventory。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors` 通过；锚点预检为 382 entries、broken 0、MX9/MX134 两条已知重复 literal。
- 未做 / 风险 / 阻塞：未跑全量 Python、browser gate、Provider canary、P10 install-start 或真实 vault 检查；search/graph/plugins/stats 与 static/login/catch-all、SSE reconnect/cancel 和未知 API/browser 退出门仍待完成。真实 vault 历史误触边界未读取或检查。
- 退出条件逐项结论：workspace 23 routes 已从 main 独立且保留兼容对象；文件/章节写入继续由已有用例服务持有，项目删除、CAS 与路径安全回归通过；R03 尚未关闭。
- 提交或未提交状态：未提交、未推送；`workspace.py` 暂存用于 package/release-path gate，测试、文档及既有改动保持混合状态。
- 下一步：迁移 search/graph/plugins/stats routes，完成后提取 static/login/SPA catch-all 并验证 catch-all 最后与未知 API 语义。


### DEV-20260929-045 — R03 片 11：search/graph/plugins/stats routes

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 search/graph/plugins/stats 合同、DEV-20260929-044；维持原 API 注册顺序与每 app 项目隔离。
- 改动范围与原因：新增 `backend/http/routers/discovery.py`，迁出 6 条 search、graph、plugin list/toggle、index stats 与 dashboard stats routes，在 workspace 后、sharing 前 include。搜索开关从当前 `AppRuntime.config` 读取，project notes/store 从当前 runtime 解析，索引仍以 notes directory 分区，插件由 app runtime 的 plugin host 持有。`main` 同对象 re-export handlers 与 `SEARCH_MIN_QUERY_LENGTH`。
- RED / GREEN：`tests/test_http_discovery_router.py` 先因 router 模块缺失而 2 failed。story API/search、story knowledge/graph、canon、runtime isolation、bootstrap、plugin lifecycle、release-path 和 R01 probe 回归随后通过。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_discovery_router.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_canon_extensions.py tests/test_bootstrap_runtime.py tests/test_backend_bootstrap.py tests/test_plugin_lifecycle.py tests/test_release_paths.py tests/test_r01_contract_probe.py`：**93 passed, 1 warning in 11.09s**，vaultguard clean。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_release_paths.py tests/test_http_discovery_router.py`：**23 passed, 1 warning in 2.43s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-discovery.json`：contract SHA-256 `6f994329295c166d1abb53f79b8bf87231a6a20d8c36f11b0c7a37817a200424`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与 workspace 片报告比较：240 route registrations、OpenAPI、其他合同字段与 behavior snapshot 相同；仅 import graph/symbol inventory 改变。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors` 通过；锚点预检为 382 entries、broken 0、MX9/MX134 两条已知重复 literal。
- 未做 / 风险 / 阻塞：未跑全量 Python、browser gate、Provider canary、P10 install-start 或真实 vault 检查；static/login/catch-all、unknown API 与真实浏览器、SSE reconnect/cancel 末门仍待完成。真实 vault 历史误触边界未读取或检查。
- 退出条件逐项结论：6 条 discovery/observability routes 已独立、主入口保持兼容导出，跨片 route/OpenAPI/behavior 合同相同；R03 尚未关闭。
- 提交或未提交状态：未提交、未推送；`discovery.py` 暂存用于 package/release-path gate，测试、文档及既有改动保持混合状态。
- 下一步：迁移 static mount、manifest/service worker、login/logout、公开页面与 SPA catch-all；保持注册顺序，之后完成 unknown API、browser 与 SSE 末门。


### DEV-20260929-046 — R03 片 12：static、authentication 与 SPA routes

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 静态/登录/SPA 顺序与授权合同、DEV-20260929-045；保留唯一 `/` workspace app 和最后注册的 catch-all。
- 改动范围与原因：新增 `backend/http/routers/pages.py`，迁出 `VersionedStaticFiles`、static mount adapter、manifest/service worker、login/logout 与 protected SPA catch-all。`backend.main` 在原位置调用 static mount helper，并于原注册时点 include PWA、auth 与 pages routers；新增 module 不反向 import main。页面按当前 Request app state 找 static root，active runtime 提供 auth/theme/app branding；main 继续 re-export旧函数、路由 handler 与静态文件类。更新登录测试的 monkeypatch owner，实际经 `main.app` 请求确认受控状态。
- RED / GREEN：新 `tests/test_http_pages_router.py` 在实现前因 pages module 不存在而 3 failed，其中包含 unknown API 必须 404 且不能被 SPA 返回的集成路径；实现后页面、登录、静态 cache、CLI/release、bootstrap、runtime/discovery suites 转绿。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_pages_router.py tests/test_backend_bootstrap.py tests/test_static_cache_gates.py tests/test_backend_cli_entrypoint.py tests/test_release_paths.py tests/test_agent_core_boundaries.py::test_pyproject_declares_every_backend_package tests/test_bootstrap_runtime.py tests/test_http_discovery_router.py tests/test_r01_contract_probe.py`：**69 passed, 1 warning in 8.31s**，vaultguard clean。未知 `/api/route-that-does-not-exist` 返回 `404 {"detail":"Not found"}`。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-pages.json`：contract SHA-256 `3f4ceb68ed6e191de07e9511e427d41d00a070fe339a7ead798e8ddad781bcdc`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与 discovery 片比较：240 route registrations、OpenAPI、其他合同字段和 behavior snapshot 相同；只有 import graph/symbol inventory 改变。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors` 通过；锚点预检 382 entries、broken 0、MX9/MX134 是已知重复 literal。
- 未做 / 风险 / 阻塞：尚未跑 browser shortest-path gate、SSE cursor/reconnect/cancel 的最终 R03 组合验收、docs anchor check 或全量 Python。Provider canary、P10 install-start 和真实 vault 仍按既有授权边界不运行；历史真实 vault 误触数据未读回。
- 退出条件逐项结论：所有 240 个 probe route registrations 与前一片相同，OpenAPI 和 behavior snapshot 无额外差异；static/login/protected catch-all 已从 main 移出，catch-all order 与未知 API 404 通过；R03 尚待 browser、SSE 和最终文档门。
- 提交或未提交状态：未提交、未推送；`pages.py` 暂存满足 package/release-path gate；测试、文档和其余混合改动保持原状态。
- 下一步：按 R03 收口要求执行 browser gate，核实 Agent SSE cursor/reconnect/cancel 的现有或补充判据，重采最终合同，并运行 docs anchor/check 与相关 suite；通过后才进入 R04。


### DEV-20260929-047 — R03 退出门与合同复验

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R03、R01 合同台账、DEV-20260929-046；完成 static/login/catch-all 迁移后的最后验收。
- 改动范围与原因：补齐 R03 退出所需证据。未再改路由实现；将最终浏览器门、SSE 游标/断线/取消、未知 API 与 240 条路由合同复验结果记录为阶段结论。
- RED / GREEN：新增 Agent SSE route-level 判据先验证 `after` cursor 只重放后续持久事件，并在客户端断开后停止生成；Agent stream recovery/core cancellation 聚焦门通过。未知 API 集成判据仍确保 `/api/route-that-does-not-exist` 返回 404 JSON，不落入 SPA catch-all。
- 验证命令 / 环境 / 结果 / 证据：
  - R03 综合 Python 聚焦门（命令所列 30 个 router/API/domain/bootstrap/agent/release/probe suites，使用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard ...`）：**297 passed, 1 warning in 31.41s**，vaultguard clean。
  - `npm --prefix frontend run build`：通过（含 TypeScript 检查与 Vite build；保留既有大 chunk 提示）。`npm --prefix frontend run test:browser`：**98 passed**，在 throwaway vault 浏览器路径上验证 workspace 启动、static hashed assets、文稿/编辑器、SSE 断线重连与取消；没有调用真实 Provider。
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_http_agent_router.py tests/test_agent_stream_recovery.py tests/agent_runtime/test_core_service_flow.py::test_an_author_stop_on_a_core_turn_lands_as_canceled_once`：**13 passed in 16.39s**，vaultguard clean。
  - `.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-pages.json`：与 R01 当前报告对照，route core 精确相同 **240/240**，behavior snapshot 精确相同；唯一 OpenAPI 差异是预期 SSE 200 response 从 `application/json` 更正为 `text/event-stream`。模块/symbol inventory 的变化对应路由抽取。
  - `.venv/bin/python scripts/docs_anchor_check.py`：扫描 2814 个引用，OK 1956；不可验证 766、upstream missing/not vendored 40、上游同名符号 52。未将“不可验证”类别算作通过，结果未显示 broken-anchor 项。此前 P02 read-only anchor preflight 为 382 entries、broken 0。
  - `.venv/bin/python -m compileall -q backend` 与 `git diff --check HEAD` 通过。
- 未做 / 风险 / 阻塞：未运行全量 Python suite、P10 install-start、真实 Provider canary 或真实 vault 检查；这些不属于 R03 已授权退出门，且 vaultguard 隔离约束继续有效。浏览器构建仍有 Vite 大 chunk 提示。docs anchor checker 的不可验证/upstream 类别保留为未核实证据，不表述为全通过。
- 退出条件逐项结论：240 条 route core 无差异；OpenAPI 仅含计划内 SSE 媒体类型修复；行为快照相同；router 不反向导入 main mutable globals 的边界已由抽取与 release/router suites 覆盖；未知 API 404、真实浏览器主路径、SSE cursor/reconnect/cancel 已验证。R03 退出条件完成。
- 提交或未提交状态：未提交、未推送；所有既有暂存与工作树混合状态保留。
- 下一步：进入 R04 文稿用例及文件/SQLite 边界，先为 DocumentService operation ID 参数冲突、失败操作重用和 Agent `write_file` 的 journal/缓存失效路径补 RED 判据。


### DEV-20260929-048 — R04 片 1：文稿 operation journal 与 Agent write_file

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R04、合同台账 R01-G 与 DEV-20260929-047；先修复已存在 DocumentService journal 的参数/失败状态语义，再让 Agent 普通文稿写入复用该 owner。
- 改动范围与原因：`DocumentService._conditional_write` 现在用规范化完整参数生成 save args hash（路径、身份、正文、fingerprint/absent 前置、章节 revision、author），校验日志中的 path/hash；同 ID 的不同请求拒绝，`failed` 必须换新 ID，`running` 与 `outcome_unknown` 均拒绝盲重试。Applied replay 从日志结果读取已记录 fingerprint。`Agent _write_file` 删除直接文件写旁路，创建/替换/追加都经 DocumentService；把原始 tool args 指纹绑定 operation ID，使 create/append 的重试先命中 journal，不重复覆盖或追加，并保留服务层目录、身份、索引失效。
- RED / GREEN：新增 3 条判据先 **3 failed**：已 applied ID 改正文未拒绝、失败 create ID 在磁盘前置变化后可重新写、Agent create retry 在检查前置时失败而未重放日志。实现后新增 absent-precondition 差异和 append 不二次追加判据；既有同参重放与 interrupted/outcome_unknown 行为仍通过。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_document_workspace.py tests/agent_runtime/test_tool_gateway.py tests/test_chapters.py tests/test_story_revision_contract.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_agent_authorization.py tests/test_agent_contracts.py`：**206 passed, 1 warning in 7.19s**，vaultguard clean。
  - 更早的 RED focused command 对三条新判据报告 **3 failed**（符合预期），并准确复现上述问题；RED 输出记录于本轮执行。
  - `.venv/bin/python -m compileall -q backend`、`git diff --check HEAD` 通过；`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors`：382 entries，broken 0，MX9/MX134 两条既知重复 literal。
- 未做 / 风险 / 阻塞：R04 尚未收口。`ChapterDocumentAdapter` 与 `story_knowledge.update_note_tags` 仍有 `save_note` 文件写路径，Agent `apply_patch` 仍保留原子文件直写；需要在后续片段与章节 revision、候选/Story Commit 事务一起收敛。尚未做全量 Python 或 real-vault 检查；vaultguard clean，无真实 Provider。
- 退出条件逐项结论：Agent `write_file` 与 document save 共用 DocumentService 并保留幂等结果；参数冲突、failed、running/unknown 状态已拒绝不安全重放；R04 文件/SQLite 全失败窗口和其他 writer 收敛尚未完成。
- 提交或未提交状态：未提交、未推送；没有改动或重排原有暂存状态，其他混合 K/R 修改保持原样。
- 下一步：R04 片 2 审计并迁移 `apply_patch` 与章节正文写入；设计 DocumentService 与 ChapterDocumentAdapter 的单次 revision 更新、回调/Story Commit 原子性及创建失败恢复，再处理 tag batch writer。

### DEV-20260929-049 — R04 片 2：章节、Agent patch 与标签共用文稿写入

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R04、DEV-20260929-048 与文档写入旁路审计。
- 更正：DEV-048 将其聚焦命令结果录为 **206 passed**，该命令实际输出为 **207 passed**；此处保留原始记录并更正计数。
- 改动范围与原因：章节正文创建/更新经 `DocumentService.save_path`，文件、文稿身份、章节修订和 after-update 回调在同一 StoryStateStore 事务内提交；`ChapterDocumentAdapter` 的创建/更新接受稳定 operation ID 与原始参数指纹。章节 HTTP、review proposal、draft apply、semantic refactor 和 Agent `write_chapter` 使用稳定 ID。Agent `apply_patch` 删除原子直写，记录路径、find/replace 选择、输入 hash 与替换摘要，重试从文稿 journal 读回。单条 tag 更新和 tag batch 也委托 DocumentService；batch 有父 operation journal，保存 preview intent 与结果。`_TransactionConnectionProxy.close()` 改为不关闭外层事务实际连接，避免短连接清理提前终止包围章节保存/Story Commit 的事务。
- RED / GREEN：章节 create/update 与 Agent patch 三条新增判据先 **3 failed**；修复外层连接关闭问题后章节创建、章节更新、patch 重放和 Story Commit 失败补偿 **4 passed**。单条 tag 重放与 tag batch 重放在实现前 **2 failed**，实现后通过。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_document_workspace.py tests/agent_runtime/test_tool_gateway.py tests/test_chapters.py tests/test_story_revision_contract.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_agent_authorization.py tests/test_agent_contracts.py tests/test_agent_audit_remediation.py tests/test_agent_release_hardening.py::test_service_reconcile_proves_applied_write_chapter_and_records_one_commit`：**224 passed, 1 warning in 8.07s**，vaultguard clean。
  - 注入章节 create/update、draft apply 与 Story Commit 的定向 RED/GREEN 用例通过；本片未跑全量 Python 或浏览器门。
- 未做 / 风险 / 阻塞：R04 尚未收口。move/folder/trash/restore/import 的 operation ID 参数绑定及文件/SQLite 补偿边界、旧 notes/template/append hook 重试仍待审计。未触碰真实 vault、未调用真实 Provider。
- 退出条件逐项结论：章节、Agent patch、tag 正文写已复用唯一 writer；文件/章节元数据与 callback 的失败注入通过。本片未覆盖所有文件组织操作及最终 UI/浏览器复验，R04 不关门。
- 提交或未提交状态：未提交、未推送；保留原暂存和混合工作树状态。
- 下一步：参数绑定所有 operation 类型；将 move/trash/restore 与 SQLite journal result 纳入单事务，验证只在文件 token 未变时补偿；为 append、template 与旧 note hooks 补幂等重放，然后跑 R04 退出门。

### DEV-20260929-050 — R04 收口：operation 参数绑定与跨介质失败边界

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R04、DEV-20260929-049 与本片文件/SQLite 窗口审查。
- 改动范围与原因：save、move、folder move、trash、restore、import batch、tag batch 的 operation journal 均绑定规范化路径与请求参数；失败 ID 不能重用，running/unknown 不盲重试。文稿 replace、登记、章节修订、调用方 callback/Story Commit 和 applied journal result 现在同处一个 SQLite 事务；result journal 失败会回滚 SQL 并只在文件仍是本次写入时补偿。move/folder move/trash/restore 把记录变更与 applied result 纳入单事务；SQL 失败时以文件/目录 token 验证后补偿，无法证明未被外部改动则保留 `outcome_unknown`。旧 notes create/update、append、template 先按原始请求查询 journal，再运行时间戳或插件 hook；move/trash replay 不重复执行 share/plugin 副作用。`DocumentService` 是唯一文稿写入与恢复状态 owner；SQLite 与文件系统仍无物理原子提交，无法证明的中断保持 unknown 并阻止重试。
- RED / GREEN：不同 move/trash/restore/import 参数复用 ID 的 4 条判据先 **4 failed**；move、folder move、trash、restore 的 SQL 故障注入分别复现并修复文件回补/unknown 窗口；tag、timestamp append、note/template hook 重放先失败再通过。历史外部编辑会使 draft 与 delivery freshness 变 stale 的测试纳入最终门。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_document_workspace.py tests/agent_runtime/test_tool_gateway.py tests/test_chapters.py tests/test_story_revision_contract.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_narrative_director.py tests/test_http_workspace_router.py tests/test_agent_authorization.py tests/test_agent_contracts.py tests/test_agent_audit_remediation.py tests/test_agent_release_hardening.py::test_service_reconcile_proves_applied_write_chapter_and_records_one_commit`：**261 passed, 1 warning in 10.01s**，vaultguard clean。
  - `npm --prefix frontend run build`：typecheck/build/postbuild digest 通过；Vite 提示单个 JS chunk 1.126 MB，属于既有 bundle-size warning。
  - `npm --prefix frontend run test:browser`：**98 passed in 2.2m**，自启动临时 vault；其中文稿树导入/重命名/回收恢复、章节手改保存、autosave 外部冲突与 refresh recovery 通过。stub/no-provider 场景明确报 `provider_unavailable`，没有真实 Provider 调用。
  - 另行复跑 move 数据库失败补偿判据：**1 passed**，vaultguard clean。`save_note(` 仅留在 ChapterDocumentAdapter 的失败补偿 helper；Agent、tag 与正常章节正文路径没有直接文件写入。
- 未做 / 风险 / 阻塞：未跑全量 Python suite、真实 vault、真实 Provider、P02 mutation battery、安装布局证明；全链路 R09 门仍未执行。物理文件与 SQLite 不能组成单一原子事务：若 token 不匹配或中断状态无法判明，DocumentService journal 显示 unknown，操作者需先查看 operation 状态与文稿 fingerprint，再选择恢复方案；同 ID 重放会被拒绝。没有推送。
- 退出条件逐项结论：HTTP、Agent、章节与标签正文写共用 DocumentService；没有第二套正文保存事务。CAS、章节 revision/顺序、身份、缓存刷新、路径逃逸拒绝、跨项目隔离、import/trash/move/reconcile、故障补偿、unknown 与重复调用判据通过；browser workflow 通过。R04 **已收口**，未验证的全量/安装门留在 R09，不以此声称全项目验收。
- 提交或未提交状态：未提交、未推送；原暂存与混合工作树变更均保留。
- 下一步：进入 R05，按正典写入/提交 → 关系与时点/认知 → 图查询/上下文失效 → 历史与备份协作顺序纵切；先核对 K 修复证据链仍通过，保持原 schema owner 与项目隔离。

### DEV-20260929-051 — R05 片 1：设定候选正典写与 Story Commit 原子协调

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R05；DEV-20260929-050 的下一步；R05 判据“正典 + Story Commit + 派生失效原子性”。
- 改动范围与原因：`NarrativeStore.apply_setting_candidate` 原先在独立写入正典、作者 Markdown、候选 applied 状态后才创建 Story Commit；注入 commit 失败后留下半个已应用结果。现在以 immediate SQLite 事务重新读取并 CAS 候选状态，正典、来源 metadata、候选 applied 与 Story Commit 同一提交。`DocumentService` 增加 `before_finalize` 协调回调，使 Story Commit 失败发生在文稿 applied journal finalize 前并触发文件安全补偿；规则文档首次创建将模板和记录块合成一次 CAS replace。补偿由 fingerprint 限定，失败或中断无法证明时持久化候选 `outcome_unknown`、HTTP 返回 409、禁止盲目重放。普通文稿中断写入的既有异常形状保持不变。
- RED / GREEN：新增 Story Commit 故障注入先复现正典/候选/Markdown 残留；回补失败判据先复现未进入 unknown；HTTP unknown 映射先复现 400 而非 409。实现后 3 条新判据通过，另有成功提交快照/Markdown 和已解决候选重放拒绝判据通过。第一次全聚焦回归发现普通 DocumentService interruption 异常兼容变化；收窄包装到 `before_finalize` 协调后整组重跑通过。
- 验证命令 / 环境 / 结果 / 证据：
  - `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_narrative_director.py tests/test_story_knowledge.py tests/test_story_api.py tests/test_story_revision_contract.py tests/test_story_relationship_phases.py tests/test_document_workspace.py`：**213 passed, 1 warning in 8.94s**，vaultguard clean。
  - `.venv/bin/python -m compileall -q backend`：通过。
  - 以 stub durable job 完成候选 staging；没有调用真实 Provider。聚焦用例临时库位于 pytest temp directory，不访问真实 vault。
- 未做 / 风险 / 阻塞：未跑全量 Python、browser、真实 vault、真实 Provider、P02 mutation battery 或 install-start proof。跨文件与 SQLite 仍无物理原子提交；无法验证补偿时候选行变成 `outcome_unknown`，其 `author_message` 保留错误/operation 标识供作者核对；没有自动 reconcile 入口，作者需检查候选、对应 Story 规则文档和当前正典后另行处置。没有新增 schema 代次。
- 退出条件逐项结论：仅 R05 首片完成；候选正典/作者文档/Commit 的正常路径与 commit 失败回滚、unknown 阻断已覆盖。关系 phase/event/node/cognition、导航/图查询、上下文最终 manifest/fingerprint、history/backup 尚未完成，故 R05 不关门。
- 提交或未提交状态：未提交、未推送；保留原混合暂存与工作树状态。
- 下一步：审计 `story_state` 的关系阶段、事件、故事线节点与认知写入/查询边界，补充 revision/CAS 和事件关联节点版本判据；再按计划处理导航/图查询、上下文失效与历史/备份协作。

### DEV-20260929-052 — R05 片 2：抽出故事时点纯规则

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R05 的“大 Store 提取纯规则/查询/事务内协作者”要求；DEV-20260929-051 后续任务。
- 改动范围与原因：新建无数据库/文件/HTTP 依赖的 `backend/story_timeline_rules.py`，唯一实现 occurrence/origin/edge/node stage 词表、中文阶段别名、episode 左闭右开区间映射与冲突判定、thread-node stage 归一。`StoryStateStore` 继续作为兼容 facade 导出原常量与 helper 名称，并把纯规则错误映回 `StoryStateError`；SQL 查询、事务和 schema owner 没迁移。
- RED / GREEN：加入规则模块与 facade 行为判据后，模块尚不存在时先 **1 failed**；迁移后覆盖未知 ordinal 不参与定位、左闭右开边界、重叠、中文阶段别名与无效值错误映射。
- 验证命令 / 环境 / 结果 / 证据：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_relationship_phases.py tests/test_story_state.py`：**32 passed**，vaultguard clean。全量与 Browser 门未跑；无真实 Provider、无真实 vault、未新增 schema。
- 未做 / 风险 / 阻塞：这片仅抽纯规则，不覆盖并发事务、Store DDL owner、事件/关联节点版本联动，也不改变 K 行为。R05 尚未收口。
- 退出条件逐项结论：纯时点规则已从 Store implementation 抽出，外部 Store 导入/异常形状维持；R05 其他纵切仍未完成。
- 提交或未提交状态：未提交、未推送；保持原混合暂存与工作树。
- 下一步：为事件/节点和认知写入补 CAS/版本联动的故障与并发判据，随后处理导航/图查询、上下文最终 fingerprint/manifest、历史与备份。

### DEV-20260929-053 — R05 片 3：统一故事扩展 schema 初始化

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R05“schema 初始化、旧库升级与表登记保持单一所有者，读操作不得意外执行迁移”；DEV-20260929-052 后续审查。
- 改动范围与原因：新增 `backend/story_schema.py`，集中定义 narrative、review、durable job 扩展表及兼容性加列；唯一初始化入口由 `StoryStateStore._initialize` 调用。移除 `NarrativeStore`、`ReviewService`、`DurableJobService` 构造函数中的建表/迁移副作用。既有 schema version 不变，扩展表/列、索引及行形状保持兼容。
- RED / GREEN：新增“Store 初始化后扩展表已登记”和“服务构造不发 DDL”两条判据，改动前 **2 failed**（缺表、构造期 DDL），改动后均通过。
- 验证命令 / 环境 / 结果 / 证据：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_story_api.py tests/test_story_relationship_phases.py tests/test_story_events_and_threads.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_narrative_director.py tests/test_story_knowledge.py tests/test_review_api.py tests/test_review_backup.py tests/test_story_snapshot_extensions.py tests/test_backup_restore_gates.py tests/test_ai_jobs_rag.py tests/test_job_late_result.py tests/test_tool_scope_inventory.py tests/test_agent_audit_remediation.py`：**225 passed, 1 warning in 15.15s**，vaultguard clean。`.venv/bin/python -m compileall -q backend` 与 `git diff --check HEAD` 通过。一个先行命令误用了不存在的 `tests/test_story_cognition.py`，pytest 未运行测试；随后按实际文件名执行上述有效门。
- 未做 / 风险 / 阻塞：未跑全量 Python、前端、browser、真实 Provider、真实 vault、P02 mutation battery 或 install-start；留待 R09/对应阶段。此次无新 schema 代次；Store 首次创建/显式打开时仍执行既有幂等升级，业务服务构造与读取不再触发这些 DDL。没有推送。
- 退出条件逐项结论：review/jobs/narrative 扩展表的 DDL 与加列路径已统一由 StoryStateStore 初始化调用，服务构造期 DDL 消失；事件/节点/认知 CAS、导航查询、上下文最终 manifest/fingerprint、history/backup 协作未完成，R05 不关门。
- 提交或未提交状态：未提交、未推送；保留原混合暂存与工作树。
- 下一步：审查事件/节点和认知写入的版本推进、CAS 与关联事件节点同步，补具体失败/并发判据。

### DEV-20260929-054 — R05 片 4：事件与关联节点 CAS 联动

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R05“计划/已发生与事件关联节点版本同步、零行 CAS 拒绝”；DEV-20260929-053 下一步。
- 改动范围与原因：`StoryStateStore.update_event` 在 planned/occurred 变化时更新关联 thread node 的 occurrence、revision 与 updated_at。此前虽使用节点 revision 条件，但未检查 `rowcount`；零行同步会导致事件已提交而节点仍旧。现在节点 CAS 未命中抛 409 `StoryRevisionError`，由包围事件修改的 immediate 事务回滚事件和所有节点。
- RED / GREEN：SQLite trigger 注入让关联节点同步返回零行；修前测试未收到冲突（1 failed），修后断言事件/节点都回到 planned。成功路径覆盖同一事件下多个节点的 revision/updated_at 轮换，并拒绝用旧节点令牌写入。
- 验证命令 / 环境 / 结果 / 证据：R05 story/review/jobs/backup 与 Agent scope 回归命令（含 story state/API、关系阶段、事件线程、认知 API/scope、导航、narrative/knowledge、review、snapshot/backup、jobs、tool scope/remediation）**227 passed, 1 warning in 15.18s**，vaultguard clean。没有真实 Provider 或真实 vault。
- 未做 / 风险 / 阻塞：仍未跑全量 Python、前端/browser、real-provider、P02 battery 或 install-start；R09 对应门未执行。R05 其他上下文/graph/history 协作未闭合；没有 schema 代次变化或推送。
- 退出条件逐项结论：事件 occurrence 与关联节点版本更新现为 CAS 检查且同事务；知识其他 CAS/来源戳不变量已有既有 suites 覆盖。R05 尚需导航/图查询、上下文最终 fingerprint/manifest、history/backup 与整体退出复验。
- 提交或未提交状态：未提交、未推送；保留原混合暂存与工作树。
- 下一步：抽离导航/图查询的纯投影或查询协作者，核对作者目录与图 DTO 的项目隔离、revision 与 POV 过滤均由单一实现处理。

### DEV-20260929-055 — R05 片 5：图 DTO 纯投影与范围后截断

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R05 图查询、最终上下文需保持 K scope 同态；DEV-20260929-054 下一步。
- 改动范围与原因：新建无 I/O 的 `backend.story_graph_rules.build_story_graph`，Store 保持公开 `story_graph` 门面并提供项目范围行。POV `story_graph_for_scope` 现在在单一只读 SQLite 事务快照中读取节点/边并调用统一 `filter_records_for_scope`，之后才应用可见节点/边上限；隐藏边以 withheld 安全 stub 返回，不占可见边名额。可见结构边只保留两端均在选出节点里的项，避免投影返回悬空端点。
- RED / GREEN：边上限判据先复现：第一条隐藏关系占满 `edge_limit=1` 后，唯一可见关系被遗漏（1 failed）；纯 graph rule 独立导入判据在模块创建前 `ModuleNotFoundError`（1 failed）。实现后验证可见关系入图、隐藏边安全 stub、DTO 顺序/结构、已有 bounded graph 两跳与故事时点关系 phase 行为。
- 验证命令 / 环境 / 结果 / 证据：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_navigation.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_knowledge.py tests/test_agent_tool_scope.py`：**124 passed, 1 warning in 9.39s**，vaultguard clean。没有真实 Provider 或真实 vault。
- 未做 / 风险 / 阻塞：图投影仍读取完整 legacy DTO 后在范围判定后截断；该动作保持可见结果上限正确且共用单连接快照，但不是索引/分页型大图检索，性能容量留待 R09 同条件测量。事件/线程节点、认知范围行为由既有 suites 覆盖；R05 上下文最终 fingerprint、history/backup 协作未完成。未新增 schema 代次或推送。
- 退出条件逐项结论：基础 graph DTO 唯一纯组装实现已从大 Store 抽出；图范围判断发生于展示上限之前且单快照一致，Agent/API 共用 Store scope owner。R05 仍未完成。
- 提交或未提交状态：未提交、未推送；保留原混合暂存与工作树。
- 下一步：追踪 story context 对正文、Story Commit、关系/事件/节点、认知/披露及导航修订的依赖；建立“预览产生的 fingerprint/manifest 必须对应最终模型输入”的失效判据。

### DEV-20260929-056 — R05 收口：最终模型输入指纹与 history/backup 协作

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R05；DEV-20260929-055 下一步；判据要求 context fingerprint/manifest 对应最终模型输入。
- 改动范围与原因：`build_context` 现在计算并返回最终 UTF-8 `model_input` 的 SHA-256，并把它纳入 ContextBundle fingerprint；builder version 从 `0.4.1` 提至 `0.4.2`。Narrative candidate freshness 因而会检测来源 manifest 不变但最终 packer/适配器文本改变的情况，apply 同样拒绝 stale 候选。Agent 预览既有 bundle preparation 绑定保持；context manifest 继续由同一 `prepare_task_context` 产物构成。复核 history/commit、项目删除和 backup counted table 由既有扩展 schema、快照、project scope 与 backup registry 协作，不增加 schema 代次。
- RED / GREEN：新增“只改最终 `model_input`、不改 manifest 时 Narrative 候选应 stale”测试；实现前 freshness 返回 fresh（**1 failed**），加入 final-byte hash 后候选 stale 且 apply 拒绝。新增输出指纹与实际 UTF-8 输入相等的断言。
- 验证命令 / 环境 / 结果 / 证据：聚焦命令 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_story_api.py tests/test_story_relationship_phases.py tests/test_story_events_and_threads.py tests/test_story_cognition_api.py tests/test_story_cognition_scope.py tests/test_story_navigation.py tests/test_narrative_director.py tests/test_story_knowledge.py tests/test_context_prep_service.py tests/test_agent_history_scope.py tests/test_agent_tool_scope.py tests/test_story_snapshot_extensions.py tests/test_review_backup.py tests/test_backup_restore_gates.py tests/test_ai_jobs_rag.py tests/test_job_late_result.py tests/test_tool_scope_inventory.py tests/test_agent_audit_remediation.py`：**328 passed, 1 warning in 24.42s**，vaultguard clean。覆盖 schema init、CAS/历史、上下文/K10、scope、snapshot、项目表登记/删除与 ZIP restore。
- 未做 / 风险 / 阻塞：全量 Python、前端/browser、真实 Provider、真实 vault、完整 P02 mutation battery、install-start 留待 R09 或对应阶段；真实 Provider canary 未运行。图仍从 legacy 全量 DTO 读取，再做 POV filter 与 output limit，分页/索引容量由 R09 性能门判定。没有新增 schema 代次、提交或推送。
- 退出条件逐项结论：R05 候选正典/Commit、关系阶段/事件节点 CAS、纯图/时点规则、schema init、K scope 与双时点预览、最终模型输入 hash、旧记录/history/snapshot/project deletion/backup 回归均覆盖，**R05 收口**。R06 只推进首片。
- 下一步：进入 R06，核对唯一工具注册、schema/风险/审批与 scope 输入输出契约，再按读工具→写工具→任务/审批/SSE 宿主协调提取。

### DEV-20260929-057 — R06 片 1：Agent 工具依赖与参数 schema 契约

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 目标顺序第一段“共有参数/上下文/范围适配”；DEV-20260929-056 后续任务。
- 改动范围与原因：新增 `backend.agent_tool_contracts`，承载 `AgentToolContext`、`ToolDefinition`、access/handler/preview 类型；新增 `backend.agent_tool_schemas`，承载工具参数 Pydantic base、递归参数限额校验与全部参数模型。`backend.agent_tools` 兼容 facade 从两个模块导入并继续对外导出相同对象；授权判定、ToolLoopGuard、唯一 AgentToolRegistry、handler 与注册目录仍由既有模块负责。未改 JSON schema、审批策略、风险级别、可见性或运行协议。
- RED / GREEN：契约对象共享/兼容路径判据在新模块不存在时各 **1 failed**；拆分后 identity/字段顺序判据 **2 passed**。
- 验证命令 / 环境 / 结果 / 证据：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_contracts.py tests/test_agent_authorization.py tests/test_agent_contracts.py tests/test_agent_capability_integration.py tests/test_agent_context_binding.py tests/test_agent_context_budget.py tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_agent_workflows.py tests/test_agent_planning.py tests/test_agent_loop_guard.py tests/test_agent_bash_safety.py tests/test_tool_scope_inventory.py tests/agent_runtime/test_tool_gateway.py tests/agent_runtime/test_extensions_and_flows.py tests/agent_runtime/test_core_service_flow.py tests/agent_runtime/test_core_runner.py tests/agent_runtime/test_interaction_wire_contract.py`：**286 passed, 1 warning in 19.16s**，vaultguard clean。
- 未做 / 风险 / 阻塞：本片是 DTO/schema 归属调整，工具 handler、scope 公共适配层和 registry 本体仍集中在 `agent_tools`，R06 未收口。全量 Python/browser/installed-layout/真实 Provider 未运行；没有提交/推送，工作树已有暂存内容保持原样。
- 退出条件逐项结论：共用参数/context contract 有独立模块与 facade identity 检验；schema/risk/access/approval/tool inventory 和 runtime gateway suite 通过。本片完成，进入 R06 下一片。
- 下一步：用调用边界审查 read handlers 与共用 POV/scope projector，先拆只读工具组，并验证 registry、schema hash、结果大小及 scope 没有分叉。

### DEV-20260929-058 — R06 片 2：scope/path/context 与文件只读工具

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 “共有参数/上下文/范围适配 → 读工具”；DEV-20260929-057 下一步。
- 改动范围与原因：新增 `backend.agent_tool_workspace` 统一 workspace root/path 校验、`backend.agent_tool_scope` 统一 turn scope 解析，并令 `AgentService` 直接依赖 scope owner。新增 `backend.agent_tool_context` 放置当前上下文读取 handler；新增 `backend.agent_tool_files` 放置 list/read/search 文件 handler、UTF-8 与长度限制及项目文本/技能隐藏路径策略。`agent_tools` 保留既有名称和唯一注册 facade，通过薄 wrapper 把章节 scope verdict、`build_context` 注入给唯一 handler 实现。工具协议、workspace/path 错误、范围判定、隐私过滤顺序与输出字段未改。
- RED / GREEN：文件只读模块边界判据在模块不存在时 **1 failed**。context handler 移动使既有 20k payload budget 用例失败；补兼容 seam 判据后 contract 链接与 payload 用例 **2 failed**，注入式 wrapper 修复后 **6 passed**。workspace、scope、context identity 判据也在各自模块新增前观察到 RED，抽取后通过。
- 验证命令 / 环境 / 结果 / 证据：文件策略聚焦：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_contracts.py tests/test_agent_tool_scope.py tests/test_agent_context_scope.py tests/test_agent_context_budget.py tests/test_tool_scope_inventory.py`：**113 passed**，vaultguard clean。R06 组合：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_contracts.py tests/test_agent_authorization.py tests/test_agent_contracts.py tests/test_agent_capability_integration.py tests/test_agent_context_binding.py tests/test_agent_context_budget.py tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_agent_workflows.py tests/test_agent_planning.py tests/test_agent_loop_guard.py tests/test_agent_bash_safety.py tests/test_tool_scope_inventory.py tests/agent_runtime/test_tool_gateway.py tests/agent_runtime/test_extensions_and_flows.py tests/agent_runtime/test_core_service_flow.py tests/agent_runtime/test_core_runner.py tests/agent_runtime/test_interaction_wire_contract.py`：**290 passed, 1 warning in 19.57s**，vaultguard clean。`.venv/bin/python -m compileall -q backend` 与 `git diff --check HEAD` 通过。
- 未做 / 风险 / 阻塞：registry、proposal/write handlers 与 AgentService task/approval/SSE host 尚未拆，R06 未收口。全量 Python/browser/install/performance 留给 R09；真实 Provider 未运行，未触碰真实 vault。无提交/推送，保留工作树既有 staged/unstaged 状态。
- 退出条件逐项结论：共用 scope/path owner 与只读 handlers 已拆；旧 facade 注入 seam、handler registry、输出大小及 POV/项目文本过滤由现有 R06 回归验证。本片完成；R06 后续仍须写工具、审批/宿主协作与注册门面整理。
- 下一步：按 R06 目标片序梳理 proposal/write handlers，保留作者确认、Story Commit、CAS 与 operation journal，再进入任务/审批/SSE 宿主协调。

### DEV-20260929-059 — R06 片 3：Agent 工作区文件写工具

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 “读工具 → proposal/write tools”；DEV-20260929-058 下一步；R04 DocumentService 唯一文件/SQLite 协调边界。
- 改动范围与原因：`write_file`、`apply_patch` 及 preview handler 和直接章节正文写保护移至 `backend.agent_tool_files`。`agent_tools` 继续 re-export 旧 handler 名并保留 registry，仅以 wrapper 注入同一 `sha256_text`、`tool_args_hash`、`diff_preview` helper；操作仍调用 `DocumentService.save_path`、项目同一 StoryStateStore 和 operation journal。发现 workspace 与 notes roots 分开时 DocumentService 必须以经过路径解析的 workspace root 为文件根，否则会把工作区 patch 写进 notes root；两种 adapter 均统一用 `workspace_root(ctx)`。
- RED / GREEN：新增 split-root 写入判据：实现改动前 **1 failed**（目标文件未出现在 workspace）；既有 `test_workspace_write_is_atomic_and_patch_checks_expected_hash` 在 split-root apply_patch 路径也复现 `document not found on disk`。统一文件服务根后新判据和既有集成判据转绿。新文件 handler owner 判据在实现前 **1 failed**，迁移后 facade/module identity 通过。
- 验证命令 / 环境 / 结果 / 证据：聚焦 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_contracts.py tests/agent_runtime/test_tool_gateway.py tests/test_agent_rebuild.py::test_workspace_write_is_atomic_and_patch_checks_expected_hash tests/test_agent_tool_scope.py`：**107 passed, 1 warning in 6.30s**，vaultguard clean。全 R06 相关命令包含 Agent tool/auth/contracts/context/scope/workflows/planning/loop/bash/rebuild/durability/P08/release/skills/stream/history/memory/audit、`tests/agent_core`、`tests/agent_runtime`：**796 passed, 1 warning in 84.92s**，vaultguard clean。`.venv/bin/python -m compileall -q backend`、`git diff --check HEAD` 通过。
- 未做 / 风险 / 阻塞：Agent 故事候选/正典 proposal handlers、任务/审批/SSE 宿主协调与 registry facade 的后续整理未做，R06 未收口。全量 Python/browser/install/performance 归 R09；真实 Provider 未运行，未触碰真实 vault。无提交/推送，已有 staged/unstaged 改动保持原样。
- 退出条件逐项结论：文件工具仍由唯一 registry 注册；每次副作用仍过 DocumentService CAS/journal，章正文写保护和幂等结果恢复保留；split-root workspace root owner 已修复并覆盖。本片完成。
- 下一步：迁出故事 proposal/write handlers，先保留候选状态、作者批准、Story Commit 与回滚/unknown 语义，再迁 Agent task/approval/SSE host。

### DEV-20260929-060 — R06 片 4：故事变更 proposal staging

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 “proposal/write tools”；DEV-20260929-059 下一步；R05 提案/提交事务 owner。
- 改动范围与原因：新增 `backend.agent_tool_proposals`，承载 `_source_revision`、`_stage_typed_proposal`、实体/关系/事实/故事线/章节变更候选、语义重构与通用 story proposal handlers，以及对应字段归一 helper。`agent_tools` 继续从旧路径 re-export 相同 Python 函数对象；preview 共用同一组归一 helpers。该模块只写入作者可审候选，批准落正典、Story Commit、CAS、unknown 与补偿仍由原 gateway/Store/Review/Narrative/DocumentService 路径负责。
- RED / GREEN：新增 proposal handler 所有权判据在模块不存在时 **1 failed**；模块拆出后 identity 判据通过。第一次组合回归有 **1 failed**：章节候选 handler 引用了旧名 `_workspace_path`，修正到共享 workspace owner 后对应测试绿。R06 宽回归首跑 **838 passed / 1 failed**，第二次同命令 **839 passed**。
- 验证命令 / 环境 / 结果 / 证据：聚焦 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_contracts.py tests/test_agent_tool_scope.py tests/test_agent_workflows.py tests/test_story_relationship_phases.py tests/test_narrative_director.py`：**144 passed, 1 warning in 10.59s**，vaultguard clean。最终宽回归：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_contracts.py tests/test_agent_authorization.py tests/test_agent_contracts.py tests/test_agent_capability_integration.py tests/test_agent_context_binding.py tests/test_agent_context_budget.py tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_agent_workflows.py tests/test_agent_planning.py tests/test_agent_loop_guard.py tests/test_agent_bash_safety.py tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_p08_identity.py tests/test_agent_release_hardening.py tests/test_agent_skills.py tests/test_agent_stream_recovery.py tests/test_agent_history_scope.py tests/test_agent_memory.py tests/test_agent_memory_scope.py tests/test_agent_audit_remediation.py tests/test_tool_scope_inventory.py tests/test_story_relationship_phases.py tests/test_narrative_director.py tests/agent_core tests/agent_runtime`：**839 passed, 1 warning in 87.18s**，vaultguard clean。`.venv/bin/python -m compileall -q backend`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors`（382 条、坏锚点 0、既有重复 2）、`.venv/bin/python scripts/docs_anchor_check.py`（2818 锚点、OK 1962、坏引用 0）和 `git diff --check HEAD` 通过。
- 未做 / 风险 / 阻塞：proposal 之后的 task/approval/SSE 宿主协调、registry facade 拆分尚未开始，R06 未收口；R07–R09 未开始。全量 Python/browser/install/performance 属 R09。真实 Provider 未运行，未触碰真实 vault；没有提交/推送，保留既有 staged/unstaged 改动。
- 退出条件逐项结论：候选创建与正典应用分层，工具 owner 和原兼容调用面由身份测试核实；story/K 用例、范围、proposal durability 与 core/runtime 选定回归通过。本片完成。
- 下一步：拆 Agent task/approval/SSE host coordination，保持单循环、turn/request id 幂等、授权绑定、审批恢复、history/checkpoint 与事件投影，再评估唯一注册 facade 的薄化。

### DEV-20260929-061 — R06 片 5：Agent task、approval 与 SSE 宿主协调

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06“任务/审批/SSE 宿主协调”；DEV-20260929-060 下一步。
- 改动范围与原因：新增 `backend.agent_task_host.AgentTaskHost`，唯一持有当前 AgentService 的进程内 task/token maps、turn 去重、完成回收与 shutdown 宽限取消；`AgentService` 私有 `_tasks` / `_tokens` 仅返回同一 owner 字典的兼容视图。新增 `backend.agent_turn_order.AgentTurnOrder`，持有 project/session condition gates；queued-turn durable rows 仍由 AgentStore 读取。新增 `backend.agent_event_stream.AgentEventFanout`，持有 session-scoped bounded subscriber queues；队列只唤醒 SSE 重读 durable log，事件 public projection 继续走原 `public_event`。新增纯策略 `backend.agent_interaction_host.resolve_pending_decision`，归一 pending call 选择和 approval/question decision/event payload；交互 CAS、重复决定、attempt lineage、resume、持久事件与重新调度仍由 `AgentStore` / `AgentService` 原路径负责。
- RED / GREEN：四个新 owner 的 standalone contract tests 在模块不存在时依次为 **2、2、2、3 failed**；实现后 task host dedup/shutdown、turn ordering/cancel wake、fanout/project isolation/full queue、approval/question selection contracts 通过。初次组合运行暴露新 fanout 测试误假定 `turn_id` 会从 public projection 删除以及默认队列容量为 1；仅修正测试输入/预期，运行时代码保持与现有 `public_event` 和 1000 项队列一致。
- 验证命令 / 环境 / 结果 / 证据：Agent host、Durability、interaction expiry/wire、SSE recovery、release hardening、core service flow、tool scope/auth/context/workflows/planning/loop/bash/history/memory/audit、`tests/agent_core` 与 `tests/agent_runtime` R06 合并门：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_event_stream.py tests/test_agent_interaction_host.py tests/test_agent_task_host.py tests/test_agent_turn_order.py tests/test_agent_tool_contracts.py tests/test_agent_authorization.py tests/test_agent_contracts.py tests/test_agent_capability_integration.py tests/test_agent_context_binding.py tests/test_agent_context_budget.py tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_agent_workflows.py tests/test_agent_planning.py tests/test_agent_loop_guard.py tests/test_agent_bash_safety.py tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_p08_identity.py tests/test_agent_release_hardening.py tests/test_agent_skills.py tests/test_agent_stream_recovery.py tests/test_agent_history_scope.py tests/test_agent_memory.py tests/test_agent_memory_scope.py tests/test_agent_audit_remediation.py tests/test_tool_scope_inventory.py tests/test_story_relationship_phases.py tests/test_narrative_director.py tests/agent_core tests/agent_runtime`：**848 passed, 1 warning in 87.59s**，vaultguard clean。另一次组合启动/shutdown 回归含 `tests/test_bootstrap_runtime.py`：**90 passed, 1 warning in 22.33s**，vaultguard clean。`.venv/bin/python -m compileall -q backend`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors`（382 entries，stale 0，既有重复锚点 2）、`.venv/bin/python scripts/docs_anchor_check.py`（exit 0；2818 anchors：OK 1962、无从判断 764、upstream not vendored 40、upstream duplicate names 52、坏引用 0；无从判断未算通过）和 `git diff --check HEAD` 均通过。
- 未做 / 风险 / 阻塞：AgentService 的 durable lifecycle/apply/history/checkpoint 等剩余用例仍待按 R06 完整边界评估；注册 facade 尚未拆，R06 未收口。R07–R09 未开始。全量 Python/browser/install/performance 属 R09；真实 Provider 未运行、真实 vault 未触碰。无提交/推送，原混合暂存与工作树保留。
- 退出条件逐项结论：同会话唯一 turn task、request/idempotency/approval CAS 与 resume、shutdown unknown 恢复、事件 durable ordered replay 与 queue overflow、core/runtime 单循环/codec/checkpoint 均由现有组合回归覆盖；本宿主协调片完成，R06 阶段仍需最后整理注册 facade 并验证唯一 registry。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：检查并薄化 `agent_tools` 唯一 registry facade；保持旧 import 对象身份和公开工具清单、schema、授权/风险合同，然后按 R06 退出项复验。

### DEV-20260929-062 — R06 片 6：工具定义目录与兼容构造门面

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 注册门面；DEV-20260929-061 宿主协调片完成后进入单一注册元数据 owner。
- 改动范围与原因：新增 `backend.agent_tool_registry.build_story_tool_catalog`，唯一持有工具 name/description/schema/category/access/risk/approval/visibility/sequential/result-limit 注册元数据；定义顺序保持原样。`backend.agent_tools.build_story_tool_registry` 保留旧入口，只把显式 83 项 handler map 交给 catalog 并构造现有 `AgentToolRegistry` gateway。catalog 只导入 contracts/schema，不 import `agent_tools`，避免反向边。`MAX_CONTEXT_TOOL_RESULT_CHARS` 与 `MAX_STORY_RULES_TOOL_RESULT_CHARS` 同移到 catalog，旧 facade 仍导出这些名称。没有新增第二份 catalog、改 schema 或改变授权逻辑。
- RED / GREEN：registry owner/integration 判据在新模块不存在时 **1 failed**；提取后确认目录函数只在新模块定义、旧 facade 构造结果同名同序同定义。catalog 76 工具且名称唯一，原 `AgentToolRegistry` runtime gateway 类身份保持不变。
- 验证命令 / 环境 / 结果 / 证据：registry、授权、tool inventory、gateway、extensions 聚焦回归 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_registry.py tests/test_agent_tool_contracts.py tests/test_agent_authorization.py tests/test_agent_capability_integration.py tests/test_tool_scope_inventory.py tests/agent_runtime/test_tool_gateway.py tests/agent_runtime/test_extensions_and_flows.py`：**77 passed, 1 warning in 5.42s**，vaultguard clean。R06 组合门同 DEV-061 命令并加 `tests/test_agent_tool_registry.py`：**849 passed, 1 warning in 87.10s**，vaultguard clean。`.venv/bin/python -m compileall -q backend`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors`（382 entries、stale 0、既有同文锚点 2）、`.venv/bin/python scripts/docs_anchor_check.py`（exit 0；2818 anchors，OK 1962、无从判断 764、upstream not vendored 40、upstream duplicate names 52、坏引用/多处定义 0；无从判断未计为通过）、`git diff --check HEAD` 与 10 个新源码/测试文件尾空格扫描均通过。
- 未做 / 风险 / 阻塞：`AgentToolRegistry` authorization/journal gateway 仍在 `agent_tools`；story read/context-prep/memory/skills/command 与 narrative workflow adapters 也仍在该模块，不能称其为薄 facade。R06 尚未关闭；需继续按调用依赖拆剩余 handler owner，并用唯一 catalog 复核输入/输出限额、scope 与授权 contracts。R07–R09 未开始；真实 Provider/真实 vault 未运行。未提交、未推送，保留原 staged/unstaged changes。
- 退出条件逐项结论：工具注册唯一、76 个工具与公开库存/定义顺序相同、旧调用入口继续可用、注册模块没有反向 import，gateway/risk/approval inventory 回归通过；本注册元数据片完成。完整 R06 handler 组织仍未收口。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：按 owner 切分仍留在 `agent_tools` 的 story read/context prep 与 memory/skills/command/workflow handlers；先评估 scope helpers 的共享 callers，再逐片迁移，保持本片唯一 catalog 不变。

### DEV-20260929-063 — R06 片 7：Agent Skills 工具 adapter

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 handler 按类别拆分；DEV-20260929-062 确认 catalog 已唯一，继续整理剩余 `agent_tools` handlers。
- 改动范围与原因：新增 `backend.agent_tool_skills`，唯一持有 skill runtime 构造及 list/view/preview/manage adapter；直接依赖 `agent_tool_contracts`、`agent_tool_schemas`、`agent_tool_workspace`、`agent_tool_files` 与 `agent_skills` owner。`backend.agent_tools` 通过同对象 import 保留 `_skill_runtime` / 原 handler 符号，tool catalog 仍按显式映射绑定。项目技能的名称/正文隐藏、skipped/excluded 计数、内容截断、preview expected hash 与作者批准路径没有改变。
- RED / GREEN：skill handler owner identity 判据在 `agent_tool_skills` 缺失时 **1 failed**；实现后 facade/canonical module 对象身份通过。skills、scope、tool inventory、authorization 与 integration 聚焦组 **119 passed, 1 warning in 10.21s**，vaultguard clean。
- 验证命令 / 环境 / 结果 / 证据：R06 组合门（DEV-062 命令并新增 `tests/test_agent_tool_skills.py`）为 **850 passed, 1 warning in 87.39s**，vaultguard clean。`.venv/bin/python -m compileall -q backend`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors`（382 entries、stale 0、既有同文锚点 2）、`.venv/bin/python scripts/docs_anchor_check.py`（exit 0；2818 anchors：OK 1962、无从判断 764、upstream not vendored 40、upstream duplicate names 52、坏引用/多处定义 0；无从判断未计为通过）、`git diff --check HEAD` 和 12 个新源码/测试文件尾空格扫描均通过。
- 未做 / 风险 / 阻塞：`AgentToolRegistry` gateway 与 `agent_tools` 里的 story read/context-prep/memory/command/Git/narrative workflow handlers 仍待按 owner 整理；因此 R06 未关闭。R07–R09 未开始；真实 Provider/真实 vault 未运行。未提交、未推送，保留用户既有暂存与工作树状态。
- 退出条件逐项结论：Skills adapter 已有独立 owner 与旧符号对象身份证据；workspace 隔离、POV 隐藏、作者审批、hash/CAS、工具清单和 runtime 路径由组合回归覆盖。本片完成，R06 继续处理其余 handler owner 与最后兼容检查。
- 提交或未提交状态：未提交、未推送；无 stage、commit、push。
- 下一步：按共享范围 helper 的调用者先拆 story read/context preparation handlers；保留输出预算、history/manifest 绑定、被挡记录投影和 provider 隐私，不碰真实 vault。

### DEV-20260929-064 — R06 片 8：历史 scope 过滤 owner

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06“公共 policy、范围投影集中复用”；DEV-20260929-063 下一步与 scope/history 调用边界检查。
- 改动范围与原因：`backend.agent_tool_scope` 现在唯一持有 `scope_history_for_turn`、历史工具结果身份抽取、POV 正典认知投影和 `_judgeable`。`AgentService` 直接依赖该 owner；`agent_tools` 将原符号作为同对象兼容导出，故事读 handler 继续复用同一个 `_canonical_record_text` / `_judgeable`。历史 role/content/details 形状、工具调用配对、被挡占位、作者审计 action 与 Store 的项目/范围判定未改；更新两处历史文档的代码锚点指向新定义。
- RED / GREEN：新增 owner identity 测试在历史 scope 实现仍位于 `agent_tools` 时 **1 failed**（`agent_tool_scope.scope_history_for_turn` 缺失）；迁移后验证 service、scope owner、兼容 facade 指向同一 Python 函数对象。
- 验证命令 / 环境 / 结果 / 证据：聚焦范围/历史/上下文组：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope_owner.py tests/test_agent_history_scope.py tests/test_agent_tool_scope.py tests/test_agent_context_scope.py tests/test_agent_context_budget.py tests/test_agent_context_binding.py`：**110 passed**，vaultguard clean。R06 合并门（加 owner 测试）为 **851 passed, 1 warning in 88.92s**，vaultguard clean；警告是已存在的 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend`、P02 anchor preflight（382 项，stale 0，既有重复 2）、`git diff --check HEAD` 通过。`.venv/bin/python scripts/docs_anchor_check.py` 修正两条旧模块引用后退出 0：2818 anchors，OK 1962、无从判断 764、upstream not vendored 40、upstream duplicate names 52、坏引用/多处定义 0；“无从判断”未计为通过。
- 未做 / 风险 / 阻塞：`AgentToolRegistry` 授权/journal gateway 与 story read/context-prep、memory、command/Git、narrative workflow adapters 仍待评估/迁移，R06 未关闭。R07–R09 未开始；full Python/browser/install/performance 留待 R09；未运行真实 Provider，未触碰真实 vault。没有提交、推送或调整原混合暂存状态。
- 退出条件逐项结论：范围与历史过滤唯一 owner、AgentService 直连及旧工具 facade 同对象兼容出口已验证；工具注册/授权与 851 项相关回归保持。其余 handler 分类尚未结束，本片完成但 R06 继续进行。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：继续按调用者拆 story read 与 context-prep adapters，保留输出限额、最终输入 manifest/fingerprint、hidden record 投影与 provider 隐私边界。

### DEV-20260929-065 — R06 片 9：scope pagination 与 Agent memory read adapters

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06“范围投影集中复用、按工具类别迁 handler”；DEV-064 完成后检查 memory read handlers 与先判后切分页的依赖边界。
- 改动范围与原因：`backend/agent_tool_scope.py#_scope_window` 与 `_unique_withheld` 成为 scope owner 实现；`agent_tool_files` 保留去重 helper 的兼容出口。新增 `backend.agent_tool_memory.py`，唯一持有 `_memory_gate`、`_search_agent_memory`、`_get_agent_memory`；通过同一 scope owner 判引用、分页和 withheld，`AgentMemoryStore` 仍负责持久化及检索。旧 `backend.agent_tools` 导出同对象 handler/helper，tool catalog 不变。memory proposal 与 forget author-action handlers 留待写工具阶段。
- RED / GREEN：scope window 与 memory handler owner identity 新判据在模块迁移前 **2 failed**。迁移后的首轮聚焦组 **9 failed / 113 passed**，失败均为 memory adapter 缺 `_project_skill_material_hidden` 兼容别名导致的同一 `NameError`；补齐显式 alias 后聚焦组 **122 passed, 1 warning in 11.46s**，vaultguard clean。
- 验证命令 / 环境 / 结果 / 证据：R06 Agent/core/runtime/story 合并回归 **853 passed, 1 warning in 87.87s**，vaultguard clean；唯一 warning 为 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend`、P02 anchor preflight（382 项，stale 0，既有重复锚点 2）和代码变更时的 `git diff --check HEAD` 通过。`.venv/bin/python scripts/docs_anchor_check.py` exit 0：2819 anchors，OK 1964、无从判断 763、upstream not vendored 40、upstream duplicate names 52、坏引用/多处定义 0；无从判断未计为通过。
- 未做 / 风险 / 阻塞：R06 仍未关闭；story read/context-prep、memory propose/forget、command/Git、narrative workflow adapters 及 gateway 尚待按 owner 整理。R07–R09 未开始；full Python/browser/install/performance 留待 R09。真实 Provider 未运行、真实 vault 未触碰；未 stage/commit/push，保留原混合暂存状态。
- 退出条件逐项结论：scope pagination、去重与 memory read adapter 已单一归属；旧工具调用面、POV/unjudged 行为、工具 inventory 和 853 项组合回归保持。本片完成，R06 继续进行。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：沿既定序列拆 story-read/context-prep adapters，继续复用这里的 scope owner 和单一 prepared-context/manifest 实现。

### DEV-20260929-066 — R06 片 10：直接 story record getters

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 剩余 story read adapters；DEV-065 后续按 scope helper callers 继续拆读工具。
- 改动范围与原因：新增 `backend/agent_tool_story_reads.py`，唯一持有 entity、relationship、fact、thread 四类按 ID 直读 handler。单记录 `_record_verdict` / `_record_scope_details`、cognitive projection、safe scrub 与 withheld DTO 移入 `backend/agent_tool_scope.py`；`agent_tools` 以同对象导出保持旧 import 与 catalog handler identity。Store 的空 ID 判不动、项目隔离、作者/POV 两档、private 可见性、被挡/不存在模型同态、author audit 与 cognition projection 都沿用同一组 helper 实现。
- RED / GREEN：新增直接 story getter/module owner 与 scope helper 身份测试在 adapter module 不存在时 **1 failed**；迁移后确认四个旧 handler 符号、scope helpers 均和唯一 owner 对象相同。
- 验证命令 / 环境 / 结果 / 证据：聚焦 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope_owner.py tests/test_agent_tool_scope.py tests/test_agent_history_scope.py tests/test_agent_context_scope.py tests/test_agent_memory_scope.py tests/test_tool_scope_inventory.py`：**115 passed**，vaultguard clean。R06 Agent/core/runtime/story 组合门 **854 passed, 1 warning in 89.86s**，vaultguard clean；唯一 warning 是 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend` 通过。P02 预检最初指出 MX123 getter 单条范围 mutation 锚点仍指旧 `agent_tools.py`；目标迁到 `backend/agent_tool_scope.py` 后 382 entries stale 0、既有 duplicate 2。`.venv/bin/python scripts/docs_anchor_check.py` exit 0：2819 总数，OK 1964、无从判断 763、上游未 vendored 40、上游多处同名 52，坏引用/重复定义 0；`git diff --check HEAD` 通过。
- 未做 / 风险 / 阻塞：R06 未收口；story list/search/context-prep、memory propose/forget、command/Git、narrative workflow handlers 及授权/journal gateway 仍需按 owner 拆分/判定是否保留 facade。R07–R09 未开始；full Python/browser/install/performance 留 R09。真实 Provider 未运行、未触碰真实 vault；未 stage/commit/push，保留混合暂存。
- 退出条件逐项结论：四类 direct getter 的 scope/投影 helpers 与 handler 均有单一实现；兼容 import、private/no-viewer/scope behavior 与 854 项组合回归通过。本片完成，R06 仍进行中。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：拆 story 列表/搜索与上下文 preview adapters，保持先判后切、context bundle/manifest/fingerprint 和 scope withholding 同源。

### DEV-20260929-067 — R06 片 11：共享范围结果过滤 adapters

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 共有范围适配；DEV-066 后续将留在 facade 的过滤策略抽到单一 adapter owner。
- 改动范围与原因：新增 `backend/agent_tool_scope_filters.py`，唯一持有 `_scope_partition`、模型侧 direct-lookup 同态投影、withheld 审计分离、自由文本剔除、树/列表/嵌入 JSON/差分过滤及对应记录类型表。所有过滤继续复用 `agent_tool_scope` 的 `_judgeable`、`_record_verdict`、历史记录身份抽取、先判后切和 withheld 去重；认知投影仍使用 `scope_projection`，审计章节映射仍使用 `ReviewService`。`agent_tools` 只重导出相同函数对象，运行时网关/handler 合同没有新策略副本。
- RED / GREEN：owner identity 判据在新模块缺失时 **1 failed（ImportError）**；抽取后迁出与 facade 导出的 9 个范围入口全部是同一函数对象。
- 验证命令 / 环境 / 结果 / 证据：scope/history/context/memory/inventory 聚焦组 **116 passed**，vaultguard clean；R06 Agent/core/runtime/story 组合回归 **855 passed, 1 warning in 87.52s**，vaultguard clean。唯一 warning 为 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend` 与 `git diff --check HEAD` 通过。P02 `--check-anchors` 首次暴露 MX124/MX136/MX137 仍指旧 facade；目标改到新 owner 后 **382 entries stale 0，既有 duplicate 2（MX9/MX134）**。旧文档引用更新到当前定义 owner 后，`.venv/bin/python scripts/docs_anchor_check.py` exit 0：2818 总数，OK 1963、无从判断 763、上游未 vendored 40、上游多处同名 52，坏引用/重复定义 0。
- 未做 / 风险 / 阻塞：本片只归属共享 scope adapter，不改变过滤决策、可见字段、author audit 或 tool catalog。R06 未收口；story list/search/context-prep、memory proposal/forget、command/Git、narrative workflow handlers 与 gateway owner 仍待处理。真实 Provider 未运行、真实 vault 未访问；未 stage/commit/push，保留混合暂存。
- 退出条件逐项结论：公共过滤策略仅一份实现；`agent_tools` 兼容导出仍为同对象；范围相关聚焦与 Agent/core/runtime/story 组合回归通过。本片完成，R06 继续进行。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：迁出 `_context_bundle` 与 story search/context preview handlers，保留一次准备、manifest/fingerprint 与工具范围投影的绑定。

### DEV-20260929-068 — R06 片 12：story context/search adapters

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 读工具；DEV-067 已拆出共用范围结果过滤 owner，本片归位 context bundle 与其检索/预览 handlers。
- 改动范围与原因：`backend/agent_tool_context.py` 新增持有 `_arg_or_turn`、`_arg_list_or_turn`、`_context_bundle`、`_preview_story_context`、`_search_story`、`_search_story_context`。两类检索继续分别复用 `agent_tool_scope` 先判后切与 `agent_tool_scope_filters` 统一过滤；context bundle 继续只从显式参数/当前 turn snapshot 解析输入，输出 manifest、fingerprint、scope 与预算仍由既有 `build_context` 生成。`agent_tools` 通过同对象导入保留旧 handler、参数 helper 与目录接线；`_get_current_context` 的 facade wrapper 及测试注入 seam 保留。
- RED / GREEN：context/search owner identity 判据在迁移前 **1 failed（模块缺少 `_arg_or_turn`）**；抽取后 6 个 helper/handler 的 facade 与 owner identity 全部通过。
- 验证命令 / 环境 / 结果 / 证据：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope_owner.py tests/test_agent_tool_scope.py tests/test_agent_context_scope.py tests/test_agent_context_budget.py tests/test_tool_scope_inventory.py`：**113 passed**，vaultguard clean。R06 Agent/core/runtime/story 组合门：**856 passed, 1 warning in 88.30s**，vaultguard clean；唯一 warning 是 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend`、`git diff --check HEAD`、P02 `--check-anchors`（382 项 stale 0、既有重复 2）通过。`docs_anchor_check.py` exit 0：2818 总数，OK 1963、无从判断 763、上游未 vendored 40、上游多处同名 52，坏引用/重复定义 0。
- 未做 / 风险 / 阻塞：未改变 context policy、最终模型输入准备、预算、RAG 结果字段、scope withheld、工具 schema/risk/approval 或 provider 调用。R06 仍未收口；story list/direct reads、memory proposal/forget、command/Git、narrative workflow handlers 和 gateway 仍待归位/收口。真实 Provider 未运行、真实 vault 未访问；未 stage/commit/push，保留混合暂存。
- 退出条件逐项结论：context bundle 与 story context/search handler 均有单一 adapter owner；旧 facade 对象身份、准备产物绑定、scope 过滤及组合回归通过。本片完成，R06 继续进行。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：按统一 scope/pagination owner 迁出 story list/read 与 report handlers；保持审计记录、章节正文和叙事交付物的范围投影原样。

### DEV-20260929-069 — R06 片 13：story list/read/report adapters

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 读工具；DEV-068 完成 context/search adapter，本片将其余只读 story tools 按类别归位。
- 改动范围与原因：扩展 `backend/agent_tool_story_reads.py`，持有 project/rules、semantic query、audit/finding/commit、chapter/entity/relationship/fact/thread、graph/diagnostics/proposals、narrative card/run/candidate/delivery 及 chapter body 读取 handlers；另持有共用 `_narrative_store` adapter。`backend/agent_tool_scope` 新增共用 `_sliced` 和 `_chapter_verdict`，`agent_tools` 以兼容 import 导出。为保留旧 facade 的测试/注入缝，`_get_story_rules` 和 `_list_story_findings` 在 facade 留薄 wrapper，传入原模块级 reader/audit lookup；实际读取、范围与 DTO 逻辑只有新 owner 一份。
- RED / GREEN：read-handler owner 与 scope-pagination owner 判据在迁移前 **2 failed**（owner 未定义 `_get_story_project`、scope 未定义 `_sliced`）；迁移后全部通过，31 个故事 read handlers 与 scope helpers 的 facade identity 可核。
- 验证命令 / 环境 / 结果 / 证据：scope/context/history/memory/inventory/审计修复聚焦组 **132 passed**，vaultguard clean；R06 Agent/core/runtime/story 组合门 **858 passed, 1 warning in 88.01s**，vaultguard clean，warning 为 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend`、`git diff --check HEAD` 与 P02 `--check-anchors`（382 项 stale 0，既有 duplicate 2）通过；文档锚点重定位后的全量结果待复核。
- 未做 / 风险 / 阻塞：tool catalog / schema / risk / approval 未变；范围裁剪、author audit、章节内容与 report payload 仍复用原路径。R06 仍未收口；memory proposal/forget、command/Git、narrative workflow handlers 和 gateway 还需拆分/判定。真实 Provider 未运行、真实 vault 未访问；未 stage/commit/push，保留混合暂存。
- 退出条件逐项结论：story read/list/report handler 实现已有类别 owner；旧 imports 与两个依赖注入 seam 保持；工具 inventory 和组合回归通过。本片完成，R06 继续进行。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：迁 memory proposal/forget author-action adapters，再拆 command/Git subprocess policy；narrative workflow 与 authorization/journal gateway 保持后续独立审查。

### DEV-20260929-070 — R06 片 14：Agent memory author-action adapters

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 proposal/write tools；DEV-069 story reads 收口后，按 handler category 继续整理 memory author actions。
- 改动范围与原因：将 preview-propose、propose、preview-forget、forget 四个 Agent memory handlers 搬入 backend.agent_tool_memory，agent_tools 只同对象导出。候选仍携带原 session/turn 来源引用并保持 candidate 状态；幂等键仍由当前 tool-call ID 优先、缺失时使用原 suffix。forget preview 仍校验 expected revision，批准后 delete 再由 memory store 做 CAS。共享 _agent_idempotency_key 移入 backend.agent_tool_contracts，供不同 write adapters 复用；原 facade 导入同一函数对象。catalog schema/access/risk/approval、gateway 与 journal 未改变。
- RED / GREEN：新增 memory-write owner 判据在模块尚未定义该 handler 时 1 failed（AttributeError）；迁移后四个 preview/handler 与 facade identity 通过，并核验 idempotency helper 的旧入口身份。
- 验证命令 / 环境 / 结果 / 证据：聚焦 pytest 命令（vaultguard）：48 passed, 1 warning in 2.30s，具体文件为 test_agent_tool_scope_owner、test_agent_memory、test_agent_memory_scope、test_agent_authorization、test_agent_tool_contracts。R06 Agent/core/runtime/story 合并门：858 passed, 1 warning in 87.67s，vaultguard clean；warning 为现存 Starlette/AnyIO BlockingPortal 弃用提示。compileall、git diff --check HEAD、P02 --check-anchors（382 项 stale 0、既有同文重复 2）通过。全量 docs_anchor_check.py 待本片文档同步后复核。
- 未做 / 风险 / 阻塞：候选仍需作者激活，forget 保持审批、revision 检查和不可逆风险；gateway 授权/journal 没有绕行。R06 尚余 command/Git、narrative workflow、authorization/journal gateway 复核。真实 Provider 未运行、真实 vault 未访问；未 stage/commit/push，原混合暂存与工作树保留。
- 退出条件逐项结论：memory read 与 author-action handlers 现在归同一个类别 adapter；旧 imports、tool inventory、幂等键、approval/CAS 行为保持。command/Git 和 workflow 仍留在 facade，故 R06 不关闭。
- 提交或未提交状态：未提交、未推送；无 stage、commit、push 操作。
- 下一步：将 command allowlist/process 生命周期和 Git status/diff scope 过滤迁到独立 commands adapter，再核对 _get_agent_runtime、preview 与 legacy helper exports。

### DEV-20260929-071 — R06 片 15：command/Git adapters

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 工具类别拆分；DEV-070 后继续处理 facade 中的 command allowlist、process 生命周期和 Git scope 读取。
- 改动范围与原因：新增 `backend.agent_tool_commands`，唯一持有命令策略常量、workspace/Git argv 验证、受限进程环境、输出截断与执行、超时/取消、bash preview/run/runtime adapter，以及 Git status/diff 路径解析和 scope 过滤（见 `backend/agent_tool_commands.py#_run_bash`、`#_git_status`、`#_git_diff`）。`backend.agent_tools` 导入同一对象，保持旧 helper、常量与 catalog 调用入口；完整 identity 用例覆盖迁出的 helpers 与策略常量。Direct argv allowlist、工作区边界、输出上限、取消/超时和章节级状态/差异过滤语义未改变。P02 MX127 锚点随 `_filter_git_status_by_scope` 搬迁更新；6 个旧文档锚点已改为当前 owner。
- RED / GREEN：command/Git owner identity 判据在目标模块不存在时先 **1 failed（ImportError）**；迁移后，全部迁出名称与 facade 均为同一对象。为核实兼容 helper/常量面，扩充 identity 矩阵后聚焦回归仍通过。
- 验证命令 / 环境 / 结果 / 证据：command/Git、安全、scope、gateway 聚焦组 **177 passed, 1 warning in 11.64s**，vaultguard clean；R06 Agent/core/runtime/story 组合门 **859 passed, 1 warning in 88.17s**，vaultguard clean。唯一 warning 是现存 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend` 与 `git diff --check HEAD` 通过；P02 `--check-anchors` 为 382 条 stale 0、既有重复 2（MX9/MX134）；`.venv/bin/python scripts/docs_anchor_check.py` exit 0：2819 anchors，OK 1964、无从判断 763、upstream not vendored 40、upstream duplicate names 52、越界/缺符号/重复定义 0。无从判断未计为通过。
- 聚焦命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope_owner.py tests/test_agent_bash_safety.py tests/test_agent_release_hardening.py tests/test_agent_tool_scope.py tests/test_agent_tool_contracts.py tests/test_agent_rebuild.py tests/agent_runtime/test_tool_gateway.py`。
- R06 组合命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_event_stream.py tests/test_agent_interaction_host.py tests/test_agent_task_host.py tests/test_agent_turn_order.py tests/test_agent_tool_contracts.py tests/test_agent_authorization.py tests/test_agent_contracts.py tests/test_agent_capability_integration.py tests/test_agent_context_binding.py tests/test_agent_context_budget.py tests/test_agent_context_scope.py tests/test_agent_tool_scope.py tests/test_agent_workflows.py tests/test_agent_planning.py tests/test_agent_loop_guard.py tests/test_agent_bash_safety.py tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_p08_identity.py tests/test_agent_release_hardening.py tests/test_agent_skills.py tests/test_agent_stream_recovery.py tests/test_agent_history_scope.py tests/test_agent_memory.py tests/test_agent_memory_scope.py tests/test_agent_audit_remediation.py tests/test_tool_scope_inventory.py tests/test_story_relationship_phases.py tests/test_narrative_director.py tests/test_agent_tool_registry.py tests/test_agent_tool_scope_owner.py tests/agent_core tests/agent_runtime`。
- 未做 / 风险 / 阻塞：工具 schema/inventory/授权风险档未改。`AgentToolRegistry` 的 authorization/journal gateway 与 narrative workflow handlers 仍在 `agent_tools`，需继续审查是否保持唯一 gateway、无绕行并归位 workflow owners；R06 未关闭。真实 Provider 未运行、真实 vault 未访问；未 stage/commit/push，保留混合暂存与工作树。
- 退出条件逐项结论：command/Git policy 与 handler 有单一 owner，旧 import/helper/常量对象身份与 859 项组合回归通过；gateway 与 narrative workflow 尚待审查，故本片完成但 R06 继续进行。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：迁出 narrative workflow author-action handlers，继续保持候选/审计/交付均 staged/reviewable；之后独立核验 authorization/journal gateway 与工具授权无旁路，再判断 R06 退出。

### DEV-20260929-072 — R06 片 16：narrative workflow adapters 与 gateway 退出复核

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R06 的 proposal/write adapters、唯一目录与无授权旁路退出条件；DEV-071 完成 command/Git owner 后处理最后一组叙事工作流 handlers，并复核 gateway 边界。
- 改动范围与原因：新增 `backend.agent_tool_narrative_workflows`，唯一持有 card set 更新、叙事/设定任务创建与执行、draft/setting 候选暂存、story audit/delivery、narrative output 读取及 `ask_story_direction` handlers（例如 `backend/agent_tool_narrative_workflows.py#_create_story_narrative_run`、`#_run_story_narrative`、`#_create_story_audit`）。候选仍只进入待作者审阅状态；Agent 不直接调用嵌套 provider，执行仍经 `StoryJobWorker` 的 durable lease/result 路径。`agent_tools` 对旧 handler names/常量保持同对象导出；`_run_story_narrative` 保留薄 facade wrapper，将可替换的 worker factory 注入 owner 实现，以维持现有调用/测试 seam。`_draw_cards` 继续指向同一故事方向适配器。
- RED / GREEN：narrative workflow owner identity 判据在模块缺失时 **1 failed（ImportError）**；迁移后其余 handler、alias、`SCOPE_AUDIT_KEY` 与 owner 同对象，run handler 实现由 facade 的 `_run_story_narrative_impl` 指回 owner。原 worker 注入回归保持通过。
- gateway / catalog 退出复核：产品路径中 `AgentService` 是 `build_story_tool_registry` 的唯一 backend caller；catalog 仅由 `agent_tool_registry.build_story_tool_catalog` 构建，`test_agent_tool_registry.py` 核对 76 个唯一工具名及完整 definitions。只有 `AgentToolRegistry._invoke_definition` 调用 handler；授权判定先于写入，审批绑定核 exact args hash，preview/operation journal 使用 lease/CAS 并显式处理 stale、applied、failed、timed-out/unknown。typed proposal 的 Story Commit finalizer 只在定义显式开启 `auto_commit_on_approval` 且存在 journal operation ID 时执行；自动提交目标限定在唯一目录中要求审批的 typed story proposal。直接工具路由仍由 HTTP 契约拒绝。授权、durability、catalog、proposal apply 与无绕过回归均通过。
- 验证命令 / 环境 / 结果 / 证据：workflow/scope/catalog/authorization 聚焦组合 **205 passed, 1 warning in 11.00s**，vaultguard clean；R06 Agent/core/runtime/story 组合门 **860 passed, 1 warning in 86.78s**，vaultguard clean。唯一 warning 是现存 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend`、`git diff --check HEAD`、P02 `--check-anchors`（382 项 stale 0、既有重复 2）通过。`.venv/bin/python scripts/docs_anchor_check.py` exit 0：2820 anchors，OK 1965、无从判断 763、upstream not vendored 40、upstream duplicate names 52、越界/缺符号/重复定义 0；无从判断不计为通过。
- 未做 / 风险 / 阻塞：R06 退出门所列的工具 inventory、schema/风险/审批目录、授权/恢复/unknown、历史与范围、stub Provider 网关路径均由聚焦组合覆盖；R09 的全量 Python/browser/install/performance 门仍待后续阶段。真实 Provider 未运行、真实 vault 未访问；未 stage/commit/push，用户原混合暂存和工作树保留。
- 退出条件逐项结论：工具注册仍唯一且 76 项目录合同保持；旧 imports/adapter seams 可用；授权与 operation journal 只有一个 gateway，HTTP 无 direct-tool bypass；全部 R06 Agent/core/runtime/story 组合门 **860 passed**。R06 已收口，下一阶段按顺序进入 R07。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：R07 先审项目创建/选择/删除、ProjectContext registry cache 生命周期与 project_id/vault 隔离，再按计划处理设置、备份恢复、分享/导出/附件与临时文件。

### DEV-20260929-073 — R07 片 1：项目 lifecycle service 与删除路径边界

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R07 项目创建/选择/删除与 registry cache 生命周期；R06 收口后按 R07 首个依赖片处理项目用例边界。
- 改动范围与原因：新增 `backend.project_service`，集中持有项目 list/create/delete/claim 用例；`backend.http.routers.projects` 保留 HTTP 参数和 `StoryStateError` 转换，调用同一服务函数。删除继续先校验确认与路径、再事务删除项目数据库行、清理 project notes/trash/deliveries、失效文稿 scan cache，最后只 discard 对应的 `(vault_root, project_id)` context。新增逐层路径验证：`.storyide`、`projects`、`trash`、`deliveries` 或项目目录任一现存父级为符号链接/非目录时在数据库删除前拒绝，避免 `resolve()` 把 vault 外目录当成可信根；模块和旧 route handler 的业务输出不变（见 `backend/project_service.py#delete_project`、`#_project_storage_path`、`backend/project_context.py#ProjectContextRegistry`）。
- RED / GREEN：项目 lifecycle service owner 判据在模块不存在时 **1 failed（ImportError）**。新增 3 个符号链接父目录用例（projects、trash、deliveries）在修复前均 **failed**：旧路由返回 200 并删掉临时外部目录中的 sentinel 文件；改后均拒绝，外部文件和项目记录保留。cache owner 用例验证同 project ID 在不同 vault 得到不同 store、discard 一个 cache entry 不影响同 vault 其他项目或另一 vault。
- 验证命令 / 环境 / 结果 / 证据：项目/service/deletion/API 聚焦命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_project_service_owner.py tests/test_project_deletion_gates.py tests/test_project_entry.py tests/test_http_projects_router.py tests/test_story_state.py::test_project_catalog_can_create_and_open_isolated_projects tests/test_story_state.py::test_project_catalog_can_delete_named_project_without_touching_default tests/test_story_api.py::test_story_api_can_create_and_open_a_project tests/test_story_api.py::test_story_project_catalog_keeps_implicit_default_unclaimed_until_author_claims_it tests/test_story_api.py::test_project_document_roots_are_isolated tests/test_story_api.py::test_project_document_indexes_are_isolated`：**33 passed, 1 warning in 2.39s**，vaultguard clean。唯一 warning 是现存 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend` 与 `git diff --check HEAD` 通过；P02 锚点预检 382 项、stale 0，既有重复锚点 2；文档锚点扫描 2828 anchors（OK 1973、无从判断 763、上游未 vendored 40、上游同名 52；未发现越界/缺符号/重复定义）。
- 未做 / 风险 / 阻塞：本片不改 StoryStateStore deletion transaction、项目 ID 格式、share token、备份格式或跨项目安装设置语义；备份/恢复、分享/导出/附件/临时文件仍是 R07 后续片。真实 Provider 未运行、真实 vault 未访问；未 stage/commit/push，原混合暂存与工作树保留。
- 退出条件逐项结论：项目 lifecycle route/service 单一归属、跨 vault cache key 与 selective discard 有判据，常规删除输出、项目记录/文件清理和现有项目隔离保持；3 个 vault 外符号链接路径在 DB 写入前失败并保全外部数据。本片完成，R07 继续进行。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：处理安装级/项目级设置与项目备份/恢复服务边界，保持 global settings 不随项目删除，证明旧 ZIP 到新目录和当前 ZIP 都能通过产品读法恢复。

### DEV-20260929-074 — R07 片 2：项目备份服务与恢复路径边界

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R07 项目备份/恢复、安装级凭据隔离与拒绝越界恢复目标；承接 DEV073 项目生命周期服务。
- 改动范围与原因：新增 `backend.project_backup_service`，将 runtime/project 解析、vault 内备份目标检查、恢复名称校验及低层 ZIP service 调用从 `story_workflows` 路由移出。路由保留请求读取和错误映射。恢复逐层检查 `.storyide/restored-projects` 的既有父路径，拒绝符号链接与非目录，并以 vault root 校验最终 target；避免旧逻辑同时 `resolve()` restore root/target 后只做二者相互包含，导致整棵父目录被链接到 vault 外时仍返回 200 并发布恢复文件。低层 `backend.story_backup` ZIP manifest、schema/count/checksum、legacy restore、delivery file map 与 run/job unknown 状态语义不变。
- RED / GREEN：服务 owner 测试在模块未建立时 **1 failed（ModuleNotFoundError）**。API 回归将 `.storyide/restored-projects` 指到临时 vault 外目录；旧路由 **200** 并向外部目录发布，断言失败；新服务拒绝请求，外部目录未出现 restore target，symlink 保留。只用 pytest 临时目录，没有访问真实 vault。
- 验证命令 / 环境 / 结果 / 证据：新 owner/边界、HTTP workflows、review backup API、backup restore gates：**31 passed, 1 warning in 2.13s**，vaultguard clean；备份/恢复跨模块（backup gates、review backup、Agent memory、story navigation/phases/revision、DocumentService backup cases）：**57 passed, 166 deselected, 1 warning in 3.19s**，vaultguard clean。`.venv/bin/python -m compileall -q backend`、`git diff --check HEAD` 通过；P02 382 项 stale 0，既有同文重复 2。DEV073 已完成文档锚点检查；本片文档最终扫描待本条同步后运行。
- 未做 / 风险 / 阻塞：provider 凭据仍由安装级 `provider_credentials`/环境处理；project ZIP 仅保留模型/provider 选择等非秘密设置，并保留现有归档清单和跨项目隔离证明。本片没有接触真实 vault/Provider，也没有提交或推送；共享 export 临时文件、附件路径与安装级 settings 归属仍在 R07 后续。
- 退出条件逐项结论：backup route 不直接依赖 ZIP 实现；API 目标仍须为 vault 内新/空目录，且现存恢复父路径不可由 symlink 指向外部；当前/legacy ZIP 和产品读法恢复相关回归通过。该片完成，R07 继续进行。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：审计 global model/RAG settings 与 provider credentials 的安装级所有权，再处理 share/export/attachments 和 archive temp lifecycle。

### DEV-20260929-075 — R07 片 3：设置边界、附件写入与归档临时文件

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R07 全局设置、provider 凭据、分享/导出、附件与临时文件职责；承接 DEV073–074。
- 改动范围与原因：新增 `backend.attachment_service`，承接项目 notes 内附件/绘图写入；`backend.http.routers.workspace` 调它，`backend.utils.save_uploaded_image` 保留兼容 facade。旧路径验证发生在 `mkdir` 之后：符号链接或 `..` 越界虽拒绝正文写入，却会先在 vault 外创建 `_attachments`；现改为先验证最终目录，再创建目录并复核目标。新增 `backend.archive_service`，持有压缩格式集合、归档临时文件名、下载文件创建和 startup sweep；main 的旧 `_sweep_stale_archives` 保留薄兼容入口。归档名携带 owner PID；启动 sweep 只删除超过一小时且 owner 已退出/旧格式无 owner 的文件，避免另一实例删除仍在服务中的慢下载。响应正常发完仍由 `FileResponse` background task 清理。设置审计确认模型/RAG 非秘密配置以 `__global__` 行跨项目共享，`ai`/`story_rag` 持有配置逻辑，provider key 由 `provider_credentials` 管理；项目删除保留全局 provider/model 设置，ZIP 保存配置选择但不打包 key。分享路由公开/认证 router 分开，token 与已知 project ID 绑定；导出继续用 `backend.export` renderer 和 symlink-aware file collector。
- RED / GREEN：附件 service owner 在模块不存在时 **1 failed（ModuleNotFoundError）**；旧 upload helper 对 symlink/traversal 两形状均 **failed**，在临时 vault 外创建了空 `_attachments`；改后外部目录不创建，普通附件及 `next_to_notes` drawing 路径均可写。archive lifecycle owner 在模块不存在时 **1 failed**；超过一小时的活进程 archive 先红（旧 sweeper 会删），增加 PID 活性检查后保留；死亡进程和 legacy stale archive 会清理。全部只用 pytest 临时目录。
- 验证命令 / 环境 / 结果 / 证据：R07 project/settings/backup/share/export/attachment/archive 组合回归：**171 passed, 1 warning in 7.80s**，vaultguard clean。`tests/test_document_workspace.py -k 'backup or restore or archive'` **15 passed, 110 deselected, 1 warning in 1.09s**；`tests/test_release_paths.py` **19 passed, 1 failed in 2.72s**，失败为 `test_dockerfile_only_copies_files_a_clean_checkout_has` 报告 25 个工作树未入索引的 backend 新模块；这是当前 Git index/clean-checkout 状态，不能据此认定发行门通过。`npm --prefix frontend run build`（含 typecheck）通过，build 输出提示 chunk 大于 500 KB；`npm --prefix frontend run test:browser` **98 passed (2.2m)**，自启动 backend 使用 throwaway vault。最终 P02、compileall/diff 与文档锚点结果在本条及合同台账同步后补入。
- 未做 / 风险 / 阻塞：PID 活性查询在当前 macOS 环境已验证；Windows 分支按无法确认时保留文件的 fail-safe 策略编写，但没有 Windows 主机实测。release-path Docker guard 需要以入索引文件组成 clean checkout 才能通过；当前 25 个 backend 新模块未跟踪，保留现有 index 不动，R08 继续验证发行包内容并记录这项状态差异。R07 不更改公共分享的匿名访问合同、token payload、HTML 渲染语义、下载响应 headers 或 ZIP 内容格式。真实 Provider 未运行，真实 vault 未访问；未 stage/commit/push。
- 退出条件逐项结论：project/vault cache isolation、删除顺序与 symlink path refusal、旧/新 ZIP 与项目隔离/secret exclusion、unknown 运行恢复、分享撤销/跨项目拒绝、attachment traversal/symlink、归档完成清理与重启 stale cleanup 均有对应回归；global settings 存续有 API 读回。R07 完成，R08 开始。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：按 R08 审计兼容导出、跨包依赖方向、纯模块 I/O 与单一注册；用发行包构建与安装布局验证清单，保持 `backend.main:app` 兼容。Docker clean-checkout index guard 待完整提交集可用时复验。

### DEV-20260929-076 — R08 兼容边界、依赖守卫与安装包

- 日期 / 实施者：2026-09-29 / Codex。依据：R 计划 §R08 的依赖方向、纯模块 I/O、router 注册、兼容调用者与干净安装退出条件；承接 DEV-075。
- 改动范围与原因：新增 `tests/test_backend_organization_boundaries.py`，检查组合根/路由/服务依赖方向、纯 story rules 模块不含 I/O、每个 router 只注册一次、MCP 导入不启动第二个故事服务、安装证明不窥探仓库 vault，以及显式 setuptools 包的 Python 文件全部进入 wheel。`scripts/p10_install_start_proof.py` 改为用临时工作目录完成 health、项目创建、项目会话创建/读回、静态根和安装版 MCP 检查；wheel 逐个核验发行模块，并要求源码完整进入 Git index、快照干净。安装证明不读 `data/.storyide/`。`scripts/r01_contract_probe.py#_environment_names` 改为递归扫描 `backend/**/*.py`，补齐 `bootstrap/config.py` 环境读取并识别 `env.get()` 映射。
- 兼容面审计：保留唯一应用入口 `backend.main:app`（CLI/uvicorn 入口）；保留 `backend.main.config`（`backend.cli` 读取 server 配置且测试大量注入临时 storage）；保留 `backend.agent_tools.build_story_tool_registry`（`AgentService` 唯一产品调用方，仍是唯一 authorization/journal gateway 的入口）；保留 `backend.utils.save_uploaded_image` 兼容 facade（测试仍通过旧路径导入，HTTP workspace 已直接调用 `attachment_service`）；保留 `backend.main._sweep_stale_archives` 启动 hook seam（bootstrap 测试替换它）。仓库搜索没有 `backend.main.save_uploaded_image` 调用者，故移除了该死重导出；附件 helper 的 `backend.utils` 兼容入口保留。
- RED / GREEN：新增边界测试最初有 **2 项失败**：安装证明读取真实 vault 标记、wheel 缺模块检查 helper 未实现；修正后通过。新增 recursive-env 判据在 `bootstrap/` 变量漏扫时失败，改为递归后恢复。死 `main` alias 判据在移除导出前失败。最终聚焦组 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_organization_boundaries.py tests/test_agent_core_boundaries.py tests/test_agent_tool_registry.py tests/test_r01_contract_probe.py tests/test_backup_restore_gates.py`：**55 passed in 5.43s**，vaultguard clean。
- R01 差分：重放基线 `/tmp/storyide-r08-r01-final.json` 的合同 hash 为 `e01900c9c3669ac8ce674771c42e4817524cc78ca71fb56ac1157a3da31399db`，behavior hash 为 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。原始比较 **544 处**：模块 owner 移动造成 import graph 125、symbol inventory 178、路由依赖 owner 字符串 223、环境键 owner 分布 8、lifespan 调用名 7；OpenAPI 仅有 SSE 响应从 `application/json` 更正为 `text/event-stream` 的两个媒体项及其 hash。归一模块 owner 后 **240/240 路由核心相同**、依赖 callable 名相同、环境变量集合 **35/35 相同**、behavior snapshot 相同；没有未解释的公共合同变化。SSE 修正已由 DEV-20260929-047 和 `tests/test_http_agent_router.py::test_agent_event_stream_openapi_declares_sse_media_type` 记录。
- 验证命令 / 环境 / 结果 / 证据：在最终代码的隔离干净源码快照运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_release_paths.py`：**20 passed, 1 deprecation warning**；运行 `scripts/p10_install_start_proof.py` 全部 claims 通过，显式 setuptools 包中 **117** 个 Python 源均在 Git index，**0** 个遗漏，安装后的 CLI/HTTP、临时项目与 session 读回、静态根和 MCP 检查通过。当前共享工作树仍有 **25** 个发行模块未入 index，且含用户暂存/未暂存内容；在该工作树直接跑 clean-source 判据会拒绝，因此证明在复制的临时 Git 快照完成，没有更改用户 index。
- 未做 / 风险 / 阻塞：未运行真实 Provider、未读取真实 vault、未验证 Windows。R01 probe 与安装证明均只用临时 vault/workdir；R09 全链路门尚未完成。没有 stage、commit 或 push，原混合暂存和工作树保留。
- 退出条件逐项结论：依赖边界、纯规则 I/O、router 单次注册、MCP 单实例、wheel 完整性和兼容调用者均已有守卫；R01 公共行为与合同差分已分类。本片完成，R09 开始。
- 提交或未提交状态：未提交、未推送；没有 stage、commit、push 操作。
- 下一步：对最终 R 代码重跑 R01 与 §5.2 全量 Python/前端/browser/install/migration/performance/documentation 门；完成后生成 `backend-organization-handoff.md` 并判定 N01 输入。

### DEV-20260929-077 — R09 全链路复验与性能验收状态

- 日期 / 实施者：2026-09-29 / Codex。依据：R01–R09 计划 §R09、§5.2；K10 固定性能预算和 P06 作者 §3.16 进度交付预算；DEV-076。
- 改动范围与原因：完成 R09 的全量代码/安装/迁移/行为复核并准备 `docs/implementation/backend-organization-handoff.md`。同步 R 计划、状态索引、合同台账和本开发档案的当前结论。没有新增或修改运行时代码；R09 的正式验收保持待定，N01 未启动。
- 验证命令 / 环境 / 结果 / 证据：
  - 在保留 Git 历史的隔离临时源码快照目录运行 `PYTHONPATH=tests <REPO>/.venv/bin/python -m pytest -q -p vaultguard`：**1713 passed, 4 skipped, 1 warning in 179.55s**，vaultguard clean；唯一 warning 为 Starlette/AnyIO `BlockingPortal` 弃用提示。快照本身没有 `.venv`，因此使用共享项目解释器的绝对路径。该快照包含当前 R 源码与 comparator 修复，用于避免共享工作树 25 个未入索引发行模块影响 clean-source 判据，没有更改用户 Git index。
  - K 审查复现 `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/k-plan-review-repro-20260928.py`：**6 passed**，vaultguard clean。遗留 Agent vault 跨树读回对照：旧 `fb2e21e` 造库，26 个字段比对、未分类差异 **0**；schema1 旧树 `67269ee` 到当前 schema2 迁移的 **8 条规则通过**，只用临时 vault。
  - 前端：`npm --prefix frontend run typecheck` 通过；`npm --prefix frontend test` **53 files / 665 passed**；`npm --prefix frontend run build` 通过（仍有主 JS chunk >500 kB 提示）；`npm --prefix frontend run test:browser` **98 passed in 2.2m**，生产构建 + throwaway vault，离线资源 7 项齐全。
  - 安装/发行：干净历史快照 `tests/test_release_paths.py` **20 passed**；`scripts/p10_install_start_proof.py` 全部 claims 通过，显式 wheel 包清单 **117/117** Python 源包含、0 遗漏；仓库外 CLI/MCP、HTTP health、临时项目/session 创建和读回、静态根均通过。`docker compose config --quiet` 与 `scripts/p10_core_only_demo.py` 通过。
  - R01 同探针对照仍为 240/240 route core、35/35 环境键集合与行为快照相同；544 个原始结构差异全部分类，唯一公开行为差异是已记录的 SSE media type 更正。合同 hash `e01900c9c3669ac8ce674771c42e4817524cc78ca71fb56ac1157a3da31399db`，behavior hash `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。
  - K01 五轮上下文性能按 K10 约定取中位数，所有预算格通过：续写 **383.6/400 ms**、改写 **344.0/350 ms**、连续性 **98.4/335 ms**、规划 **350.3/355 ms**；100 条建立/探测 **539.6/188.2**（≤650/190 ms），1,000 条 **3501.8/595.3**（≤4300/650 ms），10,000 条 **32920.8/4701.8**（≤40000/5400 ms）。单轮最大值中局部改写 351.8 ms、100 条探测 191.1 ms 略高于数值上限；固定判据按五轮中位数，未把最大值冒充预算口径。报告 `r09-k01-context-20260929.json` 与 `run2`…`run5` 保存在隔离快照的本地 ignored fixture 目录，真实 vault 哈希字段为 null，未触碰 `data/.storyide/`。一次相对 `--out` 采集在报告写完后仅因路径展示抛 `ValueError`；绝对输出路径重跑完整、退出 0。
  - P06 A 当前 R 两份有效安静窗口（4×27 回合、各形状 n=104）：窗口峰值 load1 **1.705 / 1.552**。首事件 P95 短答 **41.680 / 42.223 ms**、长答 **45.062 / 42.999 ms**（固定参考 ≤40 ms）；3,120 字长答整回合 P95 **149.545 / 144.350 ms**（固定 ≤80 ms）；帧间隔 P95 **0.097 / 0.094 ms**（≤12 ms）。A 的交付延迟因 `STUB_DELAY=0` 明确不具预算判定资格。
  - P06 B 当前 R 有效安静窗口：峰值 load1 **1.712**，`STUB_DELAY=0.25`，漂移 **0.095 ms**，104 回合 / 416 个进度事件配对，ID 错配和时钟异常均为 0；进度交付 P95 **63.284 ms**、worst **66.005 ms**，超过作者已批准的 P95 ≤50 ms。
  - 同条件 R 前固定树 `7df5732` 对照：A 两次有效窗口峰值 load1 **1.691 / 1.468**，短/长首事件 P95 为 **39.284/40.065 ms** 与 **39.836/39.863 ms**，长答整回合 P95 **140.815/144.485 ms**；B 有效窗口峰值 load1 **1.431**，进度交付 P95 **63.769 ms**。因此整回合和 B 的预算超限在 R 前已出现；R 当前 A 首事件 P95 相较固定树高约 **2.4–5.0 ms**，POST 段高约 **2.0–2.6 ms**，来源尚未定位。所有 P06 样本的 quiet 条件合格；工具退出 0 只表示采集成功，不表示预算通过。A/B 当前 R 样本输出在忽略目录 `docs/implementation/fixtures/p01-perf/`，R 前原始对照在基线工作树的同名 ignored 目录。
  - 最终静态门：`.venv/bin/python scripts/docs_anchor_check.py` exit 0，**2830 anchors**（OK 1976、无从判断 762、上游未 vendored 40、上游多处同名 52）；无从判断不算通过。`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors`：382 项，stale 0，保留既有重复锚点 MX9/MX134；`git diff --check` 与 `docker compose config --quiet` 均退出 0。未运行会改写生产文件的 mutation battery。
- 未做 / 风险 / 阻塞：P06 A 的老指标与 B 的正式预算有效采样均不达标，不能当作环境阻塞或通过；固定树对照显示多数超限并非本次 R 引入，但首事件 POST 段仍有约 2–3 ms 的增量待归因。没有根据单样本扩大或修改阈值。真实 Provider canary 未运行，Windows 未验证，未读写真实 vault。旧 K01 探针的改写/计划必需来源缺口按 K10 既有裁定属于历史探针与当前任务契约不一致，不作为新的 R 缺陷或质量通过证据。
- 退出条件逐项结论：行为合同、K 修复复现、Agent 跨树恢复、旧 schema 迁移、全量 Python/前端/browser、干净发行物/安装、Docker 和 core-only demo 均有通过证据；K01 性能中位数通过。P06 固定性能预算未通过且首事件 POST 差异未解释，故 R09 **未验收**，handoff 文件仅供复核，N01 不得视作已开始。
- 提交或未提交状态：未提交、未推送；没有 stage/commit/push；保留用户原有 staged/unstaged 混合状态与 25 个未入索引 backend 发行模块。
- 下一步：围绕 P06 首事件 POST 段的 2–3 ms 增量做同条件归因；若确认产品路径退化，先新增聚焦 RED、实施最小修复、重跑相关回归和 A/B P06。再次运行时保持既定阈值与 4×27 条件。未通过前不进入 N01。

### DEV-20260929-078 — R09 性能修复与最终验收

- 日期 / 实施者：2026-09-29 / Codex。依据：R01–R09 计划 §R09、§5.2；K10 固定性能预算与 P06 §3.16 交付预算；DEV-077。
- 改动范围与原因：为关闭 DEV-077 的 P06 超限，合并 Provider loop 唤醒、按 1 KiB 批量投递正文增量；缓存工具参数 schema 投影；让工具状态 diff 一次归一化每个声明；Agent 回合复用外层 StoryStore/AgentStore 连接范围，并将进度与 durable event 写入放在同一物理连接上、仍分别提交。没有改预算阈值、SSE 协议或作者授权语义。
- RED/GREEN：`test_recording_assistant_delta_reuses_one_store_connection` 初始观察到 4 次连接打开、目标为 1；改后 1 次打开且进度与事件均持久化。`test_tool_state_diff_normalizes_each_declaration_once` 初始 13 次归一化，目标为 6；改后为 6。`test_tool_change_projection_does_not_normalize_current_tools_twice` 初始 15 次归一化，目标为 9；改后为 9。Provider 唤醒/批量、schema 缓存及 worker 上下文共享由新增聚焦测试锁定；聚焦 Agent/core/runtime/story suite 最终 **239 passed, 1 warning in 36.59s**，vaultguard clean。
- 验证命令 / 环境 / 结果 / 证据：
  - 在隔离的当前源码快照 `dafbc4f`（保留 Git 历史，117 个发行源码均纳入快照，真实 vault、虚拟环境和原始 ignored fixtures 不复制；复用项目 `.venv`）运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`：**1728 passed, 1 skipped, 1 warning in 184.32s**，vaultguard clean。唯一 warning 为 Starlette/AnyIO `BlockingPortal` 弃用。原共享树直接运行安装证明时只因 25 个既有未入索引模块/混合改动触发 clean-worktree 守卫；在该同内容干净快照 `scripts/p10_install_start_proof.py` 全项通过，wheel 纳入 **117/117** 个发行 Python 文件，仓库外 CLI/MCP/HTTP/临时项目与会话读写均通过。
  - K 审查复现 `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/k-plan-review-repro-20260928.py`：**6 passed**，vaultguard clean。Schema 1 真旧树迁移命令 `scripts/k02_old_vault_migration_proof.py --old-tree <HOME>/.codex/worktrees/r09-k02-legacy/StoryIDE`：八条规则全过，旧表/数据/提交保留并可写入新形状。当前代码重跑 Agent 遗留 vault 跨树回放：旧 `fb2e21e` 造库，当前树读回审批卡并续跑，**26 格参与比对、未分类差异 0**；范围审计与流式增量差异按已登记规则解释。
  - 前端 `npm --prefix frontend run typecheck` 通过；Vitest **53 files / 665 passed**；`npm --prefix frontend run build` 通过（主 JS chunk 1,126.42 kB，Vite 的 500 kB 提示仍在）；`npm --prefix frontend run test:browser` **98 passed in 2.3m**，生产构建与 throwaway vault，7 个离线库齐全。
  - 同一份 `scripts/r01_contract_probe.py` 字节副本在固定树 `7df5732` 与当前工作树顺序采集。240/240 route core、76/76 工具定义、35/35 环境键集合、数据库/schema/backup shape 相同；依赖归属、环境键所属模块、import graph、symbol inventory 与 lifespan 调用名变化均是 R 模块迁移。OpenAPI 仅有已登记的 Agent SSE media type 更正（`application/json` → `text/event-stream`）。行为快照中的最终模型输入包含 K 修复要求的事件细节；并发文稿写入样本当前 8/8 落盘，固定树样本会受 SQLite 争用影响，作为并发观察值单列，不拿单次结果判合同。当前 hash：contract `a9bc9478aa9d9cadc2bab217fea15d59ff8b50caccd6df0ef7da46ca4d14c4ab`，behavior `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。原始报告：`r09-final-r01-fixed-20260929.json`、`r09-final-r01-current-20260929.json`。
  - P06 正式 A：`P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1 P06_STUB_DELAY=0 P06_SHAPES=short,long`，每形状 n=104，quiet peak load1 **1.711/2.0**；首事件 P95 短/长 **25.676/25.542 ms**（≤40），整回合 P95 短/长 **64.188/74.282 ms**（长答≤80），长答最慢 **75.336 ms**，帧间隔 P95 **0.096 ms**（≤12）。零延迟窗口按仪器规则不判生成→交付预算。正式 B：`P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1 P06_STUB_DELAY=0.25 P06_SHAPES=short`，n=104，quiet peak load1 **1.398/2.0**、漂移 **0.104 ms**，416 个进度事件配对、ID 错配/时钟异常均为 0，进度交付 P95 **24.033 ms**、worst **25.200 ms**（≤50）。报告：`r09-final-formalA-20260929.json`、`r09-final-deliveryB-20260929.json`。
  - `scripts/p10_core_only_demo.py`、`docker compose config --quiet`、`.venv/bin/python -m compileall -q backend`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors` 均通过；anchor preflight 为 382 项、stale 0，保留既有重复 MX9/MX134（未运行会改写源码的完整 battery）。`.venv/bin/python scripts/docs_anchor_check.py`：2830 anchors，OK 1976、无从判断 762、上游未 vendored 40、上游多处同名 52，无坏引用；清理夹具自检/自核和 `tests/test_commit_fixture_integrity.py` **12 passed**。
- 未做 / 风险 / 阻塞：真实 Provider canary 未运行，Windows 未验证，`data/.storyide/` 未读取/变更；P02 完整 mutation battery 未运行。P06 使用本地 StubProvider 与本机临时 vault，不能证明真实模型质量或其他机器性能。保留原始 mixed index/worktree 与 25 个未跟踪 backend 文件；没有 stage、commit 或 push。
- 退出条件逐项结论：R01 合同变化已分类；K 修复、Agent 恢复、schema 迁移、全量 Python/前端/browser、干净安装、Docker、core-only demo 与文档静态门均有当前证据；P06 固定 A/B 预算通过。**R09 验收通过；N01 尚未启动。**
- 下一步：交付 R→N handoff。N01 的能力范围仍按后续计划与作者的开工指示处理；本记录不将 R 验收自动记为 N01 已开始。

### DEV-20260929-079 — R 实施独立复核：隔离、删除恢复与慢流缺口

- 日期 / 实施者：2026-09-29 / Codex。用户将当前审查目标从 K 改为 R；基准 HEAD `78ef620`，读取 R 计划、合同台账、交接及 DEV-078。
- 交付：[R 实施审查报告](implementation/r-plan-review-20260929.md)与[独立复现脚本](implementation/r-plan-review-repro-20260929.py)。RR-01/P1 为默认 app 启动后 factory 继承插件 handler；RR-02/P1 为文件删除失败后 DB 已删且操作不可重试；RR-03/P2 为新增 Provider 批量层缺最大刷新时间。
- 归因：RR-01 为 R 的 app factory 隔离缺口；RR-02 在 `7df5732` 已存在，是 R07 恢复验收漏项，不误报为新回归；RR-03 的 Provider 层是 R09 新增，但旧宿主层已有批量，未把所有浏览器慢流体验归因于 R。
- 验证：独立应有行为判据 **3 failed**，vaultguard clean；复现命令在报告中。常规七文件回归首次被沙箱禁止 localhost socket.bind，**62 passed / 51 failed** 的环境失败不算产品缺陷；获得回环监听授权后原命令重跑 **113 passed, 1 warning in 33.88s**，vaultguard clean。只有本地模拟 Provider，无真实模型调用。
- 修改范围：仅审查报告、复现脚本和本档案；产品代码未改。文档本地链接、Python 语法与 `git diff --check` 通过。
- 未做：未跑全量、浏览器、安装或 P06 正式性能门，未触碰真实 vault；未暂存、提交或推送。插件复现子进程显式使用临时配置/vault，禁用了归档全局扫描 hook。
- 结论与下一步：R 已有实质交付与历史全量证据，但 R02/R07/R09 相关出口还需修复并重新核验。保留原验收记录，不自动撤销整项重构；不把基础隔离/恢复缺口移交 N/M。

### DEV-20260929-080 — 修复 R 复核缺口并重验 R02/R07/R09

- 日期 / 实施者：2026-09-29 / Codex。依据：R01–R09 计划 §R02、§R07、§R09 与 §5.2；独立复核 DEV-079 和 [审查报告](implementation/r-plan-review-20260929.md)。
- 改动范围与原因：`backend/main.py` 让每个 app factory 从静态路由快照装配，避免默认 app 已启动插件后把插件路由复制到后续 app；`backend/project_service.py` 在删库前持久化删除意图，数据库删除后记录可恢复阶段，文件清理失败可跨 runtime 重试，待清理 ID 暂不允许重用；若进程在 SQLite 提交后、记录行数前中断，重试明确返回 `deleted_rows: null`；`backend/agent_runtime/provider.py` 与 `backend/agent_service.py` 对首段正文立即发送，后续小段最长等待 50 ms 并于帧边界/终态刷新。P06 基准元数据同步记录 1024 字符或 50 ms 的批量策略。更新 R 当前状态、阶段台账、交接和计划索引；审查报告与复现脚本原样保留。
- RED/GREEN：DEV-079 的三项复现先得 **3 failed**、vaultguard clean；四项核心新测试首次运行 **4 failed**，分别复现跨 app 路由继承、删除不能恢复、小 Provider 帧直到终态才刷新、宿主小增量未按时间刷新。按实现补入测试后对应判据通过；额外的项目 ID 重用防护先红后绿，SQLite 已提交后的崩溃窗口测试验证未知行数显式为 null。最终关注 suite **106 passed, 1 warning**，删除恢复/边界 suite **15 passed, 1 warning**，错误/取消语义 **6 passed**，均 vaultguard clean。
- 全量验证：`.venv/bin/python -m pytest -q`：**1734 passed, 1 warning in 183.65s**，vaultguard clean；唯一 warning 为现有 Starlette/AnyIO `BlockingPortal` 弃用提示。`.venv/bin/python -m compileall -q backend scripts/p06_perf_stream_baseline.py`、`docker compose config --quiet`、`git diff --check`、`.venv/bin/python scripts/p02_mutation_proof.py --check-anchors`（382 项，坏锚点 0；保留既有重复 MX9/MX134）通过。清理后的 P06 提交夹具由 `scripts/prepare_commit_fixtures.py --check` 与 `--verify-pinned` 验证，`tests/test_commit_fixture_integrity.py` **12 passed**；三个新报告的 digest 已加入外置 pin 表。`.venv/bin/python scripts/docs_anchor_check.py`：2830 项，OK 1976、无从判断 762、上游未 vendored 40、上游多处同名 52，坏引用 0。
- P06 正式复测：A 使用 `P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1 P06_STUB_DELAY=0 P06_SHAPES=short,long`。首次窗口 peak load1 **2.122** 超过未改的 **2.0** 安静阈值，保留为无效条件样本；重跑窗口 peak **1.863/2.0**，短/长首事件 P95 **26.159/26.700 ms**，整回合 P95 **69.764/77.837 ms**，均满足固定预算。B 使用同样 4×27、每进程丢 1 个，`P06_STUB_DELAY=0.25 P06_SHAPES=short`；peak **1.999/2.0**、416 个配对无 ID/时钟异常，进度交付 P95 **25.014 ms**，正文生成到交付 P95 **38.193 ms**、worst **41.989 ms**，满足 ≤50 ms 固定预算。P06 原始窗口为 `r-review-formalA-20260929.json`（失败条件样本）、`r-review-formalA-retry1-20260929.json` 与 `r-review-deliveryB-20260929.json`；cleaned 副本已纳入受 pin 保护的提交夹具。
- 退出条件逐项结论：R02 以“默认 app 已启动插件、第二个未安装插件的 app 请求返回 404”的回归确认路由注册属于各实例；R07 以文件清理失败后跨 runtime 重试、删除期间拒绝复用 ID、清理完成后可重建及提交窗口未知行数测试确认删除可恢复且不虚报；R09 以首段即时送达、50 ms 最大刷新等待的 Provider 与宿主测试、全量 Python 和新的正式 P06 A/B 结果关闭慢流与性能复核项。R02/R07/R09 相关退出条件已重新核验，N01 尚未启动。
- 未做 / 风险 / 阻塞：真实 Provider canary 未运行，未读取真实 `data/.storyide/`，未运行会原位改写源码的 P02 mutation battery。当前本轮没有修改前端代码；DEV-078 的前端 typecheck/build、665 个 Vitest、98 个 browser tests 与安装/迁移/合同门沿用其对应证据。未提交、未推送；保留此前本地修改、审查报告/复现脚本与 K baseline 文件。
- 下一步：R→N 交接材料已同步。是否开始 N01 仍按作者的开工指示，不因 R 复核关闭自动开始。

### DEV-20260930-082 — N01 当前树盘点、合同冻结与隔离基线

- 日期 / 实施者：2026-09-30 / Codex。依据：作者要求开始 N 计划；N01–N10 计划 §4 N01；基准 HEAD `78ef62061f0e2b8eff7ac958f7719f54f23dadd2`，分支 `codex/k-context-contract-repairs`。
- 改动范围与原因：新增 [N 合同与去重台账](implementation/n-contracts.md)，基于当前符号逐项核对 B05，冻结 task/item/session、summary/decision、状态、API、错误、事务、schema、owner、RET 保留边界；新增 [N 基线与合成场景](implementation/n-baseline.md)，记录当前隔离回归及后续规模/量法。更新计划索引、项目规划和本档案的当前状态。产品 Python/前端、schema、真实 vault 均未修改。
- 工作树保护：开工时 HEAD 为上述 hash，已有 19 个 tracked path 变更及未跟踪的 K/R baseline、审查文件和计划材料。没有 stage、commit、reset、checkout、清理或覆盖这些材料；基线代表既有 R 变更叠加的 dirty working tree，不冒充 HEAD 基线。
- 验证命令 / 环境 / 结果：聚焦命令 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_durability.py tests/test_agent_artifacts.py tests/test_agent_p08_checkpoint.py tests/test_agent_stream_recovery.py tests/agent_runtime tests/test_agent_authorization.py tests/test_project_backup_service.py tests/test_backup_restore_gates.py tests/test_agent_release_hardening.py tests/test_release_paths.py tests/test_backend_bootstrap.py tests/test_bootstrap_runtime.py tests/test_story_api.py tests/test_story_knowledge.py tests/test_agent_context_scope.py tests/test_agent_memory.py`，loopback 获批后 **531 passed, 1 warning in 75.86s**；vaultguard clean。首次沙箱内执行因 `PermissionError: [Errno 1] Operation not permitted` 阻止 provider fixture 绑定 `127.0.0.1`，58 项失败均在 socket bind；同命令获批重跑通过。唯一 warning 是现有 Starlette/AnyIO `BlockingPortal` 弃用提示。环境为 macOS 27.0.1 arm64、Python 3.12.13、SQLite 3.54.0。
- 盘点结论：当前 Agent durable graph 为 project→session→turn→attempt→operation/artifact/event；task/item/link/持久暂停/task summary/跨任务 lineage/event snapshot 尚缺。AgentService queued attempts 与 DurableJobService/story_jobs 是不同执行 owner，没有共享 admission 证据。AgentStore 的 schema 初始化可幂等补列但无独立 schema marker；StoryState schema 为 2；backup 有显式 Agent 表清单、project delete 动态发现 project-scoped 表。详细逐项 owner/测试/数据影响见 `n-contracts.md`。
- 未做 / 风险 / 阻塞：未跑全量 Python、前端/browser、P06 新窗口、wheel、真实 Provider、mutation battery；未读写 `data/.storyide/`。P06 A/B 与 K10 数据仅按 DEV-080/K10 历史值引用；N 新指标未批准的阈值明记 report-only。初次 loopback 权限阻塞已由授权重跑解除。
- 退出条件逐项结论：B05 每项均登记当前符号、唯一 owner、测试计划和数据影响；Agent/backup/bootstrap/release/K/R 聚焦 suite 无未解释断言红项；合成多项目、同名目标、3-item task、长 history、事件和 1,000 文件规模已冻结；RET 保留范围明确。**N01 退出，N02 可开始。**
- 提交或未提交状态：仅文档改动叠加在用户原工作树；未暂存、未提交、未推送。
- 下一步：N02 先为稳定 task/item 绑定、跨 session 关联与持久 summary 写聚焦失败用例，逐个小片实施；同步迁移、项目 A/B、backup/restore/delete 与 history 不变式。

### DEV-20260930-097 — N10 全链路验收与 M 交接准备

- 日期 / 实施者：2026-09-30 / Codex。依据：作者要求启动 N 计划目标；[N01–N10 计划](superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md) §N10；承接 DEV-20260930-096。HEAD `78ef62061f0e2b8eff7ac958f7719f54f23dadd2`，分支 `codex/k-context-contract-repairs`；共享树已有大量 tracked 修改和 untracked 实施文件，全部保留。
- 改动范围与原因：P06 桩增加可选逐帧 SSE 写出/flush，P06 量测脚本启用该模式，新增“首个正文帧先于尾部序列化”测试；添加三目标 batch 的 pause/restart/显式 resume/review/作者 apply/ZIP restore 链接验收测试。创建 [N10 验收](implementation/n-acceptance.md) 与 [N→M 交接草案](implementation/n-handoff.md)，同步 N 合同、升级证明、N/M 计划头部与计划索引。更新 MX105 变异锚点，使其钉住当前 cursor sequence 校验逻辑。
- RED/GREEN 与聚焦验证：逐帧桩判据先在旧桩上失败，再随可选 flush 实现通过；`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_stub_provider.py::test_streaming_stub_sends_the_first_text_frame_before_serializing_the_tail tests/test_p06_quiet_window.py --tb=short` 为 **20 passed，vaultguard clean**；完整 `tests/test_agent_stub_provider.py` 获准 loopback 后 **22 passed，vaultguard clean**。`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_core_service_flow.py tests/test_agent_artifacts_apply.py tests/test_backup_restore_gates.py --tb=short` 为 **70 passed，vaultguard clean**。
- N10 差分 / 全量门：P10 合同差分 **431 格、11 个命名豁免、0 个未预期差异**；旧库恢复差分 **26 格、0 个未预期差异**。完整临时 Git/源码快照 `/tmp/storyide-n10-clean-snapshot-20260930-v3` 中 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` 为 **1847 passed, 4 skipped, 1 warning in 190.43s**，vaultguard clean；skip 来自快照不含被忽略的 raw reports。共享树 release clean-checkout 守卫看到 9 个未跟踪发行源码/测试文件，因此未改共享索引，也未把共享树那一轮判作全量通过。前端 typecheck 通过、Vitest 54 files/**695 passed**、build 通过、browser **99 passed**；Docker config 通过；外部 wheel 7/7 claims；fixture `--check`、`--verify-pinned` 与完整性测试 **12 passed**。
- P06 窗口：发现 `assistant_message_completed` 早于 durable `run_finished`，旧收集器会在前一回合执行 `finalize_success`/记忆投影时开始下一 session。新增失败判据后，终态集合改为等待 `run_finished` 或真实失败/取消/未知终态。修正前流式 A/B 报告保留为诊断值。最终串行 A 使用 `4×27, DROP_FIRST=1, delay=0, short+long`，各 104 样本，安静峰值 **1.405/2.0** 与 **1.534/2.0**；long 回合 P95 **80.144 ms** 与 **81.877 ms**（固定 ≤80 ms，均未通过），short 为 72.304/77.019 ms。0 cursor mismatch、0 clock anomaly。串行 B 用 delay=0.25、short、104 样本，安静峰值 **1.976/2.0**；生成→交付 progress P95 **23.864 ms**，delta P95 **40.398 ms**、worst **44.209 ms**，0 mismatch/anomaly，满足 ≤50 ms。更早整包序列化模式报告保留但不作当前测量。
- 收尾复核：串行 A/B 新报告纳入清理版并完成外部摘要 pin；106 个 fixture 的 `prepare_commit_fixtures.py --check`、`--verify-pinned` 与完整性测试 12 passed。文档锚点最新统计为 2,837 总数、0 缺陷、762 无从判断；`git diff --check` 通过。数据证据显示超限主要出现在 durable `model_started` 之后、`memory_scope`/`execution_plan` 之前的回合准备阶段；它缩小了排查范围，但尚未定位到可验证的产品根因或修复。
- 其他状态 / 风险：stub、旧库和合同差分均为合成数据；不访问真实 `data/.storyide/`，不调用真实 Provider，真实写作质量仍未知。未验证 Windows/Linux、真实磁盘耗尽或断电级中断；RET 未动。P06 long-turn 的轻微超限没有已验证的安全修复，不能归为环境噪声；不降低预算、不挑样本。
- 退出条件逐项结论：三目标链、旧库复演、N01 合同差分、Python 快照全量、前端/browser、安装、Docker、夹具均有通过证据。P06 B 已通过；修正量具边界后的 P06 A long-turn 必需门仍失败两次。**N10 未验收完成；M01–M07 尚未启动。**
- 提交或未提交状态：未暂存、未提交、未推送；不改共享 index，不清理原 raw evidence 和用户文件。
- 下一步：保持 80 ms 门，查明并验证长答回合开销来源；修复后重跑合格安静 A。N10 所有强制门关闭并更新验收/交接状态后再启动 M01。

### DEV-20261001-098 — N10 固定性能门与全链路验收关闭

- 日期 / 实施者：2026-10-01 / Codex。依据：接续 DEV-20260930-097，按 N10 未关闭门继续；[N01–N10 计划](superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md) §N10。基准 HEAD `78ef62061f0e2b8eff7ac958f7719f54f23dadd2`，分支 `codex/k-context-contract-repairs`；保留共享树已有修改。
- 改动范围与原因：为减少启动阶段重复 SQLite 提交，新增 `AgentStore.append_event_batch`，在一个 `BEGIN IMMEDIATE` 事务内按序写入同一 attempt 的事件；`AgentService._run_turn` 用它批量持久化 `run_started` 与 `model_started`，事务提交后仍按序发布两个独立事件。补故障注入测试：第二条写入异常时第一条回滚，成功时事件顺序与连续 sequence 不变。N10 末轮同时保留记忆搜索空态快返、上下文来源快照复用、POV 缺失时跳过记忆正文候选读取并继续审计计数、短期记忆在 80% 容量阈值压缩等优化；作者可见数据、scope 审计、事件次序不变。
- RED/GREEN 与聚焦回归：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_durability.py::test_event_batch_rolls_back_atomically_and_assigns_consecutive_sequences --tb=short` 在实现前因 `append_event_batch` 不存在而失败，实现后 **1 passed，vaultguard clean**。随后 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_durability.py tests/test_agent_event_recovery.py tests/test_http_agent_router.py --tb=short` 为 **54 passed，1 个既有 Starlette/AnyIO 弃用警告，vaultguard clean**。
- P06 固定窗口：A 命令为 `P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1 P06_STUB_DELAY=0 P06_SHAPES=short,long .venv/bin/python scripts/p06_perf_stream_baseline.py`，最终报告 `n10-p06-A-final-batched-start-events-20260930.json` 与 `n10-p06-A-final-batched-start-events-repeat1-20260930.json`；long 整回合 P95 **79.719 / 78.385 ms**，short P95 **67.477 / 75.351 ms**，每形状 n=104，安静峰值 **1.700 / 1.834**，首事件 P95 short/long 为 **24.903/25.622** 与 **25.413/26.293 ms**，ID 错配和时钟异常均为 0。B 命令使用同样 4×27 参数、`P06_STUB_DELAY=0.25 P06_SHAPES=short`；`n10-p06-B-final-batched-start-events-20260930.json` 峰值 **1.992/2.0**，progress P95 **21.105 ms**、正文 delta P95 **44.669 ms**，416/728 帧、0 ID 错配、0 时钟异常，漂移 0.000143 s。B 的 worst 单帧分别 93.017/88.712 ms；固定门按 P95 判定，没有改成最大值或放宽门。
- 中间窗口与取舍：serial A 两次 80.144/81.877 ms，no-reader fast path 窗口 77.788/89.107 ms，context reuse 86.079 ms；其他空搜索/记忆 headroom 窗口以及不合格安静门样本都留存并记录在 [N10 验收](implementation/n-acceptance.md)，不拿中间单次 77.788 ms 当通过。最后代码下独立两趟 A 均过 80 ms，B 过 50 ms P95 门。
- 全量与交付门：同步后的完整临时 Git/源码快照 `/tmp/storyide-n10-clean-snapshot-20260930-v3` 执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`：**1852 passed, 4 skipped, 1 warning in 192.74s；vaultguard clean**。最终源码 `.venv/bin/python scripts/n09_install_upgrade_proof.py` 的安装态 claims **7/7 passed**；`docker compose config --quiet` 通过。116 个净化夹具由 `prepare_commit_fixtures.py --check`、`--verify-pinned` 和 `tests/test_commit_fixture_integrity.py` **12 passed** 验证，所有摘要由测试外部的 `PINNED_CLEANED_SHA256` 固定。
- 静态门与范围：`scripts/docs_anchor_check.py --show-unverifiable` 为 **2,838 锚点、0 缺陷**，其中 762 个“无从判断”按成因列示；`scripts/p02_mutation_proof.py --check-anchors` 为 **382 项、0 个坏锚点、2 个既有重复锚点**，未运行原位改写 mutation battery；`git diff --check` 与 Docker 配置通过。前端 typecheck、54 files/695 Vitest、build 与 99 browser tests 复用 DEV-097 已通过证据，本轮无前端代码修改。
- 退出条件与限制：三目标链、N01 合同差分、旧库恢复、Python/前端/安装/Docker/文档/夹具和 P06 固定 A/B 门均已通过，**N10 验收关闭**。真实 vault 未读取或写入、真实 Provider canary 未运行、RET 未退役；Windows/Linux、真实磁盘耗尽和断电级中断未验证。M01–M07 尚未启动。
- 提交或未提交状态：共享工作树与用户既有修改均保留；没有暂存、提交、推送、重置或清理，共享索引未改动。性能 raw 证据保留在忽略目录，提交版证据有独立摘要 pin。

### DEV-20261001-099 — M01 最新基线、合同与低保真流程

- 日期 / 实施者：2026-10-01 / Codex。依据：作者要求按 GitHub 最新 main 开始实施 M01–M07；[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §4。基准 HEAD `9f8cab06a40bd594d0463586503fdca8751d842f`，与 `origin/main` 一致。
- 改动范围与原因：核对 TODO-001–013 与 N10 交接，新增 [M 当前基线与低保真交互稿](implementation/m-baseline.md) 和 [M 数据与交互合同](implementation/m-contracts.md)，创建只依赖标准库的 `scripts/m01_synthetic_fixture.py`。同步计划索引、M 主计划、FUTURE_WORK 与历史进度快照标注。记录主壳层、领域 owner、Story v2 / Agent v9、缓存/页面预算、主题/键盘与 1440×900 / 1024×768 / 390×844 流程；OPEN-018 保持未裁定并限定 M03/M06 的用词，不将故事时点混作稿件顺序。
- 合成夹具：使用 bundled Python 3.12.14 执行 `python scripts/m01_synthetic_fixture.py`；temporary vault 在进程退出后清除。空数据为 0；典型资料为 8 entities、4 relationships、3 facts、4 events、1 storyline、1 cognition；单页上限场景分别为 200 entities、relationships、facts、events。未读取或写入真实 vault。
- RED / GREEN 与产品测试：M01 不改变产品行为，未运行产品测试套件。源码盘点发现实体/关系 PATCH 未同步 marker-bound Markdown 且没有文件 operation receipt（OPEN-036），部分故事列表无统一分页硬上限（OPEN-037）；两项转 M02-B/C，并要求先有聚焦失败测试。
- 验证命令 / 环境 / 结果：bundled Python 执行合成夹具通过；`scripts/docs_anchor_check.py docs/implementation/m-baseline.md docs/implementation/m-contracts.md docs/superpowers/plans/2026-09-30-todo-implementation-plan.md docs/superpowers/plans/README.md docs/FUTURE_WORK.md`：22 anchors、22 OK；`git diff --check` 通过，Git 提示计划文件 LF 下次可能转换为 CRLF。`.venv/Scripts/python.exe --version` 在普通执行时、启动 Python 前失败：`uv trampoline failed to spawn Python child process` / `permission denied (os error 5)`；M02-A 浏览器门之后在受控本地测试执行下以同一项目 venv 通过，详 DEV-20261001-100。M01 未将 bundled runtime 声称为项目 venv 或 pytest 等价替代。
- 未做 / 风险 / 阻塞：真实 Provider canary、RET 退役、真实 vault 与产品测试均未运行；N10 全套数字仅引用 DEV-098，不算本轮重跑。OPEN-018 仍待作者裁定，但当前 M02-A 无顺序轴语义依赖。
- 退出条件逐项结论：N10 交接及 TODO-001–013 现状有代码/测试 owner；Contracts 与低保真流程记录八类数据、project_id、CAS、来源、授权、unknown、备份/删除、预算及视口；独立临时夹具可复现。两个技术缺口已进入官方 open issues 并排定 M02。**M01 完成，开始 M02-A。**
- 提交或未提交状态：新增/修改仅为 M 文档与临时合成夹具脚本；未暂存、未提交、未推送，未重写历史或清理文件。

### DEV-20261001-100 — M02-A 左侧导航与收起轨道

- 日期 / 实施者：2026-10-01 / Codex。依据：作者启动 M 计划；[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §5 M02-A、TODO-001～003。产品代码基于 GitHub `main` HEAD `9f8cab06a40bd594d0463586503fdca8751d842f`；当前工作树未提交。
- 改动范围与原因：在 [SidebarNav](../frontend/src/components/ui/SidebarNav.tsx) 加入带图标、选中态、可访问名称与 hover 提示的“故事资料”“交付”；把当前工作区状态提升至 [ProjectShell](../frontend/src/shell/ProjectShell.tsx)，选择任务/新任务回到任务工作区，窄屏抽屉选区后收起；文稿最大化/窄屏单面模式中选择故事区会回到任务工作区并保留打开的文稿 dock。移除 AgentWorkspace 标题行的故事/交付重复按钮，“打开文稿”仍在原标题行右侧，“文稿工作区”侧栏入口仍保留原动作。调整折叠 rail 的项目名布局、文稿/设置动作和焦点环，使其落在 36px 边界内；保留隐藏任务列表退出 Tab 序列的既有规则。
- RED / GREEN：新增 SidebarNav 折叠态可达测试和 ProjectShell 导航/文稿状态测试。实现前聚焦组 **32 passed / 2 failed**，两个新增判据因缺少“创作工作区”左栏而红；实现后 **36 passed**。扩充真实浏览器边界测试又发现旧“展开任务侧栏”框为 x=12, width=28，在 36px rail 外多 4px，旧文稿/设置按钮只有 20px 点击宽度。根因是 rail 收至 36px 时 header/footer 横向 padding 与隐藏标签仍参与 flex 排布；修复为折叠时项目名改用 sr-only、不参与布局，固定动作居中并保留可访问名称/标题，焦点环绘于按钮内。
- 文稿保留判据：最大化文稿时切到故事资料，文稿文本、选区、180px scrollTop、未保存状态都保留；CodeMirror undo 仍能撤销回原始文稿。原“打开文稿”标题行按钮仍打开 dock，侧栏“文稿工作区”仍执行原入口。
- 验证命令 / 环境 / 结果：`npm --prefix frontend test`：**54 files / 699 passed**；`npm --prefix frontend run typecheck` 通过；`npm --prefix frontend run build` 通过，主 JS **1,171.05 KB**，Vite 保留已有的 >500 KB chunk 提示。`STORYIDE_PYTHON=.venv/Scripts/python.exe npm --prefix frontend run test:browser -- browser-tests/sidebar-state.spec.ts` 在 throwaway vault 上 **4 passed**；截图门专测 **1 passed**。真实视口为 1440×900、1024×768、390×844；折叠 rail 为 36px，故事/交付目标为 36×36，折叠展开、新建、故事、交付、文稿、设置各动作均实测 ≥24px 且边界不越轨；焦点环可见，键盘 Enter 可打开故事资料。截图见 [改动前（GitHub HEAD 布局的临时 DOM 基线重建）](implementation/evidence/m02-a/before.png) 与 [改动后](implementation/evidence/m02-a/after.png)。基线图仅在 Playwright 页面中按 HEAD 既有 header 按钮复原，没有 checkout 或改写产品文件。浏览器运行使用项目 Windows venv，并限定 NOTES_DIR 在系统临时 vault；真实 vault 未访问。
- 未做 / 风险 / 阻塞：未运行全量 Python 或全量 Browser suite；M02-A 不改后端/API/schema。全量前端测试、类型与生产构建已覆盖本切片。真实 Provider、RET 和真实 vault 均未运行。
- 退出条件逐项结论：故事/交付入口从左侧可达，折叠/窄屏/键盘选区通过；任务选择可回到任务视图；标题行“打开文稿”和侧栏“文稿工作区”原位、文案、动作保留；文稿 dock、草稿、undo、选区与滚动均通过。**M02-A 完成，开始 M02-B 人物/地点统一资料卡样板。**
- 提交或未提交状态：未暂存、未提交、未推送；用户共享索引未改动。

### DEV-20261001-101 — M02-B 人物/地点资料卡样板与共同编辑合同

- 日期 / 实施者：2026-10-01 / Codex。依据：作者启动 M 计划；[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §5 M02-B、TODO-004/005；基于 GitHub `main` HEAD `9f8cab06a40bd594d0463586503fdca8751d842f`，工作树保留此前 M01/M02-A 修改。
- 改动范围与原因：人物与地点共用可保存/取消的资料卡；实体详情有/无来源文档均可编辑，CAS 冲突保留草稿并显式读取最新版本、作者选择 rebase；来源 marker-bound entity PATCH 返回 `document_sync` receipt，无来源结构化实体明确不伪造文档回执。添加关系时固定一端、按项目 independently search/paginate 另一端；类型遵循服务端端点 kind 合同。认知摘要按人物 knower 或非人物 record 查询，显示服务端解析的 knower 名称，并支持分页；未登记与显式 `unaware` 分开。扩展 query project scope、status=all 搜索与空页状态。未新增 schema。
- RED / GREEN：实体 PATCH receipt、stale draft 恢复、无来源资料编辑、关系 counterpart 独立搜索、非人物认知摘要与分页均有先红后绿的聚焦判据。前端全量中额外发现认知下一页桩重复返回旧 ID，以及冲突卡用了设计 token 不支持的颜色类；修正 fixture 与 token 后完成最终回归。
- 验证命令 / 环境 / 结果：`npm --prefix frontend test -- --reporter=dot`：**54 files / 712 passed**；`npm --prefix frontend run build`（含 typecheck）：通过，Vite 对约 **1,185.28 KB** 主 chunk 发出既有 >500 KB 建议警告；`PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_story_api.py tests/test_story_state.py tests/test_story_knowledge.py --tb=short`：**60 passed, 1 existing StarletteDeprecationWarning，vaultguard clean**；`$env:STORYIDE_PYTHON='<REPO>\.venv\Scripts\python.exe'; npm --prefix frontend run test:browser -- browser-tests/story-face.spec.ts`：**16 passed**，使用 Playwright throwaway vault。浏览器覆盖实体取消/保存与 marker、旧 revision rebase 保留并发字段、地点的非人物认知、按类型注册双向端点兼容的关系；未触碰真实 `data/.storyide/`。
- 未做 / 风险 / 阻塞：M02-C 仍须补 relationship PATCH 的同步/receipt，关系/事件/事实等列表分页上限，以及其余资料类型和事件卡；OPEN-036/037 部分关闭而非整体关闭。未运行全量 Python、完整 browser suite、真实 Provider canary、真实 vault 操作或 mutation battery。
- 退出条件逐项结论：人物/地点完成查看、编辑、取消、保存、重开及冲突显式恢复；人物与非人物认知边界可见；从当前卡片独立搜索并创建关系。**M02-B 完成，当前开始 M02-C。**
- 提交或未提交状态：未暂存、未提交、未推送；所有早前变更均保留。
- 下一步：M02-C 先为关系更新同步、事件作者确认编辑及剩余列表硬分页添加 RED 判据，再扩展组织、世界规则、物件与术语卡片，验证 8 类资料共同编辑合同。

### DEV-20261001-102 — M02-C 其余资料类型、关系和事件卡

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §5 M02-C、TODO-004/005；以 GitHub `main` HEAD `9f8cab06a40bd594d0463586503fdca8751d842f` 为基线，保留 M01/M02-A/B 的共享工作树修改，未暂存或提交。
- 改动范围与原因：在既有实体 owner 上加入组织/势力、世界/规则、物件/物品、术语的类型字段和摘要提示；补齐 story records 列表的 project scope、默认 50 / 最大 200、offset 与 `has_more`；增加精确事件 ID 读取 API。故事线面板现展示当前线关联事件卡片，含概要、故事时点、发生状态和按需展开的依据；引用落在首屏事件页之外时按稳定 ID 取详情，不再在每条故事线下渲染全项目事件维护表。关系 PATCH 使用 revision/更新时间 CAS，并通过既有 marker-bound 文档同步 owner 返回 `document_sync` receipt；无来源文档明确返回 `null`，未知结果保留可核对状态。没有新增数据库 schema。
- RED / GREEN：新增关系冲突/文档同步、关系与事件项目隔离、非人物资料类型字段、事件稳定 ID 读取及分页合同测试；浏览器判据覆盖事件卡只展示当前故事线引用项、首屏外事件精确读取和四类非人物资料创建。新增用例先在实现前红，再随对应 owner/界面实现转绿；具体判据及响应见[阶段证据](implementation/evidence/m02-c/DEV-102.md)。
- 验证命令 / 环境 / 结果：`$env:PYTHONPATH='tests'; .\.venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_api.py tests/test_story_state.py tests/test_story_knowledge.py --tb=short`：**67 passed**，vaultguard clean，1 条既有 Starlette/httpx deprecation warning；`npm --prefix frontend test -- --run src/features/story/StoryPanel.test.tsx src/state/story.test.ts src/services/story.test.ts`：**111 passed**；`npm --prefix frontend run build`：成功（主 JS 1,202.74 KB，Vite >500 KB 提示）；`$env:STORYIDE_PYTHON='<REPO>\.venv\Scripts\python.exe'; npm --prefix frontend run test:browser -- browser-tests/story-face.spec.ts`：throwaway vault **17 passed**。未访问真实 vault。
- 未做 / 风险 / 阻塞：M 合同 §5 的页面 DOM 同时最多 50 张结果卡与单次结构写/证据页 ≤512 KiB UTF-8 JSON 预算未完全落实，登记为 OPEN-038/039，归 M07 统一收口；本切片未运行全量 Python、完整前端/browser suite、真实 Provider canary、真实 vault 操作或 mutation battery。
- 迁移 / 恢复影响：无 schema 变更；事件详情只读取现有 `story_events` owner；关系更新沿用当前关系行、CAS 与既有文档操作回执，不增加备份/升级/删除表。
- 退出条件逐项结论：组织、世界规则、物件、术语、关系、事件已接入共用资料交互；当前线事件可浏览及按需取依据；story 列表响应具项目范围和分页合同。**M02-C 完成，当前进入 M02-D。** 两项统一传输/DOM 预算仍是 M07 的显式未闭合项。
- 下一步：M02-D 复核原文稿关闭/保存反馈、历史版本表单重置和 IME 组合输入守卫；已有证据可复用，发现缺口再按 RED/GREEN 修复。

### DEV-20261001-103 — M02-D 文稿反馈复核与历史版本表单修复

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §5 M02-D；本片只改历史版本表单，不改文稿入口、编辑器恢复状态、后端或数据库。
- 复核与 RED：文稿脏标签关闭保护、保存反馈、中文编辑器 IME 路径已有 [editor browser tests](../frontend/browser-tests/editor.spec.ts) 覆盖，未改既有路径；历史版本“存为新版本”有三个复现缺口：网络请求发出即清空说明、拒绝后说明丢失、输入法选词 Enter 会提交。为这三种结果先加判据；实现前 `HistoryPanel.test.tsx` **3 failed**，读数分别证明提前清空、拒绝丢字与组合输入误提交。
- 实现与 GREEN：在 [HistoryPanel](../frontend/src/features/story/HistoryPanel.tsx) 等待 `create` 返回；仅 `ok` 后清空仍与提交值相同的输入；请求期间禁用重复提交；`isComposing` 或键码 229 时不拦截 IME Enter。拒绝、未确定或服务端失败均保留说明，供作者核对/继续处理。
- 验证命令 / 环境 / 结果：聚焦文稿/历史/编辑器 suite（命令见[阶段证据](implementation/evidence/m02-d/DEV-103.md)）**50 passed**；`npm --prefix frontend run build`（包含 typecheck）通过，主 JS **1,202.95 KB**，保留既有 >500 KB 提示。浏览器门 `editor.spec.ts -g "中文输入法|关闭带草稿|模型没配好"`：throwaway vault **3 passed**，覆盖真实输入法合成、未保存标签关闭保护与人工保存回读。沙箱内第一次浏览器启动在 uv trampoline 报 permission denied、尚未启动应用；经授权使用本机进程权限后同一命令通过。没有真实 vault 或 provider 调用。
- 迁移 / 恢复影响：无 schema；版本创建继续使用现有 Story Commit 服务端 owner，草稿文本仅在服务端明确确认成功后清理。
- 退出条件逐项结论：文稿关闭/保存路径复用证据通过；历史版本说明仅成功回执后清空、拒绝时留存；IME 组合期间不提交。**M02-D 完成，M02 整体退出，当前进入 M03-A。**
- 下一步：M03-A 分层章节材料身份、时间、范围和来源缺口；所有“前文”语义继续遵守 OPEN-018 双轴未裁决定。

### DEV-20261001-104 — M03-A 章节材料分层与发送前复核

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §6 M03-A、TODO-007；承接 M02-D。OPEN-018 保持未裁定。
- 改动范围与原因：RAG 证据窗口保留命中段与必要相邻段、原始换行和精确文件偏移；嵌入式正典块命中时保持 marker 边界。RAG 证据块作为整体参加预算，超限整块省略并显式记缺口。稿件顺序更早的章节正文改为带状态的 `chapter_text` 可选证据，不再冒充章节契约或必需约束；只对这类正文绑定章节披露范围，保持目标章契约与两条顺序轴独立。叙事任务在入队前与 worker 调用 provider 前都重建/比较上下文；过期任务映射为 `stale`，必需上下文超预算时拒绝入队或发送。Agent 私有 source-selection options 留在项目内的叙事记录，provider prompt 使用范围投影清单且不带私有 options/完整项目库存；无 schema 变更。
- RED / GREEN：新增相邻否定/交接证据与 raw offset、原子证据预算、manifest 对齐/来源漂移、草稿候选不进入 canon 上下文、稿件顺序/章节状态、计划事件非必需、Agent/narrative 必需预算阻塞、预览后/排队后来源变化拒绝、Agent provider prompt 隐藏来源 ID 等判据。新增用例实现前观察到对应红项；扩展回归中又复现三处回归：嵌块命中扩窗带出整行外文字段、`context_options` 进入 Agent provider-visible context、通用 `chapter` 记录绑定误挡目标章来源；逐一修复后全组转绿。新增批次前文检查断言 path、当前 revision ID 和原文 content fingerprint；它直接通过，确认 existing chapter-owner mapping 已把真实 Markdown 正文与版本绑定，无需另加运行时逻辑。摘要/原文冲突复用现有外部编辑索引失效测试，证明检索跟随现行 Markdown，不把派生索引升格为 canon；`project_summary.content_summary` 是预览库存字段，不作为 provider 输入。
- 验证命令 / 环境 / 结果 / 证据：`$env:PYTHONPATH='tests'; $env:PYTHONIOENCODING='utf-8'; .\.venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_context_prep_service.py tests/test_context_prep_fixture.py tests/test_chapter_sequence.py tests/test_agent_context_binding.py tests/test_ai_jobs_rag.py tests/test_story_relationship_phases.py tests/test_story_api.py tests/test_narrative_director.py tests/test_story_rag_invalidation.py tests/test_story_context_connection_scope.py tests/test_http_context_router.py tests/test_agent_tool_scope_owner.py tests/test_agent_tool_scope.py tests/test_agent_tool_registry.py tests/test_agent_tool_contracts.py tests/test_agent_context_scope.py tests/test_agent_context_budget.py tests/test_agent_audit_remediation.py tests/test_agent_capability_integration.py --tb=short`：**291 passed**，vaultguard clean；唯一 warning 为既有 Starlette/httpx deprecation。两条 after-queue worker 判据单独确认 provider 调用次数为 0。细项见[阶段证据](implementation/evidence/m03-a/DEV-104.md)。
- 未做 / 风险 / 阻塞：未运行完整 Python、前端、浏览器、mutation battery 或真实 Provider canary；未读写真实 vault。stub/offline 测试不证明生成质量。OPEN-018 未裁定；OPEN-038/039 仍由 M07 收口。
- 迁移 / 恢复影响：无数据库 schema、路由契约或备份格式迁移；复用 `narrative_runs.context_manifest_json` 已有项目行保存可重放选项，无新增持久化 owner。
- 退出条件逐项结论：否定/因果相邻证据、marker 边界、候选/计划与事实区分、来源 revision 漂移、Agent 与 narrative 总预算、provider 前复核和项目/POV 过滤均有固定判据；实际模型输入与 provider-visible manifest 绑定，缺口可观察。**M03-A 完成，当前进入 M03-B。**
- 提交或未提交状态：工作树沿用此前用户修改；未暂存、未提交、未推送。
- 下一步：M03-B 先测作者创作指导与固定输出协议分层、必需变量/上下文和结构校验；provider canary 继续需要单独授权。

### DEV-20261001-105 — M03-B 创作指导与固定协议

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §6 M03-B、TODO-013；承接 M03-A。来源上下文继续沿用 M03-A owner；OPEN-018 保持未裁定。
- RED / 发现：先添加失败判据，验证模型任务输出会忽略未定义根字段、必需文本可为空、作者语言/格式要求与服务端输出合同可能混淆、任务入队后 provider 配置变化仍会调用 provider；均按具体目标路径观察到失败。随后检查空草稿边界，发现纯文本 draft 绕过结构校验并把空响应记为成功；新增 worker 级用例先红后绿。只读 review 又分别复现嵌套候选结构、空必需章节正文和瞬时模型目录元数据问题，修复前 **5 failed**。
- 实现：每次 narrative run 将作者 `author_instruction` 与服务端按 task kind 生成的版本化输出协议分开；worker 入 provider 前验证 kind、协议版本、输出模式及完整协议一致。结构结果拒绝缺失/未知字段和错误/空字段；设定候选、风险、审稿发现均验证嵌套对象形状，纯文本草稿拒绝空或非字符串结果。必需 context gap 超预算或内容为空时在入队与 worker 发送前均显式阻止；worker 对上下文重新计算并对服务端生成的 provider/model/timeout/secret epoch 非秘密快照做漂移检查。瞬时模型能力缓存不作为持久配置身份；目录刷新能力数据不推进作者配置 epoch。credential secret 不进入 run/job JSON；复用现有 JSON owner，无 schema 或备份格式变更，也未新增模板引擎。
- 验证命令 / 环境 / 结果 / 证据：项目 Windows venv，`$env:PYTHONPATH='tests'; $env:PYTHONIOENCODING='utf-8'; .\\.venv\\Scripts\\python.exe -m pytest -q -p vaultguard tests/test_ai_jobs_rag.py tests/test_narrative_director.py tests/test_story_api.py tests/test_agent_release_hardening.py tests/test_chapter_sequence.py tests/test_context_prep_service.py --tb=short`：**136 passed**，vaultguard clean；唯一 warning 为既有 Starlette/httpx deprecation。新增缺口用例修复后 **7 passed**；RED 集合 **5 failed**。`git diff --check` 已运行；py_compile 首次在受限沙箱中报 `uv trampoline failed to spawn Python child process (permission denied)`，待 elevated 重跑。细项见[阶段证据](implementation/evidence/m03-b/DEV-105.md)。
- 未做 / 风险 / 阻塞：未运行完整 Python/前端/浏览器/mutation battery、真实 Provider canary 或真实 vault；stub 只验证合同和状态，不证明生成质量。测试保留既有 Starlette/httpx deprecation warning。代码审查的原三项 Important 已按 RED 用例修复，正在等 reviewer 复核。
- 迁移 / 恢复影响：无数据库 schema、路由或备份格式变化；配置快照位于现有项目内 narrative run/job JSON，API key 不持久化；Agent credential rotation 的既有错误语义保留。
- 退出条件逐项结论：作者语言/指导与固定字段协议分离；未知/错误嵌套结构、空必需文本及空草稿显式失败；M03-A required context、budget 与来源 fingerprint 在入队和 provider 前复核；配置快照可追溯且不含 secret，设置变化时 provider 调用数为 0。**M03-B 完成，当前进入 M04-A；阶段复核待 reviewer 对修复复查。**
- 提交或未提交状态：工作树沿用此前用户修改；本轮未暂存、未提交、未推送。
- 下一步：M04-A 先冻结章节目标清单与 revision/hash，再对照现有 review/artifact owner 建立完整结果报告合同；目标缺失不由模型补造。

### DEV-20261001-106 — M03-B 独立复核收尾：Windows 凭据锁等待

- 日期 / 实施者：2026-10-01 / Codex。依据：M03-B 最终只读复核，承接 DEV-20261001-105 与[阶段证据](implementation/evidence/m03-b/DEV-105.md)。
- 复核发现与修复：复核确认凭据 HMAC 指纹、逐字段持久上下文限额和 provider dispatch lease 的其他问题均已关闭；剩余 Windows 问题是 `msvcrt.LK_LOCK` 等待十次后抛出 `EDEADLK`，而慢速 provider 请求可能持有同一配置锁超过该窗口。新增模拟 Windows 分支的回归判据，先红（收到 `EDEADLK` 后异常逸出），再让该锁只在 `EDEADLK` 时重试；权限、文件句柄及其他错误继续直接上报。复核未发现其他 Important 或 Critical 问题。
- 验证命令 / 环境 / 结果 / 证据：Windows 分支模拟测试 `$env:PYTHONPATH='tests'; $env:PYTHONIOENCODING='utf-8'; .\.venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_provider_credentials.py::test_windows_provider_lock_retries_after_msvcrt_lock_timeout --tb=short` 先 **1 failed**（锁超时未重试），修复后 **1 passed**、vaultguard clean。M03-B 受影响回归追加 `tests/test_provider_credentials.py` 后为 **150 passed, 1 warning**，vaultguard clean；唯一 warning 是既有 Starlette/httpx deprecation。该测试模拟 Windows 分支，不替代实际 Windows 多进程运行验证。完整命令见阶段证据附件。
- 未做 / 风险 / 阻塞：未运行完整 Python、前端、浏览器或 mutation battery；未访问真实 vault，未运行真实 Provider canary。实际 Windows 环境未验证；provider lock 的跨进程实测仍由既有 POSIX 子进程测试覆盖，新增模拟只针对 Windows 重试分支。
- 迁移 / 恢复影响：无 schema、路由或备份格式变化；外部 provider registry 格式兼容不变。
- 退出条件逐项结论：复核提出的问题均由 RED/GREEN 判据修复，受影响回归全绿；**M03-B 最终复核关闭，当前继续 M04-A。**
- 提交或未提交状态：保留工作树已有修改；未暂存、未提交、未推送。
- 下一步：按 M04-A 冻结显式章节目标与正文版本，再实现报告覆盖、状态及可定位逐字证据校验。

### DEV-20261001-107 — M04-A 目标审稿报告合同

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §7 M04-A、TODO-006；M03-B 已完成最终复核。
- RED / 发现：章节目标必须来自作者显式合同，缺失时不得由模型补造；入队读取与冻结间可能发生目标变化，因此增加快照竞态判据（修复前未拒绝）；独立复核还发现模型可用大量 JSON 后空白绕过紧凑报告 512 KiB 上限，新增原始响应字节判据（修复前任务错误地成功并持久化）。目标覆盖/状态、重复或未知 ID、引文、版本和无目标章节等判据均要求无效输出明确失败，不能自动全通过。
- 实现：`chapter.contract.goals` 只接受最多 32 条 `{id,text}`，缺失/空清单明确标为 unconfigured；冻结章节 revision、正文 hash、goal fingerprint 与稳定 ID。review 输出协议升为 v3，要求逐目标 `completed` / `unmet` / `unknown`、理由和正文逐字证据（含起止 offset 与 revision ID）。服务端校验完整覆盖、身份、状态、证据边界与版本，并生成 `pending_author_review` 的规范报告；不把可定位证据当作语义判断正确。任务入队、provider 调用前及生成后均复核来源新鲜度；原始 UTF-8 响应和完成报告各自不得超过 512 KiB。无 schema、API 路由或备份格式变化；目标无配置时模型不得增添结果。
- 验证命令 / 环境 / 结果 / 证据：原始响应超限回归先 **1 failed**（任务 status 为 succeeded），加入 worker 上限后 **1 passed**；叙事审稿与 AI 协议聚焦集 `PYTHONPATH=tests; PYTHONIOENCODING=utf-8; .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_narrative_director.py tests/test_ai_jobs_rag.py --tb=short`：**86 passed**，vaultguard clean。受影响后端集再加 story API、release hardening、chapter sequence、context prep、provider credentials、review API 与 snapshot extensions：**181 passed, 1 existing Starlette/httpx deprecation warning**，vaultguard clean。`py_compile` 通过；`git diff --check` 退出 0（仅报告工作树既有 LF→CRLF 警告）。独立只读复核无发现。详情见[阶段证据](implementation/evidence/m04-a/DEV-107.md)。
- 未做 / 风险 / 阻塞：未运行完整 Python、前端、浏览器、mutation battery、真实 Provider canary 或真实 vault；fake provider 只验证合同与状态，不证明生成质量。作者仍需逐条判断审稿语义；M04-B 将交付可操作报告与证据定位。
- 迁移 / 恢复影响：无数据库 schema、路由或备份格式变化；复用当前 narrative run/job JSON 与现有章节 revision。
- 退出条件逐项结论：作者目标稳定身份及正文版本已冻结；目标逐项覆盖、精确引文定位、非法状态/无证据拒绝、未配置目标、快照竞态、运行中来源变化和 UTF-8 预算均有固定判据；报告保持 `pending_author_review`。**M04-A 完成，当前进入 M04-B。**
- 提交或未提交状态：保留工作树已有修改；本轮未暂存、未提交、未推送。
- 下一步：在现有任务成果区展示目标判断和证据；实现正确 revision 定位、过期提示、作者意见编辑与选择，并按计划补前端交互回归。

### DEV-20261001-108 — M04-B 可操作审稿报告

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §7 M04-B、TODO-006；M04-A 报告合同已完成。
- RED / 发现：章节报告已加载后再保存章节，前端未重新读取服务端 freshness；新加的 `markSaved` 指纹变化判据先红（仍显示旧报告且选择未锁定）。只在加载/刷新时检查不能覆盖报告显示期间发生的版本变化；点击时也需要再核对，以封住展示与作者操作之间的窗口。独立复核还发现：旧版本文档已在干净标签打开时，定位不能留在旧正文；以及报告 GET 延迟期间标签推进到新 revision 时，迟到响应不得回滚标签。两项均先以集成判据锁定失败行为后修复。
- 实施：增加项目和章节限定的 `GET /api/story/narrative-runs/latest-review` bounded projection，响应只包含最新 run 状态、章节、发现、目标报告和必要来源路径，不回传 durable job、Provider 原文或 context manifest；每次读取重新计算 freshness，响应上限 512 KiB，stale 时不返回 source path。`ChapterReviewReport` 挂在已有 Agent 时间线，目标判断、引文、发现和作者选择可见；选择、备注与额外要求仅暂存于当前页面，未写入持久存储。证据跳转复用现有 DocumentDock，并校验当前文本引文、Python offset 到编辑器 UTF-16 选区；保留未保存正文。后续只监听打开文档的版本指纹/远端版本变化（不订阅逐字符草稿），一旦变化即锁住操作并重新读取；纳入修稿与打开证据前再次请求服务端，核对 run、freshness 和 evidence revision。未保存的本地章节也锁住依据类操作；stale 时清掉所选项，读取失败或结果已变化时保持锁定并明示原因。旧版本仅在请求起点仍干净且其 base fingerprint 未变化时才允许从服务端刷新；迟到旧响应由 compare-and-swap 拒绝，标签已推进的新正文和 dirty draft 均保留。复核结论记入阶段证据。
- 验证命令 / 环境 / 结果 / 证据：章节保存变更判据先 **1 failed**（没有 stale 提示），新增行为后报告卡 **10 passed**；延迟 GET 保护及 DocumentDock 状态的 `ProjectShell`/documents 聚焦套件 **49 passed**。前端 `npm --prefix frontend run typecheck` 通过；`npm --prefix frontend test -- --run`：**56 files / 754 passed**；`npm --prefix frontend run build` 通过，主 JS 1,219.70 kB，保留既有 500 kB 建议警告。浏览器门使用 `STORYIDE_PYTHON=<REPO>\.venv\Scripts\python.exe` 和本机 loopback，`npm --prefix frontend run test:browser` **104 passed**（3.5 分钟）。后端最新报告 API/service 聚焦回归 **2 passed, 1 existing Starlette/httpx deprecation warning**，vaultguard clean；沙箱首次拒绝项目 venv 启动子进程，重试获准后完成。最终独立只读复核未发现阻断项。`git diff --check` 退出 0，仅有 LF→CRLF 工作树警告。详情见[阶段证据](implementation/evidence/m04-b/DEV-108.md)。
- 未做 / 风险 / 阻塞：未运行完整 Python、mutation battery 或真实 Provider canary；没有读取或修改 `data/.storyide/`。全量浏览器门验证的是当前 production bundle 的既有工作流，不替代 M04-C 的确认快照/修稿候选端到端验收。构建仍有主 bundle 超过 500 kB 的提示，归 M07 统一评估；无阻止进入 M04-C 的新问题。
- 迁移 / 恢复影响：无 schema、持久选择或备份格式变化；M04-B 选择只在页面内，刷新不承诺保留，快照创建和修稿候选由 M04-C 负责。既有 project-scoped route 和章节 revision 链复用。
- 退出条件逐项结论：最新报告在已有任务时间线可见；目标状态和发现不预选；精确证据只打开对应章节，正文未匹配时不定位；章节保存后或远端版本更新会重新核对；stale、核验失败、run 更替及未保存正文都不会接受旧证据/旧选择。干净的旧标签可刷新到请求时仍为基线的服务器版本，但迟到响应不能覆盖期间更新的正文。前端全量、构建、浏览器全门和后端路由/service 聚焦回归已通过。**M04-B 完成，当前进入 M04-C。**
- 提交或未提交状态：保留工作树已有修改；本轮未暂存、未提交、未推送。
- 下一步：在 `story_review` 现有 author-controlled proposal/artifact owner 中设计并实现一次性确认快照，固定报告、目标和正文版本以及作者选项；修稿只消费已确认快照并生成关联原文与报告的新候选，绝不自动应用。

### DEV-20261001-109 — M04-C 确认快照与修稿候选

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §7 M04-C、TODO-006；作者明确批准将确认快照写入 narrative run `input_json`，复用 durable job 与 `draft_candidates`，不增加 schema。
- 改动范围与原因：fresh 审稿报告允许作者确认修稿；服务端在 `narrative_runs.input_json.chapter_review_snapshot` 冻结报告 ID/fingerprint、章节 revision/body hash/goals fingerprint、精确正文、选中项/证据/作者文本和确认时间。项目限定的确认、刷新恢复、显式启动、候选暂存/查看全程复用现有 owner；相同幂等请求回同一 run，异参冲突。worker 在调用 Provider 前及生成后核对章节和报告来源，只允许成功 run 输出创建候选，候选不自动应用。报告卡能从刷新后的 queued 状态启动同一 durable run，避免仅入队却不执行。测试 stub 对非流式请求返回标准 JSON，显式 stream 继续 SSE。
- RED / 复核发现：worker 调度原来由调用者显式 `/run`，报告卡确认成功只入 durable queue 未启动任务；UI 判据先红后绿。浏览器 provider 用例还揭示 stub 对非流式请求总回 SSE，按 JSON 读取失败，协议回归先红后绿。只读代码复核发现确认接口返回完整 run 会重复携带快照、context manifest 与 job prompt；各项各自低于上限时合并响应仍超预算。新 100,000 个 CJK 字符章节判据修复前测得 **605,234 bytes**（上限 524,288），确认回执现仅投影 `{id,status,created_at,updated_at,error_code}`；前端区分此窄回执和显式运行接口响应。
- 验证命令 / 环境 / 结果 / 证据：项目 venv 执行 `PYTHONPATH=tests; PYTHONIOENCODING=utf-8; .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_api.py tests/test_narrative_director.py tests/test_agent_stub_provider.py --tb=short`：**132 passed，vaultguard clean**，1 个既有 Starlette/httpx TestClient deprecation warning。`npm --prefix frontend test`：**56 files / 762 passed**；`npm --prefix frontend run typecheck` 与 `npm --prefix frontend run build` 通过，主 JS 1,233.89 KB，保留 Vite >500 KB advisory。项目 venv + throwaway vault 生产 bundle 用例 `npm --prefix frontend run test:browser -- --grep '作者确认章节报告后执行 durable job'`：**1 passed**，确认、执行、候选暂存/查看和刷新恢复均覆盖；原章节没有被写入。M04-C 全量 Browser 曾 **102 passed / 3 failed**（1,000 MD 性能项及两项 story-face locator 检查）；三个失败项隔离重跑 **3/3 passed**，故该整套 run 仍不记全绿，留待 M07 重跑。修改文档锚点检查 **397 项：383 OK、5 无从判断、9 上游不可核对、0 缺陷**；`git diff --check` 通过，仅有既有 LF→CRLF 提示。详细事实与命令见[阶段证据](implementation/evidence/m04-c/DEV-109.md)。
- 未做 / 风险 / 阻塞：未运行完整 Python、真实 Provider canary、mutation battery 或真实 vault；浏览器临时数据在系统临时 vault。stub 不代表真实写作质量；全量 Browser 尚需整套复验；OPEN-038/039 的其他 owner 预算仍在 M07。
- 迁移 / 恢复影响：未增加 schema、备份字段或版本；快照作为 narrative run 持久输入与 job 一同可恢复，候选沿用既有项目隔离、备份/恢复/删除及 apply freshness owner。未知、失败、取消和 stale 不伪装成功。
- 退出条件逐项结论：报告/章节/作者选择进入确认时快照；durable job 与快照原子关联；刷新/重启按幂等键和服务端 run 恢复；成功候选可追溯报告、正文版本和确认 run；失效来源不触发或发布候选；候选查看不写正文。**M04-C 完成，当前进入 M05-A（段落级对比和局部接受）。**
- 提交或未提交状态：保留原混合工作树与共享索引；未暂存、未提交、未推送。
- 下一步：围绕 TODO-008 先核实现有 artifact diff、章节候选与写入授权 owner，确认段落拆分/合并/移动/重复文本的安全处理、局部接受结果和手工编辑预览/hash/revision 约束，再实施 M05-A。

### DEV-20261001-110 — M05-A 段落级对比和局部接受

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §8 M05-A、TODO-008；基于 GitHub `origin/main` HEAD `9f8cab06a40bd594d0463586503fdca8751d842f`，保留 M01–M04 共享工作树的未提交改动。
- 改动范围与原因：在 [diff domain](../frontend/src/domain/diff.ts) 加入段落对比/组合，保留 Markdown raw slices，按有限 LCS hunk 支持拆分、合并和唯一移动，重复段落不自动配对；超 4,000,000 格或 512 KiB 比较预算时显式退回全文手工编辑，桌面并列、窄屏切换、每页最多 50 项。新 [DraftCandidateReview](../frontend/src/features/agent/DraftCandidateReview.tsx) 提供默认保留原稿、局部接受、手工编辑、撤销、候选刷新恢复、保存预览和作者显式应用。后端 PATCH 工作副本使用候选 content hash + chapter revision CAS；apply 使用相同 hash/revision 再核对并复用既有章节 adapter/Story Commit。正文 hash 不变的全选结果通过 staged candidate `updated_at != created_at` 派生 `has_working_copy`；没有新增 schema。PATCH/apply JSON 均受 512 KiB 限制，过大返回 413；全局 GET 响应与页面 DOM 预算仍登记 OPEN-038/039，由 M07 收口。详细合同、RED/GREEN 与运行证据见[阶段附件](implementation/evidence/m05-a/DEV-110.md)。
- RED / GREEN：刷新恢复用例先发现“选择结果正文等于生成原文”时保存按钮被禁用；UI 以初始混合稿作为未保存候选基线后可同值 PATCH 并恢复 checkbox/preview。后端 `has_working_copy` API/store 判据先以 KeyError 红；实现后项目限定同值保存恢复。CJK 超限 API 判据发现原 NarrativeError 统一映射为 400；新 `request_too_large` 明确映射 413，原 M04-C 的超项数状态保持不变。段落层 RED/GREEN 与具体边界见[阶段附件](implementation/evidence/m05-a/DEV-110.md)。 只读复核发现的 fenced marker、超大 PATCH 附加字段、空候选默认正文和已保存 preview 恢复回归均先 RED 后 GREEN；最终复核未发现阻断项。
- 验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend test`：**57 files / 774 passed**；`npm --prefix frontend run typecheck`：通过；`npm --prefix frontend run build`：通过，主 JS **1,251.10 kB**，有 Vite >500 kB advisory。PowerShell 设置 `$env:PYTHONPATH='tests'`、`$env:PYTHONIOENCODING='utf-8'` 后，项目 `.venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_api.py tests/test_narrative_director.py tests/test_draft_apply_race.py --tb=short`：**112 passed**，vaultguard clean，1 个既有 Starlette/httpx TestClient deprecation warning。设置 `$env:STORYIDE_PYTHON='<REPO>\.venv\Scripts\python.exe'` 后运行 `npm --prefix frontend run test:browser -- browser-tests/chapter-review-revision.spec.ts`：throwaway vault **1 passed**，覆盖局部接受、保存 preview、刷新恢复同值候选、显式应用和正文读回。修改文档集合锚点检查退出 0：397 anchors = **383 OK、5 无从判断、9 上游不可核对、0 缺陷**；默认全量扫描退出 1，2,838 anchors 中有 **2 条既有 P01 历史文档 `backend/ai.py` 行号漂移**，不在本阶段变更范围；`git diff --check` 退出 0，Git 提示工作树 LF→CRLF 转换。浏览器/pytest 首次 sandbox 拒绝项目 venv 子进程；browser 默认 POSIX interpreter path 在 Windows 也需按 `pythonCommand.ts` 合同用 `STORYIDE_PYTHON` 覆盖。使用项目 venv 获准执行后通过，没有用系统 Python替代。详见[阶段附件](implementation/evidence/m05-a/DEV-110.md)。
- 未做 / 风险 / 阻塞：未运行全量 Python 或全量 Browser；M07 需重跑整体 browser gate。候选详情 GET 仍回传全文，其总 UTF-8 JSON 响应预算归 OPEN-039/M07；全页最多 50 张结果卡归 OPEN-038/M07。未运行真实 Provider canary、mutation battery；无真实 vault 读写。
- 退出条件逐项结论：段落拆分/合并、唯一移动、重复文本、空稿/CJK、局部接受 + 手工编辑、撤销和源 revision stale 拒绝由测试覆盖；保存预览绑定候选 hash 和 chapter revision，刷新恢复 author working copy；真实浏览器显式 Apply 后章节正文更新。**M05-A 完成，当前进入 M05-B。**
- 提交或未提交状态：未暂存、未提交、未推送；保留此前共享工作树修改。
- 下一步：M05-B 为断流、超时、取消或失败中可见正文建立与正式草稿分离的恢复候选，先覆盖重启、重复回调、迟到结果、源 revision 变化与 unknown operation，再决定是否复用现有 artifact/attempt owner。

### DEV-20261001-111 — M05-B 失败正文恢复候选

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §8 M05-B、TODO-009；沿用 GitHub `origin/main` 基线及 M01–M05-A 共享工作树，不暂存或提交。
- 改动范围与原因：将已向作者展示的部分正文存成 project/session/turn/attempt 绑定的恢复 artifact，保留精确内容与 hash、源章节快照、失败原因及解决状态；不写入正式章节、不把失败回合改成成功、不存 Provider 原始帧或隐藏推理。新增候选只读查看/复制和作者主动“从残稿继续”入口。续写前及 worker 真正调用 Provider 前两次核对源版本；源变化、来源不可用、原任务尚未终态、外部副作用结果未知或提示超限时拒绝直接续写。续写创建新 turn；候选继续状态、request/turn 幂等绑定与审计事件在一个事务中落库，重复点击复用同一 turn。继续与丢弃均保留解决状态，已继续的候选不能再丢弃。新增项目容量策略：活动 turn 与 open recovery reservation 合计最多 50；恢复 artifact 未完成记录每项目最多 100，达到上限仅按最旧顺序清除已解决候选并记审计事件，open 候选不自动删除。复用现有 artifact/attempt、事件、备份/恢复和项目删除 owner，无 schema 变化。
- RED / GREEN：新增测试覆盖服务重启后正文和源快照回收、取消/失败与重复 finalizer、迟到结果、unknown operation 阻止重试、点击后至 Provider 前来源变化、成功续写生成独立 staged artifact、同候选并发续写和 reserved request id 冲突、候选继续/丢弃幂等、跨项目隔离、容量、备份/删除和解决候选保留清理。先红后绿的续写缺口包括缺少来源 worker 复核、并发重复请求绑定、resolved 候选不可丢弃及容量/清理边界。受影响套件初跑还发现既有 `run_bash` 安全用例用 Windows 反斜杠路径喂给 POSIX `shlex`，路径被转成 `C:Users...`，未触发越界守卫；测试夹具改用 `Path.as_posix()` 后先由单测复绿，运行时安全策略未变。前端覆盖完整正文读后才出现续写动作、调用 API、成功状态与解决标签；HTTP route 覆盖 202 创建、200 幂等重放及私有绑定字段剥离。具体判据见[阶段附件](implementation/evidence/m05-b/DEV-111.md)。
- 验证命令 / 环境 / 结果 / 证据：项目 venv、`PYTHONPATH=tests`、`PYTHONIOENCODING=utf-8` 下，`pytest -q -p vaultguard tests/test_agent_durability.py tests/test_agent_artifacts.py -k 'recovery'`：**13 passed, 58 deselected**，vaultguard clean。修正测试路径格式后，受影响 Agent 回归 `tests/test_agent_durability.py tests/test_agent_artifacts.py tests/test_agent_release_hardening.py tests/test_agent_audit_remediation.py tests/test_agent_context_binding.py tests/test_agent_stub_provider.py`：**129 passed**，vaultguard clean，1 条既有 Starlette/httpx deprecation warning。`npm --prefix frontend test`：**57 files / 778 passed**；`npm --prefix frontend run typecheck` 通过；`npm --prefix frontend run build` 通过（主 JS **1,254.67 kB**，Vite 仍提示大于 500 kB）。项目 venv 下 `py_compile` 四个后端模块通过。详见[阶段附件](implementation/evidence/m05-b/DEV-111.md)。
- 未做 / 风险 / 阻塞：未运行全量 Python、浏览器整门、mutation battery、真实 Provider canary 或真实 vault；M04-C 全量 Browser 与统一响应/DOM 上限仍按既有安排留给 M07。真实 Provider 行为不由 stub 结果替代。
- 迁移 / 恢复影响：无数据库 schema、artifact 类型表、路由兼容或备份格式变化；恢复内容随现有 project-scoped agent artifact 一同备份、恢复和删除。历史容量采用每项目 100 条未完成恢复候选总上限（包括 open 与 resolved），只清理已解决项；review 中指出这不等于“保留 100 条 resolved，另加 open”，当前计划只要求配置保留上限，故按显式总量上限执行。
- 退出条件逐项结论：持久可见正文与源版本可恢复；失败回合保持失败；继续建立独立、可审阅任务，双重 freshness 检查且幂等；丢弃幂等；来源 stale/未知副作用均保留查看/复制出口但阻止直接重试；项目隔离、备份/恢复、删除和有界保留有测试。**M05-B 完成，当前进入 M05-C（提交与文件同步故障矩阵）。**
- 提交或未提交状态：保留 M01–M05-A 及作者已有共享工作树修改；本阶段未暂存、未提交、未推送。
- 下一步：M05-C 先量提交成功响应丢失、DB/文件不同步、重试期间正文变化、进程重启与快照损坏，再决定是否需要最小修复。

### DEV-20261001-117 — M07 审稿提交 JSON 回执预算

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §10 M07；合并前复核 M 分支提交 `e3aea583` 后发现 `/story/review/commit` 尚未使用 OPEN-039 的统一 JSON 预算。
- 改动范围与原因：review commit 会返回完整 Story Commit snapshot，项目增长时可能超过 512 KiB。路由现在先将请求体限制在 480 KiB，超限在 `ReviewService.commit` 前拒绝；提交成功后，对过大或无法序列化的回执返回 `503 outcome_unknown`，尽可能附嵌套 commit id 供作者核对。不截断数据，无 schema、migration、备份格式或版本变化。
- RED / GREEN：新增大请求预检和大回执用例，旧代码先以 **2 failed** 暴露出仍返回 200 的问题；针对持久旧数据中可能出现的 NaN，又新增不可序列化回执测试，旧代码以 **1 failed** 返回 400。最终 review/workflow API 聚焦套件 **7 passed**，vaultguard clean。
- 验证命令 / 环境 / 结果 / 证据：`PYTHONPATH=tests; PYTHONIOENCODING=utf-8; .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_review_api.py tests/test_http_story_workflows_router.py --tb=short`：**7 passed, 1 existing Starlette/httpx deprecation warning**，vaultguard clean。更新前的提交态全量 Python 为 **1,938 passed、12 skipped、15 failed、1 warning，410.59s**，vaultguard clean；提交后 Docker release-path 索引失败已消失。15 项余下环境权限失败及分类见 [M 验收](implementation/m-acceptance.md)。详细 RED/GREEN 见[阶段证据](implementation/evidence/m07/DEV-117.md)。
- 未做 / 风险 / 阻塞：完整 Python 全套没有在这个小范围回执修复后再次运行；针对性 review/workflow suite 已覆盖变更。wheel 安装、vendor 对照、M01 条件性能差分和分享/打印独立流程仍未验证；真实 Provider canary 和真实 vault 仍未运行/访问。
- 迁移 / 恢复影响：没有 schema 或 migration 变化；超限/不可序列化回执的 idempotency key 与现有 commit 核对流程保持不变，作者先按 `outcome_unknown` 核对，不会自动重放成新提交。
- 提交或未提交状态：补充改动已提交为 `d3f1cd4`、推送至 `codex/m01-m07-implementation`，并快进合入 GitHub `main`。
- 下一步：在受限 PATH、Windows 符号链接与临时密钥 ACL 环境条件可用时，重跑全量 Python suite 并更新验收记录；当前没有新的产品阶段授权。

### DEV-20261001-116 — M07 规模预算与整体验收

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §10 M07；基线为 GitHub `origin/main` HEAD `9f8cab06a40bd594d0463586503fdca8751d842f`，承接 M01–M06-C 共享工作树。
- 改动范围与原因：关闭 OPEN-038/039。新增共享 `StoryResultPagination`，让故事资料结果视图每页最多渲染 50 张卡片并保留翻页、折叠及返回路径；新增 `backend/http/story_json_budget.py`，将故事 JSON 响应限制为 512 KiB、通用结构写请求限制为 480 KiB并保留回执空间，超过请求/响应上限不截断数据，可能已提交的过大成功回执按 `outcome_unknown` 返回。修复 Windows 文本读取的 CRLF→LF 规范化、提交夹具/R01 临时路径分隔符以及动态文档锚点测试。未新增 schema、migration、备份格式或产品版本；M04-C 按已确认方案复用 `narrative_runs.input_json`、durable job 和 `draft_candidates`。
- RED / GREEN：分页返回路径与故事线焦点恢复问题经生产 Browser 用例复现并修正；容量边界、请求副作用前拒绝、未知写回执、Windows CRLF 文件读写和文档锚点行为均纳入定向回归。此前整套 Browser 的 102/105 结果在本轮修复后重跑为 111/111；详见[阶段证据](implementation/evidence/m07/DEV-116.md)。
- 验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend test`：**59 files / 807 passed**；`npm --prefix frontend run typecheck` 与 `npm --prefix frontend run build` 通过（1,799 modules，主 JS 1,284.56 kB，保留 Vite >500 kB advisory）。项目 venv + throwaway vault 的生产 Browser：**111 passed（3.6 分钟）**；文稿打开 P95 183 ms、10 万字打开 P95 166 ms、输入反馈 P95 0.8 ms、1,000 条历史完整打开 914 ms。`docker compose config --quiet` 与 scripted `scripts/p10_core_only_demo.py` 通过。全量 Python：**1,937 passed、12 skipped、16 failed、1 warning**，vaultguard clean；16 项分别由受限 PATH 缺 POSIX 命令、Windows symlink/ACL 权限、以及未暂存文件未进入 Git 索引导致，逐项分类见 [M 验收](implementation/m-acceptance.md)。`scripts/docs_anchor_check.py` exit 0：2,837 anchors，701 OK、408 无从判断、1,728 上游不可核对；后两类不算通过。最终文档编辑后的 `git diff --check` exit 0，仅报告 Git LF→CRLF 转换提示。安装证明因项目 venv 缺 `pip` 未开始 wheel 构建；vendor 对照因固定 `<UPSTREAM>` 上游树不存在而未验证。详细命令与边界见[阶段证据](implementation/evidence/m07/DEV-116.md)。
- 未做 / 风险 / 阻塞：没有可用的 M01 同条件性能原始样本，不能给出完整阶段差分；仓库外 wheel 安装、中文路径启动与分享/打印独立用户流程未验证。未运行真实 Provider canary、mutation battery、Docker 容器 smoke 或真实 vault 操作；没有触碰 `data/.storyide/`。Python 全套 16 项未通过项不得折算为绿。
- 迁移 / 恢复影响：没有 schema 或 migration 变化，既有 project-scoped owner、CAS、备份/恢复/删除和未知结果核对路径继续有效；结果卡分页只限制同时渲染数量，不删除后续数据。
- 退出条件逐项结论：M01–M07 产品功能与 M07 可用验收已完成，OPEN-038/039 关闭；已通过的前端、类型检查、生产构建、全量 Browser、Docker 配置和 core-only 演示有当次证据。Python 全量、安装/upstream/性能差分及分享/打印仍受验收记录所列环境或基线条件限制，**不宣称全部发布门通过**。完整状态见 [M 验收](implementation/m-acceptance.md) 与 [M 交接](implementation/m-handoff.md)。
- 提交或未提交状态：保留 GitHub main 基线上的 M01–M07 与作者工作树修改；本阶段未暂存、未提交、未推送。
- 下一步：M 计划已实施完毕；没有新的产品阶段授权。若要补齐发布证明，先恢复受限命令/符号链接/ACL 条件、准备项目支持的打包工具链与固定上游只读 checkout，并选定可复现的性能比较基线，再只重跑对应未验证门。

### DEV-20261001-115 — M06-C 交付定位与连接结果核对

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §9 M06-C；承接 DEV-20261001-114，沿用 GitHub `origin/main` 基线及 M01–M06-B 共享工作树。
- 改动范围与原因：交付预检的问题链接沿用既有文稿打开路径，可定位到对应章节；Composer 对网络中断、成功状态但回执缺失/不可解析、HTTP 5xx/408 保留已冻结的正文、上下文、工作流绑定与 request id，将结果显示为待核对，并以原请求快照幂等重试。服务端可能在持久创建 turn 后、追加 queued 事件或调度失败时返回 500，因此该状态不能生成新 request id。无 schema、API、依赖或数据格式变化。详细证据见[阶段证据](implementation/evidence/m06-c/DEV-115.md)。
- RED / GREEN：服务端代码核实 `create_turn` 在事件追加与 worker 调度之前，先新增 HTTP 5xx 映射用例，旧映射将 500 标为确定失败（RED）；将 5xx/408 和无法确认的成功回执映射为 unknown 后聚焦服务测试转绿。网络中断、损坏 202 回执及“真实后端已接受后合成 500”浏览器场景均确认原请求体不变、最终只产生一个 `run_queued`。
- 验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend test -- --run --maxWorkers=1 src/services/agent.test.ts -t "server error as unknown"`：**1 passed**；M06-C 受影响 Vitest 七文件：**178 passed**；`npm --prefix frontend run build`（内含 typecheck）通过，1,798 modules，主 JS 1,280.76 kB 并提示 chunk 超过 500 kB 建议线。项目 venv 指定 Python 与 throwaway vault 下 `STORYIDE_PYTHON=<REPO>\.venv\Scripts\python.exe npm --prefix frontend run test:browser -- browser-tests/retry.spec.ts`：**4 passed**；交付和故事定位浏览器筛选：**2 passed**。独立只读复核未发现 Critical/High；命令与场景详见阶段证据。
- 未做 / 风险 / 阻塞：未运行全量 Python、全量 Browser、安装/离线、Docker、完整性能矩阵、真实 Provider canary 或真实 vault。M07 仍需完成 OPEN-038/039、完整验收矩阵与交付文档；chunk advisory 保留待整体评估。
- 迁移 / 恢复影响：没有后端或持久化变更；未知结果重试保持同一 request id 和同一提交快照，服务端幂等键用于核对已提交请求，不创建重复回合。
- 退出条件逐项结论：交付问题可打开相应文稿；首连断开保留输入并可原快照重试；损坏 2xx 回执与可能提交后 5xx 保留 request id；真实接受后重放只留一个 queued 事件。**M06-C 完成，当前进入 M07。**
- 提交或未提交状态：共享工作树修改未暂存、未提交、未推送；保留之前阶段和作者修改。
- 下一步：按 M07 矩阵执行全量 Python/前端/浏览器、安装与离线、Docker/文档、性能对照及跨流程验收，关闭或明确延期 OPEN-038/039，形成 m-acceptance 与 m-handoff。

### DEV-20261001-114 — M06-B 故事线证据路径

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §9 M06-B、TODO-011；承接 DEV-20261001-113，沿用 GitHub `origin/main` 基线及 M01–M06-A 共享工作树。
- 改动范围与原因：故事线进展按章节筛选，并将计划/已发生分组，章节与故事时点明确分列，不裁定 OPEN-018。证据跳转校验项目章节、当前文稿修订、定位范围和引文偏移，失效时不跳转。完整事件 CRUD 移入故事资料下独立“项目事件”视图；故事线仍以轻量进展和关联事件卡为主，可从进展跳到精确事件并从该页返回触发位置。此举纠正 M02-C 的全项目事件管理位置，同时保留操作能力。沿用现有分页、CAS、Story Commit、事件和文稿 owner；无 schema。详细 RED/GREEN 和局限见[阶段证据](implementation/evidence/m06-b/DEV-114.md)。
- RED / GREEN：新增的章节筛选/计划与已发生呈现、事件导航和证据失效判据先验证旧行为缺口；项目事件视图及正文/引文偏移核验后转绿。最后补充的当前正文与引文不符测试通过，并确认失败定位不会覆盖已成功的章节选择。
- 验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend test -- --run src/features/story/StoryPanel.test.tsx -t "只允许打开绑定当前章节版本且引文偏移吻合的故事线证据"`：1 passed；完整 `StoryPanel.test.tsx`：**57 passed**；`npm --prefix frontend run typecheck` 和 `npm --prefix frontend run build` 通过（1,798 modules、主 JS 1,278.39 kB，有 >500 kB advisory）。授权的项目 `.venv` Python 与 throwaway vault 下，M06-B 章节主流程 browser **1 passed**，事件登记/编辑移除/故事线进展 browser **3 passed**。默认 sandbox 的 uv trampoline 首次因 `permission denied (os error 5)` 无法启动服务；获准后用 `STORYIDE_PYTHON=<REPO>\.venv\Scripts\python.exe` 重跑通过。`git diff --check` exit 0，仍有 Git LF→CRLF 提示。命令细节见[阶段证据](implementation/evidence/m06-b/DEV-114.md)。
- 未做 / 风险 / 阻塞：未跑全量 Python、全量 Browser、vaultguard 全门、mutation battery、真实 Provider canary 或真实 vault。全量 Browser 的既有失败及性能预算仍须 M07 复核；Vite bundle advisory 未处理。
- 迁移 / 恢复影响：无 schema、API、依赖、备份格式或 Markdown 写入 owner 变化；事件和进展仍走现有 CAS 与 Story Commit，证据实时验证当前章节，不持久化模型生成快照。
- 退出条件逐项结论：章节筛选和两种发生状态分开；章节与故事时点分开；跨线共享事件可复用并精确导航；失效证据不跳转；故事线不再内嵌项目事件 CRUD；无 schema。**M06-B 完成，当前进入 M06-C（交付与连接恢复）。**
- 提交或未提交状态：共享工作树修改未暂存、未提交、未推送；保留之前阶段和作者修改。
- 下一步：M06-C 复核交付问题跳转与首次连接失败重试是否保留输入，沿用 M02-A 交付入口与现有打开文稿行为；缺口按聚焦失败测试修复。

### DEV-20261001-113 — M06-A 轻量章节任务

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §9 M06-A / TODO-010；承接 DEV-20261001-112，沿用 GitHub `origin/main` 基线及 M01–M05-C 共享工作树。
- 改动范围与原因：在 Composer 新增按需折叠的章节任务摘要，复用现有章节 contract、POV/参与人物、章节正文、Composer 当前引用预览和文档 store 的本地 dirty 状态。新章节任务通过可选 `chapterId` 创建并由应用选中；不改已有会话绑定。文稿打开复用 `requestOpenPath` / DocumentDock。无 schema、API 或依赖变化。详细行为及桌面/390px 截图见[阶段证据](implementation/evidence/m06-a/DEV-113.md)。
- RED / GREEN：章节绑定测试先 RED（创建服务收到的请求缺 `chapterId`）；修复后 state 测试通过。面板测试先因组件尚不存在而 RED；建成后覆盖无章节目标/正文、人物和 dirty 草稿、章节切换保留旧草稿、资料更新、stale/unauthorized、缺模型下手工打开。真实浏览器首次截图发现选择器过窄，调整为窄屏单独一行后验收通过。
- 验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend test -- ChapterTaskPanel.test.tsx Composer.test.tsx state/agent.test.ts --reporter=dot`：54 passed；`npm --prefix frontend test`：58 files / **788 passed**；`npm --prefix frontend run typecheck` 通过；`npm --prefix frontend run build` 通过（1,796 modules，主 JS 1,265.75 kB，仍有 >500 kB 提示）。隔离 Playwright `--grep '章节任务按需显示当前目标'` **1 passed**，临时 vault；验证模型未配置仍能通过章节入口打开正文，390px 无横溢，Tab 从 disclosure 到章节选择器。完整浏览器门 105 项：102 passed / 3 failed；隔离复跑后一个 Story Face 事件登记用例通过，事件编辑用例仍因该行同时含 loading 和 success 两个 `role=status` 而触发测试严格定位失败。1000 文档性能门隔离测得最新 open P95 为 **354 ms**，超过现有 300 ms 门；M07 复核，未记为通过。默认 sandbox 下 `.venv` uv trampoline 因 `permission denied (os error 5)` 阻止真实 Browser server 启动；用仓库支持的 `STORYIDE_PYTHON=<REPO>\.venv\Scripts\python.exe` 并经授权启动临时 vault 后完成定向浏览器用例。`git diff --check` 通过，保留现有 LF→CRLF 提示。
- 未做 / 风险 / 阻塞：完整 Browser 不全绿；1000 文档 open P95 超预算，需 M07 重新复测和归因。全量 Python、mutation battery、真实 Provider canary 和真实 vault 未运行。
- 迁移 / 恢复影响：无 schema、路由、依赖、章节存储、备份格式或 Markdown 编辑 owner 变化；章节切换添加新会话，旧会话和旧草稿仍保留。
- 退出条件逐项结论：无蓝图、已有/未保存正文、章节切换、上下文更新/stale、模型不可用、绑定会话恢复与人工编辑路径均有测试证据；M06-A 完成，进入 M06-B 故事线证据路径。
- 提交或未提交状态：修改留在共享工作树；未暂存、未提交、未推送，未执行 reset/checkout/clean。
- 下一步：M06-B 复用当前 threads/nodes/事件与文稿证据 owner，交付按章节呈现埋下/推进/回收和来源跳转；OPEN-018 未裁定时不混淆稿件顺序与故事时点。

### DEV-20261001-112 — M05-C 提交与文件同步故障矩阵

- 日期 / 实施者：2026-10-01 / Codex。依据：[M 计划](superpowers/plans/2026-09-30-todo-implementation-plan.md) §8 M05-C、TODO-012；承接 DEV-20261001-111，沿用 GitHub `origin/main` 基线及 M01–M05-B 共享工作树。
- 改动范围与原因：文档写入时把 Agent artifact ID/version、正文 hash、目标文档、目标指纹及 placement 随 applied operation receipt 同事务落库。重启后若文件写已提交、artifact 确认未落库，先核对该回执并幂等补记，不重新按当前正文构造 append/splice；记录不完整或损坏时显式 `outcome_unknown`，不重写。Story Commit 读取现将坏 JSON 和非对象快照统一拒绝为 `StoryStateError`，restore 在拒绝前不创建 checkpoint。复用现有 document operation、artifact 与 Story Commit owner；无 schema/outbox 变化。详细故障表见[阶段证据](implementation/evidence/m05-c/DEV-112.md)。
- RED / GREEN：重启恢复用例先 RED，因候选仍 staged、append 内容被重算而返回 `target_missing`；修复后同 operation id 只追加一次并最终将候选标为 applied。坏文档回执重试为 `outcome_unknown`，正文未二次写入。Story Commit 的 `"{broken"` 与 `"[]"` 判据先 RED（JSONDecodeError / 错误项目归属），修复后 2 项通过且故事状态、commit 集合不变。
- 验证命令 / 环境 / 结果 / 证据：Windows 项目 venv、`PYTHONPATH=tests`、vaultguard 下最终聚焦矩阵涵盖 `test_agent_artifacts_apply.py`、`test_document_workspace.py`、`test_agent_release_hardening.py`、`test_agent_audit_remediation.py`、`test_narrative_director.py`、`test_backup_restore_gates.py`、`test_story_state.py` 与 `test_story_api.py`：**329 passed, 2 deselected, 1 existing Starlette/httpx deprecation warning**；vaultguard clean。排除项仅为两项 symlink 测试：Windows 创建链接返回 `WinError 1314`。普通 sandbox 启动指定 Python 首次因 uv trampoline `permission denied (os error 5)` 失败；授权执行后 venv 测试通过。`git diff --check` 通过，Git 提示工作树文件的 LF→CRLF 转换。详见[阶段证据](implementation/evidence/m05-c/DEV-112.md)。
- 未做 / 风险 / 阻塞：全量 Python、全量 Browser、mutation battery、真实 Provider canary、真实 vault、真实磁盘耗尽和断电级中断未运行/验证。两个需要 Windows symlink 权限的环境用例未能执行，未计作通过；M07 仍要重跑全量 Browser 与交接门。
- 迁移 / 恢复影响：无 schema、项目备份格式或 Markdown 来源约定变化。内部 receipt 绑定与 operation result 同步备份；没有宣称 SQLite 与文件系统共享事务。
- 退出条件逐项结论：同 id 丢响应可重放；编辑器目标变化不能改写已冻结的文档操作；文件写/事务中断沿用 unknown/补偿和 reconcile 事实；文件已提交而 artifact 未记账可从原 receipt 恢复；坏回执和坏 Story Commit 快照 fail closed；重复追加不会发生。**M05-C 完成，当前进入 M06-A（轻量章节任务）。**
- 提交或未提交状态：修改留在共享工作树；未暂存、未提交、未推送，未执行 reset/checkout/clean。
- 下一步：M06-A 盘点章节目标、角色、引用资料、草稿状态、上下文复用及人工编辑入口，先为无蓝图、已有草稿、章节切换、资料更新、模型不可用和任务恢复建立聚焦测试，再决定最小 UI/服务切片。

### DEV-20261002-001 — Figma Provider 下拉与主布局间距

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户要求补齐 Figma 前端审计中的两项；Figma 209/213 Provider 与 Model 下拉，以及 101/203 侧栏到主工作区 8px 间距。

改动范围与原因：新增 `GET /api/story/model-settings/providers`，只返回注册 Provider 的 id/label；设置页改用真实 Provider 下拉，切换时清空旧 Model 与 Base URL 草稿并按该 Provider 已存配置或默认配置请求模型目录，未知当前 Provider 仍作为当前项显示；ProjectShell 根容器增加 `gap-2`。同步更新 Figma 状态表与路由/UI/布局判据。没有 schema 或项目数据迁移。

验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run typecheck` 通过；`npm --prefix frontend test -- --run src/features/settings/SettingsPanel.test.tsx src/shell/ProjectShell.test.tsx` 为 **32 passed**；项目 venv `python -m pytest -q tests/test_http_story_settings_router.py` 为 **3 passed**；`npm --prefix frontend run build` 通过，Vite 提示既有大 chunk 警告；项目 venv `python -m py_compile backend/ai.py backend/http/routers/story_settings.py backend/main.py` 通过。默认 sandbox 启动该 venv 首次报 `uv trampoline failed to spawn Python child process / permission denied (os error 5)`，使用授权的本地执行重跑后通过。运行服务健康检查为 healthy，新 Provider API 返回注册表中的 10 个 id/label。浏览器 CUA 几何读数：390×844 与 1440×900 的 root `gap` 均为 8px；390 帧 rail x=0 width=36、main x=44 width=346、页面 scrollWidth=390；1440 帧无页面横溢。

未做 / 风险 / 阻塞：未跑全量前端、Python 或 Browser 套件，也未跑真实 Provider canary。工作树已有 `frontend/src/shell/AgentWorkspace.tsx` 用户改动，本次未触碰；`.agents/`、`.scratch/`、`skills-lock.json` 未跟踪项也保留。

退出条件逐项结论：独立 Provider 清单接口和前端下拉已连通；切换 Provider 时模型目录跟随所选项；8px 侧栏间距在两个目标视口实测。两项实现完成，未宣称全项目 Figma 验收完成。

提交或未提交状态：改动在共享工作树，未暂存、未提交、未推送。StoryIDE 服务已重启并运行于 `127.0.0.1:8765`。

下一步：如果继续 Figma 对齐，先处理状态表仍列出的关系标签、深色图标绑定与预览标题分隔线差距。

### DEV-20261002-002 — 修正首屏对话面背景
日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户指出浏览器中的「当前任务对话」背景与 Figma 不同；对应帧 101（`17:3514`）。

改动范围与原因：Figma 帧 101 的对话工作面为白色 `surface` 并带 14px 圆角，现状透明继承灰色 `canvas` 且四角直角。在 `AgentWorkspace` 对话容器绑定 `bg-surface rounded-window`（`--radius-window: 14px`），保留根容器 `canvas`，因此侧栏与 8px 间隙不变。新增前端判据锁定背景和圆角 token，并在 Figma 状态表列明要求。

验证命令 / 环境 / 结果 / 证据：先运行新增背景/圆角判据得到预期失败（原 class 不含 `bg-surface` / `rounded-window`）；修正后 `npm --prefix frontend test -- --run src/shell/ProjectShell.test.tsx` 为 **27 passed**，`npm --prefix frontend run typecheck` 通过，`npm --prefix frontend run build` 通过（有既存的大 JS chunk 提示）。1440×900 本地页面截图 `.scratch/ux-capture-final/A-empty--1440x900--figma-surface-fix.png` 实测对话区计算背景 `oklch(1 0 0)`、圆角 `14px`；四角形态与 Figma 帧 101 一致。

未做 / 风险 / 阻塞：未重审首屏其他视觉细节，也未宣称所有 Figma 帧均已验收；构建保留 Vite 大 chunk 提示。

退出条件逐项结论：本条用户反馈的对话背景与四角圆角已和 Figma surface/14px 窗口 token 对齐，并通过聚焦判据和生产构建；侧栏与 gutter 保持 canvas。

提交或未提交状态：改动在共享工作树，未暂存、未提交、未推送；保留此前已有的其他修改与 `.scratch/` 证据。

下一步：按状态总表继续逐帧复核其它视觉差异。

### DEV-20261002-003 — 图谱未选中节点时隐藏详情侧栏

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户指出图谱空状态不应常驻「点一个节点看它连着什么」分栏；Figma 214/216 展示的是已选节点侧栏（正常 / 受限两态），未定义未选中占位栏。

改动范围与原因：`StoryGraphWorkspace` 仅在选中可见节点或受限节点时渲染「选中节点」侧栏；没有选中项（包括 0 节点空图）时移除侧栏，由 flex 画布自然占满工作区。正常和受限节点详情内容及交互保持原样。同步更新 Figma 状态表与两项空/未选中判据。

验证命令 / 环境 / 结果 / 证据：新增判据先 RED，未选中且有节点、0 节点空图都检测到常驻侧栏；修正后 `npm --prefix frontend test -- --run src/features/graph/StoryGraphWorkspace.test.tsx`：**7 passed**。`npm --prefix frontend exec -- vite build frontend --config frontend/vite.config.ts`：成功（1807 modules，存在既有 >500 kB chunk 提示）。本地 820×1113 浏览器实测为 0 节点、无「选中节点」区域，空图画布扩展至工作面右侧；浏览器当前 AX 树也只保留画布空态，无侧栏。截图：[图谱空状态](../.scratch/ux-capture-final/graph-empty--820x1113--hidden-sidebar.png)。`npm --prefix frontend run typecheck` 未通过，错误在既有/并行修改的设置文件：`SettingsPanel.test.tsx:45-46` 将 `baseUrl` 作为 `ProviderOption` 字段；`services/settings.test.ts:100` 给单参数 `testConnection` 传入两个参数。不是图谱文件错误，本次未改设置范围。

未做 / 风险 / 阻塞：全量类型检查被上述设置测试类型错误阻断；未运行全量前端或浏览器套件。生产构建保留大 chunk 提示。

退出条件逐项结论：未选中项（含空图）不再显示详情分栏，画布填充剩余工作面；选中正常或受限节点仍显示对应详情。实现和聚焦判据完成；全量类型检查仍待设置文件问题修复后重跑。

提交或未提交状态：共享工作树修改未暂存、未提交、未推送；保留此前所有修改。

下一步：修正设置模块类型错误后再跑 `npm --prefix frontend run typecheck`；之后按状态表继续复核剩余 Figma 差异。

### DEV-20261002-004 — 修复 Provider profile 与连接测试接线

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户指出设置中的 Provider 与 Base URL 没有直接关联，并指出 CommandCode 配置有问题；继承 DEV-20261002-001 的 Provider 清单实现，并更正其“切换时清空 Base URL”的缺口。

改动范围与原因：`GET /story/model-settings/providers` 现在在 id/label 外返回当前 provider 的安全非敏感 profile `base_url` 和 `model`，未存 profile 时回退到品牌默认值，API Key 始终不返回。设置页切换 Provider 时同步填入该 profile 的 Base URL/模型，并按这组值刷新目录；CommandCode 的远端目录保留 `supported_endpoints`，只向设置面暴露支持 `/chat/completions` 的模型，避免把仅支持 `/messages` 的型号交给固定使用 Chat Completions 的 Agent adapter。连接测试使用当前草稿的 provider、URL、模型、推理档位及作者输入的临时 API Key 构造单次 provider adapter，不更改已保存设置或凭据；普通 Agent 回合仍只读服务端保存的配置快照。

RED / GREEN：前端 Provider 切换与未保存草稿测试、服务客户端 request-body 测试先 RED（下拉模型查询未发送新 profile、测试请求缺少草稿字段）；CommandCode 目录测试把 messages-only 型号加入期望作为反例。最小实现后各聚焦套件通过。一次 Python 测试启动遇到 Windows 沙箱拒绝 uv trampoline/底层解释器；经受控本地执行使用项目 venv 重跑，未替换成机器 Python。

验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend test -- --run src/features/settings/SettingsPanel.test.tsx src/services/settings.test.ts src/state/settings.test.ts`：**20 passed**；`.venv/Scripts/python.exe -m pytest -q tests/test_ai_providers.py tests/test_http_story_settings_router.py --tb=short`（`PYTHONPATH=tests`）：**28 passed**；`npm --prefix frontend run typecheck` 通过；`npm --prefix frontend run build` 成功（Vite 提示 JS chunk 高于 500 kB 建议线）。生产构建 Browser 门 `STORYIDE_PYTHON=<REPO>\.venv\Scripts\python.exe npm --prefix frontend run test:browser`：**115 passed / 2 failed**。本次相关的 `settings-memory.spec.ts` 四项全过，含 UI 发起连接测试；失败为已知未闭合的 1000 文稿打开 P95 **365 ms**（预算 300 ms）与 `novel-workflow.spec.ts` 跨项目文稿步骤超时。后者以 `--grep '建目录与文稿'` 隔离复跑仍在同一按钮等待处失败；历史间歇记录见 `docs/implementation/v0.6.0-frontend-workspace-progress.md` §测试稳定性。`git diff --check` 通过（保留工作树既有 LF→CRLF 警告）。未运行真实 Provider canary。

未做 / 风险 / 阻塞：未运行真实 Provider canary；完整 Browser 门仍有上述两项非本次设置路径失败，未将完整门记为通过。构建保留大 chunk 警告。

退出条件逐项结论：切换 Provider 时 Base URL/模型来自同一非敏感 profile/default；未保存草稿可被连接测试实际使用且不持久化；CommandCode 型号按 adapter endpoint 过滤，三项均有前后端或浏览器证据。实现完成；全项目浏览器门未全绿，相关失败已分离记录。

提交或未提交状态：共享工作树修改未暂存、未提交、未推送；既有用户改动及 `.agents/`、`.scratch/`、`skills-lock.json` 未跟踪项保持原样。

下一步：用户后续若处理完整 Browser 门，先按已记录 owner 分别复核文稿打开性能预算与 novel-workflow 的跨项目 UI 步骤；本次不扩大到该范围。

### DEV-20261002-005 — 修复 CommandCode 型号与推理强度选择

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户反馈连接虽成功，但 CommandCode 模型与推理强度不可选；按已批准方案 [设计](superpowers/specs/2026-10-02-commandcode-model-settings-design.md) 与 [实施计划](superpowers/plans/2026-10-02-commandcode-model-settings.md) 执行。未知具体型号时使用已确认的通用档位 `low`、`medium`、`high`、`xhigh`、`max`；上游拒绝请求保持显式失败。

改动范围与原因：`/story/model-settings/models` 为每个可选模型附带 `reasoning_effort_options_by_model`，接受目录行声明的已知档位，否则提供 CommandCode 通用档位，并继续剔除不支持 Chat Completions 的型号。设置页将作者刚输入的草稿 API Key 仅用于目录请求，依照当前草稿模型呈现档位，切换型号时把不适用的选择重置为默认。若目录失败或作者手填未知型号，也显示 `none`、`low`、`medium`、`high`、`xhigh`、`max`，并把先前 Provider 不兼容的草稿档位重置为 `none`。Agent adapter 的 CommandCode 能力行改为走顶层 `reasoning_effort`，使非默认档位到达上游；不添加另一个模型循环或“删字段重试”的静默降级。新增 UI 的 `fetchProviderOptions` 调用后，也为嵌入式 SettingsPage 测试补齐该服务 mock。

RED / GREEN：新后端目录测试先因 response 缺少 per-model map 得到 `KeyError`；强度和 Agent wire 测试分别复现仅返回 `none` 和 payload 缺少 `reasoning_effort`。前端目录解析先得到未定义 map，设置页测试先因未发送草稿 key 而失败。只读审查又发现目录拒绝时设置页沿用了 OpenAI 的 `minimal` 选项；新增失败目录/手填未知型号判据先 RED，再实现通用档位和不兼容值归一后转 GREEN。设置页嵌入测试补齐 `fetchProviderOptions` mock。

验证命令 / 环境 / 结果 / 证据：`.venv/Scripts/python.exe -m pytest -q tests/test_ai_providers.py tests/test_http_story_settings_router.py tests/agent_runtime/test_provider_openai_compat.py`：**89 passed in 31.91s**；`npm --prefix frontend test -- SettingsPanel.test.tsx SettingsPage.test.tsx settings.test.ts`：**30 passed**；`npm --prefix frontend run typecheck`：通过；`npm --prefix frontend run build`：通过（JS bundle 1,398.18 kB，高于 500 kB 建议线）；`git diff --check`：通过，Git 打印工作树既有 LF→CRLF 转换警告。`npm --prefix frontend test`：**64 个文件的 859 条断言通过**，但 Vitest 报告 11 个未处理拒绝并以退出码 1 结束；堆栈落在 `EntityScopeSections.test.tsx`、`StoryPanel.test.tsx`，仅这两组测试隔离运行也可复现其 mock 服务返回 `undefined` 后的拒绝。设置相关测试均通过。未运行真实 Provider canary。

未做 / 风险 / 阻塞：整套前端 Vitest 的两个故事资料测试文件仍报告未处理拒绝，本次不扩大范围修改。Vite 保留大 bundle 建议警告。真实 CommandCode 服务端对各型号具体档位的接受情况未做 canary；上游拒绝会按 provider failure 返回，不伪装成功。只读代码审查发现的 CommandCode 目录失败回退问题已通过新增判据修复，并经只读复查通过。

退出条件逐项结论：草稿 key 可用于只读型号目录且不会持久化；多个 Chat Completions 型号可切换并按各自目录档位更新强度下拉；缺少型号级档位时开放通用档位；保存后的非默认选择会由 Agent adapter 实际发送。相关后端与设置页聚焦验证、typecheck 和生产构建完成；整套前端 Vitest 仍有上述独立未处理拒绝，故不记整套全绿。

提交或未提交状态：共享工作树修改未暂存、未提交、未推送；保留先前用户工作树变更。

下一步：若要关闭整套前端 Vitest 非零退出，分别修正 `EntityScopeSections.test.tsx`、`StoryPanel.test.tsx` 未处理的 mock promise，再重跑 `npm --prefix frontend test`。

### DEV-20261002-006 — Figma 前端视觉差异盘点与目标启动

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：按用户要求全面核对当前前端与 Figma 页面 `StoryIDE · 界面重建`；延续已确认的写作台式方向、隐藏常规连接成功状态、保留图谱无选中时隐藏详情栏的行为。

改动范围与原因：新增 [视觉差异盘点](implementation/figma-visual-audit-2026-10-02.md)、[实施计划](superpowers/plans/2026-10-02-figma-visual-parity.md) 和 `.planning/2026-10-02-figma-visual-parity/` 阶段记录；在计划索引加入入口。差异包括 Theme v2 与旧版帧背景混用、对话间距/标题/描边、768px 折叠轨道位置，以及图谱、故事资料、交付、设置和文稿预览的逐帧表面/布局。Figma 内部对 492px/500px 宽度说明的冲突保留待核，不全局改写旧色板。

RED / GREEN：本阶段为只读盘点、计划编写和目标启动，没有生产代码修改。

验证命令 / 环境 / 结果 / 证据：读取 Figma 节点/变量、当前源码和浏览器 820×1113/768×1024 证据；未运行测试或构建。

未做 / 风险 / 阻塞：各页面视觉修正尚未实施；207 标题横线与 Theme v2 深色状态 tint 缺少可复核的精确样式值，先保持待核。工作区其他未提交修改与未跟踪文件均保留。

退出条件逐项结论：差异盘点与实施计划已落盘并可审阅；持久目标已启动，目前状态为实施中，不能记为验收完成。

提交或未提交状态：共享工作树修改未暂存、未提交、未推送；未清理或覆盖既有用户改动。

下一步：继续依据用户的逐帧反馈修正视觉差异；207 文稿标题线仍需可复核的源图，492px/500px 宽度冲突继续保留。

### DEV-20261002-007 — Figma 前端视觉一致性修正

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：按用户要求完成当前实现与 Figma 的全面差异盘点、实施计划和目标模式修正。沿用写作台式方向；常规连接状态不显示；图谱未选中时不显示空详情侧栏。以可复核的详细帧/变量为依据，不改 Figma，不猜缺失的设计参数。

改动范围与原因：更新 `frontend/src/design/globals.css`、`frontend/src/shell/ProjectShell.tsx`、`frontend/src/shell/AgentWorkspace.tsx`、`frontend/src/features/agent/Timeline.tsx`、`frontend/src/features/story/StoryPanel.tsx`、`frontend/src/features/graph/StoryGraphWorkspace.tsx`、`frontend/src/features/delivery/DeliveryPanel.tsx`、`frontend/src/features/settings/SettingsPage.tsx`。按工作面绑定旧版 page/Theme v2 canvas 与边框；对话卡片采用 12px padding、8px gap、14px radius、Figma ring/shadow，标题 17px 粗体、正文宽度 640px；768–1023px task-only 折叠轨道移到右侧；常规成功状态行隐藏，异常流状态保留，技术诊断由“更多”菜单打开；故事资料、图谱、交付和设置按对应帧调整间距/表面，3000px 设置帧并列模型连接、项目、外观三组并保留其余设置组。

实现与人工复核：本轮没有新增或运行自动化测试。在临时源码预览中检查 1440×900、1032×768、768×1024、390×844、3000×800：768px task-only 折叠轨道位于右侧；390px 和打开文稿的分栏轨道留在左侧；普通“已连接”状态不可见，技术诊断仍能从“更多”打开；对话计算样式为 12px/8px/14px 且标题 17px；3000px 设置为三列，无横向溢出。

验证命令 / 环境 / 结果 / 证据：在 `frontend/` 执行 `npm run build`：TypeScript typecheck 通过，Vite 构建成功（1807 modules）；产物 JS 1,400.76 KB，保留既有的 500 KB chunk 提示；postbuild 写入 147 个源码文件摘要。构建后 `http://127.0.0.1:8765/` 返回新资源 `/static/assets/index-nm1oUAuI.js` 与 `/static/assets/index-DjAKM8fV.css`，两个资源均 HTTP 200；后端路由逐请求读取 `frontend/dist/index.html`，没有重启后端。自动化测试未运行。逐帧记录见 [视觉差异盘点](implementation/figma-visual-audit-2026-10-02.md) 及 [实施计划](superpowers/plans/2026-10-02-figma-visual-parity.md)。临时源码预览服务器已停止，临时预览配置已清理。

未做 / 风险 / 阻塞：Figma 证据没有给出可复核的深色状态 tint 精确值，CSS 的 alpha tint 保持现状；本地无 frame 207 源图，未添加 h1/h2 横线。详细帧 102/217 的 492px 与汇总帧 218 的 500px 冲突保留，未硬编码宽度。深色模式未作浏览器人工预览，不能据 token 写入声称深色视觉验收通过。

退出条件逐项结论：本轮所有可确认、可实施的差异已有实现或明确保留理由，并已记录人工浏览器观察与源稿缺口；不声明整体像素级验收通过。需要从 Figma 补齐深色 tint 与 207 源图，才能判断那两项差异是否需继续改动。

提交或未提交状态：共享工作树仍有本轮前就存在的大量未提交/未跟踪用户改动；本轮没有暂存、提交、推送或删除既有文件。只清理了本轮新增的临时 Vite 配置与预览标签。

下一步：刷新 8765 当前浏览器页面以加载新 hash 资源；若作者补充 frame 207 源图或 Figma 深色 tint 的具体值，再按证据修订。自动化测试与浏览器门仍未运行。

### DEV-20261002-008 — 故事资料人物与已确认颜色对齐

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户指出故事资料“人物、已确认”颜色仍与 Figma 不一致。读取 Figma `StoryIDE · 界面重建` 的节点 `17:5580`（选中人物项）、`17:5586`（选中勾）与 `17:5630`/`17:5631`（已确认徽标与文字），并复核 Theme、Theme/Dark 变量集合。

改动范围与原因：`StoryPanel` 选中人物项改用 `accent/tint`，勾选图标改用 `accent/default`；`EntityDetailPanel` 只对 `active`（已确认）使用 success 色，其他状态仍用中性色；徽标对齐 Figma 的 22px 高与 6px chip 圆角。`globals.css` 深色 accent/success tint 从半透明色改为 Figma 实值。浅色语义 token 已精确对应设计，无需改写。

实现与人工复核：执行前端构建后在当前 `http://127.0.0.1:8765/` 刷新页面，切到“示例作品”项目，打开故事资料并选择“示例人物”；1093×1109 页面截图确认选中行为浅蓝底、蓝色勾，“已确认”为浅绿底绿色文字。自动化测试未运行。

验证命令 / 环境 / 结果 / 证据：在 `frontend/` 执行 `npm run build`，TypeScript typecheck 通过、Vite 成功构建 1807 modules；产物 JS 1,400.86 KB，仍有既有的 500 KB chunk 提示；postbuild 记录 147 个源码摘要。8765 的 `/` 返回 200，新 JS `/static/assets/index-CHMJoaFV.js` 与 CSS `/static/assets/index-auxZ9ett.css` 均返回 200。`git diff --check` 通过，只有现存 CRLF 转换提示。无须重启后端。

未做 / 风险 / 阻塞：未运行自动化测试；本次只确认故事资料页对应状态，不声明全部界面像素级验收通过。DEV-007 记录的深色 tint 未核实事项由本记录更正；207 文稿标题线仍待源图，492px/500px Figma 宽度冲突仍保留。

退出条件逐项结论：所指的人物选中项与已确认徽标已按对应 Figma token 修正并在真实 8765 页面核对；工作区保持未提交状态。

提交或未提交状态：保留共享工作树既有修改；本阶段未暂存、提交、推送或删除文件。

下一步：若继续完成整体视觉差异，先取得 Figma frame 207 的可复核源图，再决定标题横线；继续保留 492px/500px 的源稿冲突说明。

### DEV-20261002-009 — 故事资料人物类型徽标对齐

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户指出示例人物标题旁的“人物”仍呈白色。Figma frame 204 的类型徽标节点 `17:5628` 为 38×22、corner radius 6、填充变量 `accent/tint #E9F3FF`；文字节点 `17:5629` 绑定 `accent/ink #0070DD`。

改动范围与原因：`EntityDetailPanel` 的 `entity-kind-badge` 从中性灰 pill 改为现有 `accent-tint` / `accent-ink` token，补齐 Figma 蓝底蓝字、6px 圆角、22px 高度和 8px 水平留白。`已确认` 的绿色状态徽标保持不变。

实现与人工复核：重新构建后在当前 `http://127.0.0.1:8765/` 加载“示例作品”故事资料并选择“示例人物”。1093×1109 页面截图显示标题旁“人物”为蓝底蓝字；左侧选中条目保持蓝底，“已确认”保持绿底绿字。

验证命令 / 环境 / 结果 / 证据：在 `frontend/` 执行 `npm run build`，TypeScript typecheck 通过、Vite 构建成功（1807 modules），postbuild 写入 147 个源码摘要。`frontend/dist/index.html` 引用 JS `/static/assets/index-Fk3g1iBR.js`，8765 提供该资源 HTTP 200；JS 中 `entity-kind-badge` 包含新 token 类。构建保留既有超过 500 KB chunk 提示。自动化测试未运行；`git diff --check` 退出码 0；无需重启后端。

未做 / 风险 / 阻塞：只核对本次指出的类型徽标，不声明全站像素级验收通过；共享工作树已有其他未提交改动。

退出条件逐项结论：故事资料标题旁类型徽标已按 Figma 节点改色并在实际 8765 页面确认。

提交或未提交状态：未暂存、提交、推送或删除文件；保留共享工作树所有既有改动。

下一步：继续按用户反馈处理其他尚未闭合的视觉差异；frame 207 标题线与 492px/500px 宽度冲突仍见 DEV-20261002-007。

### DEV-20261002-010 — CommandCode 模型目录端点补正

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户反馈设置页的 CommandCode 只显示一个 DeepSeek 型号；沿用已批准的 CommandCode 模型设置方案 DEV-20261002-005。

改动范围与原因：保存的 CommandCode `base_url` 含完整 `/chat/completions` 路径时，模型目录实现又在其后添加 `/models`，最终请求 `.../chat/completions/models`。本地目录接口实测返回 `status=failed`、`source=builtin`、`provider_failed`（HTTP 403），回退列表只有 `deepseek/deepseek-v4-flash`，因此前端只显示一个 DeepSeek。`backend/provider_openai.py::OpenAICompatibleProvider.list_model_details` 现在先剥离配置的 `endpoint_path`，再构造 `/models`；新增 `tests/test_ai_providers.py` 回归用例覆盖完整 Chat Completions URL。没有改变 CommandCode 的模型过滤：仍只列出上游声明支持 `/chat/completions` 的型号。

验证命令 / 环境 / 结果 / 证据：先运行新用例确认 RED，观测到请求为 `https://api.commandcode.ai/provider/v1/chat/completions/models`，断言预期为 `https://api.commandcode.ai/provider/v1/models`。项目命令 `.venv\Scripts\python.exe -m pytest -q tests/test_ai_providers.py::test_command_code_catalog_uses_models_endpoint_when_base_url_includes_chat_endpoint` 因 `uv trampoline failed to spawn Python child process` / `permission denied (os error 5)` 无法启动。改用工作区 Python 3.12.14 并设置 `PYTHONPATH=.venv\Lib\site-packages`；默认 pytest 临时目录也遇 `WinError 5`，指定 `.scratch\pytest-cmdcode-green-20261002` 并加 `-p no:cacheprovider` 后，`tests/test_ai_providers.py` **27 passed**。`git diff --check -- backend/ai.py tests/test_ai_providers.py docs/DEVELOPMENT.md` 退出码 0，仅有既有 LF/CRLF 转换提示。

未做 / 风险 / 阻塞：当前 `http://127.0.0.1:8765/api/story/model-settings/providers?project_id=1` 返回的 CommandCode 字段仍只有 `id`、`label`，当前工作树源码则会返回非敏感 `base_url`、`model`；运行中的后端尚未加载当前源码。此次不重启正在使用的 StoryIDE 服务；读取服务进程启动信息时 `Get-CimInstance Win32_Process` 返回“拒绝访问”，因此无法安全确认原启动方式。也未重试真实模型目录请求；修复后的真实上游型号列表需在后端重启后确认。若正确 `/models` 地址仍返回 403，还需根据上游错误体确认账号 API 权限，当前后端只回传状态码。

退出条件逐项结论：错误 URL 的构造和单模型内置回退根因已有自动化回归覆盖，后端代码修复已通过整个 Provider 测试文件；运行中 UI 是否恢复完整目录待重启后的真实 Provider 目录结果确认，故不标记端到端验收通过。

提交或未提交状态：共享工作树保持原状；本阶段只修改 `backend/ai.py`、`tests/test_ai_providers.py` 与本文，不暂存、提交或推送，不触碰其他已有改动。

下一步：重启当前 StoryIDE 后端并重新读取模型目录；若仍为 403，显式显示或核对 CommandCode 上游认证/账号权限错误后再确定原因。

### DEV-20261002-011 — 故事资料枚举中文展示

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：用户指出故事资料出现英文类型名与关系类型菜单；浏览器截图中可见 `World Rule`、`located_in_active`。后端 `/story/relation-types` 会同时返回稳定英文 ID、英文说明和中文别名，前端原先丢弃 aliases 并直接显示英文说明或 ID。

改动范围与原因：新增 `frontend/src/features/story/storyLabels.ts`，关系类型优先取服务端中文别名；旧记录 `located_in_active` 仅在显示时回退为基础类型“位于”，API/数据库值不变。关系创建菜单、关系卡片、关系列表、局部图谱关系筛选共用此标签；关系状态、置信度、内建资料类型与状态、事实和故事线状态改为中文显示，`world_rule` 显示为“世界规则”。服务与 store 保留 `aliases` 字段，写入仍提交稳定 ID。

验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run build` 通过（`tsc --noEmit`、Vite 1808 modules；构建仍有既有 JS chunk >500 kB 警告）。刷新 `http://127.0.0.1:8765/` 并选择“示例作品 → 故事资料 → 示例人物”：浏览器可访问性树显示左栏“世界规则”、关系卡“示例世界 · 位于 · 有效”；关系下拉 18 个类型均为中文，DOM option 的 value 仍是 `romantic`、`located_in` 等稳定 ID。未运行自动化测试。

未做 / 风险 / 阻塞：作者自定义类型继续显示其服务端名称；未知关系 ID 回退为“其他关系”，不把内部 ID 暴露给界面。未改后端/API 或数据库，也未重启后端。

退出条件逐项结论：截图所示英文类型名与关系枚举已在运行页面替换为中文；关系类型菜单及关系卡状态均已核对；接口和值保持不变。未据此宣称故事资料其他文案或全站已全部通过逐帧验收。

提交或未提交状态：共享工作树未暂存、提交或推送；保留此前已有的其他修改。

下一步：继续按 Figma 视觉差异盘点收敛其他待核项；新增关系类型优先使用服务端中文别名。

### DEV-20261002-012 — 后端巨石职责盘点（只读）

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“先做巨石职责盘点”；承接上一轮关于后端顶层裸文件是否要归目录的讨论（结论：不先搬目录，先量化职责混装）。

改动范围与原因：只读分析，未改任何运行时代码。新增 [后端巨石职责盘点](implementation/backend-monolith-inventory.md)，按 AST 结构、静态 import 图、方法级外部调用面与近似关键词分类，盘点 12 个候选模块：`story_state.py`（7887 行 / 199 方法 / 24 表 / 44 importer / 116 处文档锚点）、`agent_store.py`（7208 行 / 148 方法 / 20 表 / 11 importer）、`agent_service.py`（3869 行，`_run_turn` 单方法 870 行）、`story_knowledge.py`（4027 行，89 个顶层函数，另有 602 行的 `sync_story_rule_documents` 内嵌 5 个闭包）、`ai.py`、`utils.py` 等。登记三条硬约束（事务与 schema owner 不可拆；DDL 已分 `story_state._initialize` / `story_schema` / `agent_store._initialize_task_schema` 三处共 58 张表；`story_state` 44 个 importer 必须保留同名 facade），并给出 `utils.py` → `story_knowledge.py` → `ai.py` → `agent_store.py` → `agent_service.py` → `story_state.py` 的建议顺序与每步 RED 守卫。工具脚本留在未提交的 `.scratch/`（`monolith_inventory.py`、`monolith_methods.py`、`classify_contexts.py`、`importers.py`），未纳入任何门。

验证命令 / 环境 / 结果 / 证据：项目 venv 在 Windows 上为 `.venv/Scripts/python.exe`（AGENTS.md 记的 `.venv/bin/python` 在本机不存在）。`.venv/Scripts/python.exe scripts/docs_anchor_check.py docs/implementation/backend-monolith-inventory.md` → **锚点总数 0**（首版有 2 格裸路径加行号引用，已改为“第 N 行”表述）；`git diff --check -- docs/implementation/backend-monolith-inventory.md` 退出码 0。取证哈希在文档 §0 锁定（`story_state.py` `a3d1892c9e46…`、`agent_store.py` `a5e88533f960…`、`agent_service.py` `f05f304f7ccb…`、`story_knowledge.py` `267bc5f3cb6d…`、`ai.py` `25431c3e0526…`、`utils.py` `beee33e01fd7…`）。本轮**未运行任何测试**：只读盘点无行为改动，且树内有并发写入者与运行中的 8765 服务。

未做 / 风险 / 阻塞：未改运行时代码、未跑测试、未读取或写入真实 `data/.storyide/`、未使用真实 Provider。盘点期间检测到并发写入者改动 `backend/ai.py`、`tests/test_ai_providers.py`、`docs/DEVELOPMENT.md`、前端若干文件，以及运行服务写入真实 vault；文档所有数字以 §0 的 sha256 版本为准，重跑前需重新取哈希。**更正**：上一轮口头估算称“382 条变异锚点会整批失效”，实测变异电池 382 条 entry 中只有 37 条引用 backend 路径字面量，本盘点对象命中 `story_state` 4、`agent_store` 4、`story_rag` 1，`agent_service`/`story_knowledge`/`ai`/`utils` 为 0；主要成本是文档锚点与 importer/facade，以盘点文档 §4 为准。

退出条件逐项结论：五个巨石、五个半边巨石与八个不候选模块均有行数/方法数/表数/importer/锚点/测试覆盖读数与代表符号行号；“不可拆边界”“建议顺序”“建议不做的事”已写入文档。未据此宣称任何拆分已完成或已验证。

提交或未提交状态：共享工作树未暂存、提交或推送；本轮新增一个未跟踪文档，保留全部既有改动。

下一步：等作者裁定是否按建议顺序开工（建议从 `utils.py` 试点）；开工前先确认树内无其他写者，再按 R 轮流程先写 RED。

### DEV-20261002-013 — 巨石拆分第 1 步：`backend/utils.py` 拆 6 个平铺模块（差分方案 D1–D6）

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“写差分方案后开始实施”；方案见 [后端巨石拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md)，盘点见 [后端巨石职责盘点](implementation/backend-monolith-inventory.md)（DEV-20261002-012）。本次实施第 1 步（`utils.py`），第 2–6 步未开工。

改动范围与原因：`backend/utils.py`（1224 行）按职责拆为 6 个平铺模块并留 facade —— `backend/pagination.py`（99 行，分页）、`backend/vault_paths.py`（189 行，路径安全/命名/媒体类型/目录发现）、`backend/vault_scan.py`（387 行，vault 扫描 + 标签/链接提取缓存 + 索引标签查询）、`backend/vault_notes.py`（338 行，笔记读写/搜索/反链）、`backend/vault_folders.py`（82 行，文件夹生命周期）、`backend/note_templates.py`（162 行，模板与占位符）；`backend/utils.py` 变 154 行 facade（71 个原顶层绑定全部保留，含 `Path`/`note_index`/`logger` 等意外再导出）。**方案起草时的 7 模块切法经差分发现不无环**：`get_all_tags`/`get_notes_by_tag` 需要 `ensure_index_built`（必须与 `scan_notes_fast_walk` 同模），而 `get_tags_and_links_cached` 需要 `parse_tags`，于是 `note_tags` 独立会成环；插函数级 lazy import 会改动函数体、与 D3 冲突。故把 `parse_tags`/`get_all_tags`/`get_notes_by_tag` 并入 `vault_scan`（它们本就是扫描产出的标签层），最终 6 模块。`backend/note_index.py` 只改一行：函数体内 `from .utils import parse_tags` → `from .vault_scan import parse_tags`（环从 `note_index → vault_scan → note_index` 的导入期环降为调用期 lazy import）。新增两个测试：`tests/test_utils_split_contract.py`（D1 公共面冻结 / D2 身份等价 / D4 无回指 / 修环守卫）与 `tests/test_vault_note_modules.py`（搬移面行为与跨模块缓存一致性锁）。

差分门（方案 §2；本步逐门结果）：

- **D1 公共面冻结**：以搬移前 AST 取出 71 个顶层绑定（含私有名与意外再导出），facade 逐名 `hasattr` 通过；`backend.utils` 的 71 个名字一个不少。
- **D2 身份等价**：46 个搬移符号在 `backend.utils.X is <owner>.X` 逐名通过（缓存 `_tag_cache`/`_links_cache`/`_SCAN_WALK_CACHE` 也是同一个 dict 对象，不是副本）。
- **D3 搬移不改写**：`.scratch/utils_split_proof.py` 逐定义比较归一化 AST（`ast.dump`）：**47 个定义（46 个搬移 + `logger`）全部与基线相同**，退出码 0；基线 `.scratch/utils_original.py` 的 sha256 前 12 位为 `a5358affd2a4…`，与 `git show HEAD:backend/utils.py` 一致（工作树是 CRLF，比较前按 LF 归一）。模块体由 AST 行区间切片生成，不是重写。
- **D4 无回指**：6 个新模块的 import 集合里没有 `utils`；`note_index` 的反向 lazy import 已改指 `vault_scan`。
- **D5 调用点零改动**：21 个 importer（`main`、`context_builder`、`story_knowledge`、`story_documents`、`export`、`share`、`story_rag`、`context_prep`、`attachment_service`、`document_service`、`note_index` 等）一行未改；`git diff` 里只出现 `backend/utils.py` 与 `backend/note_index.py` 这 2 个后端文件。
- **D6 打包/锚点/变异**：平铺模块落在已登记的 `backend` 包内，`pyproject.toml` 的 `packages` 未动（无安装门成本）；`docs_anchor_check.py` 退出码 0（2841 项，符号不存在 0）——为此把 5 处指向 `backend/utils.py` 的历史符号锚点改指 `backend/vault_notes.py` 并注明拆分前位置；mutation `--check-anchors` 382 条中 2 条 broken、2 条同文多处，**均非本次改动**（见下）。

验证命令 / 环境 / 结果 / 证据：venv 为 `.venv/Scripts/python.exe`（本机 Windows；AGENTS 记的 `.venv/bin/python` 不存在）。

- 新守卫：`.venv/Scripts/python.exe -m pytest -q tests/test_utils_split_contract.py tests/test_vault_note_modules.py` → **67 passed**；加 vaultguard（`PYTHONPATH=tests … -p vaultguard`）同样 **67 passed**，`[vaultguard] clean`。
- 聚焦回归：bootstrap + agent scope 六件套 **142 passed**；workspace/document/attachment **128 passed, 4 failed**（全为 Windows 符号链接特权 `WinError 1314`）；discovery/story surfaces/knowledge/tool-scope **38 passed**。
- 全量：`.venv/Scripts/python.exe -m pytest -q` → **2025 passed, 12 skipped, 16 failed in 644.75s**。
- 失败归因（`git worktree add .scratch/head-baseline HEAD --detach` 后用同一 venv 重跑同一批 node id）→ 在 HEAD 基线同样 **14 failed, 2 passed**：4 条 `test_agent_bash_safety`/`test_agent_rebuild` 与 10 条符号链接用例（`WinError 1314` 客户端无特权）是既有环境失败，与拆分无关；HEAD 上通过而当前失败的 2 条是：① `test_story_record_routes_live_in_a_main_independent_router`（`assert len(routes) == 72` 实测 74）—— 并发写入者正在 `backend/http/routers/story_records.py` 加 2 条路由（+32 行），尚未同步该冻结计数；② `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` —— 本步 6 个新文件与写入者 1 个新文件未入 Git index（方案 §7 已登记，不 stage 用户工作树）。**按此归因，本步引入的失败为 0。**

未做 / 风险 / 阻塞：纯重排，无行为、API、schema、备份范围或日志面变化（`logger` 仍取 `logging.getLogger("uvicorn.error")`）。未提交、未暂存；保留全部既有改动。**树内有并发写入者**：本阶段内 `backend/ai.py`、`backend/story_state.py`、`backend/main.py`、`backend/agent_runtime/provider.py`、`backend/http/routers/story_records.py`、`backend/http/routers/story_settings.py`、前端若干文件与真实 vault 都在被另一进程改动，全量套件因此跑在混合树上；上述路由计数失败即其产物。`p02_mutation_proof.py --check-anchors` 报的 2 条 broken 也不是本步：MX129 的锚点文字在 `git show HEAD:backend/story_rag.py` 里就已不存在（该窗口逻辑早已改成 `_outside_embedded_marker(content, start)`，电池锚点未跟），P9 的目标测试节点被写入者在 `tests/agent_runtime/test_provider_openai_compat.py` 改掉（HEAD 里存在、当前工作树里不存在）；2 条同文多处（MX9/MX134）为 N06 已记录的既有项。未运行：真实 Provider canary、真实 vault 读写、Docker、wheel/安装完整证明、前端与浏览器门（均与本次后端重排无关）。

退出条件逐项结论：第 1 步的 6 个模块与 facade 已落地，D1–D6 六门逐项通过（D6 的两项既有噪声已归因）；`utils.py` 从 1224 行降为 154 行 facade，职责分散到 6 个单职责模块；无调用点被迫修改。不宣称第 2–6 步已开工。

提交或未提交状态：共享工作树未暂存、提交或推送；本步新增 6 个未跟踪模块与 2 个未跟踪测试文件，并修改 `backend/utils.py`、`backend/note_index.py`（1 行）、5 处文档锚点、本档案与计划/README。

下一步：按方案 §5 增量推进第 2 步（`story_knowledge.py` 拆 rules / record-docs / graph / tags，并把 602 行 `sync_story_rule_documents` 的 5 个内嵌闭包提为可测顶层函数），先写 RED 守卫再实施；开工前确认树内无其他写者，并重取文件哈希。

### DEV-20261002-014 — 巨石拆分第 2 步：`backend/story_knowledge.py` 拆 4 个模块 + 提升 11 个闭包

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“开启目标模式完成全部步骤”；方案见 [后端巨石拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 第 2 步，盘点见 [后端巨石职责盘点](implementation/backend-monolith-inventory.md)。本步分两段：2a 模块化搬移、2b 闭包提升（行为重构）。

改动范围与原因：`backend/story_knowledge.py`（4027 行）按职责拆为 4 个平铺模块并留 282 行 facade —— `backend/story_rule_documents.py`（1448 行：规则文档解析/渲染/块改写 + 规则词汇与别名表）、`backend/story_record_markdown.py`（1768 行：记录 markdown 块 + 同步/更新用例）、`backend/note_tags.py`（389 行：标签归一化/frontmatter 改写/批量操作）、`backend/knowledge_graph.py`（549 行：统一图谱投影与反链视图）；`story_knowledge.py` 只再导出 144 个搬移前存在的名字（112 个自有符号 + 32 个历史再导出，含 `StoryStateError`、`note_index`）。2b 把 `sync_story_rule_documents`（602 行）内嵌的 **11 个闭包全部**提为顶层函数（`mark_created`/`mark_updated`/`mark_deleted`/`mark_skipped`/`process_entity`/`process_relationship`/`process_fact`/`can_reconcile`/`source_belongs_to`/`entity_natural_key`/`remove_stale_record`），捕获变量按 `symtable` 的真实自由变量表算成关键字参数（`result`/`store`/`view`/`entities`/`notes_root`），函数体逐行未改。

差分门（2a 搬移）：

- **D1 公共面冻结**：以搬移前 AST 取 144 个顶层绑定，facade 逐名 `hasattr` 通过。
- **D2 身份等价**：112 个搬移符号 `backend.story_knowledge.X is <owner>.X` 逐名通过；`_STORY_RULE_WRITE_LOCK` 仍是同一个 `RLock` 对象（规则层持有、记录层导入，两处副本会让互斥静默失效，已加断言）。
- **D3 搬移不改写**：`.scratch/sk_proof.py` 逐定义比较归一化 AST → **112 个定义全部与基线相同**（基线 `.scratch/sk_original.py` sha256 前 12 位 `118fa5586ccc…` = `git show HEAD:backend/story_knowledge.py`）；`sync_story_rule_documents` 单列为 2b 的重构项，改用行为锁。
- **D4 无回指**：4 个新模块不 import `story_knowledge`；额外钉住“规则层不得 import 记录层”（A→B 会成环）。分层单向：`note_tags` ← `knowledge_graph`；`story_rule_documents` ← `story_record_markdown`。
- **D5 调用点零改动（一处登记偏差）**：生产代码 11 个 importer 一行未改；**测试改了 1 个文件**——`tests/test_story_knowledge_cas.py` 的两处 `monkeypatch.setattr(story_knowledge, "_get_story_record", …)` 改指 `story_record_markdown`。原因：该测试注入的是实现模块的模块级全局，引擎在自身模块内解析这个名字；facade 只再导出同一个对象，改 facade 上的属性不再进入引擎。这是仓库既有做法（R 轮把 test caller 迁到新 owner），登记为非等价项。
- **D6 打包/锚点/变异**：平铺模块不新增子包，`pyproject.toml` 未动；`docs_anchor_check.py` **exit 0**（2842 项，符号不存在 0）——为此把 20 处指向 `backend/story_knowledge.py#…` 的历史锚点机械改指新 owner 模块（19 处长式 + 1 处 `#backend/…` 前导 `#` 写法）；mutation `--check-anchors` 382 条仍是那 2 条既有 broken（MX129 锚点文字在 HEAD 的 `story_rag.py` 里就已不存在、P9 目标测试被并发写入者改掉）与 2 条既有同文多处，非本步引入。

2b 的门（行为重构，不用 AST 相等）：

- **行为快照锁** `tests/test_story_rule_sync_projection.py`：四个场景（首次创建 2 实体+1 关系+1 事实+1 故事线并跳过 1 条未注册关系类型、重复同步幂等、作者删块后的反向同步、重跑第 3 次）的规范化投影（掩掉 uuid 后的 created/updated/deleted/skipped/errors/warnings/documents + 每个文档的 status/entry_count/applied）。`GOLDEN` 在**改动前**用 `SYNC_LOCK_CAPTURE=1` 采集并内联；提升后逐字段不变。
- **函数体逐行证明** `.scratch/lift_proof.py`：11 个提升后的函数体与原始闭包体逐行相同（只多出文档化的 `result=`/`store=`/`view=`/`entities=`/`notes_root=` 关键字实参），退出码 0。
- **语句序列证明** `.scratch/stmt_proof.py`：搬移后 113 条模块级语句与基线 113 条完全一致；提升后只剩 12 条已登记差异（`sync_story_rule_documents` 1 条被改 + 11 条新顶层函数）。

验证命令 / 环境 / 结果 / 证据：

- 新守卫：`.venv/Scripts/python.exe -m pytest -q tests/test_story_knowledge_split_contract.py` → **123 passed**；行为锁 `tests/test_story_rule_sync_projection.py` + `tests/test_story_knowledge_cas.py` → **26 passed**。
- 聚焦回归（两批）：① knowledge/surfaces/revision/document-workspace/workspace-router/story-settings/discovery/project-entry/chapters/rag-invalidation/tool-scope → **197 passed, 2 failed**（2 条为 Windows 符号链接特权 `WinError 1314`，已在 HEAD 基线复现的既有环境失败）；② split-contract/knowledge/cas/projection/surfaces/revision/narrative-director/context-prep/project-entry/tool-scope/agent-tool-scope → **361 passed**。
- 反向验证：D3 的 112 项、lift_proof 的 11 项、行为锁的 4 场景、语句序列的 113/113 均有独立脚本可重跑（都在未提交的 `.scratch/`）。

未做 / 风险 / 阻塞：**本步抓到并修掉一个真缺陷**——第一版拆分器只识别“绑定名字的语句”（def/class/assign），把 `_KNOWN_RULE_SECTION_TITLES.update(('事实','关系事实','fact','facts'))` 这条**纯语句**整条漏掉了，于是解析层少了 4 个小节标题，事实块被并进关系小节解析，`tests/test_story_knowledge_cas.py` 5 条红（其中 4 条当场证明了我的改动是唯一原因：HEAD 工作树 + 并发写入者的 `story_state.py` 下同样用例全绿）。修法是让拆分器按“语句”而不是“名字”工作（按语句触碰的名字归属模块，无法唯一归属就拒绝运行），并新增通用门 `stmt_proof.py`（回头复核第 1 步：无 MISSING）。其余：未提交、未暂存；树内并发写入者继续改动 `backend/ai.py`／`story_state.py`／`main.py`／`story_records.py`／前端，本步只碰上述 4+1 个后端文件与 2 个测试文件。第 2 步的两个大模块仍偏大（1448 行 / 1768 行），进一步拆分（把记录块的渲染与同步引擎分开）留作后续候选，不在本步声明完成。

退出条件逐项结论：第 2 步的 4 个模块与 facade 已落地，11 个闭包已提为顶层可测函数；D1–D4、D6 逐项通过，D5 的 1 处测试偏差已登记；D3 的 1 项非等价由行为锁承担。不宣称第 3–6 步已开工。

提交或未提交状态：共享工作树未暂存、提交或推送；本步新增 4 个未跟踪模块与 2 个未跟踪测试文件，并修改 `backend/story_knowledge.py`、1 个测试文件、20 处文档锚点、本档案与方案状态。

下一步：第 3 步 `backend/ai.py`（2463 行）：拆 model settings/snapshot、provider 注册解析、models.dev 目录缓存、输出校验/任务协议；`provider_credentials.py` 的凭证存储边界不动；先写 RED 守卫再实施。

### DEV-20261002-015 — 巨石拆分第 3 步：`backend/ai.py` 拆 5 个无环模块

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“开启目标模式完成全部步骤”；方案见 [后端巨石拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 第 3 步，盘点见 [后端巨石职责盘点](implementation/backend-monolith-inventory.md)。凭证存储边界（`provider_credentials.py`）按要求不动。

改动范围与原因：`backend/ai.py`（拆分前 2526 行，含工作树里并发写入者的既有改动）按依赖方向拆为 5 个平铺模块并留 244 行 facade —— `backend/provider_contracts.py`（153 行：错误类、`ModelRequest`/`ModelResult`/`Provider` 协议、`input_fingerprint`、`OfflineProvider`）、`backend/model_catalog.py`（260 行：模型元数据与 models.dev 目录缓存）、`backend/model_output.py`（366 行：故事任务输出协议与输出校验）、`backend/provider_openai.py`（558 行：OpenAI 兼容客户端、`FakeProvider`、reasoning effort 映射）、`backend/model_settings.py`（1251 行：设置表/快照/守卫、provider 注册表与 `provider_for`）。facade 再导出 125 个搬移前存在的名字。

**分层不是按“块大小”而是按依赖解出来的**：`provider_for` 读设置值与密钥解析，而 `_public_settings` 又读 `PROVIDERS` 与 reasoning 选项 —— 这两个方向互相依赖，因此“设置/快照”与“provider 注册/解析”必须落同一个模块；`OfflineProvider` 也不能与 `ModelRequest` 分开（后者的默认工厂在前者的类体求值时就要存在），故它留在 contracts 层。落定后的拓扑序：`provider_contracts` → `model_catalog` → `model_output` → `provider_openai` → `model_settings`，`.scratch/ai_cycle.py`（graphlib）复核无环。

差分门：

- **D1 公共面冻结**：这次不用 AST 推断，而用**运行时命名空间**（`vars(backend.ai)`，125 个非 `__` 绑定）—— 前两步的 AST 取法漏掉了 `AnnAssign` 形式的全局（本文件有 4 个），运行时面是权威读数。
- **D2 身份等价**：97 个搬移符号 `backend.ai.X is <owner>.X` 逐名通过；`PROVIDERS` 与 `_SETTINGS_LOCK` 仍是同一个对象（注册表与锁被复制会让品牌静默丢失、互斥静默失效）。
- **D3 搬移不改写**：`.scratch/ai_proof.py` 对 97 个定义比较归一化 AST（基线 `.scratch/ai_original.py` = 拆分前的工作树副本，因为本文件早被并发写入者改过、不能用 HEAD）→ **全部相同**；`.scratch/stmt_proof.py` 语句序列 97/97，无漏搬。
- **D4 无回指**：5 个新模块不 import `ai`；另钉住“provider 客户端不得反向依赖设置层”。
- **D5 调用点零改动（测试面 4 个文件登记偏差）**：生产 importer 一行未改；**测试改了 4 个文件**（`test_agent_contracts.py`、`test_agent_context_budget.py`、`test_ai_jobs_rag.py`、`test_ai_providers.py`）。原因是同类陷阱的两种朝向，两者都在此登记：
  1. **模块级 import → 必须打“读者”模块**：`model_settings` 在导入期把 `get_provider_profile`、`OpenAICompatibleProvider` 绑进自己的命名空间，于是 `monkeypatch.setattr("backend.ai.X")`（facade）和 `setattr("backend.provider_credentials.X")`（定义处）都打不到它，必须打 `backend.model_settings.X`。
  2. **函数内 lazy import → 打 facade 才对**：`story_rag` 在函数体里 `from .ai import OpenAICompatibleProvider`，调用时才从 facade 取属性，所以那 3 条 RAG 用例必须继续打 `backend.ai.OpenAICompatibleProvider`（我一开始按“定义处”改过去，3 条当场红，才量出这条区别）。
  新增永久门 `tests/test_facade_patch_discipline.py`：扫描全套件，凡 monkeypatch 打在 facade 上而实现读的是 owner 模块全局的引用即判红，并识别“函数内 lazy import”这一合法例外；本步它先说 12 处，修完为 0。
- **D6 打包/锚点/变异**：平铺模块不新增子包，`pyproject.toml` 未动；`docs_anchor_check.py` **exit 0**（2838 项）—— 为此修 10 处：3 处符号锚点改指新 owner（`_refuse_if_provider_config_drifted`→model_settings、`endpoint_path`→provider_openai 的类成员、`OpenAICompatibleProvider.list_model_details`→provider_openai），3 处行号锚点改成能活着的符号（stdlib 客户端→`provider_openai.py#OpenAICompatibleProvider`、建表语句→`model_settings.py#_ensure_settings_table`、context_window 解析顺序→`model_settings.py#_settings_values`），1 处历史行号改散文（“第 1385 行”），3 处**锚点语法举例**（MX96/ANCHOR_RE 说明里的 `backend/ai.py` 第 1627 行）改成不含 `path:行号` 的写法，避免把举例当引用。变异电池预检：8 条锚点文字原在 `backend/ai.py`，已改指 `model_settings.py`（7）与 `provider_openai.py`（1），预检回到既有的 2 条 broken（MX129 锚点早已过时、“收集测试本身就失败”是并发写入者删掉的测试节点）与 2 条既有同文多处，**非本步引入**。

验证命令 / 环境 / 结果 / 证据：

- 守卫：`.venv/Scripts/python.exe -m pytest -q tests/test_ai_split_contract.py tests/test_facade_patch_discipline.py` → **114 passed**。
- 聚焦回归（12 个文件：providers/api/jobs-rag/credentials/story-settings-router/agent_runtime 的 provider 契约与注册/context-budget/agent-contracts/narrative-director/rag-invalidation/ai-split）→ **338 passed, 0 failed**。
- 归因：本步失败的**只有**上表 4 个测试文件的 12 处 facade patch（全部修完转绿）；环境类失败（Windows 符号链接特权、bash 缺失）与并发写入者改动不计入本步结论。
- 未跑：完整 mutation battery（本仪器会原地改写生产文件、要求独占树，树里有并发写入者，按仓库既有口径不跑）；未触碰真实 vault 与真实 Provider。

未做 / 风险 / 阻塞：`model_settings.py` 仍有 1251 行（设置存储 + 注册表 + `provider_for` 三件事绑在一起，原因是上面那条双向依赖）；再拆需要先把“设置读取”与“provider 装配”之间的环拆开（例如让 `_public_settings` 只吃一个已解析的快照映射），属后续候选，不在本步声明完成。未提交、未暂存。

退出条件逐项结论：第 3 步的 5 个模块与 facade 已落地；D1–D4、D6 逐项通过，D5 的 4 个测试文件偏差已登记，D3 的基线用工作树副本而非 HEAD 已说明理由。不宣称第 4–6 步已开工。

提交或未提交状态：共享工作树未暂存、提交或推送；本步新增 5 个未跟踪模块与 2 个未跟踪测试文件，并修改 `backend/ai.py`、4 个测试文件、10 处文档锚点、`scripts/p02_mutation_proof.py`（8 处锚点 + 2 个常量）、本档案与方案状态。

下一步：第 4 步 `backend/agent_store.py`（7208 行）外提 schema/迁移（`_initialize_task_schema` 419 行、`_preflight_task_schema` 143 行、`_initialize` 290 行）为新模块，store 保留 facade 与写前门；先写 RED 守卫再实施。

### DEV-20261002-016 — 巨石拆分第 4 步：`backend/agent_store.py` 外提 schema/迁移

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“开启目标模式完成全部步骤”；方案见 [后端巨石拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 第 4 步。本步只搬 DDL/迁移，连接、锁与写前门仍归 store。

改动范围与原因：`backend/agent_store.py`（6207 行 → 拆分前 7208 行）把 11 个 schema/迁移成员提为顶层函数，落在 `backend/agent_store_schema.py`（1091 行）：`_agent_task_tables`、`_preflight_task_schema`（143 行）、`_create_event_recovery_tables`、`_create_task_session_indexes`、`_create_task_summary_indexes`、`_create_task_decision_indexes`、`_create_task_batch_tables`、`_create_task_batch_control_table`、`_initialize_task_schema`（419 行）、`_initialize`（290 行 → `initialize_agent_schema(connection, project_id)`）、`get_agent_schema_version`；9 个 schema 版本常量一并搬走。store 侧保留**同名、同签名的薄委托成员**：`AgentStore._preflight_task_schema(connection)`（story_state 直接调它）、`AgentStore.get_agent_schema_version(store)`（story_backup/upgrade 调它）、`store._initialize()`（保留 `with self._lock, self._connect()`，只把连接交给模块）都照旧可用。另有三个**非 schema 专属**的小助手（`_now`/`_json`/`_attempt_usage_json`，迁移代码与 store 其余部分共用）落在更底层的 `backend/agent_store_util.py`（55 行），而不是塞进 schema 模块——否则 store 会为通用助手反向依赖 schema 层。

差分门：

- **本步的“行为锁”不是公共面而是数据库形状**（schema owner 搬家最怕 DDL 变了）：`tests/agent_store_schema_shape.json` 在拆分前采集一次，含 117 个 sqlite_master 对象（56 张表 + 61 个索引，SQL 归一化）与每张表的 `PRAGMA table_info`（列名/类型/notnull/pk）加 `schema_version`；`tests/test_agent_store_schema_split.py::test_the_built_database_shape_is_unchanged` 逐字段断言不变。
- **D3 搬移不改写**：`.scratch/step4_proof.py` 把原方法体取出、只做**接收者改名**（`cls._agent_task_tables`→`agent_task_tables`、`cls._create_*`→`create_*`、`cls./self._preflight_task_schema`→`preflight_task_schema`、`self.project_id`→`project_id`）后与新函数体比 AST → **14 个函数体（11 个搬移 + 3 个助手）只差这些改名**，`_initialize` 唯一的结构变化是丢掉 `with self._lock, self._connect()` 包装（锁与连接仍是 store 的所有权）。
- **D2 的等价物是委托证明**：方法不能谈“同一个对象”，所以守卫改成“把 spy 打进 **store 模块的全局**（facade 读的就是它），调用类门面/实例门面，断言 spy 被调用”，并额外断言 `store._initialize()` 走 `initialize_agent_schema` 且第二次执行仍是幂等 no-op。第一版守卫把 spy 打进 schema 模块，结果 5 条测试**因为别的原因**变绿（初始化内部互相调用也会命中 spy），已改成打 store 侧——这正是第 3 步量出的“打读者模块”那条规则的延续。
- **D4 无回指**：`agent_store_schema` / `agent_store_util` 都不 import `agent_store`（有断言）。
- **D5 调用点零改动**：生产 importer 一行未改（story_state/story_backup/upgrade 仍按老形状调用）；后端 diff 只有 `backend/agent_store.py` 一个被改文件 + 2 个新模块。
- **D6 打包/锚点/变异**：`docs_anchor_check.py` **exit 0**（2841 项，facade 同名成员让原锚点继续成立）；变异电池预检里 **K9** 的锚点（`UNIQUE(project_id, session_id), FOREIGN KEY(...) ON DELETE CASCADE`）随 DDL 搬进 schema 模块并**缩进由 20 格变 16 格**，已改指新常量 `AGENT_STORE_SCHEMA` 并按新缩进重写锚点与替换文本；`p02_mutation_proof.py K9` 实跑 **KILLED（1 failed），全部文件已按快照还原 True**，证明搬移后的 DDL 仍在电池覆盖内。

顺带修掉的第 3 步余波（本步 D6 才暴露）：`tests/test_docs_anchor_check.py` 用 `backend/ai.py` 当“真实模块 + 真实行号”的夹具，而 `update_model_settings` 已随 step 3 搬进 `model_settings.py`，于是该文件在**收集期**就断言失败（`_worktree_ai_line` 找到 0 处），并连带把变异预检里的“收集测试本身就失败”那条噪声点亮。修法：工作树那部分夹具改指 `backend/model_settings.py`（helper 更名 `_worktree_settings_line`），而声明历史基准 `fb2e21e` 的那几格**保持 `backend/ai.py` 的第 1500 行**（那个 commit 里符号就在那儿），硬编码的 1500/1627/1591 就地改成 1252 行内的 1200/1150。现该文件 **44 passed, 12 skipped**，变异预检的收集噪声随之消失（只剩既有的 MX129 与并发写入者删掉的 P9 节点两条）。

验证命令 / 环境 / 结果 / 证据：

- 守卫：`.venv/Scripts/python.exe -m pytest -q tests/test_agent_store_schema_split.py` → **9 passed**；`tests/test_docs_anchor_check.py` → **44 passed, 12 skipped**。
- 聚焦回归：`tests/agent_runtime` + agent_tasks/durability/artifacts/p08_checkpoint/backup_restore_gates/upgrade_workflow → **449 passed**；story_state/story_api/project_deletion_gates/project_backup_service/agent_diagnostics/agent_event_recovery/agent_release_hardening/agent_memory → **154 passed, 5 failed**，5 条全是本机 Windows 符号链接特权（`WinError 1314`）环境失败，已在 HEAD 基线复现（第 1 步归因时一次做掉）。
- 归因：本步没有引入任何失败；并发写入者改动（ai.py/story_state.py/main.py/story_records.py/前端）不计入本步结论。
- 未跑：完整 mutation battery（只跑 K9 单条；全量会长时间原地改写生产文件，树内有并发写入者）；未触碰真实 vault 与真实 Provider。

未做 / 风险 / 阻塞：`agent_store.py` 从 7208 行降到 6207 行，仍是本仓第二大文件（148 个方法里 ~110 个领域方法未动）；本步只兑现“schema/迁移外提 + 写前门保留”。未提交、未暂存。

退出条件逐项结论：schema/迁移代码已在独立模块，store 保留连接/锁/写前门与同名门面；数据库形状、版本门、委托路径、变异覆盖四项均有证据；不宣称第 5–6 步已开工。

提交或未提交状态：共享工作树未暂存、提交或推送；本步新增 2 个未跟踪模块与 1 个形状金样本 + 1 个守卫测试，并修改 `backend/agent_store.py`、`tests/test_docs_anchor_check.py`、`scripts/p02_mutation_proof.py`（K9 锚点 + 1 个常量）、本档案与方案状态。

下一步：第 5 步 `backend/agent_service.py`（3869 行）把 `_run_turn`（870 行）阶段化；属行为重构，先写阶段级特征测试锁住事件序列与终态。

### DEV-20261002-017 — 巨石拆分第 5 步：`agent_service._run_turn` 阶段化（行为重构 + 行为快照锁）

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“开启目标模式完成全部步骤”；方案见 [后端巨石拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 第 5 步。本步是**行为重构**（不是搬文件），按方案 §2.2 与 §3.3 用**行为快照锁**代替 D3 的 AST 相等。

改动范围与原因：`backend/agent_service.py` 的 `AgentService._run_turn` 由 870 行单方法拆成阶段方法 + 207 行协调器。新增一个模块级 `_StreamPhaseState`（dataclass，承接原 9 个 `nonlocal` 流式单元）与 10 个阶段方法：

| 阶段 | 方法 | 行数 | 来源 |
| --- | --- | --- | --- |
| 准入 | `_admit_claimed_attempt` | 53 | `_wait_for_turn_order` 取消终态 + 领租约循环 |
| 上下文装配 | `_prepare_claimed_run` | 349 | 原 347L `prepare_claimed_run` 闭包 |
| provider 流 | `_drive_harness` | 60 | `harness.run/resume` + flush + 状态判定 |
| 事件/工具 | `_handle_harness_event`（另有流式三兄弟 `_flush_assistant_delta_buffer`/`_timed_assistant_delta_flush`/`_schedule_assistant_delta_flush`） | 94 | 原 `on_event` 与流式闭包 |
| 持久化/成功终态 | `_settle_run_result` | 103 | pending 落库 / `finalize_success` |
| 取消终态 | `_settle_canceled_run` | 46 | `CoreRunCanceled` 分支 |
| 失败终态 | `_settle_failed_run` | 89 | 通用 `except Exception` 分支 |

协调器 `_run_turn` 只串阶段：准入 → 前言（start events + 准备 + 冻结 artifact 规格）→ 心跳 → `_drive_harness` → `_settle_run_result`；`except CoreRunCanceled`/`except Exception` 分别落 `_settle_canceled_run`/`_settle_failed_run`；`finally` 仍是锁/清理/唤醒。**没有换代码路径**：分支顺序、事件顺序、终态码、`AgentConflict` 静默返回、准备阶段 `AgentEngineBlocked` 的 `code=reason` 都照旧。

差分门：

- **D1 公共面冻结**：AST 顶层名 `git show HEAD` vs 工作树 = 少 0 个、只多 `_StreamPhaseState`；`AgentService` 方法集合少 0 个。新增的 11 个名字全是私有（`_` 前缀）。
- **D3（行为快照锁，登记为非等价）**：新增 `tests/test_run_turn_phases.py`，在**拆分前**用 `TURN_PHASE_CAPTURE=1` 从 HEAD 原实现采到 `GOLDEN`，锁三种终态：正常流式成功、provider 不完整被拒（`provider_unavailable`）、作者取消（`canceled`）；每条锁 **持久化事件类型序列 + turn/attempt 终态 + error_code**。实测把 `HEAD:backend/agent_service.py`（LF sha256 `bee6176744ca…`）临时放回工作树，GOLDEN 逐字通过；本步落地的 `backend/agent_service.py`（sha256 `1ebb8460c29c…`）同样逐字通过、连跑 3 次稳定。非等价项按 §2.2 登记：`__module__`/`inspect.getsource`/调用帧/私有方法名变了，日志 logger 名与生产调用面未变。
- **D2（阶段化等价物）**：`test_the_lifted_phase_methods_are_used_by_a_turn` 把 9 个阶段方法逐个包 spy，跨“成功 + 被拒 + 取消”三个回合断言每个阶段至少被调用 1 次 —— 否则“阶段化”就只是改名、旧块仍 inline。
- **D4 无回指**：本步不新增模块（`_StreamPhaseState` 与原方法同文件），无回指环。
- **D5 调用点零改动**：`agent_service` 的生产 importer（`backend/agent_host.py`、`backend/main.py`，以及经 `agent_host` 的 HTTP 路由）未因本步改一行；本步只写 `backend/agent_service.py`、新增 `tests/test_run_turn_phases.py`、重指 `scripts/p02_mutation_proof.py` 的 8 条锚点。（共享树里 `backend/main.py` 等文件的既有改动来自并发写入者，不计入本步。）
- **D6 打包/锚点/变异**：无新模块 → `pyproject.packages` 不动；`docs_anchor_check.py` **exit 0**（2842 项，OK 710）；变异预检从拆分后一度 5+3=8 条 BROKEN 回到**只剩既有的 MX129/P9（+MX9/MX134 多处同文）**；重指后的 **H11 H14 Q7 V3 Z8 U6 V1 V2 实跑 8/8 KILLED，全部文件按快照还原 True**，且 `agent_service.py` 与脚本重生成结果**逐字节相同**。

顺带修掉两处前序步骤余波（本步跑宽表才暴露）：

- **第 4 步余波的 `tests/test_agent_p08_identity.py`**：`test_the_python_active_set_matches_the_partial_index` 仍从 `agent_store.py` 读 `idx_agent_v2_attempts_one_active` 的 DDL 字面量，而 DDL 已随 DEV-20261002-016 搬进 `agent_store_schema.py`，收集期直接 `IndexError`。修法：该测试引入 `agent_store_schema` 并新增 `SCHEMA_SOURCE`，只把 partial-index 那一格改指新 owner；`assert_attempt_transition` 的调用点仍读 `agent_store.py`。现 **8 passed**。
- **第 3 步余波的 `tests/test_docs_anchor_symbolize.py`**：3 条用例的夹具把 `update_model_settings` 定位在 `backend/ai.py`，而它已随 DEV-20261002-015 搬进 `backend/model_settings.py`，断言 `len(hits)==1` 得 0。修法与 DEV-20261002-016 对 `tests/test_docs_anchor_check.py` 的一致：夹具与三处文档串改指 `backend/model_settings.py`。现该文件与 `test_docs_anchor_check.py` 合计 **49 passed, 12 skipped**。

验证命令 / 环境 / 结果 / 证据：

- 阶段锁：`.venv/Scripts/python.exe -m pytest -q tests/test_run_turn_phases.py` → **2 passed**（连跑 3 次稳定）；对 HEAD 原实现跑同一 GOLDEN → 通过。
- 聚焦回归（`tests/agent_runtime` + 23 个 agent 相关文件，含本步两个守卫与前序修复）→ **694 passed / 2 failed**，2 条均为本机 Windows 环境阻塞：`test_basic_workspace_tools_are_scoped_and_operational`（`allowlisted executable is not available: printf`）与 `test_bash_cancellation_terminates_the_child_process`（同族 `sleep`），属既有 OPEN-016 一族，报错在 `backend/agent_tool_commands.py#_resolve_safe_executable`，与本步无关。
- 文档/组织/发布路径：`tests/test_docs_anchor_check.py`、`tests/test_docs_anchor_symbolize.py`、`tests/test_backend_organization_boundaries.py` 全绿；`tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 仍红，offenders = 18 个**未入库在制品**（第 1–4 步新模块 17 个 + 并发写入者的 `frontend/src/features/story/storyLabels.ts`），按本仓既有口径记录：本步不新增模块、对这份清单**零贡献**，且“不 stage”是本次任务的硬约束。
- 未触碰真实 vault、未跑真实 Provider canary、未跑全量变异电池（只跑 8 条命名条目）。

未做 / 风险 / 阻塞：`_run_turn` 从 870 行降到 207 行，但 207 行里仍含前言（start events + 冻结 artifact 规格 + `_prepare_claimed_run` 调用）与 finally 清理 —— 这两段没有再拆，理由是它们是“回合前言/收尾”而非六阶段之一，且阶段边界已可单测。`AgentService` 仍有 80+ 方法未动（本步只处理 `_run_turn`）。未提交、未暂存。

退出条件逐项结论：`_run_turn` 已按准入/上下文装配/provider 流/工具事件/持久化/终态阶段化；行为快照锁（事件序列 + 终态）在 HEAD 原实现与本步实现上逐字一致；阶段 spy 证明阶段真的被调用；D1/D5/D6 逐项通过；D3 按行为重构改为快照锁并登记非等价。不宣称第 6 步已开工。

提交或未提交状态：共享工作树未暂存、提交或推送；本步新增 1 个未跟踪守卫测试，并修改 `backend/agent_service.py`、`tests/test_agent_p08_identity.py`、`tests/test_docs_anchor_symbolize.py`、`scripts/p02_mutation_proof.py`（8 条锚点）、本档案与方案状态。

下一步：第 6 步 `backend/story_state.py`（7887 行）：先图投影（读侧）外提，再逐域 repository 化（写侧，共用连接与事务），最后 commit/restore 定义 `snapshot(conn)/restore_rows(conn, commit_id)` 协议；连接/事务/`_initialize`/58 张表 DDL owner 不可拆。先写该域读写快照 RED。

### DEV-20261002-018 — 巨石拆分第 6 步（增量 6a）：`story_state` 图投影（读侧）外提

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“开启目标模式完成全部步骤”；方案见 [后端巨石拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 第 6 步前半。本增量只做读侧图投影（纯 DTO 组装），不碰连接/事务/写入。

改动范围与原因：新增 `backend/story_graph_projection.py`（纯模块，仅 import `typing`），从 `StoryStateStore` 提出四段纯组装：

| 新符号 | 来源 | 说明 |
| --- | --- | --- |
| `graph_scope_judgeables(nodes, edges)` | `_story_graph_for_scope_snapshot` 前段 | 把全图 DTO 分成“可判范围的记录”与“结构边” |
| `build_scoped_graph_response(...)` | `_story_graph_for_scope_snapshot` 后段（~90L） | 已判快照 → 带 verdict 的 scoped graph DTO |
| `neighborhood_adjacency_query(...)` | `story_graph_neighborhood.adjacent` 的 SQL 构造 | entity/chapter 两分支的 SQL + 参数（thread 仍在 store 组装） |
| `build_neighborhood_response(...)` | `story_graph_neighborhood` 后段（~150L） | 已扫快照 + POV verdict → 有界邻域 DTO（排序/截断/分页） |

`StoryStateStore` 保留同名方法 `story_graph_neighborhood`（303L→203L，仍在 store 内做扫描/解码/位置校验/范围判定）与 `_story_graph_for_scope_snapshot`（110L→40L，仍在 store 内调 `story_graph()` 与 `filter_records_for_scope`），二者都是 facade 转调新模块。连接、事务、SQL 读、`filter_records_for_scope` 判定与 `_initialize` 全未动。

差分门：

- **D1 公共面冻结**：AST 顶层名 `git show HEAD` vs 工作树 = 少 0 个、增 0 个；`StoryStateStore` 方法集合少 0 个（工作树新出现的 `update_cognition`/`update_disclosure` 是并发写入者早于本步就有的改动，不计入本步）。
- **D3 搬移不改写**：`.scratch/step6a_proof.py` 把两段搬移后的函数体与 `git show HEAD:backend/story_state.py` 里同名方法中的对应片段做**归一化 AST** 比较，只允许接收者改名（`self.project_id`→`project_id`；`clean_viewer/clean_at/clean_reader/clean_type/clean_id`→对应参数）→ **3/3 段 AST 相等**，加上 SQL 字面量/参数列表逐项在场检查 **6/6 通过，RESULT PASS**。
- **D2/D4**：新增 `tests/test_story_graph_projection_split.py`（7 passed）：模块可导入且四个符号可调用；`StoryStateStore` 四个公共图入口都在；模块的 AST import 集合不含 `story_state`（回指会重建读侧依赖环）。另把该模块加进 `tests/test_backend_organization_boundaries.py#test_pure_story_rule_modules_have_no_io_imports_or_calls` 的硬编码纯模块名单（无 IO import/调用）。
- **D5 调用点零改动**：`story_graph_for_scope`/`story_graph` 未改；44 个 importer 一行未动；本步只写 `backend/story_state.py`、新增 `backend/story_graph_projection.py` 与 `tests/test_story_graph_projection_split.py`。
- **D6 打包/锚点/变异**：平铺模块落在已登记 `backend` 包 → `pyproject.packages` 不动；`docs_anchor_check.py` **exit 0**（2844 项，OK 712）；变异预检仍只剩既有的 MX129/P9（+MX9/MX134 多处同文），**story_state 两条（K11、MX126）实跑 KILLED，全部文件按快照还原 True**。

验证命令 / 环境 / 结果 / 证据：

- 守卫：`.venv/Scripts/python.exe -m pytest -q tests/test_story_graph_projection_split.py` → **7 passed**；行为金样本 `GOLDEN` 在**拆分前**用 `GRAPH_PROJECTION_CAPTURE=1` 从工作树原实现采得（`story_graph`/`story_graph_for_scope` 作者档与 POV 档/三种 `story_graph_neighborhood`），ID 用 monkeypatch 的确定性 `_new_id` 生成，原子串 20086 字符。
- 聚焦回归（story_state/story_api/cognition/scope/navigation/surfaces/revision/snapshot/关系相位/可见性/工具面/canon/事件与伏线 + 本步守卫）→ **283 passed / 0 failed**。
- 组织边界：`tests/test_backend_organization_boundaries.py` → **8 passed**。
- 未触碰真实 vault、未跑真实 Provider canary、未跑全量变异电池（只跑 story_state 的 2 条命名条目）。

未做 / 风险 / 阻塞：本增量只兑现“图投影（读侧）外提”；`story_state.py` **逐域 repository 化（写侧）与 commit/restore 的 `snapshot/restore_rows` 协议尚未开工**，将在后续 DEV 记录继续。`story_state.py` 仍 7887 行级别，`story_graph_neighborhood` 仍在 store（因它含 SQL 扫描与 live POV 判定，纯化只能搬后段）。未提交、未暂存。

退出条件逐项结论：第 6 步的“先图投影（读侧）外提”已落地，D1/D3/D4/D5/D6 逐项通过；不宣称第 6 步整体完成，也不宣称写侧 repository 化或 commit/restore 协议已开工。

提交或未提交状态：共享工作树未暂存、提交或推送；本步新增 1 个未跟踪模块与 1 个未跟踪守卫测试，并修改 `backend/story_state.py`、`tests/test_backend_organization_boundaries.py`、本档案与方案状态。

下一步：第 6 步增量 6b：写侧逐域 repository 化（共用连接与事务，store 保留 facade 与写前门），先选一域冻结读写快照 RED。

### DEV-20261002-019 — 巨石拆分第 6 步（增量 6b-0）：`story_state` 共享词汇/纯助手外提到 `story_state_base.py`

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“开启目标模式完成全部步骤”；方案见 [后端巨石拆分计划](superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md) 第 6 步。写侧逐域 repository 化的**前置条件**：仓库模块不许回指 facade（D4），所以错误类、受校验枚举与纯值助手必须先落到更底一层的基座模块。

改动范围与原因：新增 `backend/story_state_base.py`（246L，只 import `json`/`re`/`datetime`/`typing`/`schema_versions`），从 `story_state.py` 搬走 32 个顶层定义（共 166L）：两个错误类（`StoryStateError`/`StoryRevisionError`）、25 个枚举/常量（`ENTITY_KINDS`…`RELATION_TYPE_ALIASES`、`SCHEMA_NAME`/`SCHEMA_VERSION`）、五个纯助手（`_normalized_relation_key`/`canonical_relation_type`/`_now`/`_json_value`/`_pagination_window`）。`story_state.py` 用 `from .story_state_base import (...)` 全量再导出（D1），本文件从 7906L 降到 7751L。连接类、事务、`_initialize`、DDL、写入逻辑一律未动。

差分门：

- **D1 公共面冻结**：新增 `tests/test_story_state_base_split.py`，`FROZEN_SURFACE` 是 `git show HEAD:backend/story_state.py` 的全部 71 个顶层绑定；facade 一个不缺（35 passed）。
- **D2 身份等价**：对 32 个搬走的名字逐个断言 `backend.story_state.X is backend.story_state_base.X`。
- **D3 搬移不改写**：32/32 个搬走的定义与基线**逐字 AST 相等**（无接收者改名）→ `RESULT PASS`。登记非等价：`StoryStateError.__module__` 从 `backend.story_state` 变为 `backend.story_state_base`（§2.2 明列的模块归属变化）。
- **D4 无回指**：基座模块的 AST import 集合不含 `backend.story_state`（test 断言）。
- **D5 调用点零改动**：44 个 importer 一行未动（都是 `from backend.story_state import …`，facade 再导出保证同一对象）；本步只写 `backend/story_state.py`、新增 `backend/story_state_base.py` 与守卫测试。
- **D6 打包/锚点/变异**：平铺模块在已登记 `backend` 包，`pyproject` 不动；`docs_anchor_check.py` **exit 0**（2845 项，OK 713）—— 过程中发现 `docs/DEVELOPMENT.md:2656` 的 `SCHEMA_VERSION` 引用（原指 `backend/story_state.py`）随搬移变坏，按 DEV-20261002-016 的先例**改指新 owner** `backend/story_state_base.py#SCHEMA_VERSION`（DEV-20260927-008 的史实内容未改，只换仍会烂的引用路径）；变异预检仍只剩既有的 MX129/P9（+MX9/MX134 多处同文），**story_state 两条（K11、MX126）实跑 KILLED，全部文件按快照还原 True**。

验证命令 / 环境 / 结果 / 证据：

- 守卫：`.venv/Scripts/python.exe -m pytest -q tests/test_story_state_base_split.py` → **35 passed**。
- 聚焦回归（story_state/story_api/knowledge/ai/agent core/组织边界/utils/agent_store schema 各分割守卫）→ **508 passed / 0 failed**。
- 未触碰真实 vault、未跑真实 Provider canary、未跑全量变异电池（只跑 story_state 的 2 条命名条目）。

未做 / 风险 / 阻塞：`_schema_shape`/`_schema_pending_work`（纯 schema 形状助手，依赖 `_ClosingConnection`）仍在 store；`story_state.py` 逐域 repository 与 commit/restore 协议仍未开工。未提交、未暂存。

退出条件逐项结论：基座模块已落地并全量再导出，D1–D6 逐项通过；不宣称 6b 的逐域 repository 或 6c 协议已开工。

提交或未提交状态：共享工作树未暂存、提交或推送；本步新增 1 个未跟踪模块与 1 个未跟踪守卫测试，并修改 `backend/story_state.py`、`docs/DEVELOPMENT.md`（一处失效引用）、本档案与方案状态。

下一步：第 6 步增量 6b-1：选第一域（拟 `entities`）建 `story_<domain>_repository.py`，函数收 store 作共用连接/事务 owner，store 留同名 facade；先冻结该域读写快照 RED。

### DEV-20261002-020 — 巨石拆分第 6 步（增量 6b）：写侧逐域 repository 化（13 个域模块）

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“开启目标模式完成全部步骤”；方案第 6 步“逐域 repository 化（写侧，共用连接与事务）”。

改动范围与原因：在基座模块（DEV-20261002-019）之上，把 `StoryStateStore` 的 13 个写侧领域提到平铺模块，每个模块的函数把 store 当**共用连接/事务 owner**（duck-typed，函数体把 `self.` 换成 `store.`），store 保留**同名同签名的 facade** 转调：

| 模块 | 迁移方法数 | store 内方法行数 |
| --- | --- | --- |
| `story_entities_repository` | 6 | 254 |
| `story_catalog_repository` | 9 | 300 |
| `story_fact_repository` | 6 | 266 |
| `story_event_repository` | 5 | 251 |
| `story_chapter_repository` | 9 | 365 |
| `story_thread_repository` | 5 | 248 |
| `story_relationship_repository` | 11 | 429 |
| `story_position_repository` | 6 | 170 |
| `story_thread_node_repository` | 7 | 324 |
| `story_cognition_repository` | 10 | 442 |
| `story_scope_repository` | 2 | 281 |
| `story_asset_repository` | 4 | 118 |
| `story_project_repository` | 7 | 414 |

`story_state.py` 从 7751L 降到 4596L。**连接、锁、`connection_scope`、`transaction`、`_initialize`、`_assert_supported_schema_before_write` 与全部 DDL 仍是 store 的（逐行未动）**；私有解码器/校验器（`_entity`/`_fact`/`_chapter`/`_thread`/`_catalog`/`_validate_*` 等）保留在 store，供多域共用。

差分门：

- **D1 公共面冻结**：新增 `tests/test_story_entities_repository_split.py`（7 passed）与 `tests/test_story_domain_repositories_split.py`（114 passed），后者用 `OWNERS` 表列出 13 个模块 × 方法，逐个断言模块可导入、`StoryStateStore` 仍暴露同名入口。
- **D2 身份等价**：facade 是委托（方法不能谈“同一对象”，与 DEV-016 同口径）；行为由 D3 等价 + 快照锁代替。
- **D3 搬移不改写**：对 13 个模块共 **87 个函数体**逐个做“只把 `self` 改名 `store`”的归一化 AST 对比 → **87/87 相等**；facade 与基线方法签名/返回注解逐个相等。其中 `update_cognition`/`update_disclosure` 不在 `HEAD`（并发写入者在共享树里新加），改用**本步开工前的共享工作树副本** `ss_before_6b3.py` 作基线，同样相等。
- **D4 无回指**：13 个模块的 AST import 集合不含 `backend.story_state`（均为 `story_state_base` / `story_timeline_rules`）；params 用 `store: Any` 避免 import 类型。
- **D5 调用点零改动**：44 个 importer 与 store 内其他方法都仍按同名 facade 调用，一行未改；本步只写 `backend/story_state.py`、新增 12 个仓库模块与两个守卫测试（entities 单独一份，其余合并一份）。
- **D6 打包/锚点/变异**：无新子包；`docs_anchor_check.py` **exit 0**（2847 项，OK 715）；变异预检里 **K11 的锚点（`ordered_tables.extend(...)`）随 `delete_project` 搬进 `story_project_repository.py`，已改指新常量 `STORY_PROJECT_REPO`**；重指后 **K11、MX126 实跑 KILLED，全部文件按快照还原 True**；预检其余仍只剩既有的 MX129/P9（+MX9/MX134 多处同文）。

行为快照锁（§2.2 要求行为重构/搬移都要有等价证据）：

- `test_the_entity_read_write_cycle_is_unchanged_by_the_lift`（实体的 create→get→list→options→update→delete，时间戳 scrub，`_new_id` 确定性化）。
- `test_the_domain_read_write_snapshot_is_unchanged_by_the_lift`（实体/章节/伏线/事实/目录/成员的事件读写快照，229 行金样本）：先在实施后的树上采得，再**把实施前的 `ss_before_6b2.py` 换回工作树跑同一金样本 → 通过**，证明这一批搬移行为不变。

验证命令 / 环境 / 结果 / 证据：

- 守卫：`tests/test_story_entities_repository_split.py` → **7 passed**；`tests/test_story_domain_repositories_split.py` → **114 passed**。
- 聚焦回归（story_state/story_api/两个新守卫/graph 锚点/cognition/scope/visibility/events+threads/phases/relationship phases/navigation/surfaces/assets/canon/revision/snapshot/HTTP story records）→ **358 passed / 1 failed**，唯一失败是 `test_story_record_routes_live_in_a_main_independent_router` 的 `72 != 74`，**归因：并发写入者在 `backend/http/routers/story_records.py` 新增了 `PATCH /story/cognitions/{id}` 与 `PATCH /story/disclosures/{id}` 两条路由**（`git diff` 可见，本步未碰该文件、也不新增路由）。
- 未触碰真实 vault、未跑真实 Provider canary、未跑全量变异电池（只跑 story_state / 项目清扫 2 条命名条目）。

未做 / 风险 / 阻塞：13 个域里没有搬私有解码器/校验器（多域共用，留在 store）；**6c 的 commit/restore `snapshot/restore_rows` 协议仍未开工**；`search_story` 与 proposals/commits 领域也尚未成模块。未提交、未暂存。

退出条件逐项结论：写侧 13 个域已 repository 化且共用 store 的连接/事务，D1–D6 逐项通过，行为快照锁对实施前树可复现；不宣称 6c 已开工。

提交或未提交状态：共享工作树未暂存、提交或推送；本步新增 12 个未跟踪仓库模块与 2 个未跟踪守卫测试，并修改 `backend/story_state.py`、`scripts/p02_mutation_proof.py`（1 个常量 + K11 目标）、本档案与方案状态。

下一步：第 6 步增量 6c：把 6 个 `_restore_*_rows` + `_story_snapshot` 等定义成每域 `snapshot(conn)`/`restore_rows(conn, commit_id)` 协议，先冻结 commit/restore 前后快照 RED。

### DEV-20261002-021 — 巨石拆分第 6 步完成：写侧剩余域 + commit/restore `snapshot/restore_rows` 协议 + 全量套件

日期 / 实施者：2026-10-02 / Codex

依据 / 决策 ID：作者要求“开启目标模式完成全部步骤”；方案第 6 步的后两半（逐域 repository 收尾与 commit/restore 协议）。

改动范围与原因：

- **6b 收尾 5 个域模块**：`story_commit_repository`（create_proposal/list_proposals/get_proposal/set_proposal_status/create_commit/get_commit/diff_commit/list_commits/restore_commit）、`story_visibility_repository`、`story_diagnostics_repository`、`story_agent_memory_repository`、`story_search_repository`；与 DEV-20261002-020 的 13 个域合计 **18 个 repository 模块**。
- **6c commit/restore 协议**：新增 `backend/story_commit_protocol.py`，定义 `SnapshotDomain(name, keys, snapshot(store), restore(store, connection, snapshot, context))` 与按序注册表 `SNAPSHOT_DOMAINS`（workflow → catalog → story_phase → cognition → visibility → asset，该顺序同时复现原快照键序与原恢复顺序）。6 个 `_restore_*_rows` 与 `_workflow_snapshot_rows` 的实现搬进协议模块，store 留同名 facade（D1）；`_story_snapshot` 改为合并各域 `snapshot()`，`restore_commit` 改为按注册表恢复（`narrative` 仍在 workflow 与其余之间）。
- `story_state.py` 从 4596L 降到 **3035L**（起点 7887L）。**连接、锁、`connection_scope`、`transaction`、`_initialize`、`_assert_supported_schema_before_write` 与全部 DDL owner 仍是 store 的，逐行未动**；读侧 `story_graph`/`story_graph_for_scope` 仍在 store（薄聚合）。

差分门：

- **D1**：`tests/test_story_domain_repositories_split.py` 用 `OWNERS` 表覆盖 18 个模块 × 方法，逐个数模块可导入 + `StoryStateStore` 仍暴露同名入口；`tests/test_story_commit_protocol_split.py` 覆盖协议模块与 11 个 store 入口。
- **D2**：facade 委托（与 DEV-20261002-016 同口径）。
- **D3**：18 个模块共 **106 个函数体**逐个做“`self`→`store`”归一化 AST 对比 → **106/106 相等**；其中 `update_cognition`/`update_disclosure`（并发写入者新增、不在 HEAD）用 6b 开工前快照作基线，`restore_commit`（被 6c 改写）用 6b 收尾前快照作基线；facade 签名/返回注解逐个相等。另有 6c 的 **7 个函数体**对同前快照 AST 相等。
- **D4**：18 个模块与协议模块的 AST import 集合都不含 `backend.story_state`（只 import `story_state_base`/`story_timeline_rules`；`restore_commit` 用 `story_commit_protocol`）。
- **D5**：44 个 importer 与 store 内调用点一行未改（都走同名 facade）；本步只写 `backend/story_state.py`、新增 18 个仓库模块 + 协议模块 + 基座/投影模块与守卫测试。
- **D6**：`docs_anchor_check.py` **exit 0**（2847 项，OK 715）；变异预检只剩既有 MX129/P9（+MX9/MX134 多处同文）；**K11（已改指 `story_project_repository`）、MX126 实跑 KILLED，按快照还原 True**。

行为快照锁：`tests/test_story_commit_protocol_split.py` 的 `GOLDEN` 是 commit → 变异（新增实体/改章节标题/移成员/加目录）→ `restore_commit` 的完整周期（含 26 个快照键与恢复后实体/章节/目录/认知），在实施前采集、时间戳 scrub 后稳定通过；A/B 由 6b 的 `ss_before_6b2.py` 可复现。

顺带修掉的三处前序余波（本步宽表才暴露；都是测试从 `story_state.py` 直接读字面量，而符号已搬走）：`tests/test_story_history_gates.py` 的 `_python_status_set` 改读 `story_state_base.py`、`_diff_commit_return_keys` 改读 `story_commit_repository.py`；`tests/test_agent_p08_checkpoint.py` 的删除清单改读 `story_project_repository.py` 的 `delete_project`。

验证命令 / 环境 / 结果 / 证据：

- 守卫：`tests/test_story_commit_protocol_split.py` → **14 passed**；`tests/test_story_domain_repositories_split.py` → **165 passed**；`tests/test_story_entities_repository_split.py` → **7 passed**。
- 聚焦回归（story_state/story_api/commit 协议/18 域守卫/graph 投影/revision/snapshot/history/canon/surfaces/phases/relationship phases/events+threads/p08 checkpoint/branding/cognition/scope/visibility/assets/navigation/knowledge/组织边界/core 边界/HTTP story records/rag 失效）→ **473 passed / 1 failed**，唯一失败是并发写入者新增 2 条 PATCH 路由导致的 `test_story_record_routes_live_in_a_main_independent_router` 的 `72 != 74`。
- **全量 Python 套件**：`.venv/Scripts/python.exe -m pytest -q` → **2482 passed / 16 failed / 12 skipped**（406s）。16 条逐条归因：
  - **10 条 Windows 符号链接特权**（`WinError 1314`，OPEN-016 ①）：`test_attachment_service` 2、`test_document_workspace` 2、`test_k01_context_baseline` 1、`test_project_backup_service` 1、`test_project_deletion_gates` 4。
  - **4 条 POSIX bash 缺失**（`allowlisted executable is not available: cat/printf/sleep`，OPEN-016 ②）：`test_agent_bash_safety` 2、`test_agent_rebuild` 2；报错在 `backend/agent_tool_commands.py#_resolve_safe_executable`。
  - **1 条并发写入者路由计数**：`test_http_story_records_router` 的 `72 != 74`（该文件新增 2 条 PATCH 路由，本步未碰）。
  - **1 条未入库在制品**：`test_release_paths::test_dockerfile_only_copies_files_a_clean_checkout_has`，offenders = 39 个未跟踪文件（本计划第 1–6 步新增模块 + 前端 `storyLabels.ts`），按“不 stage”硬约束记录。
  - **无一条归因于本步改动**。
- 未触碰真实 vault、未跑真实 Provider canary、未跑全量变异电池（只跑 story_state/项目清扫 2 条命名条目）。

未做 / 风险 / 阻塞：私有解码器/校验器（`_entity`/`_fact`/…）与 `_all_*` 读取器仍在 store（多域共用）；`story_graph_neighborhood` 仍在 store（含 SQL 扫描与 live POV 判定）；变异电池未跑全量（会长时间原地改写生产文件，AGENTS.md 要求独占树）；19 个新模块 + 4 个守卫测试未 stage（作者要求）。

退出条件逐项结论：第 6 步三段（6a 图投影读侧、6b 逐域写侧 repository、6c commit/restore `snapshot/restore_rows` 协议）已全部落地；第 1–6 步全部实施完毕，各自 DEV 记录与计划状态已更新；全量套件已产出并逐条归因。连接/事务/`_initialize`/58 张表 DDL owner 未被拆分。

提交或未提交状态：共享工作树未暂存、提交或推送。

下一步：无计划内步骤。残留风险：`test_release_paths` 与 `test_http_story_records_router` 两条红分别等提交动作与并发写入者收口；全量变异电池未跑。

### DEV-20261003-001 — 故事资料详情编辑入口完成
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：`docs/superpowers/specs/2026-10-02-story-data-detail-editing-design.md` 与对应实施计划；用户已批准开始实施。
改动范围与原因：

- 为人物认知与披露增加项目范围内的修订 CAS 更新路由；校验目标、人物和故事位置引用，更新 `revision_id` / `updated_at`。前端服务接通新增与修改请求。
- 故事资料详情提供关系和事实新增/编辑、披露新增/编辑、人物认知新增/编辑、关系可见性名单管理，以及通往现有故事线编辑器的入口。章节关联仍保存在故事线的 `entity_ids` / `chapter_ids`；实体范围判定仍只读。
- 名单、披露和故事位置选择增加分页加载；认知目标类型显示中文，当前人物详情中的认知编辑固定该人物为知情者。
- 未改数据库 schema；没有提交、暂存或清理工作树。

验证命令 / 环境 / 结果 / 证据：

- `npm --prefix frontend run typecheck` → exit 0。
- `npm --prefix frontend run build` → exit 0，Vite 转换 1808 个模块；产物 JS 为 1427.86 kB，保留已有的单 chunk 超过 500 kB 提示。
- 项目虚拟环境命令 `.venv/Scripts/python.exe -m py_compile backend/story_state.py backend/http/routers/story_records.py` 曾失败：`uv trampoline failed to spawn Python child process / permission denied (os error 5)`。改用工作区捆绑 Python 对 `backend/story_state.py`、`backend/story_cognition_repository.py`、`backend/http/routers/story_records.py` 执行内存 `compile()` → 3 个源文件全部通过。
- `git diff --check` → exit 0；Git 输出 LF/CRLF 转换提示，没有空白错误。
- 本机 `http://127.0.0.1:8765/` 服务正在运行。浏览器中打开现有项目的示例人物详情，核对关系类型、状态、置信度、可见性选项为中文，且事实、披露、人物认知表单与故事线导航均可见；所有打开的表单均取消，没有写入项目资料。页面控制台错误列表为空。
- 未运行自动化测试，符合本次执行计划约束。当前样例项目没有故事线或章节记录，因此只能核对章节按钮能打开故事线面，不能在现有数据上验证某条故事线的章节修改。

未做 / 风险 / 阻塞：无实现阻塞；故事线的线程级编辑路径没有可用样例记录供浏览器交互核对。共享工作树仍含模块拆分及其他在制更改，本次未触碰无关更改。
退出条件逐项结论：关系、事实、披露、认知和故事线维护入口已接通；认知和披露更新按修订 CAS 写入；名单管理属于作者侧，实体范围保持服务端只读；前端类型检查、生产构建、后端源码编译和可用表单入口核对通过。未宣称自动化测试通过。
提交或未提交状态：共享工作树未暂存、提交或推送。
下一步：无计划内实现步骤；本地开发服务保持运行。

### DEV-20261003-002 — 故事资料登记按钮样式统一
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：用户指出“登记披露、登记一条关系等按钮”需要对齐，并使用“新建资料”的颜色。
改动范围与原因：关系、披露、人物认知、事实四个新增入口改为 `primary` 变体；关系入口移至区块标题行，与其他新增入口共用右侧对齐；表单内保存/取消和既有编辑动作保持原样。
验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run build` → exit 0，内含 TypeScript typecheck，Vite 转换 1808 个模块；单 JS chunk >500 kB 提示仍存在。`http://127.0.0.1:8765/` → HTTP 200，返回新资源 `index-BXZ1Qrji.css` / `index-Dft3wYyT.js`。未运行自动化测试；当前浏览器标签无法由控制接口绑定，未做页面截图复核。
未做 / 风险 / 阻塞：需要刷新当前浏览器页面才能加载新构建；无代码实现阻塞。
退出条件逐项结论：四个登记入口使用同一主按钮颜色，并在对应标题行右侧对齐；构建通过。运行页面的视觉复核待刷新浏览器后完成。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：刷新 `http://127.0.0.1:8765/` 核对当前故事资料详情。

### DEV-20261003-003 — 故事资料登记入口改为蓝色文字操作
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：用户复核 DEV-20261003-002 后指出实心按钮样式观感不佳，要求取消按钮框并将文字改为蓝色。
改动范围与原因：关系、披露、人物认知、事实新增入口改用 quiet 按钮变体；去除 hover 底色，以 `accent-ink` token 显示蓝字；保留此前对齐的区块标题行布局，并保留键盘焦点环。编辑、保存、取消操作不变。
验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run build` → exit 0，内含 TypeScript typecheck，Vite 转换 1808 个模块；JS chunk >500 kB 提示仍存在。`http://127.0.0.1:8765/` 返回 HTTP 200，新资源为 `index-hmP3B_rC.css` / `index-Hx4xml0q.js`。在 820px 宽的 StoryIDE 浏览器中刷新并打开“示例作品 → 故事资料 → 示例人物”；DOM computed style 显示四个登记按钮均为透明背景、0px 边框、`accent-ink` 文字，右边缘均为 799px；截图复核确认无按钮底框且字为蓝色。未运行自动化测试。
未做 / 风险 / 阻塞：单个 JS chunk 仍超过 500 kB 建议线，为既有构建提示；无本次实现阻塞。
退出条件逐项结论：四个登记入口均无可见按钮底框、使用蓝色文字，且与各自区块标题同行、右边缘对齐；前端构建与 live 页面视觉复核通过。未宣称自动化测试通过。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：无计划内实现步骤。

### DEV-20261003-004 — 故事资料登记入口增加边框
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：用户复核蓝色文字样式后要求给登记入口加按钮边框。
改动范围与原因：关系、披露、人物认知、事实新增入口加 `border-line` 细边框；保留 `accent-ink` 蓝色文字、透明背景、原有对齐和键盘焦点环。
验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run build` → exit 0，内含 TypeScript typecheck，Vite 转换 1808 个模块；JS chunk >500 kB 提示仍存在。浏览器刷新至“示例作品 → 故事资料 → 示例人物”，computed style 显示四个入口均为 `1px solid rgb(229, 233, 236)` 边框、透明背景、同一 `accent-ink` 字色，右边缘均为 799px；截图确认边框清晰且没有填充底色。未运行自动化测试。
未做 / 风险 / 阻塞：单个 JS chunk 仍超过 500 kB 建议线，为既有构建提示；无本次实现阻塞。
退出条件逐项结论：四个登记入口均有统一细边框、蓝色文字和透明背景，右侧对齐；构建与 live 页面视觉复核通过。未宣称自动化测试通过。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：无计划内实现步骤。

### DEV-20261003-005 — 故事资料登记入口边框改为悬停显示
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：用户复核 DEV-20261003-004 后要求边框像“编辑”入口一样只在鼠标悬停时显示。
改动范围与原因：四个登记入口的默认边框颜色设为透明，悬停时使用 `border-line`，同时显示与 `quiet` 操作一致的 `hover` 底色；蓝字、透明默认背景、右侧对齐和键盘焦点环保持不变。
验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run build` → exit 0，内含 TypeScript typecheck，Vite 转换 1808 个模块；JS chunk >500 kB 提示仍存在。刷新“示例作品 → 故事资料 → 示例人物”后，四个按钮 computed style 均为透明背景、透明默认边框、相同蓝字，右边缘均为 799px；按钮 class 均包含 `hover:border-line hover:bg-hover`。未运行自动化测试。
未做 / 风险 / 阻塞：单个 JS chunk 仍超过 500 kB 建议线，为既有构建提示；无本次实现阻塞。
退出条件逐项结论：默认状态不显示边框；悬停边框与 hover 底色规则已加在四个登记入口；实时页面默认样式与对齐已核对，构建通过。未宣称自动化测试通过。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：无计划内实现步骤。

### DEV-20261003-007 — 故事资料关联摘要与故事线入口对齐
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：用户问箭头后的文字是否应加粗并要求对照 Figma；随后要求“在故事线中管理章节关联”和“打开故事线”按当前项目“登记披露”的样式并对齐。
改动范围与原因：Figma 204 详情根节点 `17:5625` 的四行标签节点 `17:5654`、`17:5661`、`17:5668`、`17:5675` 使用 Noto Sans SC Regular 13px/400、`text/primary`；数量与补充值节点 `17:5655–5656`、`17:5662–5663`、`17:5669–5670`、`17:5676–5677` 使用 Regular 11px/400、`text/tertiary`。所以这些文字不应加粗；前端将标签改回主文字色、值调整到 11px/三级文字色。新增共用 `STORY_SECTION_ACTION_CLASS`，原登记操作继续用同一常量；两个故事线入口（以及同一行的具体故事线编辑入口）复用“登记披露”的 quiet 蓝字、透明常态边框、hover 边框/底色与焦点环样式。值占据弹性空间，按钮靠右对齐。
验证命令 / 环境 / 结果 / 证据：先运行 `npm --prefix frontend test -- src/features/story/StoryPanel.test.tsx -t "matches the story data action style and right-aligns storyline links"`，新增用例因按钮样式不一致按预期失败；修正后同命令 **1 passed / 62 skipped**。`npm --prefix frontend test -- src/design/typography.test.ts` → **4 passed**。`npm --prefix frontend run build` → exit 0，内含 TypeScript typecheck，Vite 转换 1809 个模块；既有 JS chunk >500 kB 提示保留。8765 页面刷新后在 749×1057 页面截图核对，三个入口右边缘对齐；辅助入口呈蓝字、常态无边框。全量 `npm --prefix frontend test -- src/features/story/StoryPanel.test.tsx --reporter=dot` → exit 1（56 passed、7 failed、8 errors）；失败断言仍要求英文内部值 `friend`、`ended`、`allied`、`active`、`disputed`、`resolved`，另有未配置返回值的 `fetchEntity` mock 抛错，与本次字号和按钮类无关。
未做 / 风险 / 阻塞：未修复 StoryPanel 现有英文枚举断言与读取 mock 错误；本次不扩大到其测试夹具或枚举展示。bundle 大小提示仍存在。
退出条件逐项结论：Figma 字重已核实为常规；标签/数值层级与源稿一致；指定故事线入口与当前登记操作共用样式并在实时页面右对齐；新增定向测试与构建通过。StoryPanel 全文件未通过，不宣称其回归通过。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：如继续整理测试债务，再单独更新 StoryPanel 的旧枚举显示断言与 fetchEntity mock。

### DEV-20261003-008 — 故事资料返回入口与搜索收纳
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：用户要求将“返回人物与地点”改名“返回”并移至“故事资料”标题前，同时把搜索框折叠为图标；沿用此前建立的“故事资料 · 当前前端对齐”Figma 帧。
改动范围与原因：StoryPanel 在查看/新建资料时于主标题前显示统一返回入口；移除详情卡头和新建卡头的重复长标签。工具栏搜索默认显示搜索图标，点击后展开输入框，回车执行搜索、Esc 收起并把焦点还给图标。同步更新 Figma 帧 `76:294`：返回按钮、资料头部内容重排，工具栏过滤/刷新/搜索图标靠拢新建操作；搜索图标描边绑定现有 `text/secondary` 变量。
验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run typecheck` → exit 0；`npm --prefix frontend run build` → exit 0（Vite 转换 1809 个模块，仍显示既有单 chunk >500 kB 提示）。8765 页面刷新到“示例作品 → 故事资料 → 示例人物”后，截图确认返回在标题前、搜索默认为图标；点击搜索图标后 AX 显示搜索字段，点击关闭后字段收起。Figma `76:294` 预览与前端头部布局一致。自动化测试未运行。
未做 / 风险 / 阻塞：未执行自动化测试；现有构建 chunk 大小提示保留，与本次布局改动无关；无本次实现阻塞。
退出条件逐项结论：返回文案及位置、搜索图标折叠与展开交互、Figma 对齐帧均已核实；TypeScript 检查和生产构建通过。不宣称自动化测试通过。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：无计划内实现步骤。

### DEV-20261003-009 — 故事资料详情信息层级与响应式布局
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：作者批准 Figma 提案帧 `78:400` 后要求实施，并追问宽屏适配；按已确认设计一并覆盖窄屏、常规工作区和 2xl 宽屏。
改动范围与原因：四类关联统计按窄屏单列、常规宽度两列、2xl 四列排列；移除重复的“关联明细（可编辑）”总标题并把分隔线移到首个可编辑分组；新增“知情与披露”分组，将可见性与披露卡片并列显示，保留加载/错误状态、名单管理、登记与编辑表单；长篇隐私及故事轴说明改用键盘可操作的原生展开区，所有说明仍可完整读取。未改接口、状态归属或资料数据。
验证命令 / 环境 / 结果 / 证据：`npm --prefix frontend run typecheck` → exit 0。`npm --prefix frontend run build` → exit 0，Vite 转换 1809 个模块；既有单 JS chunk 大于 500 kB 提示仍在（1429.52 kB，gzip 440.96 kB）。浏览器 `http://127.0.0.1:8765/` 在 749px 视口恢复后无页面横向溢出，统计区和规则卡片均为两列；1600px 宽屏实测统计区为四列（每列约 283px）、规则卡片为两列（每卡约 567px），文档宽度仍为 1600px；560px 窄屏两组内容均堆叠为单列，所有卡片节点无横向溢出。AX 树确认所有资料操作与状态仍在；展开说明后原规则文案可读，Space/Enter 可折叠或展开。`git diff --check` → 无空白错误。未新增或运行自动化测试。
未做 / 风险 / 阻塞：生产构建保留既有的大 JS chunk 体积提示；本次实现无阻塞。
退出条件逐项结论：信息分组、两列常规布局、2xl 四列统计、窄屏堆叠、完整解释文本和原有可编辑操作均已实现；类型检查、构建及浏览器响应式复核通过。未宣称自动化测试通过。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：无计划内实现步骤。

### DEV-20261003-010 — 项目自定义关系类型目录
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：TODO-016 阶段 A；作者要求关系类型可按项目维护，同时保持领域模块职责清楚。
改动范围与原因：新增纯关系类型规则、项目目录仓储、扩展 schema、专用 API 与前端 `relation-types/` 管理器；Store facade 和详情页只委托/挂载。Markdown label 映射保留自定义类型名称，通用内置关系语义及现有关系记录继续兼容。
验证命令 / 环境 / 结果 / 证据：`.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp .scratch\pytest-author-story-materials-final tests\test_story_relation_type_catalog.py tests\test_story_relation_type_api.py tests\test_story_relation_type_markdown.py` → 6 passed；同轮完整聚焦后端回归（关系、归属、profile、timeline 与 `tests/test_story_state.py`）→ 43 passed。前端合并聚焦测试 → 61 passed；typecheck/build 和临时 vault 浏览器回归结果记于 DEV-013。
未做 / 风险 / 阻塞：完整 `tests/test_story_api.py` 未运行，Windows asyncio TestClient socketpair 挂起；新增 API transport 另有直接路由用例。没有额外对 live 项目手工编辑关系目录。
退出条件逐项结论：项目隔离、端点约束、自定义类型引用兼容及 Markdown label 往返的阶段聚焦用例通过；实现与内置基础词表、通用关系 CRUD 分离。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：进入世界规则归属阶段。

### DEV-20261003-011 — 世界规则专用归属
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：TODO-016 阶段 B；用户明确指出世界规则需要“绑定世界”，不能套用普通登记关系。
改动范围与原因：增加独立 owner 领域模块、专用归属表/API、Markdown 映射和 `world-rule/` 绑定组件；删除仍被绑定世界受保护。详情页只挂载组件，不调用通用 relationship CRUD；旧的未绑定规则不自动迁移。
验证命令 / 环境 / 结果 / 证据：`.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp .scratch\pytest-author-story-materials-final tests\test_story_world_rule_ownership.py tests\test_story_world_rule_api.py tests\test_story_world_rule_markdown.py` → 5 passed；归属 API 由直接路由用例验证。前端合并聚焦测试 → 61 passed；typecheck/build 及其他前端结果见 DEV-013。
未做 / 风险 / 阻塞：完整 `tests/test_story_api.py` 未运行，原因见 DEV-010；没有额外用 live 作者资料变更来手测绑定。
退出条件逐项结论：同项目世界绑定、类型/项目拒绝、版本冲突、解绑/删除保护及 Markdown 兼容性聚焦用例通过；世界归属保持为专用关系模型。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：进入结构化人物档案阶段。

### DEV-20261003-012 — 结构化人物档案
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：TODO-016 阶段 C；作者希望人物稳定设定可分项维护，同时事实、时点、认知和披露仍由各自模块负责。
改动范围与原因：新增六个可空人物字段的纯规则、独立 profile repository/schema、Markdown mapper、单独同步协调器、专用 GET/PATCH transport 与 `character-profile/` 编辑器；档案与 entity revision CAS 在同一事务，旧 summary 不自动拆分或覆盖。Entity detail 只挂载编辑器并接入保存回调。
验证命令 / 环境 / 结果 / 证据：`.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp .scratch\pytest-author-story-materials-final tests\test_story_character_profile.py tests\test_story_character_profile_api.py tests\test_story_character_profile_markdown.py` → 7 passed。8765 重启后 OpenAPI 已加载 GET/PATCH profile route，选定 live 项目中的示例人物详情可读取空档案，字段表单在当前工作区呈两列且无横向溢出；没有保存示例或更改作者资料。前端聚焦结果见 DEV-013。
未做 / 风险 / 阻塞：完整 `tests/test_story_api.py` 未运行，原因见 DEV-010；已有简介中的“性格/喜好/目标”不自动迁移，需作者自行确认后填写。
退出条件逐项结论：空字段清理、长度/类型规则、非人物拒绝、项目隔离、CAS、Markdown 往返和旧 summary 保留聚焦用例通过；档案与事实/关系/认知/披露职责分离。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：进入只读时点与依据投影阶段。

### DEV-20261003-013 — 故事时点与资料依据投影
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：TODO-016 阶段 D；作者要求故事资料能按作者指定时点核对关系状态、相关事件和原文依据；缺失顺序与证据必须保持未知。
改动范围与原因：增加纯只读 `story_timeline_projection.py`、专用 timeline GET route、typed service 和 `entity-timeline/` 前端模块。投影组合既有位置、关系阶段、事件、事实及证据；设定数量上限和截断标记，区分计划/已发生、未标时点和无证据；不新增事实存储，也不推断正文顺序。详情页仅传实体/项目 ID 并挂载组件。
验证命令 / 环境 / 结果 / 证据：最终后端命令 `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp .scratch\pytest-author-story-materials-final tests\test_story_timeline_projection.py tests\test_story_timeline_api.py tests\test_story_character_profile.py tests\test_story_character_profile_markdown.py tests\test_story_character_profile_api.py tests\test_story_relation_type_catalog.py tests\test_story_relation_type_api.py tests\test_story_relation_type_markdown.py tests\test_story_world_rule_ownership.py tests\test_story_world_rule_markdown.py tests\test_story_world_rule_api.py tests\test_story_rule_sync_projection.py tests\test_story_state.py` → 43 passed。`npm --prefix frontend test -- src/features/story/character-profile/CharacterProfileEditor.test.tsx src/features/story/relation-types/RelationTypeManager.test.tsx src/features/story/relation-types/relationTypeAvailability.test.ts src/features/story/world-rule/WorldRuleBindingSection.test.tsx src/features/story/entity-timeline/evidencePresentation.test.ts src/features/story/entity-timeline/EntityTimelineSection.test.tsx src/services/story.test.ts` → 61 passed；`npm --prefix frontend run typecheck`、`npm --prefix frontend run build` → exit 0。获准本机网络运行的 `$env:STORYIDE_PYTHON = '<REPO>\.venv\Scripts\python.exe'; npm --prefix frontend run test:browser -- browser-tests/entity-timeline.spec.ts` → 1 passed；使用临时 vault，覆盖键盘时点选择、未知顺序、API 与 560/1600px 无横向溢出。build 保留既有 >500 kB JS chunk 提示。
未做 / 风险 / 阻塞：完整 `tests/test_story_api.py` 未运行，Windows TestClient asyncio socketpair 挂起，新增 handler 由直接路由测试覆盖；关系目录和世界归属未额外做 live 手工复核。8765 OpenAPI timeline route 已加载；browser gate 使用临时 vault。未运行真实 Provider canary。
退出条件逐项结论：关系类型、世界归属、人物档案、时点/证据四阶段的聚焦后端回归 43 项、前端回归 61 项、typecheck/build 和隔离浏览器用例通过。计划和开发档案均记录边界；完整 API suite 的环境限制单独保留，不宣称通过。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：无计划内实现步骤；如需完整 Story API TestClient 复验，待 Windows asyncio 环境阻塞消失后补跑。

### DEV-20261003-014 — 审查反馈：关系校验与世界规则同步拆分
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：作者要求模块职责保持清楚；只读代码审查指出 Store facade 仍含关系业务校验、通用 Markdown writer 承担世界归属同步，并发现关系类型接口对非 iterable 字段会产生未捕获 `TypeError`。
改动范围与原因：新增 `story_relationship_validation.py`，将 relationship 状态、方向、时点和端点校验从 `StoryStateStore` 方法移出，facade 保留同签名委托；新增 `story_world_rule_sync.py`，接管 Markdown 世界归属解析/更新和 linked-document CAS 写入，HTTP route 委托该模块，并从通用 `process_entity` 只调用专责归属同步操作。`story_record_markdown.py` 不再定义世界归属更新用例。关系类型纯规则拒绝字符串、映射及非 iterable 的别名/端点集合并返回 `StoryStateError`，API 返回 400。
验证命令 / 环境 / 结果 / 证据：先运行聚焦红测 5 项 → 5 failed，两个专责模块不存在，三个标量字段分别重现 `TypeError`。修正一处测试调用参数后，focused route/module 测试 → 9 passed。最终后端命令（包含关系/世界归属/profile/timeline、StoryState 和 `test_story_knowledge_split_contract.py`）→ **171 passed**；前端聚焦 **61 passed**；`npm --prefix frontend run build`（含 typecheck）→ exit 0，1816 modules；获准本机网络的临时 vault Playwright timeline 用例 → 1 passed，覆盖键盘选择和 560/1600px 布局。build 保留单 chunk >500 kB 提示。8765 已按既有授权重启；`/openapi.json` 返回 200，确认 profile 与 timeline 路由已加载。`.venv\Scripts\python.exe scripts\docs_anchor_check.py` → exit 0，2848 anchors：715 OK、404 无从判断、1729 上游不可核对；`git diff --check` → exit 0，仅有 Git LF/CRLF 提示。
未做 / 风险 / 阻塞：完整 `tests/test_story_api.py` 仍因 Windows asyncio TestClient socketpair 挂起未运行；新增 API 用直接路由测试覆盖。关系目录和世界规则绑定未额外做 live 手工复核。未运行真实 Provider canary。
退出条件逐项结论：Facade 对关系校验只做委托；世界归属写入与 Markdown 同步位于专责模块；目录字段坏形状映射为客户端校验错误；覆盖红绿测试与合并领域回归通过；服务重启后确认新增 API 路由已加载；文档锚点和补丁差异门通过。完整 Story API suite 与关系目录/世界绑定 live 手工复核仍按上述边界标记为未验证。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他已有更改。
下一步：无计划内实现步骤；若后续需要确认关系目录或世界绑定 live 表单，再单独做作者界面手工复核。

### DEV-20261003-015 — 全部故事资料类型删除与关联清理
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：用户指出资料更多菜单缺少删除，并确认“全部都删”；按模块职责清晰的既有要求将引用清理由独立 repository 承担。
改动范围与原因：统一详情“更多”菜单为所有 entity 类型提供确认删除；专用 `entity-deletion/` feature 负责交互、revision/CAS 请求、拒绝/未知结果处理和核对恢复，详情面板只挂载，StoryPanel 在成功后刷新筛选列表并恢复焦点。新增 `story_entity_reference_repository.py` 按 `project_id` 清理目标实体、其关系/事实的 cognition、disclosure、visibility grant、asset 挂载引用；删除人物时清除把它作为披露受众的引用。既有 Markdown 删除协调器继续负责资料块，实体 repository 负责单事务的旁表清理；世界规则归属保留独立模型。删除资料及附属关系/事实和故事线成员，但保留章节正文和媒体文件；仍绑定规则的世界在任何依赖删除或 Markdown 写入前拒绝删除。
验证命令 / 环境 / 结果 / 证据：后端聚焦删除、回滚、归属、实体仓储和 CAS 回归（见 `.planning/2026-10-03-story-entity-deletion/progress.md` 中完整命令）→ **21 passed**。`npm --prefix frontend test -- story.test.ts EntityDeletionAction.test.tsx` → **97 passed**；`npm --prefix frontend test -- StoryPanel.test.tsx -t 'returns to the refreshed project entity list after confirming deletion'` → **1 passed**。`npm --prefix frontend run typecheck`、`npm --prefix frontend run build` → exit 0；build 保留既有大 JS chunk 体积提示。`git diff --check` → 无空白错误，仅有工作树 LF/CRLF 提示。
未做 / 风险 / 阻塞：全量 `StoryPanel.test.tsx` → 7 failed、8 unhandled errors；单独复现的首个旧断言要求内部枚举 `friend`，而现实现显示本地化“朋友”，与删除接线无关。较大的 `tests/test_story_surfaces.py` 集合运行 90 秒后仍停留在 11 个进度点、无 pytest 汇总或诊断，已中断；本轮精确聚焦后端集合通过。未在持久化的 `127.0.0.1:8765` 作者数据上执行删除，使用组件和面板回归覆盖交互及刷新。
退出条件逐项结论：全部 entity 类型共用菜单可发起删除；删除副作用按项目隔离且受 revision CAS 保护；旁表引用、披露受众、关系/事实和故事线依赖被清理；媒体与章节正文保留；world 规则绑定保护、确认/取消、未知结果核对和删除后焦点恢复均由聚焦实现/回归覆盖。完整 StoryPanel 与宽后端 suite 不通过/未完成的部分如上单独记录，不宣称全量通过。
提交或未提交状态：共享工作树未暂存、提交或推送；保留其他既有改动。
下一步：无计划内实现步骤；如需清理 StoryPanel 旧枚举断言或复跑宽后端 suite，应作为独立测试债务处理。

### DEV-20261003-016 — 手写规则条目身份分配器（Plan A Task 1）

日期 / 实施者：2026-10-03 / DeepSeek Harness agent
依据 / 决策 ID：按 [修订 Plan A](../superpowers/plans/2026-10-03-handwritten-rule-entry-identity-plan-a.md) §1.1/§1.2/§3 Task 1 与 [稳定身份设计](../specs/2026-10-03-handwritten-rule-entry-identity-design.md)（`b0e334d`）实施；本阶段只做纯分配器，不含任何接入。
改动范围与原因：新增 `backend/story_entry_identity.py` —— `EntryDecision`（`matched`/`created`/`stale` 一律是 `records` 下标；`needs_decision` 非空时清空 `created`/`stale`，交调用方冻结模块）、`AppliedRuleEntry`、`assign_entries_to_records(entries, records, *, owned_record_ids, record_type, stored_key, entry_natural_key, record_natural_key)`。趟次按 §1.2：显式 marker（原块要求 `source_entry_key == '<type>:<id>'`；marker 类型不符 / 记录不在本项目快照 / 同一条记录被两块认领，三种都进 `needs_decision`）→ 复制块按**完整** `:copy:N` 来源键认领自己的副本 → 唯一自然键（**早于**任何位置匹配）→ 重名存量按文档序 × 解析出的**数值**位置确定性配对并 warning → 干净的一对一改名（完整位置键相同、非复制块、空键不许命中）→ 未被认领条目新建 / 未被认领 owned 记录进清场候选。所有权按 §1.1：自然键兼容匹配与清场只作用于 `owned_record_ids`；显式 marker 在整个项目快照里找记录，来源 metadata 被作者替换也照样认领、不新建第二条。来源键为空的存量记录只 warning、绝不进清场。新增 `tests/test_story_entry_identity.py` 16 条（含修订计划原样给出的 `test_rename_plus_insert_has_no_executable_create_or_delete`）。未触碰任何既有生产模块。
验证命令 / 环境 / 结果 / 证据：RED `.venv\Scripts\python.exe -m pytest -q tests/test_story_entry_identity.py` → `ModuleNotFoundError: No module named 'backend.story_entry_identity'`（本任务的目标红是“缺少分配器”，不是夹具或编码错误）。GREEN 同命令 → **16 passed**。定点突变：把重名配对的排序键从 `parsed_position(...)` 换成原始字符串 → **1 failed / 15 passed**（红的正是数值位置那条），还原后 **16 passed** —— 证明“`:10` 不得按字典序排在 `:2` 之前”由测试咬住，而非实现自述。拆分重构与 PR #3 合并入库后（`759c652` → `612392e`；`git diff --stat 759c652 main` 为空，即合并未改动任何文件内容），在 `main` 上重新采集全量开工基线：`.venv\Scripts\python.exe -m pytest -q` → **18 failed / 2526 passed / 12 skipped**（486.62s）。与拆分前那次 19 条相比，唯一差异是 `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 随 49 个未跟踪模块入库而转绿，其余失败**逐条同名**：Windows symlink 家族（attachment_service / document_workspace / project_backup_service / project_deletion_gates / k01_context_baseline）、`test_agent_bash_safety` 2 条、`test_agent_rebuild` 2 条、`test_agent_store_schema_split` 1 条、`test_http_story_records_router` 路由计数 1 条、`test_story_navigation` 2 条（备份清单缺 `project_relation_types` / `story_entity_profiles` / `story_world_rule_owners` 三张新表）。**这 18 条是 Task 2 的允许失败集合**；计划里更早的历史数字不再适用。
未做 / 风险 / 阻塞：本任务**没有**产生接入、清场或 promotion 代码。（1）**门 1 已闭合**：拆分重构经 `759c652` 入库、`612392e` 合并进 `main`，`git status --porcelain -- backend/` 已无 `??` 也无 `M`，Task 2 的接入前置满足；`story_record_markdown.py`（1869 行）里计划要用的 `_sync_result` / `process_entity` / `process_relationship` / `process_fact` / `can_reconcile` / `source_belongs_to` / `entity_natural_key` / `remove_stale_record` / `_sync_write` / `_record_source_key` 全部在位，`_write_story_document` 在 `story_rule_documents.py`（与设计一致），待接入的旧判据 `current_source_keys` / `current_natural_keys` 与重复块跳过逻辑也都还在，而 `apply_document_decision` / `applied_entries` / `prepared` / `needs_decision` 命中 0 处，即新协调器机制尚待 Task 2/3/4 落地。**副作用须记**：该提交是 `git add -A` 式的，把本记录作者此前**未提交**的写路径修复（`backend/http/routers/documents.py`、`backend/http/routers/workspace.py`、`tests/test_document_workspace.py`）与本文这条记录一并卷进了 `759c652`；文件内容经核对完好（`backend/http/routers/documents.py#sync_saved_story_rule_document` 仍在，`PUT /api/documents/{id}/content` 里仍把 `story_sync` 放进回执），但“谁提交的、何时提交的”与本次任务无关，按规则在此如实分开记录。（2）**门 2 仍待定**：修订 Plan A §0.1 的删除语义属**作者裁定**；**作者 2026-10-03 明确选择"先不裁定，标为待定并修订设计承诺"**，故按此把 [稳定身份设计](../specs/2026-10-03-handwritten-rule-entry-identity-design.md) 的 §2 目标 2、§4.1 表第 4 行、§4.2、§6 测试 3、§7 第 1 步改为"只产出清场候选、不执行物理删除，是否物理删除待裁定"（`481f68d`），并在 §3 决策表登记第五行"删除语义：待定"。Task 4、删除验收与 Plan A 完整交付保持未完成。另记一处待作者与评审复核的保守行为：作者把某条记录的 `story_rule_source` metadata 换掉后其来源键为空，本实现把它计入“名字消失的剩余 owned 记录”，因而**冻结该模块**（同时报 warning 且不清场）；这是按 §1.2 规则 6“缺省空键不许命中”加规则 7 推出的，不是新语义。
退出条件逐项结论：Task 1 的退出条件（纯分配器落地、边界单测全绿、阶段差异只含新模块与新测试）满足；Plan A 整体验收**未完成**（两道门未闭合），Plan B 未开始。不得据此宣称“手写条目稳定身份已交付”。
提交或未提交状态：`dd36c69`（分配器 + 单测）与 `481f68d`（设计承诺按待定口径修订）已提交；本文这条记录随后被 `759c652` 一并提交（见上"副作用"）。本文后续的基线与门 1 状态更新在 `main` 工作树上尚未提交。
下一步：门 1 已闭合，可按修订 Plan A Task 2 开始实体/世界接入（Task 4 仍需门 2 的删除语义裁定）。

### DEV-20261003-017 — 当前工作树 GitHub 快照交付
日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：作者明确要求“提交下目前的改动到 GitHub”；范围包括当前共享工作树内的源码、测试、正式文档、项目技能及任务工作记录。
改动范围与原因：汇总后端领域仓储与工具模块拆分、Provider/model 配置、作者故事资料与删除功能、前端布局，以及修订后的手写规则身份 Plan A/B。保留 `.scratch/`、`.pi/` 本地运行数据，不纳入提交；只对五个新增 Python 文件及两份新增设计文档清理行尾空白，不追加功能实现。
验证命令 / 环境 / 结果 / 证据：Windows 项目 `.venv\Scripts\python.exe`；`git fetch origin` 成功，交付分支 `codex/figma-frontend-proposal`。`npm --prefix frontend run build`（含 typecheck）→ exit 0，1818 modules；保留既有 >500 kB chunk 提示。`npm --prefix frontend test` → **881 passed、9 failed、10 unhandled errors**，exit 1：失败分布为 `App.test.tsx` 1 项、`token-guard.test.ts` 1 项、`StoryPanel.test.tsx` 7 项；异步错误位于详情关联实体读取。未将此结果表述为前端验收通过。
后端验证的完整命令（PowerShell，允许本机回环通信，临时目录 + 真实 vault 保护）：

```powershell
$env:PYTHONPATH = 'tests'
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -p vaultguard --basetemp .scratch\pytest-github-delivery-verified tests\test_agent_store_schema_split.py tests\test_ai_split_contract.py tests\test_story_state_base_split.py tests\test_story_entities_repository_split.py tests\test_story_domain_repositories_split.py tests\test_story_graph_projection_split.py tests\test_story_commit_protocol_split.py tests\test_story_knowledge_split_contract.py tests\test_utils_split_contract.py tests\test_vault_note_modules.py tests\test_backend_organization_boundaries.py tests\test_facade_patch_discipline.py tests\test_story_character_profile.py tests\test_story_character_profile_markdown.py tests\test_story_relation_type_catalog.py tests\test_story_relation_type_markdown.py tests\test_story_world_rule_markdown.py tests\test_story_world_rule_ownership.py tests\test_story_timeline_projection.py tests\test_story_entry_identity.py tests\test_story_state.py tests\test_release_paths.py tests\test_story_character_profile_api.py tests\test_story_relation_type_api.py tests\test_story_world_rule_api.py tests\test_story_timeline_api.py tests\test_http_story_settings_router.py tests\test_backend_bootstrap.py
```

结果：**639 passed、1 failed**，exit 1；`vaultguard` clean，未触碰作者真实 vault。唯一失败 `test_agent_store_schema_split.py::test_the_built_database_shape_is_unchanged`：夹具比较涵盖整个数据库，当前仅新增 `project_relation_types`、`story_entity_profiles`、`story_world_rule_owners` 三张表及其索引，既有 objects/columns 无移除或变更，Agent schema version 仍为 9；本轮未改写快照或放宽断言。
文档检查：`.venv\Scripts\python.exe scripts\docs_anchor_check.py` → exit 0，2848 anchors：715 OK、404 无从判断、1729 上游不可核对；未可核对的部分不视为通过。单独检查两份修订 Plan A/B → 2 anchors OK，exit 0。
未做 / 风险 / 阻塞：默认沙盒内后端/直接路由/全量文档检查停滞后中断；在允许本机网络的环境重跑后取得以上完整结果。未运行完整 Python suite、浏览器 suite、真实 Provider canary 或 mutation battery。本次为作者授权的当前快照交付，测试失败仍需后续处理；Plan A 接入及删除语义裁定、Plan B 实施仍不因提交而完成。
退出条件逐项结论：构建/typecheck、bootstrap/相关领域回归和文档可核对部分已取得上述实测结果；Python 聚焦集合及前端全量存在失败，不宣称全部验收通过。提交前再次执行 `git diff --cached --check`，Git 回执确认提交与远端一致性。
提交或未提交状态：本记录随当前快照交付 `origin/codex/figma-frontend-proposal`；实际提交 SHA 与推送结果以 Git 回执和本轮交付回复为准。
下一步：按记录处理测试失败；手写规则身份接入仍遵循修订计划及作者尚未裁定的删除边界。

### DEV-20261003-018 — Plan A Task 2：实体/世界接入与模块执行门

日期 / 实施者：2026-10-03 / DeepSeek Harness agent
依据 / 决策 ID：按 [修订 Plan A](../superpowers/plans/2026-10-03-handwritten-rule-entry-identity-plan-a.md) §1.1/§1.3/§3 Task 2 与 [稳定身份设计](../specs/2026-10-03-handwritten-rule-entry-identity-design.md) §0.2/§1.2 实施。作者 2026-10-03 已明确：门 1（拆分重构先入库）走"等入库后再接入"——`759c652` / `612392e` 已闭合该门；门 2（删除语义）保持**待定**。
改动范围与原因：按 §1.3 落地**模块执行门**：新增 `_UNASSIGNED` 哨兵（`process_entity` 未传分配参数就沿用既有查表；明确传 `None` 表示算法批准新建，禁止再查一次）、`PreparedEntry` / `PreparedDocumentEntries` / `_prepare_entity_entries`（预检：未知类型、缺名字 ⇒ 模块冻结，放在任何 mutation 之前）、`_report_module_blocked`（把裁决候选与预检错误放进有界的 `needs_decision`）、`_module_has_application_error`、`apply_document_decision`（§1.3 的控制流：冻结时连 `decision.matched` 都不执行）与 `_reconcile_stale_candidates_incumbent`。世界/人物循环改成"预检 → 分配 → 执行门"，删掉按 `(kind,name)` 无条件跳过第二块的旧逻辑；`process_entity` 三种成功（created/updated/unchanged）返回**真实记录 ID** 与动作，失败返回 `None`（promotion 回执里不会出现假 ID）；`_sync_result` 增加内部 `applied_entries`（关系/事实/世界/故事线分别编号）与 `needs_decision`。**显式 marker 在整个项目快照里找记录**、自然键匹配与清场只作用于 `source_belongs_to` 确认的 owned 记录（§1.1）；补上跨文档重复认领检查。新增 `tests/story_identity_fixtures.py`（临时 vault + LF 文档 + 立绘/认知/pov 夹具）与 `tests/test_story_rule_identity_sync.py`（7 条）。
验证命令 / 环境 / 结果 / 证据：RED（先写测试）`pytest -q tests/test_story_rule_identity_sync.py -k 'entity or world or ambiguous'` → 6 failed / 1 passed，红的都是**行为**：插到最上面时立绘跟着位置跑到「丁」身上、一次保存内搬移后三个 id 全旋、歧义态仍然写库（`ambiguous module reached a writer`）、`applied_entries` 契约缺失。GREEN 同命令 → **7 passed**。兼容回归 `pytest -q tests/test_story_rule_identity_sync.py tests/test_story_entry_identity.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_story_rule_sync_projection.py` → **74 passed**（**GOLDEN 逐字不变**，因为它那份夹具顺序稳定且无裁决；per-module 新字段只在真的发生时写入，避免"多一个恒为 0 的键"改变投影）。更宽的相关集（world_rule_ownership / world_rule_markdown / character_profile_markdown / relation_type_markdown / document_workspace / http_documents_router / story_state / story_api / split_contract）→ **333 passed**，仅剩 2 条 Windows symlink 环境失败。全量 `pytest -q` → **19 failed / 2540 passed / 12 skipped**；相对开工基线 18 条，多出的唯一一条是 `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`，原因是本任务两个新测试文件**尚未入库**（Dockerfile COPY 检查会点名未跟踪文件），与本任务行为无关；`test_story_navigation` 的失败列表多出 `story_world_rule_profiles`，那是并行会话的在途新表。**未引入任何新的行为失败。**
未做 / 风险 / 阻塞：**接线未提交**。`backend/story_record_markdown.py` 里本任务的 hunk 与并行会话的在途改动（world_rule_profile：`_story_entity_document_block`、`_replace_story_entity_block`、`sync_story_record`、`update_story_entity_record`，以及 `process_entity` 内与我的哨兵逻辑**同处一个 hunk** 的 `apply_world_rule_profile` 三行）交错，hunk 级无法干净切割；Global Constraints 明令"禁止整文件暂存混入他人改动"，故本轮只提交能整文件归因的部分。两处**需要复核的解释性决定**：（1）§1.2 规则 7 的字面读法（"旧名字消失 + 需要新建"一律交裁决）会把"作者整篇重写 `人物.md`"也冻住，与 §3 Task 2 Step 4 要求 `test_story_knowledge.py::test_story_rule_documents_use_chinese_values_and_accept_chinese_manual_values`（消失两条 GUI 记录 + 新增一条手写条目 ⇒ 期望 `created==1`）保持绿相冲突；两者只有"**改名解释是否可得**（两侧条数相同，或某新条目的位置键等于某消失记录的存储键）"这一读法能同时满足，已按该读法实现并写明理由（`_rename_is_plausible`）。（2）清场的**判据与时机**保持原样（`_reconcile_stale_candidates_incumbent`）：换成按 `decision.stale` 判定等于替作者选"立即清场"、并且实测**提前到模块门内会改变与关系/故事线的写入次序**，让并发加进故事线的成员被抹掉（`test_story_knowledge_cas.py::test_removing_an_entity_from_a_rule_document_must_not_erase_a_concurrently_added_thread_member`）——因此改为"门内只登记放行、删除仍在原位置执行"，判据替换留待 Task 4 与门 2。- Task 4（清场判据、存量 warning、读入口边界）仍被门 2 挡住；promotion（Plan B）未开始。
退出条件逐项结论：Task 2 的 Step 1-4 满足（行为红测、按 §1.3 接入、聚焦 GREEN、兼容回归与 GOLDEN 不变）；Step 5 的"更新开发档案"已完成，"阶段交付"只完成到可归因的部分 —— 接线与两个新测试仍在工作树，不宣称 Task 2 已整体交付，也不宣称 Plan A 完成。
提交或未提交状态：`b735b65` 已提交，只含 `backend/story_entry_identity.py`（规则 7 窄化）。**未提交**：`backend/story_record_markdown.py`（与并行会话 WIP 同 hunk 交错）、`tests/story_identity_fixtures.py`、`tests/test_story_rule_identity_sync.py`（两者都会在提交后让 `test_release_paths` 的那条失败转绿，但单独提交会让 HEAD 处的这两条集成测试变红，因为接线不在 HEAD）。
下一步：等并行会话把 world_rule_profile 那批改动入库（或作者授权按行分离/合并提交）后，提交接线与两个测试文件；随后按修订 Plan A Task 3 接关系/事实/故事线（Task 4 仍需门 2 裁定）。
补充（同日 · 先行件，作者选择"做能安全提交的先行件"）：落地修订 Plan B Task 2 的**纯计划器** `backend/story_marker_promotion.py`（`BoundRuleEntry` / `DocumentPromotionPlan` / `plan_marker_edits` / `apply_marker_edits` / 唯一共享的 `marker_line_text`）+ `tests/test_story_marker_promotion.py` 8 条，已提交 `864014c`（两个全新文件、整文件可归因、零交错）。RED `ModuleNotFoundError` → GREEN **8 passed**；过程中修掉的是**测试脚手架自身**的三处错（`entry_index` 指错条目、marker 用例的文本没带 marker 行、桩解析器 `rstrip(">")` 残留 ` --`），不是实现问题。一次定点突变**没有**让测试变红，查证后确认是**注释写错**而非测试缺口：`apply_marker_edits` 是"替换整行"（把 marker 拼到行首），不往行列表插入，因此应用顺序天然不影响结果；已把该性质改写成成立的表述。边界如实标注：真解析器往返测试依赖 Plan B Task 1 的 `source_line` / `parse_story_rule_content`（改 `backend/story_rule_documents.py`，仍在并行会话手中）；默认入口取不到真解析器时返回 `self_check_unavailable` 并**拒绝出计划**，不静默跳过自检。本条与 `DEV-20261003-019` 同处本文，故同样不整文件暂存。
补充之二（同日 · 先行件）：落地修订 Plan B Task 5 的**前端纯逻辑** `frontend/src/domain/markerInsertions.ts`（`ServerEdit` / `PromotionReceipt` / `EditPlan`、`planServerEdits`、`applyChanges`）+ `frontend/src/domain/markerInsertions.test.ts` 20 条，已提交 `3d5abd7`（两个全新文件、零交错）。行为按 §1.4 前四步与 §3 Task 5 Step 1-2：校验回执形状 → 公开预算（默认 64 KiB，超限 `receipt_too_large` 且**不截断**） → 按 `promotionId` 去重 → `source_fingerprint` 不符即 `source_mismatch` → **行契约**（凡 Python `splitlines` 会断而 LF 扫描不断的字符一律 `line_contract_violation` 整体拒绝，CRLF 安全、插入行尾跟随正文） → 逐笔校验（非整数/NaN/越界 `invalid_line`、缺换行或非 marker `invalid_marker`、同行为两笔 `duplicate_line`、`removeText` 与实存行不符 `remove_text_mismatch`） → 一次构建、**全部相对原正文**的 ChangeSet。RED（模块缺失）→ GREEN **20 passed**；实现期被测试逼出一个真 bug：整行替换时 `to` 只指到本行内容末尾，旧行尾会多留一个空行，改为覆盖到**下一行行首**。`npm --prefix frontend run typecheck` → exit 0；前端全量 `npm --prefix frontend test` → **9 failed / 910 passed / 3 failed files / 10 errors**，与 `DEV-20261003-019` 记录的 9 条失败逐项同名（token-guard 1、App 1、StoryPanel 7），**本任务未新增失败**。边界：它是纯逻辑，尚未接线到 service/store/编辑器（那些依赖 Plan B Task 3/4 的回执契约）。

### DEV-20261003-020 — Plan A Task 3：关系/事实/故事线接入与依赖阻塞
日期 / 实施者：2026-10-03 / DeepSeek Harness agent
依据 / 决策 ID：修订 Plan A §1.2/§1.3/§3 Task 3。门 2（删除语义）仍**待定**，本任务不碰判据。
改动范围与原因：关系与事实共用一份正文 ⇒ 先各自用分配器算出 decision（关系键 (规范化类型, 端点)，对称类型端点排序；事实键 (主体, 谓词, 对象实体 或 文字值)，两者不合并），**其中之一歧义就整份文档冻结**（stalled_modules），上游世界/人物冻结或写入出错时报 locked_dependency 且连清场都不跑。处理器新增 ssigned 哨兵（process_relationship / process_fact 与故事线分支）：分配定好的身份直接给它，禁止再按来源键/端点/标题自查一次。pplied_entries 覆盖三者，记录真实 ID 与 created/updated/unchanged（由计数器差值判定，未写入则不产生回执）。
验证命令 / 环境 / 结果 / 证据：RED（先写测试）	ests/test_story_rule_identity_dependencies.py 8 条 → 5 failed（其中**故事线 ID 旋转移位是真行为红**，其余为 pplied_entries/locked_dependency 契约红）。GREEN → **8 passed**；兼容集 **215 passed / 2 failed**（两条为已知 Windows symlink 环境失败），GOLDEN 	est_story_rule_sync_projection.py 逐字不变。提交前在**将要提交的那一份**（HEAD+本任务，不含并行会话 WIP）上复跑 → **41 passed**。
未做 / 风险 / 阻塞：清场**判据**仍是既有的 incumbent 准则（替换属 Task 4，以门 2 裁定为前提）；Task 4/5 与 Plan B 未开始。过程中修掉三处真问题：①处理器必须接受 assigned（规则 6 按位置键判改名，处理器自查会新建）；②冻结/阻塞模块不得跑清场；③**清场 CAS 必须对着本轮读到的快照**——重读一遍会把并发写者的新令牌当成自己的基准，	tests/test_story_knowledge_cas.py#test_the_reverse_sync_must_not_delete_a_row_another_writer_just_changed 当场钉住了这一点。另纠正两条我写错的测试期望（故事线重排+改名同一次保存按设计交裁决；同一位置换事实按设计是改名而非歧义）。
提交或未提交状态：已提交（ackend/story_record_markdown.py + 新测试文件，经行级分离只含本任务改动；并行会话的 world_rule_profile WIP 未进入提交，工作树已原样还原）。本条与 DEV-20261003-019 同处本文，故仍不整文件暂存。
下一步：Task 4 受门 2 阻挡；可直接推进 Plan B Task 1（解析器原行号/parse_story_rule_content）。

### DEV-20261003-021 — 全量验证（Plan A Task 5 第一半）
日期 / 实施者：2026-10-03 / DeepSeek Harness agent
依据 / 决策 ID：修订 Plan A §3 Task 5「全量验证 + GOLDEN + 进度记录」。本条只记验证，不改行为。
验证命令 / 环境 / 结果 / 证据：`.venv\Scripts\python.exe -m pytest -q`（项目 venv，Windows）→ **20 failed / 2569 passed / 12 skipped / 1 warning，exit 1，452.23s**。开工基线是 18 failed；本轮可见的失败原因分类：
  * Windows symlink 家族（`test_project_deletion_gates` 的 symlinked auxiliary storage 两条等）—— 环境限制，开工前既有；
  * `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` —— 并行会话的三个 world_rule_profile 测试文件**尚未入库**（Dockerfile COPY 检查会点名未跟踪文件），与本轮改动无关；
  * `tests/test_story_navigation.py` 的备份清单两条 —— 并行会话新增 `story_world_rule_profiles` 表导致清单变化，非本任务改动。
  本任务自己的套件在**同一棵树**上全绿：`tests/test_story_marker_promotion.py`（10）、`tests/test_story_rule_positions.py`（10）、`tests/test_story_rule_sync_projection.py`（GOLDEN）、`tests/test_story_rule_identity_sync.py`、`tests/test_story_rule_identity_dependencies.py`、`tests/test_story_entry_identity.py`、`tests/test_story_knowledge.py` → **66 passed**。
未做 / 风险 / 阻塞：**已补跑并保存完整 FAILED 清单**（`.scratch/full-failures.txt`，本轮 **19** 条；上一轮 20 条，差异来自并行会话未跟踪文件的在场与否）。逐条归因，**没有一条可归因到本任务**：
  * 10 条 = Windows symlink 环境限制（`test_attachment_service`×2、`test_document_workspace`×2、`test_k01_context_baseline`×1、`test_project_backup_service`×1、`test_project_deletion_gates`×4）；
  * 4 条 = 子进程/沙箱家族（`test_agent_bash_safety`×2、`test_agent_rebuild`×2）；
  * 2 条 = 既有 schema/路由契约（`test_agent_store_schema_split` 的库形状快照、`test_http_story_records_router` 的路由归属）；
  * 1 条 = `test_release_paths`（并行会话三个 world_rule_profile 测试文件未入库 ⇒ Dockerfile COPY 点名未跟踪文件）；
  * 2 条 = `test_story_navigation` 备份清单（对方新增 `story_world_rule_profiles` 表）。
  GOLDEN 逐字不变已确认。
补充（同日 · 前端与关键套件刷新）：后端关键套件（`tests/test_story_marker_promotion_api.py`、`tests/test_story_marker_promotion.py`、`tests/test_story_rule_positions.py`、`tests/test_story_rule_sync_projection.py`、`tests/test_story_rule_identity_sync.py`、`tests/test_story_rule_identity_dependencies.py`、`tests/test_story_entry_identity.py`）→ **68 passed**；前端全量 `npm --prefix frontend test` → **9 failed / 910 passed / 10 errors**（与并行会话记录逐项同名：token-guard 1、App 1、StoryPanel 7），本任务新增的前端纯逻辑 `markerInsertions` **未新增失败**；`npm --prefix frontend run typecheck` → exit 0。前端全量未在本条重跑（最近一次为 9 failed / 910 passed，失败项与并行会话记录同名）。
提交或未提交状态：无代码改动；本条记录与 `DEV-20261003-019` 同处本文，故不整文件暂存。
下一步：Plan B Task 3（稳定 promotion 操作与持久回执）—— 协调器、receipt journal 专属 kind、条件状态 CAS 与故障窗口。

补充（同日 · 真实 vault 守卫）：`PYTHONPATH=tests` + `pytest -q -p vaultguard` 跑本任务全部新增测试（marker promotion api/计划器、位置、读入口边界、身份 sync/dependencies）→ **53 passed**，并打印 `[vaultguard] clean: no test touched data/.storyide` ⇒ 只用临时 vault，未打开或改动作者真实 vault。

### DEV-20261003-019 — 世界规则简介与结构化设定

日期 / 实施者：2026-10-03 / Codex
依据 / 决策 ID：作者要求把原“规则范围、限制与例外”改为“简介”，并补充规则设定；按已确认设计说明与实施计划执行，保持世界归属和结构化设定分属独立模块。
改动范围与原因：`world_rule.summary` 仍是简介，不拆分旧文本。新增项目隔离、revision CAS 的四字段 profile（适用范围、生效条件、规则效果、限制与例外），独立 rules/repository/schema/sync/API、Markdown 字段映射和 React 编辑器。规则 Markdown 子项按缩进导入，不含字段的旧规则保持不变；超长字段在实体 mutation 前拒绝，避免留下半创建条目。GUI 更新会清除整个 Markdown 规则块内的旧 owner/profile 字段，保留作者未知子项。世界规则详情挂载专用编辑器与既有所属世界设置，并隐藏通用关联、章节/故事线、事实、时点、知情/披露、人物认知和人物关联区块。审查修复了超长导入导致半创建、revision 更新覆盖脏草稿、分隔的旧 Markdown 字段残留，并加入版本冲突后的显式重基线操作。未改 `frontend/dist`。
验证命令 / 环境 / 结果 / 证据：先写测试并观察 RED：profile repository/API/Markdown 的缺失行为失败；额外边界用例分别暴露超长 Markdown 导入半创建、实体 revision 改变覆盖前端草稿、未知嵌套子项后的旧设定字段残留、版本冲突后无恢复路径。修正后 `.venv\Scripts\python.exe -m pytest -q tests/test_story_world_rule_profile.py tests/test_story_world_rule_profile_api.py tests/test_story_world_rule_profile_markdown.py tests/test_story_world_rule_ownership.py tests/test_story_world_rule_markdown.py tests/test_story_world_rule_api.py tests/test_story_character_profile.py tests/test_story_character_profile_api.py tests/test_story_character_profile_markdown.py tests/test_story_relation_type_catalog.py tests/test_story_relation_type_api.py tests/test_story_relation_type_markdown.py tests/test_story_rule_identity_sync.py tests/test_story_entry_identity.py tests/test_story_knowledge_cas.py -k "not test_an_http_delete_requires_a_token_that_actually_moves" --basetemp=.scratch/world-rule-profile-final-backend-clean` → **79 passed、1 deselected**。不带排除项的同套件运行停在 `tests/test_story_knowledge_cas.py::test_an_http_delete_requires_a_token_that_actually_moves` 超过 60 秒；该 HTTP/TestClient 测试按仓库 Windows asyncio socketpair 挂起限制排除，不算通过。前端聚焦命令（WorldRuleProfileEditor、WorldRuleBindingSection、story service、StoryPanel 的 world_rule 项）→ **13 passed、112 skipped**；`npm --prefix frontend run typecheck` → exit 0；临时 `vite build --outDir ..\.scratch\world-rule-profile-dist-final-3` 及正式 `npm --prefix frontend run build` 均成功，1820 modules、现有 >500 kB chunk 提示；正式构建更新忽略目录 `frontend/dist` 并记录 168 个源文件摘要。WorldRuleProfileEditor 专项测试 4 passed；profile service 409 detail code 回归 1 passed，验证冲突后读取最新 profile 并提供显式“使用最新版本并保留草稿”重基线操作。`npm --prefix frontend test -- --reporter=dot` → **9 failed、889 passed、10 个未处理错误**：失败位于 `App.test.tsx` provider status、`token-guard.test.ts` 的既有颜色类引用和 `StoryPanel.test.tsx` 关系/事实/故事线旧断言与 mock；新增 world-rule profile 专项断言均通过。只读代码复审 Critical/Important/Minor 均无发现。`git diff --check` → exit 0（仅 Git LF/CRLF 警告）。
未做 / 风险 / 阻塞：测试均使用隔离临时 vault，未写入作者真实项目。已按此前重启授权尝试用 `.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8765 --reload` 启动；沙箱和提升执行均因 `WinError 10013` 拒绝绑定 socket，进程退出。浏览器可打开刷新后的 `/` 工作区，但没有进入 world_rule 并验证表单或 API；直接浏览 `/openapi.json` 被浏览器拦截（`net::ERR_BLOCKED_BY_CLIENT`），不能据此确认服务是否加载新 route。前端全量测试失败和一个 Windows HTTP/TestClient 挂起仍未解决。当前 main 有两个本地 ahead commits；共享工作树另含手写规则身份同步的未提交工作和 `.pi/`、`.scratch/`，均保留，本轮没有暂存或提交。
退出条件逐项结论：简介标签、profile 字段校验/项目隔离/CAS、API、Markdown 往返与清理、world_rule 专属页面组成已实施；前端专项验证、类型检查和生产构建通过。整套前端回归和一个 Windows HTTP/TestClient 回归未通过或未能完成，因此只记实现与定向验收完成，不宣称整个仓库回归验收通过。
提交或未提交状态：所有本轮改动均未暂存、提交或推送；与共享工作树既有改动共同留在 `main`。
下一步：独立处理上述全量前端失败和 Windows HTTP/TestClient 挂起；其余世界规则 profile 实施步骤完成。

### DEV-20261003-022 — 门 2 裁定（保留跨保存剪切恢复）与可恢复删除设计

日期 / 实施者：2026-10-03 / DeepSeek Harness agent
依据 / 决策 ID：作者 2026-10-03 直接裁定「**保留跨保存"剪下再粘回"的恢复能力**」，关闭 `DEV-20261003-016`/`-017`/`-018`/`-020` 一直登记的"门 2 待定"；执行口径见修订 Plan A §0.1 与 §3 Task 4 Step 1。
改动范围与原因：**未动一行运行时代码**（可恢复删除的实现与验收完成前不得物理清场）。① 稳定身份设计按已裁定口径改写承诺：§2 目标 2（删除必须可恢复）、§3 决策表「删除语义」行（待定 → 已裁定并列出十一项验收面）、§4.2（标题与执行口径三条）、§6 测试计划第 3 条、§7 落地顺序（插入"可恢复删除是先行件"一步）。② 修订 Plan A §0.1 第二行标注为**已选**，勾掉"实施前向作者确认"与"若尚未裁定"两项并写明证据，§3 Task 4 Step 1 标注"§0.1 已裁定、实现验收未完成"。③ 新增独立设计 `docs/superpowers/specs/2026-10-03-recoverable-entry-deletion-design.md`：按 §0.1 的十一项（tombstone、原 ID、附件、关系/事实、认知/披露、档案、世界归属、故事线成员、备份/项目删除、恢复冲突、保留期限）逐项给出落点与判据，并显式写出**只改反向同步清场这一条删除路径**的边界（作者显式删除 / AI 提案落地 / `#restore_commit` / 项目删除一律不变）。
实测依据（只读勘察 + 临时库实测）：`backend/story_state.py#_open_connection` 每个连接都 `PRAGMA foreign_keys = ON`；删一行 `entities` 会**级联**清掉 `facts`/`relationships`/`story_cognitions`(knower)/`story_entity_profiles`/`story_visibility_grants`(entity_id)/`story_world_rule_profiles` 六张子表；非外键的显式清理在 `backend/story_entity_reference_repository.py#delete_record_references`（4 张表，含 `story_assets` 立绘**行**；磁盘像素文件不删）；世界规则删除由 `backend/story_world_rule_ownership.py#entity_deleted` 顺手删世界归属，而世界仍绑定规则时 `#assert_entity_delete_allowed` 抛 `world_has_rules` 的保护**不因可恢复而放宽**。`list_entities(status=None)` 是全仓通用写法（11 处，含 `backend/context_builder.py` 第 200/565 行两处模型输入）⇒ **不能**用 `status` 软删（会把已删记录送进模型输入与检索）；又因为所有 `create_*` 都自铸新 id，复活必须是**显式按原 id INSERT**，仓库里已有的同形先例是 `backend/story_commit_repository.py#restore_commit`；从属行必须在记录之后重建（`backend/story_state.py#_resolve_scope_reference` 会校验目标记录存在）。
验证命令 / 环境 / 结果 / 证据：RED（先写判据、未实现）`.venv\Scripts\python.exe -m pytest -q tests/test_story_entry_recovery.py` → **2 failed**，两条都是行为红：① 带 marker 的块剪下保存时 `deleted["entities"] == 1`（**物理删除**，粘回拿不回原 ID）；② 手写条目剪下后仍是活表里的幽灵（`ids_by_name` 里还有「甲」）。`scripts/docs_anchor_check.py` 对三份改动文档 → **exit 0（30 锚点全部 OK、无从判断 0）**。**顺带量到一处既有红**：`.venv\Scripts\python.exe -m pytest -q tests/test_story_navigation.py::test_every_project_scoped_table_is_backed_up_or_registers_a_reason tests/test_story_navigation.py::test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory` → **2 failed**，未登记集合 `['project_relation_types', 'story_entity_profiles', 'story_world_rule_owners', 'story_world_rule_profiles']`；其中前三张是 HEAD 上就有的表 ⇒ **`DEV-20261003-021` 把这两条失败全部归因给"并行会话新增 `story_world_rule_profiles`"是不完整的**，本条予以更正：这两条备份守卫在本轮改动之前就是红的。
未做 / 风险 / 阻塞：可恢复删除的**实现与验收未完成**，故 Plan A Task 4 Step 2-4 未勾、`remove_stale_record`/`delete_entity` 的调用点保持现状；判据替换（按"本轮是否被认领"）与动作替换（落 tombstone）必须**同一次提交**完成，不允许出现"按认领判 + 仍然物理删"的中间态。快照矩阵的反腐烂守卫（用"每个项目作用域表都有一行"的夹具**量出**删除时少行的表集合）尚未落地，是矩阵腐化的唯一风险点。既有红的两条备份守卫**不在本任务范围**：本任务只登记自己的新表，不替并行会话改他们的三张表。
退出条件逐项结论：门 2 已裁定并落到三处文档（设计 spec 承诺、Plan A 执行口径、独立设计）；实现与验收未完成，A 的完整交付与 Plan B 均不因此条而完成。
提交或未提交状态：随 `1e937d4` 提交（`docs/DEVELOPMENT.md` 在本条之前**没有**其它会话的未提交改动：`DEV-20261003-019` 已随 `d874138` 入库。提交前仍按行级分离流程核对过，实际是"HEAD + 本条块"的无损拼装，未带上任何非本条内容）。
下一步：新增 `story_entry_tombstones` 表与 `backend/story_entry_tombstones.py`（`tombstone_record` / `revive_tombstoned_entries` / `revive_tombstone` / `purge_expired_tombstones` / `list_tombstones`）→ 让 `tests/test_story_entry_recovery.py` 由红转绿 → 快照矩阵守卫 → 保留期限与六条恢复冲突。

### DEV-20261003-023 — A·Task 4：清场改成可恢复删除（tombstone）＋ B·Task 3 后半接线

日期 / 实施者：2026-10-03 / DeepSeek Harness agent（B·Task 3 的协调器由另一个 agent 上下文实现，本会话复核并提交）
依据 / 决策 ID：作者 2026-10-03 裁定「保留跨保存剪下再粘回的恢复能力」（`DEV-20261003-022`）；设计 `docs/superpowers/specs/2026-10-03-recoverable-entry-deletion-design.md`；修订 Plan A §0.1 与 §3 Task 4、修订 Plan B §3 Task 3。
改动范围与原因：① **A·Task 4**：新增 `backend/story_entry_tombstones.py`（一个事务里「整行快照 → 落 tombstone → 走既有删除路径」；粘回按原 ID 写回、父先子后；保留期限默认 30 天、只在写路径有界清理；显式删除优先 C6）。清场判据从「位置键还在文档里」换成「本轮没有被认领」（`decision.stale`），**动作同时**换成 tombstone（两者必须同一次改，否则就是"按认领判 + 仍然物理删"）；复活只在写路径，marker 优先、其次唯一自然键（恰好一条才认）；未知 marker 写出「原关联无法自动恢复」并交作者裁决；无 marker 的粘回过了期限认不出旧身份 ⇒ 诚实落成新建。报告新增 `tombstoned`/`revived` 两桶，`deleted`/`skipped`/`errors` 语义不动（清场三门读的正是它们）。`backend/story_thread_repository.py#detach_entity` 成为成员摘除的唯一实现（两条删除路径共用），且必须发生在删实体**之前**（`update_thread` 会校验成员存在 —— 这个次序错误是被 `test_removing_an_entity_from_a_rule_document_...` 当场抓住的）。`story_entry_tombstones` 登记进备份对账清单。② **B·Task 3 后半**：`backend/story_save_receipts.py` 串起七块纯逻辑（`coordinate_saved_rule_document` / `read_rule_save_receipt`，§1.3 规则 1–7）；`backend/document_store.py` 新增 `begin_rule_receipt` / `update_operation_state`（条件终态 CAS，unknown 需显式放行）/ `recover_operation_state`，既有 `finish_operation` 一字未动；`tests/test_story_marker_promotion_api.py` **零删除**地加了 15 条（真实首次保存三条断言、CAS/写失败/自检/超预算、五类故障窗口）。
实测依据（本轮新量到的两处）：① `backend/story_entry_tombstones.py` 一开始按 `SELECT * FROM story_world_rule_profiles` 快照，而那张表只在**并行会话未入库**的 schema 里 —— 干净 HEAD 上 `OperationalError: no such table`，11 条判据红。改成「只读这个库真的有的表」（`#_existing_tables` + `#_maybe_rows`，表不存在就跳过）后归零；② 快照原先用 repository 解码过的记录映射，**列名对不上**（`aliases` vs `aliases_json`），改成 `#_raw_row` 按表整行读回来。
验证命令 / 环境 / 结果 / 证据：**干净 HEAD 导出 + 本任务改动**（`git archive HEAD` → 覆盖本任务 10 个文件，并行会话 WIP 不存在）→ `.venv\Scripts\python.exe -m pytest -q`（14 个文件）→ **162 passed**。工作树（含并行会话在途改动）同套件 → **153 passed**。定点突变 3 处**全部咬住**（快照置空 ⇒ 2 failed；粘回只认 marker ⇒ 1 failed/1 passed；清场候选交空 ⇒ 2 failed），第一版突变脚本因为子进程 `PATH` 为空把"环境崩"当成了"测试红"，已改成继承环境并对 `WinError`/`ModuleNotFoundError` 直接判无效。GOLDEN 重采：逐项复核后**唯一差异**是 16 处新增的 `tombstoned` 字段（脚本在写盘前断言"删掉这些字段后与旧 GOLDEN 逐字相等"，不等就中止）。`scripts/docs_anchor_check.py` 对三份改动文档 → exit 0（30 锚点全部 OK、无从判断 0）。
未做 / 风险 / 阻塞：① 清场判据只把**实体/世界**换成 `decision.stale`；关系/事实/故事线沿用既有的**签名判据**（它们本来就不是位置键判据），只换了动作 —— 这是对计划字面的一处偏离，按 §4.2 的立意（位置键幽灵）给出理由，留在 DEV 里供复核。② `story_world_rule_profiles` 在矩阵里属「尚未入库的表」，表不存在时快照跳过并已登记理由；那张 schema 入库后该登记自然多余。③ 两条备份守卫**在本轮之前就是红的**（`project_relation_types` / `story_entity_profiles` / `story_world_rule_owners` 三张 HEAD 上就有的表没登记），不在本任务范围，未替并行会话改。④ B·Task 3 的"两个同父操作真并发"只做到串行等价证明；父→receipt 的 args hash 绑定落在 receipt 行上而非扩父 journal schema。⑤ `test_document_workspace.py` 的两条 symlink 用例是本机 `os.symlink` 权限阻塞（`WinError 1314`），与改动无关。
退出条件逐项结论：Plan A Task 4 的 Step 2（清场 RED）/Step 4（后置门与判据-动作替换）/Step 5（运行）/Step 6（本记录）已满足，Step 3（读入口文件副作用边界）此前已由 `f08ee3b` 满足；**可恢复删除的设计与实现验收完成**，清场不再物理删除。Plan B Task 3 的协调器、receipt journal 与五类故障窗口完成；Task 4（HTTP transport）与 Task 5（前端接线）未开始，故 Plan B 整体未完成。
提交或未提交状态：已提交 `a79adf9`（A·Task 4）与 `e35d4c4`（B·Task 3 后半）。两个共享文件（`backend/story_record_markdown.py`、`backend/story_schema.py`）经 **hunk 级分离**提交：只把本任务的 hunk 用 `git apply --cached` 放进 index（schema 那两处与对方相邻，改成「HEAD + 我的插入」再 diff 构造），提交前用**干净 HEAD 导出**验证了提交态本身；并行会话的 WIP 在提交后原样留在工作树（`git status` 仍是 ` M`）。
下一步：Plan B Task 4（HTTP transport：editor/information 两模式回执、GET 白名单与 phase、绑定不符同形 404、旧 operation 明确 `legacy_receipt_unavailable`）→ Plan B Task 5（前端 service/store/编辑器接线，纯逻辑 `markerInsertions.ts` 已就绪）。注意 `save_result` 里必须带 `applied_entries` 与 `story_rule_receipt_version`，否则"第二次带完整正文保存"会因 marker 命中而拿不到 binding。

### DEV-20261003-024 — B·Task 4 第一切片：编辑器保存回执与只读 GET transport

日期 / 实施者：2026-10-03 / DeepSeek Harness agent（切片由独立 agent 上下文实现，本会话独立复核后提交；父会话另跑过回归与突变复核）
依据 / 决策 ID：修订 Plan B §1.2/§1.3/§3 Task 4 Step 1–3；`DEV-20261003-023`（B·Task 3 后半已把协调器与回执 journal 落下）。
改动范围与原因：把回执接进**编辑器**写路径并补读取入口（`/api/notes` 的 information 路径属下一切片，本次未动）。① `backend/http/routers/documents.py`：保存**之前**用 `story_rule_receipt_id(project, document, operation)` 算好稳定回执 ID，随 `service.save(..., operation_result_extra={story_rule_receipt_version: 1, story_rule_receipt_id: …})` 写进**那次保存自己的 operation result**；保存与既有反向同步之后调 `coordinate_saved_rule_document(..., response_mode="editor")`，响应放 `project_public_receipt(...)` 作 `story_receipt`；回执/补写失败只记日志，不拖垮作者那次保存。② 新增只读 `GET /documents/{document_id}/story-sync-receipts/{author_operation_id}`：返回白名单回执与 `project_id`；未命中与旧协议都是**同形 404**（code 分别 `not_found` / `legacy_receipt_unavailable`）；不跑同步、不补写、不写盘。③ `tests/test_story_receipt_transport.py`（新增 4 条）与 `tests/test_http_documents_router.py` 冻结路由表 +1。④ `tests/test_document_workspace.py`：只替换**一条编码了 Task 4 之前行为**的断言（"盘上哈希 == 保存的 content_fingerprint"），改成 `promotion.documents[人物.md].content_fingerprint` 等于补写后盘上字节、`.source_fingerprint` 等于作者保存的那一版、且盘上真有 marker；同文件其它用例未动。
实测依据（这条是本切片最要紧的一处正确性）：协议声明必须落在**保存自己的** `operation_result_extra` 里，因为 `read_rule_save_receipt` 的 `_has_receipt_protocol` 读的就是它。实现方把这条声明从 `operation_result_extra` 挪到保存之后的 `response.update(...)` 做了一次突变 ⇒ **3 failed / 1 passed**，其中一条正是 `assert 'legacy_receipt_unavailable' == 'not_found'`：新协议的保存会被误判成旧协议。这条坑是本会话在简报阶段就预测并改正过的（初版简报写错在响应里塞）。
验证命令 / 环境 / 结果 / 证据：RED（实现前）`.venv\Scripts\python.exe -m pytest -q tests/test_story_receipt_transport.py` → **4 failed**，逐字是 `KeyError: 'story_receipt'`（另外缺失路由回 FastAPI 的字符串 detail、`AttributeError: … coordinate_saved_rule_document`）。GREEN 同命令 → **4 passed**；`+ tests/test_http_documents_router.py` → **5 passed**。父会话独立复核：同两条命令 **5 passed**；回归切片 `tests/test_document_workspace.py tests/test_story_knowledge.py` → **2 failed / 139 passed**，两条均为已知 Windows symlink 环境红（`WinError 1314`），与本次无关。突变（见上）复核后已还原并复跑绿。
未做 / 风险 / 阻塞：① **`/api/notes` 的 information 路径未接**（`backend/http/routers/workspace.py` 两处调用点仍是原行为）——属 Task 4 的下一切片，尚未完成，故 Task 4 不标完成。② 一处对计划字面的偏离已写进提交信息：计划 §1.3 说 GET 返回"白名单回执与 phase"，本实现**不返回 phase**（`phase` 不在已提交的 `PUBLIC_RECEIPT_KEYS` 里，加它要动 `backend/story_save_receipts.py`，超出切片边界），由前端从回执状态派生；若作者要服务端给 phase，另开一条。③ `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 仍因并行会话未入库的文件而红，与本条无关。④ Plan B Task 5（前端接线）在另一 agent 上下文进行中，本会话已独立量到 `npm --prefix frontend run typecheck` exit 0、聚焦 vitest 144 passed、`src/shell/useAutosave.test.tsx` 由 4 红收成 **15 passed**；**未提交**，不在此条账内。
退出条件逐项结论：Task 4 的 Step 1（editor 回执指纹/行号/父子 ID）、Step 2（同形 404 与只读）、Step 3 的 editor 一半（薄接线、异常分类不越界、保存不被回执失败拖垮）满足；Step 3 的 notes 一半与 Step 4/5 未完成，Task 4 整体**未完成**。
提交或未提交状态：已提交 `2f268f7`（4 个文件，+392/−3；均为本任务文件，未触碰并行会话在途文件）。
下一步：`/api/notes` information 路径（两处调用点，`response_mode="information"`，计划须按插件后实际落盘正文生成）+ Plan B Task 5 收口（DocumentDock 共用保存执行器、StorySyncNotice 与浏览器门）。

### DEV-20261003-025 — B·Task 4 第二切片（notes/information）与 B·Task 5（前端接线）收口

日期 / 实施者：2026-10-03 / DeepSeek Harness agent（两个切片各由独立 agent 上下文实现，本会话独立复核、裁决并提交）
依据 / 决策 ID：修订 Plan B §1.2/§1.3/§1.4 与 §3 Task 4 Step 3、Task 5 Step 1–6；承 `DEV-20261003-023`（回执协调器）与 `DEV-20261003-024`（编辑器切片）。
改动范围与原因：① **notes 路径**（`b8575b2`）：`backend/http/routers/workspace.py` 两处调用点按 `response_mode="information"` 接回执（声明写进那次保存自己的 `operation_result_extra`，失败只记日志），并按**插件后实际落盘**正文算计划；`backend/story_save_receipts.py#_parent_operation_problem` 做了一处**经授权的收窄**——`/api/notes` 走 `save_path`，journal 里 `document_id` 合法地为 NULL，原判据会把新协议的 note 保存判成 `source_mismatch` 使计划根本算不出来（实测返回的 `source_fingerprint` 是空串）。收窄后：project 一致、path 在父行记了就必须一致、args_hash 不变、`document_id` 只在父行非 NULL 时要求相等；反向判据另加（记了但不同 ⇒ 仍拒；NULL 但 path 不同 ⇒ 仍拒）。未动 `document_service.py#save_path`。② **前端接线**（`fdfe0bf`，19 文件 +2950/−70）：新增 `storySyncReceipt.ts`（snake_case→camelCase 的**唯一**映射点，含相位推导）、`state/storySync.ts`（按 project+document 的有界通知）、`features/story/StorySyncNotice.tsx`（只有"打开文稿"与只读重查）；`markerInsertions.ts` **223 行纯新增**（既有 20 条判据与函数一字未改）提供 ChangeSet 构建/可证明合并/结算判定；`services/documents.ts` 的 `SaveResult.ok` 保留 `authorFingerprint`/`storySync`/`receiptPhase`，`fingerprint` 只由本文档自己的 promotion 抬高，新增只读 `fetchStoryReceipt`；`state/documents.ts` 草稿增 `revision`（缓冲区代际）/`localChanges`/`sentSnapshot` 与**一次 set** 的 `applySyncSettlement`；`shell/useAutosave.ts` promotion **先于**保存状态机结算、receipt hold 冻结排队写入、`manualSave` 每文稿一个 in-flight；`shell/DocumentDock.tsx` 保存按钮与 Ctrl+S 都走 `manualSave`（删掉直接 `markSaved` 最新草稿那条路）并挂载通知；`components/editor/MarkdownEditor.tsx` 上报真实 `update.changes`、程序化整篇替换标 `externalDocumentReplacement`、promotion 以 `addToHistory:false` 施加、`editRequest` effect 排在 value effect 之前。
验证命令 / 环境 / 结果 / 证据：notes 切片 RED 是行为红（`KeyError: 'story_receipt'`；另两条 `AttributeError: … workspace.py has no attribute 'coordinate_saved_rule_document'`）→ GREEN `-q tests/test_story_receipt_transport.py` → **9 passed**。前端：父会话自己跑 `npm --prefix frontend run typecheck` → **exit 0**、聚焦 7 文件 → **177 passed（177）**；实现方另跑 build → exit 0（1824 modules）、前端全量 → **9 failed / 971 passed**，失败项与 handoff 基线**同名同数**（`token-guard` 1、`App.test.tsx` 1、`StoryPanel.test.tsx` 7），无新增失败。父会话回归跑 `-q tests/test_story_receipt_transport.py tests/test_document_workspace.py` → **2 failed / 134 passed**，两条均为已知 `WinError 1314` symlink 环境红。突变：前端六处全部杀掉具体判据并已还原（去重键 / 用已改动文本重算 offset（杀 7 条）/ 去掉目标行守卫 / 把最新草稿当 baseContent / 把一次 set 拆成两次 / `outcomeOf` 塌回两字段）；后端那处声明位置的突变见 `DEV-20261003-024`。
父会话在复核中抓到并已修掉的真问题（都记录在案）：① **notes 路径两条既有判据被打红**——`transformed_content` 只在插件分支内绑定，replay 分支 `UnboundLocalError` ⇒ note 路由重试回 500（一个成因、三个症状，含只在合并跑里出现的 `test_timestamped_append_replay_…`）；② 前端 `DocumentDraft.revision` 由可选变必填后，`useDraftRecovery`/`Composer`/`MarkdownEditor` 三处夹具逐个暴露，已要求"先判形状真伪再一次性改齐"，实现方选了保留强类型并说明 `revision` 是**缓冲区代际**（不存在"没有代际的草稿"）；③ typecheck 两度回红（缺 `editRequest` 必填 prop、缺 `Transaction` 导入）都已回到 exit 0。另有一处**经父会话裁决的既有断言更新**：`source_mismatch` 回执的 `source_fingerprint` 从空串改为**那次保存真正落盘那一版**的指纹（空串是"还没走到计划就整份退掉"的旧行为化石），并且替换成更强的形式（同时断言它不等于调用方传入的 body 指纹），`information` 那半边的判据未动——详见 `b8575b2` 的提交信息。
未做 / 风险 / 阻塞（**均不属本目标枚举范围，但真实存在**）：① **浏览器门未过**：`frontend/browser-tests/marker-promotion.spec.ts` 不存在（属计划 Task 7 交付物），且 `frontend/browser-tests/pythonCommand.ts#backendPython` 默认 POSIX 路径 `.venv/bin/python`，需 `STORYIDE_PYTHON` 覆盖；带该覆盖时既有 `editor-syntax`/`autosave` 两条 spec 在真浏览器 **7 passed**（临时 vault，未触碰 `data/.storyide`），**没有**声称 marker-promotion 通过。② `receiptPhase` 是客户端推导（线上 GET 无 `phase` 字段，见 `DEV-20261003-024` 的偏离记录）。③ `clearSyncHold` 已实现但**没有 UI 调用**（属计划 Task 6 的"比较/恢复入口"），被 hold 的文稿在补上入口前不可写。④ 回执丢失后的 `reconcile` 尚未先读 `fetchStoryReceipt` 再结算（属计划 Task 6 Step 2；服务函数已实现且有测试）。⑤ 前端实现方自述 Step 4 的 RED 偏弱（那段实现与 Step 2 一起写完），补偿是两处突变证明去重与目标行守卫有咬合力。⑥ 实现方自己的探针脚本 `debug_receipt.py`（仓库根目录、未跟踪）在提交时**未**被暂存，提交只含 3 个授权文件；该脚本应删除（证据已转写进本条与提交信息）。
退出条件逐项结论：Plan B Task 4 的 Step 1–5（编辑器与 notes 两条路径、只读 GET、白名单与 404 形状分离、失败只影响 promotion、聚焦 GREEN）满足；Task 5 的 Step 1–6 满足（service/store/编辑器/通知接线与 typecheck、聚焦 vitest 全绿），**但**浏览器门与 hold 解冻 UI 两项如实记为未闭合，故不宣称"前端整体验收通过"。本目标枚举的 Plan A 全部 + Plan B Task 1/3/4/5 至此**已实施并入库**。
提交或未提交状态：已提交 `b8575b2`（notes 切片）与 `fdfe0bf`（前端 Task 5）；本条记录随后的文档提交入库。并行会话的 world_rule_profile 在途工作仍未被我触碰（提交均按文件精确暂存）。
下一步：计划 Task 6（hold 的比较/恢复入口、`reconcile` 先读回执）与 Task 7（真浏览器 `marker-promotion` spec + 后端 promotion 夹具），以及把 `save_path` 的 journal 记上文档身份这层更深的修正单独立项。

### DEV-20261004-026 — 过期 tombstone 不得在写路径复活

日期 / 实施者：2026-10-04 / Codex
依据 / 决策 ID：作者要求修复复核中发现的保留期绕过；沿用 `DEV-20261003-023` 可恢复删除与 30 天 tombstone 保留期约定。
改动范围与原因：根因是 `sync_story_rule_documents` 先按当前 Markdown marker/自然键复活 tombstone、之后才清理过期项，导致首个过期后写入仍可复活旧 ID。现在先 `purge_expired_tombstones`，再恢复仍在保留期内且被本轮认领的记录；恢复依旧早于后续身份分配。更新生命周期判据，不再在粘回前手动调用 purge，使无 marker 粘回必须创建新记录、旧 marker 粘回必须报告无法恢复且不得创建。未改 tombstone 期限、恢复数据范围或其他删除路径。
验证命令 / 环境 / 结果 / 证据：RED：`.venv\Scripts\python.exe -m pytest -q tests/test_story_tombstone_lifecycle.py -k "pasting_back_after_the_retention_window or pasting_back_an_unknown_marker" --basetemp .scratch\tombstone-expiry-red-20261004-01` → **2 failed**，分别实测旧 ID 被复活和过期 marker 重新创建记录。首次省略 `--basetemp` 的尝试因 Windows 沙箱拒绝系统临时目录创建而在 fixture setup 报 `OSError`，未执行判据；改用仓库内全新临时目录后 RED 有效。GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_story_tombstone_lifecycle.py tests/test_story_entry_recovery.py tests/test_story_rule_identity_sync.py --basetemp .scratch\tombstone-expiry-green-20261004-01` → **15 passed**。`git diff --check -- backend/story_record_markdown.py tests/test_story_tombstone_lifecycle.py` → exit 0（仅 Git 的 LF/CRLF 提示）。
未做 / 风险 / 阻塞：未跑全量 suite、`tests/test_story_api.py` 或浏览器门；本次只针对写路径保留期顺序做聚焦回归。工作树中并行 world-rule-profile WIP 仍未提交，本修复只改共享 `backend/story_record_markdown.py` 的 sync 顺序 hunk；未创建提交。
退出条件逐项结论：过期 tombstone 在恢复尝试前被清理；无 marker 与旧 marker 两种生产写路径回归均通过；未改变保留期内恢复判据。此缺陷修复及所列聚焦验收完成，不代表全仓回归通过。
提交或未提交状态：修复与测试、本文记录均未提交；并行工作树变更保持原样。
下一步：如需交付 Git 提交，按文件与 hunk 精确暂存，避免带入并行 world-rule-profile WIP。

### DEV-20261004-028 — 剩余故事资料类型：世界档案

日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-type-profiles-design.md`、`docs/superpowers/plans/2026-10-04-story-material-type-profiles.md` Task 2；承接 `DEV-20261004-027`。

改动范围与原因：实现 `world` 专属 profile（时代背景、地理格局、文明与社会），采用独立 `story_world_profiles` 表、rules/repository/Markdown mapper/sync 和 `/world-profile` 路由。`世界资料.md` 由独立 `world_profiles` 模块解析；现有 `世界.md` 与 world_rule profile/归属路径继续独立。前端增加 `storyWorldProfile` client、通用无领域字段的 profile transport/draft/form、world 专属 fields/wrapper，并只在详情组合处按 `kind=world` 挂载。检查后发现新 profile 表会随 entity 删除而级联移除，因此同时把它加入 tombstone 全行快照与恢复顺序，保证旧 Markdown 未包含 profile 字段时仍恢复原数据。Markdown 受管字段更新后，作者未知字段/手写备注保留。

验证命令 / 环境 / 结果 / 证据：后端 RED 曾由缺少 profile API/mapper 触发；新增 tombstone 测试在实现前 RED：`.venv\Scripts\python.exe -m pytest -q tests/test_story_tombstone_lifecycle.py -k "pasting_back_a_world_restores_its_world_profile" --basetemp .scratch\world-profile-tombstone-red2-20261004` → **1 failed**，复活后 profile 为空。GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_story_world_profile.py tests/test_story_world_profile_api.py tests/test_story_world_profile_markdown.py tests/test_story_rule_identity_sync.py tests/test_story_rule_read_boundary.py tests/test_story_world_rule_profile.py tests/test_story_world_rule_profile_api.py tests/test_story_world_rule_profile_markdown.py tests/test_story_tombstone_lifecycle.py --basetemp .scratch\story-profiles-regression-green-20261004` → **34 passed**；`npm --prefix frontend test -- src/services/storyWorldProfile.test.ts src/features/story/world-profile/WorldProfileEditor.test.tsx --run` → **5 passed**；`npm --prefix frontend test -- src/features/story/StoryPanel.test.tsx --run -t "mounts the dedicated world profile"` → **1 passed**；`npm --prefix frontend run typecheck` → exit 0；`git diff --check` → exit 0（Git 仅提示部分已修改文件将进行 LF/CRLF 转换）。此前整份 `StoryPanel.test.tsx` 运行结果 **65 passed / 7 failed / 8 unhandled errors**；新世界档案测试通过，但完整文件的其他失败没有独立基线，保留为未核对失败，不宣称该文件全绿。

未做 / 风险 / 阻塞：未跑 production build、全量 Python/Vitest suite 或浏览器门；未写真实 vault；没有证明整份 StoryPanel 测试失败属于基线。其余五种 profile 与展示策略还未开始。

退出条件逐项结论：世界字段校验、project 隔离、CAS、schema 幂等/级联、独立 Markdown 往返与原文保护、tombstone 复活、API transport、前端加载/保存/未知结果核对及 kind 挂载的聚焦判据通过；Task 2 完成。整个 13 kind 目标尚未完成。

提交或未提交状态：代码与文档留在 `main` 工作树；未暂存、提交或推送；原有未提交更改保持在工作树。

下一步：按计划 Task 3 实施 organization profile；沿用共用 transport/form 原语，领域字段、rules/repository/Markdown sync/client/wrapper 继续分别归属各领域目录。

### DEV-20261004-029 — 剩余故事资料类型：组织档案

日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-type-profiles-design.md`、`docs/superpowers/plans/2026-10-04-story-material-type-profiles.md` Task 3；承接 `DEV-20261004-028`。领域结构遵循作者要求：各模块职责分开，通用模块只提供传输和表单机制。

改动范围与原因：新增 organization 专属 `purpose`、`structure`、`operations` 字段，以及独立 rules/repository/Markdown mapper/sync、project-scoped `story_organization_profiles` 表、StoryState 委托与 `/organization-profile` GET/PATCH route。成员、总部、隶属仍由关系记录表达，profile 校验拒绝将这些 ID 列表写成第二份关系数据；entity `summary` 继续作为独立简介。档案 Markdown 仍归 `人物.md`/`entities` 文档，但由 organization mapper 提供字段识别；共用块替换器只接受字段识别回调，以保留未知作者字段。profile 更新和实体改名均保留手写备注。前端新增组织 service、领域字段定义与独立 editor，复用无领域字段的 profile form；`EntityDetailPanel` 仅按 kind 挂载。profile 表已加入实体 tombstone 快照/恢复次序。

验证命令 / 环境 / 结果 / 证据：后端测试 RED：新增组织测试在 mapper 尚未实现时因 `ModuleNotFoundError` 停止收集；补充 tombstone 生命周期测试后，移除本次 tombstone 快照条目并运行 `.venv\Scripts\python.exe -m pytest -q tests/test_story_tombstone_lifecycle.py -k "organization_restores_profile" --basetemp .scratch\story-organization-tombstone-red-20261004 --tb=short` → **1 failed**，复活实体的组织档案为空。前端 RED：新 service/editor 测试因缺失 `storyOrganizationProfile` 模块而失败。GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_story_organization_profile.py tests/test_story_organization_profile_api.py tests/test_story_organization_profile_markdown.py tests/test_story_tombstone_lifecycle.py tests/test_story_rule_identity_sync.py tests/test_story_rule_read_boundary.py tests/test_story_world_profile.py tests/test_story_world_profile_api.py tests/test_story_world_profile_markdown.py --basetemp .scratch\story-organization-profile-final-green-20261004 --tb=short` → **33 passed**；`npm --prefix frontend test -- src/services/storyOrganizationProfile.test.ts src/features/story/organization-profile/OrganizationProfileEditor.test.tsx --run` → **3 passed**；`npm --prefix frontend test -- src/features/story/StoryPanel.test.tsx --run -t "mounts the organization profile"` → **1 passed**；`npm --prefix frontend run typecheck` → exit 0。

未做 / 风险 / 阻塞：未运行 production build、全量 Python/Vitest suite、完整 StoryPanel 文件、浏览器门或真实 vault；HTTP route 使用仓库惯例的直接路由协程测试，未用 TestClient（本仓库 Windows Proactor `socketpair()` 曾有挂起记录）。此前 StoryPanel 全文件的 7 项断言失败和 8 个未处理 mock 错误仍未归因。

退出条件逐项结论：字段校验、项目隔离、revision CAS、清空 profile 删除行、schema 重开与级联删除、Markdown 往返/未知字段保留、组织实体改名保留档案、API project scope、tombstone 原 ID/profile 恢复，以及前端加载/保存/kind 挂载的聚焦判据均通过。Task 3 实现完成；剩余 profile 和 13 kind 的全目标未完成。

提交或未提交状态：修改留在 `main` 共享工作树，未暂存、提交或推送；其他既有工作树改动保持。

下一步：实施计划 Task 4 势力档案；保持组织字段和写入逻辑在 organization 专属模块。

### DEV-20261004-030 — 剩余故事资料类型：势力档案

日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-type-profiles-design.md`、`docs/superpowers/plans/2026-10-04-story-material-type-profiles.md` Task 4；承接 `DEV-20261004-029`。组织和势力遵循独立领域 owner，不混写各自职责。

改动范围与原因：新增 faction 专属 `stance`、`goals`、`influence`、`methods`，以及独立 rules/repository/Markdown mapper/sync、project-scoped `story_faction_profiles` 表、StoryState 委托与 `/faction-profile` GET/PATCH route。没有组织的 `structure` 字段；成员、盟友、对手仍由关系记录维护。faction profile 与 organization 一样落在 `人物.md`/`entities`，但字段解析、格式化、受管字段识别均由 faction owner 提供；共用块替换器只接收识别回调，未知作者文本保留。前端新增势力 service、独立字段目录和 editor；详情组合器按 kind 接线。新 profile 表进入实体 tombstone 快照和恢复顺序。

验证命令 / 环境 / 结果 / 证据：RED：`.venv\Scripts\python.exe -m pytest -q tests/test_story_faction_profile.py tests/test_story_faction_profile_api.py tests/test_story_faction_profile_markdown.py --basetemp .scratch\story-faction-profile-red-20261004 --tb=short` → 测试因缺少 `story_faction_profile_markdown` 模块而无法收集；前端 service/editor 用例因缺少 `storyFactionProfile` 模块而失败。GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_story_faction_profile.py tests/test_story_faction_profile_api.py tests/test_story_faction_profile_markdown.py tests/test_story_tombstone_lifecycle.py tests/test_story_rule_identity_sync.py tests/test_story_rule_read_boundary.py --basetemp .scratch\story-faction-profile-green-20261004 --tb=short` → **24 passed**；`npm --prefix frontend test -- src/services/storyFactionProfile.test.ts src/features/story/faction-profile/FactionProfileEditor.test.tsx --run` → **3 passed**；`npm --prefix frontend test -- src/features/story/StoryPanel.test.tsx --run -t "mounts the faction profile"` → **1 passed**；`npm --prefix frontend run typecheck` → exit 0。

未做 / 风险 / 阻塞：未运行 production build、全量 Python/Vitest suite、完整 StoryPanel 文件、浏览器门或真实 vault；HTTP route 用直接路由协程测试，未用 TestClient。此前 StoryPanel 全文件的 7 项断言失败和 8 个未处理 mock 错误仍未归因。

退出条件逐项结论：字段校验、项目隔离、CAS、清空档案删除行、错误 kind 与跨领域字段拒绝、Markdown 往返/未知字段保留、实体删除后的 profile 恢复、API project scope，以及前端 kind 独立挂载的聚焦判据通过。Task 4 实现完成；13 kind 全目标尚未完成。

提交或未提交状态：修改留在 `main` 共享工作树，未暂存、提交或推送；其他既有工作树改动保持。

下一步：实施计划 Task 5 地点档案；允许 place/location 旧 kind 共享 place profile，但不改实体 ID/kind，也不增加世界归属树或第二份地点关系。

### DEV-20261004-031 — 剩余故事资料类型：地点档案与 location 兼容

日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-type-profiles-design.md`、`docs/superpowers/plans/2026-10-04-story-material-type-profiles.md` Task 5；承接 `DEV-20261004-030`。遵循资料领域模块分离约束。

改动范围与原因：新增地点专属字段 `place_type`、`environment`、`notable_features`、`access_limits`，以及独立 rules/repository/Markdown mapper/sync、项目隔离 `story_place_profiles` 表、Store 委托、`/place-profile` GET/PATCH endpoint、前端 service/字段定义/editor。`place` 与旧 `location` 复用档案逻辑，但原 kind、entity ID、已有关系和 `世界.md` 文档来源不变；新旧 kind 分别输出可往返的“地点”和“位置”类型标签。世界规则解析器只委托地点字段识别和解析，世界规则归属仍由既有 `world_rule` 模块维护；不新增世界绑定表或地点树。地点档案表纳入实体 tombstone 全行快照及恢复顺序，未包含地点字段的旧 Markdown 粘回后仍恢复原 profile。地点编辑备注通过嵌套字段保留。

验证命令 / 环境 / 结果 / 证据：RED：后端 Markdown 测试在实现前因 `ModuleNotFoundError: backend.story_place_profile_markdown` 停止收集；前端 service/editor/StoryPanel 测试在实现前因 `storyPlaceProfile` 模块不存在而失败。GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_story_place_profile.py tests/test_story_place_profile_api.py tests/test_story_place_profile_markdown.py tests/test_story_tombstone_lifecycle.py tests/test_story_rule_identity_sync.py tests/test_story_rule_read_boundary.py tests/test_story_world_rule_profile.py tests/test_story_world_rule_profile_api.py tests/test_story_world_rule_profile_markdown.py tests/test_story_world_profile.py tests/test_story_world_profile_api.py tests/test_story_world_profile_markdown.py tests/test_story_organization_profile.py tests/test_story_organization_profile_api.py tests/test_story_organization_profile_markdown.py tests/test_story_faction_profile.py tests/test_story_faction_profile_api.py tests/test_story_faction_profile_markdown.py --basetemp .scratch\story-place-profile-regression-green2-20261004 --tb=short` → **56 passed**；`npm --prefix frontend test -- src/services/storyPlaceProfile.test.ts src/features/story/place-profile/PlaceProfileEditor.test.tsx --run` → **3 passed**；`npm --prefix frontend test -- src/features/story/StoryPanel.test.tsx --run --testNamePattern="mounts one place profile editor"` → **1 passed，69 skipped**；`npm --prefix frontend run typecheck` → exit 0；`.venv\Scripts\python.exe -m py_compile backend/story_place_profile_rules.py backend/story_place_profile_repository.py backend/story_place_profile_markdown.py backend/story_place_profile_sync.py backend/story_schema.py backend/story_state.py backend/story_rule_documents.py backend/story_record_markdown.py backend/story_entry_tombstones.py backend/http/routers/story_records.py` → exit 0。

未做 / 风险 / 阻塞：未运行 production build、全量 Python/Vitest suite、浏览器门或真实 vault。一次尝试列入不存在的 `tests/test_story_tombstone_matrix.py`，该命令未运行测试；改用实际存在的生命周期测试后回归通过。此前 StoryPanel 全文件跑测的 7 个断言失败和 8 个未处理读取 mock 错误仍未归因。

退出条件逐项结论：place/location 分离 profile 与项目隔离、错误 kind/foreign project/CAS/清空、Markdown 往返与未知备注保留、旧 kind/ID/来源保持、tombstone 恢复、HTTP transport、同一 editor 挂载、typecheck 与邻接类型聚焦回归通过；Task 5 完成。全计划仍未完成。

提交或未提交状态：代码、测试和文档留在 `main` 工作树，未暂存、提交或推送；既有工作树改动继续保留。

下一步：实施计划 Task 6 术语档案；释义仍归 entity summary，别名/领域/用法单独管理，不把首次出现变成第二份手写时间线。

### DEV-20261004-032 — 剩余故事资料类型：术语档案

日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-type-profiles-design.md`、`docs/superpowers/plans/2026-10-04-story-material-type-profiles.md` Task 6；承接 `DEV-20261004-031`。遵循各资料领域模块独立负责字段与语义的要求。

改动范围与原因：新增 term profile rules/repository/Markdown mapper/sync、项目隔离 `story_term_profiles`、Store facade、`/term-profile` GET/PATCH、独立 service/fields/editor。结构化字段为术语别名、所属领域、用法说明；释义仍只有实体 summary 一份；“术语别名”与通用 entity aliases 分开映射。profile 纳入 tombstone 快照与恢复。编辑器在实体 revision 变化时保留草稿；CAS 冲突和未知写入结果先读取最新版本，必须作者明确确认基线后才能重新保存，不自动重试。

验证命令 / 环境 / 结果 / 证据：`.venv\Scripts\python.exe -m pytest -q tests/test_story_term_profile.py tests/test_story_term_profile_api.py tests/test_story_term_profile_markdown.py tests/test_story_tombstone_lifecycle.py -k 'term_profile or term_markdown or restores_its_profile' --basetemp .scratch\story-term-profile-final-20261004 --tb=short` → **7 passed, 10 deselected**；`npm --prefix frontend test -- --run src/services/storyTermProfile.test.ts src/features/story/term-profile/TermProfileEditor.test.tsx` → **5 passed**；`npm --prefix frontend test -- --run src/features/story/StoryPanel.test.tsx -t 'mounts the term profile while keeping the definition in the entity summary'` → **1 passed, 70 skipped**；`npm --prefix frontend run typecheck` → exit 0；`.venv\Scripts\python.exe -m py_compile backend/story_term_profile_rules.py backend/story_term_profile_repository.py backend/story_term_profile_markdown.py backend/story_term_profile_sync.py backend/story_schema.py backend/story_state.py backend/story_rule_documents.py backend/story_record_markdown.py backend/story_entry_tombstones.py backend/http/routers/story_records.py` → exit 0。

未做 / 风险 / 阻塞：未运行 production build、全量 Python/Vitest suite、浏览器门或真实 vault。首次 StoryPanel 断言只等待 textarea 出现，早于异步 profile hydration；改为等待字段值后聚焦用例通过，运行时代码无需改动。之前全文件 StoryPanel 验证记录的 7 个失败和 8 个未处理读取 mock 错误仍待 Task 9 归因。

退出条件逐项结论：字段规范、别名去重/限制、project/kind 校验、CAS、Markdown 往返与手写内容保留、tombstone 恢复、profile API、专属 editor、草稿保护/显式 rebase、StoryPanel 接线及 typecheck 均通过；Task 6 完成。全计划仍未完成。

提交或未提交状态：代码、测试和文档留在 `main` 工作树，未暂存、提交或推送；既有工作树改动继续保留。

下一步：实施 Task 7，为 `object` 建立物件专属 profile，并让旧 `item` 复用 profile 但保留身份与来源。

### DEV-20261004-033 — 剩余故事资料类型：物件档案与 item 兼容

日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-type-profiles-design.md`、`docs/superpowers/plans/2026-10-04-story-material-type-profiles.md` Task 7；承接 `DEV-20261004-032`。保持物件字段、持有关系和世界规则归属分属各自模块。

改动范围与原因：新增 object 专属 `category`、`appearance_material`、`function`、`limits_cost` profile rules/repository/Markdown mapper/sync、项目隔离表、Store facade、`/object-profile` GET/PATCH、前端 service/fields/editor。旧 `item` 复用物件档案但保留 kind、ID、现有关系和 `世界.md` 文档标签；不把持有者、当前位置或转移过程复制到物件字段。档案进入 tombstone 快照/恢复；为空的 profile 可清理；未知 Markdown 内容仍由既有领域 mapper 规则保护。

验证命令 / 环境 / 结果 / 证据：`.venv\Scripts\python.exe -m pytest -q tests/test_story_object_profile.py tests/test_story_object_profile_api.py tests/test_story_object_profile_markdown.py tests/test_story_tombstone_lifecycle.py -k 'object_profile or object_markdown or restores_its_object_profile' --basetemp .scratch\story-object-profile-green2-20261004 --tb=short` → **7 passed, 11 deselected**；`npm --prefix frontend test -- --run src/services/storyObjectProfile.test.ts src/features/story/object-profile/ObjectProfileEditor.test.tsx src/features/story/StoryPanel.test.tsx -t 'object profile|object-specific|canonical objects and legacy items'` → **5 passed, 70 skipped**；`npm --prefix frontend run typecheck` → exit 0。

未做 / 风险 / 阻塞：Task 7 阶段未运行 production build、全量 Python/Vitest suite、浏览器门或真实 vault；随后 Task 8 正在同一工作树接入展示策略和世界规则摘要，须在 Task 9 统一核查。之前全文件 StoryPanel 验证的 7 个断言失败和 8 个未处理读取 mock 错误仍待 Task 9 归因。

退出条件逐项结论：object/item 各用稳定自身 ID 读写物件专属档案、错误 kind/project/CAS/Markdown/tombstone 测试、前端字段编辑与兼容 kind 接线通过；Task 7 实施完成。全计划尚未完成。

提交或未提交状态：代码、测试和文档留在 `main` 工作树，未暂存、提交或推送；既有工作树改动继续保留。

下一步：完成 Task 8 展示策略与 world-rule 归属摘要的 focused review，再执行 Task 9 回归、build 和文档闭合。

### DEV-20261004-034 — 13 种资料的详情展示策略与世界规则归属摘要

日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-type-profiles-design.md`、`docs/superpowers/plans/2026-10-04-story-material-type-profiles.md` Task 8；承接 `DEV-20261004-033`。延续资料类型模块各自负责字段与语义、详情页只组合接线的边界。

改动范围与原因：新增纯数据 `entity-presentation-policy`，明确列出全部 13 个持久 kind 和对应专属 editor/详情区块。location/item 映射 place/object 展示策略；character/world_rule 保持原区块组合；organization/faction/place/object 显示适用的关系、时点、事实、依据而不显示泛化人物认知；world 用所属规则摘要替代通用关联模板；term 保留释义/别名档案与依据行。旧 event/thread/fact 显示专用入口兼容提示、隐藏通用编辑与重复关系/时点/事实区块，既有删除入口保留。为 world 增加 world-rule owner 模块反向只读分页查询与专属前端摘要组件，避免把所属绑定塞进关系表或对每条规则分别发请求。

验证命令 / 环境 / 结果 / 证据：`.venv\Scripts\python.exe -m pytest -q tests/test_story_object_profile.py tests/test_story_object_profile_api.py tests/test_story_object_profile_markdown.py tests/test_story_tombstone_lifecycle.py tests/test_story_world_rule_ownership.py tests/test_story_world_rule_api.py tests/test_story_entity_kind_catalog.py tests/test_story_entity_kind_catalog_api.py --basetemp .scratch\story-material-task8-focused-20261004 --tb=short` → **30 passed**；`.venv\Scripts\python.exe -m pytest -q tests/test_story_state.py --basetemp .scratch\story-material-task8-state-20261004 --tb=short` → **22 passed**；`npm --prefix frontend test -- --run src/services/storyObjectProfile.test.ts src/features/story/object-profile/ObjectProfileEditor.test.tsx src/services/storyWorldRules.test.ts src/features/story/entity-presentation-policy.test.ts src/features/story/world-rule/WorldRuleOwnershipSummary.test.tsx src/features/story/StoryPanel.test.tsx -t 'mounts the dedicated world profile|mounts the organization profile|mounts the faction profile|mounts one place|mounts the term profile|mounts one object profile|keeps historical|entity presentation policy|world rules service|WorldRuleOwnershipSummary'` → **17 passed, 69 skipped**；object service/editor 专项 → **5 passed, 70 skipped**；`npm --prefix frontend run typecheck`、所涉后端模块 `py_compile` 均 exit 0。

未做 / 风险 / 阻塞：未运行 production build、全量 pytest/Vitest、临时 vault browser gate 或真实 vault。StoryPanel 全文件此前记录的 7 个失败与 8 个未处理读取 mock 错误尚未归因；Task 9 会运行受影响的聚焦测试并保留其余既有失败边界。

退出条件逐项结论：13 kind 策略覆盖、六种新 profile 独立 editor、character/world_rule 原行为保护、world 规则归属摘要、event/thread/fact 只读提示与删除保留、通用创建继续拒绝 alias/specialized kinds 均有聚焦测试通过；Task 8 完成。全计划尚未完成。

提交或未提交状态：代码、测试和文档留在 `main` 工作树，未暂存、提交或推送；既有工作树改动继续保留。

下一步：执行 Task 9，跑完整相关 profile/API/Markdown/StoryPanel 回归、production build 与临时 vault 浏览器门，再复查 diff 并闭合计划。

### DEV-20261004-035 — 故事资料专属档案最终回归与剩余类型方案

日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-type-profiles-design.md`、`docs/superpowers/plans/2026-10-04-story-material-type-profiles.md` Task 9；延续 `DEV-20261004-034`。本轮复核另完善 `docs/superpowers/specs/2026-10-04-story-material-legacy-entry-design.md`，只规划旧 event/thread/fact 的导航修正，不实施其代码。

改动范围与原因：完成 13 kind 专属档案目标的最终合同复核。人物与世界规则以及本轮六类 profile 保持各自领域 owner；location/item 仅共享 place/object 的 profile 机制并保留旧身份；event/thread/fact 仍由事件、故事线、事实专用记录负责。旧兼容条目真正缺口是没有通往专用管理面的入口，不应补成第二套通用档案。本轮将三类的专用语义、入口和不自动按名称映射的边界写入设计文档；运行时无新增改动。

验证命令 / 环境 / 结果 / 证据：`.venv\Scripts\python.exe -m pytest -q tests/test_story_entity_kind_catalog.py tests/test_story_entity_kind_catalog_api.py tests/test_story_world_profile.py tests/test_story_world_profile_api.py tests/test_story_world_profile_markdown.py tests/test_story_organization_profile.py tests/test_story_organization_profile_api.py tests/test_story_organization_profile_markdown.py tests/test_story_faction_profile.py tests/test_story_faction_profile_api.py tests/test_story_faction_profile_markdown.py tests/test_story_place_profile.py tests/test_story_place_profile_api.py tests/test_story_place_profile_markdown.py tests/test_story_term_profile.py tests/test_story_term_profile_api.py tests/test_story_term_profile_markdown.py tests/test_story_object_profile.py tests/test_story_object_profile_api.py tests/test_story_object_profile_markdown.py tests/test_story_world_rule_profile.py tests/test_story_world_rule_profile_api.py tests/test_story_world_rule_profile_markdown.py tests/test_story_world_rule_ownership.py tests/test_story_world_rule_api.py tests/test_story_tombstone_lifecycle.py tests/test_story_rule_identity_sync.py tests/test_story_rule_read_boundary.py tests/test_story_state.py --basetemp .scratch\story-material-profiles-final-20261004 --tb=short` → **104 passed**。`npm.cmd --prefix frontend test -- --run` 加 20 个资料/StoryPanel/service/state 测试文件 → **20 files / 187 passed**；`npm.cmd --prefix frontend run typecheck` → exit 0；`npm.cmd --prefix frontend run build` → exit 0（1,525.82 kB JS chunk 触发既有 500 kB 提示）。设置 `STORYIDE_PYTHON` 指向 `.venv\Scripts\python.exe` 后，临时 vault StoryFace 浏览器子集 **19 passed**。完整 `npm.cmd --prefix frontend run test:browser` → **99 passed / 19 failed**：失败位于 Agent/审批、answer-typography、artifacts/cancel、contrast-tiers、novel-workflow、reading-column、retry 和 settings-memory 的主题场景；因此只记录资料范围通过，不能称全项目 browser gate 通过。全量门输出保存在本机 `.scratch/story-material-browser-gate-final.log`，不作为可提交证据。

未做 / 风险 / 阻塞：未运行全量 Python/Vitest suite、完整 `tests/test_story_api.py` 或真实 vault；全局浏览器门 19 项失败尚未处理，本专项未据此改动 Agent、审批、主题、阅读布局、重试或 novel-workflow 模块。旧 event/thread/fact 的 CTA 实施计划要求先满足资料档案专项前置验收条件；本轮只完成方案，不开始实现。

退出条件逐项结论：全部 13 个 kind 的专属/别名/专用记录边界有对应模型与展示策略；104 个后端相关用例、187 个前端相关用例、typecheck、production build 和资料 StoryFace 浏览器子集通过。项目级 browser gate 未全绿，作为独立回归缺口保留。资料类型实现范围已验证；全项目完整验收没有通过。

提交或未提交状态：所有既有代码修改及本文档留在 `main` 共享工作树，未暂存、提交或推送；保留原有用户工作区更改。

下一步：作者审阅旧 event/thread/fact 兼容条目设计与实施计划；其实现仍遵循计划中的前置门槛。项目级 19 项浏览器失败另行归属和处理。

### DEV-20261004-036 — 故事资料旧兼容条目管理区入口
日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：`docs/superpowers/specs/2026-10-04-story-material-legacy-entry-design.md`、`docs/superpowers/plans/2026-10-04-story-material-legacy-entry-plan.md`。DEV-035 记录项目级 browser gate 仍有 19 项失败；作者随后明确要求启动本计划。此指令只授权旧兼容入口的窄范围导航，不代表全项目 gate 通过。

改动范围与原因：展示策略为旧 `event`、`thread`、`fact` 分别提供纯数据目标 `events`、`threads`、`facts`；只读兼容详情渲染对应中文入口；`StoryPanel` 委托现有导航。事件管理面嵌在故事线工作区，故从旧事件条目进入时先切换至故事线面再打开项目事件面板。离开后可回到原资料详情。旧 entity 与专用记录仍使用各自 ID；不按名称推断关联，不 PATCH/删除旧 entity，不创建新 event/thread/fact。无后端、数据库、Markdown 或领域记录契约变化。

验证命令 / 环境 / 结果 / 证据：新增断言初始 RED：策略测试因 `legacyManager` 缺失失败；三个 StoryPanel CTA 用例因入口缺失失败。`npm --prefix frontend test -- --run src/features/story/entity-presentation-policy.test.ts src/features/story/StoryPanel.test.tsx` → **2 files / 83 passed**；CTA 用例另确认三条路径、返回详情、原条目身份不变且实体 PATCH、删除和专用记录创建均未调用。`npm --prefix frontend run typecheck` → exit 0。`npm --prefix frontend run build` → exit 0，1848 modules；1,526.44 kB JS chunk 显示既有 500 kB 建议线提示。`git diff --check` → exit 0，仅有工作树 LF/CRLF 提示。

未做 / 风险 / 阻塞：没有重跑项目级 browser gate；DEV-035 的 **99 passed / 19 failed** 状态不变，失败模块未在本计划中修改。未运行全量后端/前端套件或 live 服务手工操作；没有写入真实 vault。构建产物存在既有的大 JS chunk 提示。

退出条件逐项结论：13-kind 展示策略只为三种兼容类型提供 manager 目标；三个中文 CTA 进入既有专用面板；旧条目可返回查看；不修改 entity 或生成专用记录。策略/StoryPanel 聚焦测试、typecheck 和 production build 通过。本计划专项完成；项目级 browser gate 仍未通过。

提交或未提交状态：代码、计划和开发档案留在 `main` 共享工作树；未暂存、提交或推送，且保留其他既有修改。

下一步：本导航计划结束；DEV-035 所列项目级浏览器失败仍需在各自模块中单独归因、修复和验证。

### DEV-20261004-037 — 章节融合与前端入口两份 Luna 实施方案
日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：作者要求将融合研究与前端相关改进分别编制实施方案交 Luna 执行；依据 `docs/implementation/2026-10-03-ai-novel-writer-integration-research.md`、`2026-10-04-frontend-workflow-audit.md`、`2026-10-04-frontend-entry-audit.md`，以及当前 DEV-025/035/036。规划交付不是运行时授权或验收。

改动范围与原因：新增两份待执行计划，融合 I01–I06 定义有界跨会话成果投影、作者来源引用及冻结、指定候选审稿/修稿、指定提纲和生命周期验收；前端 F01–F09 定义人工合并保护、同步回执恢复、章节身份/读取失效、导航重试、位置恢复、章节准备、成果定位与来源接线。明确前端先修保护/入口，再依次消费融合接口；同步任务承接原身份同步 Plan B Task 6/7。排除已有资料档案/旧兼容入口和自动下一章等扩展。计划索引增加入口，研究笔记记录文档交付。

验证命令 / 环境 / 结果 / 证据：本轮核对当前源码与开发档案，CodeGraph 查询排除 `.scratch` 复制；计划自审校对 locator/来源类型、canonical hash、原 operation 身份、幂等 replay 和跨计划依赖。项目 venv 执行只读文档检查，验证两份计划 fence/whitespace、现有路径、新文件声明和 Markdown链接，exit 0；全部109个实施步骤未勾选。未运行功能测试、typecheck、build 或浏览器门；历史专项通过不作为这两计划验收。

未做 / 风险 / 阻塞：没有修改生产代码或运行时数据；未读写 live vault、调用真实 Provider、发送消息给 Luna或建立新聊天。项目级浏览器门的 19 项失败仍开放，需执行会话重采并按影响范围处理。

退出条件逐项结论：两份计划已按不同 owner 分工，含文件职责、接口、RED/GREEN命令、依赖与逐项完成判据；所有实施 checkbox 保持待执行。实际实现/验收/模型质量没有完成声明。

提交或未提交状态：文档留在 main 共享工作树，未暂存、提交或推送；保留其他既有修改。

下一步（当时建议，现由 DEV-20261004-038 更新）：原建议为 Luna 先执行前端 F01–F05；蓝图入口构想提出后，前端计划暂缓，当前处理以 DEV-20261004-038 为准。

### DEV-20261004-038 — 前端工作流与入口计划暂时搁置
日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：作者指示“前端这个方案先标记为暂时搁置”，并说明正在考虑引入置于“交付”上方的“蓝图”入口。

改动范围与原因：将前端 F01–F09 标为暂停，暂停说明写入前端计划；计划索引同步状态；融合计划修正依赖，允许独立后端/协议工作推进，将候选修稿作者安全门及端到端验收留待前端方案恢复。

验证命令 / 环境 / 结果 / 证据：逐项核对前端计划状态、索引摘要和融合计划执行门，确认三处均写明暂停原因，且没有将蓝图作为已决定/已实施功能。

未做 / 风险 / 阻塞：没有改产品代码或现有 UI；蓝图入口职责、与“交付”的层级/导航关系仍待作者确定，因此前端计划继续暂停。

退出条件逐项结论：前端实施被明确暂停；融合计划注明可独立推进的工作和必须等待前端的验收门。蓝图需求明确后须先更新计划再恢复执行。

提交或未提交状态：本次状态更正留在共享工作树，尚未提交。

下一步：等待蓝图入口构想进一步明确；现阶段不得按旧前端执行顺序开工。

### DEV-20261004-039 — 蓝图入口确定，重编统一创作融合实施方案
日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：作者决定在左栏交付上方新增随项目切换的蓝图，固定全书蓝图并可新建章节；明确「蓝图既能手工编辑，也能接收 AI 提案，由作者选择后成为当前采用版本」，要求结合此前融合另一项目的计划重新编写实施方案。

改动范围与原因：新增 `docs/superpowers/specs/2026-10-04-blueprint-workspace-design.md` 和 `docs/superpowers/plans/2026-10-04-blueprint-workflow-integration-plan.md`。B00–B14 分五批承接草稿/同步安全、无模型手工蓝图、成果与 AI 提案、来源起草/候选审稿修稿、Agent 收简与交付；明确单一章节目标 owner、蓝图副本/提案/采用历史、原子采用与幂等核对、四表生命周期、来源预算及浏览器验收。原 I01–I06/F01–F09 两份计划改为被新方案取代，保留历史内容与任务映射；计划索引、PRODUCT 的未实施方向和本文当前状态同步。

验证命令 / 环境 / 结果 / 证据：通过 `codegraph explore` 读取现有章节 repository/adapter、NarrativeStore、备份/工具/前端 owner，并复核原研究与两份旧计划。`node /tmp/storyide-blueprint-doc-check.mjs` → exit 0：272 个 Markdown 链接检查、15 个任务标题完整且无重复、新增问题 0；DEV 内 11 个失效本地链接经 `git show HEAD:docs/DEVELOPMENT.md` 对比证明为既有缺口，未冒称全仓链接健康。新文档无已实施 checkbox、未闭合占位符或代码围栏失配；发现 DocumentDock 原无同名测试后已在方案明确为新增文件。`git diff --check` → exit 0。尝试 `.venv/bin/python scripts/docs_anchor_check.py --help` → exit 127，精确错误 `zsh:1: no such file or directory: .venv/bin/python`；项目 Python 锚点检查未运行，Node 静态检查不能替代符号锚点验证。

未做 / 风险 / 阻塞：没有修改 backend/frontend 运行时代码、测试或数据，没有修复旧审查缺陷、运行 UI/浏览器验收、调用真实 Provider 或读写 live vault。参考 AI-Novel-Writer 沿用先前源码研究，未在当前机器重新运行参考项目或核实其 HEAD。全部 schema/API/类型是目标合同；执行会话须重新核实 WIP、解释器和全局失败集合。当前作者的 AGENTS.md/RTK.md 修改保留，不纳入本轮文档改动。

退出条件逐项结论：新设计和统一实施方案已形成；旧计划替代声明与活动入口一致；新任务全部待实施。只完成方案编制，不作产品能力、运行时测试或真实生成质量的完成声明。

提交或未提交状态：本轮文档留在共享工作树，未暂存、提交或推送；未发送消息给其他聊天或创建新聊天。

下一步：审阅新蓝图方案后，在获实施指令的会话按 B00–B14 顺序执行；不恢复旧 I/F 独立排程，真实 Provider canary 仍需单独明确授权。

### DEV-20261004-040 — 向量检索与数据库选型研究
日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：作者要求研究“要不要上向量数据库”，延续蓝图统一创作与参考项目融合背景；本轮是研究，不是数据库迁移或 Provider 调用授权。

改动范围与原因：新增 `docs/implementation/2026-10-04-vector-retrieval-research.md`，核对当前默认特征哈希、SQLite JSON 向量、混合检索与查询时全量刷新；登记同 provider 换模型的索引失效风险及中文/长章检索评测方向。比较 sqlite-vec、LanceDB OSS、Qdrant Edge/Server 与 SQLite Vec1 的当前官方边界；建议直接读取/冻结必需蓝图，检索只发现补充来源。FUTURE_WORK 的既有 LanceDB 复用边界增加研究入口；B00–B14 排程没有加入数据库前置依赖。

验证命令 / 环境 / 结果 / 证据：CodeGraph 读取当前 `story_rag.py` 与 `context_builder.py` 的相关符号；官方文档核对日期 2026-10-04。`node --input-type=module` 文档静态检查 → exit 0：研究笔记 1 个本地链接存在、10 个源码符号引用存在、围栏及行尾检查无问题；这是有限静态检查，不是项目 Python 锚点门或运行时验收。`git diff --check` → exit 0。项目 `.venv/bin/python` 缺失的精确错误已记于 DEV-039，本轮没有运行 Python 回归或 RAG 基准。

未做 / 风险 / 阻塞：没有读取/改写真实 vault、统计作者项目数据量、安装数据库/模型、修改生产代码或调用 embedding/reranker；没有实测数据库速度、分发包兼容性或语义质量。索引模型身份问题为源码静态发现，尚未以新增 RED/GREEN 回归核实/修复；厂商示例指标未转录为 StoryIDE 实测。

退出条件逐项结论：研究建议、现状证据、蓝图边界、选型候选与实验决策门已形成；推荐语义能力与存储后端分别验证。没有声称数据库选型已由作者决定、迁移已完成或性能/质量验收通过。

提交或未提交状态：文档留在共享工作树，未暂存、提交或推送；保留既有 AGENTS.md/RTK.md 及上一轮蓝图文档修改。

下一步：蓝图实施继续按 B00–B14；检索改进获实施指令后，先建立质量/性能基线与模型身份回归，再决定是否增加嵌入式向量后端。真实 Provider 评测按现有 author-gated 约束另行授权。

### DEV-20261004-041 — SQLite + sqlite-vec 专项收益隔离实验
日期 / 实施者：2026-10-04 / Codex

依据 / 决策 ID：作者追加要求研究 SQLite + sqlite-vec 是否值得采用、收益是否足够；承接 DEV-040，不自动转为数据库迁移或真实 Provider 调用授权。

改动范围与原因：新增隔离仪器 `scripts/sqlite_vec_benefit_probe.py`、专项研究说明及四份不含作者内容/向量/绝对路径的合成报告。当前 `_cosine` 经 AST 提取并记录 digest，避免导入 app；比较 JSON/Python、BLOB/Python、缓存/Python、普通 BLOB 原生函数与 vec0，检验文档聚合和项目过滤。补充本地特征哈希及生命周期 smoke。依据原生函数已有约 33–36 倍内核收益、普通表可无扩展读取及当前备份连接的兼容边界，建议先普通表 + 原生函数、后按需求 vec0；原研究与 FUTURE_WORK 增加入口。

验证命令 / 环境 / 结果 / 证据：研究解释器为 Codex bundled Python 3.12.14 / SQLite 3.53.1 / macOS ARM64，官方 PyPI `sqlite-vec==0.1.9` 以 `pip --no-deps --only-binary=:all: --target /tmp/storyide-sqlite-vec-eval-20261004/packages` 安装，仅供实验。第一次主仪器四后端运行 → exit 0，1k/5k/20k × 384/768 六场景各五次热查询；加入普通表原生函数后，以 `scripts/sqlite_vec_benefit_probe.py --sqlite-vec-packages /tmp/storyide-sqlite-vec-eval-20261004/packages --out /tmp/storyide-sqlite-vec-eval-20261004/scalar-comparison.json --sizes 5000 20000 --dimensions 384` 运行 → exit 0，两场景五后端的全部 top-10 文档顺序一致。两轮项目 partition 查询均未返回另一项目的行。主仪器以外的本地哈希/生命周期 Python heredoc 实验 exit 0：哈希六次查询五次顺序一致、一次仅分数容差内一致，已记录；项目过滤、DELETE 回滚/提交重开、维度拒绝与无扩展普通表读取成立，vec0 SELECT/PRAGMA 无扩展报 `no such module: vec0`，VACUUM 没有报错。报告见专项研究链接。

静态交付检查：研究解释器 AST 编译脚本、解析四份 JSON并核对六档/两档/五样本/哈希并列事实、检查五个专项本地链接及格式 → exit 0。`git diff --check` → exit 0。该 Python 是研究运行时，不是缺失的项目 `.venv/bin/python`；未宣称项目回归通过。

未做 / 风险 / 阻塞：未改 backend/frontend 运行时代码、权威数据库、项目依赖或 live vault；没有真实 embedding/reranker、实际项目规模、冷查询、正式 p95、并发或跨平台安装验收。机器未独占。主计时排除 Markdown 刷新、embedding、词法/关系、重排与 snippet，速度倍数不代表整次 AI 任务；空间数字仅为向量实验库。项目解释器及正式备份/恢复/删除回归待实施阶段验证。保留同期蓝图实施者的 frontend 与 baseline 修改。

退出条件逐项结论：具体收益、替代小优化、打包/过滤/生命周期成本与分步建议已有实测和官方资料依据；未声称产品已接入或中文语义质量改善。作者选型与正式实施仍待后续指令。

提交或未提交状态：研究仪器、文档与报告留在共享工作树，未暂存、提交或推送；临时依赖未写入项目环境，合成库运行后自动清理。

下一步：蓝图 B00–B14 继续独立推进；sqlite-vec 获实施指令后先验证项目解释器加载能力，补模型 fingerprint/增量更新回归并接普通表原生函数，按作者项目端到端数据决定是否升级 vec0。

### DEV-20261004-045 — SQLite + sqlite-vec 详细实施方案与接续排期

日期：2026-10-04。

依据 / 决策 ID：作者在 sqlite-vec 专项收益研究之后要求“可以你把这个写个详细的实施计划并排期”；承接 DEV-040/041 的研究结论，本轮交付实施计划，不执行产品改造。

改动范围与原因：新增 `docs/superpowers/plans/2026-10-04-sqlite-vec-retrieval-plan.md`，将普通 SQLite BLOB + sqlite-vec scalar、完整 embedding 身份、增量来源校验、既有 jobs 的显式刷新和原子发布、设置状态、备份恢复删除、native/fallback 安装及生产路径性能验收拆为 SV00–SV09。排期接蓝图 B14，D1–D9 为计划实施与验收，D10–D12 为修复/环境缓冲；不虚构蓝图尚未确定的日历完成日期。同步计划索引、PROJECT_PLAN、FUTURE_WORK 与研究入口。

验证命令 / 环境 / 结果 / 证据：用研究解释器 `<HOME>/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3` 运行 `scripts/docs_anchor_check.py docs/superpowers/plans/2026-10-04-sqlite-vec-retrieval-plan.md --show-unverifiable=2` → exit 0，6 个锚点全部 OK、无从判断 0；不称作项目运行时验收。临时静态检查 → exit 0：SV00–SV09 各一项、66 步全部未勾选、45 个代码/文档路径均存在或明确声明 Create，442 行计划的代码块与空白有效；五份入口/研究文档共 171 个本地链接，新断链 0。发现 FUTURE_WORK 中一个已有 `.impeccable/critique/2026-09-30T04-47-00Z__frontend-src-features-story-storypanel-tsx.md` 链接目标缺失，已用 `git show HEAD:docs/FUTURE_WORK.md` 核实为既有问题，本轮未改该条。`git diff --check` → exit 0。接口及 jobs/connection 边界依据当前代码复核；SV00 已明确在改造前采集实际产品性能基线，实际开工仍须重建最新环境与失败名集合。

未做 / 风险 / 阻塞：未改产品检索运行时/数据库/项目依赖，未运行真实 Provider 或写 live vault；平台 native 安装与端到端预算均待实施验证。共享树蓝图 B00–B14 正在实施，保留其代码与记录；DEV-042–044 已由该执行线使用，本记录使用 045。

退出条件逐项结论：详细任务、依赖、负责人角色、相对工期、回退与验收门已列明；SV00–SV09 全部未执行，不声称 native/增量/性能已交付。

提交或未提交状态：仅本轮规划文档修改，保留研究及同期蓝图 WIP；未暂存、提交或推送。

下一步：蓝图 B14 验收交接后，按本计划 SV00 冻结环境和失败基线，再顺序实施；真实 Provider 评测不由本排期自动授权。

## 记录与归档规则

1. 开工先读本文，再读专项计划和所需证据。计划规定目标、步骤、依赖和验收条件；本文记录实际发生的事。计划索引不复制测试数字或交付流水账。
2. 每次实施阶段结束只在本文新增一条记录，同时更新当前状态、未闭合项和相关决定。证据附件保存详细数据，通过链接引用，不在多个 progress 重复抄写。
3. 记录使用稳定 ID `DEV-YYYYMMDD-NNN`，写入前重读尾部避免编号碰撞。必须包含日期、实施者、依据、修改范围、实际验证命令与结果、未做/阻塞、退出条件、下一步、提交状态。失败名集合比较、估算、静态判断、历史转录、stub 与真实 Provider 结果分开说明。
4. “实现完成”“材料已交付”“验收通过”“已提交/推送”分开记录。退出条件未满足时不得标阶段验收完成；不得从报告数量或代码文件存在推定通过。
5. 历史错误通过新记录更正并链接原出处，不静默改写当时事实。当前状态可更新，但必须可追溯。无法核实的冲突标待核，不自动采用最后一份文档的说法。
6. 新记录留在本文；跨月时可把已结束月份的完整记录块移到 `docs/archive/development/YYYY-MM.md`，保留 ID 和正文，并在此处增加月份链接。仍未闭合的问题与当前状态留在本文。不要建立空月份档案。
7. 2026-09-26 之前形成的专项 progress 原位保留，停止新增流水账；允许修复链接或追加指向主档案的更正提示。旧计划要求更新专项 progress 或 rebuild-progress 的地方，统一改为更新本文。专项计划本身仍可因正式范围/契约变化而更新。

新记录模板（复制后填写，不把占位符当事实）：

```text
### DEV-YYYYMMDD-NNN — 标题
日期 / 实施者：
依据 / 决策 ID：
改动范围与原因：
验证命令 / 环境 / 结果 / 证据：
未做 / 风险 / 阻塞：
退出条件逐项结论：
提交或未提交状态：
下一步：
```

## 历史与证据入口

历史文档中的“当前”“下一项”“作者裁定”均保留其原始记述，不能绕过上面的更正与来源核验。

| 档案 | 用途 |
| --- | --- |
| [原计划索引快照](archive/development/plan-index-before-unification-2026-09-26.md) | 保存收敛前的状态描述、排期与链接，供追溯 |
| [重建总进度](implementation/rebuild-progress.md) | 统一归档前的跨阶段时间线 |
| [0.2.1 进度](implementation/v0.2.1-progress.md) / [0.4.0 进度](implementation/v0.4.0-agent-workspace-progress.md) | 早期实现记录 |
| [P 进度](implementation/v0.6.0-python-pi-agent-core-progress.md) / [F 进度](implementation/v0.6.0-frontend-workspace-progress.md) | core 与前端历史证据 |
| [K 进度](implementation/story-knowledge-context-progress.md) / [K01 盘点](implementation/k01-contract-inventory.md) | K 历史记录与持续可引用的专项盘点附件 |
| [后端巨石职责盘点](implementation/backend-monolith-inventory.md) | 后端巨石/半边巨石/不候选模块的职责块、importer 面与拆分成本（只读，2026-10-02） |
| [R 进度](implementation/backend-organization-progress.md) / [N 进度](implementation/backend-capabilities-progress.md) / [M 进度](implementation/storyide-polish-progress.md) | 统一归档前的规划交接记录 |

新证据附件继续放在 `docs/implementation/` 的相应位置；包含机器绝对路径、令牌等的原始报告沿用仓库既有净化规则，不因归档而直接入库。
