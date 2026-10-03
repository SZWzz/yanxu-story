# 调查发现

## 现状

- `EntityDetailPanel` 的“更多”菜单是所有故事实体共用入口，当前只有局部图和来源文档。
- `DELETE /api/story/entities/{entity_id}` 已有 `confirm=true`、`expected_revision_id` 和可选 `expected_updated_at` 契约；后端删除作者 Markdown 资料块、关系/事实及其 Markdown 块，并从故事线成员中摘除实体。
- `story_entities_repository.delete_entity` 已在事务内保护仍有绑定规则的 world；world_rule 删除会移除 owner 行。
- 人物档案、knower-side cognition、viewer-side visibility grant 由外键级联；target-side `story_cognitions`、`story_disclosures`、`story_visibility_grants` 和 `story_assets` 是无外键的通用 `(record_type, record_id)` 引用，需要额外按项目清理。
- `story_assets.media_path` 指向 vault 的相对文件；媒体文件可能被 Markdown 正文或其他资料引用，删除实体时只删挂载行，不删除文件。
- 现有 `_delete_story_record_impl` 在删除关系/事实之后才调用 `store.delete_entity`；若目标是仍被规则绑定的 world，会晚于副作用才拒绝。必须前置验证，同时保留最终事务内的二次约束检查。
- 章节文本不是实体关联表；整实体删除不能改写章节正文。
- 结构化引用清理还应覆盖删除时一并移除的 relationship/fact ID。visibility grant 仅允许指向 fact/relationship；`story_disclosures.audience` 也可能引用被删人物。这些都必须在各记录自身删除事务里清理，而不能只在 entity 行里删直接目标引用。

## RED 验证

- `test_deleting_an_entity_cleans_target_references_only_in_its_project_and_keeps_media`：真实失败，删除后 `story_cognitions` 仍留有指向目标实体的行。
- `test_world_delete_refusal_keeps_relationship_fact_and_markdown_untouched`：真实失败，绑定规则拒绝后 relationship 已先被删；明确了 preflight 的顺序回归。
- 首次运行曾被测试构造拦截（跨项目记录类型校验，以及规则归属返回值误用）；修正为直接构造隔离验证旁表行、重新读取规则实体后再运行。非产品 RED 已排除。

## 工作区

- 当前共享工作树保留了前序故事资料和后端拆分的未提交改动；继续在本目录实现，避免基于不含这些代码的干净 HEAD 覆盖当前工作。
- 不暂存、不提交；遵循项目领域单一职责约束。
