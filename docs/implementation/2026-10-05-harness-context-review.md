# Harness 与上下文实现深入评审

日期：2026-10-05 至 2026-10-06。对象：当前工作树，HEAD `034173f83beb92c7518d2d7148afc4965a444ebb`。

## 1. 结论

**整体分工合理，暂不需要推翻 harness；当前上下文与恢复实现仍有确定的正确性缺陷，不能认定为完整、可靠的实现。**

本轮进一步确认 6 项问题：private 关系进入作者/项目模型输入、旧文件读取历史绕过 POV、审批恢复产生重复错误工具结果、混批提问丢失作者答案、完整模型请求预算没有收口，以及统一上下文预备入口误删作者合法资料段落。

它们不是上一份资料写入报告的 F01–F08 换名重述。上一份 LENGTH、重试和租约问题仍未修复，但本报告将其作为既有问题引用，未算入新增问题数量。

审查与证明全程只读产品源码；临时测试的文件、数据库写入均在独立临时项目。没有修改 DeepSeek 正在实施的功能、共享开发档案、真实故事库或模型配置，没有调用真实 Provider、运行 mutation 或提交 Git。

## 2. 生产链路与职责判断

```mermaid
flowchart TD
    A[作者请求与服务端配置快照] --> B[AgentService 接受并持久化请求]
    B --> C[预备包重建与版本校验]
    C --> D[历史读取与当前 scope 过滤]
    D --> E[已确认压缩摘要与历史预算]
    E --> F[CoreHarness 计划与当前指令]
    F --> G[唯一 core 模型循环]
    G --> H[Provider 序列化完整请求]
    G --> I[注册表与授权网关]
    I --> J[领域工具与操作日志]
    I --> K[审批或提问暂停]
    K --> L[checkpoint 与持久 interaction]
    L --> M[作者决定与恢复 transcript]
    M --> G
    G --> N[宿主结果与终态事务]
```

| 层 | 当前实际职责 | 判断 |
| --- | --- | --- |
| `backend/agent_core/agent_loop.py` | 通用模型循环、消息/工具执行与继续运行 | 单一权威循环合理；业务范围与项目持久化留在宿主 |
| `backend/agent_runtime/runner.py` | 将宿主计划、工具、指令、事件、暂停恢复适配到 core | 结构可保留；恢复 transcript 的构造有 H01/H02 |
| `backend/agent_tools.py` 与 adapters | schema、授权、预览、操作日志、领域 handler 与失败结果 | 网关统一是正确方向；领域读取与上下文包装的范围契约尚有分歧 |
| `backend/agent_service.py` / `agent_store.py` | 配置与项目绑定、来源校验、历史/记忆、调度、持久 checkpoint、终态 | 接线真实存在；应先修行为，再按上下文组装/恢复/终结边界拆分大模块 |
| `backend/context_prep.py` | 来源、范围、预算、去重、渲染、manifest 与输入指纹 | 统一预备入口有价值；兼容 builder 的参数改变了过滤语义 |
| Provider adapter | 中立消息与工具声明转 wire payload、SSE、取消与错误 | 必须在这里或其前置共享入口检查完整请求预算，不能只调小输出 |

### 当前做得正确的部分

- **新回合不会沿用上一回合的 system。** `_core_history_payload` 移除历史 system，harness 重新生成本轮授权、记忆与 Skill 指令。仅看到 `CoreHarness.run` 有“已有 system 就不补”的分支，不能据此报告生产沿用旧授权。
- **历史裁剪保护工具配对。** `bounded_core_history` 按 user 回合边界删除整轮，不能从工具消息中间裁开。大历史会退让为空，这是明确的预算行为。
- **压缩不是自动替换事实。** 摘要生成工具集为空、无变更能力；摘要先保持 preview，作者确认后才能成为 checkpoint。使用前比较 scope、覆盖前缀和内容 fingerprint；摘要以低信任连续性数据进入指令，保留不确定性，不作为正典。
- **预备包绑定了输入身份。** 请求、scope、选择、来源、窗口和包指纹参与 preparation ID，接受请求及起跑前会重建检查来源漂移。required 来源装不下时有明确拦阻。
- **最终打包没有只裁正文不改清单。** pack 的末尾按完整块退让，重新计算留下来源的预算，产物有实际 model_input hash；preview 校验会重新构建比较。未发现这一部分新的确定性缺陷。
- **成功持久化、事件投影和作者审批均有实际生产接线。** 不能把这些层描述为仅有接口或未接入的空壳。

证据入口：`backend/agent_service_resume.py#_core_history_payload`、`backend/agent_runtime/history.py#bounded_core_history`、`backend/agent_service_compression.py#_context_history_after_checkpoint`、`backend/agent_service_compression.py#confirm_context_compression`、`backend/agent_service.py#validate_context_preparation`。

## 3. 新增已确认问题

### C01 · P1 · private 关系经作者/项目预备包实际进入模型

**触发：** 项目有 `visibility='private'` 的关系，作者或项目范围调用 `get_current_context`，可显式选中该关系来源。

**实际：** `record_scope` 明确返回 allowed=False，理由是 private 不进模型，含作者范围；直接 `prepare_task_context(author_view)` 正确排除。但 `build_context(scope='author'/'project')` 和工具输出仍包含完整关系文本，manifest 标为 selected。本轮通过真实 `AgentService → CoreHarness → 生产注册表 → get_current_context` 捕获第二次模型请求，确认该关系确实在模型消息中，而非只在作者 UI DTO 中。

**根因：** builder 传 `apply_viewer_filter=(scope == 'pov')`；prepare 计算 enabled=False；`_apply_scope` 在 disabled 分支返回全部候选。这里把两个不同规则混为一个开关：全局 visibility 判定和 POV 认知投影。作者范围不需要 POV 裁剪，不等于可以绕过 private。

证据：`backend/context_builder.py#build_context`、`backend/context_prep.py#prepare_task_context`、`backend/context_prep.py#_apply_scope`、`backend/agent_tool_context.py#get_current_context`。现有 `tests/test_context_prep_service.py#test_a_private_record_stays_out_of_the_author_tier_package` 只覆盖 direct prepare，未覆盖兼容 builder 和生产工具。

复现：`test_private_relationship_cannot_reach_model_through_prepared_author_context`；对照脚本 `context-followup/probe_author_embedded.py` 同时验证 author/project/POV 三档，POV 正确排除。

**修复验收：** visibility 始终检查；POV 才执行人物信念、视角名单及无法判断自由文本的限制。至少覆盖 direct prepare、build_context、prepared/fallback get_current_context 和真实模型请求。保留作者可见的普通 canon 与允许的 POV-limited 资料，不能靠把整个作者范围降成 POV 通过测试。仅 relationship 当前有相应 visibility 契约，本次未虚构 private fact 来作证据。

### C02 · P1 · 旧作者文件读取历史绕过本回合 POV

**触发：** 第一个回合在 author 范围通过真实 `read_file` 读取 `人物.md`；第二个回合在同一会话切到一个有效人物的 POV。

**实际：** POV 直接 `read_file('人物.md')` 被服务器拒绝，显示 workspace path not found；但模型实际收到的旧 ToolResult 仍含该文件原文。首回合的 assistant 只说“读取已完成”，未复述隐藏文本，所以此证明不依赖 assistant 自述污染。

**根因：** `_message_records` 只识别 JSON 中的显式记录身份；调用 `_records_inside` 时没有传文件路径到章节的索引。规则文档的原文返回也没有可裁决 record ID。`scope_history_for_turn` 对 records 为空的 ToolResult 原样保留，没有按照工具名、路径、来源范围及不可判断内容处理。直接读取防线与历史防线不一致。

证据：`backend/agent_tool_scope.py#_message_records`、`backend/agent_tool_scope.py#_records_inside`、`backend/agent_tool_scope.py#scope_history_for_turn`、`backend/agent_tool_files.py#read_file`。

复现：`test_author_rule_file_history_cannot_enter_later_pov`，证据 `history-rule-evidence.json`。它在真实生产模型输入边界断言，直接 POV 读取拒绝先作为对照验证成功。

**修复验收：** 历史工具结果携带稳定来源/路径和本次可裁决的 provenance；复用直接读取规则，包括 project free text/规则文档、路径对应章节以及不可判断材料。无法安全重判的故事工具原文应替换为保持 call/result 配对的占位，而不是免检。相关历史还会作为压缩输入，修复必须覆盖压缩源；不要通过正文关键词替换来伪装过滤完成。

### H01 · P1 · 同批“先读后审批”恢复产生一份成功和一份空错误结果

**触发：** 一个 assistant response 同时提出 read_file 和 write_file，读取已完成，写入等待作者批准。

**实际：** checkpoint 的 executed IDs 含 read。批准后续跑，模型收到同一 `read-1` 的两份 ToolResult：原始成功结果，以及 replayed=True、operation_id=''、空文本、is_error=True 的重造结果。

**根因：** `plan_resume` 对 checkpoint executed 和 journal applied 取并集后，为所有已执行调用用 operation 重造结果。读取没有 mutating operation 行，于是 `_replayed_result` 产生空错误；runner 只删除 deferred 占位，未替换/去重原成功读取结果。

证据：`backend/agent_runtime/checkpoint.py#plan_resume`、`backend/agent_runtime/checkpoint.py#_replayed_result`、`backend/agent_runtime/runner.py#resume`、`backend/agent_runtime/runner.py#_without_settled_deferrals`。

复现：`.planning/2026-10-05-core-agent-review/runtime-followup/test_same_batch_resume.py#test_same_batch_read_result_survives_approval_once`。该证明使用真实宿主循环、checkpoint 与审批恢复，领域 handler 使用现有中立测试注册表。确定性模型继续返回文本，所以 turn 最后成功；这不证明真实 Provider 接受重复 ID，也不应把未知兼容表现当成已确认 HTTP 错误。

**修复验收：** 读取结果优先复用 checkpoint 中真实 ToolResult，mutating operation 使用已确认回执；每个 call 只能结算一次。发请求前校验 1 call : 1 result、顺序合法、没有未结算 deferral。覆盖同批 read/write、多次审批、已应用工具和错误工具，不仅测试“第一轮只读、第二轮才写”。

### H02 · P1 · 审批与提问混批恢复丢失作者答案

**触发：** 同一 assistant response 既申请 write_file 审批，又调用 ask_user_question；作者分别批准写入并提交答案。

**实际：** 答案已存在 durable interaction，但模型第二次请求不含答案，而包含“等待作者回答后继续”的再次挂起 ToolResult；回合最终仍可 succeeded。独立 reviewer 的中立注册表显示提问 handler 被运行两次，根任务用真实生产 `ask_user_question` 再次确认答案遗漏。

**根因：** service 生成带答案的 resume_prompt，混批却走 harness.resume；prompt 仅作为 planning_prompt 使用，没有成为模型消息。恢复把已答 question 当未执行调用再次运行，handler 仍产生 deferral。`resume_suspended_turn` 仅用 ID 判断“配平”，把再次挂起也计成完成。

证据：`backend/agent_service_resume.py#_question_resume_prompt`、`backend/agent_service_resume.py#_core_resume_ready`、`backend/agent_service_streaming.py#_drive_harness`、`backend/agent_runtime/checkpoint.py#resume_suspended_turn`、`backend/agent_runtime/runner.py#resume`、`backend/agent_tools.py#_ask_user_question`。

复现：`test_production_mixed_batch_preserves_author_answer`，证据 `production-mixed-evidence.json`。同时有 reviewer 的 `test_answer_to_question_in_mixed_batch_reaches_resumed_model` 对照。

**修复验收：** 作者问题答案转换为该 tool call 的终结结果或明确的模型消息，不能重跑已回答工具。配平必须检查结果终态，未决/再次 deferred 就继续 waiting_user。覆盖 approval+question 两种决定顺序、多个问题、拒绝、取消与重启；作者每次回答在模型请求中准确出现一次。

### C03 · P1 · 完整请求预算未校验，局部预算不能保证模型窗口

当前有检索 token 预算、history 字符上限、各工具返回上限、输出 reserve，但没有对**最后完整请求**统一约束。

**复现：** 配置 4096 的服务端 context window，提交一个参数上限允许的 6000 字符中文请求。实际生产 loop 仍进入 stream_fn。用同一 transcript 调用生产 Provider 的 `build_payload`，得到 63 个工具声明和 max_tokens=358。按项目已有 `estimate_context_tokens`：messages=7186、tools schema=12389，合计含输出为 19933，远超 4096。

这里证明的是请求构造违反项目自己的预算估算，并未使用真实 tokenizer 或真实 Provider，不能把这些数字称为实际账单 token，也未声称已测得某品牌的 context_length_exceeded。

**根因：**

- `context_input_char_budget` 使用 input_tokens×3，不能作为中文 token 上限的保证；历史字数也不是整个模型输入。
- `_max_tokens_for` 只用 `messages.content` 的 chars//3，遗漏 tools schema、tool call arguments 等，也没有使用上下文预备层的中文估算方法。
- 剩余空间为负时只是把输出压到至少 1，仍构造请求。
- 生产 `CoreHarness._config` 未接每次请求的 context transform/prepare gate；起跑时裁过历史之后，后续工具结果继续累积，不重新核对完整窗口。

证据：`backend/agent_harness.py#context_input_char_budget`、`backend/agent_service_preparation.py#_prepare_claimed_run`、`backend/agent_runtime/runner.py#_config`、`backend/agent_runtime/provider.py#_max_tokens_for`、`backend/agent_runtime/provider.py#build_payload`。

复现：`test_small_window_actual_request_obeys_own_token_estimator`，证据 `request-budget-evidence.json`。预备包预算本身的最终裁剪可以正确，整体请求依然超预算，二者不能混为一个验收。

**修复验收：** 在每次 dispatch 前对最终 system、history、prompt、工具参数/结果、tools schema、记忆、摘要、Skills 和输出 reserve 使用一致的完整估算。保留消息配对和 required 材料；无法容纳时明确拒绝或经作者确认压缩，不发送一个已知超限请求。小窗口工具集过大时应明确报告或按任务选择稳定工具集，不能只把 max_tokens 调小。覆盖中文、大 schema、长工具调用参数、逐轮增长、审批恢复与压缩请求。

### C04 · P2 · direct 作者预备入口误删合法嵌入段，清单未说明

**触发：** 作者指定笔记/章节中有 `<!-- storyide:fact:稳定ID -->` 标记，标记后包含只在该笔记里的合法细节。记录允许作者读取，verdict 的 epistemic='canon'。

**实际：** `_clip_embedded_records` 和 direct `prepare_task_context(author_view)` 去掉标记后的笔记细节；它可能从另一路结构化 fact 保留 canon value，但笔记独有内容已经丢失。产物仍显示 embedded_withheld=0，也没有对应 omitted 说明。

**根因：** 对 allowed 的认知记录也无条件执行 `belief_projection_text`，而该函数只认识人物 confirmed/believed/misbelieved/doubted，不认识作者 canon；返回 None 后嵌入块被跳过。

证据：`backend/context_prep.py#_clip_embedded_records`、`backend/scope_projection.py#belief_projection_text`。复现：`context-followup/probe_author_embedded.py` 的 helper/direct prepare 两层结果。

当前兼容 build_context(author/project) 因 C01 整体绕开 scope，暂时掩盖了这个删除问题。**不能只打开过滤开关就宣布 C01 修好**，必须同时区分全局 visibility 与 POV 信念投影。

**修复验收：** 作者允许的 canon 原文段保持完整；仅 POV 按人物信念替换。每次实际裁剪都要使清单、原因、模型输入和 hash 一致。覆盖 author 允许段、author private 段、POV confirmed/misbelief/unknown 与多标记笔记。

## 4. 上下文的正确理解与设计边界

### 预备包是冻结快照，主要由工具取入模型

`_context_bundle_for` / 起跑 preflight 预备并校验材料，但生产首个模型请求并不自动加入整个 model_input。`get_current_context` 读取 `prepared_context_bundle` 后，材料作为 ToolResult 进入后续模型请求；memory、确认摘要和选择的 Skills 是额外 system 数据块。

所以“预览里看到了某项资料”不等于“模型已读到”；一个未调用上下文工具的 direct 回答未必消费了资料包。当前指令会引导读章和上下文，不能把这一提示词要求当成每种工作流的硬证明。对必须依赖目标资料的写作/审计工作流，可明确约束必须消费哪些来源并记录 evidence；无需给所有普通聊天强制装入整库。

`get_current_context` 的冻结包是为了保持作者预览与本轮材料一致，**不是实时重新读取**。写入后的验证应依赖领域读取、新 revision 和操作回执；不能用同一冻结包的返回来证明“刚才的新值已被读到”。本轮没有把这种已声明的快照选择本身报告成缓存 bug。

### POV 并非严格清洗所有对话文本

`scope_history_for_turn` 明确保留旧 assistant/user 正文，assistant 会产生 `history_prose_unbounded` 提示；缺少 POV 时的当前 WIP 也保留对话并移除工具调用，以维持“按方案一来”的指代。

这是明确的设计取舍，不等于系统保证了所有历史都已按本回合 POV 净化。如果作者模式曾在回答中复述秘密，切换 POV 后该正文仍可进入模型。若产品要求同一会话能严格切换人物知识范围，应增加来源标注、视角上下文分支或经审阅的可见摘要，不能依赖关键词擦除或仅打一条 warning。C02 是独立于此取舍的工具历史缺陷。

### project_summary 没有被确认经当前模型 DTO 泄露

builder 的 project_summary 包含作者工作台盘点；当前 get_current_context 的返回字段没有将整份盘点自动送模型。首请求也未自动序列化整个预备 bundle。因此没有仅凭 project_summary 含原始名称/摘要就报告新增泄露。未来改自动注入时必须重新核对字段边界。

### checkpoint 还存在需补合同的加固项

生产恢复实际检查 tools fingerprint。checkpoint 中虽有 config/instructions fingerprint 字段，本次未找到完整的生成与恢复比较接线。这里尚未提供足以断言实际错误结果的配置漂移复现，因此仅建议补充合同：哪些配置、scope、指令、工具集允许在暂停后改变，哪些必须拒绝或重新预览；不可只以数据库有字段当作防线已完成。

本轮没有确认 dedupe 派生 source ID 与排除原 ID 的生产可达错误，也没有把它计为问题。

## 5. 建议修复次序

1. **封闭模型可见性：** C01/C02。统一全局 visibility、POV 投影、原文来源与历史/压缩的重判规则；同时补 C04，避免修复泄露却丢作者材料。
2. **统一恢复消息构造：** H01/H02。建立一个根据 checkpoint、操作回执和 interaction 决定构造下一请求的入口，检查每笔调用的唯一、真实、终结结果。不要在多层分别猜是否已配平。
3. **统一每请求预算：** C03。最终 payload 才是预算对象，各段局部上限保留为第二层保护。
4. **收敛状态合同：** 与前报告 F05 的 LENGTH 完成语义、F04 重试、F06 租约恢复一并列为验收场景；保留单一 core 循环和作者审批模式。

先将诊断转为正式 focused failing tests，再做最小修复。当前不适合为“清理架构”整体重写 AgentService/AgentStore，也不需要复制一个独立 agent/harness 或新的上下文存储来绕开这些问题。

## 6. 本轮验证与交付边界

| 验证 | 实测结果 | 边界 |
| --- | --- | --- |
| context budget/binding/compression/scope、prepare service/fixture、checkpoint、loop guard、core runner、connection scope | 112 passed / 1 failed，71.03s | 唯一失败为 Windows 创建 symlink 的 WinError 1314；尚未进入产品逻辑，不改断言、不算通过 |
| 生产注册表临时证明 | 4 个正确性断言失败，3.31s | 分别是 C02/C03/C01/H02；明确的当前缺陷证据，无网络模型 |
| 独立 harness 恢复证明 | 2 个正确性断言失败，1.99s | H01/H02；中立测试领域 handler，真实宿主/core/checkpoint |
| 作者预备与 private 三档对照脚本 | exit 0，结果字段证明 C01/C04 | 观察脚本成功运行不等于产品通过；仅替换离线 RAG 边界 |
| 记忆、历史、规划、知识合同及 RAG 失效补充回归 | 178 passed，17.97s | vaultguard clean；1 项 Starlette 弃用提示 |

失败测试完整名：`tests/test_k01_context_baseline.py::test_baseline_temp_root_accepts_database_path_through_symlink_alias`；错误 `OSError: [WinError 1314] 客户端没有所需的特权`。

本轮 backend 源码摘要检查：220 个文件在 before/after 快照中全部一致，无新增、删除、修改，HEAD 不变。这仅描述该验证窗口的后端文件；不覆盖同期前端变化，也不是整个资料专项验收。

本地证据目录 `.planning/2026-10-05-core-agent-review/`：

- `harness-context-regression.log`、`harness-memory-history-regression.log`：当前回归日志。
- `test_harness_context_proofs.py`、`harness-context-proofs.log`：根任务生产工具证明。
- `history-rule-evidence.json`、`private-author-model-evidence.json`、`production-mixed-evidence.json`、`request-budget-evidence.json`：捕获的实际请求或生产序列化结果。
- `runtime-followup/test_same_batch_resume.py`、`harness-runtime-proofs.log` 与两份恢复请求 JSON：独立 reviewer 场景及根任务复跑。
- `context-followup/probe_author_embedded.py/.json`、`context-policy-proofs.log`：作者嵌入块与三档 private 对照。
- `sources-harness-before.json`、`sources-harness-after.json`、`sources-harness-final.json`：后端源码摘要；final 包含补充回归结束后的复核，220 个文件仍全部一致。

该目录属于本机评审临时证据，包含随机临时路径/ID，不是已提交 fixture。复现 pytest 前缀为 `PYTHONPATH=tests`、`PYTHONIOENCODING=utf-8`，使用项目 `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -p vaultguard`。所有诊断只写 pytest 临时目录；正确性断言在修复前应失败。

本轮未执行真实 Provider canary、浏览器、前端构建、全量 Python 或 DeepSeek 资料专项最终验收。上一份 [核心 Agent 写入评审](2026-10-05-core-agent-review.md) 的测试数字只代表那次运行，本报告不重新借用为当前验证。
