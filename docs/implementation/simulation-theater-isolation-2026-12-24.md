# 推演剧场与普通群聊隔离（2026-12-24）

## 决定

推演剧场保留独立页面，不并入普通群聊。两者交互模型不同：

- 普通群聊：作者消息驱动，位于现有 Agent 对话页，最多 3 轮 / 10 次调用，没有自动运行、导演控制、回退、收敛草案。
- 推演剧场：自动拓扑驱动，保留单步/连续推演、取消、导演干预、回退、私有/导演视角、团队预设、收敛草案与送交主 Agent。

但房间范围必须隔离。此前剧场拉取全部 `simulations` 房间，导致 `group_chat` 和 `collaboration` 房间也出现在剧场；新建面板还提供「作者群聊」「多智能体协作」模式。后端 `GROUP_CHAT_MODES = {"group_chat", "collaboration"}` 已把两者视为作者消息驱动，`step`/`run` 会返回 `group_chat_requires_message`，所以剧场里的这些模式实际上不能自动推进。

## 改动

- `frontend/src/features/simulation/SimulationStageWorkspace.tsx`
  - 房间列表只保留 `(room_mode ?? 'simulation') === 'simulation'` 的房间；`initialGroupId` 指向非 simulation 房间时不会进入剧场。
  - 读取当前房间时也校验 `room_mode`，非 simulation 房间不设置 `activeRoom` 或事件。
  - 新建推演室固定 `room_mode: 'simulation'`，移除「群聊模式」选择器及「作者群聊」「多智能体协作」选项。
  - 移除群聊发送、重试、停止分支及 `sendGroupChatMessage` / `retryGroupChatMessage` / `stopGroupChat` 引用；底部只保留导演干预、推进下一回合、连续推演、取消。
  - 收敛检查栏只保留 simulation 的「提炼节拍」、微节拍草案和「送交主 Agent 执笔」。
- `frontend/src/components/ui/ConversationPanel.tsx` 保持普通群聊列表包含 `group_chat` 与历史 `collaboration` 房间；普通群聊继续在现有 Agent 对话页打开。
- 后端合同未改：`simulation` 仍由剧场自动推进；`group_chat`/`collaboration` 仍由作者消息驱动。已有房间无需迁移，按模式各归其位。

## 验证

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend test -- --run src/features/simulation/SimulationStageWorkspace.test.tsx src/components/ui/ConversationPanel.groupChat.test.tsx src/components/ui/ConversationPanel.test.tsx` | **8 passed**；新增剧场隔离测试验证混合房间只显示 simulation、创建请求 `room_mode=simulation`、无群聊输入框；普通群聊测试验证 `group_chat` 与 `collaboration` 仍在对话侧栏 |
| `npm --prefix frontend run build` | 通过；postbuild map 检查通过，`dist/.src-digest.json` 已更新 |
| `cd frontend && node node_modules/@playwright/test/cli.js test browser-tests/simulation-theater-isolation.spec.ts --reporter=line` | **1 passed (4.5s)**：真实 API 创建 simulation + group_chat 房间；剧场只显示 simulation 房间、无群聊模式/输入框；通过剧场新建的房间为 `simulation`；普通群聊仍在对话页侧栏 |
| `cd frontend && node node_modules/@playwright/test/cli.js test browser-tests/group-chat.spec.ts --reporter=line` | **1 passed (6.3s)**，普通群聊浏览器回归通过 |
| 重启后真实服务 | PID **6471**；`/health` 为 `healthy`、`ui.built=true`、`code.stale=false`、摘要与磁盘一致；首页 200；真实 vault 的推演剧场房间选择器显示「暂无推演室」，不再出现原 `group_chat` 房间，群聊输入框数量为 0；新进程启动后日志无 ERROR |

全量前端单测在并发修改期间出现 6 个失败（`numeric-guard`、`scale-guard`、`PromptBar`、`AuthorizationModeControl`、`Timeline` 两项），均位于本轮未改动的文件；本轮聚焦测试与两条浏览器门禁通过。未修改或回退这些并发改动。
