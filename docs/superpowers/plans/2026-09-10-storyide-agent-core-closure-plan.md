# StoryIDE Agent 核心收口实施计划

对应 Spec：`docs/superpowers/specs/2026-09-10-storyide-agent-core-closure-spec.md`

状态：实施中

## 阶段 0：冻结范围和建立回归基线

- 只修改 Agent、编辑器上下文、任务展示、Task Dock、主题和初始化性能相关代码。
- 先运行 Python、前端单测、类型检查、构建和浏览器回归。
- 补充本次审计暴露的失败测试，确认测试先失败再实现。

## 阶段 1：Agent 工作流和任务状态

- 在 `AgentService` 增加 `plan_workflow`，统一输出 workflow 元数据。
- 生成类工具统一返回 workflow stage、next actions、run 状态和 context manifest。
- 增加 Agent run cancel/retry façade，复用 `NarrativeStore`。
- 前端加入统一 workflow/result adapter，展示方向、大纲、草稿、finding 和任务结果。
- 修复 retry 使用错误参数的问题，并增加 cancel、unknown 和 stale UI。

验收：Agent 能保存可继续计划；每种生成结果都能在同一会话中查看。

## 阶段 2：上下文来源定位和作者确认

- 统一 `path`、`source_id` 和 `type` 的来源 DTO。
- 前端按来源类型打开文档或故事对象，无路径时显示不可定位状态。
- 确认卡片显示目标、revision、风险和当前动作。
- 补充来源点击、revision stale 和确认取消的浏览器测试。

验收：Agent 给出的每个可定位来源都能回到正确位置。

## 阶段 3：删除旧 Director 表面

- Task Dock 改为纯摘要状态，不再显示 Director 切换按钮。
- 删除 `story-task-dock-director` 完整旧表单。
- 删除仅被旧 Director 使用的状态和方法，保留必要的共享 delivery/task 适配器。
- 编辑器按钮和 Agent 快捷操作全部指向同一个 Agent 会话。

验收：全仓库只保留 Agent 作为叙事生成入口，Task Dock 不再有第二套工作流。

## 阶段 4：可访问性、主题和响应式

- 实现 Agent focus trap、背景 inert 和 Escape 恢复。
- 移除 Agent 循环模板中的固定 id，缩小 live region。
- 将关键操作尺寸统一到 44px，修复移动端屏幕外元素的可聚焦状态。
- 修复所有主题语义色对比度，并移除全局 `.text-white` 颜色覆盖。
- 删除或替换鼠标专属 inline hover，保留 keyboard focus-visible 状态。

验收：键盘、390px 移动端和全部主题自动检查通过。

## 阶段 5：初始化性能和最终验证

- 消除启动时重复实体请求。
- 保持 MathJax 和 vis-network 的按需加载。
- 记录首屏 API 请求基线和静态资源大小。
- 运行全量 Python、前端单测、类型检查、构建、浏览器回归、Compose 校验和 diff 检查。
- 更新 `docs/implementation/rebuild-progress.md`，只在所有验收项通过后标记完成。

## 完成定义

只有当 Spec 的 13 条验收标准全部有测试或运行时证据时，才允许将本阶段标记为完成。若平台能力缺失，例如 Tauri 源码目录不存在，必须继续保留明确的环境边界，不能伪装成已验证。
