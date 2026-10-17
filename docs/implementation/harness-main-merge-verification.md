# Harness 接入：main 合并验证

日期：2026-10-17（Asia/Shanghai）。用户授权将 `codex/heroui-settings-trial` 合并到 main。
接入阶段提交为 `391dcae`；远端 main 基线为 `3ee8f4f`。本记录只覆盖该阶段及其必要依赖，不启动后续子 Agent 计划。

## 源码依赖与工作树保护

此前只提交 Harness 分片，遗漏了它依赖的宿主源码及公开函数。独立工作树中用不加载原仓库 editable finder 的 Python 3.12 venv，复现启动门 **11 failed / 14 errors**；前端类型检查明确缺少 `AgentChildRunView`、`cancelTurnChildRuns`。

补齐的是已有实现的兼容依赖快照：70 份后端上下文、授权、工具、故事服务、存储与 HTTP 模块，以及 49 份配套后端测试。没有重新编写或复制第二份 Harness。前端只恢复子任务 DTO、时间线读取、取消接口、必要客户端协议与 Timeline 挂载；子任务等待不显示作者审批。新增恢复渲染用例先红后绿。子任务组件沿用已提交的颜色/圆角令牌，消除新增设计守卫失败。

原工作树、暂存内容、本机配置与采集物均不迁移或清理。`.pi/`、`.figwright/`、`.playwright-mcp/`、真实资料及无关前端改版不进入本次补齐提交。后续子 Agent 计划作为文档保留，实施仍需从合并后的 SA00 基线复核开始。

## 当次验证

- 启动门：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py`：**25 passed**。
- 宿主运行时、故事核心、耐久、事件、备份/删除与迁移聚焦初跑：**1311 passed / 5 failed / 1 skipped**；四条失败来自遗漏的旧测试夹具（会话默认授权/新增 usage 字段），另一条为缺失的客户端协议。补齐相应配套测试与客户端后，相关耐久/上下文族 **67 passed**，协议/耐久/故事引擎/授权等复核 **200 passed**，vaultguard clean。
- 子任务组件、Timeline、事件投影与客户端四文件：**127 passed**（含新增恢复渲染用例）。
- 前端 typecheck、生产 build：通过。使用候选提交自身的 lockfile 执行 `npm --prefix frontend ci`，未借用原工作树前端源码。
- 前端全量：**1537 passed / 5 failed / 5 unhandled errors**。同机同依赖从 `origin/main` 导出的前端基线为 **1530 passed / 5 failed / 5 unhandled errors**，失败用例逐项相同：numeric-guard 的尝试用量锚点、scale-guard 的既有半格间距、token-guard 的既有类名、settings 客户端测试、agent state 的 mock 缺失。子任务引入的圆角额外失败已修复；token-guard 的子任务违规也已移除，未改守卫放行规则。
- 干净提交 `1705e32` 上，源码外安装 `PYTHONPATH=tests .venv/bin/python scripts/p10_install_start_proof.py`：**26 成立 / 0 失败**；`scripts/ha01_harness_install_proof.py`：**11/11 PASS**。补充冻结溯源来源后的干净提交 `61e7533` 再次复核：**26 成立 / 0 失败，exit 0**。

- 浏览器 `npm --prefix frontend run test:browser -- agent-runtime.spec.ts approval.spec.ts`：**4 passed / exit 0**；覆盖连接恢复、编辑保护、批准恰好一次与拒绝后不能再次批准。审批夹具明确指定 `ask`，符合当前新会话默认 `auto` 的合同。
- 离线历史来源 `scripts/p01_vendor_reference.py --verify`：**11 文件冻结 digest 一致 / exit 0**，无 pi checkout、无联网。补回合同测试需要的冻结 `packages/agent-harness` 来源/测试/许可证、采集脚本与 `pytest.ini`；运行时仍只有 `vendor/harness` 固定 wheel。
- 完整 Python：`PYTHONPATH=/tmp:tests .venv/bin/python -m pytest -q -p vaultguard -p storyide_merge_timeout`，**4601 passed / 37 failed / 20 skipped / exit 1**，465.20s，vaultguard clean。外部临时 watchdog 对单项设 60s 上限，已知 skills 测试超时明确记失败，不跳过或改写测试。
- 与 DeepSeek `/tmp/ha-final22.log` 的 34 项失败逐项对比：**31 项属于同名既有失败**。新增六项均有明确原因：遗留九份旧核心实现尚未删除、RTK 在全量启动后才同步、canary 配套脚本遗漏。补齐原实施中的删除与有界 canary 仪器后，对边界/canary/来源/合同/制品锁定完整族复核：**105 passed / exit 0**，vaultguard clean。canary 用例只连接本地桩，不是真实 Provider canary。
- 前述 37 项是完整执行的实际结果，不能把定向复核折算成一次新的“全量 31 failed”；本轮不重复整库。剩余既有失败精确 node ID、命令、退出码和日志摘要见 [验证清单](evidence/harness-main-merge-verification.json)。
- 旧 `backend/agent_core` 现在只保留模块对象别名；删除九份旧实现，避免两份核心源码。冻结来源不会被主应用 suite 重复收集。
- 文档锚点复核：**53 OK / 1 无从判断 / exit 0**；无从判断不算通过。

## 保留边界

DeepSeek 的性能记录仍按原门槛：整回合 P95 87.88 ms > 80 ms；受控 RSS 候选约 99.1 MiB > 97.6 MiB（相对基线下降约 6.9 MiB）。本轮未重测或修改性能口径。

真实 Provider 写作质量、真实旧库副本、Docker 镜像构建、远程 CI 与跨平台仍无完整证据；阶段合并不把它们改写为通过，也不把已知基线失败写成全绿。无真实 Provider 调用，无真实 vault 访问，无 mutation battery 并发重写。
