# 2026-11-03 R1/R2 修复独立验收

**结论：上轮 R-HUP-R1（恢复失败泄漏共享槽）与 R-HUP-R2（已确认receipt无法重放）均通过本轮独立复验，可以关闭。本轮检查范围内未发现新增阻断缺陷。** 这是修复专项验收，整体发布门仍按原AC51/54、全量回归、平台和真实模型各自的证据判断。

对象：HEAD `d36fc833accc59bcdcd7f234e6f7118b4e862c7e` 上的dirty工作树。11月2日与11月3日两份独立反例的SHA256均与上轮证据相同；审查前后核对的生产源文件/回归夹具hash一致，没有通过改弱反例取得通过。详见[证据摘要](../evidence/hup-r1r2-independent-2026-11-03/verification.json)。

## 修复核对

- **R-HUP-R1已关闭。** `ApprovedPlanExecutor._run_step/resume_suspended` 从成功准入至最终结算统一处理异常，`_converge_admitted_failure` 收敛产品turn/attempt、Run与Task，并继续上抛原异常。原三个失败触发（受控AgentConflict、真实未来checkpoint格式999、批准后暂停）现在均释放共享槽，其他普通任务可立即准入；零新Provider/零写入，失败计划不被再次推进偷偷重发。额外独立验证在恢复入口抛CancelledError：turn/attempt/Run为cancelled，容量可用，未写文件。
- **R-HUP-R2已关闭。** `HarnessToolPath.invoke` 在预留前核验持久账本中applied/reconciled-as-applied结果的工具、完整参数指纹、项目、turn及存在时的session/attempt；命中后沿同一真实ToolGateway只读重放，无新reservation、无新handler调用、无新消耗。unknown、缺receipt、参数变化及并发边界回归通过。额外独立故障注入在预检后移除临时库receipt：重放守卫显式拒绝，原写入保留，handler仍仅执行一次。
- **跨进程证据已补齐。** 原“进程重启”用例已据实改名为“重建服务”；新测试通过真实OS子进程重新打开同一临时vault，找回原Step/Run并批准第二张卡。观察到第一笔写入未重做、第二笔落盘、两个interaction已resolved、计划completed、新进程Provider调用1次。这证明跨进程打开/继续第二张审批，不扩大为整机断电、安装器或真实Provider测试。
- **浏览器teardown修改范围合理。** plan-authoring的stub关闭改为等待子进程退出，保持原业务断言；本轮相关7spec一次运行30项全绿，无retry/skip。

## 本轮实际门禁

| 门 | 独立实测 |
| --- | --- |
| H50/HUP、三份历史反例、11月2日/3日独立反例、共享准入、原1M重启节点 | **264 passed，63.42s**，vaultguard clean，全新pycache |
| 新增取消/receipt消失独立边界探针 | **2 passed，0.82s**，vaultguard clean |
| 前端typecheck / 正式build | 通过 |
| 7spec浏览器 | **30 passed / 0 failed，94.62s**，无skip/retry |

主Python复跑命令：

~~~sh
PYTHONPYCACHEPREFIX=<本轮临时目录>/pycache PYTHONPATH=tests:. \
  .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  $(rg --files tests -g 'test*h50*.py' -g 'test*hup*.py' | sort) \
  docs/implementation/reviews/2026-11-02-hup-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py \
  docs/implementation/reviews/2026-11-03-hup-recheck-probes.py \
  tests/test_agent_admission.py \
  tests/agent_runtime/test_core_service_flow.py::test_one_million_cjk_context_crosses_archive_approval_restart_and_real_payload_builder

PYTHONPYCACHEPREFIX=<本轮临时目录>/pycache PYTHONPATH=tests:. \
  .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-11-03-hup-r1r2-final-probes.py
~~~

浏览器先正式build，再用外置临时Playwright配置跑material-navigation-guard、plan-authoring、plan-step-approval、plan-rejected-retry、plan-stream-recovery、ui-review-regressions、reading-column。独立主后端端口60510，临时vault/Provider/MCP/auth/插件配置，不复用作者服务。测试重写的既有visual文件已从审查前备份逐字节恢复，本轮截图另存证据目录。

## 验收边界与后续

本轮可以关闭这两条修复，AC09/20/32的本轮缺陷复核完成；保留原54项/补充40项的其他条件，不能把此结论改写成整体功能、发行、全平台或真实写作质量已全部验收。

本轮未重新跑全量Python/frontend/全浏览器、desktop、性能、安装器或真实Provider；实施方记录的全量Python5301/40/19保留其来源，其40个失败的全部归因不由本轮264通过背书。下一步是按AC51/54收口完整回归、失败处置和发布边界，再以目标平台新安装与作者授权的真实模型进行体验验收。

本轮仅增加审查探针/证据并同步文档，未修改生产实现或原独立反例；未调用作者Provider/MCP、迁移真实vault、操作目标状态/index、提交推送或发布。
