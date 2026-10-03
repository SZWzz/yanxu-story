# 执行进度

## 2026-10-03

- 用户要求在当前实体详情“更多”菜单加入删除，并明确确认删除关联资料时“全部都删”。
- 只读核查了统一详情菜单、既有 revision/CAS API、Markdown/关系事实/故事线清理、世界归属保护，以及残留的 target-side cognition/disclosure/visibility/assets 引用。
- 设计选择：删除所有关联结构化引用和图片挂载记录；保留上传媒体文件及章节正文；world 有绑定规则时不自动删规则，继续拒绝删除。
- 已写设计说明、实施计划和任务 findings；两条聚焦后端测试按预期 RED 后，已实现项目范围内 target-side cognition/disclosure/visibility/assets 清理及世界规则 preflight，目前两条目标测试 GREEN（2 passed）。
- 扩展清理覆盖被一并删除的 relationship/fact 引用，并清理把该人物作为披露受众的记录；媒体文件在回归中按字节验证保留。
- 更大后端集合在 11 个通过后无新输出，等待 90 秒后中断；过程退出码 1、没有 pytest 汇总或错误诊断，视为当前环境下套件卡住，后续拆分为不触发 TestClient 的聚焦套件。
- 后端实现：新增 `story_entity_reference_repository`，项目限定清理 cognition/disclosure/visibility/assets；删除 entity 时清掉披露受众引用，删除依赖 relation/fact 时也在同一 SQLite transaction 清理它们的引用；world 预检在依赖快照/Markdown/关系事实写入前运行，最终事务仍保留规则归属二次检查。
- 后端聚焦回归：`.venv\Scripts\python.exe -m pytest -q tests/test_story_surfaces.py -k 'delet or rollback' tests/test_story_world_rule_ownership.py tests/test_story_entities_repository_split.py --basetemp=.scratch/story-delete-backend-focused` → 8 passed, 19 deselected。
- 前端实现：新增 `frontend/src/features/story/entity-deletion/EntityDeletionAction.tsx`；service 处理 DELETE 契约、world 保护拒绝、revision 冲突、授权失败、传输异常和未知结果；统一 `EntityDetailPanel` 只挂载此 feature，`StoryPanel` 成功后清选中项、刷新当前列表并恢复焦点。
- 前端删除回归：`npm --prefix frontend test -- story.test.ts EntityDeletionAction.test.tsx` → 97 passed；`npm --prefix frontend test -- StoryPanel.test.tsx -t 'returns to the refreshed project entity list after confirming deletion'` → 1 passed（其余由过滤器跳过）。
- 最终后端删除/归属/CAS/回滚聚焦命令（包括目标引用项目隔离、world 拒绝顺序、Markdown 回滚、规则归属、实体仓储、stale CAS 和并发线程成员）→ **21 passed**：

  ```powershell
  .venv\Scripts\python.exe -m pytest -q tests/test_story_surfaces.py::test_deleting_an_entity_cleans_target_references_only_in_its_project_and_keeps_media tests/test_story_surfaces.py::test_world_delete_refusal_keeps_relationship_fact_and_markdown_untouched tests/test_story_surfaces.py::test_deleting_a_character_removes_its_block_with_a_chapter_revision tests/test_story_surfaces.py::test_a_failed_delete_rollback_does_not_eat_a_concurrent_author_commit tests/test_story_surfaces.py::test_a_rollback_puts_the_chapter_back_on_its_revision_chain tests/test_story_surfaces.py::test_a_rollback_never_touches_a_document_it_did_not_write tests/test_story_world_rule_ownership.py tests/test_story_entities_repository_split.py tests/test_story_knowledge_cas.py::test_a_delete_with_a_stale_revision_expectation_is_blocked_in_sql tests/test_story_knowledge_cas.py::test_detaching_a_deleted_entity_from_a_thread_must_not_erase_a_concurrently_added_member --basetemp=.scratch/story-delete-final-backend
  ```
- `npm --prefix frontend run typecheck` → exit 0；`npm --prefix frontend run build` → exit 0，1818 modules，产出 1469.58 kB JS（gzip 450.69 kB），保留 Vite 的 >500 kB chunk 警告。
- `git diff --check` → exit 0，无 whitespace 错误；Git 输出了当前工作树 LF→CRLF 提示。
- 未在持久化的 8765 项目执行删除。全量 `StoryPanel.test.tsx` 有 7 个既存枚举展示断言失败及 8 个未处理异步错误；首个失败独立复现为测试期待英文 `friend` 而页面显示本地化“朋友”。较大后端 surface 集合运行 90 秒停留在 11 个进度点、无错误/汇总后中断；不作为通过结果。
