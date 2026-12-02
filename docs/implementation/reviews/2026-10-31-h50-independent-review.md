# H50 独立复核：基础升级成立，新能力不具备整体验收条件

日期：2026-10-31（Asia/Shanghai）。输入：当前含既有未提交修改的 Yanxu 工作树；本轮不提交、不切换依赖、不修改生产代码。

## 结论

**不能接受“H50 全部实施完毕”。** 正式 `0.5.0a1` 已安装，固定 wheel 摘要正确，M1 相关聚焦门通过；M2 有控制面、端口和辅助模块，但生产执行与界面没有闭环，且新增离线反例复现四项实现缺陷。新 Plan/typed budget/Step 执行能力不得据此宣布验收完成。

这不是仅缺真实付费 Provider 或某个平台安装器：反例不需要网络、密钥或真实作者数据。原方案要求的 scripted provider、临时 stdio/loopback 服务以及对当前工作树的增量前端实现，均不因“禁止付费调用”或“保留用户改动”而自动禁止。

交付自己的54项验收状态统计为：15项声称通过、36项部分通过、3项未验收。本统计只记录状态文字，不代表独立认可其中15项。最终报告也明确写有M2部分完成、前端组件未做和发布未就绪；progress顶部及正文仍混有旧的“仍为0.3/尚未实施”文字，不能仅依赖文档标题判断当前事实。

## R-H50-01 [P1] Provider error/aborted 被持久化为 completed

位置：`backend/agent_runtime/step_execution.py#execute_step`，状态构造处（当前95行）。

`execute_step` 调用 list-returning `run_agent_loop`，随后无条件写入 `status="completed"` 和空 `unresolved_operations`。该列表接口不能代替结构化终态；当Provider正常返回一个 `StopReason.ERROR` 或 `StopReason.ABORTED` 的结果时，函数仍把Run写成完成。

独立反例使用当前控制库/已claim绑定和注入流，分别返回error与aborted，两次均得到 `run_version=1/status=completed`，没有正确失败/取消终态。若后续像现有成功用例那样完成Task并运行结构检查，后继准入将建立在错误的完成事实之上。

修复要求：沿现有CoreHarness/结构化LoopResult判定传播provider失败、取消、超限、deferred与unknown；保存实际业务状态，不以最后一条消息或列表正常返回推断成功。补失败/取消不解锁后继、持久状态与Task/事件一致的回归。

复现node：

- `test_provider_failure_does_not_persist_a_completed_step[error]`
- `test_provider_failure_does_not_persist_a_completed_step[aborted]`

## R-H50-02 [P1] 计量器重建后，把旧reservation重新当作可派发凭证

位置：`backend/agent_runtime/dispatch_metering.py#TypedDispatchMeter.reserve`，当前58–72行。

重复派发的拒绝只依赖当前实例的内存 `_seen`。控制存储对相同dispatch/request身份会返回原有reservation，属于幂等读回，并不意味着新执行权。新建一个计量器后 `_seen` 为空，同一已经SETTLED的reservation会再次被非空返回；方法不判断reservation是否已有派发事实，也没有跨实例原子派发准入。

独立反例先reserve并settle(actual=1)，再为同一Task/Run新建meter，用完全相同身份reserve，实际返回原SETTLED记录，违反该方法“重放不授权”的合同。本反例是**同一真实持久库上的实例重建**，没有把它冒充实际跨进程崩溃测试；它已经足够证伪持久去重。并发两个meter同样不能由各自的内存集合提供执行围栏。

修复要求：将“读取旧预留”和“取得本次派发权”分开，用持久claim/状态CAS保证至多一次派发，检查SETTLED/UNKNOWN/已有RESERVED身份；重放只能读回或阻塞，不能触发外调。调用方也必须检查明确授权结果；当前CoreHarness在reserve返回None后仍会继续调用stream，不能只修计量器返回值。

复现node：`test_new_meter_does_not_authorize_an_already_settled_dispatch`。

## R-H50-03 [P1] 已进入执行后超时会释放整笔预算

位置：`backend/agent_runtime/step_budget.py#run_with_reservation`，当前30–31行。

该包装器对 `execute()` 抛出的任何BaseException都执行 `release=True`，没有要求“尚未派发”的证据。远端已经执行后丢失响应、Provider在途超时或协程取消都会走此分支。现有 `test_a_failing_step_releases_its_reservation` 甚至把“执行失败就退款”当成通过条件，与原合同相反。

独立反例令回调记录已进入远端执行，然后抛TimeoutError。限额1的真实控制账本最终为actual=0/reserved=0/unknown=0，used归零；因此可能消耗过的请求可再次取得额度。该反例使用入口计数替身，不冒充真实远端服务故障证明。

修复要求：仅有明确未派发证据才release；entered且结果不明保持unknown覆盖，明确已派发的model_requests应计数。将dispatch阶段事实接进实际结算和取消恢复；修正当前错误测试合同，而不是保留退款行为。

复现node：`test_timeout_after_dispatch_does_not_release_its_budget`。

## R-H50-04 [P1] manifest提交后静默截断required材料

位置：`backend/agent_runtime/step_execution.py#prompt_from_manifest`，当前22–37行。

函数把所有材料拼成字符串后无条件按8000 UTF-8字节截断，不看required标记，不经ContextController做整请求测量，也不将丢弃写回manifest。`max_chars`的名字实际控制字节。9000字节的required源会被裁成8000字节的整个prompt；上游默认单材料允许32768字节，因此这不是源本身必然非法。

`run_step_with_manifest` 先publish完整manifest再调用该函数。于是已提交“保留”的必需资料并未完整发送，后续材料/约束也可能完全消失；当前“manifest即实送”测试只是把实际prompt与同一个裁剪函数比较，无法发现这类自证。

修复要求：经StepContextRuntime/ContextController与真实Provider转换做统一预算；required只能完整保留或派发前明确拒绝，optional丢弃须带原因。耐久关联实际rendered digest，并用源内容/独立转换核验，不能以同一有损helper对自己。

复现node：`test_required_material_is_not_silently_truncated_for_dispatch`。

## R-H50-05 [P1 / 完成度] 新能力还没有生产调用者和作者界面

当前代码调用关系表明：

- `execute_ready_steps`、`run_step_with_manifest` 的使用者在测试中；当前AgentService/执行driver没有接通Plan的claim→执行→验收→恢复链。
- `TypedDispatchMeter` 及 `dispatch_meter=...` 的构造仅在H50测试里；生产CoreHarness只新增了可选参数，正常宿主构造没有注入。因此不能把测试直接注入时的预算对账称作生产共享预算已生效。
- 新Step执行辅助函数直接装配一个 `AgentLoopConfig` 并调用Core入口，未走现有CoreHarness的完整上下文、预算、事件、授权和取消装配；材料角色为user、单个示例成功不能认证这些边界。
- 前端没有消费新 `/agent/plans` API的服务/组件，作者不能在现有对话内完成候选审阅、批准、控制、查看验收/产物。旧TaskContextPanel、ChildRuns里的planned状态不等于新的Plan能力。
- MCP/Skills扩展装配、child grant及旧根预算映射、辅助模型/retry/工具真实计量和完整恢复故障链仍在验收表中明确列为未完成。

修复要求：先关闭R01–04，再按原H50-05–14完成生产接线及真实HTTP/DTO/浏览器、临时stdio/loopback故障链；最后复核所有54项。保留部分交付可以单列里程碑，但不能把控制面原型等同完整新能力。

## 验收证据的额外问题

现有验收表AC36的原合同为“实际Provider body对应已提交manifest/rendered digest，optional丢弃有原因，W-R-S有效”，当前改成了较弱的“故事资料有界进入上下文”。AC43原合同为“rejected显式retry新Task，inconclusive/unknown不能retry；finalize复核来源且无活动/unknown”，当前改成“执行产生可复核run/证据/产物”。没有看到与本轮方案相应的范围修订说明，不能按改弱后的条目关闭原验收。

`H50-final-report.md` 的浏览器“可访问名重复”归因，也已被同目录后续记录与AC51中的更换searchbox查询反例否定。应合并当前结论，避免把过期假设当已定位根因。本轮没有复跑整套浏览器或重裁这些既有失败。

## 本轮实际验证

正式wheel核验：`scripts/build_harness_wheel.py --verify` exit0，SHA256为 `7628bdf6d6133855289d616f1b07ed4e2257a0b80d24248b5536fe5a2efad5ee`；distribution/runtime为 `0.5.0a1`，来自项目venv的site-packages。

| 检查 | 当前结果 |
| --- | --- |
| `tests`下全部34个`test*h50*.py`文件，启用vaultguard | **109 passed**，13.61s |
| Core + 固定制品 + 运行时守卫 + 宿主端口/双路径 + bootstrap | **267 passed**，13.67s |
| 本轮独立反例 | **5 failed**，1.06s；R01两种stop_reason，R02/R03/R04各一条 |

两个通过组各有一条Starlette/AnyIO废弃API警告。上述suite和反例的vaultguard均clean。前两组只是当次聚焦回归通过，不代表完整Python、前端、安装、性能、跨平台或真实模型已验收。

复跑通过组：

```sh
# 显式收集当前34个H50文件，避免只运行一个test文件漏掉专项。
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  $(rg --files tests -g 'test*h50*.py' | sort)

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_core tests/test_harness_artifact_lock.py \
  tests/agent_runtime/test_harness_runtime_guard.py \
  tests/agent_runtime/test_host_harness_ports.py \
  tests/agent_runtime/test_dual_execution_contract.py \
  tests/test_backend_bootstrap.py
```

独立反例文件：[2026-10-31-h50-independent-probes.py](2026-10-31-h50-independent-probes.py)。运行：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=line -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py
```

该文件保留**应失败的合同反例**，不是修复实现，也未接入默认测试收集；请在修复后用同一反例转绿，并补生产链/进程恢复测试。本轮最初使用直接抛RuntimeError的流会传播异常，不能证明伪成功，已改为Provider显式ERROR/ABORTED结果并重跑；报告只采用最终有效反例。

## 交付状态

建议退回继续实施：M1可保留当前通过证据，M2不予整体验收，四项缺陷和生产接线分别关闭。没有验证到原有普通写作会被这些尚未接入的Step辅助函数直接污染；问题范围应准确描述为新增路径缺陷及未完工能力。

本轮只新增独立反例、复核报告和进度注记，不改生产实现、安装包或真实作者库，不运行真实Provider/MCP，不重启作者服务，不提交/推送。
