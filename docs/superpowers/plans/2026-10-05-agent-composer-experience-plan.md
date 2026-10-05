# Agent 对话与输入区交互重整实施计划

> **For agentic workers:** 按任务逐项执行；每项先写聚焦失败测试、确认失败，再作最小实现并验证。实际进度、验证和未闭合项记录在 `docs/DEVELOPMENT.md`。

**目标：** 将 Agent 回答、执行记录、待审阅产物分开呈现，并用 Codex 风格的 `/`、`@` 输入弹窗整合工作流、Agent 设置、项目参考资料、目标选择与文档导入。

**架构：** 保留当前 FastAPI Agent 单一运行时与 React/Vite 单一工作区。`/` 作为分组命令选择器，分别选择工作流、产物目标和 Agent 设置；`@` 负责项目资料引用和高级参考范围入口，`+` 直接触发文档导入；服务端继续负责项目隔离、来源解析、版本校验、Provider 能力判定和有副作用操作状态。

**技术栈：** React 19、TypeScript、Vitest、FastAPI、Pydantic、SQLite、现有 Agent Runtime 与文档/故事资料服务。

## 全局约束

- 保持 `backend.main:app` 为唯一后端入口，保持当前 `/` 单一前端工作区。
- 保留当前工作区已有未提交的 SQLite 向量检索改动；不重置、不清理、不顺手改写。
- 普通回答和产物分开；隐藏推理、Provider 原始帧、密钥和内部消息历史不得发到浏览器。
- 所有上下文查询都以服务端 `project_id` 为边界；浏览器只提交有界请求、稳定对象标识和当前任务所需参数。
- 草稿、提纲和报告继续保持 staged/reviewable；正典写入仍走作者批准、版本检查和 Story Commit 规则。
- 请求、取消、失败、等待确认和结果未知都遵守现有持久事件与幂等语义；压缩失败或未知时不得替换已有上下文。
- 命令菜单只列出真实能力；不支持的 Provider 思考强度不得伪装成已生效。
- 使用现有项目依赖；不为弹窗或命令解析引入新的运行时依赖。

---

## 产品行为

### 1. 对话、执行记录、待审阅产物

- 普通回答直接显示在时间线，不复制成“回答”产物卡片。
- 只有服务端本回合实际生成了待审阅草稿或明确的产物型报告时才显示产物卡片；卡片继续提供版本、来源、目标、修订、采用和丢弃操作。
- 实际工具调用与执行状态放进每回合默认折叠的“执行记录”。展开后显示可读操作、结果、等待确认、错误或未知状态；内部推理文本和技术 ID 不进入主视图。
- 执行中、等待作者确认、失败和结果未知等状态在折叠外可见；无工具调用的普通对话不显示空执行卡。

### 2. 输入区职责

| 控件 | 职责 | 选择后的效果 |
| --- | --- | --- |
| `/` | 工作流、产物目标与 Agent 命令 | 在弹窗内按组选择；目标是独立于工作流的分组，不增加常驻下拉；浏览命令不会自动发送消息。 |
| `@` | 当前项目参考资料 | 搜索并引用文档、章节、角色、世界、世界规则、地点及当前资料模型明确支持的其他类型。 |
| `+` | 上传/导入文档 | 直接打开项目文档导入选择器；不再弹出“本次参考资料”“本章任务”菜单。 |
| 确认模式 | 操作授权 | 保留现有 `ask/auto/full` 语义，不受 `/`、`@` 或目标选择改写。 |

“本章任务”归入 `/` 的“目标”分组，成为“本章”目标选项。“本章任务”面板中的章节目标、打开/创建任务等能力仍可从该选项的次级详情入口访问；选择目标本身不会自动创建任务。

“本次参考资料”不作为 `@` 搜索结果。`@` 弹窗只在次级区域提供“管理自动参考范围”；展开后仍可查看版本化预览、故事时点以及固定/排除来源，默认不展开这些高级控制。

### 3. `/` 命令目录

- **工作流：** 普通回答、续写本章、局部重写、连续性检查；沿用现有工作流和选择前提校验。
- **目标：** 未指定、本章、指定文档/章节；目标与工作流分别保存，只有工作流需要写入时才作为成果目的地。选中“本章”只绑定章节，不自动创建或切换任务。
- **Agent 设置：** 打开现有设置页，不重复复制 Provider 表单。
- **思考强度：** 使用现有按 Provider/模型兼容的选项；所选值随当前提交明确传递，切换模型或 Provider 后重新校验。
- **压缩上下文：** 生成摘要草案供作者审阅；确认后只更新后续模型读取的压缩检查点，完整时间线和原始消息保留。取消、Provider 失败、超时和未知结果不得覆盖旧检查点。
- **技能：** 复用项目 `SkillRuntime` 目录及其权限过滤。列表只显示名称与说明，不向浏览器暴露技能文件正文或绝对路径；提交稳定技能名称与 fingerprint，由服务端再次解析。

工作流、思考强度和技能选项不因打开菜单而执行。思考强度和技能作为本次请求的显式参数记录；`/设置` 打开现有设置入口，`/压缩` 进入摘要预览与明确确认流程。

### 4. `@` 资料选择

- 输入 `@` 后在光标附近弹出可搜索列表，分组展示资料类型、标题和必要的路径/所属关系。
- 首批覆盖文档、章节、角色、世界、世界规则、地点，以及蓝图：`@本书蓝图` 和可搜索的 `@第 N 章蓝图`。扩展类型以当前资料模型中的显式 kind 为准。旧 `event/thread/fact` 等身份只按原类型显示，不按名称迁移或推断。
- 蓝图引用和 `/` 的产物目标严格分开：`@第 N 章蓝图` 表示给 Agent 阅读第 N 章的蓝图，不表示把产物写到该章；目标仍由 `/` 的“目标”分组决定。
- 蓝图按只读上下文接入：本书使用 `scope_key=book`，章节使用 `scope_key=chapter:<chapter_id>`；服务端从蓝图当前态重新解析内容与版本。默认不把待审阅提案、工作副本或历史版本混入搜索结果。
- 蓝图的 `alignment` 状态随搜索结果和上下文预览明确显示：`empty` 不可选；`adopted` 可正常引用；`legacy` 或 `external-change` 显示状态并要求作者明确选择。引用指纹包含蓝图内容哈希、采用版本和章节正文版本；过期时刷新预览，不静默使用旧内容。
- 选择后成为带类型与标题、可移除的上下文标签，并以稳定 ID 加入本次上下文；同一对象不重复加入。
- `@` 只决定“参考什么”，不改变产物目标、不选择工作流、不授予写权限。
- 发送前继续走现有 Agent context preview；服务端重新解析 ID、版本和来源，发生变化时要求刷新预览后重发。
- 搜索有界、有取消和迟到响应保护，只查当前项目；无结果、加载失败和未授权状态均明确呈现。

### 5. 弹窗与键盘行为

- `/`、`@` 弹窗锚定输入位置并优先向上展开，不遮挡发送键或控制行；目标选项收在 `/` 内，不新增常驻控制行。
- 键入即时过滤；方向键移动、Enter 选择、Escape 关闭；选择后焦点回到输入框。
- 延续现有 CJK IME guard：中文候选确认的 Enter 不发送、不误选菜单项；composition 期间不解析触发词。
- 通过语义化 combobox/listbox 或等价模式表达展开状态、当前项、焦点和加载/空/失败状态。
- 字面路径、邮箱和普通标点中的 `/` 或 `@` 不误开菜单。
- 沿用 StoryIDE 颜色、圆角、字号和焦点样式；窄视口用限高滚动列表，不新增常驻工具栏。

## 现有实现与落点

- `frontend/src/components/ui/PromptBar.tsx` 使用 textarea，已有可移除上下文标签、发送键和 IME guard；是触发检测与弹窗接入点。
- `frontend/src/features/agent/Composer.tsx` 持有现有工作流、授权模式、上下文预览和 `+` 菜单；`+` 当前两项是“本次参考资料”“本章任务”。
- `frontend/src/features/agent/ChapterTaskPanel.tsx` 负责本章任务详情/目标和会话动作；保留业务能力，调整到目标详情的次级入口。
- `frontend/src/services/agent.ts` 已有消息提交、context preview、session 和 artifact 客户端；`backend/agent_contracts.py` 的请求模型默认禁止未声明字段，新参数必须显式建模。
- `backend/http/routers/story_records.py` 已提供有界的项目故事实体查询（kind、q、limit、offset）；文档树和章节也有现有查询服务。先复用现有接口组合搜索，达不到延迟/分页要求时才添加统一 Agent 搜索端点。
- `frontend/src/features/blueprint/services.ts` 的 `fetchBlueprintCurrent()` 和 `/api/story/blueprints/current` 已按 `book` / `chapter:<id>` 读取版本化当前蓝图，返回 `alignment`、`content_hash` 和 `adopted_revision_id`；`fetchBlueprintChapters()` 提供章节目录。Agent 引用仍需在服务端上下文解析与预览链路中显式接入，不能只在浏览器拉内容后拼进提示词。
- `backend/agent_tool_skills.py` 通过项目级 `SkillRuntime` 提供技能目录能力；技能弹窗沿用该目录，不读取 Codex 个人插件或任意宿主路径。
- `frontend/src/features/settings/SettingsPanel.tsx` 已按当前模型筛选思考强度；把强度传到 Agent 的显式请求路径仍需在实施阶段核对。
- `frontend/src/components/tree/DocumentTree.tsx` 与 `frontend/src/state/tree.ts` 已有文档导入流程；`uploadStoryMedia` 是图片槽上传，不得误用作文档接口。
- `frontend/src/features/agent/Timeline.tsx`、`frontend/src/features/agent/Artifacts.tsx` 是回答、执行详情和产物卡入口；改造前先追清通用回答成为 `kind=answer` 产物的服务端路径。

## 文件职责

- **修改** `frontend/src/components/ui/PromptBar.tsx`：输入触发、焦点/键盘委派和弹窗挂载。
- **新增** `frontend/src/components/ui/ComposerAutocomplete.tsx`：可复用过滤菜单与无障碍状态，不持有 Agent 业务数据。
- **新增** `frontend/src/components/ui/ComposerAutocomplete.test.tsx`：触发解析、过滤和键盘状态测试。
- **修改** `frontend/src/features/agent/Composer.tsx`：命令目录、目标模式、`@` 上下文、参考范围次级入口和直接文档导入。
- **修改** `frontend/src/features/agent/Composer.test.tsx`：模式/目标/参考标签/上传连接测试。
- **修改** `frontend/src/features/agent/ChapterTaskPanel.tsx`：本章任务详情保留在目标详情中的显式入口。
- **修改** `frontend/src/state/agent.ts`：目标、引用和一次性设置进入不可变提交快照。
- **修改** `frontend/src/services/agent.ts`、`frontend/src/services/documents.ts`：有界搜索、显式请求参数和文档导入连接。
- **修改** `frontend/src/features/agent/Timeline.tsx`、`frontend/src/features/agent/Artifacts.tsx`：区分回答/活动/产物并折叠执行详情。
- **修改** `frontend/src/features/agent/Timeline.test.tsx`：普通回答、工具活动和产物卡显示条件。
- **按能力核查后修改** `backend/agent_contracts.py`、`backend/http/routers/agent.py`、`backend/agent_service.py`、`backend/agent_tool_skills.py` 及实际 Provider adapter：只在需要处加入新契约。
- **测试** `tests/test_http_agent_router.py`、`tests/test_agent_contracts.py`、`tests/test_agent_context_scope.py`、`tests/test_agent_skills.py` 及实际被改动的 Provider adapter 测试。

## 实施阶段与验收门

### 阶段 A：固定展示语义

1. 先在 `frontend/src/features/agent/Timeline.test.tsx` 加失败用例：普通 assistant 文本只渲染一份；无产物事件时没有 artifact card；真实 staged 草稿仍有版本与作者操作；工具事件按回合折叠，等待/失败/未知状态可见。
2. 追踪 Agent 完成消息到 artifact stage 的服务端路径。在 `tests/test_agent_workflows.py` 或实际负责该路径的测试中加回归：普通问答不创建待审阅 artifact，明确产物工作流仍创建 staged artifact。
3. 只修改产物分类/时间线投影和 `Timeline.tsx`/`Artifacts.tsx` 的必要分支；不改变批准、artifact revision 或 apply 合同。
4. 运行 `npm --prefix frontend test -- src/features/agent/Timeline.test.tsx` 和对应聚焦 Python 用例。

### 阶段 B：Codex 风格命令弹窗和目标

1. 在新 `ComposerAutocomplete.test.tsx` 写失败用例，覆盖 `/`、`@` 触发位置、查询过滤、方向键/Enter/Escape、IME、字面 `@`/`/`。
2. 新建 `ComposerAutocomplete.tsx`，接入 `PromptBar.tsx`；弹窗只负责展示/选择，不执行命令或直接调用 API。
3. 在 `Composer.test.tsx` 覆盖四个现有工作流、设置入口、Provider 可用的思考强度和项目技能；浏览命令不自动提交。
4. 在 `/` 中加入独立的“目标”分组：`未指定`、`本章`、可用文档/章节。目标与 workflow 分开保存；选择本章不自动创建 session。
5. 将 `ChapterTaskPanel` 保留在目标详情的“本章任务”次级入口；创建/切换任务仍由作者显式操作。
6. 运行 `npm --prefix frontend test -- src/components/ui/ComposerAutocomplete.test.tsx src/features/agent/Composer.test.tsx` 和 `npm --prefix frontend run typecheck`。

### 阶段 C：`@` 搜索与高级参考范围

1. 在 `Composer.test.tsx` 加失败用例：搜索只返回当前项目资料；选择产生稳定、可移除标签；同 ID 去重；查询失败不清掉已选上下文。
2. 先组合现有故事实体、章节、文档树查询，给每类加小结果上限、取消和 request generation 检查；必须合并索引时再新增有界 `GET /api/agent/context-suggestions`（`q/kinds/limit`）。
3. 若新增聚合 API，在 `tests/test_http_agent_router.py` 覆盖项目隔离、类型白名单、查询边界、分页上限和跨项目 ID 拒绝。
4. 选中来源写入现有上下文来源选择；提交前走 context preview、fingerprint 和 stale 冲突检查；客户端 label 不作为权限依据。
5. 加入 `@本书蓝图` 与 `@第 N 章蓝图`：通过 `book` 和 `chapter:<chapter_id>` 解析当前蓝图；显示 alignment 状态，排除待审阅草稿/历史版本，并在服务端 context preview 中绑定 hash、采用版本和章节版本。
6. 将“本次参考资料”放入 `@` 弹窗底部的“管理自动参考范围”，点击才展开固定/排除/时点/预览详情。
7. 运行 `npm --prefix frontend test -- src/features/agent/Composer.test.tsx` 与 `.venv/bin/python -m pytest -q tests/test_agent_context_scope.py tests/test_http_agent_router.py tests/test_agent_blueprint_tools.py tests/test_story_blueprint_operations.py`；覆盖项目隔离、空/已采用/旧版/外部变更状态、章节蓝图搜索、版本过期与草稿不进入引用。

### 阶段 D：`+` 文档导入

1. 在 `Composer.test.tsx` 加失败用例：`+` 直接打开文件选择；格式被接受后出现附件标签；取消不改输入；失败保留草稿并显示具体错误。
2. 复用 `useTreeStore.runImport` / `importBatch` 的项目文档导入契约；不调用图片媒体上传接口。
3. 导入成功后刷新文档树并将新文档加入本次引用；路径冲突、无效格式、超限和部分导入结果逐项显示。
4. 移除 `+` 的 menu 语义及“本次参考资料”“本章任务”两项；`@` 中不再出现“本章任务”。
5. 运行 `npm --prefix frontend test -- src/services/documents.test.ts src/features/agent/Composer.test.tsx src/components/tree/DocumentTree.test.tsx`。

### 阶段 E：Agent 参数与上下文压缩

1. 思考强度复用 `reasoningEffortOptionsForModel`；先用 provider 测试证明选择值到达实际 adapter，对不支持模型明确拒绝或回到设置页。
2. 若请求链没有显式字段，在 `AgentMessageRequest` 增加有界 `reasoning_effort`；沿 `sendMessage → send_agent_message → AgentService → provider stream factory` 传递并纳入幂等输入身份。浏览器不得提交 provider/model/key。
3. 技能目录通过当前项目的 `SkillRuntime.list_skills()` 提供安全 descriptor；提交稳定技能名称与 fingerprint，服务端重新解析；缺失、变化或隐藏时明确拒绝，不接受客户端文件路径或正文。
4. 为压缩添加独立 session 操作：生成摘要草案与源版本，显示预览；作者确认后创建后续模型上下文检查点，完整时间线与原消息继续可查。使用稳定 operation ID、参数 hash、版本冲突和明确失败/取消/unknown 状态。
5. 在 `tests/test_agent_contracts.py`、`tests/test_agent_skills.py`、`tests/test_agent_context_binding.py` 和实际 Provider 测试中先覆盖边界、fingerprint、版本冲突与权限。
6. 运行对应聚焦 Python 测试与 `tests/test_backend_bootstrap.py`；真实 Provider canary 仍 author-gated，不随本计划自动执行。

### 阶段 F：整体验收

1. 运行 `npm --prefix frontend run typecheck`、`npm --prefix frontend test` 和 `npm --prefix frontend run build`。
2. 构建成功后运行 `npm --prefix frontend run test:browser`，检查 745px 视口、键盘与中文输入法交互。
3. 运行 `.venv/bin/python -m pytest -q tests/test_agent_workflows.py tests/test_agent_context_scope.py tests/test_http_agent_router.py tests/test_agent_contracts.py tests/test_agent_skills.py`；触及启动、配置或 TestClient 时加跑 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`。
4. 运行 `git diff --check`；复核 staged artifact、项目隔离、确认模式和 unknown 状态；只在实施后更新 `docs/DEVELOPMENT.md` 的事实记录。

## 总体验收标准

- 普通回答在时间线上只出现一次；没有 staged 产物时没有待审阅卡片。
- 真实草稿/报告仍以版本化 staged artifact 展示，并保留作者审阅操作。
- 执行记录按回合折叠；关键运行状态始终可理解；隐藏推理不展示。
- `/`、`@` 支持鼠标、键盘、IME、空态、加载、错误和窄视口。
- `/` 只暴露真实工作流、设置、兼容思考强度、项目技能和可审阅压缩操作。
- 目标模式与工作流、参考资料、授权模式互不替代；`本章` 不隐式创建或切换任务。
- `@` 只引用当前项目资料；准确区分目标章和参考章；过期来源必须刷新预览。
- `@本书蓝图` 与 `@第 N 章蓝图` 引用明确作用域的当前蓝图；不把章节参考误当产物目标，不自动读取待审阅草稿或历史版本。
- `+` 直接导入文档；导入后可在当前请求移除，之后也能通过 `@` 再引用。
- 其它项目数据、Provider 权威字段、密钥、隐藏消息和内部推理不进入浏览器。

## 排期与依赖

先完成阶段 A、B，形成可独立验收的主工作区改进；随后完成 C、D，接上项目资料引用和文档导入；最后完成 E，因为它涉及 Provider 参数、技能目录和持久上下文语义；F 在各阶段之后执行。日历工期暂不估算，待阶段 E 的 Provider 路径与压缩持久化方案核查后再排期。

## 方案评审时的明确边界

- 产物卡片只对应实际 staged 的草稿或明确产物型报告；普通对话排除。
- 思考强度与技能默认只作用于明确选择的请求，重置后继承全局配置；若需要跨回合保持，应使用明确可见的会话状态。
- 压缩是作者预览并确认的独立上下文检查点操作，不删除或改写可见历史。
- `+` 上传沿用项目文档树的格式、大小和冲突策略；成功后作为本次请求附件并登记为项目文档。
