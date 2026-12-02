# H50-14（部分）：性能门（§3.2 预算窗口）

命令与两次结果（同一天、同一台机器，条件写清）：

| 次 | 命令 | 退出码 | 结论 |
| --- | --- | --- | --- |
| 1 | `P06_STUB_DELAY=0 P06_OUT=…/h50-perf-budget.json .venv/bin/python scripts/p06_perf_stream_baseline.py` | 1 | **环境阻塞**：`窗口内峰值 load1 2.256 ≥ 阈值 2.0（采样 7 次）。这份样本只记条件，不作预算判定。`（当时刚跑完 PyInstaller + DMG 打包） |
| 2 | `P06_STUB_DELAY=0 P06_OUT=…/h50-perf-budget-2.json …` | **0** | 预算窗口通过；事件序列完整（`run_queued → run_started → model_started → execution_plan → request_budget → context_dispatched → assistant_message_delta… → run_usage → run_finished`） |

第 2 次的 P50 参考值：`run_started 2.71ms`、`execution_plan 37.9ms`、`model_started 51.47ms`、
`run_usage 9.14ms`、`run_finished 8.26ms`；`首个 delta p50 94.3ms`（`thin_sample` 标注存在，不能当分位数引用）。

## 生成→交付窗口（另一类窗口，未通过）

```
P06_STUB_DELAY=220 P06_SHAPES=short P06_OUT=…/h50-perf-delivery.json .venv/bin/python scripts/p06_perf_stream_baseline.py
→ exit 1，socket.timeout（HTTP 读超时）
```

按脚本自己的规则，这类窗口要求 `P06_STUB_DELAY ≥ 200ms`，且**不能**与预算窗口混跑（第 2 次用的是 delay=0）。
本次在 220ms + `short` 形状下客户端读超时，属工具/环境问题（不是"指标不合格"），所以**不记通过**。

第二次尝试显式放宽客户端超时：

```
P06_STUB_DELAY=220 P06_SHAPES=short P06_TIMEOUT=120 P06_OUT=…/h50-perf-delivery-2.json
→ exit 1，仍是 socket.timeout
```

`P06_TIMEOUT` 默认 25s，脚本里还有别的固定读超时（如 `urllib.urlopen(..., timeout=20.0)`），
说明这条路径不是单一超时可调；要修得先定位是哪一处读阻塞（工具问题，未在本专项展开）。

## 尚未做

- 生成→交付窗口需要先确认脚本在 `delay=220` 下的客户端超时配置，再重跑；
- 两次样本都落在 `docs/implementation/fixtures/`（不提交），不能当提交证据用；如需提交要经
  `scripts/prepare_commit_fixtures.py` 派生。
