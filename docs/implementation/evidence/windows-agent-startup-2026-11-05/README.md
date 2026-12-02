# Windows 新工作区 Agent 修复证据 · 2026-11-05

## 原始发行包 RED

`original-package-probe.json` / `native-windows-original-red.txt`：从原 run 41984817407 下载已分发 ZIP，在 Windows 原生 runner 运行同一冻结 exe。health/UI 可用，但首次会话列表返回 500 Agent service failed。同机只读 fd 的 os.fsync 实测 EBADF。一次性诊断 workflow 已从活动工作树移至 `windows-original-probe-workflow.yml`，在隔离诊断分支运行，不在产品 installer workflow 内重复下载旧包。

`regression-red.txt`：按该实测 CRT 合同注入，新库发布、真实任务/会话 API 与写入失败路径三个测试先失败，HTTP 任务列表精确重现同一 500。

## 最小修复 GREEN

`task.patch`：相对固定 27de2780 仅四文件变化；唯一生产修改是 ensure_agent_database 的 staged.open(rb) → r+b，保留真实 fsync、错误传播、原子替换、迁移标记和项目隔离。其余是新回归/冻结回合量具和各平台永久 CI gate。

`regression-green.txt`：PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_database_windows.py tests/test_agent_database_isolation.py tests/test_agent_store_schema_split.py tests/test_desktop_workspace_contract.py tests/test_backend_bootstrap.py tests/test_desktop_artifacts.py，56 passed，vaultguard clean。

`native-windows-agent-green.txt`：Windows runner 用新冻结包，任务/会话列表 200、创建会话 200、消息提交 202、回合和 attempt 持久化 succeeded；输出文本来自独立本机协议夹具。诊断 rb fd 仍然 EBADF，表明没有回避 Windows 合同而是真实修改了发布句柄。原生环境为 GitHub Windows Server 2025 runner，不冒充作者 Win11 真机回执。

`ci-run.json` / `native-jobs.json`：run 42031950375，四目标全 success；每个包都验证首次目录选择、保存/重开以及任务/会话/普通消息链。

`download-validation.json`：7 份文件逐份匹配大小/SHA-256；四个 ZIP 每个 396 个前端源码摘要、正确平台/CPU、空凭据、无作者库、相对链接和可执行位通过。`packaged-ui-validation.json`：实际 ASAR 三份 boot UI + main.js + PNG 匹配固定源码（Windows 文本仅正规化 CRLF），Mac ICNS 按实际 Info.plist 引用核对。

## 测量修正与边界

`fixture-initial-terminal-mismatch.txt`：初版普通回合量具错误等待 completed，Mac 实际已 succeeded 而超时；修正为既有产品 succeeded 后 `fixture-macos-green.txt` 通过。没有修改生产终态或屏蔽失败回合。

最终 7 份包已放回 build/early-access-20261105/packages/；旧包完整保留在 packages-before-windows-agent-fix-27de2780。单独修复安装器 windows-agent-fixed/YanxuStorySetup.exe 与最终 Setup.exe 哈希相同。

作者正在运行的 App/工作区/凭据、main/HEAD/index 均保持原样。所有模型请求仅到临时本机协议夹具，不代表真实 Provider 或文学质量验收；未覆盖 Windows Setup 安装/升级/卸载交互或签名公证。没有要求删除、重建用户工作区。
