# Agent 可靠性、Harness 上下文与作者工作流改进实施方案

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 本方案默认单实施者顺序执行；用户明确授权并行后，才使用 superpowers:subagent-driven-development。

**Goal:** 让作者无需设置 POV 就能讨论、规划和整理故事；在确需人物认知约束的任务中正确使用视角，并保证资料、文稿、审批、恢复和模型请求具有一致、可核对的结果。

**Architecture:** 保留唯一 Python core 模型循环与现有 AgentService 宿主，复用 Review、Document、Story Commit、资料候选和来源协调。按任务解析上下文政策，统一模型可见性与最终请求预算；根据持久 checkpoint、操作回执和作者 interaction 构造恢复消息。先修已复现问题，再调整作者入口，最后扩展完整资料档案能力。

**Tech Stack:** 当前项目 Python 3.12、FastAPI、SQLite、Markdown、React/TypeScript、Vite、pytest、Vitest、Playwright；新增运行时逻辑优先标准库，不新增 Agent 框架。

## Global Constraints

- 唯一应用入口 `backend.main:app`；唯一模型循环 `backend/agent_core/agent_loop.py`；唯一浏览器工作区 `/`。
- 沿用作者现有 `/` 的 POV 入口与 `@` 资料引用；不新增平行视角面板、常驻下拉或第二套引用选择器。
- 项目数据以服务端解析的 `project_id` 隔离；浏览器和模型不提交 Provider、密钥、模型执行权威配置。
- 保留所有同期 WIP；不 reset/clean、不覆盖别人文件、不批量暂存 `.pi/`、`.planning/`、`.scratch/`。
- 每项行为修复先运行真实行为失败测试，再实现最小修改，再运行相关回归。导入错误、夹具错误不是产品 RED。
- 生成方向、提纲、正文和资料建议保持候选；明确采用或已有授权的具体写入才执行。授权模式和知识范围彼此独立。
- private、author_only 和当前 generic 资料的模型限制保持；作者 UI 可读不等于模型可读，不因作者模式或 UI 重点而放行。
- 失败、取消、截断、超限、过期、未知结果必须有明确状态；未知副作用不可普通 retry 或无证据重放。
- SQLite 升级增量、幂等，不删库；数据库和文件不能假称跨介质原子事务，复用已有提交/补偿/回执协议。
- 不访问真实 `data/.storyide/`，不重启作者服务，不运行 mutation battery；真实 Provider canary 需用户另行明确授权。
- Python 使用项目 `.venv`；Windows 是 `.venv/Scripts/python.exe`，POSIX 是 `.venv/bin/python`。测试采用临时 vault 和 `-p vaultguard`。
- 实施事实、命令、失败和退出条件记 `docs/DEVELOPMENT.md`；本方案只维护范围、依赖和验收，不复制进度流水账。
- 方案编制时仅交付计划，未实施产品变更。2026-10-07 用户要求开启目标模式开始实施并选择隔离 worktree；当前实施与验证事实以 [AW11 验收档案](../../implementation/agent-author-workflow-acceptance.md) 和 `docs/DEVELOPMENT.md#dev-20261008-001` 为准。未提交、未推送。

## 1. 依据、最新状态与范围

编制日期：2026-10-06；HEAD `94d0523ec121571d77e68558ba2ef095652f869f`，工作树包含未提交变化。

依据：

1. [核心 Agent 写入评审](../../implementation/2026-10-05-core-agent-review.md)：F01–F08 及完整档案工具缺口。
2. [Harness 与上下文评审](../../implementation/2026-10-05-harness-context-review.md)：C01–C04、H01/H02；冻结预备包、历史正文、模型资料消费等边界。
3. 当前会话产品建议：默认作者模式，POV 作为具体任务的可选约束；工作范围、人物认知、叙述方式分开。
4. [资料专项交接](../../implementation/author-materials-handoff.md)、`docs/DEVELOPMENT.md`：AM00–AM23 已交付，AM19 已于 DEV-20261006-001 补齐检索来源保护；AM21/AM22 已有资料候选、逐项采用、拒绝和建议建字段，候选仍主要限于 name/summary，未覆盖多 owner 档案采用。

**历史评审问题不是本日全部重跑后的结论。** AW00 必须逐项复验当前工作树，已修问题改为保留回归，不重复修复。资料专项已完成不证明旧 Agent 来源协调、审批或恢复问题自动闭合。

本方案不新增第二个聊天面、运行时或事实账本，不整体重写 AgentService/AgentStore，不迁移旧 event/thread/fact 为同名实体，不更改 sqlite-vec 排名或性能门。自定义资料的模型共享授权不在本批自动开放。

## 2. 作者体验与上下文合同

### 2.1 默认行为

| 作者任务 | 默认知识模式 | 视角要求 | 产物/执行 |
| --- | --- | --- | --- |
| 普通聊天、讨论人物/地点/世界观 | author | 无 | 对话或资料候选 |
| 全书规划、跨人物分析、整理资料 | author | 无 | 方向/提纲/资料候选 |
| 续写、改写某章或场景 | 继承目标已有有效设置；否则 author | 不因缺少人物 POV 阻断普通正文候选 | staged 正文，不自动替换 |
| 模拟指定人物、检查其认知或明确限定人物视角 | character | 必须有同项目有效人物 | 按人物投影，缺少时要求补充目标 |
| 明确保存文件或批准修改 | 沿用本次任务知识模式 | 与写入授权无关 | 使用具体预览/授权和版本保护 |

普通写作可以没有人物认知过滤，但不能称为“已通过人物知情审计”。严格人物任务缺少 viewer 时，明确返回 `viewer_required`，不偷偷降为 author。

### 2.2 三个独立维度

#### 现有 `/` 和 `@` 的语义

本条依据作者本轮说明：POV 已在 `/` 命令入口，人物等资料可以通过 `@` 引用。直接改现有选择的语义与提交接线，不重建入口。

| 操作 | 改变的内容 | 不产生的隐含效果 |
| --- | --- | --- |
| `/` 中选择人物 POV | 本次任务 knowledge_mode=character、viewer 为该稳定人物 ID | 不自动授予写入权或将所有人物资料加入来源 |
| `/` 中切回作者模式/清除人物限制 | 显式 knowledge_mode=author | 不删 `@` 引用，不放行 private/author_only |
| `/` 中选择继承目标视角 | knowledge_mode=inherit，服务端解析目标 | 不按当前 `@` 第一个人物猜 viewer |
| `@人物`、`@地点`、`@世界规则` | 向本次 source_ids 添加允许的引用 | 不改 POV、叙述人称、写作目标或授权 |
| 移除某个 `@` 标签 | 移除该参考来源 | 不清空独立的 POV 人物 |

无 POV 的普通请求默认作者模式，不弹必填视角表单。若 `/` 已明确选择“继承目标”，则按目标解析；若明确“作者模式”，应覆盖章节默认人物视角。已有选择标签可显示实际视角，无需增加常驻设置条。

`/` 的显式视角选择可以保留在当前任务，直到作者切回作者模式或切换任务；发送一轮后不强制作者重选。新任务无选择时默认 author，不根据上一任务历史中的人物反推 POV。“不继承旧一次人物选择”指不凭旧 turn 自动推断，不是清空仍在当前任务明确生效的设置。

例如：`@示例人物 @示例人物丁` 后讨论人物关系，仍是 author；`/` 选择“示例人物 POV”后 `@示例人物丁`，以示例人物认知读取允许的示例人物丁材料。引用了资料但角色不可知时，给出有界受限状态，不能因为作者点击 `@` 就越过可见性。

下列是**拟新增的 context v2 合同**，不是当前已存在的接口。继续复用 message 的 context 对象，避免再加一套发送 API。

```json
{
  "context_version": 2,
  "work_scope": "project",
  "knowledge_mode": "author",
  "viewer_entity_id": null,
  "narration": "unspecified",
  "chapter_id": null,
  "story_position_id": null,
  "reader_position_id": null,
  "source_ids": [],
  "excluded_source_ids": []
}
```

- `work_scope`: project/chapter/selection；chapter 必须有合法目标，selection 必须绑定现有选区与文稿版本。
- `knowledge_mode`: author/character/inherit；inherit 只是请求值，服务端起跑前解析为 author 或 character。
- `viewer_entity_id`: 仅 character 有效，校验项目、人物类型、存在状态；不由名称猜 ID。
- `narration`: unspecified/first_person/third_person_limited/omniscient；是正文表达约束，不授予任何新知识。
- story/reader position 继续使用稳定节点身份，不把“首次揭示章节”直接等同于每个人物都已知道。
- resolved policy 由服务端落到 turn/context preparation/checkpoint；浏览器不能提交 `purpose_applied`、resolved scope、fingerprint 或配置快照作为权威事实。

优先级：本次显式选择 → 目标场景/章节明确设置 → 新任务默认 author。会话中的旧一次人物选择不自动成为所有后来普通聊天的强制视角。每个 turn 保留自己的冻结解析结果，排队后不能跟着 UI 当前选择变化。

兼容层将 character 映射到现有 scope=pov，author 映射到 author_view；work_scope=project 不再表示放宽模型可见性。旧显式 author/project/pov 请求保持原意；无版本的历史 queued/checkpoint 不批量改成 author。无法还原旧视角的任务明确提示重建预览，不能静默扩大范围。

### 2.3 模型可见性与人物认知

始终先检查 project、模型使用资格与全局 visibility，再按 character 执行认知/时点投影。作者允许的 canon 原文保持；character 使用 confirmed/believed/misbelieved/doubted 投影。未知材料不靠名字、正文关键词或推测关系放行。

严格人物上下文必须隔离旧作者讨论正文：同一页面保留完整作者时间线，模型只消费兼容视角分支的历史和通过校验的摘要。author→character、人物变化和认知时点变化都不能原样继承宽范围 assistant 自述。作者确需引用旧讨论时，选择允许来源或经审阅的 brief，不复制整段作者历史。

这里的过滤承诺针对系统管理的资料和历史。作者当前主动输入的自然语言作为指令处理，不自动转成“人物已经知道”的事实；系统不能凭关键词识别作者自行粘贴的所有秘密，也不能把提示词当安全隔离。

模型消息、tool arguments/results、memory、确认摘要和 Skills 使用同一 policy fingerprint。作者侧预览可以有解释和差异；模型侧拒绝理由不得携带隐藏名称、正文、字段值或隐藏条目数量。

### 2.4 资料包何时进入模型

保留本轮预备包冻结与作者预览一致的原则。普通聊天允许按工具取得材料；明确针对资料的写作、审稿和变更任务，宿主在起跑前把所需的**有界可见材料**加入输入，并记录实际使用的 preparation/source fingerprint。不得只靠“请调用 get_current_context”提示词保证材料已消费。

只加入任务必需来源和作者明确选择的允许引用，不注入整库或 project_summary 原始盘点。get_current_context 仍返回相同冻结材料；领域写入后通过具体读取/新 revision/回执核对，不用旧包证明新值。

## 3. 任务顺序与职责

```mermaid
flowchart TD
    A[AW00 当前基线与正式复现] --> B[AW01 资料与文稿统一协调]
    B --> C[AW02 审批基线与 CAS]
    A --> D[AW03 可见性与嵌入投影]
    D --> E[AW04 历史来源与视角分支]
    A --> F[AW05 恢复消息与作者答案]
    F --> G[AW06 重试与租约回收]
    E --> H[AW07 完整请求预算]
    F --> H
    G --> I[AW08 诚实完成与章节合同]
    C --> J[AW09 作者模式与任务视角]
    H --> J
    I --> J
    E --> J
    B --> K[AW10 完整预设档案候选]
    J --> K
    K --> L[AW11 集成验收与交接]
```

默认按 AW00→AW11 顺序。图示依赖用于防止提前开放入口，不是并行执行授权。

| 边界 | 保留/收敛到 | 禁止的替代方案 |
| --- | --- | --- |
| 模型循环 | 现有 core + runner | 第二套 while/tool loop |
| 上下文政策 | 现有 record_scope + 薄任务解析模块 | UI、RAG、历史各猜一套规则 |
| 资料写入 | 现有来源/Review 协调，HTTP 与 Agent 委托同一入口 | handler 直接 SQL 写后补同步 |
| 恢复 | checkpoint + operation + interaction 一次构造 | 各层按 tool ID 独立猜已完成 |
| 请求预算 | 每次最终 payload gate | 仅限制摘要/工具叶节点/max_tokens |
| 扩展资料 | 当前 candidates/field/type 服务 | metadata 冒充 profile 或私建 JSON 库 |

## 4. 拟新增内部接口

以下接口名供任务间衔接；实现前 AW00 核对相同职责模块，若已有等价入口则复用并在方案中一次性更新所有引用，不同时保留两套 API。

```python
# backend/agent_task_policy.py：只解析，不读取密钥或启动模型。
from dataclasses import dataclass
from typing import Literal, Mapping

@dataclass(frozen=True)
class ResolvedTaskPolicy:
    context_version: int
    work_scope: Literal["project", "chapter", "selection"]
    knowledge_mode: Literal["author", "character"]
    viewer_entity_id: str | None
    chapter_id: str | None
    story_position_id: str | None
    reader_position_id: str | None
    narration: str
    requires_context: bool
    policy_fingerprint: str

# resolver 消费同项目 store、当前请求、服务端解析后的目标；校验失败沿用
# 当前 AgentContextPreviewConflict/ValueError 的错误映射，不创建第二套错误框架。
# resolve_task_policy(store, request_context: Mapping, target: Mapping,
#                     workflow: str, *, legacy: bool) -> ResolvedTaskPolicy
```

拟新增内部入口：

| 文件 / 入口 | 输入 | 输出与责任 |
| --- | --- | --- |
| `backend/agent_task_policy.py` / `resolve_task_policy` | 上述签名；不接受客户端 project/provider/config | 冻结政策和规范化 fingerprint |
| `backend/agent_runtime/resume_messages.py` / `assemble_resume_messages` | checkpoint、同 turn 已确认操作、已解决 interaction、当前政策 | 一份合法中立 transcript；尚未结算返回 existing waiting 状态，不发 Provider |
| `backend/agent_runtime/request_budget.py` / `inspect_request_budget(payload: Mapping, *, context_window: int)` | 最终 wire payload、服务端 window；输出 reserve 从实际 payload 读取，安全余量按 AW07 | 字典包含 fit、estimated_input_tokens、output_reserve、safety_reserve、estimated_total；不记录原文或密钥 |
| `backend/agent_tool_provenance.py` / `classify_tool_sources` | 工具名、实际参数、同项目 store、工具结果 | 内部来源、路径/版本、政策、未知材料标记；不把内部字段直接塞入 Provider DTO |
| `backend/story_write_coordinator.py` / `preview_record_change`、`commit_record_change` | 同项目 store、notes_root、proposal、审批基线、operation_id | 经来源协议确认的领域结果与 Story Commit/回执 |

这些是对现有职责的薄封装。文件协调优先委托 `story_record_markdown`、`story_commit_protocol` 和 `story_documents`，不重新实现 parser、CAS 或恢复账本。

## 5. 实施任务

### AW00：冻结当前问题基线，正式化复现

**Files:** Read 两份评审、`docs/DEVELOPMENT.md`、资料专项交接；Create `docs/implementation/agent-author-workflow-baseline.md`；新增或扩展下列任务指定的正式 tests；只读取 `.planning/2026-10-05-core-agent-review/` 的诊断，不把临时 ID/路径照抄到可提交 fixture。

**Interfaces:** 将评审问题判定为 reproduced/fixed-with-regression/not-reproduced/fixture-or-environment；基线保存 HEAD、相关文件摘要、命令、逐名失败集合。

- [x] 记录当前共享 WIP，先使用 CodeGraph 定位生产符号，忽略 `.scratch` 副本；确实缺失或裁掉的代码再定向读取。
- [x] 对齐现有输入区实施状态：作者当前使用的 `/` POV 和 `@` 引用可能位于输入区隔离 worktree；核对目标 checkout 与该实现归属，保留其菜单、标签、IME 和键盘行为。旧 checkout 缺入口时先完成同源集成安排，不能从旧 Composer 复制一套新 UI 替代。
- [x] 将原诊断迁为正式生产注册表测试，删除写 JSON 到源码目录的观察副作用；允许用确定性 stream 注入替换网络，但不得绕过真实宿主、授权、领域服务和持久回执。
- [x] 先跑未修改生产代码的诊断。旧 F01/F02、F03 两路径、F04–F08、HC.C01–C04、H01/H02 每项记录当前实际结果，不按报告推断仍然失败。
- [x] H01 保留同一 assistant batch 的 read+write；H02 用真实 ask_user_question+write，分别记录数据库答案和实际第二次模型消息。
- [x] C04 将观察脚本转为断言，检查笔记独有正文以及 omitted/manifest，不能只检查 structured canon value 仍存在。
- [x] 普通创建人物/保存草稿、批准后修改已登记章节作为正常路径对照；新增两项目隔离对照。
- [x] 运行基线范围：

```powershell
$env:PYTHONPATH='tests'
$env:PYTHONIOENCODING='utf-8'
& .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -p vaultguard tests/agent_runtime/test_core_service_flow.py tests/agent_runtime/test_tool_gateway.py tests/test_agent_authorization.py tests/test_agent_workflows.py tests/test_agent_artifacts_apply.py tests/test_agent_history_scope.py tests/test_agent_context_scope.py tests/test_agent_material_proposals.py tests/test_story_material_candidate_apply.py
```

**Expected:** 记录真实基线；正式诊断若复现应在行为断言处 FAIL，不能通过删断言、重命名失败或改为 xfail 关闭问题。每项修复再运行本任务所属用例确认 GREEN。

### AW01：统一资料、规则文档和文稿的写入协调（F01/F02）

生产依据：`backend/story_review.py#_apply_proposal`、`backend/story_record_markdown.py#sync_story_record`、`backend/story_record_markdown.py#sync_story_rule_documents`、`backend/agent_tool_files.py#write_file`。

**Files:** Create `backend/story_write_coordinator.py`；Modify `backend/story_review.py`、`backend/story_record_markdown.py`、`backend/agent_tool_files.py`、`backend/http/routers/story_records.py`、`backend/http/routers/documents.py`；复用 `backend/story_commit_protocol.py`、`backend/document_service.py`、`backend/story_documents.py`；Create `tests/test_agent_source_coordination.py`。

**Interfaces:** 消费既有 proposal/DocumentService 写入请求；输出已确认领域结果。调用方不得只凭文件存在宣称资料同步完成。

- [x] RED：将 F01/F02 正式化为 `test_entity_update_survives_rule_resync`、`test_rule_file_write_updates_entity_projection`、`test_rule_patch_updates_entity_projection`。
- [x] 每个用例断言“批准值进入 DB → 对应稳定标记条目为新值 → 再次同步不回滚 → Story Commit 可定位 operation”。覆盖人物、地点和一个非人物预设资料。
- [x] 实现 `preview_record_change` 与 `commit_record_change`，抽取/委托 HTTP 已有领域协调；typed proposal 不再直接调用 store CRUD 作为整个提交。
- [x] write_file/apply_patch 根据实际受管文档身份路由：普通草稿走 DocumentService；登记章节走章文稿协议；规则文件走保存与解析/来源协调。路径和身份由服务端确定，不由模型参数声明。
- [x] 预解析检测稳定身份歧义，Agent 写入在任何副作用前拒绝并保留旧状态；不按名称推断新旧身份。不修改歧义模块的 create/delete/rename。
- [x] 文件和 DB 的失败窗口使用现有提交意图/补偿，能证明未落地才安全重试；存在不确定落地时提供 `outcome_unknown` 与 operation 核对。不得捕获同步异常后仍返回统一 success。
- [x] 注入文件成功/DB 失败、DB 已提交/响应丢失、补偿失败，重启后通过回执判断；相关 summaries/RAG/memory 按 source revision 失效。
- [x] GREEN：

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_source_coordination.py tests/test_story_state.py tests/test_story_api.py tests/test_story_commit_protocol_split.py tests/test_story_rag_invalidation.py
```

**Exit:** 双向来源往返不丢作者值；普通草稿不被错误解析成规则资料；未知结果不谎报成功。

### AW02：让审批真正绑定当时版本（F03）

**Files:** Modify `backend/agent_tools.py`、`backend/agent_tool_proposals.py`、`backend/agent_tool_schemas.py`、`backend/story_review.py`、`backend/story_documents.py`、`backend/story_material_candidates.py` 与 AW01 协调器；Create `tests/test_agent_approval_baseline.py`。

**Interfaces:** preview 输出服务器生成的 approval baseline；执行从 durable approved interaction 取该基线，模型 revision 字段只作额外一致性检查，不能决定基线是否存在。

```json
{
  "target_id": "stable-record-id",
  "entity_revision": "revision-at-preview",
  "profile_revisions": {},
  "file_fingerprint": "sha256-at-preview",
  "source_fingerprint": "managed-source-at-preview",
  "args_hash": "canonical-call-arguments",
  "preview_hash": "target-and-baseline-and-diff"
}
```

以上字段按目标实际适用，不伪造不存在的 profile/file。operation/project/session/turn 身份由宿主绑定。

- [x] RED：`test_old_entity_approval_preserves_new_manual_edit`；`test_old_chapter_approval_preserves_external_file_edit`；模型省略 expected_revision 仍应保护。
- [x] 预览时冻结实体、档案、原始文件内容和来源修订。批准后不允许执行阶段重读新值自动刷新旧授权。
- [x] 执行前及现有提交边界做 CAS；外部文件变化即使数据库 revision 未变也冲突。复用 existing revision_conflict/candidate_stale 映射，不创建同义错误码。
- [x] 冲突保留作者新值和可检查的候选，重新预览需要新 interaction/版本；同一 approval ID 的重复决定只返回原决定。
- [x] 候选逐项采用保留 AM22 已有 selected paths+preview hash；加入来源文件、profile/field 定义修订，不依赖只比较 entity revision。
- [x] GREEN：

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_approval_baseline.py tests/test_agent_authorization.py tests/test_agent_artifacts_apply.py tests/test_story_material_candidate_apply.py
```

**Exit:** 批准旧预览不能覆盖任何后来作者编辑；预览、授权、执行的目标/参数/版本同一。

### AW03：全局可见性与 POV 投影分开（HC.C01/C04）

生产依据：`backend/context_builder.py#build_context`、`backend/context_prep.py#_apply_scope`、`backend/context_prep.py#_clip_embedded_records`、`backend/scope_projection.py#belief_projection_text`。

**Files:** Modify `backend/context_builder.py`、`backend/context_prep.py`、`backend/scope_projection.py`、`backend/story_scope_repository.py`、`backend/agent_tool_context.py`；保留 `backend/story_material_scope.py`、`backend/story_rag.py` 已有 AM19 闸门；Extend `tests/test_context_prep_service.py`、`tests/test_agent_context_scope.py`、`tests/test_story_material_scope.py`；Create `tests/test_agent_context_model_boundary.py`。

**Interfaces:** record_scope 始终裁决模型资格，人物投影仅 character/pov 使用；manifest/input/fingerprint 表达相同可见资料集。

- [x] RED：生产 `get_current_context` 请求不得含 private relationship sentinel；direct prepare、builder、prepared/fallback tool 三条链路一致。
- [x] RED：作者允许的带 fact 标记笔记独有正文必须保留；author 的 epistemic=canon 不传给只支持人物 belief 的投影函数。
- [x] 重构开关语义：取消 `apply_viewer_filter=False` 就绕过所有 visibility 的分支；无 viewer 时 author 仍执行全局资格，不强行套 POV 的未知自由文本限制。
- [x] author 合法原文保持；character 对允许记录做 belief projection；不允许记录去掉原文并形成准确原因；嵌入裁剪更新清单、预算和 hash。
- [x] 固定模型拒绝理由，隐藏名称/正文/字段值/计数不随错误或 manifest 流入模型。丰富作者侧诊断和模型 DTO 分开。
- [x] AM19 只作回归：author_only/generic/作者资料文档在工具、打包、历史、lexical、dense/hybrid 中保持禁止；不重写 SV 检索实现。
- [x] GREEN：

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_context_model_boundary.py tests/test_context_prep_service.py tests/test_agent_context_scope.py tests/test_story_material_scope.py tests/test_author_material_rag_scope.py tests/test_story_material_source_scope.py
```

**Exit:** 作者模式保持可用且不扩大模型资格；修 C01 不引入 C04 的合法资料丢失。

### AW04：历史来源重判与人物分支（HC.C02，历史正文边界）

**Files:** Create `backend/agent_tool_provenance.py`；Modify `backend/agent_tool_scope.py`、`backend/agent_tool_files.py`、`backend/agent_runtime/history.py`、`backend/agent_service.py`、`backend/agent_store.py`；按必要性修改 `backend/schema_versions.py`、备份/删除登记；Extend `tests/test_agent_history_scope.py`、`tests/test_agent_memory_scope.py`、`tests/test_agent_context_compression.py`；Create `tests/test_agent_history_provenance.py`。

**Interfaces:** classify_tool_sources 输出内部 provenance；作用于原生 history envelope/checkpoint，不要求 Provider 支持自定义字段。既有 envelope 加可选版本字段，旧 envelope 仍可读，缺来源不能默认免检。

provenance 最少包含 tool name、call ID、record/source identity、规范相对路径、source revision/content hash、产生时知识政策；未知原文明确标为 unclassified。不新增包含密钥的 Provider payload 存储。

- [x] RED：第一轮 author read_file 人物.md，第二轮人物 POV，第一轮工具中的独有 sentinel 不得出现在第二轮实际 stream 输入。
- [x] 使用工具名和实际 args/path 建来源；把 note_index 和 bare record types 传入已有解析，章节路径映射用稳定 chapter ID。规则原文、作者资料文档和未知故事工具结果不能以“没找到 record ID”免检。
- [x] 不允许原文改为中立 withheld ToolResult，保留 call/result 配对；不可按正文关键词删除，也不可保留带秘密的嵌入 JSON。
- [x] RED：旧 author assistant 已复述秘密，改为 character 后不得送入该正文；人物 A→B、节点变化也隔离不兼容正文。为生成历史记录 policy fingerprint/来源 branch key；显示时间线不删除。
- [x] author 分支保持“按方案一来”等指代能力；character 只用相同政策分支或有来源校验的可见 brief。旧无 provenance 的宽范围正文不自动承诺已清洗。
- [x] memory 与确认摘要按相同政策重判；源历史、范围或依赖变化使旧摘要失效。不能先压缩秘密再以“摘要无身份”放行。
- [x] schema 如需改变：新列可选、有旧数据迁移和 fixture 更新；备份/项目删除包含新字段/表，已有 secret guard 保持。
- [x] GREEN：

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_history_provenance.py tests/test_agent_history_scope.py tests/test_agent_memory_scope.py tests/test_agent_context_compression.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py
```

**Exit:** 新知识范围不能被旧工具、旧正文、旧摘要绕过；作者普通聊天连续性不被全部清空。

### AW05：一次构造恢复 transcript（H01/H02）

生产依据：`backend/agent_runtime/checkpoint.py#plan_resume`、`backend/agent_runtime/checkpoint.py#resume_suspended_turn`、`backend/agent_runtime/runner.py#resume`。

**Files:** Create `backend/agent_runtime/resume_messages.py`；Modify `backend/agent_runtime/checkpoint.py`、`backend/agent_runtime/runner.py`、`backend/agent_service.py`；Extend `tests/agent_runtime/test_core_service_flow.py`、`tests/agent_runtime/test_interaction_wire_contract.py`；Create `tests/agent_runtime/test_resume_batch_contract.py`。

**Interfaces:** assemble_resume_messages 只读取 checkpoint/journal/interaction，构造中立消息；不执行已结算读取、不重新执行已回答 question、不自行提交领域变更。

恢复决策按以下顺序：

1. checkpoint 内已有真实已结算读取结果 → 复用一次。
2. 有已确认 applied operation → 从领域回执恢复一次。
3. question 已回答 → 将答案编码为该 call 的终结 ToolResult，一次；作者文字作为数据，不提升为 system 权限。
4. approval 已拒绝 → 一份拒绝结果；取消/过期按现有状态结束，不执行。
5. 未决定 interaction 或 unknown operation → 保持 waiting/reconcile，不发下一模型请求。
6. 有明确未执行且已批准调用 → 交网关执行，完成后登记；结果若再次 deferred 不能算结算。

- [x] RED：同批 read+write 审批后，同一个 read call 只出现一份原始成功结果，不能新增空 is_error。
- [x] RED：同批 write+ask_user_question，两个决定顺序都覆盖；答案进入实际第二次模型请求恰好一次，question handler 不再执行。
- [x] 将现有 plan_resume/replayed_result 与 runner 的去占位逻辑收敛到上述入口；修改委托而不复制 loop。
- [x] 在 dispatch 前检查每个已消费工具调用具有恰好一个 terminal result、顺序合法；未结算 batch 不继续生成。
- [x] checkpoint 保存 policy/tools/config/instructions 的非秘密 fingerprint；暂停后改变目标、知识政策或工具能力必须重新预览/拒绝恢复。沿用同一 attempt 服务端配置快照，密钥不进 fingerprint 输入或库。
- [x] 多个问题、两笔审批、拒绝、重复回答、重启、部分结果、工具错误均覆盖；不要只测试第一轮读、第二轮才写。
- [x] GREEN：

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/agent_runtime/test_resume_batch_contract.py tests/agent_runtime/test_core_service_flow.py tests/agent_runtime/test_interaction_wire_contract.py tests/test_agent_p08_checkpoint.py
```

**Exit:** durable 作者答案等于模型实际收到的答案；不存在重复工具结果或假结算。

### AW06：副作用后的继续、重试与租约回收（F04/F06）

**Files:** Modify `backend/agent_service.py`、`backend/agent_store.py`、`backend/agent_runtime/checkpoint.py` 和 AW05 恢复入口；Extend `tests/test_agent_durability.py`、`tests/agent_runtime/test_fault_windows.py`；Create `tests/test_agent_retry_effects.py`、`tests/test_agent_lease_recovery.py`。

**Interfaces:** 失败也持久化已完成消息/操作，恢复从已确认副作用之后继续；没有安全 continuation 时拒绝普通重试并提供具体核对出口。

- [x] RED：创建已落地→Provider ERROR→普通重试不能产生第二个实体，工具 call ID 改变不能成为重放依据。
- [x] 对 applied 正常回执、reconciled applied、unknown、明确 not_applied 分别判定；禁止依名称/语义相似度合并不同创建意图。
- [x] failed/canceled finalize 保留已结算 transcript 和操作结果；安全 retry 使用 AW05 组装继续，不重新投递原始创建请求。取消后不自动续跑；作者主动继续仍核对已落地操作。
- [x] 不可恢复的旧 attempt 返回明确 `retry_requires_reconciliation`；新请求不是原工具写入的“无条件安全重试”，UI 必须展示已落地内容供作者确认。
- [x] RED：服务首次访问时旧 lease 未过期，随后过期，应被再次发现。使用现有调度 heartbeat/访问入口增加有界回收，不能只靠 `_recovered_projects` 一次标记。
- [x] 回收用服务器时钟、lease token/owner/CAS；活跃 worker 不被误结束，迟到 worker 不可覆盖 recovery 终态；unknown 阻断依赖任务，不能自动改回 queued。
- [x] 测试控制时钟，不用长 sleep；覆盖两个服务竞争和随后排队任务可继续。
- [x] GREEN：

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_retry_effects.py tests/test_agent_lease_recovery.py tests/test_agent_durability.py tests/agent_runtime/test_fault_windows.py
```

**Exit:** 已执行写入不盲目重复；启动后才过期的任务也能进入可解释、可处理状态。

### AW07：每次最终模型请求统一预算（HC.C03）

**Files:** Create `backend/agent_runtime/request_budget.py`；Modify `backend/agent_runtime/provider.py`、`backend/agent_runtime/runner.py`、`backend/agent_harness.py`、`backend/agent_service.py`；复用 `backend/context_builder.py` 已有估算；Extend `tests/test_agent_context_budget.py`、`tests/agent_runtime/test_provider_openai_compat.py`；Create `tests/agent_runtime/test_request_budget.py`。

**Interfaces:** inspect_request_budget 消费最后序列化 payload 和同一配置快照；估算结果标为 estimated，不伪称账单/真实 tokenizer 值。

预算对象是 messages（含 system/history/prompt、调用参数及结果、memory/summary/Skills）+ tools schema + output reserve + 协议安全余量。安全余量首版固定为 max(512, ceil(window*0.05))；采用项目已有估算器一致计算，不再 chars//3 和中文估算混用。真实 tokenizer 若当前 Provider 已有受支持实现可复用，不新增必须联网的依赖。

- [x] RED：4096 窗口、6000 中文字符和完整工具声明的原场景，在本地 gate 明确拒绝且 HTTP mock 未调用；不能通过只减少 max_tokens 后仍发送。
- [x] 捕获 every dispatch（首请求、工具后、审批恢复、重试、压缩请求）的最终 payload；deterministic stream 测试也经过宿主同样的预算逻辑，不只测 Provider helper。
- [x] runner 接同一宿主 dispatch wrapper；Provider `build_payload` 在工具声明完成后作最终检查。两层共享同一 inspector，不能定义不同规则。
- [x] 复用预备包的 source 去重、完整块预算与 manifest/input fingerprint 更新，以及按完整 user 回合裁旧历史；最终 wire gate 对剩余超限请求明确拒绝，不在冻结预备包后另做无 provenance 的删改。
- [x] 当前 prompt、required 来源、当前未结算工具批次或必需 schema 放不下，返回 `request_budget_exceeded`；保留候选/已应用回执，不截断用户请求、偷偷改视角或自动压缩。
- [x] tools schema 过大首版明确拒绝，展示缩小任务或使用合适窗口的建议；工具子集优化是后续独立任务，不能在暂停后改变 tools fingerprint。
- [x] 已有工具返回上限保留为第二层。计数信息进入安全诊断 DTO，不暴露原始 messages/provider headers。
- [x] GREEN：

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/agent_runtime/test_request_budget.py tests/test_agent_context_budget.py tests/agent_runtime/test_provider_openai_compat.py tests/test_agent_context_compression.py
```

**Exit:** 本地已知超预算 payload 不发出；逐轮增长不会绕过起跑预算。

### AW08：完成状态诚实，章节 schema 与执行一致（F05/F07/F08）

**Files:** Modify `backend/agent_runtime/runner.py`、`backend/agent_service.py`、`backend/agent_store.py`、`backend/agent_tool_schemas.py`、`backend/agent_tool_proposals.py`、`backend/story_review.py`、`backend/story_documents.py`；Extend `tests/test_agent_workflows.py`、`tests/test_agent_artifacts_apply.py`；Create `tests/test_agent_finish_contract.py`、`tests/test_agent_chapter_actions.py`。

**Interfaces:** core stop reason 保留到宿主结果和 artifact；chapter action 从 schema→preview→proposal→commit 一致。

| 原因 | turn | artifact |
| --- | --- | --- |
| 正常 STOP 且任务合同满足 | succeeded | staged，完整；应用仍检查目标版本 |
| LENGTH | failed，error_code=output_incomplete | 若有文本则 staged/incomplete=true/applicable=false |
| ERROR/provider unavailable/timeout | failed | 部分文本可保留、不可作为完整应用候选 |
| ABORTED/作者取消 | canceled | 部分文本保留、不可自动应用 |
| 操作落地无法证明 | outcome_unknown | 核对出口，不普通重发 |

- [x] RED：LENGTH 有文本也不得 succeeded 或 applicable；正常 STOP 对照仍可以形成完整候选。
- [x] 删除“有累积文本即成功”的回退语义，保留 stop reason/error；未知 usage 不填成真实零消耗。
- [x] partial artifact 应用 API 强制拒绝，不能只有 UI 按钮灰掉；作者可发起续写 partial 的新候选任务，完成前不会冒充最终稿。
- [x] RED：manage_chapter archive 经真实授权成功；章节 preflight 支持 archive 并在审批后提交为 archived。
- [x] 明确创建空章/登记已有文件/提供新正文：新路径且省略 content 创建空字符串；已有文件且省略 content 只登记，保留原文；明确 content 才写入。空正文与 None 不混淆。
- [x] 已存在章节/路径冲突、归档后正文保留可读、跨项目、重复审批和外部编辑 CAS 都测。
- [x] GREEN：

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_finish_contract.py tests/test_agent_chapter_actions.py tests/test_agent_workflows.py tests/test_agent_artifacts_apply.py
```

**Exit:** 不完整正文不会成为完整可采用产物；schema 接受的最小章节参数可完成对应动作。

### AW09：默认作者模式，任务按需指定视角

**Files:** Create `backend/agent_task_policy.py`、`tests/test_agent_task_policy.py`；Modify `backend/agent_contracts.py`、`backend/agent_service.py`、`backend/agent_tool_scope.py`、`backend/agent_tool_context.py`、`backend/http/routers/agent.py`、`frontend/src/features/agent/Composer.tsx`、`frontend/src/services/agent.ts`、`frontend/src/state/agent.ts`；Extend 各自现有 tests；Create `frontend/browser-tests/agent-author-mode.spec.ts`。

**Interfaces:** resolve_task_policy 使用第 2/4 节 context v2；policy identity 参与预备包、checkpoint、summary/memory 分支和目标版本绑定。

- [x] 后端 RED：新对话默认 author，缺 viewer 能讨论地点/世界观并用允许资料；显式 character 缺 viewer 返回 viewer_required，且没有 Provider/写入副作用。
- [x] RED：普通作者聊天不继承上一次 turn 的人物要求；正文任务继承当前目标的合法设置；目标人物跨项目/已删除时不降级 author。
- [x] 实现服务端 resolver，采用显式请求→目标→author 优先级；narration 改变不能提升人物知识。task batch 每项单独冻结，不共享一个隐含 viewer。
- [x] 起跑前把必须使用资料的写作/审计/变更任务的允许 required 包加入实际输入，并走 AW07。冻结包身份与模型消费事件一致；不发送整份 project_summary。
- [x] 工具允许缩小范围和选择允许来源，不允许模型参数把 character 变 author 或改 viewer 以扩大知识范围；冲突显式拒绝。tool 默认值不能覆盖本 turn 的显式 author。
- [x] 前端 RED：没有 POV 可以发送普通请求；现有 `/` POV 命令支持作者模式、指定人物、继承目标，不增加常驻控件；切换不会清空输入草稿/选区/`@` 标签。
- [x] RED：只 `@` 一个或多个人物不会改变 knowledge_mode/viewer；选择 `/` POV 后再 `@` 其他人物不切视角；移除人物引用不移除独立 POV；切回作者模式保留全部允许引用。
- [x] `@` 引用继续通过 source_ids/稳定 ID 和版本预览进入本次请求；`/` 的 POV 决定独立知识政策。同名人物以身份校验，搜索结果或文字标签不作为授权。当前视角不可读的引用显示受限状态，不自动切成 author。
- [x] 界面保持已有授权模式，标清“知识范围”和“写入授权”是不同设置；上下文预览显示实际应用政策/目标，区分本次未消费资料与已消费来源。
- [x] viewer_required、context_stale、预算不足给就地可处理提示，不笼统显示“配置 POV 才能聊天”；任务等待时禁止用新 UI 选择静默改旧 checkpoint。
- [x] 旧显式 scope 请求和历史任务做兼容测试；旧隐式缺 viewer 不修改整段历史，只提示使用新 author 任务或重新预览。
- [x] GREEN（2026-10-07）：`tests/test_agent_task_policy.py tests/test_agent_contracts.py tests/test_agent_context_binding.py tests/test_agent_context_scope.py tests/test_agent_history_scope.py` **61 passed / 1 warning**，vaultguard clean。
- [x] GREEN：`Composer.test.tsx services/agent.test.ts state/agent.test.ts` **130 passed**；PromptBar/autocomplete/Composer 定向回归 **59 passed**；typecheck、build 通过；`agent-author-mode` 隔离浏览器端到端 **1 passed**。

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_task_policy.py tests/test_agent_contracts.py tests/test_agent_context_binding.py tests/test_agent_context_scope.py tests/test_agent_history_scope.py
npm --prefix frontend test -- --run --maxWorkers=2 src/features/agent/Composer.test.tsx src/services/agent.test.ts src/state/agent.test.ts
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend run test:browser -- agent-author-mode
```

**Exit:** 普通创作不强制人物 POV；明确人物任务不绕过认知防线；所有入口使用同一已解析政策。

### AW10：完整预设档案候选，衔接已有自定义资料能力

**Files:** Modify `backend/story_material_candidates.py`、`backend/agent_tool_schemas.py`、`backend/agent_tool_proposals.py`、`backend/agent_tool_registry.py`、`backend/agent_tool_story_reads.py`、`backend/story_review.py`、AW01 协调器；复用各现有 profile/type/field/value 服务；Modify `frontend/src/features/story/material-library/MaterialCandidatePreview.tsx`、`frontend/src/services/storyMaterials.ts`；Create `tests/test_agent_material_profiles.py`，Extend 当前候选/API/组件 tests 与 `frontend/browser-tests/material-candidates.spec.ts`。

**Interfaces:** 扩展现有 stage_material_change，不建第二个候选表。新增只读 `get_material_schema`、`get_material_detail` 是模型工具目录的有限入口；所有读/写过相同模型资格，作者接口不误用模型资格闸门。

```json
{
  "entity_id": "existing-stable-id",
  "source_revision": "entity-base-revision",
  "changes": {
    "summary": "候选简介",
    "profile": {
      "builtin:appearance": "作者可检查的候选外貌"
    },
    "new_attribute_suggestions": []
  },
  "reason": "根据作者要求补全人物档案"
}
```

`builtin:appearance` 是本方案的统一字段 ID 示例，AW00/AW10 用当前目录的规范 identity 映射实际 profile 字段；不存在的字段明确拒绝，不按中文标签猜字段名。目录返回稳定 ID、类型、可选项、只读/可提议标记和 revision，不携带隐藏值。

- [x] RED：人物的外貌/性格/动机、地点的环境/出入条件、组织的目标等候选修改真实 profile 存储，不写 metadata 冒充完成；采用前任何原值不变。
- [x] 只向模型返回其允许访问的预设条目和档案字段；generic、自定义 author_only 类型、已有扩展字段值及四份作者资料文档继续不可读取。
- [x] 新属性建议继续是定义建议，作者可用已有“建为字段”；不给模型直接创建类型/字段、更改 model_policy 或私有→共享的能力。
- [x] 要求通用条目创建后的完整档案填写通过现有 create 路径和后续候选协调，稳定绑定新 entity ID；不依名称反查或把新工具隐藏地授权全部提交。
- [x] 多 owner 采用在一次协调请求里先验证 entity/profile/definition/source 基线，再应用勾选集；内部推进 revision 不导致自己的下一 owner 错误冲突，也不能绕过外部 CAS。
- [x] 一项值非法整次拒绝；半途失败按 AW01 协调结果回滚/核对，不拼若干客户端写操作宣称一个原子采用。
- [x] 明确两种产品动作：`stage_material_change` 只产生 pending，stage 作为既有 propose 能力不要求一轮额外正典审批；作者在候选面采用选中字段后提交。检查当前 requires_approval/auto_commit_on_approval 接线，去掉会使该候选工具在暂存授权后自动提交的旁路；保留旧具体写入工具既有明确审批语义。候选权限不足仍显式拒绝，不能因此自动采用。
- [x] 工具结果只含 proposal/status/允许字段身份/来源版本，不包含作者完整 diff；作者预览接口读取 before/after，并保留 AM22 已有拒绝、建议建字段和 unknown 核对。
- [x] GREEN（2026-10-07）：后端候选/profile/API/契约指定集 **60 passed / 1 warning**，vaultguard clean；前端候选组件与 service **36 passed**；typecheck/build 通过；`material-candidates` throwaway-vault 浏览器 **4 passed**。首次浏览器 RED 暴露作者创建 profile 候选未带 `before.kind` 时字段身份为空，作者列表现按目标 kind 补齐字段身份但只返回身份、不返回档案值；相应 API RED→GREEN 回归已加入。

```powershell
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_material_profiles.py tests/test_agent_material_proposals.py tests/test_story_material_candidates.py tests/test_story_material_candidate_apply.py tests/test_story_material_candidate_api.py tests/test_agent_tool_contracts.py tests/test_agent_tool_registry.py
npm --prefix frontend test -- --run --maxWorkers=2 src/features/story/material-library/MaterialCandidatePreview.test.tsx src/services/storyMaterials.test.ts
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend run test:browser -- material-candidates
```

**Exit:** 允许资料的完整预设档案可提议、逐项采用、来源往返；自定义类型可供作者使用，但不谎称模型已经可以读取/修改所有 author_only 内容。

**AW10 实测边界：**生产 bundle 有既有的大 JS chunk 提示；浏览器 harness 提示分享/打印用的离线 vendor 文件缺失，这两者不影响本批 UI/候选门。类型目录/详情、十种内置 profile owner、未采用不写、结构化存储、单 Story Commit、来源 Markdown、陈旧来源拒绝、非法值整批拒绝、写入中途文件与数据库回滚，以及 author_only 扩展隔离均有 focused 证据。

如果以后要求 Agent 直接使用自定义资料，另立“类型/条目/字段模型共享授权”任务，包含作者影响预览、scope/RAG/history/summary 一致性和撤销失效；本方案不通过默认 author 顺便开放。

### AW11：集成验收、文档与交接

**Files:** Create `tests/test_agent_author_workflow_integration.py`、`docs/implementation/agent-author-workflow-acceptance.md`、`docs/implementation/agent-author-workflow-handoff.md`；Modify `docs/DEVELOPMENT.md`、`docs/superpowers/plans/README.md`；按 API/schema 改动更新现有 release/backup fixtures。

- [x] 集成剧本覆盖第 7 节矩阵，以真实 AgentService/core/注册表、临时项目和可控 stream 执行；保存真实 DB/文件/回执/实际消息断言，不能只测新 helper。
- [x] 第一阶段 focused 通过后，运行完整 Python、bootstrap、前端 typecheck/test/build、临时 vault 浏览器和 Docker 适用门。
- [x] 失败分类按 AW00 冻结名字逐名比较：新产品失败必须处理；旧失败不偷偷改断言；Windows symlink/DACL 环境失败保留准确错误与发生边界。
- [x] docs_anchor 检查本方案及验收文档；缺失/越界/漂移修正文档。无从判断、上游不可核对不算通过。
- [x] 记录“代码完成、focused 通过、全项目门、真实 Provider、Git 交付”五个独立结论；真实 Provider 未授权就明确未验证，不用 stub 成功代替。
- [x] 全量回归结束前后比较目标源摘要；同期变化导致证据混合时针对相关目标重跑或声明窗口，不用一次旧测试数字证明新代码。
- [x] 最后交接本批差异、开放问题、未知结果核对路径和恢复说明，不把未完成特性塞进已完成表。

**AW11 实测结论（2026-10-08）：**核心 Agent/core/registry 集成覆盖资料候选待作者采用和父 Agent 更新 working memory 后的叙事 worker freshness。后端 focused 为 **125 passed / 1 warning**；全量 Python **12 failed / 3380 passed / 19 skipped**，前端全量 **7 failed / 1502 passed**，typecheck/build/Docker 配置通过；完整 Browser **6 failed / 164 passed**。失败逐名与影响见 [AW11 验收](../../implementation/agent-author-workflow-acceptance.md)。目标浏览器跨会话来源流已完成 V1/O1 Provider 输入与候选审阅断言，在旧脚本末尾定位器上超时；本轮不修改既有 WIP 断言。552 个 backend/frontend/src 文件在全量 Python 前后 hash 一致。真实 Provider 未验证；Git 未交付。

## 6. 问题覆盖表

两个报告均有 C01；这里用“写入 C01”和“HC.C01”避免混淆。

| 依据 | 问题 | 主任务 | 生产验收断言 |
| --- | --- | --- | --- |
| F01 | typed 资料提交被规则同步回滚 | AW01 | 同步两次仍为批准的新值 |
| F02 | 写规则文件不更新结构化资料 | AW01 | 文件、资料页投影、来源一致 |
| F03 | 旧审批覆盖作者后改 | AW02 | entity/外部章节文件新值保留，旧批准冲突 |
| F04 | 写入后失败重试重复创建 | AW06 | 改 call ID 也不重放已应用副作用 |
| F05 | LENGTH 成功与可应用半篇 | AW08 | failed/incomplete，应用 API 拒绝 |
| F06 | 启动后才过期 lease 无恢复 | AW06 | 后续有界回收，活跃 worker 不受影响 |
| F07 | archive 批准后不支持 | AW08 | schema→批准→归档实际成功 |
| F08 | create 省略正文无法执行 | AW08 | 空章/登记/新正文三种行为明确 |
| HC.C01 | author/project 绕过 private | AW03 | 生产模型消息无私有关系文本 |
| HC.C02 | 旧原文工具结果绕过 POV | AW04 | 直接拒绝和历史拒绝一致 |
| H01 | 同批读取结果重复 | AW05 | 一 call 一真实 terminal result |
| H02 | 混批问题答案丢失 | AW05 | 决定两顺序均把答案送模型一次 |
| HC.C03 | 整体请求超预算 | AW07 | 最终 payload 超限时不发请求 |
| HC.C04 | 作者合法 marker 块被删 | AW03 | author 保留独有正文，manifest/hash 一致 |
| 写入 C01 | 基础实体不足以写完整档案 | AW10 | UI 实际 profile 值变化，metadata 非替代 |
| POV 推荐 | 每对话强制人物过于专用 | AW09 | 无 viewer 可讨论，明确人物任务有约束 |
| 设计边界 | 旧正文/摘要、冻结包、配置身份 | AW04/AW05/AW09 | 视角分支、实际消费、恢复政策稳定 |

## 7. 最终作者验收矩阵

| 场景 | 作者应看到的结果 | 核对依据 |
| --- | --- | --- |
| 新对话讨论某地点，无 POV | 可以发送、讨论并提出资料建议 | 实际请求政策=author，允许来源已消费 |
| `@人物A @人物B` 讨论关系 | 两个参考标签，仍为作者模式 | source_ids 含两个身份，viewer 未被自动设置 |
| `/` 选择人物A POV，再 `@人物B` | 仍按 A 认知，B 只是参考 | 请求政策独立，受限引用不扩大知识范围 |
| 全书规划跨人物 | 可分析，不需要选一个主角 | 工作范围和知识模式分开 |
| 指定人物续写 | 继承/明确该人物认知和时点 | 模型消息、历史分支无不允许资料 |
| author 聊秘密后切人物模式 | 页面历史仍在，模型不继承宽范围秘密 | assistant 正文和 ToolResult 两类 sentinel |
| 改人物简介、地点环境并采用 | 未采用不变；采用后页面/文件一致 | profile、受管条目、Story Commit、重复同步 |
| 预览后作者手改资料或文件 | 旧采用被拒绝，新值保留 | CAS/内容 fingerprint |
| 同批写入审批和作者提问 | 每笔操作各自结算，答案可影响下一步 | durable interaction 与实际模型消息一致 |
| 写入成功后 Provider 失败 | 可查已保存部分；继续不再次创建 | operation 回执、实体数量、恢复 transcript |
| 服务快速重启，旧 lease 后过期 | 不永久卡 running，能核对或继续 | lease/CAS/未知状态 |
| 大中文请求/长工具结果 | 明确预算提示或安全退让 | 每次 dispatch 的完整预算 |
| 正文截断 | 保留部分稿，显示未完成，不能直接应用 | stop reason、artifact 和应用 API |
| 创建空章、登记已有稿、归档 | 参数合同和实际结果一致 | 文件原文、章节状态、回执 |
| 自定义作者资料 | 人工创建/字段/模板/复制保持可用；AI 不偷读 | AM19/AM21/AM22 回归 |
| 切换项目、迟到事件、重复操作 | 不跨项目、不重复采用 | 现有 session/generation/operation 门 |

## 8. 验证命令与交付规则

### 可直接转入正式 tests 的新合同示例

以下使用拟新增入口；在对应任务实现前应产生 RED。AW00 先建立模块接口以便区分“模块尚未创建”和真正行为缺陷；正式 RED 要落在断言处。已有 14 项缺陷直接迁移原诊断中的真实宿主剧本，不能用这些 helper 示例代替生产边界测试。

```python
# tests/test_agent_task_policy.py：采用现有临时 vault 方式。
from backend.story_state import StoryStateStore
from backend.agent_task_policy import resolve_task_policy

def test_author_chat_and_mentions_do_not_choose_a_viewer(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="Author task policy")
    a = store.create_entity(kind="character", name="人物A")
    b = store.create_entity(kind="character", name="人物B")
    context = {
        "context_version": 2,
        "work_scope": "project",
        "source_ids": [f"entity:{a['id']}", f"entity:{b['id']}"],
    }
    policy = resolve_task_policy(store, context, {}, "", legacy=False)
    assert policy.knowledge_mode == "author"
    assert policy.viewer_entity_id is None
    assert policy.work_scope == "project"

def test_explicit_viewer_is_independent_of_another_character_reference(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="POV reference policy")
    a = store.create_entity(kind="character", name="人物A")
    b = store.create_entity(kind="character", name="人物B")
    context = {
        "context_version": 2,
        "work_scope": "project",
        "knowledge_mode": "character",
        "viewer_entity_id": a["id"],
        "source_ids": [f"entity:{b['id']}"],
    }
    policy = resolve_task_policy(store, context, {}, "", legacy=False)
    assert policy.knowledge_mode == "character"
    assert policy.viewer_entity_id == a["id"]
```

```python
# tests/agent_runtime/test_request_budget.py：项目估算与 wire 结构联合检查。
from backend.agent_runtime.request_budget import inspect_request_budget

def test_large_chinese_request_is_rejected_before_transport():
    payload = {
        "model": "test-injected",
        "messages": [{"role": "user", "content": "故事资料" * 1500}],
        "tools": [],
        "max_tokens": 358,
    }
    report = inspect_request_budget(payload, context_window=4096)
    assert report["estimated_total"] > 4096
    assert report["fit"] is False

def test_tools_are_part_of_the_final_request_budget():
    payload = {
        "model": "test-injected",
        "messages": [{"role": "user", "content": "讨论地点"}],
        "tools": [{
            "type": "function",
            "function": {
                "name": "read_allowed_record",
                "description": "有界资料说明" * 1500,
                "parameters": {"type": "object", "properties": {}},
            },
        }],
        "max_tokens": 358,
    }
    report = inspect_request_budget(payload, context_window=4096)
    assert report["estimated_total"] > 4096
    assert report["fit"] is False
```

生产集成仍需 assert transport/stream 未收到超限请求，不能只因为纯函数返回 fit=False 就判定 AW07 通过。前端至少按顺序操作 `/` POV→`@` 引用→移除引用→切作者模式，检查实际发送 body，不能只断言标签渲染。

以下命令是**实施后的门**，本次编制未运行产品回归，不沿用两份评审或资料专项数字宣称方案通过。

```powershell
$env:PYTHONPATH='tests'
$env:PYTHONIOENCODING='utf-8'
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_agent_author_workflow_integration.py
& .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_story_state.py tests/test_story_api.py tests/test_backend_bootstrap.py
& .venv/Scripts/python.exe -m pytest -q -p vaultguard
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run --maxWorkers=2
npm --prefix frontend run build
npm --prefix frontend run test:browser
docker compose config --quiet
& .venv/Scripts/python.exe scripts/docs_anchor_check.py docs/superpowers/plans/2026-10-06-agent-reliability-author-workflow-plan.md
git diff --check
```

前端不缺依赖就不重复 npm ci；缺依赖按 lockfile 安装。浏览器使用自身 throwaway vault，不连接作者真实服务。全量 Python 成本较高，集中在 AW11；focused 中发生新失败时先定位，不重复全量掩盖。

本批新增表/列/回执如影响 app startup/main.config/TestClient，必须带 vaultguard 重跑 bootstrap、备份、删除和 installed-layout 相关现有门；不另加 Tauri/Rust 门。

### 阶段交付

- **第一批：AW00–AW08。** 关闭数据覆盖、来源分歧、泄露、恢复、重放、预算与伪成功问题；不扩大资料能力或放开模型读取。
- **第二批：AW09。** 默认作者模式与按任务视角，必须在第一批相关门通过后开放。
- **第三批：AW10–AW11。** 完整预设档案候选、多 owner 采用、集成验收与交接。自定义资料共享另立范围。

每批结束给出可审查差异、已跑命令和剩余失败。来源不确定、checkpoint 无法安全还原或审批基线缺失时保持数据不变并报告，不用新增提示词/吞异常/降成 author 让流程看似顺利。
