# 子任务预算终止与年龄结论复核（2026-10-19）

只读复核：未调用真实模型，未重试任务，未修改故事资料。项目 default；child_run_id=child_74ee979d0cb8428382e0b9b640f79eb9。

## 已确认的执行事实

SQLite mode=ro 读取子运行、attempt 与根预算：budget_requested=3、budget_used=3、终态 failed、error_code=usage_limit_exceeded；attempt usage.model_requests 与 charged_requests 均为 3。根任务预算 limit_amount=48、used=6、outstanding_reserved=0，当前剩余额度 42。是单孩子的运行次数边界，不能解释为服务商限频、冷却或根任务余额耗尽。

保留下来的第一次 assistant 请求为 toolUse，收到真实 Provider usage，并调用 read_blueprint / get_story_rules / list_story_chapters / list_story_entities / list_story_facts；可见的前几条工具结果成功。没有独立分析结论，不能称整项核查交付成功。

## 发现的两个工程缺口

1. 子工具集只有 get_story_entity、get_story_rules、list_story_chapters、list_story_entities、list_story_facts、read_blueprint。get_story_rules 返回截断结果，标记原长 88060 字符、head 16000 字符并给出 artifact_ref，但孩子没有 artifact.read。范围缩小后的工具集合遗漏了结果读回依赖。这是独立缺陷；现有证据不够断言它就是三轮耗尽的唯一原因。建议按已有范围/身份为结果读取补齐最小依赖，不放开工作区原始文件，也不绕开网关。
2. attempt.history_json 被 backend/agent_store.py#AgentStore.complete_child_attempt 用 bounded_value(list(history), 48000) 截断。实际只剩 7 条消息，最后一条 list_story_entities 的结果与结构已被裁掉；后续两轮不在保存的历史中。相同裁剪存在于 record_child_attempt_checkpoint。不能据此编造第二、三轮的具体行为。建议完整持久归档并以有界窗口引用展示，不删除用于故障审计的后续轮次。

终止机制：backend/agent_child_runner.py#ReadonlyChildRunner._run_child 将获批请求额度作为 max_turns；backend/agent_runtime/runner.py#CoreHarness._finish 在达到次数且没有最终文本时返回 usage_limit_exceeded。当前策略每个孩子最多 4 次，申请更多不代表会实际获批更多。需要在根总预算约束内明确实际额度、任务工作量与临近耗尽时的缺项/部分结果交付，不能无账本追加请求。

## 年龄推断复核

作者提供的回复声称“只改蓝图十四岁→十三岁，就统一十七岁”，这个推断不成立。当前只读核对原文：

- data/世界.md：南陵城写“十三岁入丹药铺”“熬过五年”；修真境界体系写“十三岁入丹药铺”“十七岁（入铺第五年）”。另有“五年卡炼气三层”的条目。
- data/人物.md：顾宁简介明确写“十三岁入铺，十七岁、入铺第五年”。
- 子任务实际 read_blueprint 的保存结果：premise 写“十四岁入铺，五年过去”。

“入铺第五年”与“已过去/熬过五年”不等同。若希望人物维持十七岁和十三岁入铺，还要核对经过时长的措辞与年龄口径；仅将蓝图十四改十三，仍会留下十三岁+五年过去与十七岁的张力。不能以多数条目自动裁定正典，更不能在未核人物、章节后承诺“只改一处”。本复核不选择作者最终岁数，也不修改任何正典。
