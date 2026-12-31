# 正文审读点名与创作输入框核查

2026-12-31

## 作者操作与结果

- 取消本轮最后一位点名助手时，选择器自动回到「按需」，不再显示或发起默认两人分工。输入框内明确要求点名或多人协作依旧交给服务端解析。主动选择「指定协作」按专长补位、指定人数和独立推演保持原行为。
- 名单明确显示审读专家或项目助手已停用、会话角色已移除时，作者可以在原位置取消选择。人物扮演者不再列为协作候选。读取失败单独提示可重试。
- 确认失效后，收起菜单仍有提醒。可重新选择、取消邀请或改为「仅主执笔」，保留输入内容。前端仅使用已返回的名单，不为每次发送增加一次查询。服务端负责提交时的资格校验。
- 已绑定目标的正文审读邀请随原章或指定文档保留。改选目标、切至不支持协作的工作流或加选其他人时，不会把原邀请带到新目标。回原目标可继续，切会话则清除本轮偏好。
- 发送按钮、回车和「中止并改发」遵守相同限制。普通中止、已有待确认提交的恢复流程保留原逻辑。

## 验证

测试位于 `frontend/src/features/agent/Composer.test.tsx` 的「一次创作请求的协作范围」分组。

1. 首次运行 `npm --prefix frontend test -- src/features/agent/Composer.test.tsx -t '取消最后一位|重新读取后专家|正文点名后|指定协作里的停用'`，6 个用例按预期失败，修复后通过。
2. 增加「切换文档后加选」时复现「中止并改发」错误恢复可用。保留原审读目标后通过。补测切到续写、切会话和草稿隔离，共 8 个新增用例通过。
3. `npm --prefix frontend test -- src/features/agent/Composer.test.tsx src/state/creativeTeam.test.ts src/features/agent/KnowledgeScopePicker.test.tsx src/components/ui/PromptBar.test.tsx src/design --maxWorkers=3` 通过 15 个文件、248 个用例。
4. 在 `frontend/` 运行 `node_modules/.bin/eslint src/features/agent/{Composer.tsx,CreativeTeamPicker.tsx,Composer.test.tsx}`、`npm run typecheck`，均通过。

此次前端核查使用组件测试及模拟接口，未启动浏览器、构建、真实库或模型调用。构建和端到端验收由主任务汇总。
