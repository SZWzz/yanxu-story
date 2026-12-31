# Agent 宿主层设计评审与修复

2026-12-30

## 结论

保留现有宿主与 Harness 分工。应用运行时持有各资料库的服务和共享 MCP 资源。服务负责项目、任务、审批、租约及持久化。Harness 负责模型循环和暂停续跑协议。模型可见的工具清单由声明计划生成，实际调用还需经宿主网关检查当前授权和审批。搜索和加载不会增加授权。

本轮沿会话提交、排队、执行、等待作者、恢复、子任务、退出逐段检查。风险集中在几个对象跨阶段使用时丢失了身份信息。相同的回合 ID 可以存在于不同项目。同一回合可以多次暂停。同一工具会在重试时再次出现。只拿其中一个 ID 查缓存、审批或回执，都可能对上另一条记录。

## 修复与验证依据

| 影响 | 已复现的问题 | 处理与回归用例 |
| --- | --- | --- |
| 项目隔离 | 两个临时项目同名回合相互阻塞，取消后另一个项目收到了信号。同名子任务进度也可串读。 | 回合、计划、进度和令牌都带项目标识。见 `backend/agent_task_host.py#AgentTaskHost`、`tests/test_agent_task_host.py`、`tests/agent_runtime/test_host_child_scope_regression.py`。 |
| 资料库生命周期 | 已删除项目可沿缓存创建会话。回到旧资料库会创建第二个服务，先前的服务在关停时未被清理。 | 每次用库复核项目和数据库路径。按规范化根目录复用服务，退出时逐一关闭后再释放 MCP。后台调度遇到已删除项目只移除它的缓存，其他项目仍可运行。直接访问仍报项目不存在。见 `backend/agent_host.py#get_story_agent_service`、`backend/agent_service_lifecycle.py#_schedule_queued_attempts`、`tests/test_experimental_project_boundaries.py`。 |
| 作者审批 | 重交旧决定可能批准下一张卡。问题的答复、字符串形式的布尔值可能被当作批准。 | 请求中提供的标识必须指向同一项。多张卡要求标识。工具调用重新出预览时须指定交互 ID，或调用 ID 和当前版本。首次单卡保留便捷提交。仅接受审批类型与布尔决定，精确重发不触发新审批。见 `backend/agent_interaction_host.py#resolve_pending_decision`、`tests/agent_runtime/test_host_approval_integrity.py`、`tests/agent_runtime/test_host_lifecycle_regression.py`。 |
| 授权收紧 | 从 full 切换到 ask 或 auto 时，移除命令工具跳过了部分恢复校验。其他工具的参数、执行契约或 MCP 绑定变化可能被忽略。 | 用定义元数据验证暂停时的原始集合，再按当前授权缩小清单。二次暂停保存新一轮的清单和运行标识。见 `backend/agent_runtime/checkpoint.py#tools_fingerprint_for_definitions`、`tests/test_authorization_mode_live.py`。 |
| 执行回执 | 观察操作和执行准入核对的字段不同。历史中被核实为未执行的操作可能计入成功。 | 对同一调用复核项目、会话上下文、回合、操作 ID、工具名、调用 ID 和原始参数摘要，允许续跑更换执行尝试。核对结果、写入屏障和历史迁移共用一套判定。见 `backend/agent_runtime/harness_ports.py#_lookup_operation`、`backend/agent_store_util.py#operation_effect`、`tests/agent_runtime/test_host_ledger_recovery.py`、`tests/agent_runtime/test_history_codec.py`。 |
| 续跑上下文 | 拼装模型消息时只按调用 ID 选择操作，另一工具的审批、结果或不同参数的回执可能被复用。 | 复核账本操作的工具名和参数摘要，核对审批和历史结果的工具名。核对结论互相矛盾，或历史声称成功而账本证明未执行时，停止该批次的回放。见 `backend/agent_runtime/resume_messages.py#assemble_resume_messages`、`tests/agent_runtime/test_resume_batch_contract.py`。 |
| 取消与续跑 | 准备阶段被取消后仍持有租约或心跳。旧任务退出回调可重复调度新尝试。强制关停时同步工作线程未得到信号。 | 按原租约结算未入队提交。停止心跳。只消费一次排队记录。宽限期后先通知协作取消，再取消并等候协程。见 `backend/agent_service.py#_finish_canceled_submission`、`backend/agent_task_host.py#_stop_owned` 和生命周期用例。 |
| 子任务知识范围 | 章节视角变更后，已排队子任务可能读取另一角色知道的事实。续跑可引用错误会话的归档或已撤销的资料。 | 固定创建时的视角，排队和执行时复核来源会话、归档关系、范围指纹及当前资料权限。视角缺失和范围损坏均拒绝扩大读取。见 `backend/agent_child_policy.py#verified_child_scope`、`tests/agent_runtime/test_host_child_scope_regression.py`。 |

## 执行失败与恢复的边界

- 新回合预加载时工具缺失或未授权，模型仍能使用剩下的工具、搜索、澄清或回答。真正调用时，拒绝只作用于相应调用。
- 已有审批的恢复必须能证明当前工具对应原预览。绑定冲突或无法验证时，停止该次不安全的恢复，不能拿旧批准执行新内容。
- 账本已证实执行才记为成功。已证实未执行时，回执表明没有产生效果，重试仍须通过网关。缺失或畸形的核对结论保留未知状态，阻止叠加写入。账本读取失败不会被解释成没有记录。

## 保留的约束

- 为保留切库前的在途任务，每个访问过的资料库会保留一个服务直至应用关停。大量切库会增加常驻资源。若需提前释放，应先证明没有任务、子运行、预算或提交租约仍在使用该服务。
- 旧版子任务若同时缺失范围和指纹，仍走兼容恢复。现有记录无法区分真正的旧格式与两个字段同时丢失。仅缺一项或内容不一致时会拒绝。此次没有引入数据库迁移。
- `backend/agent_service.py#_store` 仍同时负责取库、恢复租约、触发子任务和过期交互处理。后续拆分应保留首次访问和租约到期后的恢复能力。此次保留现有触发时机，避免新建第二个调度循环。

[分组回归命令和验证记录](../rebuild-progress.md)
