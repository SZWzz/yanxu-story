# Harness 连接层两个问题：诊断与修复

2026-11-24。来源是对 harness 连接层的只读审计。

## 结论

两个问题都修了，每项**先写会红的判据、确认红、再改实现**。
P1 实际是**两处**（HTTP 层 + 回合失败分类），审计时只看到第一处。

| 问题 | 性质 | 修法 |
| --- | --- | --- |
| P1 诊断消息被吞 | 部署错误被报成运行时故障 | HTTP 503 + 回合失败分类都保留诊断 |
| P2 启动不校验 | 假健康 | 启动时校验 + `/health/ready` 报 503 |

## P1：`HarnessRuntimeMismatch` 的诊断传不出去

### 审计时看到的

`harness_runtime.py` 精心构造了诊断消息：装了什么、要求什么、缺哪项、怎么修。
但 `_agent_http_error` 不认识它，落到兜底：

```python
return HTTPException(status_code=500, detail="Agent service failed")
```

实测：

```python
_agent_http_error(HarnessRuntimeMismatch('装的是 0.4.0，要求 0.5.0a1。请重装。'))
→ status=500, detail='Agent service failed'
```

### 审计时漏掉的第二处

继续追才发现：`HarnessRuntimeMismatch` **实际是在 `_run_turn`（后台任务）里抛的** ——
`CoreHarness` 在 `_prepare_claimed_run` 里构造，而那是 `asyncio.Task` 里跑的。
所以它不会冒到 HTTP，而是走 `_classify_failure` 的兜底：

```python
return "agent_failed", "Agent 运行失败，未生成可确认的回答。"
```

诊断同样被吞，只是这次吞在**回合失败**里。作者在时间线上看到的还是那句没用的话。

**两处都要修**，只修 HTTP 层等于没修。

### 修法

1. `_agent_http_error` 加分支 → **503**（服务不可用，不是服务内部错误）+
   `{code: "harness_runtime_mismatch", message: <完整诊断>}`。
2. `_classify_failure` 加分支 → `("harness_runtime_mismatch", str(exc))`，
   诊断原样落库进时间线。

### 为什么 503 不是 500

500 是「服务内部错误」—— 运维会去查代码。503 是「服务不可用」—— 运维会去查部署。
装错 wheel 是**部署问题**，503 才是对的语义。

## P2：启动时不校验，`/health` 报假绿

### 问题

`verify_harness_runtime()` 只在 `CoreHarness.__init__` 里调用，而 `CoreHarness`
在**跑回合时**才构造。后果：

- 服务正常启动；
- `/health` 返回 `{"status": "healthy"}`；
- 直到作者发第一条消息才炸。

`/health` 说 healthy 而实际不可用，是**假健康** —— 运维会以为部署成功。

### 修法

1. `LifecycleHooks` 加**可选**字段 `verify_harness`（不引入必填参数，避免打断既有调用方）。
2. `create_lifespan` 在 `prepare_directories` 之后调用它，**失败只记日志不崩**。
3. `main.py` 接上 `verify_harness=lambda _active: verify_harness_runtime()`。
4. `/health` 与 `/health/ready` 都加 `harness: {ok, installed, detail?}`；
   不一致时 `/health` 报 `degraded`、`/health/ready` 返回 **503**。

### 为什么不让启动崩

那会把「装错 wheel」变成「服务起不来」，作者连 `/health` 都看不到，只能翻日志。
**能启动 + 明确报不可用**比**起不来**更容易诊断。

## 验证

### 判据

新增两个测试文件，共 10 条：

`tests/test_harness_runtime_http_error.py`（4 条）：
- 发行物不一致是 503 不是 500
- 诊断消息原样传到客户端（含版本号与修复命令）
- 未知异常仍然 500 且不泄漏内部细节
- 回合失败分类也保留诊断

`tests/test_harness_startup_readiness.py`（6 条）：
- `/health/ready` 在发行物不一致时返回 503 + 诊断
- 一致时返回 200
- `/health` 的 `status` 报 `degraded` 而不是 `healthy`
- `_harness_runtime_problem()` 成功返回 None、失败返回诊断
- 启动时校验一次且不崩
- 钩子可选（没接时启动照常）

### 真实服务实测

正常场景：

```
GET /health       → status: healthy, harness: {ok: true, installed: "0.5.0a1"}
GET /health/ready → 200, harness: {ok: true, installed: "0.5.0a1"}
```

模拟装错版本：

```
GET /health       → status: degraded
                    harness: {ok: false, installed: "0.5.0a1",
                              detail: "装的是 0.4.0，这个构建写对的是 0.5.0a1。请重装：python scripts/build_harness_wheel.py"}
GET /health/ready → 503 + 同一份诊断
```

### 门禁

| 命令 | 结果 |
| --- | --- |
| `.venv/bin/python -m ruff check backend` | **All checks passed** |
| 两个新测试文件 + bootstrap | **40 passed** |
| 加 harness guard / agent router | **59 passed** |

### 那 5 条既有失败

跑 `-k "health or startup or lifecycle or harness or agent_http"` 得到 **5 failed / 139 passed**。
用 A/B 确认与本次改动无关：把 `verify_harness` 钩子临时去掉再跑，**失败数一字不差**（5/139）。

失败项是上下文预览过期语义、计划事件顺序、快照矩阵等既有问题，不在本次范围。

## 一个留给后续的观察

harness 有 12 种异常，应用层只显式处理 2 种（`ContractError`、`OutcomeUnknown`）。
其余 10 种里：

- `DeploymentRefused` / `ResumeRefused` 继承 `ContractError` → **已被捕获**
- `ProviderFailure` / `RunBusy` / `RunNotFound` / `RunRequestDrift` 直接继承 `HarnessError`
  → **不会被捕获**

我确认了它们**现在不会真的抛**：应用层用自己的 HTTP 客户端（不用 harness 的
`openai_compat`），也不构造 `DefaultHarness`（那是 `RunBusy` 的来源）。

但这是**隐式契约**：如果将来应用层改用 harness 的 provider 或 `DefaultHarness`，
这 4 种异常会立刻变成 500。记在这里，不预先修 —— 没有证据表明它们会抛，
提前加分支等于给不存在的路径写代码。
