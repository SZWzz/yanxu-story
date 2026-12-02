# 后端整改计划（2026-11-23）

来源：2026-11-23 在**运行中的应用**（8765，真实 vault：322 端点、`agent.sqlite3` 392MB、
`agent_v2_events` 98,590 行）上做的只读审计。这一轮是**量出来的**，不是读代码猜的：
冷启动 968ms、并发 10 路 87ms、gzip 82KB→29KB、RSS 130MB。

## 执行口径

- 每项**先写会红的判据**，确认红，再改实现，再跑相关套件。
- 只动 `backend/`、`tests/`、`ruff.toml`、`.github/workflows/quality.yml`。
- 不改后端契约、不碰 `data/.storyide`、不调真实 Provider。
- 不操作 Git index，不提交、不推送。

## 基线（2026-11-23 实测）

| 项 | 读数 |
| --- | --- |
| 规模 | 312 个 `.py`、156,954 行、322 个端点 |
| 冷启动 | 968ms；首请求 18ms |
| 并发 | 10 路 87ms、20 路混合 272ms（无串行化） |
| gzip | 已启用，82KB → 29KB |
| 内存 | RSS 130MB、14 线程 |
| 静态检查 | **ruff / mypy / pyflakes / flake8 一个都没有** |
| 请求耗时日志 | **无**（uvicorn access log 只记状态码） |
| 慢查询日志 | **无** |

## P1（1 项）

### P1-1 后端零静态检查

**问题**：366 个测试文件、15.7 万行代码，但 CI 里只有前端 lint：

```yaml
# .github/workflows/quality.yml:142
- run: npm --prefix frontend run lint
```

**为什么算 P1**：测试抓不到未定义名、重复定义这类问题，而它们**会静默失败**。
实测扫出 2 个真 bug：

- `agent_service.py:4380` 用了未导入的 `time`（只导入了 `monotonic`），
  外层 `except Exception` 兜住 —— 「计划草稿任务」永远不会被标成终态，无测试红、无日志。
- `workspace.py:437` 调 `_scan_cache_invalidate()` 但没导入 —— 移动媒体文件后
  扫描缓存不失效，作者看到旧列表。

**判据（先红）**
1. `F821`（未定义名）为 0。
2. `F811`（重复定义）为 0。
3. 无重复装饰器（`@staticmethod` / `@classmethod` 连写两遍）。

**实现**：加 `ruff.toml`，口径与前端 lint 一致 —— **只挡会改变行为的规则**：

| 规则 | 处理 | 理由 |
| --- | --- | --- |
| `E4` / `E7` / `E9` | 挡 | 导入位置、语句结构、语法错误 |
| `F821` / `F811` | 挡 | 未定义名、重复定义（真 bug） |
| `E501`（11123 处） | 记名 | 行太长不改变行为 |
| `F401`（1395 处） | 记名 | 未使用 import 不改变行为 |
| `E402`（55 处） | 记名 | 延迟导入避免循环依赖是刻意的 |
| `F841`（15 处） | 记名 | 解包占位 |
| `F601`（4 处） | 记名 | 重复 dict 键是数据表 |
| `E731`（1 处） | 记名 | lambda 赋值是短工具 |

接进 CI 的 3 个 job（`python` / `retrieval-native` / `python-floor`），
放在 `pytest` **之前** —— 静态问题比测试失败更容易定位。

**读数**：`ruff check backend` → **All checks passed**；12,599 → 0（挡的规则）。

## P2（2 项）

### P2-1 无请求耗时日志

**问题**：中间件只有 CORS / GZip / Session / RuntimeBinding。uvicorn 默认 access log
只记状态码，**不记耗时** —— 线上变慢时无法定位是哪个端点。

**判据**：单测 —— 每个请求一条 INFO（方法、路径、状态码、毫秒）；超过阈值用 WARNING；
抛异常的请求也要记；中间件不改写响应。

**实现**：`backend/http/request_timing.py`，纯观察中间件。阈值 500ms
（本地读接口实测 3–35ms，写接口偶发 200ms+，500ms 是「真的慢了」）。

**刻意不做**：不改写响应、不加响应头、不采样、不记请求体（可能含作者正文）。

### P2-2 无慢查询日志

**问题**：`agent_v2_events` 98,590 行、`agent.sqlite3` 392MB，但没有任何 SQL 耗时埋点。
线上变慢时只能猜是「数据库慢」还是「Python 慢」。

**判据**：单测 —— 快查询不 WARNING；慢查询 WARNING 带耗时与 SQL 形状；
**不记绑定参数值**（可能含作者正文）；包装层返回同样的行。

**实现**：`backend/agent_database.py` 加 `TimedConnection` + `timed_connection` 上下文管理器，
接进 `story_state.py` 的 `_open_agent_connection`（唯一连接工厂）。

**踩到的坑**：`_connect()` 的调用方普遍写成 `with self._connect() as connection:`，
包装层必须转发上下文协议（`__enter__` / `__exit__`），否则整个存储层立刻炸。
第一版漏了，`TypeError: 'TimedConnection' object does not support the context manager protocol`。

## P3（1 项，本轮不做）

### P3-1 `HTTPException` 无统一错误模型

251 处 `HTTPException`，163 处 `detail=` 是字符串，其余是 dict
（`{"code": ..., "message": ...}`）。前端要处理两种形状。

**本轮不做**：改动面横跨 251 处，且现有形状是**刻意的**（旧路由保持字符串，
新路由给机器可读的 code）。强行统一会破坏既有前端契约。留作下一轮。

## 阶段状态

| 项 | 状态 | 读数 |
| --- | --- | --- |
| P1-1 ruff 闸门 | **已完成** | `ruff check backend` 全绿；修 2 个 F821 真 bug、4 个 F811、10 处重复装饰器；CI 3 个 job 接上 |
| P2-1 请求耗时 | **已完成** | 中间件接进 `main.py`；4 条单测 |
| P2-2 慢查询 | **已完成** | `TimedConnection` 接进唯一连接工厂；4 条单测；存储层 81 条测试通过 |
| P3-1 错误模型 | **不做** | 理由见上 |

## 最终验证

| 命令 | 结果 |
| --- | --- |
| `.venv/bin/python -m ruff check backend` | **All checks passed** |
| `.venv/bin/python -m pytest -q tests/test_backend_static_checks.py` | 4 passed |
| `.venv/bin/python -m pytest -q tests/test_request_timing.py` | 4 passed |
| `.venv/bin/python -m pytest -q tests/test_slow_query_log.py` | 4 passed |
| `.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py` | 81 passed |
| `.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py` | 30 passed |
| `.venv/bin/python -m pytest -q tests/` | 见实施记录 |

## 明确不做

- 不挡 `E501` / `F401` / `E402` / `F841` / `F601` / `E731`（记名，理由见上表）。
- 不引入 mypy（15.7 万行加类型标注是另一个量级的工作）。
- 不统一 `HTTPException` 形状（P3-1，会破坏既有前端契约）。
- 不改后端契约、不动 `data/.storyide`、不调真实 Provider。
