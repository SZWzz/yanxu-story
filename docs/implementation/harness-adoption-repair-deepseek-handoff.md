# 给 DeepSeek：Harness 接入验收缺陷修复

日期：2026-10-18。状态：**待实施**。本文件是可复制的任务输入，没有创建/发送实施会话。

完整方案：[HR00–HR07 / HR-AC01–24](../superpowers/plans/2026-10-18-harness-adoption-repair-deepseek-plan.md)。来源：[独立验收报告](reviews/2026-10-18-deepseek-adoption-acceptance.md)、[六项复现探针](reviews/2026-10-18-deepseek-adoption-probes.py)。完整方案优先于下面摘要。

```text
请实施 docs/superpowers/plans/2026-10-18-harness-adoption-repair-deepseek-plan.md，按 HR00→HR07 完成，并填写 HR-AC01–24。先读 AGENTS.md、RTK.md、PRODUCT.md、完整方案及 docs/implementation/reviews/2026-10-18-deepseek-adoption-acceptance.md。当前任务是修复验收缺陷，完成后再接续 SA 新增能力。

HR00 先冻结当前 HEAD/dirty/发行物来源，运行 docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py；编制时六项均 RED。把等价行为保护补入正常 tests 收集，禁止删除、skip/xfail 或改弱独立探针。已有树后来变绿的先查证，不人为恢复旧缺陷。

HR01 修 R1：生产委派入口与子执行端直接 get_entity 绕过父范围，generic 仅作者资料 sentinel 已实测进入模型 wire。复用现有 record_scope/tool_scope/模型资料资格；持久绑定服务端范围/POV/知识时点与读时来源，恢复及后续工具执行均复核。不能只过滤初始 prompt。旧记录无法证明有效范围时明确失败/阻塞并结算父等待，不能默认 author 或全部资料。迁移增量幂等，含备份、删除、公开 DTO，合法只读分析继续可用。

HR02 修 R2：_payload_from_row 以 durable status 为准，不能看 findings 非空就 succeeded。失败有部分正文、无正文提示语、取消、unknown、成功空正文都覆盖；重复读取、新实例及父等待恢复保持一致。补“子终态已提交、父交互未结算”故障窗口，不重复模型请求/额度，不把取消或未知覆写成功。

HR03 修 R3：先按稳定身份查重并检查请求一致性，确实新增才在原子事务里检查名额/预留额度。四孩子或余额恰好用满后同一委派仍可重读，第五个新委派仍拒绝；同 ID 改 instruction/refs/tools/budget 明确冲突。区分原预算请求与已消费/释放金额，补跨连接/进程争最后名额/额度。不能调无限上限骗绿；现有生产 inf 根预算缺口仍如实交 SA，不声称本轮全部解决。

HR04 修 R4：p01_rss_controlled 双侧/单侧耗尽尝试后必须退出，写 insufficient 报告并保留 invalid 样本，约定不足时非零退出。补异常/健康检查/坏输出/非法参数测试，单位按平台明确，不能用 macOS 除1024套 Linux。默认九次也必须有界，不靠人为中断。

HR05 修 R5：保留提交原始 JSON 字节，建立标准库机械汇总/只读一致性校验入口。80条按现有公式应为客户端P95 88.42、服务端60.39、core32.41ms，修正文中84.10/56.93/29.17并留勘误，不能改原始值迎合旧表。SSE 3.09/25.05缺同窗原始marks，先撤强归因；保留它须提交可复跑采集与按请求匹配原始记录。yield不等于网络已发送；分段P95不相加相减解释总体。80条仅诊断，正式门样本量/安静门/帧数/延时/起止点/预算都不变。性能与构建测试串行，环境不合格记withheld。RSS两快照差6.9MiB不能归因于本次接入，因为HA00有515项dirty；没有旧快照不造因果A/B。性能仍未达就继续标红，不擅自扩展为性能优化工程。

HR06 查明并修复授权API用例在原宿主组合运行500、单跑通过的原因，先最小前置组合RED再修正确owner，不加任意sleep/retry或改200预期。修故事评测脚本入口，去除继承PYTHONPATH的干净子环境仍能按受支持命令跑出八例；测试子进程经tests/child_process.py。

每阶段先RED、最小实现、GREEN和影响回归，更新 harness-adoption-repair-progress.md、harness-adoption-repair-acceptance.md、原接入进度与rebuild-progress。HR07跑原运行时/宿主组合/六探针/离线安装/评测/完整Python与前端门，完整失败node逐项比基线。不要用单跑通过替代原组合，也不要用失败文件集相同代替用例集合相同。24行AC逐条附当次证据。

保留所有用户改动，不重建真实库、不停止作者服务、不现场改site-packages或冻结packages/agent-harness、不覆盖同版本wheel、不新增第二循环/授权账本。继续消费pin的0.2.0a1，包缺陷若实证成立沿独立新版本发行流程处理。真实Provider/Jev/canary、真实旧库、发布/远程动作依已有明确授权，本任务文本不额外授权。mutation battery不在共享树并发运行。不得git add -A夹带无关内容。

最终分别报告“本轮缺陷关闭情况”“实际性能达标情况”“整个HA验收状态”。未验证或环境阻塞如实列出，不因六探针转绿就宣布全部接入完成。交付最终改动清单、根因、旧记录策略、24行AC、复跑命令、完整门禁及性能勘误，供独立复验。
```
