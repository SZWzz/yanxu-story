# StoryIDE Agent 核心能力接入执行计划

日期：2026-09-15  
状态：已完成（确定性能力门禁通过；旧卡组路径已降级为兼容接口）
范围：当前 `backend.main:app`、`backend/agent_tools.py`、`backend/agent_service.py`、当前 `/` Agent 面板及相关测试。

## 目标

把当前 Agent 从“项目知识读取 + 通用文件工具 + 泛化 proposal”扩展为可发现、可恢复的 StoryIDE 核心能力目录。模型应能读取项目真实状态、运行确定性的分析/预览、创建叙事工作流产物，并为正典变化生成带类型和来源的候选/提案。工具授权在 Agent 对话内完成，候选应用和 Story Commit 仍是作者控制面。

本轮不把所有 HTTP 路由机械复制成 Agent tool。密钥/模型设置、项目创建删除、备份恢复、Story Commit restore、job claim/heartbeat/finish、proposal apply/reject 等作者/系统控制面继续保持作者专用；不能由模型绕过现有审批和提交闸门。

## 当前缺口矩阵

| 能力组 | 当前状态 | 本轮目标 |
| --- | --- | --- |
| 项目上下文、章节、实体/关系/事实/故事线读取 | 已接入 | 补齐单项详情与有界字段 |
| RAG 搜索、Context Preview、语义引用/分析 | 未接入 | 只读工具，返回 provenance/fingerprint |
| 审计、findings、delivery preflight | 仅 HTTP | 只读检查/预览工具；持久化审计需审批 |
| 历史卡组与卡片工作流 | 仅兼容 HTTP/内部 API | 保留历史数据和旧调用；不进入当前模型工具集 |
| narrative/setting run | 仅 HTTP | 只允许 Agent 创建有界 durable run；不在模型循环内嵌套 provider 执行 |
| draft/setting candidate | 仅读取 draft | 接入候选列表/详情/可审阅 staging；apply/reject 保留作者控制 |
| 正典变更 | 泛化 `stage_story_change` | 增加实体/关系/事实/故事线/章节/语义重构的 typed proposal tool |
| 交付物 | 仅列表读取 | 接入 preflight；artifact 创建需要审批 |
| 项目/AI/RAG secret、备份、commit 恢复 | 作者/系统专用 | 不暴露给模型 |

## 强制不变量

- 每个新行为先写聚焦 RED 测试，确认失败后才改生产代码，再转 GREEN。
- 所有 handler 只使用服务端 `AgentToolContext` 的 `project_id` 和 store；模型参数不能覆盖项目边界。
- 领域写入优先创建候选或 typed proposal；叙事状态/交付 artifact 等非正典副作用必须 `requires_approval=True`，并复用 operation journal。
- provider、secret、job worker 控制字段不进入模型工具参数；模型循环不直接调用嵌套 provider。
- RAG、分析、审计和 delivery 结果有 serialized budget；错误保持明确的 unavailable/stale/blocked 状态。
- 保持 `backend.main:app` 单 runtime，不恢复已删除的旧 Agent runtime。

## Phase 0：能力合同 RED

新增 `tests/test_agent_capability_integration.py`，先覆盖：

1. registry 暴露 RAG/context preview、语义、审计、delivery、详情读取工具；`run_bash` 仍不可见。
2. RAG 和 context preview 使用当前 `project_id`，返回 fingerprint/provenance，不泄露 provider secret。
3. entity/relationship/fact/thread/chapter proposal 使用 typed schema，未知字段拒绝，handler 只写 pending proposal。
4. 卡组 action、narrative run、delivery create 都有审批元数据和安全 preview。
5. Agent 可以读取 setting candidates、audit findings、semantic references 和单个 narrative/delivery artifact。
6. author-only 控制动作（settings、backup/restore、commit restore、candidate apply/reject、job claim）不会出现在 model-visible tools。

RED 验收：新测试必须证明当前 registry 缺少这些能力，而不是测试夹具失败；记录失败数量和分类到 `docs/implementation/rebuild-progress.md`。

## Phase 1：只读能力与来源链

- 增加 RAG search、bounded context preview、chapter semantic analysis、semantic references。
- 补齐 entity/relationship/fact/thread、card set、narrative run、setting candidate、draft candidate、audit/finding、commit diff、delivery 详情读取。
- 所有返回经 `_bounded`/serialized budget 裁剪，保留 `project_id`、fingerprint、status、source/path 等可追溯字段。
- 复用 `story_rag.py`、`context_builder.py`、`story_semantics.py`、`story_review.py`、`story_narrative.py`，不复制数据库逻辑。

## Phase 2：typed proposal 与安全审批动作

- 将实体、关系、事实、故事线、章节和语义重构的常见变更映射为 typed proposal tool；handler 只调用 `StoryStateStore.create_proposal`，不直接改正典。
- 历史卡组 create/update/replace/select/discard 继续保留兼容 handler，但从模型可见 registry 移除；audit create、delivery create 等当前副作用工具仍要求审批并生成 server-owned preview。
- proposal payload 必须通过深度、item 数、字段长度和 serialized byte budget；source revision/fingerprint/affected target 写入 proposal。
- 保持 operation 状态与 deferred approval 绑定；失败、stale、unknown 不伪造成功。

## Phase 3：叙事工作流接入

- 增加有界的 `create_story_narrative_run` 与 `create_story_setting_run` 工具，只创建 durable job/run，禁止在 Agent tool 内同步执行 provider。
- 增加 `stage_story_draft_candidate` / `stage_story_setting_candidates` 的审阅式入口；只从已持久化 run 生成候选，不直接应用正典。
- 保留 run 的执行、取消、重试和 candidate apply/reject 为作者/UI 或系统 worker 控制面。
- 前端沿用 Agent 对话内的 authorization interaction，以及 Story Control 的 candidate/commit 投影；不再增加通用 pending/review queue。

## Phase 4：验证与文档

至少执行：

```bash
.venv/bin/python -m pytest -q tests/test_agent_capability_integration.py
.venv/bin/python -m pytest -q tests/test_agent_release_hardening.py tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_contracts.py
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python -m py_compile backend/*.py
docker compose config --quiet
git diff --check
```

真实 provider canary 仍需有效凭据和明确外部请求授权；没有授权时只记录环境阻塞，不用 fake/test 结果替代。

## 完成条件

- Phase 0 的 RED 测试全部转 GREEN，且新工具均从单一 registry 生成。
- 核心读取、分析、预览和叙事状态可通过 Agent tool 获取；领域变化至少可形成有来源、可审阅的 typed proposal。
- 所有有副作用工具显式审批，作者专用控制面没有被模型暴露。
- 项目隔离、payload budget、operation journal、stale/unknown 语义保持不退化。
- Python、前端、浏览器和静态门禁通过；进度文件记录实际覆盖与未接入的作者专用边界。

## 实施结果（2026-09-15）

- Phase 0–3 已按 RED → GREEN 完成；新增 `tests/test_agent_capability_integration.py` **7 项**，起始 RED 为 4 项失败。
- registry 从原有核心读取目录扩展为 RAG/context、语义、审计、交付、详情读取、typed proposal、卡组和 durable narrative workflow 能力。
- Python 全量 **198 passed**；Agent/合同/耐久聚焦 **60 passed**；前端 typecheck/build 通过、unit **3 passed**、browser **38 passed**。
- `py_compile`、`docker compose config --quiet`、`git diff --check` 全部通过；`frontend/src-tauri` 不存在，因此无 Rust 目标。
- 真实 provider canary 未执行：当前没有有效凭据和外部请求授权；没有用 fake/test/provider unavailable 结果替代。
