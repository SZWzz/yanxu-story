# H50-12（第一片）：计划 outbox 的投递与重投

实现：`backend/agent_runtime/plan_outbox.py`（`read_pending` / `deliver_pending`）。
用例：`tests/test_h50_plan_outbox.py` **2 passed**（真实控制库）。

| 合同 | 观测 |
| --- | --- |
| 批准时写的通知可被读到并投递 | 批准计划后 `deliver_pending` 返回 `delivered >= 1`（显式断言，防止用例退化成空跑） |
| 只投一次 | 第二次调用 `delivered == 0`、`remaining == 0`；`deliver_plan_outbox` 返回假说明别人已投过 |
| 处理器失败 → 记失败、不丢 | `failed >= 1`、`delivered == 0`；库里不会出现异常原文（测试用了 `secret-token-should-not-leak` 探针） |
| 错误只留类型名 | `fail_plan_outbox(error=type(exc).__name__)` |

## 跨进程持久化（第二片）

子进程 `tests/agent_runtime/h50_outbox_child.py` 在**另一个解释器**里投递同一计划的 pending：

| 合同 | 观测 |
| --- | --- |
| 子进程能投完 | 子进程输出 `{"delivered": >=1, "failed": 0, "remaining": 0}` |
| 父进程重开库看到没有 pending | `read_pending(...) == []`（投递状态是持久事实，不是内存） |
| 子进程也要两个开关 | `enable_orchestration=True, enable_typed_budgets=True`，缺一则 `ControlStoreDisabled` |

踩到的坑：**agent 库不在 `tmp_path/agent.sqlite3`**。父测试第一次把 `tmp_path/"agent.sqlite3"` 传给子进程，
子进程报 `database_missing`；必须用 `control.path`（`story.agent_db_path`）这条真实路径。

用例总计 **3 passed**。

## 尚未做

- 重投次数/退避策略与 `remaining` 告警；
- 跨进程窗口（投递后崩溃、fence 过期后的续派）；
- replan/retry 不刷新额度（AC45–48 的其余部分）；
- 取消/暂停对在飞 Task 的传播（`claim_plan_cancellation`/`finalize_plan_cancellation` 已存在，未接）。

## 投递前崩溃（第三片）

子进程 `tests/agent_runtime/h50_outbox_crash_child.py`：打开控制库读一次 pending 就 `os._exit(9)`，
不投递、不标记。

`tests/test_h50_outbox_crash.py` **1 passed**：

| 步 | 观测 |
| --- | --- |
| 批准计划后 | pending 数量 > 0（父进程读出 `before`） |
| 子进程崩溃 | 退出码 **9**，输出 `pending=<before>` |
| 父进程重投 | `delivered == before`、`remaining == 0` |

即「崩溃前没投」和「投了没记」可以由 pending 区分：通知还 pending 就能安全重投，且只生效一次。
