# StoryIDE 工具衔接

工具名称表示可用路径，不代表当前批次已声明或技能授予权限。参数以当前工具 schema 为准，使用服务器返回的 ID、版本和作用域，不猜章节 ID。

| 工作 | 现有路径 | 注意事项 |
|---|---|---|
| 定位项目与章节 | `get_current_context`、`get_story_project`、`list_story_chapters` | 限当前项目与允许知识范围 |
| 阅读正文与事实 | `read_chapter`、`search_story`、`search_story_context`，再按需读取实体、事实、关系、伏笔详情 | 搜索命中是定位线索；证据不足不补造事实 |
| 读取规划 | `read_blueprint` | 作用域为 `book` 或 `chapter:<id>`，检查采用与候选的区别；读 `chapter:<id>` 会返回 `predecessor_handoff` 与 `continuity_status`；`book` 只用于全书层面规划 |
| 保存蓝图提案 | `stage_blueprint_proposal` | 原样绑定刚读取的目标指纹/版本；章节蓝图支持可选 `continuity`；仅暂存，不自动采用；章节蓝图必须用 `chapter:<id>` |
| 写入现有正文 | `write_chapter` | 本轮重新读全文，传完整 Markdown 与观察到的版本，由宿主预览、授权、提交 |
| 新建/管理章节 | `manage_chapter` | 沿现有章节生命周期，不直接写规范文件 |
| 作者要求创建或更新资料 | 相应 `write_entity_change`、`write_relationship_change`、`write_fact_change`、`write_thread_change` 等 | ask/auto/full 由网关判断；auto 中明确请求的普通结构化资料不另加审批 |
| 作者只要资料候选 | 对应 `stage_*_change` 工具（仅在要求保存候选时） | 不把一般创作建议或正文草稿都变成待审实体 |
| 采用已暂存资料 | `list_pending_proposals` 后 `apply_story_proposals` | 只采用当前明确授权的具体提案；蓝图采用不走此路径 |

对话中的草稿不等于正典；正文完成、资料变更与 Story Commit 以宿主返回结果为准。若作者只要提案/不要入库/不要写，保留该约束。批准已过期、版本已变化时重新预览，不把技能名、模式名称或模型判断当作批准凭据。

全书蓝图（`scope_key: "book"`）只写全书层面的前提、主题、梗概、整体结构、风格、作者备注、引用、故事线规划和章节备注。逐章的目的、目标、方向、大纲节拍、冲突与情绪必须写到对应章节的蓝图（`scope_key: "chapter:<id>"`），不要塞进全书蓝图的 `structure` 或 `chapter_notes`。写章节蓝图前先用 `list_story_chapters` 确认章节存在；章节不存在时用 `manage_chapter` 创建缺失章节（按工具正常的预览/确认流程；当前批次没有该工具时先用 `request_tool_capabilities` 申请 `chapter.edit`），再逐章暂存章节蓝图提案，不要用全书蓝图代替章节蓝图。

不创建 `_tracking-state.json`、`.active-book` 或第二份作者记忆；不运行上游 `storyctl.py` / `tracking_commit.py`。作者的长期偏好沿已有项目记忆工具和确认机制处理，当前临时要求只用于当前任务。
