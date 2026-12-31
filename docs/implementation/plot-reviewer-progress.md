# 剧情图审查员的超时与恢复

2026-12-31。经作者授权只读核查该项目的审查行、子运行、领取记录、请求计量、归档条目的时间及工具名。未在文档中保存作品内容、模型回复、凭据或会话标识。

## 现场和判断

- 该版图同时启动两位审查员。剧情逻辑审查员在本地时间 14:30:32 启动，约 56 秒后完成第一轮资料与章节取材。约 188 秒时又完成一轮故事规则取材，规则工具单条归档约 115 KB，归档大小不能直接换算成实际模型输入。第 3 次模型请求已有计量，至 14:35:32 没有完整结论，正好触及该子任务的 300 秒执行期限。
- 人物与世界观审查员用了 2 次请求，约 235 秒交付。这一轮总审查结果为超时，已完成 1/2。未发现预算耗尽或服务端返回网关超时的证据。现有计量无法再把第 3 次请求耗时分解成网络等待、服务排队或模型计算。
- 旧路径把本地主机中止超时任务记成了普通取消。另复现短期限下，即使模型立即交付了合法的审查 JSON，通用子任务的收尾要求也可能将其判成提前收尾并误报超时。

## 修复与边界

- 只限制剧情图审查员。使用已授权快照，必要的只读补充取材集中在首轮，第 2 轮不再提供工具。收尾不追加互相矛盾的通用声明。审查结果仍需由宿主按角色、图版本和场景验证 JSON。未延长配置期限，未改变普通委派的收尾策略。
- 超时按原领取身份有条件结算，保留已计量请求。等不到执行槽时不计入模型消耗。审查重放区分超时和作者取消。终态事件提供明确的超时代码和活动提示。即使模型响应迟到，也不能覆盖既有终态或发布超时结论。
- 历史记录复用只读已发布的完整结论，核对项目、会话、父回合、原审查员、只读范围指纹和输入快照。调用方再复核图版本、证据、权限和输出。已应用图的冻结复核不开放对新正文的读取。
- 针对超时重放、等待槽位、旧结论、重复取材、短期限、迟到结果、终态事件和冻结读取的回归均先确认失败，修复后通过。所有自动测试使用隔离库和测试响应。

## 验证

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_plot_reviewer.py --tb=short tests/agent_runtime/test_child_budget_finalization.py tests/agent_runtime/test_child_readonly_runner.py tests/agent_runtime/test_child_author_messages.py tests/test_agent_plot_audit.py tests/test_agent_creative_team.py tests/agent_runtime/test_child_final_polish.py tests/agent_runtime/test_host_child_scope_regression.py tests/agent_runtime/test_child_p0_p2_enhancements.py tests/agent_runtime/test_child_root_budget.py tests/agent_runtime/test_child_terminal_state.py tests/agent_runtime/test_child_run_driver.py` 通过 220 项，真实库保护检查通过。
- `.venv/bin/python -m ruff check backend/agent_plot_reviewer.py backend/agent_child_runner.py backend/agent_service_children.py tests/test_agent_plot_reviewer.py` 和本组文件的 `git diff --check` 通过。
