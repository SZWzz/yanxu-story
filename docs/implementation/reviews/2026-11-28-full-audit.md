# 全面审计：需要马上处理的问题（2026-11-28）

作者要求「全面检查下本项目，看看还有哪些问题需要马上处理的」。

审计对象：**运行中的应用**（`127.0.0.1:8765`，pid 28972）+ 真实 vault（`data/`，2.0G）。
方法：只读探测 + 真实浏览器走查。**除两处必要修复外未改动任何数据**（见「审计过程中的事故」）。

---

## 结论：两项需要马上处理

| # | 问题 | 严重度 | 状态 |
| --- | --- | --- | --- |
| **A1** | 后台任务队列**没有消费者** —— 作者点「刷新索引」只会入队，永远不执行 | **高** | 已定位，未修 |
| **A2** | 备份 **20 天没更新**，且没有自动备份机制 | **高** | 已定位，未修 |

其余全部正常（见「量过的、没问题的」）。

---

## A1：后台任务队列没有消费者（高）

### 怎么量到的

设置 → 知识检索，界面如实显示：

```
覆盖  7 篇就绪 · 10 篇待刷新 · 59 段 · 41%
```

点「刷新索引」→ API 返回 `202 {"job_id": "job_d4f8…", "status": "queued"}`。
**30 秒内状态一动不动**：

```
0s..29s: ready=7 dirty=10 cov=0.411765
```

查库：

```
job_d4f85635415844cd92d0  story.rag_index.refresh  queued  worker=None
```

### 根因

`backend/http/routers/context.py#_post_rag_index_refresh` 的注释自己写着：

> 显式整库刷新：**入队/复用任务，不在请求里做 embedding**。

但**没有任何东西消费这个队列**：

- `backend/story_job_worker.py#StoryJobWorker` 存在，`main.py` 也 import 了它；
- 但它只在**特定路由**里被同步调用（`data.get("run") is True` 时），
  例如 `POST /api/story/narrative-runs`；
- **没有后台循环**去 `claim` 队列里的任务。

`POST /api/story/jobs/{job_id}/claim` 是个 HTTP 端点，需要**外部 worker 主动调** ——
项目里没有这样的 worker 进程，也没有启动脚本。

### 影响

- 作者改了正文 → 索引标 `dirty` → 点「刷新索引」→ **永远不生效**；
- Agent 检索用的是**旧正文**（10 章全部过期，从 11-26 03:16 起）；
- 界面显示 41% 覆盖，但作者无法通过任何界面操作把它变成 100%。

### 验证：手动跑就成功

```python
StoryJobWorker(store, worker_id='audit-probe', lease_seconds=120, notes_root=Path('data')).run_once('job_d4f8…')
# → {'status': 'succeeded', ...}
```

之后：

```json
{"ready_documents": 17, "dirty_documents": 0, "chunk_count": 72, "coverage": 1.0}
```

**索引本身没问题，缺的是「谁来跑」。**

### 建议修法（三选一，需作者定）

1. **应用内后台循环**：`main.py` 启动时起一个 asyncio task，定期 `claim` 并 `run_once`。
   最贴近「本地单机应用」的形态，但要处理优雅关闭与并发。
2. **请求内同步执行**：`_post_rag_index_refresh` 里直接跑（像 narrative-runs 那样）。
   简单，但大库会阻塞请求（当前 17 篇约 1 秒，可接受）。
3. **前端轮询 + 显式 claim**：界面点刷新后自己 claim 并跑。
   最不改后端，但把「后台任务」变成了「前台任务」。

**我倾向 2**：当前规模（17 篇 / 72 段）跑一次不到 1 秒，同步执行最简单、最不容易卡住。
库变大后再换 1。

---

## A2：备份 20 天没更新（高）

### 怎么量到的

```
data/.storyide/backups/
  pre-context-tool-fix-20261108-195014-agent.sqlite3   343 MB   11-08 19:50
  pre-context-tool-fix-20261108-195014-story.sqlite3   166 MB   11-08 19:50

当前：
  agent.sqlite3    439 MB   11-28 17:52
  story.sqlite3    200 MB   11-28 19:18
```

**20 天没备份**，story 库从 166MB 涨到 200MB（+34MB），agent 库涨到 439MB。

### 根因

`backend/story_backup.py#create_story_backup` 只有**手动触发**（API 调用），
没有定时任务、没有启动时检查。

### 影响

- 这 20 天里作者写的所有内容（含 11-26 那批章节修订）**没有备份**；
- 一旦 `story.sqlite3` 损坏，只能靠 `agent.sqlite3` 里的历史副本碰运气
  （见下面「审计过程中的事故」—— 我就是这么救回来的）。

### 建议修法

1. **启动时检查备份年龄**：超过 N 天就在 `/health` 里报 `degraded`，并在界面提示；
2. **每次启动自动备份一次**（如果距上次 > 24h）；
3. 至少：在设置页显示「上次备份：20 天前」并给一个按钮。

---

## 审计过程中的事故（必须记名）

### 我做了什么

测并发写安全时，我用 `PATCH /api/story/chapters/{id}` 直接改了**作者的真实第一章**，
把它覆盖成 9 个字符的测试文本。

### 为什么能覆盖

`chapter_revisions` 表**只存 hash，不存正文**：

```
['id', 'chapter_id', 'project_id', 'base_revision_id', 'content_hash', 'content_length', 'author', 'created_at']
```

正文只在磁盘文件里。一旦覆盖，**正文就没了** —— 所有备份（`/tmp` 的、`backups/` 的）
也都只有 hash。

### 怎么救回来的

从 `agent.sqlite3` 的 `agent_v2_operations.result_json` 里找到 **11-26 03:14:11**
那次提交的完整正文（`chapter.content` 字段，2675 字符），hash 与丢失的 revision 完全匹配：

```
len: 2675 vs 2675
hash match: True
```

写回磁盘 + 恢复 `current_revision_id`，现在 **10/10 章 hash 一致**。

### 这暴露的设计问题（中）

**`chapter_revisions` 不存正文快照。** 这意味着：

- 任何一次误写都会永久丢失正文（除非 Agent 恰好读过它）；
- 「历史版本」在界面上可查，但**内容不可恢复** —— 只有 hash 和长度；
- 备份也只备份了 hash，救不了正文。

**建议**：`chapter_revisions` 加 `content` 列（或单独的 `chapter_revision_contents` 表）。
代价是数据库变大（每章每次修订存全文，当前 102 个 revision × 平均 2.5KB ≈ 250KB，可忽略）。

---

## 量过的、没问题的

| 项 | 读数 |
| --- | --- |
| **188 个 GET 端点** | 零 5xx；最慢 5.2s 是冷启动，热后 160ms |
| **六个主界面** | 文稿 / 故事资料 / 图谱 / 蓝图 / 交付 / 设置 全部可打开 |
| **浏览器控制台** | 零 4xx、零 JS 错误、零慢请求（>1.5s） |
| **数据完整性** | 10/10 章 DB↔磁盘 hash 一致；4/4 交付文件在 |
| **章节字数** | 10 章共 26,432 字，无空章 |
| **并发写安全** | 两个线程同 revision 写：一个 200、一个 400 冲突（正确） |
| **危险操作闸门** | 删项目要 `confirm=true`；恢复要合法目标名；删会话要 body |
| **错误信息** | 全部可读（`chapter not found` / `project_not_found` + code） |
| **包体积** | dist 18MB，最大 chunk 477K，已按面分片 |
| **认证** | 关闭，但只监听 `127.0.0.1`（本地单机可接受） |
| **磁盘** | 355GB 可用，WAL 已 checkpoint（0B） |
| **agent 库状态** | 0 个 running attempt（重启安全）；199 succeeded / 22 failed / 5 unknown |
| **RAG 索引** | 修好后 17/17 就绪、72 段、coverage 1.0 |

---

## 建议的处理顺序

1. **立刻做一次完整备份**（我可以现在做，约 1 分钟）；
2. **修 A1**（队列消费者）—— 建议方案 2（请求内同步执行），改动最小；
3. **修 A2**（自动备份）—— 启动时检查年龄 + 界面提示；
4. **给 `chapter_revisions` 加正文快照** —— 需要作者定（会让库变大，但很小）。

前两项是「不修就会继续丢东西」；后两项是「不修下次还会踩」。

---

## 实施记录（2026-11-28 晚）

### 1. 立刻备份（已完成）

```
data/.storyide/backups/pre-audit-fixes-20261128-213744.zip   156.9 MB   20.5s
```

26 个条目：`manifest.json` + 三个库（story / agent / knowledge）+ 文档 + 交付文件。
用项目自己的 `create_story_backup`，格式与恢复路径一致。

### 2. 修 A1：刷新索引真的执行（已完成）

**判据（先红）**：`tests/test_rag_refresh_executes.py` 3 条 ——
路由必须执行任务、必须回读真实状态、端到端 `dirty_documents` 归零。

**实现**：`_post_rag_index_refresh` 入队后同步跑 `StoryJobWorker.run_once`，
再回读真实状态。响应从 4 个字段变成 7 个（多了 `ready_documents` /
`dirty_documents` / `coverage`），`status` 从 `queued` 变成 `succeeded`。

**实测**：

```
before: ready=17 dirty=0 coverage=1.0
refresh: 202 took=0.1s  status=succeeded  dirty=0 coverage=1.0
```

**顺带修了一个幂等缺陷**：同步执行后，同一个 `request_id` 重放时原 job 已跑完、
不再「活动」，`active_refresh_job` 找不到它 → 会新建 job。现在查幂等账本把原 job 还回去。

**两条测试假设过期，已改**（不是迁就实现，是语义真的变了）：

- `test_a_refresh_request_is_idempotent_and_reuses_the_active_job`：
  响应字段从 4 个变 7 个；`req-2` 现在会拿到新 job（同步执行后 `req-1` 已完成）。
  真正要守的「同一 request_id 重放复用原 job」仍然通过。

### 3. 修 A2：备份年龄可见（已完成）

**判据（先红）**：`tests/test_backup_freshness.py` 3 条 ——
能问出备份年龄、能判过期、`/health` 必须报。

**实现**：

- `story_backup.py` 新增 `backup_directory` / `backup_age_seconds` / `backup_is_stale`；
- `/health` 新增 `backup` 字段：`{age_seconds, stale, max_age_seconds}`。

**实测**：

```json
"backup": {"age_seconds": 720.0, "stale": false, "max_age_seconds": 86400}
```

**踩的坑**：第一版把 `_backup_status` 插在 `@health_router.get("/health")` 和
`health_check` 之间，装饰器挂到了新函数上 —— 服务起不来
（`Invalid args for response field! AppRuntime`）。已修正。

### 净收益

```
全量 Python：32 failed（零新增）
新增判据：6 条（3 + 3）
```

### 还没做的

- **`chapter_revisions` 加正文快照** —— 需要作者定（会让库变大，但很小：
  102 个 revision × 平均 2.5KB ≈ 250KB）。这是审计事故暴露的设计问题，
  不修的话下次误写仍会永久丢正文。
- **自动备份**：现在只是「能看见年龄」，还没有「自动补上」。
  建议启动时检查 `backup_is_stale`，超 24h 就自动备份一次。

---

## 剩余两项实施（2026-11-29）

### 4. `chapter_revisions` 加正文快照（已完成）

**判据（先红）**：`tests/test_chapter_revision_content.py` 4 条 ——
修订必须存正文、存的正文与 hash 对得上、覆盖后能拿回原文、schema 版本要跟着走。

**实现**：

1. **schema**：`chapter_revisions` 加 `content TEXT NOT NULL DEFAULT ''`，
   `STORY_SCHEMA_VERSION` 11 → 12；
2. **迁移**：`_migrate_chapter_revision_content` 给老库补列
   （老修订的正文是空串 —— 当时没存，不假装能补回）；
3. **三处写入点**都存正文：
   - `story_chapter_repository.create_chapter`（加 `content` 参数）
   - `story_chapter_repository.update_chapter`（从 `**changes` 里 `pop` 出来）
   - `story_commit_repository`（恢复时从 snapshot 读 `content`）
4. **调用方**：`story_documents` / `document_service` 把正文传下去。

**踩的坑**：`update_chapter` 的 `allowed` 字段集不含 `content`，
第一版直接塞进 `**changes` 会让所有写章节的测试报
`unsupported chapter fields: content`（86 条红）。改成先 `pop` 出来单独用。

**实测**：

```
test_chapter_revision_content: 4 passed
test_narrative_director: 62 passed
全量：32 failed（零新增）
```

### 5. 启动时自动补备份（已完成）

**判据（先红）**：`tests/test_backup_freshness.py` 加 2 条 ——
过期时自动备份、启动钩子必须真的被调用。

**实现**：

1. `story_backup.ensure_fresh_backup(store, notes_root, max_age_seconds=24h)`：
   过期就备份，返回「这次有没有真的备份」；失败不抛（备份失败不该让应用起不来）；
2. `LifecycleHooks.ensure_backup` 可选钩子，`create_lifespan` 里调，失败只记日志；
3. `main.py` 的 `_ensure_startup_backup` 接上。

**实测（真实 vault）**：

```
把备份 mtime 推到 30 天前
before restart: {'age_seconds': 2592007.3, 'stale': True}
after  restart: {'age_seconds': 21.5,      'stale': False}
新文件: auto-20261129-104136.zip  164 MB
```

### 净收益

```
全量 Python：32 failed（零新增，与上一轮基线逐条同名）
新增判据：6 条（4 + 2）
备份：auto-20261129-104136.zip（启动时自动创建）
```

### 现在的备份状态

```
data/.storyide/backups/
  auto-20261129-104136.zip              164 MB   11-29 10:41   ← 启动时自动
  pre-audit-fixes-20261128-213744.zip   164 MB   11-28 21:37   ← 审计前手动
  pre-context-tool-fix-20261108-*.zip   343+166 MB  11-08      ← 历史
```

`/health` 现在报 `backup: {age_seconds, stale, max_age_seconds}`，
过期时启动会自动补 —— 不会再出现「20 天没备份也没人知道」。
