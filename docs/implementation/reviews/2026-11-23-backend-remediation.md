# 后端整改：实施与验证

2026-11-23。按 [后端整改计划](../superpowers/plans/2026-11-23-backend-remediation-plan.md) 实施。
来源是 2026-11-23 在**运行中的应用**（8765，真实 vault：322 端点、`agent.sqlite3` 392MB、
`agent_v2_events` 98,590 行）上做的只读审计。

## 结论

1 项 P1、2 项 P2 全部落地；P3 明确不做并写明理由。每项都是**先写会红的判据、确认红、再改实现**。

| 项 | 状态 | 读数 |
| --- | --- | --- |
| P1-1 ruff 闸门 | 完成 | `ruff check backend` 全绿；修 **2 个 F821 真 bug**、4 个 F811、10 处重复装饰器 |
| P2-1 请求耗时 | 完成 | 实测 `GET /api/config -> 200 in 19.0ms` |
| P2-2 慢查询 | 完成 | 实测 `slow SQL 0.1ms: SELECT 1`（阈值 0 时） |
| P3-1 错误模型 | 不做 | 改动面横跨 251 处，会破坏既有前端契约 |

## P1-1：后端零静态检查

**根因**：366 个测试文件、15.7 万行代码，但 CI 里只有前端 lint。测试抓不到未定义名、
重复定义这类问题，而它们**会静默失败**。

**修掉的 2 个真 bug**：

1. `agent_service.py:4380` 用了未导入的 `time`（只导入了 `monotonic`）。
   外层 `except Exception` 兜住 —— 「计划草稿任务」永远不会被标成终态，无测试红、无日志。
2. `workspace.py:437` 调 `_scan_cache_invalidate()` 但没导入 —— 移动媒体文件后
   扫描缓存不失效，作者看到旧列表。

**修掉的 4 个 F811**（后一份覆盖前一份）：

- `agent_child_scope.py`：`scope_validator` 完全重复，删第二份。
- `agent_store.py`：`get_child_attempt` 定义两遍，第二个返回类型是 `dict`（第一个是
  `dict | None`）—— 找不到时返回 `None` 而非 `{}`，调用方可能崩。删第二个。
- `agent_tool_narrative_workflows.py`：`StoryStateError` 从两个模块导入。
- `story_material_field_service.py`：`is_custom_type_id` 导入两次。

**修掉的 10 处重复装饰器**：`agent_store.py:401-461`，`@staticmethod` / `@classmethod`
各写两遍。验证过**不是 bug**（Python 3.9+ 链式装饰器幂等），但它是「复制粘贴没删干净」的信号。

**闸门口径**（`ruff.toml`）：与前端 lint 一致 —— **只挡会改变行为的规则**。

| 规则 | 处理 | 理由 |
| --- | --- | --- |
| `E4` / `E7` / `E9` | 挡 | 导入位置、语句结构、语法错误 |
| `F821` / `F811` | 挡 | 未定义名、重复定义（真 bug） |
| `E501`（11123 处） | 记名 | 行太长不改变行为 |
| `F401`（1395 处） | 记名 | 未使用 import 不改变行为 |
| `E402`（55 处） | 记名 | 延迟导入避免循环依赖是刻意的 |
| `F841` / `F601` / `E731` | 记名 | 解包占位 / 数据表 / 短工具 |

接进 CI 的 3 个 job（`python` / `retrieval-native` / `python-floor`），放在 `pytest` **之前**。

## P2-1：请求耗时日志

**根因**：中间件只有 CORS / GZip / Session / RuntimeBinding。uvicorn 默认 access log
只记状态码，**不记耗时** —— 线上变慢时无法定位是哪个端点。

**实现**：`backend/http/request_timing.py`，纯观察中间件。阈值 500ms
（本地读接口实测 3–35ms，写接口偶发 200ms+）。

**刻意不做**：不改写响应、不加响应头、不采样、不记请求体（可能含作者正文）。

## P2-2：慢查询日志

**根因**：`agent_v2_events` 98,590 行、`agent.sqlite3` 392MB，但没有任何 SQL 耗时埋点。

**实现**：`backend/agent_database.py` 加 `TimedConnection` + `timed_connection` 上下文管理器，
接进 `story_state.py` 的 `_open_agent_connection`（唯一连接工厂）。

**刻意不记绑定参数值**：可能含作者正文，日志不该成为第二个数据副本。

## 踩到的三个坑

### 1. 包装层漏了上下文协议

`_connect()` 的调用方普遍写成 `with self._connect() as connection:`，包装层必须转发
`__enter__` / `__exit__`，否则整个存储层立刻炸：
`TypeError: 'TimedConnection' object does not support the context manager protocol`。

### 2. uvicorn 不给 root logger 配 handler

第一版 logger 名是 `backend.http.request_timing` —— 请求到了、日志一条没有。
查 `uvicorn.config.LOGGING_CONFIG` 发现它**只给 `uvicorn.*` 配 handler，root 是 `None`**。
改成 `uvicorn.error.request_timing` / `uvicorn.error.slow_query` 才接住。

连带影响：`caplog` 抓不到 `uvicorn.error.*`（`propagate=False`），
`test_request_timing.py` 改成直接挂 handler 到 logger 上。

### 3. 我自己的闸门抓到了我自己的 bug

改名 `_TimedConnection` → `TimedConnection` 时漏了 `timed_connection` 的返回类型注解，
`ruff` 报 `F821 Undefined name '_TimedConnection'`。**这正是闸门的价值** ——
它在我写完 10 分钟后抓到了我自己的疏漏。

## 关于全量套件的 44 条失败

跑全量 `pytest -q tests/` 得到 **44 failed / 5345 passed**。逐条确认**都不是本轮引入**：

| 套件 | 失败数 | 原因 |
| --- | --- | --- |
| `test_agent_contracts` | 4 | 品牌改名（`StoryIDE/` → `Yanxu/`），作者在途 |
| `test_032_branding` | 4 | 同上（`theme_color`、`VERSION`、图标） |
| `test_release_paths` | 2 | 作者有 **226 个未跟踪文件**，Dockerfile 要复制但 git 里没有 |
| `test_reference_integrity` | 2 | 缺 `LICENSE` / `upstream/` |
| `test_commit_fixture_integrity` | 2 | 同上 |
| `test_agent_tasks` / `test_agent_task_policy` / `test_agent_rebuild` / `test_ai_providers` / `test_tool_scope_inventory` | 各 1–2 | 见下 |
| 其余 | 各 1 | 事件序列、锚点漂移等既有问题 |

**验证方法**（对 `TimedConnection` 接线做 A/B）：

```
接线时：  test_agent_tasks 2 failed / 31 passed
去掉接线：test_agent_tasks 2 failed / 31 passed   ← 完全一致
```

同样对 `test_agent_task_policy` / `test_agent_rebuild` / `test_ai_providers` /
`test_tool_scope_inventory` 做了 A/B，**失败数一字不差**。所以这 5 个套件的失败与
`TimedConnection` 无关。

**一次操作失误**：中途用 `git stash push -- <3 个文件>` 做基线对比，结果 stash 也带走了
作者的改动，`test_agent_tasks` 变成 29 failed。立即 `git stash pop` 并逐文件 diff 校验恢复。
**教训**：工作树有 762 个作者改动时，`git stash` 不是安全的基线工具 —— 应该用
「临时改一行 + 跑 + 改回」的 A/B，而不是 stash。

## 验证

| 命令 | 结果 |
| --- | --- |
| `.venv/bin/python -m ruff check backend` | **All checks passed** |
| `.venv/bin/python -m pytest -q tests/test_backend_static_checks.py` | 4 passed |
| `.venv/bin/python -m pytest -q tests/test_request_timing.py` | 4 passed |
| `.venv/bin/python -m pytest -q tests/test_slow_query_log.py` | 4 passed |
| `.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py tests/test_backend_bootstrap.py` | **107 passed** |
| `.venv/bin/python -m pytest -q tests/` | 44 failed / 5345 passed（失败均为既有，见上） |

### 真实服务实测

```
INFO:  GET /health -> 200 in 6.7ms
INFO:  GET /api/config -> 200 in 19.0ms
INFO:  GET /api/story/entities -> 200 in 89.7ms
INFO:  GET /api/agent/sessions -> 200 in 51.9ms
```

慢查询（阈值 0 时）：`WARNING:uvicorn.error.slow_query:slow SQL 0.1ms: SELECT 1`。

## 明确不做

- 不挡 `E501` / `F401` / `E402` / `F841` / `F601` / `E731`（记名，理由见上表）。
- 不引入 mypy（15.7 万行加类型标注是另一个量级的工作）。
- 不统一 `HTTPException` 形状（P3-1，会破坏既有前端契约）。
- 不改后端契约、不动 `data/.storyide`、不调真实 Provider。
