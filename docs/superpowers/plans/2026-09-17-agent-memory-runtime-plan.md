# StoryIDE Agent 级记忆与混合 RAG 实施计划

> 状态：已完成（2026-09-17）

## 目标

在当前 `backend.main:app` 和 `frontend/` 基座中补齐发布级 Agent Memory Runtime：

- 每个项目自动拥有一个稳定的 `agent_id`；同一项目的所有会话共享这个 Agent 的记忆。
- 短期记忆是项目 Agent 级的 Markdown 工作记忆，不按 session 建目录，带 UTF-8 字节硬上限、压缩、TTL 和原子写入。
- 长期记忆是项目隔离的结构化 Agent 记忆，支持候选、确认、版本、冲突、删除和来源追溯。
- 故事正典 RAG、Agent 记忆 RAG、当前 session history 三者分层检索，不能互相冒充来源。
- 记忆检索服从 Provider 的真实上下文窗口和现有上下文预算；记忆写入服从作者授权，不自动写故事正典。
- 项目创建、隐式默认项目、删除、备份恢复和运行重启都不丢失或串用记忆。

## 非目标

- 不恢复 `storyos/` 或 `storyos_v1/` 作为第二运行时。
- 不把完整聊天历史、Provider payload、API key 或隐藏推理复制为记忆。
- 不让 Agent 记忆替代 `StoryStateStore` 中的正典事实、章节 revision 或 Story Commit。
- 不默认实现跨项目的全局作者记忆；如未来需要，另建用户级 profile 边界。

## 数据关系

```text
Project (project_id)
└── Agent (agent_id, unique per project)
    ├── working.md                 # agent 级短期记忆
    └── agent_memory_items/chunks  # agent 级长期记忆与检索投影
        └── source_session/turn    # 仅来源，不改变归属

Session → Turn → Attempt            # 运行恢复和审计，不是长期记忆
```

## Phase 0：契约和 RED 测试

- [x] 新增 Agent 级记忆测试，覆盖项目创建自动建 Agent、跨 session 共享、项目隔离、短期 Markdown 上限/压缩、长期候选确认、冲突版本和未知状态。
- [x] 覆盖记忆写入授权、`project_id` 越界、路径逃逸、Provider secret 不进入记忆、session 删除不删除 Agent 记忆。
- [x] 覆盖混合检索来源排序、指纹、上下文预算、故事正典优先和记忆不能覆盖正典。
- [x] 覆盖项目删除、备份恢复和恢复后的 Agent/记忆文件一致性。
- [x] 运行聚焦测试并保留 RED → GREEN 证据；前端也增加了 Agent 级记忆状态契约。

## Phase 1：Agent 身份和记忆存储

- [x] 在现有 Story SQLite 中增加幂等的 `agent_profiles` 表，`project_id` 唯一，创建项目时同事务创建 Agent。
- [x] 为遗留/default/隐式项目补建 Agent profile，不改变已有项目 ID。
- [x] 新增 `backend/agent_memory.py`，提供项目 Agent 级服务和严格路径边界。
- [x] 短期记忆写入 `.storyide/agent/memory/working.md`（非 default 项目位于其项目目录内），使用临时文件 + `os.replace`，限制 64 KiB UTF-8。
- [x] 超过硬上限时按完整 Markdown section 淘汰并留下显式压缩状态，禁止中间截断；压缩也会推进 revision 并写审计事件。80% 仅作为未来可调度的软阈值，不作为安全上限。
- [x] 长期记忆使用 `agent_memory_items`、`agent_memory_chunks` 和事件/来源字段，状态至少包含 `candidate`、`active`、`superseded`、`deleted`。
- [x] 所有记录带 `project_id`、`agent_id`、content fingerprint、来源和版本/CAS 信息；敏感字段拒绝写入。

## Phase 2：Runtime 和混合 RAG 接入

- [x] Agent session 创建和运行上下文自动解析所属 Agent profile；新 session 读取 Agent 级 working memory 和 active long-term memory。
- [x] 扩展 `context_builder`，以独立 `agent_memory` 通道加入上下文 manifest、fingerprint、omitted reason 和 token 计数。
- [x] 复用现有词法、dense、graph、backlink、reranker/Agentic RAG 通道，但保持故事来源和记忆来源分表、分类型、分信任级别。
- [x] 固定来源优先级：当前用户指令 > 当前章节/正典 > 作者确认的 Agent 记忆 > 最近 Agent 工作记忆；candidate 不会进入运行时检索。
- [x] Agentic RAG 保持故事检索角色；Agent memory 使用无 Provider 依赖的本地 lexical + feature-hash dense + recency 混合检索，避免把记忆交给不可控的外部 embedding 服务。
- [x] 增加 `search_agent_memory`、`get_agent_memory`、`propose_agent_memory`、`forget_agent_memory` 等 server-owned 工具；工具参数不允许携带 `project_id`/`agent_id` 权威字段。
- [x] turn 成功后只生成 Agent 短期工作记忆摘要；长期记忆必须经过候选确认/激活，且不改变故事正典。

## Phase 3：生命周期、安全和数据闭环

- [x] session 新建/关闭只影响运行状态，不清除 Agent 记忆；Agent 记忆支持手动替换、单条遗忘和 TTL 清理。
- [x] 项目删除事务删除 Agent profile 和长期记忆，并安全移除对应工作目录；default 项目继续受保护。
- [x] 项目备份包含 Agent profile、长期记忆和 working.md；恢复校验 checksum、project identity、计数和记忆一致性。
- [x] 当前基座没有项目复制 API；所有新建/认领项目都明确创建全新的 Agent 和空记忆，未来导入/复制必须显式选择记忆迁移并重新绑定目标 project/agent。
- [x] 同进程多请求共享 Agent Markdown 锁，文件写入原子替换，长期记忆与 Agent revision 使用 CAS，重复 turn 摘要幂等，不能产生伪成功。

## Phase 4：产品表面和发布收口

- [x] Agent 面板显示当前项目 Agent 身份、短期/长期记忆状态和数量，不暴露绝对路径、隐藏推理或 secrets；详细记忆仍通过受控 API/工具读取。
- [x] 64 KiB 短期上限、30 天 TTL 和“成功 turn 自动写入短期摘要”是服务端安全策略；长期记忆默认只保留 candidate，不提供绕过授权的隐式自动激活。
- [x] 增加错误、压缩、超限、stale、provider unavailable 和恢复中的可读状态；记忆不可用不会伪装成模型成功。
- [x] 更新实施进度，记录迁移、验证命令与真实 Provider canary 未执行的边界。

## 验证出口

```bash
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q tests/test_agent_memory.py
.venv/bin/python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python -m py_compile backend/*.py
docker compose config --quiet
git diff --check
```

发布级验收必须确认：新项目拥有独立 Agent；新会话能召回旧 Agent 记忆；两个项目互不可见；短期文件永不超过硬上限；长期记忆不污染故事正典；备份恢复和重启后状态可解释、可继续、不可伪造成功。
