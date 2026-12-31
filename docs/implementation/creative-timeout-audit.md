# 指定协作的超时与迟到回复

2026-12-31，检查作者在章节里指定专家后看到的协作汇总、子任务记录和实时进度。验证使用隔离项目和脚本模型，未接触作者库或调用外部模型。

## 复现与修复

| 场景 | 修复前 | 修复后 |
| --- | --- | --- |
| 等待名额时到期 | 记录为作者取消 | 记录到期原因，释放未用额度，显示「已超时」 |
| 请求发出后到期 | 记录为普通取消 | 子任务与本次尝试均按超时结束，按已发请求结算 |
| 模型忽略取消并迟到回复 | 主执笔可能收到过期意见 | 发布前复查原期限，过期意见不交给主执笔 |
| 按期发布，读取回执较慢 | 已完成的意见被算作超时 | 从已保存的终态读取，保留成功结果 |
| 临近时限提前交回部分意见 | 汇总误报超时 | 汇总显示未完成，子任务保留部分意见和待核对内容 |

指定协作沿用剧情审查执行器的期限检查。排队超时的底层状态仍为 `cancelled`，原因使用 `child_deadline_exceeded`。界面同时读取状态与原因，作者手动取消仍显示「已取消」。本次未改变时限或增加自动重试。

## 验证

- 先运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_creative_team_timeout.py --tb=short`，前四种场景均失败。补测提前收尾时，使用同一命令加 `-k partial` 复现误报。修复后 5 项通过，vaultguard 未发现真实库访问。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_creative_team_timeout.py tests/test_agent_creative_team.py tests/test_agent_plot_reviewer.py tests/test_agent_expert_dispatch.py tests/agent_runtime/test_expert_profiles.py --tb=short` 通过 160 项，vaultguard 未发现真实库访问。
- `npm --prefix frontend test -- src/features/agent/ChildRuns.test.tsx` 初跑 4 项失败，修复后 27 项通过。覆盖排队超时、执行超时、预检超时、模型服务超时和手动取消。
- `npm --prefix frontend test -- src/features/agent/ChildRuns.test.tsx src/features/agent/ChildRunInspector.test.tsx src/features/agent/TeamCollaborationPanel.test.tsx src/features/agent/Timeline.test.tsx src/domain/agentStream.test.ts` 通过 232 项。
- `.venv/bin/python -m ruff check backend/agent_child_runner.py backend/agent_creative_dispatch.py tests/test_creative_team_timeout.py` 和 `cd frontend && node_modules/.bin/eslint src/features/agent/ChildRuns.tsx src/features/agent/ChildRuns.test.tsx` 通过。
