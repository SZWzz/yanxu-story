# 世界规则简介与结构化设定

## 背景

世界规则目前复用实体 `summary` 文本，编辑器却把它标成“规则范围、限制与例外”；同一详情页还显示通用关系、章节/故事线、事实、时点、知情披露和人物关联。这把规则本身、规则归属、规则应用与人物知识混在同一个资料视图中。作者批注要求把现有文本称为“简介”，并补上规则设定功能。

## 目标

为 `world_rule` 提供清晰的简介与结构化规则设定，保留现有所属世界绑定，并让规则详情只呈现适用于规则本身的信息。每个新增数据、API、Markdown 映射和前端交互均由专责模块负责。

## 作者可见模型

- **名称**：沿用实体名称。
- **简介**：沿用现有 `summary`，只把 `world_rule` 编辑字段标签改为“简介”。既有文本不自动拆分或迁移。
- **规则设定**：以下字段均可选、可留空；只在作者填写时保存。
  - `scope` / 适用范围：规则适用的地域、对象或范围。
  - `conditions` / 生效条件：规则成立或触发的前提。
  - `effect` / 规则效果：条件成立时规则造成的结果或运作方式。
  - `limits_exceptions` / 限制与例外：上限、代价、豁免或不适用情况。
- **所属世界**：沿用现有专用的一对一主归属；可暂不归属，不转成普通关系。
- **故事内时点、人物认知和披露**：继续归各自模块维护，不复制进规则设定。

规则设定每个字段最多 2000 个字符；只接受文本，拒绝未知键、标量对象和超长值。清空全部字段会删除空 profile 行并返回空 profile。

## 详情页面

`world_rule` 详情保留名称/简介查看与编辑、规则设定、所属世界、来源文档及通用编辑/删除操作。规则设定只读时隐藏空字段；编辑时显示四个可选多行字段和独立保存状态。

世界规则详情隐藏通用“关联”摘要、关系编辑、关联章节/故事线入口、相关事实、故事时点投影、知情/披露、关联人物与人物认知。此类型专用归属设置不受影响。人物、世界和其他资料类型的页面不变。本期不扩展世界详情规则清单，不增加自定义字段或规则分类。

## 存储、API 与 Markdown

- 在扩展 schema 中幂等新增项目限定的 `story_world_rule_profiles` 表；以 `entity_id` 唯一关联 `world_rule`，级联删除，按 `project_id` 查询。人物档案表不复用。
- 独立纯规则模块负责规范化和长度校验；独立 repository 负责事务、世界规则 kind 检查、项目隔离和实体 revision CAS；`StoryStateStore` 只暴露薄 facade。
- 提供专用 GET/PATCH world-rule-profile endpoints。PATCH 必须携带当前 `expected_revision_id`；HTTP handler 只负责输入校验和错误映射。
- `world.md` 中在规则条目下以稳定中文键保存已填写字段，与现有“所属世界”字段并列。专用 Markdown mapper 负责字段标签解析与格式化；专用同步协调器负责 linked source 校验、文件 fingerprint/CAS、profile 保存和 unknown-outcome 语义。
- 导入旧 Markdown 时，不含新字段的规则保持原有 profile，不从简介猜测结构字段；显式出现字段时按字段同步。已有简介与作者手写内容不得被静默覆盖。

## 模块边界

| 模块 | 职责 |
| --- | --- |
| `story_world_rule_profile_rules.py` | 纯字段词表、长度和形状校验 |
| `story_world_rule_profile_repository.py` | profile 的项目隔离读写与 revision CAS |
| `story_world_rule_markdown.py` | 世界规则 Markdown 字段名称映射与纯解析/格式化 |
| `story_world_rule_profile_sync.py` | API 写入与链接文档协调、CAS 和结果对账 |
| `story_world_rule/WorldRuleProfileEditor.tsx` | 规则设定读取、草稿、保存、错误和核对交互 |
| `EntityDetailPanel` | 仅按 `world_rule` 分支组合专用区块，不承载领域规则 |
| `StoryPanel` | 不新增规则持久化或领域行为 |

## 验收条件

1. 世界规则的 `summary` 编辑标签为“简介”，旧文本和 revision 语义不被自动迁移。
2. 四个可选字段通过专用模块读写、刷新保留，revision 冲突或未知写入结果要求重读核对。
3. Markdown 导入/导出往返保留简介、所属世界与四字段；旧的无字段规则不受影响，旁边的手写内容不被改写。
4. profile 只可用于同项目 `world_rule`；项目数据不交叉，删除 world_rule 会清理 profile。
5. `world_rule` 页面只显示规则专属的内容与所属世界，不出现通用关系/章节/事实/时点/知情披露/人物区块；其他 kind 不变。
6. 聚焦后端与前端测试、TypeScript 类型检查、生产构建通过；实际 vault 不用测试资料污染。
