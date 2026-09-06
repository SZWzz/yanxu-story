# Luna Beta 独立复核记录 — 2026-09-06

复核对象：当前工作树（基线 HEAD `5cee9e8` 加既有未提交变更及 Luna L01–L08 变更）。复核目标是审查门槛、提案原子性、完整恢复、跨项目设置和 sidecar/运行入口生命周期。

## 复核结果

| 领域 | 复核动作 | 结果 |
|---|---|---|
| 审查门槛 | `test_audit_commit_gate.py`；检查 manual/unverified、error、waiver、revision/contract/canon/proposal stale | PASS；服务端权威 `server_rules` 才能提交 |
| 提案原子性 | `test_typed_proposals.py`；fact/relation/duplicate/cross-project/rollback | PASS；relation 真实写入，同事务失败不接受 |
| 完整恢复 | 三章、两次正典变更、知识/线程/索引失效、注入异常 | PASS；legacy 明确是 chapter-only |
| 备份恢复 | 损坏/未知 schema/非空目标/中断/路径和 recovery_required | PASS；暂存后发布，原项目不变 |
| 设置隔离 | A/B、重启、复制目录、空 Key/clear、secret store failure | PASS；model/RAG 分槽，按 DB 路径隔离 |
| sidecar/运行入口 | loopback 默认、host override、worker、query/artifact parity | 静态/聚焦 PASS；Cargo/Docker/安装后 GUI 未验证 |
| 浏览器真实链路 | 三章导入、四类 Provider 请求、规则审查、正典、备份恢复 | PASS；本地 HTTP Stub，未调用收费云模型 |

## 已修复的复核问题

- manual_record 空报告与未豁免 error 不再绕过 commit gate。
- relation 不再被标记 accepted 却没有领域效果；不支持类型明确报错。
- 版本恢复从单章正文指针升级为完整故事状态快照；派生索引恢复后失效。
- 生成模型设置从进程字典升级为项目非敏感持久化 + 外部 secret；复制目录不会复用原 Key。
- Docker 容器监听地址与本机 loopback 语义分开；FastAPI 旁路补齐 query、artifact、worker。
- 真实浏览器串联暴露并修复 HostAdapter narrative Job 缺失幂等键的问题。

## 未关闭的外部证据

- 当前主机没有 `cargo` 和 `docker`，无法把桌面编译、镜像启动、多架构和安装 smoke 标为通过。
- Windows/macOS/Linux 安装后 GUI 重启/退出、签名、中文/空格路径和端口占用仍需目标主机验证。
- 视觉矩阵有本地 Chrome 自动断言和部分截图，但目标平台人工复核仍待完成。
- 中文 fixture/benchmark 是离线首轮基线；尚未进行 100 章/约 30 万字真实模型压力和在线质量评测。
- 作者试用反馈表已准备，但尚未代发邀请或宣称外部作者验收完成。

结论：Luna 代码与文档范围可交付为“Beta candidate”；不能称为已完成原完整 V1 或已完成跨平台正式发布。
