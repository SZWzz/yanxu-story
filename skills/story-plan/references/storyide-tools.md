# 规划用到的工具与授权

工具名表示可用路径，不代表当前批次已声明或技能授予权限。参数以当前 schema 为准；使用服务器返回的 ID、版本与作用域，不猜章节 ID。

| 规划工作 | 现有路径 | 注意 |
|---|---|---|
| 定位项目、章节与已采用的规划 | `get_current_context`、`get_story_project`、`list_story_chapters`、`read_blueprint` | 作用域为 `book` 或 `chapter:<id>`；读章节蓝图会同时返回 `predecessor_handoff` 与 `continuity_status`；候选取代不了当前采用版本 |
| 定位相关人物、事实、关系、伏笔 | `search_story` / `search_story_context`，再读详情 | 搜索命中是线索，不是证据 |
| 保存蓝图提案 | `stage_blueprint_proposal` | 绑定刚读到的目标版本；章节蓝图支持可选 `continuity`（`entry_state`/`exit_state`/`inherits_from`/`transition_mode`/`transition_note`）；只暂存，作者在蓝图界面采用；章节蓝图必须用 `chapter:<id>` |
| 新建缺失章节 | `manage_chapter` | 按正常预览/授权流程；不存在章节时先建再写它的章纲 |
| 作者明确要求保存成资料 | `write_entity_change`、`write_relationship_change`、`write_fact_change`、`write_thread_change` | 沿用 ask/auto/full；只有要候选才用对应 `stage_*_change` |
| 作者明确要求开始写正文 | 交 `story-write` | 规划入口不调用 `write_chapter` |

对话里的提案不等于正典。作者的“方向可以”“按这个来”不等于采用了一份尚未展示的蓝图；采用以作者在蓝图界面的确认为准，不另设第二道泛化确认。工具失败、版本冲突、取消或结果未知时分别说明，不把失败或候选当已保存。不创建 `_tracking-state.json`、`.active-book` 或第二份作者记忆。
