# Agent 可靠性与作者工作流基线

本记录冻结 `2026-10-06-agent-reliability-author-workflow-plan.md` 实施前、当前隔离 worktree 中可观察到的行为。这里的 BASE 是源 checkout 的提交基线； worktree 同时带有已存在的本地 WIP，未把它们当作本计划实现，也没有改动源 checkout。

## 环境与证据

- BASE：`2d7d9c7ea773078b0b30fb42ae572886f1181e48`
- 工作区：`<HOME>/.codex/worktrees/agent-author-workflow/StoryIDE`
- 来源工作区：`<REPO>`（保持原样）
- 本地 WIP 快照：66 个已跟踪文件的差异和 27 个未跟踪路径已复制；patch SHA-256：`5889383abdde3fe2b919cb5ac6987db024f72ab44aeffab1ad83239f8aef031e`。复制后已校验差异摘要及未跟踪文件哈希。
- 启动前计划范围的测试：

```sh
PYTHONPATH=tests PYTHONIOENCODING=utf-8 .venv/bin/python -m pytest -q -p no:cacheprovider -p vaultguard tests/agent_runtime/test_core_service_flow.py tests/agent_runtime/test_tool_gateway.py tests/test_agent_authorization.py tests/test_agent_workflows.py tests/test_agent_artifacts_apply.py tests/test_agent_history_scope.py tests/test_agent_context_scope.py tests/test_agent_material_proposals.py tests/test_story_material_candidate_apply.py
```

结果：`153 passed, 1 warning in 14.16s`；vaultguard 输出 `clean: no test touched .../StoryIDE/data/.storyide`，退出码 0。原共享 checkout 的同一命令曾因该目录 `story.sqlite3-shm` 时间戳变动而由 vaultguard 报警；测试自身使用 `tmp_path`，故不把共享服务造成的报警当作产品失败。后续 vaultguard 只在隔离 worktree 执行。

## 逐项复现状态

| 问题 | 当前证据 | 当前状态 |
| --- | --- | --- |
| F01 Agent 资料更新后再次同步规则文档回滚 | `tests/test_agent_author_workflow_diagnostics.py::test_entity_update_survives_rule_resync`，真实 AgentService、生产工具注册表、持久审批和恢复 | **reproduced**：审批后 SQLite 是新简介；再次同步后恢复为旧简介。行为断言失败，vaultguard clean。 |
| F02 规则文件写入未更新结构化投影 | `tests/test_agent_author_workflow_diagnostics.py::test_rule_file_write_updates_entity_projection`，生产工具网关的 authorized `write_file` | **reproduced**：Markdown 写入成功，SQLite 简介仍旧。 |
| F02 规则 patch 未更新结构化投影 | `tests/test_agent_author_workflow_diagnostics.py::test_rule_patch_updates_entity_projection`，生产工具网关的 authorized `apply_patch` | **reproduced**：patch 写入成功，SQLite 简介仍旧。 |
| F03 旧实体审批覆盖后续作者编辑 | `tests/test_agent_author_workflow_diagnostics.py::test_old_entity_approval_preserves_new_manual_edit`，批准的参数 hash 和旧 preview 后再改 entity | **reproduced**：批准执行将后来简介 C 覆盖成预览中的 B。 |
| F03 旧章节审批覆盖外部文件编辑 | `tests/test_agent_author_workflow_diagnostics.py::test_old_chapter_approval_preserves_external_file_edit`，章节 revision 不动、只外部修改文件后执行旧 preview | **reproduced**：批准执行将文件 C 覆盖成 B。 |
| F04 已应用创建操作在重试时重复 | `test_retry_does_not_repeat_an_already_applied_entity_create`，真实 AgentService/core/生产注册表；重试请求保留首次 `call-create-first` 的回执 | **not reproduced in the current retry path**：重试后仍只有一个实体，模型继续请求没有再次发创建工具。评审中“重试模型另发不同 call id”的独立触发未由当前确定性流重现，不据此宣称该分支已修复。 |
| F05 Provider LENGTH 产物被报告为完整成功 | `test_provider_length_output_is_not_a_complete_success`，注入流确认进入生产 stream path | **not reproduced**：turn 不为 succeeded，且没有 `staged + incomplete=false + applicable=true` 的续写产物。 |
| F06 启动后租约过期未再回收 | `test_restart_rechecks_a_lease_that_expires_after_startup`，同一服务先触发启动恢复，再推进租约时间并读 timeline | **reproduced**：二次访问仍为 `running`，没有进入 `outcome_unknown`。 |
| F07 章节 archive 与审批执行契约不一致 | `test_manage_chapter_archive_matches_exposed_schema`，真实生产 registry preview + resolved approval | **reproduced**：工具 schema 接受 archive，但执行被 `unsupported chapter action: archive` 拒绝。 |
| F08 省略 content 的空章节创建不一致 | `test_manage_chapter_create_accepts_omitted_optional_content`，真实生产 registry | **reproduced**：缺省 content 在实际执行时报 `content must be a string`。 |
| HC.C01 作者范围预备上下文包含 private 关系 | `test_private_relationship_cannot_reach_model_through_prepared_author_context`，真实服务调用生产 `get_current_context` 并捕获后续模型输入 | **reproduced**：私密 notes 未进入，但关系摘要 `示例人物 siblings 示例人物丙` 仍在第二次模型请求中。 |
| HC.C02 前一 author 回合的规则文档历史进入后续 POV | `test_author_file_read_is_rechecked_before_the_next_pov_request`，同一会话先 author `read_file`，后绑定章节人物 POV | **reproduced**：人物文件的专有 sentinel 出现在第二回合实际模型消息中。 |
| HC.C03 完整模型请求超过自己的 token 估算 | `test_small_window_large_chinese_request_is_rejected_before_provider_dispatch`，服务端 context window 4096，6000 中文字符、本地 Provider stub | **reproduced**：服务成功并把完整请求发到 stub；请求包含 65 个生产工具 schema。 |
| HC.C04 作者预备上下文丢弃笔记独有的合法嵌入正文 | `test_author_context_preserves_note_unique_embedded_canon_and_manifest`，真实 `prepare_task_context` 固定来源 | **reproduced**：固定笔记被 manifest 以 `reason=scope` 排除，独有正文与允许的 embedded fact 均未进入 `model_input`。 |
| H01 混合读写审批恢复重复/重造 read 结果 | `test_same_batch_read_result_survives_approval_once`，真实 AgentService/core/checkpoint/生产 registry | **reproduced**：同一 read call 同时有原成功结果与 `replayed=true` 的错误占位。 |
| H02 混合审批与提问恢复未把作者答案送入下一次模型请求 | `test_same_batch_question_and_approval_resume_with_one_terminal_result` 两种决定顺序；真实 `ask_user_question`、审批与生产回执 | **reproduced**：回答已存为 resolved decision，但后续模型输入缺少作者答案，仍有“等待作者回答后继续”占位；turn 仍 succeeded。 |
| 控制：普通人物创建与草稿保存 | `test_normal_agent_character_create_and_draft_save_control_remain_usable`，生产 AgentService/core/registry/full authorization | **passed**：人物创建和普通 Markdown 草稿均成功。 |
| 控制：已登记章节批准写入 | `test_freshly_approved_chapter_write_control_remains_usable`，生产 registry 与新鲜 preview | **passed**：章节文件与 revision 更新。 |
| 两项目数据隔离 | `test_project_scoped_tool_cannot_update_an_entity_from_another_project`，两个临时 StoryStateStore 与生产工具网关 | **passed**：Beta 无法读取/修改 Alpha 的实体。 |

诊断命令：

```sh
PYTHONPATH=tests PYTHONIOENCODING=utf-8 .venv/bin/python -m pytest -q --tb=line -p no:cacheprovider -p vaultguard tests/test_agent_author_workflow_diagnostics.py
```

结果：`15 failed, 5 passed`；15 条失败是已复现问题对应的目标行为断言，5 条通过为 F04/F05 当前保护与三个正常/隔离对照；vaultguard clean。这个退出码 1 是 AW00 的预期 RED 基线，不表示夹具错误。所有诊断来自当前隔离 worktree 的实际执行，不按旧评审报告推断。原始 pytest 临时路径和随机 ID未写进报告。

## AW01 实施后的当前状态

AW00 表格记录的是实现前基线，保留原样。AW01 完成后，同一诊断命令为 `12 failed, 8 passed`，vaultguard clean；F01 和两条 F02 诊断现已通过。其余 12 条红测对应 AW02–AW08 尚未实施的问题，不能解读为 AW01 失败。

AW01 的正式回归见 `tests/test_agent_source_coordination.py`：

- `test_entity_update_survives_rule_resync` 覆盖 character/place/term；每个案例检查批准值、稳定 marker、再次同步和带 operation ID 的 Story Commit。
- `test_rule_file_write_updates_entity_projection` 覆盖生产工具网关的 `write_file` 和 `apply_patch`，并检查 DocumentService 回执、稳定 marker 与 Story Commit。
- `test_typed_record_creation_syncs_its_stable_rule_source` 覆盖 fact/thread 的 typed creation。初始 RED 确认了数据库记录创建后缺少 Markdown 来源标记；协调器接入后通过。
- duplicate marker 在文件/DB 副作用前拒绝；同步失败分别验证已确认补偿和 `outcome_unknown`；关闭再打开 StoryStateStore 后重复 operation 返回同一回执。
- 编辑器保存走同一规则来源协调；失败同步不会报告成功，已验证的写回滚到旧文件。嵌套普通 Markdown 仍走普通保存路径，不产生故事同步回执。

当前验证：协调器、Story state/API、Story Commit 和 RAG invalidation 指定集 `107 passed, 1 warning`，vaultguard clean；编辑器保存/回执 HTTP 回归 `3 passed, 1 warning`；`git diff --check` clean。额外相邻集合 `tests/test_story_rule_identity_sync.py`、`tests/test_http_story_records_router.py`、`tests/test_story_rule_sync_projection.py` 有 11 条通过、2 条失败：前者通过；router 数量守卫期望 72、当前得到 97；规则投影 golden 与当前结果不符。两个失败位于 AW01 指定门外且未改其测试或投影实现，后续集成验收再跟踪，不将其计为已通过。

## AW02 实施后的当前状态

AW00 逐项表格仍保留实施前事实。AW02 后，同一生产诊断矩阵为 `10 failed, 10 passed`，vaultguard clean；实体/章节两条 F03 诊断已由 RED 转为 PASS。剩余红项是 F06–F08、HC.C01–C04 和 H01/H02，计划分别由后续阶段处理；F04/F05 在当前确定性路径仍未复现。

`tests/test_agent_approval_baseline.py` 冻结以下作者竞争窗口：旧实体审批之后出现新手动 revision、旧章节审批之后外部编辑器只改文件正文（章节数据库 revision 不变）、旧管理章节提案的正文指纹冲突，以及已关联规则文档在审批后被作者编辑。操作在执行时从持久审批 preview 取 server baseline；省略 revision 不会丢失保护，参数/目标/preview digest 不一致会拒绝并把 operation 与 interaction 标记 stale。

公开资料候选 preview/apply 保留 AM22 的 `selected_paths` 与 `preview_hash`，哈希额外覆盖来源文档指纹、相关 profile revisions 和被选 built-in 字段定义版本。采纳会重新预览并在 ReviewService commit preflight 再核验来源/档案版本；文档正文内容的章节路径也在 ChapterDocumentAdapter 提交边界传递 fingerprint。

AW02 定向门 `tests/test_agent_approval_baseline.py`、Agent authorization/artifact 和资料候选 API/apply 集合为 `45 passed, 1 warning`，vaultguard clean；ReviewService、章节、资料候选与文稿相邻回归 `163 passed, 1 warning`，vaultguard clean。编译与 `git diff --check` 均通过。AW01 附近的 `test_story_record_routes_live_in_a_main_independent_router`（期望 72 / 当前 97）与 `test_sync_projection_matches_the_pre_refactor_baseline`（golden 与当前工作树投影不同）仍失败；AW02 未改这些路由/投影来源，保留给 AW11 集成复核。

## AW03 实施后的当前状态

AW00 表格继续保留实施前的复现事实。AW03 后，生产诊断矩阵为 `8 failed, 12 passed`，vaultguard clean；HC.C01 与 HC.C04 已从 RED 转为 PASS。剩余 8 个诊断失败是：`test_same_batch_read_result_survives_approval_once`、`test_restart_rechecks_a_lease_that_expires_after_startup`、`test_manage_chapter_archive_matches_exposed_schema`、`test_manage_chapter_create_accepts_omitted_optional_content`、`test_author_file_read_is_rechecked_before_the_next_pov_request`、H02 两种决定顺序、`test_small_window_large_chinese_request_is_rejected_before_provider_dispatch`。分别留给 AW04–AW08；不能解读为 AW03 的边界测试失败。

AW03 新增的 `tests/test_agent_context_model_boundary.py` 覆盖 direct prepare、`build_context`、生产 context tool 的 prepared/fallback 两条路径、author 嵌入事实笔记、POV belief projection、prepared scope 错配拒绝。它验证 private 正文、关系标签与 ID 不进入模型回包；作者合法原文进入模型输入时，included manifest 的源 fingerprint 与正文相符，模型输入 fingerprint 与最终发送字节相符。`record_scope` 直接测试还确认 author private 被挡、`pov-limited` 在 author 视角仍允许。

计划门命令：

```sh
PYTHONPATH=tests PYTHONIOENCODING=utf-8 .venv/bin/python -m pytest -q --tb=short -p no:cacheprovider -p vaultguard tests/test_agent_context_model_boundary.py tests/test_context_prep_service.py tests/test_agent_context_scope.py tests/test_story_material_scope.py tests/test_author_material_rag_scope.py tests/test_story_material_source_scope.py
```

结果：`68 passed, 1 warning`，vaultguard clean。完整生产诊断命令结果 `8 failed, 12 passed`，vaultguard clean。扩展邻接套件得到 `153 passed, 9 failed`；多出的一个失败是 `test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces` 夹具断言 4 个文档槽、当前工作树返回 5 个。该测试与 AW03 触碰代码无关，但没有 AW03 前对照读数，故只登记为新观察，不判断成既有或本阶段回归。`compileall` 与 `git diff --check` 均通过。AW03 只改变上下文准备/投影与 prepared-scope 校验，没有重写 `story_rag.py` 或 AM19 检索策略。

## AW04 实施后的当前状态

AW00 表保留实施前的 C02 复现记录。AW04 后，同一完整生产诊断矩阵为 `7 failed, 13 passed`，vaultguard clean；`test_author_file_read_is_rechecked_before_the_next_pov_request` 已转绿。剩余诊断分别是 H01、F06、F07、F08、H02 两种决定顺序和 HC.C03，按计划进入 AW05–AW08。

新增 `backend/agent_tool_provenance.py` 从实际工具名、参数与返回内容分类来源，记录内部 tool/call 身份、相对路径、稳定章节 ID、记录 revision、源哈希及知识政策 fingerprint；正文、密钥和原始模型 payload 不写入 provenance。未知来源显式标为 `unclassified`。历史 codec 将 provenance 留在 StoryIDE 中立消息 JSON，provider adapter 只序列化标准 role/content/call 字段。助手历史正文带精确政策分支及工具结果依赖 call ID；视角不匹配、来源 revision 改变或无法核对时改为中立占位，工具 call/result 仍配对。相同政策且来源仍有效时保留续聊指代。对章节正文的变更也会改变压缩历史 fingerprint，旧摘要预览确认时被拒绝。没有新增数据库列/表，旧 envelope 缺少可选 provenance version 时仍可读取；因此本阶段无需备份与项目删除清单登记。

AW04 定向门命令：

```sh
PYTHONPATH=tests PYTHONIOENCODING=utf-8 .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_history_provenance.py tests/test_agent_history_scope.py tests/test_agent_memory_scope.py tests/test_agent_context_compression.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py
```

结果：`79 passed, 1 warning`，vaultguard clean。新来源版本测试先以缺失 `notes_root`/`workspace_root` 接口失败，再通过；它验证同一人物/章节政策下章节文件变化会中和旧工具结果及其派生助手正文，并让压缩摘要 preview 的 covered-history fingerprint 改变、拒绝旧 preview。历史 codec/store/provider/core service 回归 `139 passed`，C02 实际 Provider stub 集成 `1 passed`。完整诊断为 `7 failed / 13 passed`，本阶段目标 C02 通过。`compileall`、`git diff --check` exit0。

保留观察：额外 `tests/test_agent_tool_scope.py` 有一条作者规则文档槽位断言仍期望 4 项、当前返回 5 项；AW04 没有改其目录来源，不据此宣称修复或新增回归。真实 Provider、真实 vault、共享服务、mutation battery 均未运行。

## AW05 实施后的当前状态

AW05 的恢复组装现收敛在 `backend/agent_runtime/resume_messages.py#assemble_resume_messages`。它从 checkpoint、operation journal、interaction 行读取事实，先整理终态，再让 runner 按原调用顺序恢复；组装阶段不执行工具、不提交资料变更。已存在的 read 结果只保留一次；applied/reconciled operation 使用账本结果；作者答案按其原 tool call 生成一次 ToolResult；拒绝审批生成包含拒绝理由的错误结果。未决 interaction、重复冲突结果、operation unknown 或缺少 durable terminal result 会阻断整批续跑。

恢复 checkpoint 增加非秘密 `policy_fingerprint`。服务端捕获工具、配置和 instructions 的 fingerprint；配置哈希来自白名单设置，不包括 API key。新 native checkpoint 缺指纹或值变化会拒绝恢复。兼容旧迁移批次时，只有工具/指令/政策指纹都缺失且没有旧工具指纹，才允许新字段缺席；旧 checkpoint 若已有 config fingerprint，仍做严格相等比较。配置已变化不会因“旧格式”绕过。

恢复执行期间如批准工具再次返回 suspension，runner 将该批次完整 call/result 按原顺序落入新的 checkpoint 与 pending interaction，并通过正常 service path 回到 `waiting_user`，不会向模型派发未配平的批次。拒绝审批和问题答案的终态事件也写入时间线。此边界的直接 RED 用例 `test_a_tool_that_is_deferred_again_does_not_settle_the_resume_batch` 初次观察到 `complete=True`，修正后单测与 AgentService 端到端等待态均通过。

AW05 指定门：

```sh
PYTHONPATH=tests PYTHONIOENCODING=utf-8 .venv/bin/python -m pytest -q -p no:cacheprovider -p vaultguard tests/agent_runtime/test_resume_batch_contract.py tests/agent_runtime/test_core_service_flow.py tests/agent_runtime/test_interaction_wire_contract.py tests/test_agent_p08_checkpoint.py
```

结果：`56 passed`，vaultguard clean。覆盖 H01 单批读写、H02 两种问题/审批决定顺序、多个问题与多个审批、拒绝理由和失败 operation、同答案重复提交、恢复重启、指纹改变、审批再次挂起后不发模型请求。`compileall` 与 `git diff --check` 通过。完整生产诊断矩阵 `4 failed / 16 passed`，H01/H02 转绿；剩余四个失败为 AW06 的启动后 lease 回收、AW08 的 archive 与缺省章节正文、AW07 的最终请求预算：`test_restart_rechecks_a_lease_that_expires_after_startup`、`test_manage_chapter_archive_matches_exposed_schema`、`test_manage_chapter_create_accepts_omitted_optional_content`、`test_small_window_large_chinese_request_is_rejected_before_provider_dispatch`。vaultguard clean。未运行真实 Provider/真实 vault/共享服务/mutation battery。

## AW06 实施后的当前状态

AW06 后，同一生产诊断矩阵为 `3 failed / 17 passed`，vaultguard clean。启动后新过期 lease 已被有界回收；失败或取消后的安全 retry 从已确认副作用之后续跑，旧 checkpoint 不足以证明 transcript 时会拒绝盲目重放并提供已应用操作核对入口。工具 call ID 改变不影响相同完整名称与参数的 applied operation 去重；不同参数仍是不同意图。

定向门 `tests/test_agent_retry_effects.py`、`tests/test_agent_lease_recovery.py`、`tests/test_agent_durability.py`、`tests/agent_runtime/test_fault_windows.py` 为 `62 passed`，vaultguard clean。生产诊断矩阵中仅剩 AW08 的 `test_manage_chapter_archive_matches_exposed_schema`、`test_manage_chapter_create_accepts_omitted_optional_content` 和 AW07 的 `test_small_window_large_chinese_request_is_rejected_before_provider_dispatch`。前端核对出口 `Timeline.test.tsx` 为 `37 passed`，typecheck 通过；`compileall` 与 `git diff --check` 通过。未运行真实 Provider、真实 vault、共享服务或 mutation battery。

## AW07 实施后的当前状态

最终模型请求现在由共享的 `backend/agent_runtime/request_budget.py#inspect_request_budget` 估算，runner 在每次 core dispatch 前检查，包括首请求、工具后和恢复请求；Provider 的最终 `build_payload` 也使用同一检查。记录只含估算计数、窗口和单向 payload fingerprint。超限时在进入网络传输前返回 `request_budget_exceeded`，6000 个中文字符和完整工具声明的 4096 窗口场景不再发送。

预算准备沿用既有 source 去重/完整块打包和 manifest/input fingerprint，以及 `bounded_core_history` 按完整 user 回合裁历史。最终 wire gate 不在冻结预备包后另删内容；若这些边界仍不足以容纳最终 payload，就明确拒绝，以免破坏 provenance、工具结果配对或作者预览。

AW07 指定门 `tests/agent_runtime/test_request_budget.py`、`tests/test_agent_context_budget.py`、`tests/agent_runtime/test_provider_openai_compat.py`、`tests/test_agent_context_compression.py`：`86 passed`，vaultguard clean。生产诊断矩阵 `tests/test_agent_author_workflow_diagnostics.py`：`21 passed`，vaultguard clean；HC.C03 转绿。未运行真实 Provider、真实 vault、共享服务或 mutation battery。

## AW08 实施后的当前状态

`CoreHarness` 保留最终 stop reason：LENGTH 对应 `output_incomplete`，进入 failed terminal；服务层在 stream 没有 delta 时仅从本轮 LENGTH 终结消息取作者可见正文，暂存为 `incomplete=true/applicable=false`。apply API 拒绝该候选。正常 STOP 对照仍是 completed。章节 archive 已贯通 schema、preview、批准和 `archived` 提交；省略正文的新路径创建空文件，省略正文登记已有路径只写 metadata，显式正文走原有受保护文稿协议。

AW08 的测试先观察到 archive / 缺省正文 / LENGTH 落地断言失败，再修正实现。指定门 `tests/test_agent_finish_contract.py`、`tests/test_agent_chapter_actions.py`、`tests/test_agent_workflows.py`、`tests/test_agent_artifacts_apply.py` 为 `46 passed / 1 warning`，vaultguard clean。章节用例覆盖 archive 同批批准重放、归档后正文保留、空建、登记已有文件、显式正文、路径冲突与跨项目拒绝；既有外部编辑 CAS 用例继续保护章节。生产诊断矩阵为 `21 passed`，F05/F07/F08 全部转绿。`compileall` 与 `git diff --check` 通过；未运行真实 Provider、真实 vault、共享服务或 mutation battery。

## AW09 实施后的当前状态

新增 `backend/agent_task_policy.py#resolve_task_policy`，将作者/人物/继承目标三种知识模式统一成服务端冻结的任务政策。普通请求默认作者范围；继承目标仅在有效目标绑定人物时解析成该人物，显式人物缺 viewer、跨项目或已删除时明确拒绝。叙述口吻不扩大可见范围。目标、viewer 来源、知识模式及依赖身份参与指纹，起跑前重新核对；暂停 checkpoint、记忆/历史分支和上下文预览沿用同一政策身份。

必需资料在模型起跑前加入实际预备包，并记录与冻结 manifest 对应的消费事件；模型工具只能收窄上下文或选择已允许来源，不能将人物范围放宽成作者。历史对话按来源政策隔离，旧无 provenance 正文不承诺已清洗。前端沿用 `/` 菜单选择作者、指定人物和继承目标，`@` 只作为稳定 ID 来源引用；两套选择独立，既有授权模式保留。端到端测试发现，快速从人物 `/` 命令切到 `@` 时，延迟光标恢复会把下一次输入光标移回行首；加入输入版本保护后，人物搜索和标签选择恢复正常。

先以服务级与前端断言观察默认作者、viewer 缺失、目标继承、历史隔离及 `@`/`/` 独立性的失败，再实现。后端指定门 `tests/test_agent_task_policy.py`、`tests/test_agent_contracts.py`、`tests/test_agent_context_binding.py`、`tests/test_agent_context_scope.py`、`tests/test_agent_history_scope.py`：**61 passed / 1 warning**，vaultguard clean。Composer/services/state 为 **130 passed**；PromptBar/autocomplete/Composer 聚焦集为 **59 passed**。新增光标竞态用例旧代码为 RED，修复后通过；`npm --prefix frontend run typecheck` 与 `build` 通过，浏览器 `agent-author-mode` 使用 throwaway vault **1 passed**。生产构建保留已有的大 JS chunk 提示。

未运行真实 Provider、真实 `.storyide` vault、共享服务或 mutation battery。未提交/推送，原 checkout 保持不变；进入 AW10。

## AW10 实施后的当前状态

完整预设档案候选沿用 stable builtin field IDs 与现有 profile 所有者，不新增自定义数据层。人物、地点/位置、组织、阵营、世界、世界规则、物件/物品和术语的候选采用均写入现有 typed profile。Agent 的 schema/detail 读取只公开资格允许的预设类型/字段/值，不带扩展字段或作者资料文件；候选工具保持 propose-only pending。作者候选预览读取 before/after，勾选集经一条协调写入 entity 与 profile；相关来源 Markdown 使用 fingerprint CAS 并与数据库修改一起补偿，成功记录一个 Story Commit。建议属性仍由作者决定是否建字段。

profile/tool 合同先以 4 failed RED；AW10 后端指定套件为 60 passed / 1 warning，vaultguard clean。定向前端组件/service 为 36 passed，typecheck/build 通过，material-candidates 临时 vault 浏览器为 4 passed。浏览器补充的结构化 profile 场景验证采用前 profile 为空、采用后 profile.appearance 有值、实体 metadata 不含 profile。作者直接创建的 profile proposal 缺少 before.kind 曾导致列表字段身份为空，列表服务现在只补查 target kind；不会把实体/档案值返回在候选列表里。对应 API 用例 RED 1 failed 后 7 passed。

AW10 检查了十种 owner、一个值非法导致整批拒绝、源文件外部变更后拒绝且不覆盖、typed profile 写失败时文档和数据库共同回滚、author_only 扩展值不可被读取，以及 stage 不需要额外正典审批且不自动提交。生产 build 有已有的大 JS chunk 提示；浏览器 harness 提示分享/打印 vendor 资产缺失。未运行真实 Provider、真实 vault、共享服务或 mutation battery。

## 文件摘要

以下 SHA-256 是本次基线采集时 worktree 文件的字节摘要。它们包含复制来的共享 WIP；后续实现修改后应以 Git diff 和新验证为准，不以时间戳推断文件归属。

| 文件 | SHA-256 |
| --- | --- |
| `backend/agent_service.py` | `d5ff2d1dae7d56c3d428179f85628f542d0729abc48f22a497717cd1eb387fe0` |
| `backend/agent_store.py` | `fecfceeb814dc3363c29cde5cd79bf1b1ffe914c12c3ccb11147d8fdf0b6ccb3` |
| `backend/agent_tools.py` | `bcd9f9f6a1238c7395126a865b49a3dd43408cbf7bb395a644a275319982952e` |
| `backend/agent_tool_proposals.py` | `4bec0bed4c3dccd623f98b29595bf0012e65693ed8d5a3d9b6c96038376e2cb5` |
| `backend/story_review.py` | `10e36b68ca6a8cfef142ce591d5c7e80d900d991195eb8f882d3ece0e3c37f15` |
| `backend/agent_runtime/checkpoint.py` | `98f933505036bb1040e98cc5310d60006b82a3e9b5881d559d0e996b76de354f` |
| `backend/agent_runtime/runner.py` | `6f6a894fb0d797d392e59486dae067444a8c444ffe508736bbefaa9bffacf2e7` |
| `backend/context_prep.py` | `387113239aac2d5a6fe88571884258a3f99bbc78eb98baf7ea9e01e6e74cc9cc` |
| `backend/context_builder.py` | `c31c7fc2a483d49b498ae48066ef7a4b6c65a4b3a60e08902933805783e8e53` |
| `backend/agent_tool_files.py` | `06ace0fb9d30650bdbe29a1da798b7d3651e7a50563fa78c27d0fe467e91f046` |
| `backend/agent_tool_scope.py` | `3a5c06ab111bf6979ac5d4ec0c4632f3d8147c03ca67f796515c93a1d71a6a1f` |

## Execution constraint

No commit or push. Never read or mutate `data/.storyide/`; no server restart, mutation battery, or real-provider canary. Focused suites use temporary vaults and the isolated worktree vaultguard.
