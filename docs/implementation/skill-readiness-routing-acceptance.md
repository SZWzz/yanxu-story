# 技能可用性、授权说明与首批读取验收表

方案：[SR00–SR05 实施方案](../superpowers/plans/2026-10-18-skill-readiness-routing-luna-plan.md)。状态只使用 **通过 / 部分 / 失败 / 未开始**；每个“通过”必须链接到当次实测证据。

更新：2026-10-18。已完成实现与定向验收；AC19 的完整修前/修后链路指标、AC21 的浏览器门禁和 AC23 的全库门禁仍有边界，见[实施进度](skill-readiness-routing-progress.md)。

| 编号 | 必须证明 | 状态 | 证据 |
| --- | --- | --- | --- |
| SR-AC01 | 恢复范围逐文件与固定 stash/当前树/最终摘要对账，15 个技能及正文工作流引用完整，未整份应用 stash | 通过 | [基线](skill-readiness-routing/baseline.json)、[逐文件对账](skill-readiness-routing/skills-reconciliation.json) |
| SR-AC02 | 主文件、参考、脚本、许可证与 sidecar 完整且最终指纹匹配；webnovel 离线样本脚本通过 | 通过 | [安装包资源证明](skill-readiness-routing/skill-package-install-proof.json)；`skills/webnovel-corpus/tests` 22 passed |
| SR-AC03 | 四工具首批时 humanized 仍可发现、加载；系统索引/list/view/作者选中/工作流口径一致 | 通过 | [资格回归](../../tests/test_skill_readiness_routing.py)、[Service E2E](../../tests/test_skill_readiness_agent_service.py)、[E2E 计数](skill-readiness-routing/agent-service-e2e.json) |
| SR-AC04 | 正文真实请求经过主技能；明确“去 AI 味”时读加强参考；普通事实问答不加载无关正文技能 | 通过 | [AgentService E2E](../../tests/test_skill_readiness_agent_service.py)、[E2E 计数](skill-readiness-routing/agent-service-e2e.json) |
| SR-AC05 | 部署禁用依赖仍明确不可用；不以全 registry/None 伪装资格；读指导不授予写权限 | 通过 | [资格与部署负控](../../tests/test_skill_readiness_routing.py)、[运行时全套](../../tests/agent_runtime) |
| SR-AC06 | 同批未声明工具仍拒绝；发现只在下一批生效；declared 不等于作者批准 | 通过 | [发现与批次回归](../../tests/agent_runtime/test_tool_discovery.py)、[统一发现回归](../../tests/agent_runtime/test_unified_discovery.py)；运行时全套 1206 passed |
| SR-AC07 | POV 项目技能隐藏、跨项目、路径/软链、资源总量与低信任投影保护保持 | 通过 | [运行时全套](../../tests/agent_runtime)、[SA 独立探针](reviews/2026-10-18-story-subagent-independent-probes.py) 及预算探针共 8 passed |
| SR-AC08 | 子任务只读交集及重启恢复不扩权；旧缺字段快照按保守规则处理 | 通过 | [SA P1 复核](reviews/2026-10-18-story-subagent-p1-recheck-probes.py)、[预算退出探针](reviews/2026-10-18-story-subagent-budget-process-probes.py)，共 8 passed |
| SR-AC09 | ask/auto/full 逐已注册工具授权矩阵与 SR00 完全一致 | 通过 | [SR00/SR05 授权矩阵对比](skill-readiness-routing/authorization-matrix-sr05.json)：115 工具、三模式决策完全一致 |
| SR-AC10 | 模式说明来自实际策略；新增高风险工具变体自动反映，不维护第二份白名单 | 通过 | [策略派生回归](../../tests/test_skill_readiness_routing.py)；授权矩阵无决策差异 |
| SR-AC11 | 清楚区分部署不可用、高风险确认、具体作者确认、auto 日常资料写与候选；命令边界不变 | 通过 | [策略说明回归](../../tests/test_skill_readiness_routing.py)、[授权矩阵](skill-readiness-routing/authorization-matrix-sr05.json) |
| SR-AC12 | 一次具体批准只执行一次；版本过期需新预览；模型自述不能授权 | 通过 | [授权与工具接入回归](../../tests/test_agent_authorization.py)、[工具访问授权回归](../../tests/test_tool_access_authorization.py)、运行时全套 |
| SR-AC13 | 人物关系至少四种说法在可容纳窗口首批命中读取链、发现申请为零且来源/范围正确 | 通过 | [小窗口固定夹具](skill-readiness-routing/small-window-readiness.json)：四种表述，12k 窗口，首批 3588/3600 tokens，0 次发现；[Service E2E](skill-readiness-routing/agent-service-e2e.json) |
| SR-AC14 | 时间顺序与伏笔同样命中；“只查别改”不声明或执行写能力 | 通过 | [首批读取测试](../../tests/agent_runtime/test_read_first_batch_readiness.py)、[小窗口测量](skill-readiness-routing/small-window-readiness.json) |
| SR-AC15 | 可容纳的小窗口优先必要读取链，schema 与完整请求均合规，不全量预加载 | 通过 | [小窗口测量](skill-readiness-routing/small-window-readiness.json)：12k 窗口请求估算 10585/12000；声明 22 项，少于注册全集 |
| SR-AC16 | 放不下时诚实报告 capacity 限制，不重复相同申请、不超窗、不伪造成功 | 通过 | [小窗口容量负控](skill-readiness-routing/small-window-readiness.json)：10k 窗口关系组标记 `capacity_limit`，完整请求仍在预算内；发现回归与运行时全套 |
| SR-AC17 | 漏选后同一 turn 内发现→下一批读取→回答；无第二次作者消息/只读批准，发现不调用 Jev | 通过 | [统一发现回归](../../tests/agent_runtime/test_unified_discovery.py)、[工具发现回归](../../tests/agent_runtime/test_tool_discovery.py)、[运行时全套](../../tests/agent_runtime) |
| SR-AC18 | 规则/决策四策略既有调用计数与回退保持；推荐不改变 discoverable 集合或批准矩阵 | 通过 | [路由与语义回归](../../tests/agent_runtime/test_first_batch_recommendation.py)、[语义路由回归](../../tests/agent_runtime/test_tool_semantic_router.py)、[SR05 矩阵](skill-readiness-routing/authorization-matrix-sr05.json) |
| SR-AC19 | 固定夹具修前/后指标齐全可比，请求、发现、工具执行从真实链路分别计数 | 部分 | [小窗口前后数据](skill-readiness-routing/small-window-readiness.json)、[当前 Service 计数](skill-readiness-routing/agent-service-e2e.json)；SR00 技能反例来自既有诊断记录，尚无完全同构的修前 Service/provider 计数快照 |
| SR-AC20 | 生产 AgentService 经已安装 Harness 的正文与查阅端到端通过，不只测 helper/拼提示词 | 通过 | [Service E2E 测试](../../tests/test_skill_readiness_agent_service.py)、[实测计数](skill-readiness-routing/agent-service-e2e.json)，10 个定向回归 passed |
| SR-AC21 | 原 R-SA01/02/03 与真实调用后进程退出反例持续通过，UI 行为不回退 | 部分 | SA/预算独立探针 8 passed；[UI 恢复记录](ui-restoration-2026-10-18.md) 的前端 1637/21 与原快照一致。当前浏览器子集 8 passed/8 failed，失败为 `capability-status` 搜索框严格定位器歧义 |
| SR-AC22 | 干净安装布局可列出并加载内置技能，不依赖本机 checkout 或原 stash | 通过 | [独立 wheel 安装证明](skill-readiness-routing/skill-package-install-proof.json)：15/15 list/load、86 个资源摘要一致 |
| SR-AC23 | 聚焦、影响、完整门禁按当前 node 对比冻结基线；未跑/环境阻塞如实列出且无新增失败 | 部分 | [当前全量 Python 复跑](skill-readiness-routing/python-validation.json)：4780 passed/38 failed/19 skipped/1 deselected；已知挂起节点按方案排除，仍未达到全绿；工具契约预期与失败后重试清单问题已修复并在 57 项聚焦复验中通过。前端 1637 passed/21 failed 与恢复基线一致；浏览器子集 8 passed/8 failed。 |
| SR-AC24 | 三项修复分别有真实证据；不声称整个 HA、性能、真实模型质量通过；UI 与未提交成果保留 | 通过 | 技能、授权、路由各有独立 E2E/矩阵/容量证据；未运行真实 Provider/Jev canary，未改 UI 源码，未提交或推送；[工作树保护核对](skill-readiness-routing/working-tree-preservation.json) |
