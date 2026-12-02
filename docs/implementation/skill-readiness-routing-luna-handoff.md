# Luna 实施交接：技能可用性、授权说明和读取工具首批命中

2026-10-18。**本交接已由当前任务执行**。验收状态与证据见[进度](skill-readiness-routing-progress.md)和[SR-AC01–24](skill-readiness-routing-acceptance.md)。以下复制指令保留为历史委托文本，不代表仍待启动。

唯一入口：[SR00–SR05方案](../superpowers/plans/2026-10-18-skill-readiness-routing-luna-plan.md)。以下可直接发给 Luna：

```text
请实施 docs/superpowers/plans/2026-10-18-skill-readiness-routing-luna-plan.md，只修反馈1–3：技能可用性、现有授权规则的可读说明、常见读取任务的首批工具命中和同任务发现续行。不合并stage/write，不引入dry_run替代持久候选，不改变授权政策。

先读AGENTS.md、RTK.md、完整方案和关联UI/SA验收记录。当前main/bcec821有未提交HR/SA及恢复UI，都是要保留的成果；不要退回干净HEAD，不要应用整份旧stash或git add -A。先冻结当前工作树/技能/制品摘要、15个技能85文件缺口与三模式逐工具授权矩阵，建立skill-readiness-routing-progress.md和acceptance.md，24行AC全部初始未开始。

SR01只按路径从固定f8145f3cb3780e484b340a8cc25170dfe662af27提取skills资源，与当前树三方比较。恢复15个内置技能的主文件/参考/脚本/测试/许可证/sidecar；正文默认workflow引用的story-long-write等也须完整。记录逐文件来源与最终摘要，修改正文时更新sidecar绑定指纹。不得为消除invalid_skill删除目录、清空依赖或删除提示词中的正文路由。

SR02先复现：只有list_skills/view_skill/request_tool_capabilities/ask_user_question四工具的batch里humanized被required_tool_unavailable跳过。根因是agent_tool_skills.skill_runtime及instructions_for等把本批available_tool_names当部署可用全集。用宿主已过滤的deployable集合统一list/view/系统索引/作者选中/工作流，和declared分开；不能无条件传整个registry或None。可读技能指导不授予工具/写批准；本批没声明的工具仍拒，申请下一模型批次才生效。真正部署禁用、POV项目技能隐藏、子任务只读交集、路径/软链与旧快照保守恢复都须负控制。正文真实链路要读主技能，明确去AI味才读加强参考，不把所有正文/资源塞入系统提示。

SR03从ToolDefinition+decide_tool_authorization派生有界模式说明，别另写第二套高风险名单。修前后ask/auto/full每个工具的allowed/requires_user_approval/reason必须一致。明确部署不可用、高风险确认、正文/章节/提案采用的具体作者确认、auto日常资料写与候选边界。成功后不增加第二审批；目标版本变化仍走既有新预览，模型自述不能授权。应用内manage_skill自修内置资源不作为本次修复入口。

SR04先冻结“查第三章人物关系”至少4种表述、时间顺序/伏笔、漏选、只查别改、POV、可容纳的小窗口与确实不足的窗口。用真实schema成本冻结窗口和必要读链；首批拟合优先任务必要只读能力与依赖，适当让无关组让位。能容纳时首批必须有足够读链，发现申请0；漏选时同一作者turn内申请→下一模型批次→读取→回答，不再找作者要一句允许读取。确实放不下时诚实capacity_limit且不重复相同申请空转。不扩大预算、不默认全工具、不自动换模型、不跳过批次声明检查，不新增Jev发现调用或第二模型循环。需要拆小读组时只改唯一catalog并保持工具唯一归属与旧manifest解释。

每阶段先RED→最小实现→GREEN→影响回归→更新进度。真实AgentService/已安装Harness及注入式Provider记录实际首批schema、技能加载、模型请求、发现申请、工具执行、作者输入与审批次数；修前后固定其他变量。补干净安装布局的应用技能资源列出/加载证明，既有Harness安装11/11不能替代它。新增测试进入正常收集，不能只改helper或拼提示词就验收通过。

SR05逐条填SR-AC01–24，跑方案的技能/授权/路由/整个runtime/完整Python与前端门。原取消/POV/根预算及真实调用后退出探针必须持续通过，UI不回退。已有前端21失败、Python历史失败按当前node对基线，不能拿旧计数代替实测。记录每条未跑/环境阻塞；共享树有读者时不跑mutation battery。真实Provider/Jev质量canary未经另行明确授权不跑，不把脚本Provider冒充真实模型质量。

最终分别报告三项修复、24项AC、UI/SA保护与未达发布/性能门；不改site-packages/冻结Core/同版本wheel，不提交推送、不发布、不替作者给其他会话发消息。本任务可自主完成方案已明确的实现取舍，不因需要恢复技能、补模式文案或调整只读组而重复索取批准；遇到确需改变既有授权/唯一运行时合同才记录具体反例和冲突，交回作者决策。
```
