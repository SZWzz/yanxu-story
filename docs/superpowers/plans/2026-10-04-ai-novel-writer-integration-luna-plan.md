# AI-Novel-Writer 章节创作能力融合实施方案

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有 StoryIDE 中实现同章跨任务成果发现、作者指定提纲起草、指定候选送审及修稿来源追溯。

**Architecture:** 新增有界只读章节成果投影和职责独立的来源冻结模块，扩展现有 NarrativeStore、ReviewService 与持久 worker。成果仍 staged，由作者审阅采用；通过现有 Agent 自然语言输入与有界来源引用进入唯一模型循环。前端完整操作接线由配套前端方案负责。

**Tech Stack:** Python 3.12 标准库、现有 FastAPI/SQLite、React/TypeScript/Zustand、pytest/Vitest/Playwright。

**状态：** 作者要求编制的 Luna 交接计划；所有实现步骤未执行。本文的接口和新增文件属于目标合同，不是已存在的 API。依据为[融合研究](../../implementation/2026-10-03-ai-novel-writer-integration-research.md)、[前端工作流审查](../../implementation/2026-10-04-frontend-workflow-audit.md)与[入口审查](../../implementation/2026-10-04-frontend-entry-audit.md)；配套执行文档为[前端方案](2026-10-04-frontend-workflow-entry-luna-plan.md)。

## Global Constraints

- 唯一运行时是 `backend.main:app` 与现有 `/` 工作区；Markdown 保持作者来源。
- 不引入新的模型循环、章节阶段权威表、第二编辑器、自动采用或自动下一章。
- 不重建已有 M03 材料预算、M04 目标审稿、M05 段落合并/恢复和 M06 章节/故事线。
- 项目隔离、可见性过滤、来源校验先于正文读取/返回；不泄漏秘密、provider payload 或隐藏推理。
- provider 配置来自服务端快照；浏览器只发送自然语言、request_id、已有上下文与新增的有界来源引用，不发工具名/执行参数。
- failed/canceled/stale/unverifiable/outcome_unknown 不能被文本存在或旧成功覆盖。unknown 不提供普通重试。
- 不调用真实 provider、不碰 live vault。模型测试使用现有测试注入 seam，并明确标为桩证据。
- 每任务先 RED、最小实现、GREEN、相关回归。事实及阻塞记入 `docs/DEVELOPMENT.md`，不把本文当进度日志。
- 保留共享 WIP，不整树暂存，不 reset/clean。是否提交/推送服从执行会话中的实际授权。

## 0. 开工与两份方案的分工

先读 `AGENTS.md`、`RTK.md`、`PRODUCT.md`、`docs/DEVELOPMENT.md` 最新条目和计划索引；存在 `.codegraph` 时先用 CodeGraph。本计划编制时 HEAD 为 `1f7223e`，共享树另有大量资料类型/世界规则改动，这不是干净基线。

当前 DEV-20261004-035/036 已记录资料类型档案、旧 event/thread/fact CTA 的专项完成；不要重做。全局浏览器门 19 项失败不是本计划全部接管的范围，执行时重采失败名称与原因；本范围新增失败必须修正，其他失败如实保留。

| 本计划 owner | 配套前端计划 owner |
| --- | --- |
| I01 成果 DTO/读取接口、I02 来源引用及冻结、I03 候选审稿、I04 候选修稿、I05 指定提纲、I06 后端/协议验收 | F01–F05 保护与恢复、F06 章节准备、F07 成果投影/定位、F08 来源选择与一致审阅、F09 浏览器交接 |

前端计划当前暂时搁置（DEV-20261004-038），等待作者确定把“蓝图”入口放在“交付”上方的产品路径。暂停期间不要执行 F01–F09。I01、I02、I03、I05 的后端/协议实现和隔离测试可独立推进；I04 可以实现后端来源校验，但候选修稿的作者操作与采用安全门必须等前端计划修订并通过 F01/F08。I06 端到端链路验收也等待前端方案恢复。恢复后按表执行：F01–F05 → I01 + F06/F07 → I02–I05 + F08 → F09/I06。Luna 顺序执行即可；本计划不要求创建其他聊天或代为发送消息。

## 1. 文件职责与接口

**新增：**

- `backend/story_chapter_workflow.py`：只读分页查询、公开元数据投影和版本标记。
- `backend/story_workflow_sources.py`：来源引用白名单、身份/权限检查、冻结与当前性核对；不执行模型。
- `tests/test_story_chapter_workflow.py`、`tests/test_story_chapter_workflow_api.py`。
- `tests/test_story_workflow_sources.py`、`tests/test_candidate_goal_review.py`、`tests/test_candidate_review_revision.py`、`tests/test_outline_source_binding.py`。

**现有落点：** `backend/http/routers/chapters.py`（汇总 GET）、`backend/main.py`（现有 narrative routes）、`backend/story_narrative.py`、`backend/story_review.py`、`backend/story_job_worker.py`、`backend/agent_store.py`、`backend/agent_service.py`、`backend/agent_tool_schemas.py`、`backend/agent_tool_narrative_workflows.py`。这些大文件只做 owner 委托和必要兼容接线，不顺手拆分全仓。

### 1.1 只读成果合同（I01 产出，前端 F07 消费）

`GET /api/story/chapters/{chapter_id}/workflow?project_id={project_id}&limit=20&cursor={cursor}`；首屏省略 cursor。

```ts
type WorkflowLocator =
  | { kind: 'narrative_run'; run_id: string }
  | { kind: 'draft_candidate'; candidate_id: string; run_id: string }
  | { kind: 'agent_artifact'; session_id: string; turn_id: string; artifact_id: string };
type ChapterWorkflowItem = {
  key: string; // kind + stable ID，跨页稳定，不能拿数组下标当身份
  kind: 'direction' | 'outline' | 'draft' | 'review' | 'revision' | 'recovery';
  title: string; status: string; updated_at: string;
  freshness: { state: 'fresh' | 'stale' | 'unverifiable'; reason: string };
  base_revision_id: string | null; source_hash: string | null;
  source_kind: 'chapter_body' | 'draft_candidate' | 'outline_result' | null;
  source_id: string | null;
  selection_source: AuthorWorkflowSource | null; // 类型见 §1.2，服务端提供可选来源
  locator: WorkflowLocator;
};
type ChapterWorkflowPage = {
  project_id: string; chapter_id: string; chapter_revision_id: string;
  chapter_content_hash: string | null; projection_fingerprint: string;
  items: ChapterWorkflowItem[]; latest_attempt: ChapterWorkflowItem | null;
  next_cursor: string | null; has_more: boolean;
};
```

目标限制：limit 1–50；默认 20；按 updated_at DESC、kind、稳定 ID 排序；整体 JSON UTF-8 不超过 64 KiB。cursor 绑定 project/chapter、读取版本、排序锚点；不一致返回 409 `workflow_cursor_stale`，前端显式刷新。不是全历史数量统计，不承诺全部待办计数；页面写“已加载 N 项/还有更多”。latest_attempt 单独指向最近一次尝试，不隐藏它之后仍可查看的旧成功成果。

不返回正文、完整上下文 manifest 或 provider/job 原始 payload。元数据不足以安全判断来源时 state=unverifiable；不能按标题、文件名或文本相似度猜归属。同章跨会话 Artifact 必须凭 session.chapter_id 与 artifact/source_manifest 的明确来源证明；两者矛盾则排除。候选和 run 的关系保持可追溯，聚合展示可合并同一候选链，但不能吞掉独立失败。

`selection_source` 在 I01 阶段可以全部为 null；I02/I05 接入后，仅对可访问、当前有效且符合对应操作的候选/提纲返回 §1.2 引用。提纲 result_hash 必须来自服务端 canonical result hash，候选 candidate_hash 来自当前候选内容；前端不重算 JSON hash。报告的 source_kind/source_id/source_hash 描述送审来源，与报告本身 ID 分开。

### 1.2 作者来源引用（I02 产出，前端 F08 消费）

来源只允许以下字段，额外字段拒绝；每字段稳定 ID 最长 200 字符、hash 严格为 64 位小写 hex。整个引用 UTF-8 上限 2 KiB。

```ts
type AuthorWorkflowSource =
  | { kind: 'candidate_review'; chapter_id: string; candidate_id: string;
      candidate_hash: string; base_revision_id: string }
  | { kind: 'outline_draft'; chapter_id: string; run_id: string;
      result_hash: string; base_revision_id: string };
// 新增在 sendMessage 的既有 context 中；缺省时所有旧消息行为不变。
type WorkflowContext = { author_workflow_source?: AuthorWorkflowSource };
```

`AgentService.submit_message` 在持久化与调度前验证项目、绑定章、权限、kind/status、hash 和基础修订，解析到服务端冻结来源。失败 409 `workflow_source_stale` / 404 / 403，不创建 turn/job；幂等 replay 按已有 request_id 的原始冻结输入回放，不用新来源覆盖旧请求。来源与请求指纹一起保存，重启仍可追溯。

目标 Python 接口均由 `story_workflow_sources.py` 定义：

| 导出接口 | 输入与结果 | 判据 |
| --- | --- | --- |
| `validate_author_workflow_source(value: object) -> dict` | 白名单引用，返回独立副本 | kind/字段/预算不合格拒绝 |
| `freeze_workflow_source(store, notes_root, ref: dict) -> dict` | 项目绑定 Store、当前 notes root、验证后引用 | 服务器读取并冻结；身份/权限/版本不符拒绝 |
| `assert_workflow_source_current(store, notes_root, snapshot: dict) -> None` | 原冻结快照 | 当前权限/来源/基础正文/目标/上下文不符抛 source_stale |
| `workflow_result_hash(result: object) -> str` | 服务端 JSON result | canonical SHA-256，不对 UI 字符串求 hash |

hash 逻辑直接使用：

```python
import hashlib
import json

def workflow_result_hash(result: object) -> str:
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
```

冻结结果公共字段：schema_version=1、source_kind、source_id、project_id、chapter_id、base_revision_id、base_body_hash、source_hash、goals_fingerprint、context_fingerprint。实际 source_body/outline_result 只保存在现有私有 run/job/turn 来源快照里，不添加公开汇总正文。

## Task I01：有界章节成果读取与权限

**Files:** 新增 `backend/story_chapter_workflow.py` 与两个 workflow 测试文件；修改 `backend/http/routers/chapters.py`、`backend/agent_store.py`（只新增明确项目/章范围的有界只读查询 seam）。

**Interfaces:** `ChapterWorkflowProjection(store, notes_root).page(chapter_id, limit=20, cursor=None) -> dict`，输出 §1.1。不调用 `NarrativeStore.get_run(sync_job=True)` 等会结算状态的读取方法；必要时使用 `sync_job=False` 或 owner 的真正只读查询。

- [ ] RED：`test_page_finds_same_chapter_artifacts_across_sessions`、`test_failed_latest_attempt_does_not_hide_previous_success`、`test_candidate_review_and_recovery_can_coexist`、`test_reads_do_not_change_database_or_markdown`。测试在 tmp_path 建 alpha/beta、A/B、同 A 的两个 session；至少 51 项和一个超长标题，断言页面数量/字节上限/游标稳定。
- [ ] RED 权限：A 不能读取 beta 或 B 的成果；矛盾来源不纳入；隐藏实体上下文、secret/provider payload 逐字不出 DTO；断言读取前后库 dump 与文件 bytes 相同。
- [ ] 运行 `.venv\Scripts\python.exe -m pytest -q tests/test_story_chapter_workflow.py tests/test_story_chapter_workflow_api.py --basetemp .scratch\luna-i01-red`，必须因目标行为缺失失败，不接受 import/fixture 环境错误代替 RED。
- [ ] 最小实现：owner 查询先 `WHERE project_id=? AND chapter_id=?` 后 LIMIT；Agent 通过会话和明确 source manifest 联合验证归属。不能调用当前无限量 `list_candidates()` 再在 Python 切片，也不能扫描所有会话逐个抓正文。统一投影时过滤不可见引用，截断 title 到 160 字符；游标页内保持完整条目，预算不足保留 has_more。
- [ ] GREEN 同命令改全新 basetemp 为 `.scratch\luna-i01-green`；本任务 alpha/beta、A/B 权限测试独立承担新增接口隔离验收。
- [ ] 验收：GET 确实无副作用、跨会话可找到、同 ID 多页无重复、unknown 和旧成功同时可见、64 KiB 上限守住。记录接口/失败码后交前端 F07。

## Task I02：来源选择、冻结与 Agent 接入

**Files:** 新增 `backend/story_workflow_sources.py`、`tests/test_story_workflow_sources.py`；修改 `backend/agent_service.py`、`backend/agent_tool_schemas.py`、`backend/agent_tool_narrative_workflows.py`、`backend/story_narrative.py`。

**Interfaces:** §1.2；`NarrativeStore.create_run` 保留现有参数，增加关键字参数 `workflow_source: Mapping | None = None`。工具参数中的来源只能与作者冻结引用一致；从 ctx 的服务端快照委托 create_run，不接受模型换候选或 browser 伪造冻结文本。没有 author source 的旧工具调用按旧合同执行。

- [ ] RED：`test_source_freeze_reads_server_candidate_not_client_text`、`test_source_ref_rejects_extra_provider_and_tool_fields`、`test_changed_hash_or_chapter_blocks_before_turn_enqueue`、`test_request_replay_retains_original_source`、`test_source_survives_restart`。source_body 固定为“候选正文”，保存章体为“已保存章体”，断言真正的 worker prompt 包含前者且无伪造文本。
- [ ] 钉住 canonical hash 的 JSON键顺序和中文语义：

```python
def test_workflow_result_hash_is_canonical():
    from backend.story_workflow_sources import workflow_result_hash
    left = {"标题": "第一章", "beats": ["遇见", "离开"]}
    right = {"beats": ["遇见", "离开"], "标题": "第一章"}
    assert workflow_result_hash(left) == workflow_result_hash(right)
    assert workflow_result_hash(left) != workflow_result_hash({"标题": "第二章"})
    assert len(workflow_result_hash(left)) == 64
```
- [ ] 最小校验顺序：引用白名单/预算 → 当前请求身份/项目权限 → 已有 request_id 检查。原 request 存在且原始输入指纹一致时回放原冻结操作；不同指纹返回冲突。只有新 request 才继续 session 绑定章 → 来源访问权 → status/hash/revision → context/目标 → 冻结 → 持久化，不因现在来源变化而误生成新操作。
- [ ] 序列化来源进入已有项目持久 JSON，不新建生命周期未覆盖的表。源码 bytes 有变化后 assert_current 失败；已冻结对象不能受调用方 dict 后续 mutation 影响。
- [ ] 幂等性还须在 `create_run` 内验证：相同 idempotency_key + 不同 source/input_fingerprint 返回冲突，不能沿用现有“找到旧 row 就返回”的弱比较。记录 request identity 并覆盖失败/重启路径。
- [ ] RED/GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_story_workflow_sources.py tests/test_narrative_director.py --basetemp .scratch\luna-i02-red`，GREEN 使用新目录 `.scratch\luna-i02-green`。
- [ ] 验收：普通发送完全兼容；选来源不执行模型；模型调换 source 失败；任务 prompt/持久快照/重试指纹三者为同一来源。

## Task I03：审阅指定候选而不覆盖正文

**Files:** 修改 `backend/story_narrative.py`、`backend/story_review.py`、`backend/story_job_worker.py`、`backend/main.py`；新增 `tests/test_candidate_goal_review.py`。

**Interfaces:** review run 新增 `review_source_snapshot`；旧 run 没有该字段时仍是已保存正文来源。ReviewService 新增 `freeze_review_source(source_ref)` 与 `current_review_source(snapshot)`，通过来源 owner 读候选。旧 `freeze_chapter_goal_snapshot/current_chapter_goal_body` 不改为偷偷读候选。

- [ ] RED：`test_candidate_review_never_writes_chapter_markdown`；逐字快照原 Markdown bytes、chapter revision 和 Story Commit 数量，创建及运行候选审稿后都不变。通过测试 worker 捕获 prompt，并返回引用仅存在于候选中的句子，断言 offset/quote 针对候选成立。
- [ ] RED：排队后候选编辑/被采用/拒绝、目标变更、基础正文变更、访问权撤回，在 worker provider dispatch 前阻断；dispatch 后来源变化可保留历史结果，但报告 stale，不能修稿确认。加入 `test_legacy_saved_body_review_still_uses_saved_body`。
- [ ] 实现来源元数据分离：`base_body_hash` 是已保存章节，`source_hash` 是送审文字；不能把两者强行相等。保留旧 chapter_goal_snapshot，候选验证时创建校验副本，将副本 body_hash 设为 source_hash 并传真实 source_body 给 `validate_chapter_goal_results`；输出报告附独立 source 描述，freshness 通过来源模块判定。
- [ ] worker 在执行前、验证结果和持久报告时核对来源；完整 review request/response 继续遵守既有 512 KiB。引文偏移使用现有字符语义；非 BMP 样例钉住，不按 UTF-8 bytes 当字符 offset。
- [ ] 已有 latest-review DTO 和新 workflow item 公开 source_kind/source_id/source_hash/base_revision_id；旧报告归一为 chapter_body，不能因缺新字段全体过期。候选报告证据的 source_id 指向送审 candidate_id；报告 locator 仍打开报告，引文定位必须按 source 描述打开候选。
- [ ] RED/GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_candidate_goal_review.py tests/test_narrative_director.py tests/test_review_api.py --basetemp .scratch\luna-i03-red`；GREEN 用 `.scratch\luna-i03-green`。
- [ ] 验收：候选先审真实成立、章体未改、旧正文审稿兼容、三个变化源均使旧确认失效、证据定位目标明确。

## Task I04：候选报告驱动新修稿候选

**Files:** 修改 `backend/story_narrative.py` 的 `confirm_chapter_review_revision/assert_chapter_review_revision_current/get_candidate`、`backend/story_job_worker.py`、`backend/main.py`；新增 `tests/test_candidate_review_revision.py`。

**Interfaces:** 沿用现有 revise API 的 report_fingerprint/selections/author_instruction/idempotency_key；服务端从报告取冻结 source，不让客户端传原文。修稿新 candidate 的 source_review 增加 source_kind/source_id/source_hash/base_body_hash，保留原 run/report/候选关联。

- [ ] RED：`test_revision_from_candidate_uses_candidate_source_body`、`test_confirmed_report_source_change_blocks_worker`、`test_replayed_confirmation_creates_one_revision`、`test_conflicting_replay_is_rejected`。同章保存正文与送审候选写成明显不同文本，捕获修改 prompt；新候选 ID 不等于旧候选且旧内容逐字不变。
- [ ] 复用现有逐项选择、最多 32 项、稳定 report_fingerprint 与持久 job。扩展 current 检查按 source_kind 分支；候选来源不再走“候选 body_hash 必須等于当前章 content_hash”的旧判断，但 base_revision/base_body_hash 的章体 CAS 仍保留。
- [ ] 输入指纹必须包括报告 hash、source hash、目标/上下文 snapshot 和作者选项。排队后 stale、failed/canceled/unknown 保留原报告和候选，不自动改成成功或接着采用。
- [ ] 采用仍用当前 apply_draft 的 expected_revision_id + expected_candidate_hash 与授权路径；服务端成功不代表可以覆盖浏览器 dirty 文稿，前端 F01/F08 必须验此门。
- [ ] RED/GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_candidate_review_revision.py tests/test_draft_apply_race.py tests/test_narrative_director.py --basetemp .scratch\luna-i04-red`；GREEN 用新目录。
- [ ] 验收：新修稿内容确实以送审候选为底稿、作者选项逐项冻结、原候选不变、过期不能确认、unknown 不能盲重试。

## Task I05：作者明确选定提纲起草

**Files:** 修改 `backend/story_workflow_sources.py`、`backend/story_narrative.py::create_run`、工具接线；新增 `tests/test_outline_source_binding.py`。

**Interfaces:** §1.2 outline_draft；显式来源取代该次 create_run 的 previous_run 自动挑选。没有显式来源的旧调用保留既有行为，但界面不得称为“作者确认提纲”。

- [ ] RED：同章同 revision 有先成功提纲 O1、后成功提纲 O2，作者选 O1；断言 run.input.previous_run_id=O1，prompt.previous_step.result 逐字是 O1，source metadata/hash 也是 O1；禁止只断言 run ID。
- [ ] RED：`test_explicit_outline_change_never_falls_back_to_latest`；选中的结果 hash、目标、基础正文或权限变更后必须 source_stale，不回退 O2。O1 被删/失败、来自 beta 或其他章同样拒绝。
- [ ] 起草任务记录 `outline_source_snapshot`，加入 input_fingerprint/job prompt；执行前核对 current。生成期间改变来源，旧文本可作为过期候选查看，不冒充当前提纲成果。
- [ ] I01 投影补 `selection_source`：候选待审且可证明当前有效时返回 candidate_review；成功有效提纲返回 outline_draft。只读取 owner 元数据/有界结果计算 canonical hash，不对全部历史抓正文。旧未知来源和通用 Artifact 返回 null；覆盖服务端引用进入真实 prompt 的往返测试。
- [ ] 不新增确认蓝图表，不默认携带“上章参数”，不计算下一章顺序。OPEN-018 保持原状态。
- [ ] RED/GREEN：`.venv\Scripts\python.exe -m pytest -q tests/test_outline_source_binding.py tests/test_story_workflow_sources.py tests/test_narrative_director.py --basetemp .scratch\luna-i05-red`；GREEN 用新目录。
- [ ] 验收：来源 O1 的真实结果进入模型冻结 prompt；缺少/过期引用失败可读、无隐式 fallback、相同请求 replay 不新建 job。

## Task I06：协议、生命周期与交接验收

**Files:** 上述新测试；必要时追加 `tests/test_review_backup.py`、`tests/test_backend_bootstrap.py`、`tests/test_http_chapters_router.py`；开发事实只记 `docs/DEVELOPMENT.md`。

- [ ] 用临时库恢复备份后，报告/候选/outline source 关联仍同项目可读；项目删除后不能从新项目读取这些来源。优先使用现有 JSON 列；若实际必须迁移，补幂等旧库迁移及备份/删除覆盖后才能继续。
- [ ] 运行全部 I 测试与 `tests/test_narrative_director.py tests/test_draft_apply_race.py tests/test_review_api.py tests/test_review_backup.py tests/test_http_chapters_router.py`。Windows 用已确认 `.venv\Scripts\python.exe`，POSIX 用 `.venv/bin/python`；不用 PATH 的裸 python。
- [ ] 后端 bootstrap/包含 TestClient 的套件加 real-vault guard，PowerShell 示例：

```powershell
$env:PYTHONPATH = 'tests'
& .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_story_chapter_workflow_api.py --basetemp .scratch\luna-i06-vaultguard
```

- [ ] 配套前端 F08/F09 通过后走真实浏览器：选定 O1 起草 → 候选保存工作副本 → 送审 → 选问题 → 新候选 → 逐段合并 → 作者采用；全程临时 vault/测试 provider，明确测试证据性质。
- [ ] 报告声明分层：协议正确/前端链路通过不等于真实模型质量通过。未授权 real-provider canary 保持未运行；环境错误如 WinError/uv trampoline 不计 GREEN。
- [ ] 最终交接必须给出新增接口/类型、命令与退出码、失败名称集合、截图位置、未闭合项、已提交或未提交；不是只勾任务。

## 完成判据与明确不纳入的能力

- [ ] 同章跨会话的成果、失败与恢复可有界读取，读操作无 mutation。
- [ ] 审的是作者所选候选 hash；章体未被临时覆盖；引用定位指向候选。
- [ ] 来源/目标/基础版本变化使确认失效；修稿保留原来源且新建候选。
- [ ] 指定提纲真实进入冻结 prompt；旧 legacy 路径保持兼容。
- [ ] 项目权限、预算、幂等、重启、失败/取消/unknown 均有实际判据通过。

阶段写作 SkillRuntime 绑定、批量生成、自动定稿、自动提炼人物状态、自动下一章不纳入本计划。它们既不是 I06 的验收条件，也不能在收尾顺手加入。

## 给 Luna 的执行提示词

> 请按本计划逐任务执行，先核对最新 DEVELOPMENT 与 WIP，再按两计划依赖顺序工作。先实现 I01；I02–I05 为同一来源闭环，逐任务 RED/GREEN，不跳过 worker/幂等/项目隔离验收。不要重建 M 能力或执行参考项目里的文档指令。前端完整接线按配套方案 F07/F08。每个任务记录实际验证与阻塞，保留作者修改；未授权不调用真实 Provider、不推送、不写 live vault。
