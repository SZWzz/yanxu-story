# Agent 关系维护自主补充类型与工作流评审

## 作者要求与范围

作者要求：授权整理关系后，Agent 能自行新增必要关系类型，完成后全面评审还有哪些创作卡点。
本轮评审覆盖 Agent 的资料、类型、关系、候选、正文、工具发现、执行授权、重试和产品入口；不将只读源码评审等同于真实模型质量验收。
业务验证全部使用临时项目，不调用付费 Provider、不提交 Git。验证结束后，只读 HTTP 检查当前唯一项目 `default` 的任务/会话，未见运行或待确认标记；正常关闭并重启本地 uvicorn，使新策略生效，没有重发作者的任务或重新加载浏览器。

## 第一阶段：关系维护闭环

- 将 `create_story_relation_type` 从高风险调整为普通项目写入：Auto/Full 使用已有会话授权，Ask 保留具体定义审批。
- 工具说明、能力目录与模型指导统一为：整理/补全/创建/更新关系的请求可覆盖必要新类型；先查目录、复用等价且启用的类型，确认方向和端点类型；结果说明新增类型和实际保存结果。
- `materials.write` 补上关系阅读依赖，避免同时要求“先读目录”但没有声明读取工具。
- 联调发现并修复：Agent 关系预览与候选处理只调用内置词表解析器，导致已建自定义类型无法用于关系；改用当前项目的 `store.resolve_relation_type`，继续由领域校验约束方向、端点和启用状态。
- 联调发现并修复：成功创建后，重试在读取已完成回执前先验证“类型尚不存在”，误报重复。Auto/Full 在精确匹配本回合工具名和完整参数指纹的已完成操作后复用其预览，由原回执路径返回，不再次写入。
- 补齐作者限制：`candidate_only` 同时拦截 `schema_write`；`no_write`、未声明工具、取消、未知结果和项目隔离继续由原执行网关约束。
- 扩展字段、命令、技能与外部写入的单独审批政策不在本轮放宽范围。

第一轮 RED：`.venv/bin/python -m pytest -q tests/test_agent_relation_type_workflow.py` → **6 failed / 3 passed**（修正一次测试调用缺少 `operation_id` 后的有效 RED）。第一轮 GREEN：同命令 → **9 passed**。日志 `/tmp/relation-type-{red,green}.log`。

## 第二阶段：重试计划与真实执行链回归

补上重试计划中的服务端预检用例：新运行的 `ToolLoopGuard` 会在普通预览之前重新检查目标，仍会因“类型已存在”阻断已完成回执。第二轮有效 RED **1 failed / 15 passed**，将精确已完成回执的读取同时接入该预检后 GREEN **16 passed**。这个读取不返回写入权限，后面的作者限制、声明、会话模式和未知结果检查保持原位置。

新增用例包含受控 Provider 脚本经过已安装 `yanxu_harness` 的完整模型循环，逐轮读取真实工具结果中的新类型 ID，再调用关系直写并确认数据库关系和两条已完成 operation；不将脚本通过解释成真实模型的创作能力通过。覆盖已有类型 ID/别名在直写和候选中的复用、重复定义、方向校验、Ask 暂停、Auto/Full 的候选限制、跨项目目录隔离及跨调用 ID 的回执重放。

`RTK.md` 同步本轮作者核准的行为边界，避免后续维护又把关系类型配套写入退回单独高风险审批。

## 主链路评审发现（仍未解决）

评审按实际会影响作者任务的顺序排列；以下不是新增功能已完成的宣称。可复现的有界临时库探针结果保存在 [catalog-audit.json](evidence/agent-relationship-autonomy/catalog-audit.json)，不含真实项目数据或凭据。

### P1：长篇项目无法可靠完成全量读取

`backend/agent_tool_schemas.py::ListChaptersArgs`、`ListEntitiesArgs`、`ListRelationshipsArgs` 只有 `limit`，没有游标或 offset；`backend/agent_tool_story_reads.py::_list_story_chapters`、`_list_story_entities`、`_list_story_relationships` 返回被截取的清单，却没有 `has_more` 或下一页入口。

临时库实测：101 章最多返回 100 章；202 人物最多返回 100 条；201 条关系最多返回 200 条，三个结果都没有续读标记。重新调用同样参数仍是同一批。搜索/按人物过滤可缓解局部查询，不能证明全书扫描已覆盖全部条目。

建议优先给章节、人物、关系、事实、故事线补统一的范围过滤后分页合同和可见覆盖信息，并让“整理全书”必须完成分页后才报告全量完成；不能用提高一个固定上限代替分页，也不能通过总数暴露被 POV/阅读进度挡住的记录。

### P1：结构化写入的未知结果缺少产品恢复出口

`backend/agent_service.py::reconcile_operation` 的本地自动核对只接受文件/章节写及特定聚合变更采用；普通实体/关系直写、关系类型创建、扩展字段创建不在支持集合内。临时服务构造 `create_story_relation_type` 的 `outcome_unknown`，调用产品服务核对时得到 `this operation type cannot be reconciled automatically`，状态仍是 `outcome_unknown`。

这是明确停住而非误报成功，但作者遇到崩溃/失联后无法从现有核对入口完成这类任务。成功回执重放已经修复，不等于未知结果恢复也已补齐。

建议为结构化写入绑定稳定的业务操作身份和结果证据，再提供核对/继续入口。不能只凭“同名类型存在”就判定某次创建成功，也不能凭“现在找不到”就宣称从未写入。

### P2：扩展属性仍有内部编号进入创作界面

`frontend/src/features/story/material-fields/MaterialFieldsSection.tsx::MaterialFieldsSection` 没有读取值快照里的 `options` 映射。单选值通过 `fieldTextPreview` 原样显示，编辑态与引用值一样落到普通文本框。临时后端快照确认单选值保存的是 option ID，中文“练气”在独立 options 列表中；这里的呈现结论来自源码检查，未在真实作者页面创建测试字段。

前一轮已修复引用阅读态的名称显示，但单选阅读态、单选选择器、引用按名称搜索选择仍缺失。结果是 Agent 可以建出作者难以手工维护的属性。建议先补“单选显示名称 + 下拉选择”和“引用按名称选资料”，继续用稳定 ID 保存，不把名称覆盖进底层引用值。

### P2：Agent 类型维护只有创建，后续调整能力不完整

注册表实测仅有 `list_story_relation_types` 与 `create_story_relation_type`，没有关系类型改名、别名维护、停用工具；也没有资料类型/模板及既有单选选项维护工具。HTTP/页面已有相关类型与字段维护能力（`backend/http/routers/story_records.py`、`backend/http/routers/story_materials.py`），所以“把同门改成师门”“给修行阶段再加一个选项”仍可能要作者转到管理界面。

这是能力缺口，不应通过 Bash/文件修改绕过领域服务。建议按真实作者任务逐项补受版本控制的领域工具，保留删除/影响已有值等操作的具体预览。

### P2：类型创建与关系保存是两笔操作，批量任务存在部分完成

当前先创建类型，再逐条写关系，各有 operation；中间方向/端点校验失败、取消或模型不可用时，类型可能已存在而关系尚未保存。新提示词要求只报告工具确认成功的结果，但没有把整批关系维护做成可继续的批次。现有 Story ChangeSet 的动作集合不包含类型创建和基础关系创建，不能直接拿现有聚合采用合同解决它。

建议补批次摘要与断点继续：列出新增类型、已存关系、未存及失败原因；类型若未使用可供作者清理，不自动删除可能已被其他写入采用的类型。

### 工程门禁：目前不能宣称全仓可发布

- 完整前端 **1709 passed / 21 failed（8 个文件）**：App 3、Composer 5、Timeline 6、agent service 1、ProjectShell 1、设计守卫 5。失败涉及任务入口、事件流/审批/部分结果展示断言及设计约束。本轮未修改前端，也未将这些失败自动归因为测试陈旧；需逐项区分产品回归和合同未同步。
- 扩大关系回归 **214 passed / 2 failed**，都在 `tests/test_agent_rebuild.py`：一个预期事件序列未包括 `context_dispatched`；一个旧 HTTP 提交断言期待非空 `turn`，实际为空。这里记录实际结果，没有通过前后树差分确定归因。
- 领域/启动/发行门 **196 passed / 1 failed**：`tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 检出 86 个 Docker 复制范围内尚未被 Git 跟踪的文件，含 MCP、子 Agent 与前端新文件。当前工作树已大量修改，作者未要求提交，本轮保留原状态。
- 活动计划索引仍写 YMC、RB“待实施”，而专项进度记录已落地。建议统一进度事实入口，避免下一位维护者重复实施或把旧基线当成当前验收。

## 最终验证

| 命令/范围 | 结果 |
| --- | --- |
| `.venv/bin/python -m pytest -q tests/test_agent_relation_type_workflow.py` | **16 passed** |
| 关系流程、关系类型目录/API/Markdown、资料候选及重试 6 文件 | **48 passed** |
| `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_authorization.py tests/test_tool_access_authorization.py tests/test_tool_access_acceptance.py tests/test_agent_retry_effects.py tests/test_agent_tool_registry.py tests/test_agent_capability_integration.py tests/test_agent_material_proposals.py tests/agent_runtime` | **1421 passed / 1 skipped**，vaultguard clean |
| `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_tool_scope.py tests/test_story_state.py tests/test_story_api.py tests/test_backend_bootstrap.py tests/test_release_paths.py` | **196 passed / 1 failed**，vaultguard clean；发行失败如上 |
| 前述扩大关系回归（含 `test_agent_rebuild.py`） | **214 passed / 2 failed**，如上 |
| `npm --prefix frontend test` | **1709 passed / 21 failed**，如上 |
| `npm --prefix frontend run typecheck` | 通过 |
| 改动的 6 个后端模块 `py_compile`；`git diff --check` | 通过 |
| 本地开发服务重启后 `/`、`/api/config` | HTTP **200**，版本 **0.6.0** |

以上套件有重叠，数字不相加。原始日志：`/tmp/relation-type-{red,green,phase2-red,phase2-green,final-focused,regression}.log`、`/tmp/relation-audit-{agent-runtime,domain,frontend,typecheck}.log`。未运行完整 Python 套件、真实 Provider canary或 Docker 构建；本轮没有前端实现变更，未重复浏览器全门。

下一步建议：先解决全量分页与结构化 unknown 核对，再补属性选择器和类型维护工具；同期收口回归/发行基线。
