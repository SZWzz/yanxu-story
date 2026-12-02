# 子 Agent 本轮缺陷修复：可复制实施指令

状态：**已实施**（RB00–RB05 全部走完），证据见
[实施进展](subagent-readback-repair-progress.md) 与 [RB-AC01–28 验收台账](subagent-readback-repair-acceptance.md)。
唯一方案：[RB00–RB05 计划](../superpowers/plans/2026-10-19-subagent-readback-budget-history-repair-plan.md)。
[现场取证](reviews/2026-10-19-child-budget-and-age-audit.md)。

真实 Provider 仍未运行（无新增授权）；`scripts/p10_install_start_proof.py` 因「未提交工作树」不成立，
两条前提性 claim 已单列原因。以下保留为当初的执行指令原文。

以下内容可直接交给实施者：

> 请在当前 main 的实际未提交工作树上执行上述 RB00–RB05 计划，修复 HA05 子 Agent 的三个新缺口：有界结果缺少可用读回依赖、额度耗尽前无法可靠收尾、子 attempt 原始历史被固定 48K 裁剪。先核对代码和基线，保护已有用户改动，不 reset/整树回退，也不重复修已完成的 Provider 工具名转换。
>
> 按 RB00 冻结合同 → RB01 完整独立子归档 → RB02 最小读回闭包及精确引用授权 → RB03 原额度内收尾及 partial → RB04 父任务/Timeline → RB05 故障、迁移、备份删除、安装与验收的顺序实施。每阶段先 RED 再 GREEN，建立 progress 与 RB-AC01–28 验收台账。阶段是否通过以当次证据为准。
>
> 两条容易误修的边界：第一，孩子和父任务共享 session，仅加 artifact.read 会留下同 session 越权风险，必须绑定孩子实际获准的引用/来源/范围，不能把 hash 当授权；第二，总结使用最后一次已获批请求，不许隐含 +1、不许通过新 child 或新 attempt 重获额度。旧 raw history 不得裁剪；大消息复用分块归档且子原始流不得混进父会话上下文。
>
> 旧历史被截断的部分无法补造，按不完整迁移；旧失败任务不自动重试。完整结论、部分结论、无结论、Provider故障、取消与未知分别保留。不能把“partial 有文字”记为整项 succeeded，也不能把孩子触限解释为服务商冷却。
>
> 尽量在合法宿主适配点修复。必要的 Harness 钩子若确实缺失，按正常发行流程新增版本、wheel 与 pin，补包级、安装和升级证据；不得编辑 site-packages/冻结参考树/同版本替包，不要以“包需要发版”为理由把必要 AC 删掉或留到以后。
>
> 使用脱敏固定数据和本地 HTTP 验证完整链路。已有两次真实 Provider 对照授权已用完，本计划不提供新的真实模型调用授权；不要读取作者凭据来补跑，不要回放 data/ 的故事正文。文学年龄案例只测核查能力，不修改顾宁年龄，不按多数票定正典。
>
> 最终交付：实际改动与 owner、各阶段 RED/GREEN、逐 AC 证据、实际请求次数与根账本、进程退出恢复结果、完整历史重建与隔离、迁移/备份/删除/安装、前端和浏览器、基线失败逐 node 比对，以及真实 Provider 未运行等剩余边界。不要用旧 SA06 通过记录覆盖本轮未修缺口，也不要把规划文档写成实现完成。
