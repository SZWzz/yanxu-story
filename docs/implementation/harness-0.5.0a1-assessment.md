# Harness 0.5.0a1 升级评估与适配建议

日期：2026-10-30（Asia/Shanghai）。状态：评估完成；依赖与生产适配尚未修改。

## 判断

建议同步升级，并把新增能力作为独立宿主接入专项。先验收固定发行物与既有行为，再接通扩展部署、共享预算、步骤上下文和可审阅 Plan。基础升级不等于新能力已经生效。

本项目 `scripts/harness_artifact_pins.py`、基础/MCP 依赖与运行时守卫仍固定 `0.3.0a1`，本机 `.venv` 的 distribution/runtime 版本也为 `0.3.0a1`。上游已于今日发布 `0.5.0a1` 到正式 PyPI，并创建 GitHub prerelease。

上游依据：

- [更新日志](https://github.com/SZWzz/yanxu-harness/blob/v0.5.0a1/CHANGELOG.md)
- [发行与迁移记录](https://github.com/SZWzz/yanxu-harness/blob/main/docs/release-0.5.0a1.zh-CN.md)
- [0.4 扩展部署合同](https://github.com/SZWzz/yanxu-harness/blob/v0.5.0a1/docs/extensions.zh-CN.md)
- [Plan 合同](https://github.com/SZWzz/yanxu-harness/blob/v0.5.0a1/docs/plans-contract.zh-CN.md)
- [执行绑定合同](https://github.com/SZWzz/yanxu-harness/blob/v0.5.0a1/docs/execution-binding-contract.zh-CN.md)
- [真实派发预算合同](https://github.com/SZWzz/yanxu-harness/blob/v0.5.0a1/docs/budget-dispatch-contract.zh-CN.md)

## 当前宿主与新增能力的关系

| 能力 | 当前实现事实 | 建议接入及作者收益 |
| --- | --- | --- |
| 扩展部署（0.4） | 本地工具、Skills、外部 MCP 已有宿主目录、grant、冻结绑定及 dispatch guard；尚未消费 Harness 扩展装配 API | 复用已授权贡献，统一冻结部署身份、撤权与生命周期；先不引入插件市场或模型自行安装。既有 MCP guard 必须保留。 |
| Plan/DAG（0.5） | `backend/agent_harness.py#ExecutionPlan` 是单回合的文本步骤与执行约束，不具备持久 revision、DAG 验收和批准合同 | 为“资料核对→提纲→草稿→审校”等长任务提供作者可审阅计划、逐步验收、暂停与重规划。Task completed 不得自动当作 Step accepted；批准计划不替代章节具体差异审批。 |
| typed 共享预算（0.5） | `backend/agent_store.py#AgentStore.charge_child_request` 等宿主路径已经承担子运行派发记账、根额度及恢复 | 定义唯一预算权威与迁移映射，再覆盖父任务、子任务、摘要、决策和实际 Provider retry。不能在现有计费外另叠一套权威预算；unknown 不退额。 |
| Step context（0.5） | 当前已有宿主上下文策略、资料范围、版本冻结、完整 transcript 与请求投影 | 提供宿主 source adapter，将章节/人物/设定的有界、版本化资料接入 Step 实际请求；重验 project、POV、故事时点和版本。继续采用 `W-R-S` 与完整原文独立归档。 |
| 只读关联诊断（0.5） | 当前已有 Timeline、上下文状态与子任务投影 | 在新能力接通后展示步骤阻塞、验收证据和共享余额；投影沿用项目隔离、分页和敏感数据白名单。 |

关键架构差异：生产宿主 `backend/agent_runtime/runner.py#CoreHarness._config` 装配公共 Core loop，宿主自行负责任务、checkpoint 和网关后端；没有直接使用上游 `DefaultHarness`/`LocalWorker` 的整套编排装配。仅替换 wheel 不会自动获得 Plan、执行绑定或 typed 派发预算。

Plan admission 要求 Step binding、Task、INITIAL 输入、claim 和控制事件在同一控制事务提交。接入前必须证明宿主任务存储可提供此原子合同，或明确迁移唯一任务权威；不能在另一数据库复制任务状态并称为原子接入。该架构决定应在 Plan 实现阶段前形成 ADR。

## 本轮隔离兼容证据

从正式 PyPI 元数据获得发行物地址，下载至系统临时目录，核对 PyPI 摘要和上游发行记录一致后解包。通过进程级 `PYTHONPATH` 加载候选包；未安装进项目 `.venv`、未替换 vendor、未启用新 schema。

候选 wheel：`yanxu_harness-0.5.0a1-py3-none-any.whl`，749530 bytes；SHA256：
`7628bdf6d6133855289d616f1b07ed4e2257a0b80d24248b5536fe5a2efad5ee`。
上游发行源码：`c6f8dca24b435c3ee7bab5802c3b1a02b7b0f712`。

| 检查 | 0.3.0a1 | 隔离 0.5.0a1 |
| --- | --- | --- |
| `tests/agent_runtime/test_host_harness_ports.py` + `tests/agent_runtime/test_dual_execution_contract.py` | 35 passed | 35 passed |
| `tests/agent_core` | 188 passed | 187 passed / 1 failed |
| `scripts/ha00_harness_contract_probe.py` | 本轮未重跑 | exit 0；missing=[]；旧路径与权威模块身份一致 |
| `verify_harness_runtime()` | 当前要求版本 | 明确抛出 HarnessRuntimeMismatch，拒绝 0.5.0a1 与现有 0.3.0a1 pin 不一致 |

测试命令（`CANDIDATE` 指上述临时解包目录，含包及 distribution metadata）：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_host_harness_ports.py \
  tests/agent_runtime/test_dual_execution_contract.py
PYTHONPATH="$CANDIDATE:tests" .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_host_harness_ports.py \
  tests/agent_runtime/test_dual_execution_contract.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_core
PYTHONPATH="$CANDIDATE:tests" .venv/bin/python -m pytest -q -p vaultguard tests/agent_core
```

四次 suite 的 vaultguard 均报告 clean。候选包通过解包加载，证据不等同于树外安装验收或完整产品回归。

唯一失败是 `tests/agent_core/test_tool_execution.py#test_cancellation_before_any_hook_yields_an_aborted_result`：既有测试把取消令牌在 Run 启动前置为取消，仍断言有工具 `Operation aborted` 结果；新版不生成该结果，测试索引空列表抛出 IndexError。

独立计数探针沿用相同夹具并记录实际入口：旧版执行 2 次 scripted model 调用、0 次工具，生成 1 条工具结果；新版 model/tool 均 0 次、工具结果 0 条。由此确认是更早的取消边界改变了可观察行为，不能把这条失败直接归为工具漏执行或移除取消保护。升级时应将此测试改为验证零派发和显式取消终态，并补宿主事件/恢复/前端取消状态回归；不应为了旧断言恢复已取消后的模型请求。

## 建议实施顺序与退出条件

1. **固定制品与兼容升级**：先补新版本及取消语义的 RED；更新 vendor wheel、来源材料、SHA256SUMS、独立 pin、基础/MCP 依赖、MCP hash lock、运行时守卫和版本断言。保持离线安装入口。重跑制品/唯一 Core/HA00/HA01、Agent runtime、MCP host、checkpoint/旧会话恢复、备份/删除和 bootstrap；TestClient 路径启用 vaultguard。同步桌面 sidecar 构建与 smoke。新功能保持未启用，先证明既有作者工作流成立。
2. **扩展部署与执行绑定**：适配现有 registry、Skills 和 MCP grant，形成稳定部署摘要；在模型/工具真实派发前以及异步预算预留后重验部署、范围和撤权。跨进程相同部署可恢复，漂移明确拒绝；资源按所有者关闭。不要把当前宿主的 enabled_extensions 名称直接当作上游扩展包已接通。
3. **共享预算与步骤资料**：先确定唯一控制存储、事务接口与旧根/child grant 映射，再接入 typed adapter。主模型、摘要、路由决策、Provider retry 和工具派发都要覆盖；只对有可靠硬上界的单位宣称 hard limit。步骤资料经服务端解析、版本及范围复核后进入实际请求，完整 transcript 不改写。
4. **作者可审阅的 Plan 产品闭环**：在已验证的 Task 原子准入上接 Plan 定义/revision/审批、证据 verifier、暂停/取消/重规划、durable outbox 和有界 reconcile。先以只读资料整理链验证 DAG，再承接提纲/草稿流程；文稿正典仍经原有具体预览审批。Timeline 展示待审、执行、待验收、被阻塞和结果未知，不能从模型文本推断完成。
5. **迁移与发布验收**：新表/格式必须纳入项目备份、恢复和删除；在生成的旧库副本演练后才开启相应能力。验证回退拒绝，不能把退回旧 wheel 当作数据 downgrade。补完整 Python、前端 typecheck/test/build/browser、桌面和支持平台门禁，并分别记录结果。

上游声明的 Plan 控制 schema 3、typed budget schema 2、Core execution snapshot schema 5，均不是宿主 checkpoint/Agent DB 的版本号，不能按包版本批量抬升本地记录。新控制能力需显式启用，普通 Run/Task 可继续独立使用。

## 验证边界

本轮只评估并运行上述离线聚焦检查；未修改运行时代码、依赖声明、已安装包或真实作者 vault；未运行全量 Python、MCP host、前端、安装/桌面构建、跨平台、性能、电池或真实 Provider。没有声明升级已完成、新功能已可用或真实写作质量已认证。工作树有大量既有修改，全部保留；环境没有阻止本轮聚焦检查。
