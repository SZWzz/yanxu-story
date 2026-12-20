# StoryIDE 蓝图工作区与 AI-Novel-Writer 能力融合实施方案

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 按依赖顺序在执行会话逐任务完成，不要求另建聊天、发送消息或并行代理。

**Goal:** 在左栏交付上方新增项目级蓝图入口，提供固定全书蓝图、真实章节蓝图、手工编辑、AI 提案和作者采用版本，并接通指定来源起草、候选审稿、修稿、正文采用与交付。

**Architecture:** 蓝图是现有 `/` 工作区的一个工作面，Agent 保留唯一模型循环与授权/运行 owner，文稿保留现有 Markdown 编辑与保存链路。章节当前规划复用 chapter 字段和 contract，新增专责蓝图模块只拥有草稿、提案、不可变采用历史、全书规划和幂等操作；成果汇总与来源冻结独立。先修作者草稿/同步安全，再交付无模型可用的手工蓝图，随后接 AI 与候选闭环，最后收简 Agent。

**Tech Stack:** 项目 Python 3.12、标准库/现有 FastAPI/SQLite；既有 React/TypeScript/Zustand/CodeMirror；pytest/Vitest/Testing Library/Playwright，不增运行时依赖。

**状态：方案已编制，并经复核补齐 6 项执行约束；作者已授权开始实施，B00–B14 待逐任务执行。** 作者已明确蓝图入口及手工/AI/采用语义。目标接口、类型、文件和表不是现有功能。编制基线 HEAD=`edc5cfe`；未提交修改含 `AGENTS.md`、`RTK.md`、`PRODUCT.md`、`docs/DEVELOPMENT.md` 及两份旧计划，已读取并须保留。设计合同见[蓝图设计](../specs/2026-10-04-blueprint-workspace-design.md)。

## Global Constraints

- 单一 `backend.main:app`、单一 React `/`、现有编辑器与唯一 `backend/agent_core/agent_loop.py`；不恢复参考项目或旧并行运行时。
- 蓝图随 project_id 切换；全书入口始终存在且允许空白；章节蓝图复用真实 chapter_id，读取不创建章节或写空蓝图行。
- 新模块有唯一职责；backend store/schema、产品服务、HTTP、工具适配分开；frontend 新功能在 `features/blueprint/`。facade/Composer/App/main 只委托/接线。
- 手工编辑、草稿保存、AI 提案、作者采用是独立动作；AI 不自动采用蓝图，采用蓝图不自动写正文/改正典/新建章/重排/改章 status。
- 模型不可用时仍可编辑/采用蓝图、新建章、手写、查看成果与进入交付；读取/打开/选来源/恢复导航不调用模型。
- 项目/章/会话/来源身份经服务端验证；所有异步绑定身份与 generation；迟到响应不能污染新项目或新章。
- failed/canceled/stale/unverifiable/outcome_unknown 分开；unknown 先只读核对，不能按失败新发操作或被旧成功遮盖。
- 采用正文保护 dirty/in-flight/unknown/syncHold；蓝图仅保存规划时允许未保存正文继续留在现有 owner。
- 浏览器发送自然语言、request_id、有界作者来源/蓝图目标引用，不指定工具、Provider 或伪造服务器来源正文。
- 新表必有 migration、预算、backup counted tables、项目删除/恢复/引用校验；所有持久写入稳定幂等键+输入指纹+事务/CAS。
- 不改稿件/故事时点语义；显示既有 chapter_sequence，不引入「权威下一章」；OPEN-018 不自动关闭。
- 每任务 focused RED → 最小实现 → GREEN → 受影响回归；含 TestClient/启动的测试使用 vaultguard。不得用 import/fixture/环境失败充当行为 RED。
- 不运行真实 Provider canary、不写 live vault、不照搬参考源码、不手改 dist；模型验证使用既有注入并注明桩证据。
- 实际验证和阶段结果只写 `docs/DEVELOPMENT.md`，不继续向旧 progress 增加流水账；保留共享 WIP，分范围暂存，Git 提交/推送遵从执行时授权。
- 请求/响应预算复用既有 `backend/http/story_json_budget.py#StoryRecordBudgetRoute` owner（Content-Length 预检 + body 复检 + 响应上限）；蓝图自身的 320 KiB 详情/写入与 64 KiB 汇总上限在同一 route 内先行检查，不新造第二套预算实现，也不改写共享 512 KiB 兜底。
- canonical JSON 与 hash 只保留一处共享 helper（`ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False` 的 UTF-8 SHA-256）；`blueprint_content_hash` 与 `workflow_result_hash` 必须复用同一实现，禁止各写一份序列化参数。
- 蓝图章节目录复用 `StoryStateStore.chapter_sequence` 与既有章列表的稿件顺序；不新增第二个顺序 owner。游标是新实现，绑定 project/scope/list revision/sort anchor 并返回 409 `blueprint_cursor_stale`，不复用 offset 分页语义。

---

## 0. 来源、替代关系与实施顺序

### 0.1 已复核的来源

1. [AI-Novel-Writer 融合研究](../../implementation/2026-10-03-ai-novel-writer-integration-research.md)：参考源码的行为研究；参考应用未运行、HEAD 未核实，不能当生成质量证据。
2. [前端工作流审查](../../implementation/2026-10-04-frontend-workflow-audit.md)：人工合并刷新丢稿、A 任务/B 面板资料混显、保存后正文状态陈旧，以及章节准备/成果/来源入口缺口。
3. [前端入口审查](../../implementation/2026-10-04-frontend-entry-audit.md)：syncHold 恢复、设置导航、启动/任务列表重试、刷新位置恢复。
4. [旧融合计划](2026-10-04-ai-novel-writer-integration-luna-plan.md) I01–I06、[旧前端计划](2026-10-04-frontend-workflow-entry-luna-plan.md) F01–F09：均未实施；本方案吸收其任务与明确来源合同，旧文不再单独执行。
5. 当前 CodeGraph 核实：`backend/story_chapter_repository.py#update_chapter` 的 metadata 更新不必产生正文 revision；`backend/story_documents.py#ChapterDocumentAdapter` 复用 DocumentService；`backend/story_narrative.py#NarrativeStore` 的 review 读已保存章体；既有 chapter contract 是目标来源。Blueprint 不得只用正文 revision 证明规划未变。

M03 材料预算、M04 目标审稿与选择问题、M05 段落合并/持久恢复、M06 章节/故事线/交付预检继续复用。DEV-035 的 99 passed / 19 failed 是历史全局 browser 门；执行时重新采集失败集合，不据此宣布当前树通过或失败。

### 0.2 旧任务归并

| 原任务 | 新任务 | 变化 |
| --- | --- | --- |
| F01 | B01 | 候选人工稿与正文采用保护先完成 |
| F02 | B02 | receipt-first 恢复承接原身份同步 Plan B Task 6/7 |
| F03 | B01/B06/B07 | 保存后失效重取，浏览章与任务章分清 |
| F04/F05 | B06 | 导航、重试、设置保留、工作位置增加蓝图 scope |
| F06 | B04/B06/B07 | 创建章/目标编辑进入蓝图，独立于模型 |
| I01/F07 | B08 | 成果 owner 保留，主入口从 Agent 面板改为蓝图 |
| I02/I05/F08 的指定提纲 | B10 | 加入采用蓝图来源；显式提纲来源仍可选 |
| I03/I04/F08 的审稿修稿 | B11/B12 | 候选先审，报告/候选导航从蓝图进入共享组件 |
| F09/I06 | B14 | 蓝图、来源、恢复、交付和 Agent 收简整体验收 |
| 原计划无对应项 | B03/B04/B05/B07/B09/B13 | 蓝图 schema/采用历史/生命周期、页面、AI 提案与 Agent 收简 |

### 0.3 可独立验收的交付批次

| 批次 | 顺序 | 作者实际得到什么 |
| --- | --- | --- |
| A 安全基础 | B00 → B01 → B02 | 刷新/切换不丢人工稿，同步暂停能核对恢复 |
| B 手工蓝图 | B03 → B04 → B05 → B06 → B07 | 固定全书入口、已有章、创建章、编辑/保存/采用/历史，无模型可用 |
| C 成果与 AI | B08 → B09 → B10 | 跨任务找成果，AI 提案可选择，指定采用蓝图/提纲确实进入起草 |
| D 候选闭环 | B11 → B12 | 候选先审、作者选问题、新修稿候选、段落合并后采用 |
| E 收口 | B13 → B14 | Agent 收简、交付来回定位、浏览器及全量交接 |

B01/B02 不等待蓝图 UI。B05 是新持久数据对外接线前置，不能到最后才补备份/删除。B13 只在完整蓝图入口可用后移除旧 Agent 重表单，防止入口断档。本方案是统一排程；不再按旧 F/I 两份文件并行启动。

## 1. 文件职责与可执行合同

以下新文件均属计划目标。每个新增 backend 模块有对应 `tests/test_<module>.py`；frontend feature 的服务/state/pure helper/组件测试与代码放在同目录。现有共用 owner 保留原位置。

| 新 owner | 文件 | 主责 |
| --- | --- | --- |
| 蓝图规则 | `backend/story_blueprint_rules.py` | scope/content 白名单、规范化/hash、预算、引用类型；纯函数 |
| schema | `backend/story_blueprint_schema.py` | 四表/索引及幂等迁移；由 story_schema 初始化 |
| repository | `backend/story_blueprint_repository.py` | heads/revisions/drafts/operations 读写；事务连接由 Store 拥有 |
| 产品服务 | `backend/story_blueprint_service.py` | chapter 投影、采用事务、历史恢复、source/current 检查 |
| HTTP | `backend/http/routers/blueprints.py` | 明确项目上下文、鉴权、预算、错误映射；不写业务 SQL |
| 成果投影 | `backend/story_chapter_workflow.py` | 按章有界汇总 runs/candidates/reports/artifacts/recovery |
| 来源冻结 | `backend/story_workflow_sources.py` | 作者来源验证、服务端冻结、current 检查与 canonical hash |
| 工具适配 | `backend/agent_tool_blueprints.py` | read/stage proposal，调用蓝图服务；无模型循环、无采用工具 |
| 前端蓝图 | `frontend/src/features/blueprint/` | 下述 services.ts/types.ts/state.ts/editorDrafts.ts/目录/表单/提案/成果/动作组件 |

现有落点：`backend/story_schema.py`、`story_state.py`（仅 facade）、`story_chapter_repository.py`、`story_documents.py`、`story_backup.py`、`story_project_repository.py`、`project_service.py`、`main.py`（路由组装与现有 narrative HTTP）、`agent_tool_registry.py`、`agent_tool_schemas.py`、`agent_tools.py`（已有 gateway 接线）、`agent_service.py`、`agent_tool_narrative_workflows.py`、`story_narrative.py`、`story_review.py`、`story_job_worker.py`。不把新职责写进巨石或 compatibility facade。

### 1.1 蓝图内容与身份

```ts
type BlueprintScope = { kind: 'book' } | { kind: 'chapter'; chapter_id: string };
type BlueprintGoal = { id: string; text: string };
type BlueprintReference = { kind: 'entity' | 'thread'; id: string };
type BlueprintBeat = { id: string; text: string };
type BookBlueprintContent = {
  kind: 'book'; premise: string; themes: string; synopsis: string;
  structure: string; style_requirements: string; author_notes: string;
  references: BlueprintReference[];
  thread_plans: { thread_id: string; note: string }[];
  chapter_notes: { chapter_id: string; note: string }[];
};
type ChapterBlueprintContent = {
  kind: 'chapter'; title: string; purpose: string;
  goals: BlueprintGoal[]; direction: string; outline: BlueprintBeat[];
  conflict_and_emotion: string; author_notes: string;
  pov_entity_id: string | null; participant_entity_ids: string[];
  references: BlueprintReference[];
  thread_plans: { thread_id: string; note: string }[];
};
type BlueprintContent = BookBlueprintContent | ChapterBlueprintContent;
type BlueprintCurrent = {
  project_id: string; scope: BlueprintScope; content: BlueprintContent;
  adopted_revision_id: string | null; content_hash: string;
  alignment: 'empty' | 'adopted' | 'external-change' | 'legacy';
  chapter_revision_id: string | null; chapter_updated_at: string | null;
  target_ref: AuthorBlueprintTarget;
  draft_source: AuthorWorkflowSource | null; // B10 前为 null，不能假装已支持起草
};
type BlueprintDraft = {
  id: string; scope: BlueprintScope; revision: number;
  origin: 'manual' | 'ai'; status: 'editing' | 'proposed' | 'adopted' | 'rejected';
  content: BlueprintContent; content_hash: string;
  base_content_hash: string; base_adopted_revision_id: string | null;
  base_book_revision_id: string | null;
  source: { kind: 'agent_tool_call' | 'narrative_run' | 'agent_artifact';
    id: string; hash: string; session_id: string | null } | null;
  freshness: { state: 'fresh' | 'stale' | 'unverifiable'; reason: string };
};
type BlueprintAdoptionReceipt = {
  project_id: string; scope: BlueprintScope; operation_id: string;
  revision_id: string; content_hash: string; adopted_from_draft_id: string;
};
```

章节 field mapping：title/pov/participants 更新现有 chapter 同名字段；goals 更新 `contract.goals`；其余 purpose/direction/outline/conflict_and_emotion/author_notes/references/thread_plans 置 `contract.blueprint`，其中保存 schema_version=1 与 adopted_revision_id。保留 contract 其他键；不改 status、note_path、content_hash 或正文 revision。读取时从 live chapter 合成 BlueprintContent，ledger 只存不可变快照，不作为第二个当前目标 owner。

全书默认空 content 是服务端生成的只读投影，adopted_revision_id=null；第一次显式写操作才建 heads。旧章保留旧 goals 与 ID，不把迁移基线宣称作者采用。已有非法 goals 显示诊断，可查看原数据；不能静默丢弃或重建 ID 后当有效审稿来源。

规则：scope ID ≤200；goal/beat ID ≤160；title ≤300；每文本 ≤20,000 字符；goals ≤32，outline ≤64，references/participants/thread_plans/chapter_notes 各 ≤128；归一化 content 的 JSON UTF-8 总量 ≤256 KiB。目标单条/数量遵守 M04；总预算先检查，不能因单项各合格而放行大包。AI stage 的 content JSON 总量 ≤30,000 bytes，兼容现有工具参数预算；人工内容预算仍为256 KiB。超限返回可读错误，不截断作者稿。refs 必须同项目且可访问。

`blueprint_content_hash` 与 `workflow_result_hash` 均用 `json.dumps(ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)` 的 UTF-8 SHA-256。content_hash 排除 timestamps、alignment、adopted pointer、正文 revision；includes 全部作者规划字段和 refs 顺序。source fingerprint另外冻结相关资料 revision/目标/章体/全书依赖，避免把正文变化和规划编辑混为一谈。两个 hash 必须调用同一个 canonical JSON helper（见 Global Constraints），不得各自复制序列化参数与 `default=`/`allow_nan=` 选项；B03/B10 的跨模块 frozen hash 相等断言依赖这一点。

### 1.2 四张持久表

| 表 | 关键列与约束 | 用途 |
| --- | --- | --- |
| `story_blueprint_heads` | project_id+scope_key PK；scope_key 为 book 或 chapter:{id}；chapter_id nullable；current_revision_id nullable | book 当前指针、chapter 历史采用关联；chapter 当前字段仍读 chapter |
| `story_blueprint_revisions` | project_id+id 唯一；scope_key；content_json/hash；parent_revision_id；draft_id；source_json；adopted_at | 不可变采用历史；恢复旧版创建新 row |
| `story_blueprint_drafts` | project_id+id 唯一；scope_key；revision 整数；origin/status/content/hash/base/source/dependency JSON | 手工工作副本和多份 AI 提案 |
| `story_blueprint_operations` | project_id+operation_id PK；input_fingerprint；kind；status；receipt_json | save/reject/adopt/restore 的稳定 replay/核对 |

索引含 project_id+scope_key+updated_at/id。chapter_id 关联同项目章节，经服务端 SQL 校验，不仅凭单列 FK；先子表后 heads 删除。operations 与业务写同事务；GET 不写 pending 行。初始化/旧备份迁移不创建空 adopted revisions，不发新模型请求。

Story Commit 恢复不把这些辅助规划表当正典自动恢复；它可能改 live chapter 字段，蓝图通过 fingerprint 显示 external-change并使旧动作失效。完整项目备份覆盖四表，不能因它们非正典而排除。现有项目删除 owner 计数/清理四表；同名新项目不可读旧数据。章 archive 沿用既有身份，保留蓝图；章删除若有既有路径，清理其 heads/drafts/revisions并处理 sources，不附带删除正文的新功能。

### 1.3 蓝图 HTTP 与服务接口

目标 route prefix 为 `/api/story/blueprints`，每个请求显式 `project_id`。scope_key 经白名单解析，chapter ID 由 scope_key 推导，不接收互相矛盾的独立 chapter 字段。

| 请求 | 输入/结果 |
| --- | --- |
| `GET /current?scope_key=book` 或 chapter:{id} | BlueprintCurrent，无写入 |
| `GET /chapters?limit=20&cursor=...` | 既有稿件顺序的 chapter metadata+蓝图 alignment，≤64 KiB；不带全文；顺序委托 `StoryStateStore.chapter_sequence`，不建第二顺序 owner |
| `GET /drafts?scope_key=...&limit=20&cursor=...` | 草稿/提案摘要，正文经 `/drafts/{id}` 读 |
| `GET /drafts/{id}` | BlueprintDraft，同项目/scope 校验 |
| `POST /drafts` | scope_key, content, base_content_hash, base_adopted_revision_id, base_book_revision_id, operation_id；返回手工 draft |
| `PATCH /drafts/{id}` | content, expected_draft_revision, operation_id；只允许编辑中的 manual draft |
| `POST /drafts/{id}/reject` | expected_draft_revision, operation_id；仅 proposed→rejected |
| `POST /proposals/from-source` | target_ref, source_kind(narrative_run/agent_artifact), source_id, source_hash, operation_id；服务端转换成功且可证明的规划成果为 proposed draft |
| `POST /adopt` | draft_id, expected_draft_revision, expected_current_hash, expected_adopted_revision_id, operation_id；返回 BlueprintAdoptionReceipt |
| `GET /history?scope_key=...&limit=20&cursor=...` | immutable revision 摘要；`GET /history/{id}` 读详情 |
| `POST /restore` | revision_id, expected_current_hash, expected_adopted_revision_id, operation_id；创建新的采用版并返回 receipt |
| `GET /operations/{operation_id}` | absent/applied 与原 fingerprint/receipt；无 mutation、无自动重发 |

首屏省略 cursor；limit 1–50默认20，cursor 绑定 project/scope/list revision/sort anchor；变化返回409 `blueprint_cursor_stale`。draft detail/current/history detail ≤320 KiB，写入 raw request ≤320 KiB（经既有 `story_json_budget.py` route owner：先查 `Content-Length`，无该头时在 `await request.body()` 后复检；320 KiB 检查先于共享 512 KiB 响应兜底，§1.4 的 64 KiB 汇总上限在同 route 内单独执行）。拒绝额外权限/provider/tool 字段，403/404不泄露隐藏目标名称；采用无 author source/hash 证明不能通过。

服务目标导出（未实现）：

```python
class BlueprintService:
    def current(self, scope_key: str) -> dict: ...
    def chapters(self, *, limit: int = 20, cursor: str | None = None) -> dict: ...
    def drafts(self, scope_key: str, *, limit: int = 20, cursor: str | None = None) -> dict: ...
    def draft(self, draft_id: str) -> dict: ...
    def history(self, scope_key: str, *, limit: int = 20,
                cursor: str | None = None) -> dict: ...
    def revision(self, revision_id: str) -> dict: ...
    def save_draft(self, *, scope_key: str, content: dict,
                   base_content_hash: str, base_adopted_revision_id: str | None,
                   base_book_revision_id: str | None, operation_id: str,
                   draft_id: str | None = None,
                   expected_draft_revision: int | None = None) -> dict: ...
    def stage_proposal(self, *, target_snapshot: dict, content: dict,
                       source: dict, operation_id: str) -> dict: ...
    def proposal_from_source(self, *, target_ref: dict, source_kind: str,
                             source_id: str, source_hash: str,
                             operation_id: str) -> dict: ...
    def reject(self, *, draft_id: str, expected_draft_revision: int,
               operation_id: str) -> dict: ...
    def adopt(self, *, draft_id: str, expected_draft_revision: int,
              expected_current_hash: str, expected_adopted_revision_id: str | None,
              operation_id: str) -> dict: ...
    def restore(self, *, revision_id: str, expected_current_hash: str,
                expected_adopted_revision_id: str | None, operation_id: str) -> dict: ...
    def operation(self, operation_id: str) -> dict: ...
```

这是接口签名，不是交付代码。新 repository接受 Store 及其当前事务 connection；不另开独立 sqlite 连接，不用两个连续提交假装采用原子。adopt 使用 immediate transaction：校验 replay → current/draft/源/依赖 CAS → update chapter contract 或 book head → append revision → mark draft adopted → persist receipt → commit。通过故障注入证明中间任意失败全回滚。

### 1.4 成果与作者来源合同

复用旧 I01 的只读 `GET /api/story/chapters/{id}/workflow`。DTO 必含 stable key、kind/title/status、updated_at、freshness、base_revision_id、source_kind/id/hash、selection_source和类型安全 locator；允许 direction/outline/draft/review/revision/recovery 同时出现，latest_attempt 独立返回，不吞旧成功。limit1–50默认20，响应≤64KiB，不抓全文/所有会话后切片。

```ts
type WorkflowLocator =
  | { kind: 'narrative_run'; run_id: string }
  | { kind: 'draft_candidate'; candidate_id: string; run_id: string }
  | { kind: 'agent_artifact'; session_id: string; turn_id: string; artifact_id: string };
type AuthorWorkflowSource =
  | { kind: 'candidate_review'; chapter_id: string; candidate_id: string;
      candidate_hash: string; base_revision_id: string }
  | { kind: 'outline_draft'; chapter_id: string; run_id: string;
      result_hash: string; base_revision_id: string }
  | { kind: 'blueprint_draft'; chapter_id: string; blueprint_revision_id: string;
      blueprint_hash: string; base_revision_id: string;
      book_revision_id: string | null; book_hash: string | null };
type AuthorBlueprintTarget = {
  scope_key: string; current_content_hash: string;
  adopted_revision_id: string | null;
  book_revision_id: string | null; book_hash: string | null;
};
type ChapterWorkflowItem = {
  key: string; kind: 'direction' | 'outline' | 'draft' | 'review' | 'revision' | 'recovery';
  title: string; status: string; updated_at: string;
  freshness: { state: 'fresh' | 'stale' | 'unverifiable'; reason: string };
  base_revision_id: string | null; source_hash: string | null;
  source_kind: 'chapter_body' | 'draft_candidate' | 'outline_result' | 'blueprint_revision' | null;
  source_id: string | null; selection_source: AuthorWorkflowSource | null;
  locator: WorkflowLocator;
};
type ChapterWorkflowPage = {
  project_id: string; chapter_id: string; chapter_revision_id: string;
  chapter_content_hash: string | null; projection_fingerprint: string;
  items: ChapterWorkflowItem[]; latest_attempt: ChapterWorkflowItem | null;
  next_cursor: string | null; has_more: boolean;
};
```

两种字段置现有 message `context.author_workflow_source` / `context.author_blueprint_target`；来源或目标都是服务器返回的引用，前端不自己计算 adopt/result hash。字段 ID≤200，hash严格64位小写hex，引用总UTF-8≤2KiB；缺省兼容旧消息。相同请求 ID 的原始输入指纹一致时回原冻结内容，先 replay 后验证新来源当前性；异参409，不创建新 turn/job。

`validate_author_workflow_source(value)->dict`、`freeze_workflow_source(store,notes_root,ref)->dict`、`assert_workflow_source_current(store,notes_root,snapshot)->None`、`workflow_result_hash(result)->str` 是来源模块唯一接口。蓝图 target 冻结由 BlueprintService读 current 并保存到现有 turn context snapshot。source 冻结字段：schema_version、source_kind/id/hash、project/chapter、base_revision/body_hash、goals/context fingerprints、book dependency、实际 source body/outline/blueprint content；全文仅存私有 run/job/turn JSON，不出汇总 DTO。

`NarrativeStore.create_run(..., workflow_source: Mapping | None = None)` 增关键字参数；明确 source 时取代自动 previous_run 最新选择，冻结内容真正进入 worker prompt。blueprint_draft读取 immutable accepted内容并核对 live current alignment；不能使用编辑中的工作副本。其 book dependency 指生成前当前采用全书版本，章节采用时的旧 book 版本另作历史注记。全书更新不自动改章；dispatch 前变更依赖则阻断，dispatch 后保留历史结果且标 stale。

### 1.5 前端草稿与恢复 owner

`features/blueprint/editorDrafts.ts` 维护 `(projectId,scopeKey,draftId|null)` 的 local buffer、server draft revision/hash、base current hash、generation、dirty、inFlight及pending operation。读取成功只替换 clean buffer；迟到 ack只结算发送 generation，不清掉后来输入。采用只允许服务器已保存且当前本地 clean 的 draft；先保存由作者触发，不自动保存并采用。

扩展现有 `domain/recovery.ts` / `services/recovery.ts` 的版本化记录，引入 kind=document/candidate/blueprint，旧无kind记录归document；保留同一个 IndexedDB owner和30天保留规则，使用显式对象 key，不能冒充文件路径让 autosave写正文。记录只保存作者工作副本、base/hash/generation/scope，绝不写密钥/provider payload。冲突恢复保留本地并比较；不静默写服务端/采用。清理项目时删相应恢复记录。

`state/workspaceLocation.ts` 只存版本化 ID提示：projectId、section(task/blueprint/graph/delivery)、sessionId|null、blueprintScopeKey|null。旧 task位置格式迁移；还原前核实项目与章/会话存在。不得存正文、hash权威证明、provider、自动动作；恢复不启动任务/生成，不因 scope变更把 session改绑。不可访问章以通用文案回全书入口，不暴露跨项目标题。

## 2. 逐任务实施

每个任务的最后一步：更新 DEV实际命令/退出码/未闭合项，检查该任务 diff；仅在执行时有 Git 授权时分范围提交。以下代码片段是要钉住的关键合同/测试，不替代真实 owner、fixture 和既有错误路径。pytest使用项目venv，前端命令 cwd为repo根。

### B00：冻结最新基线与范围

**Files:** 读 AGENTS/RTK/PRODUCT、本设计、三份研究/审查、DEV最新记录；执行时新建 `docs/implementation/blueprint-baseline.md`，记录当次环境/HEAD/WIP/受影响suite失败名称，不复制原始秘密。

**Interfaces:** 提供 B01–B14使用的现有路由/owner/suite基线；不修改生产行为。

- [x] 查 status/HEAD，存在.codegraph先explore章节更新、NarrativeStore、ReviewService、DocumentService、project lifecycle。核实主目录路径/解释器，不对缺依赖自行重装整树。
- [x] 采集聚焦现有suite及typecheck；任何失败列名和原因，不先按历史数归类。

```bash
git status --short
git rev-parse HEAD
.venv/bin/python -m pytest -q tests/test_narrative_director.py tests/test_draft_apply_race.py tests/test_chapter_sequence.py
npm --prefix frontend test -- src/features/agent/DraftCandidateReview.test.tsx src/features/agent/ChapterTaskPanel.test.tsx src/shell/useAutosave.test.tsx src/shell/ProjectShell.test.tsx
npm --prefix frontend run typecheck
```

- [x] 在 baseline 登记旧融合/前端计划均未实现、新增文件不是已有 API；逐条记录全部未提交路径（含 `PRODUCT.md`、`docs/DEVELOPMENT.md` 与两份旧计划），不只记 `AGENTS.md`/`RTK.md`；最新WIP/无关失败不抹除。不运行变异 battery 或真实Provider。

### B01：先保护人工合并稿、正文采用与章节读取

**Files:** 新增 `frontend/src/state/candidateReviewDrafts.ts`/`.test.ts`、`chapterReadVersions.ts`/`.test.ts`；修改 `features/agent/DraftCandidateReview.tsx`/`.test.tsx`、`ChapterReviewReport.tsx`/`.test.tsx`、`ChapterTaskPanel.tsx`/`.test.tsx`、`shell/useAutosave.ts`/`.test.tsx`；扩展既有recovery owner及测试。

**Interfaces:** `candidateRefreshDecision(local: {dirty: boolean; baseCandidateHash: string}, remote: {content_hash: string}): 'replace-clean'|'retain-local'|'compare-remote'`；owner read/edit/receive/discard以 project/chapter/candidate身份工作；`chapterReadVersions.invalidate({projectId,chapterId})` 是失效epoch，不是第二revision。

- [x] RED：人工输入→刷新/关闭重开/切任务再回来保留text、段落选择和undo；同hash保留local，不同hash比较；save后继续输入的迟到ack不清dirty。

```ts
expect(candidateRefreshDecision(
  { dirty: true, baseCandidateHash: 'a'.repeat(64) },
  { content_hash: 'a'.repeat(64) },
)).toBe('retain-local');
expect(candidateRefreshDecision(
  { dirty: true, baseCandidateHash: 'a'.repeat(64) },
  { content_hash: 'b'.repeat(64) },
)).toBe('compare-remote');
```

- [x] Run RED：`npm --prefix frontend test -- src/state/candidateReviewDrafts.test.ts src/features/agent/DraftCandidateReview.test.tsx src/features/agent/ChapterReviewReport.test.tsx src/features/agent/ChapterTaskPanel.test.tsx src/shell/useAutosave.test.tsx`。
- [x] 最小实现：人工稿移出组件局部state；读取仅更新server信息；recovery含候选身份。采用前通过documents owner检查目标dirty/in-flight/unknown/syncHold，阻断时apply HTTP零次；目标未打开也读版本核对，不跳安全门。候选本地dirty需作者先保存副本。
- [x] 成功且回执已证明的保存/目标更新/采用只invalidate对应章；空章写后面板重读正文与revision。选B章但任务A时显示两个身份，不能把A preview标为B有效。
- [x] GREEN同命令；加入`src/domain/recovery.test.ts src/shell/useDraftRecovery.test.tsx src/state/chapterReadVersions.test.ts`。验收真实文字/undo/身份，不能只断言提示出现。

### B02：同步暂停有可证明的恢复路径

**Files:** 修改 `frontend/src/shell/useAutosave.ts`/`.test.tsx`、`state/documents.ts`/`.test.ts`、`services/documents.ts`/`.test.ts`、`features/story/StorySyncNotice.tsx`/`.test.tsx`；复用domain/storySyncReceipt。扩展 `SyncHold`（现仅 `{promotionId, codes}`）时必须同步改既有精确断言 `state/documents.test.ts` 与 `shell/useAutosave.test.tsx` 里的 `toEqual`，这些是本次受控改动，不是无关失败。

**Interfaces:** `resolveDocumentSyncHold(documentId)`只委托唯一executor；返回resolved/held/conflict。SyncHold保存原operation/project/document/sentGeneration；旧无operation的hold保留并进入比较。

- [x] RED：operation=applied但没有有效回执时hold/base/dirty不动、零写请求；合法回执promotion一次；重复回执不重复提升；错project/document/generation、pending/unknown/legacy/unavailable均held。

```ts
await resolveDocumentSyncHold(documentId);
expect(writeRequests).toHaveLength(0);
expect(useDocumentsStore.getState().syncHolds[documentId]).toBeDefined();
```

- [x] Run RED/GREEN：`npm --prefix frontend test -- src/shell/useAutosave.test.tsx src/state/documents.test.ts src/services/documents.test.ts src/features/story/StorySyncNotice.test.tsx`。
- [x] 实现receipt-first：applied→fetchStoryReceipt→normalize/identity/promotion→同一次owner结算base/buffer/dedup/hold→恢复排队；只拿服务端fingerprint不足以解除。无法证明提供比较；作者处理冲突后才建立新base。查询不重发写入。
- [x] 验收IME composition、selection/scroll/undo、marker dedup与重启恢复；真实浏览器编辑用例通过，marker/receipt 回归在重开 DocumentService 后验证幂等恢复（DEV-20261004-082）。

### B03：蓝图规则、schema与只读投影

**Files:** 新增 `backend/story_blueprint_rules.py`、`story_blueprint_schema.py`、`story_blueprint_repository.py`、`story_blueprint_service.py`及 `tests/test_story_blueprint_rules.py`、`test_story_blueprint_schema.py`、`test_story_blueprint_repository.py`、`test_story_blueprint_service.py`；修改story_schema初始化，story_state仅委托。

**Interfaces:** §1.1/1.2；`blueprint_content_hash(content: Mapping)->str`；BlueprintService.current/chapters/drafts/draft/history读取接口。内容白名单、旧contract映射与virtual book齐备。

- [x] RED：空项目current(book)两次读返回empty/null adopted，数据库/文件bytes不变；已有章目标/人物直接可读；未采用旧章不显示adopted；其他项目不可读；字段/预算/refs校验拒绝。

```python
def test_book_read_is_virtual_and_never_mutates(blueprint_service, db_snapshot):
    before = db_snapshot()
    first = blueprint_service.current("book")
    assert first["alignment"] == "empty"
    assert first["adopted_revision_id"] is None
    assert blueprint_service.current("book") == first
    assert db_snapshot() == before
```

- [x] Run RED：`.venv/bin/python -m pytest -q tests/test_story_blueprint_rules.py tests/test_story_blueprint_schema.py tests/test_story_blueprint_repository.py tests/test_story_blueprint_service.py`。
- [x] 实现四表/索引、旧库幂等schema；scope验证先于查询，SQL先project/scope再LIMIT。book读投影不persist；chapter读live字段/contract，检测ledger hash不匹配。chapter list按现有note_path自然序并委托 `chapter_sequence`，不按updated_at、不建新序号owner；游标是新实现，不复用 `backend/pagination.py` 的 offset 语义，须绑定 project/scope/list revision/sort anchor 并在变化时回 409。
- [x] 编写hash中文/键顺序/非BMP/超预算用例；新schema补既有结构守卫真实表，不重写无关金样本。
- [x] GREEN同命令，加`tests/test_story_state.py tests/test_chapter_sequence.py`。验收migration跑两次不增记录，旧章bytes/ID不变。

### B04：保存副本、采用版本、幂等与 HTTP

**Files:** 扩展B03 owner；新增 `backend/http/routers/blueprints.py`、`tests/test_story_blueprint_api.py`、`test_story_blueprint_adoption.py`、`test_story_blueprint_operations.py`；复用 `backend/http/story_json_budget.py` 的 route 预算 owner；修改main仅include router、story_chapter_repository必要事务委托，不写第二更新SQL路径。

**Interfaces:** §1.3全部route/service写方法；operation replay共享输入指纹；receipt字段稳定。直接作者采用端点不暴露给Agent工具。

- [x] RED：手工save不改current/正文；adopt更新contract.goals与规划但正文bytes/revision/status/正典不变；并发采用只一个成功；同operation原receipt、异参冲突；updated_at相同但goals变化仍拒绝。

```python
def test_adoption_is_metadata_only(env, saved_draft, adopt_args):
    before_body = env.chapter_path.read_bytes()
    before_chapter = env.store.get_chapter(env.chapter_id)
    receipt = env.blueprints.adopt(**adopt_args)
    after = env.store.get_chapter(env.chapter_id)
    assert after["contract"]["goals"] == saved_draft["content"]["goals"]
    assert after["current_revision_id"] == before_chapter["current_revision_id"]
    assert after["status"] == before_chapter["status"]
    assert env.chapter_path.read_bytes() == before_body
    assert env.blueprints.adopt(**adopt_args) == receipt
```

- [x] Run RED/GREEN：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_blueprint_api.py tests/test_story_blueprint_adoption.py tests/test_story_blueprint_operations.py tests/test_http_chapters_router.py tests/test_backend_bootstrap.py`。
- [x] 实现同一transaction内current/draft/source CAS、metadata更新、immutable version、heads、draft结算、operation receipt；故障注入到每个阶段证明回滚。draft content编辑用expected revision。restore旧版新增采用row；拒绝不能变current；book采用不创建章/改章目标。
- [x] HTTP request预算经 `story_json_budget.py` route owner 检查：有 `Content-Length` 时解析前拒绝，无该头时在 `await request.body()` 后复检，320 KiB 先于共享 512 KiB 兜底；64 KiB 汇总单独校验。详情白名单；absent/applied核对和损坏2xx/5xx/408语义明确。旧chapter PATCH后current显示external-change且旧draft不能直接adopt。
- [x] 验收legacy字段保留与无目标作者手写；不为了产生新revision重写同样的正文。

### B05：新规划数据的备份、项目删除与历史恢复

**Files:** 修改 `backend/story_backup.py`、`story_project_repository.py`、`project_service.py`必要owner、`story_commit_protocol.py`必要恢复失效委托；新增 `tests/test_story_blueprint_lifecycle.py`；扩展test_review_backup/test_story_navigation/test_project_deletion_gates/test_story_snapshot_extensions。

**Interfaces:** 四表进入counted_table_names；备份读写与delete使用现有项目owner；Story Commit restore后规划projection重新验证live字段，不自动恢复blueprint辅助数据。

- [x] RED：有manual/AI/rejected/adopted/operation数据的项目backup→恢复完全相同；缺一表/关联错误拒绝不发布半成品；旧无blueprint表备份仍恢复；delete后新同名项目零旧数据。

```python
assert restored_blueprints == original_blueprints
assert set(blueprint_table_names) <= set(backup_manifest["counted_tables"])
assert other_project_blueprints == before_other_project_blueprints
```

- [x] Run RED/GREEN：`.venv/bin/python -m pytest -q tests/test_story_blueprint_lifecycle.py tests/test_review_backup.py tests/test_story_navigation.py tests/test_project_deletion_gates.py tests/test_story_snapshot_extensions.py`；其中TestClient用vaultguard。
- [x] 实现scope清理/计数、旧manifest兼容和dangling source检测；数据是真实作者状态，不列为cache exclusion。Story Commit恢复目标后旧采用hash mismatch标external-change、运行来源stale，AI提案/手工副本不丢。
- [x] 验收备份不存provider secrets、工具payload不出DTO、项目恢复不自动发送模型。B05通过后才能接B06/B07用户写入口。

### B06：蓝图导航、启动重试、设置保留与位置恢复

**Files:** 修改 `frontend/src/domain/workspace.ts`、`components/ui/SidebarNav.tsx`/`.test.tsx`、`shell/ProjectShell.tsx`/`.test.tsx`、`shell/AgentWorkspace.tsx`/`.test.tsx`、`App.tsx`/`.test.tsx`、`features/settings/SettingsPage.tsx`/`.test.tsx`；新增state/workspaceLocation.ts/.test.ts；新增features/blueprint/BlueprintWorkspace.tsx/.test.tsx与services.ts/types.ts/state.ts及对应测试。

**Interfaces:** WorkspaceSection增blueprint；BlueprintWorkspace(projectId,onOpenDocument,onPrepareAgentRequest,onOpenDelivery)；state持有scope/load/cursor/generation不存第二正文库；位置hint按§1.5。服务严格验证§1.1/1.3DTO。

- [x] RED：蓝图在交付上方、折叠也可进入；从设置/放大文稿/窄屏进入真实显示blueprint；切项目请求带正确project_id，迟到旧页不替换；空/failed/loading分开；bootstrap/task-list失败可实际retry。

```ts
expect(navLabels.indexOf('蓝图')).toBeLessThan(navLabels.indexOf('交付'));
await user.click(screen.getByRole('button', { name: '蓝图' }));
expect(await screen.findByRole('heading', { name: '全书蓝图' })).toBeVisible();
```

- [x] Run RED/GREEN：`npm --prefix frontend test -- src/App.test.tsx src/components/ui/SidebarNav.test.tsx src/shell/ProjectShell.test.tsx src/shell/AgentWorkspace.test.tsx src/features/settings/SettingsPage.test.tsx src/state/workspaceLocation.test.ts src/features/blueprint/BlueprintWorkspace.test.tsx src/features/blueprint/services.test.ts`。
- [x] 实现workspace switch关闭settings展示但保留同项目实例/表单，用hidden/inert与visible prop挡焦点和快捷键；切项目有dirty设置时明确留在/丢弃后切换。retry generation/abort去旧响应，真失败不当空目录。
- [x] 恢复hint验证project/scope/session后激活，另点入口取消迟到restore，不自动创建任务/SSE；现有stream owner仍只一个。首次新增蓝图不改默认startup task，恢复有效蓝图hint时回原scope。
- [x] 无后端对应接口时不能用mock按钮宣称生产蓝图已接线；B03–B05为前置。

### B07：全书/章编辑器、创建章节、提案比较与采用历史

**Files:** 新增features/blueprint/BlueprintDirectory.tsx、BlueprintEditor.tsx、BookBlueprintFields.tsx、ChapterBlueprintFields.tsx、BlueprintProposalReview.tsx、BlueprintHistory.tsx、editorDrafts.ts、chapterPreparation.ts及各自测试；扩展BlueprintWorkspace/state/services；修改domain/recovery.ts、services/recovery.ts、shell/useDraftRecovery与测试。

**Interfaces:** editorDrafts read/edit/receive/ack(identity,sentGeneration,receipt)/discard；createStoryChapter经现有chapter create API+operation_id；服务端scope/current/hash只从真实DTO取。相同章目标与资料引用表单消费§1.1，不在Agent重复建表单owner。

- [x] RED：无模型全书固定存在；旧章可编辑；新建章一次得到真实chapter_id并打开其蓝图；保存后current未变，采用后才变；章节目标进入既有contract；历史restore新增版本。
- [x] RED：刷新/关闭/切章/切项目/整页reload保留人工稿，late save不盖新输入；AI提案打开不改buffer；copy-to-edit明确创建manual副本；dirty未保存不能采用；unknown核对不重发；网络/冲突保留文字；recovery旧记录迁移。

```ts
const sentGeneration = drafts.read(identity).generation;
drafts.edit(identity, changedAfterSend);
drafts.ack(identity, sentGeneration, receipt);
expect(drafts.read(identity).content).toEqual(changedAfterSend);
expect(drafts.read(identity).dirty).toBe(true);
```

- [x] Run RED/GREEN：`npm --prefix frontend test -- src/features/blueprint src/domain/recovery.test.ts src/shell/useDraftRecovery.test.tsx`。
- [x] 实现采用基线只读+工作副本表单；保存/采用/拒绝分按钮、失败可重试而unknown只核对。同内容保存仍不同于采用。多AI提案行显示来源、版本、freshness，整份采用或手工编辑后采用。全书核心资料/故事线跳到现有管理面，引用删除显示缺失不按名称替换。
- [x] 基础规划变化时保留旧稿，提供「比较当前版本」和作者明确触发的「基于当前版本另存副本」：POST /drafts 新建manual draft并使用新base/current refs，复制作者选定的文字；不原地改旧提案source/base并称fresh，不在刷新时自动rebase。
- [x] 创建章节复用ChapterDocumentAdapter/DocumentService，用户提供title+安全Markdown路径，默认空章planned；作者创建可留空目标，创建不生成/绑定旧会话。operation未知先查原DocumentService receipt，不再POST新章。路径碰撞提供显式换路径，不覆盖普通文稿；升格文稿沿既有promote入口，不能复制成第二章体。
- [x] 目录用既有稿件顺序，不把本次目录序号持久为新稿件次序。键盘/窄屏表单按现有token/控件；不新增第二CodeMirror正文编辑器。

### B08：蓝图内跨任务成果、失败与恢复入口

**Files:** 新增backend/story_chapter_workflow.py、tests/test_story_chapter_workflow.py/test_story_chapter_workflow_api.py；修改http/routers/chapters.py和agent_store有界只读查询；新增features/blueprint/workflowService.ts、ChapterWorkflowPanel.tsx及测试；复用Artifacts/ChapterReviewReport/DraftCandidateReview打开回调。

**Interfaces:** §1.4 DTO；`fetchChapterWorkflow(projectId,chapterId,{limit,cursor,signal})`返回ok/not-found/unauthorized/stale/failed。首次selection_source可null，B10补来源；null不得假装可起草/送审。

- [x] RED：同章两个会话的方向/提纲/候选/审稿/恢复都可见；最新失败独立显示不盖旧成功；52项分页无重无全文；未知归属不按标题归并；读取database/Markdown无mutation；不同locator调用不同真实owner。

```python
assert page["latest_attempt"]["status"] == "failed"
assert any(item["status"] == "succeeded" for item in page["items"])
assert len(page["items"]) <= 20
assert len(json.dumps(page, ensure_ascii=False).encode("utf-8")) <= 64 * 1024
```

- [x] Run backend RED/GREEN：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_chapter_workflow.py tests/test_story_chapter_workflow_api.py`；frontend：`npm --prefix frontend test -- src/features/blueprint/workflowService.test.ts src/features/blueprint/ChapterWorkflowPanel.test.tsx src/features/agent/Artifacts.test.tsx`。
- [x] SQL先project/chapter/visibility再LIMIT，不扫描所有会话抓body。get_run用sync_job=False等真正只读路径；cursor绑定读取fingerprint，409显式刷新不拼旧页。label写已加载N项，不做假全历史计数/完成百分比。
- [x] 将审阅可读主体从Timeline <li> 外壳中抽为共享body（留原入口wrapper），蓝图和旧对话用同一owner/state/CAS，不复制算法。跨任务定位保留identity，unknown只核对，恢复残片不当成功候选。
- [x] 全书目录概览只批量读章metadata与有界摘要，不逐章遍历历史形成N+1全量扫描。

### B09：Agent 生成蓝图提案并回到蓝图

**Files:** 新增backend/agent_tool_blueprints.py、tests/test_agent_blueprint_tools.py；修改agent_tool_schemas/agent_tool_registry/agent_tools接线、agent_service目标快照及其测试；扩展blueprint_service.stage_proposal与BlueprintProposalReview；新增features/blueprint/BlueprintAgentActions.tsx/.test.tsx。

**Interfaces:** `read_blueprint` 只读当前scope；`stage_blueprint_proposal` args含content与冻结target指纹，无adopt/current pointer参数。AgentToolContext提供服务器解析的author_blueprint_target和tool_call_id；服务端source={kind:agent_tool_call,id,hash,session_id}由实际工具上下文产生。同toolcall幂等只暂存一个proposed draft。

- [x] RED：全书/本章动作只预填可编辑请求，不自动send；已有Composer输入保留；生成模型stage tool在成功执行后新增proposal但current/Markdown/正典零变化；三种授权模式均不能自动采用；目标跨章/跨项目/过期与伪造source拒绝。

```python
before = blueprints.current(scope_key)
result = await registry.execute("stage_blueprint_proposal", args, context)
assert result["proposal"]["status"] == "proposed"
assert blueprints.current(scope_key) == before
assert "adopt_blueprint" not in model_visible_tool_names
```

- [x] Run RED/GREEN：`.venv/bin/python -m pytest -q tests/test_agent_blueprint_tools.py tests/test_agent_tool_registry.py tests/test_agent_tool_scope.py tests/test_tool_scope_inventory.py tests/test_story_blueprint_adoption.py`；`npm --prefix frontend test -- src/features/blueprint/BlueprintAgentActions.test.tsx src/features/blueprint/BlueprintProposalReview.test.tsx src/features/agent/Composer.test.tsx`。
- [x] 实现自然语言+target ref→现有AgentService→唯一loop→注册stage adapter→服务端暂存proposal；目标来源/refs在stage复核。工具写的是辅助提案，仍走gateway权限与journal；目录/预算/scope inventory更新真实工具数，不改旧工具权限。
- [x] 全书可用项目级无章会话，本章需同章绑定；不把全书请求强绑任意章。普通assistant文字不自动解析采用；作者可手工复制。`proposal_from_source`先冻结target_ref再按server source读取：成功direction映射本章direction，成功outline映射outline beats，其他当前字段保留；只接受现有run输出协议明确的字段，无法无损转换时拒绝并给手工复制入口。结构化Artifact须有同project/scope的source_manifest与合格BlueprintContent，才能转换完整提案；无关系/只有普通正文不可转换。转换仍只proposed，作者采用或另存手工副本。
- [x] stage参数或输出不合格、timeout、取消、provider unavailable不创建完整可采用提案；已真实暂存但回执丢失按原operation核对。已保存proposal与run失败/恢复可并存，各保留真实状态。

### B10：采用蓝图/指定提纲的真实来源冻结与起草

**Files:** 新增backend/story_workflow_sources.py、tests/test_story_workflow_sources.py/test_outline_source_binding.py/test_blueprint_source_binding.py；修改agent_service、agent_tool_schemas、agent_tool_narrative_workflows、story_narrative、story_job_worker；新增features/blueprint/WorkflowSourceSelection.tsx/.test.tsx，接BlueprintAgentActions/Composer及services/agent.ts。

**Interfaces:** §1.4；create_run新增workflow_source；blueprint/outline source_body来自服务器；work item.selection_source由服务器返回；普通旧调用不改。

- [x] RED：O1先成功、O2后来成功，选择O1后实际worker prompt仍逐字O1；选择采用蓝图V1，V2工作副本存在时prompt只用V1；V2被采用/目标或refs变更/书蓝图变更后旧source拒绝不fallback。选副本没有采用ID时不能用按采用蓝图起草。

```python
assert draft_run["input"]["previous_run_id"] == outline_o1["id"]
assert captured_prompt["previous_step"]["result"] == outline_o1["result"]
assert frozen_blueprint["content_hash"] == adopted_v1["content_hash"]
assert "尚未采用的工作副本内容" not in actual_provider_input
```

- [x] Run RED/GREEN：`.venv/bin/python -m pytest -q tests/test_story_workflow_sources.py tests/test_outline_source_binding.py tests/test_blueprint_source_binding.py tests/test_narrative_director.py`；`npm --prefix frontend test -- src/features/blueprint/WorkflowSourceSelection.test.tsx src/features/blueprint/BlueprintAgentActions.test.tsx src/features/agent/Composer.test.tsx src/services/agent.test.ts`。
- [x] 新request校验白名单/项目/session绑定→source访问/status/hash→goals/current/dependency→持久freeze→排队；已有相同request先原始指纹replay，不用变化后的source制造新run。create_run的idempotency_key不同input fingerprint拒绝，不能只找到旧row就返回。
- [x] 实际prompt加入明确plan来源及顺序/优先级：author instruction、本章采用约束、全书计划参考、已保存事实/材料各分层；全书计划不升格事实，冲突显示并要求作者处理，不自动改canon。必须来源超预算报错不静默截断/换源。
- [x] dispatch前复核source；dispatch后变化结果保留但stale；刷新/重启保留同冻结输入。frontend选源只预填，409保留请求文本并重新选择；任务章与浏览章不一致先明确新建/选择正确会话。

### B11：审阅指定候选，正文保持原样

**Files:** 修改story_workflow_sources/story_narrative/story_review/story_job_worker/main现有narrative routes；新增tests/test_candidate_goal_review.py；修改ChapterReviewReport/共享报告主体与证据导航、BlueprintAgentActions/WorkflowSourceSelection及测试。

**Interfaces:** review_source_snapshot分source_kind/source_id/source_hash/base_body_hash；旧无字段run仍是chapter_body。ReviewService.freeze_review_source(ref)/current_review_source(snapshot)调用source owner；latest-review与workflow公开同一来源描述。

- [x] RED：已保存正文为A、候选为C，送审prompt与引文offset针对C，章文件bytes/revision/Story Commit数量不变；dirty候选需先保存工作副本，审真实server hash；候选/目标/基础正文/权限排队变化在provider前阻断。

```python
assert chapter_path.read_bytes() == original_bytes
assert captured_review_prompt["source_body"] == candidate_c["content"]
assert report["source_id"] == candidate_c["id"]
assert report["source_hash"] == candidate_c["content_hash"]
```

- [x] Run RED/GREEN：`.venv/bin/python -m pytest -q tests/test_candidate_goal_review.py tests/test_narrative_director.py tests/test_review_api.py`（TestClient加vaultguard）；`npm --prefix frontend test -- src/features/agent/ChapterReviewReport.test.tsx src/features/blueprint/WorkflowSourceSelection.test.tsx src/features/blueprint/BlueprintAgentActions.test.tsx`。
- [x] 扩展既有审稿来源而非临时覆盖Markdown再回滚；source_hash与base_body_hash不强行相等。验证review结果时用候选source_body和校验副本，不改原chapter_goal_snapshot；完整input/output≤512KiB，非BMP quote/offset沿既有字符语义。
- [x] evidence打开候选owner定位，不能打开当前Markdown。旧正文报告照常可用；source缺元数据的旧记录显式归chapter_body。dispatch后变化保留历史报告且stale不能确认修稿，旧report不冒称新候选已审。

### B12：报告驱动新修稿候选与一致采用

**Files:** 修改story_narrative确认/当前性/候选关系、story_job_worker、main现有revise route；新增tests/test_candidate_review_revision.py；修改DraftCandidateReview/ChapterReviewReport/Artifacts共享打开接线及测试，BlueprintWorkspace成果关联。

**Interfaces:** 沿用report_fingerprint、selections、author_instruction、idempotency_key；报告服务器source决定修稿正文。新candidate.source_review含source_kind/id/hash/base_body_hash与原report/run关联；旧candidate不被原地改写。

- [x] RED：C1审稿→作者只选问题P→修改prompt用C1而非保存正文A→新C2；旧C1/原报告逐字不动；同request重启replay仅一个revision；不同选项指纹冲突；过期来源不能确认；本地正文dirty阻止apply。

```python
assert revised_candidate["id"] != original_candidate["id"]
assert captured_revision_prompt["source_body"] == original_candidate["content"]
assert [item["id"] for item in captured_revision_prompt["selections"]] == [selected_problem_id]
assert original_candidate_after["content"] == original_candidate["content"]
```

- [x] Run RED/GREEN：`.venv/bin/python -m pytest -q tests/test_candidate_review_revision.py tests/test_draft_apply_race.py tests/test_narrative_director.py tests/test_review_backup.py`；`npm --prefix frontend test -- src/features/agent/DraftCandidateReview.test.tsx src/features/agent/ChapterReviewReport.test.tsx src/features/agent/Artifacts.test.tsx src/features/blueprint/ChapterWorkflowPanel.test.tsx`。
- [x] 复用durable job、稳定报告指纹和逐项备注≤20,000/选项≤32；冻结body+来源+目标+context+作者选项进入实际prompt/请求指纹。failed/canceled/unknown/stale保留原候选/报告，不接着采用。
- [x] 对普通Agent正文Artifact只有服务端可证明candidate关联时开放同一段落合并；无关联保留原type/lineDiff路径，主界面说明应用范围。UI不cast artifact_id成candidate_id；不另写diff算法或授权通道。
- [x] 采用existing apply_draft expected revision/hash + gateway；B01守dirty/unknown/syncHold，本地dirty时零apply请求。成功回执invalidate章/body来源/成果，不自动把章标完成/生成下一章。

### B13：Agent 收简、文稿入口与交付往返

**Files:** 修改 `frontend/src/features/agent/ChapterTaskPanel.tsx`、`Composer.tsx`、`Timeline.tsx`、`frontend/src/shell/AgentWorkspace.tsx`、`frontend/src/features/delivery/DeliveryPanel.tsx`、`frontend/src/shell/DocumentDock.tsx` 及既有同名测试；新增 `frontend/src/shell/DocumentDock.test.tsx`（当前无此文件）。BlueprintWorkspace/BlueprintAgentActions/ProjectShell接导航。PRODUCT补未来方向已实现时的真实状态，旧spec只加新设计指向。

**Interfaces:** 蓝图导航请求 `{projectId,scopeKey}`；成果定位用WorkflowLocator；当前文稿由documents owner通过chapter stable mapping找scope，不用文件名/标题猜章。交付问题按既有真实chapter/document locator回跳。

- [x] RED：Agent能打开同章蓝图，只显示绑定scope/来源摘要/运行与审批；章准备完整表单只在蓝图；旧会话报告/候选可读可打开；已输入Composer文字在来回导航后不丢；任务后台运行/审批/unknown保留。

```ts
expect(screen.queryByRole('form', { name: '编辑章节蓝图' })).not.toBeInTheDocument();
await user.click(screen.getByRole('button', { name: '打开本章蓝图' }));
expect(await screen.findByRole('form', { name: '编辑章节蓝图' })).toBeVisible();
```

- [x] Run RED/GREEN：`npm --prefix frontend test -- src/features/agent/ChapterTaskPanel.test.tsx src/features/agent/Composer.test.tsx src/features/agent/Timeline.test.tsx src/features/delivery src/features/blueprint src/shell/ProjectShell.test.tsx src/shell/DocumentDock.test.tsx`。
- [x] B07–B12已接线才收简；原本章面板保留轻量scope状态与跳转，不并列一套表单/成果目录。审批/提问仍由Agent做，蓝图不变成第二运行监控台。
- [x] 文稿提供打开本章蓝图/讨论本章/审阅已保存正文的就近动作，预填后作者发送；未保存内容提示所审保存版本。全书蓝图进入交付不生成文件；preflight反向定位问题章蓝图/文稿。
- [x] 交付不新增「必须填蓝图/必须AI审稿/必须采用候选」的阻断规则；章节顺序/交付manifest/正文版本合同保持，旧无蓝图项目仍可交付。

### B14：完整浏览器、生命周期、失败集合与执行交接

**Files:** 新增frontend/browser-tests/blueprint-workflow.spec.ts、blueprint-recovery.spec.ts、blueprint-provider-recovery.spec.ts；扩展现有chapter-task-panel/chapter-review-revision/novel-workflow与备份回归；实际事实写DEV，验收材料写docs/implementation/blueprint-acceptance.md（仅完成时创建）。

**Interfaces:** 消费全部生产API/worker/DTO；Playwright自建临时vault与既有测试provider，不mock掉整条来源协议。

- [x] 浏览器逐场景RED/GREEN：无模型→固定全书→手工采用→建章→本章目标/正文保存；AI全书/本章提案→比较→手工修改→保存→采用，过程不自动写正文或正典。（DEV-20261004-082：蓝图专项门通过。）
- [x] 验证完整链：V1采用→按V1/O1起草→跨会话找候选→人工工作副本保存→审该hash→引文定位候选→作者选问题→新修稿候选→段落合并→采用正文→交付预检→返回问题章。真实捕获测试provider输入证明来源，不只断言按钮/ID。（DEV-20261004-082：测试 Provider 请求捕获了 `workflow_source`、`plan_layers` 和审稿候选 hash/body。）
- [x] 验证刷新/关闭/切项目/切章/迟到ack/IME/冲突均不丢作者字；unknown不盲重试且operation核对只有读；旧API目标更新、book改版、资料删除、任务取消/provider timeout/invalid output各有显式结果与恢复入口。缺失资料只允许从本地待编辑副本移除；保存后仍须作者明确采用。（DEV-20261005-002：六份 B14 spec 21/21，覆盖以上恢复闭环。）
- [x] 1280×720、768px、390px，浅深色、键盘完整走目录/表单/采用/引用/回退，焦点与inert正确，无横向溢出/遮挡；截图来自真实浏览器并标测试条件。（DEV-20261004-082：Playwright Chromium 深色键盘路线三断点截图/几何检查，浅色全书三断点截图。）

```bash
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
STORYIDE_PYTHON="$PWD/.venv/bin/python" npm --prefix frontend run test:browser -- blueprint-workflow.spec.ts blueprint-recovery.spec.ts blueprint-provider-recovery.spec.ts chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
npm --prefix frontend run test:browser
docker compose config --quiet
.venv/bin/python scripts/docs_anchor_check.py
git diff --check
```

- [x] Windows等环境先用实际venv解释器；命令不可用记录精确error，继续最强static/focused验证，不把环境错算行为GREEN。安装布局schema/tool变化需运行既有 `scripts/p10_install_start_proof.py` 项目venv门，禁止安装新Provider或Tauri。
- [x] 全量失败与B00基线按名称/原因比较；本范围失败不关闭任务，无关失败记名但不删/skip来换绿。stub结果不证明真实模型语义质量；真实canary维持未授权未运行。
- [x] 核对新schema四表、backup/delete、Story Commit恢复、重启与旧项目兼容；任务数/路由/打包守卫更新真实变化，不把fixed count简单放宽成恒真。
- [x] 交接列B00–B14结果、RED/GREEN退出码、生产接口与类型、截图、来源prompt证据、失败名集合、未闭合项、WIP/提交状态。全部退出判据满足才勾完成；保留旧F/I映射供追溯。

## 3. 完成判据与范围控制

- [x] 左栏交付上方蓝图、项目隔离、全书固定空态、真实章目录与新建章入口可用，恢复位置经过验证。
- [x] 手工编辑/保存副本/AI提案/作者采用明确分开；采用历史不可变，旧API变化可检测，整份/手工调整选择可操作。
- [x] 四表schema、CAS/幂等、unknown核对、旧库/备份/删除/恢复均有证据；正文和资料单一owner不变。
- [x] 本地作者稿在刷新/导航/迟到保存/recovery/sync promotion中保留；正文采用不会盖dirty稿。
- [x] 成果可同章跨会话有界找到，最新失败/旧成功/恢复片段并存；source/current/freshness如实呈现。
- [x] 采用蓝图、指定O1提纲、指定C候选进入真实冻结prompt；变化阻断/标过期，无latest fallback。
- [x] 候选先审不临时写正文，修稿新建候选且保留原来源，段落合并/人工采用复用既有能力。
- [x] Agent收简仍有授权/提问/运行/恢复；蓝图/文稿/交付来回定位正确；无蓝图、无模型项目仍能写作与交付。
- [x] 专项browser门与受影响回归通过，全量失败边界如实交接；没有把桩证据当真实Provider创作质量。（DEV-20261005-002：B14 browser 21/21、全量 browser 136/136；蓝图聚焦后端 32/32 + Agent 工具/扩展/journal 36/36。其余全量失败、索引未暂存与环境限制见交接和验收记录。）

本轮不纳入：卷册结构、稿件拖拽重排、批量章生成、多Agent固定流水线、自动定稿/下一章、自动提炼事实/人物状态、阶段SkillRuntime方法绑定、独立蓝图Markdown双向同步和新交付格式。这些不是B14验收条件，不能收尾时顺手加入。

## 4. 给执行者的提示词

> 请按本方案B00–B14顺序实施，先重新核实AGENTS/RTK/PRODUCT/最新DEV与WIP。旧AI-Novel-Writer融合I01–I06和前端F01–F09已经被本方案吸收，不能另行执行。先修人工稿/同步恢复，再交付无模型手工蓝图，四表生命周期通过后接写入口；随后接成果、AI提案、明确来源与候选审稿修稿，最后收简Agent。每任务RED/GREEN，不重建M03–M06、不复制参考运行时、不按最新run替作者选源、不自动采用蓝图/正文/正典。预算/分页/hash 必须复用既有 `story_json_budget.py`、`chapter_sequence` 与单一 canonical helper。实际结果只写开发档案，按实际通过判据勾选，保留其他WIP；未授权不调用真实Provider、不写live vault、不推送。
