# M04-C 确认快照与修稿候选设计

日期：2026-10-01。状态：作者已在本任务中选择复用 narrative run 的推荐方案；以下技术设计承接 [M 实施计划 §7](../plans/2026-09-30-todo-implementation-plan.md)。

## 目标与边界

作者从 fresh 的章节审稿报告中选择目标/发现、补充逐项备注和整体改写要求，然后明确确认生成修稿。确认后，系统必须固定审稿报告身份、章节版本、目标版本、正文 hash、所选内容及作者文本；任务只消费这份固定输入并生成可查看、可拒绝或另行应用的 draft candidate。任何步骤都不能直接改写章节正文。

沿用 `narrative_runs` 的 project-scoped durable job 与 `draft_candidates`，不新增 schema。通用 story proposals 的 `accepted` 状态会进入正典变更提交流程，因此不用于章节修稿确认。

## 确认快照

项目限定的确认操作以 report run ID 为来源。服务端重读 report run 和章节，要求 report 属于当前项目、类型为 review、已成功且确认时仍 fresh；请求中的 report ID、规范化 report fingerprint、chapter ID 与当前投影一致。最新报告投影提供这个 fingerprint。目标状态、发现、引文和 offset 由服务端的持久报告重建，不信任客户端重传的报告正文。所选项必须属于该报告；选择为空时明确拒绝，不调用 Provider。

持久 run input 中的版本化 `chapter_review_snapshot` 固定：

- report run ID 与规范化报告 fingerprint；
- chapter ID、chapter revision ID、目标清单 fingerprint 和正文 hash；
- 精确的源章节正文，用来重试前核对版本并作为修稿输入；
- 每个所选目标/发现的稳定键、原始报告内容、证据和作者备注；
- 作者整体改写要求、确认请求 idempotency key 和服务端确认时间。

整体序列化 UTF-8 输入受 512 KiB 上限约束；不得静默截断。超限或缺少精确来源时拒绝确认并解释原因。

## 执行、并发与恢复

专用 project-scoped API 从 report ID 创建 draft narrative run。客户端提供稳定 idempotency key；服务器先按 key 查找既有确认：相同 key 和相同请求 fingerprint 返回同一 run（即使来源在确认后已 stale，也返回真实既有状态），相同 key 搭配不同请求返回冲突。新确认才进行 freshness 校验；如 report 已被更新的 review run 取代，或 report/source 已 stale，则拒绝。run 与 durable job 的创建和关联须在同一 SQLite 写事务中完成，使 worker 看不到尚未关联 report snapshot 的排队任务。确认成功后 run 永远保留原 report ID 与其报告 fingerprint，后续出现新报告不得替换确认输入。

Provider prompt 从持久确认快照构造，只使用该版本正文、固定报告项、作者选择/备注和审稿时冻结的报告上下文。worker 在 Provider 前再次核对章节 revision、正文 hash、目标 fingerprint 以及报告行的持久 fingerprint；生成后、报告成功前再核对来源。来源变更时以明确 stale 状态结束，不得将旧结果作为成功候选。

成功结果通过现有 draft candidate owner 暂存，candidate 关联 narrative run，进而可追溯到 report ID。候选创建对同一个 run 幂等；失败、取消、outcome_unknown 或 stale run 均不可产生候选。按 report run ID 的 project-scoped 查询可恢复最新确认 run 状态和其已生成候选；不把列表为空、请求失败或 outcome_unknown 显示为成功。现有 candidate apply gate 保持独立，M04-C 不触发它。

## 界面与错误状态

报告卡增加明确的“确认并生成修稿”动作。发送时显示 queued/running/failed/canceled/outcome_unknown/stale 等服务端真实状态；成功后可打开 candidate。选项和作者文本在确认请求开始前仍是本地草稿；服务端接受确认后以 durable run 为准，刷新后由服务端恢复状态。若确认响应未知，使用原 idempotency key 查询/重试，不生成第二条任务。

服务端验证报告变更、章节版本冲突、空选择、尺寸超限、跨项目 report ID、重复 key 异参及取消/迟到结果。界面逐项说明可恢复动作，不回退为“已成功”。

## 验收

红测覆盖计划要求的正文变化、确认时 report 更替、确认后 report 更替但快照不漂移、重复提交、取消、刷新/重启、跨项目引用、空选择和候选应用隔离。重点验证：同 idempotency key 不会重复 run，异参复用会冲突；并发/重放下 run 与 job 仍一对一；source 变更不会调用 Provider 或暂存旧 candidate；候选可反查 report/run/source revision；非成功状态不伪装成功。无 schema 变化因此不新增迁移，但仍检查现有 project backup、restore 和删除是否完整涵盖两个 owner。
