# 给 DeepSeek：子 Agent 正式交付与后续演进

日期：2026-10-18（Asia/Shanghai）。状态：**方案待实施**；本文件没有创建或发送实施会话。

唯一实施入口：[SA00–SA09 实施计划（2026-10-18 修订）](../superpowers/plans/2026-10-17-story-subagent-implementation-plan.md)。前置事实：[HR 验收记录](harness-adoption-repair-acceptance.md)、[HA 接入进度](standalone-harness-adoption-progress.md)。

以下可以直接作为后续实施任务输入：

```text
请按 docs/superpowers/plans/2026-10-17-story-subagent-implementation-plan.md 的 2026-10-18 修订实施子 Agent。先完成 SA00–SA06 首版，依次是完整运行底座、只读协作产品化；SA07/08/09 是明确的后续分片，分别开放自有草稿、具体目标业务写入和有界多层委派，进入相应阶段后再启用。只读/一层由服务端策略实施，不是永久限制。

子 Agent 是 HA05 正式交付项。SA-AC01–26 全部有证据通过前，HA05 保持部分完成；不得把独立运行、根预算、单槽等待、取消、孤儿/跨进程恢复、模型入口或 Timeline 挪成“后续扩展”来提前关闭。首版通过不等于后续写权限已开放，也不等于整个 HA/性能/发布面通过。

先读 AGENTS.md、RTK.md、PRODUCT.md、完整计划、HR 交付与验收及现有源码。当前观察为 main/a8b341a + 未提交 HR 修复；本次定向复核六探针及正式范围/终态/准入/量具/入口共 67 passed、vaultguard clean，不是全量验收。保留并复用 HR，不重做修复、不应用旧 stash 覆盖当前代码，不等待过时的 10 月17日目标或旧分支推送。

SA00 冻结实际 HEAD/dirty/源码及 wheel 摘要，建立 project/session/root/parent/child/run/attempt/call、scope、预算、等待/结果的唯一 owner 映射。检查当前有无并发实施者；每个缺口写明确 RED 和退出条件。已有委派工具、ChildRuns.tsx、原子子关系准入、范围 fact、终态重读和父等待补结算直接复用，不能再说全部未接入。

SA01a 建完整子运行对象：独立持久 run、每次独立 attempt、history/checkpoint、lease/fencing、取消版本和 deadline；不是拼父run字符串、把child ID直接当attempt。与作者当前对话关联，但不另开作者聊天、不共享父 transcript 可变状态。复用同一已安装 Harness/宿主执行存储，不复制模型循环，不新开竞争权威账本。增量迁移旧关系，缺证据的旧 running/unknown 不伪装queued，备份/删除/半升级/公开DTO有保护。

SA01b 将父当前读授权∩作者显式范围∩子请求范围贯彻到初始输入、后续检索/发现/文件读取和新进程恢复。保留HR的ChildMaterialScope/读时版本；授权不足不泄漏正文或名称，合法POV路径仍成功。孩子只带必要资料和约束，不复制父思考/完整历史/凭据；结果是带引用的数据，不是批准或指令。

SA01c 接通真实根预算：父自己、全部后代、重试/恢复/摘要的模型请求共享一个持久root余额，派发前计入，同次请求只记一次。生产float(inf)必须移除；未知usage/失联不当零成本退款；父收尾零余额不能获赠调用。根limit/used/outstanding_reserved守恒，多层划拨不能重复计额或退款。具体首版默认值与更低部署上限按计划§3.4冻结，不把每个孩子当新根。子期限不晚于根，恢复不刷新。名额、身份去重、参数一致性及预留同事务；多进程争最后额度不能超额。

SA02 接持久调度：父等待保存continuation和依赖后，释放同一个共享执行池的槽位/worker租约，不长期挂住同步工具或事务。容量为1时父→子→父能完成，另一个普通任务也能在父等待时取得该池槽位，不能另开不计容量的池假绿。孤儿不能仅凭updated_at重置planned；失联attempt保留未知来源/消耗，安全只读重做时同child新attempt、重新验范围/根预算/deadline。父取消阻止后代新派发，单孩子取消不伤兄弟/父。按计划六个故障窗口用真实子进程退出和新进程恢复，结果/唤醒/预算结算不重复；子进程统一tests/child_process.py。

SA03 走现有delegate_readonly_analysis/catalog/routing/AgentService真实链路，完成资料核查、连续性审阅、不同人物POV分析。孩子返回带可核验引用的结论/候选数据，父汇总；业务写入仍由父走现有授权和版本校验。首版孩子不能写正典、落资料提案、改权限、跑命令或再委派。每个实际request/tool/结果/业务写次数有独立验收，不只手工runner测试。

SA04 复用当前Timeline/ChildRuns/API和主题，显示真实状态/进度、可展开结果、作者可读来源、失败/取消/unknown与单孩子取消。现有整组取消不算单孩子取消。服务端核对project/session/root/child归属；刷新/SSE重放/切项目不重复污染，键盘和窄屏可用。公开DTO不能泄漏scope fact/原始模型帧/凭据/全量私有参数。长结果有界并可按需读全，截断说明和版本/hash可查，不渲染内部ID或错误码代替作者文案。实际实施UI时读适用UI技能和组件规范。

SA05 用冻结输入和独立验收器走实际委派→调度→恢复→父汇总，保留HA06八例，增加三类只读任务及范围/预算/取消/崩溃组合；脚本结果只证明协议/产物，不冒充真实模型写作质量。

SA06 逐条填SA-AC01–26、HA05/HA06映射，跑聚焦/完整Python、前端typecheck/unit/build/browser、源码外安装和迁移/备份/删除门。失败按当次node逐项对基线，不用旧计数、失败文件集或单跑绿替代原组合。browser会写跟踪截图，先保护既有图片并将产物放临时目录/安全副本。新用例进常规收集，真实进程证据单列，更新story-subagent-progress.md、story-subagent-acceptance.md及rebuild-progress；HA05首版未过继续部分。

后续SA07专用child-owned artifact保存工具：版本CAS、大小/路径/兄弟隔离、备份恢复；无正典副作用，父采用仍具体审批。SA08服务端签发任务/目标/动作/预览hash/目标版本/期限/额度/撤销版本绑定的授权，不能复制父auto/full；沿用唯一operation/approval/Story Commit和unknown对账，保留正文/删除/自定义字段/命令高风险审阅。SA09按服务端能力/深度/整树孩子数/并发开启多层，继承同root总预算/deadline/取消链，循环检查，重启不重获额度。12条后续分期AC分别验收，不能仅改max_depth数字便称实现。

每阶段先RED→最小实现→GREEN→影响回归和进度记录。真实vault、Provider/Jev/canary、发布和远程动作依当前会话已有明确授权；本交接不额外授权。不要改site-packages、覆盖同版本wheel或恢复冻结源码为活动引擎；包接口确有缺口先最小复现，再走独立仓库新版本发行。不要git add -A、破坏性还原或与其他读写进程并发跑mutation battery。最终分别报告HA05首版、后续阶段、其他HA门与性能/环境状态，并给出最终摘要和可独立复跑证据。
```
