# 2026-10-19：取消默认固定写入次数熔断并修复停止前账本状态

## 现场与作者决定

会话「晚上好呀修bug到无语」的 `agent_turn_cd8bcc82d8f0480ea3ea4cd68a7f34b9`（作者输入「你来写入吧」）以 `agent_plan_budget_exhausted` 结束。只读 Timeline 与 operation journal 交叉核对：11 笔 applied、1 笔 stale、1 笔未执行却留为 running；execution_plan 的 mutation_budget=12。12 是进入处理器前的写入尝试计数，包含一次后来因预览文件版本变化而拒绝的调用，不能解释为「已完成12个变更」。此外三次错误字段写法在 preview 校验时被拒绝，不在这12次内；既有工具说明已要求内置字段放入 changes.profile，未放开任意字段或自定义字段审批。

末批前3笔（事实、两条关系）已提交，第4笔关系写入被预算门阻止。没有整轮回滚，也没有整个任务完成。上轮核查方案还包括多份档案、关系、事实与故事线；当前短确认消息被旧启发式分配默认12次，正常任务容易碰线。作者明确选择「按建议取消默认12笔硬上限」，保留每笔版本校验、提交账本、总请求/token预算、超时、无进展保护，以及服务端显式设置特定任务上限的能力。

## 修改

- `backend/agent_harness.py#build_execution_plan`：删除按提示词标点、数字与关键词推导12–24次硬上限的启发式。默认 max_mutations=None；检查/执行/验证阶段仍保留。只接受宿主显式传入的非负整数上限，不从浏览器 context 的计数字段推导权限或额度。
- `backend/agent_harness.py#plan_mutation_guidance`：共享现行政策文案；无默认次数上限时不再告诉模型「用满就让作者拆任务」，也不输出 at most None。要求仅完成作者授权范围，遵守实际请求/token/时间预算与进展检查。
- `backend/agent_runtime/runner.py#CoreHarness`：提供宿主专用可选 max_mutations 参数，传入规划与网关。普通服务入口不传时不设固定写入次数上限。新回合遇到旧历史中的精确宿主次数限制提示时，追加当前政策覆盖旧次数提示，保留原历史、其他系统约束和工具声明；相同政策不重复追加。旧审批 checkpoint 的指纹校验继续执行，不借此放行旧审批或改写历史。
- `backend/agent_tools.py#AgentPlanBudgetExceeded`：显式上限耗尽时说明消耗的是尝试次数，保留已提交成果、剩余未完成，不伪称完成数。
- `backend/agent_tools.py#AgentToolRegistry`：计划/阶段/循环门通过后才将 operation 从 planned 转为 running。被阻止且当前 lease 有效时记录 failed 与真实停止码，不调用 handler；失效 lease 不覆盖新 owner。防止未执行的写被遗留为在途操作。

本次未提高总模型请求/token预算，未改变并发、授权、版本/预览校验、幂等回执、未知结果规则或 Harness wheel。没有自动续跑作者任务，未补写故事资料；现场历史失败及旧 running 行不手工改写为成功。

## 验证

误报/停止前状态新增反例先 RED：3 failed；修复后增加循环停止分支，相关聚焦5 passed。取消默认次数限制先 RED：10 failed（含服务端显式上限）；完整运行的26笔写入样本2 failed，均在第12笔停住。旧历史提示覆盖反例2 failed；测试期间一度误从 core.types 导入 content_text 导致收集错误，改从 core.messages 导入后得到上述实际行为失败，不将量具错误算产品证据。

最终规划聚焦：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_planning.py -k 'not harness_emits_plan_before_model_events'` → **33 passed / 1 deselected**，vaultguard clean。覆盖默认26笔逐笔落盘、旧宿主提示覆盖且原输入历史不变、正常收尾；同样26笔在总请求上限=1时以 usage_limit_exceeded 停止而不假报完成；显式3笔上限在第4笔前阻止；0/3/30上限、非法负数/bool/浮点/字符串、未检视禁止写与写后验证。追加空输入/短确认时显式服务端上限的反例先6 failed，再修正两处 direct 返回分支携带该上限；默认 direct 不变。

取消默认上限前的小范围回归实测 **177 passed / 1 failed**，vaultguard clean；唯一失败为已有 planning 事件顺序断言（新增 context_dispatched 已在前几轮独立证明为基线）。本次保留该失败事实，不以修改断言制造全绿。

相关长跑：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_agent_planning.py tests/test_agent_loop_guard.py tests/test_agent_retry_effects.py tests/test_agent_authorization.py tests/test_agent_tool_scope.py tests/test_agent_proposal_read_limits.py tests/test_backend_bootstrap.py` → **1507 passed / 1 skipped / 1 failed**（182.71s），vaultguard clean。唯一失败仍为 test_harness_emits_plan_before_model_events：它要求 request_budget 紧接正文/工具事件，但当前有合法的 context_dispatched。未掩盖该基线。

长跑收集后补充6项 direct 输入的显式上限用例，并修正两处 direct 返回；33项聚焦已在这次修改之后通过。这6项不冒计入上面1507。最终代码的网关回归命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_planning.py tests/test_agent_loop_guard.py tests/test_agent_retry_effects.py tests/test_agent_authorization.py tests/test_agent_tool_scope.py tests/agent_runtime/test_dual_execution_contract.py tests/agent_runtime/test_fault_windows.py` → **194 passed / 1 failed**（18.15s），vaultguard clean；唯一失败仍为上述事件顺序基线。日志：`/tmp/yanxu-plan-budget-regression.log`、`/tmp/yanxu-plan-budget-focused.log`、`/tmp/yanxu-plan-budget-final-gateway.log`。

py_compile、git diff --check、报告符号锚点5/5通过。未运行真实 Provider canary，未新增真实模型调用；本地测试使用显式注入脚本流和临时 vault。修改前文件保存在 `.git/codex-backups/plan-budget-20261019/`；保留全部既有工作区修改，未提交推送。

确认 turn、attempt、child run/attempt 均无 queued/running/waiting_user/planned/waiting/cancel_requested 后，8765 从 PID 72722 重新加载为 PID 1448，日志 `/tmp/yanxu-server-20261019-223111.log`。首页及配置 API 均200，端口唯一监听；原失败回合仍为 failed/1 attempt，原账本仍为 applied11/stale1/running1，未自动重试、未静默修正历史状态。新策略已加载；原任务的剩余项仍须作为新的作者后续请求处理，不能把这次宿主修复算成故事资料交付。
