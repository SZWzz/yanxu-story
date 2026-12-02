# 审校EOF排查证据

对应[实施记录](../../reviews/2026-11-08-review-eof-context-read.md)。

- `safe-turn-diagnostics.json`：只读提取的7次公开流诊断、预算计数与工具名称/状态/错误；没有正文、推理正文、工具参数、provider密钥或完整进程环境。
- `yanxu-review-context-red.log`：真实普通上下文占位复现KeyError，1 failed / 6 passed。
- `yanxu-review-context-green.log`：61 passed，vaultguard clean。
- `yanxu-review-provider-regression.log`：195 passed，vaultguard clean。
- `yanxu-context-fix-web-activation.json`：当前Web正常重启、备份位置与前后业务行数；启动参数/凭据环境仅在内存原样传递，未导出。
- `source-sha256.json`：本轮运行时与聚焦测试源码hash。

本地上下文工具缺陷已修复并生效；最终EOF的上游关闭原因没有被伪称解决。没有调用真实Provider、重试原审校任务、修改作者正文/模型配置或Git index。
