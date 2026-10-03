# 故事资料删除：执行计划

## 目标

在实体详情卡片“更多”菜单加入删除；删除所有指向该资料的结构化关联记录，并保持媒体文件和章节正文。

## 阶段

1. **现状与删除语义核查**（完成）：确认详情统一组件、现有 revision/CAS DELETE、关系/事实/Markdown/故事线清理和世界绑定保护；发现 cognition/disclosure/visibility/assets target-side 引用未清理。
2. **设计与计划**（完成）：用户确认“全部都删”；设计明确全量结构化引用清理、媒体字节和章节正文保留、世界仍绑定规则时拒绝删除；写入 spec 与 implementation plan。
3. **后端引用清理与顺序保护**（完成）：两条 RED 回归已按预期失败；专责 reference repository 已实现，entity/relationship/fact 删除在项目事务内清理引用，Markdown 删除前执行 world 规则预检；定向回归 8 passed。
4. **前端确认和菜单接线**（完成）：service、确认/取消、异常/未知结果、删除后列表刷新均先有 RED 测试；新增独立 `entity-deletion/` feature，详情只挂载，列表 owner 负责刷新与焦点恢复。
5. **验证与归档**（完成）：后端/前端聚焦回归、typecheck/build、差异检查和开发档案已更新。没有在持久化的 8765 作者数据上执行删除；确认交互和列表接线由组件/面板测试覆盖。

## 模块边界硬约束

- 删除规则和清理职责不得塞入 HTTP 路由、Store facade、通用 Markdown mapper 或大页面组件。
- 目标引用清理由独立 repository 执行并受单一项目范围限制；文件同步仍归 Markdown adapter；UI action 只处理确认和结果。
- 不删除 Markdown 章节正文或独立媒体文件；世界及其规则保持独立实体和明确归属约束。
