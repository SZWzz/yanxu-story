# 后端 0.4.0–0.5.0：现状审计与验证证据

日期：2026-09-20。基线：`7f41eff`，`rewrite/react-frontend`。本轮只审计和规划，未修改运行时代码或持久化用户项目。

范围：启动与静态承载、文件/章节写入、Agent 会话与事件、备份/恢复、项目删除、上下文与模型配置。不是覆盖所有路由的安全审计，也没有运行真实 Provider。

## 1. 验证环境与结果

命令从仓库根执行。子进程覆盖 `NOTES_DIR`、`PLUGINS_DIR`、`STORYIDE_PROVIDER_CONFIG_FILE`、`OPENCODE_AUTH_FILE` 到 `TemporaryDirectory`；使用 `AUTHENTICATION_ENABLED=false`、`STORYIDE_HOST=127.0.0.1`、`PYDANTIC_AI_NO_BANNER=1`。探针使用临时数据库与合成文本，无真实模型请求、无生产服务启动。

### 聚焦回归

```bash
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_agent_durability.py tests/test_agent_planning.py tests/test_agent_loop_guard.py tests/test_agent_audit_remediation.py tests/test_review_backup.py tests/test_provider_credentials.py tests/test_story_snapshot_extensions.py tests/test_agent_context_budget.py
```

实测：**91 passed in 2.49s，exit 0**。这证明被选测试覆盖的领域和 Agent 契约仍可运行，不证明所有 HTTP/API 可用，也不证明下面新增场景已经被覆盖。

### 全量收集

```bash
.venv/bin/python -m pytest --collect-only -q
```

实测：**237 tests collected, 12 errors in 1.55s，exit 2**。12 个模块导入失败的共同错误：

```text
RuntimeError: Directory '/Volumes/etx/coding/StoryIDE/frontend' does not exist
Interrupted: 12 errors during collection
```

受阻模块包括 agent_authorization、agent_contracts、agent_rebuild、ai_api、canon_extensions、chapters、project_entry、review_api、security_defaults、semantics、story_api、story_knowledge。没有执行全量测试体，不将 collection 数量当作通过数。

## 2. 已复现问题

所有探针在同一进程的临时项目内调用当前真实服务/存储函数；下方回滚项例外，显式使用故障注入。未来实施应先将这些步骤转换成正式失败测试。

| ID | 证据与定位 | 复现结果 | 判断边界 |
| --- | --- | --- | --- |
| F01 | `backend/main.py:549–576` 无条件挂载不存在的静态目录 | 全量收集 12 个错误 | 确认启动阻塞，不是普通首页 404 |
| F02 | `story_backup.py:create_story_backup` 调用 `story_state.py:backup_to`，后者执行整库 SQLite backup | 同一 vault 建 alpha/beta，在 beta 建一个实体，导出 alpha ZIP，包内 DB 查询 beta 实体为 **1** | 确认单项目备份包含其他项目数据；manifest 标 alpha 不会过滤数据库 |
| F03 | `story_backup.py` 文档扫描只检查 `is_file` 和隐藏路径，未拒绝符号链接 | alpha notes 中放指向临时项目外合成文件的 `linked.md`，ZIP 包含 `documents/linked.md` | 确认目录外内容进入备份；未读取真实外部文件 |
| F04 | `utils.py:move_note` 与 `main.py:move_note_endpoint` 不更新章节 note_path | 将 `chapter.md` 移至 `renamed.md` 后，adapter.get 仍返回旧 path，`content_available=false`，新文件存在 | 确认章节关联失效；目录移动需进一步测试相同问题 |
| F05 | `story_documents.py:ChapterDocumentAdapter.update` 写文件后更新 DB，异常时无条件恢复 old_content | 注入 store.update_chapter 在抛冲突前写入“concurrent committed text”，最后磁盘变回 **base** | 确认回滚会覆盖注入的更新；这是确定性故障注入，不声称已经跑过真实双进程竞争 |
| F06 | `agent_service.py:events_stream` 首次只读取 500 条，随后直接接受 live queue sequence | 预存 600 条，消费 1–500 后发布第 601 条，下条输出为 **601**，缺口 **100** | 确认 501–600 被本次流游标跳过；队列溢出场景需补同类回归 |
| F07 | `story_backup.py:restore_story_backup` 只专门调整 story_jobs，未冻结 Agent v2 queued | 备份一个 queued turn，恢复后 `turn_status=queued`、`queued_attempts=1` | 确认恢复副本仍有可领取工作；本探针没执行 provider，不能说已发生重复调用 |
| F08 | `context_builder.py:_story_sources` 及模型输入拼接未带 fact confidence | 创建 active + uncertain 的事实，模型输入包含其正文，manifest 无 confidence，输入无 uncertain 标签 | 确认这条上下文路径丢失置信度；不等于所有 RAG 路径都没有约束，也未验证模型实际幻觉 |

### 探针输出摘录

```json
{"probe":"project_backup","beta_entities_in_alpha_zip":1,"outside_symlink_content_included":true}
{"probe":"chapter_move","move_success":true,"stored_path":"chapter.md","content_available":false,"new_path_exists":true}
{"probe":"adapter_rollback_fault_injection","file_after_conflict":"base"}
{"probe":"sse_replay_live_gap","last_replayed":500,"next_emitted":601,"gap":100}
{"probe":"restored_agent_attempt","turn_status":"queued","queued_attempts":1}
{"probe":"uncertain_fact_context","selected":true,"included_in_model_input":true,"uncertainty_label_in_model_input":false,"confidence_in_manifest":null}
```

上下文探针首轮尝试 `status=proposed`，实际被 `StoryStateError: unsupported fact status: proposed` 拒绝。随后按真实 schema 改用 `status=active, confidence=uncertain`。因此本报告**不声称 proposed fact 可经公开 store 创建**；上下文过滤集合与领域枚举不一致是后续契约清理项。

## 3. 源码确认的缺口与待验证风险

| ID | 定位 | 观察与需要补的测试 |
| --- | --- | --- |
| S01 | `utils.py:568`、`main.py:4080/4132` | 普通 MD 以 `open(...,'w')` 直接写，无条件覆盖；POST/PATCH 无统一 fingerprint/operation。磁盘满/中断可能造成部分文件，尚未注入系统故障验证 |
| S02 | `main.py:2243`、`story_documents.py:105` | HTTP 章节 revision 参数可省略；Agent schema 强制 revision，两个入口强度不一致。需 HTTP 测试证明拒绝无版本更新 |
| S03 | `utils.py:509/597` | delete_folder 使用 rmtree，delete_note 使用 unlink；没有文稿工作区所需回收/恢复语义 |
| S04 | `agent_store.py:405/457/2109/2318`、`main.py:3006` | session 列表只有 limit；title 更新在 store 内已有，但公共改名/归档与双向历史分页不足。timeline turns 只取最近 100 条，event after cursor 不等于旧 turn 的分页 |
| S05 | `main.py:529–539/4994` | 导入阶段创建目录、加载插件并调用启动 hook；lifespan finally 为 pass，未见 AgentService 的统一 shutdown/drain。需检验重复创建 app 和中断运行 |
| S06 | `main.py:1178`、`story_state.py:836` | 项目删除先删 DB 行再 rmtree；route 未见等待/冻结当前 Agent 的边界。动态 project-scoped 表扫描已存在，不能错误声称删除仅靠固定表清单 |
| S07 | `story_backup.py:88/150` | DB 快照、实时文件哈希/压缩和 live counts 不在同一个一致性窗口；ZIP restore 未见总解压字节/成员数/压缩比限制，且 manifest schema 仅接受当前版本。需并发备份、损坏/大包、旧版本迁移测试 |
| S08 | `story_state.py`、`agent_store.py` 及各模块初始化 | CREATE/ALTER 分散；需统一迁移登记和兼容矩阵，不因此替换成熟业务 schema |
| S09 | `main.py:1088`、narrative_http_error、Agent errors | HTTP detail 与错误码形状不统一；新前端不应靠字符串猜所有冲突。兼容层要逐路由固定 |
| S10 | `story_job_worker.py:62` 与现有 narrative/job routes | 旧 Job 路径仍能调用 provider，Agent harness 并非仓库唯一模型调用来源。新 UI 应仅使用 Agent 任务入口；旧兼容路径要审计配置/授权和测试后收敛，不直接删除 |

## 4. 已有能力，避免重复建设

- Agent v2 持久 session/turn/attempt/interaction/operation、lease、取消、retry/reconcile、终态事件和 DTO 投影；91 项测试包含部分恢复/授权边界，不重新设计第二个执行引擎。
- 项目 Context、共享 vault SQLite 的 project_id 过滤、项目目录、动态项目表删除；重点修复文件/备份/运行并发，而非重写所有项目隔离。
- Agent write_chapter 已把章节状态与 Story Commit 放在 store transaction 内，但文件系统回滚仍有额外边界，数据库事务不能直接覆盖磁盘。
- provider 凭据独立存放、服务端配置快照、模型预算、上下文长度与来源 manifest 已有；本版补全覆盖与错误状态，不增加新的 secrets 存储。
- SQLite backup 完整性校验、ZIP checksum、路径成员检查、非空恢复目标拒绝已有；项目导出隔离和恢复执行围栏仍需补齐。

## 5. 规划产物与验证范围

对应计划：[后端 0.4.0–0.5.0 完善计划](../superpowers/plans/2026-09-20-storyide-backend-0.4.0-0.5.0-plan.md)。

本轮只新增/更新文档。核心测试通过、全量收集阻塞、临时探针成功和故障注入结果分别记录，不互相替代。没有修复上述问题，没有启动 Qwen3.8 Flash，也没有访问真实 Provider。

文档收口验证：`git diff --check` 通过；用 `python3` 检查专项与关联计划的 11 个本地链接全部存在，B04-01…09 / B05-01…05 顺序完整，代码围栏成对，无冲突标记。并行工作新建的全栈 progress 文件未被本轮修改。
