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
- 源码外安装在补齐后可完成导入/API/临时 vault 会话创建；提交前只剩“源码未入索引/工作树未提交”两项失败，提交后以干净候选再复跑，不把前述结果算完整通过。

完整 Python、隔离浏览器、提交后安装验证与远端合并结果在执行后补入本记录。

## 保留边界

DeepSeek 的性能记录仍按原门槛：整回合 P95 87.88 ms > 80 ms；受控 RSS 候选约 99.1 MiB > 97.6 MiB（相对基线下降约 6.9 MiB）。本轮未重测或修改性能口径。

真实 Provider 写作质量、真实旧库副本、Docker 镜像构建、远程 CI 与跨平台仍无完整证据；阶段合并不把它们改写为通过，也不把已知基线失败写成全绿。无真实 Provider 调用，无真实 vault 访问，无 mutation battery 并发重写。
