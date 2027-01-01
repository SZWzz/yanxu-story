# 规划用到的工具与授权

工具名表示可用路径，不代表当前批次已声明或技能授予权限。参数以当前 schema 为准；使用服务器返回的 ID、版本与作用域，不猜章节 ID。

| 规划工作 | 现有路径 | 注意 |
|---|---|---|
| 定位项目、章节与已采用的规划 | `get_current_context`、`get_story_project`、`list_story_chapters`、`read_blueprint` | 作用域为 `book` 或 `chapter:<id>`；读章节蓝图会同时返回 `predecessor_handoff` 与 `continuity_status`；候选取代不了当前采用版本 |
| 定位相关人物、事实、关系、伏笔 | `search_story` / `search_story_context`，再读详情 | 搜索命中是线索，不是证据 |
| 明确生成大纲或蓝图 | `stage_blueprint_proposal` | 绑定刚读到的目标版本，暂存待审提案。只生成全书大纲时只改 `structure`，本章大纲只改 `outline`。完整章节蓝图可按需包含 `continuity`（`entry_state`/`exit_state`/`inherits_from`/`transition_mode`/`transition_note`） |
| 选定全书设定 | `read_blueprint`、`stage_blueprint_proposal` | 按本轮范围提交变化。前提、梗概、主题、备注分别用 `premise`、`synopsis`、`themes`、`author_notes`。文风用 `style_requirements` 与 `style_profile`，参考专名用 `reference_isolation`。声音卡用 `character_voice_cards`，只认核实的 `entity_id`。不要提交未改字段、空值或猜测的 ID。 |
| 作者明确要求建章 | `manage_chapter` | 提案不自动建章。先问清目标，按正常预览和授权流程创建，工具未声明时可申请 `chapter.edit` |
| 作者明确要求保存成资料 | `write_entity_change`、`write_relationship_change`、`write_fact_change`、`write_thread_change` | 沿用 ask/auto/full；只有要候选才用对应 `stage_*_change` |
| 作者明确要求写整章 | 先交 `story-plot`，确认后交 `story-write` | 规划入口不调用 `write_chapter`。讨论或局部试写只在对话中回复，不暂存 |

对话中的“方向可以”“按这个来”只确认讨论的方向。只有作者在界面中明确采用，提案才成为当前版本。按回执返回的链接引导作者审阅，不另设第二道泛化确认。工具失败、版本冲突、取消或结果未知时分别说明，不把失败或候选当已保存。不创建 `_tracking-state.json`、`.active-book` 或第二份作者记忆。
