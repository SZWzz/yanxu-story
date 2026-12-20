# 后端巨石职责盘点（只读）

盘点日期：2026-10-02。状态：**只读分析，未改任何运行时代码**。本文是持续可引用的专项盘点附件，不是开工记录，不替代 N/M 计划授权，也不判定“文件大就是缺陷”（沿用 R 进度文档的口径：职责混装才是判据）。

- 依据：AST 结构统计 + 逐模块静态 import 图 + 方法级外部调用面（`.name(` 在 `backend/`、`tests/`、`scripts/`、`mcp_server/` 源码语料中的出现次数）+ 关键词职责分类（近似，见 §7）。
- 工具（未提交、未纳入任何门）：`.scratch/monolith_inventory.py`、`.scratch/monolith_methods.py`、`.scratch/classify_contexts.py`、`.scratch/importers.py`。
- 树状态：HEAD `bc8c5f3`，工作树带既有未提交改动。分析对象按下表 sha256 前 12 位锁定；分析期间检测到并发写入者（见 §7）。

| 文件 | 行数 | sha256[:12] | 类/主类型 | 方法数 | 表 |
| --- | --- | --- | --- | --- | --- |
| `backend/story_state.py` | 7887 | `a3d1892c9e46` | `StoryStateStore` L389-7887 | 199 | 24 |
| `backend/agent_store.py` | 7208 | `a5e88533f960` | `AgentStore` L363-7208 | 148 | 20 |
| `backend/story_knowledge.py` | 4027 | `267bc5f3cb6d` | 无类，89 顶层函数 | — | 0 |
| `backend/agent_service.py` | 3869 | `f05f304f7ccb` | `AgentService` L273-3869 | 81 | 0 |
| `backend/story_narrative.py` | 2618 | `7bb5682968f0` | `NarrativeStore` L159-2618 | 65 | 0（表在 `story_schema`） |
| `backend/ai.py` | 2463 | `25431c3e0526` | 56 顶层函数 + 12 类 | — | 1 |
| `backend/story_rag.py` | 2132 | `fe4a17370fff` | 无类，59 顶层函数 | — | 5 |
| `backend/agent_tools.py` | 1829 | `5f23220a0fe9` | `AgentToolRegistry` L754-1173 等 | — | 0 |
| `backend/context_prep.py` | 1756 | `b6e6a769088c` | 无类，27 顶层函数 | — | 0 |
| `backend/document_service.py` | 1721 | `4b5046e4f789` | `DocumentService` L45-1721 | 59 | 0 |
| `backend/main.py` | 1577 | `92c6655e3123` | 无类，62 顶层函数 | — | 0 |
| `backend/utils.py` | 1224 | `beee33e01fd7` | 无类，35 顶层函数 | — | 0 |

## 1. 结论

**真正的巨石 5 个**（多职责 + 高耦合 + 高回归面）：

| 候选 | 一句话职责混装 | 建议 |
| --- | --- | --- |
| `story_state.py` | 连接/事务/schema/迁移 + 14 个领域块 + 图投影 + commit-restore 引擎 | **最后动**（44 importer，116 处文档锚点） |
| `agent_store.py` | schema/迁移 28.5% + 任务批 + 会话回合 + 租约 + 交互 + 制品 + 操作日志 + 事件/SSE | 先外提 schema/迁移代码，再逐组 repository 化 |
| `agent_service.py` | 回合执行 47.8%（`_run_turn` 单方法 870L）+ 制品应用/恢复 + 上下文预览 + SSE | `_run_turn` 阶段化属**行为重构**，需要阶段级特征测试 |
| `story_knowledge.py` | 规则文档解析/写回 45% + 记录 markdown 块 24% + 图构建 13% + 标签 7%（+602L 内嵌引擎） | 拆成 4 个模块并把内嵌引擎提出来 |
| `ai.py` | provider 注册/解析 26% + 模型设置 24% + 目录缓存 17% + 输出校验 12% | 按 4 块拆 |

**半边巨石 5 个**：`story_narrative.py`、`story_rag.py`、`context_prep.py`、`document_service.py`、`main.py`。其中只有 `story_rag.py`（4 套同构 settings CRUD）和 `main.py`（15 个 `get_*` service locator）值得动；其余不建议。

**明确不候选**：`document_service.py`（R04 收口的唯一 writer owner）、`document_store.py`、`note_index.py`、`story_review.py`、`story_jobs.py`、`story_backup.py`、`upgrade.py`、`provider_credentials.py` —— 都是单一 owner。

**建议顺序**：`utils.py` → `story_knowledge.py` → `ai.py` → `agent_store.py`（schema 外提）→ `agent_service.py`（阶段化）→ `story_state.py`。

## 2. 硬约束（先于任何拆分决定）

1. **事务与 schema owner 不可拆。** `StoryStateStore.__init__`（L392）/`_assert_supported_schema_before_write`（L416，71L）/`_open_connection`（L488）/`connection_scope`（L504）/`transaction`（L531，32L）是唯一写入门；`AgentStore._connect`（L372）与 `_preflight_task_schema`（L387，143L）同理。R05 已把“子协作者共用连接、不各自 `commit`”写进 handoff，拆分不得复制提交逻辑。
2. **DDL 已分三个 owner，禁止第四处。** `story_state._initialize`（L564，542L，24 张核心表）+ `story_schema.py` 的 `NARRATIVE_SCHEMA`（14 张 review/jobs/narrative 扩展表，唯一调用者是 `story_state.py` 第 37 行的 import）+ `agent_store._initialize_task_schema`（L986，419L，20 张 agent 表）。合计 58 张表。
3. **hub 必须保留同名 facade。** importer 数：`story_state` 44、`utils` 21、`agent_store` 11、`story_knowledge` 11、`ai` 9、`document_service` 8、`story_narrative` 7、`agent_tools` 6、`story_rag` 5、`agent_service` 3。（`agent_service.py` 是特例：importer 少，但文档锚点 182 处最多。）
4. **拆环手段已有先例。** `story_state` → `AgentStore` 是方法体内 lazy import（L478），`story_state` → `NarrativeStore` 同样（L7337、L7599）。
5. **已确立的拆分模式（R05/R06）**：把纯规则/纯 schema 提到无 I/O 的专用模块，Store/Service 保留 facade 委托 —— `story_graph_rules.py`、`story_timeline_rules.py`、`story_schema.py` 都是这么来的。

## 3. 逐个盘点

### 3.1 `story_state.py`：14 个职责块

`StoryStateStore`：199 方法、方法体 7248L、24 张表、44 importer、78 个测试文件、116 处文档锚点。

| 职责块 | 方法数 | 行数 | 占比 | 代表符号（行号） |
| --- | --- | --- | --- | --- |
| proposals/commits | 16 | 1141 | 15.7% | `restore_commit` L7590(298L)、`diff_commit` L7442(131L) |
| schema/连接/事务/迁移 | 16 | 1029 | 14.2% | `_initialize` L564(542L)、`_migrate_knowledge_revisions` L1107(101L) |
| relationships/positions | 33 | 908 | 12.5% | `update_relationship` L4155(127L)、`add_relationship_episode` L4682(97L) |
| threads/thread nodes | 16 | 515 | 7.1% | `update_thread` L2609(102L)、`update_thread_node` L5499(86L) |
| cognition/disclosure | 19 | 491 | 6.8% | `record_cognition` L5849(60L) |
| graph/search | 5 | 486 | 6.7% | `story_graph_neighborhood` L3184(303L)、`search_story` L3618(42L) |
| scope/visibility | 12 | 439 | 6.1% | `record_scope` L6123(209L) |
| catalogs | 16 | 393 | 5.4% | `move_catalog` L2883(55L) |
| chapters | 16 | 391 | 5.4% | `update_chapter` L1990(121L)、`create_chapter` L1786(78L) |
| facts | 11 | 387 | 5.3% | `create_fact` L2229(86L)、`update_fact` L2354(72L) |
| projects | 9 | 295 | 4.1% | `delete_project` L1599(119L) |
| events | 10 | 262 | 3.6% | `update_event` L5242(94L) |
| assets/records | 11 | 242 | 3.3% | `add_asset` L6478(43L) |
| entities | 7 | 218 | 3.0% | `create_entity` L3694(57L)、`update_entity` L3841(82L) |

（分类为关键词近似；“未归类”仅 `list_entities` 46L 与 `_table_exists` 5L。）

**关键发现 1：commit/restore 是横切关注点，不是可分离模块。** `_restore_*_rows` 散布在 6 个领域里：

| 恢复步骤 | 行号 | 大小 |
| --- | --- | --- |
| `_restore_catalog_rows` | L3086 | 83L |
| `_restore_story_phase_rows` | L4911 | 224L |
| `_restore_visibility_grant_rows` | L6657 | 47L |
| `_restore_asset_rows` | L6705 | 40L |
| `_restore_cognition_rows` | L6746 | 113L |
| `_restore_workflow_rows` | L7131 | 200L |

配套的 `_story_snapshot` L7332(47L)、`_workflow_snapshot_rows` L7095(35L)、`diff_commit` L7442(131L)、`restore_commit` L7590(298L)。因此“把 proposals/commits 拆出去”（按行数看是最大的一块）**必须先把每域的 snapshot/restore 定义成协议**，否则只能复制粘贴 6 份行恢复逻辑。

**关键发现 2：读侧最自然的一刀是图投影。** graph/search 486L 中 `story_graph_neighborhood` 单方法 303L，`story_graph_for_scope` L3488(18L) 委托 `_story_graph_for_scope_snapshot` L3507(110L)。R05 已示范纯规则外提，图投影是“纯 DTO 组装 + 一次读事务”，无写入副作用；代价是它读 12+ 张表。

**关键发现 3：写侧最高频入口决定 facade 成本。** 外部调用面：`create_entity` 210、`create_relationship` 76、`record_cognition` 77、`create_chapter` 72、`create_fact` 72、`get_chapter` 74 —— 全部必须保留同名 facade 或同步改 44 个 importer。

### 3.2 `agent_store.py`：9 个职责块，schema 占 28.5%

`AgentStore`：148 方法、方法体 6654L、20 张表、11 importer、30 个测试文件、55 处文档锚点。

| 职责块 | 方法数 | 行数 | 占比 | 代表符号 |
| --- | --- | --- | --- | --- |
| schema/连接/迁移 | 31 | 1897 | 28.5% | `_initialize_task_schema` L986(419L)、`_initialize` L531(290L)、`_preflight_task_schema` L387(143L)、`_create_task_batch_tables` L904(54L) |
| tasks/batches | 31 | 1434 | 21.6% | `request_task_batch_resume` L2172(137L)、`_task_batch_public` L1765(116L)、`accept_task_summary` L2793(128L) |
| sessions/turns | 26 | 804 | 12.1% | `create_turn` L3589(160L)、`update_turn` L3769(77L)、`list_sessions` L3362(70L) |
| attempts/leases | 12 | 501 | 7.5% | `claim_attempt` L3905(70L)、`_create_resume_attempt_connection` L4821(89L) |
| interactions | 7 | 464 | 7.0% | `persist_deferred_interaction` L4073(167L)、`resolve_interaction` L4911(144L) |
| events/SSE/timeline | 16 | 441 | 6.6% | `compact_agent_events` L7025(138L)、`append_event_batch` L6711(76L) |
| artifacts | 7 | 412 | 6.2% | `revise_artifact` L5501(186L)、`_stage_artifact_connection` L5196(92L) |
| operations/journal | 8 | 282 | 4.2% | `reconcile_operation` L6253(91L)、`update_operation` L6164(88L) |
| history/checkpoints | 5 | 128 | 1.9% | `save_history_envelope` L4405(70L) |

（未归类：`finalize_success` 116L、`finalize_terminal` 97L、`_recovery_candidate_spec` 66L。）

**发现**：约三成体积是 schema 与迁移，且 N07（Agent schema v9）后新增集中砸在任务与事件两组。`_initialize_task_schema` 已经 419L 单方法 —— 这是“先外提、后拆领域”的最低风险目标。外部调用面最大的仍是 `create_session` 268、`create_turn` 132、`claim_attempt` 103。

### 3.3 `agent_service.py`：`_run_turn` 单方法 870L

`AgentService`：81 方法、方法体 3495L、3 importer、27 个测试文件、**182 处文档锚点（全库最多）**。

| 职责块 | 方法数 | 行数 | 占比 |
| --- | --- | --- | --- |
| turn 执行/准入 | 24 | 1672 | 47.8% |
| artifact apply/recovery | 18 | 721 | 20.6% |
| session/context 预览 | 18 | 378 | 10.8% |
| interaction 解决 | 2 | 138 | 3.9% |
| task batch | 2 | 132 | 3.8% |
| SSE/timeline/事件恢复 | 5 | 103 | 2.9% |
| retry/cancel | 3 | 92 | 2.6% |
| failure 叙述 | 2 | 44 | 1.3% |

单方法最大值：`_run_turn` L2590-**870L**、`submit_message` L1733(215L)、`continue_recovery_candidate` L1091(127L)、`reconcile_operation` L1436(104L)、`_plan_artifact_write` L833(100L)、`_recover_artifact_apply_after_document_commit` L1313(99L)、`resolve_interaction` L3631(98L)、`resume_task_batch` L579(96L)。

**发现**：这里的问题不是“文件里塞了多个不相关领域”，而是**一个 870L 方法的阶段混装**（准入 → 上下文装配 → provider 流 → 工具事件 → 持久化 → 终态）。搬文件不会改善；阶段化是行为重构，需要比 R 轮更强的 RED/GREEN 证据（例如按阶段冻结事件序列与终态）。

### 3.4 `story_knowledge.py`：4 个不相关职责 + 602L 内嵌引擎

无类，89 个顶层函数（105 个含嵌套）、0 张表、11 importer、6 个测试文件、43 处文档锚点。

| 职责块 | 函数数 | 行数 | 占比 |
| --- | --- | --- | --- |
| rules 文档解析/写回 | 48 | 1789 | 45.4% |
| story record markdown 块 | 22 | 936 | 23.8% |
| graph 构建 | 10 | 507 | 12.9% |
| tags | 7 | 289 | 7.3% |
| 同步用例 | 2 | 70 | 1.8% |

**关键发现（全库内聚最差的结构性证据）**：`sync_story_rule_documents`（L2046-2647，**602L**）内部用嵌套闭包实现了一个 reconciliation 引擎 —— `process_entity` L2111(53L)、`process_relationship` L2190(57L)、`process_fact` L2248(58L)、`can_reconcile` L2424(9L)、`remove_stale_record` L2454(66L)；另有 `protect` 藏在 `_without_markdown_comments` L204、`add_relation` 藏在 `_parse_rule_document_content` L494。这 7 个符号对其他模块完全不可见、不可单测。

### 3.5 `ai.py`：4 个职责块

56 个顶层函数 + 12 个类、1 张表（模型设置）、9 importer、20 个测试文件、89 处文档锚点。

| 职责块 | 定义数 | 行数 | 占比 | 代表符号 |
| --- | --- | --- | --- | --- |
| provider 注册/解析/密钥 | 14 | 557 | 26.1% | `provider_for`(96L)、`resolve_provider_api_key`、`agent_wire_headers`、`test_provider`(31L) |
| model settings/snapshot | 13 | 522 | 24.4% | `update_model_settings`(183L)、`_public_settings`(93L)、`_refuse_if_provider_config_drifted`(38L) |
| 模型目录/models.dev 缓存 | 14 | 359 | 16.8% | `list_provider_models`/`list_provider_options`(245L)、`_load_models_dev_catalog`(57L) |
| 输出校验/任务协议 | 11 | 264 | 12.4% | `validate_story_output`、`story_task_output_protocol`(73L)、`StoryTaskContract` |

（未归类含 `OpenAICompatibleProvider.generate` L859(156L)、`list_model_details` L1022(71L)、`build_payload`(16L)、`decode_response`(11L)。）

**发现**：密钥**存储**已独立在 `provider_credentials.py`（Fernet + 独占锁 + 原子写，606L，4 个测试文件），`ai.py` 只负责解析顺序（环境变量 vs 存储 vs legacy），没有第二份凭证所有权 —— 拆分时不要动这条边界。

### 3.6 `utils.py`：6 块杂物袋（建议第一个动）

35 个顶层函数、0 张表、**21 importer（全库第 2）**、8 个测试文件、14 处文档锚点。

| 职责块 | 函数数 | 行数 | 占比 |
| --- | --- | --- | --- |
| notes CRUD + 搜索/反链 | 10 | 431 | 41.0% |
| index cache/pagination/路径安全 | 11 | 171 | 16.3% |
| tags | 3 | 141 | 13.4% |
| templates | 3 | 136 | 12.9% |
| folders | 6 | 120 | 11.4% |
| attachments | 2 | 38 | 3.6%（R08 已迁 owner，此处是 facade） |

**发现**：无表、无事务、无循环、纯函数 —— 拆分的机制性风险最低，而 importer 面只比 `story_state` 低。R08 已经示范过“先迁 owner、旧路径留 facade”，这里可以整套复用。适合作为**试点**来量工具链成本。

### 3.7 半边巨石与不候选

| 文件 | 结构 | 判定 |
| --- | --- | --- |
| `story_narrative.py` | `NarrativeStore` 65 方法 2378L，0 表（表在 `story_schema`），10 个测试文件 | 单 owner（叙事导演状态 + 交付制品），暂不建议 |
| `story_rag.py` | 检索管线 26 定义 1135L + **4 套同构 settings CRUD** 28 定义 688L（5 张 settings/index 表） | 可把 4 套 settings 参数化成一个 owner；检索管线内聚，不建议动 |
| `context_prep.py` | `prepare_task_context` 447L + `_pack` 300L，单一公开入口，只有 2 importer | 内聚，不建议动 |
| `document_service.py` | `DocumentService` 59 方法 1594L，R04 收口的唯一 writer owner | 不建议动 |
| `main.py` | 62 顶层函数：15 个 `get_*` service locator + lifespan + `create_app`；124 处文档锚点 | R02/R03 已定性为组合根，动它牵动全部路由合同 |
| `note_index.py` / `document_store.py` / `story_review.py` / `story_jobs.py` / `story_backup.py` / `upgrade.py` / `agent_memory.py` | 单 owner，700–1400L | 不建议动 |

## 4. 成本模型（并更正上一轮口头结论）

| 成本项 | 实测 |
| --- | --- |
| 文档锚点（`backend/X.py` 路径引用） | `agent_service` 182、`agent_tools` 135、`main` 124、`story_state` 116、`ai` 89、`agent_store` 55、`context_prep` 51、`context_builder` 51、`story_knowledge` 43、`story_rag` 36、`story_backup` 29、`document_service` 23、`utils`/`story_narrative` 14、`agent_memory` 11、`story_review` 9；全库 1296 处 |
| mutation battery | 382 条 entry，但只有 **37 条**引用 backend 路径字面量；本盘点对象命中 `story_state` 4、`agent_store` 4、`story_rag` 1，`agent_service`/`story_knowledge`/`ai`/`utils` **0** |
| 回归覆盖 | `story_state` 78 个测试文件、`agent_store` 30、`agent_service` 27、`agent_tools` 32、`ai` 20、`story_jobs` 13、`document_service` 11、`story_narrative`/`story_review` 10、`context_builder` 9、`utils` 8、`agent_memory` 7、`story_knowledge` 6、`story_rag` 5、`context_prep` 2 |
| 打包 | `pyproject.toml` 第 85 行的 `packages` 是显式列表；新增子包必须登记，否则 `scripts/p10_install_start_proof.py` 报缺模块 |
| 守卫 | `tests/test_backend_organization_boundaries.py` 有前缀依赖规则与**硬编码**纯模块路径（`backend/story_graph_rules.py`、`backend/story_timeline_rules.py`） |

**更正**：上一轮口头说过“382 条变异锚点会整批失效”。实测不成立 —— 变异电池只触及本盘点对象 9 条，主要成本在**文档锚点**（`agent_service` 182、`story_state` 116）与 **importer/facade**（44 + 21）。以本文为准。

## 5. 建议顺序与每步守卫

| 步 | 目标 | 先写的 RED |
| --- | --- | --- |
| 1 | `utils.py` 按 6 块拆（attachments 保持 facade）—— **已实施，DEV-20261002-013** | 新模块 import/职责守卫 + “旧路径 facade 与原实现同输入同输出”等价用例 |
| 2 | `story_knowledge.py` 拆 rules / record-docs / graph / tags，并把 `sync_story_rule_documents` 的 5 个闭包提为顶层可测函数 | 现有 6 个测试文件 + “sync 前后 story 状态与写回字节不变”快照用例 |
| 3 | `ai.py` 拆 settings/snapshot、catalog、providers、validation | R01 风格的 provider/设置契约差分（OpenAPI/环境变量集合不变） |
| 4 | `agent_store.py` 外提 schema/迁移（419+143+290L）为新模块，store 保留 facade | 现有迁移/任务/事件测试 + `--check-anchors` |
| 5 | `agent_service.py` `_run_turn` 阶段化 | 阶段级特征测试（准入/上下文指纹/事件序列/终态），**行为重构，不可与搬文件混做** |
| 6 | `story_state.py`：先图投影（读侧）→ 再逐域 repository 化（写侧）→ 最后 commit/restore 协议化 | 每域先冻结读写快照；commit/restore 先定义 `snapshot(conn)/restore_rows(conn, commit_id)` 协议再搬 |

每步流程沿用 R 轮：先 RED → 最小实现 → 全量 Python + `-p vaultguard` + `docs_anchor_check.py` + `p02_mutation_proof.py --check-anchors`。注意 mutation battery 会**原地改写生产文件**，必须独占树；当前树有并发写入者（§7），跑之前必须确认无其他读/写者。

## 6. 建议不做的事

- 不为了“文件进文件夹”而搬家：目录归类零行为收益，却要动 1296 处文档路径引用 + `pyproject.packages` + 组织守卫 + 全部锚点。若要做，应与本表第 1–4 步**合并成一轮**，避免重锚两遍。
- 不拆 `document_service.py` / `note_index.py` / `provider_credentials.py` / `story_review.py` / `story_jobs.py`：它们是单一 owner，拆分只会制造第二份所有权。
- 不动 `agent_core` / `agent_runtime` / `bootstrap` / `http`：R02/R03/R06 已按职责收口，边界由守卫保护。

## 7. 局限与本轮未验证

- 关键词分类是**近似**（规则首匹配），每个文件都打印了“未归类”明细；百分比不能当作精确的职责边界。
- 外部调用面用 `.name(` 语料正则统计，同名方法（如两个 `generate`）会互相计入；只作量级参考。
- 本轮**未运行任何测试**、未读取或写入真实 `data/.storyide/`、未使用真实 Provider；只有静态读取与 AST 统计。
- 分析期间检测到**并发写入者**：`backend/ai.py`、`tests/test_ai_providers.py`、`docs/DEVELOPMENT.md`、前端若干文件以及运行的 8765 服务写入的真实 vault 都在本轮被改动。所有数字以 §0 表中的 sha256 版本为准；重跑前应重新取哈希。
