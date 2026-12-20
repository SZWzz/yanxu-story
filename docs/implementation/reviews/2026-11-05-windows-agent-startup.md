# 2026-11-05 Windows 新工作区 Agent 初始化失败

修复、聚焦回归、四目标原生新包及全部下载校验完成，Windows 修复安装包可直接使用。

用户为 Win11 新安装、新工作区：界面能打开，但任务列表读取失败、发送消息显示 Agent service failed。复用已分发 d145b25f 的 Windows ZIP，在 Windows 原生 runner 复现会话列表 HTTP 500；同一机器实测 fsync 对 rb 文件句柄抛 OSError(EBADF)。宿主 Agent 数据库首次迁移/创建在发布前以 rb 打开 staged 文件然后 fsync，正好触发此合同。该异常被 Agent HTTP 映射为通用 500。

聚焦测试模拟已实测的 CRT 合同：新库发布、写失败不发布、真实新工作区任务/会话 HTTP 三项先全部失败；HTTP 反例得到完全相同的 Agent service failed。最小生产修复只把 staged 文件打开方式改为 r+b，继续真实 fsync 后再原子发布，不捕获/吞掉文件刷盘错误，不删除数据库或迁移标记。

聚焦六文件回归 56 passed，vaultguard clean。旧 Mac 包用新协议夹具实际普通回合成功，确认测量能识别生产 succeeded 终态；初版量具误等 completed 导致 Mac 超时，已保留失败日志并修正为现有产品合同，没有修改生产状态。新原生 CI 已在所有四目标验证任务列表、会话创建、消息提交到本机协议回包和 persisted succeeded。Windows 原生结果为 tasks/sessions 200、创建会话 200、消息 202、最终 succeeded；同一量具的只读 fd 仍报 EBADF，修复的发布句柄则通过。

[证据目录](../evidence/windows-agent-startup-2026-11-05/)。作者运行中应用、数据、main/HEAD/index 保持原样；模型只使用独立临时本机 HTTP 协议夹具，不用作者 Provider 或凭据。

## 最终交付

[原生构建 42031950375](https://github.com/SZWzz/yanxu-story/actions/runs/42031950375) 四目标全部 success，源码 52b54e20843290722bea6008b559f9a0aa840322。7 份文件哈希、四目标各 396 个前端摘要、包内配置/架构/链接与实际 ASAR UI/Logo 校验通过。

[Windows 单独修复安装包](../../../build/early-access-20261105/windows-agent-fixed/YanxuStorySetup.exe)、[三端完整目录](../../../build/early-access-20261105/packages/README.md)。旧 d145b25f 包移至 packages-before-windows-agent-fix-d145b25f，Windows 不再分发旧包；单独安装器与新总目录 Setup.exe 哈希相同。

此次不需要数据库 schema 迁移或删除工作区，失败发生在新 Agent 库发布前，原故事数据继续保留。生产仅改变文件打开权限，刷盘失败仍会拒绝发布。原生 Windows 验收在 GitHub Windows Server 2025 runner，不冒充作者 Win11 真机；Setup 安装/升级/卸载交互、签名、公证和真实模型质量未扩大宣称。
