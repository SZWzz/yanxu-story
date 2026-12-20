# 旧前端 UI 测试归档（2026-09-21，T19 第 3 步）

`story-ui.legacy.py`（原 `tests/test_story_ui.py`，27 项）断言的是**已被删除的旧 SPA 实现**：
`frontend/app.js`、`frontend/story-entity-picker.js`，以及旧 `frontend/index.html` 里的 Alpine 模板
（`id="…"`、`x-show`、`x-model`、`:aria-label="t('…')"`）。`1696b16` 随「React 重写计划作废」删掉了整棵
`frontend/`，此后这 26 项一直在 Python 基线里红着（分布 `26/6/1`，18 个任务全程带着跑）。

0.4.0 的门禁写着「发布无旧前端文件依赖」，所以这些断言不能继续当"基线红"带着：**逐条给出处置**（下表），
不批量删了当无事发生。规则本身有效的，指明现在由谁守；只属于旧模板的，随模板一起归档；对应作者裁定
"本版不做/后置"的，指向 coverage 的待办而不是伪造一条新断言。

归档文件名不带 `test_` 前缀（`story-ui.legacy.py`），否则 pytest 会从 rootdir 一路收上去；
放在 `docs/` 下而不是 `tests/` 里，也是为了让人一眼看出它已经不是活测试。文件内容与迁移前逐字一致（`sha256` 记在 progress）。

## 逐条处置

| 旧用例 | 它真正钉的规则 | 现在的承接位置 |
| --- | --- | --- |
| `test_story_task_dock_is_a_collapsible_status_surface` | 侧栏可折叠 + 任务区是个状态面（不是第二套审阅队列） | 形状：`frontend/src/shell/ProjectShell.test.tsx`、`browser-tests/layout.spec.ts`（1600×900 / 700×900 真实几何）。旧 id `story-task-dock` 本身不迁移：任务坞是作者裁定「本版未承接」项（coverage §2.3） |
| `test_story_chapter_status_labels_exist_in_all_builtin_locales` | 章节状态标签在两套真语言包里必须存在 | **迁移**到 `tests/test_product_copy_gates.py`，并按实测收紧成"12 套里只有 zh-CN(757)/en-US(751) 带 story 段，其余 10 套整段缺失，这个缺失必须被写明" |
| `test_story_project_entry_and_workflow_tools_have_current_workspace_surfaces` | 项目入口与工作流工具在同一个工作区里 | `tests/test_project_entry.py`（真实项目入口/认领）+ `frontend/src/features/agent/Composer.test.tsx`（三种工作流四段控件） |
| `test_story_tools_remove_the_redundant_review_gate_and_keep_commit_history_visible` | 不再设第二道审阅队列；提交历史可见 | 审阅队列那半边由 `tests/test_agent_authorization.py` + `tests/test_review_api.py` 守；**"commit 历史在新界面里可见"未承接**（proposals/audits 只读面是 §5 待办） |
| `test_agent_surface_exposes_authorization_modes_without_a_second_review_queue` | 授权模式在对话面上可见、可切，且没有第二队列 | `frontend/src/features/agent/*` 测试 + `tests/test_agent_authorization.py`；旧 id `agent-authorization-mode` 不迁移 |
| `test_simplified_chinese_covers_story_surfaces_and_runtime_fallback` | 中文覆盖故事面文案；文案缺时有回退 | 文案半边**迁移**到 `tests/test_product_copy_gates.py`；`app.js` 的 `fallbackTranslations` 随实现消失——本版只交付中文，运行时不加载第二语言（i18n 结论见 coverage §2.3） |
| `test_031_project_session_and_settings_surface_are_explicit` | 项目/会话/设置三态要各自明说自己在哪一层 | `tests/test_agent_session_metadata.py`（会话元数据契约）+ `frontend/src/features/settings/SettingsPanel.test.tsx`（C-SE-01） |
| `test_031_settings_exposes_global_ai_and_rag_configuration` | 设置面板要同时暴露模型与 RAG 配置 | 模型配置半边：`SettingsPanel.test.tsx` + `tests/test_provider_credentials.py`；**RAG 卡片本版不承接**（§5：RAG/索引任务面板待作者定义） |
| `test_agent_uses_authorization_modes_instead_of_a_second_review_queue` | 同上（Agent 侧行为） | `tests/test_agent_authorization.py`、`tests/test_agent_capability_integration.py` |
| `test_agent_writes_chapters_in_conversation_instead_of_showing_draft_candidates` | 章节写在对话里完成，不立草稿候选队列 | 现行路径是"成果→diff→应用"：`tests/test_agent_artifacts_apply.py`（C-AR-11 十一个受控结果）+ `tests/test_agent_workflows.py`；旧 `draft_candidate` 面板不存在 |
| `test_agent_clears_stale_interaction_controls_after_terminal_events` | 终态之后不得留下可点的审批控件 | `frontend/src/features/agent/useAgentStream.test.tsx`、`frontend/src/domain/agentStream.test.ts`（实测含 `pending_interaction`） |
| `test_033_story_knowledge_layer_is_connected_to_the_current_workspace` | 设定/关系层与工作区连到同一份事实 | `tests/test_story_knowledge.py`、`tests/test_story_surfaces.py`（T18 第 1 步：设定写入进文档写入层）、`frontend/src/features/story/StoryPanel.test.tsx` |
| `test_story_map_has_one_ai_entry_and_keeps_provider_config_global` | 图谱只有一个 AI 入口；provider 配置全局 | 图谱/Story map 本版不承接（作者裁定后置，coverage §6.2）；"provider 配置全局"仍由 `tests/test_provider_credentials.py` 守 |
| `test_global_model_settings_auto_loads_context_window_for_selected_model` | 选模型自动带出 context window | **未承接**：模型目录与 `context_window_override` 界面挂在 T20 的真实 Provider 记录（T18 收口 §5 待办） |
| `test_global_model_settings_exposes_reasoning_effort_control` | 推理强度可选且值来自服务端 | `SettingsPanel.test.tsx` + contracts C-SE-01（`reasoning_effort_options` 由服务端 DTO 给） |
| `test_034_story_capabilities_are_entered_from_one_left_sidebar_panel` | 故事能力从同一个左栏进入 | `frontend/src/shell/ProjectShell.test.tsx` + `browser-tests/shell.spec.ts` |
| `test_035_sidebar_navigation_keeps_all_features_above_settings` | 设置项排在功能项之后（折叠态不得竖排） | `browser-tests/layout.spec.ts`（折叠文本 nowrap 守卫，T05 引入并做过变异验证） |
| `test_036_story_navigation_icons_have_distinct_semantic_shapes` | 导航图标语义形状互不相同 | 只属于旧 Icon Rail 的 SVG 清单；新前端是 iconoir 图标集，未再定义这条形状规则 → 归档即结论，如要恢复需作者先定义判据 |
| `test_037_editor_is_the_anchor_for_chapter_cards_and_agent_entry` | 编辑器是章节卡片与 Agent 入口的锚 | `frontend/src/components/editor/MarkdownEditor.test.tsx`、`browser-tests/editor.spec.ts`（10 万字真实输入） |
| `test_038_story_context_is_inline_to_the_chapter_editor_with_global_fallback` | 章节旁的故事上下文内联显示 | **未承接**（内联故事面 + 全局回退是新前端未做的界面之一，coverage §5） |
| `test_039_agent_surface_is_a_conversation_drawer_with_author_control` | 对话面可收起、作者控制写入 | `frontend/src/features/agent/Timeline.test.tsx`、`frontend/src/state/agent.test.ts`（对话所有者与可收起外壳由 `ProjectShell.test.tsx` 守）+ `tests/test_agent_authorization.py` |
| `test_agent_story_direction_question_is_author_facing` | "创作方向"提问面向作者而非系统自评 | `frontend/src/features/agent/Composer.test.tsx`（workflow 选择与后果说明）、`tests/test_agent_workflows.py` |
| `test_story_editor_points_to_agent_generated_direction_questions` | 编辑器要能指到 Agent 生成的方向提问 | 旧 `story_direction_empty` 标记随模板删除；现行入口是 composer 的三种任务 + 成果卡（`browser-tests/agent-workspace.spec.ts`） |
| `test_040_editor_exposes_draft_to_chapter_promotion` | 草稿可升级为章节 | 由"成果应用"承担：`tests/test_agent_artifacts_apply.py`、`browser-tests/artifacts.spec.ts`（写入唯一走 `DocumentService`，章节留版本链） |
| `test_053_settings_reranker_card_keeps_the_shared_two_column_width` | 重排器卡片与其它卡片同宽 | RAG/重排器卡片本版不承接（§5）；两栏宽度规则由 `browser-tests/layout.spec.ts` 在已承接面板上守 |
| `test_043_legacy_director_state_and_dead_methods_are_removed` | 旧导演态与死方法必须清掉 | 断言对象（`app.js` 里的旧导演状态机）已整体删除；活的那半（叙事导演服务）由 `tests/test_narrative_director.py` 守 |
| `test_story_editor_and_story_map_expose_contextual_accessible_names` | 行内操作按钮要带上下文可及名 | 规则仍有效，载体换了：`frontend/src/components/tree/DocumentTree.tsx`（8 处 `aria-label`）与 `frontend/browser-tests/*.spec.ts` 用 `getByLabel('搜索任务'/'创作要求'/…)` 实测；旧 `syntax-overlay`/`editor-view-switcher` 结构不迁移 |

## 一句话结论

26 条红项里没有一条是"产品规则丢了没人管"：**4 条**（i18n 与文案）已迁成现役断言并收紧，
**约 15 条**的活规则由本程序后续任务新建的测试守着（表内可核对到文件名），
**6 条**对应作者已裁定的"本版未承接/后置"面，
**1 条**（图标语义形状）只是旧实现的形状，归档即结论。
