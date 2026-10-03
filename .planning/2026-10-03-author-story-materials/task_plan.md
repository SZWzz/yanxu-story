# 作者故事资料完善：执行计划

## 目标

先完成 `docs/superpowers/plans/` 中可审阅的实施计划，再沿该计划改善人物结构化设定、世界规则归属、自定义关系类型以及章节时点/原文依据的作者体验；严格按领域职责拆模块。

## 阶段

1. **源码与仓库现状复核**（完成）：核对活动计划索引、DEVELOPMENT 最新记录、关系/实体/时点存储模块、Markdown 两端 adapter 和当前未提交 WIP；证据已记入 `findings.md`。
2. **写规范和实施计划**（完成）：新增设计说明与四阶段实施计划，接入 TODO-016 和计划索引；计划定义了数据契约、专责文件、接口、兼容策略与验收条件。
3. **阶段 A：项目关系类型目录**（完成）：项目隔离 CRUD、端点类型校验、独立管理器与 Markdown label 映射均已实现；最终关系目录后端聚焦用例 6 项通过。
4. **阶段 B：世界规则归属**（完成）：专用 owner 表/API/选择器与 Markdown 字段均已实现，不复用普通关系登记；最终归属后端聚焦用例 5 项通过。
5. **阶段 C：人物结构化档案**（完成）：独立 schema/repository/sync/editor，保留旧 summary；后端 7 项通过。
6. **阶段 D：故事时点/依据投影**（完成）：只读组合既有关系阶段、故事线事件、事实与证据；后端 3 项通过，浏览器交互/响应式门 1 项通过。
7. **文档与最终验收**（完成）：DEV-010–014、计划、TODO-016 与 findings/progress 已同步；代码审查发现的关系校验/世界规则同步职责泄漏和非法集合 `TypeError` 已按红绿测试修复。领域回归 171 项、前端聚焦 61 项、typecheck/build、隔离浏览器用例均通过。文档锚点 exit 0（715 OK、404 无从判断、1729 上游不可核对），`git diff --check` exit 0；8765 重启后 OpenAPI 200 并确认 profile/timeline 路由已加载。完整 `tests/test_story_api.py` 未运行，原因记在开发档案；关系目录/世界绑定未额外 live 手工复核。

## 模块边界硬约束

- 不把自定义关系类型目录塞入 `story_state_base.py` 常量或实体 metadata。
- 不把世界规则归属伪装成普通作者关系；归属字段/服务和通用关系服务职责分开。
- 人物常用字段由独立 schema/editor 管理；事实、关系、事件、认知、披露仍归原领域服务。
- Markdown source mapping/synchronization 保持独立 adapter；HTTP router 仅解析请求、鉴权范围和调用领域服务。
- StoryPanel 与 EntityDetailPanel 仅做区域组合、状态连接；新领域逻辑不继续堆到大组件。
- 既有关系 ID、实体 ID、Markdown 内容、历史版本、来源和 author-controlled proposal 流程必须兼容。

## 错误/阻塞记录

| 情况 | 处理 |
| --- | --- |
| 当前工作树包含其他未提交改动 | 保留，不使用破坏性 Git 命令，仅修改计划明确列出的目标文件 |
