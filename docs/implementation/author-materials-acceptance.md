# 面向作者的资料库：最终验收（AM00–AM23）

原验收：2026-10-05 · 执行会话：goal `muva765m-lf96mk`（DeepSeek 执行会话，单实施者顺序推进）
AM19 补验：2026-10-06 · DEV-20261006-001（Codex）
HEAD：`94d0523`（未提交）· 工作区：76 modified + 131 untracked（207 项），**未暂存/未提交/未推送**
环境：Windows · `.venv/Scripts/python.exe` = Python 3.12.14 · Node v24.16.0 · `@playwright/test` 1.63.0 ·
浏览器后端由 Playwright 自建 `storyide-e2e-*` 临时 vault（未读写 live vault，未调用真实 Provider，未运行 mutation battery）

**一句话结论**：AM00–AM23 已完成；AM19 最后未闭合的检索/笔记层来源保护已通过补验闭合（`story_rag._note_is_excluded` 统一排除作者资料文档，作者侧仍可读）。AM15/AM16/AM18/AM20/AM22 已完成
（只剩 AM22 的“多 owner 一次性采用”一处已记录收窄）。**全项目门仍有失败**：Python 24 条（冻结基线 23 条 + 一条 Windows 临时凭据 DACL 夹具环境失败）；前端最近记录 1 条基线 `token-guard`。因此**本文件不写“全量通过”**。

---

## 1. 交付范围（按计划顺序）

| 阶段 | 任务 | 状态 | 记录 |
| --- | --- | --- | --- |
| A | AM00 基线与夹具；AM01 八类详情阅读态；AM02 紧凑列表/返回；AM03 草稿与协调器；AM04 重点/标签/偏好 | ✅ | DEV-20261005-025 … -030 |
| B | AM05 有界投影/总数/重点独立读取；AM06 资料库界面；AM07 关联与三轴；AM08 A–C 验收 | ✅ | DEV-031 … -034 |
| C | AM09 类型目录/绑定/原子创建；AM10 默认仅作者范围；AM11 类型服务；AM12 字段与值；AM13 文档托管块与同步 | ✅ | DEV-035 … -039（含两次自造失败修正 -040 / -048） |
| D | AM14 D 阶段验收；AM15 类型管理与“用类型建资料”/按类型筛选分组/图标与颜色（✅ 完成）；AM16 扩展属性编辑区（✅ 完成）；AM17 选项/引用属性/删除拒绝/派生停用；AM18 模板（✅ 完成）；AM20 复制（✅ 完成） | 🟡 大体完成 | DEV-041 … -044、-049 … -064 |
| D | AM19：D 阶段全链路、生命周期面与作者资料文档的检索/笔记层保护 | ✅ **完成** | DEV-20261006-001；两条 sentinel RED→GREEN、`p11_author_material_scope_probe.py --require-protected`；见 [d-acceptance](./author-materials-d-acceptance.md) §2.4 |
| E | AM20 复制预览/执行与操作回执；AM21 Agent 资料候选工具（只暂存）；AM22 候选逐项采用、拒绝与来源/提交 | ✅（界面均已落地） | DEV-045 … -047、-053、-054、-060、-061 |
| E | AM23 全量验收与最终交接 | ✅ 本文件 + [最终交接](./author-materials-handoff.md) | DEV-20261005-055 |

新增代码范围（本专项新建）：后端 `story_material_{scope,schema,preferences,preferences_repository,preferences_schema,library,library_repository,type_rules,type_repository,type_service,field_rules,field_repository,field_service,option_service,markdown,sync,lifecycle,template_service,operations,copy,candidates}.py`
与路由 `http/routers/story_materials.py`；前端 `features/story/{material-library,material-types,material-fields,material-editing}/**`、
`services/storyMaterials.ts`、`browser-tests/material-{library,details,acceptance,candidates}.spec.ts`。
未改 `backend/agent_core/**`、未改 `backend/story_rag.py`（同期 WIP）。

---

## 2. 设计 §18 验收场景逐项核对（26 条）

| 场景 | 结论 | 依据 |
| --- | --- | --- |
| 只有一行简介的人物 | ✅ | 阅读态先读一遍、空区块隐藏；`entity-presentation-policy.test.ts`、`CharacterProfileEditor.test.tsx`、浏览器 `material-details.spec.ts` |
| 空地点 | ✅ | 只填名称可保存，环境/特征后续可补；`PlaceProfileEditor.test.tsx`、`material-fields.spec.ts` |
| 同名组织与地点 | ✅ | 稳定 ID 区分、不自动合并；浏览器 `material-details.spec.ts`「同名组织与地点按稳定 ID 互相打开」 |
| 旧 location / item | ✅ | 归入规范展示但保留原 `kind`/ID/链接；`entity-presentation-policy.ts` 的策略表 + `entity-presentation-policy.test.ts` |
| 单主角与群像（重点） | ✅ | 重点条数不设限、可为空、分页不漏；`MaterialHighlights.test.tsx`、`useMaterialLibrary.test.ts`、浏览器 `material-library.spec.ts` |
| 地点封锁（时点） | ✅（既有能力不回归） | 事件/时点属既有 timeline 与 fact 关系，本专项只保证投影不改写；`test_story_material_association_projection.py`、`story-face.spec.ts` |
| 物件转手 | ✅（既有能力不回归） | 有时点读对应持有人、无时点称“已登记”；既有 timeline/fact 用例 |
| 倒叙中的秘密 | ✅（既有能力不回归） | 读者揭示位置与人物知情区间由既有认知范围表达；`test_story_cognition_scope.py` |
| 人物误解地点 | ✅（既有能力不回归） | 认知不改正典环境；`test_story_cognition_scope.py`、投影用例 |
| 世界和规则 | ✅ | 专用归属、不复制规则正文；`test_story_material_association_projection.py`、既有 world-rule ownership 用例 |
| 自定义数字（空 vs 0、小数、单位、非法） | ✅ | 字段规则与值写入：空值清值保留绑定、非法整次拒绝；`test_story_material_fields.py`、`test_story_material_values.py`、`test_story_material_fields_api.py` |
| 共享字段改名/停用 | ✅ | 身份不可变、值保留、停用可恢复；`test_story_material_fields.py`、`test_story_material_lifecycle.py` |
| 模板重复使用 | ✅ | 幂等（同一 `preview_hash` 不重复建字段、不覆盖）；`test_story_material_templates.py`、`test_story_material_template_api.py` |
| 自定义种族类型 | ✅ | 建类型/建条目/字段后补（`test_story_material_type_creation.py`、`MaterialTypeManager.test.tsx`）；列表按作者类型筛选与分组、行显示作者类型名（`MaterialLibrary.test.tsx`、`materialProjection.test.ts`）；浏览器 `material-types.spec.ts` 真路径读回 `type_id`/`type_label`/`kind`（DEV-20261005-057） |
| 类型改名/停用 | ✅ | 条目 ID/来源/值不变、停用后不能新建；`test_story_material_types.py`、`test_story_material_types_api.py` |
| 同名类型与跨项目 | ✅ | 项目内重名 409 拒绝、跨项目引用拒绝；`test_story_material_types.py`、`test_story_material_source_scope.py` |
| 自定义案件/谜题 | 🟡 部分 | 仍按普通资料承载，不生成专用事件/故事线，关联显式登记；模型输入在候选工具与检索/RAG 两层默认排除（AM19 已闭合） |
| 编辑期间版本变化 | ✅ | 保留草稿 + 显式冲突 + 再比较；`materialEditCoordinator.test.ts`、`materialFieldDraft.test.ts`、`test_story_material_fields_api.py` |
| 保存后断网（待核对） | ✅ | `unknown` 只提示核对不重发；`materialDrafts`/协调器用例、`MaterialCandidatePreview.test.tsx`（unknown 分支）、AM20 回执读取接口 |
| 保留草稿后换项目 | ✅ | 草稿按项目隔离、可恢复、不串项目；`materialDrafts.test.ts`（7 日 / 256 KiB / 50 项边界） |
| 读不到一个区块 | ✅ | 区块级错误与重试、已加载内容不消失；`CharacterProfileEditor.test.tsx`、`MaterialFieldsSection.test.tsx` |
| 大列表搜索 | ✅ | 服务端搜索与计数、重点独立读取；`test_story_material_library.py`（含“整页一条查询读显示字段值”）、`test_story_material_library_api.py` |
| 键盘/触屏 | ✅ | 主要操作不只是 hover；浏览器 `accessibility.spec.ts`、`story-face.spec.ts` 键盘/触屏用例；新组件用原生 checkbox + button |
| 新增秘密属性后发起 AI | ✅ | 自定义/`generic` 资料在候选工具里被固定理由拒绝且不回显名字（`test_story_material_candidates.py`、`test_agent_material_proposals.py`）；同步出的作者资料 Markdown 也由 AM19 检索资格判断排除 |
| 无模型可用 | ✅ | 手工全流程完整（浏览器门在 `provider_unavailable` 下 151 passed）；AI 辅助在界面明确不可用 |
| 旧 event / thread / fact | ✅（既有能力不回归） | 原文可读、专用入口明确、不自动迁移；既有用例 |

---

## 3. 门与实测（本轮收尾，命令 / exit / 结果）

| 门 | 命令（Windows 等价用 `.venv/Scripts/python.exe`） | exit | 结果 |
| --- | --- | --- | --- |
| 故事核心 | `pytest -q tests/test_story_state.py tests/test_story_api.py` | 0 | 76 passed |
| Bootstrap/UI | `pytest -q tests/test_backend_bootstrap.py` | 0 | 25 passed |
| A–C 自身 | `pytest -q -p vaultguard` + preferences/library/library_api/association_projection | 0 | 43 passed |
| D 数据/范围/生命周期 | `pytest -q -p vaultguard` + 15 个 D 阶段文件（plan §8 原样） | 0 | 117 passed |
| 既有范围入口 | `pytest -q -p vaultguard` + cognition/tool_scope/tool_scope_owner/tool_scope_inventory/context/history/memory/connection | **1** | 139 passed / **1 failed = 基线 E4**（`test_agent_tool_scope::test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces`，`assert 5 == 4`） |
| E 候选与复制 | `pytest -q -p vaultguard` + copy/copy_api/candidates/agent_material_proposals/candidate_apply | 0 | 38 passed |
| **全量 Python（AM19 补验）** | `PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard` | **1** | **24 failed / 3257 passed / 12 skipped**（601.44s），vaultguard clean；冻结基线 23 名逐名仍在，另有 `test_p10_provider_canary.py::test_a_temporary_key_file_is_used_and_never_reaches_the_report` 在 mocked Provider 之前因 Windows 临时凭据 ACL 夹具未能证明 DACL 私有而失败，非本次检索改动 |
| 前端依赖 | `npm --prefix frontend ci` | — | **未运行**：依赖已与 `package-lock.json` 匹配，§8 只在首次独立 checkout 才要求；本轮直接跑 typecheck/test/build/browser |
| 前端类型 | `npm --prefix frontend run typecheck` | 0 | 无错误 |
| 前端单测 | `npm --prefix frontend test -- --maxWorkers=2` | **1** | 1444 passed / **1 failed = 基线**（`token-guard`「颜色类名必须来自那一张色板」） |
| 前端构建 | `npm --prefix frontend run build` | 0 | 产出 `dist` + `.src-digest.json`（286 源文件） |
| **浏览器门** | `STORYIDE_PYTHON=… npm --prefix frontend run test:browser` | 0 | **159 passed / 0 failed**（149 基线 + 候选 3 + 显示字段行 1 + `material-types` 3 + `material-fields` 1 + `material-templates` 1 + `material-copy` 1） |
| 文档锚点（2026-10-06 补验） | `.venv/Scripts/python.exe scripts/docs_anchor_check.py` + 本次 6 份修改文档 | 0 | 502 锚点：OK 473、无从判断 7、上游不可核对 22；后两档不计作 OK |
| Docker 配置 | `docker compose config --quiet` | 0 | 无输出 |
| 空白/换行 | `git diff --check` | 0 | 无空白错误；Git 输出现有工作区 LF→CRLF 转换提示 |

**全项目失败的 23 条按成因分组**（逐名见基线 §5，本文件不重复抄写）：E1 Windows 符号链接权限 ×10；
E2 Windows 缺 POSIX 可执行（`printf`/`cat`/`sleep`）×4；E3 规则文档投影缺口 ×4；E4 已提交清单/前置断言漂移 ×4；
E5 同期 sqlite-vec WIP 的 Dockerfile ×1。本专项对 E3/E4 只做**指名收敛**（AM00 基线与后续记录逐次比对失败名），
不把“既有失败仍在”写成新功能证据，也不写成“全量通过”。

---

## 4. 四类独立结论

1. **模型可见性（范围）**：**成立**。所有模型访问决策走单一入口
   `story_scope_repository.record_scope → story_material_scope.material_model_decision`；新增的 `generic` 与任何
   `author_only` 绑定一律拒绝，理由固定且不含名字/正文/计数。作者资料文档（`自定义资料.md`/`资料类型.md`/
   `资料扩展.md`/`资料模板.md`）现由 `backend/story_rag.py#_note_is_excluded` 在检索资格层统一排除；作者侧编辑器/接口读取不经过该谓词。
2. **SQL 正确性**：**成立**。11 张新表都过迁移/备份/恢复/删除/tombstone/快照差分/过滤登记（`test_story_material_lifecycle.py`、
   `test_story_navigation`、`test_base_contract.py`、GOLDEN `commit_keys`）；项目隔离用复合外键（`(project_id, field_id)`）避免
   `foreign key mismatch`；跨项目引用被拒（`test_story_material_source_scope.py`）。
3. **视觉**：**部分成立**。A–C 阶段有 4 张截图与宽窄/浅深验收（`author-materials-ac-screenshots/`、`material-acceptance.spec.ts`），
   列表/详情/候选块走既有设计令牌（`token-guard` 唯一失败是基线项）。**未做**：Figma 像素级一致核对、候选块在窄内容区的
   截图存档（组件级用例覆盖了可达性）。
4. **全项目测试**：**未通过**（且不声称通过）。本次 Python 全量为 24 failed / 3257 passed / 12 skipped：23 条冻结基线失败仍在，另有 1 条 Windows 临时凭据 ACL 夹具环境失败；前端最近记录为 1 条基线失败。AM19 的定向门与相关 scope 回归通过，不推导为全项目全绿。

---

## 5. 新表生命周期矩阵与范围入口

11 张表：`story_material_preferences`、`_preference_order`、`_tags`、`_types`、`_bindings`、`_fields`、`_options`、
`_field_bindings`、`_values`、`_templates`、`_operations`。矩阵与逐表证据在
[d-acceptance](./author-materials-d-acceptance.md) §1–§2；`STORY_SCHEMA_VERSION` 7（按批次 1→7 递增），
`AGENT_SCHEMA_VERSION` 保持 10。`story_material_operations` 是**回执账本**（进备份计数、随项目删除清理、
恢复时未终态先核对），刻意不进快照差分域，由 AM20/AM22 的重试用例钉住语义。

范围入口清单（模型可见性相关的全部入口）：`story_scope_repository.record_scope`（唯一决策点）、
`story_material_scope.material_model_decision`（资料侧规则）、`agent_tool_scope`（工具可见性）、
`story_rag._note_is_excluded`（作者资料 Markdown 来源资格，AM19 已由 DEV-20261006-001 闭合）。四个入口均有定向用例。

---

## 6. 未达标、未执行与收窄（如实）

- ✅ **AM19 完成**：作者资料 Markdown 在 lexical 与 dense/hybrid 共用的 `_note_is_excluded` 入口排除；两条 sentinel 用例、临时 vault 探针与相关 scope 回归通过（DEV-20261006-001）。
- ✅ **AM15**：完成（筛选/分组 DEV-20261005-057；图标/颜色白名单 → 投影 → 列表行 DEV-20261005-063）。
- ✅ **AM16**：完成且无收窄（列表行扩展显示值 DEV-20261005-056；私有→共享影响预览 + `material-fields.spec.ts` DEV-20261005-058；长文本预览/展开 DEV-20261005-062；编辑期间定义/值变化的显式比较 + 不冲掉作者输入 DEV-20261005-064）。
- ✅ **AM18**：完成（`MaterialTemplateManager` + `MaterialTemplatePreview` + 浏览器真路径，DEV-20261005-059）。
- ✅ **AM20**：完成（`MaterialCopyDialog` + 回执裁决 `reconcile_operation()` + 浏览器真路径，DEV-20261005-060）；
  “文件来源”一支不适用（复制不写文件，没有文件参与）。
- 🟡 **AM21**：候选只覆盖 `name`/`summary` + 新属性**建议**；结构化 profile 字段不在白名单（未知键显式拒绝）。
- 🟡 **AM22**：拒绝候选与“建议逐条建字段”已补齐（DEV-20261005-061）；仍收窄“多 owner 一次性采用”
  （首版候选只覆盖实体级 `name`/`summary`）。顺带修掉一处真缺口：模型可见性闸门曾误用到作者侧预览/采用。
- 未执行：AM23 之外的后续阶段不存在；`docs/superpowers/plans/README.md` 已更新为“AM00–AM23 完成、AM19 除外”。

---

## 7. 未验证与边界（不当作通过）

- **真实 Provider**：全程未调用（无授权）。所有“模型侧”结论来自工具级/服务级测试与本地桩行为，不是创作质量证据。
- **Figma 像素级一致**：未做自动化比对，只有截图与人工验收记录。
- **本机符号链接权限**：E1 的 10 条在 Windows 无权限下无法验证（环境阻塞，非产品结论）。
- **过滤运行的顺序脆弱性**：`browser-tests/blueprint-workflow.spec.ts:117` 在**只跑该文件**时会因
  `getByRole('heading', { name: '全书蓝图' })` 同时匹配「全书蓝图」与「全书蓝图工作副本」（`BlueprintEditor.tsx` 工作副本标题）
  而严格模式报错；全量门两次通过。属该 spec 既有脆弱性，本专项未改该文件。
- **历史 DEV 记录中的机器路径**：DEV-080…-082 等**既有**记录含 `/Users/…` 的历史命令（非本专项新增），未改动他人记录；
  本专项新增记录一律使用相对命令或 `$PWD`。
- **`.pi/`、`.planning/`、`.scratch/`**：均为未跟踪目录，**未暂存、不进入证据**；`docs/implementation/fixtures/` 为一次性收集输出（含机器路径与 lease 令牌），
  可提交副本走 `docs/implementation/fixtures-for-commit/` 与其完整性锚点。

---

## 8. 证据位置与提交状态

- 逐任务记录：[docs/DEVELOPMENT.md](../DEVELOPMENT.md) **DEV-20261005-025 … -066、DEV-20261006-001**（含 RED→GREEN、命令、exit、失败集合、收窄理由）。
- 基线冻结：[author-materials-baseline.md](./author-materials-baseline.md)（探针/夹具/23 条失败名与成因）。
- D 阶段矩阵：[author-materials-d-acceptance.md](./author-materials-d-acceptance.md)（保留补丁前证据，并在 §2.4 记录 AM19 闭合）。
- A–C 验收：[author-materials-ac-acceptance.md](./author-materials-ac-acceptance.md) + `author-materials-ac-screenshots/`。
- 交接：[author-materials-handoff.md](./author-materials-handoff.md)（功能/部分门/未验证/范围/待作者 Git 操作）。
- 本次**未暂存、未提交、未推送**任何内容；未运行 mutation battery、未调用真实 Provider、未读写 live vault。
  提交/推送/合并与 `.pi`/`.planning`/`.scratch` 的取舍留给作者。
